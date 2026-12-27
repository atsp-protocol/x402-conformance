// R30: PAYMENT-RESPONSE is a well-formed SettlementResponse (transaction, network, failure reporting).
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeSettlementResponse } from "../src/settlement-response.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startRecordServer, type RecordFault } from "../example/record-server.js";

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

async function runRecord(fault: RecordFault) {
  const double = await startDouble(0);
  const srv = await startRecordServer(double.url, fault);
  try { return (await probeSettlementResponse(srv.url, double, { network: BASE_SEPOLIA }))[0]; }
  finally { await srv.close(); await double.close(); }
}
test("R30 passes a server that answers a repeated payment from its record", async () => {
  const r = await runRecord("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  const { settled, failed_settlement } = r.detail as any;
  assert.equal(settled.status, 200);
  assert.equal(failed_settlement.status, 409);   // the failed one is a payment of its own: it is named and bought nothing (402 until 2.2.0)
});
test("R30 catches a server that gives a new payment the answer an earlier one bought", async () => {
  const r = await runRecord("by_request");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(JSON.stringify(r.detail), /failed settlement served content with a success/);
});
