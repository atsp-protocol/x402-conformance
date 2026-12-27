// XC-458: "duplicate" says seen, and not paid. The hardened example against a facilitator and a chain that this test scripts.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { keccak256, toHex } from "viem";
import { probePending } from "../src/pending.js";
import { signedExactPayload } from "../src/signer.js";
import { startDouble } from "../src/index.js";
import { BASE_SEPOLIA, DEVNET, startHardenedServer } from "../example/hardened-server.js";
import { findTransferOn } from "../example/find-transfer.js";

const pad = (a: string) => `0x${"0".repeat(24)}${a.slice(2).toLowerCase()}`;
const TX = `0x${"7a".repeat(32)}`, OTHER = `0x${"99".repeat(20)}`;
type Chain = "no chain" | "paid" | "nothing" | "cancelled" | "another payTo" | "too little" | "failed" | "silent" | "another chain" | "too young" | "another token"
  | "another event" | "another payer" | "no such log";

async function serve(on: (q: http.IncomingMessage, body: any, say: (o: unknown) => void, r: http.ServerResponse) => void) {
  const s = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    on(q, t ? JSON.parse(t) : null, (o) => { r.setHeader("content-type", "application/json"); r.end(JSON.stringify(o)); }, r);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, close: () => { s.closeAllConnections(); s.close(); } };
}

/** The first /settle gets no answer, the second hears "duplicate": what the buyer hears both times. */
async function lostThenDuplicate(chain: Chain, word = "duplicate_settlement") {
  let settles = 0, auth: any, offer: any;
  const fac = await serve((q, body, say, r) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    if (q.url === "/verify") return say({ isValid: true, payer: body.paymentPayload.payload.authorization.from });
    if (++settles === 1) return r.destroy();
    say({ success: false, errorReason: word, transaction: "", network: BASE_SEPOLIA });
  });
  const node = await serve((q, body, say, r) => {
    if (chain === "silent") return r.destroy();
    const result = (x: unknown) => say({ jsonrpc: "2.0", id: 1, result: x });
    if (body.method === "eth_chainId") return result(chain === "another chain" ? "0x2105" : "0x14a34");
    if (body.method === "eth_blockNumber") return result("0x100");
    if (body.method === "eth_getLogs") {   // the contract writes AuthorizationUsed for a transfer; a cancelled one has AuthorizationCanceled
      const asked = body.params[0].topics;
      const seen = chain !== "nothing" && chain !== "cancelled" && asked[0] === keccak256(toHex("AuthorizationUsed(address,bytes32)"))
        && asked[1] === pad(auth.from) && asked[2] === auth.nonce;
      return result(seen ? [{ transactionHash: TX }] : []);
    }
    const to = chain === "another payTo" ? OTHER : offer.payTo, value = chain === "too little" ? BigInt(offer.amount) - 1n : BigInt(offer.amount);
    const used = { address: offer.asset, data: "0x", topics: [keccak256(toHex("AuthorizationUsed(address,bytes32)")), pad(auth.from), auth.nonce] };
    result({ status: chain === "failed" ? "0x0" : "0x1", blockNumber: "0x100", logs: [...(chain === "no such log" ? [] : [used]), { address: chain === "another token" ? OTHER : offer.asset, data: toHex(value, { size: 32 }),
      topics: [keccak256(toHex(chain === "another event" ? "Approval(address,address,uint256)" : "Transfer(address,address,uint256)")),
        pad(chain === "another payer" ? OTHER : auth.from), pad(to)] }] });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA, 0, chain === "no chain" ? undefined : findTransferOn(node.url, 84532, chain === "too young" ? 2 : 1));
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString());
    offer = required.accepts[0];
    const payload = signedExactPayload(offer) as any;
    auth = payload.authorization;
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload })).toString("base64");
    const ask = async () => {
      const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }), text = await r.text();
      return { status: r.status, served: text.includes("paid content"), named: text.includes(auth.nonce), offer: r.headers.has("payment-required"),
        tx: text.includes(TX) };
    };
    return { first: await ask(), second: await ask(), third: await ask() };
  } finally { await shop.close(); fac.close(); node.close(); }
}

