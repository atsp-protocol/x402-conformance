// Full runs wait their turn (XC-291): at most `cap` run at once in this process, the rest wait in arrival order. A surge
// waits; it is never refused for being a surge. A run that has waited longer than `maxWaitMs` is answered "busy, try
// again" and, when it was paid, is never settled, so nobody pays for a run that did not happen.
// Of these, at most TARGET_CAP run against one target host (XC-341): the others against it wait, and a run against another
// target goes past them. A host is held here only while its runs run or wait, and is never logged.
//   X402_FULL_RUN_CONCURRENCY   runs at once (default 4)
//   X402_FULL_RUN_MAX_WAIT_MS   longest wait before "busy" (default 120000)
// A run may bring a signal that stops it (XC-405): then its place is free at once, whether it waited or ran.
// A wait longer than SLOW_WAIT_MS is logged: it is the sign that the container needs a larger instance (XC-313).

export class BusyError extends Error {}
export const SLOW_WAIT_MS = 10_000;
export const TARGET_CAP = 2;

/** The host a run is counted under: one name for one target, whatever its case, port or trailing dot. */
export const targetHost = (url: string): string => new URL(url).hostname.toLowerCase().replace(/\.$/, "");

interface Waiting { target?: string; go: () => void; timer: ReturnType<typeof setTimeout> }

const stopped = (stop: AbortSignal): Error => stop.reason instanceof Error ? stop.reason : new Error("stopped");

/** `f`, or a rejection as soon as `stop` fires; what `f` still does after that is nobody's answer. */
async function untilStopped<T>(f: () => Promise<T>, stop?: AbortSignal): Promise<T> {
  if (!stop) return f();
  let off = () => {};
  const end = new Promise<never>((_, reject) => {
    const on = () => reject(stopped(stop));
    stop.addEventListener("abort", on, { once: true });
    off = () => stop.removeEventListener("abort", on);
  });
  try { return await Promise.race([f(), end]); } finally { off(); }
}

export class RunQueue {
  private running = 0;
  private waiting: Waiting[] = [];
  private onTarget = new Map<string, number>();
  /** The most runs that were ever in progress at once: the tests read it. */
  peak = 0;

  constructor(readonly cap: number, readonly maxWaitMs: number, private readonly slowMs = SLOW_WAIT_MS,
      private readonly log: (line: string) => void = (l) => { process.stderr.write(`x402-conformance-mcp-http: ${l}\n`); }) {
    if (!Number.isSafeInteger(cap) || cap < 1) throw new Error("the concurrency cap must be a whole number >= 1");
    if (!Number.isSafeInteger(maxWaitMs) || maxWaitMs < 1) throw new Error("the longest wait must be a whole number of ms");
  }

  get queued(): number { return this.waiting.length; }
  get active(): number { return this.running; }
  /** The target hosts in memory now. */
  get targets(): string[] { return [...new Set([...this.onTarget.keys(), ...this.waiting.flatMap((w) => w.target ?? [])])]; }

  private free(target?: string): boolean {
    return this.running < this.cap && (target === undefined || (this.onTarget.get(target) ?? 0) < TARGET_CAP);
  }
  private take(target?: string): void {
    this.running++;
    if (target !== undefined) this.onTarget.set(target, (this.onTarget.get(target) ?? 0) + 1);
  }
  private give(target?: string): void {
    this.running--;
    if (target === undefined) return;
    const left = (this.onTarget.get(target) ?? 1) - 1;
    if (left) this.onTarget.set(target, left); else this.onTarget.delete(target);
  }

  /** Run `f` when a slot is free, for all and for its target; FIFO among the runs that may start. Throws BusyError,
   * without running `f`, after waiting maxWaitMs. A finishing run hands its slot straight to the next in line that may
   * start, so whoever still waits is held by its own target, and a newcomer never takes a slot one of them could use.
   * With `stop`, a wait or a run ends when it fires, and rejects with its reason. `waitMs` is what is left of the longest
   * wait when a part of it is over (XC-357). */
  async run<T>(f: () => Promise<T>, target?: string, stop?: AbortSignal, waitMs = this.maxWaitMs): Promise<T> {
    if (stop?.aborted) throw stopped(stop);
    if (this.free(target)) {
      this.take(target);
    } else {
      const since = Date.now();
      let leave = () => {};
      await new Promise<void>((resolve, reject) => {
        const entry: Waiting = {
          target,
          go: () => { clearTimeout(entry.timer); resolve(); },   // whoever calls it has taken the slot for this run
          timer: setTimeout(() => {
            this.waiting = this.waiting.filter((w) => w !== entry);
            reject(new BusyError(`busy: waited ${this.maxWaitMs} ms for a free slot; try again`));
          }, waitMs),
        };
        this.waiting.push(entry);
        if (stop) {
          const on = () => {
            clearTimeout(entry.timer);
            this.waiting = this.waiting.filter((w) => w !== entry);
            reject(stopped(stop));
          };
          stop.addEventListener("abort", on, { once: true });
          leave = () => stop.removeEventListener("abort", on);
        }
      }).finally(() => {
        leave();
        const waited = Date.now() - since;
        if (waited >= this.slowMs) this.log(`slow queue: a run waited ${waited} ms for a slot`);
      });
    }
    this.peak = Math.max(this.peak, this.running);
    try {
      return await untilStopped(f, stop);
    } finally {
      this.give(target);
      const i = this.waiting.findIndex((w) => this.free(w.target));   // one slot came free, so one run starts
      if (i >= 0) {
        const [next] = this.waiting.splice(i, 1);
        this.take(next.target);
        next.go();
      }
    }
  }
}

export function queueFromEnv(env: Record<string, string | undefined>): RunQueue {
  const n = (v: string | undefined, d: number) => (v === undefined || v.trim() === "" ? d : Number(v));
  return new RunQueue(n(env.X402_FULL_RUN_CONCURRENCY, 4), n(env.X402_FULL_RUN_MAX_WAIT_MS, 120_000));
}
