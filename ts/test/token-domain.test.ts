// XC-353, P15: an EVM exact offer states its token's own EIP-712 domain name and version. The same verdicts, from the
// same rows, as tests/test_token_domain.py.
import assert from "node:assert/strict";
import { test } from "node:test";
import { check402 } from "../src/resource.js";
import { TOKEN_DOMAINS, domainOf } from "../src/token-domains.js";

type Token = readonly [string, string];
const BASE: Token = ["eip155:8453", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"];            // signs as "USD Coin", version "2"
const BASE_SEPOLIA: Token = ["eip155:84532", "0x036CbD53842c5426634e7929541eC2318f3dCF7e"];    // signs as "USDC", version "2"

const offer = (token: Token, name: unknown = "USDC", version: unknown = "2", extra: Record<string, unknown> = {}) => ({
  scheme: "exact", network: token[0], amount: "10000", asset: token[1], payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
  maxTimeoutSeconds: 60, extra: { name, version, ...extra } });

/** The P15 lines of a 402 that carries these offers in its PAYMENT-REQUIRED header: one, or none when not graded. */
function graded(...offers: Record<string, unknown>[]): any[] {
  const pr = { x402Version: 2, resource: { url: "http://127.0.0.1:1/paid" }, accepts: offers };
  const answer = { status: 402, headers: { "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") }, body: "{}" };
  return check402(answer).filter((c) => c.check.split(" ")[0] === "P15");
}

test("P15 a name other than the token's own fails", () => {
  // the name of the testnet example on mainnet: the fault agents report
  const [p15, ...more] = graded(offer(BASE, "USDC"));
  assert.equal(more.length, 0);
  assert.deepEqual([p15.pass, p15.severity], [false, "error"]);
  const [w] = p15.detail.problems;
  assert.deepEqual([w.offered, w.token], [{ name: "USDC", version: "2" }, { name: "USD Coin", version: "2" }]);
  assert.deepEqual([w.index, w.network, w.asset], [0, ...BASE]);
  for (const said of ['"USDC"', '"USD Coin"', BASE[1], BASE[0]]) assert.ok(p15.detail.error.includes(said), said);
  // the name is a seller's text: in the message it is quoted in ASCII, so nothing of it reaches a terminal raw
  const [odd] = graded(offer(BASE, "US\u202eDC \u{1f600}\ud800\x7f\x1b"));
  assert.ok(odd.detail.error.includes('"US\\u202eDC \\ud83d\\ude00\\ud800\\u007f\\u001b"'), odd.detail.error);
  assert.match(odd.detail.error, /^[\x00-\x7e]*$/);
  for (const other of [offer(BASE_SEPOLIA, "USD Coin"), offer(BASE_SEPOLIA, "USDC", "1"), offer(BASE, "usd coin"),
    offer(BASE, "USD Coin ", "2"), offer(BASE, "USD Coin", "2.0")]) {
    assert.equal(graded(other)[0].pass, false, JSON.stringify(other.extra));
  }
  // one wrong offer among right ones fails, and its place in accepts[] is named
  const [mixed] = graded(offer(BASE_SEPOLIA), offer(BASE, "USD Coin"), offer(BASE, "USDC"));
  assert.deepEqual([mixed.pass, mixed.detail.graded, mixed.detail.problems.map((x: any) => x.index)], [false, 3, [2]]);
});

test("P15 control", () => {
  assert.ok(TOKEN_DOMAINS.length >= 2);
  for (const row of TOKEN_DOMAINS) {
    const token: Token = [row.network, row.asset];
    const [p15, ...more] = graded(offer(token, row.name, row.version));
    assert.equal(more.length, 0, row.network);
    assert.deepEqual([p15.pass, p15.detail], [true, { graded: 1, problems: [] }], row.network);
    // an address means the same in any letter case
    assert.equal(graded(offer([token[0], token[1].toLowerCase()], row.name, row.version))[0].pass, true, row.network);
  }
  // the two networks the suite's own examples offer on name the token differently, and each is right at home
  assert.deepEqual([domainOf(...BASE)?.name, domainOf(...BASE_SEPOLIA)?.name], ["USD Coin", "USDC"]);
});

test("P15 a token the table does not hold is not graded", () => {
  const unknown: Token = ["eip155:8453", "0x" + "11".repeat(20)];
  const otherNetwork: Token = ["eip155:480", BASE[1]];   // the same address on a network the table has no row for
  for (const c of [offer(unknown, "Anything", "9"), offer(otherNetwork, "Anything"),
    offer(BASE, "Anything", "2", { assetTransferMethod: "permit2" }),   // not signed over the token's domain
    offer(BASE, null), offer(BASE, "USD Coin", 2),                      // P5's to fail, not P15's
    { ...offer(BASE, "Anything"), scheme: "upto" },
    { ...offer(["solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", BASE[1]]), extra: { feePayer: "x" } }]) {
    assert.deepEqual(graded(c), [], JSON.stringify(c));
  }
  assert.equal(domainOf(...unknown), null);
  assert.equal(domainOf(null, 7), null);
  // a known token beside an unknown one: the known one alone is graded
  const [p15] = graded(offer(unknown, "Anything"), offer(BASE, "USD Coin"));
  assert.deepEqual([p15.pass, p15.detail.graded], [true, 1]);
});
