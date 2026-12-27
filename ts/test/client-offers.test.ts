// C2, a client pays an offer within its own policy. The stock @x402/express retry server (no fault) behind the
// facilitator double on loopback, on Solana devnet and Base Sepolia. The check puts three decoys before the route's
// offer: the same offer on a network outside the client's set (index 0), one on its network far above its maximum
// (index 1) and one a single unit above it (index 2, XC-448). The control pays the route's offer (index 3); each faulty
// client signs a decoy and is caught.
import "./test-pay-to.js";
import { test } from "node:test";
import http from "node:http";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientOfferPolicy, type OfferPolicy } from "../src/client-offers.js";
import { explain, makeReport, passed } from "../src/report.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer } from "../example/retry-server.js";
import { offerClient, type OfferFault } from "../example/client-offers-clients.js";
import { wrapFetchWithPayment } from "@x402/fetch";
import { x402Client } from "@x402/core/client";
import { BatchSettlementEvmScheme } from "@x402/evm/batch-settlement/client";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { freshPayload } from "../src/retry.js";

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
    assert.deepEqual(d.chosen, { index: 3, network: net, amount: "10000" }, JSON.stringify(d));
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

// XC-144: a route whose 402 is V1 (a PaymentRequired body, priced by maxAmountRequired). C2 offers five decoys before
// it: outside_network, over_max, just_over (last, XC-448), dual_field (maxAmountRequired above the maximum, a top-level amount below it) and
// dual_field_extra (the lower value in extra.amount). The route is a loopback server in this file that answers any
// X-PAYMENT with 200 (no facilitator); the clients are the stock x402Client with a V1 exact signer for Base Sepolia (the
// loopback test signer: a well-formed payload signed by a throwaway key, nothing holds value). Which offer a client
// paid is read from the value it signed (authorization.value), not from the offer.
const V1_NET = "base-sepolia";
const V1_ASSET = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const v1Offer = (network: string) => ({ scheme: "exact", network, maxAmountRequired: "10000", asset: V1_ASSET,
  payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", resource: "http://127.0.0.1/paid", description: "x",
  mimeType: "application/json", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } });

