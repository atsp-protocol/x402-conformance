// XC-405: nobody is charged for a paid run without a run, and no lost answer makes a buyer pay twice. The real handler,
// the real tier and the real SDK, in front of a facilitator whose every word the test chooses. Loopback, no key, no chain.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "x402-conformance-svm";
import { ANSWER_MARGIN_MS, CODE_HEADER, CODE_META, FACILITATOR_TIMEOUT_MS, FRONT_ANSWER_MS, PAID_TOTAL_MS, Payments,
  SETTLE_CALLS, pay } from "../src/charge.js";
import { handler, installGuard, setPaidTier, setResolveForTests, setSendForTests } from "../src/http.js";
import { PAID_TOOL, SOLANA_DEVNET, createPaidTier, paidConfigFromEnv, setRunQueue, type PaidTier } from "../src/paid.js";
import { RunQueue, queueFromEnv } from "../src/queue.js";

const clientFetch = globalThis.fetch;
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const servers: Server[] = [];
async function listen(f: (q: IncomingMessage, r: ServerResponse) => void): Promise<string> {
  const s = createServer(f);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
const double = await startDouble(0);
after(async () => { setPaidTier(null); await double.close(); for (const s of servers) { s.closeAllConnections(); s.close(); } });

// --- the facilitator: one word for each call to /settle, the last one kept ---
type Word = "ok" | "drop" | "hang" | "html502" | "ok503" | "text" | "cut" | "pending" | { refuse: string; status?: number; named?: boolean };
const TX = "5".repeat(64);
let settleWords: Word[] = ["ok"], verifyReason: string | null = null, verifies = 0, settles = 0;
const facilitator = await listen(async (q, r) => {
  try { for await (const _ of q) { /* read */ } } catch { return; }
  const json = (status: number, o: unknown) => { r.writeHead(status, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
  if (q.url === "/supported") return json(200, await (await clientFetch(`${double.url}/supported`)).json());
  if (q.url === "/verify") { verifies++; return json(200, verifyReason ? { isValid: false, invalidReason: verifyReason } : { isValid: true, payer: "payer-of-the-test" }); }
  settles++;
  const w = settleWords.length > 1 ? settleWords.shift()! : settleWords[0];
  const ok = { success: true, transaction: TX, network: SOLANA_DEVNET, payer: "payer-of-the-test" };
  if (w === "ok") return json(200, ok);
  if (w === "drop") return void q.socket.destroy();
  if (w === "hang") return;
  if (w === "html502") { r.writeHead(502, { "content-type": "text/html" }); return void r.end("<html>Bad Gateway</html>"); }
  if (w === "ok503") return json(503, ok);
  if (w === "text") { r.writeHead(200, { "content-type": "text/html" }); return void r.end("<html>later</html>"); }
  if (w === "cut") { r.writeHead(200, { "content-type": "application/json" }); return void r.end(JSON.stringify(ok).slice(0, 40)); }
  if (w === "pending") return json(200, { success: false, errorReason: "settlement_pending", transaction: TX, network: SOLANA_DEVNET });
  return json(w.status ?? 200, { success: false, errorReason: w.refuse, transaction: w.named ? TX : "", network: SOLANA_DEVNET });
});

// --- the target of the runs, and the hosted server ---
let runs = 0, targetDelay = 0;
const target = await listen(async (q, r) => { if (q.url?.startsWith("/paid")) { runs++; await sleep(targetDelay); } r.writeHead(404); r.end(); });
const base = await listen(handler);
let aim = `${target}/paid`;   // what a run is asked to check
let tier: PaidTier, clock = 0, queue: RunQueue;
async function fresh(limits: { totalMs?: number; facilitatorTimeoutMs?: number } = {}): Promise<void> {
  globalThis.fetch = clientFetch;
  settleWords = ["ok"]; verifyReason = null; verifies = settles = runs = targetDelay = clock = 0;
  setRunQueue(queue = new RunQueue(4, 5_000));
  tier = await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: facilitator, X402_PAID_NETWORKS: SOLANA_DEVNET,
    X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!,
    { now: () => Date.now() + clock, ...limits });
  setPaidTier(tier);
}

// --- a buyer, over the route and over the tool; both answers in one shape ---
interface Answer { served: boolean; status: number | null; offer: boolean; fields: any; error: string; receipt: string | null }
const payment = () => ({ x402Version: 2, resource: { url: "https://mcp.x402-conformance.invalid/full-run", description: "", mimeType: "application/json" },
  accepted: tier.requirements[0], payload: { transaction: randomBytes(160).toString("base64"), note: "a second member" } });
type Pay = ReturnType<typeof payment>;
const pick = (o: any) => o && "state" in o ? { state: o.state, transaction: o.transaction, retry_same_payment: o.retry_same_payment,
  retry_after_s: o.retry_after_s, code: o.code, valid_until: o.valid_until } : null;
async function route(p: Pay | null, more: { code?: string; signal?: AbortSignal; header?: string } = {}): Promise<Answer> {
  const headers: Record<string, string> = {};
  if (p) headers["PAYMENT-SIGNATURE"] = more.header ?? encodePaymentSignatureHeader(p as any);
  if (more.code) headers[CODE_HEADER] = more.code;
  const r = await clientFetch(`${base}/full-run?url=${encodeURIComponent(aim)}`, { headers, signal: more.signal });
  const body: any = await r.json(), offer = r.headers.get("payment-required");
  if (body?.retry_after_s) assert.equal(r.headers.get("retry-after"), String(body.retry_after_s));
  return { served: r.status === 200, status: r.status, offer: !!offer, fields: pick(body),
    error: body.error ?? (offer ? decodePaymentRequiredHeader(offer).error ?? "" : ""), receipt: r.headers.get("payment-response") };
}
async function tool(p: Pay | null, more: { code?: string; signal?: AbortSignal } = {}): Promise<Answer> {
  const _meta = { ...(p ? { "x402/payment": p } : {}), ...(more.code ? { [CODE_META]: more.code } : {}) };
  const r = await clientFetch(`${base}/mcp`, { method: "POST", signal: more.signal, headers: { "content-type": "application/json",
    accept: "application/json, text/event-stream" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call",
      params: { name: PAID_TOOL, arguments: { url: aim }, _meta } }) });
  const { result }: any = await r.json();
  return { served: result.isError !== true, status: null, offer: Array.isArray(result.structuredContent?.accepts),
    fields: pick(result._meta?.["x402-conformance/payment-state"]), error: result.structuredContent?.error ?? "",
    receipt: result._meta?.["x402/payment-response"]?.transaction ?? null };
}
type Way = typeof route | typeof tool;
const LOST: Word[] = ["drop", "hang", "html502", "ok503", "text", "cut"];

// --- the rules, each written once and used for the route and for the tool ---
async function lateRun(way: Way): Promise<void> {
  await fresh({ totalMs: 300 });
  // the hosted guard is what ends an open request: the target answers never, and hears that the connection was dropped
  let opened = 0, ended = 0;
  aim = "https://shop.example/paid";
  setResolveForTests(async () => ["93.184.216.34"]);
  setSendForTests((url, init) => url.origin === facilitator ? clientFetch(url, init) : new Promise((_, no) => {
    opened++; init.signal?.addEventListener("abort", () => { ended++; no(init.signal.reason); }); }));
  installGuard();
  try {
    const a = await way(payment());
    assert.equal(a.served, false); assert.equal(a.offer, false);
    assert.match(a.error, /^not charged: the run did not end in time/);
    assert.equal(a.fields.state, "not_charged");
    assert.equal(opened, 1); assert.equal(ended, 1, "the open request is ended");
    assert.equal(queue.active, 0, "the place in the queue is free");
    await sleep(200);
    assert.equal(settles, 0);
    // the time counts the wait too: with every place taken, the run never starts and its place in the line is gone
    setRunQueue(queue = new RunQueue(1, 5_000));
    let free = () => {};
    const holder = queue.run(() => new Promise<void>((ok) => { free = ok; }));
    const b = await way(payment());
    assert.equal(b.fields.state, "not_charged"); assert.equal(queue.queued, 0); assert.equal(opened, 1);
    free(); await holder;
    assert.equal(settles, 0);
  } finally { globalThis.fetch = clientFetch; aim = `${target}/paid`; }
}
async function callerLeaves(way: Way): Promise<void> {
  await fresh();
  targetDelay = 400;
  const p = payment(), c = new AbortController();
  const left = way(p, { signal: c.signal }).then(() => "answered", () => "left");
  while (!runs) await sleep(5);
  c.abort();
  assert.equal(await left, "left");
  await sleep(700);
  assert.equal(settles, 0, "a caller who has left is not charged");
  assert.equal(tier.payments.dump(), "[]");
  targetDelay = 0;
  assert.equal((await way(p)).served, true, "the payment was not used up");
}
async function noAnswer(way: Way): Promise<void> {
  for (const w of LOST) {
    await fresh({ facilitatorTimeoutMs: 250 });
    settleWords = [w];
    const a = await way(payment());
    assert.equal(a.served, false, `${w}`); assert.equal(a.offer, false, `${w}: an offer invites a second payment`);
    assert.equal(a.fields.state, "unknown", `${w}`);
    assert.equal(a.fields.retry_same_payment, true); assert.ok(a.fields.retry_after_s > 0);
    assert.match(a.error, /not known: do not make a second payment/); assert.match(a.error, /transaction or at your balance/);
    assert.doesNotMatch(a.error, /fail/i);
  }
}
async function pending(way: Way): Promise<void> {
  await fresh();
  settleWords = ["pending"];
  const a = await way(payment());
  assert.equal(a.offer, false);
  assert.equal(a.fields.state, "unknown"); assert.equal(a.fields.transaction, TX);
}
async function settledAgain(way: Way): Promise<void> {
  await fresh();
  settleWords = ["drop", "drop", "ok"];
  const p = payment();
  assert.equal((await way(p)).fields.state, "unknown");
  assert.equal((await way(p)).fields.state, "unknown", "still no answer: it stays unknown");
  const c = await way(p);
  assert.equal(c.fields.state, "settled"); assert.equal(c.fields.transaction, TX); assert.match(c.fields.code, /^[0-9a-f]{32}$/);
  assert.equal(c.offer, false); assert.equal(runs, 1, "one run, three tries to settle"); assert.equal(settles, 3); assert.equal(verifies, 1);
}
async function refusedAfterUnknown(way: Way): Promise<void> {
  for (const refuse of ["invalid_exact_evm_transaction_failed", "invalid_exact_evm_payload_authorization_valid_before", "invalid_upto_svm_channel_already_open"]) {
    for (const status of [200, 400]) {
      await fresh();
      settleWords = ["drop", { refuse, status }];
      const p = payment();
      assert.equal((await way(p)).fields.state, "unknown");
      const b = await way(p);
      assert.equal(b.fields.state, "unknown", `${refuse} ${status}`); assert.equal(b.offer, false);
    }
    // inside one settlement: the SDK asks again by itself after a pending answer and shows only the refusal
    await fresh();
    settleWords = ["pending", { refuse }];
    const c = await way(payment());
    assert.equal(settles, 2);
    assert.equal(c.fields.state, "unknown", `pending, then ${refuse}`); assert.equal(c.fields.transaction, TX); assert.equal(c.offer, false);
  }
}
async function nonceUsed(way: Way): Promise<void> {
  for (const refuse of ["duplicate_settlement", "invalid_exact_evm_nonce_already_used"]) {
    await fresh();
    settleWords = ["drop", { refuse }];
    const p = payment();
    assert.equal((await way(p)).fields.state, "unknown");
    const b = await way(p);
    assert.equal(b.fields.state, "settled", refuse); assert.ok(b.fields.code); assert.equal(b.offer, false);
  }
}
async function elsewhere(way: Way): Promise<void> {
  for (const where of ["verify", "settle"]) {
    await fresh();
    if (where === "verify") verifyReason = "invalid_exact_evm_nonce_already_used"; else settleWords = [{ refuse: "duplicate_settlement" }];
    const a = await way(payment());
    assert.equal(a.served, false); assert.equal(a.offer, false, where);
    assert.equal(a.fields.state, "settled", where); assert.equal(a.fields.code, null, "this server did not charge it: no code");
    assert.equal(a.fields.retry_same_payment, false);
  }
}
async function whileRunning(way: Way): Promise<void> {
  await fresh();
  targetDelay = 300;
  const p = payment(), first = way(p);
  while (!runs) await sleep(5);
  // the same payment with its members in another order is the same payment
  const twin = JSON.parse(JSON.stringify({ payload: Object.fromEntries(Object.entries(p.payload).reverse()), accepted: p.accepted,
    resource: p.resource, x402Version: 2 }));
  assert.notEqual(JSON.stringify(twin.payload), JSON.stringify(p.payload));
  for (const again of [p, twin]) {
    const b = await way(again);
    assert.equal(b.served, false); assert.equal(b.offer, false);
    assert.equal(b.fields.state, "running"); assert.equal(b.fields.retry_same_payment, true); assert.ok(b.fields.retry_after_s > 0);
  }
  assert.equal(verifies, 1, "refused before it is verified");
  assert.equal((await first).served, true);
  assert.equal(runs, 1); assert.equal(settles, 1);
}
async function afterSettled(way: Way): Promise<string> {
  await fresh();
  const p = payment();
  const a = await way(p);
  assert.equal(a.served, true); assert.ok(a.receipt);
  const b = await way(p), c = await way(p);
  for (const x of [b, c]) {
    assert.equal(x.served, false); assert.equal(x.offer, false); assert.equal(x.fields.state, "settled");
    assert.equal(x.fields.transaction, null, "none is held"); assert.ok(Date.parse(x.fields.valid_until) > Date.now());
  }
  assert.match(b.fields.code, /^[0-9a-f]{32}$/); assert.equal(c.fields.code, b.fields.code, "one payment, one code");
  assert.ok(b.error.includes(CODE_HEADER) && b.error.includes(CODE_META), "the words say where the code goes");
  assert.deepEqual([verifies, runs, settles], [1, 1, 1]);
  return b.fields.code;
}
async function codeBuysOne(way: Way): Promise<void> {
  const code = await afterSettled(way);
  const before = [verifies, settles];
  // two at once: one is served
  targetDelay = 200;
  const both = await Promise.all([way(null, { code }), way(null, { code })]);
  assert.deepEqual(both.map((x) => x.served).sort(), [false, true]);
  assert.equal(both.find((x) => !x.served)!.fields.state, "running");
  assert.equal(runs, 2);
  const third = await way(null, { code });
  assert.equal(third.served, false); assert.equal(third.offer, false); assert.equal(runs, 2);
  assert.deepEqual([verifies, settles], before, "no payment is asked for or made");
}
async function badCodes(way: Way): Promise<void> {
  const code = await afterSettled(way);
  for (const bad of ["0".repeat(32), code.slice(1), `${code}0`, "x"]) {
    const a = await way(null, { code: bad });
    assert.equal(a.served, false); assert.equal(a.offer, false); assert.equal(a.fields.state, "not_charged"); assert.match(a.error, /code/);
  }
  clock = 599_000;
  targetDelay = 0;
  assert.equal(tier.payments.byCode(code) !== undefined, true);
  clock = 600_001;
  assert.equal((await way(null, { code })).served, false, "ten minutes are over");
  assert.equal(runs, 1);
}
async function forgotten(way: Way): Promise<void> {
  await fresh();
  settleWords = [{ refuse: "invalid_transaction_state" }, "ok"];
  const p = payment();
  const a = await way(p);
  assert.equal(a.offer, true, "nothing was charged: a new offer is right"); assert.equal(a.fields.state, "not_charged");
  assert.match(a.error, /invalid_transaction_state/);
  assert.equal(tier.payments.dump(), "[]");
  assert.equal((await way(p)).served, true);
  await fresh();
  verifyReason = "insufficient_funds";
  assert.equal((await way(payment())).offer, true);
  assert.equal(tier.payments.dump(), "[]"); assert.equal(runs, 0);
}

test("a paid request's total time is shorter than the front's by the longest settlement and a margin", async () => {
  const front = await import(new URL("../../../../deploy/cloudflare/mcp-container/src/front.mjs", import.meta.url).href);
  assert.equal(FRONT_ANSWER_MS, front.ANSWER_TIMEOUT_MS, "charge.ts and front.mjs moved apart");
  assert.equal(PAID_TOTAL_MS, front.ANSWER_TIMEOUT_MS - SETTLE_CALLS * FACILITATOR_TIMEOUT_MS - ANSWER_MARGIN_MS);
  assert.ok(ANSWER_MARGIN_MS >= 5_000);
  assert.equal(new Payments().limits.totalMs, PAID_TOTAL_MS);
  assert.ok(queueFromEnv({}).maxWaitMs < PAID_TOTAL_MS, "a run that waited longest can still start");
});
test("a run that reaches its total time is stopped, frees its place, settles nothing and says that nothing was charged", () => lateRun(route));
test("a caller who has left before the settlement is not charged", async () => {
  await callerLeaves(route);
  // the last moment: the run is done, and the connection closes before the money moves
  await fresh();
  for (const leave of [(c: AbortController) => c.abort(), (c: AbortController) => { setImmediate(() => c.abort()); }]) {
    const c = new AbortController();
    const end = await pay(tier.server, payment(), tier.requirements[0], { payments: tier.payments, arrived: Date.now(), gone: c.signal,
      run: async () => { leave(c); return "done"; }, failed: () => ({ status: 400, error: "", retryAfterS: null }) });
    assert.equal(end.kind, "gone"); assert.equal(settles, 0);
  }
});
test("a settlement without an answer is answered as unknown, with no offer and the word not to pay again", () => noAnswer(route));
test("a settlement still under way is answered as unknown and names its transaction", () => pending(route));
test("the same payment after an unknown settlement is settled again without a run and ends as settled or stays unknown", () => settledAgain(route));
test("a refusal after an unknown settlement leaves it unknown and brings no offer", () => refusedAfterUnknown(route));
test("a nonce already used after an unknown settlement ends it as settled", () => nonceUsed(route));
test("the total time leaves room for two settlement calls", async () => {
  await fresh();
  settleWords = ["pending"];
  await route(payment());
  assert.equal(settles, SETTLE_CALLS, "the SDK makes as many calls as the total time counts");
  assert.ok(PAID_TOTAL_MS + settles * FACILITATOR_TIMEOUT_MS < FRONT_ANSWER_MS);
  // and one call ends when its time is up
  await fresh({ facilitatorTimeoutMs: 200 });
  settleWords = ["hang"];
  const t = Date.now();
  await route(payment());
  assert.ok(Date.now() - t < 2_000);
});
test("every answer that is no run has the fields a program needs, the same on the route and in the tool", async () => {
  const same = async (act: (way: Way) => Promise<Answer>) => {
    const got: any[] = [];
    for (const way of [route, tool]) {
      const { fields, error, offer } = await act(way);
      assert.deepEqual(Object.keys(fields), ["state", "transaction", "retry_same_payment", "retry_after_s", "code", "valid_until"]);
      got.push({ ...fields, code: fields.code && "a code", valid_until: fields.valid_until && "a time", error, offer });
    }
    assert.deepEqual(got[0], got[1]);
    return got[0];
  };
  const seen = [
    await same(async (way) => { await fresh(); settleWords = ["drop"]; return way(payment()); }),
    await same(async (way) => { await fresh(); settleWords = ["pending"]; return way(payment()); }),
    await same(async (way) => { await fresh(); const p = payment(); await way(p); return way(p); }),
    await same(async (way) => { await fresh(); targetDelay = 200; const p = payment(), a = way(p); while (!runs) await sleep(5); const b = await way(p); await a; return b; }),
    await same(async (way) => { await fresh({ totalMs: 100 }); targetDelay = 300; return way(payment()); }),
    await same(async (way) => { await fresh(); settleWords = [{ refuse: "invalid_transaction_state" }]; return way(payment()); }),
    await same(async (way) => { await fresh(); return way(null, { code: "0".repeat(32) }); }),
    await same(async (way) => { await fresh(); setRunQueue(new RunQueue(1, 20)); const a = way(payment()); targetDelay = 300; while (!runs) await sleep(2); const b = await way(payment()); await a; return b; }),
  ];
  assert.deepEqual([...new Set(seen.map((x) => x.state))].sort(), ["not_charged", "running", "settled", "unknown"]);
  assert.deepEqual(seen.filter((x) => x.offer).map((x) => x.state), ["not_charged"], "only a refused settlement brings an offer");
});
test("a payment settled already that this container does not know is told so without an offer", () => elsewhere(route));
test("the same payment sent while its run waits or runs is refused before it is verified", () => whileRunning(route));
test("the same payment sent again after the settlement is refused with a code, and nothing runs or settles", () => afterSettled(route).then(() => {}));
test("the code buys one run without a payment and no second one", async () => {
  await codeBuysOne(route);
  // a result that was not handed over does not use the code up
  const code = await afterSettled(route);
  targetDelay = 300;
  const c = new AbortController(), left = route(null, { code, signal: c.signal }).catch(() => "left");
  while (runs < 2) await sleep(5);
  c.abort();
  assert.equal(await left, "left");
  await sleep(100);
  targetDelay = 0;
  assert.equal((await route(null, { code })).served, true);
  assert.equal((await route(null, { code })).served, false);
});
test("a code nobody was given and a code after ten minutes are refused", () => badCodes(route));
test("what is held is a keyed hash, one word and a code, and is gone after ten minutes", async () => {
  await fresh();
  const p = payment();
  settleWords = ["ok", "pending"];
  await route(p); await route(p); await route(payment());
  const held = JSON.parse(tier.payments.dump());
  assert.equal(held.length, 2);
  for (const [key, h] of held) {
    assert.match(key, /^[0-9a-f]{64}$/);
    assert.deepEqual(Object.keys(h).sort(), ["code", "inUse", "spent", "until", "word"]);
    assert.ok(["settled", "unknown"].includes(h.word)); assert.ok(h.code === null || /^[0-9a-f]{32}$/.test(h.code));
  }
  const all = tier.payments.dump();
  for (const secret of [p.payload.transaction, "payer-of-the-test", TX, target, "/paid"]) assert.ok(!all.includes(secret), secret);
  assert.notEqual(new Payments().key(p), new Payments().key(p), "the key of the hash is this process's own");
  clock = 599_000; assert.equal(JSON.parse(tier.payments.dump()).length, 2);
  clock = 600_001; assert.equal(tier.payments.dump(), "[]");
});
test("a refused payment is forgotten at once", () => forgotten(route));
test("a refusal that names a transaction is unknown and brings no offer", async () => {
  for (const way of [route, tool]) for (const status of [200, 400]) {
    await fresh();
    settleWords = [{ refuse: "invalid_exact_evm_transaction_failed", status, named: true }];
    const a = await way(payment());
    assert.equal(a.offer, false, `${status}`); assert.equal(a.fields.state, "unknown"); assert.equal(a.fields.transaction, TX);
  }
});
test("a payment is what its payer signed: a copy with another member or written another way is the same payment", async () => {
  const p = payment(), key = (x: any) => tier.payments.key({ accepted: p.accepted, payload: x });
  const sig = `0x${"aB".repeat(64)}`, auth = { from: "0xAb", to: "0x1", value: "1", validAfter: "0", validBefore: "9", nonce: "0x2" };
  for (const kind of ["authorization", "permit2Authorization"]) {
    const one = key({ signature: `${sig}1b`, [kind]: auth });
    for (const same of [{ [kind]: auth, signature: `${sig}1b`, x: 1 }, { signature: `${sig}1B`.toLowerCase(), [kind]: { ...auth, x: 1, from: "0xab" } },
      { signature: `${sig}00`, [kind]: auth }]) assert.equal(key(same), one, JSON.stringify(same));
    assert.notEqual(key({ signature: `${sig}1c`, [kind]: auth }), one);
  }
  // two signatures: the fee payer's place is the facilitator's to fill, the payer's own is the payment
  const tx = Buffer.concat([Buffer.from([2]), Buffer.alloc(64), randomBytes(64), randomBytes(90)]), filled = Buffer.from(tx);
  filled.fill(7, 1, 65);
  const other = Buffer.from(tx); other[70] ^= 1;
  const one = key({ transaction: tx.toString("base64") });
  for (const same of [filled.toString("base64"), tx.toString("base64url"), Buffer.concat([tx, Buffer.from([0])]).toString("base64")]) {
    assert.equal(key({ transaction: same, x: 1 }), one);
  }
  assert.notEqual(key({ transaction: other.toString("base64") }), one);
  assert.notEqual(key({ unknown: 1 }), key({ unknown: 2 }));
  assert.equal(key({ unknown: 1, more: { a: 1, b: 2 } }), key({ more: { b: 2, a: 1 }, unknown: 1 }), "a form not known counts whole, in any order");
  // and end to end: the copy does not run
  for (const way of [route, tool]) {
    await fresh();
    targetDelay = 200;
    const q = payment(), first = way(q);
    while (!runs) await sleep(5);
    const copy = await way({ ...q, payload: { ...q.payload, x: 1 } as any });
    assert.equal(copy.fields.state, "running");
    assert.equal((await first).served, true);
    assert.deepEqual([runs, settles], [1, 1]);
  }
});
test("the paid tool keeps each of these rules as the route does", async () => {
  for (const rule of [lateRun, callerLeaves, noAnswer, pending, settledAgain, refusedAfterUnknown, nonceUsed, elsewhere, whileRunning,
    codeBuysOne, badCodes, forgotten]) await rule(tool);
});
