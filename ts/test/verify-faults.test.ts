// R27: a refused or failed /verify buys nothing. Hand-rolled loopback servers behind the facilitator double; the
// control refuses cleanly, the faulty builds serve, settle or execute after the refusal.
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeVerifyFaults } from "../src/verify-faults.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try {
    const r = (await probeVerifyFaults(srv.url, double, { network: BASE_SEPOLIA, timeoutMs: 800, executed: srv.executed }))[0];
    return { r, srv, double };
  } finally { await srv.close(); await double.close(); }
}
const one = (rs: { check: string }[]) => rs[0];

test("R27 control: a server that refuses a failed /verify without serving, settling or executing passes", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const r = (await probeVerifyFaults(srv.url, double, { network: BASE_SEPOLIA, timeoutMs: 800, executed: srv.executed }))[0];
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal((r.detail as any).network, BASE_SEPOLIA);
  } finally { await srv.close(); await double.close(); }
});

test("R27 catches a server that serves content after a failed /verify", async () => {
  const { r } = await run("serve_after_verify_fail");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /content was served/);
});

test("R27 catches a server that calls /settle after a failed /verify", async () => {
  const { r } = await run("settle_after_verify_fail");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /\/settle was called/);
});

test("R27 catches a server whose handler runs before the paywall on a failed /verify", async () => {
  const { r } = await run("handler_before_paywall");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /handler executed/);
});