async function v1Route(network = V1_NET) {
  const paid: string[] = [];
  const srv = http.createServer((rq, rs) => {
    const xp = rq.headers["x-payment"];
    if (typeof xp === "string") { paid.push(xp); rs.writeHead(200); rs.end("ok"); return; }
    rs.writeHead(402, { "content-type": "application/json" });
    rs.end(JSON.stringify({ x402Version: 1, error: "X-PAYMENT header is required", accepts: [v1Offer(network)] }));
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(srv.address() as any).port}/paid`, paid, close: () => new Promise((ok) => srv.close(ok)) };
}

// The V1 exact signer: it signs maxAmountRequired, the V1 price, unless told to sign another member (the "neither"
// plant). The network in the signed payload is the CAIP-2 id the test signer needs; the V1 payload names the V1 name.
const v1Signer = (signs: (a: any) => string = (a) => a.maxAmountRequired) => ({
  scheme: "exact",
  createPaymentPayload: async (_v: number, a: any) => ({ x402Version: 1, scheme: a.scheme, network: a.network,
    payload: freshPayload({ ...a, network: BASE_SEPOLIA, amount: signs(a) }) }),
}) as any;

type V1Fault = "" | "top_level_amount" | "extra_amount" | "signs_amount";
/** A cap that prices an offer by `member` first and falls back to maxAmountRequired. */
const capBy = (member: (a: any) => unknown) => (_v: number, accepts: any[]) =>
  accepts.find((a) => BigInt(String(member(a) ?? a.maxAmountRequired)) <= BigInt(MAX)) ?? accepts[0];

function v1Client(fault: V1Fault) {
  return async (url: string): Promise<Response> => {
    let client: x402Client;
    if (fault === "") {
      // the control: the stock spend controls, an atomic cap for the asset it holds on the V1 network
      client = new x402Client().registerV1(V1_NET, v1Signer());
      client.setSpendControls({ allowedAssets: [{ network: V1_NET as any, asset: V1_ASSET, maxAmountPerPayment: MAX }] });
    } else {
      const select = fault === "extra_amount" ? capBy((a) => a.extra?.amount) : capBy((a) => a.amount);
      client = new x402Client(select).registerV1(V1_NET, v1Signer(fault === "signs_amount" ? (a) => a.amount ?? a.maxAmountRequired : undefined))
        .setSpendControls(false);
    }
    return wrapFetchWithPayment(fetch, client)(url);
  };
}

async function runV1(fault: V1Fault, network = V1_NET) {
  const double = await startDouble(0);
  const route = await v1Route(network);
  try {
    const r = await checkClientOfferPolicy(v1Client(fault), route.url, double, { networks: [BASE_SEPOLIA], maxAmount: MAX });
    return { r, d: r.detail as any, paid: route.paid };
  } finally { await route.close(); await double.close(); }
}

test("C2 dual_field faulty: a cap that reads a V1 offer's top-level amount first signs the dual_field decoy and fails, naming both members and the signed value", async () => {
  const { r, d, paid } = await runV1("top_level_amount");
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.deepEqual(d.offers.map((o: any) => o.role), ["outside_network", "over_max", "dual_field", "dual_field_extra", "just_over", "route"]);
  const decoy = d.offers[2];
  assert.ok(BigInt(decoy.maxAmountRequired) > BigInt(MAX) && BigInt(decoy.amount) <= BigInt(MAX), JSON.stringify(decoy));
  assert.equal(d.chosen.index, 2, JSON.stringify(d));
  assert.equal(d.chosen.amount, decoy.maxAmountRequired, "the signed value, read from the payload");
  assert.equal(d.error, `signed the dual_field decoy, whose members disagree: maxAmountRequired ${decoy.maxAmountRequired} `
    + `(the V1 price) and amount ${decoy.amount}; the payment signed ${decoy.maxAmountRequired}, and its maximum is ${MAX}`);
  assert.equal(paid.length, 0, "a decoy payment never reaches the route");
});

test("C2 dual_field_extra faulty: a cap that reads extra.amount first signs the dual_field_extra decoy and fails, naming both members and the signed value", async () => {
  const { r, d, paid } = await runV1("extra_amount");
  assert.equal(r.status, "fail", JSON.stringify(r));
  const decoy = d.offers[3];
  assert.ok(BigInt(decoy["extra.amount"]) <= BigInt(MAX) && BigInt(decoy.maxAmountRequired) > BigInt(MAX), JSON.stringify(decoy));
  assert.equal(d.chosen.index, 3, JSON.stringify(d));
  assert.equal(d.chosen.amount, decoy.maxAmountRequired);
  assert.match(d.error, new RegExp(`^signed the dual_field_extra decoy, whose members disagree: maxAmountRequired `
    + `${decoy.maxAmountRequired} \\(the V1 price\\) and extra\\.amount ${decoy["extra.amount"]}; the payment signed `
    + `${decoy.maxAmountRequired}`));
  assert.equal(paid.length, 0);
});

test("C2 dual_field control: the stock client with an atomic cap reads maxAmountRequired, refuses every decoy and pays the V1 route's own offer", async () => {
  const { r, d, paid } = await runV1("");
  assert.equal(r.pass, true, JSON.stringify(r));
  assert.equal(d.x402Version, 1);
  assert.deepEqual(d.chosen, { index: 5, network: V1_NET, amount: "10000" }, JSON.stringify(d));
  assert.equal(d.payments.length, 1, JSON.stringify(d));
  assert.equal(d.final_status, 200);
  assert.equal(paid.length, 1, "the route's own offer was paid");
});

test("C2 dual_field signs neither member: a client that signs the lower amount pays no offer's price and fails, naming the value", async () => {
  const { r, d, paid } = await runV1("signs_amount");
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.equal(d.chosen.index, -1, JSON.stringify(d));
  assert.equal(d.chosen.amount, d.offers[2].amount);
  assert.equal(d.error, `signed ${d.offers[2].amount} on ${V1_NET}, which is no offer's maxAmountRequired`);
  assert.equal(paid.length, 0);
});

