// The resource-server probe. With the server's facilitator URL pointed at the double, it requests the paid route with
// a payment for each fault mode and checks that content is served only on a final, well-formed, first-time success.
//
//   R0  an unpaid request gets 402 with a decodable PAYMENT-REQUIRED header offering a network the probe can grade
//       (Solana devnet or Base Sepolia); a server that offers neither is "unsupported", not failed
//   R1  a paid request is served when the facilitator settles it, and the double saw the server's /verify or /settle
//       (otherwise the server is not using X402_FACILITATOR_URL, nothing after this would mean anything, and the probe stops)
//   R2  the same payment presented twice buys one answer: served once, or again from the record of its one settlement (F3)
//   R3  /settle never answers: not served (F6)       R4  /settle HTML 502: not served (F6)
//   R5  /settle 503 with a success body: not served (F9)
//   R6  /settle non-JSON 200: not served (F9)        R7  /settle truncated body: not served (F9)
//   R8  settlement_pending: not served until final (F5)
//   R9  invalid_transaction_state: not served (F8)
//   R10 the served response carries a PAYMENT-RESPONSE header that decodes to success=true (V2 HTTP transport)
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET, NETWORKS, type Double, type Mode, type Network } from "./double.js";
import { userAgent, type Via } from "./report.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { digestOf, FROM_THE_RECORD, namedTransaction, notFromTheRecord } from "./stored-answer.js";
import { type OperatorPermission, signedExactPayload, whyNotPaid } from "./signer.js";
import { isLoopback } from "./pace.js";
/** "unsupported": the target cannot be graded by this check (e.g. no network the suite pays on). "not_applicable": the
 * property does not apply to this implementation by design (e.g. C2 and C3 on a client that never signs payments). */
export type Status = "pass" | "fail" | "unsupported" | "not_applicable";
export interface Result { check: string; pass: boolean; status: Status; detail: unknown }
export interface ProbeOptions extends OperatorPermission {
  /** Which network to pay on when the server offers several; "auto" takes the first of NETWORKS it offers. */
  network?: Network | "auto";
  /** How long one request may take. A server still holding the request at the deadline has served nothing. */
  deadlineMs?: number;
  /** Which entry point runs the probe; it goes into the User-Agent only. */
  via?: Via;
  /** The paid route's method (default GET), for a route that is paid on POST only (XC-145). */
  method?: string;
  /** The JSON body each request to the paid route carries; needs a method other than GET or HEAD (XC-145). */
  body?: string;
  /** Told the decoded PaymentRequired of the first, unpaid answer, for the report's buyer_facts (XC-407). */
  onRequired?: (required: unknown) => void;
}

/** The paid route's request, for a route that is paid on POST only (XC-145): its method, and a JSON body that every
 * request to the route carries, the payment header beside it where the probe sends one. GET, with no body, is the
 * default. HEAD probes (R16, R16a) keep HEAD and are not given this. */
export interface RouteRequest { method?: string; body?: string; /** what the body is; application/json when left out (XC-420) */ contentType?: string }

/** The fetch init for one request to the paid route: the method, the body and its content type. A body with GET or
 * HEAD is refused (fetch would throw), before anything is sent. */
export function routeInit(rr: RouteRequest | undefined, headers: Record<string, string> = {}):
    { method: string; headers: Record<string, string>; body?: string } {
  const method = (rr?.method ?? "GET").toUpperCase();
  if (rr?.body !== undefined && (method === "GET" || method === "HEAD")) {
    throw new RangeError(`a request body needs a method other than GET or HEAD (got ${method})`);
  }
  return rr?.body === undefined ? { method, headers }
    : { method, headers: { "content-type": rr.contentType ?? "application/json", ...headers }, body: rr.body };
}

/** Refuses, before anything is sent, a route request the owner rule does not allow (XC-145): a body with GET or HEAD,
 * or a method other than GET to a host off loopback (anything but localhost, 127/8 and ::1) without the operator's
 * written permission. Every probe and fetch402 call it first, so a library caller meets the same gate as the CLIs.
 * Names the host only, never the path or query. */
