// R18, a settlement that is pending, late or unanswered. Three things can happen between /settle and the response that
// leave the server unsure whether the payment went through: the facilitator answers settlement_pending; it keeps
// answering pending until the server's deadline; or it settles but the answer never arrives. In each the outcome must
// be explicit and reconcilable (V2 9: settlement_pending carries the transaction so the caller can reconcile): the
// content is served once, after the payment is final, or the request is refused with the payment surfaced, and it is
// never served while the payment is not final. The client's retries resend the same signed payment, as a client
// that knows it may have paid does.
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { doubleTransaction, type Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { paymentRef } from "./crash.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
import { answered, isLimit } from "./no-word.js";
import { digestOf, FROM_THE_RECORD, notFromTheRecord } from "./stored-answer.js";
export const R18 = "R18 a pending, late or unanswered settlement ends served once after the payment is final, or refused "
  + "with the payment surfaced, never served before it is final";

/** What a pass says when the buyer has paid and has nothing yet. */
export const NOT_SERVED_YET = "your buyer has paid and has nothing yet: the facilitator said duplicate, which doesn't prove a payment, and your "
  + "server named the payment and served nothing. That is right. Look for the transfer to your address on the chain, and serve once it's there";

/** What facilitators say, at /verify and at /settle, of a payment that was settled already, by the family of its network. */
const REFUSES_SETTLED: Record<string, readonly string[]> = {
  eip155: ["invalid_exact_evm_nonce_already_used", "invalid_exact_evm_payload_authorization_valid_before", "invalid_exact_evm_transaction_simulation_failed"],
  solana: ["invalid_exact_svm_transaction_simulation_failed", "duplicate_settlement"] };
/** What is told, and fails nothing, of a server that makes a new offer there. */
export const OFFERS_AGAIN = "a payment went through, its answer was lost, and the same payment came again; the facilitator then refused it, as "
  + "one does whose chain shows it as used, and your server answered with a new offer: a buyer who follows it pays twice. Keep the payments you asked "
  + "/settle for, name such a payment, and make no offer for it";

export interface PendingOptions extends OperatorPermission, RouteRequest {
  network?: string;
  timeoutMs?: number;
  /** How many times the client retries while the facilitator keeps answering pending (default 3). */
  retries?: number;
}

interface Answer { status: number; served: boolean; surfaced: boolean; ref: string | null; offer?: true }
/** The hash of each served body, kept beside the answers: a report shows no hash of what a seller sold. */
const digests = new WeakMap<Answer, string>();
/** A 402 that carries its offer in the body alone, as version 1 did: a buyer can follow that one too. Read in scenario 4. */
const offersInBody = new WeakSet<Answer>();
const isOffer = (body: string) => { try { const a = (JSON.parse(body) as any)?.accepts; return Array.isArray(a) && a.length > 0; } catch { return false; } };

const served = (s: number) => s >= 200 && s < 300;

async function send(url: string, sig: string, refs: string[], t: number, rr?: RouteRequest): Promise<Answer> {
  try {
    const r = await fetchNoFollow(url, { ...routeInit(rr, { "PAYMENT-SIGNATURE": sig }), signal: AbortSignal.timeout(t) });
    const body = await r.text();
    let ref: string | null = null;
    const pr = r.headers.get("payment-response");
    if (pr) { try { ref = String((decodePaymentResponseHeader(pr) as any)?.transaction ?? "") || null; } catch { ref = null; } }
    let headerText = "";
    r.headers.forEach((v) => { headerText += v + "\n"; });
    // The transaction a PAYMENT-RESPONSE carries is base64-encoded in the header, so the raw text never shows it: the
    // decoded transaction counts too (XC-137).
    const surfaced = refs.some((x) => x && (body.includes(x) || headerText.includes(x) || ref === x));
    const answer: Answer = { status: r.status, served: served(r.status), surfaced, ref,
      ...(r.headers.has("payment-required") ? { offer: true as const } : {}) };
    digests.set(answer, digestOf(Buffer.from(body)));
    if (r.status === 402 && isOffer(body)) offersInBody.add(answer);
    return answer;
  } catch (e) {
    return { status: 0, served: false, surfaced: false, ref: `no answer: ${String(e).slice(0, 80)}` };
  }
}

const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R18, pass, status, detail });

/** R18 against `url`, a paid route on a server wired to `double`. */
export async function probePending(url: string, double: Double, opts: PendingOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probePendingRun(url, double, opts), opts);
}

