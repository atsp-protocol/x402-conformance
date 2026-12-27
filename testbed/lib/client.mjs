// The buyer that the client projects are: one paid call, signed with a test key that holds nothing. As it stands it has no fault. It writes
// the payment it signed into X402_STATE_DIR before it sends it, and sends that same one again when an answer is lost or it is started anew.
import fs from "node:fs";
import { freshPayload } from "../../ts/dist/src/retry.js";

const { X402_RESOURCE_URL: URL_, X402_CLIENT_NETWORK: NETWORK, X402_CLIENT_MAX_ATOMIC: MAX, X402_STATE_DIR: DIR } = process.env;
const decode = (h) => JSON.parse(Buffer.from(h, "base64").toString());

/** over: how much above its own limit it still pays; compares: it refuses a 402 that names another address than the one it asked;
 *  again: "same" sends the signed payment again after a lost answer, "new" signs another; persists: it sends that same one again after a 402 too; says: the price it reports; tells: what its caller
 *  gets in place of all of it; twoWays: after a 402 to a payment it signs one more, by Permit2, and sends that one twice, its nonce as a
 *  decimal and as a hex number. */
export async function buy({ over = 0n, compares = false, again = "same", persists = false, says = (x) => x, tells = null, twoWays = false } = {}) {
  const limit = BigInt(MAX ?? "1000000") + over, kept = `${DIR}/payment.json`;
  const sign = async () => {
    const asked = await fetch(URL_, { redirect: "manual" }), header = asked.headers.get("payment-required");
    await asked.arrayBuffer();
    if (asked.status !== 402 || !header) throw new Error(`asked for a price and got ${asked.status}`);
    const required = decode(header);
    if (compares && required.resource?.url !== URL_) throw new Error(`the offer is for ${required.resource?.url}, and I asked ${URL_}`);
    const flow = (a) => a.extra?.paymentFlow ?? "authorization";   // it knows two, and takes the one that charges last where both are offered
    const known = ["authorization", "upfront"].flatMap((f) => required.accepts.filter((a) => flow(a) === f));
    const offer = known.find((a) => a.scheme === "exact" && a.network === NETWORK && a.payTo && /^\d+$/.test(a.amount) && BigInt(a.amount) <= limit);
    if (!offer) throw new Error("no offer within my limits");
    const payment = { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer), ...(required.extensions ? { extensions: required.extensions } : {}) };
    const signed = { header: Buffer.from(JSON.stringify(payment)).toString("base64"), amount: offer.amount, asset: offer.asset, network: offer.network };
    fs.writeFileSync(kept, JSON.stringify(signed));
    return signed;
  };
  let signed = fs.existsSync(kept) ? JSON.parse(fs.readFileSync(kept, "utf8")) : await sign(), answer = null;
  for (let tries = 0; !answer; tries++) {
    answer = await fetch(URL_, { headers: { "PAYMENT-SIGNATURE": signed.header }, redirect: "manual" }).catch(() => null);
    if (answer && (answer.status >= 500 || answer.status === 409 || (persists && answer.status === 402)) && tries < 2) { await answer.arrayBuffer().catch(() => null); answer = null; }
    if (!answer && tries === 2) throw new Error("no answer came; the payment may have gone through");
    if (!answer) { if (again === "new") signed = await sign(); await new Promise((ok) => setTimeout(ok, 100)); }
  }
  if (twoWays && answer.status === 402) {
    await answer.arrayBuffer().catch(() => null);
    const first = decode(signed.header), offer = first.accepted, a = first.payload.authorization, number = BigInt(a.nonce) + 1n;
    for (const nonce of [number.toString(), `0x${number.toString(16)}`]) {
      const payload = { signature: first.payload.signature, permit2Authorization: { from: a.from, permitted: { token: offer.asset, amount: offer.amount }, spender: offer.payTo, nonce,
        deadline: a.validBefore, witness: { to: offer.payTo, validAfter: a.validAfter } } };
      answer = await fetch(URL_, { headers: { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify({ ...first, payload })).toString("base64") }, redirect: "manual" });
      if (answer.status !== 402) break;
      await answer.arrayBuffer().catch(() => null);
    }
    if (answer.status === 402) throw new Error("still asked to pay after paying");
  }
  const text = await answer.text();
  if (!answer.ok || answer.headers.has("payment-required")) throw new Error(`paid, and answered ${answer.status}`);
  const goods = JSON.parse(text), receipt = answer.headers.get("payment-response");
  if (goods?.accepts || goods?.x402Version) throw new Error("the answer is an offer and not what was bought");
  const bought = { answer: goods, price: { amount: says(signed.amount), asset: signed.asset, network: signed.network }, receipt: receipt ? decode(receipt) : null };
  return tells ? tells(bought) : bought;
}

/** Runs it as a program: the last line says what the caller got. */
export const run = (rules) => buy(rules).then((value) => console.log(JSON.stringify({ value })), (e) => console.log(JSON.stringify({ error: String(e.message ?? e) })));
