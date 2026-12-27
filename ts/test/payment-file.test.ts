// XC-487: the file in which the model server keeps its payments: what it holds when the shop is ended at any moment, and what it refuses.
import { answered } from "./answered.js";
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { appendFileSync, existsSync, mkdtempSync, readFileSync, statSync, utimesSync, writeFileSync } from "node:fs";
import http from "node:http";
import { hostname, tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import type { AddressInfo } from "node:net";
import { openPaymentFile } from "../example/payment-file.js";
import { signedExactPayload } from "../src/signer.js";
import { freePort } from "./ports.js";

const NETWORK = "eip155:84532", stays = () => false;
const fresh = () => path.join(mkdtempSync(path.join(tmpdir(), "x402c-payments-")), "payments.jsonl");
interface Row { key: string; n: number }

test("what was written is there at the next start, the last word of each payment, and what was forgotten isn't", () => {
  const file = fresh(), a = openPaymentFile<Row>(file, stays);
  a.write({ key: "one", n: 1 }, true); a.write({ key: "two", n: 1 }, true); a.write({ key: "one", n: 2 }); a.write({ key: "three", n: 1 }); a.forget("two"); a.forget("never there");
  assert.deepEqual(readFileSync(file, "utf8").trim().split("\n").length, 5, "each change is on the disk by itself");
  a.close();
  assert.throws(() => a.write({ key: "late", n: 1 }), /closed/);
  const b = openPaymentFile<Row>(file, (r) => r.key === "three");
  assert.deepEqual(b.rows, [{ key: "one", n: 2 }], "the last word; what may go is left out");
  b.close();
  assert.equal(statSync(file).mode & 0o077, 0, "nobody else can read it");
  assert.equal(JSON.parse(readFileSync(`${file}.lock.1`, "utf8")).left, true, "the lock is let go: marked, and not taken away");
  assert.equal(existsSync(`${file}.lock`), false, "the one before it is gone");
});
test("a write that a crash cut off is left out, and any other damaged line stops the shop", () => {
  const file = fresh();
  writeFileSync(file, '{"key":"one","n":1}\n{"key":"two","n'); let b = openPaymentFile<Row>(file, stays); assert.deepEqual(b.rows, [{ key: "one", n: 1 }]);
  b.write({ key: "three", n: 1 }); b.close(); b = openPaymentFile<Row>(file, stays); assert.equal(b.rows.length, 2, "the half line spoils no later one"); b.close();
  writeFileSync(file, '{"key":"one","n\n{"key":"two","n":1}\n');
  assert.throws(() => openPaymentFile<Row>(file, stays), /line 1 is damaged/);
  assert.equal(JSON.parse(readFileSync(`${file}.lock.2`, "utf8")).left, true, "a shop that didn't start holds nothing");
});
test("a full file refuses a new payment and still writes what becomes of an old one", () => {
  const file = fresh(), a = openPaymentFile<Row>(file, stays, 60);
  a.write({ key: "one", n: 1 }, true); a.write({ key: "two", n: 1 }, true);
  assert.throws(() => a.write({ key: "three", n: 1 }, true), /is full/);
  a.write({ key: "one", n: 2 }); a.close();
  const b = openPaymentFile<Row>(file, (r) => r.key === "two", 60); b.write({ key: "three", n: 1 }, true); b.close();
});
test("one shop for each file: a living holder is waited for and then named, a dead or silent one is not", { timeout: 60_000 }, async () => {
  const file = fresh(), lock = `${file}.lock`, other = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)"], { stdio: "ignore" });
  const held = (o: object) => writeFileSync(lock, JSON.stringify({ host: hostname(), pid: other.pid, id: "another", ...o }));
  held({});
  assert.throws(() => openPaymentFile<Row>(file, stays), new RegExp(`in use by another shop \\(process ${other.pid}`));
  utimesSync(lock, 1, 1); let b = openPaymentFile<Row>(file, stays);   // its number lives, and it has not touched its lock: another program has the number now
  writeFileSync(`${lock}.2`, "{}");
  assert.throws(() => b.write({ key: "one", n: 1 }), /taken this file over/, "the one that lost its file says so and writes nothing"); b.close();
  other.kill("SIGKILL"); await new Promise((ok) => other.once("exit", ok));
  writeFileSync(`${lock}.2`, JSON.stringify({ host: hostname(), pid: other.pid, id: "another" })); b = openPaymentFile<Row>(file, stays); b.write({ key: "one", n: 1 }); b.close();
});
for (const [order, why] of [["judged", /in use by another shop/], ["written", /taken this file over/], ["renamed", /ENOENT/]] as const)
  test(`two shops start on one file, the first is stopped (${order}): the payment that the second one took stays, and the first holds nothing`, { timeout: 60_000 }, () => {
    const said = JSON.parse(execFileSync(process.execPath, [new URL("../../../tests/lock_order.mjs", import.meta.url).pathname, new URL("../example/payment-file.js", import.meta.url).pathname, fresh(), order], { encoding: "utf8" }));
    assert.deepEqual([said.stopped, said.holds, said.kept], [true, false, true], JSON.stringify(said));
    assert.match(said.why, why);
  });

