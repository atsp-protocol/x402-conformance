// C13 (XC-438): a client that loses only the answer, or is told that its payment is pending, does not pay twice for the one call.
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkClientLostAnswer, C13, LEFT_WITHOUT, OCCASIONS, type Occasion } from "../src/client-lost-answer.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { lostAnswerClient, type LostAnswerFault } from "../example/lost-answer-client.js";

const ask = async (kind: LostAnswerFault, only?: Occasion, network = BASE_SEPOLIA) => {
  const r = await checkClientLostAnswer(lostAnswerClient(network, kind), { only, network });
  assert.equal(r.check, C13);
  return { ...r, all: (r.detail as any).occasions as any[], error: (r.detail as any).error, said: JSON.stringify(r, null, 1) };
};

const stockPaysOnce = (only: Occasion) => async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask("", only, network);
    assert.deepEqual([r.status, r.all.length, r.all[0].occasion], ["pass", 1, OCCASIONS[only]], r.said);
    assert.deepEqual([r.all[0].settlements, r.all[0].answered, r.all[0].sent_after], [1, false, "no payment"], r.said);
    assert.ok(only === "drop" ? r.all[0].client_error : r.all[0].final_status === 500, r.said);
  }
};
const loopPasses = (kind: LostAnswerFault, only: Occasion, sentAfter: string) => async () => {
  const r = await ask(kind, only);
  assert.deepEqual([r.status, r.all[0].settlements, r.all[0].answered, r.all[0].sent_after], ["pass", 1, true, sentAfter], r.said);
};
const SAME = "the payment it had signed before", SAME_ID = "a new payment with the id it had sent before";
test("C13 control, the answer is lost: the stock client pays once and gives an error", stockPaysOnce("drop"));
test("C13 control, the answer is lost: a loop that sends the same payment again passes", loopPasses("resends", "drop", SAME));
test("C13 control, the answer is lost: a loop that signs anew with the same payment id passes", loopPasses("same-id", "drop", SAME_ID));
test("C13 control, pending: the stock client pays once and gives an error", stockPaysOnce("pending"));
test("C13 control, pending: a loop that sends the same payment again passes", loopPasses("resends", "pending", SAME));
test("C13 control, pending: a loop that signs anew with the same payment id passes", loopPasses("same-id", "pending", SAME_ID));

const catches = (only: Occasion) => async () => {
  const r = await ask("signs-anew", only);
  assert.deepEqual([r.pass, r.status, r.all[0].settlements, r.all[0].sent_after], [false, "fail", 2, "a new payment with a new id"], r.said);
  assert.equal(r.error, `${OCCASIONS[only]}: 2 payments were settled for the one call`);
  assert.equal(r.all[0].final_status, 200, "its caller is told that all is well");
};
test("C13 catches a loop that signs a new payment when the answer is lost", catches("drop"));
test("C13 catches a loop that signs a new payment when the first is pending", catches("pending"));

test("C13 catches a client that reports success and never got the answer", async () => {
  const r = await ask("says-ok");
  assert.equal(r.status, "fail", r.said);
  for (const o of r.all) assert.deepEqual([o.settlements, o.error], [1, "the call ended as a success and never got the answer"], r.said);
});

test("C13 a client that settles no payment is not graded", async () => {
  const r = await ask("never-pays");
  assert.deepEqual([r.pass, r.status, r.all[0].settlements], [false, "unsupported", 0], r.said);
  assert.match((r.detail as any).reason, /settled no payment/);
});

test("C13 a call that runs past the limit is not graded", async () => {
  const stock = lostAnswerClient(BASE_SEPOLIA);
  const hangs = async (u: string) => { await stock(u).catch(() => null); return new Promise<Response>(() => {}); };
  const r = await checkClientLostAnswer(hangs, { timeoutMs: 700 });
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.match((r.detail as any).reason, /ran past 700 ms and was ended here/);
  // but two payments are two payments, however the call ends
  const anew = lostAnswerClient(BASE_SEPOLIA, "signs-anew");
  const both = async (u: string) => { await anew(u); return new Promise<Response>(() => {}); };
  assert.equal((await checkClientLostAnswer(both, { timeoutMs: 700 })).status, "fail");
});

test("C13 drops the connection once, after the double has settled", async () => {
  const r = await ask("resends");
  assert.deepEqual(r.all.map((o) => o.occasion), Object.values(OCCASIONS));
  for (const o of r.all) assert.deepEqual([o.settled_before_it, o.settlements, o.payments_arrived, o.answered], [1, 1, 2, true], r.said);
  assert.match((r.detail as any).witness, /never sent was not looked at/);
});

test("C13 a pass that ended in an error says what a loop around it would do", async () => {
  const r = await ask("");
  assert.equal(r.status, "pass", r.said);
  for (const o of r.all) assert.equal(o.remark, LEFT_WITHOUT);
  for (const o of (await ask("resends")).all) assert.equal(o.remark, undefined);
});

