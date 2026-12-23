// One admission for the whole hosted service (XC-357). Every container asks this one object before a run starts and tells
// it when the run has ended, so that the caps hold over all containers and whoever waits is served in arrival order.
//
// A container sends POST {op, container, cap, ...}, and the deploy's secret in a header. The words it can say:
//   ask    {id, target}      may this run start? {state: "run"} or {state: "wait"}; a waiting run asks again (POLL_MS)
//   renew  {runs: [{id, target}]}   these runs are still in progress; sent every RENEW_MS while there are any
//   end    {id}              the run has ended, or its caller gave up the wait
//   claim, keep, settling, ended, take, give   one payment, one run (XC-358, payments.mjs)
// The front sends {op: "count", caller} for a request before it routes it (XC-359, limits.mjs): {limited, retry_after_s}.
// Every answer carries the same counts for every container. Without the secret the answer is 404, as for a path that does
// not exist.
//
// All of it is held in memory and never written to the object's storage. A target host is held only while a run against
// it runs or waits; it is in no answer and in no log line. A container that dies stops renewing, and its places come back
// when its lease ends. A coordinator that restarts has forgotten everything: it learns the runs in progress from the next
// renewals, and until then (RENEW_MS at most) it may let more start than the caps allow.
import { Limits } from "./limits.mjs";
import { Payments } from "./payments.mjs";

export const TARGET_CAP = 2;       // ts/mcp/src/queue.ts has the same number; a test holds them equal
export const LEASE_MS = 30_000;    // a run in progress that nobody renews
export const RENEW_MS = 10_000;
export const POLL_MS = 1_000;
export const WAIT_LEASE_MS = 5_000;   // a waiting run that no longer asks
export const PATH = "/_coordinator";
export const SECRET_HEADER = "x-coordinator-secret";
const MOST_RUNS = 100;             // what one container may name in one renewal

const text = (v, max) => typeof v === "string" && v.length > 0 && v.length <= max;
const nothing = () => new Response("not found", { status: 404, headers: { "content-type": "text/plain" } });

async function sameSecret(a, b) {
  const [x, y] = await Promise.all([a, b].map(async (s) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))));
  let d = 0;
  for (let i = 0; i < x.length; i++) d |= x[i] ^ y[i];
  return d === 0;
}

export class Coordinator {
  #running = new Map();      // key -> { container, target, until }
  #waiting = new Map();      // key -> the same, in arrival order: a Map keeps it
  #containers = new Map();   // container -> { cap, until }
  #ended = new Map();        // key -> { until }: a word sent before the end and heard after it brings no run back
  constructor({ now = Date.now, log = (line) => console.log(line), limits = new Limits({ now, log }),
      payments = new Payments({ now }) } = {}) {
    this.now = now; this.log = log; this.limits = limits; this.payments = payments;
  }

  #sweep() {
    const t = this.now();
    for (const m of [this.#running, this.#waiting, this.#containers, this.#ended]) for (const [k, v] of m) if (v.until <= t) m.delete(k);
  }
  #count(field, value) { let n = 0; for (const r of this.#running.values()) if (r[field] === value) n++; return n; }
  #cap() { let n = 0; for (const c of this.#containers.values()) n += c.cap; return n; }

  /** Start every waiting run that may start, first come first served; a run that its target or its container holds back is
   *  passed over, and keeps its place. */
  #admit() {
    for (const [k, w] of this.#waiting) {
      if (this.#running.size >= this.#cap()) return;
      if (this.#count("target", w.target) >= TARGET_CAP) continue;
      if (this.#count("container", w.container) >= (this.#containers.get(w.container)?.cap ?? 0)) continue;
      this.#waiting.delete(k);
      this.#running.set(k, { ...w, until: this.now() + LEASE_MS });
    }
  }
  #seen(container, cap) { this.#containers.set(container, { cap, until: this.now() + LEASE_MS }); }

  counts() {
    this.#sweep();
    const cap = this.#cap();
    return { running: this.#running.size, waiting: this.#waiting.size, containers: this.#containers.size, cap,
      free: Math.max(0, cap - this.#running.size) };
  }

  ask({ container, cap, id, target }) {
    this.#sweep();
    this.#seen(container, cap);
    const k = `${container} ${id}`;
    if (!this.#running.has(k) && !this.#ended.has(k)) {
      const w = this.#waiting.get(k);
      if (w) w.until = this.now() + WAIT_LEASE_MS;   // it keeps its place in the line
      else this.#waiting.set(k, { container, target, until: this.now() + WAIT_LEASE_MS });
      this.#admit();
    }
    return { state: this.#running.has(k) ? "run" : "wait", ask_again_ms: POLL_MS, renew_ms: RENEW_MS, ...this.counts() };
  }

  renew({ container, cap, runs }) {
    this.#sweep();
    this.#seen(container, cap);
    for (const { id, target } of runs) {   // they are in progress, whatever this object remembers
      const k = `${container} ${id}`;
      if (this.#ended.has(k)) continue;
      this.#waiting.delete(k);
      this.#running.set(k, { container, target, until: this.now() + LEASE_MS });
    }
    this.#admit();
    return { state: "renewed", renew_ms: RENEW_MS, ...this.counts() };
  }

  end({ container, id }) {
    this.#sweep();
    const k = `${container} ${id}`;
    this.#running.delete(k);
    this.#waiting.delete(k);
    this.#ended.set(k, { until: this.now() + LEASE_MS });
    this.#admit();
    return { state: "ended", ...this.counts() };
  }

  /** One request of a container. `secret` is the deploy's; without it, or without the right one, there is nothing here. */
  async handle(request, secret) {
    const sent = request.headers.get(SECRET_HEADER);
    if (!text(secret, 512) || !text(sent, 512) || !(await sameSecret(sent, secret)) || request.method !== "POST") return nothing();
    let m = null;
    try { m = await request.json(); } catch { /* answered below */ }
    if (m?.op === "count" && text(m.caller, 64)) return Response.json(await this.limits.count(m.caller));
    const paid = this.payments.answer(m);
    if (paid) return Response.json(paid);
    const run = (r) => r && text(r.id, 64) && text(r.target, 253);
    const good = m && text(m.container, 64) && Number.isSafeInteger(m.cap) && m.cap >= 1 && m.cap <= 1_000
      && (m.op === "ask" ? run(m) : m.op === "end" ? text(m.id, 64)
        : m.op === "renew" && Array.isArray(m.runs) && m.runs.length <= MOST_RUNS && m.runs.every(run));
    if (!good) {
      this.log("coordinator: a request with the secret and an unknown form");   // never what it held
      return Response.json({ error: "unknown form" }, { status: 400 });
    }
    return Response.json(this[m.op](m));
  }
}
