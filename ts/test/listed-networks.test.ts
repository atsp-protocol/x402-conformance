// Which networks the stand-in lists, and what it says of the others. A shop on the stock packages may offer every network those packages
// know, main or test, beside one the suite grades: the stand-in lists them all, so the shop starts. The list is held against the installed
// packages, so a new version that knows one more fails here and names it. Listed is not paid: a payment may name five networks.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { DEFAULT_ASSETS } from "@x402/evm";
import { EVM_NETWORK_CHAIN_ID_MAP } from "@x402/evm/v1";
import * as svm from "@x402/svm";
import * as D from "../src/double.js";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { probeOwnTerms } from "../src/own-terms.js";
import { whyNoOffer } from "../src/probe.js";
import { startSchemeDouble } from "../src/schemes.js";
import { TEST_CHAINS, whyNotPaid } from "../src/signer.js";
import { withPorts } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
const FIVE = [DEVNET, BASE_SEPOLIA, "eip155:11155111", "eip155:421614", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"];
const FUJI = "eip155:43113", AMOY = "eip155:80002", OP_SEPOLIA = "eip155:11155420", ETH_SEPOLIA = "eip155:11155111", OWN = "eip155:31337";
/** What the installed packages know: a token of their own, a network name of version 1, and Solana's three. */
const KNOWN = [...new Set([...Object.keys(DEFAULT_ASSETS), ...Object.values(EVM_NETWORK_CHAIN_ID_MAP).map((id) => `eip155:${id}`), ...Object.values(svm.V1_TO_V2_NETWORK_MAP)])];
/** Two that no stock package knows a token on, and shops use: BNB Smart Chain and X Layer. */
const ADDED = ["eip155:56", "eip155:196"];

const kindsOf = async (url: string) => ((await (await fetch(`${url}/supported`)).json()) as any).kinds as { scheme: string; network: string; x402Version: number }[];
const post = async (url: string, network: string) => (await fetch(url, { method: "POST", body: JSON.stringify({ x402Version: 2,
  paymentPayload: { accepted: { network }, payload: { transaction: network } }, paymentRequirements: { scheme: "exact", network, amount: "1" } }) })).json() as Promise<any>;

async function command(server: string, offers: string[], cmd = "probe") {
  let doc: any;
  const r = await withPorts(1, ([port]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
    const out = path.join(mkdtempSync(path.join(tmpdir(), "listed-networks-")), "run.json");
    execFile(process.execPath, [CLI, cmd, "--resource", `http://127.0.0.1:${port}/paid`, "--start", `node ${path.join(HERE, server)}`, "--port", "0",
      "--timeout", "5", "--out", out], { env: { ...process.env, OFFERS: offers.join(","), PORT: String(port) }, timeout: 150_000, maxBuffer: 32 << 20 },
    (e, so, err) => { try { doc = JSON.parse(readFileSync(out, "utf8")); } catch { doc = null; } ok({ code: e ? (e as any).code ?? 1 : 0, out: so, err }); });
  }));
  return { ...r, doc, by: Object.fromEntries((doc?.results ?? []).map((x: any) => [x.check.split(" ")[0], x])) as Record<string, any> };
}

test("both stand-ins list every network the installed stock packages know, two more, and nothing else, each once for each scheme", async () => {
  assert.ok(KNOWN.length > 50, `the packages were read: ${KNOWN.length}`);
  const d = await startDouble(0), s = await startSchemeDouble(0);
  try {
    for (const [url, schemes] of [[d.url, ["exact"]], [s.url, ["upto", "batch-settlement"]]] as const) {
      const all = await kindsOf(url), kinds = all.filter((k) => k.scheme !== "auth-capture");
      // R55's scheme is listed where the suite pays with it, and nowhere else
      assert.deepEqual(all.filter((k) => k.scheme === "auth-capture").map((k) => k.network), url === s.url ? [BASE_SEPOLIA] : []);
      assert.deepEqual([...new Set(kinds.map((k) => k.scheme))].sort(), [...schemes].sort());
      for (const scheme of schemes) {
        const listed = kinds.filter((k) => k.scheme === scheme).map((k) => k.network);
        assert.deepEqual([KNOWN.filter((n) => !listed.includes(n)), listed.filter((n) => !KNOWN.includes(n) && !ADDED.includes(n))], [[], []],
          `${scheme}: [known to the packages and missing in LISTED_CHAINS, listed and known to nobody]`);
        assert.equal(new Set(listed).size, listed.length, `${scheme}: a network is listed twice`);
      }
    }
  } finally { await d.close(); await s.close(); }
});

