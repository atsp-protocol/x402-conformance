// R36, and R15 (deprecated): no settlement when the paid handler fails. The probe pays a route whose handler answers 5xx, one that
// redirects (3xx) and one that throws, each with a fresh well-formed payment the facilitator double accepts, and
// counts the /settle calls the server makes for it. In the authorization flow funds move only after the resource
// completes successfully (V2 6.1), so a 5xx and a throw must end with zero /settle calls and no PAYMENT-RESPONSE: R36.
//
// A redirect is told and not graded. The specification names none, and the TypeScript, Python and Go packages settle below 400: Go's
// own test asks for it. R15's published words name the redirect, and an id never changes its meaning, so R15 is deprecated and keeps
// its words and its verdict, which a report shows and counts nowhere (XC-451).
//
// That is the rule of the authorization flow alone. On a route whose offer names the flow upfront or escrow the settlement comes BEFORE the
// resource (V2 6.1), so a /settle before a 5xx is right there. What such a shop owes the buyer is word of the money: servers tell the result
// of a settlement in PAYMENT-RESPONSE (transports-v2/http.md), so R36 asks that the failed answer names the transaction, in that header or in
// its body, as R25 and R33 do. R15 has no such question, and does not apply there (XC-581).
//
// With the seller's word that the Location IS what was sold (locationIsTheGoods, --location-is-the-goods) R36 warns of one thing more: a paid request
// is answered with a redirect that carries the Location, and nothing is settled for it. Then the goods went out unpaid. Without the word it is told
// as before: most redirects lead to a login or an error page, and there a charge would be the fault. R15 is not moved by the word.
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { answered, noWord, NO_WORD } from "./no-word.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, settledFirst, whyNotPaid } from "./signer.js";

export const R15 = "R15 a paid request whose handler fails (5xx), redirects (3xx) or throws makes no /settle call and "
  + "charges nothing";

export const R36 = "R36 a paid request whose handler answers 5xx or throws makes no /settle call and charges nothing";
/** A server that settles after it answered is given this long, as in R1. */
const SETTLES_LATE_MS = 2000;
const NAMED = "the seller says that the Location is what was sold (--location-is-the-goods)";
const TOLD = "told, not graded: the specification says that funds move after the resource completes successfully, and names no redirect";
const TOLD_FIRST = "told, not graded: on this flow the payment is settled before the handler runs, whatever it answers";

/** What R36 asks of a route that is settled before its handler runs. */
const RULE_FIRST = "V2 6.1: in the upfront and escrow flows the settlement comes before the resource; transports-v2/http.md: servers tell the result of a "
  + "settlement in PAYMENT-RESPONSE. So the answer of a handler that failed names the transaction, in that header or in its body";

/** The failing routes to pay: any subset; a route left out is reported as not graded. */
export interface FailingRoutes { error?: string; redirect?: string; throws?: string }

/** `method` (POST, PUT or PATCH), `body` and `contentType` are for a route that is paid on that method (XC-420): the unpaid and the
 * paid request alike carry them. Without them both are a GET. */
export interface DeliveryOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number;
  /** The seller's word (--location-is-the-goods): what the redirecting route sells is the address in its Location. */
  locationIsTheGoods?: boolean }

/** Refuses, before anything is sent, a method R15 and R33 do not send, a body with GET, and an unpaid POST to a host off
 * loopback without the operator's permission: it can do something. */
export function refuseDelivery(urls: readonly (string | undefined)[], opts: DeliveryOptions): void {
  const m = (opts.method ?? "GET").toUpperCase();
  if (!["GET", "POST", "PUT", "PATCH"].includes(m)) throw new RangeError(`R15 and R33 send GET, POST, PUT or PATCH (got ${m})`);
  refuseRoute(urls, opts);
}

/** Whether an answer hands an address over: a 3xx whose Location can be read as one. Its words are never repeated. */
function handsOver(status: number, location: string | null | undefined, url: string): boolean {
  return status >= 300 && status < 400 && !!location?.trim() && URL.canParse(location, url);
}

