// The example servers are paid at the reader's own address, or at a fresh one whose key is kept for him (example/pay-to.ts). They were paid
// at the address the x402 specification prints, and at Solana addresses nobody holds: whoever copied one sold for somebody else.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, readdirSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { ed25519 } from "@noble/curves/ed25519";
import { getAddressDecoder } from "@solana/kit";
import { privateKeyToAddress } from "viem/accounts";
import { startDouble } from "../src/index.js";
import { probeCrash, SpawnedServer } from "../src/crash.js";
import { answered, offers402 } from "./answered.js";
import { TEST_PAY_TO } from "./test-pay-to.js";
import { freePort } from "./ports.js";

const EVM = "eip155:84532", SOLANA = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const HELPER = new URL("../example/pay-to.js", import.meta.url).href;
const folder = () => mkdtempSync(join(tmpdir(), "x402c-pay-to-"));
const without = (extra: Record<string, string>): NodeJS.ProcessEnv => {
  const { PAY_TO_EVM: _e, PAY_TO_SOLANA: _s, X402_FACILITATOR_URL: _f, ...env } = process.env;
  return { ...env, ...extra };
};

/** Asks for the address twice, as an example that starts two servers does, in a process of its own. */
function start(network: string, env: Record<string, string>): { address: string; said: string } {
  const r = spawnSync(process.execPath, ["--input-type=module", "-e",
    `const { payToFor } = await import(${JSON.stringify(HELPER)}); console.log(payToFor(${JSON.stringify(network)})); console.log(payToFor(${JSON.stringify(network)}));`],
  { encoding: "utf8", env: without(env) });
  assert.equal(r.status, 0, r.stderr);
  const [address, again] = r.stdout.trim().split("\n");
  assert.equal(again, address, "one address for all the servers of a process");
  return { address, said: r.stderr };
}

/** The address of the kept key, by other code than the example's. */
function addressOf(network: string, kept: string): string {
  if (network === EVM) return privateKeyToAddress(kept as `0x${string}`);
  const all = Uint8Array.from(JSON.parse(kept));
  assert.equal(all.length, 64);
  assert.deepEqual(all.slice(32), ed25519.getPublicKey(all.slice(0, 32)));
  return getAddressDecoder().decode(all.slice(32));
}

for (const [network, name] of [[EVM, "PAY_TO_EVM"], [SOLANA, "PAY_TO_SOLANA"]] as const) {
  test(`${name}: your own address is taken, and nothing is made or said`, () => {
    const dir = folder(), { address, said } = start(network, { TMPDIR: dir, [name]: TEST_PAY_TO[name] });
    assert.deepEqual([address, said, readdirSync(dir)], [TEST_PAY_TO[name], "", []]);
  });

  test(`${name}: without one, a fresh address whose key is kept for you alone and is not printed`, () => {
    const dir = folder(), { address, said } = start(network, { TMPDIR: dir, [name]: "" });
    const [file, ...more] = readdirSync(dir), path = join(dir, file), kept = readFileSync(path, "utf8");
    assert.deepEqual(more, []);
    assert.equal(statSync(path).mode & 0o777, 0o600);
    assert.equal(addressOf(network, kept), address);
    assert.equal(said, `pay-to: ${address}, a new address made for this run. Its key is in ${path}. To be paid at your own address, set ${name}=<your address>.\n`);
    assert.ok(!said.includes(kept));
    assert.notEqual(start(network, { TMPDIR: dir }).address, address, "the next run has another");
  });

  test(`${name}: a shop that starts again in the same run keeps its address, and takes up no file that others can read`, () => {
    const dir = folder(), run = { TMPDIR: dir, X402_FACILITATOR_URL: "http://127.0.0.1:4402" };
    const first = start(network, run), second = start(network, run);
    assert.equal(second.address, first.address);
    assert.match(second.said, /the address this run was started with before\. Its key is in /);
    assert.equal(readdirSync(dir).length, 1);
    chmodSync(join(dir, readdirSync(dir)[0]), 0o644);
    assert.notEqual(start(network, run).address, first.address);
    assert.notEqual(start(network, { ...run, X402_FACILITATOR_URL: "http://127.0.0.1:4403" }).address, first.address);
  });
}

test("R14 passes on the crash server that was given no address: a payment signed before the restart still names it", async () => {
  const double = await startDouble(0), port = await freePort(), url = `http://127.0.0.1:${port}/paid`, dir = folder();
  const server = fileURLToPath(new URL("../example/crash-server.js", import.meta.url));
  const srv = new SpawnedServer(`node ${server}`, without({ TMPDIR: dir, X402_FACILITATOR_URL: double.url, PORT: String(port),
    CRASH_STORE: join(dir, "store.json"), EXAMPLE_NETWORK: EVM }), "ignore");
  srv.start();
  try {
    await answered(url, { ready: offers402 });
    const [r14] = await probeCrash(url, double, srv, { deadlineMs: 5_000, upMs: 20_000 });
    assert.equal(r14.status, "pass", JSON.stringify(r14));
    assert.equal(readdirSync(dir).filter((f) => f.startsWith("x402-pay-to-")).length, 1, "one key for the whole run");
  } finally { srv.stop(); await double.close(); }
});

test("the batch example names an authorizer whose key the reader holds: the pay-to address, on both networks", async () => {
  const { startBatchServer } = await import("../example/batch-server.js"), { startSchemeDouble } = await import("../src/schemes.js"), { decodePaymentRequiredHeader } = await import("@x402/core/http");
  for (const network of [EVM, SOLANA]) {
    const double = await startSchemeDouble(0), s = await startBatchServer(double.url, "", network);
    try {
      const offer: any = decodePaymentRequiredHeader((await fetch(`${s.base}/api`)).headers.get("payment-required")!).accepts[0];
      assert.equal(offer.extra.receiverAuthorizer, offer.payTo, "nobody could sign a claim for another address");
    } finally { await s.close(); await double.close(); }
  }
});
test("workers that start at the same moment behind one service read one whole key, and leave no second file", async () => {
  const dir = folder(), env = without({ TMPDIR: dir, X402_FACILITATOR_URL: "http://127.0.0.1:1" });
  const said = await Promise.all(Array.from({ length: 12 }, () => new Promise<string>((ok) => {
    const p = spawn(process.execPath, ["--input-type=module", "-e", `const { payToFor } = await import(${JSON.stringify(HELPER)}); console.log(payToFor(${JSON.stringify(EVM)}));`], { env });
    let out = ""; p.stdout.on("data", (d) => { out += d; }); p.on("close", (code) => ok(`${code} ${out.trim()}`));
  })));
  assert.equal(new Set(said).size, 1, said.join(" | "));
  assert.match(said[0], /^0 0x[0-9a-fA-F]{40}$/);
  assert.equal(readdirSync(dir).filter((f) => f.startsWith("x402-pay-to-")).length, 1);
});
test("every test and program of ours that starts an example gives it an address", () => {
  const here = fileURLToPath(new URL("../../test/", import.meta.url));
  const starts = readdirSync(here).filter((f) => f.endsWith(".ts") && f !== "pay-to.test.ts"
    && /example\/[a-z-]*server\.js|(start-example|post-start|not-offered-start)\.js/.test(readFileSync(join(here, f), "utf8")));
  assert.ok(starts.length > 60, String(starts.length));
  assert.deepEqual(starts.filter((f) => !/^import (\{ TEST_PAY_TO \} from )?"\.\/test-pay-to\.js";$/m.test(readFileSync(join(here, f), "utf8"))), []);
});
