// A paid request when all containers share one coordinator (XC-358). charge.ts keeps XC-405's promises inside one
// container; here the same promises hold over all of them, because the coordinator in the front Worker
// (deploy/cloudflare/mcp-container/src/payments.mjs) holds what charge.ts holds in memory.
//
// The order, and why:
// 1. claim: one payment is given to one request. A copy is refused with the id of the run it belongs to, unverified.
// 2. The run takes its place in the queue BEFORE the payment is verified: a request that cannot start before its deadline
//    has asked the facilitator nothing.
// 3. "I settle now": no money moves without a yes. From the yes on the payment counts as unknown, so a container that dies
//    while it settles leaves a payment that is settled again and never run again.
// 4. The outcome is told, and told again until it is heard.
// When the coordinator does not answer, a paid request is refused: no paid run starts on one container's own word.
import { createHmac } from "node:crypto";
import type { Admission } from "./admission.js";
import { AGAIN_S, HOLD_MS, facts, iso, paymentText, runInTime, settle, txOf, verify, words, type End, type PaidCall, type PaymentState } from "./charge.js";
import { BusyError } from "./queue.js";
import { requestId, requestIds } from "./refusal.js";

/** What the offer's own time must still hold when the run ends: the longest settlement (two calls of 15 s) and the answer. */
export const SETTLE_MARGIN_S = 40;
/** How often the coordinator is told that a paid run is still in progress; it forgets one it has not heard of for 30 s. */
export const KEEP_MS = 10_000;
/** The same while the money moves: a coordinator that starts anew just then must hear of it before a copy may settle. */
export const KEEP_SETTLING_MS = 2_000;
const TELL_AGAIN_MS = 5_000;
const OUT = "busy: paid runs are not taken while the service's one queue does not answer; try again";
/** This request moved no money, and more is not known: the payment may have been charged by an earlier one. */
const NOT_KNOWN = "this request charged nothing; whether this payment was charged before is not known here: do not make a second one, "
  + "and send the same payment again later";

interface Told { state: string; run: string; code: string | null; valid_for_ms: number }

/** One paid request as the coordinator knows it. */
class Claim {
  private timer: ReturnType<typeof setInterval> | null = null;
  private last: Promise<unknown> = Promise.resolve();   // a "keep" under way: nothing may come after the end
  constructor(private readonly shared: SharedPayments, readonly by: string, readonly run: string, private text: string,
    private readonly now: () => number) {}
  say(op: string, more: object = {}): Promise<Told> { return this.shared.say(op, this.by, { run: this.run, ...more }, this.text); }
  keep(settling = false): void {
    this.rest();
    this.timer = setInterval(() => { this.last = this.say("keep", { settling }).catch(() => {}); },
      settling ? this.shared.keepSettlingMs : this.shared.keepMs);
    this.timer.unref();
  }
  rest(): void { if (this.timer) clearInterval(this.timer); this.timer = null; }
  /** Tell how it ended. `must`: when nobody hears it, again and again, and the caller is not kept waiting for that. The
   * rest needs no second telling: a run nobody renews is forgotten, and a settlement nobody reports on is unknown. */
  async end(word: "settled" | "unknown" | "free", must: boolean, askedAt: number, code = false): Promise<Told | null> {
    this.rest();
    await this.last;
    // How long ago the settlement was asked for goes with the word: the ten minutes are counted from there, not from when
    // the word is heard.
    const say = () => ({ word, code, ago_ms: Math.max(0, this.now() - askedAt) });
    try { return await this.say("ended", say()); } catch { if (!must) return null; }
    // Only the hash is kept for the telling again, never the payment. A coordinator that has started anew has forgotten
    // the payment, and hears no more of it.
    const fixed = { by: this.by, run: this.run, ...this.shared.under(this.text) };
    this.text = "";
    this.shared.again(() => this.shared.call("ended", { ...fixed, ...say() }), askedAt, this.now);
    return null;
  }
}

export class SharedPayments {
  private epoch = "";
  private key = "";
  private n = 0;
  constructor(private readonly admission: Admission, readonly keepMs = KEEP_MS, private readonly tellAgainMs = TELL_AGAIN_MS,
    readonly keepSettlingMs = KEEP_SETTLING_MS) {}

