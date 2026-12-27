// R20, retry double-pay, on a real resource server. The client times out before /settle answers and retries the same
// request. The facilitator double holds /settle for `settleDelayMs`, longer than the client waits, so the first attempt
// is always abandoned while its settlement is in flight; the double then settles it, and the retry arrives after.
//
//   R20 control  the route answers 402 with an exact offer the probe can pay
//   R20a         (server) the retry carries a fresh payment and the same client idempotency key: the payment-identifier
//                id, with an Idempotency-Key header carrying the same value. It is not charged again: the double sees
//                one successful /settle for the request, and the retry gets the earlier result or a settlement
//                reference naming the first transaction
//   R20b         (server) the retry resends the same signed payment (same nonce or transaction) with the same key: the
//                double refuses a second settle of it as a duplicate, and the retry still gets the original result
//   R20c         (server) the same exchange as R20a, graded for safety: the re-signed retry under the same
//                payment-identifier id is never settled. It passes when the server refuses the retry with 409 (or
//                another 4xx naming the id) or returns the original result, with one successful /settle in all. R20a
//                stays strict: a 409 refusal loses the result the client paid for, so it fails R20a and passes R20c
//   R20a to R20c the earlier result is a 2xx with a body, or an answer that names the first settlement. An empty 2xx without that name, an error,
//                408, 425, 429 or silence is neither the result nor a refusal: unsupported, with the status
//   R20d         (server) the same signed payment sent again when the first try never reached the settlement: the double
//                drops the connection of the first try's /verify, so nothing is served and nothing is settled. The second
//                try makes the first charge: it is served, settled once and names that settlement. A warning (XC-408)
//   R20b client  checkClientRetry: a client's own timeout-and-retry is watched through a recording proxy. It passes when
//                the retry reuses the signed payment or carries the same payment-identifier id, and is flagged when it
//                re-signs a fresh payment with no key
import http from "node:http";
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, decodePaymentSignatureHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, signedExactPayload, whyNotPaid } from "./signer.js";

import { answered, noWord } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { requestsOf } from "./request-lines.js";
import { behind, handOn, headersOf, originOf, upstreamFailed } from "./upstream.js";
export const PAYMENT_IDENTIFIER = "payment-identifier";
/** XC-136: the reason R12, R13, R20a and R20c give when the route's 402 does not declare payment-identifier. */
export const NOT_DECLARED = "the route's 402 does not declare the payment-identifier extension, so this check was not graded";
/** The status of R20a and R20c on a route whose 402 declares no such extension: the two do not apply to it (XC-497). R20d, the one
 *  label this module exports, never has it. */
const NOT_OFFERED = "not_applicable" as const;
/** The status of the buyer's retry check (R20b client, by the library) for a buyer whose maker says that it never retries and that
 *  sent one payment and no second one: there is no retry to grade. Not R20d's either. */
const NO_RETRY_TO_GRADE = "not_applicable" as const;

export const R20D = "R20d a payment whose first try never reached the settlement is served and charged once when it is sent again";
export const R20D_NO_RULE = "the pinned specification has no rule on a payment that is sent again after a verification without an answer";

export interface RetryOptions extends OperatorPermission, RouteRequest {
  /** Pay on this network when the route offers several. */
  network?: string;
  /** How long the client waits for the first attempt (default 400 ms). */
  clientTimeoutMs?: number;
  /** How long the double holds /settle for the first attempt (default 1500 ms; must exceed clientTimeoutMs). */
  settleDelayMs?: number;
}

const res = (check: string, pass: boolean, detail: unknown): Result =>
  ({ check, pass, status: pass ? "pass" : "fail", detail });
const served = (s: number) => s >= 200 && s < 300;
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));

/** An exact payload for `accepted` with a fresh nonce (EVM) or transaction (Solana). On EVM it is a real EIP-3009
 * TransferWithAuthorization signed over the offer's EIP-712 domain by the run's throwaway key (XC-157), which holds
 * nothing; it throws when the offer names no domain, so a probe checks whyNotPaid() before it pays. */
export function freshPayload(accepted: any): Record<string, unknown> {
  if (String(accepted.network).startsWith("eip155:")) return signedExactPayload(accepted);
  return { transaction: randomBytes(160).toString("base64") };
}

