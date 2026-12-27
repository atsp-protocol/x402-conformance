// R20d (XC-408): a payment whose first try died in the verification is sent again, and that second try is the first
// charge. The stock @x402/express server and a server with a record of settled payments pass; two faulty builds of ours
// are caught, each for its own reason. Everything runs on loopback behind the facilitator double.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { startStockExpress } from "../example/express-server.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer } from "../example/retry-server.js";
import { CATALOG } from "../src/catalog.js";
import { startDouble, type Double } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { probeRetry } from "../src/retry.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;
type Net = (typeof NETS)[number];
interface Site { url: string; close(): Promise<void> }
type Fault = "asks_again" | "record_without_settlement" | "settles_unverified";

/** The stock middleware behind a first step of our own, which holds the fault. */
async function faulty(double: Double, network: Net, fault: Fault): Promise<Site> {
  const evm = network === BASE_SEPOLIA;
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: double.url }))
    .register(network, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  const seen = new Set<string>();
  const app = express();
  app.use(async (req, res, next) => {
    const sig = req.header("payment-signature");
    if (!sig) return next();
    if (fault === "settles_unverified") {   // it asks for the settlement whatever the verification said
      await fetch(`${double.url}/verify`, { method: "POST", body: "{}" }).catch(() => null);
      await fetch(`${double.url}/settle`, { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ paymentPayload: JSON.parse(Buffer.from(sig, "base64").toString()),
          paymentRequirements: { network } }) });
      return void res.status(500).json({ error: "late" });
    }
    if (fault === "asks_again") {   // a correct server whose facilitator client does not give up for 20 s
      const until = Date.now() + 20_000;
      while (Date.now() < until && !(await fetch(`${double.url}/verify`, { method: "POST", body: "{}" }).catch(() => null))) {
        await new Promise((ok) => setTimeout(ok, 5));
      }
      return next();
    }
    if (!seen.has(sig)) {
      seen.add(sig);
      // this build is wrong about a payment whose first try failed, and about nothing else
      if (fault === "record_without_settlement") res.on("close", () => { if (res.statusCode < 400) seen.delete(sig); });
      return next();
    }
    res.json({ content: "report", replayed: true });
  });
  app.use(paymentMiddleware({ "GET /report": { accepts: [{ scheme: "exact", price: "$0.01", network,
    payTo: evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" }],
    description: "first charge", mimeType: "application/json" } }, server));
  app.get("/report", (_req, res) => { res.json({ content: "report" }); });
  const http = await new Promise<import("node:http").Server>((ok) => { const h = app.listen(0, "127.0.0.1", () => ok(h)); });
  return { url: `http://127.0.0.1:${(http.address() as AddressInfo).port}/report`,
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }) };
}

async function probe(network: Net, start: (d: Double) => Promise<Site>): Promise<Result[]> {
  const double = await startDouble(0);
  const site = await start(double);
  try { return await probeRetry(site.url, double, { network }); } finally { await site.close(); await double.close(); }
}
const row = (rs: Result[], id: string): Result & { severity?: string; detail: any } => {
  const found = rs.filter((r) => r.check.split(" ")[0] === id);
  assert.equal(found.length, 1, `${id} in ${JSON.stringify(rs.map((r) => r.check))}`);
  return found[0] as any;
};

test("R20d control: the stock express server serves and settles a payment whose first try never reached the settlement", async () => {
  for (const net of NETS) {
    const r = row(await probe(net, (d) => startStockExpress(d.url, net)), "R20d");
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.ok(r.detail.first.status >= 400, JSON.stringify(r.detail));   // the first try was refused
    assert.equal(r.detail.successful_settles, 1);
    assert.equal(r.detail.second.settlement_ref, r.detail.transaction);
  }
});

test("R20d control: a server with a record that keeps only settled payments passes", async () => {
  for (const net of NETS) {
    const r = row(await probe(net, (d) => startRetryServer(d.url, "", net)), "R20d");
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.equal(r.detail.successful_settles, 1);
  }
});

