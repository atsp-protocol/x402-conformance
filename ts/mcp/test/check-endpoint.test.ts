// XC-312: GET /check answers the MCP check tool's report, waits in the same queue and is held by the outbound guard.
// tests/test_openapi.py runs these by name.
import assert from "node:assert/strict";
import { createServer, type RequestListener, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { handler, installGuard, setResolveForTests, setSendForTests } from "../src/http.js";
import { setRunQueue } from "../src/paid.js";
import { queueFromEnv, RunQueue } from "../src/queue.js";

const client = globalThis.fetch;   // the caller's own fetch: the guard is for what the hosted process sends
const servers: Server[] = [];
after(() => { for (const s of servers) { s.closeAllConnections(); s.close(); } });
async function listen(f: RequestListener): Promise<string> {
  const s = createServer(f);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
const PR = Buffer.from(JSON.stringify({ x402Version: 2, error: "payment required",
  resource: { url: "https://a.example/paid", description: "d", mimeType: "application/json" },
  accepts: [{ scheme: "exact", network: "eip155:84532", amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] })).toString("base64");

test("GET /check answers the report the MCP check tool gives, from one unpaid GET", async () => {
  const seen: { method?: string; paid: boolean }[] = [];
  const target = await listen((q, r) => {
    seen.push({ method: q.method, paid: q.headers["payment-signature"] !== undefined });
    r.writeHead(402, { "PAYMENT-REQUIRED": PR, "content-type": "application/json" }).end("{}");
  });
  const base = await listen(handler);
  const url = `${target}/paid`;
  const res = await client(`${base}/check?url=${encodeURIComponent(url)}`);
  assert.equal(res.status, 200);
  assert.match(res.headers.get("content-type") ?? "", /^application\/json/);
  const http: any = await res.json();
  assert.deepEqual(seen, [{ method: "GET", paid: false }], "one unpaid GET");
  const rpc: any = await (await client(`${base}/mcp`, { method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call",
      params: { name: "x402_check_payment_required", arguments: { url } } }) })).json();
  const text: string = rpc.result.content[0].text;
  const mcp = JSON.parse(text.slice(text.indexOf('{\n "schema"')));
  assert.equal(http.via, "http");
  assert.equal(mcp.via, "mcp");
  // XC-346. The two reports come from two requests, and P12's detail holds how long its own request took: that
  // number is left out of the comparison, like the report's time. Each report must hold one, as a number.
  for (const r of [http, mcp]) {
    assert.equal(r.evidence.run_as, "hosted");
    delete r.via; delete r.run_at; delete r.evidence.run_at;
    const timed = r.results.filter((c: any) => String(c.check).startsWith("P12 "));
    assert.equal(timed.length, 1, "one P12 result");
    assert.equal(typeof timed[0].detail.ms, "number");
    delete timed[0].detail.ms;
  }
  assert.ok(http.results.length >= 7, "P1 to P7");
  assert.deepEqual(http, mcp, "the same report, but for the times and the entry point it names");
  for (const bad of ["/check", "/check?url=", "/check?url=ftp%3A%2F%2Fa.example%2F", "/check?url=nonsense",
    `/check?url=${encodeURIComponent(url)}&url=${encodeURIComponent(url)}`]) {
    const sentBefore: number = seen.length;
    const r = await client(base + bad);
    assert.equal(r.status, 400, bad);
    assert.match(((await r.json()) as any).error, /one url parameter/);
    assert.equal(seen.length, sentBefore, `${bad}: nothing is sent`);
  }
});

test("GET /check waits in the queue and is told to retry when no slot comes free", async () => {
  let open = 0, most = 0;
  const target = await listen((_q, r) => {
    most = Math.max(most, ++open);
    setTimeout(() => { open--; r.writeHead(402, { "PAYMENT-REQUIRED": PR }).end("{}"); }, 60);
  });
  const base = await listen(handler);
  const ask = () => client(`${base}/check?url=${encodeURIComponent(`${target}/paid`)}`);
  try {
    const q = new RunQueue(2, 60_000);
    setRunQueue(q);
    const all = await Promise.all(Array.from({ length: 5 }, ask));
    assert.deepEqual(all.map((r) => r.status), [200, 200, 200, 200, 200], "a surge waits and is answered");
    assert.equal(q.peak, 2);
    assert.equal(most, 2, "never more than the cap at the target");
    const full = new RunQueue(1, 30);
    setRunQueue(full);
    let release = () => {};
    const held = full.run(() => new Promise<void>((ok) => { release = ok; }));
    const busy = await ask();
    release();
    await held;
    assert.equal(busy.status, 503);
    assert.equal(busy.headers.get("retry-after"), "5");
    assert.match(((await busy.json()) as any).error, /busy/);
  } finally { setRunQueue(queueFromEnv({})); }
});

// Last: it replaces this process's fetch, as start() does in the hosted process.
test("GET /check reaches nothing private: the outbound guard holds it", async () => {
  const base = await listen(handler);
  const sent: string[] = [];
  setResolveForTests(async (h) => [h === "public.example" ? "93.184.216.34" : "127.0.0.1"]);
  setSendForTests(async (u) => { sent.push(String(u)); return new Response("{}", { status: 402, headers: { "PAYMENT-REQUIRED": PR } }); });
  installGuard();
  try {
    for (const u of ["http://169.254.169.254/latest/meta-data", "http://127.0.0.1:1/paid", "http://internal.example/paid"]) {
      const report: any = await (await client(`${base}/check?url=${encodeURIComponent(u)}`)).json();
      assert.deepEqual([report.results.length, report.results[0].pass], [1, false], u);
      assert.match(JSON.stringify(report.results[0].detail), /private or local/, u);
    }
    assert.deepEqual(sent, [], "nothing was sent");
    await client(`${base}/check?url=${encodeURIComponent("https://public.example/paid")}`);
    assert.deepEqual(sent, ["https://public.example/paid"], "control: a public address is sent");
  } finally { globalThis.fetch = client; }
});
