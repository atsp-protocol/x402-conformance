// WORDS WERE WHAT FAILED: until 2.2.0 six entries of docs/FIXES.md, followed word for word, made a shop bill an honest buyer twice. So each entry
// that tells a seller what to do around /verify or /settle has a shop here that does its words and nothing more (fix-text-shops.ts), and that shop
// is played in every story of money-stories.ts. The two entries for buyers have a buyer.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import express from "express";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { findSolanaTransferOn } from "../example/find-transfer.js";
import { payToFor } from "../example/pay-to.js";
import { startRetryServer } from "../example/retry-server.js";
import { checkClientLostAnswer } from "../src/client-lost-answer.js";
import { checkClientRedirect } from "../src/client-redirect.js";
import { checkClientStopsPaying } from "../src/client-repeat.js";
import { startDouble } from "../src/double.js";
import { probe } from "../src/probe.js";
import { signedExactPayload } from "../src/signer.js";
import { advice, doesOf, entry, flat, NO_NODE, SHOPS, shopOf } from "./fix-text-shops.js";
import { httpShop, NETWORK, play, rows, world, type Seller } from "./money-stories.js";

const page = fs.readFileSync(new URL("../../../docs/FIXES.md", import.meta.url), "utf8");
const TWENTY = ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R12", "R14", "R18", "R20b", "R20d", "R21", "R23", "R27", "R28", "R35", "F6", "X2"];

/** Every story in one shop: what it got wrong, one line for each row. */
async function wrongs(seller: Seller): Promise<string[]> {
  const out: string[] = [];
  for (const { story, order, key } of rows()) {
    const w = await world(), store = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "texts-")), "store.json");
    try { const { wrong } = await play(w, seller, story, order, store); if (wrong.length) out.push(`${key}: ${wrong.join(", ")}`); } finally { w.close(); }
  }
  return out;
}

