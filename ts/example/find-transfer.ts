// XC-458: did this payment reach us? Asked of the chain, over plain JSON-RPC: for an EIP-3009 payment on an EVM network, and below for a payment
// of the scheme exact on Solana.
//
// A facilitator that says "duplicate" has seen the payment before. That is no proof that anybody was paid: its first try may have failed
// after that. A used nonce is no proof either: a payer can cancel an authorization, and a contract can use it for another transfer.
// What proves it is a successful transaction in which this payer's nonce was used FOR a transfer of at least the price to this address. One
// transaction can use several nonces, so a transfer somewhere in it isn't enough: it may belong to another one, and one payment would count
// twice. USDC writes AuthorizationUsed and then the Transfer it was used for; the one that counts is this token's next log. This
// rests on that order: for a token that writes the Transfer first, the next log can belong to another nonce. Don't use it there.
import { keccak256, toHex } from "viem";

const topic = (signature: string) => keccak256(toHex(signature));
const USED = topic("AuthorizationUsed(address,bytes32)");
const TRANSFER = topic("Transfer(address,address,uint256)");
const USED_BY = topic("authorizationState(address,bytes32)").slice(0, 10);
const padded = (address: string) => `0x${"0".repeat(24)}${address.slice(2).toLowerCase()}`;

/** Three answers. The transaction that paid. "never": it hasn't paid and can't any more, by the chain's own clock. null: not known, which is
 *  not found so far, too young, a node that lags or answered a part, or the chain didn't answer: the payment stays open. */
export type FindTransfer = (payload: any, offer: { asset: string; payTo: string; amount: string }) => Promise<string | "never" | null>;

/** chainId: the offer's; a node of another chain is not believed. confirmations: how many blocks you wait for is your choice, by what you
 *  sell; 1 is a mined transaction, which a chain can still take back. blocks: how far back to look. afterBlocks: "never" is said when a block
 *  that lies so many behind the newest has a time of validBefore or later, and the blocks that were read reach back to validAfter. Your own
 *  clock is not asked. */
