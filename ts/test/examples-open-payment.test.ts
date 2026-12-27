// Every shop under ts/example, found by walking the folder: the first answer of /settle is lost, the money has moved, and from then on /verify
// refuses the payment as used. No answer to that payment may carry a new offer. A new file is asked by itself; one that this test can't start
// is red, never skipped.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { paymentRef } from "../src/crash.js";
import { startDouble } from "../src/double.js";
import { startSchemeDouble } from "../src/schemes.js";
import { freshPayload } from "../src/retry.js";
import { EVM, files, HERE, NO_SHOP, shop, soon, startsOf } from "./shops.js";

/** The double in front of which the first /settle is made and its answer dropped; a payment that went through is refused by /verify and named a duplicate by /settle. */
async function service(schemes = false) {
  const double = schemes ? await startSchemeDouble(0) : await startDouble(0), seen = new Set<string>();
  let settles = 0;
  const s = http.createServer(async (q, r) => {
    const chunks: Buffer[] = [];
    try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
    const say = (o: unknown) => r.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(o));
    if (q.method === "POST") {
      const sent = JSON.parse(Buffer.concat(chunks).toString()), ref = paymentRef(sent.paymentPayload?.payload) || JSON.stringify(sent.paymentPayload?.payload);
      if (q.url!.endsWith("/verify") && seen.has(ref)) return say({ isValid: false, invalidReason: "nonce_already_used" });
      if (q.url!.endsWith("/settle")) {
        settles++;
        if (!seen.has(ref)) { seen.add(ref); q.socket.destroy(); return; }
        return say({ success: false, errorReason: "duplicate_settlement", transaction: "", network: sent.paymentRequirements?.network ?? EVM });
      }
    }
    const up = await fetch(double.url.replace(/\/$/, "") + q.url, { method: q.method, headers: { "content-type": "application/json" }, body: q.method === "POST" ? Buffer.concat(chunks) : undefined });
    r.writeHead(up.status, { "content-type": "application/json" }).end(await up.text());
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, settles: () => settles,
    close: async () => { s.closeAllConnections(); s.close(); await double.close(); } };
}

for (const file of files) {
  if (file in NO_SHOP) continue;
  test(`${file.replace(/\.js$/, ".ts")}: after a lost answer of /settle no new offer comes for that payment, whatever /verify says of it`, async () => {
    const starts = await startsOf(file);
    for (const [name, start] of starts) {
      const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-walk-")), f = await service(/scheme: "upto"/.test(start.toString()));
      const { s, url, init, required } = await shop(start, f.url, dir).catch(async (e) => { await f.close(); return assert.fail(`${file}, ${name}: ${e}`); });   // else this test hangs where it should be red
      try {
        const accepted = required.accepts.find((a: any) => a.network === EVM) ?? required.accepts[0], payload = freshPayload(accepted);
        const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
        const said: string[] = [];
        for (let n = 1; n <= 3; n++) {
          const r = await soon(fetch(url, { ...init, headers: { ...(init as any).headers, "PAYMENT-SIGNATURE": header } }), url);
          said.push(`${r.status}${r.headers.has("payment-required") ? " OFFER" : ""} ${(await r.text()).slice(0, 80)}`);
        }
        assert.ok(f.settles() > 0, `${name}: /settle was never asked, so nothing was shown: ${said.join(" | ")}`);
        assert.deepEqual(said.filter((t) => t.includes(" OFFER")), [], `${name}: ${said.join(" | ")}`);
      } finally { await s.close?.(); await f.close(); fs.rmSync(dir, { recursive: true, force: true }); }
    }
  });
}
test("a payment left open at a cheap route buys nothing at a dearer one, also when the payment service says yes to its nonce", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), asked: string[] = [];
  let lost = true;
  const guard = keepOpen({ verify: async (_p: any, t: any) => { asked.push(`verify ${t.amount}`); return asked.length === 1 ? { isValid: true, payer: "0x1" } : { isValid: false, invalidReason: "nonce_already_used" }; },
    settle: async (_p: any, t: any) => { asked.push(`settle ${t.amount}`); if (lost) { lost = false; throw new Error("no answer"); } return { success: true }; } });
  const terms = (amount: string) => ({ scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount }), p = { payload: { authorization: { from: "0x1", nonce: "0x2" }, signature: "0x3" } };
  assert.equal((await guard.verify(p, terms("1000"))).isValid, true);
  assert.equal((await guard.settle(p, terms("1000"))).success, false, "a lost answer is no success");
  assert.equal((await guard.verify(p, terms("1000000"))).isValid, false, "at the dear route /verify is asked");
  assert.equal((await guard.verify(p, terms("1000"))).isValid, true, "at its own route it is not asked again");
  assert.deepEqual(asked, ["verify 1000", "settle 1000", "verify 1000000"]);
});
/** A Solana message as it is on the wire, legacy or version 0: header, two keys, blockhash, one instruction whose last byte is n, and for version 0 one look-up table. */
const message = (n: number, versioned = false): Buffer => Buffer.concat([Buffer.from(versioned ? [128] : []), Buffer.from([1, 0, 1, 2]), Buffer.alloc(64, 5), Buffer.alloc(32, 6),
  Buffer.from([1, 1, 1, 0, 3, 8, 9, n]), versioned ? Buffer.concat([Buffer.from([1]), Buffer.alloc(32, 4), Buffer.from([1, 2, 0])]) : Buffer.alloc(0)]);
