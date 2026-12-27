// R16a: an unpaid HEAD on a paid route is answered 402 like GET, and the protected handler never runs. A server on
// @x402/core behind the facilitator double on loopback, on Solana devnet and Base Sepolia.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import http from "node:http";
import { encodePaymentRequiredHeader } from "@x402/core/http";
import { startDouble } from "../src/double.js";
import { headNeedsPermission, probeUnpaidHead } from "../src/head-unpaid.js";
import { BASE_SEPOLIA, DEVNET, startUnpaidHeadServer, type UnpaidHeadFault } from "../example/head-unpaid-server.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;

async function run(fault: UnpaidHeadFault, network: string) {
  const double = await startDouble(0);
  const s = await startUnpaidHeadServer(double.url, fault, network);
  try {
    const [r] = await probeUnpaidHead(s.url);
    return { r, d: r.detail as any, handled: s.handled, settles: double.calls.filter((c) => c.path === "/settle").length };
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`R16a control: a paywall that covers HEAD answers it 402 and the handler never runs, ${name}`, async () => {
    const { r, d, handled, settles } = await run("", net);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(d.head_status, 402);
    assert.ok(d.head_offers > 0);
    assert.equal(handled, 0);
    assert.equal(settles, 0);
  });
  test(`R16a catches a paywall that matches only GET, so HEAD reaches the handler for free (head_bypass), ${name}`, async () => {
    const { r, d, handled } = await run("head_bypass", net);
    assert.equal(r.pass, false);
    assert.equal(d.head_status, 200);
    assert.equal(handled, 1, "the protected handler ran with no payment");
    assert.match(d.error, /reached the protected handler/);
  });
  test(`R16a control: a router that refuses HEAD with 405 and Allow: GET never reaches the handler, ${name}`, async () => {
    const { r, d, handled, settles } = await run("head_refused", net);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(d.head_status, 405);
    assert.equal(d.allow, "GET");
    assert.equal(handled, 0);
    assert.equal(settles, 0);
  });
  test(`R16a control: a URL that is not a paid route grades nothing, ${name}`, async () => {
    const double = await startDouble(0);
    const s = await startUnpaidHeadServer(double.url, "", net);
    try {
      const [r] = await probeUnpaidHead(s.url.replace("/paid", "/free"));
      assert.equal(r.status, "unsupported");
    } finally { await s.close(); await double.close(); }
  });
}

test("R16a off loopback: the unpaid HEAD is not a GET, so it needs the operator's permission (XC-110)", () => {
  assert.equal(headNeedsPermission("https://testnet.example.com/paid"), true);
  assert.equal(headNeedsPermission("https://testnet.example.com/paid", "  "), true);
  assert.equal(headNeedsPermission("https://testnet.example.com/paid",
    "https://github.com/atsp-protocol/x402-conformance/issues/1"), false);
  assert.equal(headNeedsPermission("http://127.0.0.1:4020/paid"), false);
  assert.equal(headNeedsPermission("http://localhost:4020/paid"), false);
});

// XC-146: a route's GET and HEAD 402 answers, each with its own bazaar discovery info (null: no extensions).
const QUERY = { type: "http", method: "GET", queryParams: { city: "Zurich" } };
const BODY = { type: "http", method: "POST", bodyType: "json", body: { city: "Zurich" } };

async function bazaarServer(routes: Record<string, [unknown, unknown]>) {
  const hits: string[] = [];
  const pr = (inp: unknown) => encodePaymentRequiredHeader({ x402Version: 2, resource: { url: "http://127.0.0.1/paid" },
    accepts: [{ scheme: "exact", network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
      payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", amount: "1000", maxTimeoutSeconds: 60,
      extra: { name: "USDC", version: "2" } }],
    ...(inp ? { extensions: { bazaar: { info: { input: inp }, schema: { type: "object" } } } } : {}) } as any);
  const srv = http.createServer((rq, rs) => {
    hits.push(`${rq.method} ${rq.url}`);
    const [g, h] = routes[rq.url ?? ""];
    rs.writeHead(402, { "content-type": "application/json", "payment-required": pr(rq.method === "HEAD" ? h : g) });
    rs.end(rq.method === "HEAD" ? undefined : "{}");
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(srv.address() as any).port}`, hits, close: () => new Promise((ok) => srv.close(ok)) };
}

test("R16a bazaar mismatch: GET info says GET with queryParams, HEAD says POST with a body: a warning line names both, R16a passes, only GET and HEAD are sent", async () => {
  const s = await bazaarServer({ "/paid": [QUERY, BODY] });
  try {
    const [r] = await probeUnpaidHead(s.url + "/paid");
    const d = r.detail as any;
    assert.equal(r.pass, true, JSON.stringify(r));
    assert.equal(d.warnings.length, 1, JSON.stringify(d));
    const [w] = d.warnings;
    assert.deepEqual([w.severity, w.get, w.head],
      ["warning", { method: "GET", shape: "queryParams" }, { method: "POST", shape: "body" }]);
    assert.match(w.warning, /GET says GET with queryParams, HEAD says POST with body/);
    assert.deepEqual(s.hits, ["GET /paid", "HEAD /paid"]);
  } finally { await s.close(); }
});

test("R16a bazaar mismatch: with the caller's GET status and PAYMENT-REQUIRED, only the HEAD is sent and the two are still compared", async () => {
  const s = await bazaarServer({ "/paid": [QUERY, BODY] });
  try {
    const get = await fetch(s.url + "/paid"); await get.arrayBuffer();
    const [r] = await probeUnpaidHead(s.url + "/paid",
      { unpaidGetStatus: get.status, unpaidGetPaymentRequired: get.headers.get("payment-required") });
    const [w] = (r.detail as any).warnings;
    assert.deepEqual([w.get, w.head], [{ method: "GET", shape: "queryParams" }, { method: "POST", shape: "body" }]);
    assert.deepEqual(s.hits, ["GET /paid", "HEAD /paid"]);
  } finally { await s.close(); }
});

test("R16a bazaar agree: agreeing info, no bazaar info, info on one answer only, or no GET header from the caller: no warning line and no extra request", async () => {
  const s = await bazaarServer({ "/agree": [BODY, BODY], "/none": [null, null], "/get-only": [QUERY, null],
    "/case": [{ ...QUERY, method: "get" }, QUERY], "/nohdr": [QUERY, BODY] });
  try {
    for (const route of ["/agree", "/none", "/get-only", "/case"]) {
      const [r] = await probeUnpaidHead(s.url + route);
      assert.equal(r.pass, true, route);
      assert.equal((r.detail as any).warnings, undefined, route);
    }
    const [r] = await probeUnpaidHead(s.url + "/nohdr", { unpaidGetStatus: 402 });
    assert.equal((r.detail as any).warnings, undefined, "no GET header to compare with");
    assert.deepEqual(s.hits, ["GET /agree", "HEAD /agree", "GET /none", "HEAD /none", "GET /get-only", "HEAD /get-only",
      "GET /case", "HEAD /case", "HEAD /nohdr"]);
  } finally { await s.close(); }
});
