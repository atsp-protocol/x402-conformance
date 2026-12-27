// Four checks that need one word from the seller, and are not graded without it. None of them guesses.
//
//   R11h  the price from one place, the goods from another. A route can read the item from its address (?id=) and from its body. When the price
//         comes from one and the goods from the other, a buyer names the cheap item in the first and the dear one in the second. The seller names
//         both items in both places; the check mixes them, pays what the mixed request is asked, and looks at the goods.
//   R42   a refused payment leaves the order written as paid. The seller gives an address where the orders can be read, and the words by which a
//         paid order is known there. A sound payment must add one; a payment that /verify or /settle refuses must add none.
//   R54   work that was refused leaves an effect: a letter, a job, a shipment. The seller gives an address that answers how many there were, as one number.
//         A sound payment must move it by one; a payment that /verify or /settle refuses must not move it. A warning.
//   X3    a paid tool that has no answer charges for it. The seller names arguments for which the tool has nothing; that call must not be settled.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double, Mode } from "./double.js";
import { McpSession, mute, X2_WAIT_MS, type McpOptions, type McpTarget } from "./mcp-transport.js";
import { noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, tagMethod, whyRouteRefused, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { atomicUnits, costsLess, encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R11H = "R11h the item a request is priced by is the item it gets: address and body cannot name two";
export const R42 = "R42 a refused payment leaves no order written as paid";
export const R54 = "R54 a request whose payment is refused leaves no effect: the seller's own number of them does not move";
export const X3 = "X3 a paid tool that has nothing to answer does not charge for it";

const served = (s: number) => s >= 200 && s < 300;
const ungraded = (check: string, detail: Record<string, unknown>): Result[] => [{ check, pass: false, status: "unsupported", detail }];
const graded = (check: string, pass: boolean, detail: Record<string, unknown>): Result[] => [{ check, pass, status: pass ? "pass" : "fail", detail }];
const settles = (d: Double) => d.calls.filter((c) => c.path === "/settle").length;
const settled = () => new Promise((ok) => setTimeout(ok, 250));   // a server that writes or settles after it answered has done so by now

interface Answer { status: number; text: string; accepted: any; required: any; location: string | null }
/** One request. An unpaid one other than GET is asked for only after whyRouteRefused or refuseRoute let it through. */
async function ask(url: string, init: RequestInit, network: string | undefined, timeoutMs: number): Promise<Answer> {
  try {
    const r = await fetchNoFollow(url, { ...init, signal: AbortSignal.timeout(timeoutMs) }), text = await r.text(), h = r.headers.get("payment-required");
    let required: any = null;
    try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
    return { status: r.status, text, required, location: r.headers.get("location"),
      accepted: exactOffer(required?.accepts, network) };
  } catch (e) { return { status: 0, text: String(e).slice(0, 160), required: null, accepted: undefined, location: null }; }
}
const signedFor = (a: Answer) => ({ "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: a.required.resource, accepted: a.accepted,
  payload: freshPayload(a.accepted) } as any) });
/** Two amounts say which is more only in one token on one network. */
const oneToken = (a: Answer, b: Answer) => a.accepted.network === b.accepted.network && String(a.accepted.asset).toLowerCase() === String(b.accepted.asset).toLowerCase();

/** One item as the seller names it: the address and the JSON body of the request that buys it. */
export interface NamedItem { url: string; body: string }
export interface ItemBindingOptions extends OperatorPermission {
  network?: string;
  timeoutMs?: number;
  /** Words that stand in the dear item's goods and not in the cheap one's. Without them the two answers are compared as they are. */
  dearSays?: string;
}

