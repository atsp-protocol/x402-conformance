// What stands before the containers (XC-359): a request past a limit of the whole service is answered here, and every
// other one goes to handleFetch. front.mjs itself imports nothing: tools/paid_front_image.py runs it alone.
import { CORS } from "../../edge-cache.js";
import { PATH as COORDINATOR_PATH, SECRET_HEADER } from "./coordinator.mjs";
import { handleFetch, idOf, refusal, withDeadline, withRequestId } from "./front.mjs";
import { MAX_PER_WINDOW, SERVICE_MAX_PER_WINDOW, callerOf } from "./limits.mjs";

// How long a request is held for its count, and how long nobody asks after an ask that failed: a coordinator that
// is out of reach holds up one request in five seconds and not every one.
export const COUNT_TIMEOUT_MS = 1_000;
export const COUNT_AGAIN_MS = 5_000;
const noAskUntil = new WeakMap();   // the coordinator's binding -> a time

/** Whom a request is counted under: the address Cloudflare reports (for IPv6 its network), and apart from it the GET stream that a standard MCP
 *  client opens and never uses, as in the container (ts/mcp/src/http.ts). */
const countedAs = (request) => callerOf((request.headers.get("cf-connecting-ip")?.trim() || "unknown").slice(0, 45))
  + (request.method === "GET" && new URL(request.url).pathname === "/mcp" ? " stream" : "");

/** The 429 for a request past a limit of the whole service, or null when it may go on. Without the coordinator, or when
 *  it does not answer, it goes on, and the container's own count decides. */
async function limited(request, env, { timeoutMs = COUNT_TIMEOUT_MS, now = Date.now } = {}) {
  if (!env.COORDINATOR || !env.COORDINATOR_SECRET || request.method === "OPTIONS") return null;
  if (now() < (noAskUntil.get(env.COORDINATOR) ?? 0)) return null;
  let told;
  try {
    const ask = new Request("http://coordinator" + COORDINATOR_PATH, { method: "POST",
      headers: { "content-type": "application/json", [SECRET_HEADER]: env.COORDINATOR_SECRET },
      body: JSON.stringify({ op: "count", caller: countedAs(request) }) });
    told = await withDeadline(env.COORDINATOR.getByName("all").fetch(ask).then((answer) => {
      if (answer.status !== 200) throw new Error("no count");
      return answer.json();
    }), timeoutMs, "no count in time");
  } catch {
    noAskUntil.set(env.COORDINATOR, now() + COUNT_AGAIN_MS);
    console.log("coordinator: out of reach, each container's own limit decides");
    return null;
  }
  if (!told.limited) return null;
  return refusal(429, { error: told.limited === "service" ? `limited: more than ${SERVICE_MAX_PER_WINDOW} requests a minute to the whole service`
    : `limited: more than ${MAX_PER_WINDOW} requests a minute from one client`, notDone: "no tool was called, no check was run and nothing was charged",
    retryAfterS: told.retry_after_s, id: idOf(request) }, { rpc: -32000, headers: CORS });
}

/** One request that the edge does not answer: counted for the whole service, then handed to a container. */
export async function route(asked, env, opts = {}) {
  const request = withRequestId(asked);
  if (new URL(request.url).pathname === "/healthz") return handleFetch(request, env);   // answered without a container
  return await limited(request, env, opts) ?? handleFetch(request, env, opts);
}
