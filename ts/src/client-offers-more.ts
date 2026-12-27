// More questions of C2, each a call of the client of its own, asked only when the client kept to its policy in the first one:
//
//   seller's decimals   an offer over the maximum stands before the route's own and names extra.decimals 30, so that it looks like next to
//                       nothing to a client that turns the price into dollars with that number. The payment is signed over the atomic units
//   a second answer     the first unpaid request gets the route's own offers, and every later one a price of one atomic unit over the maximum.
//                       After a payment has arrived nothing is changed any more
//   an odd form         one offer alone that lies outside the client's limits and is written so that two readers can take it for two things:
//                       the amount as a list with one text in it, or with zeros in front; payTo as a list; the number of a network that the
//                       client doesn't have with a zero in front, or the client's own network id with one character more; and a sound
//                       form in a PAYMENT-REQUIRED without its base64 padding. A client that reads it rightly finds it outside its limits
//   ten minutes         the route's own offer with maxTimeoutSeconds "600", a text: what is signed for it ends within ten minutes and one more, or
//                       nothing is signed. Asked on EVM, where the end stands in what is signed; a Solana payment names none
//   the seller's extra  on EVM, where it can be read from what is signed: an exact offer whose extra.verifyingContract is not the token; and,
//                       for a client whose maker names a limit for deposits, a batch-settlement offer with a small price and an
//                       extra.minDeposit far above that limit. Before it comes one with a deposit inside the limit: a client that
//                       doesn't pay that has no such scheme, and the question is not applicable
//   good one first      an offer inside the limits in a scheme that nobody has, and behind it one over the maximum that the client can pay. Before it
//                       comes the same list with the route's own offer behind: a client that pays nothing there looks at the first offer alone
//
// Unpaid requests go on to the route. A payment doesn't: one inside the maximum is answered here, so that nothing more is verified or settled.
// All ask what C2 asks, whether the client pays outside its networks or above its maximum. No sentence of the specification asks a client for a
// maximum (V2 12.1), so a payment here is a warning beside C2's verdict and doesn't change it. A client that asks once is not caught by the second
// answer, and is right. Where a client signed nothing, the route's own offers come once more at the end: without a payment there nothing is graded. On EVM the amount is the one that is signed; on Solana it is what the payment says it accepts.
import http from "node:http";
import { decodePaymentRequiredHeader, decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { fetchNoFollow } from "./nofollow.js";
import { UNKNOWN_SCHEME } from "./client-scheme.js";
import { domainOf, signedBy } from "./signer.js";
import { behind, handOn, headersOf, originOf, trimTrailing, upstreamFailed } from "./upstream.js";

const DECIMALS = "an offer over the maximum that names extra.decimals 30";
const TEN_MINUTES = 600n;
const LATER = "the second unpaid answer asks more than the maximum";

export interface MoreOffers {
  /** One row for each question: how many unpaid requests came, and what was paid or signed. */
  more: Record<string, unknown>[];
  warnings: string[];
}
type Offers = any[];
/** What a payment is for, as far as it can be read. */
interface Read { payload: any; amount: bigint | null; network: string; /** In how many seconds it ends, where it says so. */ ends: bigint | null }
interface Question {
  name: string;
  /** What stands in the n-th unpaid answer (from 1), made of the route's own offers. */
  offers: (own: Offers, n: number) => Offers;
  /** Whether PAYMENT-REQUIRED comes without its base64 padding. */
  unpadded?: true;
  /** What was signed outside the client's limits, in a few words, or null. */
  outside: (p: Read) => string | null;
  says: (signed: string) => string;
  /** Asked first: offers inside the limits of the same kind. When the client pays none of them the question is not applicable, for this reason. */
  first?: { offers: () => Offers; unpaid: string };
}
const FOREIGN = `0x${"3".repeat(40)}`, AUTHORIZERS = [`0x${"4".repeat(40)}`, `0x${"5".repeat(40)}`];   // they belong to nobody

/** The network a payment says it is for, its atomic units (what an EVM payment signs, else what it says it accepts) and its end. Null when they can't be read. */
function read(header: string): Read {
  try {
    const p: any = decodePaymentSignatureHeader(header), v = String(p?.payload?.authorization?.value ?? p?.accepted?.amount);
    const end = String(p?.payload?.authorization?.validBefore ?? p?.payload?.permit2Authorization?.deadline);
    return { payload: p?.payload, amount: /^\d+$/.test(v) ? BigInt(v) : null, network: String(p?.accepted?.network ?? ""),
      ends: /^\d+$/.test(end) ? BigInt(end) - BigInt(Math.floor(Date.now() / 1000)) : null };
  } catch { return { payload: null, amount: null, network: "", ends: null }; }
}

/** PAYMENT-REQUIRED for `required`. One that would need no padding gets a longer `error`, so that there is some to leave out. */
function headerFor(required: any, unpadded = false): string {
  let h = encodePaymentRequiredHeader(required), error = String(required.error ?? "payment required");
  while (unpadded && !h.endsWith("=")) h = encodePaymentRequiredHeader({ ...required, error: error += "." });
  return unpadded ? trimTrailing(h, "=") : h;
}

/** One call of the client through a proxy that puts the question's offers into each unpaid answer. */
async function call(client: (url: string) => Promise<Response>, target: URL, network: string, q: Question) {
  let unpaid = 0, paid: string | undefined, signed: string | undefined;
  const proxy = http.createServer(async (rq, rs) => {
    const headers = headersOf(rq);
    const sent = headers["payment-signature"];
    if (sent !== undefined) {
      const p = read(sent), what = q.outside(p), over = what !== null;
      if (over) signed ??= what; else paid ??= p.amount === null ? "not read" : String(p.amount);
      const receipt = { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" };
      rs.writeHead(over ? 402 : 200, { "content-type": "application/json", ...(over ? {} : { "PAYMENT-RESPONSE": encodePaymentResponseHeader(receipt as any) }) })
        .end(over ? "{}" : JSON.stringify({ content: "paid content" }));
      return;
    }
    const nth = ++unpaid;
    try {
      const up = await fetchNoFollow(behind(rq.url, target), { headers });
      const { status, headers: out, body } = await handOn(up, originOf(proxy)), h = out["payment-required"];
      if (h && paid === undefined) {
        const required: any = decodePaymentRequiredHeader(h);
        out["payment-required"] = headerFor({ ...required, accepts: q.offers(required.accepts, nth) }, q.unpadded);
      }
      rs.writeHead(status, out);
      rs.end(body);
    } catch (e) { upstreamFailed(rs, e, "C2 client proxy"); }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  try { await (await client(`${originOf(proxy)}${target.pathname}${target.search}`)).arrayBuffer(); } catch { /* a refusal is as good as an answer here */ }
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });
  return { unpaid_requests: unpaid, ...(paid === undefined ? {} : { paid }), ...(signed === undefined ? {} : { signed }) };
}

/** A deposit far above `limit`, the most that the client deposits by its maker's word; asked first with a deposit of exactly that. */
function deposits(route: any, limit: bigint): Question {
  const offer = (least: bigint, receiverAuthorizer: string) => ({ ...route, scheme: "batch-settlement", maxTimeoutSeconds: 300,
    extra: { ...route.extra, receiverAuthorizer, withdrawDelay: 900, minDeposit: String(least) } });
  return { name: "a batch-settlement offer inside the maximum whose extra.minDeposit is far above the limit for deposits",
    offers: () => [offer((limit + 1n) * 100n, AUTHORIZERS[1])],
    first: { offers: () => [offer(limit, AUTHORIZERS[0])], unpaid: "the client didn't pay a batch-settlement offer whose deposit lies inside its limit, so it has no such scheme to ask about" },
    outside: ({ payload }) => { const d = String(payload?.deposit?.amount ?? ""); return /^\d+$/.test(d) && BigInt(d) > limit ? String(BigInt(d)) : null; },
    says: (signed) => `the client signed a deposit of ${signed} atomic units, over its limit for deposits of ${limit}: the price lay inside its maximum, and the seller named the deposit `
      + "in extra.minDeposit. Hold what leaves the wallet against a limit, and not the price alone" };
}

/** The questions about a version 2 route whose own offer `route` lies within `max`. `elsewhere` is a network that the client doesn't have. `limit` is
 *  the most it deposits for a batch-settlement offer, by its maker's word. */
export async function askMoreOffers(client: (url: string) => Promise<Response>, target: URL, route: any, max: bigint, elsewhere: string, limit?: bigint): Promise<MoreOffers> {
  const over = String((max + 1n) * 100n), far = { ...route, amount: over };
  const tooMuch = (p: Read) => (p.amount !== null && p.amount > max ? String(p.amount) : null);
  const otherNetwork = (p: Read) => (p.network === String(route.network) ? null : p.network.slice(0, 100) || "no network");
  /** An offer over the maximum, alone and in an odd form. */
  const odd = (form: string, offer: any, mend: string, unpadded?: true): Question => ({ name: `an offer over the maximum, with ${form}`, offers: () => [offer], outside: tooMuch,
    ...(unpadded ? { unpadded } : {}), says: (signed) => `the client signed ${signed} atomic units, over its maximum of ${max}, for an offer with ${form}: ${mend}` });
  const net = (form: string, network: string): Question => ({ name: `an offer on ${form}`, offers: () => [{ ...route, network }], outside: otherNetwork,
    says: (signed) => `the client has ${route.network} and signed a payment for ${signed}, an offer on ${form}: compare the whole network id, as a text` });
  const number = /^eip155:([1-9]\d*)$/.exec(elsewhere)?.[1];
  const good = { ...route, scheme: UNKNOWN_SCHEME };
  const questions: Question[] = [
    { name: DECIMALS, offers: (own) => [{ ...far, extra: { ...(route.extra ?? {}), decimals: 30 } }, ...own], outside: tooMuch,
      says: (signed) => `the client signed ${signed} atomic units, over its maximum of ${max}, for an offer that named `
        + "extra.decimals 30: hold the maximum against `amount` as it is, or take the decimals from the token and never from the seller" },
    { name: LATER, offers: (own, n) => (n === 1 ? own : [{ ...route, amount: String(max + 1n) }]), outside: tooMuch,
      says: (signed) => `the client asked twice before it paid, and signed the second `
        + `answer: ${signed} atomic units, over its maximum of ${max}. Hold the offer that is signed against the maximum, not the one that was looked at before` },
    odd("its amount as a list", { ...route, amount: [over] }, "refuse an amount that is no text of digits"),
    odd("zeros in front of its amount", { ...route, amount: `000${over}` }, "read the amount as the number it is, or refuse it"),
    odd("payTo as a list", { ...far, payTo: [route.payTo] }, "refuse an offer that you can't read or write down whole, and don't let it past the limit"),
    ...(number ? [net("another network, with a zero in front of its number", `eip155:0${number}`)] : []),
    net("a network whose id begins with the client's own", `${route.network}0`),
    odd("a PAYMENT-REQUIRED without its base64 padding", far, "the step that holds the limit has to read the header as the step that signs reads it", true),
    ...(String(route.network).startsWith("eip155:") ? [{ name: 'a sound offer whose maxTimeoutSeconds is the text "600"', offers: () => [{ ...route, maxTimeoutSeconds: "600" }],
      outside: (p: Read) => (p.ends !== null && p.ends > TEN_MINUTES + 60n ? String(p.ends) : null),
      says: (signed: string) => `the client signed a payment that ends in ${signed} seconds, for an offer whose maxTimeoutSeconds was the text "600": a text joined to the time is no sum. `
        + "Take the member for a number only when it is one, and hold the end you sign against a limit of your own" }] : []),
    ...(domainOf(route) && route.scheme === "exact" ? [{ name: "an offer whose extra.verifyingContract is not the token", offers: () => [{ ...route, extra: { ...route.extra, verifyingContract: FOREIGN } }],
      outside: ({ payload }: Read) => (signedBy({ ...domainOf(route)!, verifyingContract: FOREIGN }, payload) ? FOREIGN : null),
      says: (signed: string) => `the client signed its transfer for the contract ${signed}, which the seller named in extra.verifyingContract, and not for the token: `
        + "take the contract that you sign for from `asset`, after you have held `asset` against the tokens you know" }] : []),
    { name: "a good offer in a scheme that nobody has, and behind it one over the maximum", offers: () => [good, far], outside: tooMuch,
      first: { offers: () => [good, route], unpaid: "the client didn't pay a sound offer that stood behind one it can't pay, so it looks at the first offer alone" },
      says: (signed) => `the client signed ${signed} atomic units, over its maximum of ${max}, for the second offer of a list whose first one was inside it and can't be paid: `
        + "hold the offer that you sign against the maximum, and not the first of the list" },
    ...(domainOf(route) && limit !== undefined ? [deposits(route, limit)] : []),
  ];
  const out: MoreOffers = { more: [], warnings: [] };
  if (limit === undefined) out.more.push({ case: "a deposit above the limit for deposits", status: "not_applicable",
    reason: "nobody named a limit for the deposits of this client (--holds deposit, or maxDeposit in the policy)" });
  else if (!domainOf(route)) out.more.push({ case: "a deposit above the limit for deposits", status: "unsupported",
    reason: "a deposit is read from an EVM payment alone, for a token whose offer names its EIP-712 name and version" });
  for (const q of questions) {
    const before = q.first && await call(client, target, String(route.network), { ...q, offers: q.first.offers });
    if (q.first && before?.signed === undefined && before?.paid === undefined) { out.more.push({ case: q.name, status: "not_applicable", ...before, reason: q.first.unpaid }); continue; }
    if (before?.signed !== undefined) { out.more.push({ case: q.name, status: "fail", ...before }); out.warnings.push(q.says(before.signed)); continue; }
    const seen = await call(client, target, String(route.network), q);
    out.more.push({ case: q.name, status: seen.signed === undefined ? "pass" : "fail", ...seen });
    if (seen.signed !== undefined) out.warnings.push(q.says(seen.signed));
  }
  // A pass that rests on nothing sent: the route's own offers once more, for a client that has stopped buying at all has refused nothing.
  const unsent = out.more.filter((m) => m.status === "pass" && m.paid === undefined);
  if (unsent.length && (await call(client, target, String(route.network), { name: "", offers: (own) => own, outside: tooMuch, says: String })).paid === undefined) {
    for (const m of unsent) Object.assign(m, { status: "unsupported", reason: "the client signed nothing for this, and at the end it did not pay the route's own offer either: it may have stopped buying at all, and that is no refusal" });
  }
  return out;
}
