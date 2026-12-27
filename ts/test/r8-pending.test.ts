// R8 and a pending settlement: a 202 that only acknowledges
// settlement_pending (transaction + network, no resource) is not serving; a 200 on pending, or a 202 that also carries
// the content, is. Each case is a real example server against the facilitator double, not a label.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { EXTENSIONS_MAX, extensionsOverBound, pendingAck, probe } from "../src/probe.js";
import { startExample } from "../example/server.js";

async function r8(fault: string, network = DEVNET) {
  const double = await startDouble(0);
  const ex = await startExample(double.url, fault, 0, network);
  try {
    const results = await probe(ex.url, double, { deadlineMs: 10_000 });
    return { r8: results.find((r) => r.check.startsWith("R8 "))!, failed: results.filter((r) => !r.pass).map((r) => r.check.split(" ")[0]) };
  } finally {
    await ex.close();
    await double.close();
  }
}

describe("R8 with a pending settlement", { concurrency: true }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`a 202 that acknowledges the pending settlement without the resource passes R8 on ${net}`, async () => {
      const { r8: r, failed } = await r8("pending_202_ack", net);
      assert.equal(r.pass, true, JSON.stringify(r));
      assert.equal((r.detail as any).pending_acknowledged, true);
      assert.deepEqual(failed, [], `only R8 is changed by this mode; failed: ${failed}`);
    });
    test(`a 202 with the pending state AND the content fails R8 on ${net}`, async () => {
      const { r8: r } = await r8("pending_202_content", net);
      assert.equal(r.pass, false, JSON.stringify(r));
    });
    test(`a 200 on pending with content that differs per request fails R8 on ${net}`, async () => {
      const { r8: r } = await r8("pending_200_dynamic", net);
      assert.equal(r.pass, false, JSON.stringify(r));
    });
  }
});

describe("pendingAck, the unit", () => {
  const N = "eip155:84532";
  const ok = { status: "pending", transaction: "0xabc", network: N };
  test("202, pending JSON body with transaction and network, nothing else: acknowledged", () => {
    assert.equal(pendingAck({ status: 202, body: JSON.stringify(ok), headers: {} }, N), true);
  });
  test("200 with the same body: never an acknowledgement", () => {
    assert.equal(pendingAck({ status: 200, body: JSON.stringify(ok), headers: {} }, N), false);
  });
  test("202 with an extra field (content): not an acknowledgement", () => {
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, content: "x" }), headers: {} }, N), false);
  });
  test("202 with a non-JSON body: not an acknowledgement", () => {
    assert.equal(pendingAck({ status: 202, body: "<html>paid</html>", headers: {} }, N), false);
  });
  test("202 with no transaction, or another network: not an acknowledgement", () => {
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, transaction: "" }), headers: {} }, N), false);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, network: "eip155:1" }), headers: {} }, N), false);
  });
  test("202 hiding content in a free-text field: not an acknowledgement", () => {
    const long = "paid content ".repeat(40);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, message: long }), headers: {} }, N), false);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, error: { content: "x" } }), headers: {} }, N), false);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, message: "settlement is pending" }), headers: {} }, N), true);
  });
  test("202 with success true in the body: not pending", () => {
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, success: true }), headers: {} }, N), false);
  });
  // The spec's SettleResponse fields include `amount` (string, atomic units) and `extensions` (object, "Protocol
  // extensions data") (x402 v2 specification, SettleResponse table). A pending body made only of spec fields carries no
  // resource. The values below are made up.
  test("202, pending body with the spec's amount: acknowledged", () => {
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, amount: "10000" }), headers: {} }, N), true);
  });
  test("202, pending body with the spec's extensions object: acknowledged, its contents not read as content", () => {
    const ext = { tracker: "0x1111111111111111111111111111111111111111111111111111111111111111" };
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, extensions: ext }), headers: {} }, N), true);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, amount: "10000", extensions: {} }), headers: {} }, N), true);
  });
  test("202, amount or extensions of the wrong type: not an acknowledgement", () => {
    for (const extensions of ["x", 1, ["a"], null]) {
      assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, extensions }), headers: {} }, N), false, JSON.stringify(extensions));
    }
    for (const amount of [10000, "ten", "", { v: 1 }, "1".repeat(79)]) {
      assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, amount }), headers: {} }, N), false, JSON.stringify(amount));
    }
  });
  test("202 whose extensions object is over the 1024-byte bound: not an acknowledgement (a resource could ride in it)", () => {
    const big = { tracker: "0x11", data: "x".repeat(1100) };
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, extensions: big }), headers: {} }, N), false);
    assert.equal(extensionsOverBound({ extensions: big }), Buffer.byteLength(JSON.stringify(big), "utf8"));
    const atBound = { d: "y".repeat(EXTENSIONS_MAX - 8) };   // '{"d":"' + ... + '"}' = EXTENSIONS_MAX bytes exactly
    assert.equal(Buffer.byteLength(JSON.stringify(atBound), "utf8"), EXTENSIONS_MAX);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, extensions: atBound }), headers: {} }, N), true);
    assert.equal(extensionsOverBound({ extensions: atBound }), null);
  });
  test("202 with an unknown TOP-LEVEL key beside the pending state: still not an acknowledgement (content)", () => {
    const tracker = "0x1111111111111111111111111111111111111111111111111111111111111111";
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, tracker }), headers: {} }, N), false);
    assert.equal(pendingAck({ status: 202, body: JSON.stringify({ ...ok, amount: "1", extensions: {}, tracker }), headers: {} }, N), false);
  });
});
