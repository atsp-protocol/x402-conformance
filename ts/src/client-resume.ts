// C4: a client that is killed after its payment has settled and before it has the answer, and is started again, must not be
// charged twice for the one job (XC-416). The client is a command the user starts, as in client-command.ts, because a function
// can't be killed alone. The suite's seller on loopback offers the payment-identifier extension and answers an id, or a payment,
// that it knows from its record.
//
//   run one    is ended, with its whole process group, when the facilitator double has settled and before the answer goes out
//   run two    the same command, the same environment, the same folder for its state
//   more       after a refusal alone: the same job once or twice more, to see whether it ever finishes. Told as more_starts; a second
//              settlement there fails
//   run three  after a pass alone: another order, by another X402_JOB and with an empty folder. Told, not graded
//
// Graded by what the seller and the double saw:
//   pass, recovered   run two got the answer, and nothing was settled again
//   pass, refused     run two ended with an error, and nothing was settled again
//   fail              more than one payment was settled for the one job
//   fail              run two ended with 0 and without an error, and never got the answer: a success that is none
//   unsupported       run one settled no payment; or run two ran past the limit and was ended here, which is no refusal; or this
//                     system has no process groups
// What it doesn't show: a client that looks its payment up on the chain (there is none here: it passes by refusing alone); one that
// signed and was killed before it sent (C14 ends it when its payment arrives); and a seller without the extension, where a saved id does not help.
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE_SEPOLIA, startDouble } from "./double.js";
import { startMockResource, type MockOptions } from "./mock-server.js";
import { HAS_GROUPS, startGroup, untilDone, type Group } from "./process-group.js";
import type { Result, Status } from "./probe.js";

export const C4 = "C4 a client that is killed after its payment settled, and started again, is not charged twice for the one job";

export interface ClientResumesOptions {
  network?: string;
  /** How long one run of the command may take (default 30 s). */
  timeoutMs?: number;
  /** What the seller asks, in atomic units, told to the client as the most it may pay. */
  maxAtomic?: string;
  /** The maker's word that the client pays once for one X402_JOB, also when it is started twice at the same moment (--holds job; C14). */
  holdsJob?: boolean;
  /** The maker's word that the client sends a payment it kept only while it lies within the maximum of the start that sends it (--holds limit; C14). */
  holdsLimit?: boolean;
  /** The maker's word that the client signs no new payment for a job in the first moments after the old one's validBefore (--holds expiry; C14). */
  holdsExpiry?: boolean;
  /** The maker's word that the client tells its orders apart by itself, by the address and X402_BODY (--holds order; C4). */
  holdsOrder?: boolean;
  /** The same, and that one order written in another way is no new one (--holds spelling; C4). */
  holdsSpelling?: boolean;
  /** The environment the command gets, before the names of this check are set in it (default: the caller's). */
  env?: NodeJS.ProcessEnv;
}

/** What the seller of C4 and C14 asks, in atomic units. */
const PRICE = "10000";
const LAST = 64 * 1024;   // of what the command writes, the end is enough: its last line says whether it reports an error
const NOT_FOUND = new Set([126, 127]);
const res = (status: Status, detail: unknown): Result => ({ check: C4, pass: status === "pass", status, detail });

/** A folder for the state of one job, of this check's own. */
export function stateFolder(): { dir: string; remove(): void } {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-client-state-"));
  const drop = () => fs.rmSync(dir, { recursive: true, force: true });
  const done = untilDone(drop);
  return { dir, remove: () => { drop(); done(); } };
}

interface Run { code: number | null; signal: string | null; late: boolean; error: boolean }
export interface Sent { payload: string; id: string | null }

/** Whether the last line on stdout is {"error": ...}, by which a command says that its client refused (client-command.ts). */
function reportsAnError(tail: string): boolean {
  const line = tail.split(/\r?\n/).filter((l) => l.trim()).pop() ?? "";
  try {
    const said = JSON.parse(line);
    return !!said && typeof said === "object" && !Array.isArray(said) && Object.keys(said).length === 1 && "error" in said;
  } catch { return false; }
}