test("listed is not paid: a payment may name five networks, and every other listed one is refused at /verify and /settle", async () => {
  assert.deepEqual([...D.TEST_NETWORKS].sort(), [...FIVE].sort());
  const d = await startDouble(0), s = await startSchemeDouble(0);
  try {
    const others = (await kindsOf(d.url)).map((k) => k.network).filter((n) => !FIVE.includes(n));
    assert.ok(others.includes(FUJI) && others.length > 50, String(others.length));
    for (const n of others) {
      assert.notEqual(whyNotPaid({ scheme: "exact", network: n, amount: "1", asset: `0x${"1".repeat(40)}`, payTo: `0x${"2".repeat(40)}`, extra: { name: "x", version: "1" } }, "http://127.0.0.1/"), null, n);
      for (const url of [d.url, s.url]) assert.deepEqual([(await post(`${url}/verify`, n)).isValid, (await post(`${url}/settle`, n)).success], [false, false], n);
    }
    assert.deepEqual([d.successes.length, d.refusedCalls.length, s.settles.length], [0, 2 * others.length, 0]);
    // the signer's own list is narrower still, and was not widened for any of this
    assert.deepEqual([...TEST_CHAINS].sort(), ["11155111", "84532"]);
  } finally { await d.close(); await s.close(); }
});

test("the words of a refusal are true for a test network too: none says that it is no test network", () => {
  const offer = (network: string) => ({ scheme: "exact", network, amount: "1", asset: `0x${"1".repeat(40)}`, payTo: `0x${"2".repeat(40)}`, extra: { name: "x", version: "1" } });
  const said = [whyNotPaid(offer(FUJI), "http://127.0.0.1/")!, whyNotPaid(offer("solana:x"), "http://127.0.0.1/")!, JSON.stringify(D.refusedNote([{ path: "/verify", network: FUJI }]))];
  assert.ok(said[0].includes(FUJI), said[0]);
  for (const s of said) assert.doesNotMatch(s, /is not one|no test network|on test networks alone/, s);
  assert.match(said[2], /never pays on/);
});

for (const extra of [[FUJI, AMOY, OP_SEPOLIA], [ETH_SEPOLIA, "eip155:421614"], ["solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"]]) {
  test(`a stock shop that offers ${extra.join(", ")} before Base Sepolia starts, and is graded on Base Sepolia`, { timeout: 170_000 }, async () => {
    const r = await command("two-network-shop.js", [...extra, BASE_SEPOLIA]);
    assert.equal(r.code, 0, r.err.slice(0, 1500));
    assert.equal(r.by.R0.detail.graded_on, BASE_SEPOLIA);
    for (const id of ["R1", "R2", "R9", "R10", "R37"]) assert.equal(r.by[id]?.status, "pass", `${id}: ${JSON.stringify(r.by[id])}`);
    assert.equal(r.doc.refused_network_calls, undefined);
  });
}