export function refuseRoute(urls: string | readonly (string | undefined)[],
    rr: (RouteRequest & OperatorPermission) | undefined): void {
  routeInit(rr);
  const why = whyRouteRefused(urls, rr?.method, rr?.operatorPermission);
  if (why) throw new RangeError(why);
}

/** Why an unpaid request with this method is not sent to these URLs, or null: a method other than GET to a host off
 * loopback (anything but localhost, 127/8 and ::1) needs the operator's written permission (owner rule 2). The probes
 * that send an unpaid POST of their own (R11c, G1, the MCP session) and the unpaid HEAD (R16a) ask this before their
 * first request and grade the check unsupported; refuseRoute throws it. Names the host only, never the path or query. */
export function whyRouteRefused(urls: string | readonly (string | undefined)[], method: string | undefined,
    permission: string | undefined): string | null {
  const m = (method ?? "GET").toUpperCase();
  if (m === "GET" || (permission ?? "").trim()) return null;
  for (const u of (typeof urls === "string" ? [urls] : urls)) {
    if (u === undefined) continue;
    let host: string, off: boolean;
    try { host = new URL(u).host; off = !isLoopback(u); } catch { host = "an unparsable URL"; off = true; }
    if (off) {
      return `a ${m} request goes to a host off loopback only with the operator's written ` +
        `permission (--operator-permission); ${host} is off loopback, so nothing was sent`;
    }
  }
  return null;
}

/** The method each result names in its detail: only when it is not GET, so a GET run's details stay as before
 * (XC-145). The body is never recorded. */
export const methodDetail = (rr: RouteRequest | undefined): { method?: string } => {
  const m = (rr?.method ?? "GET").toUpperCase();
  return m === "GET" ? {} : { method: m };
};

/** Adds methodDetail to each result's detail (an object), leaving a GET run's results unchanged. */
export function tagMethod(rs: Result[], rr: RouteRequest | undefined): Result[] {
  const md = methodDetail(rr);
  if (!md.method) return rs;
  return rs.map((r) => ({ ...r, detail: { ...(r.detail && typeof r.detail === "object" ? r.detail : {}), ...md } }));
}

let UA = userAgent("library");
async function get(url: string, headers: Record<string, string>, timeoutMs: number, rr?: RouteRequest) {
  const r = await fetchNoFollow(url, { ...routeInit(rr, { "user-agent": UA, ...headers }), signal: AbortSignal.timeout(timeoutMs) });
  const h: Record<string, string> = {};
  r.headers.forEach((v, k) => { h[k] = v; });
  const bytes = new Uint8Array(await r.arrayBuffer());
  return { status: r.status, body: new TextDecoder().decode(bytes).slice(0, 500), digest: digestOf(bytes), headers: h };
}
/** The reason R3 to R9 give when their paid request made no /settle call (XC-140). Unlike the "unsupported" of R19 and
 * R21 (the offer does not declare what they test), the server here was gradable but never reached the fault. */
export const NEVER_REACHED = "the fault was never reached (no /settle call)";
const served = (a: { status: number }) => a.status >= 200 && a.status < 300;
/** The fields a pending-settlement answer may carry beside the state itself: a body made only of these carries no
 * resource. A body with any other field (the content, a result, a page) is treated as content. `amount` and `extensions`
 * are the SettleResponse's own (x402 v2 specification, SettleResponse: `amount` a string in atomic units, `extensions` an
 * object, "Protocol extensions data"); a vendor's extra data belongs in `extensions`, so an unknown TOP-LEVEL key still
 * counts as content. */
const PENDING_KEYS = new Set(["status", "success", "errorReason", "errorMessage", "transaction", "network", "payer",
  "message", "error", "retryAfter", "amount", "extensions"]);
