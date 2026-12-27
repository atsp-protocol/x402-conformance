// A resource server that passes every check of `probe` and `probe --full`, on Solana devnet and Base Sepolia. server.ts
// is the stock SDK server; this one adds what the stock SDK leaves to you. It serves GET /paid and POST /paid ($0.01).
//
// One record per signed payment decides every answer:
//   settling   /verify or /settle is running: another request with the same payment is refused
//   unsure     /settle was asked and did not say yes: nothing is served, and a resend asks /settle again
//   settled    paid: served once; if the client was gone before it had the answer, the resend is served
// THE RECORD LIES IN A FILE (payment-file.ts, copy it too), written before /settle is asked and before an answer leaves: a shop that is ended
// at any moment and started anew knows every payment it ever asked /settle for, and makes no new offer for one that may have moved money.
// PAYMENTS_FILE names it; started without a name, the shop keeps one in a folder of the system's temporary one and says where. No signature
// is in it, but what was sold is, in clear. WITHOUT A FILE (`store` left out, for a try or a test) the record is in memory and is gone at a
// restart: THE STORIES MEMORY FAILS, at the end of this file. ONE PROCESS FOR EACH FILE: more than one replica keeps its payments in a shared store and
// reserves each there in one atomic step. A served payment's line is dropped a day after its own time, never one that is open. With a look-up of the transfer
// that is a condition and no advice: the chain says that a payment was made, and only the record that it was used.
// examples/payment-record is the same as one file for Express or FastAPI.
import { createHash } from "node:crypto";
import { lstatSync, mkdirSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { declarePaymentIdentifierExtension, extractPaymentIdentifier, PAYMENT_IDENTIFIER }
  from "@x402/extensions/payment-identifier";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { paymentRef } from "../src/crash.js";
import { MONITOR_REASONS } from "../src/monitor.js";
import { paymentKey } from "../src/payment-name.js";
import { findSolanaTransferOn, findTransferOn, type FindTransfer } from "./find-transfer.js";
import { payToFor } from "./pay-to.js";
import { openPaymentFile } from "./payment-file.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";

// What lets a page in a browser read a payment (R32): any origin may ask, and the two headers are exposed to it.
const CORS = { "access-control-allow-origin": "*", "access-control-expose-headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE" };

/** What a facilitator says when it, or the token, has met this payment before: none of them proves that anybody was paid. */
const SEEN = /^(duplicate_settlement|permit2_invalid_nonce|invalid_exact_evm_nonce_already_used)$/;

interface Payment {
  state: "settling" | "unsure" | "settled";
  ref: string;                       // the nonce or the signature: what the buyer can look up
  proof: string;                     // a hash of what was signed: who only knows a payment's name, which the chain shows to everybody, gets nothing for it
  bought: string;                    // one payment buys one thing: the method it was first sent with (this server has one route)
  payer?: string;                    // as /verify named it
  transaction?: string;
  answer?: { headers: Record<string, string>; body: unknown };
  delivered: boolean;
  verified?: any;                    // what /settle is asked with, and asked with again while the payment is unsure
  terms?: { requirements: any; extensions: any };   // the same without the buyer's own part, which comes again with the payment
  id?: string;                       // its payment identifier
  over?: number;                     // when the payment's own time ends, in seconds: its row may be left out a day later
  noMoney?: boolean;                 // every word about it so far was "no money", each the one answer of one call: nobody was charged
  elsewhere?: boolean;               // the very first /settle for it said "seen before": it bought something else, and never anything here
  asked?: boolean;                   // /settle has been asked for this payment at least once
  done: Promise<void>;               // the running /settle has ended, whatever it said
  end: () => void;
}

/** What a payment IS, however it's written: the network, the token, the payer and the nonce, or on Solana what was signed. A key made
 *  of the path or of the payload's text would take a new spelling of either for a new payment, and one payment would buy many times.
 *  The rule is the package's own, by which C11 counts a buyer's payments.
 *  No signature is the name of a Solana payment: the first place for one is the fee payer's, and it is empty until the payment service
 *  signs. */
export { paymentKey };

/** One hash for one signed payment, however its fields are ordered and its hex is written. */
function proofOf(payload: any): string {
  const plain = (v: any): any => Array.isArray(v) ? v.map(plain) : v && typeof v === "object"
    ? Object.keys(v).sort().map((k) => [k, plain(v[k])]) : /^0x[0-9a-fA-F]*$/.test(String(v)) ? String(v).toLowerCase() : String(v);
  return createHash("sha256").update(JSON.stringify(plain(payload))).digest("hex");
}

/** A payment as it stands in the file. */
type Row = Pick<Payment, "ref" | "proof" | "bought" | "payer" | "transaction" | "answer" | "delivered" | "elsewhere" | "terms" | "id" | "over" | "noMoney">
  & { key: string; state: "unsure" | "settled" };
/** What may be left out of the file: a payment that was served, a day after its own time. One that is open stays. */
const mayGo = (row: Row) => row.state === "settled" && row.delivered && (row.over ?? Infinity) + 86_400 < Date.now() / 1000;

/** Whether a POST carries what this route takes: a JSON object, in at most 64 KB. */
async function takesBody(rq: http.IncomingMessage): Promise<boolean> {
  let raw = "";
  for await (const chunk of rq) { raw += chunk; if (raw.length > 65_536) return false; }
  try { const v = JSON.parse(raw); return typeof v === "object" && v !== null && !Array.isArray(v); } catch { return false; }
}

// What a payment service says when the payer has no money, each word with who says it: insufficient_funds (the specification's own);
// invalid_exact_evm_insufficient_balance (the packages @x402/evm and x402 for Python, scheme exact); invalid_exact_evm_insufficient_funds
// (the Go module, protocol version 1). As the ONE answer of the ONE call of a first try it says that nobody was charged, and the payment is let go.
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

/** findTransfer looks a payment up on the chain (find-transfer.ts). Without one, a payment whose outcome was lost is never served.
 *  store: the file that keeps the payments. Without one they are gone at a restart: for a try, not for a shop. */
export async function startHardenedServer(facilitatorUrl: string, network = DEVNET, port = 0, findTransfer?: FindTransfer, store?: string):
    Promise<{ url: string; close(): Promise<void> }> {
  const evm = network === BASE_SEPOLIA;
  // The calls of /settle that really leave, by payment: only this count says whether an answer was the first word about a payment.
  const settles = new Map<string, number>();
  const counted = new Proxy(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }), { get: (target, name) => name !== "settle"
    ? Reflect.get(target, name, target) : (p: any, ...rest: any[]) => {
      try { const k = paymentKey(p.payload, p.accepted); settles.set(k, (settles.get(k) ?? 0) + 1); } catch { /* no payment this file knows by name */ }
      return (target as any).settle(p, ...rest);
    } });
  const rs = new x402ResourceServer(counted as any)
    .register(network as `${string}:${string}`, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  const payers = new WeakMap<object, string>();
  rs.onAfterVerify(async (ctx: any) => { if (ctx.result?.payer) payers.set(ctx.paymentPayload, ctx.result.payer); });
  const paid = {
    accepts: [{ scheme: "exact", network, price: "$0.01", payTo: payToFor(network) }],
    description: "hardened example", mimeType: "application/json",
    extensions: { [PAYMENT_IDENTIFIER]: declarePaymentIdentifierExtension(false) },
  };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": paid, "POST /paid": paid } as any);
  await app.initialize();

  const payments = new Map<string, Payment>();   // by paymentKey: the payment itself, never its spelling
  const byId = new Map<string, Payment>();       // by payment-identifier id
  let serial = 0;
  const book = store ? openPaymentFile<Row>(store, mayGo) : null;
  for (const { key, ...row } of book?.rows ?? []) {
    // Whatever was at work when the shop ended may have been asked of /settle: it is open, and only the same payment sent again finds out.
    const p: Payment = { ...row, asked: true, done: Promise.resolve(), end: () => {} };
    payments.set(key, p);
    if (p.id && !p.noMoney) byId.set(`${p.bought} ${p.id}`, p);
    if (p.state === "settled") serial++;
  }
  const keep = (key: string, p: Payment, fresh = false) => book?.write({ key, state: p.state === "settled" ? "settled" : "unsure", ref: p.ref, proof: p.proof, bought: p.bought,
    payer: p.payer, transaction: p.transaction, answer: p.answer, delivered: p.delivered, elsewhere: p.elsewhere, terms: p.terms, id: p.id, over: p.over, noMoney: p.noMoney }, fresh);
  /** After /settle was asked the money may have moved: a disk that fails now is the shop's trouble, and the buyer gets the answer. The file still says "open". */
  const note = (key: string, p: Payment) => { try { keep(key, p); } catch (e) { console.error("a payment is NOT WRITTEN:", p.ref, e); } };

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
      res.once("close", () => { if (res.writableFinished) note(key, p); else p.delivered = false; });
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
      let sent: any, payload: any, accepted: any;
      try { if (paymentHeader) ({ payload, accepted } = sent = decodePaymentSignatureHeader(paymentHeader) as any); } catch { /* the SDK answers it */ }

      // R16: a HEAD has no content to deliver, so its payment is refused before the facilitator hears of it.
      if (!payload || head) {
        const r = await process402(head ? undefined : paymentHeader);
        if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
        return send(404, {}, { error: "not found" });
      }

      // R28: the record is read and reserved in one step, before anything is awaited: of many requests one goes on.
      // R35: and with one payment only that one settles and is served; the others are refused.
      const bought = rq.method ?? "GET", proof = proofOf(payload);
      // What has no name (no nonce, no signature) is no payment: /verify says so, and it gets a key of its own meanwhile.
      try { key = paymentKey(payload, accepted); } catch { key = createHash("sha256").update(JSON.stringify(payload)).digest("hex"); }
      const known = payments.get(key);
      if (known && (known.proof !== proof || known.bought !== bought)) return refuse(409, "this payment is taken", known);
      if (known?.state === "settling") return refuse(409, "this payment is being settled", known);
      if (known?.state === "settled") {
        return known.delivered ? refuse(409, "this payment has been served", known) : deliver(known);
      }
      if (known?.elsewhere) return refuse(409, "this payment was used before it came here", known);
      let end!: () => void;
      const done = new Promise<void>((ok) => { end = ok; });
      mine = Object.assign(known ?? { ref: paymentRef(payload) || String(payload.permit2Authorization?.nonce ?? ""), proof, bought, delivered: false,
        over: Number(payload.authorization?.validBefore ?? payload.permit2Authorization?.deadline ?? Date.now() / 1000 + 3600) }, { state: "settling" as const, done, end });
      payments.set(key, mine);

      // R27: anything but a clean yes from /verify ends here. Nothing was settled, so the reservation goes (finally).
      // An unsure payment is not verified again: a facilitator calls a payment that went through invalid by then.
      // One that this shop asked about before it was started anew is asked about on the terms that stand in the file.
      const r = mine.verified ?? (mine.terms ? { type: "payment-verified", paymentPayload: sent, paymentRequirements: mine.terms.requirements, declaredExtensions: mine.terms.extensions }
        : await process402(paymentHeader));
      if (r.type === "payment-error") {
        if (!spentBefore(r.response.body)) return send(r.response.status, r.response.headers, r.response.body);
        note(key, Object.assign(mine, WAITS));
        return refuse(409, SPENT_BEFORE, mine);
      }
      if (r.type !== "payment-verified") return send(404, {}, { error: "not found" });
      mine.verified = r;
      mine.terms ??= { requirements: r.paymentRequirements, extensions: r.declaredExtensions };
      mine.payer ??= payers.get(r.paymentPayload);

      // R12: one payment-identifier id is one purchase. A second payment under the id is never settled: it waits for the
      // first and, from the same payer, gets what the first one bought.
      const id = extractPaymentIdentifier(r.paymentPayload, false);
      const first = id ? byId.get(`${bought} ${id}`) : undefined;
      if (first && first !== mine) {
        await first.done;
        if (first.state === "settled" && first.payer && first.payer === mine.payer) {
          return send(200, first.answer!.headers, first.answer!.body);
        }
        return refuse(409, "this payment identifier belongs to another payment", first);
      }
      if (id) { byId.set(`${bought} ${id}`, mine); mine.id = id; }

      // R18: only a success is served. Once /settle has been asked, anything but a yes leaves the payment unsure: pending,
      // refused, or no answer at all, the money may have moved. The buyer is told which payment it is and resends it, and
      // /settle is asked again. "duplicate_settlement" then says that the facilitator has seen the payment, and not that anybody
      // was paid: the first try may have failed since. So the transfer is looked up on the chain, for a try of our own that stayed open and for no other. Found: served.
      // The file says so BEFORE the call leaves: that /settle is asked, and that "no money" is no longer the last word. If it can't be written, nobody
      // is asked and nobody is charged.
      const again = mine.asked === true, onlyNoMoney = again && mine.noMoney === true;
      mine.noMoney = false;
      if (!again || onlyNoMoney) keep(key, mine, !again);
      mine.asked = true;
      const before = settles.get(key) ?? 0;
      const s: any = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions)
        .catch(() => ({ success: false, errorReason: "no_answer" }));
      if (/^[0-9A-Za-z]{1,128}$/.test(s.transaction ?? "") && (s.network ?? network) === network) mine.transaction = s.transaction;
      const made = (settles.get(key) ?? 0) - before;   // the stock server asks a second time by itself after "pending" and hands on that answer alone
      // Nobody was charged: "no money" as the ONE answer of the ONE call, on a first try or when every word before was the same. The buyer gets the offer. The
      // payment is KEPT, as a try of this shop's own: when the same one comes again it is asked and looked up as any open one, so a transfer that turns up after all is served.
      const offerAgain = async (error: string) => {
        if (id && byId.get(`${bought} ${id}`) === mine) byId.delete(`${bought} ${id}`);
        const fresh = await process402(undefined);
        return fresh.type === "payment-error" ? send(fresh.response.status, fresh.response.headers, { ...(fresh.response.body as object ?? {}), error, payment: mine!.ref })
          : refuse(409, error, mine!);
      };
      if ((!again || onlyNoMoney) && made === 1 && s.success !== true && NOBODY_CHARGED.test(s.errorReason ?? "")) {
        Object.assign(mine, { noMoney: true, state: "unsure" });
        note(key, mine);
        return await offerAgain(`${s.errorReason}: nobody was charged; sign a new payment when you can pay`);
      }
      const yes = final(s, network), looked = !yes && (again || made > 1) && findTransfer
        ? await findTransfer(payload, r.paymentRequirements as any).catch(() => null) : null;
      // The chain's own clock says that this payment's time is over and that it never paid: it is let go, and an offer goes out.
      if (looked === "never" && again) {
        payments.delete(key);
        mine.state = "unsure";
        try { book?.forget(key); } catch (e) { console.error("a payment is NOT FORGOTTEN:", mine.ref, e); }
        return await offerAgain("that payment is over: its time has passed on the chain, and nobody was charged; sign a new one");
      }
      const found = looked === "never" ? null : looked;
      if (found) mine.transaction = found;
      if (!yes && !found) {
        // No PAYMENT-REQUIRED beside it: a fresh offer would have the buyer pay twice. And no text of the facilitator's goes
        // out, in the body or in PAYMENT-RESPONSE: its reason is one of the known words, or "not settled".
        mine.state = "unsure";
        const errorReason = MONITOR_REASONS.includes(s.errorReason) ? s.errorReason : "not settled";
        if (SEEN.test(s.errorReason ?? "")) {
          if (!again && made === 1) { mine.elsewhere = true; note(key, mine); }   // asked twice in this one try, the first of the two may be what it has seen
          return refuse(409, "the facilitator has seen this payment before, and that doesn't show that it was paid; look it up on the chain", mine);
        }
        return refuse(402, `the payment is not final (${errorReason}); resend it`, mine, { "payment-response":
          encodePaymentResponseHeader({ success: false, errorReason, transaction: mine.transaction ?? "", network: network as any }) });
      }
      mine.state = "settled";
      // R30: PAYMENT-RESPONSE is the SDK's, made from the settlement itself.
      mine.answer = { headers: yes ? s.headers : { "payment-response": encodePaymentResponseHeader(
          { success: true, transaction: found!, network: network as any, payer: mine.payer }) },
        body: { content: "paid content", serial: ++serial, payment: mine.ref, transaction: mine.transaction } };
      note(key, mine);   // before the answer leaves: whoever was cut off gets this very answer, after a restart too
      return deliver(mine);
    } catch (e) {
      if (!res.headersSent) send(500, {}, { error: "the request could not be handled", ...(mine?.ref ? { payment: mine.ref } : {}) });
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
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => { book?.close(); ok(); }); }),
  };
}

