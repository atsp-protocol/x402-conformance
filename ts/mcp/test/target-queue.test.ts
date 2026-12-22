// XC-341: many checks of one target wait for each other and are all answered; checks of other targets do not wait.
import assert from "node:assert/strict";
import { createServer, type RequestListener, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { HOSTED_TOOLS, handler } from "../src/http.js";
import { setRunQueue } from "../src/paid.js";
import { RunQueue, queueFromEnv, targetHost } from "../src/queue.js";

const servers: Server[] = [];
after(async () => { setRunQueue(queueFromEnv({})); for (const s of servers) { s.closeAllConnections(); await new Promise((ok) => s.close(() => ok(null))); } });
async function listen(h: RequestListener): Promise<string> {
  const s = createServer(h);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}

/** A target that counts how many requests it holds at once; `hold` is awaited before each answer. */
async function target(hold: () => Promise<unknown>) {
  const seen = { now: 0, peak: 0, total: 0 };
  const url = await listen((_q, r) => {
    seen.total++;
    seen.peak = Math.max(seen.peak, ++seen.now);
    void hold().then(() => { seen.now--; r.writeHead(402, { "content-type": "application/json" }); r.end("{}"); });
  });
  return { url: `${url}/paid`, seen };
}
const check = (base: string, url: string) => fetch(`${base}/check?url=${encodeURIComponent(url)}`);
const tool = HOSTED_TOOLS.find((t) => t.name === "x402_check_payment_required")!;
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));

test("never more than two checks run against one target at once and every caller is answered", async () => {
  const q = queueFromEnv({});
  setRunQueue(q);
  const base = await listen(handler), t = await target(() => sleep(40));
  // both ways in, the plain route and the MCP tool, count together
  const answers = await Promise.all([...Array.from({ length: 6 }, () => check(base, t.url).then((r) => r.status)),
    ...Array.from({ length: 6 }, () => tool.run({ url: t.url }, "mcp").then(() => 200))]);
  assert.deepEqual(answers, Array(12).fill(200));
  assert.equal(t.seen.total, 12);
  assert.equal(t.seen.peak, 2);
  assert.equal(q.cap, 4, "while four may run in all");
  assert.equal(new Set(["https://A.example/x", "https://a.example:8443/y", "https://a.example./"].map(targetHost)).size, 1);
});

test("a check of another target does not wait", async () => {
  setRunQueue(queueFromEnv({}));
  let open!: () => void;
  const gate = new Promise<void>((ok) => { open = ok; });
  const base = await listen(handler), busy = await target(() => gate), other = await target(async () => {});
  const held = Array.from({ length: 5 }, () => check(base, busy.url));
  while (busy.seen.now < 2) await sleep(5);
  // another host name for the other target: one loopback address would be one host
  const r = await check(base, other.url.replace("127.0.0.1", "localhost"));
  assert.equal(r.status, 200);
  assert.equal(busy.seen.total, 2, "the first target's checks still run or wait");
  open();
  assert.deepEqual((await Promise.all(held)).map((a) => a.status), [200, 200, 200, 200, 200]);
});

test("past the wait limit the answer is 503 with Retry-After", async () => {
  setRunQueue(new RunQueue(4, 60));
  let open!: () => void;
  const gate = new Promise<void>((ok) => { open = ok; });
  const base = await listen(handler), t = await target(() => gate);
  const held = [check(base, t.url), check(base, t.url)];
  while (t.seen.now < 2) await sleep(5);
  const late = await check(base, t.url);
  assert.equal(late.status, 503);
  assert.match(late.headers.get("retry-after") ?? "", /^[1-9]\d*$/);
  open();
  assert.deepEqual((await Promise.all(held)).map((a) => a.status), [200, 200]);
  assert.equal(t.seen.total, 2, "a check that gave up never ran");
});

test("no host stays in memory after its checks and none reaches a log", async () => {
  const lines: string[] = [];
  const q = new RunQueue(4, 80, 1, (l) => lines.push(l));   // every wait counts as slow, so every wait is logged
  let open!: () => void;
  const gate = new Promise<void>((ok) => { open = ok; });
  const runs = [q.run(() => gate, "one.example"), q.run(() => gate, "one.example"), q.run(async () => {}, "one.example")];
  assert.deepEqual(q.targets, ["one.example"]);
  await assert.rejects(runs[2], (e: Error) => /busy/.test(e.message) && !e.message.includes("one.example"));
  const failing = q.run(async () => { throw new Error("the check failed"); }, "two.example");
  await assert.rejects(failing, /the check failed/);
  open();
  await Promise.all(runs.slice(0, 2));
  assert.deepEqual([q.targets, q.active, q.queued], [[], 0, 0]);
  assert.equal(lines.length, 1);
  assert.doesNotMatch(lines[0], /example/);
});
