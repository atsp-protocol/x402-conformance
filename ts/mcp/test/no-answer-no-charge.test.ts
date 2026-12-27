// XC-432: a hosted run costs nothing when the address gives no answer at all. The real handler, tier and SDK, in front of a
// facilitator that counts. Loopback, no key, no chain. Each rule is written once and run over the route and over the tool.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "x402-conformance-svm";
import { CODE_HEADER, CODE_META, FIELDS_META } from "../src/charge.js";
import { handler, installGuard, setPaidTier, setResolveForTests, setSendForTests } from "../src/http.js";
import { PAID_TOOL, SOLANA_DEVNET, createPaidTier, paidConfigFromEnv, setRunQueue, type PaidTier } from "../src/paid.js";
import { RunQueue } from "../src/queue.js";

const clientFetch = globalThis.fetch;
const servers: Server[] = [];
async function listen(f: (q: IncomingMessage, r: ServerResponse) => void): Promise<string> {
  const s = createServer(f);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
const double = await startDouble(0);
after(async () => { setPaidTier(null); await double.close(); for (const s of servers) { s.closeAllConnections(); s.close(); } });

// --- the facilitator: it settles whatever it is asked to, and drops the line when the test says so ---
let settles: string[] = [], drop = 0;   // the amount of each settlement asked for
const TX = "5".repeat(64);
const facilitator = await listen(async (q, r) => {
  let text = "";
  try { for await (const part of q) text += part; } catch { return; }
  const json = (o: unknown) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
  if (q.url === "/supported") return json(await (await clientFetch(`${double.url}/supported`)).json());
  if (q.url === "/verify") return json({ isValid: true, payer: "payer-of-the-test" });
  settles.push(JSON.parse(text).paymentRequirements.amount);
  if (drop > 0) { drop--; return void q.socket.destroy(); }
  json({ success: true, transaction: TX, network: SOLANA_DEVNET, payer: "payer-of-the-test" });
});

// --- the addresses a buyer names: one that hangs up without a word, one that answers, one that answers the first request alone ---
let asked = 0;
const mute = `${await listen((q) => { asked++; q.socket.destroy(); })}/paid`;
const wrong = `${await listen((_q, r) => { r.writeHead(200); r.end("free"); })}/paid`;
const fine = `${await listen((q, r) => {
  const offer = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
  const terms = { x402Version: 2, resource: { url: `http://${q.headers.host}${q.url}` }, accepts: [offer] };
  r.writeHead(q.url === "/paid" ? 402 : 404, { "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(terms)).toString("base64") }); r.end("{}");
})}/paid`;
const once = `${await listen((q, r) => { if (q.url !== "/paid") return void q.socket.destroy(); r.writeHead(200); r.end("free"); })}/paid`;

const base = await listen(handler);
let tier: PaidTier;
async function fresh(): Promise<void> {
  globalThis.fetch = clientFetch;
  settles = []; drop = 0; asked = 0;
  setRunQueue(new RunQueue(4, 5_000));
  tier = await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: facilitator, X402_PAID_NETWORKS: SOLANA_DEVNET,
    X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!);
  setPaidTier(tier);
}
const payment = () => ({ x402Version: 2, resource: { url: "https://mcp.x402-conformance.invalid/full-run", description: "", mimeType: "application/json" },
  accepted: tier.requirements[0], payload: { transaction: randomBytes(160).toString("base64") } });
type Pay = ReturnType<typeof payment>;
interface Answer { served: boolean; offer: boolean; error: string; fields: any; text: string }
type Way = (aim: string, by: { pay?: Pay; code?: string }) => Promise<Answer>;
const route: Way = async (aim, { pay, code }) => {
  const r = await clientFetch(`${base}/full-run?url=${encodeURIComponent(aim)}`, { headers: { ...(pay ? { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(pay as any) } : {}),
    ...(code ? { [CODE_HEADER]: code } : {}) } });
  const text = await r.text(), body = JSON.parse(text);
  if (![200, 403, 409].includes(r.status)) assert.equal(r.status, 422, text);   // 403: a code that is used up
  return { served: r.status === 200, offer: r.headers.has("payment-required"), error: body.error ?? "", fields: body, text };
};
const tool: Way = async (aim, { pay, code }) => {
  const r = await clientFetch(`${base}/mcp`, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: PAID_TOOL, arguments: { url: aim },
      _meta: { ...(pay ? { "x402/payment": pay } : {}), ...(code ? { [CODE_META]: code } : {}) } } }) });
  const { result }: any = await r.json();
  return { served: result.isError !== true, offer: Array.isArray(result.structuredContent?.accepts), error: result.structuredContent?.error ?? "",
    fields: result._meta?.[FIELDS_META] ?? {}, text: result.content[0].text };
};

// --- the rules ---
async function noAnswer(way: Way): Promise<void> {
  await fresh();
  const a = await way(mute, { pay: payment() });
  assert.deepEqual([a.served, a.offer, a.fields.state, a.fields.retry_same_payment, a.fields.transaction], [false, false, "not_charged", true, null], a.text);
  assert.match(a.error, /the address gave no answer \(the connection was closed before an answer\): nothing was graded and nothing was charged/);
  assert.deepEqual([settles, asked], [[], 1], "nothing settled, and no permission record asked for");
  // an address our own guard refuses gets no request: that is no answer either
  setResolveForTests(async () => ["10.0.0.1"]);
  setSendForTests((url, init) => clientFetch(url, init));
  const direct = globalThis.fetch;
  installGuard();
  const guarded = globalThis.fetch;
  globalThis.fetch = ((u: any, i: any) => String(u?.url ?? u).startsWith(facilitator) ? direct(u, i) : guarded(u, i)) as typeof fetch;
  try {
    const b = await way("https://shop.example/paid", { pay: payment() });
    assert.deepEqual([b.served, b.fields.state, settles], [false, "not_charged", []], b.text);
    assert.match(b.error, /nothing was graded and nothing was charged/);
  } finally { globalThis.fetch = direct; }
}
async function firstDecides(way: Way): Promise<void> {
  await fresh();
  const a = await way(once, { pay: payment() });   // the second request, for the permission record, is cut off
  assert.deepEqual([a.served, settles.length], [true, 1], a.text);
  const report = JSON.parse(a.text.slice(a.text.indexOf('{\n "schema"') >= 0 ? a.text.indexOf('{\n "schema"') : 0));
  const later = report.results.find((r: any) => r.check.startsWith("R16a"));
  assert.deepEqual([later.status, later.pass, later.detail.not_run], ["unsupported", false, true], "named, and not graded");
}
async function onePrice(way: Way): Promise<void> {
  await fresh();
  const bad = await way(wrong, { pay: payment() }), good = await way(fine, { pay: payment() });
  assert.deepEqual([bad.served, good.served], [true, true]);
  assert.match(bad.text, /"failed_ids":\s*\[\s*"P1"/);
  assert.match(good.text, /"failed":\s*0/);
  assert.deepEqual(settles, ["10000", "10000"]);
}
async function codeSurvives(way: Way): Promise<void> {
  await fresh();
  const p = payment();
  drop = 1;   // the answer to the first settlement is lost, so its outcome is not known and the payment is sent again
  assert.equal((await way(fine, { pay: p })).fields.state, "unknown");
  const { code } = (await way(fine, { pay: p })).fields;
  assert.match(code, /^[0-9a-f]{32}$/);
  const a = await way(mute, { code });
  assert.deepEqual([a.served, a.fields.state, a.fields.code], [false, "not_charged", code], a.text);
  assert.match(a.error, /gave no answer.*the code is still good/s);
  assert.doesNotMatch(a.error, /does not use the payment|send it again/, "the payment behind a code was charged long ago");
  assert.equal((await way(fine, { code })).served, true);
  assert.equal((await way(fine, { code })).served, false, "one run for one code");
}
async function samePayment(way: Way): Promise<void> {
  await fresh();
  const p = payment();
  assert.equal((await way(mute, { pay: p })).served, false);
  assert.equal((await way(mute, { pay: p })).fields.state, "not_charged");
  assert.deepEqual([(await way(fine, { pay: p })).served, settles.length], [true, 1]);
}
async function whatBecomes(way: Way): Promise<void> {
  await fresh();
  const { error } = await way(mute, { pay: payment() });
  for (const words of [/does not use the payment/, /ends by itself at its validBefore/, /blockhash on Solana/, /send it again, for this address or another one/]) assert.match(error, words);
}
async function whereToLook(way: Way): Promise<void> {
  await fresh();
  const p = payment();
  assert.equal((await way(fine, { pay: p })).served, true);
  const a = await way(fine, { pay: p });
  assert.deepEqual([a.served, a.fields.state, settles.length], [false, "settled", 1], a.text);
  assert.match(a.error, /nonce of your own authorization at the token's contract/);
  assert.match(a.error, /on Solana for the transaction you signed/);
}

test("an address that gives no answer is told so and nothing is settled", () => noAnswer(route));
test("the first answer decides: a later request without one is named in the result and the run is charged", () => firstDecides(route));
test("a run that fails is settled at the same price as one that passes", () => onePrice(route));
test("a code is not used up by an address that gives no answer", () => codeSurvives(route));
test("the same payment can be sent again for another address while it is valid", () => samePayment(route));
test("the answer says what becomes of the payment that was not settled", () => whatBecomes(route));
test("a payment that was settled and is sent again is told where to look for it", () => whereToLook(route));
test("the paid tool keeps each of these rules as the route does", async () => {
  for (const rule of [noAnswer, firstDecides, onePrice, codeSurvives, samePayment, whatBecomes, whereToLook]) await rule(tool);
});
