// Front Worker for the hosted MCP surface: forwards each request to the container on port 8080. The client address
// the rate limit keys on is CF-Connecting-IP, which Cloudflare sets; any value a client sent for it is replaced at the
// edge, so the container trusts it only because the request came through this Worker.
//
// The request logic is in front.mjs, which plain Node can test: a cold or failed container is a 503 with Retry-After,
// never an uncaught throw, and /healthz is answered here without touching the container.
import { DurableObject } from "cloudflare:workers";
import { containerFetch, handleFetch } from "./front.mjs";

// Settings passed to the container. TRUST_PROXY=cloudflare makes the rate limit key on CF-Connecting-IP (otherwise
// every caller shares the one address this Worker connects from). The paid tier's settings (XC-281) come from the
// Worker's own variables and secrets, set by the owner with wrangler; none is in this repository.
const PAID = ["X402_PAID_FACILITATOR", "X402_PAID_NETWORKS", "X402_PAID_PAY_TO_EVM", "X402_PAID_PAY_TO_SVM",
  "X402_PAID_AMOUNT"];

export class McpContainer extends DurableObject {
  async fetch(request) {
    const env = {};
    for (const k of PAID) if (typeof this.env[k] === "string" && this.env[k]) env[k] = this.env[k];
    return containerFetch(request, this.ctx.container, { env });
  }
}

export default {
  async fetch(request, env) {
    return handleFetch(request, env);
  },
};
