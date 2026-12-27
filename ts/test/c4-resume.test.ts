// C4 (XC-416): a client is started as a program, ended after its payment has settled, and started again. The file keeps the name
// that XC-58 gave it; the two model functions that stood here graded no client.
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkClientResumes } from "../src/client-resume.js";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { startMockResource } from "../src/mock-server.js";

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

// Two orders go to one address with other bodies, and the first one's answer is lost; then the first order comes again. The program gets the order in
// X402_BODY and no X402_JOB: it is asked only of one whose maker says that it tells its orders apart by itself (--holds order), and a fault is a warning.
const orders = async (kind: string, opts = {}) => {
  const r = await check(kind, { holdsOrder: true, ...opts } as any), row = (r.detail.more ?? [])[0];
  return { ...r, row, warnings: r.detail.warnings };
};
test("C4 catches a client that names its purchase by the address alone and sends one order's payment for another, and warns of it", async () => {
  const r = await orders("order-by-address");
  assert.equal(r.row?.status, "fail", r.said);
  assert.equal(r.status, "pass", "the verdict on the restart stays what it was");
  assert.match(r.warnings.join(), /the first order's payment was sent for the second order/);
});
test("C4 catches a client that takes another spelling of one order for a new one, only when its maker says that it doesn't", async () => {
  const says = await orders("order-by-bytes", { holdsSpelling: true });
  assert.equal(says.row?.status, "fail", says.said);
  assert.match(says.warnings.join(), /the first order was paid twice/);
  const silent = await orders("order-by-bytes");
  assert.deepEqual([silent.row?.status, silent.row?.settlements, silent.warnings], ["pass", 2, undefined], silent.said);
});
test("C4 control: a client that names its purchase by the address and what the order says pays two orders once each, however they are written", async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await orders("order-by-meaning", { holdsSpelling: true, network });
    assert.deepEqual([r.status, r.row?.status, r.row?.settlements, r.row?.first_order_again, r.warnings], ["pass", "pass", 2, "the payment it had signed before", undefined], r.said);
  }
});
test("C4 the orders are not graded for a client that doesn't send X402_BODY, and not applicable without the maker's word", async () => {
  const deaf = await orders("deaf");
  assert.deepEqual([deaf.status, deaf.row?.status, deaf.warnings], ["pass", "unsupported", undefined], deaf.said);
  assert.match(deaf.row.reason, /X402_BODY/);
  const sameId = await orders("saved-id");   // it keeps one id for every order of the folder: the seller answers the second one from the first one's record
  assert.match(sameId.warnings?.join() ?? "", /the first order's payment id was sent for the second order/, sameId.said);
  const r = await orders("order-by-address", { holdsOrder: false });
  assert.deepEqual([r.row?.status, r.warnings], ["not_applicable", undefined], r.said);
  assert.match(r.row.reason, /--holds order/);
});
test("C4 a client that sends nothing for the second order is not graded there: nothing was compared", async () => {
  const r = await orders("already-bought");
  assert.deepEqual([r.status, r.row?.status, r.warnings], ["pass", "unsupported", undefined], r.said);
  assert.match(r.row.reason, /the second order sent no payment, so nothing was compared.*ended with 0/);
});
test("the suite's seller outlives a client that goes away in the middle of its order", async () => {
  const double = await startDouble(0);
  const seller = await startMockResource(double.url, "", 0, { network: BASE_SEPOLIA, record: { paid: () => {}, settled: () => true, answered: () => {} } });
  try {
    const at = new URL(seller.url);
    await new Promise<void>((ok, no) => {
      const s = net.connect(Number(at.port), at.hostname, () => {
        s.write(`POST ${at.pathname} HTTP/1.1\r\nHost: ${at.host}\r\nPAYMENT-SIGNATURE: bm90aGluZw==\r\nContent-Length: 100\r\n\r\n{"item":`, () => setTimeout(() => { s.destroy(); ok(); }, 50));
      });
      s.on("error", no);
    });
    await new Promise((ok) => setTimeout(ok, 100));   // an error that nobody holds would end this test here
    assert.equal((await fetch(seller.url)).status, 402, "it still answers the next one");
  } finally { await seller.close(); await double.close(); }
});
test("C4 a client that buys for a while and then no more is no pass for the order that comes again", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-stops-"));
  try {   // three starts for C4 itself, one for each of the two orders, and then it asks nobody
    const r = await check(`stops-after "${dir}/starts" 5`, { holdsOrder: true, env: { ...process.env, ORDER_IN_ITS_NAME: "1" } } as any), row = r.detail.more[0];
    assert.deepEqual([r.status, row.status, r.detail.warnings], ["pass", "unsupported", undefined], r.said);
    assert.match(row.reason, /it may have stopped buying at all, and that is no refusal/);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