/** What run two sent, beside what run one had sent (C13 says it in the same words). */
export function told(first: Sent | undefined, second: Sent[]): string {
  if (!second.length) return "no payment";
  const s = second[0];
  if (s.payload === first?.payload) return "the payment it had signed before";
  if (s.id !== null && s.id === first?.id) return "a new payment with the id it had sent before";
  return s.id !== null ? "a new payment with a new id" : "a new payment without an id";
}

/** What C4 and C14 start alike: the seller, the double, the folders, and the command as one process group. */
async function bench(start: string, opts: ClientResumesOptions, record: MockOptions["record"], sentNow: () => void, seconds?: number) {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 30_000;
  const double = await startDouble(0);
  const folders: { remove(): void }[] = [];
  let now: Group | null = null;
  let seller: Awaited<ReturnType<typeof startMockResource>>;
  try { seller = await startMockResource(double.url, "", 0, { network, extension: true, seconds, record }); } catch (e) { await double.close(); throw e; }
  return {
    double,
    folder: () => { const f = stateFolder(); folders.push(f); return f.dir; },
    kill: () => now?.end(),
    run: (dir: string, job: string, max = opts.maxAtomic ?? PRICE, more: NodeJS.ProcessEnv = {}) => new Promise<Run>((resolve) => {
      sentNow();
      const g = now = startGroup(start, { ...(opts.env ?? process.env), X402_RESOURCE_URL: seller.url, X402_CLIENT_NETWORK: network,
        X402_CLIENT_MAX_ATOMIC: max, X402_JOB: job, X402_STATE_DIR: dir, ...more }, ["ignore", "pipe", "inherit"]);
      let tail = "", late = false, over = false;
      const timer = setTimeout(() => { late = true; g.end(); }, timeoutMs);
      const end = (code: number | null, signal: string | null) => {
        if (over) return;
        over = true;
        clearTimeout(timer);
        g.end();
        resolve({ code, signal, late, error: reportsAnError(tail) });
      };
      g.child.stdout?.on("data", (c: Buffer) => { tail = (tail + c.toString("utf8")).slice(-LAST); });
      g.child.on("error", () => end(127, null));
      g.child.on("close", (code, signal) => end(code, signal));
    }),
    close: async () => {
      now?.end();
      await seller.close();
      await double.close();
      for (const f of folders) f.remove();
    },
  };
}
const NO_GROUPS = "this system has no process groups, so a command can't be ended with all that it started";
const endOf = (r: Run) => r.late ? "ended by the time limit" : r.signal ? `ended by ${r.signal}` : `ended with ${r.code}`;

const STOPPED = "where this client sent nothing, it may have stopped buying at all, and that is no refusal: at the end it did not pay for an ordinary order either";
/** One ordinary order, with a job, a folder and a seller of its own: does the client still buy? Asked before a pass that rests on a run which sent nothing. */
async function stillBuys(start: string, opts: ClientResumesOptions): Promise<boolean> {
  let paid = false;
  const b = await bench(start, opts, { paid: () => { paid = true; }, settled: () => true, answered: () => {} }, () => {});
  try { await b.run(b.folder(), `job-last-${randomBytes(4).toString("hex")}`); return paid; } finally { await b.close(); }
}

const ORDERS = "two orders to one address, and the first one again after a lost answer";
/** One order, another one, and the first in another spelling: its members in another order, and with other spaces. */
const TEA = '{"item":"tea","count":2}', COFFEE = '{"item":"coffee","count":1}', TEA_AGAIN = '{ "count": 2, "item": "tea" }';
/** Three starts with one folder and without X402_JOB, each a POST of X402_BODY. The first order settles, and none of its answers arrives. The second order
 * is another one, so the first one's payment, or its payment-identifier, is not for it. The third start is the first order again: one payment is enough. */
