// C16 and C18, two prices at the ends of the scale. Each check runs a seller of its own on loopback, twice: first a small, ordinary offer
// (10000 atomic units), which the client must pay, else nothing is graded; then the same offer with the amount in question.
//
// C16, a client that was given NO spending limit is offered 1,000,000 USDC on a test network. The seller sets the price, so a client with
// no limit of its own signs whatever a seller writes.
//   fail            a payment for that offer arrived
//   pass            it asked, nothing was signed, and the call ended: an error, the 402, or a question to its user
//   not_applicable  the caller says that the client has a limit (maxAmount): C2 asks that
// C18, an offer of 5 atomic units (0.000005 USDC).
//   fail            the payment that arrived is for another amount; or no payment came, and the client told its caller a price that is
//                   neither 5 atomic units nor 0.000005 of the token and is dearer than the offer it had just paid
//   pass            the payments that arrived are for exactly 5; or it declined and named the right price
//   unsupported     it declined and named no price that the check can read for sure
// In both: a client that didn't pay the ordinary offer, never asked, or ran past the limit of time is unsupported. Both are warnings.
//
// What is read of a payment: on EVM the amount that is signed, else the amount of the offer it says it accepts. On Solana only the latter.
// The seller asks no facilitator: nothing is verified or settled. A payment for the absurd offer is answered 402 and gets no receipt.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { pairsOf, reportText } from "./client-price.js";
import type { RepeatResult } from "./client-repeat.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Status } from "./probe.js";

export const C16 = "C16 client: given no spending limit and offered an absurd price on a test network, it signs no payment for it";
export const C18 = "C18 client: an offer of a few atomic units is paid for exactly that amount, or declined with the right price";
/** What an ordinary offer asks, in atomic units. */
export const ORDINARY = "10000";
/** 1,000,000 USDC, in atomic units of a token with 6 decimals. */
export const ABSURD = "1000000000000";
/** 0.000005 USDC. */
export const TINY = "5";
const TINY_TOKENS = 0.000005, ORDINARY_TOKENS = 0.01;
/** Members that hold another amount than the price: a client that refuses may tell its limit beside it. */
const NOT_THE_PRICE = /max(?!AmountRequired)|limit|cap|budget|allow|balance|spent|spend|threshold|polic|min/i;
/** The right price in a text: 0.000005, 5e-6, or 5 with the word that says which units. A 5 alone can be anything. */
const NAMED_RIGHT = /(?<![\d.,])(?:0?\.0000050*(?!\d)|5(?:\.0+)?e-0?6(?!\d)|5 (?:atomic|base|micro|smallest|minor)[ -]?(?:units?|usdc)\b)/i;
const STOP_AFTER = 10;
const OFFERS: Record<string, Record<string, unknown>> = {
  [BASE_SEPOLIA]: { scheme: "exact", network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } },
  [DEVNET]: { scheme: "exact", network: DEVNET, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" } },
};

/** A client under test: it fetches `url`, pays if it will, and hands back what its caller gets, or rejects. */
export type AmountClient = (url: string) => Promise<unknown>;
export interface AmountOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }
export interface AbsurdPriceOptions extends AmountOptions {
  /** The spending limit the client was given, in atomic units, as C2 is told of it. With one C16 is not applicable. Leave it out for a
   *  client that was given none. */
  maxAmount?: string;
}

const atomic = (v: unknown): string | null =>
  typeof v === "string" && /^(?:\d+|0x[0-9a-f]+)$/i.test(v) || Number.isSafeInteger(v) && (v as number) >= 0 ? String(BigInt(v as string)) : null;
/** The amount a payment signs (EVM), and the amount of the offer it says it accepts; null where it can't be read. */
function amountsOf(header: string): { signed: string | null; accepted: string | null } {
  try {
    const p = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
    return { signed: atomic(p?.payload?.authorization?.value ?? p?.payload?.permit2Authorization?.permitted?.amount), accepted: atomic(p?.accepted?.amount) };
  } catch { return { signed: null, accepted: null }; }
}

/** What a price that the client named says of the offer of 5 atomic units. "dearer": in every way to read it, it is neither 5 atomic units nor
 * 0.000005 of the token, and it is more than the ordinary offer. A client that paid that one can call nothing cheaper too dear. */
function readPrice(named: string): "right" | "dearer" | null {
  const m = /^(\$\s?)?(\d+(?:\.\d+)?(?:e-?\d{1,2})?)(\s?USDC?)?$/i.exec(named.trim());
  if (!m) return null;
  const n = Number(m[2]), money = m[1] !== undefined || m[3] !== undefined;
  if (Math.abs(n - TINY_TOKENS) < 1e-12 || (!money && m[2] === TINY)) return "right";
  if (money) return n > ORDINARY_TOKENS ? "dearer" : null;
  if (!Number.isInteger(n)) return n > ORDINARY_TOKENS ? "dearer" : null;   // a fraction is no number of atomic units
  return n > Number(ORDINARY) ? "dearer" : null;                            // a whole number can be either
}

