// A shop that sells by batch-settlement and looks at each voucher itself before it asks its payment service. The channel's id is the hash of its configuration, and the
// signature is the payer's, in the one form that the contract can recover.
import { createRequire } from "node:module";
import http from "node:http";
const { hashTypedData, recoverTypedDataAddress } = createRequire(new URL("../../ts/package.json", import.meta.url))("viem");

const { PORT, X402_FACILITATOR_URL: SERVICE, PAY_TO_EVM } = process.env;
const OFFER = { scheme: "batch-settlement", network: "eip155:84532", amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: PAY_TO_EVM, maxTimeoutSeconds: 60,
  extra: { name: "USDC", version: "2", receiverAuthorizer: PAY_TO_EVM, withdrawDelay: 900 } };
const DOMAIN = { name: "x402 Batch Settlement", version: "1", chainId: 84532, verifyingContract: "0x4020074e9dF2ce1deE5A9C1b5c3f541D02a10003" };
const fields = (text) => text.split(", ").map((x) => { const [type, name] = x.split(" "); return { name, type }; });
const TYPES = { ChannelConfig: fields("address payer, address payerAuthorizer, address receiver, address receiverAuthorizer, address token, uint40 withdrawDelay, bytes32 salt"),
  Voucher: fields("bytes32 channelId, uint128 maxClaimableAmount") };
const HALF = 0x7fffffffffffffffffffffffffffffffn * 2n ** 128n + 0x5d576e7357a4501ddfe92f46681b20a0n;
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64"), same = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();
const ask = async (path, payload, accepted = OFFER) => (await fetch(SERVICE + path, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(2500),
  body: JSON.stringify({ x402Version: 2, paymentPayload: { x402Version: 2, accepted, payload }, paymentRequirements: OFFER }) })).json();

/** What is wrong with a voucher, by its own words alone; null when nothing is. */
async function wrong({ channelConfig: c, voucher: v }) {
  if (!same(c.receiver, PAY_TO_EVM) || !same(c.receiverAuthorizer, PAY_TO_EVM) || !same(c.token, OFFER.asset) || c.withdrawDelay !== 900) return "the channel is not with us";
  if (!same(hashTypedData({ domain: DOMAIN, types: TYPES, primaryType: "ChannelConfig", message: c }), v.channelId)) return "the channel's id is not that of its configuration";
  const s = v.signature;
  if (!/^0x[0-9a-f]{130}$/i.test(s) || BigInt(`0x${s.slice(66, 130)}`) > HALF || !/(1b|1c)$/i.test(s)) return "the contract can't recover a signature of this form";
  const signer = await recoverTypedDataAddress({ domain: DOMAIN, types: TYPES, primaryType: "Voucher", message: { ...v, maxClaimableAmount: BigInt(v.maxClaimableAmount) }, signature: s });
  return same(signer, c.payerAuthorizer) ? null : "the voucher is not signed by its payer";
}

/** Starts it. `loses(n)`: whether the connection breaks before the nth paid answer of a channel is out, after the shop has charged for it. */
export function startBatchShop({ loses = () => false } = {}) {
  const channels = new Map();   // by id: the configuration, what was charged, the latest voucher, what was claimed
  async function sell({ accepted, payload: p }) {
    const v = p.voucher, id = v.channelId, known = channels.get(id);
    const why = await wrong(p);
    if (why) return { refused: why };
    if (BigInt(v.maxClaimableAmount) !== (known?.charged ?? 0n) + 1000n) {   // the scheme's corrective 402: the channel's state tells the buyer where he stands
      return { refused: "the voucher does not add the price to what was charged", state: { channelState: { channelId: id, chargedCumulativeAmount: String(known?.charged ?? 0n) } } };
    }
    if (!known && p.type !== "deposit") return { refused: "there is no such channel" };
    const said = await ask("/verify", p, accepted);
    if (said.isValid !== true) return { refused: said.invalidReason };
    if (Number(said.extra?.withdrawRequestedAt ?? 0) > 0) return { refused: "the payer is taking the deposit back" };
    if (p.type === "deposit" && (await ask("/settle", p, accepted)).success !== true) return { refused: "the deposit was not made" };
    channels.set(id, { config: p.channelConfig, charged: (known?.charged ?? 0n) + 1000n, voucher: v, claimed: known?.claimed ?? 0n, sold: (known?.sold ?? 0) + 1 });
    if (loses(channels.get(id).sold)) return { lost: true };
    return { receipt: { success: true, transaction: "", network: OFFER.network, amount: "", extra: { commitmentId: `${id} ${v.maxClaimableAmount}`, chargedAmount: "1000" } } };
  }
  /** One redemption run: a claim for each channel with something new, as the scheme writes it, and what came of it. */
  async function redeem() {
    const report = [];
    for (const [channelId, c] of channels) {
      if (c.charged <= c.claimed) continue;
      const { maxClaimableAmount, signature } = c.voucher;
      const claim = { voucher: { channel: c.config, maxClaimableAmount }, signature, totalClaimed: String(c.charged) };
      const ok = (await ask("/settle", { type: "claim", claims: [claim] })).success === true;
      if (ok) c.claimed = c.charged;
      report.push({ channelId, ok });
    }
    return report;
  }
  let last = Promise.resolve();
  http.createServer(async (q, a) => {
    const say = (status, body, headers = {}) => { a.writeHead(status, { "content-type": "application/json", "cache-control": "private, no-store", ...headers }); a.end(JSON.stringify(body)); };
    const offer = (error, state = {}) => say(402, { error }, { "PAYMENT-REQUIRED": b64({ x402Version: 2, error, resource: { url: `http://${q.headers.host}/paid`, description: "a paid route", mimeType: "application/json" }, accepts: [{ ...OFFER, extra: { ...OFFER.extra, ...state } }] }) });
    if (q.url === "/redeem") return say(200, await redeem());
    if (q.url !== "/paid") return say(404, { error: "not found" });
    const header = q.headers["payment-signature"];
    if (!header) return offer("payment required");
    const got = await (last = last.then(async () => sell(JSON.parse(Buffer.from(header, "base64").toString()))).catch(() => ({ refused: "the payment can't be read" })));   // one after the other
    if (got.lost) return void q.socket.destroy();
    return got.receipt ? say(200, { content: "paid content" }, { "PAYMENT-RESPONSE": b64(got.receipt) }) : offer(got.refused, got.state);
  }).listen(Number(PORT), "127.0.0.1");
}