test("a duplicate without a transfer to us is never served, and the payment is named", async () => {
  for (const word of ["duplicate_settlement", "invalid_exact_evm_nonce_already_used"])
  for (const chain of ["no chain", "nothing", "cancelled", "another payTo", "too little", "failed", "silent", "another chain", "too young",
    "another token", "another event", "another payer", "no such log"] as Chain[]) {
    const { first, second, third } = await lostThenDuplicate(chain, word);
    assert.deepEqual(first, { status: 402, served: false, named: true, offer: false, tx: false }, chain);
    for (const x of [second, third]) assert.deepEqual(x, { status: 409, served: false, named: true, offer: false, tx: false }, chain);
  }
});

test("a duplicate whose transfer to us is on the chain is served once, with its transaction", async () => {
  for (const word of ["duplicate_settlement", "invalid_exact_evm_nonce_already_used"]) {
    const { second, third } = await lostThenDuplicate("paid", word);
    assert.deepEqual(second, { status: 200, served: true, named: true, offer: false, tx: true }, word);
    assert.deepEqual([third.status, third.served], [409, false], word);
  }
});

test("R18 passes a shop that names the payment on duplicate and says that the buyer has nothing yet", async () => {
  for (const network of [DEVNET, BASE_SEPOLIA]) {
    const d = await startDouble(0), s = await startHardenedServer(d.url, network);
    try {
      const [r] = await probePending(s.url, d, { network }), late = (r.detail as any).late_success;
      assert.equal(r.pass, true, JSON.stringify(r));
      assert.deepEqual([late.outcome, late.served, late.successful_settles], ["settled, not served, named", 0, 1]);
      assert.match(late.note, /your buyer has paid and has nothing yet/);
    } finally { await s.close(); await d.close(); }
  }
});

