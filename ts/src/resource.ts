// P1-P7: the 402 answer of any paid URL, from one unpaid GET. Nothing is paid or signed. This is the TypeScript port of
// check_402 in src/x402conf/harness.py, with the same check IDs and names; test/resource.test.ts runs both on the same
// answers and fails if they ever disagree.
import { makeReport, userAgent, type CheckResult, type Report, type Via } from "./report.js";

import { fetchNoFollow } from "./nofollow.js";
import { isLoopback } from "./pace.js";
import { refuseRoute, routeInit, tagMethod, type RouteRequest } from "./probe.js";
export const P1 = "P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)";
export const P2 = "P2 the PaymentRequired object is present and decodes (V2: base64 JSON in PAYMENT-REQUIRED; V1: JSON body)";
export const P3 = "P3 PaymentRequired has x402Version, resource and a non-empty accepts[] (V2 5.1.2; V1 5.1)";
export const P4 = "P4 every accepts[] entry has the required fields with valid types (V2 5.1.2; V1 5.1)";
export const P5 = "P5 scheme-specific extra fields are present (EVM exact: name and version; SVM exact: feePayer)";
export const P6 = "P6 the PAYMENT-REQUIRED header fits common client limits (warning above 8 KB, error above 16 KB)";
export const P7 = "P7 an accepts[] entry whose payment flow is not authorization declares extra.paymentFlow (V2 6.1)";
export const HEADER_WARN = 8 * 1024, HEADER_ERROR = 16 * 1024;
/** Scheme and network prefixes whose default payment flow is not authorization, as in harness.py. */
const NON_AUTHORIZATION_DEFAULTS: [string, string][] = [["upto", "solana:"]];

const CAIP2 = /^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}$/;
const DIGITS = /^[0-9]+$/;
// P4's amount rule by network (XC-135, XC-143), as in the Python harness. V2's general rule is atomic units: an
// integer string. The pinned spec snapshot has scheme documents for EVM (exact, upto) and SVM (exact),
// which keep that rule, and for the exact scheme on XRPL (scheme_exact_xrpl.md): native XRP is an integer string of drops
// (L179), and an issued currency (a 3-character code or 40 hex characters, L169-173) is the XRPL issued-currency value, a
// decimal such as "10.5" (L189, L193-196). That document shows only plain decimals and does not rule on exponent
// notation, so an issued-currency value in exponent notation is a warning. On a network the snapshot has no scheme
// document for, an amount that the general rule refuses but that reads as a positive plain decimal may be that
// network's own format: a warning, not a fail. An integer string with the value zero ("0") is in atomic units. V2 5.1.2
// and the EVM and SVM scheme documents of the snapshot say nothing on whether zero is allowed, so outside the XRPL exact
// scheme it is a warning, not a fail, in V2 and in V1 (maxAmountRequired) alike. The XRPL exact scheme keeps its own
// rule (XC-143).
const DOCUMENTED_NAMESPACES = ["eip155:", "solana:", "xrpl:"];
const PLAIN_DECIMAL = /^([0-9]+)(?:\.([0-9]+))?$/;
const EXPONENT_DECIMAL = /^([0-9]+)(?:\.([0-9]+))?[eE][+-]?[0-9]+$/;
const XRPL_CURRENCY = /^(?:[\x21-\x7e]{3}|[0-9A-Fa-f]{40})$/;
// $ in a JavaScript regex without the m flag matches only at the end, so "1000\n" is not an amount here either.

/** s matches the pattern and its digits before any exponent are not all zero (so its value is greater than 0). */
function positive(pattern: RegExp, s: string): boolean {
  const m = pattern.exec(s);
  return m !== null && /[1-9]/.test((m[1] ?? "") + (m[2] ?? ""));
}