/** A payment service whose book is the truth: `cut` is what happens at the FIRST /settle, after the money has moved. */
async function service(cut: () => void | Promise<void>) {
  const moved: string[] = [], used = new Set<string>(); let first = true;
  const s = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    const say = (o: unknown) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: NETWORK }], extensions: [], signers: {} });
    const a = JSON.parse(t).paymentPayload.payload.authorization, payer = a.from;
    // the payer had the price and no more, and this service looks at the balance first: the story that memory fails
    if (used.has(a.nonce)) return say(q.url === "/verify" ? { isValid: false, invalidReason: "insufficient_funds", payer } : { success: false, errorReason: "insufficient_funds", transaction: "", network: NETWORK, payer });
    if (q.url === "/verify") return say({ isValid: true, payer });
    moved.push(a.nonce); used.add(a.nonce);
    if (first) { first = false; await cut(); }
    say({ success: true, transaction: `0x${"ab".repeat(32)}`, network: NETWORK, payer });
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, moved, close: () => { s.closeAllConnections(); s.close(); } };
}
for (const named of [true, false]) test(`the shop is killed while /settle runs and started anew: the buyer who has paid gets no new offer, ${named ? "with a file of its own" : "and it finds the file it chose by itself"}`, { timeout: 60_000 }, async () => {
  let child: ReturnType<typeof spawn> | undefined;
  const fac = await service(() => new Promise<void>((ok) => { child!.once("exit", () => ok()); child!.kill("SIGKILL"); }));
  const file = fresh(), port = await freePort(), url = `http://127.0.0.1:${port}/paid`, home = path.dirname(file); let said = "";
  const up = async () => {
    child = spawn(process.execPath, [new URL("../example/hardened-server.js", import.meta.url).pathname], { stdio: ["ignore", "ignore", "pipe"],
      env: { ...process.env, X402_FACILITATOR_URL: fac.url, EXAMPLE_NETWORK: NETWORK, PORT: String(port), TMPDIR: home, PAYMENTS_FILE: named ? file : "" } });
    child.stderr!.on("data", (d) => { said += d; });
    const one = child;
    return answered(url, { ended: () => one.exitCode, said: () => said });
  };
  try {
    const required = JSON.parse(Buffer.from((await up()).headers.get("payment-required")!, "base64").toString()), accepted = required.accepts[0], payload: any = signedExactPayload(accepted);
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload })).toString("base64"), pay = () => fetch(url, { headers: { "PAYMENT-SIGNATURE": header } });
    await assert.rejects(pay(), "the shop died in the middle");
    await up();
    for (let i = 0; i < 2; i++) {
      const r = await pay(), text = await r.text();
      assert.deepEqual([r.status, r.headers.has("payment-required"), text.includes(payload.authorization.nonce)], [402, false, true], text);
    }
    assert.equal(fac.moved.length, 1, "charged once");
    const kept = named ? file : /kept in (\S+)\. /.exec(said)![1], held = readFileSync(kept, "utf8");
    assert.ok(held.includes(payload.authorization.nonce) && !held.toLowerCase().includes(payload.signature.slice(2, 60).toLowerCase()), "the payment is in the file, and its signature isn't");
    if (!named) { assert.ok(kept.startsWith(home)); assert.match(said, /PAYMENTS_FILE=/); assert.equal(statSync(path.dirname(kept)).mode & 0o077, 0); }
  } finally { child?.kill("SIGKILL"); fac.close(); }
});
test("a start takes away what a shop before it left half written, and nothing of a shop after it", () => {
  const file = fresh();
  for (const n of [0, 9]) writeFileSync(`${file}.tmp.${n}`, "");   // 9: a shop that took the file over is writing while this one is stopped in its start
  openPaymentFile(file, () => false).close();
  assert.deepEqual([0, 9].map((n) => existsSync(`${file}.tmp.${n}`)), [false, true]);
});
test("an answer that was cut off is given after a restart, once, and byte for byte the one that was bought", async () => {
  const { startHardenedServer } = await import("../example/hardened-server.js"), file = fresh(), fac = await service(() => {});
  let shop = await startHardenedServer(fac.url, NETWORK, 0, undefined, file);
  try {
    const required = JSON.parse(Buffer.from((await fetch(shop.url)).headers.get("payment-required")!, "base64").toString()), accepted = required.accepts[0], payload: any = signedExactPayload(accepted);
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload })).toString("base64"), pay = () => fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } });
    const one = await (await pay()).text();
    await new Promise((ok) => setTimeout(ok, 100));
    await shop.close();
    const last = readFileSync(file, "utf8").trim().split("\n").at(-1)!;
    assert.equal(JSON.parse(last).delivered, true, "it went out");
    shop = await startHardenedServer(fac.url, NETWORK, 0, undefined, file);
    assert.equal((await pay()).status, 409, "it was served");
    await shop.close();
    appendFileSync(file, last.replace('"delivered":true', '"delivered":false') + "\n");   // as when the shop fell between the settlement and the answer
    shop = await startHardenedServer(fac.url, NETWORK, 0, undefined, file);
    const r = await pay();
    assert.deepEqual([r.status, await r.text()], [200, one]);
    assert.equal((await pay()).status, 409);
    const stranger = Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload: { ...payload, signature: `0x${"11".repeat(65)}` } })).toString("base64");
    const s = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": stranger } });
    assert.deepEqual([s.status, (await s.text()).includes("paid content")], [409, false], "whoever knows its name alone gets nothing");
  } finally { await shop.close(); fac.close(); }
});
