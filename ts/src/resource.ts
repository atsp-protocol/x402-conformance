// P1-P7: the 402 answer of any paid URL, from one unpaid GET. Nothing is paid or signed. This is the TypeScript port of
// check_402 in src/x402conf/harness.py, with the same check IDs and names; test/resource.test.ts runs both on the same
// answers and fails if they ever disagree.
import { makeReport, userAgent, type CheckResult, type Report, type Via } from "./report.js";

import { bazaarLint } from "./bazaar-lint.js";
import { fetchNoFollow } from "./nofollow.js";
import { domainOf } from "./token-domains.js";
import { isLoopback, leftAt } from "./pace.js";
import { paymentServiceHint, postAloneHint } from "./post-alone.js";
import { refuseRoute, routeInit, tagMethod, type RouteRequest } from "./probe.js";
export const P1 = "P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)";
export const P2 = "P2 the PaymentRequired object is present and decodes (V2: base64 JSON in PAYMENT-REQUIRED; V1: JSON body)";
export const P3 = "P3 PaymentRequired has x402Version, resource and a non-empty accepts[] (V2 5.1.2; V1 5.1)";
export const P4 = "P4 every accepts[] entry has the required fields with valid types (V2 5.1.2; V1 5.1)";
export const P5 = "P5 scheme-specific extra fields are present (EVM exact: name and version; SVM exact: feePayer)";
export const P6 = "P6 the PAYMENT-REQUIRED header fits common client limits (warning above 8 KB, error above 16 KB)";
export const P7 = "P7 an accepts[] entry whose payment flow is not authorization declares extra.paymentFlow (V2 6.1)";
// XC-353: the exact scheme on EVM signs a payment over the token contract's own EIP-712 domain, and the offer states
// that domain's name and version. Graded for the tokens of token-domains.ts, each read from its contract.
export const P15 = "P15 an EVM exact offer states its token's own EIP-712 domain name and version (EVM exact: extra.name and " +
  "extra.version; graded for the tokens the suite has read from their contracts)";
export const HEADER_WARN = 8 * 1024, HEADER_ERROR = 16 * 1024;
// XC-346: two faults agents report that the pinned spec has no rule for. Each says so, and fails as a warning only.
export const P11 = "P11 a JSON body sent beside PAYMENT-REQUIRED carries the same terms as the header (the pinned spec leaves " +
  "the body to the server: a warning)";
export const P12 = "P12 the first 402 arrives within 10 seconds (no rule in the pinned spec: a warning)";
export const CHALLENGE_MAX_MS = 10_000;
const TERMS = ["network", "asset", "payTo", "amount"] as const;
// XC-348: a seller that refuses an empty or invalid body before it asks for payment does right. The fault is the other
// one: the request the route is declared to take is itself turned away, so a buyer never sees a price.
export const P14 = "P14 the request a route is declared to take, with its method and its body, is answered 402 (no rule in the " +
  "pinned spec: a warning)";
/** The V1 names of the two networks the suite itself pays on, as CAIP-2. Any other pair of notations is not compared. */
export const V1_CAIP2: Record<string, string> = { "solana-devnet": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "base-sepolia": "eip155:84532" };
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

/** A seller's text: both suites quote it as a JSON string in ASCII, nothing raw (as Python's json.dumps writes it). */
export const quoted = (s: string) => JSON.stringify(s).replace(/[\u007f-\uffff]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));

// Addresses that are known to be dead: valid on their chain, so nothing fails, and nobody holds a key for them, so what is paid to them
// is gone. Each stands here with a source that says so, read on 24 December 2026. The list is short on purpose: an address is added
// with its source, never on a guess. The same list as DEAD_PAY_TO in src/x402conf/harness.py.
//   EVM, 0x...dEaD: "these tokens are effectively removed from circulation since no private key can control the burn address" (Aurora's
//     documentation, "Practical ERC20 Burning", https://doc.aurora.dev/blog/practical-erc20-burning, which names it beside the zero
//     address as one of the two burn addresses in widest use).
//   Solana, 1nc1nerator...: "Lamports credited to this address will be removed from the total supply (burned) at the end of the current
//     block" (the Solana program library's own source, solana-program 2.0.2, src/incinerator.rs).
export const DEAD_PAY_TO: Record<string, Record<string, string>> = {
  eip155: { "0x000000000000000000000000000000000000dead": "the burn address 0x...dEaD, for which nobody holds a key" },
  solana: { "1nc1nerator11111111111111111111111111111111": "Solana's incinerator, which burns what it is credited" },
};

