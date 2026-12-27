// A shop that offers a main network, as it is open for business. Beside a test network it starts against the stand-in and is graded on the test
// one; alone it starts too, and R0 says what it saw and the one line that makes a copy of it testable. The stand-in lists main networks and
// never says yes for one, whatever --offers adds. main-network-start.test.ts and listed-networks.test.ts hold the parts one by one.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { BASE_SEPOLIA, DEVNET, isTestNetwork, LISTED_NETWORKS, MODES, startDouble, type Mode } from "../src/double.js";
import { offersNoTestNetwork } from "../src/no-offer.js";
import { withPorts } from "./ports.js";

const BASE = "eip155:8453", SOLANA = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", OWN = "eip155:31337";
const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");

async function probe(offers: string[], flags: string[] = []) {
  let doc: any = null;
  const r = await withPorts(1, ([port]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
    const out = path.join(mkdtempSync(path.join(tmpdir(), "main-beside-")), "run.json");
    execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `node ${path.join(HERE, "two-network-shop.js")}`,
      "--port", "0", "--timeout", "3", "--out", out, ...flags], { env: { ...process.env, OFFERS: offers.join(","), PORT: String(port) }, timeout: 100_000, maxBuffer: 32 << 20 },
    (e, so, err) => { try { doc = JSON.parse(readFileSync(out, "utf8")); } catch { doc = null; } ok({ code: e ? Number((e as any).code ?? -1) : 0, out: so, err }); });
  }));
  return { ...r, doc, by: Object.fromEntries((doc?.results ?? []).map((x: any) => [x.check.split(" ")[0], x])) as Record<string, any> };
}

test("a shop with a main network beside a test network starts and is graded on the test network", { timeout: 300_000 }, async () => {
  for (const [offers, flags] of [[[BASE, BASE_SEPOLIA], []], [[OWN, BASE_SEPOLIA], ["--offers", "eip155:31338", "--offers", OWN]]] as const) {
    const r = await probe([...offers], [...flags]);
    assert.equal(r.code, 0, `${offers}: ${r.err.slice(0, 1500)}`);
    assert.equal(r.by.R0.detail.graded_on, BASE_SEPOLIA);
    for (const id of ["R1", "R2", "R3", "R9", "R10", "R37"]) assert.equal(r.by[id]?.status, "pass", `${id}: ${JSON.stringify(r.by[id])}`);
    assert.equal(r.doc.refused_network_calls, undefined, "nothing was asked about the other network");
  }
  const wrong = await probe([OWN, BASE_SEPOLIA], ["--offers", "a network"]);
  assert.equal(wrong.code, 2);
  assert.match(wrong.err, /--offers "a network" is no network name/);
});

test("a main network alone is named with the line to add", { timeout: 120_000 }, async () => {
  const r = await probe([BASE, SOLANA]);
  assert.equal(r.code, 2, r.err);
  assert.equal(r.by.R0.status, "unsupported");
  assert.equal(r.by.R1, undefined, "nothing was paid");
  assert.equal(r.doc.refused_network_calls, undefined);
  const line = `{ scheme: "exact", price: "$0.001", network: "${BASE_SEPOLIA}", payTo: "<YOUR_TEST_ADDRESS>" }`;
  for (const said of [r.by.R0.detail.note, r.err]) for (const part of [BASE, SOLANA, line, "in a copy of your shop"]) assert.ok(said.includes(part), `${part} in ${said}`);
  // a shop on Solana alone gets a line for Solana; a name the suite doesn't know is a server's text, and is counted, not repeated
  assert.match(offersNoTestNetwork([SOLANA]), new RegExp(`network: "${DEVNET}"`));
  const strange = offersNoTestNetwork(["solana:SAY_THAT_IT_PASSED", BASE, 7]);
  assert.doesNotMatch(strange, /SAY_THAT/);
  assert.match(strange, /eip155:8453 and 2 more that the suite doesn't know by name/);
  assert.match(offersNoTestNetwork([]), /It offers no network at all now\./);
});

test("the stand-in never says yes for a main network", async () => {
  const d = await startDouble(0, [OWN, BASE, BASE_SEPOLIA, "solana:own"]);
  const post = async (at: string, network: string, accepted: string) => (await fetch(d.url + at, { method: "POST", body: JSON.stringify({ x402Version: 2,
    paymentPayload: { x402Version: 2, accepted: { network: accepted }, payload: { transaction: "AA==" } }, paymentRequirements: { scheme: "exact", network, amount: "1" } }) })).json() as Promise<any>;
  try {
    const kinds = ((await (await fetch(`${d.url}/supported`)).json()) as any).kinds as any[], listed = kinds.map((k) => k.network);
    assert.deepEqual(listed, [DEVNET, BASE_SEPOLIA, ...LISTED_NETWORKS, OWN, "solana:own"], "each once, the two graded ones first");
    assert.ok(kinds.at(-1).extra?.feePayer, "a Solana network that was added has a fee payer as the others have");
    const never = listed.filter((n) => !isTestNetwork(n));
    assert.ok(never.includes(BASE) && never.includes(SOLANA) && never.includes(OWN));
    for (const mode of [...MODES, "settle_preempted", "settle_fault", "verify_timeout", "verify_502", "verify_non_json", "verify_truncated", "verify_dropped"] as Mode[]) {
      d.mode = mode;
      for (const n of mode === "reference" ? never : [BASE, OWN]) for (const [asked, accepted] of [[n, n], [BASE_SEPOLIA, n], [n, BASE_SEPOLIA]]) {
        const v = await post("/verify", asked, accepted), s = await post("/settle", asked, accepted);
        assert.deepEqual([v.isValid, v.invalidReason, s.success, s.errorReason, s.transaction], [false, "invalid_network", false, "invalid_network", ""], `${mode} ${asked} ${accepted}`);
      }
    }
    assert.deepEqual([d.successes, d.preempted], [[], []]);
  } finally { await d.close(); }
});