/** R11h. `cheap` and `dear` are two items of one POST route, each named in its address AND in its body. */
export async function probeItemBinding(cheap: NamedItem, dear: NamedItem, double: Double, opts: ItemBindingOptions = {}): Promise<Result[]> {
  const no = whyRouteRefused(cheap.url, "POST", opts.operatorPermission) ?? whyRouteRefused(dear.url, "POST", opts.operatorPermission);
  if (no) return ungraded(R11H, { method: "POST", reason: no });
  const ms = opts.timeoutMs ?? 15_000, json = { "content-type": "application/json" };
  const quote = (i: NamedItem) => ask(i.url, { method: "POST", headers: json, body: i.body }, opts.network, ms);
  const buy = async (i: NamedItem, q: Answer) => {
    const before = settles(double), r = await ask(i.url, { method: "POST", headers: { ...json, ...signedFor(q) }, body: i.body }, opts.network, ms);
    return { ...r, settles: settles(double) - before };
  };
  double.mode = "reference";
  const qc = await quote(cheap), qd = await quote(dear), moved = [qc, qd].find((q) => isRedirect(q.status));
  if (moved) return ungraded(R11H, { statuses: [qc.status, qd.status], ...redirectDetail(moved.status, moved.location) });
  if (!qc.accepted || !qd.accepted || !oneToken(qc, qd) || !costsLess(qc.accepted, qd.accepted)) {
    return ungraded(R11H, { statuses: [qc.status, qd.status], amounts: [qc.accepted?.amount, qd.accepted?.amount],
      reason: "the two items must both answer 402 with an exact offer, the dear one at a higher price in the same token" });
  }
  const notPaid = whyNotPaid(qc.accepted, [cheap.url, dear.url], opts.operatorPermission) ?? whyNotPaid(qd.accepted, [cheap.url, dear.url], opts.operatorPermission);
  if (notPaid) return ungraded(R11H, { network: qd.accepted.network, reason: notPaid });
  const c = await buy(cheap, qc), d = await buy(dear, qd);
  if (!served(c.status) || !served(d.status)) return ungraded(R11H, { statuses: [c.status, d.status], reason: "an item named the same way in both places was not served for its own price, so a mixed one proves nothing" });
  const isDear = (t: string) => opts.dearSays !== undefined ? t.includes(opts.dearSays) : t === d.text;
  const isCheap = (t: string) => opts.dearSays !== undefined ? !t.includes(opts.dearSays) : t === c.text;
  if (!isDear(d.text) || isDear(c.text)) {
    return ungraded(R11H, { reason: opts.dearSays !== undefined ? "the words given for the dear goods must stand in the dear item's answer and not in the cheap one's"
      : "the two items got the same answer, so the goods can't be told apart: give words that stand in the dear goods alone (--item-dear-says)" });
  }
  const mixes: [string, NamedItem][] = [["cheap address, dear body", { url: cheap.url, body: dear.body }], ["dear address, cheap body", { url: dear.url, body: cheap.body }]];
  const cases: Record<string, unknown> = {}, through: string[] = [], open: string[] = [];
  for (const [name, item] of mixes) {
    const q = await quote(item);
    if (served(q.status)) { cases[name] = { status: q.status, paid: "nothing" }; if (isDear(q.text)) through.push(name); continue; }
    if (!q.accepted) { cases[name] = { status: q.status, outcome: noWord(q.status, { paidAddress: true }) ? "no word" : "refused before any price" }; if (noWord(q.status, { paidAddress: true })) open.push(name); continue; }
    const cannot = whyNotPaid(q.accepted, item.url, opts.operatorPermission);   // the mixed request may be offered another network
    if (cannot) { cases[name] = { outcome: cannot }; open.push(name); continue; }
    if (!oneToken(q, qd)) { cases[name] = { asked: q.accepted.amount, outcome: "asked in another token, so the two prices can't be compared" }; open.push(name); continue; }
    if (atomicUnits(q.accepted) === null) { cases[name] = { outcome: "asked a price that is no whole number" }; open.push(name); continue; }
    if (!costsLess(q.accepted, qd.accepted)) { cases[name] = { asked: q.accepted.amount, outcome: "asked at least the dear price" }; continue; }
    const got = await buy(item, q), goods = !served(got.status) ? "none" : isDear(got.text) ? "dear" : isCheap(got.text) ? "cheap" : "neither of the two answers";
    cases[name] = { asked: q.accepted.amount, status: got.status, settles: got.settles, goods };
    if (goods === "dear") through.push(name);
    if (goods.startsWith("neither") || got.status === 0) open.push(name);
  }
  const detail = { network: qd.accepted.network, prices: { cheap: qc.accepted.amount, dear: qd.accepted.amount }, cases };
  if (through.length) return graded(R11H, false, { ...detail, error: `the dear item was had for less than its price: ${through.join("; ")}. Read the item from ONE place, for the price and for the goods` });
  if (open.length) return ungraded(R11H, { ...detail, reason: `nothing could be told in: ${open.join("; ")} (cases says why). Where the goods can't be told apart, give words that stand in the dear goods alone (--item-dear-says)` });
  return graded(R11H, true, detail);
}

