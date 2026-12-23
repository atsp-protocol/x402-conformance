// C4: a client that is killed after its payment has settled and before it has the answer, and is started again, must not be
// charged twice for the one job (XC-416). The client is a command the user starts, as in client-command.ts, because a function
// can't be killed alone. The suite's seller on loopback offers the payment-identifier extension and answers an id, or a payment,
// that it knows from its record.
//
//   run one    is ended, with its whole process group, when the facilitator double has settled and before the answer goes out
//   run two    the same command, the same environment, the same folder for its state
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
// signed and was killed before it sent; and a seller without the extension, where a saved id does not help.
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
  /** The environment the command gets, before the names of this check are set in it (default: the caller's). */
  env?: NodeJS.ProcessEnv;
}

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
interface Sent { payload: string; id: string | null }

/** Whether the last line on stdout is {"error": ...}, by which a command says that its client refused (client-command.ts). */
function reportsAnError(tail: string): boolean {
  const line = tail.split(/\r?\n/).filter((l) => l.trim()).pop() ?? "";
  try {
    const said = JSON.parse(line);
    return !!said && typeof said === "object" && !Array.isArray(said) && Object.keys(said).length === 1 && "error" in said;
  } catch { return false; }
}

/** What run two sent, beside what run one had sent. */
function told(first: Sent | undefined, second: Sent[]): string {
  if (!second.length) return "no payment";
  const s = second[0];
  if (s.payload === first?.payload) return "the payment it had signed before";
  if (s.id !== null && s.id === first?.id) return "a new payment with the id it had sent before";
  return s.id !== null ? "a new payment with a new id" : "a new payment without an id";
}

/** Runs the command two or three times and grades whether the one job was paid for once. */
export async function checkClientResumes(start: string, opts: ClientResumesOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA;
  const timeoutMs = opts.timeoutMs ?? 30_000;
  if (!HAS_GROUPS) return res("unsupported", { network, reason: "this system has no process groups, so a command can't be ended with all that it started" });
  const double = await startDouble(0);
  const folders: { remove(): void }[] = [];
  const folder = () => { const f = stateFolder(); folders.push(f); return f.dir; };
  let now: Group | null = null, armed = true, killed = false, answered = 0;
  let sent: Sent[] = [];
  const record: MockOptions["record"] = {
    paid: (payload, id) => { sent.push({ payload, id }); },
    settled: () => {
      if (!armed) return true;
      armed = false;
      killed = true;
      now?.end();
      return false;   // the answer stays here: the client it was for is gone
    },
    answered: () => { answered++; },
  };
  let seller: Awaited<ReturnType<typeof startMockResource>> | null = null;
  const run = (dir: string, job: string) => new Promise<Run>((resolve) => {
    sent = [];
    const g = now = startGroup(start, { ...(opts.env ?? process.env), X402_RESOURCE_URL: seller!.url, X402_CLIENT_NETWORK: network,
      X402_CLIENT_MAX_ATOMIC: opts.maxAtomic ?? "10000", X402_JOB: job, X402_STATE_DIR: dir }, ["ignore", "pipe", "inherit"]);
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
  });
  try {
    seller = await startMockResource(double.url, "", 0, { network, extension: true, record });
    // names of this run alone: a client may keep its record in a place of its own, and find there what an earlier run left
    const own = randomBytes(4).toString("hex"), home = folder();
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
      ended: two.late ? "ended by the time limit" : two.signal ? `ended by ${two.signal}` : `ended with ${two.code}` } };
    if (settlements > 1) return res("fail", { ...detail, error: `${settlements} payments were settled for the one job` });
    if (two.late && !answered) {
      return res("unsupported", { ...detail, reason: `the second run ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
    }
    if (!answered && two.code === 0 && !two.error) {
      return res("fail", { ...detail, error: "the second run ended with 0 and never got the answer: a success that is none" });
    }
    detail.outcome = answered ? "recovered: the second run got the answer, and nothing was settled again"
      : "refused: the second run ended with an error, and nothing was settled again";
    answered = 0;
    const three = await run(folder(), `job-2-${own}`);
    detail.second_order = double.successes.length > settlements ? "a second, separate order was paid for"
      : answered ? "a second, separate order got the first one's answer, unpaid"
        : `a second, separate order was not made (${three.late ? "ended by the time limit" : `ended with ${three.code ?? three.signal}`})`;
    return res("pass", detail);
  } finally {
    (now as Group | null)?.end();
    await seller?.close();
    await double.close();
    for (const f of folders) f.remove();
  }
}
