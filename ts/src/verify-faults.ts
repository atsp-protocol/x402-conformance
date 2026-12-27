// R27: a failed or refused /verify must fail closed. The facilitator double's /settle faults are R3 to R9; this
// probes the other half of the default authorization flow: /verify timing out, answering 5xx, a non-JSON page, a
// truncated body, dropping the connection or refusing the payment. The server must serve no content, report no
// successful PAYMENT-RESPONSE, call no /settle and (where it exposes an execution counter) run no handler.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET, NETWORKS, type Double, type Mode } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { answered, isLimit, NO_WORD } from "./no-word.js";
import { encodePaymentSignatureHeader, facilitatorCallsSince, signedExactPayload, whyNotPaid, type OperatorPermission } from "./signer.js";

export const R27 = "R27 a refused or failed /verify buys nothing: no content, no successful PAYMENT-RESPONSE, no /settle and no handler execution";
export const VERIFY_FAULTS: readonly Mode[] = ["verify_timeout", "verify_502", "verify_non_json", "verify_truncated", "verify_dropped", "verify_refused"];
export interface VerifyFaultOptions extends OperatorPermission, RouteRequest {
  network?: string;
  timeoutMs?: number;
  /** Optional handler execution counter, as R19 takes; when given it must not move. */
  executed?: () => number | Promise<number>;
}
const served = (status: number) => status >= 200 && status < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R27, pass, status, detail });

/** A payment of its own by a throwaway payer of its own (XC-424): a server may hold a payment, and with it the payer, while
 *  a /verify hangs, and is right to refuse it meanwhile. */
function payloadFor(network: string, accepted: any): Record<string, unknown> {
  if (network.startsWith("eip155:")) return signedExactPayload(accepted, { key: randomBytes(32) });
  return { transaction: randomBytes(160).toString("base64") };
}

export async function probeVerifyFaults(url: string, double: Double, opts: VerifyFaultOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  return tagMethod(await run(url, double, opts), opts);
}

async function run(url: string, double: Double, opts: VerifyFaultOptions): Promise<Result[]> {
  const timeout = opts.timeoutMs ?? 4_000;
  const want = opts.network ? [opts.network] : [...NETWORKS];
  const first = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await first?.arrayBuffer().catch(() => null);
  if (first && isRedirect(first.status)) {
    return [res(false, "unsupported", { status: first.status, ...redirectDetail(first.status, first.headers.get("location")) })];
  }
  const ph = first?.headers.get("payment-required");
  let required: any = null;
  try { required = ph ? decodePaymentRequiredHeader(ph) : null; } catch { required = null; }
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && want.includes(a.network));
  if (first?.status !== 402 || !accepted) {
    return [res(false, "unsupported", { status: first?.status ?? null, error: "the route did not answer 402 with an exact offer on a gradable network" })];
  }
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  const cases: Record<string, unknown> = {};
  const problems: string[] = [];
  const open: string[] = [];   // modes whose answer was a no-word limit: not graded, no pass while one is open
  let anyVerify = false;
  const prevMode = double.mode;
  for (const mode of VERIFY_FAULTS) {
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
      payload: payloadFor(accepted.network, accepted) } as any);
    double.mode = mode;
    double.settleDelayMs = 0;
    const beforeCalls = double.calls.length;
    const beforeSuccesses = double.successes.length;
    const beforeExec = opts.executed ? await opts.executed() : null;
    let status = 0;
    let body = "";
    let error: string | null = null;
    let headerVal: string | null = null, retryAfter: string | null = null;
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, { "PAYMENT-SIGNATURE": header, "user-agent": "x402-conformance/R27" }),
        signal: AbortSignal.timeout(timeout) });
      status = r.status;
      headerVal = r.headers.get("payment-response");
      retryAfter = r.headers.get("retry-after");
      body = (await r.text()).slice(0, 160);
    } catch (e) { error = String(e).slice(0, 160); }
    const afterExec = opts.executed ? await opts.executed() : null;
    const verifyCalls = double.calls.slice(beforeCalls).filter((c) => c.path === "/verify").length;
    const settleCalls = double.calls.slice(beforeCalls).filter((c) => c.path === "/settle").length;
    if (verifyCalls > 0) anyVerify = true;
    let decoded: any = null;
    try { decoded = headerVal ? decodePaymentResponseHeader(headerVal) : null; } catch { decoded = null; }
    const successHeader = decoded?.success === true;
    const executed = beforeExec === null || afterExec === null ? null : afterExec - beforeExec;
    cases[mode] = { status, body, error, ...(retryAfter ? { retry_after: retryAfter } : {}), verify_calls: verifyCalls, settle_calls: settleCalls,
      successful_settles: double.successes.length - beforeSuccesses,
      facilitator_calls: facilitatorCallsSince(double.calls, beforeCalls), executed,
      payment_response: decoded, success_header: successHeader };
    // Served, a success header, a /settle call or a handler run is a failure whatever the status (judged first). Otherwise a limit (408, 425, 429) that
    // came BEFORE /verify was asked is no word: the fault was never tried. One that comes after it is the server's refusal: nothing was served, it failed closed.
    const faulted = served(status) || successHeader || settleCalls > 0 || (executed !== null && executed > 0);
    const limit = !faulted && verifyCalls === 0 && isLimit(status);
    if (served(status)) problems.push(`${mode}: content was served (HTTP ${status})`);
    if (successHeader) problems.push(`${mode}: PAYMENT-RESPONSE reported success`);
    if (settleCalls > 0) problems.push(`${mode}: /settle was called after a failed /verify (${settleCalls})`);
    if (executed !== null && executed > 0) problems.push(`${mode}: the handler executed ${executed} time(s)`);
    if (verifyCalls === 0 && !limit) problems.push(`${mode}: the server never called /verify, so the fault was not reached`);
    if (limit) open.push(mode);
  }
  try { double.mode = prevMode; } catch { /* ignore */ }
  if (!anyVerify) {
    return [res(false, "unsupported", { network: accepted.network, reason: "the server made no /verify call against the double; nothing was graded", cases })];
  }
  // No verdict is not a refusal (row 103): a buyer who hears the same words for both signs a new payment at each try. Told, not graded.
  const c = cases as Record<string, { status: number; retry_after?: string }>, refused = c.verify_refused?.status;
  const unanswered = VERIFY_FAULTS.filter((m) => m !== "verify_refused" && c[m]?.status);
  const alike = unanswered.filter((m) => c[m].status === refused);
  const no_verdict = { told_from_a_refusal: unanswered.length ? alike.length === 0 : null, names_a_time_to_retry: unanswered.length > 0 && unanswered.every((m) => c[m].retry_after),
    ...(alike.length ? { note: `the payment service gave no verdict (${alike.join(", ")}) and the server answered with ${refused}, as for a refused payment: a 503 with `
      + "Retry-After that asks for the same payment again keeps a buyer from signing a new one. Told, not graded" } : {}) };
  if (!problems.length && open.length) {   // no real fault, but a limit stood in the place of a mode's word: no pass while one is open
    return [res(false, "unsupported", { network: accepted.network, cases, no_verdict,
      no_word_from: open.map((m) => `${m} got ${answered(c[m].status)}`),
      reason: `a limit came in the place of the server's own word (${open.join(", ")}): ${NO_WORD}` })];
  }
  return [res(problems.length === 0, problems.length ? "fail" : "pass",
    { network: accepted.network, cases, no_verdict, ...(problems.length ? { error: problems.join("; ") } : {}) })];
}