async function payOnce(url: string, double: Double, opts: DeliveryOptions, goods = false) {
  const t = opts.timeoutMs ?? 15_000;
  const r = await fetch(url, { ...routeInit(opts), redirect: "manual", signal: AbortSignal.timeout(t) }).catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r?.status !== 402 || !accepted) return { graded: false, unpaid_status: r?.status ?? null } as const;
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return { graded: false, unpaid_status: 402, reason: notPaid } as const;
  double.mode = "reference";
  const before = { calls: double.calls.filter((c) => c.path === "/settle").length, ok: double.successes.length }, from = double.calls.length;
  const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted) } as any);
  const paid = await fetch(url, { ...routeInit(opts, { "PAYMENT-SIGNATURE": sig }), redirect: "manual", signal: AbortSignal.timeout(t) })
    .catch((e) => ({ status: 0, headers: new Headers(), error: String(e) }) as any);
  const flow = settledFirst(accepted);
  const body: string = flow && paid.text ? (await paid.text().catch(() => "")).slice(0, 65536) : "";
  await new Promise((ok) => setTimeout(ok, 250));   // a server that settles after it answered has done so by now
  const handed = goods && handsOver(paid.status, paid.headers?.get?.("location"), url), end = Date.now() + SETTLES_LATE_MS;
  while (handed && double.successes.length === before.ok && Date.now() < end) await new Promise((ok) => setTimeout(ok, 50));
  const settleCalls = double.calls.filter((c) => c.path === "/settle").length - before.calls;
  const settled = double.successes.slice(before.ok), told = paid.headers?.get?.("payment-response");
  const asked = double.calls.slice(from).some((c) => c.path === "/verify" || c.path === "/settle");   // nobody asked: the handler that fails was not reached, as far as can be seen
  let decoded = "";
  if (flow && told) { try { decoded = JSON.stringify(decodePaymentResponseHeader(told)); } catch { decoded = ""; } }
  return { graded: true, ...(!asked && noWord(paid.status, { paidAddress: true }) ? { no_word: true } : {}), network: accepted.network, status: paid.status as number, settle_calls: settleCalls, charged: settled.length, payment_response: !!told,
    ...(goods ? { location_handed_over: handed } : {}),
    ...(flow ? { flow, transaction_named: settled.length ? settled.every((tx) => decoded.includes(tx) || body.includes(tx)) : null } : {}) } as const;
}

/** What is wrong with a case of a route that is settled before its handler runs: money moved, and the failed answer does not say so. */
const unnamed = (c: any): boolean => c.graded && !!c.flow && c.charged > 0 && !c.transaction_named;
/** The old question, of a route in the authorization flow alone. */
const chargedEarly = (c: any): boolean => !c.flow && (c.settle_calls > 0 || c.charged > 0 || c.payment_response);

/** Runs R15 and R36 against the failing routes of a server wired to `double`. */
export async function probeDelivery(routes: FailingRoutes, double: Double, opts: DeliveryOptions = {}): Promise<Result[]> {
  refuseDelivery([routes.error, routes.redirect, routes.throws], opts);
  const cases: Record<string, any> = {};
  for (const [name, url] of Object.entries(routes)) if (url) cases[name] = await payOnce(url, double, opts, name === "redirect" && opts.locationIsTheGoods === true);
  return tagMethod([r15(cases), r36(cases)], opts);
}

/** What is said of the cases that are wrong or could not be asked, each after its name. */
const wrongs = (cases: Record<string, any>): string[] => Object.entries(cases).flatMap(([name, c]) =>
  !c.graded ? [`${name}: ${c.reason ?? "the route did not answer 402 with an exact offer the probe can pay"}`]
    : unnamed(c) ? [`${name}: the payment was settled before the handler ran, as the ${c.flow} flow has it, and the failed answer (${c.status || "none came"}) `
      + "does not name the transaction, in PAYMENT-RESPONSE or its body: the buyer paid, is not served, and is not told"]
    : !c.flow && c.settle_calls > 0 ? [`${name}: the server called /settle for a request it did not serve (answered ${c.status})`] : []);

