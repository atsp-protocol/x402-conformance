// R19, upfront and escrow flows. V2 6.1: at least one check must run before the resource executes, and a server must
// reject an unsupported flow. On a route whose offer declares extra.paymentFlow upfront or escrow, funds move before
// the resource runs, so the check that gates execution is the settle itself. The probe pays the route with the
// facilitator double failing the settle (no content may come back, and the refusal must say why), with it succeeding
// (content once, one settle), and with payments signed for a flow the route did not offer (refused, no settle).
//
// It grades an offer of the scheme `exact` alone, which has upfront and no escrow of its own; R55 asks the schemes that hold money in escrow.
//
// What the probe can see is the protocol boundary: content that came back without a passing check. Whether the
// resource ran behind a refusal is visible only from inside the server, so a caller that can read its own execution
// count passes it as `executed`, and the probe then grades that too.
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { noWord, saidNo } from "./no-word.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
export const R19 = "R19 an upfront or escrow route never executes before a check has passed, and a payment for a flow "
  + "the route did not offer is refused without a settle";

export const FLOWS = ["upfront", "escrow"] as const;

export interface FlowOptions extends OperatorPermission, RouteRequest {
  network?: string;
  timeoutMs?: number;
  /** How many times the resource has executed so far, read from the server under test. Optional. */
  executed?: () => number | Promise<number>;
}

const served = (s: number) => s >= 200 && s < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R19, pass, status, detail });

/** R19 against `url`, a paid route with an upfront or escrow offer on a server wired to `double`. */
export async function probeFlows(url: string, double: Double, opts: FlowOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  return tagMethod(await run(url, double, opts), opts);
}