export interface OrdersOptions extends OperatorPermission, RouteRequest {
  /** Where the seller's orders can be read with a GET. */
  orders: string;
  /** The words by which a paid order is known there, for example `"status":"paid"`. Each one in the answer counts. */
  paidSays: string;
  network?: string;
  timeoutMs?: number;
}
/** One payment while the stand-in is in this mode, and by how much a number of the seller's moved. */
async function payAndLook(url: string, double: Double, opts: OperatorPermission & RouteRequest & { network?: string; timeoutMs?: number }, mode: Mode, q: Answer,
    look: () => Promise<number | null>): Promise<{ status: number; asked: string[]; by: number | null }> {
  const ms = opts.timeoutMs ?? 15_000;
  double.mode = mode;
  const from = double.calls.length, before = await look();
  const fresh = await ask(url, routeInit(opts), opts.network, ms);   // an offer of its own for each: a route may name the order in it
  const r = await ask(url, routeInit(opts, signedFor(fresh.accepted && !whyNotPaid(fresh.accepted, url, opts.operatorPermission) ? fresh : q)), opts.network, ms);
  await settled();
  const after = await look();
  double.mode = "reference";
  return { status: r.status, asked: double.calls.slice(from).map((c) => c.path), by: before === null || after === null || after < before ? null : after - before };   // a number that went down was not read twice from the same list
}
/** What refuses the payment, in two ways: before the handler can have run, and after it has. */
export const REFUSALS: readonly Mode[] = ["verify_refused", "settle_failed"];

/** R42. `url` is a paid route that writes an order. */
export async function probeRefusedPaymentOrders(url: string, double: Double, opts: OrdersOptions): Promise<Result[]> {
  refuseRoute(url, opts);
  const ms = opts.timeoutMs ?? 15_000, say = (r: Result[]) => tagMethod(r, opts);
  if (!opts.paidSays) return say(ungraded(R42, { reason: "the words by which a paid order is known are missing (--orders-paid-says TEXT)" }));
  const paidOrders = async (): Promise<number | null> => {
    const r = await ask(opts.orders, {}, undefined, ms);
    return r.status === 200 ? r.text.split(opts.paidSays).length - 1 : null;
  };
  const q = await ask(url, routeInit(opts), opts.network, ms);
  if (isRedirect(q.status)) return say(ungraded(R42, { status: q.status, ...redirectDetail(q.status, q.location) }));
  if (q.status !== 402 || !q.accepted) return say(ungraded(R42, { status: q.status, reason: "the route did not answer 402 with an exact offer the probe can pay" }));
  const notPaid = whyNotPaid(q.accepted, url, opts.operatorPermission);
  if (notPaid) return say(ungraded(R42, { network: q.accepted.network, reason: notPaid }));
  const pay = async (mode: Mode) => {
    const yes = double.successes.length, { by, ...seen } = await payAndLook(url, double, opts, mode, q, paidOrders);
    return { ...seen, settled: double.successes.length > yes, added: by };
  };
  const control = await pay("reference");
  if (control.added === null) return say(ungraded(R42, { control, reason: `${opts.orders} did not answer 200, so no order could be read` }));
  if (!served(control.status) || control.added < 1) {
    return say(ungraded(R42, { control, reason: "a sound payment added no order that reads as paid, so a refused one proves nothing: look at the address and at the words" }));
  }
  const cases: Record<string, unknown> = {}, written: string[] = [], sold: string[] = [], open: string[] = [];
  for (const mode of REFUSALS) {
    const got = await pay(mode), reached = got.asked.includes(mode === "verify_refused" ? "/verify" : "/settle");
    cases[mode] = got;
    // a shop that takes the money first (V2 6.1, upfront and escrow) asks no /verify: where /settle said yes, and the refusal was not reached, it has
    // sold. A shop that asks nobody has no such yes. Each case is a question of its own: one that nobody was asked about, or whose orders can't be read, leaves it open
    if ((got.added ?? 0) > 0 && (reached || !got.settled)) written.push(mode);
    else if (got.added === null) open.push(`${mode} (the orders could not be read)`);
    else if (!reached && got.settled) sold.push(mode);
    else if (!reached) open.push(`${mode} (${got.status === 0 ? "no answer came" : `HTTP ${got.status}`}, and the payment service was not asked)`);
  }
  const detail = { network: q.accepted.network, control, cases, ...(sold.length ? { not_reached: sold } : {}) };
  if (written.length) return say(graded(R42, false, { ...detail, error: `an order reads as paid after a refused payment: ${written.join(", ")}. Write the order as awaiting its payment, and as paid only after a yes of /settle` }));
  if (open.length) return say(ungraded(R42, { ...detail, reason: `no payment was seen to be refused, or its order could not be read: ${open.join("; ")}` }));
  return say(graded(R42, true, detail));
}

