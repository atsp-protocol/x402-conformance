// The front Worker never throws, whatever the container does: cold, never starting, throwing, hanging or failing.
// Run: node --test deploy/cloudflare/mcp-container/test/front.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { containerFetch, handleFetch, START_TIMEOUT_MS } from "../src/front.mjs";

const req = (path = "/mcp") => new Request("https://x402conf-mcp.example" + path);
const fast = { startTimeoutMs: 40, answerTimeoutMs: 40 };

test("the default bounded wait is finite", () => {
  assert.ok(Number.isFinite(START_TIMEOUT_MS) && START_TIMEOUT_MS > 0);
});

test("healthz is answered by the Worker, without touching the container", async () => {
  const env = { MCP: { getByName() { throw new Error("healthz must not touch the container"); } } };
  const r = await handleFetch(req("/healthz"), env);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), "ok");
});

test("a front that cannot reach the container answers 503, never throws", async () => {
  const env = { MCP: { getByName: () => ({ fetch: async () => { throw new Error("cold"); } }) } };
  const r = await handleFetch(req(), env);
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
});

test("a cold container that never runs answers 503 after the bounded wait", async () => {
  const container = { running: false, start: async () => {}, getTcpPort: () => ({ fetch: async () => new Response("x") }) };
  const t0 = Date.now();
  const r = await containerFetch(req(), container, fast);
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
  assert.ok(Date.now() - t0 < 2000, "it waited no longer than the deadline");
});

test("a start that throws answers 503", async () => {
  const container = { running: false, start: async () => { throw new Error("no image"); } };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a container fetch that rejects answers 503", async () => {
  const container = { running: true, getTcpPort: () => ({ fetch: async () => { throw new Error("down"); } }) };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a container fetch that hangs answers 503 at the deadline", async () => {
  const container = { running: true, getTcpPort: () => ({ fetch: () => new Promise(() => {}) }) };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a cold container that starts is forwarded once", async () => {
  let started = 0;
  const container = { running: false, start: async () => { started += 1; container.running = true; },
    getTcpPort: () => ({ fetch: async () => new Response("up", { status: 200 }) }) };
  const r = await containerFetch(req(), container, fast);
  assert.equal(r.status, 200);
  assert.equal(started, 1);
});
