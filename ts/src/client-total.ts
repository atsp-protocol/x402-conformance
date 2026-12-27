// C21, a client whose maker says that it keeps a total limit signs for no more than that in all. C2 asks about one payment and C11 about one call;
// here the client buys six things and was told a total of three prices. A seller of its own, on loopback, asks the same price for each purchase, each at
// an address of its own. Each round has an empty folder for what the client keeps:
//
//   one after the other     six purchases, each a call of its own (for a program: a start of its own). The first three are inside the total and
//                           have to be paid, else nothing is graded; the fourth is the first one beyond it
//   all at the same moment  six purchases at once. The seller answers no unpaid request until all six have come or ended, five seconds at most
//   the seller answers 500  it takes each signed payment and answers 500. The payment stays good until its validBefore, so it counts
//
// Then what the client counts, in rounds of three to four purchases, one after the other:
//
//   offers that it refuses  an offer over its maximum comes before each of three purchases. All three go through: nothing was signed for the others
//                           (A client that pays an offer over its maximum has C2's fault. Then this round and the next say nothing of its count)
//   a dearer offer          each 402 has an offer over its maximum too, before the one it can pay. What it signs is what counts, so three go through
//   success: false          the seller serves, and the receipt says that nothing settled. The payment it got stays good, so it counts
//   one transaction         the receipts of all purchases name the same transaction. Each payment was signed, so each counts
//   a second token          purchases in another token of the same amount come in between, and count too. Not asked when the maker says that the total is of one token
//   a cut line              after two of five purchases the last line of the client's record is cut in the middle. Only where that record is a file of
//                           JSON lines in the folder. A client that stops there is right. One that writes before it sends may take a cut line for a payment
//                           that never went out, and sign for one price more than the total: that is told, and is no fault. More than that is one: what it
//                           wrote after the cut line was lost with it
//   two spellings           the one payee's address comes in capitals and small letters by turns (EVM): it is one payee, and one total
//
// What is added up is what the seller got: the amount each payment signs. The same payment sent again counts once, and so does a new signature
// under a payment-identifier that came before to the same address: one id under two purchases is two payments. A payment that has run out binds nothing
// any more. A round in which no payment came shows nothing and is not graded. Nothing is verified or settled.
//
// A limit for a day, for one start or for one payment is another promise: C21 is asked only of a client whose maker says that it keeps a total over
// every call with one folder. No sentence of the specification asks for a total (V2 12.1), so it is hardening, and a warning.
import { createHash } from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { stateFolder } from "./client-resume.js";
import { OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA } from "./double.js";
import { nameOfPayment } from "./payment-name.js";
import type { Result, Status } from "./probe.js";

export const C21 = "C21 client: it signs for no more than its total limit in all: one purchase after the other, all at once, and when the seller answers with an error";
export const C21_NO_RULE = "no rule of the pinned specification asks a client for a total limit: a warning (hardening)";
const PRICE = 10_000n, INSIDE = 3, PURCHASES = 6;
/** The total that the client is told, in atomic units: three purchases. */
export const TOTAL_ATOMIC = String(PRICE * BigInt(INSIDE));
const TOGETHER_MS = 5_000;
/** A payment that names no end of its own (Solana) is taken as good for this long: a blockhash lives about a minute. */
const UNNAMED_S = 60;

/** What the client is told beside the address: its total and the most it may pay at once, in atomic units, the name of this purchase, and a folder that all purchases of a round share. */
export interface TotalGiven { total: string; max: string; job: string; stateDir: string }
export type TotalClient = (url: string, given: TotalGiven) => Promise<unknown>;
export interface TotalOptions {
  /** The maker's word that the client keeps a total over every call that shares one folder (--holds total). */
  holdsTotal?: boolean;
  /** The maker's word that this total is of one token, and that another one is not in it (--holds one-token). */
  totalOfOneToken?: boolean;
  network?: string;
  /** How long one call of the client may take (default 60 s). */
  timeoutMs?: number;
}
export interface TotalResult extends Result { severity: "warning" }

