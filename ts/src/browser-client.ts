// R32: a client in a browser can read the payment. A browser lets a page read a response header only when the server
// exposes it (Access-Control-Expose-Headers), and sends a preflight (OPTIONS) before a request that carries
// PAYMENT-SIGNATURE. A server that does neither works from a script and fails in every browser. The probe sends, with
// an Origin header: one unpaid request, the preflight a browser would send, and one paid request.
//
// It runs on loopback only, and only when asked for (probe --browser): an OPTIONS request is not the one unpaid GET a
// consent covers. The pinned specification gives no rule for this, so R32 fails as a warning, never as an error; CORS
// is the application's to add.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { answered, noWord, NO_WORD } from "./no-word.js";
import { isLoopback } from "./pace.js";
import { routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, whyNotPaid } from "./signer.js";

export const R32 = "R32 a client in a browser can read the payment: PAYMENT-REQUIRED and PAYMENT-RESPONSE are exposed to "
  + "a page, and a preflight allows PAYMENT-SIGNATURE";
/** The origin of the page the probe stands in for. */
export const BROWSER_ORIGIN = "https://app.example";
export const R32_NO_RULE = "the pinned specification gives no rule for this; CORS is the application's to add";

export interface BrowserOptions extends RouteRequest {
  /** Pay on this network when the route offers several. */
  network?: string;
  timeoutMs?: number;
  /** What sends the requests (default: fetch that follows no redirect). */
  fetch?: typeof fetch;
}
export interface BrowserResult extends Result { severity: "warning" }

const res = (pass: boolean, status: Result["status"], detail: object): BrowserResult =>
  ({ check: R32, pass, status, severity: "warning", detail: { origin: BROWSER_ORIGIN, ...detail, basis: R32_NO_RULE } });
const names = (h: Headers, header: string, name: string): boolean => {
  const listed = (h.get(header) ?? "").toLowerCase().split(",").map((x) => x.trim());
  return listed.includes("*") || listed.includes(name);
};
const allowsOrigin = (h: Headers): boolean => ["*", BROWSER_ORIGIN].includes(h.get("access-control-allow-origin") ?? "");
const cors = (h: Headers) => Object.fromEntries(["access-control-allow-origin", "access-control-expose-headers",
  "access-control-allow-headers", "access-control-allow-methods"].flatMap((n) => (h.get(n) === null ? [] : [[n, h.get(n)]])));

export async function probeBrowserClient(url: string, double: Double, opts: BrowserOptions = {}): Promise<BrowserResult[]> {
  // Loopback only, decided before anything is sent.
  if (!isLoopback(url)) {
    return [res(false, "unsupported", { reason: "R32 sends an OPTIONS request and runs on loopback only: nothing was sent" })];
  }
  return tagMethod(await run(url, double, opts), opts) as BrowserResult[];
}

async function run(url: string, double: Double, opts: BrowserOptions): Promise<BrowserResult[]> {
  const send = opts.fetch ?? fetchNoFollow, t = opts.timeoutMs ?? 15_000;
  const init = routeInit(opts);
  const page = { Origin: BROWSER_ORIGIN };
  const unpaid = await send(url, { ...routeInit(opts, page), signal: AbortSignal.timeout(t) }).catch(() => null);
  await unpaid?.arrayBuffer().catch(() => null);
  const h = unpaid?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (unpaid?.status !== 402 || !accepted) {
    return [res(false, "unsupported", { unpaid_status: unpaid?.status ?? null,
      error: "the route did not answer an unpaid request with 402 and an exact offer, so nothing was graded",
      ...(unpaid && isRedirect(unpaid.status) ? redirectDetail(unpaid.status, unpaid.headers.get("location")) : {}) })];
  }
  const notPaid = whyNotPaid(accepted, url, undefined);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  const problems: string[] = [];
  if (!allowsOrigin(unpaid.headers)) problems.push("the 402 does not allow the page's origin (Access-Control-Allow-Origin)");
  if (!names(unpaid.headers, "access-control-expose-headers", "payment-required")) {
    problems.push("the 402 does not expose PAYMENT-REQUIRED to the page (Access-Control-Expose-Headers)");
  }

  // The preflight a browser sends before a request that carries PAYMENT-SIGNATURE.
  const pre = await send(url, { method: "OPTIONS", headers: { ...page, "Access-Control-Request-Method": init.method,
    "Access-Control-Request-Headers": "payment-signature" }, signal: AbortSignal.timeout(t) }).catch(() => null);
  await pre?.arrayBuffer().catch(() => null);
  // A redirect fails a preflight in every browser, and 501 is a word on the method. An error, a limit or silence says nothing of it.
  const open: string[] = [], said = pre?.status ?? 0;
  if (!pre || (noWord(said) && !isRedirect(said) && said !== 501)) open.push(`the preflight (OPTIONS) got no word: ${answered(said)}`);
  else if (said < 200 || said > 299) problems.push(`the preflight (OPTIONS) was answered ${said}, not 2xx`);
  else {
    if (!allowsOrigin(pre.headers)) problems.push("the preflight does not allow the page's origin (Access-Control-Allow-Origin)");
    if (!names(pre.headers, "access-control-allow-headers", "payment-signature")) {
      problems.push("the preflight does not allow the header PAYMENT-SIGNATURE (Access-Control-Allow-Headers)");
    }
    if (!["GET", "HEAD", "POST"].includes(init.method) && !names(pre.headers, "access-control-allow-methods", init.method.toLowerCase())) {
      problems.push(`the preflight does not allow the method ${init.method} (Access-Control-Allow-Methods)`);
    }
  }

  // The paid request, as the page would send it.
  double.mode = "reference";
  const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted) } as any);
  const paid = await send(url, { ...routeInit(opts, { ...page, "PAYMENT-SIGNATURE": sig }), signal: AbortSignal.timeout(t) })
    .catch(() => null);
  await paid?.arrayBuffer().catch(() => null);
  const served = !!paid && paid.status >= 200 && paid.status < 300;
  const seen = { network: accepted.network, unpaid: { status: unpaid.status, ...cors(unpaid.headers) },
    preflight: pre ? { status: pre.status, ...cors(pre.headers) } : null,
    paid: paid ? { status: paid.status, ...cors(paid.headers) } : null };
  // R1's subject, not this check's: whether a page could read PAYMENT-RESPONSE was never seen.
  if (!served) open.push(`the paid request was not served (${answered(paid?.status ?? 0)}), so the exposure of PAYMENT-RESPONSE was not seen`);
  if (served && !allowsOrigin(paid.headers)) problems.push("the paid answer does not allow the page's origin (Access-Control-Allow-Origin)");
  if (served && !names(paid.headers, "access-control-expose-headers", "payment-response")) {
    problems.push("the paid answer does not expose PAYMENT-RESPONSE to the page (Access-Control-Expose-Headers)");
  }
  // what a page can't read is told first; an answer that said nothing beside it takes nothing back
  if (!problems.length && open.length) return [res(false, "unsupported", { ...seen, reason: `${open.join("; ")}. ${NO_WORD}` })];
  const pass = problems.length === 0;
  return [res(pass, pass ? "pass" : "fail", { ...seen, ...(pass ? {} : { problems }), ...(open.length ? { not_seen: open } : {}) })];
}