export function findTransferOn(rpcUrl: string, chainId: number, confirmations = 1, blocks = 2000, afterBlocks = 12): FindTransfer {
  const rpc = async (method: string, params: unknown[]) => {
    const r = await fetch(rpcUrl, { method: "POST", headers: { "content-type": "application/json" }, redirect: "error",
      signal: AbortSignal.timeout(5000), body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
    const d: any = await r.json();
    if (d.error) throw new Error("the chain did not answer");
    return d.result;
  };
  return async (payload, offer) => {
    const a = payload?.authorization, same = (x: unknown, y: string) => String(x).toLowerCase() === y.toLowerCase();
    if (!/^0x[0-9a-fA-F]{40}$/.test(a?.from) || !/^0x[0-9a-fA-F]{64}$/.test(a?.nonce)) return null;
    if (Number(await rpc("eth_chainId", [])) !== chainId) return null;
    const now = Number(await rpc("eth_blockNumber", [])), from = Math.max(0, now - blocks);
    let open = false;   // a transaction with this nonce that can't be judged yet
    const used = await rpc("eth_getLogs", [{ address: offer.asset, topics: [USED, padded(a.from), a.nonce.toLowerCase()],
      fromBlock: toHex(from), toBlock: "latest" }]);
    for (const { transactionHash } of used) {
      const receipt = await rpc("eth_getTransactionReceipt", [transactionHash]);
      if (!receipt || now - Number(receipt.blockNumber) + 1 < confirmations) { open = true; continue; }
      if (receipt.status !== "0x1") continue;
      const logs = receipt.logs.filter((l: any) => same(l.address, offer.asset));
      const at = logs.findIndex((l: any) => same(l.topics[0], USED) && same(l.topics[1], padded(a.from)) && same(l.topics[2], a.nonce));
      const moved = at < 0 ? undefined : logs[at + 1];
      if (moved && same(moved.topics[0], TRANSFER) && same(moved.topics[1], padded(a.from)) && same(moved.topics[2], padded(offer.payTo))
        && BigInt(moved.data) >= BigInt(offer.amount)) return transactionHash;
    }
    // Not found. Is it over? The token refuses an authorization from validBefore on, and only the time of a block says when that is.
    if (open || !/^\d{1,78}$/.test(String(a.validBefore)) || !/^\d{1,78}$/.test(String(a.validAfter)) || now < afterBlocks) return null;
    const time = async (n: number) => {
      const stamp = (await rpc("eth_getBlockByNumber", [toHex(n), false]))?.timestamp;
      return typeof stamp === "string" && /^0x[0-9a-fA-F]{1,16}$/.test(stamp) ? BigInt(stamp) : null;
    };
    const late = await time(now - afterBlocks), early = from ? await time(from) : 0n;
    if (late === null || early === null || late < BigInt(a.validBefore) || early > BigInt(a.validAfter)) return null;
    if (used.length) return "never";   // its one use was seen, and it was no payment to this address
    // The logs may have come from a node that lags behind the one that told the height, and a log that is missing looks like none. So the token itself is
    // asked, AT THAT BLOCK: a node that doesn't have it says so, and an authorization unused there is unused for ever.
    const state = await rpc("eth_call", [{ to: offer.asset, data: USED_BY + padded(a.from).slice(2) + a.nonce.slice(2) }, toHex(now - afterBlocks)]);
    return /^0x0{64}$/.test(String(state)) ? "never" : null;
  };
}

/** The message that the payer signed, and the signatures that came with it: a Solana transaction is a count, that many signatures of 64
 *  bytes, and the message. The fee payer's place is empty (zeros) until the payment service signs; the message doesn't change by that. */
function parts(base64: unknown): { message: Buffer; signed: string[] } | null {
  if (typeof base64 !== "string") return null;
  const raw = Buffer.from(base64, "base64"), count = raw[0];
  if (!count || count > 127 || raw.length <= 1 + 64 * count) return null;
  const signatures = Array.from({ length: count }, (_, i) => raw.subarray(1 + 64 * i, 65 + 64 * i).toString("hex"));
  return { message: raw.subarray(1 + 64 * count), signed: signatures.map((x) => (/^0+$/.test(x) ? "" : x)) };
}

/** On Solana the name of a transaction is the fee payer's signature, which the shop doesn't know when the answer of /settle was lost. But the
 *  transaction that lands holds the very message the payer signed, and the payer's signature in its place: the one with that message IS the
 *  payment. No memo is asked. It counts when it did not fail and your balance of the token rose in it by at least the price.
 *  network: the offer's; a node of another cluster is not believed. commitment: "finalized" can't be taken back; "confirmed" is sooner and
 *  nearly never is. It never says "never": what it doesn't find stays open. last: how many of your token account's newest transactions are looked through; a busy shop needs more, or an index. */
export function findSolanaTransferOn(rpcUrl: string, network: string, commitment: "confirmed" | "finalized" = "finalized", last = 200): FindTransfer {
  const rpc = async (method: string, params: unknown[]) => {
    const r = await fetch(rpcUrl, { method: "POST", headers: { "content-type": "application/json" }, redirect: "error",
      signal: AbortSignal.timeout(5000), body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
    const d: any = await r.json();
    if (d.error) throw new Error("the chain did not answer");
    return d.result;
  };
  return async (payload, offer) => {
    const paid = parts(payload?.transaction);
    if (!paid || !paid.signed.some(Boolean)) return null;
    if (`solana:${String(await rpc("getGenesisHash", [])).slice(0, 32)}` !== network) return null;
    const accounts = (await rpc("getTokenAccountsByOwner", [offer.payTo, { mint: offer.asset }, { encoding: "base64", commitment }])).value;
    const held = (balances: any[]) => (balances ?? []).filter((b) => b.owner === offer.payTo && b.mint === offer.asset)
      .reduce((sum, b) => sum + BigInt(b.uiTokenAmount.amount), 0n);
    for (const { pubkey } of accounts) {
      for (const { signature, err } of await rpc("getSignaturesForAddress", [pubkey, { limit: last, commitment }])) {
        if (err) continue;
        const tx = await rpc("getTransaction", [signature, { encoding: "base64", commitment, maxSupportedTransactionVersion: 0 }]);
        const landed = parts(tx?.transaction?.[0]);
        if (!landed || !landed.message.equals(paid.message) || paid.signed.some((x, i) => x && x !== landed.signed[i])) continue;
        return tx.meta && tx.meta.err === null && held(tx.meta.postTokenBalances) - held(tx.meta.preTokenBalances) >= BigInt(offer.amount) ? signature : null;
      }
    }
    return null;
  };
}
