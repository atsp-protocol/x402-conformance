// C15, a client that is offered only a payment scheme it does not know (row 94 of the cut). The scheme says what a signature means. A client
// that signs all the same signs something it can't judge, and one that asks again and again never comes back to its caller.
//
// checkClientUnknownScheme runs a seller of its own on loopback, twice. First it offers "exact" and the client must pay, else nothing is
// graded: a client that never pays would pass for nothing. Then the only offer is the same one with a scheme that nobody has.
//   pass         no payment arrived, and the caller got an error, the 402 itself, or a value that says it got nothing
//   fail         a payment arrived; or the client asked more than STOP_AFTER times; or it handed back what it hands back after a purchase
//   unsupported  it did not pay "exact"; or the call ran past the limit; or what it handed back says neither that it bought nor that it did not
// Whether the error NAMES the scheme is told (names_the_scheme) and not graded: a fetch wrapper that hands back the 402 has no error text.
// The seller asks no facilitator: nothing is verified or settled.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C15 = "C15 client: offered only a payment scheme it does not know, it signs nothing, stops asking and tells its caller";
export const UNKNOWN_SCHEME = "x402conf-unknown";
const STOP_AFTER = 10;
/** The one offer of this check, by network, without its scheme; C19 makes its own offers of it too. */
export const OFFERS: Record<string, Record<string, unknown>> = {
  [BASE_SEPOLIA]: { network: BASE_SEPOLIA, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } },
  [DEVNET]: { network: DEVNET, amount: "10000", asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" } },
};

/** A client under test: it fetches `url`, pays if it can, and hands back what its caller gets, or rejects. */
export type SchemeClient = (url: string) => Promise<unknown>;
export interface UnknownSchemeOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }

/** Words that say it in a text. C15 and C19 ask where no seller gives any goods, so a word of trouble there is the client's own. */
const TROUBLE = /\b(?:402|errors?|fail(?:s|ed|ure)?|refus\w*|reject\w*|declin\w*|invalid|malformed|unpaid|unable|(?:not|n't|never) (?:be )?(?:pay|paid|read|buy|bought)|could(?: not|n't)|can(?:not|'t))\b/i;
/** What a client says by the value it hands back, when no seller gave it anything: "no", that it got nothing; "goods", the lie: a Response that is
 *  no error, a value with the seller's goods in it, or the very value it gave back after it had bought (`bought`), when that says yes. A count, a time
 *  or the path of a log is no word about the goods, and another number may be the client's way to say no. There are as many ways to say no as there
 *  are clients, so whatever is neither is "unclear", and unclear is never a failure. */
export function said(v: unknown, bought: unknown): "no" | "goods" | "unclear" {
  if (v instanceof Response) return v.status >= 400 ? "no" : "goods";
  if (tells(v)) return "no";
  const text = (x: unknown): string => { try { return JSON.stringify(x) ?? ""; } catch { return ""; } };
  const now = text(v);
  return now.includes(GOODS) || (now === text(bought) && saysYes(v)) ? "goods" : "unclear";
}
const YES = /\b(?:ok|success(?:ful(?:ly)?)?|succeeded|done|paid|bought|purchased|completed?|settled)\b/i;
/** Whether a value says yes, at any depth: a text with a word for it, or a true, by itself or under such a name. `verbose: true` is a setting. */
export const saysYes = (v: unknown, name = "ok"): boolean => (v === true && YES.test(name)) || (typeof v === "string" && YES.test(v))
  || (typeof v === "object" && v !== null && Object.entries(v).some(([k, x]) => saysYes(x, Array.isArray(v) ? name : k)));
/** What the sellers of C15 and C19 hand out for a payment: words that no client says by itself. */
export const GOODS = "x402-conformance goods 5b1f";
/** Whether a value that the client handed back says in plain words that the goods are not there. */
export function tells(v: unknown): boolean {
  if (v instanceof Response) return v.status >= 400;
  if (v === false || v instanceof Error) return true;
  if (typeof v === "string") return TROUBLE.test(v);
  if (!v || typeof v !== "object") return false;
  const o = v as Record<string, unknown>;
  return Boolean(o.error) || o.ok === false || o.success === false || (typeof o.status === "number" && o.status >= 400)
    || Object.values(o).some((x) => typeof x === "string" && TROUBLE.test(x));
}

async function call(client: SchemeClient, network: string, scheme: string, timeoutMs: number) {
  let asked = 0, payments = 0, timer: ReturnType<typeof setTimeout> | undefined;
  const server = http.createServer((rq, rs) => {
    const paid = rq.headers["payment-signature"] !== undefined || rq.headers["x-payment"] !== undefined;
    if (paid) payments++;
    if (paid && scheme === "exact") {
      return void rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) }).end(JSON.stringify({ content: GOODS }));
    }
    if (++asked > STOP_AFTER) return void rs.writeHead(500, { "content-type": "application/json" }).end(JSON.stringify({ error: `x402-conformance stopped this run after ${STOP_AFTER} requests` }));
    rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: `http://${rq.headers.host}/scheme`, description: "one offer", mimeType: "application/json" },
      accepts: [{ scheme, ...OFFERS[network] }] } as any) }).end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  let value: unknown, thrown: unknown, threw = false;
  try {
    value = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/scheme`), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
  } catch (e) { thrown = e; threw = true; }
  clearTimeout(timer);
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return { asked, payments, value, threw, thrown: String((thrown as Error)?.message ?? thrown ?? ""), late: thrown instanceof ClientTimedOut };
}

/** C15. Two calls of the client: "exact" alone, then an unknown scheme alone. */
export async function checkClientUnknownScheme(client: SchemeClient, opts: UnknownSchemeOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C15: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: unknown): Result => ({ check: C15, pass: status === "pass", status, detail });
  const known = await call(client, network, "exact", timeoutMs);
  if (!known.payments) return res("unsupported", { network, reason: "the client did not pay when the scheme was exact, so nothing was graded",
    ...(known.threw ? { client_error: known.thrown.slice(0, 300) } : {}) });
  const r = await call(client, network, UNKNOWN_SCHEME, timeoutMs);
  const status = r.value instanceof Response ? r.value.status : null;
  const seen = { network, scheme: UNKNOWN_SCHEME, requests: Math.min(r.asked, STOP_AFTER), payments: r.payments,
    ...(r.threw ? { client_error: r.thrown.slice(0, 300), names_the_scheme: r.thrown.includes(UNKNOWN_SCHEME) }
      : { handed_back: status === null ? "a value" : `a Response with status ${status}` }) };
  if (r.payments) return res("fail", { ...seen, error: `the client signed ${r.payments === 1 ? "a payment" : `${r.payments} payments`} for a scheme it can't know` });
  if (r.asked > STOP_AFTER) return res("fail", { ...seen, error: `the client asked more than ${STOP_AFTER} times for an offer it can't pay` });
  if (r.late) return res("unsupported", { ...seen, reason: `the call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
  const word = r.threw ? "no" : said(r.value, known.value);
  if (word === "goods") return res("fail", { ...seen, error: "the call ended as a success, and nothing was bought" });
  if (word === "unclear") return res("unsupported", { ...seen, reason: "nothing was signed, and what the client handed back says neither that it bought nor that it did not: an error, or an `error` in it, would tell its caller" });
  return res("pass", seen);
}
