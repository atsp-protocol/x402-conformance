// One paid request from its arrival to its answer (XC-405): the route GET /full-run and the tool x402_full_run both go
// through `pay` and `redeem` below, so that each rule is written once.
//
// 1. One total time, shorter than the front's (deploy/cloudflare/mcp-container/src/front.mjs, ANSWER_TIMEOUT_MS). A run
//    that reaches it is stopped and nothing is settled; no settlement starts later.
// 2. A caller who has left before the settlement is not charged.
// 3. A settlement ends settled, refused or UNKNOWN. Unknown is the default: only a plain word of the facilitator changes
//    it. It is never called failed and never answered with an offer, because the money may have moved.
// 4. One payment, one run: a payment that waits or runs is refused when it is sent again.
// 5. A caller who was charged and got no answer sends the same payment again, gets a code, and the code buys one run.
//
// With one coordinator for all containers the same promises are kept over all of them by shared-payments.ts (XC-358).
// Without one, held in this process's memory and nowhere else: a keyed hash of the payment, one word and the code once it was asked
// for, until ten minutes after the last try to settle. No payment, payer, URL or result.
import { AsyncLocalStorage } from "node:async_hooks";
import { createHmac, randomBytes } from "node:crypto";
import type { ServerResponse } from "node:http";
import { HTTPFacilitatorClient } from "@x402/core/server";

/** The front's ANSWER_TIMEOUT_MS; a test reads front.mjs and holds the two equal. */
export const FRONT_ANSWER_MS = 180_000;
/** The longest one call to the facilitator may take. */
export const FACILITATOR_TIMEOUT_MS = 15_000;
/** The SDK asks a second time by itself when the first answer is settlement_pending, so a settlement is two calls. */
export const SETTLE_CALLS = 2;
export const ANSWER_MARGIN_MS = 10_000;
/** The whole time of a paid request up to the start of its settlement, the verification and the wait included. */
export const PAID_TOTAL_MS = FRONT_ANSWER_MS - SETTLE_CALLS * FACILITATOR_TIMEOUT_MS - ANSWER_MARGIN_MS;
/** How long a payment is held after the last try to settle it. */
export const HOLD_MS = 600_000;
export const AGAIN_S = 30;
/** Where the code is sent, never in a URL: a query is written to logs. */
export const CODE_HEADER = "x402-free-run-code";
export const CODE_META = "x402-conformance/free-run-code";
export const FIELDS_META = "x402-conformance/payment-state";

/** The facilitator's words for a payment that was settled before, in @x402/evm, @x402/svm and @x402/core 2.34.0. Matched
 * whole: other reasons hold "already" or "nonce" and mean something else. */
export const SETTLED_ALREADY: ReadonlySet<string> = new Set(["duplicate_settlement", "invalid_exact_evm_nonce_already_used"]);
const PENDING = "settlement_pending";

/** What a program reads in every answer to a payment that is no run; the words beside it are for a person. */
export interface PaymentState {
  state: "not_charged" | "running" | "settled" | "unknown";
  transaction: string | null;
  retry_same_payment: boolean;
  retry_after_s: number | null;
  code: string | null;
  valid_until: string | null;
  /** The id of the run this payment belongs to, when the coordinator told it (XC-358). */
  run_id?: string;
}
export const facts = (state: PaymentState["state"], more: Partial<PaymentState> = {}): PaymentState =>
  ({ state, transaction: null, retry_same_payment: false, retry_after_s: null, code: null, valid_until: null, ...more });

export type End<R> =
  | { kind: "run"; run: R; settled: any | null; delivered: (ok: boolean) => void }
  | { kind: "offer"; error: string; fields: PaymentState }                  // nothing was charged: a new offer is right
  | { kind: "told"; status: number; error: string; fields: PaymentState }   // never with an offer
  | { kind: "gone" };                                                       // the caller left, and was not charged

/** The clock and its limits; tests shorten them. */
export interface Limits { totalMs: number; holdMs: number; now: () => number }

interface Held { word: "running" | "settled" | "unknown"; code: string | null; spent: boolean; inUse: boolean; until: number }

