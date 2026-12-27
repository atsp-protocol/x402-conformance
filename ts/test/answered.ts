// One way to wait for a server that was started as a program of its own. It ends in an answer or in words: a wait that ran out and went on in
// silence made a slow start read as "fetch failed" somewhere else.

/** The first answer of `url` that is `ready` (any answer, when nothing is said). Throws when the server has ended before it, or when nobody
 * answered so in `seconds`; `ended` gives the exit code of a program that is over, and null or undefined of one that runs. */
export async function answered(url: string, o: { ready?: (r: Response) => boolean; ended?: () => unknown; said?: () => string; seconds?: number } = {}): Promise<Response> {
  const seconds = o.seconds ?? 60, until = Date.now() + seconds * 1000;
  let last = "no connection";
  for (;;) {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(10_000) });
      if (!o.ready || o.ready(r)) return r;
      last = `HTTP ${r.status}`;
      await r.body?.cancel();
    } catch (e) { last = String((e as Error).cause ?? e); }
    const over = o.ended?.(), more = o.said?.().trim().slice(-800);
    if (over !== null && over !== undefined) throw new Error(`the server at ${url} ended with ${over} before it answered${more ? `: ${more}` : ""}`);
    if (Date.now() >= until) throw new Error(`the server at ${url} did not answer in ${seconds} s (last: ${last})${more ? `: ${more}` : ""}`);
    await new Promise((ok) => setTimeout(ok, 100));
  }
}
export const offers402 = (r: Response): boolean => r.status === 402 && r.headers.has("payment-required");
