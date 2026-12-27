// XC-157: the paid probes sign a real EIP-3009 TransferWithAuthorization over the offer's EIP-712 domain with a
// throwaway key made once per run; an offer with no domain is not paid; a payment the server refused before any
// facilitator call is not graded. Everything runs on loopback against sellers defined here and the facilitator double.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader,
  encodePaymentSignatureHeader } from "@x402/core/http";
import { encodeAbiParameters, hashTypedData, keccak256, recoverTypedDataAddress } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { addressOf, channelIdOf, domainOf, NO_DOMAIN, REFUSED, RUN_ADDRESS, signDigest, signedDeposit, signedVoucher, transferDigest, unrecoverableForm } from "../src/signer.js";
import * as L from "../src/index.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
const USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const offer = (amount = "10000", extra: Record<string, unknown> | null = { name: "USDC", version: "2" }) =>
  ({ scheme: "exact", network: BASE_SEPOLIA, payTo: PAY_TO, amount, asset: USDC, maxTimeoutSeconds: 60,
    ...(extra ? { extra } : {}) });
const TYPES = { TransferWithAuthorization: [
  { name: "from", type: "address" }, { name: "to", type: "address" }, { name: "value", type: "uint256" },
  { name: "validAfter", type: "uint256" }, { name: "validBefore", type: "uint256" }, { name: "nonce", type: "bytes32" }] } as const;

/** The signer an EIP-3009 payload recovers to under the offer's domain, by viem (not by our own code). */
async function recovered(acc: any, payload: any): Promise<string> {
  const a = payload.authorization;
  return (await recoverTypedDataAddress({
    domain: { name: acc.extra.name, version: acc.extra.version, chainId: Number(String(acc.network).split(":")[1]),
      verifyingContract: acc.asset },
    types: TYPES, primaryType: "TransferWithAuthorization",
    message: { from: a.from, to: a.to, value: BigInt(a.value), validAfter: BigInt(a.validAfter),
      validBefore: BigInt(a.validBefore), nonce: a.nonce },
    signature: payload.signature })).toLowerCase();
}

type Mode = "take" | "verify-sig" | "refuse" | "serve-free";
/** A seller of one paid route. take: verifies and settles with the facilitator, then serves. verify-sig: as take, but
 * first checks the EIP-3009 signature itself and refuses a bad one before any facilitator call. refuse: refuses every
 * payment before any facilitator call. serve-free: serves any payment without asking a facilitator. */
