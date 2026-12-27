// XC-405: the front's own code before the hosted server's own handler, in one process. Every case that was shown on
// 22 Dec 2026 ends without a charge for nothing and without a second charge. Loopback only: the suite's facilitator
// double, no key, no chain. Needs ts/ and ts/mcp built (CI builds both first).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import http from "node:http";
import { after, test } from "node:test";
import { probe, probeIdenticalPayment, probeMcpTransport, startDouble } from "../../../../ts/dist/src/index.js";
import { FACILITATOR_TIMEOUT_MS, FRONT_ANSWER_MS, PAID_TOTAL_MS } from "../../../../ts/mcp/dist/src/charge.js";
import { handler, setPaidTier } from "../../../../ts/mcp/dist/src/http.js";
import { PAID_TOOL, SOLANA_DEVNET, createPaidTier, inRunQueue, paidConfigFromEnv, setRunQueue } from "../../../../ts/mcp/dist/src/paid.js";
import { RunQueue } from "../../../../ts/mcp/dist/src/queue.js";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader, encodePaymentSignatureHeader } from "../../../../ts/mcp/node_modules/@x402/core/dist/esm/http/index.mjs";
import { ANSWER_TIMEOUT_MS, containerFetch } from "../src/front.mjs";

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const servers = [];
async function listen(f) {
  const s = http.createServer(f);
  servers.push(s);
  await new Promise((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${s.address().port}`;
}
const double = await startDouble(0);
after(async () => { setPaidTier(null); await double.close(); for (const s of servers) { s.closeAllConnections(); s.close(); } });

// The double behind a line that can lose the answer to a settlement that was made.
let loseNext = 0;
const facilitator = await listen(async (q, r) => {
  const parts = [];
  try { for await (const c of q) parts.push(c); } catch { return; }
  const a = await fetch(double.url + q.url, { method: q.method, headers: { "content-type": "application/json" },
    body: q.method === "GET" ? undefined : Buffer.concat(parts) }).catch(() => null);
  if (!a || (q.url === "/settle" && loseNext > 0 && loseNext--)) return void q.socket.destroy();
  const text = await a.text();
  r.writeHead(a.status, { "content-type": a.headers.get("content-type") ?? "application/json" });
  r.end(text);
});

// The target of the runs: `delay` before each answer; under /record an origin that allows R16a and R24.
let delay = 0, hits = 0, record = false;
const target = await listen(async (q, r) => {
  if (q.url.startsWith("/.well-known/")) {
    if (!record) { r.writeHead(404); return void r.end(); }
    r.writeHead(200, { "content-type": "application/json" });
    return void r.end(JSON.stringify({ origin: `http://${q.headers.host}`, checks: { R16a: ["HEAD"], R24: ["GET"] }, purpose: "test",
      expires: "2099-12-31T00:00:00Z", authorised_by: "test" }));
  }
  hits++;
  await sleep(delay);
  const terms = { x402Version: 2, error: "pay", resource: { url: `http://${q.headers.host}${q.url}`, description: "t", mimeType: "application/json" },
    accepts: [{ scheme: "exact", network: "eip155:84532", amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
      payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
  r.writeHead(402, { "content-type": "application/json", "payment-required": encodePaymentRequiredHeader(terms) });
  r.end("{}");
});
const path = `/full-run?url=${encodeURIComponent(`${target}/paid`)}`;
const settings = (url) => ({ X402_PAID_FACILITATOR: url, X402_PAID_NETWORKS: SOLANA_DEVNET, X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112",
  X402_PAID_AMOUNT: "10000", X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" });
async function fresh(limits = {}, url = facilitator) {
  delay = hits = loseNext = 0; record = false; double.mode = "reference";
  setRunQueue(new RunQueue(4, 10_000));
  setPaidTier(await createPaidTier(paidConfigFromEnv(settings(url)), limits));
}

// The front before a server: the container is a stand-in that passes the request, its signal and its body on, as a port does.
const containerAt = (base) => ({ running: true, getTcpPort: () => ({ fetch: async (q) => {
  const u = new URL(q.url);
  return fetch(base + u.pathname + u.search, { method: q.method, headers: q.headers, signal: q.signal,
    ...(q.method === "POST" ? { body: await q.text() } : {}) });
} }) });
const server = await listen(handler);
const front = (container, headers = {}, { ms = 5_000, signal } = {}) =>
  containerFetch(new Request(`https://front.invalid${path}`, { headers, signal }), container, { answerTimeoutMs: ms, startTimeoutMs: 1_000 });
const offerOf = (r) => { const h = r.headers.get("payment-required"); return h ? decodePaymentRequiredHeader(h) : null; };
async function payment(container) {
  const pr = offerOf(await front(container));
  return { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: pr.resource, accepted: pr.accepts[0],
    payload: { transaction: randomBytes(160).toString("base64") } }) };
}
const container = containerAt(server);
const charged = () => { const n = double.successes.length; return () => double.successes.length - n; };

test("a caller who had the front's 503 is not charged afterwards", async () => {
  await fresh();   // the server's own time is far off here: the front is the first to give up
  const h = await payment(container), since = charged();
  delay = 700;
  const r = await front(container, h, { ms: 300 });
  assert.equal(r.status, 503);
  await sleep(1_200);
  assert.equal(since(), 0);
  delay = 0;
  assert.equal((await front(container, h)).status, 200, "the payment was not used up");
  assert.equal(since(), 1);
});

test("just inside the time a caller is charged and served, just outside it neither", async () => {
  for (const [ms, status, n] of [[500, 200, 1], [1_100, 504, 0]]) {
    await fresh({ totalMs: 800 });
    const h = await payment(container), since = charged();
    delay = ms;
    const r = await front(container, h, { ms: 2_000 });
    assert.equal(r.status, status, `${ms} ms`);
    if (n === 0) assert.equal((await r.json()).state, "not_charged");
    await sleep(700);
    assert.equal(since(), n, `${ms} ms`);
  }
});

test("a caller who hangs up while the run waits is not charged", async () => {
  await fresh();
  const h = await payment(container), since = charged(), c = new AbortController();
  const queue = new RunQueue(1, 10_000);
  setRunQueue(queue);
  const holder = inRunQueue("http://other.invalid/", () => sleep(600));
  const mine = front(container, h, { signal: c.signal });
  while (!queue.queued) await sleep(5);
  c.abort();
  await mine;
  await holder;
  await sleep(500);
  assert.equal(since(), 0);
  assert.equal(hits, 0, "the run never started");
});

test("a slow target with a permission record and an empty queue does not outlast the front", async () => {
  // the hosted clock, a hundred times faster: 12 s for each of the 17 requests was more than the front's 180 s
  const fast = 100;
  await fresh({ totalMs: PAID_TOTAL_MS / fast, facilitatorTimeoutMs: 2_000 });
  const h = await payment(container), since = charged();
  record = true; delay = 12_000 / fast;
  assert.equal(FRONT_ANSWER_MS, ANSWER_TIMEOUT_MS);
  const t = Date.now();
  const r = await front(container, h, { ms: ANSWER_TIMEOUT_MS / fast });
  assert.equal(r.status, 504, "the server answers before the front gives up");
  assert.equal((await r.json()).state, "not_charged");
  assert.ok(Date.now() - t < ANSWER_TIMEOUT_MS / fast);
  assert.ok(hits > 2, "the checks that the record allows were being made");
  await sleep(1_200);
  assert.equal(since(), 0);
  assert.ok(FACILITATOR_TIMEOUT_MS > 0);
});

test("a buyer whose settlement answer was lost and who follows our answers is charged once and gets a run", async () => {
  // The buyer knows nothing of us: it pays an offer, sends the same payment again when told to, and uses a code it is given.
  for (const lost of [1, 2, 3]) {
    await fresh();
    let headers = await payment(container);
    const since = charged();
    loseNext = lost;
    let r, payments = 1;
    for (let i = 0; i < 10; i++) {
      r = await front(container, headers);
      if (r.status === 200) break;
      const offer = offerOf(r), body = await r.json();
      if (offer) { headers = await payment(container); payments++; } else if (body.code) headers = { "x402-free-run-code": body.code };
      else assert.equal(body.retry_same_payment, true, JSON.stringify(body));
    }
    assert.equal(r.status, 200, `${lost} answers lost`);
    assert.equal(since(), 1, "charged once"); assert.equal(payments, 1, "never led to pay again");
    assert.equal((await front(container, headers)).status, 403, "and one free run is all there is");
  }
});

test("one payment sent twice at once is run once and settled once", async () => {
  await fresh();
  const h = await payment(container), since = charged();
  delay = 200;
  const both = await Promise.all([front(container, h), front(container, h)]);
  assert.deepEqual(both.map((r) => r.status).sort(), [200, 409]);
  assert.equal(hits, 1); assert.equal(since(), 1);
});

test("a container that stops before the settlement charges nothing", async () => {
  await fresh();
  const at = (p) => JSON.stringify(new URL(`../../../../ts/mcp/dist/src/${p}`, import.meta.url).href);
  const child = spawn(process.execPath, ["--input-type=module", "-e", `
    import http from "node:http";
    const { createPaidTier, paidConfigFromEnv } = await import(${at("paid.js")});
    const { handler, setPaidTier } = await import(${at("http.js")});
    setPaidTier(await createPaidTier(paidConfigFromEnv(${JSON.stringify(settings(facilitator))})));
    const s = http.createServer(handler); s.listen(0, "127.0.0.1", () => console.log(s.address().port));`], { stdio: ["ignore", "pipe", "inherit"] });
  try {
    const port = await new Promise((ok, no) => { child.stdout.once("data", (d) => ok(String(d).trim())); child.once("exit", () => no(new Error("the server did not start"))); });
    const own = containerAt(`http://127.0.0.1:${port}`);
    const h = await payment(own), since = charged();
    delay = 600;
    const r = front(own, h);
    while (!hits) await sleep(5);
    child.kill("SIGKILL");
    assert.equal((await r).status, 503);
    await sleep(900);
    assert.equal(since(), 0);
  } finally { child.kill("SIGKILL"); }
});

test("the paid tool passes X2 and the paid route passes R2 and R28", async () => {
  // longer than the second for which the double holds a lone payment (ts/src/hold.ts); the hosted tool gives it 15 s
  await fresh({ facilitatorTimeoutMs: 2_000 }, double.url);
  const open = await listen(async (q, r) => {   // the front, as a caller reaches it
    const parts = [];
    try { for await (const c of q) parts.push(c); } catch { return; }
    const a = await containerFetch(new Request(`https://front.invalid${q.url}`, { method: q.method, headers: q.headers,
      ...(parts.length ? { body: Buffer.concat(parts) } : {}) }), container, { answerTimeoutMs: 10_000 });
    const headers = Object.fromEntries(a.headers);
    delete headers["content-length"]; delete headers["transfer-encoding"]; delete headers.connection;
    r.writeHead(a.status, headers);
    r.end(Buffer.from(await a.arrayBuffer()));
  });
  const [x2] = await probeMcpTransport({ url: `${open}/mcp`, tool: PAID_TOOL, arguments: { url: `${target}/paid` } }, double, { timeoutMs: 5_000 });
  assert.equal(x2.pass, true, JSON.stringify(x2));
  const results = await probe(open + path, double, { deadlineMs: 5_000 });
  const bad = results.filter((x) => !x.pass && !["unsupported", "not_applicable"].includes(x.status));
  assert.deepEqual(bad, [], "no check of the probe fails");
  assert.ok(results.some((x) => x.check.startsWith("R2 ") && x.pass && x.status === "pass"), "R2 was graded");
  const [r28] = await probeIdenticalPayment(open + path, double);
  assert.equal(r28.status, "pass", JSON.stringify(r28));
});
