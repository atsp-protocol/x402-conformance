// The container's side of the one admission for the whole service (XC-357): it asks the coordinator in the front Worker
// (deploy/cloudflare/mcp-container/src/coordinator.mjs) before a run starts, renews the runs in progress and says when one
// has ended. The container's own queue (queue.ts) stays behind it: a run takes its place there too, so when the
// coordinator cannot be reached that queue decides alone, as before, and the service never runs more than it did.
//
// The front Worker sets both at the container's start; without them the own queue decides alone:
// A secret without an address, or with a wrong one, stops the start: which rule holds is decided once and never changes in silence.
//   X402_COORDINATOR_URL      the coordinator's address
//   X402_COORDINATOR_SECRET   the deploy's secret; it is sent to that address and nowhere else, and never logged
import { randomBytes } from "node:crypto";
import { runStop } from "./charge.js";
import { BusyError, type RunQueue } from "./queue.js";

const SECRET_HEADER = "x-coordinator-secret";
/** How long one call to the coordinator may take before the own queue decides. */
export const CALL_MS = 2_000;
/** After a call that failed the coordinator is left alone for so long, so that its outage costs no run its two seconds. */
export const REST_MS = 10_000;

const sleep = (ms: number, stop?: AbortSignal) => new Promise<void>((ok) => {
  const done = () => { clearTimeout(t); stop?.removeEventListener("abort", done); ok(); };
  const t = setTimeout(done, ms);
  stop?.addEventListener("abort", done, { once: true });
});
const reason = (stop: AbortSignal): Error => stop.reason instanceof Error ? stop.reason : new Error("stopped");

export interface AdmissionOptions {
  url: string;
  secret: string;
  callMs?: number;
  restMs?: number;
  log?: (line: string) => void;
}

export class Admission {
  readonly container = randomBytes(8).toString("hex");
  private readonly runs = new Map<string, string>();   // id -> target, while they are in progress
  private timer: ReturnType<typeof setTimeout> | null = null;
  private restUntil = 0;
  private renewMs = 10_000;
  private n = 0;
  constructor(private readonly o: AdmissionOptions) {}

  private log(line: string): void {
    (this.o.log ?? ((l) => { process.stderr.write(`${l}\n`); }))(line);
  }

  /** One call, outside the run that caused it: a run that is stopped must still be able to say that it has ended. */
  call(body: object): Promise<any> {
    return runStop.exit(async () => {
      const r = await fetch(this.o.url, { method: "POST", redirect: "manual", signal: AbortSignal.timeout(this.o.callMs ?? CALL_MS),
        headers: { "content-type": "application/json", [SECRET_HEADER]: this.o.secret }, body: JSON.stringify({ container: this.container, ...body }) });
      if (r.status !== 200) throw new Error(`it answered ${r.status}`);
      return r.json();
    });
  }
  /** The coordinator is out of reach: say it once for each rest, with no address, no target and no secret. */
  private out(e: unknown): void {
    const now = Date.now();
    if (now >= this.restUntil) this.log(`coordinator: out of reach, this container's own queue decides (${e instanceof Error ? e.name === "TimeoutError" ? "no answer in time" : e.message.slice(0, 60) : "no answer"})`);
    this.restUntil = now + (this.o.restMs ?? REST_MS);
  }

  private renewLater(cap: number): void {
    if (this.timer || !this.runs.size) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.call({ op: "renew", cap, runs: [...this.runs].map(([id, target]) => ({ id, target })) })
        .then((a) => { if (Number.isSafeInteger(a?.renew_ms) && a.renew_ms >= 10) this.renewMs = a.renew_ms; }, (e) => this.out(e))
        .finally(() => this.renewLater(cap));
    }, this.renewMs);
    this.timer.unref();
  }

  /** Run `f` when the service has a place for it, then when the own queue has one; BusyError after the queue's longest wait,
   * both waits together. A `strict` run, a paid one, does not start on the own queue's word alone (XC-358): it asks also
   * while the coordinator is left alone, and without an answer it is busy. */
  async run<T>(queue: RunQueue, f: () => Promise<T>, target: string, stop?: AbortSignal, strict = false): Promise<T> {
    const since = Date.now(), id = String(++this.n), cap = queue.cap;
    const left = () => queue.maxWaitMs - (Date.now() - since);
    let asked = false;
    const end = () => { if (asked && Date.now() >= this.restUntil) void this.call({ op: "end", cap, id }).catch(() => {}); };   // a lost word ends with the lease
    if (strict || Date.now() >= this.restUntil) {
      try {
        for (;;) {
          if (stop?.aborted) throw reason(stop);
          asked = true;
          const a = await this.call({ op: "ask", cap, id, target });
          if (a?.state === "run" || a?.state === "wait") this.restUntil = 0;   // it is back: it is told the end of this run, too
          if (Number.isSafeInteger(a?.renew_ms) && a.renew_ms >= 10) this.renewMs = a.renew_ms;
          if (a?.state === "run") {
            // The place is this run's from now on, also while the own queue still holds it back: a place that nobody renews
            // is given to somebody else, and then both would run.
            this.runs.set(id, target);
            this.renewLater(cap);
            break;
          }
          if (a?.state !== "wait") throw new Error("an unknown answer");
          if (left() <= 0) throw new BusyError(`busy: waited ${queue.maxWaitMs} ms for a free slot; try again`);
          await sleep(Math.min(left(), Number.isSafeInteger(a.ask_again_ms) ? Math.max(5, a.ask_again_ms) : 1_000), stop);
        }
      } catch (e) {
        if (e instanceof BusyError || stop?.aborted) { end(); throw stop?.aborted ? reason(stop) : e; }
        this.out(e);
        if (strict) throw new BusyError("busy: paid runs are not taken while the service's one queue does not answer; try again");
      }
    }
    // Told to the coordinator from here on, also when it was out of reach at the start: it learns the run when it is back.
    try {
      return await queue.run(async () => {
        this.runs.set(id, target);
        asked = true;
        this.renewLater(cap);
        return f();
      }, target, stop, Math.max(1, left()));
    } finally {
      this.runs.delete(id);
      if (!this.runs.size && this.timer) { clearTimeout(this.timer); this.timer = null; }
      end();
    }
  }
}

export function admissionFromEnv(env: Record<string, string | undefined>): Admission | null {
  const url = (env.X402_COORDINATOR_URL ?? "").trim(), secret = env.X402_COORDINATOR_SECRET ?? "";
  if (secret && !url) throw new Error("X402_COORDINATOR_SECRET is set and X402_COORDINATOR_URL is not: the front Worker needs MCP_BASE");
  if (!url || !secret) return null;
  const u = new URL(url);
  if (u.protocol !== "https:" && !(u.protocol === "http:" && ["127.0.0.1", "localhost"].includes(u.hostname))) throw new Error("X402_COORDINATOR_URL must be an https URL");
  return new Admission({ url, secret });
}