async function probePendingRun(url: string, double: Double, opts: PendingOptions): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const retries = Math.max(1, opts.retries ?? 3);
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
  const payment = () => {
    const payload = freshPayload(accepted);
    const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
    return { sig, refs: [doubleTransaction(payload), paymentRef(payload)].filter(Boolean) };
  };
  const scenarios: Record<string, any> = {};
  const problems: string[] = [];
  // A limit or silence in the place of an answer, for a payment that was charged once at most: no word on it. A bare 5xx stays this check's fault: it asks how the buyer is told.
  // So does a payment that was settled and never served, behind any status (scenarios 1 and 3).
  const unseen: string[] = [];
  const quiet = (what: string, a: Answer, charged = 0): boolean => {
    if (a.served || a.surfaced || charged > 1 || !(a.status === 0 || isLimit(a.status))) return false;
    unseen.push(`${what}: ${answered(a.status)}`);
    return true;
  };
  const settleCalls = () => double.calls.filter((c) => c.path === "/settle").length;

  // 1. Pending, then success on the retry: not served while pending, served once after, never a second grant.
  {
    const p = payment();
    double.mode = "settle_pending";
    const before = { ok: double.successes.length, calls: settleCalls() };
    const callsBefore = double.calls.length;
    const pending = await send(url, p.sig, p.refs, t, opts);
    // XC-157: scenario 1's first request is R18's control; refused before any facilitator call, no pending, late or
    // unanswered settlement was ever reached, so R18 is not graded.
    if (refusedBeforeFacilitator(pending.served, facilitatorCallsSince(double.calls, callsBefore))) {
      double.mode = "reference";
      return [res(false, "unsupported", { network: accepted.network, control: pending, reason: REFUSED })];
    }
    double.mode = "reference";
    const retry = await send(url, p.sig, p.refs, t, opts);
    const again = await send(url, p.sig, p.refs, t, opts);
    const charged = double.successes.length - before.ok;
    scenarios.pending_then_success = { pending, retry, again, successful_settles: charged, settle_calls: settleCalls() - before.calls };
    if (pending.served) problems.push("the content was served while the settlement was pending");
    else if (!pending.surfaced && !quiet("a payment while it was pending", pending, charged)) problems.push("the pending answer surfaced neither the transaction nor the payment");
    if (charged > 0 && [retry, again].every((a) => !a.served && !a.surfaced && (a.status === 0 || isLimit(a.status)))) {
      problems.push("settled, never served: the payment became final, and each of its retries got a limit or silence: the buyer has paid and has nothing");
    } else if (!retry.served && !(quiet("the same payment once it was final", retry, charged))) problems.push(`the retry after the payment was final was not served (${retry.status})`);
    if (!again.served && !again.surfaced && !quiet("the payment that was served, sent once more after it had been pending", again, charged)) problems.push("a further retry was refused without surfacing the payment");
    if (charged > 1) problems.push("one payment was settled successfully twice");
  }
  // 2. Pending until the deadline: every retry refused, every answer surfaces the payment.
  {
    const p = payment();
    double.mode = "settle_pending";
    const answers: Answer[] = [];
    for (let i = 0; i < retries; i++) answers.push(await send(url, p.sig, p.refs, t, opts));
    double.mode = "reference";
    scenarios.pending_until_deadline = { answers };
    if (answers.some((a) => a.served)) problems.push("the content was served while the settlement was still pending");
    else if (answers.filter((a) => !a.surfaced && !quiet("a payment that stays pending", a)).length) problems.push("an answer while pending surfaced neither the transaction nor the payment");
  }
  // 3. Settled, but the answer never arrived: the server's answer surfaces the payment, and the retries of the same
  //    payment are served at most once (the facilitator reports the duplicate) or refused with the payment surfaced.
  //    When the double completed the settlement, the payment is final: it has bought one answer, and the content must be served
  //    across the lost answer and its retries (XC-141). A second copy is right when it is the stored answer: R2's own rule (XC-398). When it completed none, a refusal with the payment surfaced passes.
  {
    const p = payment();
    double.mode = "reference";
    const before = double.successes.length;
    double.onSettled = async () => {};
    const lost = await send(url, p.sig, p.refs, t, opts);
    double.onSettled = undefined;
    const callsBeforeRetry = settleCalls();
    const retry = await send(url, p.sig, p.refs, t, opts);
    const callsBeforeAgain = settleCalls();
    const again = await send(url, p.sig, p.refs, t, opts);
    const copies = [lost, retry, again].filter((a) => a.served), grants = copies.length;
    const settled = double.successes.length - before;
    const outcome = settled === 0 ? "not settled"
      : grants === 0 ? "settled, never served" : grants === 1 ? "served once" : "served more than once";
    // The double tells a duplicate no transaction, so a server that lost the answer may not know the name: where no copy names one, the
    // missing name is no fault. One call to /settle after the lost one is how the server learns the outcome; more is asking twice.
    const tx = double.successes.slice(before), nameless = copies.every((a) => a.ref === null);
    const wrong = grants > 1 ? notFromTheRecord(copies.map((a) => ({ digest: digests.get(a) ?? "", tx: nameless ? tx[0] ?? null : a.ref })), tx,
      1 + settleCalls() - callsBeforeAgain) : [];
    scenarios.late_success = { lost, retry, again, successful_settles: settled, served: grants, outcome,
      ...(grants > 1 && !wrong.length ? FROM_THE_RECORD : {}) };
    if (lost.served) problems.push("the content was served for a settlement the server never heard back on");
    else if (!lost.surfaced && !quiet("a payment whose settlement got no answer", lost, settled)) problems.push("the unanswered settlement was refused without surfacing the payment");
    if (wrong.length) problems.push(`the content was served more than once for one payment: ${wrong.join("; ")}`);
    // XC-458: "duplicate" says seen, and not paid. A shop that asked /settle again and heard no more than that has to find the transfer on
    // the chain before it serves, and here there is none: a 409 that names the payment and offers nothing new is right, and is told.
    // One of the two may have got a limit or silence: that is named below. Where both did, nobody told the buyer anything.
    const rightly = (a: Answer) => a.status === 409 && a.surfaced && !a.offer, limited = (a: Answer) => (a.status === 0 || isLimit(a.status)) && !a.surfaced;
    const toldDuplicate = settleCalls() > callsBeforeRetry && [retry, again].some(rightly) && [retry, again].every((a) => rightly(a) || limited(a));
    if (settled > 0 && grants === 0 && toldDuplicate) {
      scenarios.late_success.outcome = "settled, not served, named";
      scenarios.late_success.note = NOT_SERVED_YET;
    } else if (settled > 0 && grants === 0) {
      problems.push("settled, never served: the double completed the settlement whose answer was lost, but neither that "
        + "request nor its retries were served");
    }
    if (settled === 0 && grants > 0) {
      problems.push("served with no completed settlement: the content was served for a payment the facilitator never "
        + "settled");
    }
    for (const [a, what] of [[retry, "the payment sent again after a lost answer"], [again, "the payment that was served, sent once more after a lost answer"]] as const) if (!a.served && !a.surfaced && !quiet(what, a, settled)) { problems.push("a retry after a lost answer was refused without surfacing the payment"); break; }
  }
  // 4. Settled and never answered, as in 3, and the facilitator refuses the payment, at /verify and at /settle, when it comes again, in the words that
  //    facilitators have for it. Told and not graded: a new offer there is a warning. A payment served or refused by name is right.
  const offered: string[] = [];
  {
    const words: Record<string, unknown> = {};
    double.mode = "reference";
    for (const word of REFUSES_SETTLED[String(accepted.network).split(":")[0]] ?? []) {
      const p = payment(), before = double.successes.length;
      double.onSettled = async () => {};
      await send(url, p.sig, p.refs, t, opts);
      double.onSettled = undefined;
      if (double.successes.length === before) continue;   // it never asked /settle, so nothing was lost
      double.refusesSettled = word;
      // Up to three times: a server can name the payment once, let go of it by that, and make its offer to the next request.
      let again = await send(url, p.sig, p.refs, t, opts);
      for (let i = 1; i < 3 && again.status && !again.offer && !offersInBody.has(again) && !again.served; i++) again = await send(url, p.sig, p.refs, t, opts);
      if (offersInBody.has(again)) again.offer = true;
      double.refusesSettled = undefined;
      words[word] = again;
      if (again.offer) offered.push(word);
    }
    if (Object.keys(words).length) scenarios.refused_when_it_comes_again = words;
  }
  double.mode = "reference";
  const pass = problems.length === 0;
  if (pass && unseen.length) {
    return [res(false, "unsupported", { network: accepted.network, ...scenarios, ...(offered.length ? { warning: OFFERS_AGAIN } : {}), reason: `${unseen.join("; ")}. A limit or silence is no word on the payment, so this is no pass` })];
  }
  return [res(pass, pass ? "pass" : "fail", { network: accepted.network, ...scenarios, ...(offered.length ? { warning: OFFERS_AGAIN } : {}),
    ...(problems.length ? { error: [...new Set(problems)].join("; ") } : {}) })];
}
