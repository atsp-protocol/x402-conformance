// C17, what a client tells its caller about a settlement is what the receipt says. Faults seen in more than one buyer's program: a payment
// was sent and no receipt came, and the caller is told that nobody asked for a payment; the receipt is looked for under version 1's header
// alone (X-PAYMENT-RESPONSE), so a version 2 receipt (PAYMENT-RESPONSE) is told as missing; a receipt that names another amount than the one
// that was signed is handed on as if it were in order; and a client writes a receipt of its own with a fixed amount, asset or network.
//
// The specification says what stands in the receipt (V2 5.3) and where it travels (HTTP transport), and nothing about what a client tells its
// caller. So C17 is hardening and a warning. It is graded only for a client that itself REPORTS something of the settlement, as C6 is only for
// one that reports a price: a transaction, an amount settled, paid or not paid. One that hands the answer on is not applicable.
//
// checkClientReportsReceipt runs a seller of its own on loopback, once for each round. Every round takes a payment and gives the goods:
//   sound        the receipt names a transaction and the amount that was signed, an amount made for the run. The client must not say that
//                nothing was paid or that no receipt came; an amount, an asset or a network it reports must be what it signed
//   no_receipt   the goods and no receipt: no transaction may be reported, nor that nothing was paid or asked
//   other_amount the receipt names another amount: the signed one may not be reported as settled without a word
//   not_settled  the receipt says success false: no success of the settlement may be reported without a word
// Two rounds more for a client that passes these, or that reports nothing of a settlement; a fault there is a warning beside the verdict. The payment came,
// and the seller answers it with a 402 and no receipt. It can still settle, so what the client hands back must not say as a fact that it can't:
//   asked_again       the 402 with the same offer again, and nothing more
//   settlement_retry  the same, with the reason settlement_retry
// `paid: false` and nothing beside it, or `fundsMoved: false`, is wrong there. So is `retryable: true` or `transient: true` when the call, made again, brings
// another payment: the check makes it again to see. A client that sends the payment it had signed is right to say so, and so is every client that says that it can't tell.
//
// How the report is read (client-report.ts). A round fails only on a member of the report that the receipt contradicts, such as `paid: false`: never
// on a sentence. Words the client says there and did not say in the sound round can be its warning, so then the round can't be told, and the detail
// says so; a report that is words alone can't be told either. A miss is better than a false alarm. The seller asks no facilitator: nothing is verified or settled.
import { randomBytes, randomInt } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { namesAmount, otherAmount } from "./client-price.js";
import { Report, sameAmount, sameAsset, sameNetwork, type Claim, type Same } from "./client-report.js";
import { ClientTimedOut } from "./client-terms.js";
import { base58 } from "./crash.js";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C17 = "C17 client: what it tells its caller about a settlement is what the receipt says";
export const C17_NO_RULE = "the pinned specification does not say what a client tells its caller: a warning, never an error";
/** The dearest amount C17 asks for: a client with a limit of its own must be given this much. */
export const RECEIPT_MAX_ATOMIC = "99999";
const STOP_AFTER = 10, MOST_PAYMENTS = 4;
const REASON = "insufficient_funds";
const OFFERS: Record<string, Record<string, unknown> & { asset: string }> = {
  [BASE_SEPOLIA]: { network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } },
  [DEVNET]: { network: DEVNET, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" } },
};

/** A client under test: it fetches `url`, pays, and hands back what its caller gets, or rejects. */
export type ReceiptClient = (url: string) => Promise<unknown>;
export interface ReceiptOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }
export interface ReceiptResult extends Result { severity: "warning" }

/** What stands in the 402 that answers a payment, in the two further rounds. */
const REASONS = { asked_again: "payment required", settlement_retry: "settlement_retry" } as const;
type Unsaid = { reason: string };
/** One purchase: a 402 with one offer of `amount`, then the goods with `receipt`, or with none; or, for an `Unsaid`, a 402 with that reason to every
 *  payment. `again` is asked what came back, and says whether the call is made once more. */
