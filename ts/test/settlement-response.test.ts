// R30: PAYMENT-RESPONSE is a well-formed SettlementResponse (transaction, network, failure reporting).
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeSettlementResponse } from "../src/settlement-response.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { r: (await probeSettlementResponse(srv.url, double, { network: BASE_SEPOLIA }))[0], double }; }
  finally { await srv.close(); await double.close(); }
}
test("R30 control: a well-formed PAYMENT-RESPONSE passes", async () => {
  const { r } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
});
test("R30 catches a PAYMENT-RESPONSE with an empty transaction", async () => {
  const { r } = await run("empty_tx");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(JSON.stringify(r.detail), /transaction is missing or empty/);
});
test("R30 catches a PAYMENT-RESPONSE naming another network", async () => {
  const { r } = await run("wrong_network");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(JSON.stringify(r.detail), /network is/);
});
test("R30 catches a success PAYMENT-RESPONSE on a failed settlement", async () => {
  const { r } = await run("success_on_failed_settle");
  assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  assert.match(JSON.stringify(r.detail), /failed settlement served content/);
});
