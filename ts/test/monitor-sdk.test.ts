// XC-400: the monitor on the stock @x402/express server, behind the facilitator double on loopback.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { x402Client } from "@x402/core/client";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme as ExactServer } from "@x402/evm/exact/server";
import { ExactEvmScheme as ExactClient } from "@x402/evm";
import { wrapFetchWithPayment } from "@x402/fetch";
import { privateKeyToAccount, generatePrivateKey } from "viem/accounts";
import { startDouble, type Double, type Mode } from "../src/double.js";
import { paymentMonitor, type MonitorCount, type PaymentMonitor } from "../src/monitor.js";

const NET = "eip155:84532" as const, PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const short = (rows: MonitorCount[]) => rows.map((r) => `${r.phase} ${r.outcome} ${r.reason} ${r.count}`);

/** A stock server; `wire` is where a seller registers hooks. Returns one purchase: status, body and what was sent back. */
async function shop(d: Double, wire?: (s: x402ResourceServer) => void) {
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: d.url })).register(NET, new ExactServer());
  wire?.(server);
  const app = express();
  app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network: NET, payTo: PAY_TO }],
    description: "d", mimeType: "application/json" } }, server));
  app.get("/paid", (_q, r) => { r.json({ content: "paid content" }); });
  const http = await new Promise<import("node:http").Server>((ok) => { const h = app.listen(0, "127.0.0.1", () => ok(h)); });
  const url = `http://127.0.0.1:${(http.address() as AddressInfo).port}/paid`;
  const pay = wrapFetchWithPayment(fetch, new x402Client().register(NET, new ExactClient(privateKeyToAccount(generatePrivateKey()))));
  return {
    async buy() {
      const r = await pay(url), receipt = r.headers.get("payment-response");
      const said = receipt ? JSON.parse(Buffer.from(receipt, "base64").toString()) : null;
      // what differs from one payment to the next is left out: the transaction and the payer
      return { status: r.status, body: await r.text(), receipt: said && { ...said, transaction: !!said.transaction, payer: !!said.payer },
        headers: [...r.headers.keys()].sort().join() };
    },
    close: () => new Promise<void>((ok) => { http.closeAllConnections(); http.close(() => ok()); }) };
}
const on = (m: PaymentMonitor) => (s: x402ResourceServer) => { s.onAfterSettle(m.afterSettle).onSettleFailure(m.settleFailure); };
/** One purchase in each mode, from a server with these hooks. */
async function bought(modes: Mode[], wire?: (s: x402ResourceServer) => void) {
  const d = await startDouble(0), s = await shop(d, wire), out = [];
  try { for (const mode of modes) { d.mode = mode; out.push(await s.buy()); } return out; } finally { await s.close(); await d.close(); }
}

test("the stock express server answers a sale the same with and without the monitor", async () => {
  const m = paymentMonitor();
  const [[bare], [counted]] = [await bought(["reference"]), await bought(["reference"], on(m))];
  assert.equal(bare.status, 200);
  assert.deepEqual(counted, bare);
  assert.deepEqual(short(m.totals()), ["after-handler settled none 1"]);
  assert.deepEqual([m.totals()[0].network, m.totals()[0].scheme], [NET, "exact"]);
});

test("a settlement that failed stays failed with the monitor on", async () => {
  const modes: Mode[] = ["settle_failed", "settle_502", "settle_503", "settle_non_json"], m = paymentMonitor();
  const [bare, counted] = [await bought(modes), await bought(modes, on(m))];
  for (const r of bare) assert.notEqual(r.status, 200);
  assert.deepEqual(counted, bare);
});

test("an output that hangs, or throws an error named AfterSettleAbortError, delays and fails no sale", async () => {
  const abort = () => Object.assign(new Error("x"), { name: "AfterSettleAbortError", reason: "x" });
  const [bare] = await bought(["reference"]);
  for (const output of [() => new Promise(() => {}), () => { throw abort(); }, () => Promise.reject(abort())]) {
    let ran = 0;
    const m = paymentMonitor({ intervalMs: 1, output: (c) => { ran++; return (output as (c: unknown) => unknown)(c); } });
    const t0 = Date.now(), sales = await bought(["reference", "reference", "reference"], on(m));
    for (const r of sales) assert.deepEqual(r, bare);
    assert.ok(ran > 0, "the output ran while the sales were made");
    assert.ok(Date.now() - t0 < 20_000);
    assert.deepEqual(short(m.totals()), ["after-handler settled none 3"]);
  }
});

test("settled, refused and unanswered settlements of the stock server are counted once each", async () => {
  const m = paymentMonitor();
  await bought(["reference", "settle_failed", "settle_502", "settle_503", "settle_non_json", "settle_truncated", "settle_pending"], on(m));
  assert.deepEqual(short(m.totals()).sort(), ["after-handler refused invalid_transaction_state 1", "after-handler settled none 1",
    "after-handler unknown none 4", "after-handler unknown settlement_pending 1"]);
});

test("the lines the page shows switch the monitor on", async () => {
  const page = readFileSync(path.join(root, "docs/MONITOR.md"), "utf8");
  const blocks = [...page.matchAll(/```js\n([\s\S]*?)```/g)].map((b) => b[1]);
  assert.ok(blocks.length >= 1);
  const built = new URL("../src/monitor.js", import.meta.url).href;
  const lines = blocks[0].replace('"x402-conformance-svm/monitor"', JSON.stringify(built));
  assert.ok(lines.includes(built), "the example imports the package's own path");
  const dir = mkdtempSync(path.join(root, "ts/dist/monitor-page-"));
  const logged: unknown[][] = [], log = console.log;
  try {
    const file = path.join(dir, "page.mjs");
    writeFileSync(file, lines.replace(/^(import [^\n]*\n)/, "$1export default (server) => {\n") + "\nreturn monitor; };\n");
    const wire = (await import(pathToFileURL(file).href)).default as (s: x402ResourceServer) => PaymentMonitor;
    let m!: PaymentMonitor;
    await bought(["reference", "settle_failed"], (s) => { m = wire(s); });
    assert.deepEqual(short(m.totals()), ["after-handler settled none 1", "after-handler refused invalid_transaction_state 1"]);
    console.log = (...a: unknown[]) => { logged.push(a); };
    assert.equal(await m.flush(), true);
  } finally { console.log = log; rmSync(dir, { recursive: true, force: true }); }
  assert.match(JSON.stringify(logged), /settled/);
});
