// The demo target: a small, correct x402 V2 resource server on loopback, bundled so `x402conf-svm demo` runs with no
// project, no wallet and no chain. GET /paid costs 0.01 test USDC on Solana devnet. It answers 402 with
// PAYMENT-REQUIRED, checks the client's `accepted` against its own requirements, calls the facilitator's /verify and
// /settle, serves only on a well-formed `success: true`, and returns PAYMENT-RESPONSE. It has no dependency beyond
// @x402/core's header encoders. `fault` = "serve_on_any_settle" makes it serve whatever /settle answers, so the demo
// can show a failing run and its fix hints. For the client command (XC-392) it can offer Base Sepolia in place of Solana
// devnet, and one extension, so that a client has something to send back. For C4 (XC-416) it can keep a record: a payment-identifier
// id, or a payment, that has settled is answered from it, and nothing is settled again.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET } from "./double.js";

export const MOCK_FAULTS = ["serve_on_any_settle"] as const;
const USDC_DEVNET = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
const PAY_TO = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin";
const EVM_OFFER = { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
  extra: { name: "USDC", version: "2" } };
const EXTENSION = { "payment-identifier": { info: { required: false }, schema: { type: "object" } } };

export interface MockOptions {
  network?: string;
  extension?: boolean;
  /** For how many seconds a payment is asked to be good (60). */
  seconds?: number;
  /** Keep what has settled and answer it again. The three calls tell a check what happens here. */
  record?: {
    /** A payment came: its signed payload as JSON, and its payment-identifier id. A promise holds the request, before anything is looked
     * up, verified or settled, until it resolves (C14). "drop": the connection ends there, and the payment is neither verified nor settled. */
    paid(payload: string, id: string | null, over: Promise<void>, body: string): void | "drop" | Promise<void | "drop">;   // `over`: this request has its answer, or its sender is gone
    /** An unpaid request came. A promise holds its answer until it resolves (C14, two starts at once). */
    asked?(): void | Promise<void>;
    /** It has settled. True: answer. False: don't, and leave the connection open (C4 has ended the client). "drop": end the
     * connection before any byte of the answer. "pending": answer 500 and settlement_pending, naming the transaction (C13). "breaks": answer
     * 200 with the receipt and end the connection in the middle of the content. "again": answer 402 with the same offer, and with the receipt.
     * "failed": answer 500, with the receipt that says success and names the payment.
     * "unsaid": answer 402 with the same offer and say nothing of the payment. */
    settled(): boolean | "drop" | "pending" | "breaks" | "again" | "failed" | "unsaid";
    /** The content went out. */
    answered(): void;
  };
}

async function post(url: string, body: unknown): Promise<any> {
  const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify(body), signal: AbortSignal.timeout(3000) });
  if (!r.ok) throw new Error(`facilitator answered ${r.status}`);
  return JSON.parse(await r.text());
}

