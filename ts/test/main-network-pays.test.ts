// No payment for a main network leaves the suite. A seller that writes down everything it is sent offers a MAIN network first on every
// route, with a test one behind it or alone, and every probe that pays is pointed at it with no network named, with the main network
// named, and at a seller that offers a test network first and a main one from then on. The seller answers as the suite asks it to, so
// the probes go on to all of their payments. What it was sent is the proof: the mixed routes ARE paid (so the proof is not empty), and
// every payment is for a test network. The last tests hold the way out itself: one function encodes a payment, and it refuses.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble, type Double } from "../src/double.js";
import * as L from "../src/index.js";
import { startSchemeDouble, type SchemeDouble } from "../src/schemes.js";
import * as signer from "../src/signer.js";
import { probeAfterSale, probeMcpAfterSale } from "../src/after-sale.js";
import { probeBehind } from "../src/behind.js";
import { probeEscrow } from "../src/escrow.js";
import { askRefusedPayer } from "../src/refused-payer.js";
import { probeBlockDepth } from "../src/block-depth.js";
import { probeAgainElsewhere, sameGoods } from "../src/again-elsewhere.js";
import { askIdElsewhere } from "../src/id-elsewhere.js";
import { yesAgain } from "../src/yes-again.js";
import { probeBodyBinding } from "../src/body-binding.js";
import { probeEmptyAnswer, probeItemBinding, probeRefusedPaymentOrders } from "../src/seller-told.js";
import { probeBrowserClient } from "../src/browser-client.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import { probeMcpOwnTerms, probeOwnTerms } from "../src/own-terms.js";
import { probeRefusedOrder } from "../src/refused-order.js";
import { startChainDouble } from "../src/chain-double.js";
import { probeChainProof } from "../src/chain-proof.js";
import { MALFORMED_HEADERS } from "../src/header.js";
import { probeShutOut } from "../src/shut-out.js";
import { probeStillSells } from "../src/still-sells.js";
import { freeWayIn } from "../src/free-way-in.js";
import { probeToldPlainly } from "../src/told-plainly.js";
import { probeRepeatedHeader } from "../src/repeated-header.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeSettlementResponse } from "../src/settlement-response.js";
import { probeVerifyFaults } from "../src/verify-faults.js";