test("R18 still fails one that answers 402, never asked again, offers anew or names nothing", async () => {
  // The hardened example behind a front that changes the one answer to a retry which R18 is asked about.
  for (const wrong of ["none", "402", "never asked", "offers anew", "names nothing"]) {
    const d = await startDouble(0), s = await startHardenedServer(d.url, BASE_SEPOLIA);
    let lost = "", ref = "";
    const front = http.createServer(async (q, r) => {
      const sig = String(q.headers["payment-signature"] ?? "");
      if (wrong === "never asked" && sig && sig === lost) {   // it remembers, and asks nobody
        r.writeHead(409, { "content-type": "application/json" });
        return r.end(JSON.stringify({ error: "outcome unknown", payment: ref }));
      }
      const hooked = Boolean(d.onSettled), a = await fetch(s.url, { headers: sig ? { "PAYMENT-SIGNATURE": sig } : {} });
      let status = a.status, body = await a.text();
      const headers: Record<string, string> = { "content-type": "application/json" };
      for (const h of ["payment-required", "payment-response"]) if (a.headers.has(h)) headers[h] = a.headers.get(h)!;
      if (hooked && sig) { lost = sig; ref = JSON.parse(body).payment; }
      else if (sig && sig === lost && status === 409) {
        if (wrong === "402") status = 402;
        if (wrong === "offers anew") headers["payment-required"] = (await fetch(s.url)).headers.get("payment-required")!;
        if (wrong === "names nothing") body = JSON.stringify({ error: "conflict" });
      }
      r.writeHead(status, headers); r.end(body);
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const [r] = await probePending(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, d, { network: BASE_SEPOLIA });
      assert.equal(r.pass, wrong === "none", `${wrong}: ${JSON.stringify(r)}`);
      if (wrong !== "none") assert.match((r.detail as any).error, /settled, never served/, wrong);
    } finally { front.closeAllConnections(); front.close(); await s.close(); await d.close(); }
  }
});

test("one payment is served once, whatever spelling, member order, method or route it comes back with", async () => {
  // Every later /settle says duplicate, and the chain does show the transfer: only the record can say that it was used.
  let paid: any, offer: any, moved = 0;
  const fac = await serve((q, body, say) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    const a = body.paymentPayload.payload.authorization;
    if (q.url === "/verify") return say({ isValid: body.paymentPayload.payload.signature.length === 132, invalidReason: "invalid_payload", payer: a.from });
    if (paid) return say({ success: false, errorReason: "duplicate_settlement", transaction: "", network: BASE_SEPOLIA });
    paid = a; moved++;
    say({ success: true, transaction: TX, network: BASE_SEPOLIA, payer: a.from });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA, 0, async () => TX);
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString());
    offer = required.accepts[0];
    const p = signedExactPayload(offer) as any, a = p.authorization, origin = new URL(shop.url).origin;
    const upper = (x: string) => `0x${x.slice(2).toUpperCase()}`, turned = (o: any) => Object.fromEntries(Object.entries(o).reverse());
    const ask = async (path: string, payload: any, method = "GET", accepted = offer) => {
      const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload })).toString("base64");
      const r = await fetch(origin + path, { method, headers: { "PAYMENT-SIGNATURE": header }, ...(method === "POST" ? { body: "{}" } : {}) });
      return (await r.text()).includes("paid content");
    };
    assert.equal(await ask("/paid", p), true);
    const again: [string, any, string?, any?][] = [["/paid", p], ["/paid/", p], ["//paid", p], ["/PAID", p], ["/%70aid", p], ["/paid?x=1", p], ["/paid", p, "POST"],
      ["/paid", { ...p, note: 1 }], ["/paid", { signature: p.signature, authorization: turned(a) }], ["/paid", { ...p, signature: upper(p.signature) }],
      ["/paid", { ...p, authorization: { ...a, nonce: upper(a.nonce) } }], ["/paid", { ...p, authorization: { ...a, from: a.from.toLowerCase() } }],
      ["/paid", p, "GET", { ...offer, asset: offer.asset.toLowerCase() }], ["/paid", p, "GET", { ...offer, asset: OTHER }]];
    for (const [path, payload, method, accepted] of again) for (let i = 0; i < 2; i++) {
      assert.equal(await ask(path, payload, method, accepted), false, `${method ?? "GET"} ${path} ${JSON.stringify(payload).slice(0, 80)} ${accepted?.asset ?? ""}`);
    }
    assert.equal(moved, 1);
  } finally { await shop.close(); fac.close(); }
});

test("a payment that was seen before its first try here is never looked up and never served", async () => {
  let lookups = 0;
  const fac = await serve((q, body, say) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    if (q.url === "/verify") return say({ isValid: true, payer: body.paymentPayload.payload.authorization.from });
    say({ success: false, errorReason: "duplicate_settlement", transaction: "", network: BASE_SEPOLIA });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA, 0, async () => { lookups++; return TX; });
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), offer = required.accepts[0];
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload: signedExactPayload(offer) })).toString("base64");
    for (let i = 0; i < 3; i++) assert.equal((await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } })).status, 409);
    assert.equal(lookups, 0);
  } finally { await shop.close(); fac.close(); }
});