// /verify calls a payment used, and there is no record of it here: it was spent somewhere else, or here before the file was lost. A refusal there
// would carry a new offer, and whoever follows it can pay twice: so the payment is named and no offer goes beside it; a person looks. It is
// kept as "elsewhere", and /verify isn't asked for it again.
// THE STORIES MEMORY FAILS (a shop started without a file), after a restart, for a buyer who HAS paid and whose answer never left. THE RULE: every
// refusal of /verify that does not say "used before" gets a new offer then. We know at least these two:
//   1. the buyer comes back after the payment's time is over. /verify says "expired" then, which a payment that never moved money gets as well;
//   2. the payment service looks at the payer's balance before it looks at the payment, and says "insufficient_funds" of a payment that took it.
// Memory can't tell any of them from a payment that was never made. With the file each of them is known, asked about again, and never offered anew.
const spentBefore = (body: unknown) => SEEN.test(String((body as { error?: unknown } | undefined)?.error ?? ""));
const SPENT_BEFORE = "this payment was used before, and this server has no record of it; don't pay again, ask the seller";
const WAITS = { state: "unsure" as const, asked: true, elsewhere: true };
// For the scheme exact: a settlement is final only when the answer says success AND names a transaction AND names the offer's network.
// An answer that says success without them is no clear yes: the payment stays unsure, nothing is served, and no new offer goes out.
const final = (s: any, network: string) => s?.success === true && /^[0-9A-Za-z]{1,128}$/.test(s.transaction ?? "") && s.network === network;

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
/** The file of a shop that was given no name for one: in a folder that nobody else can read, by the payment service, the network and the port, so that
 *  the same shop started anew finds it. The system empties that folder one day: a shop that sells names a file of its own. */
function ownFile(...of: string[]): string {
  const uid = process.getuid?.(), dir = path.join(tmpdir(), `x402-payments-${uid ?? "own"}`);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  const at = lstatSync(dir);
  if (!at.isDirectory() || (uid !== undefined && (at.uid !== uid || at.mode & 0o077))) throw new Error(`${dir} is open to others: name a file in PAYMENTS_FILE`);
  const file = path.join(dir, `${createHash("sha256").update(of.join(" ")).digest("hex").slice(0, 16)}.jsonl`);
  console.error(`payments: kept in ${file}. For a shop that sells set PAYMENTS_FILE=<a file on a disk that stays>.`);
  return file;
}
if (isMain && process.env.X402_FACILITATOR_URL) {
  const { X402_FACILITATOR_URL: service, X402_RPC_URL: node, EXAMPLE_NETWORK: network = DEVNET, PORT: port = "4020" } = process.env;
  startHardenedServer(service, network, Number(port), !node ? undefined : network === BASE_SEPOLIA ? findTransferOn(node, 84532) : findSolanaTransferOn(node, network),
    process.env.PAYMENTS_FILE || ownFile(service, network, port))
    .then((s) => console.log(JSON.stringify({ listening: s.url })));
}