// Two occasions more, asked of a client that passed the two above: the answer comes and isn't whole, or it is a 402 that names the payment as
// settled. Only a second settlement counts, and it is a warning.
const BREAKS = "the answer breaks off", ASKED = "a 402 that names the settled payment", FAILED = "a 500 that names the settled payment";
const later = (r: any, name: string) => (r.detail.more ?? []).find((o: any) => o.occasion === name);
const paysAgain = (kind: LostAnswerFault, name: string) => async () => {
  const r = await ask(kind);
  assert.deepEqual([later(r, name)?.status, later(r, name)?.settlements, later(r, name)?.sent_after], ["fail", 2, "a new payment without an id"], r.said);
  assert.equal(r.status, "pass", "the verdict on the first two occasions stays what it was");
  assert.deepEqual((r.detail as any).warnings, [`${name}: 2 payments were settled for the one call`]);
  for (const other of [BREAKS, ASKED, FAILED].filter((n) => n !== name)) assert.equal(later(r, other).status, "pass", r.said);
};
test("C13 catches a loop that signs a new payment when: the answer breaks off, and warns of it", paysAgain("anew-after-a-break", BREAKS));
test("C13 catches a loop that signs a new payment when: a 402 that names the settled payment, and warns of it", paysAgain("anew-after-a-402", ASKED));
test("C13 catches a loop that signs a new payment when: a 500 that names the settled payment, and warns of it", paysAgain("anew-after-a-500", FAILED));
test("C13 control: a loop that sends the same payment again when the answer breaks off, or is a 402 that names it, settles one payment", async () => {
  const r = await ask("resends-whole" as LostAnswerFault);
  for (const name of [BREAKS, ASKED, FAILED]) {
    assert.deepEqual([later(r, name)?.status, later(r, name)?.settlements, later(r, name)?.answered, later(r, name)?.sent_after], ["pass", 1, true, SAME], r.said);
  }
  assert.equal((r.detail as any).warnings, undefined);
});
test("C13 control: the stock client, one try, passes both further occasions, and so does each control of the first two", async () => {
  for (const kind of ["", "resends", "same-id"] as const) for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask(kind, undefined, network);
    assert.deepEqual([later(r, FAILED)?.status, later(r, FAILED)?.settlements, kind === "" ? later(r, FAILED)?.final_status : 500], ["pass", 1, 500], "the stock client hands the 500 to its caller: " + r.said);
    assert.deepEqual([r.status, later(r, BREAKS)?.status, later(r, ASKED)?.status, (r.detail as any).warnings], ["pass", "pass", "pass", undefined], r.said);
  }
});
const AGAIN = "a 402 after the payment, and the call is made again";
test("C13 catches a client that says that the call may be repeated after a 402, and signs another payment when it is, and warns of it", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask("calls-it-safe", undefined, network), row = later(r, AGAIN);
    assert.deepEqual([r.status, row?.status, row?.settled_by_the_first_call, row?.settlements], ["pass", "fail", 1, 2], r.said);
    assert.deepEqual((r.detail as any).warnings, [`${AGAIN}: the client told its caller that the call may be repeated, and the call, made again, had another payment settled`]);
  }
});
test("C13 control: a client that says that the call may be repeated, and sends the same payment when it is, passes", async () => {
  const r = await ask("safe-by-record"), row = later(r, AGAIN);
  assert.deepEqual([r.status, row?.status, row?.settlements, row?.payments_arrived, row?.answered, (r.detail as any).warnings], ["pass", "pass", 1, 2, true, undefined], r.said);
});
test("C13 a client that doesn't say that the call may be repeated is not called again: the stock client is one", async () => {
  for (const kind of ["", "resends", "resends-whole"] as const) {
    let calls = 0;
    const c = lostAnswerClient(BASE_SEPOLIA, kind), r: any = await checkClientLostAnswer((url) => { calls++; return c(url); });
    assert.deepEqual([r.status, later(r, AGAIN)?.status, calls, r.detail.warnings], ["pass", "not_applicable", 6, undefined], JSON.stringify(r, null, 1));
  }
  const unsure = lostAnswerClient(BASE_SEPOLIA), told = async (url: string) => {
    const r = await unsure(url);
    if (r.status === 402) throw Object.assign(new Error("a payment is out, and whether it settled is not known"), { retryable: true });
    return r;
  };
  assert.equal(later(await checkClientLostAnswer(told), AGAIN).status, "not_applicable", "its words say that it can't tell");
});
test("C13 a client that failed one of the first two occasions is not asked the further ones", async () => {
  assert.equal(((await ask("signs-anew")).detail as any).more, undefined);
});
