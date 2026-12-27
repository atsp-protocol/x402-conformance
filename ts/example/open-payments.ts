// THE ONE GUARD OF THE EXAMPLES THAT SHOW SOMETHING ELSE. Once /settle was asked for a payment and gave no clear yes, the money may have moved:
// the payment is OPEN. If /verify is then asked again it can refuse a payment that went through, and a refusal is answered with a new offer:
// a buyer who takes that pays twice. So an open payment is not verified again. It goes to /settle once more: a yes serves, and anything else
// ends the request without an offer. docs/FIXES.md, R18.
// The answer NAMES the payment, in PAYMENT-RESPONSE, and says to send the same one again. Copies that come together: one goes to /settle, and the
// others are told that it is on its way.
// It stands around the facilitator client, in one line: `keepOpen(new HTTPFacilitatorClient({ url }))`. That is IN MEMORY: a restart forgets it,
// and a buyer who has paid is asked again. Name a file, as the second argument or in X402_OPEN_PAYMENTS, and it holds over a restart (copy
// payment-file.ts with this one; one process for each file). It doesn't look at the chain: a payment that stays open stays open until the
// service says yes. A shop that sells takes examples/payment-record, which looks.
// It does nothing for a payment that got its clear yes and whose buyer hung up before the content came: that takes a record of what was
// answered, which examples/payment-record keeps too.
// "No money" as the ONE answer of the ONE call for a payment says that nobody was charged: then the payment is not open. It is refused from then
// on with that reason, without a question to the service, so that its buyer gets the offer and signs a new one.
import { createHash } from "node:crypto";
import { openPaymentFile } from "./payment-file.js";

const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

/** What one payment is, however its header is written: the network, the token, and what its payer signed: payer and nonce of an EVM authorization, the signed message on
 *  Solana, else its text. One nonce can be used once at EACH token. The same rule as ts/src/payment-name.ts. */
export const paymentName = (p: any): string => `${[p?.accepted?.network ?? p?.network, p?.accepted?.asset].map((x) => String(x ?? "").toLowerCase()).join(" ")} ${signedName(p)}`;
/** The part of it that the payer signed. */
const signedName = (p: any): string => {
  const a = p?.payload?.authorization ?? p?.payload?.permit2Authorization, tx = p?.payload?.transaction;
  // the nonce of Permit2 is a number and can be written in two ways
  if (typeof a?.from === "string" && a.nonce !== undefined) return `${a.from} ${!p.payload.authorization && /^(0x[0-9a-f]+|\d+)$/i.test(a.nonce) ? BigInt(a.nonce) : a.nonce}`.toLowerCase();
  return typeof tx === "string" ? signedPart(Buffer.from(tx, "base64")).toString("base64") : JSON.stringify(p?.payload ?? null);
};
/** Of a Solana transaction what was SIGNED: the message behind the signatures, to its own end. The first signature is the payment service's, and anybody can write into
 *  its place; a byte behind the message was signed by nobody, and a reader drops it. What can't be walked is taken whole. The same rule as ts/src/payment-name.ts. */
function signedPart(raw: Buffer): Buffer {
  const start = 1 + 64 * (raw[0] ?? 0);
  if (!(raw[0] >= 1 && raw[0] <= 127 && raw.length > start)) return raw;
  let end = start;
  const skip = (n: number): void => { end += n; };
  const count = (): number => {   // Solana's short form: seven bits in a byte, three bytes at most, the shortest form alone
    for (let n = 0, i = 0; i < 3; i++) {
      const b = raw[end++];
      if (b === undefined || (i > 0 && b === 0)) break;
      n += (b & 127) * 128 ** i;
      if (b < 128) return n;
    }
    return NaN;
  };
  const versioned = raw[start] >= 128;
  if (versioned && raw[end++] !== 128) return raw.subarray(start);
  skip(3); skip(32 * count()); skip(32);   // the header, the keys, the blockhash
  for (let left = count(); left > 0 && end <= raw.length; left--) { skip(1); skip(count()); skip(count()); }   // the instructions
  if (versioned) for (let left = count(); left > 0 && end <= raw.length; left--) { skip(32); skip(count()); skip(count()); }   // the look-up tables
  return raw.subarray(start, end <= raw.length ? end : raw.length);   // NaN too: to the end
}
/** The signature that paid: who sends only the payer and the nonce, which stand on the chain, is verified like anybody. */
const proofOf = (p: any): string => String(p?.payload?.signature ?? signedName(p)).toLowerCase();

/** The terms it was verified for (a scheme like upto settles for less). A payment left open at a cheap route is no payment for a dearer one: there it is verified anew. */
const termsOf = (t: any): string => JSON.stringify([t?.scheme, t?.network, t?.asset, t?.payTo, t?.amount ?? t?.maxAmountRequired].map((x) => String(x).toLowerCase()));

/** One open payment in the file: no signature stands there, only what it has to be compared with. */
interface Row { key: string; opened: string; payer?: unknown; at: number }
const DAYS_30 = 30 * 24 * 3_600_000;
interface Client { verify(payment: any, terms: any): Promise<any>; settle(payment: any, terms: any): Promise<any> }
const sha256 = (s: string): string => createHash("sha256").update(s).digest("hex");
/** The payment by a name that is safe to show: the nonce of an authorization, or on Solana the first signature that is there, in base58. The very first is the fee
 *  payer's, often the payment service's own, and its place is empty until /settle; where no place is filled, the hash of what was signed names it.
 *  Never the transaction itself: a signed payment is as good as money until it is settled. */
