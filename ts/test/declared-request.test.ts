// XC-348: P14, the request a route is declared to take reaches the 402. A seller that refuses an empty or invalid body
// with 400 before it asks for payment does right, so P14 applies only when the caller declares the request: a method
// that takes a body, and that body. tests/test_payment_first.py holds the Python check to the same answers.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startHardenedServer, BASE_SEPOLIA, DEVNET } from "../example/hardened-server.js";
import { startDouble } from "../src/double.js";
import { NO_ALLOW, probeUnpaidHead } from "../src/head-unpaid.js";
import { checkPaymentRequired, declaredRequest } from "../src/resource.js";

const OFFER = { x402Version: 2, resource: { url: "http://127.0.0.1/order" }, accepts: [{ scheme: "exact", network: "eip155:84532",
  amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x000000000000000000000000000000000000dEaD",
  maxTimeoutSeconds: 300, extra: { name: "USDC", version: "2" } }] };
const PR = Buffer.from(JSON.stringify(OFFER)).toString("base64");
const VALID = JSON.stringify({ item: "report" });

/** A route paid on POST. A body that is no JSON object is refused with 400 before any payment is asked, which is right.
 * `declared` is what a valid body gets: 402 on a sound seller; 400, 404 or 405 on a faulty one. `head`: how HEAD is
 * answered. */
async function serve(declared = 402, head = "402") {
  const seen: [string, string][] = [];
  const srv = http.createServer(async (rq, rs) => {
    let raw = "";
    try { for await (const c of rq) raw += c; } catch { return; }
    seen.push([rq.method ?? "", raw]);
    const answer = (status: number, headers: Record<string, string>, body = "{}") => {
      rs.writeHead(status, { "content-type": "application/json", ...headers });
      rs.end(rq.method === "HEAD" ? undefined : body);
    };
    if (rq.method === "HEAD") return head === "402" ? answer(402, { "PAYMENT-REQUIRED": PR }) : answer(405, head === "405 with Allow" ? { allow: "GET, POST" } : {});
    if (rq.method !== "POST") return answer(402, { "PAYMENT-REQUIRED": PR });
    let ok = false;
    try { const v = JSON.parse(raw); ok = typeof v === "object" && v !== null && !Array.isArray(v); } catch { ok = false; }
    if (!ok) return answer(400, {}, '{"error":"the body must be a JSON object"}');
    if (declared === 402) return answer(402, { "PAYMENT-REQUIRED": PR });
    return answer(declared, declared === 405 ? { allow: "GET" } : {}, '{"error":"no"}');
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(srv.address() as AddressInfo).port}/order`, seen,
    close: () => new Promise<void>((ok) => { srv.closeAllConnections(); srv.close(() => ok()); }) };
}
const byId = (results: { check: string }[]) => Object.fromEntries(results.map((c) => [c.check.split(" ")[0], c as any]));

test("P14 a declared request answered 400 is a warning", async () => {
  for (const status of [400, 404, 405]) {
    const s = await serve(status);
    try {
      const got = byId((await checkPaymentRequired(s.url, { method: "POST", body: VALID })).results);
      assert.deepEqual([got.P14.pass, got.P14.severity], [false, "warning"], `${status}: never an error, the spec has no rule`);
      assert.deepEqual([got.P14.detail.http, got.P14.detail.method], [status, "POST"]);
      assert.ok(got.P14.detail.error.includes(`was answered ${status} where a 402 is due`));
      assert.deepEqual(s.seen, [["POST", VALID]], "no request is added");
      // P1 reads as before: such an answer is still "not a paid route at this time", and nothing else is said
      assert.equal(got.P1.status, "not_applicable");
      assert.deepEqual(Object.keys(got).sort(), ["P1", "P14"]);
    } finally { await s.close(); }
  }
});

test("P14 control", async () => {
  const s = await serve(402);
  try {
    const sound = (await checkPaymentRequired(s.url, { method: "POST", body: VALID })).results as any[];
    const got = byId(sound);
    assert.deepEqual([got.P14.pass, got.P14.severity], [true, "warning"]);
    assert.deepEqual([got.P14.detail.http, got.P14.detail.method], [402, "POST"]);
    assert.deepEqual(sound.filter((c) => !c.pass), []);
    // nothing declared: a GET run, a method alone, an empty body, white space. The seller refuses each POST with 400
    // and does right: P14 does not apply, and P1 reads as before.
    assert.equal("P14" in byId((await checkPaymentRequired(s.url)).results), false);
    for (const body of [undefined, "", " \n"]) {
      const r = byId((await checkPaymentRequired(s.url, { method: "POST", body })).results);
      assert.equal("P14" in r, false, `a 400 to ${JSON.stringify(body)} is never graded as a fault`);
      assert.equal(r.P1.status, "not_applicable");
    }
  } finally { await s.close(); }
  // the check itself: what it grades and what it leaves to P1
  assert.equal(declaredRequest(400, "GET", VALID), null);
  assert.equal(declaredRequest(400, "POST", undefined), null);
  for (const status of [200, 204, 302, 500, 503]) assert.equal(declaredRequest(status, "POST", VALID), null, `a ${status} is P1's to judge`);
  for (const status of [401, 403, 415, 422]) {
    const p14 = declaredRequest(status, "put", VALID) as any;
    assert.deepEqual([p14.pass, p14.severity, p14.detail.method], [false, "warning", "PUT"]);
  }
  // R16a notes a 405 that carries no Allow header, and keeps its verdict
  const head = async (how: string) => {
    const h = await serve(402, how);
    try { return (await probeUnpaidHead(h.url, { unpaidGetStatus: 402 }))[0] as any; } finally { await h.close(); }
  };
  const [bare, named, priced] = [await head("405"), await head("405 with Allow"), await head("402")];
  assert.deepEqual([bare.pass, named.pass, priced.pass], [true, true, true], "the verdict is unchanged");
  assert.deepEqual(bare.detail.warnings, [{ severity: "warning", warning: NO_ALLOW }]);
  assert.equal("warnings" in named.detail, false);
  assert.equal(named.detail.allow, "GET, POST");
  assert.equal("warnings" in priced.detail, false);
});

test("the hardened example passes P14", async () => {
  for (const network of [DEVNET, BASE_SEPOLIA]) {
    const double = await startDouble(0);
    const server = await startHardenedServer(double.url, network);
    try {
      // the request the route takes, a POST with a JSON object, is asked to pay
      const declared = (await checkPaymentRequired(server.url, { method: "POST", body: VALID })).results as any[];
      assert.equal(byId(declared).P14.pass, true, `${network}: ${JSON.stringify(declared.filter((c) => !c.pass))}`);
      assert.deepEqual(declared.filter((c) => !c.pass), [], network);
      // and a body it does not take is refused before any payment is asked: a 400, no offer, no call to the facilitator
      const calls = double.calls.length;
      const refused = await fetch(server.url, { method: "POST", body: "not json", headers: { "content-type": "application/json" } });
      assert.deepEqual([refused.status, refused.headers.get("payment-required")], [400, null], network);
      assert.equal(double.calls.length, calls, "nobody is asked to verify or settle anything");
    } finally { await server.close(); await double.close(); }
  }
});