test("R20d catches a server that marks a payment as used before it is verified and refuses it for good", async () => {
  for (const net of NETS) {
    const r = row(await probe(net, (d) => startRetryServer(d.url, "used_before_verify", net)), "R20d");
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.deepEqual([r.detail.second.status, r.detail.successful_settles], [409, 0]);
    assert.match(r.detail.error, /refused although this payment was never taken/);
  }
});

test("R20d catches a server that serves the second try from its record although nothing was settled", async () => {
  for (const net of NETS) {
    const r = row(await probe(net, (d) => faulty(d, net, "record_without_settlement")), "R20d");
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.deepEqual([r.detail.second.status, r.detail.successful_settles], [200, 0]);
    assert.match(r.detail.error, /served although nothing was settled/);
  }
});

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));

/** The command itself, on a site whose facilitator is the double the command starts. */
async function command(start: (d: Double) => Promise<Site>): Promise<{ code: number; rows: any[] }> {
  const held = await startDouble(0);
  const port = Number(new URL(held.url).port);
  const site = await start(held);
  await held.close();   // the command takes this port for its own double
  const dir = mkdtempSync(join(tmpdir(), "x402-r20d-"));
  try {
    const out = join(dir, "out.json");
    const code = await new Promise<number>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", site.url, "--retry",
      "--network", BASE_SEPOLIA, "--port", String(port), "--out", out], { timeout: 300_000 },
      (e) => ok(e ? Number((e as any).code) : 0)));
    return { code, rows: JSON.parse(readFileSync(out, "utf8")).results };
  } finally { await site.close(); rmSync(dir, { recursive: true, force: true }); }
}

test("R20d is a warning, changes no exit code and decides no listing", async () => {
  assert.equal(CATALOG.R20d.profile, "resilience");
  assert.equal(CATALOG.R20d.listing, false);
  const [good, bad] = await Promise.all([command((d) => startStockExpress(d.url, BASE_SEPOLIA)),
    command((d) => faulty(d, BASE_SEPOLIA, "record_without_settlement"))]);
  const line = (rows: any[]) => rows.map((r) => `${r.check.split(" ")[0]} ${r.status}`);
  // R20d is the only row the two runs differ in, and the exit code is the same
  assert.deepEqual(line(bad.rows).filter((l) => !line(good.rows).includes(l)), ["R20d fail"]);
  assert.equal(bad.rows.find((r) => r.check.startsWith("R20d ")).severity, "warning");
  assert.equal(good.rows.find((r) => r.check.startsWith("R20d ")).status, "pass");
  assert.equal(bad.code, good.code);
});

test("R20d is not graded when the first try reached the settlement", async () => {
  const r = row(await probe(BASE_SEPOLIA, (d) => faulty(d, BASE_SEPOLIA, "settles_unverified")), "R20d");
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.equal(r.detail.settle_calls, 1);
  assert.match(r.detail.reason, /reached the settlement/);
});

test("R20d is not graded when the first try has no answer: the server may still be at it", async () => {
  const r = row(await probe(BASE_SEPOLIA, (d) => faulty(d, BASE_SEPOLIA, "asks_again")), "R20d");
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.deepEqual(r.detail.first, { timed_out: true, status: 0 });
  assert.match(r.detail.reason, /no answer within 15 s and may still be running/);
});

test("R20b gives what it gave before", async () => {
  const rs = await probe(BASE_SEPOLIA, (d) => startRetryServer(d.url, "", BASE_SEPOLIA));
  assert.deepEqual(rs.map((r) => r.check.split(" ")[0].replace(/:$/, "")), ["R20", "R20a", "R20b", "R20c", "R20d"]);
  const b = row(rs, "R20b");
  assert.equal(b.status, "pass", JSON.stringify(b));
  assert.equal(b.severity, undefined);
  const lost = row(await probe(BASE_SEPOLIA, (d) => startRetryServer(d.url, "used_before_verify", BASE_SEPOLIA)), "R20b");
  assert.deepEqual([lost.status, lost.detail.successful_settles], ["fail", 1], JSON.stringify(lost));
});