// Addresses the specification itself prints as payTo in its examples: whoever copies one is paid into somebody else's address, and nothing
// fails. Each stands here with the page of the pinned snapshot that prints it. The same list as SPEC_EXAMPLE_PAY_TO in src/x402conf/harness.py.
const SPEC_SNAPSHOT = "docs/spec-snapshots/0e6e8c55d86b4f14234fb6e49a4052074fb93e57/specs/";
export const SPEC_EXAMPLE_PAY_TO: Record<string, Record<string, string>> = {
  eip155: { "0x209693bc6afc0c5328ba36faf03c514ef312287c": SPEC_SNAPSHOT + "x402-specification-v2.md" },
  solana: { "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4": SPEC_SNAPSHOT + "schemes/exact/scheme_exact_svm.md" },
};

// The schemes whose payment goes to the offer's payTo, as _PAID_AT_PAY_TO in src/x402conf/harness.py. Of another nothing is said.
const PAID_AT_PAY_TO: unknown[] = ["exact", "upto", "batch-settlement"];

/** XC-417: an offer whose payTo nobody can be paid at. V2 5.1.2 allows a role word there, so it is no failure. A known dead
 *  address (DEAD_PAY_TO) is warned of as well: a client CAN pay to it, and the money is gone. So is an address the specification prints as an
 *  example (SPEC_EXAMPLE_PAY_TO): the money goes to whoever holds it. */
function payToWarning(a: Record<string, any>): string | null {
  const net = a.network, to = a.payTo;
  if (!PAID_AT_PAY_TO.includes(a.scheme) || typeof net !== "string" || typeof to !== "string" || !to) return null;
  const evm = net.startsWith("eip155:");
  if (!evm && !net.startsWith("solana:")) return null;
  const good = evm ? /^0x[0-9a-fA-F]{40}$/.test(to) : isSolanaPubkey(to);
  const zero = evm ? to.toLowerCase() === "0x" + "0".repeat(40) : to === "1".repeat(32);
  const family = net.split(":")[0], listed = evm ? to.toLowerCase() : to;
  const dead = DEAD_PAY_TO[family]?.[listed];
  if (good && !zero && dead) {
    return `payTo ${quoted(Array.from(to).slice(0, 64).join(""))} is ${dead}: a payment to it is lost. It is a valid address, so nothing fails `
      + "and a stock client pays to it. Put your own address there";
  }
  if (good && SPEC_EXAMPLE_PAY_TO[family]?.[listed]) {
    return `payTo ${quoted(Array.from(to).slice(0, 64).join(""))} is an address the x402 specification prints as an example: a payment to it goes `
      + "to whoever holds it, not to you. Put your own address there";
  }
  if (good && !zero) return null;
  const what = zero ? `is the zero address of ${net}, so a payment to it fails or is lost`
    : `is no address on ${net} (${evm ? "0x and 40 hexadecimal digits" : "32 bytes in base58"})`;
  return `payTo ${quoted(Array.from(to).slice(0, 64).join(""))} ${what}. The spec allows a role word such as merchant there, so it was not `
    + "graded as a failure; a stock client cannot pay to it";
}

/** The names nobody can own (RFC 2606, section 3, and the endings .example and .invalid of section 2): a resource there is a line that was
 * copied from a page and not filled in. `.test` and localhost are left out: a shop on its maker's own machine may use them. */
const RESERVED = /^(?:.+\.)?(?:example\.(?:com|net|org)|example|invalid)\.?$/i;

/** The warning for an offer whose resource lies on such a name: V2's resource.url, V1's accepts[].resource. Another host than the one that was
 * asked is no warning: behind a proxy it can be right. */
