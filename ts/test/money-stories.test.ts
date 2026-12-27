// Each example that a page tells people to copy, in every story of money-stories.ts: what a buyer hears, and who has paid for what.
import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { startCrashServer } from "../example/crash-server.js";
import { findTransferOn } from "../example/find-transfer.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startRecordServer } from "../example/record-server.js";
import { startReplicaServer } from "../example/replica-server.js";
import { startPendingServer } from "../example/pending-server.js";
import { startRetryServer } from "../example/retry-server.js";
import { answered } from "./answered.js";
import { NETWORK, RULES, STORIES, httpShop, play, rows, world, type Rule, type Seller, type Shop } from "./money-stories.js";
import { signedExactPayload } from "../src/signer.js";
import { closePaymentFile } from "../example/payment-file.js";
import { freePort } from "./ports.js";
import { files, NO_SHOP, OTHER_SCHEME, shop, startsOf } from "./shops.js";
import "./test-pay-to.js";

const ROOT = path.resolve(import.meta.dirname, "../../.."), PY = process.env.X402_EXAMPLE_PYTHON ?? "";
const inProcess = (start: (service: string, node: string, store: string) => Promise<{ url: string; close(): Promise<void> }>) =>
  async (service: string, node: string, store: string) => { const s = await kept(() => start(service, node, store), store)(); return httpShop(s.url, () => s.close()); };
/** The same shop with no file for its guard. It waits its turn, so that it doesn't read the file of the shop before it. */
const noFile = (start: (service: string) => Promise<{ url: string; close(): Promise<void> }>) => async (service: string) => {
  const made = making.then(() => start(service)); making = made.catch(() => {});
  const s = await made; return httpShop(s.url, () => s.close());
};
/** The payment record as it stands in examples/, in a process of its own; `store` is its file, so a second start finds it. */
const record = (kind: "express" | "fastapi", lookUp: boolean) => async (service: string, node: string, store: string) => {
  const dir = path.join(path.dirname(store), "shop");
  if (!fs.existsSync(dir)) {
    fs.cpSync(path.join(ROOT, "examples/payment-record", kind), dir, { recursive: true });
    if (kind === "express") fs.symlinkSync(path.join(ROOT, "ts/node_modules"), path.join(dir, "node_modules"));
  }
  const port = await freePort(), url = `http://127.0.0.1:${port}/paid`;
  const child = spawn(kind === "express" ? process.execPath : PY, [kind === "express" ? "server.mjs" : "server.py"], { cwd: dir, stdio: "ignore",
    env: { ...process.env, X402_FACILITATOR_URL: service, PORT: String(port), PAYMENTS_FILE: store, RPC_URL: lookUp ? node : "" } });
  await answered(url, { ended: () => child.exitCode });
  return httpShop(url, () => new Promise<void>((ok) => { child.once("exit", () => ok()); child.kill("SIGKILL"); }));
};

// A shop that is wrong in a story is wrong in the rows named below and in no other, and in just the way that is named.
const S = { late: "the same, and the buyer comes back when the payment's time is over", anew: "the same, and the shop was started anew in between", both: "the same, started anew and late",
  lost: "the answer was lost, and the money moved", pending: "pending, then refused inside the one request, and the money moved", poor: "refused, the payer has no money",
  over: "no answer, nothing moved, and the payment's time is over", eight: "the same payment eight times at once", alone: "refused at /settle alone: the payer's money went after /verify said yes", himself: "no answer, and the payer used the nonce for himself, beside another payment to the shop" };
