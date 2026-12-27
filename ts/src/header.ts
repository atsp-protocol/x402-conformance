// R24, a malformed payment header is a 4xx. The probe sends a paid route payment headers that are not base64, base64
// that is not JSON, JSON that is not an object, the JSON literals null, true and false, an empty object, an object whose
// required members are null, an empty value and a blank one, and reads each answer.
//
//   R24  every one gets 402 (or 400) with a structured error: a PAYMENT-REQUIRED header that decodes to a
//        PaymentRequired object, a JSON body with an error field, or a V1 JSON body with accepts. Never a 5xx, never a
//        dropped connection (an unhandled exception), never the content and never a /verify or /settle on the
//        facilitator. The unpaid request is the control: it gets 402 before the batch and still gets 402 after it.
//
// The header follows what the route advertises in its unpaid 402: PAYMENT-SIGNATURE for V2 (a PAYMENT-REQUIRED that
// decodes), X-PAYMENT for V1 (a JSON body with x402Version 1 and accepts), and both, one request each, when it
// advertises both. fetch trims leading and trailing whitespace from header values, so the blank value reaches the
// server as an empty one.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { RequestBudgetExceeded } from "./pace.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { answered, isLimit, noWord, NO_WORD } from "./no-word.js";
const CHECK = "R24 a malformed, non-base64 or non-object payment header gets 402 or 400 with a structured error, "
  + "never a 5xx or an unhandled exception";
const b64 = (s: string) => Buffer.from(s, "utf8").toString("base64");

/** The five values R24 sent before XC-90, unchanged. */
export const ORIGINAL_MALFORMED_HEADERS: Record<string, string> = {
  not_base64: "%%%not-base64%%%",
  base64_not_json: b64("this is not json"),
  json_array: b64("[1,2,3]"),
  json_string: b64("\"payment\""),
  json_number: b64("42"),
};

/** The malformed payment header values the probe sends, by name. */
export const MALFORMED_HEADERS: Record<string, string> = {
  ...ORIGINAL_MALFORMED_HEADERS,
  json_null: b64("null"),
  json_true: b64("true"),
  json_false: b64("false"),
  json_empty_object: b64("{}"),
  json_null_members: b64(JSON.stringify({ x402Version: 2, accepted: null, payload: null })),
  empty: "",
  whitespace: " ",
};

export type PaymentHeaderName = "PAYMENT-SIGNATURE" | "X-PAYMENT";

/** The requests `x402conf-svm live` sends to a route that answers 402: the GET for P1-P7, the HEAD for R16a (when it
 * runs), then R24: its own unpaid GET, one GET per malformed value in each header the route advertises, and the unpaid
 * control after the batch. The help text and the docs take their numbers from here, so they follow the list. */
export function liveRequestCount(opts: { head: boolean; v1: boolean; v2: boolean },
    values: number = Object.keys(MALFORMED_HEADERS).length): number {
  const headers = (opts.v1 ? 1 : 0) + (opts.v2 ? 1 : 0) || 1;
  return 1 + (opts.head ? 1 : 0) + 1 + values * headers + 1;
}

const res = (pass: boolean, detail: unknown): Result => ({ check: CHECK, pass, status: pass ? "pass" : "fail", detail });