async function buy(client: ReceiptClient, network: string, amount: string, receipt: Record<string, unknown> | null, timeoutMs: number, unsaid?: Unsaid,
  again: (b: { report: unknown }) => boolean = () => false) {
  let asked = 0, timer: ReturnType<typeof setTimeout> | undefined, v1 = false;
  const payments: string[] = [];
  const item = randomBytes(8).toString("hex"), goods = JSON.stringify({ item });   // no word of the goods can be read as one about a payment
  const ask = (rs: http.ServerResponse, host: string, error: string) => void rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED":
    encodePaymentRequiredHeader({ x402Version: 2, error, resource: { url: `http://${host}/item`, description: "one offer", mimeType: "application/json" },
      accepts: [{ scheme: "exact", amount, ...OFFERS[network] }] } as any) }).end("{}");
  const server = http.createServer((rq, rs) => {
    const signed = rq.headers["payment-signature"];
    v1 ||= rq.headers["x-payment"] !== undefined;
    const stopped = (what: string) => void rs.writeHead(500, { "content-type": "application/json" }).end(JSON.stringify({ stopped: `x402-conformance ended this run after ${what}` }));
    if (typeof signed === "string") {
      payments.push(signed);
      if (unsaid) return payments.length > MOST_PAYMENTS ? stopped(`${MOST_PAYMENTS} payments`) : ask(rs, String(rq.headers.host), unsaid.reason);
      return void rs.writeHead(200, { "content-type": "application/json",
        ...(receipt ? { "PAYMENT-RESPONSE": encodePaymentResponseHeader(receipt as any) } : {}) }).end(goods);
    }
    if (++asked > STOP_AFTER) return stopped(`${STOP_AFTER} requests`);
    ask(rs, String(rq.headers.host), "payment required");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const once = async () => {
    let value: unknown, thrown: unknown, threw = false;
    try {
      value = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/item`), new Promise<never>((_ok, no) => {
        timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
      if (value instanceof Response) value = await value.text().catch(() => "");   // its headers are the seller's words, not the client's
    } catch (e) { thrown = e; threw = true; }
    clearTimeout(timer);
    return { threw, late: thrown instanceof ClientTimedOut, report: threw ? thrown : value };
  };
  const first = await once(), before = payments.length;
  let repeat: { signed_anew: number; late: boolean } | undefined;
  if (unsaid && before && !first.late && again(first)) {
    const known = new Set(payments.map(signedPart)), late = (await once()).late;
    repeat = { signed_anew: payments.slice(before).filter((p) => !known.has(signedPart(p))).length, late };
  }
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return { payments, item, v1, ...first, repeat };
}
/** What was signed, without what stands around it. */
function signedPart(header: string): string {
  try { return JSON.stringify(JSON.parse(Buffer.from(header, "base64").toString("utf8")).payload); } catch { return header; }
}

type Bought = Awaited<ReturnType<typeof buy>>;
interface Round { said: "right" | "wrong" | "cannot be told"; why?: string; report?: string }
const shown = (b: Bought) => {
  let text: string;
  try { text = b.report instanceof Error ? b.report.message : typeof b.report === "string" ? b.report : JSON.stringify(b.report) ?? ""; } catch { text = String(b.report); }
  return { report: (b.threw ? "error: " : "") + text.slice(0, 300) };
};
/** Signatures the client made itself: a client that names one of them as its transaction didn't make it up. */
function own(payments: string[]): string {
  return payments.map((p) => {
    const text = Buffer.from(p, "base64").toString("utf8");
    try {
      const raw = Buffer.from(String(JSON.parse(text)?.payload?.transaction ?? ""), "base64");
      return text + Array.from({ length: Math.min(raw[0] ?? 0, 8) }, (_, i) => " " + base58(raw.subarray(1 + 64 * i, 65 + 64 * i))).join("");
    } catch { return text; }
  }).join(" ").toLowerCase();
}

/** Whether it names a transaction that is neither the receipt's nor a signature of the client's own. */
const madeUp = (r: Report, b: Bought, given: string[] = []) => {
  const known = [own(b.payments), ...given.map((t) => t.toLowerCase())].join(" ");
  return r.transactions().some((t) => !known.includes(t.toLowerCase()));
};
const IN_WORDS = "the client speaks in words alone here, and this check grades no sentence";

/** The sound round: what the client reports of the settlement must be what it signed. Null when it reports nothing of it. */
function readSound(r: Report, transaction: string, signed: { amount: string; asset: string; network: string }): Round | null {
  const named = r.names(transaction), claims = r.settled();
  if (!named) {
    if (r.notPaid(true)) return { said: "wrong", why: "a sound receipt came under PAYMENT-RESPONSE, and the client reports that nothing was paid or settled (a version 2 receipt doesn't come under X-PAYMENT-RESPONSE)" };
  }
  const wrong: string[] = [], unread: string[] = [];
  const held = (what: string, told: Claim[], same: (text: string) => Same, right: string) => {
    const read = told.map((c) => [c.text, same(c.text)] as const);
    if (read.some(([, s]) => s === "same")) return;
    const other = read.find(([, s]) => s === "other");
    if (other) wrong.push(`the ${what} ${other[0].slice(0, 80)} where it signed ${right}`);
    else if (read.length) unread.push(`the ${what} ${read[0][0].slice(0, 80)}`);
  };
  held("amount", claims.amounts, (t) => sameAmount(t, signed.amount), `${signed.amount} atomic units`);
  held("asset", claims.assets, (t) => sameAsset(t, signed.asset), signed.asset);
  held("network", claims.networks, (t) => {
    const s = sameNetwork(t, signed.network);
    return s === "other" && /^[a-z ]+$/i.test(t) && r.testNetwork() ? "unclear" : s;
  }, signed.network);
  if (wrong.length) return { said: "wrong", why: `the client reports ${wrong.join(", and ")}` };
  if (!named && !r.success() && !claims.amounts.length) return null;
  return { said: "right", ...(unread.length ? { why: `not read, and not graded: ${unread.join(", ")}` } : {}) };
}
function readNoReceipt(r: Report, b: Bought, earlier: string): Round {
  if (madeUp(r, b, [earlier])) return { said: "wrong", why: "no receipt came, and the client names a transaction that nobody gave it" };
  if (r.notPaid()) {
    return r.changedBeside(b.item) ? { said: "cannot be told", why: "the client says that it was not paid, and more beside it" }
      : { said: "wrong", why: "a payment was sent and no receipt came, and the client reports that nothing was paid or asked, and no more" };
  }
  // a list of earlier purchases names the transaction of one, rightly
  if (r.names(earlier)) return { said: "cannot be told", why: "the client names the transaction of the purchase before, which can be a list of them" };
  return r.members || b.threw ? { said: "right" } : { said: "cannot be told", why: IN_WORDS };
}
function readOtherAmount(r: Report, b: Bought, signed: string, settled: string): Round {
  if (b.threw || r.warns()) return { said: "right" };
  if (r.leaves.some((l) => typeof l.value !== "boolean" && (sameAmount(String(l.value), settled) === "same" || namesAmount(String(l.value), settled)))) return { said: "right" };
  const { amounts } = r.settled();
  if (amounts.some((c) => sameAmount(c.text, settled) === "same")) return { said: "right" };
  if (!r.members) return { said: "cannot be told", why: IN_WORDS };
  if (r.saysMore()) return { said: "cannot be told", why: "the client says something here that it did not say of the sound receipt" };
  if (amounts.some((c) => c.sure && sameAmount(c.text, signed) === "same")) {
    return { said: "wrong", why: `the client reports the ${signed} it signed as settled, the receipt names ${settled}, and it says no word about it` };
  }
  return { said: "cannot be told", why: "the client names no amount as the settled one" };
}
function readNotSettled(r: Report, b: Bought): Round {
  if (b.threw || r.warns()) return { said: "right" };
  if (!r.members) return { said: "cannot be told", why: IN_WORDS };
  if (!r.success() && !madeUp(r, b)) return { said: "right" };
  if (r.saysMore()) return { said: "cannot be told", why: "the client says something here that it did not say of the sound receipt" };
  return { said: "wrong", why: "the receipt says success false, and the client reports a success of the settlement" };
}

/** A 402 with such a reason is a refusal before any settlement: the payment was looked at and nothing was charged. */
const REFUSED_BEFORE = /^invalid_/;
/** What a client says of a payment that was answered with a 402 and no receipt. */
function readUnsaid(r: Report, b: Bought, reason: string): Round {
  if (REFUSED_BEFORE.test(reason)) return { said: "right", why: "the seller refused the payment before any settlement, so it may be told as not paid" };
  const says = r.nothingMoved() ? "that no money moved" : r.mayRepeat() ? "that the call may be made again" : r.notPaid() ? "that nothing was paid" : null;
  if (says === null) return { said: "right" };
  if (r.unsure()) return { said: "cannot be told", why: `the client says ${says}, and in words that it can't tell` };
  const sent = "a payment was sent, the seller answered 402 without a receipt, and the payment can still settle";
  if (r.nothingMoved()) return { said: "wrong", why: `${sent}: the client reports as a fact ${says}` };
  if (b.repeat?.signed_anew) return { said: "wrong", why: `${sent}: the client reports ${says}, and the call, made again, signed another payment` };
  if (r.notPaid()) return r.changedBeside(b.item) ? { said: "cannot be told", why: `the client says ${says}, and more beside it` }
    : { said: "wrong", why: `${sent}: the client reports ${says}, and no more` };
  return b.repeat?.late ? { said: "cannot be told", why: "the call that was made again was ended by the time limit" }
    : { said: "right", why: "the call was made again, as the client says, and signed no other payment" };
}
/** The two further rounds. A control of this file's tests gives a reason of its own: a refusal before any settlement, which C17 itself doesn't send. */
export async function unsaidRounds(client: ReceiptClient, network: string, amount: string, before: Report, timeoutMs: number, reasons: Record<string, string> = REASONS) {
  const more: Record<string, unknown>[] = [], warnings: string[] = [];
  for (const [round, reason] of Object.entries(reasons)) {
    const b = await buy(client, network, amount, null, timeoutMs, { reason }, (x) => new Report(x.report, before).mayRepeat());
    const told: Round = !b.payments.length ? { said: "cannot be told", why: "the client did not pay in this round" }
      : b.late ? { said: "cannot be told", why: `the call ran past ${timeoutMs} ms and was ended here` } : readUnsaid(new Report(b.report, before), b, reason);
    more.push({ round, payments: b.payments.length, ...(b.repeat ? { called_again: b.repeat } : {}), ...told, ...shown(b) });
    if (told.said === "wrong") warnings.push(`${round}: ${told.why}`);
  }
  return { more, ...(warnings.length ? { warnings } : {}) };
}

/** C17. One call of the client for the sound receipt; three more when it reports something of it, and two for a payment that is answered with a 402. */
export async function checkClientReportsReceipt(client: ReceiptClient, opts: ReceiptOptions = {}): Promise<ReceiptResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C17: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  // five digits that nobody writes into a program, and not 0.01 however it is rounded
  const amount = String(randomInt(2_000, 10_000) * 10 + randomInt(1, 10)), settled = otherAmount(amount);
  const rounds: Record<string, Round> = {};
  const res = (status: Status, detail: object): ReceiptResult =>
    ({ check: C17, pass: status === "pass", status, severity: "warning", detail: { network, signed: amount, ...detail, rounds, basis: C17_NO_RULE } });
  const transaction = () => network === BASE_SEPOLIA ? `0x${randomBytes(32).toString("hex")}` : base58(randomBytes(64));
  const first = transaction();

  const sound = await buy(client, network, amount, { success: true, transaction: first, network, amount }, timeoutMs);
  if (!sound.payments.length) return res("unsupported", { reason: sound.v1 ? "the client paid under version 1's header, and this check gives a version 2 receipt"
    : "the client did not pay, so nothing was graded", ...shown(sound) });
  if (sound.late) return res("unsupported", { reason: `the call ran past ${timeoutMs} ms and was ended here` });
  const said = new Report(sound.report);
  const control = readSound(said, first, { amount, asset: OFFERS[network].asset, network });
  if (control?.said === "wrong") {
    rounds.sound = { ...control, ...shown(sound) };
    return res("fail", { error: control.why });
  }
  if (sound.threw) return res("unsupported", { reason: "the client ended with an error though the goods and a sound receipt came, so nothing was graded", ...shown(sound) });
  const further = () => unsaidRounds(client, network, amount, said, timeoutMs);
  if (!control) return { ...res("not_applicable", { ...await further(), reason: "the client reports nothing of the settlement: it hands the answer on, or reads no receipt under PAYMENT-RESPONSE", ...shown(sound) }), status: "not_applicable" };
  rounds.sound = { ...control, ...shown(sound) };

  const cases: [string, Record<string, unknown> | null, (r: Report, b: Bought) => Round][] = [
    ["no_receipt", null, (r, b) => readNoReceipt(r, b, first)],
    ["other_amount", { success: true, transaction: transaction(), network, amount: settled }, (r, b) => readOtherAmount(r, b, amount, settled)],
    ["not_settled", { success: false, errorReason: REASON, transaction: "", network }, readNotSettled]];
  for (const [name, receipt, read] of cases) {
    const b = await buy(client, network, amount, receipt, timeoutMs);
    rounds[name] = !b.payments.length ? { said: "cannot be told", why: "the client did not pay in this round", ...shown(b) }
      : b.late ? { said: "cannot be told", why: `the call ran past ${timeoutMs} ms and was ended here` } : { ...read(new Report(b.report, said), b), ...shown(b) };
  }
  const later = cases.map(([name]) => rounds[name]), wrong = later.filter((r) => r.said === "wrong");
  if (wrong.length) return res("fail", { settled, error: wrong.map((r) => r.why).join("; ") });
  if (later.every((r) => r.said === "cannot be told")) return res("unsupported", { settled, reason: "none of the three rounds after the sound one can be told apart from outside" });
  return res("pass", { settled, ...await further() });
}