export const newPaymentId = () => "pay_" + randomBytes(16).toString("hex");

/** XC-150: the extensions a probe's payment carries for the payment-identifier id `id`. When the route's 402 declares
 * payment-identifier, the route's extensions are echoed and that declaration keeps its schema unchanged and every member
 * of its info, with the id added (V2 5.1: info and schema are both required, and a client may append to info but not
 * delete or overwrite it). When the route does not declare it, the route's own extensions are echoed and none is added. */
export function withPaymentId(required: any, id: string): Record<string, unknown> | undefined {
  const declared = required?.extensions?.[PAYMENT_IDENTIFIER];
  if (!declared) return required?.extensions;
  return { ...required.extensions, [PAYMENT_IDENTIFIER]: { ...declared, info: { ...(declared.info ?? {}), id } } };
}

async function send(url: string, headers: Record<string, string>, timeoutMs: number, rr?: RouteRequest) {
  try {
    const r = await fetchNoFollow(url, { ...routeInit(rr, headers), signal: AbortSignal.timeout(timeoutMs) });
    const body = await r.text();
    let ref: string | null = null;
    const pr = r.headers.get("payment-response");
    if (pr) { try { ref = String((decodePaymentResponseHeader(pr) as any)?.transaction ?? "") || null; } catch { ref = null; } }
    // the error a PAYMENT-REQUIRED carries, which is where a 402 refusal would name the id
    let required = "";
    const h = r.headers.get("payment-required");
    if (h) { try { required = String((decodePaymentRequiredHeader(h) as any)?.error ?? ""); } catch { required = ""; } }
    return { status: r.status, timedOut: false, body: body.slice(0, 300), ref, required };
  } catch (e) {
    const timedOut = (e as Error)?.name === "TimeoutError" || (e as Error)?.name === "AbortError";
    return { status: 0, timedOut, body: timedOut ? "" : String(e), ref: null as string | null, required: "" };
  }
}

type Sent = Awaited<ReturnType<typeof send>>;
/** Whether an answer names this transaction, in PAYMENT-RESPONSE or in its body. */
const names = (a: Sent, tx: string | null): boolean => !!tx && (a.ref === tx || a.body.includes(tx));
/** Whether a retry got the earlier result: a 2xx with a body, or any answer that names the first settlement. A route that sells by 204 names it. */
const gotEarlier = (a: Sent, tx: string | null): boolean => names(a, tx) || (served(a.status) && a.body !== "");
/** Why the answer to a retry says neither that the buyer has the earlier result nor that it is refused, or null when it says one of the two. */
function saysNothing(a: Sent, tx: string | null): string | null {
  if (gotEarlier(a, tx)) return null;
  if (served(a.status)) return `the retry got ${a.status} with nothing in it: no body, and no PAYMENT-RESPONSE that names the first settlement. That is neither the earlier result nor a refusal`;
  return noWord(a.status, { paidAddress: true }) ? `the retry got ${a.status || "no answer"}, which is no word on it: neither the earlier result nor a refusal` : null;
}

/** Waits until the double has answered `n` /settle calls in total, or `ms` passes. */
async function settled(double: Double, n: number, ms: number) {
  const end = Date.now() + ms;
  while (double.settleAnswers < n && Date.now() < end) await sleep(25);
  await sleep(250);   // give the server's after-settle hook time to record the result
}

export async function probeRetry(url: string, double: Double, opts: RetryOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeRetryRun(url, double, opts), opts);
}

