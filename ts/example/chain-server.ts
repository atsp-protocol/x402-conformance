// It shows ONE point. A shop that sells takes examples/payment-record, which keeps its record over a restart; here it is in memory.
// A paid route, GET /paid, whose server looks at the chain itself, at the node in RPC_URL (R53). It takes a payment in two ways: an x402 payment, looked up
// when /settle gives no clear yes, and a transfer that the buyer made by himself, whose transaction he names in the header X-PAYMENT-TX. It is a
// payment when a Transfer log of OUR token brings OUR address at least the price, in a block made after the offer, and when it has bought nothing yet.
// A stranger can read a transaction's name on the chain and hand it in before the buyer does: who sells something private binds it to its buyer
// as well. Each fault leaves out one of those questions:
//   any_amount      the amount is not looked at           one_unit_off    a price that is met but for one unit does
//   any_token       the log may be another contract's     any_recipient   the transfer may go to anybody
//   any_age         a transfer from before the offer does used_again      a transaction buys as often as it is handed in
//   nonce_is_paid   an x402 payment is taken as paid when its nonce is used, and a cancelled one is used as well
// And, for a seller who says that he waits for six blocks (R51), the block of the transfer counted as the first:
//   waits_six       no fault: a transfer counts at the sixth  waits_five      it counts one block too early; without a word it counts at the first
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { keccak256, toHex } from "viem";
import { findTransferOn } from "./find-transfer.js";
import { keepOpen, paymentName } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const CHAIN_FAULTS = ["any_amount", "one_unit_off", "any_token", "any_recipient", "any_age", "used_again", "nonce_is_paid"] as const;
export type ChainFault = "" | (typeof CHAIN_FAULTS)[number] | "waits_six" | "waits_five";
export interface ChainServer { url: string; executed: () => number; close(): Promise<void> }
const NETWORK = "eip155:84532", OFFER_LASTS_S = 600;
const TRANSFER = keccak256(toHex("Transfer(address,address,uint256)")), STATE = keccak256(toHex("authorizationState(address,bytes32)")).slice(0, 10);
const padded = (address: string) => address.slice(2).toLowerCase().padStart(64, "0"), same = (a: unknown, b: string) => String(a).toLowerCase() === b.toLowerCase();

export async function startChainServer(facilitator: string, fault: ChainFault = "", port = 0, node = process.env.RPC_URL ?? ""): Promise<ChainServer> {
  const offer = { scheme: "exact", network: NETWORK, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: payToFor(NETWORK), maxTimeoutSeconds: 60,
    extra: { name: "USDC", version: "2" } }, terms = offer as any;
  const service = keepOpen(new HTTPFacilitatorClient({ url: facilitator, timeoutMs: 3000 })), waits = fault === "waits_six" ? 6 : fault === "waits_five" ? 5 : 1, findTransfer = node ? findTransferOn(node, 84532, waits) : null;
  const bought = new Set<string>();   // the payments and the transactions that have bought something
  let runs = 0;
  const rpc = async (method: string, ...params: unknown[]) => {
    const r = await fetch(node, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(5000), body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
    const d: any = await r.json();
    if (d.error) throw new Error("the chain did not answer");
    return d.result;
  };
  /** Why this transaction is no payment for an offer of the last ten minutes, or null. */
  const whyNoPayment = async (tx: string): Promise<string | null> => {
    const receipt = await rpc("eth_getTransactionReceipt", tx);
    if (receipt?.status !== "0x1") return "there is no such transaction, or it failed";
    if (waits > 1 && Number(await rpc("eth_blockNumber")) - Number(receipt.blockNumber) + 1 < waits) return "it is too young; hand it in again in a moment";
    const price = BigInt(offer.amount), least = fault === "any_amount" ? 0n : fault === "one_unit_off" ? price - 1n : price;
    const paid = receipt.logs.some((l: any) => same(l.topics[0], TRANSFER) && (fault === "any_token" || same(l.address, offer.asset))
      && (fault === "any_recipient" || same(l.topics[2], `0x${padded(offer.payTo)}`)) && BigInt(l.data) >= least);
    if (!paid) return "it is no transfer of the price, in our token, to us";
    const time = Number((await rpc("eth_getBlockByNumber", receipt.blockNumber, false)).timestamp);
    return fault !== "any_age" && time < Date.now() / 1000 - OFFER_LASTS_S ? "it was made before the offer" : null;
  };
  const lookUp = async (payload: any): Promise<string | null> => {
    if (!findTransfer) return null;
    if (fault !== "nonce_is_paid") { const found = await findTransfer(payload, offer); return found === "never" ? null : found; }
    const a = payload.authorization, state = await rpc("eth_call", { to: offer.asset, data: `${STATE}${padded(a.from)}${a.nonce.slice(2)}` }, "latest");
    return BigInt(state) === 1n ? `0x${"0".repeat(64)}` : null;
  };
  const server = http.createServer(async (rq, rs) => {
    try { for await (const _ of rq); } catch { return; }   // its sender is gone, and there is nobody to answer
    const say = (code: number, body: unknown, headers: Record<string, string> = {}) => { rs.writeHead(code, { "content-type": "application/json", ...headers }); rs.end(JSON.stringify(body)); };
    if ((rq.url ?? "").split("?")[0] !== "/paid") return say(404, {});
    const refuse = (error: string) => say(402, { error }, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error, resource: { url: `http://${rq.headers.host}/paid` }, accepts: [offer] } as any) });
    const goods = (headers: Record<string, string> = {}) => say(200, { report: `gold, copy ${++runs}` }, headers);
    const tx = rq.headers["x-payment-tx"], h = rq.headers["payment-signature"];
    if (typeof tx === "string") {
      if (!/^0x[0-9a-fA-F]{64}$/.test(tx) || !node) return refuse("that names no transaction");
      const name = tx.toLowerCase();
      if (bought.has(name) && fault !== "used_again") return say(409, { error: "this transaction has bought an order already" });
      bought.add(name);   // before anything is awaited: two copies that come together buy once
      const no = await whyNoPayment(name).catch(() => "the chain could not be asked; send it again");
      if (no) { bought.delete(name); return refuse(no); }
      return goods();
    }
    if (typeof h !== "string") return refuse("pay");
    let payment: any;
    try { payment = decodePaymentSignatureHeader(h); } catch { return say(400, { error: "the payment header can't be read" }); }
    const name = paymentName(payment), used = () => say(409, { error: `payment ${payment.payload?.authorization?.nonce} has bought an order already` });
    if (bought.has(name)) return used();
    const verified: any = await service.verify(payment, terms).catch(() => null);
    if (verified?.isValid !== true) return refuse("the payment is not valid");
    const done: any = await service.settle(payment, terms).catch(() => null);
    const paidBy = done?.success === true ? done.transaction : service.isOpen(payment) ? await lookUp(payment.payload).catch(() => null) : null;
    if (!paidBy) return service.isOpen(payment) ? say(409, { error: done?.errorMessage }) : refuse("the payment was not settled");
    if (bought.has(name)) return used();
    bought.add(name).add(String(paidBy).toLowerCase());   // nor does its transaction buy again by the other way in
    return goods({ "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: paidBy, network: NETWORK, payer: payment.payload.authorization.from } as any) });
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, executed: () => runs, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