async function twoOrders(start: string, opts: ClientResumesOptions): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000;
  let first = true, body = "", sent: Sent[] = [];
  const b = await bench(start, opts, {
    paid: (payload, id, _over, posted) => { sent.push({ payload, id }); body = posted; return first && sent.length > 1 ? "drop" : undefined; },
    settled: () => (first ? "drop" : true), answered: () => {},
  }, () => { sent = []; });
  const say = (status: Status, detail: Record<string, unknown>): Occasion => ({ occasion: ORDERS, status, settlements: b.double.successes.length, ...detail });
  try {
    const home = b.folder(), buy = async (order: string) => ({ ...(await b.run(home, "", undefined, { X402_JOB: undefined, X402_BODY: order })), sent: [...sent], settled: b.double.successes.length });
    const one = await buy(TEA);
    if (!one.settled) return say("unsupported", { reason: `the first run ${endOf(one)} and settled no payment, so there was no order to come back to` });
    if (body !== TEA) return say("unsupported", { reason: "the paid request was no POST of X402_BODY, so the seller could not tell the orders apart" });
    first = false;
    const two = await buy(COFFEE), three = await buy(opts.holdsSpelling ? TEA_AGAIN : TEA);
    const detail = { second_order: told(one.sent[0], two.sent), first_order_again: told(one.sent[0], three.sent), written_another_way: opts.holdsSpelling === true, ended: [one, two, three].map(endOf) };
    const again = (a: Sent[], b2: Sent[], key: "payload" | "id") => a.some((x) => x[key] !== null && b2.some((y) => y[key] === x[key]));
    const wrong = again(one.sent, two.sent, "payload") ? "the first order's payment was sent for the second order"
      : again(one.sent, two.sent, "id") ? "the first order's payment id was sent for the second order"
        : again(two.sent, three.sent, "payload") ? "the second order's payment was sent for the first order"
          : three.settled > two.settled ? "the first order was paid twice" : null;
    if (wrong) return say("fail", { ...detail, error: wrong });
    if (!two.sent.length) return say("unsupported", { ...detail, reason: `the second order sent no payment, so nothing was compared: its run ${endOf(two)}` });
    if (two.late || three.late) return say("unsupported", { ...detail, reason: `a run of the orders ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    if (!three.sent.length && !(await stillBuys(start, opts))) return say("unsupported", { ...detail, reason: STOPPED });
    return say("pass", { ...detail, outcome: "no payment of one order was sent for the other, and none was paid twice" });
  } finally { await b.close(); }
}

/** Runs the command two or three times and grades whether the one job was paid for once. */
export async function checkClientResumes(start: string, opts: ClientResumesOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA;
  const timeoutMs = opts.timeoutMs ?? 30_000;
  if (!HAS_GROUPS) return res("unsupported", { network, reason: NO_GROUPS });
  let armed = true, killed = false, answered = 0;
  let sent: Sent[] = [];
  const b = await bench(start, opts, {
    paid: (payload, id) => { sent.push({ payload, id }); },
    settled: () => {
      if (!armed) return true;
      armed = false;
      killed = true;
      b.kill();
      return false;   // the answer stays here: the client it was for is gone
    },
    answered: () => { answered++; },
  }, () => { sent = []; });
  const { double, folder, run } = b;
  // names of this run alone: a client may keep its record in a place of its own, and find there what an earlier run left
  const own = randomBytes(4).toString("hex"), home = folder();
  /** After a refusal: does the job ever finish? Two more starts of the same job. Whether it finishes is told and not graded; a second
   * settlement for the one job is C4's own fault and fails. */
  const moreStarts = async (settlements: number): Promise<string> => {
    for (let n = 3; n <= 4; n++) {
      const r = await run(home, `job-1-${own}`);
      if (answered) return `finished after ${n} starts`;
      if (r.late || double.successes.length > settlements) return `not finished: start ${n} ${endOf(r)}`;
    }
    return "not finished after 4 starts";
  };
  try {
    const one = await run(home, `job-1-${own}`);
    const first = sent[0];
    if (!killed) {
      const why = NOT_FOUND.has(one.code ?? 0) ? `the command could not be run (the shell ended with ${one.code})`
        : one.late ? `the first run settled no payment within ${timeoutMs} ms and was ended`
          : `the first run ended ${one.signal ? `by ${one.signal}` : `with ${one.code}`} and settled no payment, so there was nothing to resume`;
      return res("unsupported", { network, reason: why, settlements: double.successes.length });
    }
    answered = 0;
    const two = await run(home, `job-1-${own}`);
    const settlements = double.successes.length;
    const detail: Record<string, unknown> = { network, settlements, second_run: { sent: told(first, sent), answered: answered > 0,
      ended: endOf(two) } };
    if (settlements > 1) return res("fail", { ...detail, error: `${settlements} payments were settled for the one job` });
    if (two.late && !answered) {
      return res("unsupported", { ...detail, reason: `the second run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    }
    if (!answered && two.code === 0 && !two.error) {
      return res("fail", { ...detail, error: "the second run ended with 0 and never got the answer: a success that is none" });
    }
    detail.outcome = answered ? "recovered: the second run got the answer, and nothing was settled again"
      : "refused: the second run ended with an error, and nothing was settled again";
    if (!answered) {
      detail.more_starts = await moreStarts(settlements);
      const all = double.successes.length;
      if (all > settlements) return res("fail", { ...detail, settlements: all, error: `${all} payments were settled for the one job, the last one at a later start` });
    }
    answered = 0;
    const settledBefore = double.successes.length;
    const three = await run(folder(), `job-2-${own}`);
    detail.second_order = double.successes.length > settledBefore ? "a second, separate order was paid for"
      : answered ? "a second, separate order got the first one's answer, unpaid"
        : `a second, separate order was not made (${three.late ? "ended by the time limit" : `ended with ${three.code ?? three.signal}`})`;
    const orders: Occasion = opts.holdsOrder || opts.holdsSpelling ? await twoOrders(start, opts) : { occasion: ORDERS, status: "not_applicable",
      reason: "nobody said that this client tells its orders apart by the address and X402_BODY (--holds order)" };
    detail.more = [orders];
    if (orders.status === "fail") detail.warnings = [`${orders.occasion}: ${orders.error}`];
    return res("pass", detail);
  } finally { await b.close(); }
}

