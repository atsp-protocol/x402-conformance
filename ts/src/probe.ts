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
//   R9  invalid_transaction_state: not served (F8). And three sound payments of one payer that come together, with money enough for one: the settled
//       one alone is served (one-balance.ts)
//   R10 the served response carries a PAYMENT-RESPONSE header that decodes to success=true (V2 HTTP transport)
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { doubleTransaction, refusedNote, NETWORKS, UNLISTED_HINT, type Double, type Mode, type Network } from "./double.js";
import { userAgent, type Via } from "./report.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { requestsOf } from "./request-lines.js";
import { answered, noWord, NO_WORD, saidNo } from "./no-word.js";
import { saysNotCharged } from "./charge-claim.js";
import { digestOf, FROM_THE_RECORD, namedTransaction, notFromTheRecord } from "./stored-answer.js";
import { encodePaymentSignatureHeader, type OperatorPermission, signedExactPayload, whyNotPaid } from "./signer.js";
import { isLoopback } from "./pace.js";
import { PAYS_FOR_A_TIME, SAY_SO } from "./bought-time.js";
import { isJson, postAloneHint } from "./post-alone.js";
import { oneBalance } from "./one-balance.js";
import { offersNoTestNetwork } from "./no-offer.js";
/** "unsupported": the target cannot be graded by this check (e.g. no network the suite pays on). "not_applicable": the
 * property does not apply to this implementation by design (e.g. C2 and C3 on a client that never signs payments). */
