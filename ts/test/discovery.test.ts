// D1 against a loopback Bazaar discovery API, and G1 against a loopback A2A agent whose paid skill mirrors an HTTP
// route behind the facilitator double (Base Sepolia). Each control passes and each faulty build is caught.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { badMoment, type Moment } from "./bad-moment.js";
import { startDouble } from "../src/double.js";
import { checkA2aMirrorsHttp, checkDiscovery } from "../src/discovery.js";
import { startA2aAgent, startDiscoveryServer, type A2aFault, type DiscoveryFault } from "../example/discovery-server.js";

async function d1(fault: DiscoveryFault) {
  const s = await startDiscoveryServer(fault);
  try { const [r] = await checkDiscovery(s.base); return { r, d: r.detail as any }; } finally { await s.close(); }
}
async function g1(fault: A2aFault) {
  const double = await startDouble(0);
  const s = await startA2aAgent(double.url, fault);
  try {
    const [r] = await checkA2aMirrorsHttp({ a2aUrl: `${s.base}/a2a`, httpUrl: `${s.base}/generate` });
    return { r, d: r.detail as any, settles: double.calls.filter((c) => c.path === "/settle").length };
  } finally { await s.close(); await double.close(); }
}

test("D1 control: a discovery API in the V2 section 8 shapes that honours limit and the network filter", async () => {
  const { r, d } = await d1("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal(d.items, 2);
  assert.equal(d.network_filter.off_network, 0);
});
test("D1 catches a discovery API whose items lack x402Version, lastUpdated and maxTimeoutSeconds", async () => {
  const { r, d } = await d1("v1_items");
  assert.equal(r.pass, false);
  assert.match(d.error, /lastUpdated is not an ISO 8601 timestamp/);
  assert.match(d.error, /x402Version is not a number/);
  assert.match(d.error, /maxTimeoutSeconds is not a number/);
});
test("D1 catches a discovery API that ignores limit and the network filter", async () => {
  const { r, d } = await d1("ignore_filters");
  assert.equal(r.pass, false);
  assert.match(d.error, /returned 3 items for limit=2/);
  assert.ok(d.network_filter.off_network > 0);
});
test("D1 gate: a facilitator with no discovery endpoints is unsupported, not failed", async () => {
  const double = await startDouble(0);
  try {
    const [r] = await checkDiscovery(double.url);
    assert.equal(r.status, "not_applicable");   // XC-497: its own answers show that it serves none, and they are optional
    assert.match(String((r.detail as any).reason), /serves no discovery endpoints; they are optional/);
  } finally { await double.close(); }
});

test("G1 control: an A2A agent's input-required task carries the HTTP route's PAYMENT-REQUIRED accepts, Base Sepolia", async () => {
  const { r, d, settles } = await g1("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal(d.state, "input-required");
  assert.deepEqual(d.a2a_accepts, d.http_accepts);
  assert.equal(settles, 0);
});
test("G1 catches an A2A agent whose requirements carry a different price from the HTTP 402, Base Sepolia", async () => {
  const { r, d } = await g1("stale_price");
  assert.equal(r.pass, false);
  assert.match(d.error, /differ from the HTTP 402/);
});
test("G1 catches an A2A agent that answers a failed task with the requirements only in text, Base Sepolia", async () => {
  const { r, d } = await g1("not_input_required");
  assert.equal(r.pass, false);
  assert.match(d.error, /not input-required/);
  assert.match(d.error, /x402.payment.required is missing/);
});

async function g1Beside(fault: A2aFault, moment: Moment) {
  const double = await startDouble(0), s = await startA2aAgent(double.url, fault), f = await badMoment(s.base, moment);
  try { const [r] = await checkA2aMirrorsHttp({ a2aUrl: `${f.base}/a2a`, httpUrl: `${f.base}/generate` }); assert.equal(f.hits(), 1); return { r, d: r.detail as any }; } finally { await f.close(); await s.close(); await double.close(); }
}
const toAgent: Moment["hit"] = (q) => q.path === "/a2a";
test("G1 fails no sound agent for an error, a limit or silence: it is not graded, and the reason names the status", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) {
    const { r, d } = await g1Beside("", { status, way, hit: toAgent });
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.ok(d.reason.startsWith(`message/send to the agent got no word: ${says}, and no task. `), d.reason);
  }
  const { r } = await g1Beside("", { status: 404, hit: toAgent });
  assert.equal(r.status, "fail", "a 404 is a plain word, and no task");
});
test("G1 catches another price in the task also when it comes with a 503", async () => {
  const { r, d } = await g1Beside("stale_price", { status: 503, way: "keep", hit: toAgent });
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.match(d.error, /differ from the HTTP 402/);
});