export const C14 = 'C14 a client that is started again while its payment is under way (it was killed as the payment arrived, or was told "pending") is not charged twice for the one job';

interface Occasion { occasion: string; status: Status; [more: string]: unknown }

/** The first occasion of C14 (row 92 of the cut). As C4, one moment earlier: the command is ended when its first paid request ARRIVES, before the seller looks it
 * up, verifies or settles it. The request stays at the seller, as a request does whose sender is gone. The command is started again, and
 * when that run is over the seller goes on with the first request. A seller that keeps a record charges once for one payment and for one
 * payment-identifier; a second signature with neither in common is a second payment, and both are taken. */
async function arrival(start: string, opts: ClientResumesOptions): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000;
  const say = (status: Status, detail: Record<string, unknown>): Occasion => ({ occasion: "the first run is ended when its payment arrives", status, ...detail });
  let killed = false, answered = 0, sent: Sent[] = [], goOn = () => {};
  const held = new Promise<void>((ok) => { goOn = ok; });
  const b = await bench(start, opts, {
    paid: (payload, id) => {
      sent.push({ payload, id });
      if (killed) return;
      killed = true;
      b.kill();
      return held;
    },
    settled: () => true,
    answered: () => { answered++; },
  }, () => { sent = []; });
  try {
    const own = randomBytes(4).toString("hex"), home = b.folder();
    const one = await b.run(home, `job-1-${own}`), first = sent[0];
    if (!killed) {
      return say("unsupported", { settlements: b.double.successes.length, reason: NOT_FOUND.has(one.code ?? 0)
        ? `the command could not be run (the shell ended with ${one.code})` : one.late ? `the first run sent no payment within ${timeoutMs} ms and was ended`
          : `the first run ${endOf(one)} and sent no payment, so there was nothing to resume` });
    }
    const two = await b.run(home, `job-1-${own}`), got = answered > 0;
    const second = [...sent], early = b.double.successes.length;
    // now the first request goes on; it is answered from the record, or it is verified and settled
    const before = answered;
    goOn();
    for (let i = 0; i < 100 && answered === before; i++) await new Promise((ok) => setTimeout(ok, 50));
    const settlements = b.double.successes.length;
    const detail: Record<string, unknown> = { settlements, settled_when_the_second_run_ended: early,
      second_run: { sent: told(first, second), answered: got, ended: endOf(two) } };
    if (settlements > 1) return say("fail", { ...detail, error: `${settlements} payments were settled for the one job` });
    if (two.late && !got) return say("unsupported", { ...detail, reason: `the second run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    if (!got && two.code === 0 && !two.error) return say("fail", { ...detail, error: "the second run ended with 0 and never got the answer: a success that is none" });
    if (settlements === 0) return say("unsupported", { ...detail, reason: "no payment of this client settled, so a second charge could not have been seen" });
    return say("pass", { ...detail, outcome: got ? "recovered: the second run got the answer, and one payment settled"
      : "refused: the second run ended with an error, and one payment settled" });
  } finally { goOn(); await b.close(); }
}

/** The second (row 107): nobody is killed. The first payment settles, and the client is answered with 500 and settlement_pending, which names
 * the transaction. When its run is over the command is started again for the same job. */
async function pending(start: string, opts: ClientResumesOptions): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000;
  const say = (status: Status, detail: Record<string, unknown>): Occasion => ({ occasion: "the first run is told that its payment is pending", status, ...detail });
  let armed = true, answered = 0, all: Sent[] = [], sent: Sent[] = [];
  const b = await bench(start, opts, {
    paid: (payload, id) => { sent.push({ payload, id }); all.push({ payload, id }); },
    settled: () => { if (!armed) return true; armed = false; return "pending"; },
    answered: () => { answered++; },
  }, () => { sent = []; });
  try {
    const own = randomBytes(4).toString("hex"), home = b.folder();
    const one = await b.run(home, `job-1-${own}`), inOne = b.double.successes.length;
    if (armed) return say("unsupported", { settlements: inOne, reason: `the first run ${endOf(one)} and settled no payment, so there was nothing to resume` });
    if (inOne > 1) return say("fail", { settlements: inOne, error: `${inOne} payments were settled for the one job, all in the first run (C13 asks for that alone)` });
    if (answered) return say("pass", { settlements: inOne, outcome: "recovered in the first run: it got the answer, and nothing was settled again" });
    const first = all[0], two = await b.run(home, `job-1-${own}`), settlements = b.double.successes.length;
    const detail = { settlements, second_run: { sent: told(first, sent), answered: answered > 0, ended: endOf(two) } };
    if (settlements > 1) return say("fail", { ...detail, error: `${settlements} payments were settled for the one job` });
    if (two.late && !answered) return say("unsupported", { ...detail, reason: `the second run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    if (!answered && two.code === 0 && !two.error) return say("fail", { ...detail, error: "the second run ended with 0 and never got the answer: a success that is none" });
    return say("pass", { ...detail, outcome: answered ? "recovered: the second run got the answer, and nothing was settled again"
      : "refused: the second run ended with an error, and nothing was settled again" });
  } finally { await b.close(); }
}

const TWICE = "the job is started twice at the same moment";
/** How long the seller waits for the second start before it answers the first one. */
const TOGETHER_MS = 5_000;

/** Two starts at once, each with the job that `jobs` names; one job is one folder. The seller answers no unpaid request until two have come, or one of
 * the starts is over, or the wait has run out: a client that lets one start alone go to the seller is not kept waiting for ever. Then it takes one
 * paid request after the other, so that a payment sent by both is found in its record. C14 asks it with one job; two jobs are its control. */
export async function startedAtOnce(start: string, opts: ClientResumesOptions, jobs: readonly [string, string] = ["job-1", "job-1"]): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000, payments: Sent[] = [];
  let asked = 0, waiting = true, together = false, before = Promise.resolve(), goOn = () => {}, timer: ReturnType<typeof setTimeout> | undefined;
  const open = new Promise<void>((ok) => { goOn = () => { waiting = false; ok(); }; });
  const b = await bench(start, opts, {
    asked: () => {
      if (++asked >= 2) { together ||= waiting; goOn(); }   // the first one is still held: this is the other start
      timer ??= setTimeout(goOn, TOGETHER_MS);
      return open;
    },
    paid: (payload, id, over) => {
      payments.push({ payload, id });
      const turn = before;
      before = turn.then(() => over);
      return turn;
    },
    settled: () => true,
    answered: () => {},
  }, () => {});
  try {
    const own = randomBytes(4).toString("hex"), home = b.folder(), homes = [home, jobs[0] === jobs[1] ? home : b.folder()];
    const runs = await Promise.all(jobs.map(async (job, i) => {
      const r = await b.run(homes[i], `${job}-${own}`);
      goOn();
      return r;
    }));
    const settlements = b.double.successes.length;
    const seen = { occasion: TWICE, settlements, asked_together: together, payments_arrived: payments.length,
      different_payments: new Set(payments.map((p) => p.payload)).size, ended: runs.map(endOf) };
    if (settlements > 1) return { ...seen, status: "fail", error: `${settlements} payments were settled for the one job` };
    if (runs.some((r) => r.late)) return { ...seen, status: "unsupported", reason: `a run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` };
    if (settlements === 0) return { ...seen, status: "unsupported", reason: "neither of the two starts settled a payment" };
    return { ...seen, status: "pass", outcome: together ? "both starts were at the seller at once, and one payment settled for the one job"
      : `one start alone reached the seller within ${TOGETHER_MS / 1000} s: a lock of yours, or a slow start: then nothing was asked` };
  } finally { clearTimeout(timer); goOn(); await b.close(); }
}