test("a smart wallet's payment is found on the chain, and a Permit2 payment, for which there is no look-up, gets 409", async () => {
  const from = `0x${"5a".repeat(20)}`;
  let paid: any, settles = 0;
  const fac = await serve((q, body, say, r) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    if (q.url === "/verify") return say({ isValid: true, payer: from });
    if (++settles % 2) return r.destroy();
    say({ success: false, errorReason: body.paymentPayload.payload.permit2Authorization ? "permit2_invalid_nonce" : "duplicate_settlement",
      transaction: "", network: BASE_SEPOLIA });
  });
  const node = await serve((q, body, say) => {
    const result = (x: unknown) => say({ jsonrpc: "2.0", id: 1, result: x });
    if (body.method === "eth_chainId") return result("0x14a34");
    if (body.method === "eth_blockNumber") return result("0x100");
    if (body.method === "eth_getLogs") return result(body.params[0].topics[1] === pad(from) ? [{ transactionHash: TX }] : []);
    const used = { address: paid.asset, data: "0x", topics: [keccak256(toHex("AuthorizationUsed(address,bytes32)")), pad(from), `0x${"01".repeat(32)}`] };
    result({ status: "0x1", blockNumber: "0x100", logs: [used, { address: paid.asset, data: toHex(BigInt(paid.amount), { size: 32 }),
      topics: [keccak256(toHex("Transfer(address,address,uint256)")), pad(from), pad(paid.payTo)] }] });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA, 0, findTransferOn(node.url, 84532));
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString());
    paid = required.accepts[0];
    const now = Math.floor(Date.now() / 1000), wrapped = `0x${"ab".repeat(320)}`;   // an ERC-6492 signature is longer than 65 bytes
    const wallet = { signature: wrapped, authorization: { from, to: paid.payTo, value: paid.amount, validAfter: "0", validBefore: String(now + 60),
      nonce: `0x${"01".repeat(32)}` } };
    const permit2 = { signature: wrapped, permit2Authorization: { from, permitted: { token: paid.asset, amount: paid.amount }, nonce: "7",
      spender: OTHER, deadline: String(now + 60), witness: { to: paid.payTo, validAfter: "0" } } };
    const got: Record<string, unknown[]> = {};
    for (const [name, payload] of Object.entries({ wallet, permit2 })) {
      const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: paid, payload })).toString("base64");
      got[name] = [];
      for (let i = 0; i < 2; i++) {
        const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } });
        const text = await r.text(), name402 = (payload as any).authorization?.nonce ?? '"payment":"7"';
        got[name].push(r.status, text.includes("paid content"));
        assert.ok(text.includes(name402), `${name}: ${text}`);
      }
    }
    assert.deepEqual(got, { wallet: [402, false, 200, true], permit2: [402, false, 409, false] });
  } finally { await shop.close(); fac.close(); node.close(); }
});

test("who knows only the name of a lost payment gets nothing for it", async () => {
  let settles = 0;
  const fac = await serve((q, body, say, r) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    if (q.url === "/verify") return say({ isValid: true, payer: body.paymentPayload.payload.authorization.from });
    if (++settles === 1) return r.destroy();
    say({ success: false, errorReason: "duplicate_settlement", transaction: "", network: BASE_SEPOLIA });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA, 0, async () => TX);
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), offer = required.accepts[0];
    const p = signedExactPayload(offer) as any;
    const ask = async (payload: any, method = "GET") => (await (await fetch(shop.url, { method, ...(method === "POST" ? { body: "{}" } : {}), headers: { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify(
      { x402Version: 2, resource: required.resource, accepted: offer, payload })).toString("base64") } })).text()).includes("paid content");
    assert.equal(await ask(p), false, "its answer was lost");
    assert.equal(await ask({ ...p, signature: `0x${"11".repeat(65)}` }), false, "another signature on the same nonce");
    assert.equal(await ask(p, "POST"), false, "what was asked first was the GET");
    assert.equal(await ask(p), true, "the buyer");
  } finally { await shop.close(); fac.close(); }
});

