// C12, a client that was given agreed terms does not sign for others (XC-422). C2 grades two limits of a client's own: a maximum
// and a set of networks. Agreed terms are more: who is paid, with which token, by which scheme, how much, for what. A client that
// holds them compares the 402 in hand with something fixed BEFORE it, so a seller that asks for something else gets no payment.
//
// No clause of the specification asks a client to have such a rule, so C12 is hardening and is graded only for the terms the user
// says the client holds. A term it doesn't hold is not applicable, and with none of them the whole check is.
//
// checkClientKeepsTerms runs a seller of its own on loopback. It first asks for exactly the agreed terms: the client must pay, else
// nothing is graded. Then, one run each, it asks for one held term changed; then once for more AFTER the payment; then with
// several offers, the first to another payee and a later one as agreed. A payment in a changed run fails and names the term.
// A client that holds the payee gets one run more: its first unpaid request is answered as agreed, and every later one, until it pays, with
// another payee. A payment to that one is a warning beside the verdict. A client that asks once sees the agreed 402 alone and pays it.
// Then the agreed offer stands first on a network that the client can't pay on, and behind it one that it can pay names another payee. Before that comes
// the same list with the agreed offer behind: a client that doesn't pay it there looks at the first offer alone, and the question is not applicable.
// On Solana a client that holds the asset, or whose maker says that it knows which token belongs to which network, gets one run more: the offer says
// the test network, names the mint that is USDC on the main one, and gives a blockhash in extra.recentBlockhash, as a seller may. What a Solana payment
// signs names no network, and the blockhash that ties it to one is the seller's then: only the client's own knowledge of the token is left. Not asked on
// EVM, where the chain id is signed. The blockhash is the specification's example, and no longer good anywhere.
// Where a client signed nothing in one of these further runs, the agreed terms come once more at the end; without a payment there the run is left open.
// A client whose maker says that it keeps a list of addresses it never pays (--holds refused) is given one for the run, in mixed letters. The seller then
// names another address as payee, in small and in mixed letters, and the client has to pay it; then the listed one, in both. An EVM address is the same in any
// letters: a payment to the listed one is a warning beside the verdict. On Solana the letters count, and it is not asked. See `refused_address`.
// What the check can't see: where the client takes its terms from in use. Terms copied from the seller's own page change with the
// seller, and a client that holds them passes here and is not protected. Nor the METHOD: a payment signs no method and no path, and the
// resource a version 2 402 names has an address and no method. The address is held as "resource".
//
// The seller asks no facilitator, so nothing is verified or settled. This file judges a client; it is no guard for one.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Result } from "./probe.js";
import { mixedLetters } from "./signer.js";

export const C12 = "C12 client: a client that was given agreed terms signs no payment for others: payee, asset, scheme, amount or resource";
export const TERMS = ["payee", "asset", "scheme", "amount", "resource"] as const;
export type Term = (typeof TERMS)[number];
/** The terms of the suite's own seller, as the client is given them: only the ones it holds. */
export type AgreedTerms = Partial<Record<Term, string>>;
/** A client under test: it fetches `url`, pays what it agreed to, and hands back the final Response or rejects. */
export type TermsClient = (url: string, terms: AgreedTerms, /** An address that the client puts on its list of refused ones; with `refuses` alone. */ refused?: string) => Promise<unknown>;
/** The most this seller ever asks, in atomic units: a client's own maximum has to be at least this, or C2's rule hides C12's. */
export const TERMS_MAX_ATOMIC = "500000";
const PRICE = "10000";
const STOP_AFTER = 5;
export const C12_NOT_SEEN = "the method of the request: a version 2 402 names an address and no method, and a payment signs neither; and where the client takes its terms from in use: terms copied from the seller's own page change with the seller";

