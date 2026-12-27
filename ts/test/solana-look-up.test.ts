// A lost payment on Solana is found by the message its payer signed: example/find-transfer.ts, alone and behind hardened-server.ts. The node is a
// stand-in that answers as the documented JSON-RPC does; no cluster is asked.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { findSolanaTransferOn } from "../example/find-transfer.js";
import { startHardenedServer } from "../example/hardened-server.js";

const NETWORK = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG", SIGNATURE = "5".repeat(88);
async function serve(on: (q: http.IncomingMessage, body: any, say: (o: unknown) => void, r: http.ServerResponse) => void) {
  const s = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    on(q, t ? JSON.parse(t) : null, (o) => { r.setHeader("content-type", "application/json"); r.end(JSON.stringify(o)); }, r);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, close: () => { s.closeAllConnections(); s.close(); } };
}
const none = Buffer.alloc(64), wire = (signatures: Buffer[], message: Buffer) => Buffer.concat([Buffer.from([signatures.length]), ...signatures, message]).toString("base64");
/** What the payer sends: two places, the fee payer's empty, and a message. */
const signed = () => { const message = randomBytes(180), mine = randomBytes(64); return { message, mine, transaction: wire([none, mine], message) }; };
type Payment = ReturnType<typeof signed>;
const CHAINS = ["paid", "nothing", "failed", "failed inside", "too little", "another owner", "another token", "another payment with the same memo", "another signer", "another cluster", "silent", "no account"] as const;
type Chain = (typeof CHAINS)[number];

function node(chain: Chain, p: () => Payment, offer: () => { asset: string; payTo: string; amount: string }) {
  return serve((_q, body, say, r) => {
    if (chain === "silent") return r.destroy();
    const result = (x: unknown) => say({ jsonrpc: "2.0", id: 1, result: x }), o = offer(), pay = p();
    if (body.method === "getGenesisHash") return result(chain === "another cluster" ? "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d" : GENESIS);
    if (body.method === "getTokenAccountsByOwner") return result({ value: chain === "no account" ? [] : [{ pubkey: "A".repeat(43) }] });
    if (body.method === "getSignaturesForAddress") {
      assert.equal(body.params[1].commitment, "finalized");
      return result([{ signature: "4".repeat(88), err: { any: 1 } }, { signature: "3".repeat(88), err: null }, ...(chain === "nothing" ? [] : [{ signature: SIGNATURE, err: chain === "failed" ? { InstructionError: [0, 1] } : null }])]);
    }
    const before = 5_000_000n, moved = chain === "too little" ? BigInt(o.amount) - 1n : BigInt(o.amount);
    const balance = (amount: bigint) => [{ owner: chain === "another owner" ? "B".repeat(43) : o.payTo, mint: chain === "another token" ? "C".repeat(43) : o.asset, uiTokenAmount: { amount: String(amount) } },
      { owner: "D".repeat(43), mint: o.asset, uiTokenAmount: { amount: String(90_000_000n - amount) } }];
    const other = body.params[0] !== SIGNATURE || chain === "another payment with the same memo";   // somebody else's transfer of the same amount to us
    result({ transaction: [wire([randomBytes(64), other || chain === "another signer" ? randomBytes(64) : pay.mine], other ? randomBytes(180) : pay.message), "base64"],
      meta: { err: chain === "failed inside" ? { InstructionError: [0, 1] } : null, preTokenBalances: balance(before), postTokenBalances: balance(before + moved) } });
  });
}

test("a Solana payment is found by the message its payer signed, and by nothing else", async () => {
  const offer = { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", payTo: "E".repeat(43), amount: "10000" };
  for (const chain of CHAINS) {
    const p = signed(), n = await node(chain, () => p, () => offer), find = findSolanaTransferOn(n.url, NETWORK);
    try {
      const found = await find({ transaction: p.transaction }, offer).catch(() => "no answer");
      assert.equal(found, chain === "paid" ? SIGNATURE : chain === "silent" ? "no answer" : null, chain);
      if (chain === "paid") for (const transaction of ["", "AA==", "no base64 at all", wire([none, none], p.message), undefined])
        assert.equal(await find({ transaction }, offer), null, `${transaction}: names no payment`);
    } finally { n.close(); }
  }
});

test("the hardened example serves a Solana payment whose answer was lost once the chain shows it, once, and never on the word duplicate alone", async () => {
  for (const chain of ["paid", "nothing", "too little", "another signer"] as const) {
    let settles = 0, offer: any;
    const p = signed();
    const fac = await serve((q, _body, say, r) => {
      if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: NETWORK, extra: { feePayer: "F".repeat(43) } }], extensions: [], signers: {} });
      if (q.url === "/verify") return say({ isValid: true, payer: "D".repeat(43) });
      if (++settles === 1) return r.destroy();
      say({ success: false, errorReason: "duplicate_settlement", transaction: "", network: NETWORK });
    });
    const n = await node(chain, () => p, () => offer), shop = await startHardenedServer(fac.url, NETWORK, 0, findSolanaTransferOn(n.url, NETWORK));
    try {
      const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString());
      offer = required.accepts[0];
      const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload: { transaction: p.transaction } })).toString("base64");
      const ask = async () => { const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }), text = await r.text(); return [text.includes("paid content"), r.headers.has("payment-required")]; };
      const got = [await ask(), await ask(), await ask()];
      assert.deepEqual(got.map((x) => x[1]), [false, false, false], `${chain}: no new offer`);
      assert.deepEqual(got.map((x) => x[0]).slice(0, 2), [false, chain === "paid"], chain);
      if (chain !== "paid") assert.equal(got[2][0], false, chain);
    } finally { await shop.close(); fac.close(); n.close(); }
  }
});
