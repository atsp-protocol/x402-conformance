// XC-360: a caller who is refused is told what happened: whether anything ran, when to come back, and an id.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "x402-conformance-svm";
import { MAX_PER_WINDOW, allowed, handler, setLimitLogForTests, setPaidTier } from "../src/http.js";
import { PAID_TOOL, SOLANA_DEVNET, createPaidTier, inRunQueue, paidConfigFromEnv, setRunQueue } from "../src/paid.js";
import { RunQueue } from "../src/queue.js";
import { REFUSAL_META, refusal, requestId } from "../src/refusal.js";

const servers: Server[] = [];
async function listen(f: Parameters<typeof createServer>[1]): Promise<string> {
  const s = createServer(f as any);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
const double = await startDouble(0);
after(async () => { setPaidTier(null); setLimitLogForTests(() => {}); await double.close(); for (const s of servers) { s.closeAllConnections(); s.close(); } });
const base = await listen(handler);
const ID = /^[0-9a-f]{32}$/;
const MINE = "0123456789abcdef".repeat(2);

/** The facts of a refusal over HTTP, equal in the body and in the headers. */
async function told(r: Response): Promise<any> {
  const b: any = await r.json();
  assert.match(b.request_id, ID);
  assert.equal(r.headers.get("x-request-id"), b.request_id);
  assert.equal(r.headers.get("retry-after"), String(b.retry_after_s));
  assert.equal(r.headers.get("x-ran"), "false"); assert.equal(b.ran, false);
  return b;
}
const post = (body: unknown, headers: Record<string, string> = {}) => fetch(`${base}/mcp`, { method: "POST", body: JSON.stringify(body),
  headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...headers } });
const call = async (name: string, _meta?: unknown, headers?: Record<string, string>): Promise<any> =>
  ((await (await post({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: { url: "http://127.0.0.1:9/paid" },
    ...(_meta ? { _meta } : {}) } }, headers)).json()) as any).result;

test("a busy answer after the wait says that nothing ran, that nothing was charged, and carries the request id it was given", async () => {
  setPaidTier(await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: double.url, X402_PAID_NETWORKS: SOLANA_DEVNET,
    X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!));
  const offer = JSON.parse(Buffer.from((await fetch(`${base}/full-run?url=http%3A%2F%2F127.0.0.1%3A9%2Fpaid`)).headers.get("payment-required")!, "base64").toString());
  const payment = () => ({ x402Version: 2, resource: offer.resource, accepted: offer.accepts[0], payload: { transaction: randomBytes(160).toString("base64") } });
  setRunQueue(new RunQueue(1, 30));
  let free = () => {};
  const holder = inRunQueue("http://other.invalid/", () => new Promise<void>((ok) => { free = ok; }));
  try {
    const paid = await fetch(`${base}/full-run?url=http%3A%2F%2F127.0.0.1%3A9%2Fpaid`, { headers: { "x-request-id": MINE,
      "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment() as any) } });
    assert.equal(paid.status, 503);
    const p = await told(paid);
    assert.equal(p.request_id, MINE); assert.match(p.not_done, /not made and nothing was charged/); assert.match(p.error, /busy/);
    assert.equal(p.state, "not_charged", "the fields of a paid answer stay");
    const check = await fetch(`${base}/check?url=http%3A%2F%2F127.0.0.1%3A9%2Fpaid`, { headers: { "x-request-id": MINE } });
    assert.equal(check.status, 503);
    const c = await told(check);
    assert.equal(c.request_id, MINE); assert.match(c.not_done, /check was not run/);
    // the same over MCP, where a refusal is a tool's result
    const tool = await call(PAID_TOOL, { "x402/payment": payment() }, { "x-request-id": MINE });
    assert.equal(tool.isError, true); assert.equal(tool.structuredContent.ran, false); assert.equal(tool.structuredContent.request_id, MINE);
    assert.match(tool.structuredContent.not_done, /nothing was charged/);
    const free1 = await call("x402_check_payment_required", undefined, { "x-request-id": MINE });
    assert.equal(free1.isError, true);
    assert.deepEqual(free1._meta[REFUSAL_META], { ran: false, not_done: "the check was not run", retry_after_s: 5, request_id: MINE });
    assert.equal(double.successes.length, 0);
  } finally { free(); await holder; setPaidTier(null); setRunQueue(new RunQueue(4, 10_000)); }
});

test("a request id is random, holds nothing of the caller, and the one sent by a caller is never trusted as a count", async () => {
  const ids = Array.from({ length: 2_000 }, () => requestId());
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(ids.every((i) => ID.test(i)));
  // the limit counts requests of one address, whatever ids they carry: a new id each time buys nothing, one id costs nothing
  setLimitLogForTests(() => {});
  for (let i = 0; i < MAX_PER_WINDOW; i++) allowed("127.0.0.1");
  const seen: string[] = [];
  for (const sent of [requestId(), requestId(), MINE, MINE]) {
    const r = await fetch(`${base}/check`, { headers: { "x-request-id": sent } });
    assert.equal(r.status, 429);
    const b = await told(r);
    assert.equal(b.request_id, sent); assert.equal(b.retry_after_s, 60);
    assert.match(b.error.message, /limited: more than 600 requests a minute/); assert.equal(b.error.code, -32000); assert.equal(b.id, null);
    const { ran, not_done, retry_after_s, request_id } = b;
    assert.deepEqual(b.error.data, { ran, not_done, retry_after_s, request_id });
    assert.ok(!JSON.stringify(b).includes("127.0.0.1"));
    seen.push(b.request_id);
  }
  const own = await told(await fetch(`${base}/check`));
  assert.ok(!seen.includes(own.request_id));
});

test("a caller's own request id is echoed when it has the form and replaced when it has not", async () => {
  assert.equal(requestId(MINE), MINE);
  for (const bad of [undefined, "", "x", MINE.toUpperCase(), `${MINE}0`, MINE.slice(1), "<script>", ["a"], `${MINE}\n`]) {
    const got = requestId(bad);
    assert.match(got, ID); assert.notEqual(got, bad);
  }
  // the front's function gives the same answer, member for member and header for header
  const front = await import(new URL("../../../../deploy/cloudflare/mcp-container/src/front.mjs", import.meta.url).href);
  for (const bad of ["x", MINE.toUpperCase()]) assert.match(front.requestId(bad), ID);
  assert.equal(front.requestId(MINE), MINE);
  for (const ran of [false, null] as const) for (const rpc of [undefined, -32000]) {
    const said = { error: "e", notDone: "nothing", ran, retryAfterS: 7, id: MINE };
    const here = refusal(503, said, { rpc }), there: Response = front.refusal(503, said, { rpc });
    assert.equal(there.status, here.status);
    assert.equal(await there.text(), JSON.stringify(here.body));
    assert.deepEqual(Object.fromEntries(there.headers), here.headers);
  }
  const kept = front.withRequestId(new Request("https://x.invalid/", { method: "POST", body: "b", headers: { "x-request-id": MINE } }));
  assert.equal(front.idOf(kept), MINE);
  const given = front.withRequestId(new Request("https://x.invalid/", { method: "POST", body: "b", headers: { "x-request-id": "no" } }));
  assert.match(given.headers.get("x-request-id"), ID); assert.equal(await given.text(), "b");
});
