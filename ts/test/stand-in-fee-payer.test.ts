// The fee payer of the suite's own stand-in for a payment service. Until 2.1.0 it was the System Program's address, the very
// address P5 warns of in an offer (it has no key and can sign for no fee): so every server that stood behind the stand-in, our own
// sound example among them, carried a warning that was the stand-in's doing. It is the public half of a published test key now:
// an address WITH a key, of which the warning is not true. An address without a key would only have hidden the warning.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { createHash, createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { DEVNET, DOUBLE_FEE_PAYER, DOUBLE_FEE_PAYER_SEED_SENTENCE, startDouble } from "../src/double.js";
import { checkPaymentRequired } from "../src/resource.js";
import { startHardenedServer } from "../example/hardened-server.js";

const SYSTEM_PROGRAM = "1".repeat(32);
const warned = (results: { check: string; detail?: unknown }[]) => results
  .filter((r) => ((r.detail as any)?.warnings ?? []).length > 0 || typeof (r.detail as any)?.warning === "string")
  .map((r) => r.check.split(" ")[0]);

function base58(bytes: Uint8Array): string {
  const abc = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  let n = BigInt(`0x${Buffer.from(bytes).toString("hex")}`), out = "";
  while (n > 0n) { out = abc[Number(n % 58n)] + out; n /= 58n; }
  for (const b of bytes) { if (b !== 0) break; out = "1" + out; }
  return out;
}

test("the stand-in's fee payer has a key: the address is the public half of the seed that the file publishes, and it signs", async () => {
  // the seed is the SHA-256 of the published sentence; the key is made from it by Node's own crypto, and nothing else
  const seed = createHash("sha256").update(DOUBLE_FEE_PAYER_SEED_SENTENCE).digest();
  const key = createPrivateKey({ key: Buffer.concat([Buffer.from("302e020100300506032b657004220420", "hex"), seed]), format: "der", type: "pkcs8" });
  const address = base58(createPublicKey(key).export({ format: "der", type: "spki" }).subarray(-32));
  assert.equal(DOUBLE_FEE_PAYER, address, "the constant is the address of that key, so it can never be an address without one");
  assert.equal(verify(null, Buffer.from("a fee"), createPublicKey(key), sign(null, Buffer.from("a fee"), key)), true, "it can sign");
  // and it is NOT the hash itself read as an address: that would be an address nobody has a key for
  assert.notEqual(DOUBLE_FEE_PAYER, base58(seed));
  assert.notEqual(DOUBLE_FEE_PAYER, SYSTEM_PROGRAM);
  const d = await startDouble(0);
  try {
    const supported: any = await (await fetch(`${d.url}/supported`)).json();
    assert.equal(supported.kinds.find((k: any) => k.network === DEVNET).extra.feePayer, DOUBLE_FEE_PAYER);
    assert.deepEqual(supported.signers["solana:*"], [DOUBLE_FEE_PAYER]);
  } finally { await d.close(); }
});

test("a sound server behind the stand-in carries no warning: the unpaid checks on our own example", async () => {
  const d = await startDouble(0);
  const s = await startHardenedServer(d.url, DEVNET, 0);
  try {
    const report = await checkPaymentRequired(s.url);   // the example's url is its paid route
    assert.equal(report.results.find((r) => r.check.startsWith("P5 "))?.status, "pass");
    assert.deepEqual(warned(report.results), [], JSON.stringify(report.results.map((r) => r.detail)).slice(0, 600));
    assert.equal(report.verdict, "pass");
  } finally { await s.close(); await d.close(); }
});

test("an offer that names the System Program as its fee payer is warned of as before", async () => {
  const offer = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [{ scheme: "exact", network: DEVNET,
    asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", payTo: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin", amount: "1000",
    maxTimeoutSeconds: 60, extra: { feePayer: SYSTEM_PROGRAM } }] };
  const server = http.createServer((_q, r) => {
    r.writeHead(402, { "content-type": "application/json", "payment-required": Buffer.from(JSON.stringify(offer)).toString("base64") });
    r.end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const report = await checkPaymentRequired(`http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`);
    const p5 = report.results.find((r) => r.check.startsWith("P5 "))!;
    assert.equal(p5.status, "pass");
    assert.match(String((p5.detail as any).warnings[0].warning), /System Program's address, which can sign for no fee/);
    assert.deepEqual(warned(report.results), ["P5"]);
  } finally { await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }); }
});
