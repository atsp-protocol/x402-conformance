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
import { wrapFetchWithPayment } from "@x402/fetch";
import { x402Client } from "@x402/core/client";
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

// XC-144: a route whose 402 is V1 (a PaymentRequired body, priced by maxAmountRequired). C2 offers four decoys before
// it: outside_network, over_max, dual_field (maxAmountRequired above the maximum, a top-level amount below it) and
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
  assert.deepEqual(d.offers.map((o: any) => o.role), ["outside_network", "over_max", "dual_field", "dual_field_extra", "route"]);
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
  assert.deepEqual(d.chosen, { index: 4, network: V1_NET, amount: "10000" }, JSON.stringify(d));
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
  assert.deepEqual(d.offers.map((o: any) => o.role), ["outside_network", "over_max", "route"]);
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
    assert.deepEqual(d.malformed_offers.map((o: any) => o.index), [3, 4, 5, 6], JSON.stringify(d.malformed_offers));
    assert.deepEqual(d.chosen, { index: 2, network: net, amount: "10000" }, JSON.stringify(d));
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
