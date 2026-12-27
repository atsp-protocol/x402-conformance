// R49, its two questions about payments without a proof. On loopback, behind the double: the example shop with its faults, and the shops of this repository.
import assert from "node:assert/strict";
import { test } from "node:test";
import { startFlowServer } from "../example/flow-server.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startExample } from "../example/server.js";
import { startDouble } from "../src/double.js";
import { probeLast } from "../src/route-checks.js";
import { probeShutOut } from "../src/shut-out.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
async function run(start: (double: string) => Promise<{ url: string; close(): Promise<void> }>, network = EVM) {
  const d = await startDouble(0), s = await start(d.url);
  try {
    const r: any = await probeShutOut(s.url, d, { network, timeoutMs: 5_000 });
    assert.equal(d.refusesAll, undefined, "the double is left as it was found");
    return { ...r, said: JSON.stringify(r, null, 1) };
  } finally { await s.close(); await d.close(); }
}
const gap = (fault: GapFault, network = EVM) => run((f) => startGapServer(f, fault, network), network);

test("R49 control: false payments shut nobody out of a sound shop, in both flows and on both networks", async () => {
  for (const [name, start] of [["gap-server", (f: string) => startGapServer(f, "", EVM)], ["the hardened example", (f: string) => startHardenedServer(f, EVM)],
    ["the stock example", (f: string) => startExample(f, "", 0, EVM)],
    ["a shop that settles before its handler runs", async (f: string) => { const s = await startFlowServer(f, "", EVM); return { url: `${s.base}/upfront`, close: () => s.close() }; }]] as [string, any][]) {
    const r = await run(start);
    assert.equal(r.status, "pass", `${name}: ${r.said}`);
    assert.deepEqual(r.detail.cases, { same_nonce: { the_false_one: 402, the_sound_one: 200 }, fifty_at_once: { the_false_ones: [402], the_sound_one: 200 } }, `${name}: ${r.said}`);
  }
  const solana = await gap("", SVM);
  assert.deepEqual([solana.status, Object.keys(solana.detail.cases)], ["pass", ["fifty_at_once"]], solana.said);
});
test("R49 catches a shop that writes a nonce down before anybody looked at the signature", async () => {
  const r = await gap("nonce_before_proof");
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /^a sound payment was not served after somebody else had sent its payer and its nonce with a false signature\. /);
});
test("R49 catches a shop where bad payments use up what all buyers share, and leaves a limit or an error open", async () => {
  const r = await gap("common_rate");
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /^a sound payment was not served after 50 payments with false signatures had come at once\. /);
  for (const status of [429, 503] as const) {
    const limit = await gap(`common_rate_${status}`);
    assert.equal(limit.status, "unsupported", limit.said);
    assert.match(limit.detail.reason, new RegExp(`the sound payment after: 50 at once \\(HTTP ${status}\\)\\. An error, a limit or silence refuses nothing`));
  }
});
test("R49: where the sound payment alone is not served, false ones prove nothing", async () => {
  const r = await gap("verify_only");
  assert.equal(r.status, "unsupported", r.said);
  assert.match(r.detail.reason, /R1's question/);
});
test("R49 in a run: a fault with false payments makes it fail, and what gave no word is told beside its pass", async () => {
  const said = async (fault: GapFault) => {
    const d = await startDouble(0), s = await startGapServer(d.url, fault, EVM);
    try { return (await probeLast(s.url, d, { network: EVM }, 5_000)).find((r) => r.check.startsWith("R49 ")) as any; } finally { await s.close(); await d.close(); }
  };
  const good = await said(""), bad = await said("nonce_before_proof"), limit = await said("common_rate_429");
  assert.deepEqual([good.status, good.detail.told, good.detail.after_false_payments.same_nonce.the_sound_one], ["pass", undefined, 200], JSON.stringify(good));
  assert.deepEqual([bad.status, bad.pass, bad.severity], ["fail", false, "warning"], JSON.stringify(bad));
  assert.match(bad.detail.error, /with a false signature/);
  assert.equal(limit.status, "pass", JSON.stringify(limit));
  assert.match(limit.detail.told, /^This verdict is on the malformed headers alone\. .*50 at once \(HTTP 429\)/);
});
