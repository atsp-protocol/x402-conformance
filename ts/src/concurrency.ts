// R12 and R13, one payment is at most one grant under concurrency. The client names one logical payment with a
// payment-identifier id (and an Idempotency-Key header with the same value) and sends it with a fresh signed payment
// each time, as a client that retries in parallel, or behind a load balancer, does.
//
//   R12  N parallel requests to one server carry the same id. The double settles at most one payment for them, at
//        least one is served, and every one that is served names that settlement
//   R13  the same request goes to two replicas of the service: to the first, then to the second, then to both at once.
//        The double settles one payment in all, and every served answer names it. A per-process record lets the
//        second replica settle again
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload, newPaymentId, NOT_DECLARED, PAYMENT_IDENTIFIER, withPaymentId } from "./retry.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
export const R12 = "R12 parallel requests that carry the same payment identifier are charged at most once, and every "
  + "one that is served names that settlement";
export const R13 = "R13 the same payment identifier sent to two replicas is charged at most once, and every answer "
  + "that is served names that settlement";

export interface ConcurrencyOptions extends OperatorPermission, RouteRequest {
  /** Pay on this network when the route offers several. */
  network?: string;
  /** How many parallel requests R12 sends (default 8). */
  parallel?: number;
  /** How long the double holds each /settle, so the requests overlap while one is in flight (default 300 ms). */
  settleDelayMs?: number;
}

const res = (check: string, pass: boolean, detail: unknown): Result =>
  ({ check, pass, status: pass ? "pass" : "fail", detail });
// XC-136: R12 and R13 grade how a server deduplicates one payment identifier. On a route whose 402 does not declare
// the payment-identifier extension there is nothing to deduplicate by, so they are not graded and nothing is paid.
const declares = (required: any) => !!required?.extensions?.[PAYMENT_IDENTIFIER];
const unsupported = (check: string, detail: object): Result =>
  ({ check, pass: false, status: "unsupported", detail: { ...detail, reason: NOT_DECLARED } });
const served = (s: number) => s >= 200 && s < 300;

async function offer(url: string, network?: string, rr?: RouteRequest) {
  const r = await fetchNoFollow(url, { ...routeInit(rr), signal: AbortSignal.timeout(15_000) }).catch(() => null);
  await r?.arrayBuffer().catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && (!network || a.network === network));
  return r?.status === 402 && accepted ? { required, accepted }
    : { status: r?.status ?? null, location: r?.headers.get("location") ?? null };
}

function header(required: any, accepted: any, id: string): string {
  const extensions = withPaymentId(required, id);
  return encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted), ...(extensions ? { extensions } : {}) } as any);
}

async function send(url: string, sig: string, id: string, rr?: RouteRequest) {
  try {
    const r = await fetchNoFollow(url, { ...routeInit(rr, { "PAYMENT-SIGNATURE": sig, "Idempotency-Key": id }),
      signal: AbortSignal.timeout(15_000) });
    await r.arrayBuffer();
    let ref: string | null = null;
    const pr = r.headers.get("payment-response");
    if (pr) { try { ref = String((decodePaymentResponseHeader(pr) as any)?.transaction ?? "") || null; } catch { ref = null; } }
    return { status: r.status, ref };
  } catch (e) {
    return { status: 0, ref: null as string | null, error: String(e).slice(0, 160) };
  }
}

/** Grades the answers to one payment identifier against the settlements the double made for it. */
function grade(check: string, answers: { status: number; ref: string | null }[], txs: string[], extra: object): Result {
  const grants = answers.filter((a) => served(a.status));
  const stray = grants.filter((a) => a.ref !== txs[0]);
  const pass = txs.length === 1 && grants.length >= 1 && stray.length === 0;
  const error = txs.length > 1 ? `one payment identifier was charged ${txs.length} times`
    : txs.length === 0 ? "nothing was settled, so nothing was graded"
      : grants.length === 0 ? "the payment was settled but no request was served"
        : stray.length ? "a served answer does not name the one settlement" : undefined;
  return res(check, pass, { ...extra, successful_settles: txs.length, served: grants.length,
    statuses: answers.map((a) => a.status), ...(error ? { error } : {}) });
}

/** R12: `parallel` requests with one payment identifier, all at once, to `url`. */
export async function probeParallel(url: string, double: Double, opts: ConcurrencyOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeParallelRun(url, double, opts), opts);
}

