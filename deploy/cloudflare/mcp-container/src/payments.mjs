// One payment, one run, in every container alike (XC-358). The coordinator (coordinator.mjs) holds what XC-405 held in one
// container: for each payment a keyed hash, the id of its run, one word (running, settled or unknown) and the code once it
// was asked for, until ten minutes after the last try to settle. No payment, payer, URL or result ever comes here.
//
// The key of the hash is random, made when this object starts, and handed to the containers with the number of the start.
// A call that names another start is answered {state: "rehash", epoch, key} and changes nothing: so no container works
// with an old key, and every deploy and every restart has a new one.
//
// Every operation looks and sets without a pause between, so two containers never both get one payment. `by` is the
// admission's own name for one request; the id of a run is only handed back, because a caller may choose it.
export const HOLD_MS = 600_000;       // after the last try to settle; ts/mcp/src/charge.ts has the same number
export const CLAIM_MS = 30_000;       // a run that nobody renews any more: its container is gone
export const SETTLE_MS = 45_000;      // from "I settle now" to the outcome: two calls to the facilitator, 15 s each, and room

const random = () => [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, "0")).join("");

export class Payments {
  #key = random();
  #epoch = random().slice(0, 16);
  /** `held` is given by the test that reads it. */
  constructor({ now = Date.now, later = setTimeout, held = new Map() } = {}) {
    this.now = now; this.later = (fn, ms) => later(fn, ms); this.held = held;
    this.timer = null;
  }

  // hash -> { word, run, code, spent, by, busy, until }. `by` handles it until `busy`; then: a run that never came to its
  // settlement is forgotten, and one that began to settle stays unknown, because the money may have moved.
  #sweep() {
    const t = this.now();
    for (const [k, h] of this.held) {
      if (h.by && h.busy <= t) { h.by = null; if (h.word === "running") { this.held.delete(k); continue; } }
      if (!h.by && h.until <= t) this.held.delete(k);
    }
    if (this.timer || !this.held.size) return;
    let next = Infinity;
    for (const h of this.held.values()) next = Math.min(next, h.by ? h.busy : h.until);
    this.timer = this.later(() => { this.timer = null; this.#sweep(); }, Math.max(1, next - t));
    this.timer?.unref?.();   // Node only: a test's process may end
  }
  #told(state, h) { return { state, run: h.run, code: h.spent ? null : h.code, valid_for_ms: Math.max(0, h.until - this.now()) }; }
  #settled(h) {
    if (!h.spent) h.code ??= random().slice(0, 32);
    return this.#told(h.spent ? "spent" : "settled", h);
  }
  #hold(m, word) {
    const h = { word, run: m.run, code: null, spent: false, by: m.by, busy: this.now() + CLAIM_MS, until: this.now() + HOLD_MS };
    this.held.set(m.hash, h);
    return h;
  }

  /** A paid request has come. "yours": verify and run it. "again": its settlement ended unknown, settle it again, no run. */
  claim(m) {
    const h = this.held.get(m.hash);
    if (!h) return this.#told("yours", this.#hold(m, "running"));
    if (h.by === m.by) return this.#told(h.word === "unknown" ? "again" : "yours", h);   // the same call, asked twice
    if (h.word === "settled") return this.#settled(h);
    if (h.by) return this.#told("running", h);
    h.by = m.by; h.busy = this.now() + SETTLE_MS;
    return this.#told("again", h);
  }
  /** Still in progress. After a restart this is how the coordinator hears of it again. `settling`: this one had its yes, from
   *  a start before this one perhaps, and is moving the money now: it comes before a copy that has not had one. */
  keep(m) {
    const h = this.held.get(m.hash) ?? this.#hold(m, "running");
    if (m.settling === true && h.word === "running") { h.by = m.by; h.run = m.run; h.word = "unknown"; h.until = this.now() + HOLD_MS; }
    if (h.by !== m.by) return { state: "no" };
    h.busy = Math.max(h.busy, this.now() + CLAIM_MS);
    return { state: "kept" };
  }
  /** "I settle now": yes only to whoever holds the payment. From here on it is unknown until the outcome is told. */
  settling(m) {
    const h = this.held.get(m.hash) ?? this.#hold(m, "running");
    if (h.by !== m.by || h.word === "settled") return { state: "no" };
    h.word = "unknown"; h.busy = this.now() + SETTLE_MS; h.until = this.now() + HOLD_MS;
    return { state: "yes" };
  }
  /** The outcome: settled, unknown, or free (nothing was charged and the payment can be sent again). */
  ended(m) {
    const h = this.held.get(m.hash);
    if (h && h.by !== m.by) {
      // too late to be the holder, and yet a settlement is a fact: it is taken from anybody, and nothing else is
      if (m.word !== "settled") return { state: "no" };
    }
    if (m.word === "free") { this.held.delete(m.hash); return { state: "free" }; }
    // ten minutes from when the settlement was asked for, however late this word is heard
    const until = this.now() - m.ago_ms + HOLD_MS;
    if (!h && until <= this.now()) return { state: "none" };
    const x = h ?? this.#hold(m, m.word);
    if (!h || x.word !== "settled") { x.word = m.word; x.until = until; }
    if (!h || h.by === m.by) x.by = null;
    return m.code ? this.#settled(x) : this.#told(x.word, x);
  }

  /** A code buys one run. It is taken at once, by one request. */
  take(m) {
    for (const h of this.held.values()) {
      if (h.code === null || h.code !== m.code || h.spent) continue;
      if (h.by && h.by !== m.by) return this.#told("running", h);
      h.by = m.by; h.busy = this.now() + CLAIM_MS;
      return this.#told("yours", h);
    }
    return { state: "none" };
  }
  /** Still running for a code; and its end: used up when the result was handed over, given back when not. */
  give(m) {
    for (const h of this.held.values()) {
      if (h.code !== m.code || h.by !== m.by) continue;
      if (m.word === "keep") { h.busy = this.now() + CLAIM_MS; return { state: "kept" }; }
      h.by = null;
      if (m.word === "spent") h.spent = true;
      return this.#told(h.word, h);
    }
    return { state: "none" };
  }

  /** One message, or null when it has no known form. */
  answer(m) {
    const id = (v, n) => typeof v === "string" && v.length === n && /^[0-9a-f]+$/.test(v);
    if (typeof m?.by !== "string" || !/^[0-9a-f]{16} [0-9a-z]{1,24}$/.test(m.by)) return null;
    this.#sweep();
    let out = null;
    if (m.op === "take" || m.op === "give") {
      if (!id(m.code, 32) || m.op === "give" && !["keep", "spent", "back"].includes(m.word)) return null;
      out = this[m.op](m);
    } else if (["claim", "keep", "settling", "ended"].includes(m.op)) {
      if (m.epoch !== this.#epoch) return { state: "rehash", epoch: this.#epoch, key: this.#key };
      if (!id(m.hash, 64) || !id(m.run, 32) || m.op === "ended" && (!["settled", "unknown", "free"].includes(m.word) || !Number.isSafeInteger(m.ago_ms) || m.ago_ms < 0)) return null;
      out = this[m.op](m);
    }
    this.#sweep();   // sets the timer
    return out;
  }
}
