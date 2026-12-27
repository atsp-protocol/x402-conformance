// What `probe --start` runs in probe-post.test.ts: the server that survives a crash, and in the same process the front that makes its route
// take POST alone (POST_FRONT=post) or only writes down what comes (POST_FRONT=get). One line for each request to the paid route goes to
// POST_LOG at once, so that what was sent before a kill is there too.
import "./test-pay-to.js";
import { appendFileSync } from "node:fs";
import { startCrashServer } from "../example/crash-server.js";
import { startPostFront } from "../example/post-front.js";

const { X402_FACILITATOR_URL, POST_STORE, POST_PORT, POST_LOG, POST_FRONT } = process.env as Record<string, string>;
const server = await startCrashServer(X402_FACILITATOR_URL, { store: POST_STORE });
await startPostFront(server.url, ["/paid"], { port: Number(POST_PORT), get: POST_FRONT === "get",
  onSeen: (r) => appendFileSync(POST_LOG, `${r.method}${r.jsonBody ? " body" : ""}${r.paid ? " paid" : ""}\n`) });
