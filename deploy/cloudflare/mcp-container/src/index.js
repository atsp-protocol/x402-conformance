// Front Worker for the hosted MCP surface: forwards each request to the container on port 8080. The client address
// the rate limit keys on is CF-Connecting-IP, which Cloudflare sets; any value a client sent for it is replaced at the
// edge, so the container trusts it only because the request came through this Worker.
//
// The request logic is in front.mjs, which plain Node can test: a cold or failed container is a 503 with Retry-After,
// never an uncaught throw, and /healthz is answered here without touching the container.
import { DurableObject } from "cloudflare:workers";
import { CORS, MCP_TTL_S, checkKey, forCache, mcpCacheable, mcpKey, reportCacheable } from "../../edge-cache.js";
import { wellKnown } from "../../well-known/well-known.js";
import { Coordinator, PATH as COORDINATOR_PATH } from "./coordinator.mjs";
import { containerFetch, idOf, refusal, unavailable, withRequestId } from "./front.mjs";
import { Monitor, PATH as MONITOR_PATH, limitsOf, monitorAnswer } from "./monitor.mjs";
import { route } from "./route.mjs";
import { Counters, event, mcpEvents, record, statsAnswer } from "../../stats.js";
import catalog from "../../well-known/catalog.js";

// Settings passed to the container. TRUST_PROXY=cloudflare makes the rate limit key on CF-Connecting-IP (otherwise
// every caller shares the one address this Worker connects from). The paid tier's settings (XC-281) come from the
// Worker's own variables and secrets, set by the owner with wrangler; none is in this repository.
// Every setting ts/mcp/src/paid.ts reads (paidConfigFromEnv): a missing one makes the container refuse to start once
// X402_PAID_FACILITATOR is set (X402_PAID_PUBLIC_BASE is required then), or fall back to a default the owner did not
// choose (X402_PAID_NETWORKS defaults to both testnets and then demands a Solana address).
const PAID = ["X402_PAID_FACILITATOR", "X402_PAID_PUBLIC_BASE", "X402_PAID_NETWORKS", "X402_PAID_PAY_TO_EVM",
  "X402_PAID_PAY_TO_SVM", "X402_PAID_AMOUNT", "X402_FREE_RUN_RECORD"];
// XC-309: OAuth sign-in (ts/mcp/src/oauth.ts). The GitHub OAuth app's id and secret and the signing key are Worker
// secrets the owner sets with wrangler, and so are the issuer and the redirect allow-list (DEPLOY.md). None is in
// this repository. Without them the surface is anonymous only, as before.
const OAUTH = ["OAUTH_ISSUER", "OAUTH_GITHUB_CLIENT_ID", "OAUTH_GITHUB_CLIENT_SECRET", "OAUTH_SIGNING_KEY",
  "OAUTH_REDIRECT_ALLOW"];

export class McpContainer extends DurableObject {
  async fetch(request) {
    const env = {};
    for (const k of [...PAID, ...OAUTH]) if (typeof this.env[k] === "string" && this.env[k]) env[k] = this.env[k];
    // XC-357: with the deploy's secret every container asks the one coordinator; without it each keeps to its own queue
    // and holds its payments by itself. A secret without MCP_BASE is handed on alone, and the container does not start with it.
    if (this.env.COORDINATOR_SECRET) {
      if (this.env.MCP_BASE) env.X402_COORDINATOR_URL = this.env.MCP_BASE + COORDINATOR_PATH;
      env["X402_COORDINATOR_SECRET"] = this.env.COORDINATOR_SECRET;
    }
    return containerFetch(request, this.ctx.container, { env, key: this });
  }
}

// XC-315: the usage counters of both Workers, one object, numbers only (../../stats.js).
export class UsageStats extends DurableObject {
  async fetch(request) { return (this.counters ??= new Counters(this.ctx.storage)).handle(request); }
}

// XC-357: the one admission for all containers, in memory only: its storage is never touched.
export class RunCoordinator extends DurableObject {
  async fetch(request) { return (this.coordinator ??= new Coordinator()).handle(request, this.env.COORDINATOR_SECRET); }
}

// XC-401: the counts a seller's payment monitor sends, one object for each id, and one that counts the new ids of a day.
export class MonitorCounts extends DurableObject {
  get monitor() { return this.held ??= new Monitor(this.ctx.storage, limitsOf(this.env)); }
  async fetch(request) { return this.monitor.handle(request); }
  async alarm() { return this.monitor.alarm(); }
}

const parsed = (text) => { try { return JSON.parse(text); } catch { return null; } };

const CHECK_HEADERS = { "content-type": "application/json", ...CORS };

