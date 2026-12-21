// XC-291: full runs wait their turn. A surge waits and every run is answered; never more than the cap at once; first
// come, first served; a run that waits past the limit is answered busy without running (so a paid one is never settled).
import assert from "node:assert/strict";
import { createServer, type RequestListener, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { startDouble } from "x402-conformance-svm";
import { handler, loadPaidTier, setPaidTier } from "../src/http.js";
import { SOLANA_DEVNET, clearFreeRunCache, paidConfigFromEnv, setRunQueue } from "../src/paid.js";
import { BusyError, RunQueue, queueFromEnv } from "../src/queue.js";

const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const servers: Server[] = [];
after(async () => { setPaidTier(null); for (const s of servers) await new Promise((ok) => s.close(() => ok(null))); });
async function listen(h: RequestListener): Promise<string> {
  const s = createServer(h);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}

test("a surge of full runs waits and every one is answered", async () => {
  const q = new RunQueue(2, 10_000);
  const started: number[] = [];
  const done = await Promise.all(Array.from({ length: 7 }, (_, i) =>
    q.run(async () => { started.push(i); await sleep(40); return i; })));
  assert.deepEqual(done, [0, 1, 2, 3, 4, 5, 6], "every run answered, none refused");
  assert.equal(q.peak, 2, "never more than the cap at once");
  assert.deepEqual(started, [0, 1, 2, 3, 4, 5, 6], "first come, first served");
  assert.equal(q.active, 0);
  assert.equal(q.queued, 0);
});

test("no more than the cap run at once, and a newcomer never jumps the queue", async () => {
  const q = new RunQueue(1, 10_000);
  const order: string[] = [];
  let release!: () => void;
  const first = q.run(() => new Promise<void>((ok) => { order.push("first"); release = ok; }));
  const second = q.run(async () => { order.push("second"); });
  await sleep(5);
  // the first finishes and, in the same tick, a newcomer arrives: the waiting run still goes before it
  release();
  const third = q.run(async () => { order.push("newcomer"); });
  await Promise.all([first, second, third]);
  assert.deepEqual(order, ["first", "second", "newcomer"]);
  assert.equal(q.peak, 1);
});

test("a run that waited past the limit is busy and never runs", async () => {
  const q = new RunQueue(1, 50);
  let ran = false;
  const slow = q.run(() => sleep(300));
  await assert.rejects(q.run(async () => { ran = true; }), BusyError);
  assert.equal(ran, false, "a busy run never runs, so a paid one is never settled");
  await slow;
  assert.throws(() => new RunQueue(0, 1), /cap/);
  assert.equal(queueFromEnv({}).cap, 4);
  assert.equal(queueFromEnv({ X402_FULL_RUN_CONCURRENCY: "9", X402_FULL_RUN_MAX_WAIT_MS: "1000" }).cap, 9);
});

test("a slow wait is logged, a short one is not", async () => {
  const lines: string[] = [];
  const q = new RunQueue(1, 10_000, 40, (l) => lines.push(l));
  await Promise.all([q.run(() => sleep(5)), q.run(async () => {})]);
  assert.deepEqual(lines, []);
  await Promise.all([q.run(() => sleep(80)), q.run(async () => {})]);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^slow queue: a run waited \d+ ms for a slot$/);
});

test("a surge on the hosted GET /full-run waits its turn: all answered, the cap holds", async () => {
  // a slow paid route as the target, and a free-run record that frees it, so the surge needs no payments
  const target = await listen((_q, r) => { setTimeout(() => { r.writeHead(402, { "content-type": "application/json" }); r.end("{}"); }, 60); });
  const record = await listen((_q, r) => { r.writeHead(200, { "content-type": "application/json" });
    r.end(JSON.stringify({ rows: [{ slug: "surge", site: target, program_end: "2099-12-31" }] })); });
  const d = await startDouble(0);
  const base = await listen(handler);
  const q = new RunQueue(2, 60_000);
  setRunQueue(q);
  clearFreeRunCache();
  try {
    await loadPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: SOLANA_DEVNET,
      X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
      X402_PAID_PUBLIC_BASE: base, X402_FREE_RUN_RECORD: `${record}/rows.json` }));
    const answers = await Promise.all(Array.from({ length: 6 }, () =>
      fetch(`${base}/full-run?url=${encodeURIComponent(`${target}/paid`)}`)));
    assert.deepEqual(answers.map((a) => a.status), [200, 200, 200, 200, 200, 200]);
    assert.equal(q.peak, 2, "two full runs at most at once");
  } finally {
    setPaidTier(null); clearFreeRunCache(); setRunQueue(queueFromEnv({})); await d.close();
  }
});
