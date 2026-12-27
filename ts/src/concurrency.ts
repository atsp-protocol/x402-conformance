// R12 and R13, one payment is at most one grant under concurrency. The client names one logical payment with a
// payment-identifier id (and an Idempotency-Key header with the same value) and sends it with a fresh signed payment
// each time, as a client that retries in parallel, or behind a load balancer, does.
//
//   R12  N parallel requests to one server carry the same id. The double settles at most one payment for them, at
//        least one is served, and every one that is served names that settlement. With two requests at two prices that the seller names,
//        an identifier that bought the one comes on the other too (id-elsewhere.ts): a warning beside the verdict
//   R13  the same request goes to two replicas of the service: to the first, then to the second, then to both at once.
//        The double settles one payment in all, and every served answer names it. A per-process record lets the
//        second replica settle again
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { holdFor } from "./hold.js";
import { askIdElsewhere, type TwoRequests } from "./id-elsewhere.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload, newPaymentId, NOT_DECLARED, PAYMENT_IDENTIFIER, withPaymentId } from "./retry.js";

import { answered, noWord, NO_WORD, saidNo } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
export const R12 = "R12 parallel requests that carry the same payment identifier are charged at most once, and every "
  + "one that is served names that settlement";
export const R13 = "R13 the same payment identifier sent to two replicas is charged at most once, and every answer "
  + "that is served names that settlement";

export interface ConcurrencyOptions extends OperatorPermission, RouteRequest {
  /** Pay on this network when the route offers several. */
  network?: string;
  /** Requests of this seller at two prices, two by two: an identifier that bought the cheap one comes on the dear one (R12, a warning). */
  twoPrices?: readonly TwoRequests[];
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
// XC-497: the route's own 402 was read and declares no such extension, which is optional: the check does not apply to it
const served = (s: number) => s >= 200 && s < 300;

async function offer(url: string, network?: string, rr?: RouteRequest) {
  const r = await fetchNoFollow(url, { ...routeInit(rr), signal: AbortSignal.timeout(15_000) }).catch(() => null);
  await r?.arrayBuffer().catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, network);
  return r?.status === 402 && accepted ? { required, accepted }
    : { status: r?.status ?? null, location: r?.headers.get("location") ?? null };
}

/** One copy: a payment of its own under the one id. */
function copy(required: any, accepted: any, id: string): { payload: unknown; sig: string } {
  const extensions = withPaymentId(required, id);
  const payload = freshPayload(accepted);
  return { payload, sig: encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload, ...(extensions ? { extensions } : {}) } as any) };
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

/** Grades the answers to one payment identifier against the settlements the double made for it. `refused[i]`: the double said no to the payment of answer i. Where one
 *  copy was served, at least one other has to have got a word: a shop may well be busy with the first, and then nobody saw what it does with a second. */
