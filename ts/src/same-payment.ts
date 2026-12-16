// R28: one identical signed payment presented concurrently buys at most one grant. R12 and R13 use fresh payments
// under one payment-identifier id; here every request carries the same PAYMENT-SIGNATURE byte for byte, on a route
// that need not declare the extension. A correct server reserves the payment atomically before settling; a non-atomic
// check-then-set calls /settle more than once, and every served answer must name the one settlement.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { NETWORKS, type Double } from "./double.js";
import { refuseRoute, type Result, type RouteRequest } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { facilitatorCallsSince, REFUSED, refusedBeforeFacilitator, signedExactPayload, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R28 = "R28 concurrent requests carrying one identical signed payment are served at most once and settled at most once";
export interface SamePaymentOptions extends OperatorPermission, RouteRequest {
  network?: string;
  parallel?: number;
  timeoutMs?: number;
}
const served = (s: number) => s >= 200 && s < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R28, pass, status, detail });
const payloadFor = (accepted: any) => String(accepted.network).startsWith("eip155:")
  ? signedExactPayload(accepted) : { transaction: randomBytes(160).toString("base64") };

export async function probeIdenticalPayment(url: string, double: Double, opts: SamePaymentOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const rr: RouteRequest = { method: opts.method, body: opts.body };
  const init = (headers: Record<string, string> = {}) => {
    const m = (opts.method ?? "GET").toUpperCase();
    return opts.body === undefined ? { method: m, headers } : { method: m, headers: { "content-type": "application/json", ...headers }, body: opts.body };
  };
  const first = await fetchNoFollow(url, { ...init(), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await first?.arrayBuffer().catch(() => {});
  if (first && isRedirect(first.status)) return [res(false, "unsupported", { status: first.status, ...redirectDetail(first.status, first.headers.get("location")) })];
  const ph = first?.headers.get("payment-required");
  let required: any = null;
  try { required = ph ? decodePaymentRequiredHeader(ph) : null; } catch { required = null; }
  const want = opts.network ? [opts.network] : [...NETWORKS];
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && want.includes(a.network));
  if (first?.status !== 402 || !accepted) return [res(false, "unsupported", { status: first?.status ?? null,
    error: "the route did not answer 402 with an exact offer on a gradable network" })];
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: payloadFor(accepted) } as any);
  const n = Math.max(2, opts.parallel ?? 8);
  double.mode = "reference";
  double.settleDelayMs = 300;
  const beforeSuccesses = double.successes.length;
  const beforeCalls = double.calls.length;
  try {
    const answers = await Promise.all(Array.from({ length: n }, async () => {
      try {
        const r = await fetchNoFollow(url, { ...init({ "PAYMENT-SIGNATURE": header }), signal: AbortSignal.timeout(timeout) });
        await r.arrayBuffer();
        const pr = r.headers.get("payment-response");
        let tx: string | null = null;
        if (pr) { try { tx = String((decodePaymentResponseHeader(pr) as any)?.transaction ?? "") || null; } catch { tx = null; } }
        return { status: r.status, tx };
      } catch (e) { return { status: 0, tx: null, error: String(e).slice(0, 120) }; }
    }));
    const tx = double.successes.slice(beforeSuccesses);
    const settleCalls = double.calls.slice(beforeCalls).filter((c) => c.path === "/settle").length;
    if (refusedBeforeFacilitator(answers.some((a) => served(a.status)), facilitatorCallsSince(double.calls, beforeCalls))) {
      return [res(false, "unsupported", { network: accepted.network, statuses: answers.map((a) => a.status), reason: REFUSED })];
    }
    const grants = answers.filter((a) => served(a.status));
    const stray = grants.filter((a) => a.tx !== tx[0]);
    const problems: string[] = [];
    if (tx.length !== 1) problems.push(tx.length > 1 ? `one payment was charged ${tx.length} times` : "nothing was settled, so nothing was graded");
    if (grants.length === 0) problems.push("no request was served");
    if (grants.length > 1 && grants.length > 0) problems.push(`one payment was served ${grants.length} times`);
    if (stray.length) problems.push("a served answer does not name the one settlement");
    if (settleCalls !== 1) problems.push(`the server called /settle ${settleCalls} times for one identical payment`);
    const pass = problems.length === 0;
    return [res(pass, pass ? "pass" : "fail", { network: accepted.network, parallel: n, successful_settles: tx.length,
      settle_calls: settleCalls, served: grants.length, statuses: answers.map((a) => a.status),
      ...(problems.length ? { error: problems.join("; ") } : {}) })];
  } finally { double.settleDelayMs = 0; }
}
