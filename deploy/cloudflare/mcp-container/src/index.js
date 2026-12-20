// Front Worker for the hosted MCP surface: forwards each request to the container on port 8080. The client address
// the rate limit keys on is CF-Connecting-IP, which Cloudflare sets; any value a client sent for it is replaced at the
// edge, so the container trusts it only because the request came through this Worker.
import { DurableObject } from "cloudflare:workers";

// Settings passed to the container. TRUST_PROXY=cloudflare makes the rate limit key on CF-Connecting-IP (otherwise
// every caller shares the one address this Worker connects from). The paid tier's settings (XC-281) come from the
// Worker's own variables and secrets, set by the owner with wrangler; none is in this repository.
const PAID = ["X402_PAID_FACILITATOR", "X402_PAID_NETWORKS", "X402_PAID_PAY_TO_EVM", "X402_PAID_PAY_TO_SVM", "X402_PAID_AMOUNT"];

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

export default {
  async fetch(request, env) {
    return env.MCP.getByName("pool-0").fetch(request);
  },
};