function placeholderWarning(pr: Record<string, any>, version: unknown): string | null {
  const urls = version === 2 ? [obj(pr.resource) ? pr.resource.url : null] : Array.isArray(pr.accepts) ? pr.accepts.map((a) => (obj(a) ? a.resource : null)) : [];
  for (const url of urls) {
    if (typeof url !== "string") continue;
    const host = /^https?:\/\/(?:[^/?#@]*@)?([^/?#:]+)/i.exec(url)?.[1];
    if (host && RESERVED.test(host)) {
      return `the resource ${quoted(Array.from(url).slice(0, 64).join(""))} is on a name reserved for examples (RFC 2606), which nobody owns: a buyer can't `
        + "tell from the offer what it pays for. The spec allows any URL, so nothing fails";
    }
  }
  return null;
}

/** XC-439: an offer that carries the other version's price field with another value, as harness.py's _second_price_warning. */
function secondPriceWarning(a: Record<string, any>, version: number): string | null {
  const [own, other] = version === 2 ? ["amount", "maxAmountRequired"] : ["maxAmountRequired", "amount"];
  const one = a[own], two = a[other];
  if (typeof one !== "string" || typeof two !== "string" || !DIGITS.test(one) || !DIGITS.test(two)) return null;
  const bare = (s: string) => s.replace(/^0+/, "") || "0";
  if (bare(one) === bare(two)) return null;
  return `the offer states two prices: ${own} ${quoted(one.slice(0, 40))} and ${other} ${quoted(two.slice(0, 40))}. The spec does not `
    + `forbid the second field, so it was not graded as a failure; a client that reads version ${version} pays the first, and one `
    + "that reads the other field sees another price";
}

/** [problem, warning] for an accepts[] entry's amount under P4: at most one of them is set. */
function amountFinding(a: Record<string, any>, amountKey: string, version: number): [string | null, string | null] {
  const amt = a[amountKey];
  if (typeof amt === "string" && DIGITS.test(amt) && BigInt(amt) > 0n) {
    // F1 has a facilitator refuse "010000", because it is no canonical number of atomic units; P4 reads it alike (XC-264)
    return [amt[0] === "0" ? `${amountKey} '${amt.slice(0, 64)}' has a leading zero; atomic units are written without one` : null, null];
  }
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
// ms (XC-346): how long the answer took, set by fetch402; P12 grades it, and an answer without it gets no P12
export interface Answer { status: number; headers: Record<string, string>; body: string; url?: string; ms?: number }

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

export function decodeHeader(v: string): unknown {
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

const SYSTEM_PROGRAM = "11111111111111111111111111111111";
const NO_FEE_PAYER = "extra.feePayer is the System Program's address, which can sign for no fee: " +
  "a payment made from this offer can't settle";

/** XC-433: whether P5 has a rule for this offer: 'exact' on an EVM or Solana network, by its CAIP-2 id or its V1 name. An
 * extra that is no object can't be read (P4 says so). The Python check (harness.py _p5_has_a_rule) asks the same. */
function p5HasARule(a: unknown): boolean {
  if (!obj(a) || a.scheme !== "exact" || !obj(a.extra ?? {})) return false;
  const net = String(a.network ?? "");
  return net.startsWith("eip155:") || net.startsWith("solana:") || EVM_V1.has(net) || SOLANA_V1.has(net);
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
export function asSent(v: unknown): unknown {
  const cut = (s: string) => Array.from(s).slice(0, AS_SENT_MAX).join("");
  if (typeof v === "string") return cut(v);
  if (v !== null && typeof v === "object") return cut(JSON.stringify(v));
  return v === undefined ? null : v;
}

type Terms = Record<(typeof TERMS)[number], unknown>;

/** The four terms of one offer as a reader takes them: network, asset, payTo and the amount (maxAmountRequired in a V1
 * offer). null for an entry that is not an object. _offer_terms in harness.py is the same. */
function offerTerms(a: unknown, version: unknown): Terms | null {
  if (!obj(a)) return null;
  const amount = version === 1 && "maxAmountRequired" in a ? a.maxAmountRequired : a.amount;
  return { network: a.network ?? null, asset: a.asset ?? null, payTo: a.payTo ?? null, amount: amount ?? null };
}

const HEX_ADDRESS = /^0x[0-9a-fA-F]{40}$/;

/** Whether two values of one term say the same; null when they cannot be compared (a network in two notations the
 * suite has no table for). Two EVM addresses are the same in any letter case; an amount is the same as a string or as a
 * whole number a double holds exactly. A value that is neither a string nor such a number is the same only as another
 * missing one. _same_term in harness.py is the same. */
function sameTerm(field: string, x: unknown, y: unknown): boolean | null {
  if (field === "amount") {
    const plain = (v: unknown) => (typeof v === "number" && Number.isSafeInteger(v) ? String(v) : v);
    x = plain(x); y = plain(y);
    if (typeof x === "number" && typeof y === "number") return x === y;
  }
  if (typeof x !== "string" || typeof y !== "string") return (x ?? null) === null && (y ?? null) === null;
  if (field === "network" && x !== y) {
    if (CAIP2.test(x) === CAIP2.test(y)) return false;
    const [named, caip] = CAIP2.test(y) ? [x, y] : [y, x];
    return Object.hasOwn(V1_CAIP2, named) ? V1_CAIP2[named] === caip : null;
  }
  if (HEX_ADDRESS.test(x) && HEX_ADDRESS.test(y)) return x.toLowerCase() === y.toLowerCase();
  return x === y;
}

/** P11: [ok, detail]. `body` is the 402's parsed JSON body, or null when there is none; `header` the decoded
 * PAYMENT-REQUIRED. It fails when the body offers terms that no offer of the header has. A body with no accepts[] states
 * no terms, and one that lists fewer offers than the header misleads nobody: both pass. body_against_header in
 * harness.py is the same. */
export function bodyAgainstHeader(body: unknown, header: Record<string, unknown>): [boolean, Record<string, unknown>] {
  const offers = obj(body) ? body.accepts : null;
  if (!Array.isArray(offers) || !offers.length) {
    return [true, { compared: 0, note: body === null || body === undefined ? "no JSON body" : "the body states no accepts[]" }];
  }
  const hv = header.x402Version, bv = (body as Record<string, unknown>).x402Version;
  const theirs = (Array.isArray(header.accepts) ? header.accepts : []).map((a) => offerTerms(a, hv)).filter((t): t is Terms => t !== null);
  const differing: Record<string, unknown>[] = [];
  let compared = 0;
  offers.forEach((a, i) => {
    const mine = offerTerms(a, bv);
    if (mine === null) return;
    compared += 1;
    let best: [string[], Terms] | null = null;
    for (const t of theirs) {
      const other = TERMS.filter((f) => sameTerm(f, mine[f], t[f]) === false);
      if (best === null || other.length < best[0].length) best = [other, t];
      if (!other.length) break;
    }
    const cut = (t: Terms, fields: readonly string[]) => Object.fromEntries(fields.map((f) => [f, asSent(t[f as keyof Terms])]));
    if (best === null) differing.push({ index: i, fields: [...TERMS], body: cut(mine, TERMS), header: null });
    else if (best[0].length) differing.push({ index: i, fields: best[0], body: cut(mine, best[0]), header: cut(best[1], best[0]) });
  });
  const detail: Record<string, unknown> = { compared, body_x402Version: bv ?? null, header_x402Version: hv ?? null };
  if (differing.length) {
    detail.differing = differing.slice(0, 10);
    const first = differing[0];
    detail.error = `the body's offer ${first.index} states another ${(first.fields as string[]).join(", ")} than any ` +
      "offer of the PAYMENT-REQUIRED header; a client that reads the body is misled";
  }
  if (offers.length < theirs.length) detail.note = `the body lists ${offers.length} of the header's ${theirs.length} offers`;
  return [differing.length === 0, detail];
}

/** The names (never the values) of response headers that look like a payment challenge under another name. */
export function otherChallengeHeaders(headers: Record<string, string>): string[] {
  return Object.keys(headers).filter((k) => k !== "payment-required" && (k.includes("payment") || k.includes("x402"))).sort();
}

/** P14 on the one unpaid request that was sent. null when it does not apply: the caller declared no request (a method
 * that takes a body, and a body that is not empty), or the answer was no 4xx (a 2xx, a 3xx or a 5xx is P1's to judge).
 * A declared request answered 402 passes; one answered with another 4xx fails, as a warning. declared_request in
 * harness.py is the same. */
export function declaredRequest(status: number, method?: string, body?: string): CheckResult | null {
  const m = (method ?? "GET").toUpperCase();
  if (m === "GET" || m === "HEAD" || body === undefined || body === null || !body.trim()) return null;
  if (status !== 402 && !(status >= 400 && status < 500)) return null;
  const detail: Record<string, unknown> = { method: m, http: status };
  if (status !== 402) {
    detail.error = `the declared ${m} request, with the body the caller gave as valid, was answered ${status} where a 402 is ` +
      "due, so a buyer never sees a price";
  }
  return r(P14, status === 402, detail, "warning");
}

/** P15: [the offers graded, those whose name or version is not the token's own]. An offer is graded when it is EVM exact
 * by EIP-3009 (the default method), states name and version as strings (P5 holds that they are there) and names a token
 * of the table. Every other offer is left alone: a permit2 or erc7710 offer is not signed over the token's domain, and a
 * token the table does not hold has no recorded value to hold the offer to. token_domain_findings in harness.py is the
 * same. */
export function tokenDomainFindings(accepts: unknown[]): [number, Record<string, unknown>[]] {
  let graded = 0;
  const wrong: Record<string, unknown>[] = [];
  accepts.forEach((a, i) => {
    if (!obj(a) || a.scheme !== "exact") return;
    const extra = a.extra;
    if (!obj(extra) || (extra.assetTransferMethod ?? "eip3009") !== "eip3009") return;
    const row = domainOf(a.network, a.asset);
    const name = extra.name, version = extra.version;
    if (row === null || typeof name !== "string" || typeof version !== "string") return;
    graded += 1;
    if (name !== row.name || version !== row.version) {
      wrong.push({ index: i, network: row.network, asset: row.asset, offered: { name, version },
        token: { name: row.name, version: row.version }, read_at_block: row.block, read: row.read });
    }
  });
  return [graded, wrong];
}

export function check402(resp: Answer, method = "GET"): CheckResult[] {
  if (resp.status !== 402) {
    const hint = postAloneHint(resp, method), other = paymentServiceHint(resp);
    const ev = { ...p1Evidence(resp), ...(hint ? { hint } : {}), ...(other ? { other_command: other } : {}) };
    return [notAPaidRoute(resp.status, ev)
      ? { check: P1, pass: false, status: "not_applicable", severity: "warning", detail: { ...ev, warning: P1_NOT_A_PAID_ROUTE } }
      : r(P1, false, ev)];
  }
  const out: CheckResult[] = [r(P1, true, { http: resp.status, ...hsts(resp) })];
  // an answer recorded without its time is not graded
  if (typeof resp.ms === "number") out.push(r(P12, resp.ms <= CHALLENGE_MAX_MS, { ms: Math.trunc(resp.ms), limit_ms: CHALLENGE_MAX_MS }, "warning"));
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
  // XC-346: the name the challenge came under, so the seller sees what to rename
  const found = !hv && where === null ? otherChallengeHeaders(resp.headers) : [];
  out.push(r(P2, obj(pr), { found_in: where, error: err, ...(found.length ? { found_instead: found } : {}) }));
  if (hv) {
    const size = Buffer.byteLength(hv, "utf8");
    // XC-346: two more numbers, the limits unchanged: the header's whole line as it travels (some clients limit the
    // line, name included), and all response headers together (some limit the block).
    const line = Buffer.byteLength("PAYMENT-REQUIRED: ", "utf8") + size;
    const block = Object.entries(resp.headers).reduce((n, [k, v]) => n + Buffer.byteLength(k, "utf8") + Buffer.byteLength(String(v), "utf8") + 4, 0);
    out.push(r(P6, size <= HEADER_WARN, { bytes: size, warn_above: HEADER_WARN, error_above: HEADER_ERROR, line_bytes: line,
      all_headers_bytes: block }, size > HEADER_ERROR ? "error" : "warning"));
  }
  if (!obj(pr)) return out;
  if (hv) {
    let beside: unknown = null;
    try { beside = JSON.parse(resp.body || "null"); } catch { beside = null; }
    const [ok11, d11] = bodyAgainstHeader(beside, pr);
    out.push(r(P11, ok11, d11, "warning"));
  }
  const version = pr.x402Version;
  const accepts = pr.accepts;
  const probs: string[] = [];
  if (version !== 1 && version !== 2) probs.push(`x402Version is ${JSON.stringify(version) ?? "None"}, not 1 or 2`);
  if (version === 2 && !(obj(pr.resource) && typeof pr.resource.url === "string")) probs.push("resource.url missing (V2 ResourceInfo)");
  if (version === 2 && where !== "PAYMENT-REQUIRED header") probs.push("V2 carries PaymentRequired in the PAYMENT-REQUIRED header");
  const hasAccepts = Array.isArray(accepts) && accepts.length > 0;
  if (!hasAccepts) probs.push("accepts[] missing or empty");
  const placeholder = placeholderWarning(pr, version);
  out.push(r(P3, probs.length === 0, { x402Version: version ?? null, problems: probs,
    ...(placeholder ? { warnings: [{ severity: "warning", warning: placeholder }] } : {}) }));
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
    return [w, payToWarning(a), secondPriceWarning(a, version)].filter((x) => x !== null).map((warning) => ({ index: i, network: a.network ?? null, severity: "warning", warning }));
  });
  if (warns.length) p4.warnings = warns.slice(0, 10);
  out.push(r(P4, bad.length === 0, p4));
  const xb = (accepts as unknown[]).flatMap((a, i) => {
    if (!obj(a)) return [];
    const pp = extraProblems(a);
    return pp.length ? [{ index: i, network: a.network ?? null, problems: pp }] : [];
  });
  // XC-447: a line of its own at warning severity: it fails nothing
  const unpaid = (accepts as any[]).flatMap((a, i) => (p5HasARule(a) && obj(a.extra) && a.extra.feePayer === SYSTEM_PROGRAM
    ? [{ index: i, network: a.network ?? null, severity: "warning", warning: NO_FEE_PAYER }] : []));
  out.push(r(P5, xb.length === 0, { problems: xb.slice(0, 10),
    graded: (accepts as unknown[]).flatMap((a, i) => (p5HasARule(a) ? [i] : [])),
    ...(unpaid.length ? { warnings: unpaid.slice(0, 10) } : {}) }));
  const [graded, wrong] = tokenDomainFindings(accepts);
  if (graded) {   // XC-353: an offer for a token the table does not hold is not graded, so no P15 line is written for it
    const p15: Record<string, unknown> = { graded, problems: wrong.slice(0, 10) };
    if (wrong.length) {
      const w = wrong[0] as any;
      const q = quoted;
      p15.error = `offer ${w.index} states the EIP-712 domain ${q(w.offered.name)} version ${q(w.offered.version)}; ` +
        `the token contract ${w.asset} on ${w.network} signs under ${q(w.token.name)} version ${q(w.token.version)}, ` +
        "so every payment for it is refused";
    }
    out.push(r(P15, wrong.length === 0, p15));
  }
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
  out.push(...bazaarLint(pr));   // P13 (XC-347), when the 402 carries the bazaar extension
  return out;
}

/** One unpaid GET. Redirects are followed, as the Python CLI does. */
export async function fetch402(url: string, opts: { timeoutMs?: number; via?: Via; fetch?: typeof fetch; operatorPermission?: string } & RouteRequest = {}):
    Promise<Answer> {
  // The method and JSON body of a route paid on POST only (XC-145); GET with no body by default.
  refuseRoute(url, opts);   // another method off loopback needs the operator's written permission
  const t0 = Date.now();
  let res: Response, came: number | undefined, buf: Buffer;
  const headers: Record<string, string> = {};
  try {
    res = await (opts.fetch ?? fetchNoFollow)(url, { ...routeInit(opts, { accept: "application/json", "user-agent": userAgent(opts.via) }),
      signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
    came = res.status;
    res.headers.forEach((v, k) => { headers[k.toLowerCase()] = v; });
    buf = Buffer.from(await res.arrayBuffer()).subarray(0, MAX_BYTES);
  } catch (e) {
    // XC-431: how long was waited, without a pause of our own, and whether a status had come before it broke
    if (e && typeof e === "object") waits.set(e, { ms: Date.now() - (leftAt(e) ?? t0), came });
    throw e;
  }
  // ms (XC-346): from the request to the last byte of the answer, as harness.py fetch_402 times it; P12 grades it. The pause
  // of a paced fetch is not in it (XC-426)
  return { status: res.status, headers, body: buf.toString("utf8"), url, ms: Date.now() - (leftAt(res) ?? t0) };
}

const waits = new WeakMap<object, { ms: number; came?: number }>();

/** Why there was no answer, or undefined when there was one (XC-431, as no_answer in harness.py). The line is the HTTP status: a
 * request that brought any status was answered, and so was one whose answer could not be read. */
export function noAnswerOf(e: unknown, timeoutMs = 15_000): string | undefined {
  if ((e && typeof e === "object" && waits.get(e)?.came !== undefined) || headersTooLarge(e)) return undefined;
  const codes: string[] = [], names: string[] = [];
  for (let x: any = e, depth = 0; x && depth < 4; x = x.cause ?? x.errors?.[0], depth++) {
    if (typeof x.code === "string") codes.push(x.code);
    if (typeof x.name === "string") names.push(x.name);
    if (x.message === "bad port") return "Node opens no connection to this port, so nothing was sent";   // fetch's own list of ports
  }
  const has = (...known: string[]) => codes.some((c) => known.includes(c));
  if (names.includes("TimeoutError") || has("ETIMEDOUT", "UND_ERR_CONNECT_TIMEOUT", "UND_ERR_HEADERS_TIMEOUT")) return `no answer in ${timeoutMs / 1000} s`;
  if (has("ENOTFOUND", "EAI_AGAIN", "EAI_FAIL", "EAI_NODATA")) return "the name does not resolve";
  if (has("ECONNREFUSED")) return "the connection was refused";
  if (has("ECONNRESET", "ECONNABORTED", "EPIPE", "UND_ERR_SOCKET")) return "the connection was closed before an answer";
  if (codes.some((c) => /^(?:ERR_TLS_|ERR_SSL_|EPROTO$|CERT_|UNABLE_TO_|DEPTH_ZERO_|SELF_SIGNED_|HOSTNAME_MISMATCH)/.test(c))) return "the TLS connection failed";
  if (has("EHOSTUNREACH", "ENETUNREACH", "EHOSTDOWN", "ENETDOWN", "EADDRNOTAVAIL")) return "the address could not be reached";
  return undefined;
}

/** The PaymentRequired of a 402 answer, the header first and then a V1 body; undefined when there is none to read. */
export function requiredOf(answer: Answer): unknown {
  try {
    const h = answer.headers["payment-required"], pr: any = h ? decodeHeader(h.trim()) : JSON.parse(answer.body);
    return pr && typeof pr === "object" && !Array.isArray(pr) && (h || pr.x402Version === 1) ? pr : undefined;
  } catch { return undefined; }
}

/** P1-P7 against a URL: one unpaid request (GET, or the method and body given for a route paid on POST only), never
 * a payment. Each result names the method when it is not GET (XC-145). */
export async function checkPaymentRequired(url: string,
    opts: { timeoutMs?: number; via?: Via; fetch?: typeof fetch; operatorPermission?: string } & RouteRequest = {}): Promise<Report> {
  const via = opts.via ?? "library";
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  try {
    const answer = await fetch402(url, opts);
    const p14 = declaredRequest(answer.status, opts.method, opts.body);
    return makeReport("resource-402", url, tagMethod([...check402(answer, opts.method), ...(p14 ? [p14] : [])] as any, opts) as any, via, undefined,
      { required: answer.status === 402 ? requiredOf(answer) : undefined });
  } catch (e) {
    return makeReport("resource-402", url, unreadable(e, opts.timeoutMs), via);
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
 * error line names: one failed P6, and no failed P1, since nothing says that the route did not answer 402. No answer at
 * all is not graded: P1 says so, and is no pass (XC-431). Any other failure is a failed P1 with the error's text, as before. */
export function unreadable(e: unknown, timeoutMs?: number): CheckResult[] {
  if (headersTooLarge(e)) {
    return [r(P6, false, { bytes: null, warn_above: HEADER_WARN, error_above: HEADER_ERROR,
      error: "the response headers are larger than Node reads (16 KB in all), so a Node client cannot read this answer; "
        + "the size of PAYMENT-REQUIRED itself could not be measured" })];
  }
  const error = String(e instanceof Error ? e.message : e).slice(0, 200), why = noAnswerOf(e, timeoutMs);
  const waited = e && typeof e === "object" ? waits.get(e) : undefined;
  // a status came and the rest could not be read: the status is told (the hosted run is charged by it, XC-432)
  if (why === undefined) return [r(P1, false, { error, ...(waited?.came !== undefined ? { http: waited.came } : {}) })];
  return [{ ...r(P1, false, { error, not_graded: why, waited_s: waited ? Math.round(waited.ms / 100) / 10 : null }), status: "unsupported" }];
}
