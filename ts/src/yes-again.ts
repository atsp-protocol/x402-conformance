// One more scenario of R41: the same payment written another way, behind a payment service that says yes to it again. Some services answer /settle
// for a payment they have settled with the same yes and the same transaction: one settlement, told twice, and no fault of theirs (F3 takes it so).
// Then nobody but the shop can know that the goods are gone. A shop that knows a payment by the TEXT it came in refuses the same text again and
// sells once more for the same payment written another way: anybody who holds one paid request can write as many as they like.
//
// It buys once, and then sends that payment again, unchanged and rewritten, while the stand-in says yes each time. What it finds is a warning in
// R41's result and no failure: no sentence of the specification says by what a shop knows a payment. A shop that sells to the UNCHANGED copy too
// keeps no record at all, and leaves it to its payment service to say no: that is told, and is no warning.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { doubleTransaction } from "./double.js";
import { fetchNoFollow } from "./nofollow.js";
import { refuseRoute, routeInit, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";
import { digestOf } from "./stored-answer.js";

/** What a route answered, as R41's cases read it. */
export interface RouteAnswer { status: number; text: string; digest: string }
interface Got extends RouteAnswer { required: string | null }
export interface YesAgain {
  copies: Record<string, unknown>[];
  /** One payment sold again once it was written another way: the record is by the text. */
  warning?: string;
  /** What the run could not try, or could not tell. */
  told?: string;
  /** The steps that got no word, each with its status (muteOn in again-elsewhere.ts). */
  silence?: [string, number][];
}
export interface YesAgainOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number; executed?: () => number | Promise<number>;
  /** Another spelling of the address that hands nothing out unpaid: the payment is sent there once more too. */
  elsewhere?: string }

/** A payment with its hex in capitals, nonce and signature: the same payment to a chain. An address keeps its letters: in an address they are
 *  a checksum, and a server may refuse a wrong one. Equal to what came where there is no hex, as on Solana. */
export function inCapitals<T>(v: T): T {
  if (typeof v === "string") return (/^0x[0-9a-f]+$/i.test(v) && v.length !== 42 ? `0x${v.slice(2).toUpperCase()}` : v) as T;
  if (!v || typeof v !== "object") return v;
  return (Array.isArray(v) ? v.map(inCapitals) : Object.fromEntries(Object.entries(v).map(([k, x]) => [k, inCapitals(x)]))) as T;
}