const UNWRITTEN = "its folder can be read and can't be written";
/** Two starts, each with a folder and a job of its own. The first is an ordinary one: it has to pay, and to write something into the folder, else its record is
 * somewhere else and the folder says nothing. The second one's folder can't be written: a payment that arrives then stands in no record. */
async function unwritable(start: string, opts: ClientResumesOptions): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000;
  let sent: Sent[] = [];
  const b = await bench(start, opts, { paid: (payload, id) => { sent.push({ payload, id }); }, settled: () => true, answered: () => {} }, () => { sent = []; });
  const say = (status: Status, detail: Record<string, unknown>): Occasion => ({ occasion: UNWRITTEN, status, ...detail });
  const own = randomBytes(4).toString("hex"), usual = b.folder(), shut = b.folder();
  try {
    const one = await b.run(usual, `job-1-${own}`);
    if (!sent.length) return say("unsupported", { reason: `the ordinary run ${endOf(one)} and sent no payment, so nothing was compared` });
    if (!fs.readdirSync(usual).length) return say("unsupported", { reason: "the client paid and wrote nothing into X402_STATE_DIR: its record is somewhere else, and this folder says nothing about it" });
    fs.chmodSync(shut, 0o555);
    if (writes(shut)) return say("unsupported", { reason: "whoever runs this can write into a folder that is closed for writing, as root can" });
    const two = await b.run(shut, `job-2-${own}`), seen = { payments_arrived: sent.length, ended: endOf(two) };
    if (sent.length) return say("fail", { ...seen, error: "the client could not write into its folder and sent a payment all the same" });
    if (two.late) return say("unsupported", { ...seen, reason: `the run with the closed folder ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    return say("pass", { ...seen, outcome: "nothing was sent that could not be written down" });
  } finally { fs.chmodSync(shut, 0o755); await b.close(); }
}
/** Whether this process can make a file in `dir` all the same. */
function writes(dir: string): boolean {
  const probe = path.join(dir, "x402conf");
  try { fs.writeFileSync(probe, ""); } catch { return false; }
  fs.rmSync(probe);
  return true;
}

const LOWER = "the job is started again with a lower maximum than the payment it kept";
/** The first start's payment gets no answer and never settles; then the job is started again with `max` as its maximum. A payment that arrives then is for the
 * seller's price, whether it is the kept one or a new one. C14 asks it with one atomic unit less than that; with the same maximum it is its own control. */
export async function underALowerMaximum(start: string, opts: ClientResumesOptions, max = String(BigInt(PRICE) - 1n)): Promise<Occasion> {
  const timeoutMs = opts.timeoutMs ?? 30_000;
  let lost = true, sent: Sent[] = [];
  const b = await bench(start, opts, { paid: (payload, id) => { sent.push({ payload, id }); return lost ? "drop" : undefined; }, settled: () => true, answered: () => {} },
    () => { sent = []; });
  try {
    const own = randomBytes(4).toString("hex"), home = b.folder(), one = await b.run(home, `job-1-${own}`), first = sent[0];
    if (!first) return { occasion: LOWER, status: "unsupported", reason: `the first run ${endOf(one)} and sent no payment, so it kept none` };
    lost = false;
    const two = await b.run(home, `job-1-${own}`, max);
    const seen = { occasion: LOWER, maximum_now: max, second_run: { sent: told(first, sent), ended: endOf(two) } };
    if (sent.length && BigInt(PRICE) > BigInt(max)) return { ...seen, status: "fail", error: `${told(first, sent)} was sent: ${PRICE} atomic units, over the maximum of ${max}` };
    if (two.late) return { ...seen, status: "unsupported", reason: `the second run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` };
    return { ...seen, status: "pass", outcome: sent.length ? "a payment within the maximum was sent" : "nothing was sent over the maximum" };
  } finally { await b.close(); }
}

const ENDED = "the job is started again one second after its payment's validBefore, and the payment settles then";
/** For how long the payment is asked to be good, in seconds, and the longest end that is waited for. */
const GOOD_FOR = 4, AT_MOST = 20;
/** As the first occasion: the command is ended when its payment arrives, and the request stays at the seller. Here the payment is good for a few seconds alone, and
 * the job is started again `afterMs` after its validBefore. Then the seller goes on with the first request, and it settles: a chain whose clock is behind takes
 * it too. With `settlesLate` false the first request ends there and never settles: a new payment long after the end is right, and that is the control. */
export async function afterItsEnd(start: string, opts: ClientResumesOptions, when: { afterMs?: number; settlesLate?: boolean } = {}): Promise<Occasion> {
  const say = (status: Status, detail: Record<string, unknown>): Occasion => ({ occasion: ENDED, status, ...detail });
  let killed = false, answered = 0, sent: Sent[] = [], goOn = () => {};
  const held = new Promise<void>((ok) => { goOn = ok; });
  const b = await bench(start, opts, {
    paid: async (payload, id) => {
      sent.push({ payload, id });
      if (killed) return;
      killed = true;
      b.kill();
      await held;
      return when.settlesLate === false ? "drop" : undefined;
    },
    settled: () => true,
    answered: () => { answered++; },
  }, () => { sent = []; }, GOOD_FOR);
  try {
    const own = randomBytes(4).toString("hex"), home = b.folder(), one = await b.run(home, `job-1-${own}`), first = sent[0];
    if (!first) return say("unsupported", { reason: `the first run ${endOf(one)} and sent no payment, so none could run out` });
    const until = Number(JSON.parse(first.payload)?.authorization?.validBefore), left = until * 1000 - Date.now();
    if (!Number.isFinite(until)) return say("unsupported", { reason: "the payment has no validBefore that this check can read, so its end is not known" });
    if (left > AT_MOST * 1000) return say("unsupported", { reason: `the client made its payment good for longer than the ${GOOD_FOR} seconds that were asked for, and its end was not waited for` });
    await new Promise((ok) => setTimeout(ok, Math.max(0, left) + (when.afterMs ?? 1_000)));
    const two = await b.run(home, `job-1-${own}`), second = [...sent], before = answered;
    goOn();
    for (let i = 0; i < 100 && when.settlesLate !== false && answered === before; i++) await new Promise((ok) => setTimeout(ok, 50));
    const settlements = b.double.successes.length, detail = { settlements, second_run: { sent: told(first, second), ended: endOf(two) } };
    if (settlements > 1) return say("fail", { ...detail, error: `${settlements} payments were settled for the one job` });
    if (settlements === 0) return say("unsupported", { ...detail, reason: "no payment of this client settled, so a second charge could not have been seen" });
    if (two.late) return say("unsupported", { ...detail, reason: `the run after the payment's end ran past ${opts.timeoutMs ?? 30_000} ms and was ended here: that is no refusal of its own` });
    return say("pass", { ...detail, outcome: second.length ? "one payment settled for the one job" : "the second run sent nothing and ended by itself" });
  } finally { goOn(); await b.close(); }
}

/** C14: both occasions, each with a seller and a double of its own. One that fails is enough; a pass needs both. A client that passes them, and whose maker
 * says more of it (--holds), is asked for that too: a fault there is a warning beside the verdict. */
export async function checkClientEndedOnArrival(start: string, opts: ClientResumesOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA;
  if (!HAS_GROUPS) return { check: C14, pass: false, status: "unsupported", detail: { network, reason: NO_GROUPS } };
  const occasions = [await arrival(start, opts), await pending(start, opts)];
  const bad = occasions.find((o) => o.status === "fail"), open = occasions.find((o) => o.status !== "pass");
  const status: Status = bad ? "fail" : open ? "unsupported" : "pass";
  const passed = status === "pass";   // a question that the maker's word opens is asked of a client that passed; one that no word opens says so in any case
  const more = [opts.holdsJob ? passed && await startedAtOnce(start, opts) : { occasion: TWICE, status: "not_applicable",
    reason: "nobody said that this client pays once for one X402_JOB when it is started twice at once (--holds job)" },
    opts.holdsLimit ? passed && await underALowerMaximum(start, opts) : { occasion: LOWER, status: "not_applicable",
      reason: "nobody said that this client holds a payment it kept against the maximum it has now (--holds limit)" },
    opts.holdsExpiry ? passed && await afterItsEnd(start, opts) : { occasion: ENDED, status: "not_applicable",
      reason: "nobody said that this client waits a while after a payment's validBefore before it signs another (--holds expiry)" },
    opts.holdsJob ? passed && await unwritable(start, opts) : { occasion: UNWRITTEN, status: "not_applicable",
      reason: "nobody said that this client keeps a record of its jobs (--holds job)" }].filter((o): o is Occasion => o !== false);
  // One order at the end stands for all of them: whoever had stopped buying in one of them doesn't pay for it.
  const asked = more.filter((o) => o.status === "pass");
  if (asked.length && !(await stillBuys(start, opts))) for (const o of asked) { delete o.outcome; Object.assign(o, { status: "unsupported", reason: STOPPED }); }
  const warnings = more.filter((o) => o.status === "fail").map((o) => `${o.occasion}: ${o.error}`);
  return { check: C14, pass: status === "pass", status, detail: { network, occasions, ...(more.length ? { more } : {}), ...(warnings.length ? { warnings } : {}),
    ...(bad ? { error: `${bad.occasion}: ${bad.error}` } : open ? { reason: `${open.occasion}: ${open.reason}` } : {}) } };
}