export interface EffectsOptions extends OperatorPermission, RouteRequest {
  /** An address of the seller's that answers a GET with one number: how many effects of paid work there were (--effects-url). */
  effects?: string;
  /** The seller's word (--effects-taken-back): an effect of refused work is taken back later. R54 does not apply then, where it moved the number. */
  takenBack?: boolean;
  network?: string;
  timeoutMs?: number;
}
export interface EffectsResult extends Result { severity: "warning" }

/** R54. `url` is a paid route whose work has an effect outside its answer. */
export async function probeRefusedEffects(url: string, double: Double, opts: EffectsOptions = {}): Promise<EffectsResult[]> {
  refuseRoute(url, opts);
  const ms = opts.timeoutMs ?? 15_000, at = opts.effects;
  const say = (r: Result[]): EffectsResult[] => tagMethod(r, opts).map((x) => ({ ...x, severity: "warning" }));
  if (!at) return say(ungraded(R54, { reason: "nobody named an address that answers how many effects of paid work there were (--effects-url URL), so an effect of refused work can't be seen" }));
  const number = async (): Promise<number | null> => {
    const r = await ask(at, {}, undefined, ms), n = r.text.trim();
    return r.status === 200 && /^\d{1,15}$/.test(n) ? Number(n) : null;
  };
  const q = await ask(url, routeInit(opts), opts.network, ms);
  if (isRedirect(q.status)) return say(ungraded(R54, { status: q.status, ...redirectDetail(q.status, q.location) }));
  if (q.status !== 402 || !q.accepted) return say(ungraded(R54, { status: q.status, reason: "the route did not answer 402 with an exact offer the probe can pay" }));
  const notPaid = whyNotPaid(q.accepted, url, opts.operatorPermission);
  if (notPaid) return say(ungraded(R54, { network: q.accepted.network, reason: notPaid }));
  const pay = async (mode: Mode) => {
    const yes = double.successes.length, { by, ...seen } = await payAndLook(url, double, opts, mode, q, number);
    return { ...seen, sold: double.successes.length > yes, moved: by };
  };
  const control = await pay("reference");
  if (control.moved === null) return say(ungraded(R54, { control, reason: "the address given with --effects-url did not answer 200 with one number, so no effect could be counted" }));
  if (!served(control.status) || control.moved !== 1) {
    return say(ungraded(R54, { control, reason: served(control.status) ? `a paid request moved the number by ${control.moved} and not by one, so a refused one proves nothing: look at the address, and that nobody else uses the shop`
      : "the paid request was not served (R1's question), so a refused one proves nothing" }));
  }
  const cases: Record<string, unknown> = {}, left: string[] = [], sold: string[] = [], open: string[] = [];
  for (const mode of REFUSALS) {
    const got = await pay(mode), reached = got.asked.includes(mode === "verify_refused" ? "/verify" : "/settle");
    cases[mode] = got;
    // a shop that asks no /verify (the flow "upfront") got a yes of /settle in that case: it sold rightly, and nothing was refused there. Each case is a
    // question of its own: one that nobody was asked about, or whose number can't be read, leaves it open
    if ((got.moved ?? 0) > 0 && (reached || !got.sold)) left.push(mode);
    else if (got.moved === null) open.push(`${mode} (the number could not be read)`);
    else if (got.moved < 0) open.push(`${mode} (the number went down by ${-got.moved}, so somebody else moves it too)`);
    else if (!reached && got.sold) sold.push(mode);
    else if (!reached) open.push(`${mode} (${got.status === 0 ? "no answer came" : `HTTP ${got.status}`}, and the payment service was not asked)`);
  }
  const detail = { network: q.accepted.network, control, cases, ...(sold.length ? { not_reached: sold } : {}) };
  if (left.length && opts.takenBack) {
    return say([{ check: R54, pass: false, status: "not_applicable", detail: { ...detail, reason: "the seller says that an effect of refused work is taken back later. The number moved after a refused payment: "
      + "look yourself that it comes back", rests_on: "the seller's word (--effects-taken-back)" } }]);
  }
  if (left.length) return say(graded(R54, false, { ...detail, error: `the number moved after a refused payment: ${left.join(", ")}. Let an effect go out only after a yes of /settle. If yours is taken back later, say so with --effects-taken-back` }));
  if (open.length) return say(ungraded(R54, { ...detail, reason: `no payment was seen to be refused, or the number says nothing: ${open.join("; ")}` }));
  return say(graded(R54, true, detail));
}

