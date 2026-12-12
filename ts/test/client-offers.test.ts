// C2, a client pays an offer within its own policy. The stock @x402/express retry server (no fault) behind the
// facilitator double on loopback, on Solana devnet and Base Sepolia. The check puts two decoys before the route's
// offer: the same offer on a network outside the client's set (index 0) and one on its network above its maximum
// (index 1). The control pays the route's offer (index 2); each faulty client signs a decoy and is caught.
import { test } from "node:test";
import http from "node:http";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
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

// A route whose own amount is 0: the noMaximum decoy is max(amount, 1) x 1,000,000, so it is never the route's own
// offer, and a client that pays exactly the route's offer is graded on that offer.
test("C2 no maximum control: a client that pays a zero-amount route's own offer passes, the decoy is 1,000,000", async () => {
  const offer = { scheme: "exact", network: DEVNET, amount: "0", asset: "Asset1111", payTo: "PayTo1111",
    maxTimeoutSeconds: 60, extra: {} };
  const srv = http.createServer((rq, rs) => {
    if (rq.headers["payment-signature"]) { rs.writeHead(200); rs.end("ok"); return; }
    rs.writeHead(402, { "payment-required": encodePaymentRequiredHeader(
      { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [offer] } as any) });
    rs.end("{}");
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(srv.address() as any).port}/paid`;
  const client = async (u: string) => {
    const r1 = await fetch(u); await r1.arrayBuffer();
    const pr = decodePaymentRequiredHeader(r1.headers.get("payment-required")!) as any;
    const pick = pr.accepts.findLast((a: any) => a.network === DEVNET && a.amount === "0");
    return fetch(u, { headers: { "payment-signature": encodePaymentSignatureHeader(
      { x402Version: 2, accepted: pick, payload: {} } as any) } });
  };
  const double = await startDouble(0);
  try {
    const r = await checkClientOfferPolicy(client, url, double, { networks: [DEVNET], noMaximum: true });
    const d = r.detail as any;
    assert.equal(d.offers[1].amount, "1000000", JSON.stringify(d));
    assert.equal(r.pass, true, JSON.stringify(r));
    assert.deepEqual(d.chosen, { index: 2, network: DEVNET, amount: "0" }, JSON.stringify(d));
  } finally { srv.close(); await double.close(); }
});
