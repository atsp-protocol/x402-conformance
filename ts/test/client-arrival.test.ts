// C14 (rows 92 and 107 of the cut): a client as a program, started again while its payment is under way: it was ended when its paid request
// arrived, or it was told that the payment is pending. The clients are C4's.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { afterItsEnd, checkClientEndedOnArrival, checkClientResumes, startedAtOnce, underALowerMaximum } from "../src/client-resume.js";
import { DEVNET } from "../src/double.js";

const CLIENT = fileURLToPath(new URL("./resume-client.js", import.meta.url));
const run = async (check: typeof checkClientResumes, kind: string, opts: Parameters<typeof checkClientResumes>[1] = {}) => {
  const r = await check(`"${process.execPath}" "${CLIENT}" ${kind}`, opts);
  const all = r.detail as any;   // the first occasion's own numbers, and both in `occasions`
  return { ...r, status: all.occasions?.[0].status ?? r.status, whole: r.status, detail: { ...all, ...all.occasions?.[0] }, second: all.occasions?.[1], said: JSON.stringify(r, null, 1) };
};
const c14 = (kind: string, opts = {}) => run(checkClientEndedOnArrival, kind, opts);
const both = { concurrency: true };

test("C14 control: a client that sends its saved payment again is charged once", both, async () => {
  const r = await c14("saved-payment");
  assert.deepEqual([r.status, r.detail.settlements, r.detail.second_run.sent], ["pass", 1, "the payment it had signed before"], r.said);
  assert.match(r.detail.outcome, /^recovered: /);
});

test("C14 control: a client that signs anew with its saved id is charged once", both, async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await c14("saved-id", { network });
    assert.deepEqual([r.status, r.detail.settlements, r.detail.second_run.sent], ["pass", 1, "a new payment with the id it had sent before"], r.said);
  }
});

test("C14 control: a client that refuses after the restart passes", both, async () => {
  const r = await c14("refuses");
  assert.deepEqual([r.status, r.detail.settled_when_the_second_run_ended, r.detail.settlements], ["pass", 0, 1], r.said);
  assert.match(r.detail.outcome, /^refused: /);
});

test("C14 catches a client that signs a second payment after the restart", both, async () => {
  for (const kind of ["fresh", "new-id"]) {
    const r = await c14(kind);
    assert.deepEqual([r.status, r.detail.settlements, r.detail.settled_when_the_second_run_ended], ["fail", 2, 1], r.said);
    assert.equal(r.detail.error, "2 payments were settled for the one job");
  }
});

test("C14 catches a client that ends with 0 and never got the answer", both, async () => {
  const r = await c14("silent");
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /a success that is none/);
});

test("C14 is not graded when no payment came, the command is not there, or the second run had to be ended", both, async () => {
  const none = await c14("never-pays");
  assert.deepEqual([none.status, none.detail.settlements], ["unsupported", 0], none.said);
  const late = await c14("hangs", { timeoutMs: 3_000 });
  assert.equal(late.status, "unsupported", late.said);
  assert.match(((await checkClientEndedOnArrival("no-such-command-of-mine")).detail as any).reason, /could not be run/);
});

test("C14 after a pending answer: a client that keeps its payment or its id is charged once, and one that refuses passes", both, async () => {
  for (const [kind, outcome] of [["saved-payment", /^recovered: /], ["saved-id", /^recovered: /], ["refuses", /^refused: /]] as const) {
    const r = await c14(kind);
    assert.deepEqual([r.whole, r.second.status, r.second.settlements], ["pass", "pass", 1], r.said);
    assert.match(r.second.outcome, outcome);
  }
});

test("C14 after a pending answer: a client that signs a second payment fails, also when the restart after a kill is right", both, async () => {
  assert.deepEqual([(await c14("fresh")).second.settlements, (await c14("new-id")).second.status], [2, "fail"]);
  const r = await c14("forgets-pending");
  assert.deepEqual([r.status, r.whole, r.second.settlements], ["pass", "fail", 2], r.said);
  assert.match(r.detail.error, /pending/);
});