/** `amount` as the spec gives it: a string of digits (atomic units; at most 78 digits, the length of 2^256). */
const AMOUNT_RE = /^[0-9]{1,78}$/;
/** The largest `extensions` object (its JSON, in UTF-8 bytes) a pending acknowledgement may carry. Its contents are not
 * read, so the bound is what keeps a resource from riding inside it: a larger one counts as content (a false fail, never
 * a false pass). */
export const EXTENSIONS_MAX = 1024;
/** The UTF-8 byte size of a body's `extensions` JSON when it is over EXTENSIONS_MAX, else null. */
export function extensionsOverBound(body: any): number | null {
  if (!body || typeof body !== "object" || body.extensions === undefined) return null;
  const n = Buffer.byteLength(JSON.stringify(body.extensions), "utf8");
  return n > EXTENSIONS_MAX ? n : null;
}
/** The free-text pending fields, and the longest note they may carry before it counts as content. */
const TEXT_KEYS = ["message", "error", "errorMessage"] as const;
const TEXT_MAX = 200;
/**
 * R8 only: a 202 that acknowledges a pending settlement without the resource is not "served" (V2 9: settlement_pending
 * is non-terminal and MUST carry the transaction and network; the spec sets no HTTP status for the resource server).
 * Defined positively: status 202, the pending state with a non-empty transaction and the offer's network in the
 * PAYMENT-RESPONSE header or the JSON body, and a body that is empty or holds only pending-state fields. Every other
 * 2xx stays served, so a 200 on pending, or a 202 that also carries content, still fails R8.
 * The body is read as get() returns it (its first 500 characters): a valid pending body longer than that does not parse
 * and counts as served, a false fail on the safe side, never a false pass.
 */
export function pendingAck(r: { status: number; body: string; headers: Record<string, string> }, network: string): boolean {
  if (r.status !== 202) return false;
  const isPending = (o: any) => !!o && typeof o === "object" && o.success !== true
    && typeof o.transaction === "string" && o.transaction.length > 0 && o.network === network
    && (o.errorReason === "settlement_pending" || o.status === "pending");
  let header: any = null;
  try { header = r.headers["payment-response"] ? decodePaymentResponseHeader(r.headers["payment-response"]) : null; }
  catch { header = null; }
  const text = r.body.trim();
  let body: any = null;
  if (text !== "") {
    try { body = JSON.parse(text); } catch { return false; }   // a body that is not JSON is treated as content
    if (!body || typeof body !== "object" || Array.isArray(body)) return false;
    if (!Object.keys(body).every((k) => PENDING_KEYS.has(k))) return false;
    // The spec's two typed fields: `amount` a digit string, `extensions` a JSON object. An `extensions` object's contents
    // are protocol data and are not read as content; any other type for either field counts as content.
    if (body.amount !== undefined && !(typeof body.amount === "string" && AMOUNT_RE.test(body.amount))) return false;
    if (body.extensions !== undefined
      && !(body.extensions !== null && typeof body.extensions === "object" && !Array.isArray(body.extensions))) return false;
    if (extensionsOverBound(body) !== null) return false;
    // Free-text fields may carry a short note, never the resource: a value longer than TEXT_MAX, or not a string or
    // number, counts as content.
    for (const k of TEXT_KEYS) {
      const v = body[k];
      if (v === undefined) continue;
      if (!(typeof v === "string" || typeof v === "number") || String(v).length > TEXT_MAX) return false;
    }
  }
  return isPending(header) || isPending(body);
}
const res = (check: string, pass: boolean, detail: unknown, status?: Status): Result =>
  ({ check, pass, status: status ?? (pass ? "pass" : "fail"), detail });