async function startSeller(facilitatorUrl: string, mode: Mode, acc: any, extensions?: Record<string, unknown>) {
  const payments: any[] = [];
  const server = http.createServer(async (rq, rs) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const send = (code: number, headers: Record<string, string>, body: unknown) => {
      rs.writeHead(code, { "content-type": "application/json", ...headers });
      rs.end(rq.method === "HEAD" ? undefined : JSON.stringify(body));
    };
    try { for await (const _ of rq) { /* drain */ } } catch { return; }
    const pr = encodePaymentRequiredHeader({ x402Version: 2, accepts: [acc], ...(extensions ? { extensions } : {}),
      resource: { url: url.toString(), description: "a paid route", mimeType: "application/json" } } as any);
    const header = rq.headers["payment-signature"];
    if (typeof header !== "string") return send(402, { "payment-required": pr }, { error: "payment required" });
    let p: any;
    try { p = decodePaymentSignatureHeader(header); } catch { return send(400, { "payment-required": pr }, { error: "malformed" }); }
    payments.push(p);
    if (rq.method === "HEAD") return send(405, { allow: "GET" }, {});
    if (mode === "refuse") return send(402, { "payment-required": pr }, { error: "payment refused" });
    if (mode === "serve-free") return send(200, {}, { content: "paid content" });
    if (mode === "verify-sig") {
      let who = "";
      try { who = await recovered(acc, p.payload); } catch { who = ""; }
      if (who !== String(p.payload?.authorization?.from ?? "").toLowerCase()) {
        return send(402, { "payment-required": pr }, { error: "invalid_exact_evm_payload_signature" });
      }
    }
    const body = JSON.stringify({ x402Version: 2, paymentPayload: p, paymentRequirements: acc });
    const call = (path: string) => fetch(`${facilitatorUrl}${path}`, { method: "POST", body,
      headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(3000) }).then((r) => r.json()).catch(() => null);
    const v: any = await call("/verify");
    if (!v?.isValid) return send(402, { "payment-required": pr }, { error: "invalid" });
    const s: any = await call("/settle");
    if (!s?.success) return send(402, { "payment-required": pr }, { error: s?.errorReason ?? "settle failed" });
    return send(200, { "payment-response": encodePaymentResponseHeader(s) }, { content: "paid content" });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { url: `${base}/paid`, payments,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

const PI = { "payment-identifier": { info: { required: false }, schema: { type: "object" } } };
/** Every exported paid probe that pays an HTTP route, run against `u` (and `dear`, a dearer route, for R11). */
function paidRuns(u: string, dear: string) {
  return {
    probe: (d: any) => L.probe(u, d, { network: BASE_SEPOLIA, deadlineMs: 4000 }),
    probeRetry: (d: any) => L.probeRetry(u, d, { network: BASE_SEPOLIA, clientTimeoutMs: 200, settleDelayMs: 300 } as any),
    probeHead: (d: any) => L.probeHead(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeParallel: (d: any) => L.probeParallel(u, d, { network: BASE_SEPOLIA, parallel: 2 }),
    probeReplicas: (d: any) => L.probeReplicas(u, u, d, { network: BASE_SEPOLIA }),
    probePending: (d: any) => L.probePending(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000, retries: 1 }),
    probeCacheLeak: (d: any) => L.probeCacheLeak(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeAbort: (d: any) => L.probeAbort(u, d, { network: BASE_SEPOLIA, settleStartMs: 1500 } as any),
    probeDelivery: (d: any) => L.probeDelivery({ error: u }, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeLeavesEarly: (d: any) => L.probeLeavesEarly(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000, goodsFrom: 0 }),
    probeToldPlainly: (d: any) => L.probeToldPlainly(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeOwnTerms: (d: any) => L.probeOwnTerms(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeRefusedOrder: (d: any) => L.probeRefusedOrder(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeAgainElsewhere: (d: any) => L.probeAgainElsewhere(u, d, { network: BASE_SEPOLIA, timeoutMs: 4000, laterMs: 100 }),
    probeStatus: (d: any) => L.probeStatus({ paid: { url: u, status: 200 } } as any, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeBinding: (d: any) => L.probeBinding({ cheap: u, expensive: dear }, d, BASE_SEPOLIA),
    probeVerifyFaults: (d: any) => L.probeVerifyFaults(u, d, { network: BASE_SEPOLIA, timeoutMs: 600 }),
    probeIdenticalPayment: (d: any) => L.probeIdenticalPayment(u, d, { network: BASE_SEPOLIA, timeoutMs: 2000 }),
    probeSettlementResponse: (d: any) => L.probeSettlementResponse(u, d, { network: BASE_SEPOLIA, timeoutMs: 2000 }),
    probeBrowserClient: (d: any) => L.probeBrowserClient(u, d, { network: BASE_SEPOLIA, timeoutMs: 2000 }),
  } as Record<string, (d: any) => Promise<any[]>>;
}
/** Exported probes and checks that pay nothing over HTTP with an EIP-3009 payload here, and why. */
const NOT_PAID_HERE: Record<string, string> = {
  probeUnpaidHead: "sends no payment (an unpaid HEAD)",
  probeMalformedHeader: "sends malformed payment headers by design, never a payment",
  probeUnpaidExecution: "sends no payment: one unpaid GET, and needs the server's execution counter",
  probeBodyBinding: "needs a route priced by request body; its payments run in body-binding.test.ts, signed by the same signedExactPayload call as probe's",
  probeItemBinding: "needs two items of one route; its payments run in seller-told.test.ts, signed by the same freshPayload call as probe's",
  probeRefusedPaymentOrders: "needs the address of a seller's orders; its payments run in seller-told.test.ts, signed by the same freshPayload call as probe's",
  probeRefusedEffects: "needs an address that counts a seller's effects; its payments run in refused-effects.test.ts, signed by the same freshPayload call as probe's",
  probeEmptyAnswer: "needs a tool's arguments without an answer; its payments run in seller-told.test.ts, signed by the same freshPayload call as X2's",
  probeWalletTool: "sends no payment: the wallet under test pays a seller of the suite's own",
  probeChainProof: "needs a stand-in for the chain; its payments run in chain-proof.test.ts, signed by the same freshPayload call as probe's",
  probeBlockDepth: "needs a stand-in for the chain; its payments run in block-depth.test.ts, signed by the same freshPayload call as probe's",
  probeAfterSale: "sends, by design, payments a stranger could write, whose signature is missing or made up; its two purchases run in after-sale.test.ts, signed by the same freshPayload call as probe's",
  probeBehind: "sends the payment header twice, by design, beside one sound payment to each side; its payments run in behind.test.ts, signed by the same freshPayload call as probe's",
  probeRepeatedHeader: "sends malformed payment headers beside its two payments, by design; those are signed by the same freshPayload call as probe's",
  probeStillSells: "sends malformed payment headers between its two payments, by design; those are signed by the same freshPayload call as probe's",
  probeDuplicateHeaders: "sends duplicate header lines, one a valid payment; its signatures run in duplicate-headers.test.ts, signed by the same signedExactPayload call as probe's",
  checkPaymentRequired: "reads the unpaid 402 only", checkDiscovery: "reads discovery documents only",
  checkA2aMirrorsHttp: "reads unpaid answers only", checkMcpPaymentRequired: "reads the unpaid tool result only",
  checkMcpSeller: "reads the unpaid tool result only", checkMcpOffer: "grades an object passed in",
  checkId: "a helper, sends nothing",
  checkClientHandles402: "a client check: the client under test pays, not the probe",
  checkClientOfferPolicy: "a client check: the client under test pays, not the probe",
  checkClientKeepsV2: "a client check: the client under test pays, not the probe",
  checkClientRejectsPaymentRequiredContent: "a client check: the client under test pays, not the probe",
  checkClientRetry: "a client check: the client under test pays, not the probe",
  checkClientReportsPrice: "a client check: the client under test only reports a 402's price; nothing is paid",
  checkClientRedirect: "a client check: the client under test pays, not the probe",
  checkClientHeaderEncoding: "a client check: the client under test pays, not the probe",
  checkClientEchoesExtensions: "a client check: the client under test pays, not the probe",
  checkClientLostAnswer: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientKeepsTerms: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientUnknownScheme: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientAbsurdPrice: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientTinyPrice: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientOddChallenges: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientKeepsTotal: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientKeepsOrigin: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientCancelled: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientReportsReceipt: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientSignIn: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientSecondAddress: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientTrust: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientFlows: "a client check: the client under test pays, and nothing is verified or settled",
  checkMcpBuyer: "a client check: the client under test pays, and nothing is verified or settled",
  checkClientResumes: "a client check: the command under test pays, and the check signs nothing",
  checkClientEndedOnArrival: "a client check: the command under test pays, and the check signs nothing",
  checkClientStopsPaying: "a client check: the client under test pays, and the check passes no payment on",
  probeSiwx: "pays from its own sign-in-with-x wallet: run in its own case below",
  probePreempt: "Permit2 (out of XC-157's scope)", probeUpto: "the upto scheme (out of XC-157's scope)",
  probeEscrow: "the schemes that hold money in escrow (out of XC-157's scope)",
  probeBatch: "batch settlement (out of XC-157's scope)",
  probeFlows: "pays only on a route that declares an upfront or escrow flow: run in its own case below",
  probeMcpTransport: "pays through an MCP session: run in its own case below",
  probeMcpAfterSale: "pays through an MCP session, and a stranger sends that same payment again; it runs in mcp-after-sale.test.ts, signed by the same freshPayload call as probe's",
  probeMcpOwnTerms: "pays through an MCP session, on other terms than the tool's by design; its payments run in mcp-own-terms.test.ts, signed by the same freshPayload call as R37's",
  probeCrash: "restarts the server through the caller's control: its payloadFor is the same signedExactPayload call as probe's",
  probeSettleFault: "needs the server's fault hook (R25): its payments run in settle-fault.test.ts, signed by the same signedExactPayload call as probe's",
};

test("signer: a signature-checking seller takes a probe payment to the facilitator and refuses the old random signature", async () => {
  const d = await startDouble(0);
  const s = await startSeller(d.url, "verify-sig", offer());
  try {
    const rs = await L.probe(s.url, d, { network: BASE_SEPOLIA, deadlineMs: 4000 });
    const r1 = rs.find((r) => r.check.startsWith("R1 "));
    assert.equal(r1?.status, "pass", JSON.stringify(rs.slice(0, 3), null, 1));
    assert.ok(d.calls.some((c) => c.path === "/verify") && d.calls.some((c) => c.path === "/settle"));
    // The red case, kept as a fixture: the payload every probe sent before XC-157 (a random 65-byte signature).
    const now = Math.floor(Date.now() / 1000);
    const old = { signature: "0x" + randomBytes(65).toString("hex"), authorization: { from: "0x" + "ab".repeat(20),
      to: PAY_TO, value: "10000", validAfter: String(now - 60), validBefore: String(now + 60),
      nonce: "0x" + randomBytes(32).toString("hex") } };
    const before = d.calls.length;
    const r = await fetch(s.url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2,
      resource: { url: s.url, description: "x", mimeType: "application/json" }, accepted: offer(), payload: old } as any) } });
    assert.equal(r.status, 402);
    assert.match(await r.text(), /invalid_exact_evm_payload_signature/);
    assert.equal(d.calls.length, before, "the old payload never reached the facilitator");
  } finally { await s.close(); await d.close(); }
});

test("signer: recovers to the throwaway address, every payment of every exported paid probe (enumerated)", async () => {
  const names = Object.keys(L).filter((n) => (/^(probe|check)[A-Z]/.test(n) || n === "probe")
    && typeof (L as any)[n] === "function").sort();
  const d = await startDouble(0);
  const cheap = await startSeller(d.url, "take", offer("10000"), PI);
  const dear = await startSeller(d.url, "take", offer("20000"), PI);
  const flows = await startSeller(d.url, "take", offer("10000", { name: "USDC", version: "2", paymentFlow: "upfront" }));
  const runs = paidRuns(cheap.url, dear.url);
  const missing = names.filter((n) => !(n in runs) && !(n in NOT_PAID_HERE));
  try {
    // Inside the try, so a red enumeration still closes the double and the sellers and the file exits.
    assert.deepEqual(missing, [], "an exported probe with no run and no reason");
    const sent: Record<string, number> = {};
    const ownPayer = new Set<any>();   // XC-424: R27 pays each fault from a throwaway address of its own
    const secondBuyer = new Set<any>();
    for (const [n, run] of Object.entries(runs)) {
      const before = cheap.payments.length + dear.payments.length;
      await run(d);
      sent[n] = cheap.payments.length + dear.payments.length - before;
      if (n === "probeAgainElsewhere") {   // R41's second buyer: one other address, for two payments
        const others = cheap.payments.slice(-sent[n]).filter((p) => String(p.payload.authorization.from).toLowerCase() !== RUN_ADDRESS);
        assert.deepEqual([others.length, new Set(others.map((p) => p.payload.authorization.from)).size], [2, 1], "R41: two payments of one second buyer");
        for (const p of others) secondBuyer.add(p);
      }
      if (n === "probeVerifyFaults") for (const p of cheap.payments.slice(-sent[n])) ownPayer.add(p);
    }
    await L.probeFlows(flows.url, d, { network: BASE_SEPOLIA });
    for (const [n, k] of Object.entries(sent)) assert.ok(k > 0, `${n} sent no payment`);
    assert.ok(flows.payments.length > 0, "probeFlows sent no payment");
    assert.equal(ownPayer.size, L.VERIFY_FAULTS.length);
    assert.equal(new Set([...ownPayer].map((p) => p.payload.authorization.from)).size, ownPayer.size, "R27: one address for each fault");
    const all = [...cheap.payments.map((p) => [p, offer("10000")]), ...dear.payments.map((p) => [p, offer("20000")]),
      ...flows.payments.map((p) => [p, offer("10000", { name: "USDC", version: "2", paymentFlow: "upfront" })])];
    for (const [p, acc] of all) {
      // Under the domain of the offer the payment carries (p.accepted): R11b signs over an altered payTo, asset or
      // network on purpose, and its signature recovers under that offer, not the route's.
      const signer = await recovered(p.accepted ?? acc, p.payload);
      const from = String(p.payload.authorization.from).toLowerCase();
      assert.equal(signer, ownPayer.has(p) || secondBuyer.has(p) ? from : RUN_ADDRESS, `a payment recovers to ${signer}`);
      assert.equal(from === RUN_ADDRESS, !ownPayer.has(p) && !secondBuyer.has(p), "the run's address pays everything else, and none of R27's or of R41's second buyer");
    }
  } finally { await cheap.close(); await dear.close(); await flows.close(); await d.close(); }
});

test("signer: recovers to the throwaway address through an MCP session too (X2's payments)", async () => {
  const { startMcpServer, PAID_TOOL } = await import("../example/mcp-server.js");
  const d = await startDouble(0);
  // A facilitator in front of the double that records every payment the MCP seller takes to it.
  const seen: any[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    let body = ""; try { for await (const c of rq) body += c; } catch { return; }
    try { const j = JSON.parse(body); if (j?.paymentPayload) seen.push(j); } catch { /* not JSON */ }
    // A call can arrive after the double has closed (a /settle held open by settle_timeout): answer 502, never throw.
    try {
      const r = await fetch(`${d.url}${rq.url}`, { method: rq.method, body: rq.method === "GET" ? undefined : body,
        headers: { "content-type": "application/json" } });
      rs.writeHead(r.status, { "content-type": "application/json" }); rs.end(await r.text());
    } catch { if (!rs.headersSent) { rs.writeHead(502); rs.end(); } }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const fac = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}`;
  const m: any = await startMcpServer(fac, "", BASE_SEPOLIA);
  try {
    await L.probeMcpTransport({ url: m.url, tool: PAID_TOOL }, d, { network: BASE_SEPOLIA, timeoutMs: 4000 });
    const evm = seen.filter((j) => j.paymentPayload?.payload?.authorization);
    assert.ok(evm.length > 0, "the MCP probe took no payment to the facilitator");
    for (const j of evm) assert.equal(await recovered(j.paymentRequirements, j.paymentPayload.payload), RUN_ADDRESS);
  } finally {
    await m.close();
    await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });
    await d.close();
  }
});

/** A facilitator in front of the double that records every payment a seller takes to it, and answers 502 after the
 * double has closed (a /settle held open by settle_timeout) instead of throwing. */
async function recordingFacilitator(doubleUrl: string) {
  const seen: any[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    let body = ""; try { for await (const c of rq) body += c; } catch { return; }
    try { const j = JSON.parse(body); if (j?.paymentPayload) seen.push(j); } catch { /* not JSON */ }
    try {
      const r = await fetch(`${doubleUrl}${rq.url}`, { method: rq.method, body: rq.method === "GET" ? undefined : body,
        headers: { "content-type": "application/json" } });
      rs.writeHead(r.status, { "content-type": "application/json" }); rs.end(await r.text());
    } catch { if (!rs.headersSent) { rs.writeHead(502); rs.end(); } }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(proxy.address() as AddressInfo).port}`, seen,
    close: () => new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); }) };
}

test("signer: recovers to the throwaway wallet's address through sign-in-with-x (W1 to W3's purchase)", async () => {
  const { startSiwxRulesServer } = await import("../example/siwx-server.js");
  const d = await startDouble(0);
  const fac = await recordingFacilitator(d.url);
  const s: any = await startSiwxRulesServer(fac.url, "");
  try {
    await L.probeSiwx(`${s.base}/report`, d);
    const evm = fac.seen.filter((j) => j.paymentPayload?.payload?.authorization);
    assert.ok(evm.length > 0, "the SIWX probe took no payment to the facilitator");
    for (const j of evm) {
      const from = String(j.paymentPayload.payload.authorization.from).toLowerCase();
      // Its own throwaway wallet (the address that then signs in), not the run's address.
      assert.equal(await recovered(j.paymentRequirements, j.paymentPayload.payload), from);
    }
  } finally { await s.close(); await fac.close(); await d.close(); }
});

test("signer: no domain nor a usable amount, payTo or timeout: the results come back unsupported and nothing is paid", async () => {
  const d = await startDouble(0);
  const bad = [{ amount: "0.01" }, { payTo: "abc" }, { maxTimeoutSeconds: "soon" }, { maxTimeoutSeconds: 60.5 },
    { maxTimeoutSeconds: 1e308 }];
  try {
    for (const change of bad) {
      const s = await startSeller(d.url, "take", { ...offer(), ...change }, PI);
      try {
        const rs = await L.probe(s.url, d, { network: BASE_SEPOLIA, deadlineMs: 4000 });   // must not throw
        const paid = rs.filter((r) => /^R(1|2|3|4|5|6|7|8|9|10) /.test(r.check));
        assert.ok(paid.length > 0, JSON.stringify(change));
        for (const r of paid) {
          assert.equal(r.status, "unsupported", `${JSON.stringify(change)} ${r.check}`);
          assert.match(String((r.detail as any).reason), /so nothing was signed/);
        }
        assert.equal(s.payments.length, 0, `${JSON.stringify(change)}: a payment was sent`);
      } finally { await s.close(); }
    }
  } finally { await d.close(); }
});

test("signer: no domain or chain the probes may sign on: a Base mainnet offer gets no payment, even with no network set", async () => {
  // eip155:8453 is Base mainnet. The throwaway key holds nothing, but the probes never sign for a mainnet chain.
  const d = await startDouble(0);
  const main = (amount: string) => ({ ...offer(amount), network: "eip155:8453" });
  const cheap = await startSeller(d.url, "take", main("10000"), PI);
  const dear = await startSeller(d.url, "take", main("20000"), PI);
  try {
    const rs = await L.probeBinding({ cheap: cheap.url, expensive: dear.url }, d);   // no network: any offer is taken
    const ctl = rs.find((r) => r.check.startsWith("R11 control"));
    assert.equal(ctl?.status, "unsupported", JSON.stringify(rs));
    assert.match(String((ctl!.detail as any).reason), /sign only on test networks/);
    const par = await L.probeParallel(cheap.url, d, { parallel: 2 });
    assert.equal(par[0].status, "unsupported", JSON.stringify(par));
    assert.equal(cheap.payments.length + dear.payments.length, 0, "a payment was signed for a mainnet chain");
  } finally { await cheap.close(); await dear.close(); await d.close(); }
});

test("signer: recovers to the throwaway known-answer vectors (EIP-712's own example; our digest equals viem's)", () => {
  // EIP-712's example (eips.ethereum.org/EIPS/eip-712, the Mail struct): key keccak256("cow"), its digest, and the
  // signature the EIP gives. Our signDigest must reproduce it exactly: an answer from outside our libraries.
  const key = Uint8Array.from(Buffer.from("c85ef7d79691fe79573b1a7064c19c1a9819ebdbd1faaab1a8ec92344438aaf4", "hex"));
  const digest = Uint8Array.from(Buffer.from("be609aee343fb3c4b28e1df9e632fca64fcfaede20f02e86244efddf30957bd2", "hex"));
  assert.equal(signDigest(key, digest), "0x4355c47d63924e8a72e509b65029052eb6c299d53a04e167c5775fd466751c9d"
    + "07299936d304c153f6443dfa05f40ff007d72911b6f72307f996231605b91562" + "1c");
  assert.equal(addressOf(key), "0xcd2a3d9f938e13cd947ec05abc7fe734df8dd826");
  // Our TransferWithAuthorization digest equals viem's hashTypedData for the same message (viem as the oracle).
  const acc = offer();
  const auth = { from: RUN_ADDRESS, to: PAY_TO, value: "10000", validAfter: "1", validBefore: "2",
    nonce: "0x" + "11".repeat(32) };
  const ours = "0x" + Buffer.from(transferDigest(domainOf(acc)!, auth)).toString("hex");
  const theirs = hashTypedData({ domain: { name: "USDC", version: "2", chainId: 84532, verifyingContract: USDC },
    types: TYPES, primaryType: "TransferWithAuthorization",
    message: { ...auth, from: auth.from as `0x${string}`, to: auth.to as `0x${string}`, nonce: auth.nonce as `0x${string}`,
      value: 10000n, validAfter: 1n, validBefore: 2n } });
  assert.equal(ours, theirs);
  const pk = generatePrivateKey();
  assert.equal(addressOf(Uint8Array.from(Buffer.from(pk.slice(2), "hex"))), privateKeyToAccount(pk).address.toLowerCase());
});

test("signer: recovers to the throwaway address, and the key appears in no result or output", async () => {
  const d = await startDouble(0);
  const s = await startSeller(d.url, "take", offer(), PI);
  try {
    const text = JSON.stringify([await L.probe(s.url, d, { network: BASE_SEPOLIA, deadlineMs: 4000 }),
      await L.probeRetry(s.url, d, { network: BASE_SEPOLIA, clientTimeoutMs: 200, settleDelayMs: 300 } as any)]);
    // No 32-byte hex string in the output is a private key of any payer the run used.
    const payers = new Set(s.payments.map((p) => String(p.payload.authorization.from).toLowerCase()));
    assert.ok(payers.size > 0);
    for (const h of text.match(/[0-9a-fA-F]{64}/g) ?? []) {
      let a = "";
      try { a = addressOf(Uint8Array.from(Buffer.from(h, "hex"))); } catch { continue; }
      assert.ok(!payers.has(a), "a private key of the run is in the output");
    }
  } finally { await s.close(); await d.close(); }
});

test("signer: no domain in the offer: nothing is paid, and every paid check is unsupported", async () => {
  const d = await startDouble(0);
  const s = await startSeller(d.url, "take", offer("10000", null), PI);
  const dear = await startSeller(d.url, "take", offer("20000", null), PI);
  try {
    const results: any[] = [];
    for (const run of Object.values(paidRuns(s.url, dear.url))) results.push(...await run(d));
    assert.equal(s.payments.length + dear.payments.length, 0, "a payment was sent for an offer with no domain");
    assert.ok(!d.calls.some((c) => c.path === "/verify" || c.path === "/settle"), "the facilitator was asked");
    const unpaid = new Set(["R0", "R16", "R48"]);   // R0 is the unpaid request; R16 sends its HEAD only after GET's 402
    for (const r of results) {
      const id = String(r.check).split(" ")[0];
      if (unpaid.has(id)) continue;
      assert.equal(r.status, "unsupported", `${id}: ${JSON.stringify(r.detail)}`);
      assert.ok(JSON.stringify(r.detail).includes(NO_DOMAIN), `${id} does not name the missing domain`);
    }
  } finally { await s.close(); await dear.close(); await d.close(); }
});

test("signer: refused before the facilitator is called: those checks are unsupported, R1 stays a failure, the CLI exits 1", async () => {
  const d = await startDouble(0);
  const s = await startSeller(d.url, "refuse", offer(), PI);
  const dear = await startSeller(d.url, "refuse", offer("20000"), PI);
  try {
    const runs = paidRuns(s.url, dear.url);
    const rs = await runs.probe(d);
    assert.equal(rs.find((r) => r.check.startsWith("R1 "))?.status, "fail", "R1 stays 'not wired'");
    const rule: Record<string, string[]> = { probeRetry: ["R20a", "R20b", "R20c"], probeParallel: ["R12"],
      probeReplicas: ["R13"], probePending: ["R18"], probeCacheLeak: ["R17"], probeAbort: ["R23"], probeStatus: ["R22"],
      probeBinding: ["R11"] };
    for (const [n, ids] of Object.entries(rule)) {
      const got = await runs[n](d);
      for (const id of ids) {
        const r = got.find((x: any) => String(x.check).split(" ")[0] === id || String(x.check).startsWith(`${id} `));
        assert.equal(r?.status, "unsupported", `${n} ${id}: ${JSON.stringify(r)}`);
        assert.ok(JSON.stringify(r.detail).includes(REFUSED), `${n} ${id} does not say it was refused before the facilitator`);
      }
    }
    assert.ok(!d.calls.some((c) => c.path === "/verify" || c.path === "/settle"));
    // The CLI: R1 fails, R20b is unsupported and counted apart, and the run exits 1 (a failure outranks unsupported).
    const r = await new Promise<{ code: number; out: string }>((ok) => {
      const p = spawn(process.execPath, [CLI, "probe", "--resource", s.url, "--port", "0", "--network", BASE_SEPOLIA, "--retry"]);
      let out = ""; p.stdout.on("data", (x) => { out += x; }); p.stderr.on("data", () => {});
      p.on("exit", (code) => ok({ code: code ?? -1, out }));
    });
    assert.equal(r.code, 1, r.out.slice(-400));
    const doc = JSON.parse(r.out.slice(r.out.lastIndexOf('{\n "tool"')));
    assert.ok(doc.summary.unsupported_ids.includes("R20b"), JSON.stringify(doc.summary));
    assert.ok(doc.summary.failed_ids.includes("R1"), JSON.stringify(doc.summary));
  } finally { await s.close(); await dear.close(); await d.close(); }
});

test("signer: refused before the facilitator is called, the control: a seller that serves without the facilitator still fails", async () => {
  const d = await startDouble(0);
  const s = await startSeller(d.url, "serve-free", offer(), PI);
  try {
    const results: any[] = [];
    for (const n of ["probe", "probeCacheLeak", "probePending", "probeRetry"]) results.push(...await paidRuns(s.url, s.url)[n](d));
    assert.ok(!results.some((r) => JSON.stringify(r.detail ?? {}).includes(REFUSED)), "a served answer was read as refused");
    assert.equal(results.find((r) => r.check.startsWith("R1 "))?.status, "fail", "serving with no facilitator stays a failure");
  } finally { await s.close(); await d.close(); }
});

/** A recording proxy on loopback, reached as http://0.0.0.0:<port>: the probes see a host off loopback (0.0.0.0 is not
 * localhost, 127/8 or ::1), and no packet leaves the machine. It forwards every request to `target` and counts the ones
 * that carry a payment: a PAYMENT-SIGNATURE (or V1 X-PAYMENT) header, or an MCP call whose JSON-RPC _meta carries
 * x402/payment (X2 pays in the body, not in a header). */
async function offLoopback(target: string) {
  const t = new URL(target);
  const seen = { requests: 0, payments: 0 };
  const proxy = http.createServer(async (rq, rs) => {
    seen.requests += 1;
    const chunks: Buffer[] = [];
    try { for await (const c of rq) chunks.push(c as Buffer); } catch { return; }
    const body = Buffer.concat(chunks);
    if (rq.headers["payment-signature"] || rq.headers["x-payment"] || body.includes('"x402/payment"')) seen.payments += 1;
    const up = http.request({ host: t.hostname, port: t.port, path: rq.url, method: rq.method,
      headers: { ...rq.headers, host: t.host } }, (r) => { rs.writeHead(r.statusCode ?? 502, r.headers); r.pipe(rs); });
    up.on("error", () => { if (!rs.headersSent) rs.writeHead(502); rs.end(); });
    up.end(body);
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const port = (proxy.address() as AddressInfo).port;
  return { seen, at: (u: string) => { const x = new URL(u); x.protocol = "http:"; x.hostname = "0.0.0.0"; x.port = String(port); return x.toString(); },
    close: () => new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); }) };
}
const OFF_REASON = /only with the operator's written permission \(--operator-permission\); 0\.0\.0\.0:\d+ is off loopback, so nothing was sent/;
/** Whether a result carries the off-loopback reason anywhere in its detail (R15 and R17 give it per route case). */
const refusedOff = (r: any) => OFF_REASON.test(JSON.stringify(r?.detail ?? {}));

