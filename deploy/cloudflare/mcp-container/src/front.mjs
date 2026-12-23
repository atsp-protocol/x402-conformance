// The front Worker's request logic, kept out of the Durable Object so it can be tested in plain Node.
//
// The front answers /healthz itself, and a GET or HEAD for an address that nobody here has (XC-384), without touching the
// container. Every other request is forwarded to the container behind a bounded wait: a caller who meets a cold container is held until the server inside answers its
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

// Every 429 and 503 of the front is built by `refusal` (XC-360): whether anything ran, when to come back, and an id to quote,
// in the JSON body and as headers. The server inside has the same function in ts/mcp/src/refusal.ts, and
// ts/mcp/test/refusal.test.ts holds the two equal.
const FORM = /^[0-9a-f]{32}$/;
const HEADER = "x-request-id";

/** The id a request came with when it has the form, else sixteen random bytes. It holds nothing of the caller and decides
 *  nothing: it is never read to count, to admit or to identify. */
export const requestId = (sent) => typeof sent === "string" && FORM.test(sent) ? sent
  : [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");

/** The same request with an id in X-Request-Id: the one it has, or a new one. */
export function withRequestId(request) {
  const id = requestId(request.headers.get(HEADER));
  if (request.headers.get(HEADER) === id) return request;
  const named = new Request(request);
  named.headers.set(HEADER, id);
  return named;
}
export const idOf = (request) => requestId(request.headers.get(HEADER));

/** One refusal. `ran` is false when nothing ran, and null when the request was passed on and no answer came back. */
export function refusal(status, { error, notDone, ran = false, retryAfterS, id = requestId() }, more = {}) {
  const f = { ran, not_done: notDone, retry_after_s: retryAfterS, request_id: id };
  return new Response(JSON.stringify({ ...(more.rpc === undefined ? { error }
    : { jsonrpc: "2.0", error: { code: more.rpc, message: error, data: f }, id: null }), ...more.fields, ...f }), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store", "retry-after": String(retryAfterS),
      [HEADER]: id, "x-ran": ran === null ? "unknown" : "false", ...more.headers },
  });
}

/** A 503 a client can retry. `passed` says that the request had gone to the container: then nobody here can
 *  say whether it ran, and the answer does not claim it. */
export function unavailable(message, { id, passed = false } = {}) {
  return refusal(503, { error: message, id, retryAfterS: RETRY_AFTER_S, ran: passed ? null : false,
    notDone: passed ? "the request was passed on and no answer came back: it is not known whether it ran. After a paid request send the "
      + "same payment again, never a second one" : "the request was not passed on: no tool was called, no check was run and nothing was charged" });
}

export async function withDeadline(promise, ms, message) {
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
    const ask = new Request("http://container/healthz");   // made first: the time is the one at which it is sent
    state.asked = Date.now();
    if (!container.running) { if (ran) return false; continue; }
    ran = true;
    try {
      const answer = await withDeadline(container.getTcpPort(PORT).fetch(ask),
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
  const arrived = Date.now(), id = idOf(request);
  let passed = false;
  const givenUp = new AbortController();
  try {
    const { ok, held } = await ready(container, key, arrived + startTimeoutMs, env);
    if (!ok) return unavailable("the MCP container did not start in time", { id });
    const waited = Date.now() - arrived;
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(new Request(url, request), { signal: AbortSignal.any([request.signal, givenUp.signal]) });
    forwarded.headers.delete("host");
    forwarded.headers.set("x-request-id", id);
    passed = true;
    const answer = await withDeadline(container.getTcpPort(PORT).fetch(forwarded), answerTimeoutMs,
      "the MCP container did not answer in time");
    if (!held) return answer;
    const told = new Response(answer.body, answer);
    told.headers.set(START_HEADER, String(Math.max(1, waited)));
    return told;
  } catch {
    givenUp.abort();
    return unavailable("the MCP container is unavailable", { id, passed });
  }
}

// XC-384: the addresses the server inside answers by GET (ts/mcp/src/http.ts and OAUTH_PATHS in ts/mcp/src/oauth.ts): a GET
// or HEAD for any other is answered here. test/front.test.mjs holds the list to the server's source.
export const FORWARDED = ["/mcp", "/check", "/full-run", "/.well-known/oauth-authorization-server", "/.well-known/oauth-protected-resource",
  "/.well-known/oauth-protected-resource/mcp", "/register", "/authorize", "/oauth/callback", "/token"];
export const AGENT_INDEX = "https://atsp-protocol.github.io/x402-conformance/agent/index.json";
// What lets a page read the answer: CORS of ../../edge-cache.js, which the test holds equal (this file imports nothing).
const READABLE = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "content-type, accept, authorization, mcp-session-id, mcp-protocol-version, x-request-id",
  "access-control-allow-methods": "POST, GET, DELETE, OPTIONS",
  "access-control-expose-headers": "mcp-session-id, mcp-protocol-version, retry-after, x-request-id, x-ran",
};

/** The 404 for a GET or HEAD of an address that is not on the list, or null when the request goes on. A GET that asks for
 *  an event stream goes on whatever its address: a standard MCP client opens one where it posts, and the server's 405 is
 *  the protocol's answer. Every other method goes on. */
export function unknownAddress(request, env = {}) {
  if (request.method !== "GET" && request.method !== "HEAD") return null;
  const url = new URL(request.url);
  if (FORWARDED.includes(url.pathname)) return null;
  if (request.method === "GET" && /\btext\/event-stream\b/i.test(request.headers.get("accept") ?? "")) return null;
  const body = JSON.stringify({ error: "nothing is served at this address", mcp: `${env.MCP_BASE || url.origin}/mcp`, agent_index: AGENT_INDEX });
  return new Response(request.method === "HEAD" ? null : body, { status: 404,
    headers: { "content-type": "application/json", ...READABLE, [HEADER]: idOf(request) } });
}

let inProgress = 0;   // in this copy of the Worker
/** The container for a request that finds `n` others in progress. */
export const instanceFor = (n) => `pool-${Math.floor(n / PER_INSTANCE) % POOL}`;

/** The front Worker: health and unknown addresses from the Worker itself, everything else through the container, never an uncaught throw. */
export async function handleFetch(asked, env, opts = {}) {
  const request = withRequestId(asked);
  if (new URL(request.url).pathname === "/healthz") {
    return new Response("ok", { status: 200, headers: { "content-type": "text/plain" } });
  }
  const nowhere = unknownAddress(request, env);
  if (nowhere) return nowhere;
  const name = instanceFor(inProgress++);
  try {
    return await env.MCP.getByName(name).fetch(request);
  } catch {
    return unavailable("the MCP container is unavailable", { id: idOf(request), passed: true });
  } finally {
    inProgress--;
  }
}
