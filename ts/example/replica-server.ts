// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// Resource servers for R12 (parallel requests) and R13 (two replicas). Each serves GET /report ($0.01), declares the
// payment-identifier extension, uses the facilitator named by the caller and keeps an idempotency record keyed by the
// request (route and payment-identifier id, bound to the payer where the payload names one).
//
//   ""              the control: a request reserves its key in the record before anything is awaited, so a parallel
//                   request with the same id waits for the first one and is served from its result, never settled
//   check_then_set  the record is read when a request arrives and written only after /settle returns: parallel
//                   requests with the same id all miss it, and each is settled
//
// R13 runs two of these as replicas of one service. Passing one store to both gives them a shared record (the
// control); a store each is a per-process in-memory cache, and a retry that reaches the other replica is settled again.
// AFTER A LOST ANSWER (since 2.2.0): a payment that /settle was asked for and that got no clear yes stays open: it is named when it comes
// again, it is not verified again, and it gets no new offer. The record of that lies in the store, in memory: a restart forgets it (X402_OPEN_PAYMENTS names a file that doesn't), and what ends such a
// payment is the chain, where this file doesn't look. examples/payment-record does both; docs/FIXES.md, R18.
// Only "no money" as the one answer of the one call of a first try lets it go: the answer says then that nobody was charged, with the offer.
import type { AddressInfo } from "node:net";
import express from "express";
import { paymentMiddlewareFromHTTPServer, x402HTTPResourceServer, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { keepOpen, paymentName } from "./open-payments.js";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { paymentRef } from "../src/crash.js";
import { payToFor } from "./pay-to.js";
import { declarePaymentIdentifierExtension, extractPaymentIdentifier, PAYMENT_IDENTIFIER }
  from "@x402/extensions/payment-identifier";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export type ReplicaFault = "" | "check_then_set";

interface Entry { payer: string | null; settlement: unknown; body: unknown }
/** A key's slot: the settled result, or the reservation of the request that is paying for it. */
interface Slot { entry?: Entry; pending?: Promise<Entry | null>; release?: (e: Entry | null) => void }
/** The idempotency record. Pass one to several replicas to share it. `open`: the payments that /settle was asked for and that got no
 * clear yes, with what they were settled under: shared with the record, so that a retry which reaches another replica finds them. */
export type ReplicaStore = Map<string, Slot> & { open?: Map<string, any>; settles?: Map<string, number>; spent?: Map<string, Spent>; turns?: Map<string, Promise<void>> };
export const newReplicaStore = (): ReplicaStore => Object.assign(new Map<string, Slot>(), { open: new Map<string, any>(), settles: new Map<string, number>(), spent: new Map<string, Spent>() });

export interface ReplicaServer { base: string; url: string; close(): Promise<void> }

const payerOf = (p: any): string | null => {
  const from = p?.payload?.authorization?.from;
  return typeof from === "string" ? from.toLowerCase() : null;
};

interface Spent { proof: string; settlement: unknown; body: unknown; delivered: boolean }
// WHAT ONE PAYMENT IS, however its header is written: the payer and the nonce of an EVM authorization, the signed message on Solana, any
// other payload by its text. The same payment with its fields in another order or its hex in capitals is the same money.
// WHO MAY HAVE A STORED ANSWER, or have an open payment settled again: who sends the signature that paid. The payer and the nonce alone are no
// proof. (Once the payment is in a block its signature can be read there too: a shop whose content is private asks for a payment identifier,
// which is never on the chain.)
const proofOf = (p: any): string => String(p?.payload?.signature ?? paymentName(p)).toLowerCase();
// What a payment service says when the payer has no money, each word with who says it: insufficient_funds (the specification's own);
// invalid_exact_evm_insufficient_balance (the packages @x402/evm and x402 for Python, scheme exact); invalid_exact_evm_insufficient_funds
// (the Go module, protocol version 1). As the ONE answer of the ONE call of a first try it says that nobody was charged, and the payment is let go.
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

export async function startReplicaServer(facilitatorUrl: string,
    opts: { fault?: ReplicaFault; network?: string; store?: ReplicaStore; port?: number } = {}): Promise<ReplicaServer> {
  const fault = opts.fault ?? "";
  const store = opts.store ?? newReplicaStore();
  const net = (opts.network ?? DEVNET) as `${string}:${string}`;
  const evm = net === BASE_SEPOLIA;
  const payTo = payToFor(net);
  const keyOf = (path: string, p: any): string | null => {
    const id = extractPaymentIdentifier(p, false);
    return id ? `${path} ${id}` : null;
  };
  // The handler's body by key until its payment settles, so the record holds the result the paid request produced.
  const bodies = new Map<string, unknown>();
  let n = 0;
  // The calls of /settle that really leave, by payment: the stock server asks a second time by itself after "pending" and hands on the second
  // answer alone, so only this count says whether a "no" was the first word about a payment. The count is kept IN THE SHARED STORE: a call
  // that another replica made for the same payment counts too, or one replica would let a payment go while the other's call is still out.
  const settles: Map<string, number> = (store.settles ??= new Map<string, number>());
  const counted = new Proxy(keepOpen(new HTTPFacilitatorClient({ url: facilitatorUrl }), undefined, true), { get: (target, name) => name !== "settle" ? Reflect.get(target, name, target)
    : (payload: any, ...rest: any[]) => { const k = paymentName(payload); settles.set(k, (settles.get(k) ?? 0) + 1); return (target as any).settle(payload, ...rest); } });
  const server = new x402ResourceServer(counted as any)
    .register(net, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  // A payment that /settle was asked for and that got no clear yes stays OPEN, by the payment itself: the money may have moved, so no
  // new offer comes for it. What is kept is what it was settled under, to ask /settle again with. It lies in the store, beside the
  // record: replicas that share the store share it; a store of its own for each replica doesn't, and that is the fault R13 shows.
  const open: Map<string, any> = (store.open ??= new Map<string, any>());
  // A payment that was settled here and comes again without an identifier gets no new offer. Its answer goes out ONCE: a buyer who hung up
  // before it was written gets it now; after that the payment is named, and that's all.
  const spent: Map<string, Spent> = (store.spent ??= new Map<string, Spent>());
  const made = new Map<string, unknown>();   // the answer the handler made for a payment, kept until that payment settles
  const named = (p: any): string => paymentRef(p?.payload);   // the nonce, or on Solana the signature that stands on the chain
  const offers = new Map<string, string>();   // the offer that goes with such an answer
  const freed = new Map<string, string>();   // let go in this try, with the word: the answer says that nobody was charged
  const tries = new Map<string, { before: number; wasOpen: boolean }>();   // this try: the calls made before it, and whether an earlier try stayed open
  server.onBeforeSettle(async (ctx: any) => {
    const k = paymentName(ctx.paymentPayload);
    tries.set(k, { before: settles.get(paymentName(ctx.paymentPayload)) ?? 0, wasOpen: open.has(k) });
    open.set(k, { under: ctx.requirements, proof: proofOf(ctx.paymentPayload), payer: payerOf(ctx.paymentPayload), named: named(ctx.paymentPayload),
      key: keyOf(ctx.transportContext?.request?.path ?? "/report", ctx.paymentPayload) });
  });
  server.onAfterSettle(async (ctx: any) => { if (ctx.result?.success) { open.delete(paymentName(ctx.paymentPayload)); spent.set(paymentName(ctx.paymentPayload), { proof: proofOf(ctx.paymentPayload), settlement: { ...ctx.result }, body: made.get(paymentName(ctx.paymentPayload)) ?? null, delivered: false }); } });
  // "No money" as the answer of the ONE call this try made, with no earlier try left open: nobody was charged, and the payment is let go.
  server.onSettleFailure(async (ctx: any) => {
    const k = paymentName(ctx.paymentPayload), t = tries.get(k);
    const made = (settles.get(paymentName(ctx.paymentPayload)) ?? 0) - (t?.before ?? 0);
    if (NOBODY_CHARGED.test(ctx.result?.errorReason ?? "") && made === 1 && t && !t.wasOpen) {
      open.delete(k);
      freed.set(k, ctx.result.errorReason);
      // Nobody was charged, so the answer carries the offer of an unpaid request: a refused settlement carries no offer by itself.
      const asked = ctx.transportContext?.request, bare = asked && new Proxy(asked.adapter, { get: (t: any, n) => n !== "getHeader" ? (typeof t[n] === "function" ? t[n].bind(t) : t[n])
        : (h: string) => (/^(payment-signature|x-payment)$/i.test(h) ? undefined : t.getHeader(h)) });
      const fresh: any = asked ? await http402.processHTTPRequest({ ...asked, adapter: bare, paymentHeader: undefined }).catch(() => null) : null;
      const offer = fresh?.type === "payment-error" ? Object.entries(fresh.response.headers).find(([h]) => /^payment-required$/i.test(h))?.[1] : undefined;
      if (offer) offers.set(k, String(offer));
    }
  });
  server.onAfterSettle(async (ctx: any) => {
    const key = keyOf(ctx.transportContext?.request?.path ?? "/report", ctx.paymentPayload);
    if (!key || !ctx.result?.success) return;
    const entry = { payer: payerOf(ctx.paymentPayload), settlement: { ...ctx.result }, body: bodies.get(key) ?? null };
    bodies.delete(key);
    const slot = store.get(key);
    store.set(key, { entry });
    slot?.release?.(entry);
  });
  const routes = { "GET /report": { accepts: [{ scheme: "exact", price: "$0.01", network: net, payTo }],
    description: "replica example", mimeType: "application/json",
    // After a settle that gave no yes the answer is a 402 with PAYMENT-RESPONSE and no PAYMENT-REQUIRED: no offer. Its body names the payment.
    settlementFailedResponseBody: async (ctx: any) => {
      let p: any = null;
      try { p = decodePaymentSignatureHeader(ctx.paymentHeader); } catch { /* named as "" */ }
      const word = p ? freed.get(paymentName(p)) : undefined;
      if (word) { freed.delete(paymentName(p)); return { contentType: "application/json", body: { error: `${word}: nobody was charged; sign a new payment when you can pay`, payment: named(p) } }; }
      return { contentType: "application/json", body: { error: "this payment is not final; send the same one again", payment: named(p) } };
    },
    extensions: { [PAYMENT_IDENTIFIER]: declarePaymentIdentifierExtension(false) } } } as any;
  const http402 = new x402HTTPResourceServer(server, routes);
  http402.onProtectedRequest(async (ctx: any) => {
    if (!ctx.paymentHeader) return;
    let p: any;
    try { p = decodePaymentSignatureHeader(ctx.paymentHeader); } catch { return; }
    if ((ctx.adapter as any).req.settledNow) return { grantAccess: true };   // an open payment that was settled again, below
    const key = keyOf(ctx.path, p);
    if (!key) return;
    const req = (ctx.adapter as any).req;
    const slot = store.get(key);
    if (!slot) {
      if (fault === "check_then_set") return;   // the record is written only after /settle returns
      // Reserve the key before anything is awaited: the read and the write are one step.
      let release!: (e: Entry | null) => void;
      const pending = new Promise<Entry | null>((ok) => { release = ok; });
      store.set(key, { pending, release });
      req.replicaKey = key;
      return;
    }
    const hit = slot.entry ?? await slot.pending;
    if (!hit) return { abort: true, reason: "an earlier request with this payment identifier has not ended in a yes; send that payment again" };
    if (hit.payer && payerOf(p) && hit.payer !== payerOf(p)) {
      return { abort: true, reason: "payment identifier already used by another payer" };
    }
    req.replicaHit = hit;
    return { grantAccess: true };
  });
  const app = express();
  // One request at a time for one payment that carries no identifier (one that carries an identifier has its reservation in the store): of
  // copies that arrive together the first settles, and the others find what it left (R35). The turn lies in the store, so replicas that share it share the turn.
  const turns: Map<string, Promise<void>> = (store.turns ??= new Map<string, Promise<void>>());
  app.use(async (req, res, next) => {
    let k = "";
    try { const p: any = decodePaymentSignatureHeader(req.header("payment-signature") ?? ""); k = keyOf(req.path, p) ? "" : paymentName(p); } catch { /* the middleware answers it */ }
    if (!k || fault) return next();
    const before = turns.get(k) ?? Promise.resolve();
    let done!: () => void;
    const mine = new Promise<void>((ok) => { done = ok; });
    turns.set(k, mine);
    const end = res.end;
    (res as any).end = function (this: unknown, ...args: any[]) { done(); if (turns.get(k) === mine) turns.delete(k); return (end as any).apply(res, args); };
    await before;
    next();
  });
  // Before the stock middleware sees them: a HEAD delivers nothing, so a payment it carries is neither verified nor settled (R16). A payment that
  // was settled and served here is named and gets no new offer. An OPEN payment that comes again is NOT verified again: a facilitator can call one
  // that went through invalid by then, and a refusal there brings a new offer. /settle is asked again in its place: a yes serves,
  // anything else answers 409 and names the payment.
  app.use(async (req, res, next) => {
    if (req.method === "HEAD") { delete req.headers["payment-signature"]; delete req.headers["x-payment"]; }
    const sent = req.header("payment-signature");
    let p: any = null;
    try { p = sent ? decodePaymentSignatureHeader(sent) : null; } catch { /* the middleware answers it */ }
    if (!p) return next();
    let gone = false;
    const end = res.end;
    res.on("close", () => { gone = true; });
    (res as any).end = function (this: unknown, ...args: any[]) {
      const paid = spent.get(paymentName(p)), offer = offers.get(paymentName(p));
      if (offer) { offers.delete(paymentName(p)); if (!res.headersSent) res.setHeader("PAYMENT-REQUIRED", offer); }
      if (paid && !gone && res.statusCode === 200 && paid.proof === proofOf(p)) paid.delivered = true;
      return (end as any).apply(res, args);
    };
    const kept = open.get(paymentName(p));
    if (kept) {
      await server.initialize().catch(() => undefined);
      const again: any = kept.proof === proofOf(p) ? await server.settlePayment(p, kept.under).catch(() => null) : null;
      if (!again?.success) return void res.status(409).json({ error: "this payment is not final; send the same one again", payment: named(p) });
      (req as any).settledNow = again;
    } else {
      // The buyer lost an answer and signed anew under the same identifier: that would be a second charge, and no chain stops it. The payment
      // that is open is named to whoever gives the same payer (this one is neither verified nor settled, so nothing proves who sends it).
      const under = keyOf(req.path, p), earlier = fault || !under ? undefined : [...open.values()].find((o) => o.key === under);
      if (earlier) {
        return void res.status(409).json(earlier.payer !== payerOf(p) ? { error: "payment identifier already used by another payer" }
          : { error: "an earlier payment with this payment identifier is not final; send that one again, and sign no new one", payment: earlier.named });
      }
      const key = keyOf(req.path, p), paid = fault || (key && store.get(key)) ? undefined : spent.get(paymentName(p));
      if (paid?.delivered || (paid && (paid.body === null || paid.proof !== proofOf(p)))) {
        return void res.status(409).json({ error: "this payment was already settled", payment: named(p) });
      }
      if (paid) {
        res.set({ "PAYMENT-RESPONSE": encodePaymentResponseHeader(paid.settlement as any), "Cache-Control": "private, no-store" });
        return void res.json(paid.body);
      }
    }
    next();
  });
  app.use((req, res, next) => {
    const h = req.header("payment-signature");
    if (h) { try { (req as any).payment = decodePaymentSignatureHeader(h); } catch { /* the middleware answers */ } }
    // A reservation whose request ends without a settlement is dropped, so the next request with the id can pay. It ends when its answer is
    // written, not when the connection closes (since 2.2.0): a buyer who hangs up at /verify leaves the request at work, its payment may
    // still settle, and the same identifier sent again would be charged beside it.
    const end = res.end;
    (res as any).end = function (this: unknown, ...args: any[]) {
      const key = (req as any).replicaKey;
      const slot = key ? store.get(key) : undefined;
      if (slot && !slot.entry) { store.delete(key); slot.release?.(null); }
      return (end as any).apply(res, args);
    };
    next();
  });
  app.use(paymentMiddlewareFromHTTPServer(http402));
  app.get("/report", (req, res) => {
    const hit: Entry | undefined = (req as any).replicaHit;
    if (hit) {
      res.setHeader("PAYMENT-RESPONSE", encodePaymentResponseHeader(hit.settlement as any));
      return void res.json({ ...(hit.body as object ?? {}), replayed: true });
    }
    const body = { content: "report", serial: ++n };
    const now = (req as any).settledNow;
    if (now) {   // an open payment whose second settle said yes: the answer the first try made, where the record has it
      res.setHeader("PAYMENT-RESPONSE", encodePaymentResponseHeader(now));
      return void res.json(spent.get(paymentName((req as any).payment))?.body ?? body);
    }
    const key = (req as any).payment ? keyOf(req.path, (req as any).payment) : null;
    if (key) bodies.set(key, body);
    if ((req as any).payment) made.set(paymentName((req as any).payment), body);
    res.json(body);
  });
  const http = await new Promise<import("node:http").Server>((ok) => {
    const s = app.listen(opts.port ?? 0, "127.0.0.1", () => ok(s));
  });
  const base = `http://127.0.0.1:${(http.address() as AddressInfo).port}`;
  return {
    base, url: `${base}/report`,
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }),
  };
}