/** Sorted keys, so that the same payment written in another order is the same payment. */
const canonical = (v: any): string => Array.isArray(v) ? `[${v.map(canonical).join(",")}]`
  : v && typeof v === "object" ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(",")}}`
  : JSON.stringify(v) ?? "null";

/** What makes a payment itself and no other: the payer's signature, which covers all that is paid. Whatever else a copy of
 * the payment holds or leaves out, or how it is written, it is the same payment. A form that is not known counts whole. */
function signedPart(payload: any): string {
  if (typeof payload?.transaction === "string") {
    const tx = Buffer.from(payload.transaction, "base64"), n = tx[0] ?? 0;
    // Solana: the signatures come first, 64 bytes each. The fee payer's, the first, is the facilitator's to fill in.
    return `tx:${(n >= 2 && n <= 16 && tx.length > 1 + 64 * n ? tx.subarray(65, 1 + 64 * n) : tx).toString("hex")}`;
  }
  if ((payload?.authorization || payload?.permit2Authorization) && /^0x[0-9a-fA-F]{130,}$/.test(String(payload?.signature))) {
    const s = String(payload.signature).toLowerCase();
    return `sig:${s.length === 132 ? s.replace(/00$/, "1b").replace(/01$/, "1c") : s}`;   // two ways to write the last byte
  }
  return canonical(payload);
}

/** What a payment is, as text: the network and what its payer signed. Only its keyed hash is ever held or sent. */
export const paymentText = (payment: any): string => canonical([payment?.accepted?.network, signedPart(payment?.payload)]);

/** What this process holds of the payments it has seen. */
export class Payments {
  private readonly secret = randomBytes(32);
  private readonly held = new Map<string, Held>();
  readonly limits: Limits;
  constructor(limits: Partial<Limits> = {}) { this.limits = { totalMs: PAID_TOTAL_MS, holdMs: HOLD_MS, now: Date.now, ...limits }; }

  key(payment: any): string {
    return createHmac("sha256", this.secret).update(paymentText(payment)).digest("hex");
  }
  get(key: string): Held | undefined { this.sweep(); return this.held.get(key); }
  start(key: string): void { this.held.set(key, { word: "running", code: null, spent: false, inUse: false, until: Infinity }); }
  forget(key: string): void { this.held.delete(key); }
  /** Hold a settled or unknown payment for ten minutes from now, the last try to settle it. */
  end(key: string, word: "settled" | "unknown"): Held {
    const h: Held = { word, code: null, spent: false, inUse: false, until: this.limits.now() + this.limits.holdMs };
    this.held.set(key, h);
    setTimeout(() => this.sweep(), this.limits.holdMs + 1).unref();
    return h;
  }
  byCode(code: string): Held | undefined {
    this.sweep();
    for (const h of this.held.values()) if (h.code !== null && h.code === code && !h.spent) return h;
    return undefined;
  }
  private sweep(): void {
    const now = this.limits.now();
    for (const [k, h] of this.held) if (h.until <= now && !h.inUse) this.held.delete(k);
  }
  /** Everything that is held, for the test that reads it. */
  dump(): string { this.sweep(); return JSON.stringify([...this.held]); }
}

/** The signal that stops the run in whose course a request is sent; the hosted fetch (http.ts) ends its request on it. */
export const runStop = new AsyncLocalStorage<AbortSignal>();

/** What the calls of one settlement said: the SDK hides the first answer when it asks a second time. */
interface Watch { open: boolean; transaction: string | null }
const watching = new AsyncLocalStorage<Watch>();
export const txOf = (v: any): string | null => typeof v?.transaction === "string" && /^[0-9A-Za-z]{16,128}$/.test(v.transaction) ? v.transaction : null;

export class WatchedFacilitator extends HTTPFacilitatorClient {
  override async settle(payload: any, requirements: any): Promise<any> {
    const w = watching.getStore();
    try {
      const a: any = await super.settle(payload, requirements);
      if (w && a?.success !== true && a?.errorReason === PENDING) { w.open = true; w.transaction = txOf(a) ?? w.transaction; }
      return a;
    } catch (e: any) {
      if (w && !plainRefusal(e) && !SETTLED_ALREADY.has(e?.errorReason)) { w.open = true; w.transaction = txOf(e) ?? w.transaction; }
      throw e;
    }
  }
}

/** A 4xx in which the facilitator itself says why it did not settle. A 5xx is no word on the money, whatever its body. */
const plainRefusal = (e: any): boolean => e?.name === "SettleError" && e.statusCode >= 400 && e.statusCode < 500
  && typeof e.errorReason === "string" && e.errorReason !== "" && e.errorReason !== PENDING;

type Settlement = { end: "settled"; answer: any | null; ours: boolean } | { end: "refused"; reason: string } | { end: "unknown"; transaction: string | null };

/** Settle once (two calls at most) and say how it ended. `before` is true when an earlier try ended unknown: then no
 * refusal is an end, because a facilitator that settled the payment and does not remember it can refuse the second try. */
export async function settle(server: any, payment: any, reqs: any, before: boolean): Promise<Settlement> {
  const w: Watch = { open: before, transaction: null };
  let answer: any = null, reason: string | null = null, named: string | null = null;   // named: a transaction in the refusal
  try {
    answer = await watching.run(w, () => server.settlePayment(payment, reqs));
    if (answer?.success === true) return { end: "settled", answer, ours: true };
    named = txOf(answer);
    if (answer?.success === false && typeof answer.errorReason === "string" && answer.errorReason !== PENDING) reason = answer.errorReason;
  } catch (e: any) {
    named = txOf(e);
    if (plainRefusal(e) || SETTLED_ALREADY.has(e?.errorReason)) reason = e.errorReason;
  }
  if (reason !== null && SETTLED_ALREADY.has(reason)) return { end: "settled", answer: null, ours: w.open };   // ours: an earlier call of this server may have done it
  // A refusal that names a transaction is no refusal: something was sent, and it may still go through.
  if (reason !== null && !w.open && named === null) return { end: "refused", reason };
  return { end: "unknown", transaction: named ?? w.transaction };
}

/** A signal that fires when the caller of this answer goes away before it is finished. */
export function callerGone(res: ServerResponse): AbortSignal {
  const c = new AbortController();
  res.on("close", () => { if (!res.writableFinished) c.abort(new Error("the caller left")); });
  return c.signal;
}

/** Where a buyer finds a settlement that this server names no transaction for: nothing more of a payment is held (XC-432). */
export const WHERE = "To find the transaction yourself: on an EVM network look for the nonce of your own authorization at the token's contract, on "
  + "Solana for the transaction you signed";
export const words = {
  running: "a run for this payment waits or runs, and nothing more was charged: send the same payment again later",
  settled: "settled: this payment was charged and is not charged again. "
    + `Send this code instead of a payment, in the header ${CODE_HEADER} or as _meta["${CODE_META}"], for one free run of any URL. ${WHERE}`,
  settledLater: "settled: this payment was charged and is not charged again. Send the same payment again a little later for the code of its free run. " + WHERE,
  spent: "settled: this payment was charged, and its free run was taken. " + WHERE,
  elsewhere: "settled: the facilitator says that this payment was settled before. It is not charged again, and this server knows no run of it. " + WHERE,
  unknown: "the outcome of this payment is not known: do not make a second payment. Look at the transaction or at your "
    + "balance, and send the same payment again later",
  late: "not charged: the run did not end in time and was stopped",
  code: "not charged: this code is not known, was used or is too old",
};
export const iso = (ms: number) => new Date(ms).toISOString();
const running = <R>(): End<R> => ({ kind: "told", status: 409, error: words.running,
  fields: facts("running", { retry_same_payment: true, retry_after_s: AGAIN_S }) });
const elsewhere = <R>(): End<R> => ({ kind: "told", status: 409, error: words.elsewhere, fields: facts("settled") });
function unknown<R>(h: Held, transaction: string | null): End<R> {
  return { kind: "told", status: 409, error: words.unknown,
    fields: facts("unknown", { transaction, retry_same_payment: true, retry_after_s: AGAIN_S, valid_until: iso(h.until) }) };
}
/** The answer to a settled payment that is sent again: its code, made when it is first asked for. */
function withCode<R>(h: Held, transaction: string | null = null): End<R> {
  if (h.spent) return { kind: "told", status: 409, error: words.spent, fields: facts("settled", { transaction }) };
  h.code ??= randomBytes(16).toString("hex");
  return { kind: "told", status: 409, error: words.settled, fields: facts("settled", { transaction, code: h.code, valid_until: iso(h.until) }) };
}

let logError = (line: string): void => { process.stderr.write(`x402-conformance-mcp-http: ${line}\n`); };
/** Tests only: read what is logged. */
export function setErrorLogForTests(fn: typeof logError): void { logError = fn; }
/** The answer when something fails that nobody expected. The caller is told no inner words, and a buyer what to do: with a
 * payment or a code nobody can say here whether it was charged. The log gets the kind of the error and where it was thrown,
 * never its message, which can hold the address that was checked. */
export function unexpected(e: unknown, paid: boolean): PaymentState & { error: string } {
  const at = e instanceof Error ? /\/([\w.-]+\.js:\d+):\d+\)?$/m.exec(e.stack ?? "")?.[1] : undefined;
  logError(`paid route: unexpected ${e instanceof Error ? e.name : typeof e} at ${at ?? "an unknown place"}`);
  return { error: paid ? "the server failed on this request, and whether the payment was charged is not known here: do not make a second one, and send the same payment again later"
    : "the server failed on this request; nothing was charged",
    ...facts(paid ? "unknown" : "not_charged", { retry_same_payment: paid, retry_after_s: AGAIN_S }) };
}

export interface PaidCall<R> {
  payments: Payments;
  /** When the request reached this server. */
  arrived: number;
  gone: AbortSignal;
  /** The run, in the queue; it must end when the signal fires. `first` is done once it has its place, before the run. */
  run: (stop: AbortSignal, first?: () => Promise<void>) => Promise<R>;
  /** The answer when the run itself could not be made: busy, or no http URL. */
  failed: (e: unknown) => { status: number; error: string; retryAfterS: number | null };
}

export type Ran<R> = { ok: true; run: R } | { ok: false; end: End<R> };
export async function runInTime<R>(c: PaidCall<R>, totalMs = c.payments.limits.totalMs): Promise<Ran<R>> {
  const { now } = c.payments.limits;
  const left = c.arrived + totalMs - now();
  const late: Ran<R> = { ok: false, end: { kind: "told", status: 504, error: words.late, fields: facts("not_charged", { retry_same_payment: true, retry_after_s: AGAIN_S }) } };
  if (c.gone.aborted) return { ok: false, end: { kind: "gone" } };
  if (left <= 0) return late;
  const time = new AbortController();
  const timer = setTimeout(() => time.abort(new Error("the time is up")), left);
  const stop = AbortSignal.any([c.gone, time.signal]);
  try {
    const run = await runStop.run(stop, () => c.run(stop));
    await new Promise((ok) => setImmediate(ok));   // a connection that has closed says so before the money moves
    if (c.gone.aborted) return { ok: false, end: { kind: "gone" } };
    return now() >= c.arrived + totalMs ? late : { ok: true, run };
  } catch (e) {
    if (c.gone.aborted) return { ok: false, end: { kind: "gone" } };
    if (time.signal.aborted) return late;
    const f = c.failed(e);
    return { ok: false, end: { kind: "told", status: f.status, error: f.error,
      fields: facts("not_charged", { retry_same_payment: true, retry_after_s: f.retryAfterS }) } };
  } finally { clearTimeout(timer); }
}

/** Ask the facilitator whether the payment is good; the answer to it when it is not. */
export async function verify<R>(server: any, payment: any, reqs: any): Promise<End<R> | null> {
  let v: any;
  try { v = await server.verifyPayment(payment, reqs); } catch (e: any) { v = { isValid: false, invalidReason: e?.invalidReason ?? (e instanceof Error ? e.message : "verification failed") }; }
  if (v?.isValid) return null;
  return SETTLED_ALREADY.has(v?.invalidReason) ? elsewhere()
    : { kind: "offer", error: `Payment invalid: ${v?.invalidReason ?? "unknown"}`, fields: facts("not_charged") };
}

/** Answer one payment that matches an offer. */
export async function pay<R>(server: any, payment: any, reqs: any, c: PaidCall<R>): Promise<End<R>> {
  const p = c.payments, key = p.key(payment);
  const h = p.get(key);   // no await between this look and start(): two copies of one payment never both pass it
  if (h?.word === "running" || h?.inUse) return running();
  if (h?.word === "settled") return withCode(h);
  const again = h?.word === "unknown";
  p.start(key);
  let done = false;
  try {
    if (!again) {
      const invalid = await verify<R>(server, payment, reqs);
      if (invalid) return invalid;
    }
    const ran: Ran<R> | null = again ? null : await runInTime(c);
    if (ran && !ran.ok) return ran.end;
    const s = await settle(server, payment, reqs, again);
    if (s.end === "refused") return { kind: "offer", error: `Settlement failed: ${s.reason}`, fields: facts("not_charged") };
    done = true;
    if (s.end === "unknown") return unknown(p.end(key, "unknown"), s.transaction);
    if (s.answer && ran) { p.end(key, "settled"); return { kind: "run", run: ran.run, settled: s.answer, delivered: () => {} }; }
    if (!s.ours) { done = false; return elsewhere(); }
    return withCode(p.end(key, "settled"), txOf(s.answer));   // settled by this or an earlier try, and no run to give now
  } finally {
    if (!done) { if (again) p.end(key, "unknown"); else p.forget(key); }
  }
}

/** One free run for a code. The code is taken at once, given back when no run came of it, and used up when the result was
 * handed over. */
export async function redeem<R>(code: string, c: PaidCall<R>): Promise<End<R>> {
  const h = c.payments.byCode(code);
  if (!h) return { kind: "told", status: 403, error: words.code, fields: facts("not_charged") };
  if (h.inUse) return { kind: "told", status: 409, error: words.running, fields: facts("running", { retry_after_s: AGAIN_S }) };
  h.inUse = true;
  let ran: Ran<R>;
  try { ran = await runInTime(c); } catch (e) { h.inUse = false; throw e; }
  if (ran.ok) return { kind: "run", run: ran.run, settled: null, delivered: (ok) => { h.inUse = false; if (ok) h.spent = true; } };
  h.inUse = false;
  if (ran.end.kind === "told") {
    ran.end.error += "; the code is still good";
    ran.end.fields = { ...ran.end.fields, retry_same_payment: false, code: h.code, valid_until: iso(h.until) };
  }
  return ran.end;
}