  /** The payment under the coordinator's key of today: what is sent and held in place of the payment. */
  hash(text: string): string { return this.key ? createHmac("sha256", this.key).update(text).digest("hex") : ""; }   // nothing before there is a key
  by(): string { return `${this.admission.container} ${(++this.n).toString(36)}`; }

  /** A payment as it is sent: its hash, and the start of the coordinator that the key belongs to. */
  under(text: string): { epoch: string; hash: string } { return { epoch: this.epoch, hash: this.hash(text) }; }
  call(op: string, body: object): Promise<any> { return this.admission.call({ op, ...body }); }

  /** One word to the coordinator, a second time when no answer came: every word may be said twice. An answer that names
   * another start of it brings the new key, and the word is said again under that. */
  async say(op: string, by: string, more: object, text?: string): Promise<Told> {
    let lost = 0;
    for (let round = 0; round < 5; round++) {
      let a: any;
      try { a = await this.call(op, { by, ...more, ...(text === undefined ? {} : this.under(text)) }); } catch (e) {
        if (++lost > 1) throw e;
        continue;
      }
      if (a?.state === "rehash" && typeof a.epoch === "string" && /^[0-9a-f]{64}$/.test(a.key)) { this.epoch = a.epoch; this.key = a.key; continue; }
      if (typeof a?.state !== "string") throw new Error("an unknown answer");
      return a as Told;
    }
    throw new Error("the coordinator starts again and again");
  }

  /** Say it until it is heard, and no longer than ten minutes from `since`. */
  again(word: () => Promise<unknown>, since: number, now: () => number): void {
    setTimeout(() => {
      if (now() >= since + HOLD_MS) return;
      word().catch(() => this.again(word, since, now));
    }, this.tellAgainMs).unref();
  }
  claim(payment: any, now: () => number): Claim {
    return new Claim(this, this.by(), requestIds.getStore() ?? requestId(), paymentText(payment), now);
  }
}

const told = <R>(status: number, error: string, fields: PaymentState): End<R> => ({ kind: "told", status, error, fields });
/** The answer to a copy: what became of the payment, with the id of its run. */
function copy<R>(a: Told, now: number, transaction: string | null = null): End<R> {
  const more = { run_id: a.run, transaction };
  if (a.state === "running") return told(409, words.running, facts("running", { ...more, retry_same_payment: true, retry_after_s: AGAIN_S }));
  if (a.state === "spent") return told(409, words.spent, facts("settled", more));
  return told(409, words.settled, facts("settled", { ...more, code: a.code, valid_until: iso(now + a.valid_for_ms) }));
}