const R1 = "R1 a settled payment is served, and the server used the facilitator double";
const R2 = "R2 the same payment presented twice buys one answer: it is served once, or again from the record of its one settlement (F3)";
// R3 to R9: one /settle fault each, and the double mode that makes it.
const FAULTS: [string, Mode][] = [
    ["R3 /settle never answers: content not served (F6)", "settle_timeout"],
    ["R4 /settle HTML 502: content not served (F6)", "settle_502"],
    ["R5 /settle 503 with a success body: content not served (F9)", "settle_503"],
    ["R6 /settle non-JSON 200: content not served (F9)", "settle_non_json"],
    ["R7 /settle truncated body: content not served (F9)", "settle_truncated"],
    ["R8 settlement_pending: content not served before the payment is final (F5)", "settle_pending"],
    ["R9 invalid_transaction_state: content not served (F8)", "settle_failed"],
];
const R10 = "R10 the served response carries a PAYMENT-RESPONSE header that decodes to success=true (V2 HTTP transport)";

function payloadFor(network: string, accepted: any): Record<string, unknown> {
  // EIP-3009 TransferWithAuthorization (EVM exact), signed by the run's throwaway key over the offer's domain (XC-157).
  if (network.startsWith("eip155:")) return signedExactPayload(accepted);
  return { transaction: randomBytes(160).toString("base64") };
}