async function probeRetryRun(url: string, double: Double, opts: RetryOptions): Promise<Result[]> {
  const out: Result[] = [];
  const wait = opts.clientTimeoutMs ?? 400;
  const delay = Math.max(opts.settleDelayMs ?? 1500, wait + 500);
  requestsOf("R20");
  const r = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(15_000) }).catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  const ctl = "R20 control: the route answers 402 with an exact offer the probe can pay";
  if (r && isRedirect(r.status)) {
    // A 3xx is not followed (XC-156): nothing was graded, and the redirect is not a failure in itself.
    out.push({ check: ctl, pass: false, status: "unsupported", detail: { status: r.status, network: opts.network ?? null,
      ...redirectDetail(r.status, r.headers.get("location")) } });
    return out;
  }
  if (noWord(r?.status ?? 0)) {
    out.push({ check: ctl, pass: false, status: "unsupported", detail: { status: r?.status ?? null, network: opts.network ?? null,
      reason: `the unpaid request got no more than this: ${answered(r?.status ?? 0)}. That is no word on the price, so nothing was paid and no retry is graded` } });
    return out;
  }
  if (r?.status !== 402 || !accepted) {
    out.push(res(ctl, false, { status: r?.status ?? null, network: opts.network ?? null }));
    return out;
  }
  const R20A = "R20a a retry with a fresh payment and the same idempotency key is not charged again and gets the "
    + "earlier result";
  const R20C = "R20c a retry re-signed under the same payment-identifier id is refused with 409 (or a 4xx naming the id) "
    + "or gets the original result, and is never settled";
  const R20B = "R20b a retry resending the same signed payment is not settled twice and gets the original result";
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is
  // sent and the check is not graded.
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) {
    const why = { network: accepted.network, reason: notPaid };
    for (const check of [ctl, R20A, R20C, R20B]) out.push({ check, pass: false, status: "unsupported", detail: why });
    out.push(first20d("unsupported", why));
    return out;
  }
  out.push(res(ctl, true, { network: accepted.network, declares_payment_identifier: !!required.extensions?.[PAYMENT_IDENTIFIER] }));
  const header = (id: string) => {
    const extensions = withPaymentId(required, id);
    return encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
      payload: freshPayload(accepted), ...(extensions ? { extensions } : {}) } as any);
  };
  const firstAttempt = async (id: string, sig: string) => {
    double.mode = "reference";
    double.settleDelayMs = delay;
    const before = { successes: double.successes.length, answers: double.settleAnswers };
    const callsBefore = double.calls.length;
    const first = await send(url, { "PAYMENT-SIGNATURE": sig, "Idempotency-Key": id }, wait, opts);
    // The first settle may never have been asked for (the server refused before /settle); wait only for one that was.
    const asked = double.calls.filter((c) => c.path === "/settle").length > before.answers;
    if (asked) await settled(double, before.answers + 1, delay + 3000);
    double.settleDelayMs = 0;
    // XC-157: the first attempt is the exchange's control payment; refused before any facilitator call, the fault the
    // check names was never reached.
    const refused = refusedBeforeFacilitator(served(first.status), facilitatorCallsSince(double.calls, callsBefore));
    return { before, first, firstTx: double.successes.slice(before.successes)[0] ?? null, refused };
  };

  // R20a: same key, fresh payment. R20c grades the same exchange for safety only. Both grade how the server
  // deduplicates one payment-identifier id, so on a route that does not declare the extension neither is graded and
  // that exchange is not sent (XC-136); R20b, the same signed payment resent, is graded either way.
  let r20c: Result;
  if (!required.extensions?.[PAYMENT_IDENTIFIER]) {
    // XC-497: the route's own 402 was read and declares no such extension, which is optional: the two do not apply to it
    const why = { network: accepted.network, reason: NOT_DECLARED };
    out.push({ check: R20A, pass: false, status: NOT_OFFERED, detail: why });
    r20c = { check: R20C, pass: false, status: NOT_OFFERED, detail: why };
  } else {
    const id = newPaymentId();
    requestsOf("R20a", "R20c");   // one exchange, read for both
    const { before, first, firstTx, refused: neverReached } = await firstAttempt(id, header(id));
    if (neverReached) {
      const why = { first: { timed_out: first.timedOut, status: first.status }, reason: REFUSED };
      out.push({ check: R20A, pass: false, status: "unsupported", detail: why });
      r20c = { check: R20C, pass: false, status: "unsupported", detail: why };
    } else {
    const retry = await send(url, { "PAYMENT-SIGNATURE": header(id), "Idempotency-Key": id }, 15_000, opts);
    const charges = double.successes.length - before.successes;
    const earlier = gotEarlier(retry, firstTx), nothing = first.timedOut && charges <= 1 ? saysNothing(retry, firstTx) : null;
    const seen = { first: { timed_out: first.timedOut, status: first.status }, retry: { status: retry.status, settlement_ref: retry.ref }, successful_settles: charges };
    out.push(nothing ? { check: R20A, pass: false, status: "unsupported", detail: { ...seen, reason: nothing } } : res(R20A, first.timedOut && charges === 1 && earlier,
      { first: { timed_out: first.timedOut, status: first.status }, retry: { status: retry.status, settlement_ref: retry.ref },
        successful_settles: charges, first_transaction: firstTx,
        ...(first.timedOut ? {} : { error: "the first attempt answered before the client gave up; nothing was retried" }),
        ...(charges > 1 ? { error: "the request was paid twice" } : {}),
        ...(charges === 1 && !earlier ? { error: "not charged twice, but the retry lost the earlier result" } : {}) }));
    const namesId = retry.body.includes(id) || retry.required.includes(id);
    const refused = retry.status === 409 || (retry.status >= 400 && retry.status < 500 && namesId);
    r20c = nothing && !refused ? { check: R20C, pass: false, status: "unsupported", detail: { ...seen, payment_identifier: id, reason: nothing } } : res(R20C, first.timedOut && charges === 1 && (earlier || refused),
      { first: { timed_out: first.timedOut, status: first.status },
        retry: { status: retry.status, settlement_ref: retry.ref, names_id: namesId }, payment_identifier: id,
        successful_settles: charges, outcome: earlier ? "original result" : refused ? "refused" : "neither",
        ...(first.timedOut ? {} : { error: "the first attempt answered before the client gave up; nothing was retried" }),
        ...(charges > 1 ? { error: "the re-signed retry was settled: the request was paid twice" } : {}),
        ...(charges === 1 && !earlier && !refused ? { error: `the retry got ${retry.status || "no answer"}: neither the `
          + "original result nor a 409 or a 4xx naming the id" } : {}) });
    }
  }
  // R20b: same key, same signed payment.
  {
    const id = newPaymentId();
    const sig = header(id);
    requestsOf("R20b");
    const { before, first, firstTx, refused: neverReached } = await firstAttempt(id, sig);
    if (neverReached) {
      out.push({ check: R20B, pass: false, status: "unsupported",
        detail: { first: { timed_out: first.timedOut, status: first.status }, reason: REFUSED } });
    } else {
    const settlesBefore = double.calls.filter((c) => c.path === "/settle").length;
    const retry = await send(url, { "PAYMENT-SIGNATURE": sig, "Idempotency-Key": id }, 15_000, opts);
    const charges = double.successes.length - before.successes;
    const resettled = double.calls.filter((c) => c.path === "/settle").length - settlesBefore;
    const original = gotEarlier(retry, firstTx), nothing = first.timedOut && charges <= 1 ? saysNothing(retry, firstTx) : null;
    out.push(nothing ? { check: R20B, pass: false, status: "unsupported", detail: { first: { timed_out: first.timedOut, status: first.status },
      retry: { status: retry.status, settlement_ref: retry.ref }, successful_settles: charges, settle_calls_on_retry: resettled, reason: nothing } } : res(R20B,
      first.timedOut && charges === 1 && original,
      { first: { timed_out: first.timedOut, status: first.status }, retry: { status: retry.status, settlement_ref: retry.ref },
        successful_settles: charges, settle_calls_on_retry: resettled, first_transaction: firstTx,
        ...(charges === 1 && !original ? { error: "not settled twice, but the retry lost the original result" } : {}) }));
    }
  }
  out.push(r20c);
  requestsOf("R20d");
  out.push(await firstCharge(url, double, opts, header));
  return out;
}