const B = " | the balance first";
export const SELLERS: Seller[] = [
  { name: "payment record, Express", start: record("express", false) },
  { name: "payment record, Express, look-up", lookUp: true, start: record("express", true) },
  ...(PY ? [{ name: "payment record, FastAPI", start: record("fastapi", false) }, { name: "payment record, FastAPI, look-up", lookUp: true, start: record("fastapi", true) }] as Seller[] : []),
  { name: "hardened-server", start: inProcess((f, _n, store) => startHardenedServer(f, NETWORK, 0, undefined, store)) },
  { name: "hardened-server, look-up", lookUp: true, start: inProcess((f, n, store) => startHardenedServer(f, NETWORK, 0, findTransferOn(n, 84532), store)) },
  { name: "hardened-server, in memory", memory: true, start: inProcess((f) => startHardenedServer(f, NETWORK)) },
  { name: "hardened-server, in memory, look-up", lookUp: true, memory: true, start: inProcess((f, n) => startHardenedServer(f, NETWORK, 0, findTransferOn(n, 84532))) },
  { name: "crash-server", start: inProcess((f, _n, store) => startCrashServer(f, { network: NETWORK, store })) },
  { name: "record-server", memory: true, start: inProcess((f) => startRecordServer(f)) },
  { name: "replica-server", memory: true, start: inProcess((f) => startReplicaServer(f, { network: NETWORK })) },
  { name: "retry-server", memory: true, start: inProcess((f) => startRetryServer(f, "", NETWORK)) },
  { name: "pending-server", memory: true, start: inProcess((f) => startPendingServer(f, "", NETWORK)) },
  { name: "record-server, in memory", memory: true, start: noFile((f) => startRecordServer(f)) },
  { name: "replica-server, in memory", memory: true, start: noFile((f) => startReplicaServer(f, { network: NETWORK })) },
  { name: "retry-server, in memory", memory: true, start: noFile((f) => startRetryServer(f, "", NETWORK)) },
];

const NAMED = new Set(SELLERS.map((s) => s.name));
/** Every other shop under ts/example, by walking the folder (shops.ts), and the folders of examples/ that Node can start with the packages that are here. */
async function walked(): Promise<Seller[]> {
  const out: Seller[] = [];
  for (const file of files) {
    const name = file.replace(/\.js$/, "");
    if (file in NO_SHOP || file in OTHER_SCHEME || NAMED.has(name)) continue;
    const starts = await startsOf(file);
    for (const [start, begin] of starts) out.push({ name: starts.length > 1 ? `${name}, ${start}` : name, memory: true,
      start: async (service, _node, store) => { const { s, url, init } = await shop(kept(begin, store), service, path.dirname(store)); return httpShop(url, () => s.close?.(), init); } });
  }
  for (const folder of ["express", "hono"]) out.push({ name: `examples/${folder}`, memory: true, start: quickstart(folder) });
  return out;
}
/** The shop with the guard's file: open-payments.ts reads X402_OPEN_PAYMENTS when the shop is made, so the shops are made one after the other. */
let making: Promise<unknown> = Promise.resolve();
const kept = (begin: (...a: any[]) => Promise<any>, store: string) => Object.assign((...a: any[]) => {
  const made = making.then(() => { process.env.X402_OPEN_PAYMENTS = `${store}.open`; return begin(...a); }).finally(() => { delete process.env.X402_OPEN_PAYMENTS; })
    .then((s) => { const close = s.close; if (close) s.close = async () => { await close.call(s); closePaymentFile(`${store}.open`); }; return s; });
  making = made.catch(() => {});
  return made;
}, { toString: () => begin.toString() });
const quickstart = (folder: string) => async (service: string, _node: string, store: string) => {
  const dir = path.join(path.dirname(store), "quickstart"), port = await freePort(), url = `http://127.0.0.1:${port}/paid`;
  if (!fs.existsSync(dir)) {
    fs.cpSync(path.join(ROOT, "examples", folder), dir, { recursive: true, filter: (f) => path.basename(f) !== "node_modules" });
    fs.symlinkSync(path.join(ROOT, "ts/node_modules"), path.join(dir, "node_modules"));
  }
  const child = spawn(process.execPath, ["server.mjs"], { cwd: dir, stdio: "ignore", env: { ...process.env, X402_FACILITATOR_URL: service, PORT: String(port), EXAMPLE_NETWORK: NETWORK,
    X402_OPEN_PAYMENTS: "open-payments.jsonl" } });   // its own: kept() above names another shop's for a moment
  await answered(url, { ended: () => child.exitCode });
  return httpShop(url, () => new Promise<void>((ok) => { child.once("exit", () => ok()); child.kill("SIGKILL"); }));
};

