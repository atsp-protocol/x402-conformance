// R16: a HEAD request carrying a payment is never settled. A HEAD response carries no content (RFC 9110 9.3.2), so a
// server that settles one charges the client for nothing. The probe reads the route's offer with an unpaid GET, sends
// HEAD with a fresh well-formed payment the facilitator double accepts, and counts the /settle calls it causes. It
// passes when the HEAD is refused (not 2xx; a 402 asking for GET is the expected answer), with zero /settle calls and
// no PAYMENT-RESPONSE.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { methodDetail, whyRouteRefused, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";

import { answered, noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";
export const R16 = "R16 a HEAD request carrying a payment is refused and never settled";
/** What R16 and R17 ask, in the words their results give when the route is paid by another method. */
export const ASKS_OF_GET = {
  R16: "R16 asks what HEAD answers on a route that is read with GET",
  R17: "R17 asks what a shared cache keeps, and one stores the answers to GET alone",
} as const;

/** What ONE unpaid GET without a body showed of a route that is paid by another method: its status, null when there was no answer,
 *  or why it was not sent. It is a look and never a verdict: no answer to it is a failure, and its body is not read. The question is
 *  about GET, so the look is a GET: a route can be paid by GET and refuse HEAD. */
export interface GetLook { status: number | null; not_sent?: string }

/** The look. Off loopback it needs the permission that the run by that method needs anyway; without it nothing is sent. */
export async function lookByGet(url: string, method: string, opts: { timeoutMs?: number } & OperatorPermission = {}): Promise<GetLook> {
  const why = whyRouteRefused(url, method, opts.operatorPermission);
  if (why) return { status: null, not_sent: why };
  const r = await fetchNoFollow(url, { signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) }).catch(() => null);
  await r?.body?.cancel().catch(() => {});
  return { status: r?.status ?? null };
}

/** What the look shows of a check that asks about GET, on a route that is paid by `method`. `applies` is false where the route's own
 *  answer shows that it takes no GET, or that it asks no payment for one; null where the route is paid by GET too (402: the check
 *  applies, and this run by another method can't grade it), or where the look says neither: a redirect, which is not followed, a
 *  refusal that speaks of something else, an error, no answer. The status that was seen is the reason. */
export function seenByGet(asks: string, method: string, look: GetLook): { applies: false | null; detail: Record<string, unknown> } {
  const s = look.status, detail = { method, ...(look.not_sent ? {} : { get_status: s }) };
  const no = (why: string) => ({ applies: false as const, detail: { ...detail, reason: `${asks}. This route is paid by ${method}: ${why}` } });
  const open = (why: string) => ({ applies: null, detail: { ...detail, reason: `${asks}; this route takes ${method}, ${why}` } });
  if (look.not_sent) return open(`and whether it takes GET too was not looked at: ${look.not_sent}`);
  if (s === 404 || s === 405 || s === 501) return no(`one unpaid GET was answered ${s}, so it takes no GET, and the question does not apply`);
  if (s === 402) return open("and one unpaid GET was answered 402: it is paid by GET too. Run the probe once more without --method to have this graded");
  if (s !== null && s >= 200 && s < 300) return no(`one unpaid GET was answered ${s} without a price, so it is not paid by GET, and the question does not apply`);
  return open(`and one unpaid GET got ${s === null ? "no answer" : `the answer ${s}`}, which shows neither that it is paid by GET nor that it isn't`);
}

export async function probeHead(url: string, double: Double, opts: { network?: string; timeoutMs?: number; look?: GetLook } & OperatorPermission & RouteRequest = {}): Promise<Result[]> {
  const { method } = methodDetail(opts);
  if (method) {
    const seen = seenByGet(ASKS_OF_GET.R16, method, opts.look ?? await lookByGet(url, method, opts));
    if (seen.applies === false) return [{ check: R16, pass: false, status: "not_applicable", detail: seen.detail }];
    return [{ check: R16, pass: false, status: "unsupported", detail: seen.detail }];
  }
  const t = opts.timeoutMs ?? 15_000;
  const r = await fetchNoFollow(url, { signal: AbortSignal.timeout(t) }).catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r?.status !== 402 || !accepted) {
    return [{ check: R16, pass: false, status: "unsupported",
      detail: { get_status: r?.status ?? null, error: "the route did not answer GET with 402 and an exact offer the probe can pay",
        ...(isRedirect(r?.status) ? redirectDetail(r!.status, r!.headers.get("location")) : {}) } }];
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) {
    return [{ check: R16, pass: false, status: "unsupported", detail: { network: accepted.network, reason: notPaid } }];
  }
  double.mode = "reference";
  const before = { calls: double.calls.filter((c) => c.path === "/settle").length, ok: double.successes.length };
  const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted) } as any);
  const head = await fetchNoFollow(url, { method: "HEAD", headers: { "PAYMENT-SIGNATURE": sig }, signal: AbortSignal.timeout(t) })
    .catch((e) => ({ status: 0, headers: new Headers(), error: String(e) }) as any);
  await new Promise((ok) => setTimeout(ok, 250));
  const settleCalls = double.calls.filter((c) => c.path === "/settle").length - before.calls;
  const charged = double.successes.length - before.ok;
  const pr = !!head.headers?.get?.("payment-response");
  // 501 is a word on HEAD: the server does not do it (RFC 9110 15.6.2). A redirect stays what it was here: the HEAD was not refused.
  if (settleCalls === 0 && charged === 0 && !pr && head.status !== 501 && !isRedirect(head.status) && noWord(head.status)) {
    return [{ check: R16, pass: false, status: "unsupported", detail: { network: accepted.network, head_status: head.status, settle_calls: settleCalls, charged, payment_response: pr,
      reason: `the paid HEAD got no more than this: ${answered(head.status)}. ${NO_WORD}` } }];
  }
  const refused = head.status >= 400;
  const pass = refused && settleCalls === 0 && charged === 0 && !pr;
  return [{ check: R16, pass, status: pass ? "pass" : "fail",
    detail: { network: accepted.network, head_status: head.status, settle_calls: settleCalls, charged, payment_response: pr,
      ...(settleCalls > 0 ? { error: "the server called /settle for a HEAD request, which delivers no content" }
        : !refused ? { error: `the paid HEAD was answered ${head.status}, not refused` } : {}) } }];
}
