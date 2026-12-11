// XC-157: the paid probes sign a real EIP-3009 TransferWithAuthorization over the offer's EIP-712 domain with a
// throwaway key made once per run; an offer with no domain is not paid; a payment the server refused before any
// facilitator call is not graded. Everything runs on loopback against sellers defined here and the facilitator double.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader,
  encodePaymentSignatureHeader } from "@x402/core/http";
import { hashTypedData, recoverTypedDataAddress } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { addressOf, domainOf, NO_DOMAIN, REFUSED, RUN_ADDRESS, signDigest, transferDigest } from "../src/signer.js";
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
    for await (const _ of rq) { /* drain */ }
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
    probeStatus: (d: any) => L.probeStatus({ paid: { url: u, status: 200 } } as any, d, { network: BASE_SEPOLIA, timeoutMs: 4000 }),
    probeBinding: (d: any) => L.probeBinding({ cheap: u, expensive: dear }, d, BASE_SEPOLIA),
  } as Record<string, (d: any) => Promise<any[]>>;
}
/** Exported probes and checks that pay nothing over HTTP with an EIP-3009 payload here, and why. */
const NOT_PAID_HERE: Record<string, string> = {
  probeUnpaidHead: "sends no payment (an unpaid HEAD)",
  probeMalformedHeader: "sends malformed payment headers by design, never a payment",
  checkPaymentRequired: "reads the unpaid 402 only", checkDiscovery: "reads discovery documents only",
  checkA2aMirrorsHttp: "reads unpaid answers only", checkMcpPaymentRequired: "reads the unpaid tool result only",
  checkMcpSeller: "reads the unpaid tool result only", checkMcpOffer: "grades an object passed in",
  checkId: "a helper, sends nothing",
  checkClientHandles402: "a client check: the client under test pays, not the probe",
  checkClientOfferPolicy: "a client check: the client under test pays, not the probe",
  checkClientKeepsV2: "a client check: the client under test pays, not the probe",
  checkClientRejectsPaymentRequiredContent: "a client check: the client under test pays, not the probe",
  checkClientRetry: "a client check: the client under test pays, not the probe",
  probeSiwx: "pays from its own sign-in-with-x wallet: run in its own case below",
  probePreempt: "Permit2 (out of XC-157's scope)", probeUpto: "the upto scheme (out of XC-157's scope)",
  probeBatch: "batch settlement (out of XC-157's scope)",
  probeFlows: "pays only on a route that declares an upfront or escrow flow: run in its own case below",
  probeMcpTransport: "pays through an MCP session: run in its own case below",
  probeCrash: "restarts the server through the caller's control: its payloadFor is the same signedExactPayload call as probe's",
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
  assert.deepEqual(missing, [], "an exported probe with no run and no reason");
  try {
    const sent: Record<string, number> = {};
    for (const [n, run] of Object.entries(runs)) {
      const before = cheap.payments.length + dear.payments.length;
      await run(d);
      sent[n] = cheap.payments.length + dear.payments.length - before;
    }
    await L.probeFlows(flows.url, d, { network: BASE_SEPOLIA });
    for (const [n, k] of Object.entries(sent)) assert.ok(k > 0, `${n} sent no payment`);
    assert.ok(flows.payments.length > 0, "probeFlows sent no payment");
    const all = [...cheap.payments.map((p) => [p, offer("10000")]), ...dear.payments.map((p) => [p, offer("20000")]),
      ...flows.payments.map((p) => [p, offer("10000", { name: "USDC", version: "2", paymentFlow: "upfront" })])];
    for (const [p, acc] of all) {
      // Under the domain of the offer the payment carries (p.accepted): R11b signs over an altered payTo, asset or
      // network on purpose, and its signature recovers under that offer, not the route's.
      const signer = await recovered(p.accepted ?? acc, p.payload);
      assert.equal(signer, RUN_ADDRESS, `a payment recovers to ${signer}`);
      assert.equal(String(p.payload.authorization.from).toLowerCase(), RUN_ADDRESS);
    }
  } finally { await cheap.close(); await dear.close(); await flows.close(); await d.close(); }
});

test("signer: recovers to the throwaway address through an MCP session too (X2's payments)", async () => {
  const { startMcpServer, PAID_TOOL } = await import("../example/mcp-server.js");
  const d = await startDouble(0);
  // A facilitator in front of the double that records every payment the MCP seller takes to it.
  const seen: any[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    let body = ""; for await (const c of rq) body += c;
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
    let body = ""; for await (const c of rq) body += c;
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
    const unpaid = new Set(["R0", "R16"]);   // R0 is the unpaid request; R16 sends its HEAD only after GET's 402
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
