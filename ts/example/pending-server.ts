// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A resource server for R18, a pending, late or unanswered settlement, on @x402/core's x402HTTPResourceServer with the
// exact scheme on Solana devnet or Base Sepolia. One paid GET route, /paid ($0.01), and /free. The control answers a
// settlement_pending with 402 that names the transaction and asks the client to retry the same payment, answers a
// lost settle with 402 that names the payment, serves once when the facilitator reports success, and replays that
// result from its record when the facilitator then reports a duplicate. A payment that /settle was asked for is never answered with a new
// offer again: a real facilitator refuses it at /verify the next time ("nonce already used", "expired"), and a buyer who follows an offer
// made there pays twice. It gets a 409 that names it, and so does a second try to which /settle gives no yes: "duplicate" doesn't prove a payment,
// and this file doesn't look on the chain. "No money", as the one answer of the one call of a first try, says that nobody was charged: the
// answer carries the offer again. In memory: a shop that sells takes examples/payment-record. PENDING_FAULT shows what R18 catches:
//   serve_on_pending  treats settlement_pending as success and serves the content
//   swallow_pending   answers a pending, lost or duplicate settlement with a bare 402 that names nothing
//   asks_for_ever     answers a duplicate as it answers a lost settlement, with a 402 that asks for the same payment again, and never serves
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import { keepOpen, paymentName as keyOf } from "./open-payments.js";
import type { HTTPAdapter } from "@x402/core/server";
import { decodePaymentSignatureHeader } from "@x402/core/http";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { paymentRef } from "../src/crash.js";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export const PENDING_FAULTS = ["serve_on_pending", "swallow_pending", "asks_for_ever"] as const;
export type PendingFault = "" | (typeof PENDING_FAULTS)[number];

export interface PendingServer { base: string; url: string; close(): Promise<void>; served: number }

interface Delivered { headers: Record<string, string>; body: unknown }

// WHAT ONE PAYMENT IS, however its header is written: the payer and the nonce of an EVM authorization, the signed message on Solana, any
// other payload by its text (open-payments.ts). The same payment with its fields in another order or its hex in capitals is the same money.

/** What a payment service says when the payer has no money (docs/FIXES.md, R18). */
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

export async function startPendingServer(facilitatorUrl: string, fault: PendingFault = "", network = DEVNET,
    port = 0): Promise<PendingServer> {
  // The calls of /settle that leave: the packages ask a second time by themselves after "pending" and hand on the second answer alone.
  const client = new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }), calls = new Map<string, number>(), settle = client.settle.bind(client);
  client.settle = (p, t) => { calls.set(keyOf(p), (calls.get(keyOf(p)) ?? 0) + 1); return settle(p, t); };
  const rs = new x402ResourceServer(keepOpen(client, undefined, true));   // the guard stands outside the count
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": { accepts, description: "pending example" } } as any);
  await app.initialize();
  // What each payment got, keyed by the payment itself, so a retry after success is replayed and never charged again.
  const delivered = new Map<string, Delivered>();
  // The payments /settle was asked for, with the transaction when it named one: their money may have moved, whatever is said of them later.
  const asked = new Map<string, string>();
  // One try of a payment at a time: a copy that comes meanwhile waits for the first one's end, and asks /settle nothing.
  const busy = new Map<string, Promise<void>>();
  const nameOf = (header: string | undefined): { key: string; name: string } | null => {
    try { const p = header ? decodePaymentSignatureHeader(header) as any : null; return p ? { key: keyOf(p), name: paymentRef(p.payload) } : null; } catch { return null; }
  };
  const out = { served: 0 };
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(JSON.stringify(body));
    };
    const refuse = (reason: string, surfaced: Record<string, unknown>) =>
      send(402, fault === "swallow_pending" ? {} : { "retry-after": "1" },
        fault === "swallow_pending" ? { error: "payment failed" } : { error: reason, ...surfaced, retry: "resend the same payment" });
    if (url.pathname === "/free") return send(200, {}, { content: "free" });
    if (url.pathname !== "/paid") return send(404, {}, { error: "not found" });
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => rq.method ?? "GET",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    let ended = () => {};   // this try's turn is over when its work is, not when its buyer hangs up
    try {
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send(404, {}, { error: "not found" });
      if (r.type === "payment-error") {
        const said = nameOf(paymentHeader), transaction = said === null ? undefined : asked.get(said.key);
        if (said !== null && transaction !== undefined && fault !== "swallow_pending") {
          return send(409, {}, { error: delivered.has(said.key) ? "this payment was already settled and its response delivered"
            : "this payment was sent to be settled and may have gone through: do not pay again", payment: said.name, ...(transaction ? { transaction } : {}) });
        }
        return send(r.response.status, r.response.headers, r.response.body);
      }
      const key = keyOf(r.paymentPayload);
      const first = busy.get(key);
      if (first) await first;
      const hit = delivered.get(key);
      if (hit) return send(200, hit.headers, { ...(hit.body as object), replayed: true });
      if (first) return send(409, {}, { error: "this payment is being settled: do not pay again; send the same payment later", payment: paymentRef(r.paymentPayload.payload) });
      busy.set(key, new Promise<void>((ok) => { ended = () => { busy.delete(key); ok(); }; }));
      let s: any;
      const again = asked.has(key), before = calls.get(key) ?? 0;
      if (!again) asked.set(key, "");   // before the call: its answer may never come
      try { s = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions); } catch (e) {
        s = { success: false, errorReason: `unanswered: ${String(e).slice(0, 60)}`, transaction: "" };
      }
      if (typeof s?.transaction === "string" && s.transaction) asked.set(key, s.transaction);
      const reason = String(s?.errorReason ?? "");
      if (!s?.success) {
        if (fault === "serve_on_pending" && reason === "settlement_pending") {
          out.served++;
          return send(200, {}, { content: "paid content", serial: out.served, transaction: s.transaction });
        }
        if (reason === "settlement_pending") return refuse(reason, { transaction: s.transaction });
        if (NOBODY_CHARGED.test(reason) && !again && calls.get(key) === before + 1) {
          asked.delete(key);
          const bare = { ...adapter, getHeader: (n: string) => (/^(payment-signature|x-payment)$/i.test(n) ? undefined : adapter.getHeader(n)) };
          const fresh: any = await app.processHTTPRequest({ adapter: bare, path: url.pathname, method: adapter.getMethod(), paymentHeader: undefined });
          return send(402, fresh.response?.headers ?? {}, { error: `${reason}: nobody was charged; sign a new payment when you can pay`, payment: paymentRef(r.paymentPayload.payload) });
        }
        if (again && fault === "") {
          return send(409, {}, { error: "this payment was sent to be settled and may have gone through: do not pay again", payment: paymentRef(r.paymentPayload.payload), ...(asked.get(key) ? { transaction: asked.get(key) } : {}) });
        }
        // A duplicate with no record of a delivery, or no answer at all: name the payment so the client can reconcile.
        return refuse(reason || "settlement failed", { payment: paymentRef(r.paymentPayload.payload), ...(s?.transaction ? { transaction: s.transaction } : {}) });
      }
      out.served++;
      const body = { content: "paid content", serial: out.served, transaction: s.transaction };
      delivered.set(key, { headers: s.headers ?? {}, body });
      return send(200, s.headers ?? {}, body);
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    } finally { ended(); }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/paid`, get served() { return out.served; },
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
