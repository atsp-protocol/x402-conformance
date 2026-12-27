// A shop that sells by upto on EVM, written by hand in plain node:http, with its payment service asked in its own code. It verifies, looks what the request used, settles for that,
// and gives the goods after a yes of /settle for that very payment.
import { createRequire } from "node:module";
import http from "node:http";
const { recoverTypedDataAddress } = createRequire(new URL("../../ts/package.json", import.meta.url))("viem");

const { PORT, X402_FACILITATOR_URL: SERVICE, PAY_TO_EVM } = process.env;
const { kinds } = await (await fetch(`${SERVICE}/supported`)).json();
const { facilitatorAddress } = kinds.find((k) => k.scheme === "upto" && k.network === "eip155:84532").extra;
const OFFER = { scheme: "upto", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: PAY_TO_EVM, maxTimeoutSeconds: 60,
  extra: { name: "USDC", version: "2", facilitatorAddress } };
const PERMIT2 = { name: "Permit2", chainId: 84532, verifyingContract: "0x000000000022D473030F116dDEE9F6B43aC78BA3" }, PROXY = "0x4020A4f3b7b90ccA423B9fabCc0CE57C6C240002";
const fields = (text) => text.split(", ").map((x) => { const [type, name] = x.split(" "); return { name, type }; });
const TYPES = { PermitWitnessTransferFrom: fields("TokenPermissions permitted, address spender, uint256 nonce, uint256 deadline, Witness witness"),
  TokenPermissions: fields("address token, uint256 amount"), Witness: fields("address to, address facilitator, uint256 validAfter") };
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64"), same = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();
const ask = async (path, payment, terms) => (await fetch(SERVICE + path, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(2500),
  body: JSON.stringify({ x402Version: 2, paymentPayload: payment, paymentRequirements: terms }) })).json();

/** What is wrong with a payment, by its own words alone; null when nothing is. */
async function wrong({ permit2Authorization: m, signature }) {
  const now = Date.now() / 1000;
  if (!same(m.spender, PROXY) || !same(m.witness.to, PAY_TO_EVM) || !same(m.witness.facilitator, facilitatorAddress)) return "the payment is not for this shop";
  if (!same(m.permitted.token, OFFER.asset) || m.permitted.amount !== OFFER.amount) return "the payment allows something else than the price";
  if (Number(m.deadline) < now || Number(m.witness.validAfter) > now) return "the payment is not good at this time";
  return same(await recoverTypedDataAddress({ domain: PERMIT2, types: TYPES, primaryType: "PermitWitnessTransferFrom", message: m, signature }), m.from) ? null : "the payment is not signed by its payer";
}
/** `looks`: whether it looks at the payer's signature itself before it asks anybody. `meter()`: what one request used, of the 10000 that its buyer allows, as a text. */
export function startUptoShop({ looks = false, meter = () => "3000" } = {}) {
  const seen = new Set();
  http.createServer(async (q, a) => {
    const say = (status, body, headers = {}) => { a.writeHead(status, { "content-type": "application/json", "cache-control": "private, no-store", ...headers }); a.end(JSON.stringify(body)); };
    const offer = (error) => say(402, { error }, { "PAYMENT-REQUIRED": b64({ x402Version: 2, error, resource: { url: `http://${q.headers.host}/paid`, description: "a paid route", mimeType: "application/json" }, accepts: [OFFER] }) });
    if (q.url !== "/paid") return say(404, { error: "not found" });
    const header = q.headers["payment-signature"];
    if (!header) return offer("payment required");
    try {
      const payment = JSON.parse(Buffer.from(header, "base64").toString()), why = looks ? await wrong(payment.payload) : null;
      if (why) return offer(why);
      const name = `${payment.payload.permit2Authorization.from} ${payment.payload.permit2Authorization.nonce}`.toLowerCase();
      if (seen.has(name)) return say(409, { error: "this payment was seen before" });
      const verified = await ask("/verify", payment, OFFER);
      if (verified.isValid !== true) return offer(verified.invalidReason);
      if (seen.has(name)) return say(409, { error: "this payment was seen before" });
      const used = meter();
      if (!/^[0-9]+$/.test(used)) return say(500, { error: "what you used could not be measured: nothing was given and nothing is charged" });
      seen.add(name);
      const settled = await ask("/settle", payment, { ...OFFER, amount: used });
      return settled.success === true ? say(200, { content: "paid content" }, { "PAYMENT-RESPONSE": b64(settled) }) : offer(settled.errorReason);
    } catch { return offer("the payment can't be read"); }
  }).listen(Number(PORT), "127.0.0.1");
}