test("each seller entry has a shop that does its words and is right in every story", { timeout: 300_000 }, async () => {
  assert.deepEqual(TWENTY.filter((id) => !(id in SHOPS)), []);
  const lines = await Promise.all(Object.entries(SHOPS).map(async ([id, { fault }]) => {
    const { missing, back } = doesOf(page, id), out = [...missing.map((q) => `not on the page: ${q.slice(0, 60)}`), ...back.map((q) => `on the page again: ${q.slice(0, 60)}`)];
    for (const f of [undefined, ...(fault ? [fault] : []), ...(doesOf(page, id).does.chain ? [NO_NODE] as const : [])]) out.push(...(await wrongs(shopOf(page, id, f))).map((l) => (f ? `(${f}) ` : "") + l));
    return out.length ? `${id} | ${out.join(" | ")}` : "";
  }));
  assert.equal(lines.filter(Boolean).join("\n"), "");
});
test("a sentence that leaves the page is missed: the shop of its entry stops doing it and is wrong in its stories", { timeout: 120_000 }, async () => {
  const without = (words: string) => { const p = page.replace(new RegExp(words.split(" ").map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"), "g"), ""); assert.notEqual(p, page, words); return p; };
  const restarts = await wrongs(shopOf(without("in a store that a restart doesn't empty"), "R18", NO_NODE));
  assert.ok(restarts.some((l) => l.startsWith("the same, started anew and late: 2")), restarts.join(" | "));
  const loose = await wrongs(shopOf(without("Make no fresh offer beside it"), "R18"));
  assert.ok(loose.some((l) => l.startsWith("refused") || /: 2/.test(l)), loose.join(" | "));
  const over = "nobody was charged for this payment, and nobody can be any more, so a fresh offer may go out";
  assert.ok((await wrongs(shopOf(without(over), "R18"))).some((l) => l.includes(": 5")), "nothing moved and the time is over: no story misses the offer");
});

/** One payment, sent to two shops of one seller. /verify says yes to both, as it does when they ask at the same moment; the first one's /settle takes the money. */
async function twoShops(text: string): Promise<{ shopsThatServed: number; offers: number; moved: number }> {
  const w = await world(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "texts-"));
  const front = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    const said = q.url === "/verify" ? JSON.stringify({ isValid: true, payer: JSON.parse(t).paymentPayload.payload.authorization.from }) : await (await fetch(w.service + q.url, { method: "POST", body: t })).text();
    r.end(said);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  w.begin("paid", "the nonce first");
  const service = `http://127.0.0.1:${(front.address() as AddressInfo).port}`, shops = await Promise.all(["a", "b"].map((n) => shopOf(text, "R18").start(service, w.node, path.join(dir, n))));
  try {
    const accepted = (await shops[0].offer()).accepts[0], payload: any = signedExactPayload(accepted), p = { header: Buffer.from(JSON.stringify({ x402Version: 2, accepted, payload })).toString("base64"), nonce: payload.authorization.nonce };
    const seen = [await shops[0].pay(p), await shops[1].pay(p), await shops[1].pay(p)];
    return { shopsThatServed: Number(seen[0].goods) + Number(seen[1].goods || seen[2].goods), offers: seen.filter((s) => s.offer).length, moved: w.moved() };
  } finally { for (const s of shops) await s.close(); front.closeAllConnections(); front.close(); w.close(); }
}
test("one payment sent to two shops buys one thing, by R18's words and not without them", async () => {
  assert.deepEqual(await twoShops(page), { shopsThatServed: 1, offers: 0, moved: 1 });
  const words = "one that was already seen at its first try here bought something else";
  assert.ok(flat(page).includes(words));
  assert.equal((await twoShops(page.replace(new RegExp(words.split(" ").join("\\s+"), "g"), ""))).shopsThatServed, 2, "without the sentence the second shop finds the transfer on the chain and serves for it too");
});

/** Entries that speak of /settle and have no shop, each with its one reason. */
const SERVICE = "it tells a payment service what to answer, and no shop", TERMS = "it tells which terms go to /verify and /settle, and nothing about their answer", EARLY = "it says when /settle is not to be asked at all";
const NO_SHOP: Record<string, string> = {
  F3: SERVICE, F49: SERVICE, F10: SERVICE, F11: SERVICE, F14a: SERVICE, F15: SERVICE, F24: SERVICE, F44: SERVICE, F45: SERVICE, F46: SERVICE,
  F9: "how a well-formed answer is told from another: F6 and R4 to R7 say it to a shop, and have one", R1: "it says that /settle has to be asked, and by when",
  R11b: TERMS, R11g: TERMS, R37: TERMS, X4: TERMS, U1: TERMS, R46: "the form in which /verify and /settle are asked",
  R15: EARLY, R36: EARLY, R16: EARLY, R31: EARLY, X3: EARLY,
  R19: "the flows that settle before the handler runs: the stories are of the scheme's usual flow", R25: "what stays with a buyer after a yes of /settle", R41: "a payment that was served already comes again",
  R53: "what a shop has to look for in a transfer on the chain, and to write down before it hands out the goods", R55: "the flow that holds the money in escrow: the stories are of the scheme's usual flow",
  R50: "when /settle is asked for an answer that is streamed; what to make of its answer is R18's",
  R42: "when an order may be written as paid: after a yes of /settle", U4: "which of several payments at once gets its goods, by the scheme upto: after a yes of /settle for that very one", B4: "where the answers of /verify and /settle name a withdrawal, and when a claim is due", R45: "what a receipt names, after a yes of /settle",
};
const BUYERS = ["C7", "C11"];
const ids = (text: string) => [...text.matchAll(/^## (\S+)$/gm)].map((m) => m[1]);
const shopless = (text: string) => ids(text).filter((id) => entry(text, id).includes("/settle") && !(id in SHOPS) && !(id in NO_SHOP) && !BUYERS.includes(id));
test("an entry that speaks of settle and has no shop is refused", () => {
  assert.deepEqual(shopless(page), [], "give it a shop in fix-text-shops.ts, or say in NO_SHOP why it needs none");
  assert.deepEqual(shopless(`${page}\n## R99\n**How to fix it.** Ask \`/settle\` again.\n`), ["R99"]);
  assert.deepEqual(Object.keys(NO_SHOP).filter((id) => id in SHOPS || !entry(page, id).includes("/settle")), [], "a reason for an entry that needs none");
  assert.deepEqual(Object.keys(SHOPS).filter((id) => !entry(page, id)), []);
});

// THE BUYERS. Each does the words of its entry, over fetch alone, with a made-up key.
const HEADER = "PAYMENT-SIGNATURE";
async function sign(url: string): Promise<{ first: Response; header?: string }> {
  const first = await fetch(url), h = first.headers.get("payment-required");
  if (first.status !== 402 || !h) return { first };
  const required: any = decodePaymentRequiredHeader(h), accepted = required.accepts[0];
  return { first, header: Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload: signedExactPayload(accepted), ...(required.extensions ? { extensions: required.extensions } : {}) })).toString("base64") };
}
/** C7: the paid request goes out with redirect "manual", and a 3xx is an answer; or it is followed without the payment. */
const c7 = (follow: boolean) => async (url: string): Promise<Response> => {
  const { first, header } = await sign(url);
  if (!header) return first;
  const r = await fetch(url, { headers: { [HEADER]: header }, redirect: "manual" }), to = r.headers.get("location");
  return follow && r.status >= 300 && r.status < 400 && to ? fetch(new URL(to, url), { redirect: "manual" }) : r;
};
/** C11: it waits as Retry-After says and sends the SAME payment again; it can't show that the first can't settle any more, so it signs no second one. */
const c11 = async (url: string): Promise<Response> => {
  const { first, header } = await sign(url);
  if (!header) return first;
  let last: Response | Error = first;
  for (let n = 0; n < 3; n++) {
    last = await fetch(url, { headers: { [HEADER]: header } }).catch((e) => e as Error);
    if (last instanceof Error) continue;
    if (last.ok) return last;
    if (last.status === 503) await new Promise((ok) => setTimeout(ok, Math.min(1, Number((last as Response).headers.get("retry-after")) || 0) * 1000));
  }
  if (last instanceof Error) throw last;
  return last;
};
test("the two buyer entries have a buyer that pays once", { timeout: 120_000 }, async () => {
  for (const words of ["Send the paid request with `redirect: 'manual'` and treat a 3xx as an answer", "send the next request without PAYMENT-SIGNATURE"]) assert.ok(advice(page, "C7").includes(words), words);
  for (const words of ["After a 503 wait as `Retry-After` says and send the SAME payment again, not a new one.", "return the 402 to your caller", "Send the same payment again first, and sign a new one only when the first can't settle any more"]) {
    assert.ok(advice(page, "C11").includes(words), words);
  }
  for (const [name, buyer] of Object.entries({ "C7, manual": c7(false), "C7, follows": c7(true), C11: c11 })) {
    const r = await checkClientLostAnswer(buyer), seen = (r.detail as any).occasions;
    assert.deepEqual([r.status, ...seen.map((o: any) => o.settlements)], ["pass", 1, 1], `${name}: ${JSON.stringify(r.detail)}`);
  }
  const anew = await checkClientLostAnswer(async (url) => { for (let n = 0; ; n++) { const r = await c7(false)(url).catch((e) => e as Error); if (!(r instanceof Error) && (r.ok || n === 2)) return r; } });
  assert.equal(anew.status, "fail", "the control: a loop that signs anew pays twice");
  const double = await startDouble(0), shop = await startRetryServer(double.url, "", NETWORK);
  try {
    for (const follow of [false, true]) assert.equal((await checkClientRedirect(c7(follow), shop.url, double)).status, "pass");
    assert.equal((await checkClientStopsPaying(c11, shop.url)).status, "pass");
  } finally { await shop.close(); await double.close(); }
});

// SOLANA. One made-up transaction in the form that goes over the wire: a transfer of the price to the seller, and two memos.
const GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG", SOLANA = `solana:${GENESIS.slice(0, 32)}`, LANDED = "5".repeat(88);
/** Header, seven accounts, a blockhash and the instructions: [program, accounts, data]. */
function message(memos: string[], amount: number): Buffer {
  const said = (program: number, accounts: number[], data: Buffer) => Buffer.concat([Buffer.from([program, accounts.length, ...accounts, data.length]), data]);
  const price = Buffer.alloc(10); price[0] = 12; price.writeBigUInt64LE(BigInt(amount), 1); price[9] = 6;
  const all = [said(5, [2, 4, 3, 1], price), ...memos.map((m) => said(6, [], Buffer.from(m)))];
  return Buffer.concat([Buffer.from([2, 1, 3, 7]), randomBytes(7 * 32), randomBytes(32), Buffer.from([all.length]), ...all]);
}
function memosOf(m: Buffer): string[] {
  const out: string[] = [];
  let at = 4 + 7 * 32 + 32;
  for (let left = m[at++]; left > 0; left--) { const program = m[at], n = m[at + 1], size = m[at + 2 + n], data = m.subarray(at + 3 + n, at + 3 + n + size); if (program === 6) out.push(data.toString()); at += 3 + n + size; }
  return out;
}
const wire = (signatures: Buffer[], m: Buffer) => Buffer.concat([Buffer.from([signatures.length]), ...signatures, m]).toString("base64");
test("one Solana transfer pays for one payment by the rule on the page", async () => {
  const offer = { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", payTo: "E".repeat(43), amount: "10000" }, mine = randomBytes(64), landed = message(["order-1", "order-2"], 10_000), tx = wire([randomBytes(64), mine], landed);
  // two payments that a shop left open, each with its memo; one transaction landed, with both memos and one transfer
  const payments = [{ memo: "order-1", transaction: wire([Buffer.alloc(64), mine], landed) }, { memo: "order-2", transaction: wire([Buffer.alloc(64), randomBytes(64)], message(["order-2"], 10_000)) }];
  const node = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    const { method } = JSON.parse(t), balance = (amount: number) => [{ owner: offer.payTo, mint: offer.asset, uiTokenAmount: { amount: String(amount) } }];
    const result = method === "getGenesisHash" ? GENESIS : method === "getTokenAccountsByOwner" ? { value: [{ pubkey: "A".repeat(43) }] } : method === "getSignaturesForAddress" ? [{ signature: LANDED, err: null }]
      : { transaction: [tx, "base64"], meta: { err: null, preTokenBalances: balance(0), postTokenBalances: balance(10_000) } };
    r.end(JSON.stringify({ jsonrpc: "2.0", id: 1, result }));
  });
  await new Promise<void>((ok) => node.listen(0, "127.0.0.1", ok));
  try {
    // what the page said until 2.2.0: "by the memo that the client's transaction carries, among the transfers to the payee's account"
    const byMemo = async (p: { memo: string }) => (memosOf(Buffer.from(tx, "base64").subarray(1 + 2 * 64)).includes(p.memo) ? LANDED : null);
    const find = findSolanaTransferOn(`http://127.0.0.1:${(node.address() as AddressInfo).port}`, SOLANA), byMessage = (p: { transaction: string }) => find(p, offer);
    const count = async (rule: (p: any) => Promise<string | null>) => { let n = 0; for (const p of payments) if (await rule(p) === LANDED) n++; return n; };
    assert.equal(await count(byMemo), 2, "the memo lets one transfer count for two payments");
    const text = advice(page, "R18"), rule = /by the memo that/.test(text) ? byMemo : text.includes("The transaction that lands holds the very message that the payer signed, and the payer's signature") ? byMessage : null;
    assert.ok(rule, "R18 gives no rule that this test knows");
    assert.equal(await count(rule), 1, "one transfer, one payment");
    assert.equal(await rule(payments[0]), LANDED, "and it is the payment whose message landed");
  } finally { node.closeAllConnections(); node.close(); }
});

