// A resource server that passes every check of `probe` and `probe --full`, on Solana devnet and Base Sepolia. server.ts
// is the stock SDK server; this one adds what the stock SDK leaves to you. It serves GET /paid and POST /paid ($0.01).
//
// One record per signed payment decides every answer:
//   settling   /verify or /settle is running: another request with the same payment is refused
//   unsure     /settle was asked and did not say yes: nothing is served, and a resend asks /settle again
//   settled    paid: served once; if the client was gone before it had the answer, the resend is served
// The records are in this process's memory. A service that restarts, or runs more than one replica, keeps them in a
// shared store, reserves a payment there in one atomic step, and drops a record once its payment can no longer be valid.
import { createHash } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { declarePaymentIdentifierExtension, extractPaymentIdentifier, PAYMENT_IDENTIFIER }
  from "@x402/extensions/payment-identifier";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { paymentRef } from "../src/crash.js";
import { MONITOR_REASONS } from "../src/monitor.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";

// What lets a page in a browser read a payment (R32): any origin may ask, and the two headers are exposed to it.
const CORS = { "access-control-allow-origin": "*", "access-control-expose-headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE" };

interface Payment {
  state: "settling" | "unsure" | "settled";
  ref: string;                       // the nonce or the signature: what the buyer can look up
  payer?: string;                    // as /verify named it
  transaction?: string;
  answer?: { headers: Record<string, string>; body: unknown };
  delivered: boolean;
  verified?: any;                    // what /settle is asked with, and asked with again while the payment is unsure
  asked?: boolean;                   // /settle has been asked for this payment at least once
  done: Promise<void>;               // the running /settle has ended, whatever it said
  end: () => void;
}

/** Whether a POST carries what this route takes: a JSON object, in at most 64 KB. */
async function takesBody(rq: http.IncomingMessage): Promise<boolean> {
  let raw = "";
  for await (const chunk of rq) { raw += chunk; if (raw.length > 65_536) return false; }
  try { const v = JSON.parse(raw); return typeof v === "object" && v !== null && !Array.isArray(v); } catch { return false; }
}