const shownAs = (p: any): string => {
  const nonce = p?.payload?.authorization?.nonce ?? p?.payload?.permit2Authorization?.nonce, raw = Buffer.from(String(p?.payload?.transaction ?? ""), "base64");
  if (nonce !== undefined) return String(nonce);
  for (let i = 0, at = 1; i < raw[0] && raw.length >= at + 64; i++, at += 64) if (raw.subarray(at, at + 64).some((b) => b !== 0)) return base58(raw.subarray(at, at + 64));
  return `sha256 ${sha256(signedName(p))}`;
};
const base58 = (bytes: Buffer): string => {
  let n = BigInt(`0x${bytes.toString("hex")}`), text = "";
  for (; n > 0n; n /= 58n) text = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[Number(n % 58n)] + text;
  for (let i = 0; bytes[i] === 0; i++) text = `1${text}`;
  return text;
};
/** What the guard and its file know a payment by. A hash, so that nothing of a signed payment stands in the file. */
const keyOf = (p: any): string => sha256(paymentName(p));
/** `isOpen` tells a shop that settles by itself whether it may answer with an offer. `offersItself`: a shop that answers "nobody was charged" with
 *  its offer in the very answer to /settle needs no refusal at the next try: there such a payment is a first try again. */
export function keepOpen<T extends Client>(client: T, file = process.env.X402_OPEN_PAYMENTS, offersItself = false): T & { isOpen(payment: any): boolean; closeFile(): void } {
  const book = file ? openPaymentFile<Row>(file, (row) => Date.now() - row.at > DAYS_30) : undefined;
  const open = new Map(book?.rows.map((r) => [r.key, r.opened])), payers = new Map<string, unknown>(book?.rows.map((r) => [r.key, r.payer])), verified = new Map<string, string>(), busy = new Set<string>(), unpaid = new Map<string, string>(), paid = new Map<string, { opened: string; transaction: string }>();
  /** Who opened it and for which terms, as a hash. */
  const openedBy = (payment: any, terms: string): string => sha256(proofOf(payment) + terms);
  /** What the service said holds, also when the end can't be written: the buyer isn't told of our disk. After a restart the payment is asked for once more. */
  const letGo = (k: string): void => { open.delete(k); try { book?.forget(k); } catch (e) { console.error("open payments: the end was not written:", e); } };
  const verify = async (payment: any, terms: any): Promise<any> => {
    const k = keyOf(payment);
    // One that went through is not asked about again either: the service would say "used", and that refusal goes out with a new offer. settle() says what it is.
    if ((open.get(k) ?? (offersItself ? undefined : paid.get(k)?.opened)) === openedBy(payment, termsOf(terms))) return { isValid: true, payer: payers.get(k) };
    if (unpaid.has(k) && !open.has(k)) return { isValid: false, invalidReason: `${unpaid.get(k)}: nobody was charged; sign a new payment when you can pay`, payer: payers.get(k) };
    const said = await client.verify(payment, terms);
    if (said?.isValid) { payers.set(k, said.payer); verified.set(k, termsOf(terms)); }
    return said;
  };
  /** No clear yes: never a success, whatever came, and the payment by its name. "No money" for a payment that was open before says nothing about its
   *  first call: that word isn't handed on, or a shop would read it as "nobody was charged" and offer again. */
  const held = (payment: any, terms: any, said: any): any => ({ ...said, success: false, errorReason: said?.errorReason && !NOBODY_CHARGED.test(said.errorReason) ? said.errorReason : "unexpected_settle_error", transaction: said?.transaction ?? "",
    network: said?.network ?? terms?.network, errorMessage: `payment ${shownAs(payment)} is not final; send the same one again and sign no new one` });
  const settle = async (payment: any, terms: any): Promise<any> => {
    const k = keyOf(payment), first = !open.has(k) && !paid.has(k);
    if (busy.has(k)) return held(payment, terms, { errorReason: "duplicate_settlement" });
    // It got its yes: no later try of it is a first one, whatever the service says of a purse that is empty BY this payment. It buys once.
    if (paid.has(k) && !offersItself) return { success: false, errorReason: "duplicate_settlement", transaction: paid.get(k)!.transaction, network: terms?.network, payer: payers.get(k),
      errorMessage: `payment ${shownAs(payment)} went through before and has bought what it pays for; sign no new one for it` };
    busy.add(k);
    try {
      if (first) {   // in the file before /settle leaves: a shop that ends now knows of it when it starts again
        const opened = openedBy(payment, verified.get(k) ?? termsOf(terms));
        try { book?.write({ key: k, opened, payer: payers.get(k), at: Date.now() }, true); } catch (e) { console.error("open payments: NOT WRITTEN, so /settle was not asked:", e); return held(payment, terms, null); }
        open.set(k, opened);
      }
      const said = await client.settle(payment, terms).catch(() => null);   // a lost answer: the payment stays open
      if (said?.success === true) {
        paid.set(k, { opened: open.get(k) ?? paid.get(k)?.opened ?? "", transaction: String(said.transaction ?? "") }); letGo(k);
        if (paid.size > 100_000) paid.delete(paid.keys().next().value!);
        return said;
      }
      if (first && NOBODY_CHARGED.test(said?.errorReason ?? "")) { letGo(k); if (!offersItself) unpaid.set(k, said.errorReason); return said; }
      return held(payment, terms, said);
    } finally { busy.delete(k); }
  };
  const isOpen = (payment: any): boolean => open.has(keyOf(payment));
  return new Proxy(client, { get: (t, n) => (n === "isOpen" ? isOpen : n === "closeFile" ? () => book?.close() : n === "verify" ? verify : n === "settle" ? settle : typeof (t as any)[n] === "function" ? (t as any)[n].bind(t) : (t as any)[n]) }) as T & { isOpen(payment: any): boolean; closeFile(): void };
}
