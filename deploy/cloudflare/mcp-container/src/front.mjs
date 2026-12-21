// The front Worker's request logic, kept out of the Durable Object so it can be tested in plain Node.
//
// The front answers /healthz itself, without touching the container, and every other request is forwarded to the
// container behind a bounded wait: a cold or failed container becomes a 503 with Retry-After, never an uncaught throw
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

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** A 503 an MCP client can retry, with the reason in the body. */
export function unavailable(message) {
  return new Response(JSON.stringify({ error: message }), {
    status: 503,
    headers: { "content-type": "application/json", "retry-after": String(RETRY_AFTER_S) },
  });
}

/** Wait, bounded, until the container reports running. False at the deadline. */
export async function waitUntilRunning(container, timeoutMs, now = Date.now) {
  const end = now() + timeoutMs;
  while (!container.running) {
    const left = end - now();
    if (left <= 0) return false;
    await sleep(Math.min(250, left));
  }
  return true;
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

/** Forward one request to the container, bounded, and never throw: every failure is a 503 with Retry-After. */
export async function containerFetch(request, container, { startTimeoutMs = START_TIMEOUT_MS,
    answerTimeoutMs = ANSWER_TIMEOUT_MS, env = {} } = {}) {
  try {
    if (!container.running) {
      await container.start({ env: { TRUST_PROXY: "cloudflare", ...env }, enableInternet: true });
    }
    if (!(await waitUntilRunning(container, startTimeoutMs))) {
      return unavailable("the MCP container did not start in time");
    }
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    return await withDeadline(container.getTcpPort(PORT).fetch(forwarded), answerTimeoutMs,
      "the MCP container did not answer in time");
  } catch {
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
