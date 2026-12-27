// A resource server that survives a crash between a successful /settle and its response (R14), on @x402/core's
// x402HTTPResourceServer with the exact scheme on Solana devnet or, with EXAMPLE_NETWORK=eip155:84532, Base Sepolia.
// It advertises the payment-identifier extension (optional) and keeps a durable idempotency record in a JSON file
// (CRASH_STORE), keyed by route and by the payment-identifier id or, without one, by the payment's own reference
// (the Solana transaction's first signature, or the EIP-3009 nonce):
//   0. it takes ONE request at a time for one payment identifier, and without an identifier for one payment (since 2.2.0): until then
//      two requests that carried the same payment identifier, each with a signed payment of its own, could pass the look into the record
//      before either had written, and both payments were settled: a buyer charged twice for one purchase. The next request waits until
//      the work of the one before it is over, also when that one's buyer has hung up: a buyer who gives up and sends again is the usual case
//   1. before /settle it writes "settling" (fsync, then rename), so a crash during /settle leaves a trace
//   2. on success it writes "settled" with the transaction and the response, then sends the response
//   3. a settled payment presented again is never settled again: with a payment id it returns the cached response (the extension's
//      "Same id, same payload: Return cached response"); without one it delivers once and then refuses with the transaction.
//      The same id with a fresh payment of the SAME payer, which /verify proves, gets the cached response too, and that payment is not
//      settled; anybody else's payment under that id gets a 409 and nothing of the response
// CRASH_FAULT shows what R14 catches:
//   memory_record        the record is a Map in memory, lost on the crash: the server settles again after a restart
//   record_after_settle  the record is written only after /settle returns: a crash during /settle loses it
//   refuse_silent        the record is durable, but a re-presented payment gets a bare 500 that names nothing
//   asks_again_silent    after the restart it asks /settle again, hears duplicate_settlement, and answers a bare 500
// One build survives a crash, so R14 passes it, and is RACY: look_then_write looks into its record, awaits /verify and only then writes, as the
// sound build did until 2.2.0: R12 and R35 fail it.
// Two builds ask /settle again after the restart, and R14 passes both (XC-451): asks_again_names answers 409 with the payment's name;
// asks_again delivers when it hears duplicate_settlement, AND IS NO MODEL (XC-458): the word says that the payment was seen, not that it was
// paid. Here the double really settled it, so R14 can't tell. docs/FIXES.md under R18 has the rule.
// AFTER A LOST ANSWER (since 2.2.0): a settlement that gave no clear yes keeps its "settling" record, over a restart too. When the same
// payment comes again it is not verified again: /settle is asked again with what it was settled under; a yes serves, and anything else, a
// "duplicate_settlement" among it, answers 409, names the payment and makes no new offer. Only "no money" as the one answer of the one
// call of a first try lets the payment go. What else ends such a payment is the chain, where this file doesn't look
// (examples/payment-record does); docs/FIXES.md, R18.
import { closeSync, fsyncSync, openSync, readFileSync, renameSync, writeSync } from "node:fs";
import { createHash } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { declarePaymentIdentifierExtension, extractPaymentIdentifier } from "@x402/extensions/payment-identifier";
import { paymentRef } from "../src/crash.js";
import { payToFor } from "./pay-to.js";
import { paymentName } from "./open-payments.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export const CRASH_FAULTS = ["memory_record", "record_after_settle", "refuse_silent", "asks_again_silent"] as const;
/** Three more builds that R14 has to pass. */
export const CRASH_SOUND = ["asks_again", "asks_again_names", "look_then_write"] as const;
export type CrashFault = "" | (typeof CRASH_FAULTS)[number] | (typeof CRASH_SOUND)[number];

interface Rec {
  state: "settling" | "settled";
  fingerprint: string;
  payment: string;          // signature or nonce
  id: string | null;        // payment-identifier id
  network: string;
  requirements?: unknown;   // what it was settled under, to ask /settle again with
  proof?: string;           // the signature that paid
  payer?: string | null;    // who paid, by the facilitator's word
  transaction?: string;
  response?: { status: number; headers: Record<string, string>; body: unknown };
  delivered?: boolean;
}

interface Store { get(k: string): Rec | undefined; put(k: string, r: Rec): void; del(k: string): void }