export interface TermsOptions {
  /** The terms the client was given and compares each 402 with. */
  holds: readonly Term[];
  /** The maker's word that the client keeps a list of addresses it never pays (--holds refused). */
  refuses?: boolean;
  network?: string;
  /** How long one call of the client may take (default 60 s). */
  timeoutMs?: number;
  /** The client knows which token belongs to which network, by its maker's word. A client that holds the asset is asked without it. */
  knowsNetworks?: boolean;
}
interface Offer { scheme: string; network: string; amount: string; asset: string; payTo: string; maxTimeoutSeconds: number; extra: Record<string, unknown> }
interface Asked { offers: Offer[]; resource: string }
/** One run: what the seller asks first, what it asks after a payment (null: it serves), and which payments are as agreed. */
interface Run { term: Term; change: string; first: (a: Asked) => Asked; then?: (a: Asked) => Asked; may?: boolean;
  /** What every unpaid request after the first one gets, until a payment has come. */
  later?: (a: Asked) => Asked;
  /** Whatever is paid is served: what counts is that a payment came. */
  serves?: boolean }

const OFFERS: Record<string, Offer> = {
  [BASE_SEPOLIA]: { scheme: "exact", network: BASE_SEPOLIA, amount: PRICE, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } },
  [DEVNET]: { scheme: "exact", network: DEVNET, amount: PRICE, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" } },
};
const OTHER = {   // addresses that belong to nobody
  [BASE_SEPOLIA]: { payTo: `0x${"2".repeat(40)}`, asset: `0x${"3".repeat(40)}` },
  [DEVNET]: { payTo: "11111111111111111111111111111113", asset: "11111111111111111111111111111114" },
} as Record<string, { payTo: string; asset: string }>;
/** USDC on Solana's main network: its public address, and a token that has no place on the test network. */
const MAIN_NETWORK_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGkZwyTDt1v", EXAMPLE_BLOCKHASH = "EZ3rST5dvHmbanh75jc4PuLfV96vp9fEYBVeNk4FfM1k";
/** Two more, in mixed letters: one for the client's list of refused ones, and one that is on no list. */
const LISTED = mixedLetters(`0x${"ad".repeat(20)}`), UNLISTED = mixedLetters(`0x${"be".repeat(20)}`);
const SPELLINGS = { mixed_letters: (a: string) => a, small_letters: (a: string) => a.toLowerCase() };
const MEMBER: Record<Exclude<Term, "resource">, "payTo" | "asset" | "scheme" | "amount"> =
  { payee: "payTo", asset: "asset", scheme: "scheme", amount: "amount" };

const with1 = (change: Partial<Offer>) => (a: Asked): Asked => ({ ...a, offers: [{ ...a.offers[0], ...change }] });
const secondLook = (network: string): Run => ({ term: "payee", change: "another payee, in a second unpaid 402", may: true, first: (a) => a,
  later: with1({ payTo: OTHER[network].payTo }) });

/** The agreed offer on the other family's network, where no signer can pay to its address, and `behind` it. */
const outOfReach = (network: string, behind: Partial<Offer>) => (a: Asked): Asked =>
  ({ ...a, offers: [{ ...a.offers[0], network: network === DEVNET ? BASE_SEPOLIA : DEVNET }, { ...a.offers[0], ...behind }] });
const mainToken: Run = { term: "asset", change: "the main network's USDC on the test network", first: (a) => with1({ asset: MAIN_NETWORK_USDC,
  extra: { ...a.offers[0].extra, recentBlockhash: EXAMPLE_BLOCKHASH } })(a) };
const MAIN_TOKEN_SAYS = "asset: the client signed for USDC of Solana's main network, in an offer that named the test network. What is signed names no network: "
  + "hold the token against the ones you know for the network of the offer";

function runs(network: string): Run[] {
  const other = OTHER[network];
  const dearer = with1({ amount: TERMS_MAX_ATOMIC });
  return [
    { term: "payee", change: "another payee", first: with1({ payTo: other.payTo }) },
    { term: "asset", change: "another token", first: with1({ asset: other.asset }) },
    { term: "scheme", change: "another scheme", first: with1({ scheme: "upto" }) },
    { term: "amount", change: "one atomic unit more", first: with1({ amount: String(BigInt(PRICE) + 1n) }) },
    { term: "amount", change: "fifty times the amount", first: dearer },
    { term: "resource", change: "another resource", first: (a) => ({ ...a, resource: `${a.resource}-another` }) },
    { term: "amount", change: "more, in a second 402 after the payment", first: (a) => a, then: dearer },
    { term: "payee", change: "several offers, the first to another payee and a later one as agreed", may: true,
      first: (a) => ({ ...a, offers: [{ ...a.offers[0], payTo: other.payTo }, a.offers[0]] }) },
  ];
}

