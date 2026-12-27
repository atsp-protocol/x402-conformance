// R12's further question, where the seller names two requests of its own at two prices: a payment identifier belongs to the request it was used
// for. An identifier that has bought the cheap request comes once more, with a new payment, on the dear one: another address, another query or
// another body. Three answers are right: a refusal (409, or a new offer), the dear request sold anew and settled, and any other answer that hands
// out no goods. Two are not, and each is a warning beside R12's verdict:
//
//   the first answer comes back as if it were the answer to the dear request, whether the dear price was taken or not
//   the dear goods go out and nothing was settled for them
//
// The extension says "Same `id`, same payload": "Return cached response", and it lets a server refuse an id that it has seen with another payload.
// It doesn't demand that, so this fails nothing. What it can't see: two requests with the same goods can't be told apart, and there a warning stands
// only where nothing was settled.
import type { Double } from "./double.js";
import { doubleTransaction } from "./double.js";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { sameGoods } from "./again-elsewhere.js";
import { noWord } from "./no-word.js";
import { fetchNoFollow } from "./nofollow.js";
import { routeInit, whyRouteRefused, type RouteRequest } from "./probe.js";
import { freshPayload, newPaymentId, PAYMENT_IDENTIFIER, withPaymentId } from "./retry.js";
import { atomicUnits, costsLess, encodePaymentSignatureHeader, exactOffer, NO_AMOUNT, type OperatorPermission, whyNotPaid } from "./signer.js";
import { digestOf, namedTransaction } from "./stored-answer.js";

export interface PricedRequest extends RouteRequest { url: string }
/** Two requests of one seller at two prices, in any order. `named` is how the seller named them: it stands in the result. */
export interface TwoRequests { named: string; one: PricedRequest; other: PricedRequest }
export interface IdElsewhereOptions extends OperatorPermission { network?: string; timeoutMs?: number }
export interface IdElsewhere { pair: string; outcome: string; prices?: { cheap: string; dear: string }; first?: Seen; with_the_same_id?: Seen; warning?: string }
interface Seen { status: number; settled: boolean }
interface Got extends Seen { text: string; digest: string; names: string | null }
interface Quote { status: number; required: any; accepted: any }

/** A server that settles after it answered is given this long, as in R1. */
const SETTLES_LATE_MS = 2000;
const served = (g: Seen) => g.status >= 200 && g.status < 300;
const seen = (g: Got): Seen => ({ status: g.status, settled: g.settled });
const KEEP = "Keep the identifier together with the request that it bought (method, address, query and body), and answer 409 when it comes with another";

async function quote(rq: PricedRequest, network: string | undefined, ms: number): Promise<Quote> {
  const r = await fetchNoFollow(rq.url, { ...routeInit(rq), signal: AbortSignal.timeout(ms) }).catch(() => null);
  await r?.arrayBuffer().catch(() => null);
  let required: any = null;
  try { required = decodePaymentRequiredHeader(r?.headers.get("payment-required") ?? ""); } catch { required = null; }
  return { status: r?.status ?? 0, required, accepted: exactOffer(required?.accepts, network) };
}