export async function startHardenedServer(facilitatorUrl: string, network = DEVNET, port = 0):
    Promise<{ url: string; close(): Promise<void> }> {
  const evm = network === BASE_SEPOLIA;
  const rs = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }))
    .register(network as `${string}:${string}`, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  const payers = new WeakMap<object, string>();
  rs.onAfterVerify(async (ctx: any) => { if (ctx.result?.payer) payers.set(ctx.paymentPayload, ctx.result.payer); });
  const paid = {
    accepts: [{ scheme: "exact", network, price: "$0.01",
      payTo: evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "11111111111111111111111111111112" }],
    description: "hardened example", mimeType: "application/json",
    extensions: { [PAYMENT_IDENTIFIER]: declarePaymentIdentifierExtension(false) },
  };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": paid, "POST /paid": paid } as any);
  await app.initialize();

  const payments = new Map<string, Payment>();   // by the signed payload, signature included: a changed copy is another key
  const byId = new Map<string, Payment>();       // by payment-identifier id
  let serial = 0;

  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", `http://${rq.headers.host ?? "127.0.0.1"}`);
    const header = (n: string) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; };
    // R17: no shared cache may keep an answer of this route, so it is said on every one, here and not in a handler.
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", "cache-control": "private, no-store",
        vary: "PAYMENT-SIGNATURE", ...CORS, ...headers });
      res.end(typeof body === "string" ? body : JSON.stringify(body ?? {}));
    };
    // A refusal of a payment that may have moved money names the payment, so that the buyer can look it up.
    const refuse = (status: number, error: string, p: Payment, headers: Record<string, string> = {}) =>
      send(status, { "retry-after": "1", ...headers },
        { error, payment: p.ref, ...(p.transaction ? { transaction: p.transaction } : {}) });
    // R23: served once, and "served" means that the answer left: if the client is gone, the record stays open for it.
    const deliver = (p: Payment) => {
      if (res.destroyed) return;
      p.delivered = true;
      res.once("close", () => { if (!res.writableFinished) p.delivered = false; });
      send(200, p.answer!.headers, p.answer!.body);
    };

    // R32: a page in a browser may read the two payment headers, and the preflight it sends before a paid request is
    // answered here: it allows the payment header. The paywall itself is never reached by an OPTIONS request.
    if (rq.method === "OPTIONS") {
      res.writeHead(204, { ...CORS, "access-control-allow-methods": "GET, HEAD, OPTIONS",
        "access-control-allow-headers": "PAYMENT-SIGNATURE, Content-Type", "access-control-max-age": "600" });
      return void res.end();
    }

    const head = rq.method === "HEAD";
    const process402 = (paymentHeader?: string) => {
      const adapter: HTTPAdapter = {
        getHeader: (n) => (/^(payment-signature|x-payment)$/i.test(n) ? paymentHeader : header(n)),
        getMethod: () => (head ? "GET" : rq.method ?? "GET"),   // a HEAD meets the same paywall as the GET it stands for
        getPath: () => url.pathname,
        getUrl: () => url.toString(),
        getAcceptHeader: () => header("accept") ?? "application/json",
        getUserAgent: () => header("user-agent") ?? "",
      };
      return app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
    };

    let mine: Payment | undefined, key = "";
    try {
      // P14: a POST's body is judged before any payment is asked, so nobody pays to learn that the input was wrong. A
      // body this route takes (a JSON object) goes on to the paywall, like a GET.
      if (rq.method === "POST" && !(await takesBody(rq))) return send(400, {}, { error: "the body must be a JSON object" });

      const paymentHeader = header("payment-signature");
      let payload: any;
      try { payload = paymentHeader && decodePaymentSignatureHeader(paymentHeader).payload; } catch { /* the SDK answers it */ }

      // R16: a HEAD has no content to deliver, so its payment is refused before the facilitator hears of it.
      if (!payload || head) {
        const r = await process402(head ? undefined : paymentHeader);
        if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
        return send(404, {}, { error: "not found" });
      }

      // R28: the record is read and reserved in one step, before anything is awaited: of many requests one goes on.
      // R35: and with one payment only that one settles and is served; the others are refused.
      key = `${url.pathname} ${createHash("sha256").update(JSON.stringify(payload)).digest("hex")}`;
      const known = payments.get(key);
      if (known?.state === "settling") return refuse(409, "this payment is being settled", known);
      if (known?.state === "settled") {
        return known.delivered ? refuse(409, "this payment has been served", known) : deliver(known);
      }
      let end!: () => void;
      const done = new Promise<void>((ok) => { end = ok; });
      mine = Object.assign(known ?? { ref: paymentRef(payload), delivered: false }, { state: "settling" as const, done, end });
      payments.set(key, mine);

      // R27: anything but a clean yes from /verify ends here. Nothing was settled, so the reservation goes (finally).
      // An unsure payment is not verified again: a facilitator calls a payment that went through invalid by then.
      const r = mine.verified ?? await process402(paymentHeader);
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      if (r.type !== "payment-verified") return send(404, {}, { error: "not found" });
      mine.verified = r;
      mine.payer = payers.get(r.paymentPayload);

      // R12: one payment-identifier id is one purchase. A second payment under the id is never settled: it waits for the
      // first and, from the same payer, gets what the first one bought.
      const id = extractPaymentIdentifier(r.paymentPayload, false);
      const first = id ? byId.get(`${url.pathname} ${id}`) : undefined;
      if (first && first !== mine) {
        await first.done;
        if (first.state === "settled" && first.payer && first.payer === mine.payer) {
          return send(200, first.answer!.headers, first.answer!.body);
        }
        return refuse(409, "this payment identifier belongs to another payment", first);
      }
      if (id) byId.set(`${url.pathname} ${id}`, mine);

      // R18: only a success is served. Once /settle has been asked, anything but a yes leaves the payment unsure: pending,
      // refused, or no answer at all, the money may have moved. The buyer is told which payment it is and resends it, and
      // /settle is asked again. A duplicate then means that our own earlier settle went through and only its answer was lost.
      mine.asked = true;
      const s: any = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions)
        .catch(() => ({ success: false, errorReason: "no_answer" }));
      if (/^[0-9A-Za-z]{1,128}$/.test(s.transaction ?? "")) mine.transaction = s.transaction;
      if (!s.success && !(known && s.errorReason === "duplicate_settlement")) {
        // No PAYMENT-REQUIRED beside it: a fresh offer would have the buyer pay twice. And no text of the facilitator's goes
        // out, in the body or in PAYMENT-RESPONSE: its reason is one of the known words, or "not settled".
        mine.state = "unsure";
        const errorReason = MONITOR_REASONS.includes(s.errorReason) ? s.errorReason : "not settled";
        return refuse(402, `the payment is not final (${errorReason}); resend it`, mine, { "payment-response":
          encodePaymentResponseHeader({ success: false, errorReason, transaction: mine.transaction ?? "", network: network as any }) });
      }
      mine.state = "settled";
      // R30: PAYMENT-RESPONSE is the SDK's, made from the settlement itself.
      mine.answer = { headers: s.success ? s.headers : {},
        body: { content: "paid content", serial: ++serial, payment: mine.ref, transaction: mine.transaction } };
      return deliver(mine);
    } catch (e) {
      if (!res.headersSent) send(500, {}, { error: "the request could not be handled" });
    } finally {
      if (mine) {
        // It ended before /settle was asked: the payment is free again, unless an earlier try left it unsure.
        if (mine.state === "settling") { if (mine.asked) mine.state = "unsure"; else payments.delete(key); }
        mine.end();
      }
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
if (isMain && process.env.X402_FACILITATOR_URL) {
  startHardenedServer(process.env.X402_FACILITATOR_URL, process.env.EXAMPLE_NETWORK ?? DEVNET, Number(process.env.PORT ?? 4020))
    .then((s) => console.log(JSON.stringify({ listening: s.url })));
}
