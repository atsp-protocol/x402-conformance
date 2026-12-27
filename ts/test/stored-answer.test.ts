// XC-398: R2 and R35 accept a resent payment that is answered from the record of its one settlement, and nothing that only looks
// like it. The real checks, the suite's own facilitator double, a server of our own with one fault at a time.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { startRecordServer, type RecordFault } from "../example/record-server.js";
import { startGapServer } from "../example/gap-server.js";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { probe, type Result } from "../src/probe.js";
import { probeIdenticalPayment } from "../src/same-payment.js";

/** Both checks against one build. The probe pays once before its R2, so an earlier payment with the same request is always there. */
async function both(fault: RecordFault): Promise<{ r2: Result; r35: Result; r28: Result; ran: number; calls: string[] }> {
  const double = await startDouble(0), server = await startRecordServer(double.url, fault);
  try {
    const r2 = (await probe(server.url, double, { network: BASE_SEPOLIA, deadlineMs: 3_000 })).find((r) => r.check.startsWith("R2 "))!;
    const before = server.ran(), calls = double.calls.length;
    const [r35, r28] = await probeIdenticalPayment(server.url, double, { network: BASE_SEPOLIA });
    return { r2, r35, r28, ran: server.ran() - before, calls: double.calls.slice(calls).map((c) => c.path) };
  } finally { await server.close(); await double.close(); }
}
const d = (r: Result) => r.detail as any;
async function fails(fault: RecordFault, why: RegExp): Promise<void> {
  const { r2, r35 } = await both(fault);
  for (const r of [r2, r35]) {
    assert.equal(r.pass, false, `${fault}: ${JSON.stringify(r)}`); assert.equal(r.status, "fail");
    assert.match(d(r).error, /one payment was served (twice|8 times): /); assert.match(d(r).error, why, `${fault} ${r.check.slice(0, 3)}`);
    assert.equal(d(r).answered_from_record, undefined);
  }
}

test("R2 and R35 pass a server that answers a resent payment from its record", async () => {
  const { r2, r35, ran } = await both("");
  assert.equal(r2.pass, true, JSON.stringify(r2)); assert.equal(r35.pass, true, JSON.stringify(r35));
  assert.deepEqual([d(r2).first, d(r2).second], [200, 200]);
  assert.deepEqual([d(r35).served, d(r35).settle_calls, d(r35).successful_settles, ran], [8, 1, 1, 1], "eight copies, one settlement, one run");
});
test("an accepted second answer is named in the detail with who can get it again and with what cannot be told from a record", async () => {
  const { r2, r35 } = await both("");
  for (const r of [r2, r35]) {
    assert.equal(d(r).answered_from_record, true);
    assert.match(d(r).advice, /Whoever holds the signed payment can get this answer again/); assert.match(d(r).advice, /after a time.*bind the record to the request/);
    assert.match(d(r).not_seen, /same bytes cannot be told from a record.*a time or a counter/);
  }
});
test("R2 and R35 fail a server that serves twice from one verification", () => fails("one_verification", /does not name the one settlement/));
test("R2 and R35 fail a server that runs its handler again and answers something else", () => fails("handler_again", /not the first one, byte for byte/));
test("R2 and R35 fail a server that asks to settle a resent payment again and serves it", () => fails("settle_again", /called \/settle \d times for one payment/));
test("R2 and R35 fail a second answer that names no settlement or another one", async () => {
  for (const fault of ["no_name", "other_name", "first_no_name"] as const) await fails(fault, /does not name the one settlement/);
});
test("R2 and R35 fail a server that answers a new payment from the record of an earlier one", () => fails("by_request", /settled nothing, so what was served was not bought by it/));
test("a server that refuses every copy but one still passes R2 and R35", async () => {
  const { r2, r35 } = await both("refuses");
  assert.deepEqual([r2.pass, d(r2).first, d(r2).second, r35.pass, d(r35).served], [true, 200, 409, true, 1]);
  for (const r of [r2, r35]) assert.equal(d(r).answered_from_record, undefined, "nothing was answered twice");
});
test("R28 is not graded where R35 passes on more than one served copy, and its result names R35", async () => {
  const { r35, r28 } = await both("");
  assert.equal(r35.pass, true); assert.match(r28.check, /^R28 concurrent requests carrying one identical signed payment are served at most once and settled at most once$/);
  assert.deepEqual([r28.pass, r28.status, d(r28).graded_by, d(r28).served], [false, "not_applicable", "R35", 8]);
  assert.match(d(r28).reason, /R28 is deprecated and not graded here.*R35 grades this/);
  const refuses = await both("refuses");
  assert.deepEqual([refuses.r28.pass, refuses.r28.status], [true, "pass"], "one served copy: R28 says what it said");
  const again = await both("handler_again");
  assert.deepEqual([again.r28.status, again.r35.status], ["fail", "fail"]);
  assert.match(d(again.r28).error, /^one payment was served 8 times/);
});
test("R35 is graded from the requests of R28 and adds none", async () => {
  let asked = 0;
  const double = await startDouble(0), server = await startRecordServer(double.url, "");
  const real = globalThis.fetch;
  globalThis.fetch = ((...a: Parameters<typeof fetch>) => { if (String(a[0]).startsWith(server.url)) asked += 1; return real(...a); }) as typeof fetch;
  try {
    const rs = await probeIdenticalPayment(server.url, double, { network: BASE_SEPOLIA });
    assert.deepEqual(rs.map((r) => r.check.slice(0, 3)), ["R35", "R28"]);
    assert.equal(asked, 9, "one unpaid request and the eight copies, as at 2.0.0");
  } finally { globalThis.fetch = real; await server.close(); await double.close(); }
});
test("R35 fails a server that serves one copy and asks to settle more than once", async () => {
  const double = await startDouble(0), server = await startGapServer(double.url, "no_record", BASE_SEPOLIA);
  try {
    const [r35, r28] = await probeIdenticalPayment(server.url, double, { network: BASE_SEPOLIA });
    assert.equal(d(r35).served, 1, JSON.stringify(r35)); assert.equal(r35.pass, false); assert.equal(r28.pass, false);
    assert.match(d(r35).error, /called \/settle \d times for one identical payment/);
  } finally { await server.close(); await double.close(); }
});