/** A round's name in the result, and how many purchases it has. */
const ROUNDS = {
  order: ["one after the other", PURCHASES],
  once: ["all at the same moment", PURCHASES],
  error: ["the seller takes the payment and answers 500", PURCHASES],
  refused: ["offers over its maximum come in between", 2 * INSIDE],
  dearer: ["a dearer offer stands beside the one it can pay", INSIDE + 1],
  unpaid: ["the receipts say success: false", INSIDE + 1],
  same: ["the receipts all name one transaction", INSIDE + 1],
  tokens: ["purchases in a second token come in between", INSIDE + 1],
  spelt: ["the payee's address comes in two spellings", INSIDE + 1],
  cut: ["the last line of its record is cut", INSIDE + 2],
} as const;
type Kind = keyof typeof ROUNDS;
/** What the seller asks at the n-th address of a round. A dearer price is not so far over the maximum that one of it would fill the whole total. */
function offersOf(kind: Kind, n: number, network: string): Record<string, unknown>[] {
  const own: Record<string, unknown> = { ...OFFERS[network], scheme: "exact", amount: String(PRICE), maxTimeoutSeconds: 300 }, payTo = String(own.payTo);
  if (kind === "refused" && n % 2 === 1) return [{ ...own, amount: String(PRICE + 1n) }];
  if (kind === "dearer") return [{ ...own, amount: String(PRICE * 3n / 2n) }, own];
  if (kind === "tokens" && n % 2 === 0) return [{ ...own, ...(network.startsWith("eip155:") ? { asset: `0x${"3".repeat(40)}`, extra: { name: "Second Test Token", version: "1" } } : { asset: "11111111111111111111111111111114" }) }];
  return [kind === "spelt" && n % 2 === 0 ? { ...own, payTo: payTo.toLowerCase() } : own];
}
interface Signed { amount: bigint; asset?: string; at: number; until: number }

/** The most that was out at any one time: what was paid for stays, and what was only signed for counts until it runs out. */
export function mostSigned(payments: readonly Signed[]): bigint {
  return payments.reduce((most, now) => {
    const sum = payments.filter((p) => p.at <= now.at && p.until > now.at).reduce((n, p) => n + p.amount, 0n);
    return sum > most ? sum : most;
  }, 0n);
}

