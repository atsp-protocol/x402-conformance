// Full runs wait their turn (XC-291): at most `cap` run at once in this process, the rest wait in arrival order. A surge
// waits; it is never refused for being a surge. A run that has waited longer than `maxWaitMs` is answered "busy, try
// again" and, when it was paid, is never settled, so nobody pays for a run that did not happen.
//   X402_FULL_RUN_CONCURRENCY   runs at once (default 4)
//   X402_FULL_RUN_MAX_WAIT_MS   longest wait before "busy" (default 120000)
// A wait longer than SLOW_WAIT_MS is logged: it is the sign that the container needs a larger instance (XC-313).

export class BusyError extends Error {}
export const SLOW_WAIT_MS = 10_000;

export class RunQueue {
  private running = 0;
  private waiting: Array<{ go: () => void; timer: ReturnType<typeof setTimeout> }> = [];
  /** The most runs that were ever in progress at once: the tests read it. */
  peak = 0;

  constructor(readonly cap: number, readonly maxWaitMs: number, private readonly slowMs = SLOW_WAIT_MS,
      private readonly log: (line: string) => void = (l) => { process.stderr.write(`x402-conformance-mcp-http: ${l}\n`); }) {
    if (!Number.isSafeInteger(cap) || cap < 1) throw new Error("the concurrency cap must be a whole number >= 1");
    if (!Number.isSafeInteger(maxWaitMs) || maxWaitMs < 1) throw new Error("the longest wait must be a whole number of ms");
  }

  get queued(): number { return this.waiting.length; }
  get active(): number { return this.running; }

  /** Run `f` when a slot is free; FIFO. Throws BusyError, without running `f`, after waiting maxWaitMs. A finishing
   * run hands its slot straight to the next in line, so a newcomer can never jump the queue or exceed the cap. */
  async run<T>(f: () => Promise<T>): Promise<T> {
    if (this.running < this.cap && this.waiting.length === 0) {
      this.running++;
    } else {
      const since = Date.now();
      await new Promise<void>((resolve, reject) => {
        const entry = {
          go: () => { clearTimeout(entry.timer); resolve(); },   // the slot is handed over: running is unchanged
          timer: setTimeout(() => {
            this.waiting = this.waiting.filter((w) => w !== entry);
            reject(new BusyError(`busy: waited ${this.maxWaitMs} ms for a free slot; try again`));
          }, this.maxWaitMs),
        };
        this.waiting.push(entry);
      }).finally(() => {
        const waited = Date.now() - since;
        if (waited >= this.slowMs) this.log(`slow queue: a run waited ${waited} ms for a slot`);
      });
    }
    this.peak = Math.max(this.peak, this.running);
    try {
      return await f();
    } finally {
      const next = this.waiting.shift();
      if (next) next.go(); else this.running--;
    }
  }
}

export function queueFromEnv(env: Record<string, string | undefined>): RunQueue {
  const n = (v: string | undefined, d: number) => (v === undefined || v.trim() === "" ? d : Number(v));
  return new RunQueue(n(env.X402_FULL_RUN_CONCURRENCY, 4), n(env.X402_FULL_RUN_MAX_WAIT_MS, 120_000));
}