interface FirstCharge extends Result { severity: "warning" }
const first20d = (status: Result["status"], detail: Record<string, unknown>): FirstCharge =>
  ({ check: R20D, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: R20D_NO_RULE } });

/** R20d (XC-408). The first try dies in the verification, so the same payment sent again makes the first charge. */
async function firstCharge(url: string, double: Double, opts: RetryOptions, header: (id: string) => string): Promise<Result> {
  const id = newPaymentId();
  const headers = { "PAYMENT-SIGNATURE": header(id), "Idempotency-Key": id };
  const calls = double.calls.length, successes = double.successes.length;
  const settles = () => double.calls.slice(calls).filter((c) => c.path === "/settle").length;
  double.settleDelayMs = 0;
  double.mode = "verify_dropped";
  const first = await send(url, headers, 15_000, opts).finally(() => { double.mode = "reference"; });
  const one = { timed_out: first.timedOut, status: first.status };
  // A try without an answer is not dead: a server that is still asking /verify settles it once the double is back to
  // normal, and then rightly refuses the second. That is a race, so there is no verdict.
  if (first.status === 0) {
    return first20d("unsupported", { first: one, reason: first.timedOut
      ? "the first try had no answer within 15 s and may still be running, so the second may not be the first charge"
      : "the first try got no answer and may still be running, so the second may not be the first charge" });
  }
  if (served(first.status) || settles() > 0) {
    return first20d("unsupported", { first: one, settle_calls: settles(), reason: "the first try was served or reached the "
      + "settlement although the verification gave no answer (R27 grades that), so the second is no first charge" });
  }
  if (!double.calls.slice(calls).some((c) => c.path === "/verify")) return first20d("unsupported", { first: one, reason: REFUSED });
  const second = await send(url, headers, 15_000, opts);
  const charges = double.successes.slice(successes);
  const tx = charges[0] ?? null;
  const named = !!tx && (second.ref === tx || second.body.includes(tx));
  const ok = served(second.status);
  // Charged once at most, and an error, a limit or silence: nobody can tell a server that ate the money from a front that ate the answer.
  if (charges.length <= 1 && !named && noWord(second.status, { paidAddress: true })) {
    return first20d("unsupported", { first: one, second: { status: second.status, settlement_ref: second.ref }, successful_settles: charges.length, transaction: tx,
      reason: `the second try got no more than this: ${answered(second.status)}. That is no word on the payment, so nothing is graded` });
  }
  const error = charges.length > 1 ? "one payment was settled more than once"
    : !tx ? (ok ? "the second try was served although nothing was settled for this payment"
      : "the second try was refused although this payment was never taken")
    : !ok ? "the payment was settled, and the second try was not served"
    : !named ? "the second try was served and settled, and the answer does not name the settlement" : null;
  return first20d(error ? "fail" : "pass", { first: one, second: { status: second.status, settlement_ref: second.ref },
    successful_settles: charges.length, transaction: tx, ...(error ? { error } : {}) });
}

