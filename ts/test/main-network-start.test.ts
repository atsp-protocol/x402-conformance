// A shop that offers a main network beside a test one can be probed as it is. The stock middleware asks its payment service's
// GET /supported at start and refuses to run when a network it offers is not there, so the suite's stand-in lists main networks too:
// it lists them and nothing more. /verify and /settle refuse every payment for one, in every mode, and the run says that it happened.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { BASE_SEPOLIA, DEVNET, MODES, startDouble, type Mode } from "../src/double.js";
import { startSchemeDouble } from "../src/schemes.js";
import { probe, whyNoOffer } from "../src/probe.js";
import { startTwoNetworkShop } from "./two-network-shop.js";
import { freePort, withPorts } from "./ports.js";

const BASE = "eip155:8453", SOLANA = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp";
const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
const ALL_MODES = [...MODES, "settle_preempted", "settle_fault", "verify_timeout", "verify_502", "verify_non_json", "verify_truncated",
  "verify_dropped", "verify_refused"] as Mode[];
const post = async (url: string, body: unknown) => (await fetch(url, { method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(3000) })).json() as Promise<any>;
const asks = (network: string, accepted = network) => ({ x402Version: 2, paymentPayload: { x402Version: 2, accepted: { network: accepted }, payload: { transaction: "AA==" } },
  paymentRequirements: { scheme: "exact", network, amount: "1" } });

/** The command against a server it starts itself, and its report. */
async function command(server: string, env: Record<string, string>, flags: string[] = []) {
  let doc: any;
  const r = await withPorts(1, ([port]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
    const out = path.join(mkdtempSync(path.join(tmpdir(), "main-network-")), "run.json");
    execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `node ${path.join(HERE, server)}`, "--port", "0",
      "--timeout", "3", "--out", out, ...flags], { env: { ...process.env, ...env, PORT: String(port) }, timeout: 100_000, maxBuffer: 32 << 20 },
    (e, so, err) => { try { doc = JSON.parse(readFileSync(out, "utf8")); } catch { doc = null; } ok({ code: e ? (e as any).code ?? 1 : 0, out: so, err }); });
  }));
  return { ...r, doc, by: Object.fromEntries((doc?.results ?? []).map((x: any) => [x.check.split(" ")[0], x])) as Record<string, any> };
}

for (const [framework, offers, graded] of [["express", [BASE, BASE_SEPOLIA], BASE_SEPOLIA], ["hono", [SOLANA, DEVNET], DEVNET],
  ["express", [SOLANA, BASE, BASE_SEPOLIA], BASE_SEPOLIA]] as const) {
  test(`a stock ${framework} shop that offers ${offers.join(" and ")} starts without a new option and is graded on ${graded}`, { timeout: 120_000 }, async () => {
    const r = await command("two-network-shop.js", { FRAMEWORK: framework, OFFERS: offers.join(",") });
    assert.equal(r.code, 0, r.err.slice(0, 1500));
    assert.equal(r.by.R0.detail.graded_on, graded);
    for (const id of ["R0", "R1", "R2", "R3", "R9", "R10", "R37"]) assert.equal(r.by[id]?.status, "pass", `${id}: ${JSON.stringify(r.by[id])}`);
    assert.equal(r.doc.refused_network_calls, undefined, "the stand-in was asked about no main network");
  });
}

test("a stock shop that offers main networks alone starts, is not graded, and the run says so", { timeout: 120_000 }, async () => {
  const r = await command("two-network-shop.js", { FRAMEWORK: "express", OFFERS: `${BASE},${SOLANA}` });
  assert.equal(r.code, 2);
  assert.match(r.err, /NOTHING WAS GRADED/);
  assert.equal(r.by.R0.status, "unsupported");
  assert.match(r.by.R0.detail.note, /no exact payment on a network the probe can grade; nothing was tested/);
});

test("the stand-in lists the test networks first and main ones after them, each once, with a fee payer on Solana", async () => {
  const d = await startDouble(0), s = await startSchemeDouble(0);
  try {
    const kinds = ((await (await fetch(`${d.url}/supported`)).json()) as any).kinds as any[];
    assert.deepEqual(kinds.slice(0, 2).map((k) => k.network), [DEVNET, BASE_SEPOLIA]);
    for (const n of [BASE, SOLANA, "eip155:1", "eip155:137", "eip155:42161", "eip155:10", "eip155:43114"]) assert.ok(kinds.some((k) => k.network === n), n);
    assert.equal(new Set(kinds.map((k) => k.network)).size, kinds.length);
    assert.ok(kinds.every((k) => k.x402Version === 2 && k.scheme === "exact" && (!k.network.startsWith("solana:") || k.extra?.feePayer)));
    const more = ((await (await fetch(`${s.url}/supported`)).json()) as any).kinds as any[];
    for (const scheme of ["upto", "batch-settlement"]) for (const n of [DEVNET, BASE_SEPOLIA, BASE, SOLANA]) {
      assert.equal(more.filter((k) => k.scheme === scheme && k.network === n).length, 1, `${scheme} on ${n}`);
    }
  } finally { await d.close(); await s.close(); }
});