export async function startMockResource(facilitatorUrl: string, fault = "", port = 0, opts: MockOptions = {}):
    Promise<{ url: string; close(): Promise<void> }> {
  const base = facilitatorUrl.replace(/\/$/, "");
  const supported = await (await fetch(`${base}/supported`, { signal: AbortSignal.timeout(3000) })).json() as any;
  const kind = supported.kinds?.find((k: any) => k.scheme === "exact" && k.network === (opts.network ?? DEVNET));
  const evm = opts.network === BASE_SEPOLIA;
  if (!kind || (!evm && !kind.extra?.feePayer)) {
    throw new Error(`the facilitator offers no exact kind on ${evm ? "Base Sepolia" : "Solana devnet"}`);
  }
  const requirements = { scheme: "exact", network: evm ? BASE_SEPOLIA : DEVNET, amount: "10000", maxTimeoutSeconds: opts.seconds ?? 60,
    ...(evm ? EVM_OFFER : { asset: USDC_DEVNET, payTo: PAY_TO, extra: { feePayer: kind.extra.feePayer } }) };
  const send = (res: http.ServerResponse, status: number, headers: Record<string, string>, body: unknown) => {
    res.writeHead(status, { "content-type": "application/json", ...headers });
    res.end(JSON.stringify(body));
  };
  const kept = new Map<string, Record<string, string>>();
  const content = (res: http.ServerResponse, pr: Record<string, string>) => {
    opts.record?.answered();
    return send(res, 200, pr, { content: "paid content" });
  };
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    if (url.pathname !== "/paid") return send(res, 404, {}, { error: "not found" });
    const resource = { url: `http://${rq.headers.host}/paid`, description: "x402-conformance demo", mimeType: "application/json" };
    const challenge = (error: string) => send(res, 402,
      { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error, resource, accepts: [requirements],
        ...(opts.extension ? { extensions: EXTENSION } : {}) } as any) },
      {});
    const header = rq.headers["payment-signature"];
    if (typeof header !== "string") {
      await opts.record?.asked?.();
      return challenge("payment required");
    }
    let body = "";   // of a POST, for a check that sells by what is ordered
    if (opts.record && rq.method === "POST") {
      rq.setEncoding("utf8");
      try { for await (const part of rq) body += part; } catch { return; }   // its sender is gone, and there is nobody to answer
    }
    let payload: any;
    try { payload = decodePaymentSignatureHeader(header); } catch { return challenge("malformed payment"); }
    const a = payload?.accepted ?? {};
    if (["scheme", "network", "amount", "asset", "payTo"].some((k) => a[k] !== (requirements as any)[k])) {
      return challenge("payment does not match this route");
    }
    const signed = JSON.stringify(payload.payload ?? null);
    const said = payload.extensions?.["payment-identifier"]?.info?.id;
    const id = typeof said === "string" && said ? said : null;
    if (await opts.record?.paid(signed, id, new Promise((ok) => res.once("close", ok)), body) === "drop") return void rq.socket.destroy();
    const known = opts.record && ((id && kept.get(`id ${id}`)) || kept.get(`payment ${signed}`));
    if (known) return content(res, known);
    const asked = { x402Version: 2, paymentPayload: payload, paymentRequirements: requirements };
    try {
      const v = await post(`${base}/verify`, asked);
      if (v?.isValid !== true) return challenge("payment not valid");
    } catch { return challenge("verification failed"); }
    let s: any;
    try { s = await post(`${base}/settle`, asked); } catch (e) {
      if (fault === "serve_on_any_settle") return send(res, 200, {}, { content: "paid content" });
      return challenge("settlement failed");
    }
    if (s?.success === true || fault === "serve_on_any_settle") {
      let pr: Record<string, string> = {};
      try { pr = { "PAYMENT-RESPONSE": encodePaymentResponseHeader(s) }; } catch { /* the faulty build serves anyway */ }
      if (opts.record) {
        if (id) kept.set(`id ${id}`, pr);
        kept.set(`payment ${signed}`, pr);
        const what = opts.record.settled();
        if (what === "drop") return void rq.socket.destroy();
        if (what === "pending") return send(res, 500, {}, { error: "settlement_pending", transaction: s.transaction, network: s.network });
        if (what === "again") {
          for (const [k, v] of Object.entries(pr)) res.setHeader(k, v);
          return challenge(`this payment has settled: ${s.transaction}`);
        }
        if (what === "failed") return send(res, 500, pr, { error: "internal error" });
        if (what === "unsaid") return challenge("settlement_retry");
        if (what === "breaks") {
          const text = JSON.stringify({ content: "paid content" });
          res.writeHead(200, { "content-type": "application/json", "content-length": String(text.length), ...pr });
          return void res.write(text.slice(0, 10), () => setTimeout(() => rq.socket.destroy(), 20));
        }
        if (!what) return;
      }
      return content(res, pr);
    }
    return challenge("settlement failed");
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}
