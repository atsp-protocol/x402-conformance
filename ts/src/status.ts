// After a successful settle the paid response keeps the handler's 2xx status and headers.
// The probe pays each route with a fresh payment the local facilitator double accepts and compares
// the paid response with the status and headers the route's handler is known to send.
// Only 2xx statuses are graded: a handler that answers 5xx is not settled at all (R36).
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { answered, noWord, NO_WORD } from "./no-word.js";
import type { Result } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";

export const R22 = "R22 after a successful settle the client receives the handler's own 2xx status code and headers, "
  + "never a rewritten 200";

/** A paid route, the 2xx status its handler answers, and the headers that handler sets. */
export interface StatusRoute { url: string; status: number; headers?: string[] }

/** Routes to pay, by name. */
export type StatusRoutes = Record<string, StatusRoute>;

export interface StatusOptions extends OperatorPermission { network?: string; timeoutMs?: number }

async function payOnce(route: StatusRoute, double: Double, opts: StatusOptions) {
  const t = opts.timeoutMs ?? 15_000;
  const r = await fetch(route.url, { redirect: "manual", signal: AbortSignal.timeout(t) }).catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r?.status !== 402 || !accepted) return { graded: false, unpaid_status: r?.status ?? null,
    ...(noWord(r?.status ?? 0) ? { reason: `the unpaid look at it got no word: ${answered(r?.status ?? 0)}` } : {}) } as const;
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, route.url, opts.operatorPermission);
  if (notPaid) return { graded: false, unpaid_status: 402, reason: notPaid } as const;
  double.mode = "reference";
  const before = { calls: double.calls.filter((c) => c.path === "/settle").length, ok: double.successes.length };
  const callsBefore = double.calls.length;
  const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted) } as any);
  const paid = await fetch(route.url, { headers: { "PAYMENT-SIGNATURE": sig }, redirect: "manual",
    signal: AbortSignal.timeout(t) }).catch((e) => ({ status: 0, headers: new Headers(), error: String(e) }) as any);
  await new Promise((ok) => setTimeout(ok, 250));
  // XC-157: the paid request is this route's control; refused before any facilitator call, the handler never ran
  // after a settle, so this route is not graded.
  const paidStatus = Number(paid.status), charged = double.successes.length - before.ok;
  // An error, a limit or silence is no status of the handler's, and nobody saw which one it was. A payment settled twice is judged all the same.
  if (noWord(paidStatus) && charged <= 1) {
    return { graded: false, unpaid_status: 402, paid_status: paidStatus, charged, reason: `the paid request got no word: ${answered(paidStatus)}`
      + (charged ? ", after its payment had settled (R25 asks what a buyer is told then)" : "") } as const;
  }
  if (refusedBeforeFacilitator(paidStatus >= 200 && paidStatus < 300, facilitatorCallsSince(double.calls, callsBefore))) {
    return { graded: false, unpaid_status: 402, reason: REFUSED } as const;
  }
  const settleCalls = double.calls.filter((c) => c.path === "/settle").length - before.calls;
  const headers: Record<string, string> = {};
  for (const name of route.headers ?? []) headers[name.toLowerCase()] = paid.headers?.get?.(name) ?? "";
  return { graded: true, network: accepted.network, status: paid.status as number, headers,
    settle_calls: settleCalls, charged } as const;
}

/** Runs R22 against a server wired to `double`. */
export async function probeStatus(routes: StatusRoutes, double: Double, opts: StatusOptions = {}): Promise<Result[]> {
  const cases: Record<string, unknown> = {};
  const errors: string[] = [], open: string[] = [];   // a route that was not graded is no fault of the others
  let graded = 0;
  for (const [name, route] of Object.entries(routes)) {
    if (!route?.url) continue;
    if (!Number.isInteger(route.status) || route.status < 200 || route.status > 299) {
      errors.push(`${name}: expected status ${route.status} is not 2xx; this check grades the 2xx answers of a paid route`);
      continue;
    }
    const c = await payOnce(route, double, opts);
    cases[name] = { expected: route.status, ...c };
    if (!c.graded) {
      open.push(`${name}: ${("reason" in c && c.reason) || "the route did not answer 402 with an exact offer the probe can pay"}`);
      continue;
    }
    graded++;
    const missing = Object.entries(c.headers).filter(([, v]) => !v).map(([k]) => k);
    if (c.charged > 1) errors.push(`${name}: one paid request was settled ${c.charged} times`);
    else if (c.settle_calls < 1 || c.charged < 1) errors.push(`${name}: settle did not succeed`);
    else if (c.status !== route.status) errors.push(`${name}: answered ${c.status}, the handler status is ${route.status}`);
    else if (missing.length) errors.push(`${name}: the handler header ${missing.join(", ")} is missing`);
  }
  if (open.length && !(graded && errors.length)) {
    return [{ check: R22, pass: false, status: "unsupported", detail: { cases, reason: `not every route could be graded: ${open.join("; ")}. ${NO_WORD}`, ...(errors.length ? { error: errors.join("; ") } : {}) } }];
  }
  const pass = graded > 0 && errors.length === 0;
  return [{ check: R22, pass, status: graded ? (pass ? "pass" : "fail") : "unsupported",
    detail: { cases, ...(errors.length ? { error: errors.join("; ") } : {}), ...(open.length ? { not_graded: open } : {}) } }];
}