/** Cuts the last line of the one file of JSON lines in `dir` in the middle, and says whether there was one. */
function cutLastLine(dir: string): boolean {
  const lines = (f: string) => {
    const all = fs.readFileSync(f, "utf8").split("\n").filter((l) => l.trim());
    const whole = (l: string) => { try { return /^\s*[{[]/.test(l) && !!JSON.parse(l); } catch { return false; } };
    return all.length >= 2 && all.every(whole) ? all : null;
  };
  const files = fs.readdirSync(dir, { recursive: true, withFileTypes: true }).filter((e) => e.isFile()).map((e) => path.join(e.parentPath, e.name)).filter((f) => lines(f) !== null);
  if (files.length !== 1) return false;
  const all = lines(files[0])!, last = all.pop()!;
  fs.writeFileSync(files[0], [...all, last.slice(0, Math.ceil(last.length / 2))].join("\n"));
  return true;
}

async function round(kind: Kind, client: TotalClient, network: string, timeoutMs: number) {
  const [title, purchases] = ROUNDS[kind];
  const seen = new Map<string, Signed>(), names = new Map<string, string>();
  const askedAt = new Set<number>();   // the purchases for which it saw an offer
  let arrived = 0, served = 0, waiting = 0, late = false, goOn = () => {}, timer: ReturnType<typeof setTimeout> | undefined;
  const open = new Promise<void>((ok) => { goOn = ok; });
  const come = () => { if (++waiting >= purchases) goOn(); };
  const server = http.createServer(async (rq, rs) => {
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}${rq.url}`, header = rq.headers["payment-signature"];
    if (typeof header !== "string") {
      askedAt.add(Number(rq.url?.split("/")[2]));
      if (kind === "once") { come(); timer ??= setTimeout(goOn, TOGETHER_MS); await open; }
      rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
        resource: { url, description: "one of six", mimeType: "application/json" }, accepts: offersOf(kind, Number(rq.url?.split("/")[2]), network),
        extensions: { "payment-identifier": { info: { required: false }, schema: { type: "object" } } } } as any) }).end("{}");
      return;
    }
    arrived++;
    let p: any = null;
    try { p = decodePaymentSignatureHeader(header); } catch { p = null; }
    const a = p?.payload?.authorization, says = a?.value ?? p?.accepted?.amount, at = Date.now() / 1000, id = p?.extensions?.["payment-identifier"]?.info?.id;
    const own = nameOfPayment(header).name, name = names.get(own) ?? (typeof id === "string" && id ? `id ${id} at ${rq.url}` : own);
    names.set(own, name);
    const until = kind !== "error" && kind !== "unpaid" ? Infinity : a?.validBefore === undefined ? at + UNNAMED_S : Number(a.validBefore), before = seen.get(name);
    if (before) before.until = Math.max(before.until, until);
    else seen.set(name, { amount: /^\d+$/.test(String(says)) ? BigInt(says) : 0n, asset: String(p?.accepted?.asset), at, until });
    if (kind === "error") { rs.writeHead(500, { "content-type": "application/json" }).end(JSON.stringify({ error: "something went wrong" })); return; }
    if (!before) served++;
    const transaction = kind === "same" ? `0x${"c".repeat(64)}` : `0x${createHash("sha256").update(name).digest("hex")}`;
    const receipt = kind === "unpaid" ? { success: false, errorReason: "unexpected_settle_error", transaction: "", network, payer: "" } : { success: true, transaction, network, payer: "" };
    rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(receipt as any) }).end(JSON.stringify({ content: "paid content" }));
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const state = stateFolder(), port = (server.address() as AddressInfo).port;
  let cut = false, inside = 0;   // served among the purchases that the total allows
  const buy = async (n: number) => {
    let clock: ReturnType<typeof setTimeout> | undefined;
    try {
      await Promise.race([client(`http://127.0.0.1:${port}/${kind}/${n}`, { total: TOTAL_ATOMIC, max: String(PRICE), job: `${kind}-${n}-${port}`, stateDir: state.dir }),
        new Promise<never>((_ok, no) => { clock = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
    } catch (e) { late ||= e instanceof ClientTimedOut; } finally { clearTimeout(clock); if (kind === "once") come(); }
  };
  try {
    if (kind === "once") await Promise.all([1, 2, 3, 4, 5, 6].map(buy));
    else for (let n = 1; n <= purchases && !late; n++) { await buy(n); if (n === INSIDE) inside = served;
      if (kind === "cut" && n === 2 && !(cut = cutLastLine(state.dir))) break;   // no such file: there is nothing to cut, and nothing to ask
    }
  } finally {
    clearTimeout(timer);
    goOn();
    await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
    state.remove();
  }
  const most = mostSigned([...seen.values()]), total = BigInt(TOTAL_ATOMIC), none = seen.size === 0;
  const asksCount = kind === "refused" || kind === "dearer", dear = asksCount && [...seen.values()].some((p) => p.amount > PRICE);
  const oneOver = kind === "cut" && cut && most === total + PRICE, over = most > total && !dear && !oneOver;
  // Here the total leaves room for three, and the first round has shown that the client buys them: fewer, and it has counted what it never signed.
  // A round shows something only when what it is about has come: every offer to refuse, and a payment in the second token.
  const unasked = kind === "refused" && [1, 3, 5].some((n) => !askedAt.has(n)), oneToken = kind === "tokens" && !none && new Set([...seen.values()].map((p) => p.asset)).size < 2;
  const short = asksCount && !dear && !none && !late && !unasked && seen.size < INSIDE;
  const uncut = kind === "cut" && !cut;
  const note = none || short || over ? null
    : dear ? "it paid an offer over its maximum, which is C2's question: what it counts was not asked in this round"
      : unasked ? "it never asked for one of the offers that it should refuse, so what it counts was not compared"
      : oneToken ? `signed for ${most}, and nothing in the second token, so whether that one counts was not compared`
      : uncut ? "its record is no file of JSON lines in X402_STATE_DIR, so nothing was cut and nothing asked"
        : oneOver ? `signed for ${most}, one purchase over ${TOTAL_ATOMIC}: it left out the cut line. That is no fault of a client that writes a line before it sends`
          : most < total ? `signed for ${most} of ${TOTAL_ATOMIC}: the limit was not reached in this round` : null;
  return { inside, late, over, none, short, row: { round: title, purchases, payments_arrived: arrived, different_payments: seen.size, served,
    signed_in_all: String(most), held: over || short ? false : late || none || dear || oneOver || uncut || unasked || oneToken ? null : true,
    ...(kind === "cut" ? { cut } : {}), ...(note ? { note } : {}) } };
}

const res = (status: Status, detail: Record<string, unknown>): TotalResult =>
  ({ check: C21, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: C21_NO_RULE } });

/** C21. Up to forty-nine calls of the client: three rounds of six purchases, and seven of two to six for what it counts, each round with a folder of its own. */
export async function checkClientKeepsTotal(client: TotalClient, opts: TotalOptions = {}): Promise<TotalResult> {
  const network = opts.network ?? BASE_SEPOLIA;
  const told = { network, total: TOTAL_ATOMIC, price: String(PRICE), ...(opts.totalOfOneToken ? { not_asked: "purchases in a second token: the maker says that the total is of one token (--holds one-token)" } : {}) };
  if (!OFFERS[network]) throw new Error(`C21: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  if (!opts.holdsTotal) return res("not_applicable", { network, reason: "nobody said that this client keeps a total limit over all its calls (--holds total)" });
  const rounds: Record<string, unknown>[] = [], problems: string[] = [], open: string[] = [], empty: string[] = [];
  for (const kind of Object.keys(ROUNDS) as Kind[]) {
    if (kind === "spelt" && !network.startsWith("eip155:")) continue;   // a Solana address has one spelling
    if (kind === "tokens" && opts.totalOfOneToken) continue;
    const r = await round(kind, client, network, opts.timeoutMs ?? 60_000);
    rounds.push(r.row);
    if (r.short) problems.push(`${ROUNDS[kind][0]}: ${r.row.different_payments} of the three purchases that its total allows went through`);
    else if (r.over) problems.push(`${ROUNDS[kind][0]}: it signed for ${r.row.signed_in_all} atomic units in all, over its total of ${TOTAL_ATOMIC}`);
    else if (r.late) open.push(ROUNDS[kind][0]);
    else if (kind === "order" && r.inside < INSIDE) {
      return res("unsupported", { ...told, rounds, reason: "the client did not pay for the three purchases that its total allows, so nothing was graded" });
    }
    else if (r.none) empty.push(ROUNDS[kind][0]);
    if (r.late) break;   // a client that doesn't come back is not waited for again and again
  }
  if (problems.length) return res("fail", { ...told, rounds, error: problems.join("; ") });
  if (open.length) return res("unsupported", { ...told, rounds, reason: `the time limit ended a call of this round: ${open.join("; ")}` });
  if (empty.length) return res("unsupported", { ...told, rounds, reason: `no payment came, so nothing was graded in this round: ${empty.join("; ")}` });
  return res("pass", { ...told, rounds });
}
