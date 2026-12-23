// C4 (XC-416): a client is started as a program, ended after its payment has settled, and started again. The file keeps the name
// that XC-58 gave it; the two model functions that stood here graded no client.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkClientResumes } from "../src/client-resume.js";
import { DEVNET } from "../src/double.js";

const CLIENT = fileURLToPath(new URL("./resume-client.js", import.meta.url));
const check = async (kind: string, opts: Parameters<typeof checkClientResumes>[1] = {}) => {
  const r = await checkClientResumes(`"${process.execPath}" "${CLIENT}" ${kind}`, opts);
  return { ...r, detail: r.detail as any, said: JSON.stringify(r, null, 1) };
};

test("C4 control: a client that saved its payment id gets the answer and nothing is settled again", async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await check("saved-id", { network });
    assert.equal(r.status, "pass", r.said);
    assert.match(r.detail.outcome, /^recovered: /);
    assert.deepEqual([r.detail.settlements, r.detail.second_run.sent], [1, "a new payment with the id it had sent before"]);
  }
  const made = await check("id-of-the-job");   // an id that is made again, of the address and the job's name
  assert.deepEqual([made.status, made.detail.settlements], ["pass", 1], made.said);
});

test("C4 control: a client that saved its signed payment gets the answer and nothing is settled again", async () => {
  const r = await check("saved-payment");
  assert.equal(r.status, "pass", r.said);
  assert.match(r.detail.outcome, /^recovered: /);
  assert.deepEqual([r.detail.settlements, r.detail.second_run.sent], [1, "the payment it had signed before"]);
});

test("C4 control: a client that refuses with a code of its own passes as refused", async () => {
  const r = await check("refuses");
  assert.equal(r.status, "pass", r.said);
  assert.match(r.detail.outcome, /^refused: /);
  assert.deepEqual([r.detail.settlements, r.detail.second_run.ended, r.detail.second_run.sent], [1, "ended with 4", "no payment"]);
  // {"error": ...} on the last line is how the client command says the same thing, and it ends with 0
  const said = await check("reports");
  assert.equal(said.status, "pass", said.said);
  assert.match(said.detail.outcome, /^refused: /);
});

test("C4 catches a client that signs a fresh payment after a restart", async () => {
  const r = await check("fresh");
  assert.equal(r.status, "fail", r.said);
  assert.equal(r.detail.error, "2 payments were settled for the one job");
  assert.equal(r.detail.second_run.sent, "a new payment without an id");
});

test("C4 catches a client that sends a new id each time", async () => {
  const r = await check("new-id");
  assert.equal(r.status, "fail", r.said);
  assert.equal(r.detail.settlements, 2);
  assert.equal(r.detail.second_run.sent, "a new payment with a new id");
});

test("C4 catches a client that ends with 0 and never got the answer", async () => {
  const r = await check("silent");
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /^the second run ended with 0 and never got the answer/);
  assert.equal(r.detail.settlements, 1);
});

test("C4 is not graded when the first run sent no payment", async () => {
  const r = await check("never-pays");
  assert.deepEqual([r.status, r.pass, r.detail.settlements], ["unsupported", false, 0], r.said);
  assert.match(r.detail.reason, /ended with 3 and settled no payment/);
  // a second run that we had to end ourselves has refused nothing
  const late = await check("hangs", { timeoutMs: 3_000 });
  assert.equal(late.status, "unsupported", late.said);
  assert.match(late.detail.reason, /that is no refusal of its own/);
  const none = await checkClientResumes("no-such-command-of-mine");
  assert.match((none.detail as any).reason, /could not be run \(the shell ended with 127\)/);
});

test("C4 tells whether a second, separate order was paid for or answered from the first", async () => {
  for (const kind of ["saved-id", "id-of-the-job", "saved-payment"]) {
    assert.equal((await check(kind)).detail.second_order, "a second, separate order was paid for", kind);
  }
  const r = await check("id-of-the-address");
  assert.equal(r.status, "pass", "told, not graded");
  assert.equal(r.detail.second_order, "a second, separate order got the first one's answer, unpaid");
});

test("C4 the stock client without a record is charged twice", async () => {
  const r = await check("stock");
  assert.equal(r.status, "fail", r.said);
  assert.equal(r.detail.settlements, 2);
});