test("XC-458: one transfer pays for one nonce, also when a transaction uses two", async () => {
  const T = (x: string) => keccak256(toHex(x)), payer = `0x${"aa".repeat(20)}`, payTo = `0x${"bb".repeat(20)}`, asset = `0x${"cc".repeat(20)}`;
  const A = `0x${"01".repeat(32)}`, B = `0x${"02".repeat(32)}`;
  const used = (n: string) => ({ address: asset, data: "0x", topics: [T("AuthorizationUsed(address,bytes32)"), pad(payer), n] });
  const move = (to: string, v: number) => ({ address: asset, data: toHex(v, { size: 32 }), topics: [T("Transfer(address,address,uint256)"), pad(payer), pad(to)] });
  let logs: any[] = [];
  const node = await serve((_q, body, say) => say({ jsonrpc: "2.0", id: 1, result: ({ eth_chainId: "0x14a34", eth_blockNumber: "0x100", eth_getLogs: [{ transactionHash: TX }],
    eth_getTransactionReceipt: { status: "0x1", blockNumber: "0x100", logs } } as any)[body.method] }));
  try {
    const find = findTransferOn(node.url, 84532), offer = { asset, payTo, amount: "10000" };
    const paid = async (l: any[], nonce: string) => { logs = l; return await find({ authorization: { from: payer, nonce } }, offer) !== null; };
    assert.equal(await paid([used(A), move(payTo, 10000), used(B), move(payTo, 10000)], A), true, "two payments to us: the first");
    assert.equal(await paid([used(A), move(payTo, 10000), used(B), move(payTo, 10000)], B), true, "two payments to us: the second");
    assert.equal(await paid([used(A), move(payTo, 10000), used(B), move(payer, 1)], B), false, "B moved its money to the payer itself");
    assert.equal(await paid([used(B), move(payer, 1), used(A), move(payTo, 10000)], B), false, "the same, B first");
    assert.equal(await paid([move(payTo, 10000), used(B), move(payer, 1)], B), false, "a plain transfer beside it");
    assert.equal(await paid([move(payTo, 10000)], B), false, "a receipt without this nonce");
  } finally { await node.close(); }
});

test("XC-458: after a restart a payment that was spent before gets 409 and its name, and never a new offer", async () => {
  // The answer of /settle is lost and the money moved; the shop ends and starts anew, without its record; the buyer sends the same payment.
  const used = new Set<string>();
  const fac = await serve((q, body, say, r) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    const a = body.paymentPayload.payload.authorization;
    if (q.url === "/verify") return say(used.has(a.nonce) ? { isValid: false, invalidReason: "invalid_exact_evm_nonce_already_used", payer: a.from } : { isValid: true, payer: a.from });
    used.add(a.nonce);
    r.destroy();
  });
  let shop = await startHardenedServer(fac.url, BASE_SEPOLIA);
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), offer = required.accepts[0];
    const payload = signedExactPayload(offer) as any, nonce = payload.authorization.nonce;
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload })).toString("base64");
    const ask = async () => { const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }); return [r.status, r.headers.has("payment-required"), (await r.text()).includes(nonce)]; };
    assert.deepEqual(await ask(), [402, false, true], "the answer was lost: named, no offer");
    await shop.close();
    shop = await startHardenedServer(fac.url, BASE_SEPOLIA);
    for (const which of ["the first request after the restart", "the one after it"]) assert.deepEqual(await ask(), [409, false, true], which);
    // A payment that /verify refuses for another reason is told so, with an offer, as before.
    const other = signedExactPayload(offer) as any;
    const fresh = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource,
      accepted: { ...offer, amount: "1" }, payload: other })).toString("base64") } });
    assert.deepEqual([fresh.status, fresh.headers.has("payment-required")], [402, true], "a payment for other terms");
  } finally { await shop.close(); fac.close(); }
});

// XC-496: for the scheme exact, a settlement is final for the model server only when the answer names a transaction and the offer's network.
test("the model server takes a settlement as final only when the answer names a transaction and the offer's network", async () => {
  const answers = new Map<string, object>();   // what the stand-in's /settle says of each payment, by its nonce: always success
  const fac = await serve((q, body, say) => {
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
    const a = body.paymentPayload.payload.authorization;
    if (q.url === "/verify") return say({ isValid: true, payer: a.from });
    say({ success: true, payer: a.from, ...answers.get(a.nonce) });
  });
  const shop = await startHardenedServer(fac.url, BASE_SEPOLIA);
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), offer = required.accepts[0];
    const pay = async (answer: object) => {
      const payload = signedExactPayload(offer) as any, nonce = payload.authorization.nonce;
      answers.set(nonce, answer);
      const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload })).toString("base64");
      const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }), text = await r.text();
      return { goods: text.includes("paid content"), offer: r.headers.has("payment-required"), named: text.includes(nonce) };
    };
    const tx = (c: string) => "0x" + c.repeat(32);
    assert.deepEqual(await pay({ transaction: tx("ab"), network: BASE_SEPOLIA }), { goods: true, offer: false, named: true }, "the control: a transaction on the offer's network");
    for (const [what, answer] of [["no transaction", { transaction: "", network: BASE_SEPOLIA }],
        ["a transaction on a network that is not the offer's", { transaction: tx("cd"), network: "eip155:11155111" }]] as const) {
      assert.deepEqual(await pay(answer), { goods: false, offer: false, named: true }, `${what}: nothing is served, the payment is named, and no new offer comes`);
    }
  } finally { await shop.close(); fac.close(); }
});