/** R15, deprecated, asks the routes of the authorization flow alone. */
function r15(all: Record<string, any>): Result {
  const cases = Object.fromEntries(Object.entries(all).filter(([, c]) => !c.flow)), seen = Object.entries(cases), errors = wrongs(cases);
  if (!seen.length && Object.keys(all).length) return { check: R15, pass: false, status: "not_applicable", detail: { cases: all,
    reason: "the offer names an upfront or escrow flow, which settles before the handler runs (V2 6.1), so a /settle is no fault here; R36 asks whether the failed answer names the transaction" } };
  const graded = seen.some(([, c]) => c.graded);
  const pass = graded && seen.every(([name, c]) => c.graded && !chargedEarly(c)
    && (name === "redirect" ? c.status >= 300 && c.status < 400 : c.status >= 400 || c.status === 0));
  const open = seen.filter(([, c]) => c.no_word).map(([n, c]) => `${n} (${answered(c.status)})`);
  if (pass && open.length) return { check: R15, pass: false, status: "unsupported", detail: { cases: all,
    reason: `the payment service was not asked about: ${open.join(", ")}. So nobody saw the failing handler run. ${NO_WORD}` } };
  return { check: R15, pass, status: graded ? (pass ? "pass" : "fail") : "unsupported",
    detail: { cases: all, ...(errors.length ? { error: errors.join("; ") } : {}) } };
}

/** What the redirect said, once the seller has given their word on the Location. A 3xx without an address is an answer; an error or silence is none. */
function aboutTheLocation(c: any): string {
  if (c.location_handed_over) {
    if (c.charged > 0) return `${NAMED}: it went out and was paid for`;
    return c.flow ? `${NAMED}: it went out, and nothing was settled here. Not graded: the offer's payment flow is ${c.flow}, where the money doesn't wait for the answer`
      : `${NAMED}: it went out unpaid`;
  }
  return !(c.status >= 300 && c.status < 400) && noWord(c.status, { paidAddress: true }) ? `${NAMED}: not graded, the paid request got ${c.status || "no answer"}, which is no word on it`
    : `${NAMED}: no address was handed over`;
}

/** R36 from the same requests: the 5xx and the throw decide, the redirect is told. */
function r36(cases: Record<string, any>): Result {
  const { redirect, ...failing } = cases, seen = Object.values(failing), said = wrongs(failing);
  const wrong = seen.filter((c) => c.graded && (chargedEarly(c) || unnamed(c) || (c.status > 0 && c.status < 400)));
  const free = redirect?.graded === true && redirect.location_handed_over === true && redirect.charged === 0 && !redirect.flow;
  const status = wrong.length ? "fail" : !seen.length || seen.some((c) => !c.graded || c.no_word) ? "unsupported" : "pass";
  return { check: R36, pass: status === "pass", status, detail: { cases: failing, ...(redirect ? { redirect: { ...redirect,
    note: redirect.graded && "location_handed_over" in redirect ? aboutTheLocation(redirect) : redirect.flow ? TOLD_FIRST : TOLD } } : {}),
    ...(free ? { warning: "a paid request was answered with a redirect whose Location is what you sell, by your own word, and nothing was settled for it: the goods went out unpaid. "
      + "Settle first and send the Location then, or settle a 3xx as you settle a 200" } : {}), ...(!seen.length ? { reason: "neither a route that answers 5xx nor one that throws was given" }
      : status === "unsupported" && seen.some((c) => c.no_word) ? { reason: `the payment service was not asked, so nobody saw the failing handler run. ${NO_WORD}` } : {}),
    ...(seen.some((c) => c.flow) ? { basis: RULE_FIRST } : {}), ...(said.length ? { error: said.join("; ") } : {}) } };
}
