// R31: duplicate or conflicting PAYMENT-SIGNATURE headers are refused before any settlement.
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { r: (await probeDuplicateHeaders(srv.url, double, { network: BASE_SEPOLIA }))[0], double }; }
  finally { await srv.close(); await double.close(); }
}
test("R31 control: a server that refuses duplicate payment headers with a structured 400 passes", async () => {
  const { r } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
});
test("R31 catches a server that accepts a conflicting duplicate PAYMENT-SIGNATURE header", async () => {
  const { r } = await run("accept_conflicting");
  assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  assert.match(String((r.detail as any).error), /called \/settle|served content/);
});
test("R31 gate: a URL that is not a paid route is unsupported and settles nothing", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const r = (await probeDuplicateHeaders(`${srv.base}/missing`, double, { network: BASE_SEPOLIA }))[0];
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  } finally { await srv.close(); await double.close(); }
});
test("R31 records duplicate identical values and rejects them", async () => {
  const { r } = await run("");
  const d = r.detail as any;
  assert.ok(d.cases.identical_valid, JSON.stringify(d));
  assert.equal(d.cases.identical_valid.status, 400);
});