/** GET /check (XC-312): from the edge when this target was checked in the last minute, else from the container. */
async function check(request, env, ctx) {
  const key = await checkKey(request.url, env.SUITE_VERSION);
  const hit = key && await caches.default.match(key);
  if (hit) record(env, ctx, [event("cache_hits")]);
  if (hit) return new Response(await hit.text(), { status: 200, headers: { ...CHECK_HEADERS, "x402-conformance-cache": "hit" } });
  const res = await route(request, env);
  if (res.status === 200) record(env, ctx, [event("checks_run")]);
  if (!key || res.status !== 200) return res;
  const text = await res.text();
  let report = null;
  try { report = JSON.parse(text); } catch { /* answered as is */ }
  if (reportCacheable(report)) {
    const put = caches.default.put(key, forCache(text, MCP_TTL_S, { "content-type": "application/json" }));
    if (ctx?.waitUntil) ctx.waitUntil(put); else await put;
  }
  return new Response(text, { status: res.status, headers: res.headers });
}

/** What the front answers by itself: a discovery file (XC-277) or the counters (XC-315); null for any other address. */
async function ownPage(request, env) {
  const path = new URL(request.url).pathname;
  const w = wellKnown(path, env, catalog);
  if (w) return w;
  const s = await statsAnswer(path, env);
  // counters that cannot be read are a refusal like any other (XC-360): built by the one function
  if (s?.status === 503) return refusal(503, { error: "the counters cannot be read now", notDone: "the counters were not read",
    retryAfterS: 60, id: idOf(request) }, { headers: { "access-control-allow-origin": "*" } });
  return s;
}

export default {
  // The discovery files (XC-277) and read-only results that are the same for every caller (XC-290) are answered here;
  // everything else, /healthz and the paid full run included, goes through route (route.mjs, XC-359) to handleFetch
  // (front.mjs, #410). Any failure here is the same 503 with Retry-After, never an uncaught throw.
  async fetch(asked, env, ctx) {
    const request = withRequestId(asked);
    try {
      if (new URL(request.url).pathname === COORDINATOR_PATH) {
        // the secret is looked at here first, so a caller without it never reaches the object
        if (!env.COORDINATOR || !env.COORDINATOR_SECRET || !request.headers.get("x-coordinator-secret")) return new Response("not found", { status: 404 });
        return await env.COORDINATOR.getByName("all").fetch(request);
      }
      if (new URL(request.url).pathname === MONITOR_PATH) return await monitorAnswer(request, env);   // never a container
      if (request.method === "GET" || request.method === "HEAD") {
        const own = await ownPage(request, env);
        // XC-384: a HEAD for a page of the front itself is its GET without the body, and wakes no container
        if (own) return request.method === "HEAD" ? new Response(null, own) : own;
      }
      if (request.method === "GET") {
        const path = new URL(request.url).pathname;
        if (path === "/check") return await check(request, env, ctx);
        const res = await route(request, env);
        // the paid run over plain HTTP; a 402 or a failure is not a check run
        if (path === "/full-run" && res.status === 200) record(env, ctx, [event("checks_run")]);
        return res;
      }
      if (request.method !== "POST") return await route(request, env);
      const body = await request.text();
      let msg = null;
      try { msg = JSON.parse(body); } catch { /* not JSON: the container answers it */ }
      const key = await mcpKey(msg, env.SUITE_VERSION);
      if (key) {
        const hit = await caches.default.match(key);
        if (hit) {
          record(env, ctx, mcpEvents(msg, null, true));
          return new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: await hit.json() }),
            { status: 200, headers: { "content-type": "application/json", ...CORS, "x402-conformance-cache": "hit" } });
        }
      }
      const res = await route(new Request(request.url, { method: "POST", headers: request.headers, body }), env);
      const isJson = res.status === 200 && (res.headers.get("content-type") ?? "").includes("application/json");
      if (isJson) record(env, ctx, res.clone().text().then((t) => mcpEvents(msg, parsed(t))));
      if (!key || !isJson) return res;
      const text = await res.text();
      let out = null;
      try { out = JSON.parse(text); } catch { /* answered as is */ }
      if (out && mcpCacheable(msg, out.result)) {
        const put = caches.default.put(key, forCache(JSON.stringify(out.result), MCP_TTL_S, { "content-type": "application/json" }));
        if (ctx?.waitUntil) ctx.waitUntil(put); else await put;
      }
      return new Response(text, { status: res.status, headers: res.headers });
    } catch {
      return unavailable("the MCP front could not answer", { id: idOf(request), passed: true });
    }
  },
};
