// C27: a client signs nothing for a paymentFlow it does not know, and takes authorization where upfront stands beside it. On loopback; nothing holds value.
import assert from "node:assert/strict";
import { test } from "node:test";
import { stockClient } from "../example/client-status-clients.js";
import { flowClient, type FlowKind } from "../example/flow-clients.js";
import { C27, checkClientFlows, type FlowClient, UNKNOWN_FLOW } from "../src/client-flow.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
async function run(client: FlowClient, network = EVM, timeoutMs = 10_000) {
  const r: any = await checkClientFlows(client, { network, timeoutMs });
  assert.deepEqual([r.check, r.severity], [C27, "warning"]);
  return { ...r, said: JSON.stringify(r, null, 1), by: Object.fromEntries((r.detail.cases ?? []).filter((c: any) => c.status).map((c: any) => [c.case, c.status])) };
}
const kind = (k: FlowKind, network = EVM) => run(flowClient(k), network);

test("C27 control: a client that knows two flows takes authorization, and signs nothing for a flow that nobody has", async () => {
  for (const network of [EVM, SVM]) {
    const r = await kind("knows_two", network);
    assert.deepEqual([r.status, r.by], ["pass", { both_flows: "pass", unknown_flow: "pass" }], r.said);
    assert.deepEqual(r.detail.cases.map((c: any) => c.paid_for), [["none named"], [], ["authorization"]], r.said);
  }
});
test("C27 control: the stock client passes", async () => {
  for (const network of [EVM, SVM]) {
    const r = await run(stockClient(network), network);
    assert.deepEqual([r.status, r.detail.cases.map((c: any) => c.paid_for)], ["pass", [["none named"], [], ["authorization"]]], r.said);
  }
});
test("C27 catches a client that signs a payment for a flow that nobody has, and names the rule it breaks", async () => {
  for (const network of [EVM, SVM]) {
    const r = await kind("never_looks", network);
    assert.deepEqual([r.status, r.by], ["fail", { both_flows: "pass", unknown_flow: "fail" }], r.said);
    assert.deepEqual(r.detail.cases[1].paid_for, [UNKNOWN_FLOW]);
    assert.deepEqual(r.detail.against, ["unknown_flow: a MUST NOT of version 2, 6.1"]);
  }
});
test("C27 catches a client that takes the offer that charges first though authorization stands beside it, and names the SHOULD", async () => {
  const r = await kind("likes_upfront"), both = await kind("first_offer");
  assert.deepEqual([r.status, r.by, r.detail.against], ["fail", { both_flows: "fail", unknown_flow: "pass" }, ["both_flows: a SHOULD of version 2, 6.1, and of the scheme exact"]], r.said);
  assert.deepEqual([both.status, both.detail.against.length], ["fail", 2], both.said);
});
test("C27: a client that pays neither of two offers is right, and one that pays nothing, or does not come back, is not graded", async () => {
  let n = 0;
  const shy = await run(async (url) => { if (++n === 3) { await fetch(url); throw new Error("two offers: I ask first"); } return flowClient()(url); });
  assert.deepEqual([shy.status, shy.detail.compared, shy.detail.cases.at(-1).case], ["pass", ["unknown_flow", "both_flows"], "control_again"], shy.said);
  let k = 0;
  const stops = await run(async (url) => { if (++k > 1) { await fetch(url); throw new Error("no more today"); } return flowClient()(url); });
  assert.deepEqual([stops.status, /may have stopped buying at all/.test(stops.detail.reason)], ["unsupported", true], stops.said);
  assert.match((await run(async () => { throw new Error("I pay nobody"); })).detail.reason, /names no paymentFlow, so nothing was graded/);
  let m = 0;
  const hangs = await run(async (url) => (++m > 1 ? fetch(url).then(() => new Promise(() => {})) : flowClient()(url)), EVM, 400);
  assert.equal(hangs.status, "unsupported", hangs.said);
});