const BASE = "eip155:8453", SOLANA = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp";
/** The networks a payment of the suite may name: the two it grades, and those R11b and R37 put in their place. */
const TEST_ONES = [DEVNET, BASE_SEPOLIA, "eip155:11155111", "eip155:421614", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"];
const evm = (n: string) => n.startsWith("eip155:");

const offerOn = (scheme: string, network: string, amount: string) => ({ scheme, network, amount, maxTimeoutSeconds: 60,
  asset: evm(network) ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
  payTo: evm(network) ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin",
  extra: evm(network) ? { name: "USDC", version: "2" } : { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } });

/** The network a payment is for: the one its `accepted` names, or, for one that leaves `accepted` out (R37), the chain its signature holds on. */
async function networkOf(p: any): Promise<string> {
  if (p?.accepted !== undefined) return String(p.accepted?.network);
  // the suite's Solana payload is 160 random bytes and no transaction: it holds on no chain, whatever network it is sent for
  if (typeof p?.payload?.transaction === "string") return Buffer.from(p.payload.transaction, "base64").length === 160 ? DEVNET : "a Solana payment that may be a transaction";
  if (!p?.payload?.authorization) return "a payment that can't be read";
  const { recoverTypedDataAddress } = await import("viem"), a = p.payload.authorization;
  const types = { TransferWithAuthorization: [["from", "address"], ["to", "address"], ["value", "uint256"], ["validAfter", "uint256"], ["validBefore", "uint256"],
    ["nonce", "bytes32"]].map(([name, type]) => ({ name, type })) };
  const t = offerOn("exact", BASE_SEPOLIA, "1") as any;
  const who = await recoverTypedDataAddress({ domain: { name: t.extra.name, version: t.extra.version, chainId: 84532, verifyingContract: t.asset }, types,
    primaryType: "TransferWithAuthorization", message: a, signature: p.payload.signature });
  return who.toLowerCase() === String(a.from).toLowerCase() ? BASE_SEPOLIA : "a payment that names no network and is signed for none of ours";
}

/** The price is by path, query, method and body, so that every pair the suite compares has two prices. `first`, when given, is offered on
 *  each address the first time it is asked, and `networks` from then on. */
async function recorder(facilitator: string, networks: string[], first?: string[]) {
  const sent: any[] = [], asked = new Map<string, number>();
  let mostRecent = "";
  const server = http.createServer(async (rq, rs) => {
    let body = "";
    try { for await (const c of rq) body += c; } catch { return; }
    const url = new URL(rq.url ?? "/", "http://127.0.0.1"), rpc = url.pathname === "/mcp" ? JSON.parse(body || "{}") : null;
    const say = (status: number, headers: Record<string, string>, b: unknown) => rs.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(b));
    if (url.pathname === "/hook") return say(200, {}, {});
    if (rpc && rpc.method !== "tools/call") return say(200, {}, { jsonrpc: "2.0", id: rpc.id, result: { protocolVersion: "2025-06-18", capabilities: {}, serverInfo: { name: "s", version: "1" } } });
    const raws = [rq.headersDistinct["payment-signature"], rq.headersDistinct["x-payment"]].flatMap((v) => v ?? []).filter((h) => !MALFORMED.has(h));
    // R31 sends values on purpose that are no payment: those are kept as text, and a main network named in one counts as well
    const read = raws.map((h) => { const s = Buffer.from(h, "base64").toString("utf8"); try { return JSON.parse(s); } catch { return [BASE, SOLANA].find((n) => (h + s).includes(n)) ? { accepted: { network: h + s } } : null; } });
    const paid = [...read.filter((x) => x !== null), ...(rpc?.params?._meta?.["x402/payment"] ? [rpc.params._meta["x402/payment"]] : [])];
    sent.push(...paid);
    const dear = /dear/.test(url.pathname + url.search + body) || (url.pathname === "/method" && rq.method === "POST");
    const scheme = url.pathname === "/upto" ? "upto" : url.pathname === "/batch" ? "batch-settlement" : "exact";
    const n = asked.get(url.pathname) ?? 0;
    if (!paid.length) asked.set(url.pathname, n + 1);
    // R19 pays only an offer that names its flow, R21 only one that names Permit2
    const named = url.pathname === "/flow" ? { paymentFlow: "upfront" } : url.pathname === "/permit2" ? { assetTransferMethod: "permit2" } : {};
    const accepts = (first && n === 0 ? first : networks).map((net) => offerOn(url.pathname === "/held" ? (net.startsWith("eip155:") ? "auth-capture" : "upto") : scheme, net, dear ? "20000" : "10000"))
      .map((o) => ({ ...o, extra: { ...o.extra, ...named } }));
    const required = { x402Version: 2, error: "payment required", resource: { url: `http://${rq.headers.host}${rq.url}` }, accepts,
      extensions: { "payment-identifier": { info: { required: false }, schema: {} },
        "sign-in-with-x": { info: { domain: String(rq.headers.host), uri: `http://${rq.headers.host}${url.pathname}`, version: "1", nonce: "abcdefgh12345678",
          issuedAt: new Date().toISOString() }, supportedChains: [BASE, BASE_SEPOLIA].map((chainId) => ({ chainId, type: "eip191" })), schema: {} } } };
    const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "PAYMENT-SIGNATURE", "access-control-expose-headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE" };
    if (rq.method === "OPTIONS") return say(204, cors, {});
    if (!paid.length) {
      if (rpc) return say(200, {}, { jsonrpc: "2.0", id: rpc.id, result: { isError: true, structuredContent: required, content: [{ type: "text", text: JSON.stringify(required) }] } });
      return say(402, { ...cors, "payment-required": Buffer.from(JSON.stringify(required)).toString("base64") }, {});
    }
    // a seller that takes what it is given to its payment service, whatever the network: nothing of ours is caught by HIS care
    const ask = async (path: string) => {
      try {
        const r = await fetch(facilitator + path, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(400),
          body: JSON.stringify({ x402Version: 2, paymentPayload: paid[0], paymentRequirements: paid[0].accepted ?? accepts.find((x: any) => [BASE_SEPOLIA, DEVNET].includes(x.network)) }) });
        return r.ok ? await r.json() as any : null;
      } catch { return null; }
    };
    const v = await ask("/verify"), s = v?.isValid === true ? await ask("/settle") : null;
    if (s?.success !== true) return say(402, { ...cors, "payment-required": Buffer.from(JSON.stringify(required)).toString("base64") }, {});
    mostRecent = String(s.transaction);
    if (rpc) return say(200, {}, { jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "paid" }], _meta: { "x402/payment-response": s } } });
    return say(200, { ...cors, "payment-response": Buffer.from(JSON.stringify(s)).toString("base64") }, { content: mostRecent });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { sent, at: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

/** R24's own list, which R49 sends between two payments: the same few words each time, and no payment and no network in any of them. */
const MALFORMED: ReadonlySet<string> = new Set(Object.values(MALFORMED_HEADERS).map((v) => v.trim()));

/** Every probe that pays, by the source file whose payment it sends. The test below holds the list against the sources. */
type Pay = (at: string, d: Double, s: SchemeDouble, network?: string) => Promise<unknown>;
const t = { timeoutMs: 1500 };
const control = { kill: async () => {}, restart: async () => {} };
const PAYING: Record<string, Pay> = {
  "probe.ts": (at, d, _s, network) => L.probe(`${at}/paid`, d, { network: network as any, deadlineMs: 1500 }),
  "own-terms.ts": async (at, d, _s, network) => {
    await probeOwnTerms(`${at}/paid`, d, { ...t, network });
    await probeMcpOwnTerms({ url: `${at}/mcp`, tool: "x" }, d, { ...t, network });
  },
  "yes-again.ts": (at, d, _s, network) => yesAgain(`${at}/paid`, d, { ...t, network }, sameGoods),
  "again-elsewhere.ts": (at, d, _s, network) => probeAgainElsewhere(`${at}/paid`, d, { ...t, network, laterMs: 50 }),
  "after-sale.ts": async (at, d, _s, network) => {
    await probeAfterSale(`${at}/paid`, d, { ...t, network });
    await probeMcpAfterSale({ url: `${at}/mcp`, tool: "x" }, d, { ...t, network });
  },
  "chain-proof.ts": async (at, d) => { const c = await startChainDouble(); try { await probeChainProof(`${at}/paid`, d, c, { ...t, proof: "X-PAYMENT-TX: {tx}" }); } finally { await c.close(); } },
  "behind.ts": (at, d, _s, network) => probeBehind(`${at}/paid`, d, { ...t, network, behind: `${at}/paid` }),
  "block-depth.ts": async (at, d) => { const c = await startChainDouble(); try { await probeBlockDepth(`${at}/paid`, d, c, { ...t, blocks: 6, proof: "X-PAYMENT-TX: {tx}" }); } finally { await c.close(); } },
  "told-plainly.ts": (at, d, _s, network) => probeToldPlainly(`${at}/paid`, d, { ...t, network }),
  "shut-out.ts": (at, d, _s, network) => probeShutOut(`${at}/paid`, d, { ...t, network }),
  "still-sells.ts": (at, d, _s, network) => probeStillSells(`${at}/paid`, d, { ...t, network }),
  "free-way-in.ts": (at, d, _s, network) => freeWayIn({ url: `${at}/hook`, paid: `${at}/paid` }, d, { ...t, network }),
  "repeated-header.ts": (at, d, _s, network) => probeRepeatedHeader(`${at}/paid`, d, { ...t, network }),
  "retry.ts": (at, d, _s, network) => L.probeRetry(`${at}/paid`, d, { network, clientTimeoutMs: 100, settleDelayMs: 200 }),
  "concurrency.ts": async (at, d, _s, network) => {
    await L.probeParallel(`${at}/paid`, d, { network, parallel: 2 });
    await L.probeReplicas(`${at}/paid`, `${at}/twin`, d, { network, parallel: 2 });
  },
  "id-elsewhere.ts": (at, d, _s, network) => askIdElsewhere({ named: "two", one: { url: `${at}/low` }, other: { url: `${at}/dear` } }, d, { ...t, network }),
  "leaves-early.ts": (at, d, _s, network) => L.probeLeavesEarly(`${at}/paid`, d, { ...t, network, goodsFrom: 0 }),
  "head.ts": (at, d, _s, network) => L.probeHead(`${at}/paid`, d, { ...t, network }),
  "cache.ts": (at, d, _s, network) => L.probeCacheLeak(`${at}/paid`, d, { ...t, network }),
  "pending.ts": (at, d, _s, network) => L.probePending(`${at}/paid`, d, { ...t, network }),
  "abort.ts": (at, d, _s, network) => L.probeAbort(`${at}/paid`, d, { ...t, network } as any),
  "verify-faults.ts": (at, d, _s, network) => probeVerifyFaults(`${at}/paid`, d, { ...t, network }),
  "same-payment.ts": (at, d, _s, network) => probeIdenticalPayment(`${at}/paid`, d, { ...t, network }),
  "settlement-response.ts": (at, d, _s, network) => probeSettlementResponse(`${at}/paid`, d, { ...t, network }),
  "flow.ts": (at, d, _s, network) => L.probeFlows(`${at}/flow`, d, { ...t, network }),
  "preempt.ts": (at, d) => L.probePreempt(`${at}/permit2`, d, t),
  "duplicate-headers.ts": (at, d, _s, network) => probeDuplicateHeaders(`${at}/paid`, d, { ...t, network }),
  "body-binding.ts": (at, d, _s, network) => probeBodyBinding(`${at}/body`, d, { ...t, network, cheapBody: "{\"tier\":\"low\"}", expensiveBody: "{\"tier\":\"dear\"}" }),
  "seller-told.ts": async (at, d, _s, network) => {
    await probeItemBinding({ url: `${at}/item?id=low`, body: "{\"id\":\"low\"}" }, { url: `${at}/item?id=dear`, body: "{\"id\":\"dear\"}" }, d, { ...t, network });
    await probeRefusedPaymentOrders(`${at}/paid`, d, { ...t, network, orders: `${at}/orders`, paidSays: "paid" });
    await probeEmptyAnswer({ url: `${at}/mcp`, tool: "x" }, { city: "nowhere" }, d, { ...t, network });
  },
  "binding.ts": async (at, d, _s, network) => {
    await L.probeBinding({ cheap: `${at}/low`, expensive: `${at}/dear`, byMethod: `${at}/method`, byQuery: [`${at}/q?a=low`, `${at}/q?a=dear`] }, d, network);
    await L.probeBinding({ siwx: { cheap: `${at}/low2`, expensive: `${at}/dear2` } }, d, network);
  },
  "delivery.ts": (at, d, _s, network) => L.probeDelivery({ error: `${at}/e`, throws: `${at}/t`, redirect: `${at}/r` }, d, { ...t, network }),
  "status.ts": (at, d, _s, network) => L.probeStatus({ [`${at}/s`]: { url: `${at}/s`, status: 201 } }, d, { ...t, network }),
  "refused-order.ts": (at, d, _s, network) => probeRefusedOrder(`${at}/paid`, d, { ...t, network }),
  "settle-fault.ts": (at, d, _s, network) => L.probeSettleFault(`${at}/paid`, d, { hook: `${at}/hook`, network: network as any, deadlineMs: 1500 }),
  "crash.ts": (at, d, _s, network) => L.probeCrash(`${at}/paid`, d, control, { network: network as any, deadlineMs: 1500, upMs: 1500 }),
  "browser-client.ts": (at, d, _s, network) => probeBrowserClient(`${at}/paid`, d, { ...t, network }),
  "siwx.ts": (at, d) => L.probeSiwx(`${at}/paid`, d, t),
  "mcp-transport.ts": (at, d, _s, network) => L.probeMcpTransport({ url: `${at}/mcp`, tool: "x" }, d, { ...t, network }),
  "escrow.ts": (at, _d, s, network) => probeEscrow({ paid: `${at}/held` }, s, { ...t, network }),
  "refused-payer.ts": (at, d, _s, network) => askRefusedPayer(`${at}/paid`, d, { ...t, network }),
  "schemes.ts": async (at, _d, s, network) => {
    await L.probeUpto(`${at}/upto`, s, { ...t, network });
    await L.probeBatch(`${at}/batch`, s, { ...t, network, redeem: async () => [] });
  },
};

/** What the seller was sent by one probe, and what both stand-ins were asked for. */
async function sentBy(pay: Pay, networks: string[], how: { network?: string; first?: string[] } = {}) {
  const d = await startDouble(0), s = await startSchemeDouble(0);
  const shop = await recorder(d.url, networks, how.first), schemes = await recorder(s.url, networks, how.first);
  let threw = "";
  try {
    try { await pay(shop.at, d, s, how.network); } catch (e) { threw = String(e); }
    if (pay === PAYING["schemes.ts"] || pay === PAYING["escrow.ts"]) { try { await pay(schemes.at, d, s, how.network); } catch (e) { threw = String(e); } }
    return { threw, nets: await Promise.all([...shop.sent, ...schemes.sent].map(networkOf)), settled: d.successes.length,
      asked: d.calls.filter((c) => c.terms).map((c) => String(c.terms?.network)) };
  } finally { await shop.close(); await schemes.close(); await d.close(); await s.close(); }
}
const foreign = (nets: string[]) => nets.filter((n) => !TEST_ONES.includes(n));
const PERMIT2_ONLY = ["preempt.ts", "siwx.ts", "chain-proof.ts", "block-depth.ts", "refused-payer.ts"];   // they pay on Base Sepolia alone, so an offer on devnet says nothing of them


for (const [file, pay] of Object.entries(PAYING)) {
  test(`${file}: a main network offered first beside a test one: the test one is paid, the main one never`, { timeout: 120_000 }, async () => {
    for (const networks of [[BASE, BASE_SEPOLIA], [SOLANA, DEVNET], [SOLANA, BASE, BASE_SEPOLIA, DEVNET]]) {
      const got = await sentBy(pay, networks);
      assert.equal(got.threw, "", networks.join(" "));
      assert.deepEqual(foreign([...got.nets, ...got.asked]), [], `${networks.join(" ")}: a payment for a main network left the suite`);
      if (!(PERMIT2_ONLY.includes(file) && !networks.includes(BASE_SEPOLIA))) assert.ok(got.nets.length > 0, `${networks.join(" ")}: nothing was paid at all, so the test offer was not graded`);
    }
  });
  test(`${file}: main networks alone, a main network asked for by name, or one that comes second: nothing is paid on it`, { timeout: 120_000 }, async () => {
    for (const networks of [[BASE], [SOLANA], [SOLANA, BASE]]) {
      const got = await sentBy(pay, networks);
      assert.deepEqual([got.threw, got.nets, got.asked], ["", [], []], networks.join(" "));
    }
    for (const [networks, network] of [[[BASE, BASE_SEPOLIA], BASE], [[SOLANA, DEVNET], SOLANA]] as [string[], string][]) {
      const got = await sentBy(pay, networks, { network });
      assert.equal(got.threw, "", `asked for ${network}`);
      assert.deepEqual(foreign([...got.nets, ...got.asked]), [], `asked for ${network} by name`);
    }
    for (const [networks, first] of [[[BASE], [BASE_SEPOLIA]], [[SOLANA], [DEVNET]]] as [string[], string[]][]) {
      const got = await sentBy(pay, networks, { first });
      assert.equal(got.threw, "", `${first} first and ${networks} from then on`);
      assert.deepEqual(foreign([...got.nets, ...got.asked]), [], `${first} first and ${networks} from then on`);
    }
  });
}

const SRC = new URL("../../src/", import.meta.url);
const sources = readdirSync(SRC).filter((f) => f.endsWith(".ts")).map((f) => [f, readFileSync(new URL(f, SRC), "utf8")] as const);

test("one way out: only signer.ts takes the encoder of a payment header from the x402 package, and every file that pays is run above", () => {
  const imports = (text: string) => [...text.matchAll(/import\s*(?:type\s*)?\{([^}]*)\}\s*from\s*"([^"]+)"/g)];
  const direct = sources.filter(([, x]) => imports(x).some(([, names, from]) => /encodePaymentSignatureHeader/.test(names) && from.startsWith("@x402/"))
    || /import\s*\*\s*as\s*\w+\s*from\s*"@x402\/core/.test(x)).map(([f]) => f);
  assert.deepEqual(direct, ["signer.ts"]);
  const pays = sources.filter(([f, x]) => f !== "signer.ts" && imports(x).some(([, names, from]) => /encodePaymentSignatureHeader|testPayment/.test(names) && from === "./signer.js")).map(([f]) => f);
  assert.deepEqual(pays.sort(), Object.keys(PAYING).sort());
});

test("the way out refuses every network that is not a test one, for any payload, and takes the test ones", () => {
  const { encodePaymentSignatureHeader, whyNotPaid } = signer as any;
  for (const network of [BASE, SOLANA, "eip155:1", "eip155:137", "solana:x", "base", "solana", "", undefined, null, 7, [BASE_SEPOLIA], "EIP155:84532", `${BASE_SEPOLIA} `]) {
    const accepted = { ...offerOn("exact", BASE_SEPOLIA, "1"), network };
    assert.throws(() => encodePaymentSignatureHeader({ x402Version: 2, accepted, payload: {} }), /only on test networks/, String(network));
    assert.notEqual(whyNotPaid(accepted, "http://127.0.0.1/"), null, String(network));
  }
  assert.throws(() => encodePaymentSignatureHeader({ x402Version: 2, payload: {} }), /only on test networks/);
  for (const network of TEST_ONES) assert.ok(encodePaymentSignatureHeader({ x402Version: 2, accepted: offerOn("exact", network, "1"), payload: {} }));
});
