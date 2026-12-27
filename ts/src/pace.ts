// Polite pacing for live targets, the TypeScript twin of src/x402conf/pacing.py. createPacedFetch returns a fetch that
// waits at least minIntervalMs between one request and the next, counted from the answer once it is there (5 s by
// default), refuses to send more
// than maxRequests in total when a cap is set (it throws RequestBudgetExceeded before anything leaves the machine),
// and logs one line per request. Loopback targets are counted and logged but not spaced. No request follows a redirect
// (XC-142): a 3xx is the answer, and its Location is kept in the record. Each record entry has the HTTP status, or the
// error when there was no answer (XC-134).
import { isIP } from "node:net";
import { fetchNoFollow } from "./nofollow.js";

export const DEFAULT_MIN_INTERVAL_MS = 5_000;

export class RequestBudgetExceeded extends Error {}

export interface PaceOptions {
  minIntervalMs?: number;
  maxRequests?: number;
  /** Where each request is logged; defaults to stderr. */
  log?: (line: string) => void;
  /** The fetch underneath; defaults to global fetch. */
  fetch?: typeof fetch;
  /** For tests: the clock and the sleep. */
  now?: () => number;
  sleep?: (ms: number) => Promise<void>;
}

export interface PacedRequest {
  n: number; at: string; method: string; url: string; waited_ms: number;
  /** XC-134: what came back: the HTTP status, or the error when there was no answer. */
  status?: number; error?: string;
  /** XC-142: where a 3xx pointed; nothing is sent there. */
  location?: string | null;
}
export type PacedFetch = typeof fetch & { requests: PacedRequest[] };

/** Whether a URL's host is this machine: localhost, ::1, or an IPv4 address in 127/8. A DNS name that merely starts
 * with "127." (127.example.net, 127.0.0.1.nip.io) resolves wherever its owner points it, so it is not loopback. WHATWG
 * URL parsing already turns numeric forms (0x7f000001, 2130706433, 127.1) into dotted IPv4. */
export function isLoopback(url: string): boolean {
  const h = new URL(url).hostname.replace(/^\[|\]$/g, "").toLowerCase();
  return h === "localhost" || h === "::1" || (isIP(h) === 4 && h.startsWith("127."));
}

/** What the record says for a request that got no HTTP answer: the error's name and message, and its cause (undici
 * puts the socket error there), cut to 200 characters. It names the failure, never a body. */
export function noAnswer(e: unknown): string {
  const err = e instanceof Error ? e : new Error(String(e));
  const cause = err.cause instanceof Error ? ` (${err.cause.message})` : "";
  return `${err.name}: ${err.message}${cause}`.slice(0, 200);
}

const left = new WeakMap<object, number>();

/** When the request of this answer left, after its wait (Date.now()); undefined when no paced fetch sent it. The pause is
 * this suite's and not the seller's, so fetch402 measures from here (XC-426). */
export const leftAt = (r: object): number | undefined => left.get(r);

export function createPacedFetch(opts: PaceOptions = {}): PacedFetch {
  const gap = opts.minIntervalMs ?? DEFAULT_MIN_INTERVAL_MS;
  if (!(gap >= 0)) throw new RangeError("--min-interval must be 0 or more seconds");
  if (opts.maxRequests !== undefined && !(opts.maxRequests >= 1)) throw new RangeError("--max-requests must be at least 1");
  const base = opts.fetch ?? fetchNoFollow;
  const now = opts.now ?? (() => Date.now());
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((ok) => setTimeout(ok, ms)));
  const log = opts.log ?? ((l: string) => process.stderr.write(l + "\n"));
  const requests: PacedRequest[] = [];
  let last: number | undefined;
  let queue: Promise<unknown> = Promise.resolve();
  const paced = (async (input: string | URL | Request, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
    // Requests are spaced one after another even when the caller starts several at once.
    const turn = queue.then(async () => {
      const n = requests.length + 1;
      if (opts.maxRequests !== undefined && n > opts.maxRequests) {
        throw new RequestBudgetExceeded(`--max-requests ${opts.maxRequests} reached; ${method} ${url} was not sent`);
      }
      let waited = 0;
      if (!isLoopback(url) && last !== undefined) {
        waited = Math.max(0, last + gap - now());
        if (waited > 0) await sleep(waited);
      }
      last = now();
      const entry: PacedRequest = { n, at: new Date().toISOString(), method, url, waited_ms: Math.round(waited) };
      requests.push(entry);
      const sig = (init?.headers as Record<string, string> | undefined)?.["PAYMENT-SIGNATURE"];
      log(`x402conf-svm: request ${n}${opts.maxRequests ? ` of at most ${opts.maxRequests}` : ""} at ${entry.at}: `
        + `${method} ${url}${sig !== undefined ? " with a malformed PAYMENT-SIGNATURE" : ""}`
        + (waited ? `, after waiting ${(waited / 1000).toFixed(1)} s` : ""));
      return entry;
    });
    queue = turn.catch(() => undefined);
    const entry = await turn;
    // XC-142: never follow a redirect. fetch would send the follow-up inside this call, uncounted, unspaced and unlogged,
    // possibly to another origin; with 'manual' the 3xx is the answer, its Location is kept, and nothing is sent to it.
    let r: Response;
    const leaves = Date.now();
    try {
      r = await base(input, { ...init, redirect: "manual" });
    } catch (e) {
      if (e && typeof e === "object") left.set(e, leaves);
      entry.error = noAnswer(e);
      throw e;
    } finally {   // the next one counts from the answer: a slow connection here and a fast one there arrive no closer
      last = now();
    }
    left.set(r, leaves);
    entry.status = r.status;
    if (r.status >= 300 && r.status < 400) entry.location = r.headers.get("location");
    return r;
  }) as PacedFetch;
  paced.requests = requests;
  return paced;
}
