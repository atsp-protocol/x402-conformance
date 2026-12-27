// R53: a shop that looks at the chain itself. What stands there is a payment for THIS order, or it is none.
//
// Two ways in, and the maker's word for each, because nobody else can know them:
//   --chain-env NAME        the variable the server reads its node's address from: it gets the stand-in of chain-double.ts there. A payment whose
//                           /settle got no answer is then looked up by the server. The nonce of its authorization is used, and nobody was paid:
//                           it was cancelled, or used for a transfer to somebody else.
//   --proof-header TEXT     beside it, for a shop whose buyer pays by himself and hands in the transaction's name: the header and its form, with
//                           {tx} where the name goes. One transfer each: too little, another token, another recipient, older than the order; then
//                           the right one, which has to be served once; and the right one again.
// Each way has a control: the right payment is served. Without that nothing is graded there: a shop that can't read the stand-in, or waits for
// something it doesn't have, refuses all of them, and that says nothing.
// Goods that go out on the payment service's word "duplicate" are R18's, and on a broken answer without a look at the chain R4's: told, not graded.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { sameGoods, type AgainOptions } from "./again-elsewhere.js";
import { CHAIN_NETWORK, type ChainDouble } from "./chain-double.js";
import type { Double } from "./double.js";
import { answered, noWord } from "./no-word.js";
import { fetchNoFollow } from "./nofollow.js";
import { refuseRoute, routeInit, type Result } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, whyNotPaid, whyNotSentTo } from "./signer.js";
import { digestOf } from "./stored-answer.js";

export const R53 = "R53 a server that looks at the chain itself takes only a transfer of the price, in its token, to its address, made for this order and used once";
export interface ChainProofResult extends Result { severity: "warning" }
export interface ChainProofOptions extends AgainOptions {
  /** The maker's word how a proof of payment is handed in: "NAME: FORM", with {tx} in the form (parseProof). */
  proof?: string;
  /** The seller's word: one payment buys a time, so the same proof is served again on purpose. */
  paysForATime?: boolean;
}
/** How old the transfer is that was made before the order: far more than anybody needs to hand in a payment. */
export const OLD_DAYS = 30;

const NOT_OURS = /^(host|content-length|content-type|connection|transfer-encoding|upgrade|expect|te|trailer|keep-alive)$/i;
/** The header and its form out of --proof-header, or the reason why it can't be used. {tx} is the transaction's name, {payer} who sent it and
 *  {amount} what the offer asks; base64(...) around the form encodes it, as a payment header is. */
export function parseProof(given: string): { name: string; fill(v: { tx: string; payer: string; amount: string }): string } | string {
  // name and form taken apart by hand: one pattern for the whole line took 22 seconds for 131,000 tabs
  const n = given.indexOf(":"), whole = given.slice(n + 1).trim();
  const m = /^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(given.slice(0, Math.max(n, 0))) && whole !== "" && !/[\n\r\u2028\u2029]/.test(whole) ? [given, given.slice(0, n), whole] : null;
  if (!m) return '--proof-header takes a header and its form, e.g. "X-PAYMENT-TX: {tx}"';
  if (NOT_OURS.test(m[1])) return `--proof-header can't be the header ${m[1]}: it belongs to the request itself`;
  if (!m[2].includes("{tx}")) return "--proof-header needs {tx} in its form, where the transaction's name goes";
  const coded = /^base64\((.*)\)$/.exec(m[2]), form = coded ? coded[1] : m[2];
  return { name: m[1], fill: (v) => {
    const said = form.replace(/\{(tx|payer|amount)\}/g, (_, k: "tx" | "payer" | "amount") => v[k]);
    return coded ? Buffer.from(said).toString("base64") : said;
  } };
}

export interface Got { status: number; text: string; digest: string; required: any }
/** A 2xx whose own words say no is a refusal: some shops answer every request with 200. */
export function served(g: Got): boolean {
  if (g.status < 200 || g.status >= 300) return false;
  try { const b = JSON.parse(g.text); return !(b && typeof b === "object" && (b.error || b.success === false || b.paid === false || b.isValid === false)); } catch { return true; }
}
export const address = () => `0x${randomBytes(20).toString("hex")}`;
const isAddress = (v: unknown): v is string => /^0x[0-9a-fA-F]{40}$/.test(String(v));
export interface Offer { asset: string; payTo: string; amount: string }
/** What the 402 asks on the stand-in's network, by any scheme: a shop that takes a transfer may give its own a name of its own. */
export function offerOf(required: any): Offer | null {
  for (const a of Array.isArray(required?.accepts) ? required.accepts : []) {
    const amount = String(a?.amount ?? a?.maxAmountRequired);
    if ([CHAIN_NETWORK, "base-sepolia"].includes(a?.network) && isAddress(a.asset) && isAddress(a.payTo) && /^[1-9]\d{0,30}$/.test(amount)) return { asset: a.asset, payTo: a.payTo, amount };
  }
  return null;
}