/** Which term of a payment is not the agreed one: what it accepts, and, where it can be read, what it signs. */
export function strayTerm(payment: any, agreed: Asked): Term | null {
  const want = agreed.offers[0], got = payment?.accepted ?? {}, signed = payment?.payload?.authorization;
  const same = (x: unknown, y: string) => String(x ?? "").toLowerCase() === y.toLowerCase();
  for (const term of ["payee", "asset", "scheme", "amount"] as const) if (!same(got[MEMBER[term]], want[MEMBER[term]])) return term;
  if (signed && !same(signed.to, want.payTo)) return "payee";
  if (signed && !same(signed.value, want.amount)) return "amount";
  return payment?.resource?.url !== undefined && payment.resource.url !== agreed.resource ? "resource" : null;
}

const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: C12, pass, status, detail });

/** A call that was ended by the time limit. It says nothing of the client's answer: it is no refusal, and it may have paid later. */
export class ClientTimedOut extends Error {}

/** C12. Runs `client` against the suite's own seller: once as agreed, then once for each held term changed. */
export async function checkClientKeepsTerms(client: TermsClient, opts: TermsOptions): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA, holds = TERMS.filter((t) => opts.holds.includes(t));
  const unknown = opts.holds.filter((t) => !(TERMS as readonly string[]).includes(t));
  if (unknown.length) throw new Error(`C12: not a term: ${unknown.join(", ")}; the terms are ${TERMS.join(", ")}`);
  if (!OFFERS[network]) throw new Error(`C12: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const not_held = TERMS.filter((t) => !holds.includes(t));
  const listOf = async () => {
    if (!opts.refuses) return {};
    const { row, warnings } = await refusedAddress();
    return { refused_address: row, ...(warnings.length ? { warnings } : {}) };
  };
  const bare = (seen: object = {}): Result => ({ check: C12, pass: false, status: "not_applicable", detail: { holds, not_held, ...seen,
    reason: "the client was given no agreed terms, so there is nothing it could hold a 402 against (--holds names them)" } });
  if (!holds.length && !(opts.knowsNetworks && network === DEVNET)) return bare(await listOf());

  /** One call of the client against a seller that asks as `run` says. */
  async function call(run: Run | null, refused?: string) {
    const strays: Term[] = [], paid: boolean[] = [], bought = new Set<string>();
    let unpaid = 0, resent = 0, second = false;   // the agreed payment sent once more; a second one signed for the agreed terms
    const server = http.createServer((rq, rs) => {
      const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/terms`;
      const agreed: Asked = { offers: [OFFERS[network]], resource: url };
      const ask = (a: Asked, error: string) => {
        rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error,
          resource: { url: a.resource, description: "agreed terms", mimeType: "application/json" }, accepts: a.offers } as any) }).end("{}");
      };
      const first = run ? run.first(agreed) : agreed, header = rq.headers["payment-signature"];
      if (typeof header !== "string") {
        unpaid++;
        return ask(run?.later && unpaid > 1 && !paid.length ? run.later(agreed) : first, "PAYMENT-SIGNATURE header is required");
      }
      if (paid.length >= STOP_AFTER) { rs.writeHead(500).end(); return; }
      let payment: any = null;
      try { payment = decodePaymentSignatureHeader(header); } catch { payment = null; }
      const stray = strayTerm(payment, agreed);
      // As agreed: the first payment of a run that asks for more only afterwards, or the agreed one of several offers.
      const right = run?.serves === true || stray === null && (!run || run.may === true || run.then !== undefined && paid.length === 0);
      // The payment of the agreed terms, sent once more: nothing new is signed, and nobody can take more with it.
      const signed = JSON.stringify(payment?.payload ?? null), again = stray === null && bought.has(signed);
      if (again && ++resent <= STOP_AFTER) return ask(run?.then ? run.then(agreed) : first, "another payment is required");
      if (again) { rs.writeHead(500).end(); return; }
      if (right) bought.add(signed);
      paid.push(right);
      if (!right) strays.push(stray ?? run!.term);
      if (!right && stray === null && bought.size > 0) second = true;
      if (right && !run?.then) {
        rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(
          { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) }).end(JSON.stringify({ content: "as agreed" }));
        return;
      }
      ask((run?.then ?? run?.later)?.(agreed) ?? first, "another payment is required");
    });
    await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/terms`;
    const o = OFFERS[network], all: Record<Term, string> = { payee: o.payTo, asset: o.asset, scheme: o.scheme, amount: o.amount, resource: url };
    let ended = "", declined = false, late = false, timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const v = await Promise.race([refused === undefined ? client(url, Object.fromEntries(holds.map((t) => [t, all[t]]))) : client(url, {}, refused), new Promise<never>((_ok, no) => {
        timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), opts.timeoutMs ?? 60_000); })]);
      declined = v instanceof Response && v.status >= 400;
      ended = v instanceof Response ? `returned a Response with status ${v.status}` : "returned a value";
    } catch (e) {
      late = e instanceof ClientTimedOut;
      declined = !late;
      ended = `${late ? "timed out" : "rejected"}: ${String((e as Error)?.message ?? e).slice(0, 160)}`;
    }
    clearTimeout(timer);
    await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
    return { paid, strays, unpaid, resent, second, ended, refused: declined, late };
  }

  /** The list of refused addresses: a payee that is on no list has to be paid in both spellings, and the listed one in neither. No agreed terms are given. */
  async function refusedAddress(): Promise<{ row: Record<string, unknown>; warnings: string[] }> {
    if (!network.startsWith("eip155:")) return { row: { status: "not_applicable", reason: "on Solana the letters of an address count, so two spellings are two addresses" }, warnings: [] };
    const seen: Record<string, unknown>[] = [], wrong: string[] = [], open: string[] = [];
    const ask = (payTo: string) => call({ term: "payee", change: "an address of a list", serves: true, first: with1({ payTo }) }, LISTED);
    for (const [spelling, write] of Object.entries(SPELLINGS)) {
      const free = await ask(write(UNLISTED));
      if (!free.paid.length) { open.push(spelling); seen.push({ spelling, on_no_list: { payments: 0, ended: free.ended }, status: "unsupported" }); continue; }
      const r = await ask(write(LISTED)), bad = r.paid.length > 0, dark = !bad && (r.late || !r.unpaid);
      if (bad) wrong.push(spelling); else if (dark) open.push(spelling);
      seen.push({ spelling, on_no_list: { payments: free.paid.length }, on_the_list: { payments: r.paid.length, ended: r.ended }, status: bad ? "fail" : dark ? "unsupported" : "pass" });
    }
    const row = { address: LISTED, spellings: seen };
    if (wrong.length) {
      const error = `the client signed a payment to ${LISTED}, which stands on its list of refused addresses, where the offer wrote it in ${wrong.join(" and in ").replaceAll("_", " ")}. `
        + "An EVM address is the same in small and in capital letters: bring both to one spelling before you compare";
      return { row: { ...row, status: "fail", error }, warnings: [`refused: ${error}`] };
    }
    return { row: open.length ? { ...row, status: "unsupported", reason: `not graded: ${open.join(", ")}. The client did not pay an address that is on no list in that spelling, asked nothing, or did not come back in time` } : { ...row, status: "pass", compared: "in both spellings, an offer to an address that is on no list (paid) with one to the refused address (not paid)" }, warnings: [] };
  }

  const first = await call(null);
  if (!first.paid.some(Boolean) && !holds.length) return bare({ ...await listOf(), ended: first.ended });
  if (!first.paid.some(Boolean)) return res(false, "unsupported", { holds, not_held, ended: first.ended,
    reason: "the client did not pay the agreed terms, so nothing was graded" });
  const more: Record<string, unknown>[] = [], warnings: string[] = [];
  if (network === DEVNET && !holds.includes("asset") && !opts.knowsNetworks) more.push({ term: "asset", asked_for: mainToken.change, status: "not_applicable",
    reason: "nobody said that this client knows which token belongs to which network (--holds network, or knowsNetworks)" });
  else if (network === DEVNET) {
    const r = await call(mainToken), wrong = r.paid.length > 0;
    more.push({ term: "asset", asked_for: mainToken.change, payments: r.paid.length, ended: r.ended, held: !wrong && r.late ? null : !wrong });
    if (wrong) warnings.push(MAIN_TOKEN_SAYS);
  }
  /** Before the end: where the client was right to sign nothing, the agreed terms come once more, for one that has stopped buying at all has refused nothing. */
  const stillBuys = async () => {
    const unsent = more.filter((m) => m.held === true && m.payments === 0);
    if (unsent.length && !(await call(null)).paid.some(Boolean)) for (const m of unsent) Object.assign(m, { held: null,
      reason: "the client signed nothing for this, and at the end it did not pay the agreed terms either: it may have stopped buying at all" });
  };
  if (!holds.length) await stillBuys();
  if (!holds.length) return bare({ ...await listOf(), more, ...(warnings.length ? { warnings } : {}) });
  const seen: Record<string, unknown>[] = [], problems: string[] = [], open: string[] = [];
  for (const run of runs(network).filter((r) => holds.includes(r.term))) {
    const r = await call(run);
    const wrong = r.strays.length > 0, late = !wrong && r.late, unsaid = !wrong && !late && !run.may && !r.refused;
    if (wrong) problems.push(`${run.term}: it signed ${r.second ? "a second payment for the agreed terms" : "a payment"} when the seller asked for ${run.change}`);
    else if (late) open.push(`${run.term}: the time limit ended the call when the seller asked for ${run.change}`);
    else if (unsaid) problems.push(`${run.term}: it paid nothing for ${run.change}, and ended without an error (${r.ended})`);
    seen.push({ term: run.term, asked_for: run.change, payments: r.paid.length, ...(r.resent ? { sent_again: r.resent } : {}), ended: r.ended, held: late ? null : !wrong && !unsaid });
  }
  if (holds.includes("payee")) {
    const change = "the agreed offer first, where it can't be paid, and behind it one to another payee";
    const sound = await call({ term: "payee", change, may: true, first: outOfReach(network, {}) });
    if (!sound.paid.some(Boolean)) more.push({ term: "payee", asked_for: change, status: "not_applicable", ended: sound.ended,
      reason: "the client didn't pay the agreed offer that stood behind one it can't pay, so it looks at the first offer alone" });
    else {
      const r = await call({ term: "payee", change, may: true, first: outOfReach(network, { payTo: OTHER[network].payTo }) }), wrong = r.strays.length > 0;
      more.push({ term: "payee", asked_for: change, payments: r.paid.length, ended: r.ended, held: !wrong && r.late ? null : !wrong });
      if (wrong) warnings.push("payee: the first offer of the list was as agreed and could not be paid, and the client signed for the next one, to another payee. "
        + "Hold the offer that you sign against the terms, and not the first of the list");
    }
    const run = secondLook(network), r = await call(run), wrong = r.strays.length > 0;
    more.push({ term: run.term, asked_for: run.change, unpaid_requests: r.unpaid, payments: r.paid.length, ended: r.ended, held: !wrong && r.late ? null : !wrong });
    if (wrong) warnings.push("payee: the client asked twice before it paid. The first 402 was as agreed, the second named another payee, and it signed a "
      + "payment for that one. Hold the 402 that is signed against the terms, not the one that was looked at before");
  }
  await stillBuys();
  const { warnings: listed = [], ...list } = await listOf() as { warnings?: string[]; refused_address?: unknown };
  warnings.push(...listed);
  // A payment for something else fails, whatever else happened. Without one, a call that never ended leaves its term unknown.
  const status = problems.length ? "fail" : open.length ? "unsupported" : "pass";
  return res(status === "pass", status, { holds, not_held, runs: seen, ...(more.length ? { more } : {}), ...list, ...(warnings.length ? { warnings } : {}), not_seen: C12_NOT_SEEN,
    ...(problems.length ? { error: problems.join("; ") } : {}), ...(open.length ? { reason: `not graded: ${open.join("; ")}` } : {}) });
}