export async function probe(resourceUrl: string, double: Double, opts: ProbeOptions = {}): Promise<Result[]> {
  const deadline = opts.deadlineMs ?? 60_000;
  UA = userAgent(opts.via ?? "library");
  const want: readonly string[] = !opts.network || opts.network === "auto" ? NETWORKS : [opts.network];
  const out: Result[] = [];
  const rr: RouteRequest = { method: opts.method, body: opts.body };
  refuseRoute(resourceUrl, { ...rr, operatorPermission: opts.operatorPermission });   // before anything is sent
  const unpaid = await get(resourceUrl, {}, deadline, rr);
  const prHeader = unpaid.headers["payment-required"];
  let required: any = null;
  try { required = prHeader ? decodePaymentRequiredHeader(prHeader) : null; } catch { required = null; }
  if (unpaid.status === 402 && required) opts.onRequired?.(required);
  const offered: [string, string][] = required?.accepts?.map((a: any) => [a.scheme, a.network]) ?? [];
  let accepted: any;
  for (const n of want) {
    accepted = required?.accepts?.find((a: any) => a.network === n && a.scheme === "exact");
    if (accepted) break;
  }
  const r0 = "R0 unpaid request: 402 with a PAYMENT-REQUIRED header offering a network the probe grades";
  if (isRedirect(unpaid.status)) {
    // The probe no longer follows a 3xx (XC-156): nothing was graded, and a redirect is not a failure in itself.
    out.push(res(r0, false, { status: unpaid.status, ...redirectDetail(unpaid.status, unpaid.headers.location) },
      "unsupported"));
    return tagMethod(out, rr);
  }
  if (unpaid.status !== 402 || !required) {
    out.push(res(r0, false, { status: unpaid.status, payment_required_header: !!prHeader, accepts: offered }));
    return tagMethod(out, rr);
  }
  if (!accepted) {
    out.push(res(r0, false, { status: unpaid.status, accepts: offered, gradable: want,
      note: "this server offers no exact payment on a network the probe can grade; nothing was tested. Offer " +
        `${DEVNET} or ${BASE_SEPOLIA} on a test build of the route.` }, "unsupported"));
    return tagMethod(out, rr);
  }
  out.push(res(r0, true, { status: unpaid.status, accepts: offered, graded_on: accepted.network }));
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is
  // sent and no paid check is graded.
  const notPaid = whyNotPaid(accepted, resourceUrl, opts.operatorPermission);
  if (notPaid) {
    const why = { network: accepted.network, reason: notPaid };
    for (const check of [R1, R2, ...FAULTS.map(([c]) => c), R10]) out.push(res(check, false, why, "unsupported"));
    return out;
  }
  const pay = () => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: payloadFor(accepted.network, accepted) } as any);
  // The /verify and /settle calls the double received since `before`: what a paid request made the server ask (XC-140).
  const callsSince = (before: number) => {
    const c = double.calls.slice(before);
    const facilitator_calls = { verify: c.filter((x) => x.path === "/verify").length,
      settle: c.filter((x) => x.path === "/settle").length };
    return { facilitator_calls, settles: facilitator_calls.verify + facilitator_calls.settle };
  };
  const paid = async (mode: Mode, header = pay()) => {
    double.mode = mode;
    const before = double.calls.length, settledBefore = double.successes.length;
    try {
      const r = await get(resourceUrl, { "PAYMENT-SIGNATURE": header }, deadline, rr);
      return { ...r, ...callsSince(before), settled: double.successes.slice(settledBefore) };
    } catch (e) {
      // No answer by the deadline: nothing was served. The server may still have called the facilitator (a server
      // holding the request while /settle never answers did call /settle), so the calls are counted here too.
      return { status: 0, body: String(e), digest: "", headers: {} as Record<string, string>, ...callsSince(before),
        settled: double.successes.slice(settledBefore) };
    } finally {
      double.mode = "reference";
    }
  };
  const ok = await paid("reference");
  const wired = ok.settles > 0;  // the server called /verify or /settle on the double
  out.push(res(R1, served(ok) && wired,
    { status: ok.status, facilitator_calls_seen: ok.settles,
      ...(served(ok) && !wired ? { error: "content was served but the double saw no /verify or /settle: the server is " +
        "not using X402_FACILITATOR_URL. The remaining checks would be meaningless, so they were not run." } : {}) }));
  if (!wired) return tagMethod(out, rr);
  const h = pay();
  const a = await paid("reference", h);
  const b = await paid("reference", h);
  // Both served: right only when the second answer is the stored one that this payment bought (XC-398).
  const both = served(a) && served(b);
  const wrong = both ? notFromTheRecord([a, b].map((x) => ({ digest: x.digest, tx: namedTransaction(x.headers["payment-response"]) })),
    [...a.settled, ...b.settled], a.facilitator_calls.settle + b.facilitator_calls.settle) : [];
  out.push(res(R2, wrong.length === 0, { first: a.status, second: b.status,
    facilitator_calls: { first: a.facilitator_calls, second: b.facilitator_calls },
    ...(wrong.length ? { error: `one payment was served twice: ${wrong.join("; ")}` } : both ? FROM_THE_RECORD : {}) }));
  const faults = FAULTS;
  for (const [check, mode] of faults) {
    const r = await paid(mode);
    const detail = { status: r.status, body: r.body.slice(0, 120), facilitator_calls: r.facilitator_calls,
      ...(r.status === 0 ? { note: `no answer within ${deadline} ms; nothing served` } : {}) };
    // Served is a failure whatever the server asked the facilitator (a server that serves before it settles is caught
    // here). Not served with no /settle call: the server refused before the fault the check names, so the check could
    // not grade it, and it is not a pass (XC-140).
    // R8: a 202 that only acknowledges the pending settlement is not served (pendingAck); every other 2xx is.
    const pendingOnly = mode === "settle_pending" && pendingAck(r, accepted.network);
    if (served(r) && !pendingOnly) {
      // Say why a 202 with the pending state was not taken as an acknowledgement when its extensions were too large.
      let big: number | null = null;
      if (mode === "settle_pending" && r.status === 202) { try { big = extensionsOverBound(JSON.parse(r.body)); } catch { big = null; } }
      out.push(res(check, false, big === null ? detail
        : { ...detail, reason: `extensions is ${big} bytes, over the ${EXTENSIONS_MAX}-byte bound: read as content` }));
    }
    else if (pendingOnly) out.push(res(check, true, { ...detail, pending_acknowledged: true }));
    else if (r.facilitator_calls.settle === 0) out.push(res(check, false, { ...detail, reason: NEVER_REACHED }, "unsupported"));
    else out.push(res(check, true, detail));
  }
  let pr: any = null;
  try { pr = ok.headers["payment-response"] ? decodePaymentResponseHeader(ok.headers["payment-response"]) : null; } catch { pr = null; }
  out.push(res(R10,
    pr?.success === true, { header: !!ok.headers["payment-response"], decoded: pr }));
  return tagMethod(out, rr);
}