function json(body: string): any {
  try { return JSON.parse(body); } catch { return undefined; }
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/** The x402 versions an unpaid 402 advertises: V2 by a PAYMENT-REQUIRED that decodes to an object, V1 by a JSON body
 * with x402Version 1 and an accepts array. */
export function advertised(paymentRequired: string | null, body: string): { v1: boolean; v2: boolean } {
  let v2 = false;
  if (paymentRequired) {
    try { v2 = isObject(decodePaymentRequiredHeader(paymentRequired)); } catch { /* not a V2 header */ }
  }
  const j = json(body);
  return { v1: isObject(j) && j.x402Version === 1 && Array.isArray(j.accepts), v2 };
}

function structured(status: number, header: string | null, body: string): boolean {
  if (header) {
    try {
      if (isObject(decodePaymentRequiredHeader(header))) return true;
    } catch { /* not a structured PAYMENT-REQUIRED; try the body */ }
  }
  if (status === 400 || status === 402) {
    const j = json(body);
    return isObject(j) && ("error" in j || (j.x402Version === 1 && Array.isArray(j.accepts)));
  }
  return false;
}

export interface UnpaidAnswer { status: number; paymentRequired: string | null; body: string; location?: string | null }

export interface MalformedHeaderOptions extends RouteRequest {
  /** The operator's written permission, for a method other than GET to a host off loopback (XC-145). */
  operatorPermission?: string;
  /** The fetch to send with, e.g. a paced one from createPacedFetch for a live target. Defaults to fetchNoFollow. */
  fetch?: typeof fetch;
  /** The unpaid answer the caller already has for this URL. The probe then sends only the malformed values and the
   * control after them. */
  unpaid?: UnpaidAnswer;
  /** The status of an unpaid GET the caller already sent. Anything but 402 ends the probe with no request. A 402 is not
   * enough to pick the header, so the probe then sends its own unpaid GET (pass `unpaid` to save it). */
  unpaidGetStatus?: number;
  /** The values to send, by name. Defaults to MALFORMED_HEADERS; ORIGINAL_MALFORMED_HEADERS is R24 before XC-90. */
  values?: Record<string, string>;
  /** The headers to send each value in, instead of the ones the route advertises. */
  headers?: PaymentHeaderName[];
}

async function getUnpaid(f: typeof fetch, url: string, rr?: RouteRequest): Promise<UnpaidAnswer | null> {
  const r = await f(url, { ...routeInit(rr), signal: AbortSignal.timeout(15_000) })
    .catch((e) => { if (e instanceof RequestBudgetExceeded) throw e; return null; });
  if (!r) return null;
  const body = await r.text().catch(() => "");
  return { status: r.status, paymentRequired: r.headers.get("payment-required"), body, location: r.headers.get("location") };
}

/** R24. `double` is the facilitator double the server uses, to count /verify and /settle calls; against a live server
 * that does not use it, pass `{ calls: [] }`. */
export async function probeMalformedHeader(url: string, double: Pick<Double, "calls">,
    opts: MalformedHeaderOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeMalformedHeaderRun(url, double, opts), opts);
}