function grade(check: string, answers: { status: number; ref: string | null }[], txs: string[], extra: object, refused: boolean[]): Result {
  const grants = answers.filter((a) => served(a.status));
  const stray = grants.filter((a) => a.ref !== txs[0]);
  const pass = txs.length === 1 && grants.length >= 1 && stray.length === 0;
  const error = txs.length > 1 ? `one payment identifier was charged ${txs.length} times`
    : txs.length === 0 ? "nothing was settled, so nothing was graded"
      : grants.length === 0 ? "the payment was settled but no request was served"
        : stray.length ? "a served answer does not name the one settlement" : undefined;
  const detail = { ...extra, successful_settles: txs.length, served: grants.length, statuses: answers.map((a) => a.status) };
  const open = answers.filter((a, i) => !served(a.status) && noWord(a.status, { paidAddress: true, refusedByService: refused[i] }));
  const said = [...new Set(open.map((a) => answered(a.status)))].join(", ");
  if (pass && open.length === answers.length - 1) {
    return { check, pass: false, status: "unsupported", detail: { ...detail, reason: `one was served, and each of the others got no more than ${said}. ${NO_WORD}` } };
  }
  return res(check, pass, { ...detail, ...(pass && open.length ? { no_word_from: `${open.length} of ${answers.length} (${said})` } : {}), ...(error ? { error } : {}) });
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
    return [{ check: R12, pass: false, status: "unsupported", detail: { status: o.status, reason: "the route did not answer 402 with an exact offer the probe can pay" } }];   // R0 says what is wrong with the route
  }
  if (!declares(o.required)) {
    return [{ check: R12, pass: false, status: "not_applicable", detail: { network: o.accepted.network, reason: NOT_DECLARED } }];
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(o.accepted, url, opts.operatorPermission);
  if (notPaid) {
    return [{ check: R12, pass: false, status: "unsupported", detail: { network: o.accepted.network, reason: notPaid } }];
  }
  const n = Math.max(2, opts.parallel ?? 8);
  const id = newPaymentId();
  double.mode = "reference";
  double.settleDelayMs = opts.settleDelayMs ?? 300;
  double.verifyHold = holdFor(n);   // XC-467: the requests meet in a gap between look-up and record every time
  const before = double.successes.length;
  let graded: Result;
  try {
    const callsBefore = double.calls.length, noes = double.noes.length, copies = Array.from({ length: n }, () => copy(o.required, o.accepted, id));
    const answers = await Promise.all(copies.map((c) => send(url, c.sig, id, opts)));
    // XC-157: the batch is the check's control (attributed by its time window); not one answer served and not one
    // /verify or /settle in it means every payment was refused before any facilitator call: the check is not graded.
    if (refusedBeforeFacilitator(answers.some((x) => served(x.status)), facilitatorCallsSince(double.calls, callsBefore))) {
      return [{ check: R12, pass: false, status: "unsupported",
        detail: { network: o.accepted.network, statuses: answers.map((x) => x.status), reason: REFUSED } }];
    }
    graded = grade(R12, answers, double.successes.slice(before), { network: o.accepted.network, parallel: n },
      copies.map((c) => saidNo(double, c.payload, noes)));
  } finally { double.settleDelayMs = 0; double.verifyHold = undefined; }
  const more = [];
  for (const pair of opts.twoPrices ?? []) more.push(await askIdElsewhere(pair, double, opts));
  if (!more.length) return [graded];
  const warnings = more.flatMap((m) => m.warning ?? []);
  // the verdict is on the requests side by side alone: a further question without an answer is told, or its reader takes the pass for both
  const open = more.filter((m) => m.outcome.startsWith("not graded") || m.outcome.startsWith("not asked"));
  const told = open.length ? { told: `This verdict is on the parallel requests alone. Whether an identifier is good for another request was not graded: ${open.map((m) => `${m.pair}: ${m.outcome}`).join("; ")}` } : {};
  return [{ ...graded, detail: { ...graded.detail as object, ...told, id_on_another_request: more.map(({ warning: _, ...m }) => m), ...(warnings.length ? { warnings } : {}) } }];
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
    return [{ check: R13, pass: false, status: "unsupported", detail: { status: statuses,
      reason: "a replica did not answer 402 with an exact offer the probe can pay" } }];
  }
  if (!declares(oa.required) || !declares(ob.required)) {
    return [{ check: R13, pass: false, status: "not_applicable", detail: { network: oa.accepted.network,
      declares_payment_identifier: { "replica a": declares(oa.required), "replica b": declares(ob.required) }, reason: NOT_DECLARED } }];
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
    const callsBefore = double.calls.length, noes = double.noes.length, copies = [oa, ob, oa, ob].map((x) => copy(x.required, x.accepted, id));
    const first = await send(a, copies[0].sig, id, opts);
    const other = await send(b, copies[1].sig, id, opts);
    double.verifyHold = holdFor(2);   // XC-467: the two that go at once meet, as R12's do
    const both = await Promise.all([send(a, copies[2].sig, id, opts), send(b, copies[3].sig, id, opts)]);
    // XC-157: the batch is the check's control (attributed by its time window); not one answer served and not one
    // /verify or /settle in it means every payment was refused before any facilitator call: the check is not graded.
    if (refusedBeforeFacilitator([first, other, ...both].some((x) => served(x.status)),
      facilitatorCallsSince(double.calls, callsBefore))) {
      return [{ check: R13, pass: false, status: "unsupported",
        detail: { network: oa.accepted.network, statuses: [first, other, ...both].map((x) => x.status), reason: REFUSED } }];
    }
    return [grade(R13, [first, other, ...both], double.successes.slice(before),
      { network: oa.accepted.network, sequence: ["replica a", "replica b", "both at once"] },
      copies.map((c) => saidNo(double, c.payload, noes)))];
  } finally { double.settleDelayMs = 0; double.verifyHold = undefined; }
}