/** Every exported probe that sends a payment, run through the proxy with and without the operator's permission. */
async function offLoopbackRuns(permission?: string) {
  const { startSchemeDouble } = await import("../src/schemes.js");
  const { startSiwxRulesServer } = await import("../example/siwx-server.js");
  const { startPreemptServer } = await import("../example/preempt-server.js");
  const { startUptoServer } = await import("../example/upto-server.js");
  const { startEscrowServer } = await import("../example/escrow-server.js");
  const { startBatchServer } = await import("../example/batch-server.js");
  const { startMcpServer, PAID_TOOL } = await import("../example/mcp-server.js");
  const d = await startDouble(0);
  const sd = await startSchemeDouble(0);
  const op = permission ? { operatorPermission: permission } : {};
  const cheap = await startSeller(d.url, "take", offer("10000"), PI);
  const dear = await startSeller(d.url, "take", offer("20000"), PI);
  const flows = await startSeller(d.url, "take", offer("10000", { name: "USDC", version: "2", paymentFlow: "upfront" }));
  const siwx: any = await startSiwxRulesServer(d.url, "");
  const preempt: any = await startPreemptServer(d.url);
  const upto: any = await startUptoServer(sd.url, "", BASE_SEPOLIA);
  const escrow = await startEscrowServer(sd.url, "", BASE_SEPOLIA);
  const batch: any = await startBatchServer(sd.url, "", BASE_SEPOLIA);
  const mcp: any = await startMcpServer(d.url, "", BASE_SEPOLIA);
  const { startGapServer } = await import("../example/gap-server.js");
  const gap = await startGapServer(d.url, "", BASE_SEPOLIA);
  const { startOrderServer } = await import("../example/order-server.js");
  const order = await startOrderServer(d.url, "", BASE_SEPOLIA);
  const servers = [cheap, dear, flows, siwx, preempt, upto, escrow, batch, mcp, gap, order];
  const proxies: Awaited<ReturnType<typeof offLoopback>>[] = [];
  const via = async (u: string) => { const p = await offLoopback(u); proxies.push(p); return p.at(u); };
  const noop = { kill: async () => {}, restart: async () => {} };
  const RUN: Record<string, () => Promise<any[]>> = {
    probe: async () => L.probe(await via(cheap.url), d, { network: BASE_SEPOLIA, deadlineMs: 4000, ...op }),
    probeRetry: async () => L.probeRetry(await via(cheap.url), d, { network: BASE_SEPOLIA, clientTimeoutMs: 200, settleDelayMs: 300, ...op }),
    probeHead: async () => L.probeHead(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeParallel: async () => L.probeParallel(await via(cheap.url), d, { network: BASE_SEPOLIA, parallel: 2, ...op }),
    probeReplicas: async () => { const u = await via(cheap.url); return L.probeReplicas(u, u, d, { network: BASE_SEPOLIA, ...op }); },
    probePending: async () => L.probePending(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, retries: 1, ...op }),
    probeCacheLeak: async () => L.probeCacheLeak(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeAbort: async () => L.probeAbort(await via(cheap.url), d, { network: BASE_SEPOLIA, settleStartMs: 1500, ...op } as any),
    probeDelivery: async () => L.probeDelivery({ error: await via(cheap.url) }, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeOwnTerms: async () => L.probeOwnTerms(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeChainProof: async () => { const c = await L.startChainDouble(); try { return await L.probeChainProof(await via(cheap.url), d, c, { timeoutMs: 4000, ...op }); } finally { await c.close(); } },
    probeStillSells: async () => L.probeStillSells(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeLeavesEarly: async () => L.probeLeavesEarly(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, goodsFrom: 0, ...op }),
    probeBlockDepth: async () => { const c = await L.startChainDouble(); try { return await L.probeBlockDepth(await via(cheap.url), d, c, { blocks: 6, timeoutMs: 4000, ...op }); } finally { await c.close(); } },
    probeToldPlainly: async () => L.probeToldPlainly(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeRepeatedHeader: async () => L.probeRepeatedHeader(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeRefusedOrder: async () => L.probeRefusedOrder(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeAgainElsewhere: async () => L.probeAgainElsewhere(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, laterMs: 100, ...op }),
    probeAfterSale: async () => L.probeAfterSale(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeBehind: async () => { const u = await via(cheap.url); return L.probeBehind(u, d, { behind: u, network: BASE_SEPOLIA, timeoutMs: 4000, ...op }); },
    probeStatus: async () => L.probeStatus({ paid: { url: await via(cheap.url), status: 200 } } as any, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    // probeBinding stops after a refused R11 control, so each of its three paid paths runs on its own.
    probeBinding: async () => L.probeBinding({ cheap: await via(cheap.url), expensive: await via(dear.url) }, d, BASE_SEPOLIA, op),
    "probeBinding (R11d, a query pair)": async () =>
      L.probeBinding({ byQuery: [await via(cheap.url), await via(dear.url)] } as any, d, BASE_SEPOLIA, op),
    "probeBinding (R11f, sign-in-with-x)": async () =>
      L.probeBinding({ siwx: { cheap: await via(cheap.url), expensive: await via(dear.url) } } as any, d, BASE_SEPOLIA, op),
    probeFlows: async () => L.probeFlows(await via(flows.url), d, { network: BASE_SEPOLIA, ...op }),
    probeCrash: async () => L.probeCrash(await via(cheap.url), d, noop, { network: BASE_SEPOLIA, deadlineMs: 4000, upMs: 4000, ...op }),
    probeSettleFault: async () => L.probeSettleFault(await via(cheap.url), d, { network: BASE_SEPOLIA, hook: "http://127.0.0.1:9/fault", deadlineMs: 4000, ...op }),
    probeSiwx: async () => L.probeSiwx(await via(`${siwx.base}/report`), d, { ...op }),
    probePreempt: async () => L.probePreempt(await via(`${preempt.base}/paid`), d, { timeoutMs: 4000, ...op }),
    probeUpto: async () => L.probeUpto(await via(`${upto.base}/metered?units=1`), sd, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeEscrow: async () => L.probeEscrow({ paid: await via(`${escrow.base}/paid`) }, sd, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op }),
    probeBatch: async () => L.probeBatch(await via(`${batch.base}/api`), sd, { network: BASE_SEPOLIA, timeoutMs: 4000, redeem: () => batch.redeem(), ...op }),
    probeMcpTransport: async () => L.probeMcpTransport({ url: await via(mcp.url), tool: PAID_TOOL }, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op } as any),
    probeMcpAfterSale: async () => L.probeMcpAfterSale({ url: await via(mcp.url), tool: PAID_TOOL }, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op } as any),
    probeMcpOwnTerms: async () => L.probeMcpOwnTerms({ url: await via(mcp.url), tool: PAID_TOOL }, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op } as any),
    probeVerifyFaults: async () => L.probeVerifyFaults(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 600, ...op }),
    probeIdenticalPayment: async () => L.probeIdenticalPayment(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeSettlementResponse: async () => L.probeSettlementResponse(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeDuplicateHeaders: async () => L.probeDuplicateHeaders(await via(cheap.url), d, { network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeBodyBinding: async () => L.probeBodyBinding(await via(gap.url), d, { network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeItemBinding: async () => { const u = (await via(order.url)).replace("mug", ""); return L.probeItemBinding({ url: `${u}mug`, body: '{"id":"mug"}' }, { url: `${u}car`, body: '{"id":"car"}' }, d, { network: BASE_SEPOLIA, timeoutMs: 2000, ...op }); },
    probeRefusedPaymentOrders: async () => L.probeRefusedPaymentOrders(await via(cheap.url), d, { orders: `${order.base}/orders`, paidSays: "paid", network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeRefusedEffects: async () => L.probeRefusedEffects(await via(cheap.url), d, { effects: `${order.base}/letters`, network: BASE_SEPOLIA, timeoutMs: 2000, ...op }),
    probeEmptyAnswer: async () => L.probeEmptyAnswer({ url: await via(mcp.url), tool: PAID_TOOL }, { city: "nowhere" }, d, { network: BASE_SEPOLIA, timeoutMs: 4000, ...op } as any),
  };
  const out: Record<string, { results: any[]; payments: number; requests: number }> = {};
  try {
    for (const [name, run] of Object.entries(RUN)) {
      const from = proxies.length;
      const results = await run();
      const mine = proxies.slice(from);
      out[name] = { results, payments: mine.reduce((n, p) => n + p.seen.payments, 0),
        requests: mine.reduce((n, p) => n + p.seen.requests, 0) };
    }
  } finally {
    for (const p of proxies) await p.close();
    for (const s of servers) await s.close();
    await sd.close(); await d.close();
  }
  return out;
}
/** Paid probes whose first request is an unpaid POST, refused off loopback without the permission before it is sent. */
const UNPAID_POST_FIRST = new Set(["probeMcpTransport", "probeMcpOwnTerms", "probeMcpAfterSale", "probeBodyBinding", "probeItemBinding", "probeEmptyAnswer"]);
/** Exported probes that send no payment, and so need no permission off loopback. */
const SENDS_NO_PAYMENT: Record<string, string> = {
  probeWalletTool: "X6 runs on loopback only: for a host off loopback it sends nothing, and what it sends elsewhere is no payment (post-route.test holds the first)",
  probeBrowserClient: "R32 runs on loopback only: for a host off loopback it sends nothing, with or without the permission (post-route.test holds that)",
  probeUnpaidHead: "an unpaid HEAD (live mode's R16a has its own --operator-permission rule)",
  probeMalformedHeader: "malformed payment headers, never a payment or a signature (live mode's R24, GET only)",
  probeUnpaidExecution: "one unpaid GET, never a payment (it needs the server's execution counter)",
};

test("signer: off loopback without the operator's permission: no exported paid probe sends a payment, each grades its paid checks unsupported (enumerated)", async () => {
  const names = Object.keys(L).filter((n) => /^probe([A-Z]|$)/.test(n) && typeof (L as any)[n] === "function").sort();
  const out = await offLoopbackRuns();
  const missing = names.filter((n) => !(n in out) && !(n in SENDS_NO_PAYMENT));
  assert.ok("probeBinding (R11d, a query pair)" in out && "probeBinding (R11f, sign-in-with-x)" in out);
  assert.deepEqual(missing, [], "an exported probe with no off-loopback run and no reason");
  for (const [name, o] of Object.entries(out)) {
    // Every MCP request is a POST, so off loopback without the permission the session refuses before its first one
    // (owner rule 2, post-route.test): X2 must then send nothing at all, and still name the host in its reason.
    if (UNPAID_POST_FIRST.has(name)) assert.equal(o.requests, 0, `${name}: a request reached the host off loopback`);
    else assert.ok(o.requests > 0, `${name}: no request reached the proxy, so the gate was never tested`);
    assert.equal(o.payments, 0, `${name} sent a payment off loopback without the operator's permission`);
    assert.ok(o.results.some(refusedOff), `${name}: ${JSON.stringify(o.results).slice(0, 400)}`);
    for (const r of o.results) if (refusedOff(r)) assert.equal(r.status, "unsupported", `${name} ${r.check}`);
  }
});

test("signer: off loopback with the operator's permission: every exported paid probe sends its payments there", async () => {
  const out = await offLoopbackRuns("https://example.invalid/consent/1");
  for (const [name, o] of Object.entries(out)) {
    assert.ok(o.payments > 0, `${name} sent no payment with the operator's permission: ${JSON.stringify(o.results).slice(0, 300)}`);
    assert.ok(!o.results.some(refusedOff), `${name} still refused`);
  }
});

test("signer: off loopback through the CLI: probe sends nothing paid without --operator-permission, and records it with", async () => {
  const s = await startSeller("http://127.0.0.1:9", "serve-free", offer(), PI);
  const p = await offLoopback(s.url);
  const cli = (extra: string[]) => new Promise<{ code: number; out: string }>((ok) => {
    const c = spawn(process.execPath, [CLI, "probe", "--resource", p.at(s.url), "--port", "0", "--network", BASE_SEPOLIA, ...extra]);
    let out = ""; c.stdout.on("data", (x) => { out += x; }); c.stderr.on("data", () => {});
    c.on("exit", (code) => ok({ code: code ?? -1, out }));
  });
  try {
    // XC-294 (recorded exception, Sheet C): unsupported with no failure exits 3 with --fail-on-unsupported, 0 by default.
    const without = await cli(["--fail-on-unsupported"]);
    const doc = JSON.parse(without.out.slice(without.out.lastIndexOf('{\n "tool"')));
    assert.equal(p.seen.payments, 0, "the CLI sent a payment off loopback without --operator-permission");
    assert.ok(p.seen.requests > 0, "nothing reached the proxy");
    assert.equal(without.code, 3, without.out.slice(-300));   // unsupported, no failure
    const byDefault = await cli([]);
    assert.equal(byDefault.code, 0, byDefault.out.slice(-300));   // unsupported, no failure, the default
    assert.equal(p.seen.payments, 0, "the CLI sent a payment off loopback without --operator-permission");
    assert.ok(doc.summary.unsupported_ids.includes("R1"), JSON.stringify(doc.summary));
    assert.equal(doc.operator_permission, undefined);
    const ref = "https://example.invalid/consent/2";
    const withIt = await cli(["--operator-permission", ref]);
    const doc2 = JSON.parse(withIt.out.slice(withIt.out.lastIndexOf('{\n "tool"')));
    assert.ok(p.seen.payments > 0, "the CLI sent no payment with --operator-permission");
    assert.equal(doc2.operator_permission, ref);
  } finally { await p.close(); await s.close(); }
});

test("signer: off loopback means any host but localhost, ::1 and an IPv4 address in 127/8: a DNS name starting with 127. is off", async () => {
  const { readFileSync } = await import("node:fs");
  const table = JSON.parse(readFileSync(fileURLToPath(new URL("../../../tests/loopback_cases.json", import.meta.url)), "utf8"));
  assert.ok(table.cases.length >= 15);
  for (const c of table.cases) assert.equal(L.isLoopback(c.url), c.ts, c.url);
  // R16a's unpaid HEAD gate stands on the same function: a host name that begins 127. needs the operator's permission.
  const { headNeedsPermission } = await import("../src/head-unpaid.js");
  assert.equal(headNeedsPermission("http://127.evil.example/paid"), true);
  assert.equal(headNeedsPermission("http://127.0.0.1:4020/paid"), false);
});

test("signer: a batch-settlement channel, its voucher in each of three forms and its deposit are what viem says they are", async () => {
  const config = { payer: RUN_ADDRESS, payerAuthorizer: RUN_ADDRESS, receiver: PAY_TO, receiverAuthorizer: PAY_TO, token: USDC, withdrawDelay: 900,
    salt: "0x" + randomBytes(32).toString("hex") };
  const contract = { name: "x402 Batch Settlement", version: "1", chainId: 84532, verifyingContract: "0x4020074e9dF2ce1deE5A9C1b5c3f541D02a10003" } as const;
  const id = channelIdOf(BASE_SEPOLIA, config);
  assert.equal(id, hashTypedData({ domain: contract, primaryType: "ChannelConfig", message: config as any, types: { ChannelConfig: [
    { name: "payer", type: "address" }, { name: "payerAuthorizer", type: "address" }, { name: "receiver", type: "address" }, { name: "receiverAuthorizer", type: "address" },
    { name: "token", type: "address" }, { name: "withdrawDelay", type: "uint40" }, { name: "salt", type: "bytes32" }] } }));
  const signatures = (["usual", "high_s", "v_0_1"] as const).map((f) => signedVoucher(BASE_SEPOLIA, id, "1000", f));
  assert.equal(new Set(signatures).size, 3);
  assert.deepEqual(signatures.map(unrecoverableForm), [false, true, true]);
  for (const signature of signatures) {
    assert.equal(signature.length, 132);
    assert.equal((await recoverTypedDataAddress({ domain: contract, primaryType: "Voucher", message: { channelId: id as any, maxClaimableAmount: 1000n }, signature: signature as any,
      types: { Voucher: [{ name: "channelId", type: "bytes32" }, { name: "maxClaimableAmount", type: "uint128" }] } })).toLowerCase(), RUN_ADDRESS);
  }
  const a = (signedDeposit(offer(), id, "10000") as any).erc3009Authorization;
  assert.equal((await recoverTypedDataAddress({ domain: { name: "USDC", version: "2", chainId: 84532, verifyingContract: USDC }, primaryType: "ReceiveWithAuthorization",
    types: { ReceiveWithAuthorization: TYPES.TransferWithAuthorization }, signature: a.signature, message: { from: RUN_ADDRESS as any, to: "0x4020806089470a89826cB9fB1f4059150b550004",
      value: 10000n, validAfter: 0n, validBefore: BigInt(a.validBefore), nonce: keccak256(encodeAbiParameters([{ type: "bytes32" }, { type: "uint256" }], [id as any, BigInt(a.salt)])) } })).toLowerCase(), RUN_ADDRESS);
  assert.equal(signedDeposit(offer("1", null), id, "1"), null, "no domain, no signature");
  assert.throws(() => signedVoucher("eip155:8453", id, "1"), /no voucher is signed/);
});

test("signer: an upto payment's signature is the payer's over what the scheme signs, by viem", async () => {
  const accepted = { ...offer(), scheme: "upto", extra: { facilitatorAddress: "0x" + "11".repeat(20) } }, p: any = L.uptoPayload(accepted), a = p.permit2Authorization;
  assert.equal(a.from, RUN_ADDRESS);
  assert.equal((await recoverTypedDataAddress({ domain: { name: "Permit2", chainId: 84532, verifyingContract: "0x000000000022D473030F116dDEE9F6B43aC78BA3" },
    types: { PermitWitnessTransferFrom: [{ name: "permitted", type: "TokenPermissions" }, { name: "spender", type: "address" }, { name: "nonce", type: "uint256" },
      { name: "deadline", type: "uint256" }, { name: "witness", type: "Witness" }], TokenPermissions: [{ name: "token", type: "address" }, { name: "amount", type: "uint256" }],
      Witness: [{ name: "to", type: "address" }, { name: "facilitator", type: "address" }, { name: "validAfter", type: "uint256" }] },
    primaryType: "PermitWitnessTransferFrom", signature: p.signature, message: { permitted: { token: a.permitted.token, amount: BigInt(a.permitted.amount) }, spender: a.spender,
      nonce: BigInt(a.nonce), deadline: BigInt(a.deadline), witness: { to: a.witness.to, facilitator: a.witness.facilitator, validAfter: BigInt(a.witness.validAfter) } } })).toLowerCase(), RUN_ADDRESS);
});