/** [problem, warning] for an accepts[] entry's amount under P4: at most one of them is set. */
function amountFinding(a: Record<string, any>, amountKey: string, version: number): [string | null, string | null] {
  const amt = a[amountKey];
  if (typeof amt === "string" && DIGITS.test(amt) && BigInt(amt) > 0n) return [null, null];
  const general = `${amountKey} must be a string of atomic units (an integer with no sign, decimal point or exponent)`;
  const net = a.network;
  if (typeof amt !== "string") return [general, null];
  const v2Net = version === 2 && typeof net === "string" && CAIP2.test(net);
  if (v2Net && net.startsWith("xrpl:") && a.scheme === "exact") {
    const asset = a.asset;
    if (asset === "XRP") return ["amount must be a string of XRP drops (an integer) greater than 0 (XRPL exact scheme)", null];
    if (typeof asset === "string" && XRPL_CURRENCY.test(asset)) {
      if (positive(PLAIN_DECIMAL, amt)) return [null, null];
      if (positive(EXPONENT_DECIMAL, amt)) {
        return [null, `amount '${amt}' on ${net} is an issued-currency value in exponent notation; the pinned ` +
          "XRPL exact scheme shows only plain decimal values and does not rule on it"];
      }
      return ["amount must be a positive plain decimal value for an XRPL issued currency (digits, at most one " +
        "'.', digits after it)", null];
    }
    return [general, null];
  }
  if (DIGITS.test(amt)) {
    // Not greater than 0 (the first line) and all digits: the value is zero.
    const where = v2Net ? ` on ${net}` : "";
    return [null, `${amountKey} '${amt.slice(0, 64)}'${where} is a string of atomic units with the value zero; the pinned ` +
      "spec does not say whether an amount of zero is allowed, so it was not graded as a failure"];
  }
  if (v2Net && !DOCUMENTED_NAMESPACES.some((n) => net.startsWith(n)) && positive(PLAIN_DECIMAL, amt)) {
    return [null, `amount '${amt}' on ${net} is not in atomic units; the pinned spec has no scheme document for ` +
      "this network, so its own amount format was not graded"];
  }
  return [general, null];
}
const SOLANA_V1 = new Set(["solana", "solana-devnet", "solana-mainnet", "solana-testnet"]);
const EVM_V1 = new Set(["base", "base-sepolia", "avalanche", "avalanche-fuji", "polygon", "polygon-amoy", "ethereum",
  "sepolia", "iotex", "sei", "sei-testnet"]);
const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
const MAX_BYTES = 1 << 20;

// url (XC-147): the URL asked, set by fetch402, so check402 can tell an https route off loopback from the answer alone
export interface Answer { status: number; headers: Record<string, string>; body: string; url?: string }

function b58len(s: string): number {
  let n = 0n;
  for (const ch of s) {
    const i = B58.indexOf(ch);
    if (i < 0) return -1;
    n = n * 58n + BigInt(i);
  }
  const lead = s.length - s.replace(/^1+/, "").length;
  return lead + (n === 0n ? 0 : Math.ceil(n.toString(16).length / 2));
}
export const isSolanaPubkey = (s: unknown): boolean =>
  typeof s === "string" && s.length >= 32 && s.length <= 44 && b58len(s) === 32;

function decodeHeader(v: string): unknown {
  const s = v + "=".repeat((4 - (v.length % 4)) % 4);
  if (/^[A-Za-z0-9+/]*={0,3}$/.test(s)) return JSON.parse(Buffer.from(s, "base64").toString("utf8"));
  if (/^[A-Za-z0-9_-]*={0,3}$/.test(s)) return JSON.parse(Buffer.from(s, "base64url").toString("utf8"));
  throw new Error("Error");
}

const obj = (x: unknown): x is Record<string, any> => typeof x === "object" && x !== null && !Array.isArray(x);
const str = (x: unknown): x is string => typeof x === "string" && x.length > 0;

function acceptProblems(a: unknown, version: number): string[] {
  if (!obj(a)) return ["entry is not an object"];
  const p: string[] = [];
  const amountKey = version === 2 ? "amount" : "maxAmountRequired";
  for (const k of ["scheme", "network", "asset", "payTo"]) if (!str(a[k])) p.push(`${k} missing or not a non-empty string`);
  const [problem] = amountFinding(a, amountKey, version);
  if (problem) p.push(problem);
  const mts = a.maxTimeoutSeconds;
  if (!(typeof mts === "number" && Number.isInteger(mts) && mts > 0)) p.push("maxTimeoutSeconds must be a positive integer");
  if ("extra" in a && a.extra !== null && a.extra !== undefined && !obj(a.extra)) p.push("extra must be an object");
  if (version === 2 && typeof a.network === "string" && !CAIP2.test(a.network)) p.push("network is not CAIP-2");
  if (version === 1) for (const k of ["resource", "description"]) if (typeof a[k] !== "string") p.push(`${k} missing (required in V1)`);
  return p;
}