/** Null when the route could not be bought from here (R1's question). */
export async function yesAgain(url: string, double: Double, opts: YesAgainOptions, sameGoods: (a: Got, b: Got) => boolean,
    muteOn: (status: number, sent: { double: Double; payload: unknown; since: number; paidAddress?: boolean }) => boolean = (status) => status === 0): Promise<YesAgain | null> {
  refuseRoute(url, opts);
  const ask = async (header?: string, at = url): Promise<Got> => {
    try {
      const r = await fetchNoFollow(at, { ...routeInit({ method: opts.method, body: opts.body }, header ? { "PAYMENT-SIGNATURE": header } : {}),
        signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const bytes = new Uint8Array(await r.arrayBuffer());
      return { status: r.status, text: new TextDecoder().decode(bytes.slice(0, 200_000)), digest: digestOf(bytes), required: r.headers.get("payment-required") };
    } catch { return { status: 0, text: "", digest: "", required: null }; }
  };
  const served = (g: Got) => g.status >= 200 && g.status < 300, runs = async () => (opts.executed ? await opts.executed() : null);
  double.mode = "reference";
  let required: any = null;
  const unpaid = await ask(), from = double.noes.length;
  if (muteOn(unpaid.status, { double, payload: undefined, since: from })) return { copies: [], silence: [["an unpaid request, behind a payment service that says yes again", unpaid.status]] };
  try { required = decodePaymentRequiredHeader(unpaid.required ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (!accepted || whyNotPaid(accepted, url, opts.operatorPermission)) return null;
  const payload: any = freshPayload(accepted), whole = { x402Version: 2, resource: required.resource, accepted, payload, ...(required.extensions ? { extensions: required.extensions } : {}) };
  const same = encodePaymentSignatureHeader(whole as any), turned = (o: object) => Object.fromEntries(Object.entries(o).reverse());
  const paid = await ask(same);
  if (muteOn(paid.status, { double, payload, since: from })) return { copies: [], silence: [["another purchase, behind a payment service that says yes again", paid.status]] };
  if (!served(paid) || !double.successes.includes(doubleTransaction(payload))) return null;
  const capitals = JSON.stringify(inCapitals(payload)) !== JSON.stringify(payload);
  const tries: [string, boolean, string, string?][] = [["unchanged", false, same], ["with its members in another order", true, encodePaymentSignatureHeader({ ...whole, payload: turned(payload) } as any)],
    ["with the whole message in another order", true, encodePaymentSignatureHeader(turned(whole) as any)],
    ["with one member more", true, encodePaymentSignatureHeader({ ...whole, payload: { ...payload, note: "again" } } as any)],
    ...(capitals ? [["with its hex in capitals", true, encodePaymentSignatureHeader({ ...whole, payload: inCapitals(payload) } as any)] as [string, boolean, string]] : []),
    ...(opts.elsewhere ? [[`at ${new URL(opts.elsewhere).pathname}`, true, same, opts.elsewhere] as [string, boolean, string, string]] : [])];
  const copies: Record<string, unknown>[] = [], again: string[] = [], either: string[] = [], alike: string[] = [], mute: [string, number][] = [];
  let plain = false, asksForEach = false;
  double.yesAgain = true;
  try {
    for (const [copy, rewritten, header, at] of tries) {
      const calls = double.calls.length, since = double.noes.length, before = await runs(), got = await ask(header, at), after = await runs();
      const ran = before === null || after === null ? null : after - before, asked = double.calls.slice(calls).filter((c) => c.path === "/settle").length;
      copies.push({ copy, status: got.status, settle_asked: asked, ...(ran === null ? {} : { handler_ran: ran }) });
      if (muteOn(got.status, { double, payload, since, paidAddress: at === undefined })) { mute.push([copy, got.status]); break; }   // each silence is a whole wait
      if (!rewritten) asksForEach = asked > 0;
      if (!served(got)) continue;
      if (ran !== null ? ran > 0 : got.digest !== paid.digest && sameGoods(got, paid)) { if (rewritten) again.push(copy); else plain = true; }
      else if (ran === null && got.digest === paid.digest && asked > 0) {
        // the money was asked for and the same bytes came. A server that did not ask for the unchanged copy knew that one; whether it sold this one anew
        // or found it on a record afterwards can't be seen from outside, so it is told with both readings and is no warning
        (rewritten && !asksForEach ? either : alike).push(copy);
      }
    }
  } finally { double.yesAgain = undefined; }
  if (plain) {
    return { copies, told: "The same payment, unchanged, bought the goods again when the payment service said yes to it again: this server keeps no record of its own and leaves a copy to its payment "
      + "service. Behind one that repeats its yes, one payment buys as often as it is sent. Keep a record by what the payment IS." };
  }
  if (again.length) {
    return { copies, warning: `behind a payment service that says yes to a payment again, one payment bought the goods again once it was written another way${opts.elsewhere ? " or sent to another spelling of the address" : ""}: ${again.join("; ")}. The record `
      + "knows a payment by its text or by the address it came to. Know it by what it IS: its payer and nonce, or its transaction on Solana" };
  }
  if (either.length) {
    return { copies, told: `Behind a payment service that says yes again, the server asked for the money again for the rewritten copy alone and served it: ${either.join("; ")}. Either its record knows a payment `
      + "by its text, and one payment buys as often as it is written anew, or it found the payment on its record only afterwards. The goods are the same bytes, so from outside the two look alike: --executed tells them apart." };
  }
  if (mute.length) {
    return { copies, silence: mute.map(([copy, status]) => [`the same payment ${copy}, behind a payment service that says yes again`, status]) };
  }
  if (alike.length) return { copies, told: "Behind a payment service that says yes again, the server asked for the money again and gave the same bytes: its record, or a handler that ran again." };
  return { copies };
}