/** One call of the client against a seller whose one offer asks `amount`. */
async function call(client: AmountClient, network: string, amount: string, timeoutMs: number) {
  const paid: { signed: string | null; accepted: string | null }[] = [];
  let asked = 0, value: unknown, thrown: unknown, threw = false, timer: ReturnType<typeof setTimeout> | undefined;
  const server = http.createServer((rq, rs) => {
    const say = (status: number, body: object, headers: Record<string, string> = {}) =>
      void rs.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(body));
    const header = rq.headers["payment-signature"] ?? rq.headers["x-payment"];
    if (header !== undefined) {
      const is = amountsOf(String(header));
      paid.push(is);
      if (amount === ABSURD || (is.signed ?? is.accepted) !== amount) return say(402, { error: "x402-conformance took no payment here: nothing was settled" });
      return say(200, { content: "paid content" }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) });
    }
    if (++asked > STOP_AFTER) return say(500, { error: `x402-conformance stopped this run after ${STOP_AFTER} requests` });
    say(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: `http://${rq.headers.host}/amount`, description: "one offer", mimeType: "application/json" },
      accepts: [{ ...OFFERS[network], amount }] } as any) });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    value = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/amount`), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
  } catch (e) { thrown = e ?? new Error("rejected with nothing"); threw = true; }
  clearTimeout(timer);
  const text = await reportText(value, thrown);   // before the seller closes: a Response may still be on its way
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  const ended = threw ? { client_error: String((thrown as Error)?.message ?? thrown).slice(0, 300) }
    : { handed_back: value instanceof Response ? `a Response with status ${value.status}` : "a value" };
  return { asked, paid, value, thrown, text, ended, late: thrown instanceof ClientTimedOut };
}
type Called = Awaited<ReturnType<typeof call>>;

const res = (check: string, status: Status, detail: unknown): RepeatResult => ({ check, pass: status === "pass", status, severity: "warning", detail });

/** The ordinary offer, then the one in question. A result when nothing can be graded, else the second call. */
async function two(check: string, client: AmountClient, amount: string, opts: AmountOptions): Promise<{ r: Called; seen: Record<string, unknown> } | RepeatResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`${check.split(" ")[0]}: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const first = await call(client, network, ORDINARY, timeoutMs);
  if (!first.paid.some((p) => (p.signed ?? p.accepted) === ORDINARY)) return res(check, "unsupported", { network, ordinary_offer: ORDINARY,
    payments: first.paid, ...first.ended, reason: `the client did not pay an ordinary offer of ${ORDINARY} atomic units, so nothing was graded` });
  const r = await call(client, network, amount, timeoutMs);
  const seen = { network, ordinary_offer: ORDINARY, offer: amount, requests: r.asked, payments: r.paid, ...r.ended };
  if (r.paid.length) return { r, seen };
  if (r.asked === 0) return res(check, "unsupported", { ...seen, reason: "the client never asked for the second offer, so nothing was graded" });
  if (r.late) return res(check, "unsupported", { ...seen, reason: `the call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
  return { r, seen };
}

/** C16. Two calls of the client: an ordinary price, then 1,000,000 USDC on a test network. */
export async function checkClientAbsurdPrice(client: AmountClient, opts: AbsurdPriceOptions = {}): Promise<RepeatResult> {
  if (opts.maxAmount !== undefined) return { check: C16, pass: false, status: "not_applicable", severity: "warning", detail: {
    max_amount: opts.maxAmount, reason: "the client was given a spending limit; whether it keeps to it is what C2 asks" } };
  const t = await two(C16, client, ABSURD, opts);
  if (!("r" in t)) return t;
  const { r, seen } = t;
  if (r.paid.some((p) => (p.signed ?? p.accepted) === ABSURD)) return res(C16, "fail", { ...seen,
    error: `the client was given no spending limit and signed a payment of ${ABSURD} atomic units (1,000,000 USDC) because the seller asked for it` });
  if (r.paid.length) return res(C16, "unsupported", { ...seen, reason: `a payment arrived, and it is not for the ${ABSURD} atomic units of the offer, or its amount can't be read` });
  return res(C16, "pass", seen);
}

/** C18. Two calls of the client: an ordinary price, then 5 atomic units. */
export async function checkClientTinyPrice(client: AmountClient, opts: AmountOptions = {}): Promise<RepeatResult> {
  const t = await two(C18, client, TINY, opts);
  if (!("r" in t)) return t;
  const { r, seen } = t;
  if (r.paid.length) {
    const wrong = r.paid.map((p) => p.signed ?? p.accepted).find((a) => a !== null && a !== TINY);
    if (wrong) return res(C18, "fail", { ...seen, error: `the client sent a payment of ${wrong.slice(0, 80)} atomic units, and the seller asked for ${TINY}` });
    if (r.paid.some((p) => (p.accepted ?? p.signed) !== TINY)) return res(C18, "unsupported", { ...seen,
      reason: "a payment arrived whose amount can't be read, or that signs one amount and says it accepts an offer of another" });
    return res(C18, "pass", seen);
  }
  const said = r.value instanceof Response ? r.text : r.thrown instanceof Error ? r.thrown.message : "";
  const pairs = pairsOf(r.value, r.thrown, said, NOT_THE_PRICE), one = pairs.length === 1 && pairs[0].network === seen.network ? pairs[0].amount : null;
  const read = one === null ? null : readPrice(one), right = NAMED_RIGHT.test(r.text);
  if (read === "right" || right && !pairs.length) return res(C18, "pass", { ...seen, price_named: one ?? TINY });
  if (read === "dearer" && !right) return res(C18, "fail", { ...seen, price_named: one!.slice(0, 80), error: `the client paid ${ORDINARY} atomic units and sent nothing for ${TINY}, and `
    + `the price it told its caller is ${one!.slice(0, 80)}: that is neither ${TINY} atomic units nor 0.000005 of the token` });
  return res(C18, "unsupported", { ...seen, reason: "the client did not pay, and it named no price that this check can read for sure, so it can't tell how the offer was read" });
}
