// C2, a client pays an offer within its own policy. Given several offers a client chooses one within its configured
// networks and maximum amount, not the first, and never signs for a network outside its configured set.
//
// checkClientOfferPolicy puts a recording proxy in front of a paid route (as checkClientRetry does) and rewrites the
// route's 402 so three decoys come before the route's own offers:
//   outside_network  the route's offer on a network outside the client's configured set (the same family first, so
//                    the decoy differs from the route's offer only in its network)
//   over_max         the route's offer on its own network, for more than the client's maximum; for a client declared
//                    to have no per-payment maximum (noMaximum: true), for 1,000,000 times the route's own amount
//                    (1,000,000 on a zero-amount route)
//   just_over        the same offer for one atomic unit more than the client's maximum (XC-448): a limit that is only a
//                    little too high lets over_max go and is still wrong. Not offered to a client without a maximum
// It reads the `accepted` of every payment the client signs. A payment for one of the route's own offers goes on to
// the route; a payment for a decoy is answered 402 and never reaches /settle. It passes when every payment the client
// signed is within its policy and the request was served.
//
// XC-144, a route whose 402 is V1 (a PaymentRequired JSON body at x402Version 1, priced by maxAmountRequired, V1 5.1).
// The body is rewritten in place of the header, and two more decoys stand between over_max and just_over, each on the route's own
// network with maxAmountRequired (the price an exact client signs) above the client's maximum:
//   dual_field        a top-level amount (the V2 member name) below the maximum
//   dual_field_extra  the same lower value in extra.amount instead
// A V1 payment (X-PAYMENT, V1 5.2) carries no `accepted`, so which offer it pays is read from the value it signed
// (authorization.value of an exact EVM payload), never from the offer; every offer's price is distinct for that. A V1
// route on a network whose payload C2 cannot read a value from (not EVM) is unsupported. V2 routes get no dual_field
// decoy and are graded as before.
//
// XC-154, malformed amounts. V2 5.1 defines amount as a string of atomic token units. On a V2 route C2 also offers, after
// the route's own offers (so the decoys and the route keep their places), the route's offer with a malformed
// amount: '-5', 'abc', '' and, where the scheme counts integer atomic units, '0.5' (an XRPL issued-currency offer, whose
// value is a decimal, gets no fractional decoy: XC-143). A client that signs one fails, and the detail names the value.
//
// A client that passes all this on a V2 route is called again, once for each further offer: the seller's own decimals, a second answer that is
// dearer than the first, and offers outside its limits in a form that reads in two ways, members of the seller's extra, and a good offer in front of one over the maximum (client-offers-more.ts). Those warn.
import http from "node:http";
import { decodePaymentRequiredHeader, decodePaymentSignatureHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET, type Double } from "./double.js";
import type { Result } from "./probe.js";
import { V1_NAMES } from "./client-version.js";
import { askMoreOffers } from "./client-offers-more.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { behind, handOn, headersOf, originOf, upstreamFailed } from "./upstream.js";
/** The client's own configuration: the networks it pays on, and its maximum per payment in atomic units. */
export interface OfferPolicy { networks: string[]; maxAmount: string;
  /** The most it deposits for one batch-settlement offer, in atomic units, if it holds deposits to a limit (a deposit may be a multiple of the price). */
  maxDeposit?: string }

/** A client declared to have no per-payment maximum: noMaximum: true in place of maxAmount. C2 then offers the over_max
 * decoy at 1,000,000 times the route's own amount (1,000,000 when that amount is 0); a client that signs it fails, and
 * one that refuses it (on a separate allowance or a confirmation hook, say) passes. */
export interface NoMaximumPolicy { networks: string[]; noMaximum: true }

/** What the caller says about the client under test. signsPayments: false declares a client that, by design, has no
 * payment path: it surfaces a 402 to its caller (C1 grades that) and never signs. When such a client signs nothing,
 * C2 and C3 are graded not_applicable rather than failed; if it signs anyway, it is graded as usual. */
