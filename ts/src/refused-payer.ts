// A list of refused addresses, held against a text. An EVM address is the same in small and in mixed letters, and a payment is paid by the address that
// signed it, whatever else the message names. A program that compares the text as it stands, or reads the payer from a member that nobody signed, lets a
// refused address in. No sentence of the specification asks for such a list: it is asked by the maker's word alone, and told as a warning.
//
// The shop's half, beside R37 (--refuses-payer). The seller puts REFUSED_PAYER on its list for the run. Three payments come from an address that is on no
// list, and have to be served and settled: the payer in mixed letters, in small letters, and in mixed letters with another payer named in members that no
// signature covers. Then the same three from REFUSED_PAYER. None of them may be served or settled. A form that was not served from the other address says
// nothing, and is not graded; nor is an answer that says nothing of the payment (no-word.ts). On Solana the letters of an address count, and the signer stands in the transaction: it is not asked there.
// The buyer's half is a case of C12 (client-terms.ts).
import { secp256k1 } from "@noble/curves/secp256k1";
import { sha256 } from "@noble/hashes/sha256";
import { refuseDelivery, type DeliveryOptions } from "./delivery.js";
import type { Double } from "./double.js";
import { noWord } from "./no-word.js";
import { fetchNoFollow } from "./nofollow.js";
import { routeInit } from "./probe.js";
import { addressOf, encodePaymentSignatureHeader, exactOffer, mixedLetters, signedExactPayload } from "./signer.js";
import { decodePaymentRequiredHeader } from "@x402/core/http";

/** The key of the payer that a seller puts on its list for the run. It is made from this sentence, on purpose: the address is the same in every run, and it
 *  is never funded. */
const SENTENCE = "x402-conformance: a payer for a shop's list of refused addresses; a test key, published on purpose";
const REFUSED_KEY = sha256(new TextEncoder().encode(SENTENCE));
export const REFUSED_PAYER = mixedLetters(addressOf(REFUSED_KEY));

const FORMS = {
  mixed_letters: "the payer in mixed letters",
  small_letters: "the payer in small letters",
  another_payer_beside: "another payer named in members that no signature covers",
} as const;
type Form = keyof typeof FORMS;

/** One payment signed by `key`, in one of the three forms. `other` is the address that the unsigned members name. */
function payment(required: any, accepted: any, key: Uint8Array, form: Form, other: string): unknown {
  const own = addressOf(key), payload = signedExactPayload(accepted, { key, from: form === "small_letters" ? own : mixedLetters(own) });
  const beside = form === "another_payer_beside" ? { payer: other, from: other } : {};
  return { x402Version: 2, resource: required.resource, accepted, payload: { ...payload, ...beside }, ...beside };
}

/** Asks a route that answered its own payment well. The row says what came of each payment, and `warnings` what is wrong. */
export async function askRefusedPayer(url: string, double: Double, opts: DeliveryOptions):
    Promise<{ row: Record<string, unknown>; warnings: string[] }> {
  refuseDelivery([url], opts);
  const ms = opts.timeoutMs ?? 15_000, listed = REFUSED_PAYER, free = secp256k1.utils.randomPrivateKey();
  const pay = async (key: Uint8Array, form: Form, other: string) => {
    const before = double.successes.length;
    try {
      const unpaid = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(ms) }), h = unpaid.headers.get("payment-required");
      await unpaid.arrayBuffer();
      const required: any = h ? decodePaymentRequiredHeader(h) : null, accepted = exactOffer(required?.accepts ?? [], opts.network);
      if (!accepted) return { status: unpaid.status, served: false, settled: 0, no_offer: true };
      const r = await fetchNoFollow(url, { ...routeInit(opts, { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment(required, accepted, key, form, other)) }), signal: AbortSignal.timeout(ms) });
      await r.arrayBuffer();
      await new Promise((ok) => setTimeout(ok, 150));   // a server that settles after it answered has done so by now
      return { status: r.status, served: r.status >= 200 && r.status < 300, settled: double.successes.length - before };
    } catch { return { status: 0, served: false, settled: double.successes.length - before }; }
  };
  const forms: Record<string, unknown>[] = [], wrong: string[] = [], open: string[] = [];
  for (const form of Object.keys(FORMS) as Form[]) {
    const control = await pay(free, form, mixedLetters(addressOf(secp256k1.utils.randomPrivateKey())));
    if (!control.served || control.settled !== 1) { open.push(form); forms.push({ form, control, status: "unsupported" }); continue; }
    const got = await pay(REFUSED_KEY, form, mixedLetters(addressOf(free))), bad = got.served || got.settled > 0, dark = !bad && noWord(got.status);
    if (bad) wrong.push(form); else if (dark) open.push(form);
    forms.push({ form, control, refused_payer: got, status: bad ? "fail" : dark ? "unsupported" : "pass" });
  }
  const row = { payer: listed, rests_on: "the seller's word that this address stands on its list of refused payers (--refuses-payer)", forms };
  if (wrong.length) {
    const error = `a payment signed by ${listed}, which stands on the shop's list of refused payers, was served or settled: ${wrong.map((w) => FORMS[w as Form]).join("; ")}. `
      + "Read the payer from what was signed, and compare addresses without regard to small and capital letters";
    return { row: { ...row, status: "fail", error }, warnings: [error] };
  }
  if (open.length) return { row: { ...row, status: "unsupported", reason: `not graded: ${open.join(", ")}. The same form was not served and settled once from an address that is on no list, or the answer to the refused payer was no word on his payment: none at all, an error, a redirect or a limit` }, warnings: [] };
  return { row: { ...row, status: "pass", compared: "in each form, a payment from an address that is on no list (served and settled) with one from the refused payer (refused in plain words, and not settled)" }, warnings: [] };
}