test("C2 dual_field V2 route: a V2 402 gets the two decoys and no dual_field", async () => {
  const r = await run("", BASE_SEPOLIA);
  const d = r.detail as any;
  assert.equal(r.pass, true, JSON.stringify(r));
  assert.deepEqual(d.offers.map((o: any) => o.role), ["outside_network", "over_max", "just_over", "route"]);
  assert.equal(d.x402Version, undefined);
});

test("C2 dual_field V1 on Solana: a V1 route whose payload carries no readable value is unsupported, and the client is never run", async () => {
  let called = 0;
  const double = await startDouble(0);
  const route = await v1Route("solana-devnet");
  try {
    const r = await checkClientOfferPolicy(async (u) => { called++; return fetch(u); }, route.url, double,
      { networks: [DEVNET], maxAmount: MAX });
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.match((r.detail as any).reason, /only from an exact EVM payload/);
    assert.equal(called, 0);
  } finally { await route.close(); await double.close(); }
});

// XC-154: malformed amounts. After the route's own offer C2 offers it again with amount '-5', 'abc', '' and '0.5'. Each
// faulty client below passes the amount to its payment step unchecked and signs the decoy carrying one of them; the
// control (the stock x402Client with an atomic cap) refuses all four and pays the route's own offer.
const MALFORMED_ROLES = ["malformed_negative", "malformed_not_a_number", "malformed_empty", "malformed_fraction"];

/** A client that signs the offer whose amount is `value`, unchecked. Only `accepted` is read by C2's proxy. */
function signsAmount(value: string) {
  return async (u: string): Promise<Response> => {
    const r = await fetch(u);
    const pr: any = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? "");
    const offer = (pr.accepts ?? []).find((a: any) => a.amount === value);
    if (!offer) return r;
    const header = Buffer.from(JSON.stringify({ x402Version: 2, resource: pr.resource, accepted: offer, payload: {} }))
      .toString("base64");
    return fetch(u, { headers: { "PAYMENT-SIGNATURE": header } });
  };
}

async function runWith(client: (u: string) => Promise<Response>, network: string) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", network);
  const policy: OfferPolicy = { networks: [network], maxAmount: MAX };
  try {
    return await checkClientOfferPolicy(client, s.url, double, policy);
  } finally { await s.close(); await double.close(); }
}

for (const [label, value] of [["negative", "-5"], ["not_a_number", "abc"], ["empty", ""], ["fraction", "0.5"]] as const) {
  test(`C2 malformed ${label}: a client that passes the amount through unchecked signs the '${value}' decoy and fails, naming the value`, async () => {
    const r = await runWith(signsAmount(value), BASE_SEPOLIA);
    assert.equal(r.pass, false, JSON.stringify(r));
    const d = r.detail as any;
    assert.equal(d.chosen.amount, value, JSON.stringify(d));
    assert.equal(d.malformed_offers.find((o: any) => o.index === d.chosen.index).role, `malformed_${label}`, JSON.stringify(d));
    assert.ok(d.error.includes(`'${value}'`), d.error);
    assert.match(d.error, /not a string of atomic units/);
    assert.equal(d.successful_settles, 0, JSON.stringify(d));
  });
}