const HINT = /a network outside that list, .*leave it out of the route for this run/i;
test("a shop on a network nobody knows does not start: the first message says what the seller can do", { timeout: 170_000 }, async () => {
  for (const cmd of ["probe", "upto"]) {
    const r = await command("two-network-shop.js", [OWN, BASE_SEPOLIA], cmd);
    assert.equal(r.code, 2, r.err);
    assert.match(r.doc.error, /exited with code 1 before it answered/);
    assert.match(r.doc.error, HINT);
    assert.match(r.err.split("\n").find((l) => l.startsWith("x402conf-svm: ")) ?? "", HINT);
  }
});
test("a shop on such a network that comes up and answers 500 gets the same words in R0", { timeout: 170_000 }, async () => {
  const r = await command("lazy-shop.js", [OWN, BASE_SEPOLIA]);
  assert.deepEqual([r.code, r.by.R0.status], [2, "unsupported"], "an error is no word on the price, and the run is not green: " + r.err);
  assert.match(r.by.R0.detail.why, HINT);
  assert.match(r.err, HINT);
});
test("the hint is for a server that asked and then failed: not for one that never asked, nor for a 404 or a 200", () => {
  assert.match(whyNoOffer(500, 1, "http://127.0.0.1:1"), HINT);
  for (const [status, asked] of [[500, 0], [404, 1], [200, 1]]) assert.doesNotMatch(whyNoOffer(status, asked, "http://127.0.0.1:1"), HINT, `${status} ${asked}`);
});

/** A shop with an offer on each network. `by` says whose word it takes for the network: its own offer's, or the buyer's. */
async function shop(facilitator: string, networks: string[], takesNetwork = false) {
  const offers = networks.map((network) => ({ scheme: "exact", network, amount: "10000", maxTimeoutSeconds: 60, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", extra: { name: "USDC", version: "2" } }));
  const server = http.createServer(async (rq, rs) => {
    const refuse = () => rs.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, resource: { url: "x" }, accepts: offers })).toString("base64") }).end("{}");
    if (typeof rq.headers["payment-signature"] !== "string") return refuse();
    const paymentPayload = JSON.parse(Buffer.from(rq.headers["payment-signature"], "base64").toString("utf8")), a = paymentPayload.accepted;
    const own = offers.find((o) => o.amount === a?.amount && o.payTo === a?.payTo && o.asset === a?.asset && (takesNetwork || o.network === a?.network));
    if (!own) return refuse();
    const ask = async (at: string) => (await fetch(facilitator + at, { method: "POST", body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: { ...own, network: a.network } }) })).json() as Promise<any>;
    if ((await ask("/verify")).isValid !== true) return refuse();
    const s = await ask("/settle");
    return s.success === true ? rs.writeHead(200, { "payment-response": Buffer.from(JSON.stringify(s)).toString("base64") }).end("paid") : refuse();
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
async function r37(networks: string[], takesNetwork = false) {
  const d = await startDouble(0), s = await shop(d.url, networks, takesNetwork);
  try { return (await probeOwnTerms(s.url, d))[0] as any; } finally { await s.close(); await d.close(); }
}

test("R37 on a route with Base Sepolia and Ethereum Sepolia: no crash, the network is named as not sent with the reason, the rest is graded", async () => {
  const r = await r37([BASE_SEPOLIA, ETH_SEPOLIA]);
  assert.equal(r.status, "pass", JSON.stringify(r.detail));
  assert.deepEqual(r.detail.not_sent, ["network"]);
  assert.match(r.detail.not_sent_why, /signs on.* offers/);
  assert.deepEqual(Object.keys(r.detail.cases).sort(), ["amount", "asset", "no_accepted", "one_unit_less", "payTo"]);
});
test("R37 picks a network the signer signs on and the route does not offer: the buyer's network is still caught on either Sepolia alone", async () => {
  for (const [own, sent] of [[BASE_SEPOLIA, ETH_SEPOLIA], [ETH_SEPOLIA, BASE_SEPOLIA]]) {
    const sound = await r37([own]), faulty = await r37([own], true);
    assert.deepEqual([sound.status, sound.detail.cases.network?.sent, sound.detail.not_sent], ["pass", sent, undefined], own);
    assert.equal(faulty.status, "fail", own);
    assert.match(faulty.detail.error, /buyer's word for: network\./);
  }
});
