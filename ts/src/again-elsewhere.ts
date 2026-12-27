// R40: a paid route is paid under every spelling of its address. A wall that compares the address letter by letter, before a router that
// does not, lets /paid/, //paid, /PAID, /%70aid or /index.php/paid through to the handler unpaid. What counts is the GOODS and not a 200: a site may answer
// every address with its home page.
// R41: one payment buys one thing, later and elsewhere too. The same payment again, after a pause, at another spelling of the address or
// written in another way, is refused or answered from the record; it is a fault when the handler ran again, the goods went out and nothing
// was settled for it. A stored answer is right (R2, R35). Last, the same behind a payment service that says yes again (yes-again.ts), and two buyers
// whose payments have one nonce (one-nonce.ts): warnings.
// And with --payments-between N the same after N other payments, before the first one's end (payments-between.ts): a warning too.
import { PAYS_FOR_A_TIME, SAY_SO } from "./bought-time.js";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { doubleTransaction, type Double } from "./double.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { noWord, saidNo } from "./no-word.js";
import { twoBuyersOneNonce } from "./one-nonce.js";
import { refuseRoute, routeInit, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";
import { digestOf } from "./stored-answer.js";
import { inCapitals, yesAgain } from "./yes-again.js";
import { paymentsBetween } from "./payments-between.js";

export const R40 = "R40 the paid route is paid under every spelling of its address: no spelling hands out the goods without a payment";
export const R41 = "R41 a payment that was served buys nothing more later, at another spelling of the address or written in another way: "
  + "it is refused or answered from the record";
export interface AgainOptions extends OperatorPermission, RouteRequest {
  /** The seller's word: one payment buys a time (an hour, a day), so the same payment served again is what was sold. See bought-time.ts. */
  paysForATime?: boolean;
  network?: string;
  timeoutMs?: number;
  /** How long to wait before the same payment comes again. */
  laterMs?: number;
  /** How often the paid handler has run, when the server says it (--executed). */
  executed?: () => number | Promise<number>;
  /** The seller's number (--payments-between): R41 also sends the first payment again after so many others, before its own end. Left out, nothing of it is
   *  asked. For a server that sells time (paysForATime) it is not asked either. */
  paymentsBetween?: number;
}
interface Got { status: number; text: string; digest: string; location: string | null; receipt?: string | null }
type Goods = Pick<Got, "text" | "digest"> & Partial<Got>;
/** No word on what the server does with an unpaid request, or at another spelling of the address (no-word.ts). A redirect is a word there: it hands nothing out,
 *  and R40 asks for one to the right spelling. */
export const mute = (status: number): boolean => noWord(status) && !(status >= 300 && status < 400);
/** A payment that was sent again: what it was, how many times the stand-in had said no to anybody before (double.noes), and whether it went to the very address where
 *  something was sold a moment ago. */
export interface SentAgain { double: Double; payload: unknown; since: number; paidAddress?: boolean }
/** The same for a payment. Where the payment service said no to this very payment, an error behind that is the shop's refusal, badly told; silence never is. */
export const muteOn = (status: number, { double, payload, since, paidAddress = true }: SentAgain): boolean => {
  const refusedByService = saidNo(double, payload, since);
  return paidAddress ? noWord(status, { paidAddress, refusedByService }) : noWord(status, { refusedByService }) && !(status >= 300 && status < 400);
};
/** Steps without a word, each with what was answered in its place. */
export const steps = (all: readonly [string, number][]): string => [...new Set(all.map(([step, status]) => `${step} (${status || "no answer"})`))].join("; ");
const served = (g: Got) => g.status >= 200 && g.status < 300;

/** Other spellings of a URL's path that many routers take for the same route; empty for the root, which has none. */
export function spellings(url: string): string[] {
  const u = new URL(url), at = (p: string) => u.origin + p + u.search, path = u.pathname, last = path.slice(path.lastIndexOf("/") + 1);
  if (path === "/" || !last) return [];
  const out = [`${path}/`, `/${path}`, path.toUpperCase() === path ? path.toLowerCase() : path.toUpperCase(),
    path.slice(0, path.length - last.length) + `%${last.charCodeAt(0).toString(16)}` + last.slice(1)];
  return [...new Set(out)].filter((p) => p !== path).map(at);
}

/** The same path behind the name of a front file, which a router of that kind drops. It is asked unpaid alone (R40). */
const FRONT_FILE = "/index.php";
export function behindTheFrontFile(url: string): string | null {
  const u = new URL(url);
  return u.pathname === "/" || u.pathname.toLowerCase().startsWith(FRONT_FILE) ? null : u.origin + FRONT_FILE + u.pathname + u.search;
}

const keysOf = (v: unknown, at = ""): string[] => (v && typeof v === "object"
  ? Object.entries(v).flatMap(([k, x]) => [`${at}.${Array.isArray(v) ? "*" : k}`, ...keysOf(x, `${at}.${Array.isArray(v) ? "*" : k}`)]) : []);
/** Whether two answers are the same goods: byte for byte, or, where the goods change with each sale, the same words around other numbers.
 *  Two empty answers are not: there is nothing in them that could have been handed out. */
export function sameGoods(a: Goods, b: Goods): boolean {
  const plain = (t: string) => t.replace(/[0-9a-f]{8,}|\d+/gi, "#").replace(/\s+/g, " ").trim();
  return a.text.length > 0 && (a.digest === b.digest || plain(a.text) === plain(b.text));
}
/** The same members of a JSON object with other words in them: told, and no proof of the same goods (a free sample has them too). */
function sameMembers(a: Got, b: Got): boolean {
  try {
    const [x, y] = [a, b].map((g) => [...new Set(keysOf(JSON.parse(g.text)))].sort().join(","));
    return x !== "" && x === y;
  } catch { return false; }
}

export async function probeAgainElsewhere(url: string, double: Double, opts: AgainOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const ask = async (to: string, header?: string): Promise<Got> => {
    try {
      const r = await fetchNoFollow(to, { ...routeInit({ method: opts.method, body: opts.body }, header ? { "PAYMENT-SIGNATURE": header } : {}),
        signal: AbortSignal.timeout(timeout) });
      const bytes = new Uint8Array(await r.arrayBuffer());
      return { status: r.status, text: new TextDecoder().decode(bytes.slice(0, 200_000)), digest: digestOf(bytes), location: r.headers.get("location"),
        receipt: r.headers.get("payment-response") };
    } catch { return { status: 0, text: "", digest: "", location: null }; }
  };
  const both = (status: Result["status"], detail: unknown): Result[] => [R40, R41].map((check) => ({ check, pass: false, status, detail }));
  const r0 = await fetchNoFollow(url, { ...routeInit({ method: opts.method, body: opts.body }), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await r0?.arrayBuffer().catch(() => {});
  if (r0 && isRedirect(r0.status)) return both("unsupported", { status: r0.status, ...redirectDetail(r0.status, r0.headers.get("location")) });
  let required: any = null;
  try { required = decodePaymentRequiredHeader(r0?.headers.get("payment-required") ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r0?.status !== 402 || !accepted) return both("unsupported", { status: r0?.status ?? null, error: "the route did not answer 402 with an exact offer the probe can pay" });
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return both("unsupported", { network: accepted.network, reason: notPaid });
  const headerOf = (payload: unknown, more: object = {}) =>
    encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload, ...more } as any);
  double.mode = "reference";
  const first: any = freshPayload(accepted), paid = await ask(url, headerOf(first)), tx = doubleTransaction(first);
  if (!served(paid) || !double.successes.includes(tx)) {
    return both("unsupported", { status: paid.status, reason: "the first payment was not served and settled (R1's question), so there are no goods to look for" });
  }
  const others = spellings(url), front = others.length ? behindTheFrontFile(url) : null;

  // R40: unpaid, at each spelling; and at two addresses that nobody serves, one at the root and one in the route's own folder, to know
  // what this site answers everybody
  const nowhere = () => `x402-conformance-${Math.random().toString(36).slice(2)}`, made = new URL(url), folder = made.pathname.slice(0, made.pathname.lastIndexOf("/") + 1);
  const nobody = [await ask(`${made.origin}/${nowhere()}`), await ask(`${made.origin}${folder}${nowhere()}`)];
  const runs = async () => (opts.executed ? await opts.executed() : null);
  const open: string[] = [], alike: string[] = [], differs: string[] = [], silent: [string, number][] = [], free = new Set<string>(), statuses: Record<string, number> = {};
  for (const s of [...others, ...(front ? [front] : [])]) {
    const before = await runs(), got = await ask(s), after = await runs(), name = new URL(s).pathname;
    statuses[name] = got.status;
    if (mute(got.status)) silent.push([name, got.status]);
    if (served(got)) free.add(s);
    if (!served(got)) continue;
    if (before !== null && after !== null && after > before) { open.push(name); continue; }   // the paid handler ran, whatever words it gave
    // what is behind the front file for an address that nobody serves is there for every address
    if (s === front) nobody.push(await ask(`${made.origin}${FRONT_FILE}/${nowhere()}`));
    if (nobody.some((n) => served(n) && (n.digest === got.digest || sameGoods(got, n)))) continue;
    if (sameGoods(got, paid)) open.push(name); else (sameMembers(got, paid) ? alike : differs).push(name);
  }
  const noAnswer = (where: [string, number][]) => `no word at ${steps(where)}, so nothing is known of what the server would have handed out there`;
  const r40: Result = others.length === 0
    ? { check: R40, pass: false, status: "not_applicable", detail: { network: accepted.network, reason: "the route is the root of its site, which has no other spelling" } }
    : silent.length && !open.length ? { check: R40, pass: false, status: "unsupported", detail: { network: accepted.network, statuses, reason: noAnswer(silent) } }
    : { check: R40, pass: open.length === 0, status: open.length ? "fail" : "pass", detail: { network: accepted.network, statuses,
      ...(differs.length ? { other_answer_at: differs } : {}),
      ...(alike.length ? { same_members_at: alike, note: "an unpaid answer there has the members of the paid one and other words: a free sample, or goods that change: look at it" } : {}),
      ...(open.length ? { unpaid_goods_at: open, error: `an unpaid request got the paid content at ${open.join(", ")}: the wall compares the address letter by ` +
        "letter and the router behind it does not. Put the wall behind the router, or bring the address to one form before both" } : {}) } };

  // R41: the payment that was served, again
  await new Promise((ok) => setTimeout(ok, opts.laterMs ?? 2000));
  const turned = Object.fromEntries(Object.entries(first).reverse());
  const tries: [string, string, string][] = [["the same payment later", url, headerOf(first)],
    // a spelling that hands something out to everybody unpaid says nothing of this payment (R40 looks at it)
    ...others.filter((s) => !free.has(s)).map((s): [string, string, string] => [`the same payment at ${new URL(s).pathname}`, s, headerOf(first)]),
    ["the same payment with its members in another order", url, headerOf(turned)],
    ["the same payment with one more member", url, headerOf({ ...first, note: "again" })],
    ...(JSON.stringify(inCapitals(first)) === JSON.stringify(first) ? [] : [["the same payment with its hex in capitals", url, headerOf(inCapitals(first))] as [string, string, string]])];
  const seen: { again: string; status: number; handler_ran?: number }[] = [], wrong: string[] = [];
  const silence: [string, number][] = [];
  let told = true, reworded = false;
  // /settle was asked again for a payment that then bought the goods once more. A copy that was asked about and refused is no such thing.
  let askedAgain = false;
  for (const [again, to, header] of tries) for (let i = 0; i < 2; i++) {      // twice: a record that is written at the first look opens at the second
    const before = await runs(), settled = double.successes.length, since = double.noes.length, calls = double.calls.length;
    const got = await ask(to, header), after = await runs();
    const ran = before === null || after === null ? null : after - before, paidAnew = double.successes.length > settled;
    seen.push({ again, status: got.status, ...(ran === null ? {} : { handler_ran: ran }) });
    if (muteOn(got.status, { double, payload: first, since, paidAddress: to === url })) silence.push([again, got.status]);
    if (!served(got) || paidAnew) continue;
    const bought = () => { wrong.push(again); askedAgain ||= double.calls.slice(calls).some((c) => c.path === "/settle"); };
    if (ran !== null) { if (ran > 0) bought(); continue; }   // the handler ran and nothing was settled, whatever words it gave
    if (got.digest === paid.digest) told = false;   // a stored answer, or a handler that gives the same bytes: not to be told
    else if (sameGoods(got, paid)) bought();
    else reworded = true;
  }
  const names = [...new Set(wrong)];
  const nobodyAsked = !askedAgain;   // the goods came again and the payment service was not asked for them: a shop that sells time does so
  if (names.length && nobodyAsked && opts.paysForATime) {
    return [r40, { check: R41, pass: false, status: "not_applicable", detail: { network: accepted.network, tries: seen, ...PAYS_FOR_A_TIME } }];
  }
  const open41 = (more: object = {}): Result[] => [r40, { check: R41, pass: false, status: "unsupported", detail: { network: accepted.network, tries: seen, ...more,
    reason: `no word on ${steps(silence)}: an error, a limit or silence refuses nothing, so nothing is known of what the server would have handed out` } }];
  if (silence.length && !names.length) return open41();
  // a shop that has failed already needs no second word about its record
  const yes = names.length ? null : await yesAgain(url, double, { ...opts, elsewhere: others.find((s) => statuses[new URL(s).pathname] === 402) }, sameGoods, muteOn);
  const two = names.length ? null : await twoBuyersOneNonce(accepted, first, double, (payload) => ask(url, headerOf(payload)), muteOn);
  silence.push(...yes?.silence ?? [], ...two?.silence ?? []);
  const between = names.length || silence.length || !opts.paymentsBetween || opts.paysForATime ? null
    : await paymentsBetween(opts.paymentsBetween, { double, accepted, headerOf, ask: (h) => ask(url, h), sameGoods, runs });
  const { warning: shared, silence: _s, ...buyers } = two ?? {}, { stopped, warning: forgot, ...seenBetween } = between ?? {};
  const [warning, ...warnings] = [yes?.warning, shared, forgot].filter((w): w is string => Boolean(w));
  const more = { ...(yes ? { when_the_service_says_yes_again: { copies: yes.copies, ...(yes.told ? { told: yes.told } : {}) } } : {}),
    ...(two ? { two_buyers_one_nonce: buyers } : {}), ...(between ? { after_other_payments: seenBetween } : {}),
    ...(warning ? { warning } : {}), ...(warnings.length ? { warnings } : {}) };
  if (silence.length && !names.length) return open41(more);
  if (stopped !== undefined) {
    return [r40, { check: R41, pass: false, status: "unsupported", detail: { network: accepted.network, tries: seen, ...more,
      reason: `nothing else of this check failed, and the payments in between (--payments-between) stopped after ${stopped}. So nothing is known of a sale that is forgotten` } }];
  }
  const unseen = [...(told ? [] : ["The goods came again with the same bytes. That is the stored answer, or a handler that ran again and gives the same bytes: from outside the two look alike."]),
    ...(reworded ? ["The payment was answered with 2xx again, in other words than the first time. That is a word to the buyer, or goods that change with each sale."] : [])];
  return [r40, { check: R41, pass: names.length === 0, status: names.length ? "fail" : "pass", detail: { network: accepted.network, tries: seen,
    ...(names.length ? { error: `one payment bought the goods again, and nothing was settled for it: ${names.join("; ")}. Keep a record by what the payment IS ` +
      "(its payer and nonce, or its transaction) and not by its text or its address, and keep it as long as the payment could come again" + (nobodyAsked ? `.${SAY_SO}` : "") }
      : unseen.length ? { not_seen: `${unseen.join(" ")} --executed tells them apart.` } : {}),
    ...more } }];
}
