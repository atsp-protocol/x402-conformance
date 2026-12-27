// R28: one identical signed payment sent concurrently buys at most one grant and reaches /settle once.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import type { Result } from "../src/probe.js";

const one = (rs: Result[]) => rs.find((r) => r.check.startsWith("R28 "))!;
async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { r: one(await probeIdenticalPayment(srv.url, double, { network: BASE_SEPOLIA })), double }; }
  finally { await srv.close(); await double.close(); }
}
test("R28 control: an atomic reservation settles and serves one identical concurrent payment once", async () => {
  const { r } = await run("same_atomic");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal((r.detail as any).settle_calls, 1);
});
test("R28 catches a server with no record: one identical payment reaches /settle more than once", async () => {
  const { r } = await run("no_record");
  assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  assert.match(String((r.detail as any).error), /called \/settle/);
});
test("R28 catches a server that re-settles an already settled payment concurrently", async () => {
  const { r } = await run("no_record");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.ok((r.detail as any).settle_calls >= 2);
});
test("R28 gate: a URL that is not a paid route settles nothing", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "same_atomic", BASE_SEPOLIA);
  try {
    const r = one(await probeIdenticalPayment(`${srv.base}/missing`, double, { network: BASE_SEPOLIA }));
    assert.equal(r.pass, false, JSON.stringify(r));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  } finally { await srv.close(); await double.close(); }
});