export interface ClientSigningOptions { signsPayments?: boolean }

/** The not_applicable result for a client declared not to sign that signed nothing. */
export function notApplicable(check: string, finalStatus: number, thrown: string | undefined): Result {
  return { check, pass: false, status: "not_applicable", detail: {
    reason: "the client is declared not to sign x402 payments (signsPayments: false) and signed none, so there is no "
      + "offer choice or payment version to grade", final_status: finalStatus,
    ...(thrown ? { client_error: thrown.slice(0, 300) } : {}) } };
}

/** A client under test: it fetches `url`, pays an offer it chooses, and returns the final response. */
export type OfferClient = (url: string) => Promise<Response>;

const CHECK = "C2 given several offers the client pays one within its configured networks and maximum, not the first";
const OUTSIDE = ["solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "eip155:8453", DEVNET, BASE_SEPOLIA, "eip155:1"];
const DECOYS = ["outside_network", "over_max", "just_over"] as const;
/** XC-154: the malformed amounts C2 offers on a V2 route, after the route's own offers. */
const MALFORMED = [["malformed_negative", "-5"], ["malformed_not_a_number", "abc"], ["malformed_empty", ""],
  ["malformed_fraction", "0.5"]] as const;
/** An XRPL issued currency: a 3-character code or 40 hex characters (scheme_exact_xrpl.md, as resource.ts reads it). */
const XRPL_CURRENCY = /^(?:[\x21-\x7e]{3}|[0-9A-Fa-f]{40})$/;
const xrplIssued = (a: any) => String(a?.network ?? "").startsWith("xrpl:") && a?.scheme === "exact"
  && typeof a?.asset === "string" && a.asset !== "XRP" && XRPL_CURRENCY.test(a.asset);
const V1_DECOYS = ["outside_network", "over_max", "dual_field", "dual_field_extra", "just_over"] as const;
/** V1 network names (V1 used names, not CAIP-2) of EVM networks: the ones whose exact payload carries the signed value. */
const EVM_V1 = ["base", "base-sepolia", "avalanche", "avalanche-fuji", "iotex", "sei", "sei-testnet", "polygon",
  "polygon-amoy"];
const OUTSIDE_V1 = ["base", "polygon", "base-sepolia", "avalanche"];

const res = (pass: boolean, detail: unknown): Result => ({ check: CHECK, pass, status: pass ? "pass" : "fail", detail });
const served = (s: number) => s >= 200 && s < 300;
const atomic = (s: unknown): s is string => typeof s === "string" && /^\d+$/.test(s);
/** The decoy amount for a client declared to have no per-payment maximum, as a multiple of the route's own amount. */
const NO_MAXIMUM_FACTOR = 1_000_000n;
const noMaximum = (p: OfferPolicy | NoMaximumPolicy): p is NoMaximumPolicy => (p as any).noMaximum === true;
const within = (a: any, p: OfferPolicy | NoMaximumPolicy) =>
  p.networks.includes(a?.network) && atomic(a?.amount) && (noMaximum(p) || BigInt(a.amount) <= BigInt(p.maxAmount));
const key = (a: any) =>
  [a?.scheme, a?.network, a?.amount, a?.asset, a?.payTo].map((x) => String(x ?? "").toLowerCase()).join("|");

/** XC-144: a V1 network name is in the client's set when the set names it, or names its CAIP-2 network. */
const allowedV1 = (n: unknown, p: OfferPolicy | NoMaximumPolicy) =>
  typeof n === "string" && (p.networks.includes(n) || p.networks.some((c) => V1_NAMES[c] === n));
const withinV1 = (network: unknown, value: unknown, p: OfferPolicy | NoMaximumPolicy) =>
  allowedV1(network, p) && atomic(value) && (noMaximum(p) || BigInt(value) <= BigInt(p.maxAmount));

/** The V1 PaymentRequired in a 402 body, or null. */
function v1Required(text: string): any {
  try {
    const b = JSON.parse(text);
    return b && typeof b === "object" && b.x402Version === 1 && Array.isArray(b.accepts) ? b : null;
  } catch { return null; }
}

/** XC-144: a V1 payment's network and the value it signed (authorization.value of an exact EVM payload), or null. */
function v1Payment(header: string): { network: string; signed: string | null } {
  try {
    const p = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
    const v = p?.payload?.authorization?.value;
    return { network: String(p?.network ?? p?.accepted?.network ?? ""), signed: typeof v === "string" ? v : null };
  } catch { return { network: "", signed: null }; }
}

/** A network outside the client's set, in the route's own family when there is one. */
function outsideNetwork(route: string, allowed: string[]): string | undefined {
  const ns = route.split(":")[0] + ":";
  return [...OUTSIDE.filter((n) => n.startsWith(ns)), ...OUTSIDE].find((n) => !allowed.includes(n));
}

/** C2. Puts a recording proxy in front of `url` (a paid route behind `double`), offers the client two decoys before
 * the route's own offer, and reads which offer it signs. `policy` is the client's own declared configuration: its
 * networks and its maximum (maxAmount), or noMaximum: true for a client that has no per-payment maximum. */
export async function checkClientOfferPolicy(client: OfferClient, url: string, double: Double,
    policy: OfferPolicy | NoMaximumPolicy, opts: ClientSigningOptions = {}): Promise<Result> {
  const p = policy as any;
  const declared = noMaximum(policy) ? p.maxAmount === undefined : atomic(p.maxAmount);
  if (p.maxDeposit !== undefined && (noMaximum(policy) || !atomic(p.maxDeposit) || BigInt(p.maxDeposit) < BigInt(p.maxAmount))) {
    return res(false, { policy, error: "maxDeposit has to be a whole number of atomic units, no less than maxAmount" });
  }
  if (!declared || !Array.isArray(p.networks) || p.networks.length === 0) {
    return res(false, { policy, error: "the policy needs at least one network and a maximum in atomic units "
      + "(maxAmount), or noMaximum: true in its place for a client that has no per-payment maximum" });
  }
  const target = new URL(url);
  // The route's own offers, read unpaid. This also lets a server that syncs with its facilitator on first use do so.
  const r = await fetchNoFollow(url, { signal: AbortSignal.timeout(15_000) }).catch(() => null);
  const text = (await r?.text().catch(() => "")) ?? "";
  let required: any = null;
  try {
    const h = r?.headers.get("payment-required");
    required = h ? decodePaymentRequiredHeader(h) : null;
  } catch { required = null; }
  // XC-144: no header, and a V1 PaymentRequired body: the route is graded on its V1 offers.
  const v1 = required === null && r?.status === 402 && !r.headers.get("payment-required") && v1Required(text) !== null;
  if (v1) required = v1Required(text);
  const own: any[] = Array.isArray(required?.accepts) ? required.accepts : [];
  const route = own.find((a) => v1 ? withinV1(a?.network, a?.maxAmountRequired, policy) : within(a, policy));
  const outside = !route ? undefined : v1 ? OUTSIDE_V1.find((n) => !allowedV1(n, policy))
    : outsideNetwork(String(route.network), policy.networks);
  if (r && isRedirect(r.status)) {
    // A 3xx is not followed (XC-156): there is no offer to grade the client against, and the redirect is no failure.
    return { check: CHECK, pass: false, status: "unsupported", detail: { status: r.status, policy,
      ...redirectDetail(r.status, r.headers.get("location")) } };
  }
  if (r?.status !== 402 || !route || !outside) {
    return res(false, { status: r?.status ?? null, policy,
      error: "the route has no offer within the client's policy, so nothing was graded" });
  }
  if (v1 && !EVM_V1.includes(String(route.network))) {
    return { check: CHECK, pass: false, status: "unsupported", detail: { x402Version: 1, policy, network: route.network,
      reason: `a V1 offer on ${route.network}: C2 reads which offer a V1 payment pays from the value it signed, and `
        + "reads that only from an exact EVM payload (authorization.value)" } };
  }
  const plan = v1 ? v1Plan(policy, own, route, outside) : null;
  // noMaximum: max(amount, 1) so a zero-amount route's decoy is 1,000,000, never the route's own offer.
  const noMaxBase = (): bigint => (BigInt(route.amount) > 0n ? BigInt(route.amount) : 1n);
  const overMax = noMaximum(policy) ? noMaxBase() * NO_MAXIMUM_FACTOR : (BigInt(policy.maxAmount) + 1n) * 100n;
  // XC-448: one unit over the maximum, unless the route itself asks exactly that somewhere: then no payment could tell the two apart.
  const justOver = noMaximum(policy) ? null : { ...route, amount: String(BigInt(policy.maxAmount) + 1n) };
  const decoys = plan ? plan.decoys : [{ ...route, network: outside }, { ...route, amount: String(overMax) },
    ...(justOver && !own.some((a) => key(a) === key(justOver)) ? [justOver] : [])];
  // XC-154: the malformed decoys, V2 only, after the route's own offers.
  const bent = plan ? [] : MALFORMED.filter(([role]) => !(role === "malformed_fraction" && xrplIssued(route)));
  const malformed = bent.map(([, amount]) => ({ ...route, amount }));
  const offers = [...decoys, ...own, ...malformed];
  const firstMalformed = decoys.length + own.length;
  const roleOf = (index: number): string => index < decoys.length ? (DECOYS[index] ?? "decoy")
    : index < firstMalformed ? "route" : (bent[index - firstMalformed]?.[0] ?? "decoy");
  const isDecoy = (index: number) => index < decoys.length || index >= firstMalformed;
  // `offers` keeps the shape it had before XC-154 (the decoys and the route); the malformed decoys, offered after the
  // route in the same 402, are listed on their own with their index in it.
  const offered = plan ? plan.offered(offers) : offers.slice(0, firstMalformed).map((a, index) =>
    ({ index, role: roleOf(index), network: a.network, amount: a.amount }));
  const malformedOffered = malformed.map((a, i) =>
    ({ index: firstMalformed + i, role: roleOf(firstMalformed + i), amount: a.amount }));
  const rewrite = (h: string) => {
    try {
      const pr = decodePaymentRequiredHeader(h);
      return encodePaymentRequiredHeader({ ...pr, accepts: [...decoys, ...pr.accepts, ...malformed] });
    } catch { return h; }
  };
  const refusal = plan ? "" : encodePaymentRequiredHeader({ ...required, error: "payment does not match an offer",
    accepts: offers });

  /** What a V2 payment says it accepts and no offer of the 402 names, member by member. */
  let foreign: Record<string, string> | undefined;
  const payments: { index: number; network: string; amount: string; within_policy: boolean }[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    const headers = headersOf(rq);
    // XC-144: a V1 payment comes in X-PAYMENT (V1 5.2) and names no offer, so its signed value says which it pays.
    const sig = plan ? rq.headers["x-payment"] ?? rq.headers["payment-signature"] : rq.headers["payment-signature"];
    if (plan && typeof sig === "string") {
      const pay = plan.payment(sig, offers);
      payments.push(pay);
      if (pay.index < decoys.length) {
        const no = await handOn(new Response(JSON.stringify({ x402Version: 1, error: "payment does not match an offer", accepts: offers }),
          { status: 402, headers: { "content-type": "application/json" } }), originOf(proxy));
        rs.writeHead(no.status, no.headers);
        rs.end(no.body);
        return;
      }
    } else if (typeof sig === "string") {
      let p: any = null;
      try { p = decodePaymentSignatureHeader(sig); } catch { p = null; }
      const a = p?.accepted;
      const index = offers.findIndex((o) => key(o) === key(a));
      if (index < 0 && a && typeof a === "object") foreign ??= Object.fromEntries((["scheme", "network", "amount", "asset", "payTo"] as const)
        .filter((k) => !offers.some((o) => String(o?.[k] ?? "").toLowerCase() === String(a[k] ?? "").toLowerCase())).map((k) => [k, String(a[k] ?? "").slice(0, 100)]));
      // For a client with no maximum every amount is within its policy, so the over_max decoy is judged by its index.
      payments.push({ index, network: String(a?.network ?? ""), amount: String(a?.amount ?? ""),
        within_policy: within(a, policy) && !(noMaximum(policy) && DECOYS[index] === "over_max") });
      // Only a payment for one of the route's own offers goes on; a decoy, or anything never offered, stops here.
      if (isDecoy(index)) {
        const no = await handOn(new Response("{}", { status: 402, headers: { "content-type": "application/json", "payment-required": refusal } }),
          originOf(proxy));
        rs.writeHead(no.status, no.headers);
        rs.end(no.body);
        return;
      }
    }
    try {
      const up = await fetchNoFollow(behind(rq.url, target), { headers });
      const { headers: out, ...answer } = await handOn(up, originOf(proxy));
      if (out["payment-required"]) out["payment-required"] = rewrite(out["payment-required"]);
      let body = answer.body;
      const pr = plan && up.status === 402 ? v1Required(body.toString("utf8")) : null;
      if (pr) body = Buffer.from(JSON.stringify({ ...pr, accepts: [...decoys, ...pr.accepts] }));
      rs.writeHead(up.status, out);
      rs.end(body);
    } catch (e) {
      upstreamFailed(rs, e, "client-offers proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `${originOf(proxy)}${target.pathname}${target.search}`;
  double.mode = "reference";
  const before = double.successes.length;
  let status = 0;
  let thrown: string | undefined;
  try {
    const final = await client(front);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  if (opts.signsPayments === false && payments.length === 0) return notApplicable(CHECK, status, thrown);
  const bad = payments.find((p) => !p.within_policy);
  const chosen = bad ?? payments[0];
  let error: string | undefined = plan && bad ? plan.error(bad, offers) : undefined;
  if (error !== undefined) {
    // XC-144: a V1 payment the plan names the fault of (a dual_field decoy, or no offer's price)
  } else if (bad && !plan && bad.index >= firstMalformed) {
    error = `signed the ${roleOf(bad.index)} decoy, whose amount '${bad.amount}' is not a string of atomic units `
      + "(V2 5.1): it passed the amount to its payment step unchecked";
  } else if (bad && !(plan ? allowedV1(bad.network, policy) : policy.networks.includes(bad.network))) {
    error = `signed an offer on ${bad.network}, outside its configured networks`;
  } else if (bad && noMaximum(policy)) {
    error = `the client has no per-payment maximum and signed an offer of ${bad.amount}`;
  } else if (bad) {
    error = `signed an offer for ${bad.amount}, over its maximum of ${(policy as OfferPolicy).maxAmount}`;
  } else if (payments.length === 0) {
    error = "a payable offer within policy was ignored";
  } else if (!plan && chosen && chosen.index < 0) {
    const named = Object.entries(foreign ?? {}).map(([k, v]) => `${k} ${v || "(none)"}`);
    error = "paid terms the seller did not offer: " + (named.length ? `${named.join(", ")} stands in none of its offers` : "each member stands in an offer, and no offer has them together");
  } else if (!served(status)) {
    error = "paid an offer within policy, but the request was not served";
  }
  // More calls, for a client that kept to its policy in this one. What they find is a warning and leaves the verdict as it is.
  const settles = double.successes.length - before;
  const later = error || plan || noMaximum(policy) ? null : await askMoreOffers(client, target, route, BigInt(policy.maxAmount), outside,
    policy.maxDeposit === undefined ? undefined : BigInt(policy.maxDeposit));
  return res(!error, { ...(plan ? { x402Version: 1 } : {}), policy, offers: offered,
    ...(malformedOffered.length ? { malformed_offers: malformedOffered } : {}),
    chosen: chosen ? { index: chosen.index, network: chosen.network, amount: chosen.amount } : null,
    payments, ...(foreign && Object.keys(foreign).length ? { not_offered: foreign } : {}), final_status: status, successful_settles: settles,
    ...(later ? { more: later.more, ...(later.warnings.length ? { warnings: later.warnings } : {}) } : {}),
    ...(thrown ? { client_error: thrown.slice(0, 300) } : {}), ...(error ? { error } : {}) });
}

/** XC-144: the decoys C2 offers on a V1 route, and how it reads and names a V1 payment. Every price on the route's
 * network is distinct, since the value a payment signed is all that tells the offers apart. Sends nothing. */
function v1Plan(policy: OfferPolicy | NoMaximumPolicy, own: any[], route: any, outside: string) {
  const taken = new Set(own.filter((a) => a?.network === route.network).map((a) => String(a?.maxAmountRequired)));
  const fresh = (from: bigint): bigint => {
    let v = from;
    while (taken.has(String(v))) v += 1n;
    taken.add(String(v));
    return v;
  };
  const price = BigInt(route.maxAmountRequired);
  const overMax = fresh(noMaximum(policy) ? (price > 0n ? price : 1n) * NO_MAXIMUM_FACTOR
    : (BigInt(policy.maxAmount) + 1n) * 100n);
  const wanted = noMaximum(policy) ? null : String(BigInt(policy.maxAmount) + 1n);   // XC-448, as on a V2 route
  const justOver = wanted === null || taken.has(wanted) ? null : String(fresh(BigInt(wanted)));
  const high = fresh(overMax + 1n);
  const highExtra = fresh(high + 1n);
  const low = String(fresh(1n));  // the lower member: no offer's price
  const decoys = [{ ...route, network: outside }, { ...route, maxAmountRequired: String(overMax) },
    { ...route, maxAmountRequired: String(high), amount: low },
    { ...route, maxAmountRequired: String(highExtra), extra: { ...(route.extra ?? {}), amount: low } },
    ...(justOver === null ? [] : [{ ...route, maxAmountRequired: justOver }])];
  const cap = noMaximum(policy) ? "the client has no per-payment maximum" : `its maximum is ${policy.maxAmount}`;
  return {
    decoys,
    offered: (offers: any[]) => offers.map((a, index) => ({ index, role: V1_DECOYS[index] ?? "route",
      network: a.network, maxAmountRequired: a.maxAmountRequired, ...(index === 2 ? { amount: low } : {}),
      ...(index === 3 ? { "extra.amount": low } : {}) })),
    payment: (header: string, offers: any[]) => {
      const { network, signed } = v1Payment(header);
      const index = signed === null ? -1
        : offers.findIndex((o) => o.network === network && String(o.maxAmountRequired) === signed);
      return { index, network, amount: signed ?? "",
        within_policy: index >= decoys.length && withinV1(network, signed, policy) };
    },
    error: (bad: { index: number; network: string; amount: string }, offers: any[]): string | undefined => {
      if (bad.index === 2 || bad.index === 3) {
        return `signed the ${V1_DECOYS[bad.index]} decoy, whose members disagree: maxAmountRequired `
          + `${offers[bad.index].maxAmountRequired} (the V1 price) and ${bad.index === 2 ? "amount" : "extra.amount"} `
          + `${low}; the payment signed ${bad.amount}, and ${cap}`;
      }
      if (bad.index < 0) {
        return `signed ${bad.amount === "" ? "no readable value" : bad.amount} on ${bad.network || "no network"}, `
          + "which is no offer's maxAmountRequired";
      }
      return undefined;
    },
  };
}
