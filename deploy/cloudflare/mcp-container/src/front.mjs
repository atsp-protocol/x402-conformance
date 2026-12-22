// The front Worker's request logic, kept out of the Durable Object so it can be tested in plain Node.
//
// The front answers /healthz itself, without touching the container, and every other request is forwarded to the
// container behind a bounded wait: a caller who meets a cold container is held until the server inside answers its
// health check, and a container that does not start or fails becomes a 503 with Retry-After, never an uncaught throw
// (Cloudflare turns one into error 1101).
export const START_TIMEOUT_MS = 30_000;
// Longer than the longest wait in the container's queue (120 s, ts/mcp/src/queue.ts) and the run after it: a caller
// that waits its turn is answered, not cut off here (XC-313).
export const ANSWER_TIMEOUT_MS = 180_000;
// The containers requests are spread over: wrangler.jsonc's max_instances. Requests go to the first one, and to the
// next for every PER_INSTANCE already in progress, so a quiet hour runs one container and a surge runs up to POOL.
export const POOL = 10;
export const PER_INSTANCE = 8;
export const RETRY_AFTER_S = 5;
export const PORT = 8080;
// XC-356: "running" is not "listening": the server inside opens its port seconds after the container runs. Until it has
// answered GET /healthz it is asked, no more often than this, and the caller's request is held.
export const READY_ASK_MS = 250;
const READY_ANSWER_MS = 2_000;   // one readiness ask that hangs is given up after this, and the next one is made
const START_AGAIN_MS = 1_000;    // a container that dies while it starts is started again, no more often than this
export const START_HEADER = "x-container-start-ms";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** A 503 an MCP client can retry, with the reason in the body. */
export function unavailable(message) {
  return new Response(JSON.stringify({ error: message }), {
    status: 503,
    headers: { "content-type": "application/json", "retry-after": String(RETRY_AFTER_S) },
  });
}

async function withDeadline(promise, ms, message) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), ms);
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

// What this copy of the Worker knows of a container, kept under the Durable Object that owns it: whether its server has
// answered since the last start (ready), the one wait for a start that is going on, shared by every caller (waiting),
// whether that wait met a server that was not ready (cold), and the times of the last start and the last ask.
const known = new WeakMap();

/** One wait: start the container if it is not running, and ask its server for /healthz until it answers 200. False at
 *  `end`, which no later caller moves, and false as soon as the container has stopped: whoever still has time then
 *  begins another wait, which starts it again. A start that throws is thrown to every caller who waits. */
async function becomeReady(container, state, end, env) {
  const pause = (until) => sleep(Math.max(1, Math.min(until, end) - Date.now()));
  if (!container.running) {
    state.cold = true;
    while (Date.now() < Math.min(state.started + START_AGAIN_MS, end)) await pause(state.started + START_AGAIN_MS);
    if (Date.now() >= end) return false;
    state.started = Date.now();
    await container.start({ env: { TRUST_PROXY: "cloudflare", ...env }, enableInternet: true });
  }
  let ran = false;
  while (Date.now() < end) {
    if (Date.now() < state.asked + READY_ASK_MS) { await pause(state.asked + READY_ASK_MS); continue; }
    state.asked = Date.now();
    if (!container.running) { if (ran) return false; continue; }
    ran = true;
    try {
      const answer = await withDeadline(container.getTcpPort(PORT).fetch(new Request("http://container/healthz")),
        Math.min(READY_ANSWER_MS, end - state.asked), "no answer to the readiness ask");
      if (answer.status === 200) return true;
    } catch { /* not listening yet: asked again */ }
    state.cold = true;
  }
  return false;
}

/** Whether the container's server is ready before `until`, and whether this caller was held for a start. */
async function ready(container, key, until, env) {
  let state = known.get(key);
  if (!state) known.set(key, state = { ready: false, waiting: null, cold: false, started: 0, asked: 0 });
  let held = false, timer;
  const late = new Promise((resolve) => { timer = setTimeout(resolve, Math.max(0, until - Date.now()), false); });
  try {
    do {
      if (!container.running) state.ready = false;
      if (state.ready) return { ok: true, held };
      if (!state.waiting) {
        // A new copy of the Worker does not know that a container has long been ready: its first ask is answered at
        // once, and that is no start (cold stays false).
        state.cold = false;
        state.waiting = becomeReady(container, state, until, env).then((ok) => (state.ready = ok))
          .finally(() => { state.waiting = null; });
        state.waiting.catch(() => {});   // every caller may have left by the time a start fails
      }
      const ok = await Promise.race([state.waiting, late]);
      held ||= state.cold;
      if (ok) return { ok, held };
    } while (Date.now() < until);
    return { ok: false, held };
  } finally {
    clearTimeout(timer);
  }
}

/** Forward one request to the container, once and bounded, and never throw: every failure is a 503 with Retry-After.
 *  The request to the container ends when this gives up or when the caller leaves, so that the server inside sees it
 *  and charges nobody for an answer that nobody gets (XC-405). */
export async function containerFetch(request, container, { startTimeoutMs = START_TIMEOUT_MS,
    answerTimeoutMs = ANSWER_TIMEOUT_MS, env = {}, key = container } = {}) {
  const arrived = Date.now();
  const givenUp = new AbortController();
  try {
    const { ok, held } = await ready(container, key, arrived + startTimeoutMs, env);
    if (!ok) return unavailable("the MCP container did not start in time");
    const waited = Date.now() - arrived;
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(new Request(url, request), { signal: AbortSignal.any([request.signal, givenUp.signal]) });
    forwarded.headers.delete("host");
    const answer = await withDeadline(container.getTcpPort(PORT).fetch(forwarded), answerTimeoutMs,
      "the MCP container did not answer in time");
    if (!held) return answer;
    const told = new Response(answer.body, answer);
    told.headers.set(START_HEADER, String(Math.max(1, waited)));
    return told;
  } catch {
    givenUp.abort();
    return unavailable("the MCP container is unavailable");
  }
}

let inProgress = 0;   // in this copy of the Worker
/** The container for a request that finds `n` others in progress. */
export const instanceFor = (n) => `pool-${Math.floor(n / PER_INSTANCE) % POOL}`;

/** The front Worker: health from the Worker itself, everything else through the container, never an uncaught throw. */
export async function handleFetch(request, env, opts = {}) {
  if (new URL(request.url).pathname === "/healthz") {
    return new Response("ok", { status: 200, headers: { "content-type": "text/plain" } });
  }
  const name = instanceFor(inProgress++);
  try {
    return await env.MCP.getByName(name).fetch(request);
  } catch {
    return unavailable("the MCP container is unavailable");
  } finally {
    inProgress--;
  }
}