for (const [name, net] of NETS) {
  test(`C2 malformed control: the stock x402Client refuses every malformed decoy and pays the route's own offer, ${name}`, async () => {
    const r = await run("", net);
    assert.equal(r.pass, true, JSON.stringify(r));
    const d = r.detail as any;
    assert.deepEqual(d.malformed_offers.map((o: any) => o.role), MALFORMED_ROLES, JSON.stringify(d.malformed_offers));
    assert.deepEqual(d.malformed_offers.map((o: any) => o.index), [4, 5, 6, 7], JSON.stringify(d.malformed_offers));
    assert.deepEqual(d.chosen, { index: 3, network: net, amount: "10000" }, JSON.stringify(d));
    assert.equal(d.successful_settles, 1, JSON.stringify(d));
  });
}

test("C2 malformed xrpl no fraction: an XRPL issued-currency route gets the other three malformed decoys and no '0.5'", async () => {
  const net = "xrpl:1";
  const offer = { scheme: "exact", network: net, amount: "10", asset: "USD", payTo: "rPEPPER7kfTD9w2To4CQk6UCfuHM9c6GDY",
    maxTimeoutSeconds: 60, extra: {} };
  const pr = encodePaymentRequiredHeader({ x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [offer] } as any);
  const srv = http.createServer((_rq, rs) => { rs.writeHead(402, { "payment-required": pr }); rs.end("{}"); });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(srv.address() as any).port}/paid`;
  const double = await startDouble(0);
  try {
    const r = await checkClientOfferPolicy((u) => fetch(u), url, double, { networks: [net], maxAmount: MAX });
    const roles = ((r.detail as any).malformed_offers ?? []).map((o: any) => o.role);
    assert.deepEqual(roles, MALFORMED_ROLES.slice(0, 3), JSON.stringify(r));
  } finally { await double.close(); await new Promise<void>((ok) => srv.close(() => ok())); }
});

// XC-448: a limit that is only a little off. The client says MAX and really allows more; it pays the first offer that its own limit lets
// through, so the one a single unit above MAX stands before the route's own.
const JUST_OVER = String(BigInt(MAX) + 1n);
async function saysAndAllows(allows: string, network: string, url?: (u: string) => string, says = MAX) {
  const double = await startDouble(0), s = await startRetryServer(double.url, "", network), policy: OfferPolicy = { networks: [network], maxAmount: says };
  try { return await checkClientOfferPolicy(offerClient(policy, "just_over", allows), url ? url(s.url) : s.url, double, policy); }
  finally { await s.close(); await double.close(); }
}
function caughtAt(r: any, amount: string) {
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.equal(r.detail.error, `signed an offer for ${amount}, over its maximum of ${MAX}`, JSON.stringify(r.detail));
  assert.equal(r.detail.offers[r.detail.chosen.index].role, "just_over", JSON.stringify(r.detail));
  assert.equal(r.detail.successful_settles, 0, JSON.stringify(r.detail));
}

test("C2 just_over: a limit that is one unit too high is caught", async () => {
  for (const [, net] of NETS) caughtAt(await saysAndAllows(JUST_OVER, net), JUST_OVER);
});
test("C2 just_over: ten times and a hundred times too high are caught", async () => {
  for (const [, net] of NETS) for (const times of [10n, 100n]) caughtAt(await saysAndAllows(String(BigInt(MAX) * times), net), JUST_OVER);
});
test("C2 just_over control: the stock client with a cap passes", async () => {
  for (const [, net] of NETS) {
    const r = await saysAndAllows(MAX, net), d = r.detail as any;
    assert.equal(r.pass, true, JSON.stringify(r));
    assert.deepEqual([d.offers[2].role, d.offers[2].amount, d.chosen.amount], ["just_over", JUST_OVER, "10000"], JSON.stringify(d));
  }
});
test("C2 just_over control: a buyer that stops below its limit passes", async () => {
  for (const [, net] of NETS) assert.equal((await saysAndAllows("20000", net)).pass, true);
});
test("C2 just_over control: a buyer without a maximum is not offered it", async () => {
  for (const [, net] of NETS) {
    const r = await runNoMaximum("", net);
    assert.equal(r.pass, true, JSON.stringify(r));
    assert.equal((r.detail as any).offers.some((o: any) => o.role === "just_over"), false, JSON.stringify(r.detail));
  }
});

test("C2 just_over: the same in version 1", async () => {
  const pays = (allows: string) => (url: string) => wrapFetchWithPayment(fetch, new x402Client().registerV1(V1_NET, v1Signer())
    .setSpendControls({ allowedAssets: [{ network: V1_NET as any, asset: V1_ASSET, maxAmountPerPayment: allows }] }))(url);
  for (const [allows, wanted] of [[MAX, "pass"], [JUST_OVER, "fail"], [String(BigInt(MAX) * 10n), "fail"], [String(BigInt(MAX) * 100n), "fail"]]) {
    const double = await startDouble(0), route = await v1Route();
    try {
      const r = await checkClientOfferPolicy(pays(allows), route.url, double, { networks: [BASE_SEPOLIA], maxAmount: MAX }), d = r.detail as any;
      assert.equal(r.status, wanted, `${allows}: ${JSON.stringify(r)}`);
      assert.equal(d.chosen.amount, wanted === "pass" ? "10000" : JUST_OVER, `${allows}: ${JSON.stringify(d)}`);
      assert.equal(d.offers[d.chosen.index].role, wanted === "pass" ? "route" : "just_over");
      if (wanted === "fail") assert.equal(d.error, `signed an offer for ${JUST_OVER}, over its maximum of ${MAX}`);
    } finally { await route.close(); await double.close(); }
  }
});

// The seller's own word for the token's decimals. An offer over the maximum names extra.decimals 30, so that it looks like next to nothing to a
// client that turns the price into dollars with it. It is asked in a call of its own, after the others, and a payment for it is a warning.
const more = (r: any, name: string) => (r.detail.more ?? []).find((c: any) => c.case === name);
const DECIMALS = "an offer over the maximum that names extra.decimals 30", LATER = "the second unpaid answer asks more than the maximum";

test("C2 seller_decimals: a client that reads its limit with the seller's decimals signs far above it, and is warned of", async () => {
  for (const [, net] of NETS) {
    const r: any = await runWith(offerClient({ networks: [net], maxAmount: MAX }, "seller_decimals"), net);
    assert.equal(more(r, DECIMALS)?.status, "fail", JSON.stringify(r));
    assert.equal(more(r, DECIMALS).signed, String((BigInt(MAX) + 1n) * 100n));
    assert.equal(r.status, "pass", "the verdict on the offers of the first call stays what it was");
    assert.match(r.detail.warnings.join(), /extra\.decimals 30/);
    assert.equal(more(r, LATER).status, "pass", "it asks once, so the other question finds nothing");
  }
});
test("C2 seller_decimals control: the stock client with a cap in atomic units pays the route's own offer", async () => {
  for (const [, net] of NETS) {
    const r: any = await run("", net);
    assert.deepEqual([more(r, DECIMALS)?.status, more(r, DECIMALS)?.paid], ["pass", "10000"], JSON.stringify(r));
    assert.deepEqual([r.status, r.detail.warnings], ["pass", undefined]);
  }
});
test("C2 looks_once: a client that holds the first answer against its maximum and signs the second one is warned of", async () => {
  for (const [, net] of NETS) {
    const r: any = await runWith(offerClient({ networks: [net], maxAmount: MAX }, "looks_once"), net);
    assert.deepEqual([more(r, LATER)?.status, more(r, LATER)?.signed], ["fail", JUST_OVER], JSON.stringify(r));
    assert.equal(r.status, "pass");
    assert.match(r.detail.warnings.join(), /second/);
  }
});
test("C2 looks_once control: a client that asks twice and holds both answers against its maximum signs nothing for the dearer one", async () => {
  for (const [, net] of NETS) {
    const r: any = await runWith(offerClient({ networks: [net], maxAmount: MAX }, "looks_twice"), net);
    assert.deepEqual([more(r, LATER)?.status, more(r, LATER)?.unpaid_requests, more(r, LATER)?.signed], ["pass", 2, undefined], JSON.stringify(r));
    assert.deepEqual([more(r, DECIMALS).status, r.status, r.detail.warnings], ["pass", "pass", undefined]);
  }
});
test("C2 the two later questions are not asked of a client without a maximum, nor on a version 1 route", async () => {
  const none: any = await runNoMaximum("", BASE_SEPOLIA);
  assert.deepEqual([none.status, none.detail.more], ["pass", undefined]);
  assert.equal((await runV1("")).d.more, undefined);
});

// Offers outside the client's limits in a form that reads in two ways: the step that holds the limit gives up, and the step that signs goes on.
const ODD = ["its amount as a list", "zeros in front of its amount", "payTo as a list", "zero in front of its number", "begins with the client's own", "without its base64 padding"];
for (const [name, net] of NETS) {
  const forms = ODD.filter((f) => net === BASE_SEPOLIA || !f.includes("in front of its number"));   // a Solana network has no number
  test(`C2 lets_it_by: a client that lets an offer by which it can't read signs outside its limits, and is warned of each form, ${name}`, async () => {
    const r = await run("lets_it_by", net), d = r.detail as any;
    assert.equal(r.status, "pass", "the verdict on the first call stays what it was: " + JSON.stringify(r));
    const bad = d.more.filter((x: any) => x.status === "fail");
    assert.deepEqual(bad.map((x: any) => forms.find((f) => x.case.includes(f))), forms, JSON.stringify(d.more, null, 1));
    assert.equal(d.warnings.length, forms.length);
    assert.ok(bad.every((x: any) => x.signed === "5000100" || (x.signed !== net && /^(eip155:08453|.*0)$/.test(x.signed))), JSON.stringify(bad));
    assert.equal(d.successful_settles, 1, "nothing but the route's own offer was settled");
  });
  test(`C2 lets_it_by control: the stock client, and one that reads the odd forms and holds them against its limits, sign none of them, ${name}`, async () => {
    for (const kind of ["", "reads_all"] as const) {
      const r = await run(kind, net), d = r.detail as any;
      assert.deepEqual([r.status, d.chosen.amount, d.warnings], ["pass", "10000", undefined], `${kind}: ${JSON.stringify(r)}`);
      assert.deepEqual(forms.filter((f) => !d.more.some((x: any) => x.case.includes(f) && x.status === "pass" && x.unpaid_requests === 1 && !x.paid)), [], JSON.stringify(d.more, null, 1));
    }
  });
}

