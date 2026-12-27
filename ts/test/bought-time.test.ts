// A shop where one payment buys an hour serves the same payment again, rightly: with the seller's word R2, R35 and R41 don't apply. The word excuses nothing
// where money is asked for again.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { probe, type Result } from "../src/probe.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeAgainElsewhere } from "../src/again-elsewhere.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import "./test-pay-to.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
type Fault = "" | "settles_each" | "charges_each";
const b64 = (x: unknown) => Buffer.from(JSON.stringify(x)).toString("base64");

/** One payment opens the door for an hour; what lies behind it changes with each look. Faults: it asks /settle again for each request, or it has no record. */
async function hour(facilitator: string, network: Network, fault: Fault = "") {
  const evm = network === BASE_SEPOLIA, open = new Map<string, Promise<any>>();
  let n = 0;
  const offer = { scheme: "exact", network, amount: "1000", maxTimeoutSeconds: 60, payTo: evm ? "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf" : "9hSR6S7WPtxmTojgo6GG3k4yDPecgJY292j7xrsUGWBu",
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    extra: evm ? { name: "USDC", version: "2" } : { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } };
  const server = http.createServer(async (q, r) => {
    try { for await (const _ of q); } catch { return; }
    const no = () => r.writeHead(402, { "content-type": "application/json", "payment-required": b64({ x402Version: 2, error: "pay", resource: { url: `http://${q.headers.host}/paid` }, accepts: [offer] }) }).end("{}");
    const h = q.headers["payment-signature"];
    if (q.url !== "/paid") return void r.writeHead(404).end("{}");
    if (typeof h !== "string") return void no();
    const p = JSON.parse(Buffer.from(h, "base64").toString()), key = p.payload.authorization?.nonce ?? p.payload.transaction;
    const call = async (path: string) => (await fetch(facilitator + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload: p, paymentRequirements: offer }) })).json() as any;
    const known = open.has(key);
    if (!known) open.set(key, (async () => { const v = await call("/verify"); return v.isValid ? call("/settle") : { success: false }; })().catch(() => ({ success: false })));
    const done = await open.get(key);
    if (!done.success) { open.delete(key); return void no(); }
    if (known && fault === "settles_each") await call("/settle");
    r.writeHead(200, { "content-type": "application/json", "payment-response": b64(done) }).end(JSON.stringify({ news: `item ${++n}`, at: Date.now() }));
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
async function three(network: Network, fault: Fault, paysForATime: boolean): Promise<Record<string, Result>> {
  const d = await startDouble(0), s = await hour(d.url, network, fault);
  try {
    const rs = [...await probe(s.url, d, { network, paysForATime, deadlineMs: 2_000 }), ...await probeIdenticalPayment(s.url, d, { network, paysForATime }),
      ...await probeAgainElsewhere(s.url, d, { network, paysForATime, laterMs: 20 })];
    return Object.fromEntries(rs.map((r) => [r.check.split(" ")[0], r]));
  } finally { await s.close(); await d.close(); }
}
const NAMES = ["R2", "R35", "R41"];

test("a shop where one payment buys an hour is graded by the seller's word, and told how to say it without", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) {
    const silent = await three(network, "", false), said = await three(network, "", true);
    const failing = NAMES.filter((n) => silent[n].status === "fail");
    assert.ok(failing.includes("R41"), "without the word it is as before");
    for (const n of failing) {
      assert.match((silent[n].detail as any).error, /say so with --pays-for-a-time/, n);
      assert.deepEqual([said[n].pass, said[n].status], [false, "not_applicable"], n);
      assert.match((said[n].detail as any).rests_on, /the seller's word/);
    }
    for (const n of Object.keys(silent)) if (!NAMES.includes(n) && n !== "R28") assert.equal(said[n].status, silent[n].status, `${n} is asked as before`);
  }
});

test("the word excuses no second settlement and no second /settle", async () => {
  for (const paysForATime of [false, true]) {
    const r = await three(BASE_SEPOLIA, "settles_each", paysForATime);
    for (const n of ["R2", "R35"]) assert.equal(r[n].status, "fail", `${n} ${paysForATime}`);
    assert.doesNotMatch(JSON.stringify([r.R2, r.R35]), /pays-for-a-time/, "and it isn't offered as a way out");
  }
});

test("the option goes with probe --resource alone", async () => {
  const code = await new Promise((ok) => execFile(process.execPath, [CLI, "live", "--url", "http://127.0.0.1:1/paid", "--pays-for-a-time"], (e, _o, err) => { assert.match(String(err), /goes with probe --resource/); ok(e?.code); }));
  assert.equal(code, 2);
});