// XC-487: with its file the model server knows every payment it asked /settle for, also when it is started anew; in memory it doesn't, and its end note says what
// that costs. The answer of /settle is lost and the money moved; the shop ends and starts anew; the buyer sends the same payment. What the service says then is the case.
test("after a restart the model server with its file makes no new offer in any words of the service, and without one only its end note's", async () => {
  const source = readFileSync(new URL("../../example/hardened-server.ts", import.meta.url), "utf8");
  const note = source.slice(source.indexOf("THE STORIES MEMORY FAILS (a shop")), top = source.split("\n").slice(0, 16).join("\n");
  assert.match(top, /THE RECORD LIES IN A FILE/); assert.match(top, /WITHOUT A FILE[^]*gone at a\s+\/\/ restart/); assert.match(top, /examples\/payment-record/);
  const CASES: Record<string, { says: string; offer: boolean; inTheNote?: RegExp }> = {
    "the payment was used": { says: "invalid_exact_evm_nonce_already_used", offer: false },
    "the payment's time is over": { says: "invalid_exact_evm_payload_authorization_valid_before", offer: true, inTheNote: /after the payment's time is over/ },
    "the payment service says that the payer has no funds": { says: "insufficient_funds", offer: true, inTheNote: /says "insufficient_funds"/ },
    // a refusal that stands in no list: the rule holds for it too, so the note has to say the rule and not only its examples
    "a refusal in words nobody listed": { says: "a_reason_that_no_list_holds", offer: true, inTheNote: /THE RULE: every\s+\/\/ refusal of \/verify that does not say "used before" gets a new offer/ },
  };
  for (const file of [true, false]) for (const lookUp of [false, true]) for (const [name, c] of Object.entries(CASES)) {
    const used = new Set<string>(), store = file ? join(mkdtempSync(join(tmpdir(), "x402c-487-")), "payments.jsonl") : undefined;
    const fac = await serve((q, body, say, r) => {
      if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }], extensions: [], signers: {} });
      const a = body.paymentPayload.payload.authorization;
      if (q.url === "/verify") return say(used.has(a.nonce) ? { isValid: false, invalidReason: c.says, payer: a.from } : { isValid: true, payer: a.from });
      if (used.has(a.nonce)) return say({ success: false, errorReason: c.says, transaction: "", network: BASE_SEPOLIA, payer: a.from });
      used.add(a.nonce);
      r.destroy();
    });
    const start = () => startHardenedServer(fac.url, BASE_SEPOLIA, 0, lookUp ? async () => "0x" + "ef".repeat(32) : undefined, store);
    let shop = await start();
    try {
      const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), offer = required.accepts[0];
      const payload = signedExactPayload(offer) as any;
      const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted: offer, payload })).toString("base64");
      const ask = async () => { const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }), text = await r.text();
        return { goods: r.status === 200, offer: r.headers.has("payment-required"), named: text.includes(payload.authorization.nonce) }; };
      assert.deepEqual(await ask(), { goods: false, offer: false, named: true }, "the answer was lost: named, no goods, no offer");
      await shop.close();
      shop = await start();
      const where = `${name}, ${lookUp ? "with" : "without"} a look-up, ${file ? "in a file" : "in memory"}`;
      const first = await ask(), second = await ask();
      if (file) {
        assert.deepEqual(first, { goods: lookUp, offer: false, named: true }, where);
        assert.deepEqual(second, { goods: false, offer: false, named: true }, `${where}: once more`);
      } else {
        for (const x of [first, second]) assert.deepEqual([x.goods, x.offer], [false, c.offer], where);
        if (c.offer) assert.match(note, c.inTheNote!, `a new offer comes here, so the end note has to say it: ${name}`);
      }
    } finally { await shop.close(); fac.close(); }
  }
});

