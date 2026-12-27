// P4 warns of a pay-to that is known to be dead: the burn address 0x...dEaD and Solana's incinerator, beside the zero addresses.
// Both are valid addresses, so nothing fails and a stock client pays; the money is gone. The same list and the same sentences as
// tests/test_dead_pay_to.py holds for the Python port; that test also holds the two lists equal and each entry's source.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { warningsOf } from "../src/index.js";
import { DEAD_PAY_TO, SPEC_EXAMPLE_PAY_TO, checkPaymentRequired } from "../src/resource.js";

const BURN = "0x000000000000000000000000000000000000dEaD", INCINERATOR = "1nc1nerator11111111111111111111111111111111";
const SPEC_EVM = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", SPEC_SOLANA = "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4";
const SOMEBODY = "0x789Df09f16803E86c01b6DF944eDB852504a1510"; // the address of the key sha256("x402-conformance: an address for tests")
const evm = (payTo: string) => ({ scheme: "exact", network: "eip155:84532", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo,
  amount: "1000", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } });
const svm = (payTo: string) => ({ scheme: "exact", network: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", payTo, amount: "1000",
  asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", maxTimeoutSeconds: 60, extra: { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } });

async function warned(accept: unknown): Promise<{ p4: string; warnings: { check: string; warning: string }[] }> {
  const offer = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [accept] };
  const server = http.createServer((_q, r) => {
    r.writeHead(402, { "content-type": "application/json", "payment-required": Buffer.from(JSON.stringify(offer)).toString("base64") });
    r.end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const report = await checkPaymentRequired(`http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`);
    return { p4: report.results.find((r) => r.check.startsWith("P4 "))!.status, warnings: warningsOf(report.results) };
  } finally { await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }); }
}

test("the list names the burn address and the incinerator, and nothing on a guess", () => {
  assert.deepEqual(DEAD_PAY_TO, { eip155: { [BURN.toLowerCase()]: "the burn address 0x...dEaD, for which nobody holds a key" },
    solana: { [INCINERATOR]: "Solana's incinerator, which burns what it is credited" } });
});

test("a pay-to that is known to be dead is warned of, and P4 passes: a warning stays a warning", async () => {
  for (const spelled of [BURN, BURN.toLowerCase()]) {
    const said = await warned(evm(spelled));
    assert.equal(said.p4, "pass");
    assert.deepEqual(said.warnings, [{ check: "P4", warning: `payTo "${spelled}" is the burn address 0x...dEaD, for which nobody holds a `
      + "key: a payment to it is lost. It is a valid address, so nothing fails and a stock client pays to it. Put your own address there" }]);
  }
  const burnt = await warned(svm(INCINERATOR));
  assert.equal(burnt.p4, "pass");
  assert.match(burnt.warnings[0].warning, /is Solana's incinerator, which burns what it is credited: a payment to it is lost/);
  assert.equal(burnt.warnings.length, 1);
});

test("every scheme that pays to the pay-to is warned of, and one we do not know is not", async () => {
  for (const scheme of ["exact", "upto", "batch-settlement"]) {
    const burnt = (await warned({ ...evm(BURN), scheme })).warnings.map((w) => w.warning).filter((w) => w.startsWith("payTo "));
    assert.equal(burnt.length, 1, scheme);
    assert.match(burnt[0], /is the burn address 0x\.\.\.dEaD/, scheme);
  }
  const own = (await warned({ ...evm(BURN), scheme: "a-scheme-of-its-own" })).warnings;
  assert.deepEqual(own.filter((w) => w.warning.startsWith("payTo ")), []);
});

test("an address of somebody is warned of by nothing, and the zero address as before", async () => {
  assert.deepEqual((await warned(evm(SOMEBODY))).warnings, []);
  assert.deepEqual((await warned(svm("9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"))).warnings, []);
  assert.match((await warned(evm("0x" + "0".repeat(40)))).warnings[0].warning, /is the zero address of eip155:84532/);
});

test("an address the specification prints as an example is warned of, in all three schemes, and P4 passes", async () => {
  assert.deepEqual(Object.entries(SPEC_EXAMPLE_PAY_TO).map(([family, listed]) => [family, Object.keys(listed)]),
    [["eip155", [SPEC_EVM.toLowerCase()]], ["solana", [SPEC_SOLANA]]]);
  const said = (to: string) => `payTo "${to}" is an address the x402 specification prints as an example: a payment to it goes to whoever `
    + "holds it, not to you. Put your own address there";
  for (const [offer, to] of [[evm(SPEC_EVM), SPEC_EVM], [evm(SPEC_EVM.toLowerCase()), SPEC_EVM.toLowerCase()], [svm(SPEC_SOLANA), SPEC_SOLANA]] as const) {
    const got = await warned(offer);
    assert.equal(got.p4, "pass");
    assert.deepEqual(got.warnings, [{ check: "P4", warning: said(to) }]);
  }
  for (const scheme of ["upto", "batch-settlement", "a-scheme-of-its-own"]) {
    const got = (await warned({ ...evm(SPEC_EVM), scheme })).warnings.map((w) => w.warning).filter((w) => w.startsWith("payTo "));
    assert.deepEqual(got, scheme === "a-scheme-of-its-own" ? [] : [said(SPEC_EVM)], scheme);
  }
  assert.match((await warned(svm("constructor"))).warnings[0].warning, /is no address on/); // a word, not a name every object has
});
