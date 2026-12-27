// R28 (deprecated) and R35, from the same requests: one identical signed payment presented concurrently buys at most one grant.
// R28 fails every second served copy; R35 (XC-398) accepts copies that are answered from the record of the one settlement.
// R12 and R13 use fresh payments
// under one payment-identifier id; here every request carries the same PAYMENT-SIGNATURE byte for byte, on a route
// that need not declare the extension. A correct server reserves the payment atomically before settling; a non-atomic
// check-then-set calls /settle more than once, and every served answer must name the one settlement.
import { PAYS_FOR_A_TIME, SAY_SO } from "./bought-time.js";
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { doubleTransaction, NETWORKS, type Double } from "./double.js";
import { holdFor } from "./hold.js";
import { refuseRoute, routeInit, type Result, type RouteRequest } from "./probe.js";
import { digestOf, FROM_THE_RECORD, namedTransaction, notFromTheRecord } from "./stored-answer.js";
import { answered, noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, facilitatorCallsSince, REFUSED, refusedBeforeFacilitator, signedExactPayload, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R28 = "R28 concurrent requests carrying one identical signed payment are served at most once and settled at most once";
export const R35 = "R35 concurrent requests carrying one identical signed payment cause one settlement, and one is served or each served copy is the stored answer that names it";
/** What R28's result says where R35 grades: a copy answered from the record is no fault. */
export const DEPRECATED = "R28 is deprecated and not graded here: more than one copy was served, each from the record of the one settlement. R35 grades this.";
export interface SamePaymentOptions extends OperatorPermission, RouteRequest {
  /** The seller's word: one payment buys a time (an hour, a day), so the same payment served again is what was sold. See bought-time.ts. */
  paysForATime?: boolean;
  network?: string;
  parallel?: number;
  timeoutMs?: number;
}
const served = (s: number) => s >= 200 && s < 300;
const both = (status: Result["status"], detail: unknown): Result[] => [R35, R28].map((check) => ({ check, pass: false, status, detail }));
const payloadFor = (accepted: any) => String(accepted.network).startsWith("eip155:")
  ? signedExactPayload(accepted) : { transaction: randomBytes(160).toString("base64") };

export async function probeIdenticalPayment(url: string, double: Double, opts: SamePaymentOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const rr: RouteRequest = { method: opts.method, body: opts.body };
  const init = (headers: Record<string, string> = {}) => routeInit(rr, headers);
  const first = await fetchNoFollow(url, { ...init(), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await first?.arrayBuffer().catch(() => {});
  if (first && isRedirect(first.status)) return both("unsupported", { status: first.status, ...redirectDetail(first.status, first.headers.get("location")) });
  const ph = first?.headers.get("payment-required");
  let required: any = null;
  try { required = ph ? decodePaymentRequiredHeader(ph) : null; } catch { required = null; }
  const want = opts.network ? [opts.network] : [...NETWORKS];
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && want.includes(a.network));
  if (first?.status !== 402 || !accepted) return both("unsupported", { status: first?.status ?? null,
    error: "the route did not answer 402 with an exact offer on a gradable network" });
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return both("unsupported", { network: accepted.network, reason: notPaid });
  const payload = payloadFor(accepted), header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
  const n = Math.max(2, opts.parallel ?? 8);
  double.mode = "reference";
  double.settleDelayMs = 300;
  double.verifyHold = holdFor(n);   // XC-467: the copies meet in a gap between look-up and record every time, not by chance
  const beforeSuccesses = double.successes.length;
  const beforeCalls = double.calls.length, noes = double.noes.length;
  try {
    const answers = await Promise.all(Array.from({ length: n }, async () => {
      try {
        const r = await fetchNoFollow(url, { ...init({ "PAYMENT-SIGNATURE": header }), signal: AbortSignal.timeout(timeout) });
        const digest = digestOf(new Uint8Array(await r.arrayBuffer()));
        return { status: r.status, digest, tx: namedTransaction(r.headers.get("payment-response")) };
      } catch (e) { return { status: 0, digest: "", tx: null, error: String(e).slice(0, 120) }; }
    }));
    const tx = double.successes.slice(beforeSuccesses);
    const settleCalls = double.calls.slice(beforeCalls).filter((c) => c.path === "/settle").length;
    if (refusedBeforeFacilitator(answers.some((a) => served(a.status)), facilitatorCallsSince(double.calls, beforeCalls))) {
      return both("unsupported", { network: accepted.network, statuses: answers.map((a) => a.status), reason: REFUSED });
    }
    const grants = answers.filter((a) => served(a.status));
    const stray = grants.filter((a) => a.tx !== tx[0]);
    // one was served, and no other copy got a word: a shop may well be busy with the first, and then nobody saw what it does with a second
    // The copies share one name, so the service's no tells that this payment was refused and not which copy: as many as it said no to have their word.
    const errors = answers.filter((a) => !served(a.status) && noWord(a.status, { paidAddress: true })), named = doubleTransaction(payload);
    const open = errors.length - Math.min(errors.filter((a) => a.status !== 0).length, double.noes.slice(noes).filter((x) => x === named).length);
    const said = [...new Set(errors.map((a) => answered(a.status)))].join(", ");
    // what both ask, whatever was served
    const settled: string[] = [];
    if (tx.length !== 1) settled.push(tx.length > 1 ? `one payment was charged ${tx.length} times` : "nothing was settled, so nothing was graded");
    // One settlement, one /settle, no stray, and a copy got no word: the one that would have been served had its answer lost
    // (an error, a limit or silence came in its place, e.g. behind the shop). That is no word, not "nothing was served". What was
    // settled and whether it was served to anyone is R1's grade. Served or settled wrongly is still caught above by stray/tx/calls.
    const noWordLost = grants.length === 0 && tx.length === 1 && settleCalls === 1 && stray.length === 0 && open >= 1;
    if (grants.length === 0 && !noWordLost) settled.push("no request was served");
    const calls = settleCalls !== 1 ? [`the server called /settle ${settleCalls} times for one identical payment`] : [];
    const name = stray.length ? ["a served answer does not name the one settlement"] : [];
    const many = grants.length > 1 ? `one payment was served ${grants.length} times` : null;
    const old = [...settled, ...(many ? [many] : []), ...name, ...calls];
    const wrong = many ? notFromTheRecord(grants, tx, settleCalls) : [];
    const now = many ? (wrong.length ? [`${many}: ${wrong.join("; ")}`] : []) : [...settled, ...name, ...calls];
    const seen = { network: accepted.network, parallel: n, successful_settles: tx.length, settle_calls: settleCalls, served: grants.length,
      statuses: answers.map((a) => a.status) };
    // Charged once and nobody served, with a copy that got no word: the one answer that could have been the goods was lost.
    // Whether the server took the money and served nobody (a fault) cannot be told from this: no word, not a pass.
    if (noWordLost && !now.length) {
      return both("unsupported", { ...seen, no_word_from: `${open} of ${answers.length} (${said})`,
        reason: `the payment was settled once and no copy was served; the one answer that could have been the goods got no word (${said}). ${NO_WORD}` });
    }
    // One WAS served and each of the others got no word: the rest decide nothing, the served one is R35's grade.
    if (!now.length && !many && grants.length > 0 && open === answers.length - 1) {
      return both("unsupported", { ...seen, reason: `one was served, and each of the others got no more than ${said}. ${NO_WORD}` });
    }
    const verdict = (check: string, problems: string[], more = {}): Result => ({ check, pass: problems.length === 0,
      status: problems.length ? "fail" : "pass", detail: { ...seen, ...(problems.length ? { error: problems.join("; ") }
        : { ...(open ? { no_word_from: `${open} of ${answers.length} (${said})` } : {}), ...more }) } });
    // served more than once, with one settlement and one /settle: a time was bought, if the seller says so (bought-time.ts)
    const again = now.length > 0 && many !== null && tx.length === 1 && settleCalls === 1;
    if (again && opts.paysForATime) {
      return [{ check: R35, pass: false, status: "not_applicable", detail: { ...seen, ...PAYS_FOR_A_TIME } },
        { check: R28, pass: false, status: "not_applicable", detail: { ...seen, ...PAYS_FOR_A_TIME } }];
    }
    const r35 = verdict(R35, again ? [`${now.join("; ")}.${SAY_SO}`] : now, many ? FROM_THE_RECORD : {});
    return [r35, many && r35.pass ? { check: R28, pass: false, status: "not_applicable", detail: { ...seen, reason: DEPRECATED, graded_by: "R35" } }
      : verdict(R28, old)];
  } finally { double.settleDelayMs = 0; double.verifyHold = undefined; }
}