function memoryStore(): Store {
  const m = new Map<string, Rec>();
  return { get: (k) => m.get(k), put: (k, r) => { m.set(k, r); }, del: (k) => { m.delete(k); } };
}

/** A JSON file rewritten whole on every change: write a temp file, fsync it, rename it over the old one. */
function fileStore(path: string): Store {
  const load = (): Record<string, Rec> => { try { return JSON.parse(readFileSync(path, "utf8")); } catch { return {}; } };
  const save = (all: Record<string, Rec>) => {
    const tmp = `${path}.${process.pid}.tmp`;
    const fd = openSync(tmp, "w");
    try { writeSync(fd, JSON.stringify(all)); fsyncSync(fd); } finally { closeSync(fd); }
    renameSync(tmp, path);
  };
  return {
    get: (k) => load()[k],
    put: (k, r) => { const all = load(); all[k] = r; save(all); },
    del: (k) => { const all = load(); delete all[k]; save(all); },
  };
}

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
/** What the sound build says of a payment whose settlement gave no clear yes, at that try and at every later one. */
const NOT_FINAL = "this payment is not final; send the same one again";
/** The builds that show a fault keep the sentence they had. */
const UNKNOWN = "this payment's settlement outcome is unknown; it was not settled again. Reconcile it on chain before retrying.";

