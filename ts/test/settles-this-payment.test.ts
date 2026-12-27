// XC-484: R1 holds the settlement against the payment it sent. Before, it passed whenever the server had asked the double anything: a
// shop that asks /verify, serves and never settles was green, and the buyer was never charged. The settlement that counts is the one of
// the payment that was sent, which the double names by what the payment is.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import { probe, type Result } from "../src/probe.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startRecordServer } from "../example/record-server.js";

const of = (id: string, rs: Result[]) => rs.find((r) => r.check.startsWith(`${id} `))!;
const status = (r: Result) => r.status ?? (r.pass ? "pass" : "fail");

async function gap(fault: GapFault, network: Network): Promise<{ results: Result[]; settles: number; ms: number }> {
  const double = await startDouble(0);
  const s = await startGapServer(double.url, fault, network);
  const t = Date.now();
  try {
    const results = await probe(s.url, double, { network, deadlineMs: 5_000 });
    return { results, settles: double.calls.filter((c) => c.path === "/settle").length, ms: Date.now() - t };
  } finally { await s.close(); await double.close(); }
}

test("R1 fails a shop that never settles the payment it was sent", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) {
    const { results, settles } = await gap("verify_only", network);
    const r1 = of("R1", results);
    assert.equal(status(r1), "fail", `${network}: ${JSON.stringify(r1.detail)}`);
    assert.equal((r1.detail as any).settled_this_payment, false);
    assert.match(String((r1.detail as any).error), /the payment that was sent was not settled within \d+ ms of the answer: the double saw 1 \/verify and 0 \/settle call\(s\) for it by then, so the buyer was not charged by then\. Settle before you answer, or declare the flow that settles later\./);
    assert.equal(settles, 0, "this shop never asks /settle, whatever it is sent");
    // and R10 sees that the shop wrote the PAYMENT-RESPONSE itself: it says success and names no settlement of this payment
    const r10 = of("R10", results);
    assert.equal(status(r10), "fail", JSON.stringify(r10.detail));
    assert.match(String((r10.detail as any).error), /names (a transaction that is not|no transaction)/);
  }
});

test("a late settlement and a stored answer of this payment pass", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) {
    const late = await gap("settle_late", network);
    const r1 = of("R1", late.results);
    assert.equal(status(r1), "pass", `${network}: ${JSON.stringify(r1.detail)}`);
    assert.equal((r1.detail as any).settled_this_payment, true);
    assert.equal((r1.detail as any).settled_after_the_answer, true, "it settled 400 ms after it answered, and R1 waited for it");
    assert.match(String((r1.detail as any).note), /the answer left before the settlement's own answer was known/, "told in the result, never a verdict");
    // a sound shop that settles before it answers is not made to wait, and its result says no more than it did
    const sound = await gap("same_atomic", network);
    const s1 = of("R1", sound.results);
    assert.equal(status(s1), "pass");
    assert.deepEqual([(s1.detail as any).settled_this_payment, (s1.detail as any).settled_after_the_answer], [true, undefined]);
  }
  // a shop that answers a payment it has seen from its record still settles the first one it is sent: R1 passes it (XC-398)
  const double = await startDouble(0);
  const record = await startRecordServer(double.url);
  try {
    const rs = await probe(record.url, double, { deadlineMs: 5_000 });
    assert.equal(status(of("R1", rs)), "pass", JSON.stringify(of("R1", rs).detail));
    assert.equal(status(of("R2", rs)), "pass", "and its second answer of one payment is the stored one");
  } finally { await record.close(); await double.close(); }
});
