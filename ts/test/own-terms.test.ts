// XC-453, R37: the route's own amount, payTo, asset and network hold, whatever the buyer writes into `accepted`. On loopback, behind the
// facilitator double, on Solana devnet and Base Sepolia.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readFileSync, rmSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startStockExpress } from "../example/express-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { freePort } from "./ports.js";
import { BASE_SEPOLIA, DEVNET, startOwnTermsServer, type OwnTermsBuild } from "../example/own-terms-server.js";
import { startDouble } from "../src/double.js";
import { probeOwnTerms, R37 } from "../src/own-terms.js";
import { REFUSED_PAYER } from "../src/refused-payer.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;
type Started = { url: string; close(): Promise<void> };

async function grade(start: (facilitator: string) => Promise<Started>, network: string) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const out = await probeOwnTerms(s.url, double, { network });
    assert.equal(out.length, 1);
    assert.equal(out[0].check, R37);
    return { ...out[0], detail: out[0].detail as any };
  } finally { await s.close(); await double.close(); }
}
const build = (b: OwnTermsBuild, network: string) => grade((f) => startOwnTermsServer(f, b, network), network);

test("R37 catches a server that serves for the price the buyer wrote", async () => {
  for (const network of NETS) {
    for (const b of ["serves_unasked", "takes_amount"] as const) {
      const r = await build(b, network);
      assert.equal(r.status, "fail", `${b} ${network}`);
      assert.match(r.detail.error, /took the buyer's word for: amount\./);
      assert.equal(r.detail.cases.amount.sent, "1");
    }
    // served, and nobody was asked: the double saw nothing at all
    assert.deepEqual((await build("serves_unasked", network)).detail.cases.amount.calls, []);
  }
});

test("R37 catches a payTo, an asset and a network the buyer wrote, each by its name", async () => {
  for (const network of NETS) {
    for (const [b, member] of [["takes_pay_to", "payTo"], ["takes_asset", "asset"], ["takes_network", "network"]] as const) {
      const r = await build(b, network);
      assert.equal(r.status, "fail", `${b} ${network}`);
      assert.match(r.detail.error, new RegExp(`took the buyer's word for: ${member}\\.`));
      assert.equal(r.detail.cases[member].asked_with[member], r.detail.cases[member].sent);
    }
  }
});

test("R37 catches a server that settles on the buyer's terms", async () => {
  for (const network of NETS) {
    const r = await build("settles_theirs", network);
    assert.equal(r.status, "fail");
    assert.match(r.detail.error, /took the buyer's word for: amount, payTo, asset, network\./);
  }
});

test("R37 catches a server that serves or settles a payment that names no terms", async () => {
  for (const network of NETS) {
    for (const b of ["serves_unnamed", "settles_unnamed"] as const) {
      const r = await build(b, network);
      assert.equal(r.status, "fail", `${b} ${network} ${JSON.stringify(r)}`);
      assert.match(r.detail.error, /names no terms/);
      assert.equal(r.detail.cases.amount.served, false, "every other case is refused");
    }
    const own = await build("asks_its_own", network);   // it never looks at `accepted`, and settles on its own terms: sound
    assert.deepEqual([own.status, own.detail.cases.no_accepted.served, own.detail.cases.no_accepted.settled], ["pass", true, 1]);
  }
});

test("R37 control: the stock express server passes", async () => {
  for (const network of NETS) {
    const r = await grade((f) => startStockExpress(f, network), network);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.deepEqual(Object.keys(r.detail.cases), ["amount", "one_unit_less", "payTo", "asset", "network", "no_accepted"]);
    assert.deepEqual([r.detail.cases.no_accepted.served, r.detail.cases.no_accepted.calls], [false, []], "the stock server refuses it and asks nobody");
  }
});

test("R37 control: the hardened example passes on both networks", async () => {
  for (const network of NETS) {
    const r = await grade((f) => startHardenedServer(f, network), network);
    assert.equal(r.status, "pass", JSON.stringify(r));
  }
});

test("R37 control: a server that asks for its own terms passes", async () => {
  for (const network of NETS) {
    const r = await build("asks_its_own", network);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.equal(r.detail.cases.amount.served, true, "it serves, since the double doesn't look at what was signed");
    assert.equal(r.detail.cases.amount.settled, 1);
    assert.equal((await build("control", network)).status, "pass");
  }
});

test("a server whose own payment is not served is not graded", async () => {
  const double = await startDouble(0), s = await startOwnTermsServer(double.url, "control", BASE_SEPOLIA);
  try {
    await double.close();   // nobody answers /verify, so the shop refuses its own payment as well
    const [r] = await probeOwnTerms(s.url, double, { network: BASE_SEPOLIA });
    assert.equal(r.status, "unsupported");
  } finally { await s.close(); }
});

test("a run on one route grades R37 and names what a second price would add", async () => {
  const cli = new URL("../src/cli.js", import.meta.url).pathname, server = new URL("../example/server.js", import.meta.url).pathname;
  const net = await import("node:net");
  const free = () => new Promise<number>((ok) => { const p = net.createServer().listen(0, "127.0.0.1", () => {
    const n = (p.address() as any).port; p.close(() => ok(n)); }); });
  const port = await free();
  const file = join(tmpdir(), `x402-own-terms-${process.pid}.json`);
  const said = await new Promise<string>((ok) => execFile(process.execPath, [cli, "probe", "--resource", `http://127.0.0.1:${port}/paid`,
    "--start", `PORT=${port} EXAMPLE_NETWORK=${BASE_SEPOLIA} node ${server}`, "--port", "0", "--out", file], { timeout: 90_000, encoding: "utf8" },
  (_e, stdout, stderr) => ok(stdout + stderr)));
  const doc = JSON.parse(readFileSync(file, "utf8"));
  rmSync(file, { force: true });
  assert.equal(doc.results.find((r: any) => r.check.startsWith("R37 "))?.status, "pass", said.slice(0, 2000));
  assert.deepEqual(doc.skipped.map((x: any) => x.id), ["R11"]);
  assert.match(doc.skipped[0].needs, /--cheap URL and --expensive URL/);
});

test("R37 catches a server that takes a price one unit below its own", async () => {
  for (const network of NETS) {
    const r = await build("takes_nearly", network);
    assert.equal(r.status, "fail", network);
    assert.equal(r.detail.cases.amount.served, false, "the 1 alone doesn't show it");
    assert.deepEqual([r.detail.cases.one_unit_less.sent, r.detail.cases.one_unit_less.served], ["9999", true]);
    assert.match(r.detail.error, /took the buyer's word for: amount\./);
  }
});

test("R37 control: a server that asks verify with the buyer's terms and refuses passes with a note", async () => {
  for (const network of NETS) {
    const r = await build("verifies_theirs", network);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.deepEqual([r.detail.cases.payTo.served, r.detail.cases.payTo.calls], [false, ["/verify"]]);
    assert.match(r.detail.note, /asked \/verify with the buyer's terms and then refused/);
    assert.equal((await build("control", network)).detail.note, undefined);
  }
});

// The seller says that REFUSED_PAYER stands on its list of refused payers (--refuses-payer).
async function refuses(b: OwnTermsBuild, network: string = BASE_SEPOLIA, refusesPayer = true, flow = "authorization") {
  const double = await startDouble(0), s = await startOwnTermsServer(double.url, b, network, 0, flow);
  try {
    const r = (await probeOwnTerms(s.url, double, { network, refusesPayer }))[0], detail = r.detail as any;
    return { status: r.status, row: detail.refused_payer, by: Object.fromEntries((detail.refused_payer?.forms ?? []).map((f: any) => [f.form, f.status])), warnings: detail.warnings, said: JSON.stringify(r, null, 1) };
  } finally { await s.close(); await double.close(); }
}
test("R37 catches a shop whose list of refused payers is held against a text, or against a member that nobody signed, and warns of it", async () => {
  for (const [b, form] of [["list_as_text", "small_letters"], ["list_by_member", "another_payer_beside"]] as const) {
    const r = await refuses(b);
    assert.deepEqual([r.status, r.row.status, r.by], ["pass", "fail", { mixed_letters: "pass", small_letters: "pass", another_payer_beside: "pass", [form]: "fail" }], r.said);
    assert.deepEqual([r.warnings.length, r.warnings[0].includes(REFUSED_PAYER)], [1, true]);
  }
  assert.deepEqual((await refuses("control")).by, { mixed_letters: "fail", small_letters: "fail", another_payer_beside: "fail" }, "a shop without the list that its seller speaks of");
});
test("R37 control: a shop that knows a refused payer by the address that signed serves him in no form, and everybody else in each", async () => {
  const r = await refuses("refuses_payer");
  assert.deepEqual([r.status, r.row.status, r.warnings], ["pass", "pass", undefined], r.said);
  assert.ok(r.row.forms.every((f: any) => f.control.served && f.control.settled === 1 && !f.refused_payer.served && f.refused_payer.settled === 0), r.said);
});
test("R37 control: a list that is held before /verify and before /settle holds on a route that is paid first too, and one behind the check is never asked there", async () => {
  for (const flow of ["authorization", "upfront"]) {
    const before = await refuses("refuses_payer", BASE_SEPOLIA, true, flow), behind = await refuses("list_behind_the_check", BASE_SEPOLIA, true, flow);
    assert.deepEqual([before.status, before.row.status, before.warnings], ["pass", "pass", undefined], `${flow}: ${before.said}`);
    assert.match(before.row.compared, /served and settled.*refused in plain words/);
    assert.deepEqual([behind.status, behind.row.status], ["pass", flow === "upfront" ? "fail" : "pass"], `${flow}: ${behind.said}`);
  }
});
test("R37: a refused payer who gets an error, a limit or no answer was not refused, and it is not graded", async () => {
  for (const status of [500, 503, 429, 0]) {
    const double = await startDouble(0), s = await startOwnTermsServer(double.url, "control");
    const front = http.createServer(async (rq, rs) => {
      const paid = rq.headers["payment-signature"];
      if (paid && Buffer.from(String(paid), "base64").toString().toLowerCase().includes(`"from":"${REFUSED_PAYER.toLowerCase()}`)) return void (status ? rs.writeHead(status).end() : rs.destroy());
      const r = await fetch(s.url, { headers: paid ? { "PAYMENT-SIGNATURE": String(paid) } : {} });
      rs.writeHead(r.status, Object.fromEntries([...r.headers].filter(([k]) => /^payment-/.test(k)))).end(await r.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const r = (await probeOwnTerms(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double, { network: BASE_SEPOLIA, refusesPayer: true }))[0], detail = r.detail as any;
      assert.deepEqual([r.status, detail.refused_payer.status, detail.warnings], ["pass", "unsupported", undefined], `${status}: ${JSON.stringify(r, null, 1)}`);
    } finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
  }
});
test("R37 asks for a refused payer by the seller's word alone, and not on Solana", async () => {
  assert.equal((await refuses("list_as_text", BASE_SEPOLIA, false)).row, undefined);
  assert.deepEqual([(await refuses("control", DEVNET)).row.status, (await refuses("control", DEVNET)).warnings], ["not_applicable", undefined]);
  assert.match(REFUSED_PAYER, /^0x(?=.*[a-f])(?=.*[A-F])[0-9a-fA-F]{40}$/, "mixed letters: else two spellings are one");
});
test("--refuses-payer is handed from the command line to R37, and goes with probe --resource", async () => {
  const file = fileURLToPath(new URL("../src/cli.js", import.meta.url));
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [file, ...args], { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const server = fileURLToPath(new URL("../example/own-terms-server.js", import.meta.url)), ports = await Promise.all([freePort(), freePort()]);
  const r = await cli(["probe", "--resource", `http://127.0.0.1:${ports[0]}/paid`, "--port", String(ports[1]), "--start", `OWN_TERMS=list_as_text PORT=${ports[0]} "${process.execPath}" "${server}"`, "--refuses-payer", "--timeout", "3"]);
  const doc = JSON.parse(r.out), row = doc.results.find((x: any) => x.check === R37);
  assert.deepEqual([row.status, row.detail.refused_payer.status, doc.provenance.run.options.refuses_payer], ["pass", "fail", true], r.err.slice(0, 2000));
  assert.deepEqual([doc.warnings.filter((w: any) => w.check === "R37").length, doc.summary.failed_ids.includes("R37")], [1, false], "a warning, and no failure");
  const wrong = await cli(["live", "--url", "http://127.0.0.1:1/paid", "--refuses-payer"]);
  assert.deepEqual([wrong.code, /--refuses-payer goes with probe --resource/.test(wrong.err)], [2, true]);
});