/** A shop of a few lines that asks the payment service itself and keeps its record across a restart: right in every row, but for the ONE fault it is given. */
type Fault = "none" | "serves on used" | "offers anew after a lost answer" | "looks its record up before /verify and writes it after";
const planted = (fault: Fault): Seller => { const books = new Map<string, Map<string, { calls: number; busy: boolean; served: boolean }>>(); return { name: `PLANTED: ${fault}`, start: async (service, _node, store) => {
  const book = books.get(store) ?? books.set(store, new Map()).get(store)!, racy = fault.startsWith("looks");
  const offer = { scheme: "exact", network: NETWORK, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
  const ask = async (p: string, body: unknown) => (await fetch(service + p, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })).json() as Promise<any>;
  const s = http.createServer(async (q, r) => {
    const required = { x402Version: 2, resource: { url: `http://${q.headers.host}/paid`, description: "x", mimeType: "application/json" }, accepts: [offer] };
    const again = (error: string) => { r.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ ...required, error })).toString("base64"), "content-type": "application/json" }); r.end(JSON.stringify({ error })); };
    const hold = (nonce: string) => { r.writeHead(409, { "content-type": "application/json" }); r.end(JSON.stringify({ error: "this payment is open or used; don't pay again", payment: nonce })); };
    const goods = () => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify({ content: "paid content" })); };
    const h = q.headers["payment-signature"]; if (typeof h !== "string") return again("payment required");
    const paymentPayload = JSON.parse(Buffer.from(h, "base64").toString()), nonce = paymentPayload.payload.authorization.nonce, body = { x402Version: 2, paymentPayload, paymentRequirements: offer };
    let mine = book.get(nonce);
    if (!racy) {   // read and reserved in one step, before anything is awaited
      if (mine?.served || mine?.busy) return hold(nonce);
      if (!mine) book.set(nonce, mine = { calls: 0, busy: true, served: false }); else mine.busy = true;
    } else if (mine?.served) return hold(nonce);
    const seen = /nonce_already_used|duplicate_settlement/;
    try {
      if (!mine?.calls) {   // never sent to /settle by this shop: /verify may be asked
        const v = await ask("/verify", body);
        if (!v.isValid) { if (!racy && !mine!.calls) book.delete(nonce); return seen.test(v.invalidReason) ? (fault === "serves on used" ? goods() : hold(nonce)) : again(v.invalidReason); }
      }
      if (racy) mine = book.get(nonce) ?? { calls: 0, busy: false, served: false };
      mine!.calls++;
      let st: any = null; try { st = await ask("/settle", body); } catch { /* no answer */ }
      if (racy) book.set(nonce, mine!);
      if (st?.success) { mine!.served = true; return goods(); }
      if (st === null) { if (fault === "offers anew after a lost answer") { book.delete(nonce); return again("try again"); } return hold(nonce); }
      if (seen.test(st.errorReason)) return fault === "serves on used" ? goods() : hold(nonce);
      // free only on the one and only call, an answer of our own, with a reason that says nobody was charged
      if (st.errorReason === "insufficient_funds" && mine!.calls === 1) { book.delete(nonce); return again(st.errorReason); }
      return hold(nonce);
    } finally { if (mine) mine.busy = false; }
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return httpShop(`http://127.0.0.1:${(s.address() as net.AddressInfo).port}/paid`, () => { s.closeAllConnections(); s.close(); }) as Shop;
} }; };
// WRITTEN BEFORE THE RUN, from what each fault is: the rows that have to be wrong, and how; every other row has to be right.
const LOST = [S.lost, S.late, S.anew, S.both];
export const PLANTED: [Seller, Record<string, Rule[]>][] = [
  [planted("none"), {}],
  [planted("serves on used"), { [S.himself]: [1] }],
  // An offer after the money moved; a buyer who takes it pays again where his purse still holds something and the time isn't over (3). Where the
  // service then calls the first payment "used", this shop holds and names it: no 4 there.
  [planted("offers anew after a lost answer"), Object.fromEntries(LOST.flatMap((k) => [[k, k === S.late || k === S.both ? [2, 4] : [2, 3]], [k + B, [2, 4]]])) as Record<string, Rule[]>],
  [planted("looks its record up before /verify and writes it after"), { [S.eight]: [6] }],
];