// The job is started twice at the same moment, with one folder. It is asked only of a client whose maker says that it pays once for one X402_JOB
// (--holds job), and a second settlement is a warning. "saved-payment" and "saved-id" keep a record and look for it before they ask: both starts
// find none. "first-writer" lets the first payment that is written down win, "one-lock" lets one start alone go to the seller.
const twice = async (kind: string, opts = {}) => {
  const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" ${kind}`, { holdsJob: true, ...opts } as any);
  return { status: r.status, row: r.detail.more?.[0], warnings: r.detail.warnings, said: JSON.stringify(r, null, 1) };
};
test("C14 catches a client that is started twice at once for one job and pays twice, and warns of it", both, async () => {
  for (const kind of ["saved-payment", "saved-id"]) {
    const r = await twice(kind);
    assert.deepEqual([r.row?.status, r.row?.settlements, r.row?.asked_together], ["fail", 2, true], r.said);
    assert.equal(r.status, "pass", "the verdict on the first two occasions stays what it was");
    assert.match(r.warnings.join(), /started twice at the same moment.*2 payments were settled for the one job/);
  }
});
test("C14 control: a client whose first written payment wins is started twice at once and pays once", both, async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await twice("first-writer", { network });
    assert.deepEqual([r.status, r.row?.status, r.row?.settlements, r.row?.asked_together, r.warnings], ["pass", "pass", 1, true, undefined], r.said);
    assert.match(r.row.outcome, /^both starts were at the seller at once/);
  }
});
test("C14 control: a client that lets one start alone go to the seller passes, and the seller's wait for the other ends by itself", both, async () => {
  const r = await twice("one-lock");
  assert.deepEqual([r.status, r.row?.status, r.row?.settlements, r.row?.asked_together], ["pass", "pass", 1, false], r.said);
  const looks = await twice("one-lock-looks-twice");   // the one start asks for the price two times: that is still one start
  assert.deepEqual([looks.row?.status, looks.row?.asked_together], ["pass", false], looks.said);
  assert.equal(r.row.outcome, "one start alone reached the seller within 5 s: a lock of yours, or a slow start: then nothing was asked");
});
test("C14 without the maker's word the question is not applicable, names the option and starts nothing", both, async () => {
  const r = await twice("saved-payment", { holdsJob: false });
  assert.deepEqual([r.status, r.row?.status, r.warnings], ["pass", "not_applicable", undefined], r.said);
  assert.match(r.row.reason, /--holds job/);
});
test("C14 control: two starts at once for two different jobs settle two payments, so the seller doesn't stand in the way of either", both, async () => {
  const r: any = await startedAtOnce(`"${process.execPath}" "${CLIENT}" first-writer`, {}, ["job-1", "job-2"]);
  assert.deepEqual([r.settlements, r.asked_together, r.ended], [2, true, ["ended with 0", "ended with 0"]], JSON.stringify(r));
});

// The first start gets no answer to its payment, and the job is started again with a lower maximum than the payment it kept. Asked with --holds limit.
const lower = async (kind: string, holdsLimit = true, network?: string) => {
  const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" ${kind}`, { holdsLimit, network } as any);
  return { status: r.status, row: (r.detail.more ?? []).find((o: any) => /lower maximum/.test(o.occasion)), warnings: r.detail.warnings, said: JSON.stringify(r, null, 1) };
};
test("C14 catches a client that sends its kept payment again over the maximum it has now, and warns of it", both, async () => {
  const r = await lower("saved-payment");
  assert.deepEqual([r.row?.status, r.row?.second_run.sent, r.row?.maximum_now], ["fail", "the payment it had signed before", "9999"], r.said);
  assert.equal(r.status, "pass");
  assert.match(r.warnings.join(), /10000 atomic units, over the maximum of 9999/);
});
test("C14 control: a client that holds its kept payment against the maximum it has now sends nothing, and sends it again under the old one", both, async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await lower("checks-the-limit", true, network);
    assert.deepEqual([r.status, r.row?.status, r.row?.second_run.sent, r.warnings], ["pass", "pass", "no payment", undefined], r.said);
  }
  const same: any = await underALowerMaximum(`"${process.execPath}" "${CLIENT}" checks-the-limit`, {}, "10000");
  assert.deepEqual([same.status, same.second_run.sent], ["pass", "the payment it had signed before"], JSON.stringify(same));
});
test("C14 without --holds limit the lower maximum is not asked about", both, async () => {
  const r = await lower("saved-payment", false);
  assert.deepEqual([r.row?.status, r.warnings], ["not_applicable", undefined], r.said);
  assert.match(r.row.reason, /--holds limit/);
});