function extraProblems(a: Record<string, any>): string[] {
  const net = String(a.network ?? "");
  const extra = a.extra ?? {};
  if (a.scheme !== "exact" || !obj(extra)) return [];
  if (net.startsWith("eip155:") || EVM_V1.has(net)) {
    const method = extra.assetTransferMethod ?? "eip3009";
    if (method === "eip3009" && !(typeof extra.name === "string" && typeof extra.version === "string")) {
      return ["EVM exact (eip3009) needs extra.name and extra.version, the token's EIP-712 domain"];
    }
    if (!["eip3009", "permit2", "erc7710"].includes(method)) {
      return [`EVM exact extra.assetTransferMethod '${method}' is not eip3009, permit2 or erc7710`];
    }
  }
  if (net.startsWith("solana:") || SOLANA_V1.has(net)) {
    if (!isSolanaPubkey(extra.feePayer)) return ["SVM exact needs extra.feePayer, a 32-byte base58 key"];
  }
  return [];
}

const r = (check: string, pass: boolean, detail: unknown, severity: "error" | "warning" = "error"): CheckResult =>
  ({ check, pass, status: pass ? "pass" : "fail", severity, detail });

/** XC-128: what a non-402 answer was, from the answer already in hand (no extra request): its content type, whether a
 *  PAYMENT-REQUIRED header came with it, whether its body is an x402 object (x402Version with accepts or an error member)
 *  and the body's first 512 bytes as text. The Python check (harness.py _p1_evidence) records the same five fields. */
export const P1_EXCERPT_BYTES = 512;
export function p1Evidence(resp: Answer): Record<string, unknown> {
  let x402 = false;
  try {
    const b = JSON.parse(resp.body);
    x402 = obj(b) && "x402Version" in b && (Array.isArray(b.accepts) || "error" in b);
  } catch { /* not JSON: not an x402 object */ }
  return { http: resp.status, content_type: resp.headers["content-type"] ?? null,
    payment_required_header: "payment-required" in resp.headers, x402_body: x402,
    body_excerpt: Buffer.from(resp.body, "utf8").subarray(0, P1_EXCERPT_BYTES).toString("utf8") };
}

/** XC-129: a 3xx, or a 4xx other than 402, that carries no PAYMENT-REQUIRED header and no x402 object in its body is not
 *  a paid route at this time (a unit that became free, a moved route, a 404): P1 is not_applicable, a warning, not a
 *  failure. A 2xx (content may be served without payment), a 5xx, and any non-402 answer with x402 data stay P1 errors.
 *  The Python check (harness.py check_402) grades the same. */
export const P1_NOT_A_PAID_ROUTE = "not a paid route at this time";
export function notAPaidRoute(status: number, ev: Record<string, unknown>): boolean {
  const redirectOrClientError = (status >= 300 && status < 400) || (status >= 400 && status < 500 && status !== 402);
  return redirectOrClientError && ev.payment_required_header === false && ev.x402_body === false;
}

/** Grade one unpaid answer. Pure: no network. */
export const HSTS_WARNING = "this https route takes payments and its 402 answer has no Strict-Transport-Security, so an " +
  "attacker on the path can downgrade a client to plain http; hardening, not a spec rule";

/** XC-147: on an https URL off loopback, whether the 402 answer carries Strict-Transport-Security, and a warning line
 * when it does not. Read from the answer P1 already has, so nothing is sent; it never fails P1. Empty for an http or
 * loopback URL, or an answer recorded without its URL. Same rule as _hsts in harness.py. */
function hsts(resp: Answer): Record<string, unknown> {
  let https = false;
  try { https = !!resp.url && new URL(resp.url).protocol === "https:" && !isLoopback(resp.url); } catch { https = false; }
  if (!https) return {};
  if ((resp.headers["strict-transport-security"] ?? "").trim()) return { hsts: true };
  return { hsts: false, warnings: [{ severity: "warning", warning: HSTS_WARNING }] };
}

/** XC-149: a value as the entry sent it, for P4's detail: a string cut to 64 characters (code points, as Python
 * slices), an object or array as its compact JSON cut to 64, anything else as it is; undefined (absent) is null.
 * _as_sent in harness.py is the same. */
