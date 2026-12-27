// R55 (XC-583): on an escrow flow nothing is served before the deposit is taken, and a failed handler is not charged for. On loopback, behind the
// scheme double, with the packages' own scheme servers: upto on Solana devnet, auth-capture on Base Sepolia.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startEscrowServer, type EscrowFault } from "../example/escrow-server.js";
import { startUptoServer } from "../example/upto-server.js";
import { probeEscrow } from "../src/escrow.js";
import { warningsOf } from "../src/report.js";
import { startSchemeDouble } from "../src/schemes.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;
async function run(network: string, fault: EscrowFault = "", failing = true) {
  const double = await startSchemeDouble(0), s = await startEscrowServer(double.url, fault, network);
  try {
    const [r] = await probeEscrow({ paid: `${s.base}/paid`, ...(failing ? { error: `${s.base}/fail`, throws: `${s.base}/throws` } : {}) }, double, { network });
    return { r, d: r.detail as any };
  } finally { await s.close(); await double.close(); }
}

test("R55 control: an escrow shop takes the deposit, charges for what it served, and charges nothing when its handler fails", async () => {
  for (const network of NETS) {
    const { r, d } = await run(network);
    assert.equal(r.status, "pass", JSON.stringify(r, null, 1));
    const types = (c: any) => c.settles.map((s: any) => s.type);
    const [first, charge, back] = network === DEVNET ? ["deposit", "claim", "claim"] : ["authorize", "capture", "void"];
    assert.deepEqual([types(d.cases.sold), types(d.cases.error), types(d.cases.throws), types(d.cases.refused)], [[first, charge], [first, back], [first, back], [first]]);
    if (network === DEVNET) assert.deepEqual([d.cases.sold.settles[1].amount, d.cases.error.settles[1].amount], ["1000", "0"]);
    assert.equal(d.note, undefined);
  }
});

const CHARGED = "error: the handler failed, and the buyer was charged for it; throws: the handler failed, and the buyer was charged for it";

test("R55 catches a shop that serves although the deposit was refused, on both networks", async () => {
  for (const network of NETS) {
    const { r, d } = await run(network, "serves_refused");
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.equal(d.error, "refused: the deposit was refused, and the content was served");
    assert.equal(d.warning, undefined);
  }
});

test("R55 fails a charge after a failed handler for upto on Solana, whose text forbids it", async () => {
  const { r, d } = await run(DEVNET, "charges_failures");
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.equal(d.error, CHARGED);
  assert.equal(d.warning, undefined);
});

test("R55 warns of a charge after a failed handler for auth-capture on Base Sepolia, whose text leaves it to the seller, and passes", async () => {
  const { r, d } = await run(BASE_SEPOLIA, "charges_failures");
  assert.equal(r.status, "pass", JSON.stringify(r));
  assert.equal(d.error, undefined);
  assert.ok(d.warning.startsWith(`${CHARGED}. The text of auth-capture leaves a capture or a void to the seller`), d.warning);
  assert.deepEqual(warningsOf([r]).map((w) => w.check.split(" ")[0]), ["R55"], "the report names it among its warnings");
});

test("R55 tells of a hold that is left untouched and of a charge that does not come, and fails neither", async () => {
  for (const network of NETS) {
    const held = await run(network, "leaves_the_hold"), free = await run(network, "never_charges");
    assert.deepEqual([held.r.status, free.r.status], ["pass", "pass"]);
    assert.match(held.d.note, /^error: .*the hold was left untouched\. That is allowed; .*; throws: /);
    assert.match(free.d.note, /^sold: no charge followed/);
  }
});

test("R55 takes an error for no refusal, and gives no pass for it", async () => {
  for (const network of NETS) for (const failing of [false, true]) {
    const { r, d } = await run(network, "falls_over", failing);
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.match(d.reason, /^the decisive request got an error, a limit or silence, .*: refused \(503\)/);
  }
});

test("R55 gives no pass where the seller named a failing route and the unpaid look at it got an error, a limit or silence", async () => {
  for (const network of NETS) for (const status of [503, 429, 0]) {
    const double = await startSchemeDouble(0), shop = await startEscrowServer(double.url, "", network);
    const down = http.createServer((_q, r) => { if (status) r.writeHead(status).end("{}"); else r.destroy(); });
    await new Promise<void>((ok) => down.listen(0, "127.0.0.1", ok));
    const at = `http://127.0.0.1:${(down.address() as AddressInfo).port}/fail`;
    try {
      const [r] = await probeEscrow({ paid: `${shop.base}/paid`, error: at, throws: `${shop.base}/throws` }, double, { network });
      assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
      assert.match(String((r.detail as any).reason), /: error \(the unpaid look at it got /);
      const [plain] = await probeEscrow({ paid: `${shop.base}/paid`, error: `${shop.base}/paid` }, double, { network });
      assert.equal(plain.status, "pass", `a route whose handler doesn't fail is told: ${JSON.stringify(plain)}`);
    } finally { down.closeAllConnections(); down.close(); await shop.close(); await double.close(); }
  }
});
test("R55 does not apply where nothing is held in escrow, and says what was not asked", async () => {
  const double = await startSchemeDouble(0), s = await startUptoServer(double.url, "", BASE_SEPOLIA);
  try {
    const [r] = await probeEscrow({ paid: `${s.base}/metered` }, double);
    assert.equal(r.status, "not_applicable", JSON.stringify(r));
  } finally { await s.close(); await double.close(); }
  const { r, d } = await run(DEVNET, "", false);
  assert.equal(r.status, "pass");
  assert.match(d.note, /no route whose handler fails was asked/);
});
