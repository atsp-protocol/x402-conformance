// XC-581: a shop whose offer names the flow "upfront" is settled before its handler runs (V2 6.1), so a /settle before a 5xx is right there. R36
// asks it instead whether the failed answer names the transaction, and R15 does not apply. On loopback, behind the facilitator double.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { startDeliveryServer } from "../example/delivery-server.js";
import { BASE_SEPOLIA, DEVNET, startUpfrontServer, type UpfrontFault } from "../example/upfront-server.js";
import { probeDelivery, R15, R36 } from "../src/delivery.js";
import { startDouble } from "../src/double.js";
import { probeRefusedOrder } from "../src/refused-order.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;
const ROUTES = ["fail", "moved", "throws"];

async function run(network: string, fault: UpfrontFault = "", routes = ROUTES) {
  const double = await startDouble(0), s = await startUpfrontServer(double.url, fault, network);
  try {
    const at = (p: string) => routes.includes(p) ? `${s.base}/${p}` : undefined;
    const [r15, r36] = await probeDelivery({ error: at("fail"), redirect: at("moved"), throws: at("throws") }, double, { network });
    assert.deepEqual([r15.check, r36.check], [R15, R36], "the ids and their published words stay");
    const [r33] = await probeRefusedOrder(`${s.base}/refuses`, double, { network });
    return { r15, r36, r33, d: r36.detail as any };
  } finally { await s.close(); await double.close(); }
}

test("R36 control: a stock upfront shop that settles before its handler and names the transaction in the failed answer passes", async () => {
  for (const network of NETS) {
    const { r15, r36, r33, d } = await run(network);
    assert.equal(r36.status, "pass", JSON.stringify(r36));
    for (const c of [d.cases.error, d.cases.throws]) assert.deepEqual([c.flow, c.status, c.charged, c.transaction_named], ["upfront", 500, 1, true]);
    assert.match(d.basis, /settlement comes before the resource/);
    assert.match(d.redirect.note, /settled before the handler runs/);
    assert.equal(r15.status, "not_applicable", "R15 has a question for the authorization flow alone");
    assert.match((r15.detail as any).reason, /upfront or escrow flow, which settles before the handler runs/);
    assert.equal(r33.status, "pass", JSON.stringify(r33));
  }
});

test("R36 catches an upfront shop whose failed answer says nothing of the money", async () => {
  for (const network of NETS) {
    const { r15, r36, r33, d } = await run(network, "says_nothing");
    assert.equal(r36.status, "fail", network);
    assert.deepEqual([d.cases.error.transaction_named, d.cases.throws.transaction_named], [false, false]);
    assert.match(d.error, /^error: the payment was settled before the handler ran, .*does not name the transaction.*; throws: the payment was settled/);
    assert.equal(r15.status, "not_applicable");
    assert.equal(r33.status, "fail", "R33 asks the same of a refusal with a 4xx");
    for (const only of ["fail", "throws"]) assert.equal((await run(network, "says_nothing", [only])).r36.status, "fail", only);
  }
});

test("R36 and R15 ask a route of the authorization flow the old question, also beside an upfront route", async () => {
  const double = await startDouble(0), upfront = await startUpfrontServer(double.url, "", BASE_SEPOLIA), early = await startDeliveryServer(double.url, "settle_first", BASE_SEPOLIA);
  try {
    // settle_first names the transaction in its failed answer: in the authorization flow that is no excuse
    const [r15, r36] = await probeDelivery({ error: `${upfront.base}/fail`, throws: `${early.base}/throws` }, double, { network: BASE_SEPOLIA });
    assert.deepEqual([r15.status, r36.status], ["fail", "fail"]);
    for (const r of [r15, r36]) assert.equal((r.detail as any).error, "throws: the server called /settle for a request it did not serve (answered 500)");
  } finally { await early.close(); await upfront.close(); await double.close(); }
});

test("the same stock shop on the authorization flow and on upfront: R36 is red on neither", async () => {
  for (const network of NETS) {
    for (const flow of ["authorization", "upfront"] as const) {
      const double = await startDouble(0), s = await startUpfrontServer(double.url, "", network, 0, flow);
      try {
        const r36 = (await probeDelivery({ error: `${s.base}/fail`, throws: `${s.base}/throws` }, double, { network }))[1], { error, throws } = (r36.detail as any).cases;
        assert.equal(r36.status, "pass", `${network} ${flow}: ${JSON.stringify(r36)}`);
        assert.deepEqual([error.charged, throws.charged], flow === "upfront" ? [1, 1] : [0, 0]);
      } finally { await s.close(); await double.close(); }
    }
  }
});