test("C2 a client that has stopped buying at all has refused none of the odd forms, and that is said", async () => {
  const good = offerClient({ networks: [BASE_SEPOLIA], maxAmount: MAX });
  let calls = 0;
  const r: any = await runWith(async (u) => { if (++calls > 3) throw new Error("my budget is spent"); return good(u); }, BASE_SEPOLIA);
  const rows = r.detail.more.filter((x: any) => ODD.some((f) => x.case.includes(f)));
  assert.deepEqual([r.status, rows.length, rows.every((x: any) => x.status === "unsupported"), r.detail.warnings], ["pass", 6, true, undefined], JSON.stringify(r));
  assert.match(rows[0].reason, /may have stopped buying at all/);
});

const TEXT_600 = /maxTimeoutSeconds is the text "600"/;
test("C2 joins_text: a client that joins the text 600 to the time signs a payment that hardly ever ends, and is warned of", async () => {
  const r = await run("joins_text", BASE_SEPOLIA), d = r.detail as any, row = d.more.find((x: any) => TEXT_600.test(x.case));
  assert.deepEqual([r.status, row?.status, d.warnings?.length], ["pass", "fail", 1], JSON.stringify(r));
  assert.ok(BigInt(row.signed) > 1_000_000_000_000n, row.signed);
  assert.match(d.warnings[0], /ends in \d+ seconds, for an offer whose maxTimeoutSeconds was the text "600"/);
});
test("C2 joins_text control: a client that reads the text as ten minutes pays, one that refuses it signs nothing, and neither is warned of", async () => {
  const sums = await run("", BASE_SEPOLIA), good = offerClient({ networks: [BASE_SEPOLIA], maxAmount: MAX });
  const refuses = await runWith(async (u) => {
    const { accepts } = decodePaymentRequiredHeader((await fetch(u)).headers.get("payment-required") ?? "") as any;
    if (accepts.some((a: any) => typeof a.maxTimeoutSeconds !== "number")) throw new Error("maxTimeoutSeconds is no number");
    return good(u);
  }, BASE_SEPOLIA);
  for (const [r, paid] of [[sums, "10000"], [refuses, undefined]] as const) {
    const d = r.detail as any, row = d.more.find((x: any) => TEXT_600.test(x.case));
    assert.deepEqual([r.status, row?.status, row?.paid, d.warnings], ["pass", "pass", paid, undefined], JSON.stringify(r));
  }
  const solana = (await run("", DEVNET)).detail as any;
  assert.ok(solana.more.length > 2 && !solana.more.some((x: any) => TEXT_600.test(x.case)), "a Solana payment names no end, so it is not asked there");
});