export async function startCrashServer(facilitatorUrl: string, opts: { fault?: CrashFault; store?: string; port?: number;
    network?: string } = {}): Promise<{ url: string; close(): Promise<void> }> {
  const fault = opts.fault ?? "", network = opts.network ?? DEVNET;
  if (fault !== "memory_record" && !opts.store) throw new Error("CRASH_STORE (a file path) is required");
  const store = fault === "memory_record" ? memoryStore() : fileStore(opts.store!);
  // The calls of /settle that really leave, by payment: the stock server asks a second time by itself after "pending" and hands on the
  // second answer alone, so only this count says whether a "no" was the first word about a payment.
  const settles = new Map<string, number>();
  const client = new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 });
  const counted = new Proxy(client, { get: (target, name) => name !== "settle" ? Reflect.get(target, name, target)
    : (payload: any, ...rest: any[]) => {
      const k = paymentRef(payload?.payload); settles.set(k, (settles.get(k) ?? 0) + 1);
      return (target as any).settle(payload, ...rest);
    } });
  const rs = new x402ResourceServer(counted as any);
  // Who paid, by the facilitator's word at /verify: a fresh payment under a known identifier gets the earlier answer only when it is theirs.
  const payers = new Map<string, string | null>();
  rs.onAfterVerify(async (ctx: any) => { if (ctx.result?.isValid) payers.set(paymentRef(ctx.paymentPayload?.payload), ctx.result.payer ?? null); });
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, {
    "GET /paid": { accepts: accepts as any, description: "example paid route that survives a crash",
      extensions: { "payment-identifier": declarePaymentIdentifierExtension(false) } },
  });
  // Initialise lazily and retry: a server started before its facilitator answers comes up anyway.
  let ready: Promise<void> | null = null;
  const init = () => (ready ??= app.initialize().catch((e) => { ready = null; throw e; }));
  await init().catch(() => {});
  const turns = new Map<string, Promise<void>>();   // by payment: the request that is at work on it, for the next copy to wait for
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const adapter: HTTPAdapter = {
      // R16: a HEAD has no content to deliver, so a payment it carries is neither verified nor settled: it gets the 402 of the GET.
      getHeader: (n) => { if (rq.method === "HEAD" && /^(payment-signature|x-payment)$/i.test(n)) return undefined;
        const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => (rq.method === "HEAD" ? "GET" : rq.method ?? "GET"),   // a HEAD meets the same paywall as the GET it stands for
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    // R17: a paid answer belongs to its buyer: no shared cache may keep an answer of this route, so it is said on every one.
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", "cache-control": "private, no-store", vary: "PAYMENT-SIGNATURE", ...headers });
      res.end(JSON.stringify(body ?? {}));
    };
    let turnIsOver = () => {};
    // The answer is out, or its buyer is gone. Waited for as an event, so that what else hears "finish" (the record's "delivered") has run.
    const answered = new Promise<void>((ok) => { res.once("finish", ok); res.once("close", ok); });
    try {
      try { await init(); } catch { return send(503, {}, { error: "the facilitator is not reachable yet" }); }
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      let key = "", rec: Rec | undefined, fingerprint = "", payment = "", id: string | null = null, p: any = null;
      if (paymentHeader && url.pathname === "/paid") {
        try { p = decodePaymentSignatureHeader(paymentHeader); } catch { p = null; }
        if (p) {
          payment = paymentRef(p.payload);
          try { id = extractPaymentIdentifier(p, true); } catch { id = null; }
          // The fingerprint covers what makes the paid operation unique (the extension's request binding).
          const a = p.accepted ?? {};
          fingerprint = createHash("sha256").update(JSON.stringify([a.scheme, a.network, a.asset, a.amount, a.payTo,
            rq.method, url.pathname, paymentName(p)])).digest("hex");
          key = `GET /paid|${id ? `id:${id}` : `payment:${paymentName(p)}`}`;
        }
      }
      // ONE REQUEST AT A TIME FOR ONE KEY, which is the payment identifier or, without one, the payment itself (since 2.2.0): the look
      // into the record and the write of "settling" must be one step for the requests that arrive together, and /verify is awaited
      // between them. So a request takes its turn before it looks: the first writes its record, and each later one finds that record
      // and answers from it. Without the turn two requests with one payment identifier, each with a signed payment of its own, passed
      // the look before either had written, and both payments were settled: a buyer charged twice for one purchase. The builds that
      // show a fault take no turn.
      // The turn is over when the WORK is over (the last lines of this handler), not when the connection closes: a buyer who hangs up at
      // /verify leaves this request at work, and the same identifier sent again would pass the look beside it.
      if (key && fault === "") {
        const before = turns.get(key) ?? Promise.resolve();
        let done!: () => void;
        const mine = new Promise<void>((ok) => { done = ok; });
        turns.set(key, mine);
        turnIsOver = () => { done(); if (turns.get(key) === mine) turns.delete(key); };
        await before;
      }
      if (key) rec = store.get(key);
      const askAgain = fault.startsWith("asks_again") && rec?.state === "settling" && rec.fingerprint === fingerprint;
      if (rec && !askAgain) {
        if (rec.fingerprint !== fingerprint) {
          // A buyer who gave up before the answer came and signed anew (R20a). /verify says whose the fresh payment is; it is never settled.
          const theirs: any = fault === "" && id && rec.payer && rec.requirements ? await rs.verifyPayment(p, rec.requirements as any).catch(() => null) : null;
          if (theirs?.isValid && String(theirs.payer ?? "").toLowerCase() === rec.payer!.toLowerCase()) {
            if (rec.state === "settled") return send(rec.response!.status, rec.response!.headers, rec.response!.body);
            return send(409, {}, { error: NOT_FINAL, payment: rec.payment, paymentId: rec.id, network: rec.network });
          }
          return send(409, {}, { error: "payment identifier already used for a different payment" });
        }
        if (fault === "refuse_silent") return send(500, {}, { error: "internal error" });
        if (rec.state === "settling") {
          if (fault !== "") return send(409, {}, { error: UNKNOWN, payment: rec.payment, paymentId: rec.id, network: rec.network });
          const again: any = rec.proof === proofOf(p) ? await rs.settlePayment(p, rec.requirements as any).catch(() => null) : null;
          if (!again?.success) return send(409, {}, { error: NOT_FINAL, payment: rec.payment, paymentId: rec.id, network: rec.network });
          rec = { ...rec, state: "settled", transaction: again.transaction, payer: rec.payer ?? again.payer ?? null, delivered: false,
            response: { status: 200, headers: { "PAYMENT-RESPONSE": encodePaymentResponseHeader(again) }, body: { content: "paid content" } } };
        }
        if (rec.id || (!rec.delivered && (!rec.proof || rec.proof === proofOf(p)))) {
          store.put(key, { ...rec, delivered: true });
          return send(rec.response!.status, rec.response!.headers, rec.response!.body);
        }
        return send(409, {}, { error: "this payment was already settled and its response delivered",
          transaction: rec.transaction, network: rec.network, payment: rec.payment });
      }
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send(200, {}, { free: true });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      const settling: Rec = { state: "settling", fingerprint, payment, id, network: r.paymentRequirements.network,
        requirements: r.paymentRequirements, proof: proofOf(p), payer: payers.get(payment) ?? null };
      payers.delete(payment);
      if (key && fault !== "record_after_settle") store.put(key, settling);
      let s;
      const before = settles.get(payment) ?? 0;
      try {
        s = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions);
      } catch {
        // The outcome is unknown: the "settling" record stays, so this payment is never settled again blindly. The sound build says it
        // in the words of every later try; the builds that show a fault keep theirs.
        return send(502, {}, { error: fault === "" ? NOT_FINAL : "settlement outcome unknown; reconcile before retrying", payment, paymentId: id });
      }
      if (!s.success && askAgain && (s as any).errorReason === "duplicate_settlement") {
        // no model: with this double the first settlement went through, and out there the word doesn't prove it
        if (fault === "asks_again_silent") return send(500, {}, { error: "internal error" });
        if (fault === "asks_again_names") return send(409, {}, { error: "this payment was already settled", payment, paymentId: id });
        const owed = { status: 200, headers: {}, body: { content: "paid content" } };
        store.put(key, { ...settling, state: "settled", response: owed, delivered: true });
        return send(owed.status, owed.headers, owed.body);
      }
      if (!s.success) {
        // The record goes only when nobody was charged: "no money" as the ONE answer of the ONE call this request made, for a payment
        // this server never asked about before. Any other word says nothing about the money, a lost answer among them (the SDK gives
        // it as a failure with the error's text): the record stays "settling", so the same payment is named when it comes again and
        // gets no new offer. A buyer who followed one would pay twice.
        if (fault !== "") {   // the builds that show a fault, and the two that ask again, answer as they always did
          if (key && (s as any).errorReason !== "settlement_pending") store.del(key);
          return send(s.response.status, s.response.headers, s.response.body);
        }
        const made = (settles.get(payment) ?? 0) - before;
        const free = NOBODY_CHARGED.test((s as any).errorReason ?? "") && made === 1;
        if (key && free) store.del(key);
        if (free) {   // nobody was charged: the answer carries the offer of an unpaid request
          const bare: HTTPAdapter = { ...adapter, getHeader: (n) => (/^(payment-signature|x-payment)$/i.test(n) ? undefined : adapter.getHeader(n)) };
          const fresh = await app.processHTTPRequest({ adapter: bare, path: url.pathname, method: bare.getMethod(), paymentHeader: undefined });
          const error = `${(s as any).errorReason}: nobody was charged; sign a new payment when you can pay`;
          if (fresh.type === "payment-error") return send(fresh.response.status, fresh.response.headers, { ...(fresh.response.body as object ?? {}), error, payment });
        }
        return send(s.response.status, s.response.headers, free
          ? { ...(s.response.body as object ?? {}), error: `${(s as any).errorReason}: nobody was charged; sign a new payment when you can pay`, payment }
          : { ...(s.response.body as object ?? {}), error: NOT_FINAL, payment, paymentId: id });
      }
      const body = { content: "paid content" };
      const done: Rec = { ...settling, state: "settled", transaction: s.transaction,
        response: { status: 200, headers: s.headers, body }, delivered: false };
      if (key) store.put(key, done);
      res.on("finish", () => { if (key && !id) { try { store.put(key, { ...done, delivered: true }); } catch { /* best effort */ } } });
      return send(200, s.headers, body);
    } catch (e) {
      console.error(e);   // for the shop's own log: what went wrong inside is no word for a buyer
      send(500, {}, { error: "internal error" });
    } finally {
      // The answer is out, or nobody is there to take it; the record says so by now (the "finish" above): the next request may look.
      await answered;
      turnIsOver();
    }
  });
  await new Promise<void>((ok) => server.listen(opts.port ?? 0, "127.0.0.1", ok));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
if (isMain && process.env.X402_FACILITATOR_URL) {
  startCrashServer(process.env.X402_FACILITATOR_URL, { fault: (process.env.CRASH_FAULT ?? "") as CrashFault,
    store: process.env.CRASH_STORE, port: Number(process.env.PORT ?? 4030), network: process.env.EXAMPLE_NETWORK ?? DEVNET })
    .then((s) => console.log(JSON.stringify({ listening: s.url })));
} else if (isMain) {
  console.error("crash-server: X402_FACILITATOR_URL is not set, so there is no payment service to ask. Set it, or let x402conf-svm probe --start run this server: it sets it.");
  process.exitCode = 1;
}
