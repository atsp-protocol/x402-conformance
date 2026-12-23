// The request limits of the whole hosted service (XC-359): one caller's, and the service's own. The coordinator
// (coordinator.mjs) keeps the counts once, and the front asks it before a request goes to a container.
//
// A caller is counted under a keyed hash of the address, for IPv6 of its network (callerOf). The key is random, made when this object starts and held
// nowhere else, so every deploy and every restart has another one. No address is kept, stored or logged. A count lives
// for one window and is deleted when the window ends, by a timer, also when nobody asks any more.
export const WINDOW_MS = 60_000;
export const MAX_PER_WINDOW = 600;             // one caller; ts/mcp/src/http.ts has the same number, a test holds them equal
export const SERVICE_MAX_PER_WINDOW = 6_000;   // all callers together: ten callers at their limit

const hex = (buffer) => [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");

/** The caller an address belongs to: an IPv4 address is itself, also when it is written as IPv6 (::ffff:a.b.c.d), and an
 *  IPv6 address is its network, the first 64 bits, however it is written. One network has more addresses than anybody can
 *  count. What is no address stays as it is. */
export function callerOf(address) {
  if (!address.includes(":")) return address;
  let host;
  try { host = new URL(`http://[${address}]/`).hostname.slice(1, -1); } catch { return address; }   // one way to write it
  const [head, tail] = host.split("::"), left = head ? head.split(":") : [], right = tail ? tail.split(":") : [];
  const all = tail === undefined ? left : [...left, ...Array(8 - left.length - right.length).fill("0"), ...right];
  if (all.slice(0, 5).every((x) => x === "0") && all[5] === "ffff") {
    return all.slice(6).flatMap((x) => { const n = parseInt(x, 16); return [n >> 8, n & 255]; }).join(".");
  }
  return `${all.slice(0, 4).join(":")}::/64`;
}

export class Limits {
  #key = null;
  #all = null;       // { start, n }: the requests of all callers that were let through in this window
  #timer = null;
  /** `counts` is given by the test that reads what is held. */
  constructor({ now = Date.now, log = (line) => console.log(line), later = setTimeout, counts = new Map() } = {}) {
    this.now = now; this.log = log; this.later = (fn, ms) => later(fn, ms);
    this.counts = counts;   // hash -> { start, n }, the oldest window first
  }

  async #hash(caller) {
    this.#key ??= crypto.subtle.importKey("raw", crypto.getRandomValues(new Uint8Array(32)), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    return hex(await crypto.subtle.sign("HMAC", await this.#key, new TextEncoder().encode(caller)));
  }

  /** Delete every count whose window has ended, and come back when the next one ends. */
  #sweep() {
    const t = this.now();
    for (const [k, w] of this.counts) { if (t - w.start < WINDOW_MS) break; this.counts.delete(k); }
    if (this.#all && t - this.#all.start >= WINDOW_MS) this.#all = null;
    const next = Math.min(this.counts.values().next().value?.start ?? Infinity, this.#all?.start ?? Infinity);
    if (this.#timer || next === Infinity) return;
    this.#timer = this.later(() => { this.#timer = null; this.#sweep(); }, Math.max(1, next + WINDOW_MS - t));
    this.#timer?.unref?.();   // Node only: a test's process may end
  }

  /** Whether one more request of `caller` is served. A caller past its own limit takes nothing from the others: what it
   *  is refused is not counted for the service. And a full service opens no new count, so what is held stays small. */
  async count(caller) {
    const k = await this.#hash(caller);
    this.#sweep();
    const t = this.now();
    const refused = (limit, w) => ({ limited: limit, retry_after_s: Math.max(1, Math.ceil((w.start + WINDOW_MS - t) / 1000)) });
    let mine = this.counts.get(k);
    if (mine && mine.n >= MAX_PER_WINDOW) {
      if (mine.n++ === MAX_PER_WINDOW) this.log(`limited: one client passed ${MAX_PER_WINDOW} requests in a minute`);
      return refused("client", mine);
    }
    const all = this.#all ??= { start: t, n: 0 };
    if (all.n >= SERVICE_MAX_PER_WINDOW) {
      if (all.n++ === SERVICE_MAX_PER_WINDOW) this.log(`limited: the service passed ${SERVICE_MAX_PER_WINDOW} requests in a minute`);
      return refused("service", all);
    }
    all.n++;
    if (!mine) this.counts.set(k, mine = { start: t, n: 0 });
    mine.n++;
    this.#sweep();   // sets the timer for a first count
    return { limited: null };
  }
}