export const AS_SENT_MAX = 64;
function asSent(v: unknown): unknown {
  const cut = (s: string) => Array.from(s).slice(0, AS_SENT_MAX).join("");
  if (typeof v === "string") return cut(v);
  if (v !== null && typeof v === "object") return cut(JSON.stringify(v));
  return v === undefined ? null : v;
}

export function check402(resp: Answer): CheckResult[] {
  if (resp.status !== 402) {
    const ev = p1Evidence(resp);
    return [notAPaidRoute(resp.status, ev)
      ? { check: P1, pass: false, status: "not_applicable", severity: "warning", detail: { ...ev, warning: P1_NOT_A_PAID_ROUTE } }
      : r(P1, false, ev)];
  }
  const out: CheckResult[] = [r(P1, true, { http: resp.status, ...hsts(resp) })];
  let pr: unknown = null;
  let where: string | null = null, err: string | null = null;
  const hv = resp.headers["payment-required"];
  if (hv) {
    where = "PAYMENT-REQUIRED header";
    try { pr = decodeHeader(hv.trim()); } catch (e) {
      err = `header does not decode as base64 JSON: ${e instanceof SyntaxError ? "JSONDecodeError" : "Error"}`;
    }
  } else {
    let body: unknown = null;
    try { body = JSON.parse(resp.body || "null"); } catch { body = null; }
    if (obj(body) && body.x402Version === 1) { where = "JSON body (V1)"; pr = body; }
    else err = "no PAYMENT-REQUIRED header, and the body is not a V1 PaymentRequired";
  }
  out.push(r(P2, obj(pr), { found_in: where, error: err }));
  if (hv) {
    const size = Buffer.byteLength(hv, "utf8");
    out.push(r(P6, size <= HEADER_WARN, { bytes: size, warn_above: HEADER_WARN, error_above: HEADER_ERROR },
      size > HEADER_ERROR ? "error" : "warning"));
  }
  if (!obj(pr)) return out;
  const version = pr.x402Version;
  const accepts = pr.accepts;
  const probs: string[] = [];
  if (version !== 1 && version !== 2) probs.push(`x402Version is ${JSON.stringify(version) ?? "None"}, not 1 or 2`);
  if (version === 2 && !(obj(pr.resource) && typeof pr.resource.url === "string")) probs.push("resource.url missing (V2 ResourceInfo)");
  if (version === 2 && where !== "PAYMENT-REQUIRED header") probs.push("V2 carries PaymentRequired in the PAYMENT-REQUIRED header");
  const hasAccepts = Array.isArray(accepts) && accepts.length > 0;
  if (!hasAccepts) probs.push("accepts[] missing or empty");
  out.push(r(P3, probs.length === 0, { x402Version: version ?? null, problems: probs }));
  if ((version !== 1 && version !== 2) || !hasAccepts) return out;
  const entries = (accepts as unknown[]).map((a, i) => ({ index: i, scheme: obj(a) ? a.scheme ?? null : null,
    network: obj(a) ? a.network ?? null : null, problems: acceptProblems(a, version) }));
  // XC-149: a failing entry also keeps its amount (maxAmountRequired in V1) and asset as sent, so a reader can tell
  // which offer failed without asking again; an entry that passes is not repeated.
  const akey = version === 2 ? "amount" : "maxAmountRequired";
  const bad = entries.flatMap((e, i) => {
    if (!e.problems.length) return [];
    const a = (accepts as unknown[])[i];
    return [{ ...e, amount: obj(a) ? asSent(a[akey]) : null, asset: obj(a) ? asSent(a.asset) : null }];
  });
  const p4: Record<string, unknown> = { accepts: entries.length, problems: bad.slice(0, 10) };
  // A warning (XC-135, XC-143) is its own line in the detail, at warning severity, and does not fail P4.
  const warns = (accepts as unknown[]).flatMap((a, i) => {
    if (!obj(a)) return [];
    const [, w] = amountFinding(a, version === 2 ? "amount" : "maxAmountRequired", version);
    return w ? [{ index: i, network: a.network ?? null, severity: "warning", warning: w }] : [];
  });
  if (warns.length) p4.warnings = warns.slice(0, 10);
  out.push(r(P4, bad.length === 0, p4));
  const xb = (accepts as unknown[]).flatMap((a, i) => {
    if (!obj(a)) return [];
    const pp = extraProblems(a);
    return pp.length ? [{ index: i, network: a.network ?? null, problems: pp }] : [];
  });
  out.push(r(P5, xb.length === 0, { problems: xb.slice(0, 10) }));
  if (version === 2) {
    const flow: { index: number; problem: string }[] = [];
    (accepts as unknown[]).forEach((a, i) => {
      if (!obj(a)) return;
      const extra = obj(a.extra) ? a.extra : {};
      const pf = extra.paymentFlow;
      if (pf !== undefined && pf !== null && !str(pf)) {
        flow.push({ index: i, problem: "extra.paymentFlow is present but not a non-empty string" });
      } else if ((pf === undefined || pf === null) &&
          NON_AUTHORIZATION_DEFAULTS.some(([sc, net]) => a.scheme === sc && String(a.network ?? "").startsWith(net))) {
        flow.push({ index: i, problem: `${a.scheme} on ${a.network} defaults to a non-authorization flow, so V2 6.1 ` +
          "requires extra.paymentFlow" });
      }
    });
    // A warning: the upto SVM scheme spec lets paymentFlow be omitted, while V2 6.1 says it MUST be present.
    out.push(r(P7, flow.length === 0, { problems: flow.slice(0, 10) }, "warning"));
  }
  return out;
}