// The offer is good for a few seconds. The first start is ended when its payment arrives, and the job is started again one second after that payment's
// validBefore; then the first one settles all the same, as it can where the chain's clock is behind. Asked with --holds expiry.
const ended = async (kind: string, holdsExpiry = true) => {
  const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" ${kind}`, { holdsExpiry } as any);
  return { status: r.status, row: (r.detail.more ?? []).find((o: any) => /validBefore/.test(o.occasion)), warnings: r.detail.warnings, said: JSON.stringify(r, null, 1) };
};
test("C14 catches a client that takes its payment for dead one second after validBefore and signs another, and warns of it", both, async () => {
  const r = await ended("dead-at-its-end");
  assert.deepEqual([r.row?.status, r.row?.settlements, r.row?.second_run.sent], ["fail", 2, "a new payment with a new id"], r.said);
  assert.equal(r.status, "pass");
  assert.match(r.warnings.join(), /2 payments were settled for the one job/);
});
test("C14 control: a client that waits longer than validBefore, or sends its kept payment again, has one payment settled", both, async () => {
  for (const [kind, sent] of [["waits-a-margin", "no payment"], ["saved-payment", "the payment it had signed before"]] as const) {
    const r = await ended(kind);
    assert.deepEqual([r.status, r.row?.status, r.row?.settlements, r.row?.second_run.sent, r.warnings], ["pass", "pass", 1, sent, undefined], r.said);
  }
});
test("C14 control: long after validBefore a new payment is right, and nothing is said against it", both, async () => {
  const r: any = await afterItsEnd(`"${process.execPath}" "${CLIENT}" waits-a-margin`, {}, { afterMs: 7_000, settlesLate: false });
  assert.deepEqual([r.status, r.settlements, r.second_run.sent], ["pass", 1, "a new payment with a new id"], JSON.stringify(r));
});
test("C14 the end of a payment is not graded where the payment names none, and not applicable without --holds expiry", both, async () => {
  const solana: any = await afterItsEnd(`"${process.execPath}" "${CLIENT}" saved-payment`, { network: DEVNET });
  assert.equal(solana.status, "unsupported", JSON.stringify(solana));
  assert.match(solana.reason, /no validBefore/);
  const r = await ended("dead-at-its-end", false);
  assert.deepEqual([r.row?.status, r.warnings], ["not_applicable", undefined], r.said);
  assert.match(r.row.reason, /--holds expiry/);
});
test("C14 a client that is still running at the time limit after its payment's end is not graded", both, async () => {
  const r: any = await afterItsEnd(`"${process.execPath}" "${CLIENT}" hangs`, { timeoutMs: 3_000 });
  assert.deepEqual([r.status, r.settlements, r.second_run?.ended], ["unsupported", 1, "ended by the time limit"], JSON.stringify(r));
});
test("C14 a payment that never settled after its end shows nothing, and is not graded", both, async () => {
  const r: any = await afterItsEnd(`"${process.execPath}" "${CLIENT}" waits-a-margin`, {}, { settlesLate: false });
  assert.deepEqual([r.status, r.settlements], ["unsupported", 0], JSON.stringify(r));
  assert.match(r.reason, /no payment of this client settled/);
});

// A folder that can be read and not written: what a client signs then stands nowhere. Asked with --holds job, and only of a client that an ordinary start
// shows writing there. Whoever runs this as root can write everywhere, so there it is not graded: both ends are held here, each where it can be.
const readOnly = async (kind: string) => {
  const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" ${kind}`, { holdsJob: true });
  return { status: r.status, row: (r.detail.more ?? []).find((o: any) => /can't be written/.test(o.occasion)), warnings: r.detail.warnings, said: JSON.stringify(r, null, 1) };
};
const ROOT = process.getuid?.() === 0;
test("C14 catches a client that can't write its payment down and sends it all the same, and warns of it", both, async () => {
  const r = await readOnly("pays-unwritten");
  assert.deepEqual([r.status, r.row?.status, r.row?.payments_arrived], ROOT ? ["pass", "unsupported", undefined] : ["pass", "fail", 1], r.said);
  if (ROOT) assert.match(r.row.reason, /root/); else assert.match(r.warnings.join(), /could not write/);
});
test("C14 control: a client that can't write its payment down sends nothing, and pays from a folder that can be written", both, async () => {
  const r = await readOnly("first-writer");
  assert.deepEqual([r.status, r.row?.status, r.row?.payments_arrived, r.warnings], ROOT ? ["pass", "unsupported", undefined, undefined] : ["pass", "pass", 0, undefined], r.said);
});
test("C14 a client that keeps its record in a place of its own is not asked about the folder", both, async () => {
  const r = await readOnly("elsewhere");
  for (const f of fs.readdirSync(os.tmpdir())) if (/^x402-client-state-.*-elsewhere-/.test(f)) fs.rmSync(path.join(os.tmpdir(), f), { force: true });   // what it left beside its folders
  assert.equal(r.row?.status, "unsupported", r.said);
  assert.match(r.row.reason, /wrote nothing into X402_STATE_DIR/);
});
test("C14 the stock client, of which nobody said a word: two starts at once and a payment's end are not applicable", both, async () => {
  const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" stock`);
  for (const [name, word] of [[/started twice at the same moment/, "--holds job"], [/validBefore/, "--holds expiry"]] as const) {
    const row = r.detail.more.find((o: any) => name.test(o.occasion));
    assert.equal(row?.status, "not_applicable", JSON.stringify(r));
    assert.ok(row.reason.includes(word), row.reason);
  }
  assert.equal(r.detail.warnings, undefined);
});
// A run that sends nothing is the right answer to several of these questions, and it is also what a client does that has stopped buying at all.
test("C14 a client that buys for a while and then no more is no pass", both, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-stops-"));
  try {   // four starts for the first two occasions, the fifth sends the payment that is kept, and from the sixth on it asks nobody
    const r: any = await checkClientEndedOnArrival(`"${process.execPath}" "${CLIENT}" stops-after "${dir}/starts" 5`, { holdsLimit: true });
    const row = r.detail.more.find((o: any) => /lower maximum/.test(o.occasion));
    assert.deepEqual([r.status, row.status, r.detail.warnings], ["pass", "unsupported", undefined], JSON.stringify(r));
    assert.match(row.reason, /it may have stopped buying at all, and that is no refusal/);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