/** The shops that offered a payment identifier, so that the story of the second payment under it was really played there. */
const IDENTIFIED = new Set<string>();
/** Four rows at a time, each with a payment service, a chain and a store of its own: no row sees another. */
async function table(sellers: Seller[]) {
  const out: Record<string, Record<string, Rule[]>> = {}, left = sellers.flatMap((seller) => rows().map((row) => ({ seller, ...row })));
  const wrongs = new Map<string, Rule[]>(), at = (seller: Seller, key: string) => JSON.stringify([seller.name, key]);
  const worker = async () => {
    for (let next = left.shift(); next; next = left.shift()) {
      const { seller, story, order, key } = next, w = await world();
      const store = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "stories-")), "store.json");
      let wrong: Rule[] | string;
      try {
        const r = await play(w, seller, story, order, store);
        wrong = r.wrong;
        if (STORIES[story].anew && !r.notAsked) IDENTIFIED.add(seller.name);
      } catch (e) { wrong = `ERROR ${String(e).slice(0, 120)}`; } finally { w.close(); }
      if (wrong.length) wrongs.set(at(seller, key), wrong as Rule[]);
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  for (const seller of sellers) for (const { key } of rows()) { const wrong = wrongs.get(at(seller, key)); if (wrong) (out[seller.name] ??= {})[key] = wrong; }
  return out;
}

// WHAT EACH SHOP IS KNOWN TO FAIL. A row that is wrong and not written here is red, and so is one that is written here and right: a stale
// line hides the next fault. ts/test/money-stories-pages.test.ts holds each of these files to say it at its head.
// A record in memory is gone at a restart: a shop that restarts takes examples/payment-record.
export const RESTART: Record<string, Rule[]> = { [S.anew + B]: [2], [S.both]: [2], [S.both + B]: [2] };
/** hardened-server without a file keeps its record in memory. Every shop with the guard (open-payments.ts) is played with the guard's file, and is right in
 *  every row; without a file it forgets at a restart, and says so at its head. */
export const DECLARED: Record<string, Record<string, Rule[]>> = {
  "hardened-server, in memory": RESTART, "hardened-server, in memory, look-up": RESTART, "record-server, in memory": RESTART,
  // these two pass on what /verify says of a payment they no longer know, where the others name one that it calls used
  "replica-server, in memory": { ...RESTART, [S.anew]: [2, 3] }, "retry-server, in memory": { ...RESTART, [S.anew]: [2, 3] },
};
const declared = (name: string) => DECLARED[name] ?? {};
/** Red for a wrong row that nobody declared, and for a declared row that is right. */
export function agrees(name: string, got: Record<string, Rule[]>, known: Record<string, Rule[]>): void { assert.deepEqual(got, known, name); }

const ONLY = process.env.STORIES_ONLY;   // tests/test_money_stories.py plays the FastAPI record alone
let played: Promise<Record<string, Record<string, Rule[]>>> | null = null;
const sellers = async () => [...SELLERS, ...(ONLY ? [] : await walked())].filter((s) => !ONLY || s.name.startsWith(ONLY));
const all = () => (played ??= sellers().then((list) => table([...list, ...PLANTED.map(([s]) => s)])));