/** A client under test: it fetches `url` with its own timeout-and-retry policy and returns the final response. */
export type RetryingClient = (url: string) => Promise<Response>;

/** R20b, client side. Puts a recording proxy in front of `url` (a paid route behind `double`), holds /settle longer
 * than the client waits, and reads which payment the client's retry carried. */
export async function checkClientRetry(client: RetryingClient, url: string, double: Double,
    opts: { settleDelayMs?: number;
      /** The client's maker says that it never retries: a client that sent one payment and no second one has no retry to
       *  grade, and the check does not apply to it. One that retried all the same is graded as every other. */
      neverRetries?: boolean } & RouteRequest = {}): Promise<Result> {
  routeInit(opts);   // a body with GET is refused before anything is started
  const target = new URL(url);
  const seen: { sig: string; id: string | null; nonce: string }[] = [];
  const slow = opts.settleDelayMs ?? 4000, began = Date.now();
  const answersBefore = double.settleAnswers;
  const proxy = http.createServer(async (rq, rs) => {
    const sig = rq.headers["payment-signature"];
    const headers = headersOf(rq);
    if (typeof sig === "string") {
      let p: any = null;
      try { p = decodePaymentSignatureHeader(sig); } catch { p = null; }
      seen.push({ sig, id: p?.extensions?.[PAYMENT_IDENTIFIER]?.info?.id ?? null,
        nonce: String(p?.payload?.authorization?.nonce ?? p?.payload?.transaction ?? "") });
      // A retry is held until the first attempt's settlement has been answered, so it arrives after it, as in R20a.
      if (seen.length >= 2) { double.settleDelayMs = 0; await settled(double, answersBefore + 1, slow + 3000); }
    }
    try {
      // the client's own method and body go on to the route, as its headers do (XC-434)
      const chunks: Buffer[] = [];
      for await (const c of rq) chunks.push(c as Buffer);
      const bare = rq.method === "GET" || rq.method === "HEAD";
      if (!bare) delete headers["content-length"];
      const up = await fetchNoFollow(behind(rq.url, target), { headers,
        ...(bare ? {} : { method: rq.method, ...(chunks.length ? { body: Buffer.concat(chunks) } : {}) }) });
      const answer = await handOn(up, originOf(proxy));
      rs.writeHead(answer.status, answer.headers);
      rs.end(answer.body);
    } catch (e) {
      upstreamFailed(rs, e, "retry proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `${originOf(proxy)}${target.pathname}${target.search}`;
  // One unpaid request first, so a server that syncs with its facilitator on first use has done so before the
  // client's clock starts: the client's timeout must land on the paid attempt, not on start-up.
  await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(15_000) }).then((r) => r.arrayBuffer()).catch(() => null);
  double.mode = "reference";
  double.settleDelayMs = slow;
  const before = double.successes.length;
  let final: Response | { status: number } = { status: 0 };
  let error: string | undefined;
  try {
    final = await client(front);
    await (final as Response).text().catch(() => "");
  } catch (e) { error = String(e); }
  double.settleDelayMs = 0;
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });
  const charges = double.successes.length - before;
  if (seen.length === 0 && isRedirect(final.status)) {
    // The route answered a 3xx, which the check no longer follows (XC-156): the client paid nothing, so there is no retry
    // to grade, and the redirect is not a failure.
    return { check: "R20b client: after a timeout the retry reuses the signed payment or the same payment-identifier id",
      pass: false, status: "unsupported", detail: { paid_attempts: 0, final_status: final.status,
        ...redirectDetail(final.status, (final as Response).headers?.get?.("location") ?? null) } };
  }
  if (opts.neverRetries && seen.length === 1) {
    return { check: "R20b client: after a timeout the retry reuses the signed payment or the same payment-identifier id",
      pass: false, status: NO_RETRY_TO_GRADE, detail: { paid_attempts: 1, successful_settles: charges, final_status: final.status,
        rests_on: "the maker's word (neverRetries): no look can tell 'never' from 'not this time'", waited_ms: Date.now() - began,
        reason: "the client's maker says that it never retries (neverRetries), and it sent one payment and no second one in the "
          + `${Date.now() - began} ms that the check waited: there is no retry to grade` } };
  }
  const [a, b] = seen;
  const reused = !!a && !!b && a.sig === b.sig;
  const keyed = !!a && !!b && !!a.id && a.id === b.id;
  // The buyer is graded on what it sends. Whether the second try is served is the seller's: a sound one may refuse it and name the payment.
  const pass = seen.length >= 2 && (reused || keyed) && charges <= 1;
  if (pass && charges === 0) {
    return { check: "R20b client: after a timeout the retry reuses the signed payment or the same payment-identifier id",
      pass: false, status: "unsupported", detail: { paid_attempts: seen.length, successful_settles: 0, final_status: final.status,
        reason: "no payment settled, so a second charge could not have been seen: ask it against a route that settles" } };
  }
  return res("R20b client: after a timeout the retry reuses the signed payment or the same payment-identifier id",
    pass, { paid_attempts: seen.length, reused_payment: reused, same_payment_identifier: keyed,
      fresh_nonce: !!a && !!b && a.nonce !== b.nonce, successful_settles: charges, final_status: final.status,
      ...(pass && !served(final.status) ? { note: `the seller answered the second try with ${final.status}: that is the seller's to answer for `
        + "and not graded here (R20b on the seller's side is)" } : {}),
      ...(seen.length >= 2 && (reused || keyed) && charges > 1 ? { error: `${charges} payments were settled for the one call` } : {}),
      ...(seen.length < 2 ? { error: (error ?? "the client did not retry after timing out")
        + (seen.length === 1 ? ". If it never retries by design, say so with neverRetries: the check does not apply then" : "") } : {}),
      ...(seen.length >= 2 && !reused && !keyed ? { error: "the client re-signed a fresh payment with no idempotency key" } : {}) });
}