/** One unpaid GET. Redirects are followed, as the Python CLI does. */
export async function fetch402(url: string, opts: { timeoutMs?: number; via?: Via; fetch?: typeof fetch; operatorPermission?: string } & RouteRequest = {}):
    Promise<Answer> {
  // The method and JSON body of a route paid on POST only (XC-145); GET with no body by default.
  refuseRoute(url, opts);   // another method off loopback needs the operator's written permission
  const res = await (opts.fetch ?? fetchNoFollow)(url, { ...routeInit(opts, { accept: "application/json", "user-agent": userAgent(opts.via) }),
    signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
  const headers: Record<string, string> = {};
  res.headers.forEach((v, k) => { headers[k.toLowerCase()] = v; });
  const buf = Buffer.from(await res.arrayBuffer()).subarray(0, MAX_BYTES);
  return { status: res.status, headers, body: buf.toString("utf8"), url };
}

/** P1-P7 against a URL: one unpaid request (GET, or the method and body given for a route paid on POST only), never
 * a payment. Each result names the method when it is not GET (XC-145). */
export async function checkPaymentRequired(url: string,
    opts: { timeoutMs?: number; via?: Via; fetch?: typeof fetch; operatorPermission?: string } & RouteRequest = {}): Promise<Report> {
  const via = opts.via ?? "library";
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  try {
    return makeReport("resource-402", url, tagMethod(check402(await fetch402(url, opts)) as any, opts) as any, via);
  } catch (e) {
    return makeReport("resource-402", url, unreadable(e), via);
  }
}

/** XC-352: Node reads no response whose headers are larger than 16 KB in all: fetch fails before a status is seen
 * (UND_ERR_HEADERS_OVERFLOW), and so does node:http, which the hosted guard sends with (HPE_HEADER_OVERFLOW). */
export function headersTooLarge(e: unknown): boolean {
  for (let x: any = e, depth = 0; x && depth < 4; x = x.cause, depth++) {
    if (x.code === "UND_ERR_HEADERS_OVERFLOW" || x.code === "HPE_HEADER_OVERFLOW") return true;
  }
  return false;
}

/** What an answer that could not be read is graded as. Headers too large for Node are P6's own subject, the limit its
 * error line names: one failed P6, and no failed P1, since nothing says that the route did not answer 402. Any other
 * failure is a failed P1 with the error's text, as before. */
export function unreadable(e: unknown): CheckResult[] {
  if (headersTooLarge(e)) {
    return [r(P6, false, { bytes: null, warn_above: HEADER_WARN, error_above: HEADER_ERROR,
      error: "the response headers are larger than Node reads (16 KB in all), so a Node client cannot read this answer; "
        + "the size of PAYMENT-REQUIRED itself could not be measured" })];
  }
  return [r(P1, false, { error: String(e instanceof Error ? e.message : e).slice(0, 200) })];
}