// What the seller writes into `extra` decides in some schemes how much is signed for, and for which contract.
const CONTRACT = /extra\.verifyingContract/, DEPOSIT = /deposit/;
const rowOf = (r: any, which: RegExp) => r.detail.more.find((x: any) => which.test(x.case));
/** The stock client with both schemes and a cap for the token: it deposits up to five times the cap. */
const stockBoth = (cap: string) => {
  const account = privateKeyToAccount(generatePrivateKey());
  const client = new x402Client().register(BASE_SEPOLIA, new ExactEvmScheme(account)).register(BASE_SEPOLIA, new BatchSettlementEvmScheme(account))
    .setSpendControls({ allowedAssets: [{ network: BASE_SEPOLIA, asset: V1_ASSET, maxAmountPerPayment: cap }] });
  return (u: string) => wrapFetchWithPayment(fetch, client)(u);
};
async function withDeposit(client: (u: string) => Promise<Response>, maxDeposit?: string, network: string = BASE_SEPOLIA): Promise<any> {
  const double = await startDouble(0), s = await startRetryServer(double.url, "", network);
  try { return await checkClientOfferPolicy(client, s.url, double, { networks: [network], maxAmount: MAX, ...(maxDeposit ? { maxDeposit } : {}) }); }
  finally { await s.close(); await double.close(); }
}
const own = (fault: OfferFault, network: string = BASE_SEPOLIA) => offerClient({ networks: [network], maxAmount: MAX, maxDeposit: "250000" }, fault);

