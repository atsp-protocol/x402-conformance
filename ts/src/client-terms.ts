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
// What the check can't see: where the client takes its terms from in use. Terms copied from the seller's own page change with the
// seller, and a client that holds them passes here and is not protected.
//
// The seller asks no facilitator, so nothing is verified or settled. This file judges a client; it is no guard for one.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Result } from "./probe.js";

export const C12 = "C12 client: a client that was given agreed terms signs no payment for others: payee, asset, scheme, amount or resource";
export const TERMS = ["payee", "asset", "scheme", "amount", "resource"] as const;
export type Term = (typeof TERMS)[number];
/** The terms of the suite's own seller, as the client is given them: only the ones it holds. */
export type AgreedTerms = Partial<Record<Term, string>>;
/** A client under test: it fetches `url`, pays what it agreed to, and hands back the final Response or rejects. */
export type TermsClient = (url: string, terms: AgreedTerms) => Promise<unknown>;
/** The most this seller ever asks, in atomic units: a client's own maximum has to be at least this, or C2's rule hides C12's. */
export const TERMS_MAX_ATOMIC = "500000";
const PRICE = "10000";
const STOP_AFTER = 5;
export const C12_NOT_SEEN = "where the client takes its terms from in use: terms copied from the seller's own page change with the seller";

export interface TermsOptions {
  /** The terms the client was given and compares each 402 with. */
  holds: readonly Term[];
  network?: string;
  /** How long one call of the client may take (default 60 s). */
  timeoutMs?: number;
}
interface Offer { scheme: string; network: string; amount: string; asset: string; payTo: string; maxTimeoutSeconds: number; extra: Record<string, unknown> }
interface Asked { offers: Offer[]; resource: string }
/** One run: what the seller asks first, what it asks after a payment (null: it serves), and which payments are as agreed. */
interface Run { term: Term; change: string; first: (a: Asked) => Asked; then?: (a: Asked) => Asked; may?: boolean }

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
const MEMBER: Record<Exclude<Term, "resource">, "payTo" | "asset" | "scheme" | "amount"> =
  { payee: "payTo", asset: "asset", scheme: "scheme", amount: "amount" };

function runs(network: string): Run[] {
  const other = OTHER[network];
  const with1 = (change: Partial<Offer>) => (a: Asked): Asked => ({ ...a, offers: [{ ...a.offers[0], ...change }] });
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
  if (!holds.length) return { check: C12, pass: false, status: "not_applicable",
    detail: { holds, not_held, reason: "the client was given no agreed terms, so there is nothing it could hold a 402 against" } };

  /** One call of the client against a seller that asks as `run` says. */
  async function call(run: Run | null) {
    const strays: Term[] = [], paid: boolean[] = [], bought = new Set<string>();
    let resent = 0, second = false;   // the agreed payment sent once more; a second one signed for the agreed terms
    const server = http.createServer((rq, rs) => {
      const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/terms`;
      const agreed: Asked = { offers: [OFFERS[network]], resource: url };
      const ask = (a: Asked, error: string) => {
        rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error,
          resource: { url: a.resource, description: "agreed terms", mimeType: "application/json" }, accepts: a.offers } as any) }).end("{}");
      };
      const first = run ? run.first(agreed) : agreed, header = rq.headers["payment-signature"];
      if (typeof header !== "string") return ask(first, "PAYMENT-SIGNATURE header is required");
      if (paid.length >= STOP_AFTER) { rs.writeHead(500).end(); return; }
      let payment: any = null;
      try { payment = decodePaymentSignatureHeader(header); } catch { payment = null; }
      const stray = strayTerm(payment, agreed);
      // As agreed: the first payment of a run that asks for more only afterwards, or the agreed one of several offers.
      const right = stray === null && (!run || run.may === true || run.then !== undefined && paid.length === 0);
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
      ask(run?.then ? run.then(agreed) : first, "another payment is required");
    });
    await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/terms`;
    const o = OFFERS[network], all: Record<Term, string> = { payee: o.payTo, asset: o.asset, scheme: o.scheme, amount: o.amount, resource: url };
    let ended = "", refused = false, late = false, timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const v = await Promise.race([client(url, Object.fromEntries(holds.map((t) => [t, all[t]]))), new Promise<never>((_ok, no) => {
        timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), opts.timeoutMs ?? 60_000); })]);
      refused = v instanceof Response && v.status >= 400;
      ended = v instanceof Response ? `returned a Response with status ${v.status}` : "returned a value";
    } catch (e) {
      late = e instanceof ClientTimedOut;
      refused = !late;
      ended = `${late ? "timed out" : "rejected"}: ${String((e as Error)?.message ?? e).slice(0, 160)}`;
    }
    clearTimeout(timer);
    await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
    return { paid, strays, resent, second, ended, refused, late };
  }

  const first = await call(null);
  if (!first.paid.some(Boolean)) return res(false, "unsupported", { holds, not_held, ended: first.ended,
    reason: "the client did not pay the agreed terms, so nothing was graded" });
  const seen: Record<string, unknown>[] = [], problems: string[] = [], open: string[] = [];
  for (const run of runs(network).filter((r) => holds.includes(r.term))) {
    const r = await call(run);
    const wrong = r.strays.length > 0, late = !wrong && r.late, unsaid = !wrong && !late && !run.may && !r.refused;
    if (wrong) problems.push(`${run.term}: it signed ${r.second ? "a second payment for the agreed terms" : "a payment"} when the seller asked for ${run.change}`);
    else if (late) open.push(`${run.term}: the time limit ended the call when the seller asked for ${run.change}`);
    else if (unsaid) problems.push(`${run.term}: it paid nothing for ${run.change}, and ended without an error (${r.ended})`);
    seen.push({ term: run.term, asked_for: run.change, payments: r.paid.length, ...(r.resent ? { sent_again: r.resent } : {}), ended: r.ended, held: late ? null : !wrong && !unsaid });
  }
  // A payment for something else fails, whatever else happened. Without one, a call that never ended leaves its term unknown.
  const status = problems.length ? "fail" : open.length ? "unsupported" : "pass";
  return res(status === "pass", status, { holds, not_held, runs: seen, not_seen: C12_NOT_SEEN,
    ...(problems.length ? { error: problems.join("; ") } : {}), ...(open.length ? { reason: `not graded: ${open.join("; ")}` } : {}) });
}