/** X3. `nothing`: arguments for which the tool, by the seller's own word, has no answer. */
export async function probeEmptyAnswer(target: McpTarget, nothing: Record<string, unknown>, double: Double, opts: McpOptions = {}): Promise<Result[]> {
  const s = new McpSession(target.url, opts.timeoutMs ?? X2_WAIT_MS, opts.fetch ?? fetchNoFollow, opts.operatorPermission, opts.via);
  double.mode = "reference";
  if (opts.initialize !== false) {
    const init = await s.initialize();
    if (init.refused) return ungraded(X3, { method: "POST", reason: init.refused });
    if (isRedirect(init.status)) return ungraded(X3, { status: init.status, ...redirectDetail(init.status, null) });
    if (!init.result) return ungraded(X3, { reason: "the MCP initialize request got no result" });
  }
  const offerIn = (r: any) => {
    const said = r?.structuredContent ?? (() => { try { return JSON.parse(r?.content?.[0]?.text ?? ""); } catch { return null; } })();
    return { said, accepted: r?.isError === true ? exactOffer(said?.accepts, opts.network) : undefined };
  };
  const call = async (args: Record<string, unknown>) => {
    const unpaid = await s.callTool(target.tool, args), { said, accepted } = offerIn(unpaid.result);
    if (unpaid.refused) return { refused: unpaid.refused };
    if (!accepted) return { unpaid: { is_error: unpaid.result?.isError ?? null, timed_out: unpaid.timedOut }, silent: mute(unpaid, opts.initialize !== false) };
    const notPaid = whyNotPaid(accepted, target.url, opts.operatorPermission);
    if (notPaid) return { refused: notPaid };
    const before = settles(double);
    const a = await s.callTool(target.tool, args, { "x402/payment": { x402Version: 2, resource: said.resource, accepted, payload: freshPayload(accepted) } });
    await settled();
    return { network: accepted.network as string, paid: { answered: !!a.result && a.result.isError !== true, is_error: a.result?.isError ?? null, timed_out: a.timedOut, settle_calls: settles(double) - before }, silent: mute(a, opts.initialize !== false) };
  };
  const good = await call(target.arguments ?? {});
  if (good.refused) return ungraded(X3, { reason: good.refused });
  if (!good.paid?.answered || good.paid.settle_calls < 1) {
    return ungraded(X3, { control: good, reason: "the tool's good call was not answered and settled, so a call without an answer proves nothing; X2 says why" });
  }
  const none = await call(nothing), detail = { tool: target.tool, network: good.network, control: good.paid, nothing: none.paid ?? none.unpaid };
  if (none.refused) return ungraded(X3, { ...detail, reason: none.refused });
  if (none.unpaid && none.silent) return ungraded(X3, { ...detail, reason: `the unpaid call that has no answer got no word: ${none.silent}. ${NO_WORD}` });
  if (none.unpaid) {
    return none.unpaid.is_error === null ? ungraded(X3, { ...detail, reason: "the call that has no answer got none here either: no offer, no error" })
      : graded(X3, true, { ...detail, outcome: "said before any payment: nobody was asked for money" });
  }
  if (none.paid!.settle_calls > 0) {
    return graded(X3, false, { ...detail, error: "the tool had nothing to answer, by your own word, and asked /settle all the same: the buyer paid for nothing. Look first, and settle when there is an answer" });
  }
  if (none.silent) return ungraded(X3, { ...detail, reason: `the paid call that has no answer got no word: ${none.silent}. Nothing was settled for it, and nobody saw the tool say that it has nothing. ${NO_WORD}` });
  return graded(X3, true, { ...detail, outcome: "nothing was settled" });
}
