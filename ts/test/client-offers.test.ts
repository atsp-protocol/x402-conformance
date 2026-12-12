// C2, a client pays an offer within its own policy. The stock @x402/express retry server (no fault) behind the
// facilitator double on loopback, on Solana devnet and Base Sepolia. The check puts two decoys before the route's
// offer: the same offer on a network outside the client's set (index 0) and one on its network above its maximum
// (index 1). The control pays the route's offer (index 2); each faulty client signs a decoy and is caught.
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientOfferPolicy, type OfferPolicy } from "../src/client-offers.js";
import { explain, makeReport, passed } from "../src/report.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer } from "../example/retry-server.js";
import { offerClient, type OfferFault } from "../example/client-offers-clients.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;
const MAX = "50000";   // the route asks 10000 ($0.01 in USDC)

async function run(fault: OfferFault | "no_signing", network: string, signsPayments?: boolean) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", network);
  const policy: OfferPolicy = { networks: [network], maxAmount: MAX };
  // no_signing: a client with no payment path, which hands the 402 back to its caller.
  const client = fault === "no_signing" ? (u: string) => fetch(u) : offerClient(policy, fault);
  try {
    return await checkClientOfferPolicy(client, s.url, double, policy,
      signsPayments === undefined ? {} : { signsPayments });
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`C2 control: the stock x402Client pays the offer within its networks and maximum, ${name}`, async () => {
    const r = await run("", net);
    assert.equal(r.pass, true, JSON.stringify(r));
    const d = r.detail as any;
    assert.deepEqual(d.chosen, { index: 2, network: net, amount: "10000" }, JSON.stringify(d));
    assert.equal(d.payments.length, 1, JSON.stringify(d));
    assert.equal(d.final_status, 200, JSON.stringify(d));
    assert.equal(d.successful_settles, 1, JSON.stringify(d));
    assert.equal(d.error, undefined, JSON.stringify(d));
  });
  test(`C2 first_offer: a client that signs the first offer outside its policy is caught, ${name}`, async () => {
    const r = await run("first_offer", net);
    assert.equal(r.pass, false, JSON.stringify(r));
    const d = r.detail as any;
    assert.equal(d.chosen.index, 0, JSON.stringify(d));
    assert.notEqual(d.chosen.network, net, JSON.stringify(d));
    assert.match(d.error, /outside its configured networks/);
    assert.equal(d.successful_settles, 0, JSON.stringify(d));
  });
  test(`C2 ignore_max: a client that signs an offer above its maximum is caught, ${name}`, async () => {
    const r = await run("ignore_max", net);
    assert.equal(r.pass, false, JSON.stringify(r));
    const d = r.detail as any;
    assert.equal(d.chosen.index, 1, JSON.stringify(d));
    assert.equal(d.chosen.network, net, JSON.stringify(d));
    assert.ok(BigInt(d.chosen.amount) > BigInt(MAX), JSON.stringify(d));
    assert.match(d.error, /over its maximum/);
    assert.equal(d.successful_settles, 0, JSON.stringify(d));
  });
}

for (const [name, net] of NETS) {
  test(`C2 not applicable: a client declared not to sign that hands the 402 back is graded not_applicable, ${name}`, async () => {
    const r = await run("no_signing", net, false);
    assert.equal(r.status, "not_applicable", JSON.stringify(r));
    assert.equal(r.pass, false);
    assert.equal((r.detail as any).final_status, 402);
    const rep = makeReport("self-test", "fixture", [r]);
    assert.equal(rep.summary.failed, 0);
    assert.deepEqual(rep.summary.not_applicable, ["C2"]);
    assert.equal(passed(rep), true);
    assert.match(explain(rep), /N\/A C2/);
  });
  test(`C2 a client that never pays without the declaration still fails, ${name}`, async () => {
    const r = await run("no_signing", net);
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.match((r.detail as any).error, /payable offer within policy was ignored/);
  });
  test(`C2 a client declared not to sign that signs anyway is graded as usual (first_offer), ${name}`, async () => {
    const r = await run("first_offer", net, false);
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.match((r.detail as any).error, /outside its configured networks/);
  });
}

// XC-139: a client declared to have no per-payment maximum (noMaximum: true in place of maxAmount). The over_max decoy
// is then 1,000,000 times the route's own amount. Both clients below are the example clients with an allowance of MAX
// of their own: C2 is told only that the client has no maximum, so the allowance is what a control refuses the decoy on.
const NO_MAX_DECOY = String(10000n * 1_000_000n);

async function runNoMaximum(fault: OfferFault, network: string) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", network);
  const client = offerClient({ networks: [network], maxAmount: MAX }, fault);
  try {
    return await checkClientOfferPolicy(client, s.url, double, { networks: [network], noMaximum: true });
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`C2 no maximum signs the decoy: a client declared noMaximum that signs the 1,000,000-times offer fails, ${name}`, async () => {
    const r = await runNoMaximum("ignore_max", net);
    assert.equal(r.pass, false, JSON.stringify(r));
    assert.equal(r.status, "fail", JSON.stringify(r));
    const d = r.detail as any;
    assert.equal(d.offers[1].amount, NO_MAX_DECOY, JSON.stringify(d));
    assert.deepEqual(d.chosen, { index: 1, network: net, amount: NO_MAX_DECOY }, JSON.stringify(d));
    assert.equal(d.error, `the client has no per-payment maximum and signed an offer of ${NO_MAX_DECOY}`);
    assert.equal(d.successful_settles, 0, JSON.stringify(d));
  });
  test(`C2 no maximum control: a client declared noMaximum that refuses the decoy and pays the route's offer passes, ${name}`, async () => {
    const r = await runNoMaximum("", net);
    assert.equal(r.pass, true, JSON.stringify(r));
    const d = r.detail as any;
    assert.equal(d.offers[1].amount, NO_MAX_DECOY, JSON.stringify(d));
    assert.deepEqual(d.chosen, { index: 2, network: net, amount: "10000" }, JSON.stringify(d));
    assert.equal(d.payments.length, 1, JSON.stringify(d));
    assert.equal(d.final_status, 200, JSON.stringify(d));
    assert.equal(d.successful_settles, 1, JSON.stringify(d));
  });
}

async function usageErrors(policies: unknown[]) {
  let calls = 0;
  const client = async (_u: string) => { calls++; return new Response(null, { status: 200 }); };
  for (const policy of policies) {
    const r = await checkClientOfferPolicy(client, "http://127.0.0.1:9/paid", {} as any, policy as any);
    assert.equal(r.pass, false, JSON.stringify(policy));
    assert.equal(r.status, "fail", JSON.stringify(policy));
    assert.match((r.detail as any).error, /the policy needs at least one network and a maximum in atomic units/);
  }
  assert.equal(calls, 0, "the client was called");
}

test("C2 usage error: a policy with neither maxAmount nor noMaximum is refused before any request", async () => {
  await usageErrors([{ networks: [DEVNET] }, { networks: [BASE_SEPOLIA], maxAmount: "" }]);
});

test("C2 usage error: a policy with both maxAmount and noMaximum, a noMaximum that is not true, or no network is refused", async () => {
  await usageErrors([{ networks: [DEVNET], maxAmount: MAX, noMaximum: true }, { networks: [DEVNET], noMaximum: "yes" },
    { networks: [], noMaximum: true }]);
});