test("every shop is right in every story, or fails the rows it declares and no other", { timeout: 900_000 }, async () => {
  const got = await all(), list = await sellers();
  assert.ok(list.length >= (ONLY ? 2 : 28), `${list.length} shops`);
  if (process.env.STORIES_SHOW) for (const { name } of list) console.log("ROW", name, JSON.stringify(got[name] ?? {}), JSON.stringify(got[name] ?? {}) === JSON.stringify(declared(name)) ? "as declared" : "NOT AS DECLARED");
  for (const { name } of list) agrees(name, got[name] ?? {}, declared(name));
  if (!ONLY) assert.deepEqual([...IDENTIFIED].sort(), ["crash-server", "hardened-server", "hardened-server, in memory", "hardened-server, in memory, look-up", "hardened-server, look-up", "replica-server", "replica-server, in memory", "retry-server", "retry-server, in memory"], "a shop that offers no identifier any more is asked nothing");
  for (const name of Object.keys(DECLARED)) assert.ok(ONLY || list.some((s) => s.name === name), `${name} is declared and is no shop here`);
});
// These two stand on a disk: nothing is declared for them, so any wrong row of theirs is red in the test above.
test("five examples keep a payment open after a lost and after a pending answer", { timeout: 900_000 }, async () => {
  if (ONLY) return;
  const got = await all(), names = (await sellers()).map((s) => s.name);   // the fifth, mcp-server.ts, is a tool and no shop: ts/test/mcp-transport.test.ts plays it
  for (const n of ["crash-server", "record-server", "replica-server", "retry-server"]) {
    assert.ok(names.includes(n), n);
    for (const row of [S.lost, S.late, S.pending]) for (const key of [row, row + B]) assert.deepEqual(got[n]?.[key] ?? [], [], `${n}: ${key}`);
  }
  assert.deepEqual(got["crash-server"] ?? {}, {}, "its record is a file: it holds over a restart too");
});
test("a record in memory declares the rows of a restart and no other", { timeout: 900_000 }, async () => {
  if (ONLY) return;
  const got = await all(), restarts = [S.anew, S.anew + B, S.both, S.both + B];
  for (const n of ["record-server", "replica-server", "retry-server"]) {
    const rows = Object.keys(got[`${n}, in memory`] ?? {});
    assert.ok(rows.length >= 3 && rows.every((k) => restarts.includes(k)), `${n}: ${rows}`);
    assert.deepEqual(got[n] ?? {}, {}, `${n}: with the guard's file it holds over a restart`);
  }
});
test("the payment record declares no row", { timeout: 900_000 }, async () => {
  const got = await all(), names = (await sellers()).map((s) => s.name).filter((n) => n.startsWith("payment record"));
  assert.ok(names.length >= 2);
  for (const n of names) assert.deepEqual([declared(n), got[n] ?? {}], [{}, {}], n);
});
test("hardened-server declares the rows that memory cannot know and no other", { timeout: 900_000 }, async () => {
  if (ONLY) return;
  const got = await all();
  for (const n of ["hardened-server", "hardened-server, look-up"]) assert.deepEqual([declared(n), got[n] ?? {}], [{}, {}], `${n}: with its file it is right in every story`);
  for (const n of ["hardened-server, in memory", "hardened-server, in memory, look-up"]) assert.deepEqual([declared(n), got[n]], [RESTART, RESTART], n);
  const source = fs.readFileSync(path.join(ROOT, "ts/example/hardened-server.ts"), "utf8"), note = source.slice(source.indexOf("THE STORIES MEMORY FAILS (a shop"));
  assert.match(note, /after the payment's time is over/); assert.match(note, /says "insufficient_funds" of a payment that took it/);
});
/** A payment service that says yes at /verify and, at /settle, the next word of `words` ("yes", or a reason): what the buyer hears when it sends ONE payment `times` times.
 *  "restart": the shop is started anew before that request. */
hears.calls = () => 0;
async function hears(start: Seller["start"], words: string[], what: ("send" | "restart")[]) {
  let calls = 0; hears.calls = () => calls;
  const service = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    const say = (o: unknown) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: NETWORK }], extensions: [], signers: {} });
    const payer = JSON.parse(t).paymentPayload.payload.authorization.from;
    if (q.url === "/verify") return say({ isValid: true, payer });
    const word = words[calls++];
    if (!word) return void q.socket.destroy();
    say(word === "yes" ? { success: true, transaction: `0x${"ab".repeat(32)}`, network: NETWORK, payer } : { success: false, errorReason: word, transaction: word === "settlement_pending" ? `0x${"ab".repeat(32)}` : "", network: NETWORK, payer });
  });
  await new Promise<void>((ok) => service.listen(0, "127.0.0.1", ok));
  const at = `http://127.0.0.1:${(service.address() as net.AddressInfo).port}`, store = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "stories-")), "store.json");
  let shop = await start(at, "", store);
  try {
    const required = await shop.offer(), accepted = required.accepts.find((a: any) => a.network === NETWORK), payload: any = signedExactPayload(accepted), out: string[] = [];
    const p = { header: Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload })).toString("base64"), nonce: payload.authorization.nonce };
    for (const one of what) {
      if (one === "restart") { await shop.close(); shop = await start(at, "", store); continue; }
      const s = await shop.pay(p);
      out.push(s.goods ? "goods" : s.offer ? "offer" : s.named ? "named" : "nothing");
    }
    return out;
  } finally { await shop.close(); service.closeAllConnections(); service.close(); }
}
const NO = "insufficient_funds", TO_COPY = SELLERS.filter((s) => ["payment record, Express", "payment record, FastAPI", "hardened-server"].includes(s.name));
test("a refusal brings an offer only when the shop's own count says one call", { timeout: 300_000 }, async () => {
  for (const { name, start } of TO_COPY) {
    assert.deepEqual(await hears(start, [NO, NO, "yes"], ["send", "send", "send"]), ["offer", "offer", "goods"], `${name}: nobody was charged, twice; then the transfer turns up after all: it is served`);
    assert.deepEqual(await hears(start, [NO, NO, "yes"], ["send", "restart", "send", "restart", "send"]), ["offer", "offer", "goods"], `${name}: the same, started anew in between`);
    assert.deepEqual(await hears(start, [NO, "", NO], ["send", "send", "send"]), ["offer", "named", "named"], `${name}: a later answer was lost: from then on "no money" frees nothing`);
    assert.deepEqual(await hears(start, [NO, "", NO], ["send", "send", "restart", "send"]), ["offer", "named", "named"], `${name}: the same over a restart`);
    assert.deepEqual(await hears(start, ["a_word_nobody_listed", NO], ["send", "send"]), ["named", "named"], `${name}: a reason that isn't on the list keeps the payment open`);
  }
});
test("no money after a hidden pending keeps the payment open", { timeout: 300_000 }, async () => {
  for (const { name, start } of TO_COPY) {
    assert.deepEqual(await hears(start, ["settlement_pending", NO, NO], ["send"]), ["named"], `${name}: the packages ask twice inside one request and hand on the second word alone`);
    assert.equal(hears.calls(), 2, "asked twice, or this test shows nothing");
    assert.deepEqual(await hears(start, ["settlement_pending", NO, NO], ["send", "send"]), ["named", "named"], name);
  }
  if (ONLY) return;
  // The count taken out of the model server: the same words, and the buyer whose payment may have moved is offered to pay again.
  const dir = path.join(import.meta.dirname, "../example"), source = fs.readFileSync(path.join(dir, "hardened-server.js"), "utf8"), line = "&& made === 1 && s.success !== true &&";
  assert.equal(source.split(line).length, 2, "the line that counts stands there once");
  const without = path.join(dir, `without-the-count-${process.pid}.js`);
  fs.writeFileSync(without, source.replace(line, "&& s.success !== true &&"));
  try {
    const { startHardenedServer: blind } = await import(without);
    assert.deepEqual(await hears(inProcess((f, _n, store) => blind(f, NETWORK, 0, undefined, store)), ["settlement_pending", NO, NO], ["send"]), ["offer"]);
  } finally { fs.rmSync(without, { force: true }); }
});
test("a declared row that is right fails the test", () => {
  assert.throws(() => agrees("a shop", {}, { [S.lost]: [2] }), /a shop/);
  assert.throws(() => agrees("a shop", { [S.lost]: [2] }, {}), /a shop/);
  agrees("a shop", { [S.lost]: [2] }, { [S.lost]: [2] });
});
test("a story in which money moved is played against both orders of the payment service", () => {
  const keys = rows().map((r) => r.key);
  for (const story of [S.lost, S.late, S.anew, S.both, S.pending]) assert.ok(keys.includes(story) && keys.includes(story + B), story);
  assert.deepEqual(Object.keys(STORIES).filter((k) => !keys.includes(k)), []);
  assert.equal(keys.length, 17);
});
test("a small shop without a fault is right in every row, and each of three faults is wrong in exactly its rows", { timeout: 900_000 }, async () => {
  const got = await all();
  for (const [seller, expected] of PLANTED) agrees(seller.name, got[seller.name] ?? {}, expected);
});
