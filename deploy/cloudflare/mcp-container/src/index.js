// Front Worker for the hosted MCP surface: forwards each request to the container on port 8080. The client address
// the rate limit keys on is CF-Connecting-IP, which Cloudflare sets; any value a client sent for it is replaced at the
// edge, so the container trusts it only because the request came through this Worker.
import { DurableObject } from "cloudflare:workers";
import { MCP_TTL_S, forCache, mcpCacheable, mcpKey } from "../../edge-cache.js";
import { wellKnown } from "../../well-known/well-known.js";

// Settings passed to the container. TRUST_PROXY=cloudflare makes the rate limit key on CF-Connecting-IP (otherwise
// every caller shares the one address this Worker connects from). The paid tier's settings (XC-281) come from the
// Worker's own variables and secrets, set by the owner with wrangler; none is in this repository.
// Every setting ts/mcp/src/paid.ts reads (paidConfigFromEnv): a missing one makes the container refuse to start once
// X402_PAID_FACILITATOR is set (X402_PAID_PUBLIC_BASE is required then), or fall back to a default the owner did not
// choose (X402_PAID_NETWORKS defaults to both testnets and then demands a Solana address).
const PAID = ["X402_PAID_FACILITATOR", "X402_PAID_PUBLIC_BASE", "X402_PAID_NETWORKS", "X402_PAID_PAY_TO_EVM",
  "X402_PAID_PAY_TO_SVM", "X402_PAID_AMOUNT", "X402_FREE_RUN_RECORD"];

export class McpContainer extends DurableObject {
  async fetch(request) {
    const c = this.ctx.container;
    if (!c.running) {
      const env = { TRUST_PROXY: "cloudflare" };
      for (const k of PAID) if (typeof this.env[k] === "string" && this.env[k]) env[k] = this.env[k];
      c.start({ env, enableInternet: true });
    }
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    return c.getTcpPort(8080).fetch(forwarded);
  }
}

const forward = (env, request, body) =>
  env.MCP.getByName("pool-0").fetch(new Request(request.url, { method: request.method, headers: request.headers, body }));

export default {
  // Read-only results that are the same for every caller are answered from the edge (XC-290); everything else, the
  // paid full run included, always goes to the container.
  async fetch(request, env, ctx) {
    // The discovery files (XC-277: /.well-known/agent.json, /.well-known/x402, /llms.txt) are answered here, built from
    // this Worker's settings; they never reach the container.
    if (request.method === "GET") {
      const w = wellKnown(new URL(request.url).pathname, env);
      if (w) return w;
    }
    if (request.method !== "POST") return forward(env, request, undefined);
    const body = await request.text();
    let msg = null;
    try { msg = JSON.parse(body); } catch { /* not JSON: the container answers it */ }
    const key = await mcpKey(msg, env.SUITE_VERSION);
    if (key) {
      const hit = await caches.default.match(key);
      if (hit) {
        return new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: await hit.json() }),
          { status: 200, headers: { "content-type": "application/json", "x402-conformance-cache": "hit" } });
      }
    }
    const res = await forward(env, request, body);
    if (!key || res.status !== 200 || !(res.headers.get("content-type") ?? "").includes("application/json")) return res;
    const text = await res.text();
    let out = null;
    try { out = JSON.parse(text); } catch { /* answered as is */ }
    if (out && mcpCacheable(msg.params.name, out.result)) {
      const put = caches.default.put(key, forCache(JSON.stringify(out.result), MCP_TTL_S, { "content-type": "application/json" }));
      if (ctx?.waitUntil) ctx.waitUntil(put); else await put;
    }
    return new Response(text, { status: res.status, headers: res.headers });
  },
};