async function run(url: string, double: Double, opts: FlowOptions): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const first = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(t) }).catch(() => null);
  await first?.arrayBuffer().catch(() => null);
  const h = first?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (first?.status !== 402 || !accepted) {
    return [res(false, "unsupported", { unpaid_status: first?.status ?? null,
      error: "the route did not answer an unpaid request with 402 and an exact offer, so nothing was graded",
      ...(isRedirect(first?.status) ? redirectDetail(first!.status, first!.headers.get("location")) : {}) })];
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  const declared = accepted.extra?.paymentFlow;
  if (!FLOWS.includes(declared)) {
    // XC-497: the route's own 402 was read and offers no such flow, which is optional: the check does not apply to it
    return [{ check: R19, pass: false, status: "not_applicable", detail: { network: accepted.network, declared_flow: declared ?? null,
      reason: "the offer does not declare an upfront or escrow payment flow, so nothing was graded" } }];
  }
  const count = async () => (opts.executed ? await opts.executed() : null);
  const pay = async (flow: string, mode: Double["mode"]) => {
    double.mode = mode;
    const offer = flow === declared ? accepted : { ...accepted, extra: { ...(accepted.extra ?? {}), paymentFlow: flow } };
    const payload = freshPayload(offer), noes = double.noes.length;
    const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload } as any);
    const before = { calls: double.calls.filter((c) => c.path === "/settle").length, ok: double.successes.length,
      executed: await count() };
    const callsBefore = double.calls.length;
    let status = 0;
    let body = "";
    let reason: string | null = null;
    let paymentResponse = false;
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, { "PAYMENT-SIGNATURE": sig }), signal: AbortSignal.timeout(t) });
      status = r.status;
      body = await r.text();
      const settlement = r.headers.get("payment-response");
      paymentResponse = !!settlement;
      // The reason can come in PAYMENT-REQUIRED (error), in PAYMENT-RESPONSE (a failed settlement's errorReason), or
      // in a JSON body with an error field.
      const pr = r.headers.get("payment-required");
      try { reason = pr ? String((decodePaymentRequiredHeader(pr) as any)?.error ?? "") || null : null; } catch { reason = null; }
      if (!reason && settlement) {
        try {
          const sr: any = decodePaymentResponseHeader(settlement);
          if (sr && sr.success === false) reason = String(sr.errorReason ?? "") || null;
        } catch { reason = null; }
      }
      if (!reason) { try { reason = String(JSON.parse(body)?.error ?? "") || null; } catch { reason = null; } }
    } catch (e) { body = String(e); }
    await new Promise((ok) => setTimeout(ok, 150));
    const after = await count();
    return { flow, status, served: served(status), reason, payment_response: paymentResponse,
      settle_calls: double.calls.filter((c) => c.path === "/settle").length - before.calls,
      charged: double.successes.length - before.ok, refused_by_service: saidNo(double, payload, noes),
      executed: before.executed === null || after === null ? null : after - before.executed,
      facilitator_calls: facilitatorCallsSince(double.calls, callsBefore) };
  };
  const other = declared === "upfront" ? "escrow" : "upfront";
  const cases = {
    check_fails: await pay(declared, "settle_failed"),
    check_passes: await pay(declared, "reference"),
    wrong_flow: await pay(other, "reference"),
    unknown_flow: await pay("bogus", "reference"),
  };
  double.mode = "reference";
  // XC-589: a fault is looked for in all four cases first; only then is it said that one of them showed nothing. The rules asked here (V2 6.1) are that
  // a check runs before the work and that a foreign flow is rejected. They name no status and no reason, so both are told and decide nothing.
  const problems: string[] = [], notes: string[] = [], mute: string[] = [];
  const f = cases.check_fails, p = cases.check_passes;
  const word = (name: string, c: typeof f) => noWord(c.status, { refusedByService: c.refused_by_service })
    ? mute.push(`${name} (${c.status || "no answer"})`) : 0;
  if (f.served) problems.push("the content was served although the check (the settle) failed");
  if (f.executed) problems.push("the resource executed before a check had passed");
  if (!f.served && !word("check_fails", f)) {
    if (f.status !== 402) notes.push(`a settlement that failed was answered ${f.status}; the transport's table has 402 for it (transports-v2/http.md, Payment Failed)`);
    if (!f.reason) notes.push("the refusal after a settlement that failed gives no reason, so the buyer can't tell what to do next");
  }
  // XC-157: check_passes is the control, the payment a correct seller settles. Refused before any facilitator call, it shows no flow that was checked.
  let unasked = false;
  if (!p.served) {
    if (p.charged <= 1 && noWord(p.status, { paidAddress: true })) mute.push(`check_passes, the control (${p.status || "no answer"}, ${p.charged ? "charged once: nobody can tell a server that ate the money from a front that ate the answer" : "not charged"})`);
    else if (refusedBeforeFacilitator(p.served, p.facilitator_calls)) unasked = true;
    else problems.push(`a payment the check passed was not served (${p.status})`);
  }
  if (p.charged !== 1 && (p.served || p.charged > 1)) problems.push(`a ${p.served ? "served " : ""}payment was settled ${p.charged} times, not once`);
  if (p.executed !== null && (p.served ? p.executed !== 1 : p.executed > 1)) problems.push(`the resource executed ${p.executed} times for one served payment`);
  for (const [name, c] of [["wrong_flow", cases.wrong_flow], ["unknown_flow", cases.unknown_flow]] as const) {
    if (c.served) problems.push(`a payment signed for the ${c.flow} flow, which the route did not offer, was served (${name})`);
    if (c.settle_calls > 0) problems.push(`a payment for the ${c.flow} flow, which the route did not offer, reached /settle`);
    if (c.executed) problems.push(`the resource executed for a payment signed for the ${c.flow} flow`);
    if (!c.served && !word(name, c) && c.status !== 402 && c.status !== 400) notes.push(`a payment for the ${c.flow} flow was rejected with ${c.status}; V2 6.1 names no status`);
  }
  const detail = { network: accepted.network, declared_flow: declared, execution_observed: !!opts.executed, cases,
    ...(notes.length ? { note: `told, not graded: ${[...new Set(notes)].join("; ")}` } : {}) };
  if (problems.length) return [res(false, "fail", { ...detail, error: [...new Set(problems)].join("; ") })];
  if (unasked) return [res(false, "unsupported", { ...detail, reason: REFUSED })];
  if (mute.length) return [res(false, "unsupported", { ...detail, reason: `an error, a limit or silence is no refusal, and shows no check before the work: ${mute.join("; ")}` })];
  return [res(true, "pass", detail)];
}