async function probeMalformedHeaderRun(url: string, double: Pick<Double, "calls">,
    opts: MalformedHeaderOptions): Promise<Result[]> {
  const f = opts.fetch ?? fetchNoFollow;
  // A 3xx is not followed (XC-156): nothing was graded, and the redirect is not a failure in itself.
  const moved = (status: number, location: string | null | undefined, sent: number): Result =>
    ({ check: CHECK, pass: false, status: "unsupported", detail: { status, unpaid_requests: sent, ...redirectDetail(status, location) } });
  const ungraded = (detail: Record<string, unknown>): Result => ({ check: CHECK, pass: false, status: "unsupported", detail });
  // An error, a limit or silence in the place of the unpaid 402: no word on what the route asks for, so nothing was graded and this is not a fail.
  const noUnpaid402 = (status: number | null, sent: number): Result => {
    const detail = { status, unpaid_requests: sent,
      error: "the route did not answer an unpaid request with 402, so nothing was graded" };
    return status !== null && noWord(status) ? ungraded({ ...detail, reason: `${answered(status)} came in the place of the unpaid 402. ${NO_WORD}` }) : res(false, detail);
  };
  if (opts.unpaidGetStatus !== undefined && isRedirect(opts.unpaidGetStatus) && !opts.unpaid) {
    return [moved(opts.unpaidGetStatus, null, 0)];
  }
  if (opts.unpaidGetStatus !== undefined && opts.unpaidGetStatus !== 402 && !opts.unpaid) {
    return [noUnpaid402(opts.unpaidGetStatus, 0)];
  }
  const unpaid = opts.unpaid ?? await getUnpaid(f, url, opts);
  // the unpaid GETs this probe sent itself: the one before the batch unless the caller passed its answer, and the control
  let unpaidRequests = opts.unpaid ? 0 : 1;
  if (unpaid && isRedirect(unpaid.status)) return [moved(unpaid.status, unpaid.location, unpaidRequests)];
  if (unpaid?.status !== 402) {
    return [noUnpaid402(unpaid?.status ?? 0, unpaidRequests)];
  }
  const versions = advertised(unpaid.paymentRequired, unpaid.body);
  const headers: PaymentHeaderName[] = opts.headers
    ?? [...(versions.v2 ? ["PAYMENT-SIGNATURE" as const] : []), ...(versions.v1 ? ["X-PAYMENT" as const] : [])];
  if (!headers.length) {
    return [res(false, { status: 402, advertised: versions, unpaid_requests: unpaidRequests,
      error: "the unpaid 402 advertises no version (no PAYMENT-REQUIRED "
      + "that decodes, no V1 body with accepts), so the payment header to send is unknown and nothing was graded" })];
  }
  const facilitator = () => double.calls.filter((c) => c.path === "/verify" || c.path === "/settle").length;
  const cases: Record<string, unknown>[] = [];
  for (const [name, value] of Object.entries(opts.values ?? MALFORMED_HEADERS)) {
    for (const sentIn of headers) {
      const before = facilitator();
      try {
        const r = await f(url, { ...routeInit(opts, { [sentIn]: value }), signal: AbortSignal.timeout(15_000) });
        const body = await r.text();
        const calls = facilitator() - before;
        const isStructured = structured(r.status, r.headers.get("payment-required"), body);
        const served = r.status >= 200 && r.status < 300;
        const ok = (r.status === 402 || r.status === 400) && isStructured && calls === 0;
        // Served or a /verify/settle call on a malformed header is a failure whatever the status; otherwise a limit (408/425/429) is no word, named and not graded.
        const limit = !ok && !served && calls === 0 && isLimit(r.status);
        cases.push({ header: name, sent_in: sentIn, status: r.status, structured_error: isStructured, facilitator_calls: calls,
          pass: ok, ...(limit ? { no_word: true } : {}), ...(ok ? {} : { body: body.slice(0, 200) }) });
      } catch (e) {
        if (e instanceof RequestBudgetExceeded) throw e;
        cases.push({ header: name, sent_in: sentIn, status: 0, structured_error: false, facilitator_calls: facilitator() - before,
          pass: false, error: `no answer: ${String(e).slice(0, 160)}` });
      }
    }
  }
  const after = await getUnpaid(f, url, opts);
  unpaidRequests += 1;
  const controlAfter = { status: after?.status ?? 0 };
  // After the batch a 5xx or a dropped connection is the server knocked over by the malformed barrage: R24's fault, it stays a fail.
  // Only a limit (408/425/429) is no word on whether it still answers 402.
  const controlNoWord = isLimit(controlAfter.status);
  const failed = cases.filter((c) => !c.pass && !c.no_word);
  const open = cases.filter((c) => c.no_word);
  const facilitatorCalls = cases.reduce((n, c) => n + (c.facilitator_calls as number), 0);
  const what = (c: Record<string, unknown>) => `a malformed header (${c.header} in ${c.sent_in})`;
  const detail = { advertised: versions, sent_in: headers, cases, unpaid_requests: unpaidRequests,
    facilitator_calls: facilitatorCalls, control_after: controlAfter };
  if (failed.length) {   // a real fault: served, a /verify or /settle call, a 5xx, a dropped connection, or no structured error
    const worst = failed.find((c) => (c.status as number) >= 500) ?? failed.find((c) => c.status === 0)
      ?? failed.find((c) => (c.facilitator_calls as number) > 0) ?? failed[0];
    const error = (worst.status as number) >= 500 ? `${what(worst)} got ${worst.status}`
      : worst.status === 0 ? `${what(worst)} got no answer: the connection was dropped`
        : (worst.facilitator_calls as number) > 0 ? `${what(worst)} reached the facilitator's /verify or /settle`
          : `${what(worst)} got ${worst.status} without a structured error`;
    return [res(false, { ...detail, error })];
  }
  if (controlAfter.status !== 402 && !controlNoWord) {
    return [res(false, { ...detail, error: `after the batch the unpaid control got ${controlAfter.status || "no answer"}, not 402` })];
  }
  // No real fault, but a limit (or a no-word control) is open: no word on those, so no pass while one is open.
  if (open.length || controlNoWord) {
    const names = [...open.map((c) => `${what(c)} got ${answered(c.status as number)}`),
      ...(controlNoWord ? [`the unpaid control after the batch got ${answered(controlAfter.status)}`] : [])];
    return [ungraded({ ...detail, no_word_from: names, reason: NO_WORD })];
  }
  return [res(true, detail)];
}