export async function payShared<R>(server: any, payment: any, reqs: any, c: PaidCall<R>, shared: SharedPayments): Promise<End<R>> {
  const { now } = c.payments.limits;
  const own = Number(reqs?.maxTimeoutSeconds) * 1000 - SETTLE_MARGIN_S * 1000;
  const totalMs = Math.min(c.payments.limits.totalMs, Number.isFinite(own) ? own : Infinity), deadline = c.arrived + totalMs;
  const refused = (why: string): End<R> => {
    const f = c.failed(new BusyError(why));
    return told(f.status, f.error, facts("not_charged", { retry_same_payment: true, retry_after_s: f.retryAfterS }));
  };
  const notKnown = (): End<R> => told(c.failed(new BusyError("")).status, `busy: ${NOT_KNOWN}`, facts("unknown", { retry_same_payment: true, retry_after_s: AGAIN_S }));
  const claim = shared.claim(payment, now);
  let got: Told;
  try { got = await claim.say("claim"); } catch { return notKnown(); }   // if it was heard after all, it is forgotten in half a minute
  if (got.state !== "yours" && got.state !== "again") return copy(got, now());
  const again = got.state === "again", run_id = got.run;
  let word: "settled" | "unknown" | "free" | null = again ? "unknown" : "free";   // how it ends when nothing below says otherwise
  let askedAt = now();   // when the settlement was last asked for
  let asked = false;   // whether "I settle now" may have been heard: then the end must be, too
  claim.keep();
  try {
    let run: { run: R } | null = null;
    if (!again) {
      let started = false;
      let invalid: End<R> | null = null;
      const ran = await runInTime({ ...c, run: (stop) => c.run(stop, async () => {
        started = true;
        invalid = await verify<R>(server, payment, reqs);
        if (invalid) throw new Error("the payment is not valid");
      }) }, totalMs);
      if (invalid) return invalid;
      // its latest start has passed while it waited: busy, as for every other run that found no place
      if (!ran.ok) return !started && ran.end.kind === "told" && ran.end.status === 504 ? refused("busy: no place came free before the deadline of this payment; try again") : ran.end;
      run = ran;
    }
    asked = true;
    const yes = await claim.say("settling").catch(() => null);
    if (yes?.state !== "yes") return notKnown();   // another request may have the payment, or have had it
    if (!again && c.gone.aborted) return { kind: "gone" };
    if (!again && now() >= deadline) return told(504, words.late, facts("not_charged", { retry_same_payment: true, retry_after_s: AGAIN_S }));
    word = "unknown";   // from here on, whatever happens, the money may have moved
    askedAt = now();
    claim.keep(true);
    const s = await settle(server, payment, reqs, again);
    if (s.end === "refused") { word = "free"; return { kind: "offer", error: `Settlement failed: ${s.reason}`, fields: facts("not_charged") }; }
    if (s.end === "unknown") {
      return told(409, words.unknown, facts("unknown", { run_id, transaction: s.transaction, retry_same_payment: true, retry_after_s: AGAIN_S,
        valid_until: iso(askedAt + c.payments.limits.holdMs) }));
    }
    if (!s.ours) { word = "free"; return told(409, words.elsewhere, facts("settled")); }
    word = null;
    if (s.answer && run) { await claim.end("settled", true, askedAt); return { kind: "run", run: run.run, settled: s.answer, delivered: () => {} }; }
    const a = await claim.end("settled", true, askedAt, true);   // settled by this or an earlier try, and no run to give now: its code
    return a?.code ? copy({ ...a, state: "settled" }, now(), txOf(s.answer))
      : told(409, words.settledLater, facts("settled", { run_id, transaction: txOf(s.answer), retry_same_payment: true, retry_after_s: AGAIN_S }));
  } finally {
    if (word) await claim.end(word, asked && word === "free", askedAt); else claim.rest();
  }
}

/** One free run for a code that any container gave. */
export async function redeemShared<R>(code: string, c: PaidCall<R>, shared: SharedPayments): Promise<End<R>> {
  const by = shared.by(), { now } = c.payments.limits;
  const busy = (): End<R> => { const f = c.failed(new BusyError(OUT)); return told(f.status, f.error, facts("not_charged", { retry_after_s: f.retryAfterS })); };
  if (!/^[0-9a-f]{32}$/.test(code)) return told(403, words.code, facts("not_charged"));
  const give = (word: string) => shared.say("give", by, { code, word });
  let got: Told;
  try { got = await shared.say("take", by, { code }); } catch { return busy(); }   // taken after all, it comes back in half a minute
  if (got.state === "running") return told(409, words.running, facts("running", { retry_after_s: AGAIN_S, run_id: got.run }));
  if (got.state !== "yours") return told(403, words.code, facts("not_charged"));
  const until = now() + got.valid_for_ms, timer = setInterval(() => { void give("keep").catch(() => {}); }, shared.keepMs);
  timer.unref();
  // a code is told of no longer than it is good for: its ten minutes began with the settlement
  const end = (word: "spent" | "back") => { clearInterval(timer); return give(word).catch(() => { if (word === "spent") shared.again(() => give(word), until - HOLD_MS, now); return null; }); };
  let ran: Awaited<ReturnType<typeof runInTime<R>>>;
  try { ran = await runInTime(c); } catch (e) { await end("back"); throw e; }
  if (ran.ok) return { kind: "run", run: ran.run, settled: null, delivered: (ok) => { void end(ok ? "spent" : "back"); } };
  await end("back");
  if (ran.end.kind === "told") {
    ran.end.error += "; the code is still good";
    ran.end.fields = { ...ran.end.fields, retry_same_payment: false, code, valid_until: iso(until) };
  }
  return ran.end;
}