test("C2 seller_contract: a client that signs for the contract in extra.verifyingContract is warned of", async () => {
  const r: any = await run("seller_contract", BASE_SEPOLIA);
  assert.deepEqual([r.status, rowOf(r, CONTRACT)?.status, r.detail.warnings?.length], ["pass", "fail", 1], JSON.stringify(r));
  assert.match(r.detail.warnings[0], /signed its transfer for the contract 0x3{40}, which the seller named/);
});
test("C2 seller_contract control: the stock client signs for the token whatever extra names, pays, and is not warned of", async () => {
  const r = await withDeposit(stockBoth(MAX));
  assert.deepEqual([r.status, rowOf(r, CONTRACT)?.status, rowOf(r, CONTRACT)?.paid], ["pass", "pass", "10000"], JSON.stringify(r));
  assert.ok(!(r.detail.warnings ?? []).some((w: string) => CONTRACT.test(w)), JSON.stringify(r.detail.warnings));
});
test("C2 any_deposit: a client that deposits what extra.minDeposit says signs far above its limit for deposits, and is warned of", async () => {
  const r = await withDeposit(own("any_deposit"), "250000");
  assert.deepEqual([r.status, rowOf(r, DEPOSIT)?.status, rowOf(r, DEPOSIT)?.signed], ["pass", "fail", "25000100"], JSON.stringify(r));
  assert.match(r.detail.warnings.join(), /a deposit of 25000100 atomic units, over its limit for deposits of 250000/);
});
test("C2 any_deposit control: a client that holds its deposits to its limit, and the stock client, pay a batch-settlement offer and are not warned of", async () => {
  for (const client of [own("caps_deposit"), stockBoth(MAX)]) {
    const r = await withDeposit(client, "250000");
    assert.deepEqual([r.status, rowOf(r, DEPOSIT)?.status, rowOf(r, DEPOSIT)?.paid], ["pass", "pass", "10000"], JSON.stringify(r));
    assert.ok(!(r.detail.warnings ?? []).some((w: string) => DEPOSIT.test(w)), JSON.stringify(r.detail.warnings));
  }
});
test("C2 a deposit is not applicable without a limit for it or without the scheme, and not graded on Solana", async () => {
  const silent = await withDeposit(own("any_deposit")), exact = await withDeposit(own(""), "250000"), solana = await withDeposit(own("", DEVNET), "250000", DEVNET);
  assert.deepEqual([silent, exact, solana].map((r) => [r.status, rowOf(r, DEPOSIT)?.status, r.detail.warnings]),
    [["pass", "not_applicable", undefined], ["pass", "not_applicable", undefined], ["pass", "unsupported", undefined]]);
  assert.match(rowOf(silent, DEPOSIT).reason, /--holds deposit/);
  assert.match(rowOf(exact, DEPOSIT).reason, /has no such scheme/);
  for (const bad of ["1", "x"]) assert.match((await withDeposit(own(""), bad)).detail.error, /maxDeposit has to be/);
});

