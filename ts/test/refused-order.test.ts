// XC-403, R33: an order that the seller's handler refuses with a 400 after the payment was verified. On loopback, behind
// the facilitator double, on Solana devnet and Base Sepolia.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { BASE_SEPOLIA, DEVNET, startDeliveryServer, type DeliveryFault } from "../example/delivery-server.js";
import { CATALOG } from "../src/catalog.js";
import { startDouble } from "../src/double.js";
import { probeRefusedOrder } from "../src/refused-order.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;

async function run(fault: DeliveryFault, network: string, path = "/refuses") {
  const double = await startDouble(0), s = await startDeliveryServer(double.url, fault, network);
  try {
    const rows = await probeRefusedOrder(s.base + path, double, { network });
    assert.equal(rows.length, 1);
    return { r: rows[0], d: rows[0].detail as any, handled: s.handled[path] ?? 0, successes: double.successes };
  } finally { await s.close(); await double.close(); }
}

test("R33 control: a server that settles only after a 2xx charges nothing for a handler's 400", async () => {
  for (const net of NETS) {
    const { r, d, handled } = await run("", net);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.deepEqual([d.status, d.settle_calls, d.settlements, d.transactions, handled], [400, 0, 0, [], 1]);
  }
});

test("R33 control: a server that charged before the handler ran and names the transaction with its 400 passes", async () => {
  for (const net of NETS) {
    const { r, d, successes } = await run("settle_first", net);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.deepEqual([d.status, d.settlements, d.transactions], [400, 1, successes]);
  }
});

test("R33 catches a server that settles a handler's 400 and says nothing of it", async () => {
  for (const net of NETS) {
    const { r, d } = await run("settle_unnamed", net);
    assert.deepEqual([r.status, r.pass, d.status, d.settlements], ["fail", false, 400, 1], JSON.stringify(r));
    assert.match(d.error, /does not name the transaction/);
  }
});

test("R33 catches a server that settles anything but a 5xx", async () => {
  for (const net of NETS) {
    const { r, d } = await run("settle_below_500", net);
    assert.deepEqual([r.status, d.status, d.settlements], ["fail", 400, 1], JSON.stringify(r));
  }
});

test("R33 the stock express server charges nothing for a handler's 400", async () => {
  for (const network of NETS) {
    const evm = network === BASE_SEPOLIA, double = await startDouble(0), app = express();
    let ran = 0;
    app.use(paymentMiddleware({ "GET /order": { accepts: [{ scheme: "exact", price: "$0.01", network,
      payTo: evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" }],
      description: "refused order", mimeType: "application/json" } },
      new x402ResourceServer(new HTTPFacilitatorClient({ url: double.url })).register(network, evm ? new ExactEvmScheme() : new ExactSvmScheme())));
    app.get("/order", (_req, res) => { ran++; res.status(400).json({ error: "the order names no such item" }); });
    const http = await new Promise<import("node:http").Server>((ok) => { const h = app.listen(0, "127.0.0.1", () => ok(h)); });
    try {
      const [r] = await probeRefusedOrder(`http://127.0.0.1:${(http.address() as AddressInfo).port}/order`, double, { network });
      assert.equal(r.status, "pass", JSON.stringify(r));
      assert.deepEqual([(r.detail as any).status, double.successes.length, ran], [400, 0, 1]);
    } finally { http.closeAllConnections(); await new Promise((ok) => http.close(ok)); await double.close(); }
  }
});

test("R33 is a warning, changes no exit code and decides no listing", async () => {
  assert.deepEqual([CATALOG.R33.profile, CATALOG.R33.listing], ["resilience", false]);
  const { r } = await run("settle_unnamed", BASE_SEPOLIA);
  assert.deepEqual([r.severity, r.status], ["warning", "fail"]);
  assert.match(r.check, /\(warning\)$/);
  // like R15 it is in the library alone: no command, and so no exit code, runs it
  const { execFileSync } = await import("node:child_process");
  const { fileURLToPath } = await import("node:url");
  const help = execFileSync(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "--help"], { encoding: "utf8" });
  assert.ok(!/\bR33\b/.test(help) && /\bR20d\b/.test(help));
});

test("R33 is not graded when the route given answers the paid request with a 402 or with no 4xx", async () => {
  for (const [path, why] of [["/ok", /did not refuse the request: it answered 200/], ["/fail", /it answered 500/], ["/moved", /it answered 302/],
    ["/nothing-here", /did not answer 402/]] as const) {
    const { r, d } = await run("", BASE_SEPOLIA, path);
    assert.deepEqual([r.status, r.severity], ["unsupported", "warning"], JSON.stringify(r));
    assert.match(d.reason, why);
  }
  // a server that answers every paid request with a 402, and one that refuses before it asks its facilitator
  const { createServer } = await import("node:http");
  const double = await startDouble(0), site = await startDeliveryServer(double.url, "", BASE_SEPOLIA);
  const header = (await fetch(`${site.base}/refuses`)).headers.get("payment-required")!;
  await site.close();
  for (const [status, why] of [[402, /protocol's own answer/], [400, /before any facilitator call/]] as const) {
    const s = createServer((rq, rs) => { rs.writeHead(rq.headers["payment-signature"] ? status : 402, { "payment-required": header }); rs.end("{}"); });
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    const [r] = await probeRefusedOrder(`http://127.0.0.1:${(s.address() as AddressInfo).port}/`, double, { network: BASE_SEPOLIA });
    s.closeAllConnections(); await new Promise((ok) => s.close(ok));
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.match((r.detail as any).reason, why);
  }
  await double.close();
});