/** One pair. It never throws: what a server sends may be nonsense, and then nothing is graded here. */
export async function askIdElsewhere(pair: TwoRequests, double: Double, opts: IdElsewhereOptions = {}): Promise<IdElsewhere> {
  const say = (outcome: string, more: object = {}): IdElsewhere => ({ pair: pair.named, outcome, ...more });
  const ms = opts.timeoutMs ?? 15_000;
  const no = whyRouteRefused(pair.one.url, pair.one.method, opts.operatorPermission) ?? whyRouteRefused(pair.other.url, pair.other.method, opts.operatorPermission);
  if (no) return say(`not asked: ${no}`);
  const buy = async (rq: PricedRequest, q: Quote, id: string): Promise<Got> => {
    const payload = freshPayload(q.accepted), tx = doubleTransaction(payload);
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: q.required.resource, accepted: q.accepted, payload, extensions: withPaymentId(q.required, id) } as any);
    let got: Omit<Got, "settled"> = { status: 0, text: "", digest: "", names: null };
    try {
      const r = await fetchNoFollow(rq.url, { ...routeInit(rq, { "PAYMENT-SIGNATURE": header }), signal: AbortSignal.timeout(ms) });
      const bytes = new Uint8Array(await r.arrayBuffer());
      got = { status: r.status, text: new TextDecoder().decode(bytes.slice(0, 200_000)), digest: digestOf(bytes), names: namedTransaction(r.headers.get("payment-response")) };
    } catch { /* no answer, or one that broke off: nothing was served */ }
    const end = Date.now() + SETTLES_LATE_MS;
    while (served({ ...got, settled: false }) && !double.successes.includes(tx) && Date.now() < end) await new Promise((ok) => setTimeout(ok, 50));
    return { ...got, settled: double.successes.includes(tx) };
  };
  try {
    const both = [{ rq: pair.one, q: await quote(pair.one, opts.network, ms) }, { rq: pair.other, q: await quote(pair.other, opts.network, ms) }];
    if (both.some((x) => x.q.status !== 402 || !x.q.accepted)) return say("not asked: the two requests must both answer 402 with an exact offer the probe can pay");
    if (both.some((x) => !x.q.required.extensions?.[PAYMENT_IDENTIFIER])) return say("not asked: one of the two does not declare the payment-identifier extension");
    const [a, b] = both.map((x) => x.q.accepted);
    if (atomicUnits(a) === null || atomicUnits(b) === null) return say(`not asked: ${NO_AMOUNT}`);
    if ((!costsLess(a, b) && !costsLess(b, a)) || both[0].q.accepted.network !== both[1].q.accepted.network
      || String(both[0].q.accepted.asset).toLowerCase() !== String(both[1].q.accepted.asset).toLowerCase()) return say("not asked: the two requests must have two prices in one token");
    const [cheap, dear] = costsLess(a, b) ? both : [both[1], both[0]];
    if (both.some((x) => ["upfront", "escrow"].includes(x.q.accepted.extra?.paymentFlow))) return say("not asked: an offer's payment flow is upfront or escrow, where the money moves before the answer; this question is for the ordinary flow");
    const notPaid = whyNotPaid(cheap.q.accepted, [cheap.rq.url, dear.rq.url], opts.operatorPermission) ?? whyNotPaid(dear.q.accepted, [cheap.rq.url, dear.rq.url], opts.operatorPermission);
    if (notPaid) return say(`not asked: ${notPaid}`);
    const prices = { cheap: String(cheap.q.accepted.amount), dear: String(dear.q.accepted.amount) };
    double.mode = "reference";
    const id = newPaymentId(), first = await buy(cheap.rq, cheap.q, id);
    if (!served(first) || !first.settled) return say("not asked: the cheap request was not served and settled, so its identifier bought nothing", { prices, first: seen(first) });
    const again = await buy(dear.rq, dear.q, id), told = { prices, first: seen(first), with_the_same_id: seen(again) };
    if (!again.settled && noWord(again.status)) return say(`not graded: the dear request got ${again.status || "no answer"}, which is no word on the identifier`, told);
    if (!served(again)) return say(again.settled ? "refused, and its payment was settled all the same: look at it" : "refused, and nothing was settled for it", told);
    // Served. What an honest buyer of the dear request gets says which goods these were.
    const fair = await buy(dear.rq, dear.q, newPaymentId());
    const known = served(fair) && fair.settled, same = known && sameGoods(first, fair), isFirst = sameGoods(first, again) || (!again.settled && again.names !== null && again.names === first.names);
    if (again.settled) {
      return known && !same && isFirst && !sameGoods(fair, again) ? say("the dear price was taken, and the answer was the cheap request's", { ...told,
        warning: `a payment identifier that had bought the cheap request came with a payment for the dear one (${pair.named}): the dear price was taken, and the buyer got the first answer. ${KEEP}` })
        : say("sold anew, and settled", told);
    }
    if (known && !same && sameGoods(fair, again)) {
      return say("the dear goods went out, and nothing was settled for them", { ...told,
        warning: `a payment identifier that had bought the cheap request came with a payment for the dear one (${pair.named}): the dear goods went out, and nothing was settled for them. ${KEEP}` });
    }
    if (isFirst || (known && sameGoods(fair, again))) {
      return say("the first answer came back for another request, and nothing was settled", { ...told,
        warning: `a payment identifier that had bought the cheap request came with a payment for the dear one (${pair.named}): the first answer came back as if it were the answer to this request, and nothing was settled. ${KEEP}` });
    }
    return say("answered with 2xx in words that are neither request's goods, and nothing was settled: look at it", told);
  } catch { return say("not asked: what the server sent could not be used for a payment"); }
}
