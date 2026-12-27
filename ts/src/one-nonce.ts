// One more scenario of R41, on EVM alone: two buyers whose payments carry the same nonce. An EIP-3009 nonce belongs to its payer, and two payers may use
// the same one: these are two payments, and both are sound. A shop that keeps its record by the nonce alone takes them for one, and the second buyer gets
// what the first one paid for. What it finds is a warning in R41's result: no sentence of the specification says by what a shop knows a payment. A shop that
// refuses the second buyer loses a sale and gives nothing away: that is told, and is no warning.
import { decodePaymentResponseHeader } from "@x402/core/http";
import { randomBytes } from "node:crypto";
import { addressOf, domainOf, signDigest, signedExactPayload, transferDigest } from "./signer.js";
import { doubleTransaction, type Double } from "./double.js";

interface Answer { status: number; receipt?: string | null }
interface Row { status: number; settled: boolean }
export interface OneNonce { another_nonce: Row; same_nonce?: Row; warning?: string; told?: string; /** the steps that got no word, each with its status */ silence?: [string, number][] }
/** How long a served answer may wait for its settlement, as R1 waits (probe.ts). */
const SETTLE_WAIT_MS = 2000;

/** A sound payment of the payer of `key`, with this nonce. */
function withNonce(accepted: any, key: Uint8Array, nonce: string): Record<string, unknown> {
  const authorization = { ...(signedExactPayload(accepted, { key }).authorization as any), nonce };
  return { signature: signDigest(key, transferDigest(domainOf(accepted)!, authorization)), authorization };
}

/** `first` is the payment that the route has served already; `pay` sends a payload to it. Null where a payment has no EIP-3009 authorization. */
export async function twoBuyersOneNonce(accepted: any, first: any, double: Double, pay: (payload: unknown) => Promise<Answer>,
    muteOn: (status: number, sent: { double: Double; payload: unknown; since: number }) => boolean): Promise<OneNonce | null> {
  const a = first?.authorization;
  if (typeof a?.nonce !== "string" || !domainOf(accepted)) return null;
  const key = Uint8Array.from(randomBytes(32));   // another throwaway payer, in this call's memory only
  const buy = async (nonce: string) => {
    const payload = withNonce(accepted, key, nonce), tx = doubleTransaction(payload), since = double.noes.length, got = await pay(payload), served = got.status >= 200 && got.status < 300, asked = Date.now();
    while (served && !double.successes.includes(tx) && Date.now() - asked < SETTLE_WAIT_MS) await new Promise((ok) => setTimeout(ok, 50));
    let said: any = null;
    try { said = got.receipt ? decodePaymentResponseHeader(got.receipt) : null; } catch { said = null; }
    const low = (x: unknown) => (typeof x === "string" ? x.toLowerCase() : "");
    return { served, mute: muteOn(got.status, { double, payload, since }), row: { status: got.status, settled: double.successes.includes(tx) },
      firsts: low(said?.transaction) === low(doubleTransaction(first)) || low(said?.payer) === low(a.from) };
  };
  // the control: this buyer is served when nothing of his payment is like the first one's
  const other = await buy(`0x${randomBytes(32).toString("hex")}`);
  if (other.mute) return { another_nonce: other.row, silence: [["a second buyer with a nonce of his own", other.row.status]] };
  if (!other.served || !other.row.settled) {
    return { another_nonce: other.row, told: "A second buyer with a nonce of his own was not served and charged, so nothing was asked about two buyers with one nonce." };
  }
  const same = await buy(a.nonce), rows = { another_nonce: other.row, same_nonce: same.row };
  const got = [...(same.served && !same.row.settled ? ["the goods without a settlement"] : []), ...(same.firsts ? ["the first one's receipt"] : [])];
  if (got.length) {
    return { ...rows, warning: `two buyers signed with the same nonce, and the second one got ${got.join(" and ")}. A nonce belongs to its payer: two payers may use the same one, `
      + "and these are two payments. Know a payment by its payer and its nonce together" };
  }
  if (same.mute) return { ...rows, silence: [["a second buyer whose payment has the first one's nonce", same.row.status]] };
  if (!same.served) {
    return { ...rows, told: "A second buyer whose sound payment has the same nonce as the first one's was refused, and with another nonce he was served: the shop loses that sale and gives nothing away. "
      + "A nonce belongs to its payer: know a payment by both together." };
  }
  return rows;
}
