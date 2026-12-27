// R11g: a payment for a cheaper POST body presented with a dearer body is refused before /settle.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeBodyBinding } from "../src/body-binding.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

const one = (rs: { check: string }[], id: string) => rs.find((r) => (r as any).check.split(" ")[0] === id)!;
async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { rs: await probeBodyBinding(srv.url, double, { network: BASE_SEPOLIA }), double }; }
  finally { await srv.close(); await double.close(); }
}
test("R11g control: a server that prices by request body passes the body control and refuses the cheaper payment", async () => {
  const { rs } = await run("");
  const r = one(rs, "R11g") as any;
  assert.equal(r.pass, true, JSON.stringify(rs, null, 1));
});
test("R11g catches a server that trusts the client's accepted requirements across bodies", async () => {
  const { rs, double } = await run("trust_body_client");
  const r = one(rs, "R11g") as any;
  assert.equal(r.pass, false, JSON.stringify(rs, null, 1));
  assert.ok(double.calls.some((c) => c.path === "/settle"));
});
test("R11g gate: a URL that is not priced by body fails without settling", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const rs = await probeBodyBinding(srv.url, double, { network: BASE_SEPOLIA, cheapBody: JSON.stringify({ tier: "cheap" }), expensiveBody: "not-json" });
    assert.equal((one(rs, "R11g") as any)?.pass ?? false, false);
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  } finally { await srv.close(); await double.close(); }
});
