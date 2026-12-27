// XC-420: R15 and R33 on a route that is paid on POST. On loopback, behind the facilitator double.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDeliveryServer, type DeliveryFault } from "../example/delivery-server.js";
import { probeDelivery, type DeliveryOptions } from "../src/delivery.js";
import { startDouble, type Double } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { probeRefusedOrder } from "../src/refused-order.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const, BODY = '{"item": "none such"}';
const POST: DeliveryOptions = { method: "post", body: BODY };

async function on(fault: DeliveryFault, network: string, method: string, grade: (base: string, d: Double) => Promise<Result[]>) {
  const double = await startDouble(0), s = await startDeliveryServer(double.url, fault, network, 0, method);
  try {
    const [r] = await grade(s.base, double);
    return { r, d: r.detail as any, asked: s.asked, handled: s.handled, settled: double.successes.length };
  } finally { await s.close(); await double.close(); }
}

test("R33 catches a POST route that charges for a 422", async () => {
  for (const network of NETS) for (const fault of ["settle_unnamed", "settle_below_500"] as const) {
    const { r, d, settled } = await on(fault, network, "POST", (b, x) => probeRefusedOrder(`${b}/cannot`, x, { network, ...POST }));
    assert.deepEqual([r.status, d.status, d.settlements, settled, d.method], ["fail", 422, 1, 1, "POST"], JSON.stringify(r));
    assert.match(d.error, /refused with 422, the payment was settled, and the answer does not name the transaction/);
  }
  // the fault this task is for: asked with GET the same route is not there, so the check could not see it
  const { r } = await on("settle_unnamed", BASE_SEPOLIA, "POST", (b, x) => probeRefusedOrder(`${b}/cannot`, x, { network: BASE_SEPOLIA }));
  assert.equal(r.status, "unsupported");
});

test("R33 control: a POST route that charges nothing for a 422 passes", async () => {
  for (const network of NETS) {
    const { r, d, handled, settled } = await on("", network, "POST", (b, x) => probeRefusedOrder(`${b}/cannot`, x, { network, ...POST }));
    assert.deepEqual([r.status, d.status, d.settlements, settled, handled["/cannot"], d.method], ["pass", 422, 0, 0, 1, "POST"], JSON.stringify(r));
  }
});

test("R15 grades a POST route whose handler fails", async () => {
  const routes = (b: string) => ({ error: `${b}/fail`, redirect: `${b}/moved`, throws: `${b}/throws` });
  for (const network of NETS) {
    const good = await on("", network, "POST", (b, x) => probeDelivery(routes(b), x, { network, ...POST }));
    assert.deepEqual([good.r.status, good.settled, good.d.method], ["pass", 0, "POST"], JSON.stringify(good.r));
    assert.ok(!good.asked.some((a) => a.path === "/ok"), "a redirect is not followed");
    const bad = await on("settle_first", network, "POST", (b, x) => probeDelivery(routes(b), x, { network, ...POST }));
    assert.deepEqual([bad.r.status, bad.settled], ["fail", 3], JSON.stringify(bad.r));
  }
});

test("the body and its content type arrive as given, unpaid and paid", async () => {
  for (const [opts, method, type] of [[POST, "POST", "application/json"], [{ method: "PUT", body: "a=1", contentType: "application/x-www-form-urlencoded" }, "PUT",
    "application/x-www-form-urlencoded"], [{ method: "PATCH", body: "" , contentType: "text/plain" }, "PATCH", "text/plain"]] as [DeliveryOptions, string, string][]) {
    for (const grade of [(b: string, x: Double) => probeRefusedOrder(`${b}/cannot`, x, { network: BASE_SEPOLIA, ...opts }),
      (b: string, x: Double) => probeDelivery({ error: `${b}/fail` }, x, { network: BASE_SEPOLIA, ...opts })]) {
      const { r, asked } = await on("", BASE_SEPOLIA, method, grade);
      assert.equal(r.status, "pass", JSON.stringify(r));
      assert.deepEqual(asked.map((a) => [a.method, a.type, a.body, a.paid]), [false, true].map((paid) => [method, type, opts.body, paid]));
      assert.ok(!opts.body || !JSON.stringify(r).includes(opts.body), "the body is not repeated in the result");
    }
  }
  // what they can't send is refused before anything is sent
  const double = await startDouble(0), s = await startDeliveryServer(double.url, "", BASE_SEPOLIA, 0, "POST");
  try {
    for (const bad of [{ method: "DELETE" }, { method: "HEAD" }, { body: BODY }, { method: "GET", body: BODY }]) {
      await assert.rejects(probeRefusedOrder(`${s.base}/cannot`, double, bad), RangeError);
      await assert.rejects(probeDelivery({ error: `${s.base}/fail` }, double, bad), RangeError);
    }
    assert.deepEqual([s.asked, double.calls.filter((c) => c.path !== "/supported")], [[], []]);
  } finally { await s.close(); await double.close(); }
});

test("without a method both checks send what they sent before", async () => {
  for (const network of NETS) {
    const one = await on("", network, "GET", (b, x) => probeRefusedOrder(`${b}/refuses`, x, { network }));
    const two = await on("", network, "GET", (b, x) => probeDelivery({ error: `${b}/fail` }, x, { network }));
    for (const { r, d, asked } of [one, two]) {
      assert.equal(r.status, "pass", JSON.stringify(r));
      assert.deepEqual(asked.map((a) => [a.method, a.type, a.body, a.paid]), [["GET", undefined, "", false], ["GET", undefined, "", true]]);
      assert.ok(!("method" in d), "a GET names no method");
    }
  }
});