/** The transaction around it, with `place` in every byte of the fee payer's signature. */
const written = (signed: Buffer, place: number) => ({ payload: { transaction: Buffer.concat([Buffer.from([1]), Buffer.alloc(64, place), signed]).toString("base64") } });
test("the guard names an open payment, asks /settle once at a time, and gives the offer again to a buyer who was never charged", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" };
  const pay = (nonce: string) => ({ payload: { authorization: { from: "0x1", nonce }, signature: "0x3" } });
  const shopFor = (answer: () => Promise<any>) => { let settles = 0; const g = keepOpen({ verify: async (_p: any, _t: any): Promise<any> => ({ isValid: true, payer: "0x1" }), settle: async (_p: any, _t: any): Promise<any> => { settles++; return answer(); } }); return { g, settles: () => settles }; };
  // a lost answer, and one that is no clear yes: the answer names the payment and says what to do, and it is no success
  for (const answer of [async () => { throw new Error("no answer"); }, async () => ({ success: false, errorReason: "settlement_pending", transaction: "", network: EVM })]) {
    const { g } = shopFor(answer), p = pay("0xabc1");
    await g.verify(p, T);
    const said = await g.settle(p, T);
    assert.equal(said.success, false);
    assert.match(JSON.stringify(said), /0xabc1/, "the payment is named");
    assert.match(said.errorMessage, /send the same one again/);
    assert.equal(g.isOpen(p), true);
  }
  // on Solana by the transaction's id, and never by the signed transaction itself
  const places = (...each: number[]) => ({ transaction: Buffer.concat([Buffer.from([each.length]), ...each.map((b) => Buffer.alloc(64, b)), message(1)]).toString("base64") }), signed = places(5);
  const sol = shopFor(async () => { throw new Error("no answer"); }), told = JSON.stringify(await sol.g.settle({ payload: signed }, T));
  assert.ok(told.includes(paymentRef(signed)), told.slice(0, 300));
  assert.ok(!told.includes(signed.transaction.slice(0, 40)), "a signed payment is as good as money");
  assert.ok(JSON.stringify(await sol.g.settle({ payload: places(0, 9) }, T)).includes(paymentRef(places(0, 9))), "the first signature that is there, as the check R18 looks for it");
  // a real buyer signs another place: the first is the fee payer's and empty until /settle, so two payments must not get one name
  const unsigned = (n: number) => written(message(n), 0);
  const names = await Promise.all([1, 2].map(async (n) => (await sol.g.settle(unsigned(n), T)).errorMessage));
  assert.notEqual(names[0], names[1]);
  for (const t of names) assert.match(t, /^payment sha256 [0-9a-f]{64} is not final/);
  // one payment stays one, whatever is written into the payment service's empty place or behind the message: it is open, and nobody verifies it as a new one
  for (const versioned of [false, true]) {
    const signed = message(3, versioned);
    await sol.g.settle(written(signed, 0), T);
    for (const same of [written(signed, 7), written(Buffer.concat([signed, Buffer.from([0])]), 0), written(Buffer.concat([signed, Buffer.from("more")]), 9)]) assert.equal(sol.g.isOpen(same), true, `version 0: ${versioned}`);
    for (const other of [written(message(4, versioned), 0), written(signed.subarray(0, -1), 0)]) assert.equal(sol.g.isOpen(other), false, `version 0: ${versioned}`);
  }
  // copies that come together: one goes to /settle, the others are told that it is on its way
  let yes: (v: any) => void = () => {};
  const race = shopFor(() => new Promise((ok) => { yes = ok; })), q = pay("0xabc2");
  await Promise.all([1, 2, 3].map(() => race.g.verify(q, T)));
  const copies = [1, 2, 3].map(() => race.g.settle(q, T));
  await new Promise((ok) => setImmediate(ok));
  assert.equal(race.settles(), 1, "/settle is asked once at a time");
  yes({ success: true, transaction: "0x9", network: EVM });
  assert.deepEqual((await Promise.all(copies)).map((c: any) => c.success), [true, false, false], "one copy is served");
  // the payer's money went after /verify said yes: nobody was charged, and the next try gets the offer, because /verify's answer is a no with the reason
  const poor = shopFor(async () => ({ success: false, errorReason: "insufficient_funds", transaction: "", network: EVM })), r = pay("0xabc3");
  await poor.g.verify(r, T); await poor.g.settle(r, T);
  assert.equal(poor.g.isOpen(r), false);
  assert.deepEqual(await poor.g.verify(r, T), { isValid: false, invalidReason: "insufficient_funds: nobody was charged; sign a new payment when you can pay", payer: "0x1" });
  // a shop that gives the offer in the answer to /settle itself: the next try is a first one again
  let asks = 0; const itself = keepOpen({ verify: async (_p: any, _t: any): Promise<any> => ({ isValid: true, payer: "0x1" }), settle: async (_p: any, _t: any): Promise<any> => { asks++; return { success: false, errorReason: "insufficient_funds", transaction: "", network: EVM }; } }, undefined, true), v = pay("0xabc6");
  for (let i = 0; i < 2; i++) { assert.equal((await itself.verify(v, T)).isValid, true); assert.equal((await itself.settle(v, T)).errorReason, "insufficient_funds"); }
  assert.deepEqual([asks, itself.isOpen(v)], [2, false]);
  // an answer was lost, and now the service says "no money": the first call may have taken it, so a shop never hears that word
  let n = 0; const unsure = shopFor(async () => { if (!n++) throw new Error("no answer"); return { success: false, errorReason: "insufficient_funds", transaction: "", network: EVM }; }), u = pay("0xabc5");
  await unsure.g.verify(u, T); await unsure.g.settle(u, T);
  assert.equal((await unsure.g.settle(u, T)).errorReason, "unexpected_settle_error");
  assert.equal(unsure.g.isOpen(u), true);
});
test("a payment that went through is never called uncharged, and buys once", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" }, p = { accepted: T, payload: { authorization: { from: "0x1", nonce: "0xabca" }, signature: "0x3" } };
  // a purse that holds one price, and two copies that are both verified before either is settled
  for (const itself of [false, true]) {
    let moved = 0;
    const g = keepOpen({ verify: async (_p: any, _t: any): Promise<any> => ({ isValid: !moved, invalidReason: moved ? "nonce_already_used" : undefined, payer: "0x1" }),
      settle: async (_p: any, _t: any): Promise<any> => (moved++ ? { success: false, errorReason: "insufficient_funds", transaction: "", network: EVM } : { success: true, transaction: "0x9", network: EVM }) }, undefined, itself);
    await g.verify(p, T); await g.verify(p, T);
    assert.equal((await g.settle(p, T)).success, true);
    const second = await g.settle(p, T);
    assert.equal(second.success, false); assert.doesNotMatch(JSON.stringify(second), /insufficient|nobody was charged/, JSON.stringify(second));
    assert.match(second.errorMessage, /0xabca .*sign no new one/);
    const again = await g.verify(p, T);
    assert.doesNotMatch(JSON.stringify(again), /nobody was charged/);
    // paid, the line broke, the same payment comes back: a refusal here would be answered with a new offer
    if (!itself) assert.equal(again.isValid, true, "the buyer who lost the first answer isn't asked to pay again: /settle says that it went through");
    for (const other of [{ ...p, payload: { ...p.payload, signature: "0x666" } }]) assert.equal((await g.verify(other, T)).isValid, false, "somebody else's signature is verified like anybody's");
    assert.equal((await g.verify(p, { ...T, amount: "9999" })).isValid, false, "and so is the same one for a dearer route");
  }
});
test("one nonce at two tokens, or on two networks, is two payments", async () => {
  const { keepOpen, paymentName } = await import("../example/open-payments.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" };
  const at = (accepted: any) => ({ accepted, payload: { authorization: { from: "0x1", nonce: "0xabcb" }, signature: "0x3" } }), U = { ...T, asset: "0xc" }, V = { ...T, network: "eip155:8453" };
  const g = keepOpen({ verify: async (_p: any, _t: any): Promise<any> => ({ isValid: true, payer: "0x1" }), settle: async (_p: any, t: any): Promise<any> => (t === T ? { success: false, errorReason: "settlement_pending", transaction: "", network: EVM } : { success: true, transaction: "0x9", network: t.network }) });
  for (const t of [T, U, V]) { await g.verify(at(t), t); await g.settle(at(t), t); }
  assert.deepEqual([T, U, V].map((t) => g.isOpen(at(t))), [true, false, false], "the yes of another token ends nothing here");
  assert.equal(paymentName(at(T)), paymentName(at({ ...T, asset: "0xA" })), "the letters' case is no difference");
});
test("a second guard of one program on one file is refused at once, and the first goes on", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), { closePaymentFile } = await import("../example/payment-file.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" };
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "x402-open-")), "open.jsonl"), service = { verify: async (_p: any, _t: any): Promise<any> => ({ isValid: true, payer: "0x1" }), settle: async (_p: any, _t: any): Promise<any> => ({ success: true, transaction: "0x9", network: EVM }) };
  const g = keepOpen(service, file), pay = (nonce: string) => ({ accepted: T, payload: { authorization: { from: "0x1", nonce }, signature: "0x3" } });
  assert.throws(() => keepOpen(service, file), /open in this program already/);
  assert.equal((await g.settle(pay("0xabcc"), T)).success, true);
  closePaymentFile(file); keepOpen(service, file).closeFile(); keepOpen(service, file).closeFile();
});
test("a clear yes is a yes for the buyer, also when the file can't be written any more", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" };
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-open-")), p = { payload: { authorization: { from: "0x1", nonce: "0xabc8" }, signature: "0x3" } };
  const g = keepOpen({ verify: async (_p: any, _t: any): Promise<any> => ({ isValid: true, payer: "0x1" }), settle: async (_p: any, _t: any): Promise<any> => {
    g.closeFile(); fs.rmSync(dir, { recursive: true, force: true });   // the disk goes while the payment is on its way
    return { success: true, transaction: "0x9", network: EVM }; } }, path.join(dir, "open.jsonl")) as any;
  const told = console.error, lines: string[] = []; console.error = (...a: unknown[]) => { lines.push(String(a[0])); };
  try {
    assert.equal((await g.settle(p, T)).success, true, "the money moved: this buyer gets what it paid for");
    assert.match(lines.join(), /the end was not written/, "the disk failed in this test, or it shows nothing");
    assert.equal((await g.settle({ payload: { ...p.payload, authorization: { from: "0x1", nonce: "0xabc9" } } }, T)).success, false, "what can't be written first is not sent");
  } finally { console.error = told; }
});
test("with a file the guard knows an open payment after a restart, and the file holds no signature", async () => {
  const { keepOpen } = await import("../example/open-payments.js"), T = { scheme: "exact", network: EVM, asset: "0xa", payTo: "0xb", amount: "1000" };
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-open-")), file = path.join(dir, "open.jsonl"), p = { payload: { authorization: { from: "0x1", nonce: "0xabc4" }, signature: "0x5ec3e7" } };
  const asked: string[] = [];
  // the money moved and the answer was lost; from then on the service calls the payment used at /verify and says yes at /settle
  const service = (lost: boolean) => ({ verify: async (_p: any, _t: any): Promise<any> => { asked.push("verify"); return lost ? { isValid: true, payer: "0x1" } : { isValid: false, invalidReason: "nonce_already_used" }; },
    settle: async (_p: any, _t: any): Promise<any> => { asked.push("settle"); if (lost) throw new Error("no answer"); return { success: true, transaction: "0x9", network: EVM }; } });
  try {
    const before = keepOpen(service(true), file);
    await before.verify(p, T); assert.equal((await before.settle(p, T)).success, false);
    const raw = Buffer.alloc(200, 7).toString("base64"), other = { payload: { something: "0xf0rb1dden" } };
    await before.settle({ payload: { transaction: raw } }, T); await before.settle(other, T);   // on Solana the payment is its signed transaction
    const held = fs.readFileSync(file, "utf8");
    assert.equal(held.trim().split("\n").length, 3);
    for (const secret of ["5ec3e7", raw.slice(0, 40), "f0rb1dden"]) assert.ok(!held.includes(secret), secret);
    before.closeFile();
    const memory = keepOpen(service(false));
    assert.equal((await memory.verify(p, T)).isValid, false, "without the file it is forgotten: that shop makes a new offer");
    asked.length = 0;
    const after = keepOpen(service(false), file);
    assert.equal((await after.verify(p, T)).isValid, true, "with it nobody is asked again whether the payment is good");
    assert.equal((await after.verify({ payload: { ...p.payload, signature: "0x666" } }, T)).isValid, false, "somebody else's signature is verified like anybody's");
    assert.equal((await after.settle(p, T)).success, true);
    assert.deepEqual(asked, ["verify", "settle"]);
    after.closeFile();
    const third = keepOpen(service(false), file);
    assert.equal(third.isOpen(p), false, "a clear yes ends it");
    third.closeFile();
    assert.throws(() => keepOpen(service(false), path.join(dir, "no-such-folder", "x")), /ENOENT/, "a shop that can't keep its record doesn't start");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
test("every file that is called no shop is there, and none of them hides an offer that nobody asked for", () => {
  for (const f of Object.keys(NO_SHOP)) assert.ok(fs.existsSync(new URL(f, HERE)), `${f} is gone: take it out of NO_SHOP`);
});
test("each example with the guard says at its head that it shows one point, and the fix page names the record beside each shop it points to", () => {
  const root = new URL("../../../", import.meta.url), read = (p: string) => fs.readFileSync(new URL(p, root), "utf8");
  const guarded = fs.readdirSync(new URL("ts/example/", root)).filter((f) => f !== "open-payments.ts" && /\bkeepOpen\(/.test(read(`ts/example/${f}`)));
  assert.ok(guarded.length >= 16, `${guarded.length} files with the guard`);
  for (const f of guarded) assert.match(read(`ts/example/${f}`).split("\n")[0], /shows ONE point\. A shop that sells takes examples\/payment-record/, f);
  // no shop on HTTP that settles inside a request: a list of resources and an agent, MCP's own protocol, vouchers claimed later
  const other = /^(discovery|mcp|batch|wallet)-server$/;   // no shops
  let seen = 0;
  for (const s of read("docs/FIXES.md").split(/^(?=## )/m).slice(1)) {
    if (![...s.matchAll(/ts\/example\/([a-z-]*server)\.ts/g)].some((m) => !other.test(m[1]))) continue;
    seen++;
    assert.match(s, /examples\/payment-record/, s.split("\n")[0]);
  }
  assert.ok(seen >= 20, `${seen} sections`);
});
