// XC-409: a paid run buys a run and nothing else. It grades what a caller can grade free, with the same verdicts, at one
// price for pass and fail and for any caller. The real handler and tier in front of the facilitator double; loopback, no key.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, test } from "node:test";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { declareDiscoveryExtension } from "@x402/extensions/bazaar";
import { probeMalformedHeader, probeUnpaidHead, startDouble, type Result } from "x402-conformance-svm";
import { handler, setPaidTier } from "../src/http.js";
import { ASSESSES, BASE_SEPOLIA, SOLANA_DEVNET, clearFreeRunCache, createPaidTier, paidConfigFromEnv, type PaidTier } from "../src/paid.js";
import { PERMISSION_PATH } from "../src/permission.js";

const servers: Server[] = [];
async function listen(f: (q: IncomingMessage, r: ServerResponse) => void): Promise<string> {
  const s = createServer(f);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);

/** A seller whose offer is right, or wrong in one place: its amount is no whole number of atomic units (P4). It asks
 * for USDC on an EVM chain and describes itself for a listing, and its origin serves the record that allows R16a and R24:
 * so the paid run grades every check it can grade without a facilitator. */
async function seller(amount: string): Promise<string> {
  const origin: string = await listen((q, r) => {
    if (q.url === PERMISSION_PATH) {
      r.writeHead(200, { "content-type": "application/json" });
      return void r.end(JSON.stringify({ origin, checks: { R16a: ["HEAD"], R24: ["GET"] }, purpose: "XC-409",
        authorised_by: "this test", expires: new Date(Date.now() + 3_600_000).toISOString() }));
    }
    const offer = { x402Version: 2, error: "payment required", resource: { url: `${origin}/paid`, description: "a page", mimeType: "text/plain" },
      accepts: [{ scheme: "exact", network: BASE_SEPOLIA, amount, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }],
      extensions: declareDiscoveryExtension({ method: "GET", input: { q: "a" }, output: { example: { ok: true } },
        inputSchema: { type: "object", properties: { q: { type: "string" } } } } as any) };
    r.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader(offer as any) });
    r.end("{}");
  });
  return origin;
}

let base = "", passes = "", fails = "", tier: PaidTier, rows: unknown[] = [];
const settled: any[] = [];   // the requirements of every /settle the facilitator was asked for
let double: Awaited<ReturnType<typeof startDouble>>;
before(async () => {
  double = await startDouble(0);
  base = await listen(handler);
  [passes, fails] = [await seller("10000"), await seller("1.5")];
  // the double as the facilitator, and in front of it a pair of eyes: the double itself keeps no amount
  const facilitator = await listen(async (q, r) => {
    let body = "";
    try { for await (const c of q) body += c; } catch { return; }
    if (q.url === "/settle") settled.push(JSON.parse(body).paymentRequirements);
    const a = await fetch(`${double.url}${q.url}`, { method: q.method, headers: { "content-type": "application/json" }, ...(body ? { body } : {}) });
    r.writeHead(a.status, { "content-type": "application/json" });
    r.end(await a.text());
  });
  const record = await listen((_q, r) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify({ rows })); });
  tier = await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: facilitator, X402_PAID_NETWORKS: SOLANA_DEVNET,
    X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: `${record}/rows.json` })!);
  setPaidTier(tier);
});
after(async () => {
  setPaidTier(null);
  clearFreeRunCache();
  await double.close();
  for (const s of servers) { s.closeAllConnections(); s.close(); }
});

const routeOf = (origin: string) => `${base}/full-run?url=${encodeURIComponent(`${origin}/paid`)}`;
/** The offer the paid route makes for a run on this address, to a caller with these headers. */
async function offered(origin: string, headers: Record<string, string> = {}): Promise<any> {
  const r = await fetch(routeOf(origin), { headers });
  assert.equal(r.status, 402, "outside the six months every caller is asked to pay");
  return decodePaymentRequiredHeader(r.headers.get("payment-required")!);
}
/** Pay what was asked: the run's results, and what the facilitator was told to settle. */
async function bought(origin: string): Promise<{ results: Result[]; settled: any }> {
  const { accepts, resource } = await offered(origin);
  const from = settled.length;
  const r = await fetch(routeOf(origin), { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource,
    accepted: accepts[0], payload: { transaction: randomBytes(160).toString("base64") } } as any) } });
  const body: any = await r.json();
  assert.equal(r.status, 200, JSON.stringify(body));
  assert.equal(decodePaymentResponseHeader(r.headers.get("payment-response")!).success, true);
  assert.equal(settled.length, from + 1, "one run, one settlement");
  return { results: body.results, settled: settled[from] };
}
/** What a caller starts alone and pays nothing for: the free check of the same service, and the two probes of the package. */
async function free(origin: string): Promise<Result[]> {
  const r = await fetch(`${base}/mcp`, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "x402_check_payment_required", arguments: { url: `${origin}/paid` } } }) });
  const { result }: any = await r.json();
  const allowed = { operatorPermission: "my own server" };
  return [...result.structuredContent.results, ...await probeUnpaidHead(`${origin}/paid`, allowed as any),
    ...await probeMalformedHeader(`${origin}/paid`, { calls: [] }, allowed)];
}
const verdicts = (rs: Result[]) => rs.map((r) => `${r.check.split(" ")[0]} ${r.status ?? (r.pass ? "pass" : "fail")}`).sort();

test("a paid run and the free tools give the same checks and verdicts on an address that passes and on one that fails", async () => {
  for (const [origin, p4] of [[passes, "pass"], [fails, "fail"]] as const) {
    const paid = verdicts((await bought(origin)).results), alone = verdicts(await free(origin));
    assert.deepEqual(paid, alone);
    assert.ok(paid.includes(`P4 ${p4}`), `${p4}: ${paid.join(", ")}`);
    assert.deepEqual(paid.map((v) => v.split(" ")[0]).sort(), `${ASSESSES.get} ${ASSESSES.permission}`.split(" ").sort(), "all it can grade");
  }
});

test("a run that fails is asked and settled at the same price as one that passes", async () => {
  const [a, b] = [await offered(passes), await offered(fails)];
  assert.deepEqual(b.accepts, a.accepts);
  const [good, bad] = [await bought(passes), await bought(fails)];
  assert.ok(good.settled?.amount, "the facilitator was told an amount");
  assert.deepEqual(bad.settled, good.settled);
  assert.equal(good.settled.amount, a.accepts[0].amount);
});

test("any caller is offered the same terms, listed or not, outside the six months", async () => {
  clearFreeRunCache();
  rows = [];
  const stranger = await offered(passes);
  // the same address, now of a listed project whose six months are over; and callers that say who they are
  rows = [{ slug: "listed", site: passes, tier: "full-suite-self-hosted", program_start: day(-200), program_end: day(-1) }];
  clearFreeRunCache();
  for (const headers of [{}, { "user-agent": "the listed project" }, { origin: passes }, { "x-forwarded-for": "203.0.113.7" }] as Record<string, string>[]) {
    assert.deepEqual((await offered(passes, headers)).accepts, stranger.accepts, JSON.stringify(headers));
  }
});