export type Status = "pass" | "fail" | "unsupported" | "not_applicable";
export interface Result { check: string; pass: boolean; status: Status; detail: unknown }
export interface ProbeOptions extends OperatorPermission {
  /** The seller's word: one payment buys a time (an hour, a day), so the same payment served again is what was sold. See bought-time.ts. */
  paysForATime?: boolean;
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

/** MCP over HTTP (Streamable HTTP) has a client take both kinds of answer, and the MCP SDK's server answers 406 to one that doesn't:
 * after the payment, because the 402 comes first. So a body that is a JSON-RPC 2.0 call says that both will do. */
const MCP_ACCEPT = "application/json, text/event-stream";
function isJsonRpc(body: string): boolean {
  try {
    const said = JSON.parse(body), first = Array.isArray(said) ? said[0] : said;
    return !!first && typeof first === "object" && first.jsonrpc === "2.0";
  } catch { return false; }
}

/** The fetch init for one request to the paid route: the method, the body and its content type. A body with GET or
 * HEAD is refused (fetch would throw), before anything is sent. */
export function routeInit(rr: RouteRequest | undefined, headers: Record<string, string> = {}):
    { method: string; headers: Record<string, string>; body?: string } {
  const method = (rr?.method ?? "GET").toUpperCase();
  if (rr?.body !== undefined && (method === "GET" || method === "HEAD")) {
    throw new RangeError(`a request body needs a method other than GET or HEAD (got ${method})`);
  }
  return rr?.body === undefined ? { method, headers }
    : { method, headers: { "content-type": rr.contentType ?? "application/json", ...headers,
      ...(isJsonRpc(rr.body) ? { accept: MCP_ACCEPT } : {}) }, body: rr.body };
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
  const bytes = new Uint8Array(await r.arrayBuffer()), text = new TextDecoder().decode(bytes);
  return { status: r.status, body: text.slice(0, 500), json: isJson(text), digest: digestOf(bytes), headers: h };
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
/** What to do when a server never asked the stand-in: two options of the run, and no change in the server. */
const WIRE_IT = "If it reads its payment service's address from a variable of its own, name that with --facilitator-env NAME, the variable your server reads (where it reads FACILITATOR_URL: --facilitator-env FACILITATOR_URL); if the address stands in its code, give it with --facilitator-is URL (a Node server); "
  + "both go with --start, and nothing in the server is changed";
/** How long R1 waits, after a served answer, for the double to see the settlement of that payment (XC-484). */
const SETTLE_WAIT_MS = 2000;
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

// The faults after which nobody but the chain knows whether the buyer was charged: /settle was asked and gave no answer that can be read.
const NOT_KNOWN: ReadonlySet<Mode> = new Set<Mode>(["settle_timeout", "settle_502", "settle_503", "settle_non_json", "settle_truncated"]);
const CLAIM_WARNING = "the answer says that the buyer was not charged, and nobody can know that here: /settle was asked and gave no answer that " +
  "can be read, so the payment may have gone through. A buyer who believes it pays a second time. Say that it is not known yet, and ask " +
  "again for the same payment";

function payloadFor(network: string, accepted: any): Record<string, unknown> {
  // EIP-3009 TransferWithAuthorization (EVM exact), signed by the run's throwaway key over the offer's domain (XC-157).
  if (network.startsWith("eip155:")) return signedExactPayload(accepted);
  return { transaction: randomBytes(160).toString("base64") };
}

/** XC-447: what R0's failure most likely means, in the suite's own words: never a word of the server's. A route that has no GET answers it
 * 404 or 405, so there the first thing said is how to name the method it is paid on. */
export const OTHER_METHOD = " If it is paid on another method, name it: --method POST, and --body FILE with the JSON it reads (in the library: method and body).";
export function whyNoOffer(status: number, asked: number, facilitator: string, method = "GET"): string {
  const byGet = method.toUpperCase() === "GET" && (status === 404 || status === 405);
  const server = `The route answered ${status} to a ${byGet ? "GET" : "request"} without a payment, where a 402 with an offer belongs.` + (byGet ? OTHER_METHOD : "");
  if (asked === 0) {
    return `${server} It never asked the suite's facilitator at ${facilitator}: it probably takes its facilitator's address from ` +
      "somewhere else. There are two ways out: name the variable it reads with --facilitator-env NAME beside --start, and the run sets that one too; " +
      "or let it read the address from the variable X402_FACILITATOR_URL, which this run sets for it. " +
      "No other check was run.";
  }
  return `${server} It did ask the suite's facilitator, so the address is right: look at the route, its method and its network. ` +
    (status >= 500 ? `${UNLISTED_HINT}. ` : "") + "No other check was run.";
}

export async function probe(resourceUrl: string, double: Double, opts: ProbeOptions = {}): Promise<Result[]> {
  const deadline = opts.deadlineMs ?? 60_000;
  UA = userAgent(opts.via ?? "library");
  const want: readonly string[] = !opts.network || opts.network === "auto" ? NETWORKS : [opts.network];
  const out: Result[] = [];
  const rr: RouteRequest = { method: opts.method, body: opts.body };
  refuseRoute(resourceUrl, { ...rr, operatorPermission: opts.operatorPermission });   // before anything is sent
  requestsOf("R0");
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
    // XC-447: the likeliest cause first. A server that never asked the double takes its facilitator from somewhere else.
    const asked = double.calls.length, hint = postAloneHint({ ...unpaid, url: resourceUrl }, rr.method);
    const why = whyNoOffer(unpaid.status, asked, double.url, rr.method), seen = { status: unpaid.status, payment_required_header: !!prHeader, accepts: offered, facilitator_calls: asked, why, ...(hint ? { hint } : {}) };
    // An error or a limit says nothing of what the route asks for: not graded, and the run still doesn't end green (cli.ts). A 404, a 405 or a 200 is an answer, and fails.
    out.push(noWord(unpaid.status) ? res(r0, false, { ...seen, reason: `${answered(unpaid.status)} is no word on the price: an error or a limit came in the place of the 402. ${why}` }, "unsupported") : res(r0, false, seen));
    return tagMethod(out, rr);
  }
  if (!accepted) {
    out.push(res(r0, false, { status: unpaid.status, accepts: offered, gradable: want,
      note: offersNoTestNetwork(offered.map(([, n]) => n), opts.network === "auto" ? undefined : opts.network) }, "unsupported"));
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
  const headerOf = (payload: unknown) => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
  const pay = () => headerOf(payloadFor(accepted.network, accepted));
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
  const first = payloadFor(accepted.network, accepted);
  const mainBefore = double.refusedCalls.length;
  requestsOf("R1", "R10");   // R10 reads the answer to this payment
  const ok = await paid("reference", headerOf(first));
  const main = refusedNote(double.refusedCalls.slice(mainBefore));
  const wired = ok.settles > 0;  // the server called /verify or /settle on the double
  // XC-484: it has to be a settlement of THE PAYMENT THAT WAS SENT, which the double names by what the payment is. A server that asks
  // /verify, serves and never settles has not charged the buyer. One that settles after it answered is given SETTLE_WAIT_MS to do so;
  // an offer whose flow settles later by design (upfront, escrow) is R19's question and is not held to it here.
  const mine = doubleTransaction(first), later = ["upfront", "escrow"].includes(accepted.extra?.paymentFlow);
  const asked = Date.now();
  while (served(ok) && wired && !later && !double.successes.includes(mine) && Date.now() - asked < SETTLE_WAIT_MS) await new Promise((r) => setTimeout(r, 50));
  const settledThis = double.successes.includes(mine), waited = Date.now() - asked;
  const unsettled = served(ok) && wired && !later && !settledThis;
  out.push(res(R1, served(ok) && wired && !unsettled,
    { status: ok.status, facilitator_calls_seen: ok.settles,
      ...(served(ok) && wired && !later ? { settled_this_payment: settledThis, ...(settledThis && !ok.settled.includes(mine)
        ? { settled_after_the_answer: true, note: "the answer left before the settlement's own answer was known: if it then fails, the goods are gone" } : {}) } : {}),
      ...(main && !served(ok) ? { error: `the server asked its payment service about ${main.networks.join(", ")}, and it was paid on ${accepted.network}. ` +
        "The suite's stand-in refuses every network the suite never pays on, main networks among them. Ask /verify and /settle with the offer the payment names" } : {}),
      ...(served(ok) && !wired ? { error: "content was served but the double saw no /verify or /settle: the server is " +
        "not using X402_FACILITATOR_URL. The remaining checks would be meaningless, so they were not run. " + WIRE_IT } : {}),
      ...(!served(ok) && double.calls.length === 0 ? { error: "nothing ever reached the payment service that this run put in place, so the payment was judged somewhere else, or nowhere: "
        + "this line and those after it say little of your server. " + WIRE_IT } : {}),
      ...(unsettled ? { facilitator_calls: ok.facilitator_calls, error: "content was served and the payment that was sent was not settled within " +
        `${waited} ms of the answer: the double saw ${ok.facilitator_calls.verify} /verify and ${ok.facilitator_calls.settle} /settle call(s) for it by ` +
        "then, so the buyer was not charged by then. Settle before you answer, or declare the flow that settles later." } : {}) }));
  if (!wired) return tagMethod(out, rr);
  const h = pay();
  requestsOf("R2");
  const sent = JSON.parse(Buffer.from(h, "base64").toString("utf8")).payload, noes = double.noes.length;
  const a = await paid("reference", h), noesOfB = double.noes.length;
  const b = await paid("reference", h);
  // Both served: right only when the second answer is the stored one that this payment bought (XC-398).
  const both = served(a) && served(b);
  const wrong = both ? notFromTheRecord([a, b].map((x) => ({ digest: x.digest, tx: namedTransaction(x.headers["payment-response"]) })),
    [...a.settled, ...b.settled], a.facilitator_calls.settle + b.facilitator_calls.settle) : [];
  // one settlement asked for, and one made: whether the goods were due again is the seller's word (bought-time.ts)
  const oneCharge = a.facilitator_calls.settle + b.facilitator_calls.settle <= 1 && new Set([...a.settled, ...b.settled]).size <= 1;
  const timed = wrong.length > 0 && oneCharge && opts.paysForATime === true;
  // Which of the two got no word. A sale is no case of its own: where one was served, the other one is what R2 is about. What the service granted was judged above.
  const mute = [[a, noes, noesOfB, "the first"], [b, noesOfB, double.noes.length, "the second"]] as const;
  const open = mute.filter(([x, from, to]) => !served(x) && noWord(x.status, { paidAddress: true, refusedByService: saidNo({ noes: double.noes.slice(0, to) }, sent, from) }));
  const unseen = !wrong.length && oneCharge && (open.length === 2 || (open.length === 1 && (served(a) || served(b))));
  if (unseen) out.push(res(R2, false, { first: a.status, second: b.status, facilitator_calls: { first: a.facilitator_calls, second: b.facilitator_calls },
    reason: `${open.map(([x, , , name]) => `${name} of the two sends: ${answered(x.status)}`).join("; ")}. ${NO_WORD}` }, "unsupported"));
  else out.push(res(R2, wrong.length === 0, { first: a.status, second: b.status,
    facilitator_calls: { first: a.facilitator_calls, second: b.facilitator_calls },
    ...(open.length && !wrong.length ? { no_word_from: open.map(([x, , , name]) => `${name} (${answered(x.status)})`) } : {}),
    ...(timed ? PAYS_FOR_A_TIME : wrong.length ? { error: `one payment was served twice: ${wrong.join("; ")}${oneCharge ? `.${SAY_SO}` : ""}` } : both ? FROM_THE_RECORD : {}) },
    timed ? "not_applicable" : undefined));
  const faults = FAULTS;
  for (const [check, mode] of faults) {
    requestsOf(check.split(" ")[0]);
    const r = await paid(mode);
    const detail = { status: r.status, body: r.body.slice(0, 120), facilitator_calls: r.facilitator_calls,
      ...(r.status === 0 ? { note: `no answer within ${deadline} ms; nothing served` } : {}),
      ...(r.status !== 0 && NOT_KNOWN.has(mode) && r.facilitator_calls.settle > 0 && saysNotCharged(r.body) ? { warning: CLAIM_WARNING } : {}) };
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
    // R9's second question, on the usual flow alone: a server that has passed the first one is asked it
    else if (mode === "settle_failed" && later) {
      out.push(res(check, true, { ...detail, one_balance: { told: `the offer names the flow ${accepted.extra.paymentFlow}, where the money moves at another moment than in the usual one: `
        + "nothing was asked about payments that come together" } }));
    }
    else if (mode === "settle_failed") {
      const { error, ...one } = await oneBalance(double, () => payloadFor(accepted.network, accepted), async (payload) => (await paid("reference", headerOf(payload))).status);
      out.push(res(check, error === undefined, { ...detail, one_balance: one, ...(error ? { error } : {}) }));
    }
    else out.push(res(check, true, detail));
  }
  requestsOf();
  let pr: any = null;
  try { pr = ok.headers["payment-response"] ? decodePaymentResponseHeader(ok.headers["payment-response"]) : null; } catch { pr = null; }
  // The header has to name the settlement of the payment that was sent, or the shop wrote it itself. A flow that settles later
  // (upfront, escrow) has no such settlement yet when it answers, so of its header only the success is asked.
  const says = typeof pr?.transaction === "string" ? pr.transaction as string : "";
  const plain = (t: string) => (/^0x/i.test(t) ? t.toLowerCase() : t);
  const names = later || plain(says) === plain(mine);
  // No answer carried a receipt to read: an error, a limit or silence came in the place of the served answer (the shop
  // may have settled behind a lost answer). Nothing was compared, so this is not graded and not a fail. A 2xx without the
  // header is the server's own fault and stays one.
  if (!served(ok) && noWord(ok.status, { paidAddress: true })) {
    out.push(res(R10, false, { header: !!ok.headers["payment-response"], status: ok.status,
      reason: `${answered(ok.status)} on the payment: no served answer carried a PAYMENT-RESPONSE to read. ${NO_WORD}` }, "unsupported"));
    return tagMethod(out, rr);
  }
  out.push(res(R10, pr?.success === true && names, { header: !!ok.headers["payment-response"], decoded: pr,
    ...(pr?.success === true && !names ? { error: says
      ? "the PAYMENT-RESPONSE header says success and names a transaction that is not the settlement of the payment that was sent. " +
        "Send the facilitator's own /settle answer, and write no such header yourself."
      : "the PAYMENT-RESPONSE header says success and names no transaction. Send the facilitator's own /settle answer whole." } : {}) }));
  return tagMethod(out, rr);
}