async function probeParallelRun(url: string, double: Double, opts: ConcurrencyOptions): Promise<Result[]> {
  const o = await offer(url, opts.network, opts);
  if (!("accepted" in o)) {
    // A 3xx is not followed (XC-156): nothing was graded, and the redirect is not a failure in itself.
    if (isRedirect(o.status)) {
      return [{ check: R12, pass: false, status: "unsupported", detail: { status: o.status, ...redirectDetail(o.status!, o.location) } }];
    }
    return [res(R12, false, { status: o.status, error: "the route did not answer 402 with an exact offer, so nothing was graded" })];
  }
  if (!declares(o.required)) return [unsupported(R12, { network: o.accepted.network })];
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(o.accepted, url, opts.operatorPermission);
  if (notPaid) {
    return [{ check: R12, pass: false, status: "unsupported", detail: { network: o.accepted.network, reason: notPaid } }];
  }
  const n = Math.max(2, opts.parallel ?? 8);
  const id = newPaymentId();
  double.mode = "reference";
  double.settleDelayMs = opts.settleDelayMs ?? 300;
  const before = double.successes.length;
  try {
    const callsBefore = double.calls.length;
    const answers = await Promise.all(Array.from({ length: n }, () => send(url, header(o.required, o.accepted, id), id, opts)));
    // XC-157: the batch is the check's control (attributed by its time window); not one answer served and not one
    // /verify or /settle in it means every payment was refused before any facilitator call: the check is not graded.
    if (refusedBeforeFacilitator(answers.some((x) => served(x.status)), facilitatorCallsSince(double.calls, callsBefore))) {
      return [{ check: R12, pass: false, status: "unsupported",
        detail: { network: o.accepted.network, statuses: answers.map((x) => x.status), reason: REFUSED } }];
    }
    return [grade(R12, answers, double.successes.slice(before), { network: o.accepted.network, parallel: n })];
  } finally { double.settleDelayMs = 0; }
}

/** R13: one payment identifier sent to replica `a`, then to replica `b`, then to both at once. */
export async function probeReplicas(a: string, b: string, double: Double, opts: ConcurrencyOptions = {}): Promise<Result[]> {
  refuseRoute([a, b], opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeReplicasRun(a, b, double, opts), opts);
}

async function probeReplicasRun(a: string, b: string, double: Double, opts: ConcurrencyOptions): Promise<Result[]> {
  const oa = await offer(a, opts.network, opts);
  const ob = await offer(b, opts.network, opts);
  if (!("accepted" in oa) || !("accepted" in ob)) {
    const statuses = [oa, ob].map((x) => ("accepted" in x ? 402 : x.status));
    // A replica that answered a 3xx, with no other non-402 answer, is unsupported (XC-156); any other answer fails as before.
    const redirected = [oa, ob].filter((x) => !("accepted" in x) && isRedirect(x.status)) as { status: number; location: string | null }[];
    if (redirected.length && statuses.every((s) => s === 402 || isRedirect(s))) {
      return [{ check: R13, pass: false, status: "unsupported", detail: { status: statuses,
        ...redirectDetail(redirected[0].status, redirected[0].location) } }];
    }
    return [res(R13, false, { status: statuses,
      error: "a replica did not answer 402 with an exact offer, so nothing was graded" })];
  }
  if (!declares(oa.required) || !declares(ob.required)) {
    return [unsupported(R13, { network: oa.accepted.network,
      declares_payment_identifier: { "replica a": declares(oa.required), "replica b": declares(ob.required) } })];
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(oa.accepted, [a, b], opts.operatorPermission) ?? whyNotPaid(ob.accepted, [a, b], opts.operatorPermission);
  if (notPaid) {
    return [{ check: R13, pass: false, status: "unsupported", detail: { network: oa.accepted.network, reason: notPaid } }];
  }
  const id = newPaymentId();
  double.mode = "reference";
  double.settleDelayMs = opts.settleDelayMs ?? 300;
  const before = double.successes.length;
  try {
    const callsBefore = double.calls.length;
    const first = await send(a, header(oa.required, oa.accepted, id), id, opts);
    const other = await send(b, header(ob.required, ob.accepted, id), id, opts);
    const both = await Promise.all([send(a, header(oa.required, oa.accepted, id), id, opts),
      send(b, header(ob.required, ob.accepted, id), id, opts)]);
    // XC-157: the batch is the check's control (attributed by its time window); not one answer served and not one
    // /verify or /settle in it means every payment was refused before any facilitator call: the check is not graded.
    if (refusedBeforeFacilitator([first, other, ...both].some((x) => served(x.status)),
      facilitatorCallsSince(double.calls, callsBefore))) {
      return [{ check: R13, pass: false, status: "unsupported",
        detail: { network: oa.accepted.network, statuses: [first, other, ...both].map((x) => x.status), reason: REFUSED } }];
    }
    return [grade(R13, [first, other, ...both], double.successes.slice(before),
      { network: oa.accepted.network, sequence: ["replica a", "replica b", "both at once"] })];
  } finally { double.settleDelayMs = 0; }
}