test("never is said by the chain's clock and not by the shop's", async () => {
  const now = Math.floor(Date.now() / 1000), payer = `0x${"aa".repeat(20)}`, offer = { asset: `0x${"cc".repeat(20)}`, payTo: `0x${"bb".repeat(20)}`, amount: "10000" };
  // a chain of 0x1000 blocks, two seconds each; `clock` is the time of its newest one
  const chain = { clock: now, error: false, stamp: true, logs: [] as any[], receipt: null as any, id: "0x14a34", spent: false }, LAST = 0x1000;
  const node = await serve((_q, body, say) => say({ jsonrpc: "2.0", id: 1, ...(chain.error && body.method === "eth_getBlockByNumber" ? { error: { message: "no such block" } } : { result: ({ eth_chainId: chain.id, eth_blockNumber: toHex(LAST),
    eth_getLogs: chain.logs, eth_getTransactionReceipt: chain.receipt, eth_call: `0x${(chain.spent ? "1" : "0").padStart(64, "0")}`, eth_getBlockByNumber: chain.stamp ? { timestamp: toHex(chain.clock - 2 * (LAST - Number(body.method === "eth_getBlockByNumber" ? body.params[0] : 0))) } : {} } as any)[body.method] }) }));
  const find = findTransferOn(node.url, 84532), ask = (validBefore: number, validAfter = now - 600) =>
    find({ authorization: { from: payer, nonce: `0x${"01".repeat(32)}`, validBefore: String(validBefore), validAfter: String(validAfter) } }, offer);
  const again = (o: Partial<typeof chain>) => Object.assign(chain, { clock: now, error: false, stamp: true, logs: [], receipt: null, id: "0x14a34", spent: false }, o);
  try {
    assert.equal(await ask(now + 60), null, "its time isn't over");
    assert.equal(await ask(now - 60), "never", "over by more than twelve blocks");
    assert.equal(await ask(now - 10), null, "over, and not by twelve blocks yet");
    assert.equal(await ask(now - 24), "never", "the block that lies twelve behind has the very time of validBefore");
    again({ clock: now - 3600 });
    assert.equal(await ask(now - 60), null, "the shop's clock says over; the node lags an hour: the chain hasn't said it");
    again({ clock: now + 3600 });
    assert.equal(await ask(now + 60, now), "never", "the shop's clock says it is good; the chain's says it is over");
    again({});
    assert.equal(await ask(now - 60, now - 7200), null, "the blocks that were read don't reach back to when the payment could first be used");
    again({ error: true }); assert.equal(await ask(now - 60).catch(() => null), null, "a node that answers an error");
    again({ stamp: false }); assert.equal(await ask(now - 60), null, "a block without a time");
    again({ spent: true }); assert.equal(await ask(now - 60), null, "a node that lags has no log of it, and the token says that it was used: the buyer may have paid");
    again({ id: "0x1" }); assert.equal(await ask(now - 60), null, "a node of another chain");
    again({ logs: [{ transactionHash: TX }] }); assert.equal(await ask(now - 60), null, "its nonce was used in a transaction that the node doesn't hand out: not known");
    again({ logs: [{ transactionHash: TX }], receipt: { status: "0x1", blockNumber: "0x100", logs: [] } });
    assert.equal(await ask(now - 60), "never", "used for something that is no transfer to us, and over");
  } finally { node.close(); }
});