test("the stand-in refuses /verify and /settle for a main network in every mode, counts no success, and keeps a note of it", async () => {
  const d = await startDouble(0);
  try {
    let n = 0;
    for (const mode of ALL_MODES) {
      d.mode = mode;
      // by the terms the server asks with, by what the payment says it accepts, and by the network names of version 1
      for (const body of [asks(BASE), asks(SOLANA), asks(BASE_SEPOLIA, BASE), asks(DEVNET, SOLANA), asks("eip155:56"), asks("base"), asks("solana")]) {
        const v = await post(`${d.url}/verify`, body), s = await post(`${d.url}/settle`, body);
        assert.deepEqual([v.isValid, v.invalidReason, s.success, s.errorReason, s.transaction], [false, "invalid_network", false, "invalid_network", ""], `${mode} ${JSON.stringify(body)}`);
        n += 2;
      }
    }
    assert.deepEqual([d.successes, d.preempted, d.refusedCalls.length], [[], [], n]);
    assert.deepEqual(d.refusedCalls[0], { path: "/verify", network: BASE });
  } finally { await d.close(); }
});

test("the stand-in still says yes to a test network, those that R11b and R37 put in the place of the route's own among them", async () => {
  const d = await startDouble(0);
  try {
    for (const n of [DEVNET, BASE_SEPOLIA, "eip155:11155111", "eip155:421614", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"]) {
      const body = { ...asks(n), paymentPayload: { accepted: { network: n }, payload: { transaction: n } } };
      assert.deepEqual([(await post(`${d.url}/verify`, body)).isValid, (await post(`${d.url}/settle`, body)).success], [true, true], n);
    }
    assert.deepEqual(d.refusedCalls, []);
  } finally { await d.close(); }
});

test("the scheme stand-in refuses a main network too", async () => {
  const s = await startSchemeDouble(0);
  try {
    for (const n of [BASE, SOLANA]) {
      assert.equal((await post(`${s.url}/verify`, asks(n))).isValid, false);
      assert.equal((await post(`${s.url}/settle`, asks(n))).success, false);
    }
    assert.equal(s.settles.length, 0);
    assert.equal(s.refusedCalls.length, 4);
  } finally { await s.close(); }
});

test("a server that asks about its main network when it was paid on the test one: refused, R1 fails with the reason, and the run says it", { timeout: 120_000 }, async () => {
  const r = await command("asks-main-shop.js", {});
  assert.equal(r.code, 1, r.err);
  assert.equal(r.by.R1.status, "fail");
  assert.match(r.by.R1.detail.error, /eip155:8453.*paid on eip155:84532/s);
  assert.ok(r.doc.refused_network_calls.verify > 0);
  assert.deepEqual([r.doc.refused_network_calls.settle, r.doc.refused_network_calls.networks], [0, [BASE]]);
  assert.match(r.err, /asked the suite's stand-in .* for a network the suite never pays on \(eip155:8453\)/);
  assert.match(r.err, /refused/);
});

test("a route that is paid on POST: the first message names --method and --body, and with --method the shop is graded", { timeout: 200_000 }, async () => {
  const shop = { FRAMEWORK: "express", METHOD: "POST", OFFERS: `${BASE},${BASE_SEPOLIA}` };
  const r = await command("two-network-shop.js", shop);
  assert.equal(r.code, 1, r.err);
  const first = r.err.split("\n").filter((l) => l.startsWith("x402conf-svm: ")).slice(0, 2).join("\n");
  assert.match(first, /answered 404 to a GET/);
  assert.match(first, /--method POST/);
  assert.match(first, /--body FILE/);
  const again = await command("two-network-shop.js", shop, ["--method", "POST"]);
  assert.equal(again.code, 0, again.err.slice(0, 1500));
  assert.equal(again.by.R1.status, "pass");
});

test("the hint for another method stands on 404 and 405 to a GET alone, whether the server asked the stand-in or not", () => {
  for (const asked of [0, 1]) for (const status of [404, 405]) {
    assert.match(whyNoOffer(status, asked, "http://127.0.0.1:1"), /--method POST, and --body FILE/);
    assert.doesNotMatch(whyNoOffer(status, asked, "http://127.0.0.1:1", "POST"), /--method POST/);
  }
  for (const asked of [0, 1]) assert.doesNotMatch(whyNoOffer(500, asked, "http://127.0.0.1:1"), /--method POST/);
});

test("in the library: a GET answered 405 carries the hint in R0, and no word of the server's", async () => {
  const d = await startDouble(0), port = await freePort();
  const s = http.createServer((_q, r) => { r.writeHead(405, { allow: "PLANTED" }).end("PLANTED"); });
  await new Promise<void>((ok) => s.listen(port, "127.0.0.1", ok));
  try {
    const [r0] = await probe(`http://127.0.0.1:${port}/paid`, d);
    assert.match((r0.detail as any).why, /--method POST/);
    assert.doesNotMatch(JSON.stringify(r0), /PLANTED/);
  } finally { await new Promise((ok) => s.close(ok)); await d.close(); }
});

test("the shop alone, on the library's stand-in: it answers 402 with both offers", async () => {
  const d = await startDouble(0), s = await startTwoNetworkShop(d.url, [BASE, BASE_SEPOLIA], { framework: "hono" });
  try {
    const pr = JSON.parse(Buffer.from((await fetch(s.url)).headers.get("payment-required") ?? "", "base64").toString("utf8"));
    assert.deepEqual(pr.accepts.map((a: any) => a.network), [BASE, BASE_SEPOLIA]);
  } finally { await s.close(); await d.close(); }
});