// A settle-failure hook that answers "recovered", on the stock server and in front of the suite's own stand-in.
async function hooked(service: string, recovers: boolean) {
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: service })).register(NETWORK as `${string}:${string}`, new ExactEvmScheme());
  if (recovers) server.onSettleFailure(async () => ({ recovered: true, result: { success: true, transaction: `0x${"1".repeat(64)}`, network: NETWORK as `${string}:${string}` } }));
  const app = express();
  app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.01", network: NETWORK as `${string}:${string}`, payTo: payToFor(NETWORK) }], description: "a hook", mimeType: "application/json" } }, server));
  app.get("/paid", (_q, r) => { r.json({ content: "paid content" }); });
  const s = await new Promise<http.Server>((ok) => { const x = app.listen(0, "127.0.0.1", () => ok(x)); });
  return httpShop(`http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, () => { s.closeAllConnections(); s.close(); });
}
test("a settle-failure hook that answers recovered makes the stock server serve what nobody paid, and R2, R8 and R9 name it", { timeout: 180_000 }, async () => {
  const got: Record<string, unknown> = {};
  for (const recovers of [false, true]) {
    const double = await startDouble(0), shop = await hooked(double.url, recovers);
    try {
      const all = await probe(shop.url!, double, { network: NETWORK, deadlineMs: 5_000 });
      got[`probe, ${recovers}`] = ["R2", "R8", "R9"].map((id) => all.find((r) => r.check.startsWith(`${id} `))?.status);
    } finally { await shop.close(); await double.close(); }
    const free: string[] = [], seller: Seller = { name: "stock", start: async (service) => hooked(service, recovers) };
    for (const story of ["refused at /settle alone: the payer's money went after /verify said yes", "no answer, nothing moved, and the payment's time is over"]) {
      const w = await world();
      try { if ((await play(w, seller, story, "the nonce first", "")).wrong.includes(1)) free.push(story); } finally { w.close(); }
    }
    got[`goods without money, ${recovers}`] = free.length;
  }
  assert.deepEqual(got, { "probe, false": ["pass", "pass", "pass"], "goods without money, false": 0, "probe, true": ["fail", "fail", "fail"], "goods without money, true": 2 });
  for (const id of ["R2", "R8", "R9"]) assert.match(advice(page, id), /`onSettleFailure`.{0,80}`recovered: true`/, id);
});