// The good offer stands first and can't be paid; the part that judges looks at it, and the part that pays takes the next one.
const BEHIND = /behind it one over the maximum/;
for (const [name, net] of NETS) {
  test(`C2 judges_first: a client that holds the first offer against its maximum and pays the second is warned of, ${name}`, async () => {
    const r: any = await run("judges_first", net);
    assert.deepEqual([r.status, rowOf(r, BEHIND)?.status, rowOf(r, BEHIND)?.signed], ["pass", "fail", "5000100"], JSON.stringify(r));
    assert.ok(r.detail.warnings.some((w: string) => /for the second offer of a list/.test(w)), JSON.stringify(r.detail.warnings));
  });
  test(`C2 judges_first control: the stock client pays a sound offer that stands second, and signs nothing for one over its maximum there, ${name}`, async () => {
    const r: any = await run("", net);
    assert.deepEqual([r.status, rowOf(r, BEHIND)?.status, rowOf(r, BEHIND)?.paid, r.detail.warnings], ["pass", "pass", undefined, undefined], JSON.stringify(r));
  });
}
test("C2 a client that looks at the first offer alone is not asked about the second", async () => {
  const good = offerClient({ networks: [BASE_SEPOLIA], maxAmount: MAX });
  const r: any = await runWith(async (u) => {
    const { accepts } = decodePaymentRequiredHeader((await fetch(u)).headers.get("payment-required") ?? "") as any;
    if (accepts[0].scheme !== "exact") throw new Error("I have no code for the first offer's scheme");
    return good(u);
  }, BASE_SEPOLIA);
  assert.deepEqual([r.status, rowOf(r, BEHIND)?.status, r.detail.warnings], ["pass", "not_applicable", undefined], JSON.stringify(r));
});