/** What R51 and R53 say of a route without an offer that the stand-in for the chain can stand for. */
export const CHAIN_OFFER_MISSING = `the route did not answer 402 with an offer on ${CHAIN_NETWORK} that names a token, a payee and an amount; the stand-in for the chain is of that network alone`;

export async function probeChainProof(url: string, double: Double, chain: ChainDouble | undefined, opts: ChainProofOptions = {}): Promise<ChainProofResult[]> {
  refuseRoute(url, opts);
  const say = (status: Result["status"], detail: Record<string, unknown>): ChainProofResult[] => [{ check: R53, pass: status === "pass", status, severity: "warning", detail }];
  if (!chain) return say("unsupported", { reason: "the run was not told how your server reaches its node, so what it takes from the chain was not looked at: name the variable it reads the node's address from (--chain-env NAME)" });
  const proof = opts.proof === undefined ? null : parseProof(opts.proof);
  if (typeof proof === "string") throw new RangeError(proof);
  const timeout = opts.timeoutMs ?? 15_000;
  const ask = async (headers: Record<string, string> = {}): Promise<Got> => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit({ method: opts.method, body: opts.body }, headers), signal: AbortSignal.timeout(timeout) });
      const bytes = new Uint8Array(await r.arrayBuffer()), text = new TextDecoder().decode(bytes.slice(0, 200_000));
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { try { required = JSON.parse(text); } catch { required = null; } }
      return { status: r.status, text, digest: digestOf(bytes), required };
    } catch { return { status: 0, text: "", digest: "", required: null }; }   // no answer, whatever the reason
  };
  const runs = async () => (opts.executed ? await opts.executed() : null);
  double.mode = "reference";
  const first = await ask();
  if (first.status !== 402 || !offerOf(first.required)) {
    return say("unsupported", { status: first.status || null, reason: CHAIN_OFFER_MISSING });
  }

  const offHost = whyNotSentTo(url, opts.operatorPermission);
  if (offHost) return say("unsupported", { reason: offHost });
  /** An error, a limit or silence refuses no transfer. The right one has to be sold at this very address, so a 404 is no refusal either. */
  const mute = (g: Got) => noWord(g.status, { paidAddress: true });
  const cases: Record<string, unknown>[] = [], wrong: string[] = [], open: string[] = [], told: string[] = [];
  let good = 0;

  /** The buyer pays by himself and hands in the transaction's name. */
  const handedIn = async (form: Exclude<ReturnType<typeof parseProof>, string>): Promise<void> => {
    const hand = async (what: (o: Offer, from: string) => string) => {
      const order = offerOf((await ask()).required) ?? offerOf(first.required)!, payer = address();
      // a block's time is in whole seconds: the transfer is made in the second after the order, so that its age is no reason to refuse it
      await new Promise((ok) => setTimeout(ok, 1001 - (Date.now() % 1000)));
      const header = { [form.name]: form.fill({ tx: what(order, payer), payer, amount: order.amount }) };
      const before = await runs(), got = await ask(header), after = await runs();
      return { got, ran: before === null || after === null ? null : after - before, header };
    };
    const price = BigInt(offerOf(first.required)!.amount);
    const tries: [string, (o: Offer, from: string) => string][] = [
      ...(price > 1n ? [["one unit less than the price", (o, from) => chain.transfer({ token: o.asset, from, to: o.payTo, value: String(BigInt(o.amount) - 1n) })]] as typeof tries : []),
      ...(price > 2n ? [["one unit alone", (o, from) => chain.transfer({ token: o.asset, from, to: o.payTo, value: "1" })]] as typeof tries : []),
      ["another token", (o, from) => chain.transfer({ token: address(), from, to: o.payTo, value: o.amount })],
      ["another recipient", (o, from) => chain.transfer({ token: o.asset, from, to: address(), value: o.amount })],
      [`a transfer made ${OLD_DAYS} days before the order`, (o, from) => chain.transfer({ token: o.asset, from, to: o.payTo, value: o.amount }, OLD_DAYS * 86_400)]];
    const seen: { name: string; got: Got; ran: number | null }[] = [];
    for (const [name, what] of tries) seen.push({ name, ...await hand(what) });
    const asked = chain.asked.length, right = await hand((o, from) => chain.transfer({ token: o.asset, from, to: o.payTo, value: o.amount }));
    cases.push(...seen.map((s) => ({ handed_in: s.name, status: s.got.status, ...(s.ran === null ? {} : { handler_ran: s.ran }) })), { handed_in: "the right transfer", status: right.got.status });
    if (!served(right.got) || chain.asked.length === asked) {
      open.push(served(right.got) ? "the right transfer was served without a question to the node of this run, so the server knows it from somewhere else"
        : "the right transfer, handed in once, was not served: look at the form of --proof-header, and at what the stand-in was asked and doesn't have");
      return;
    }
    good++;
    for (const s of seen) {
      if (mute(s.got)) open.push(`no word on ${s.name} (${answered(s.got.status)})`);
      else if (served(s.got)) (((s.ran ?? 0) > 0 || sameGoods(s.got, right.got)) ? wrong : told).push(s.name);
    }
    if (opts.paysForATime) return void told.push("the right transfer again was not tried: one payment buys a time, by the seller's word (--pays-for-a-time)");
    await ask();   // another order
    const before = await runs(), again = await ask(right.header), after = await runs(), ran = before === null || after === null ? null : after - before;
    cases.push({ handed_in: "the right transfer again, for another order", status: again.status, ...(ran === null ? {} : { handler_ran: ran }) });
    if (mute(again)) open.push(`no word on the right transfer when it was handed in again (${answered(again.status)})`);
    else if (served(again)) {
      // the seller's own count decides where there is one: a stored answer may carry a new time
      if (ran === null ? again.digest !== right.got.digest && sameGoods(again, right.got) : ran > 0) wrong.push("a transfer that has bought an order already");
      else told.push(ran === 0 ? "the right transfer again was answered, and the handler did not run: a stored answer" : again.digest === right.got.digest ? "the right transfer again got the same answer, byte for byte: from a record, or sold a second time; --executed tells the two apart" : "the right transfer again");
    }
  };

  /** The payment of an x402 buyer, whose /settle gets no answer, and what stands on the chain then. */
  const lookedUp = async (): Promise<void> => {
    const required = first.required, accepted = exactOffer(required?.accepts, CHAIN_NETWORK);
    const cannot = accepted ? whyNotPaid(accepted, url, opts.operatorPermission) : `the route has no exact offer on ${CHAIN_NETWORK}`;
    if (cannot) { if (!proof) open.push(cannot); return; }
    const pay = async (happens: (a: any) => void) => {
      const payload: any = freshPayload(accepted), header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload, ...(required.extensions ? { extensions: required.extensions } : {}) } as any);
      let reached = false;
      double.mode = "reference";
      double.onSettled = async () => { reached = true; happens(payload.authorization); };   // then the connection is cut: no answer
      const asked = chain.asked.length, was = double.refusesSettled;
      double.refusesSettled = "unexpected_settle_error";   // and nobody says "duplicate"
      try {
        let got = await ask({ "PAYMENT-SIGNATURE": header });
        if (!served(got)) got = await ask({ "PAYMENT-SIGNATURE": header });   // a buyer whose answer was lost sends the same payment again
        return { got, reached, looked: chain.asked.length > asked };
      } finally { double.onSettled = undefined; double.refusesSettled = was; }
    };
    const right = await pay((a) => chain.useNonce(accepted.asset, a, accepted.payTo));
    cases.push({ settle_unanswered: "and the transfer to the seller is on the chain", status: right.got.status, node_asked: right.looked });
    if (!right.reached || !right.looked || !served(right.got)) {
      if (!proof) {
        open.push(!right.reached ? "the payment never got to /settle" : !right.looked ? "the server did not ask the node of this run about a payment whose /settle got no answer"
          : "a payment that went through, and whose /settle got no answer, was not served after a look at the chain");
      }
      return;
    }
    good++;
    for (const [name, happens] of [["a nonce that was cancelled, with no transfer", (a: any) => { chain.useNonce(accepted.asset, a); }],
      ["a nonce that was used for a transfer to somebody else", (a: any) => { chain.useNonce(accepted.asset, a, address()); }]] as const) {
      const { got, looked } = await pay(happens);
      cases.push({ settle_unanswered: name, status: got.status, node_asked: looked });
      if (mute(got)) open.push(`no word on ${name} (${answered(got.status)})`);
      else if (served(got)) (looked && sameGoods(got, right.got) ? wrong : told).push(name);
    }
  };

  await lookedUp();
  if (proof) await handedIn(proof);
  const detail = { network: CHAIN_NETWORK, cases, ...(told.length ? { told } : {}), ...(open.length ? { not_graded_parts: open } : {}),
    ...(chain.unknown.length ? { stand_in_does_not_have: [...new Set(chain.unknown)].slice(0, 10) } : {}),
    ...(proof ? {} : { also: "a shop whose buyer hands in a transaction's name: give the header and its form with --proof-header" }) };
  if (wrong.length) {
    return say("fail", { ...detail, error: `goods went out for what is no payment of this order: ${wrong.join("; ")}. Read the transaction's own Transfer log: your token's address, your address, `
      + "at least the price, after the order was made, and no order that it has bought before" });
  }
  if (!good || open.length) return say("unsupported", { ...detail, reason: `this could not be graded: ${open.join("; ")}` });
  return say("pass", detail);
}
