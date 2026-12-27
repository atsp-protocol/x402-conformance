// XC-358: one payment, one run and one settlement over all containers, and one deadline that holds the wait. Containers with
// the server's own code, the front Worker's own coordinator between them, a facilitator of the test's, a clock of the test's.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "x402-conformance-svm";
import { Admission } from "../src/admission.js";
import { CODE_HEADER, CODE_META, PAID_TOTAL_MS, Payments, setErrorLogForTests, type End, type PaidCall } from "../src/charge.js";
import { handler, setPaidTier } from "../src/http.js";
import { PAID_TOOL, SOLANA_DEVNET, createPaidTier, paidConfigFromEnv, paymentRule, setAdmission, setRunQueue } from "../src/paid.js";
import { RunQueue } from "../src/queue.js";
import { requestIds } from "../src/refusal.js";
import { SETTLE_MARGIN_S, SharedPayments, payShared, redeemShared } from "../src/shared-payments.js";

const at = (p: string) => new URL(`../../../../deploy/cloudflare/mcp-container/src/${p}`, import.meta.url).href;
const { Coordinator } = await import(at("coordinator.mjs"));
const front = await import(at("payments.mjs"));
const SECRET = "a-secret-for-the-test", HOST = "shop.example", TX = "0x" + "5".repeat(64), REQS = { maxTimeoutSeconds: 300 };
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const servers: Server[] = [];
after(() => { for (const s of servers) { s.closeAllConnections(); s.close(); } });

/** A test on a clock of its own: it stands still while a request is under way or anything is left to do, and then goes straight
 * to the next timer. So every wait below ends in its order, however slow the machine is. The last test waits for nothing, and
 * stays on the clock of the machine. */
const timed = (name: string, body: () => Promise<void>) => test(name, async () => {
  const real = { fetch, setTimeout, clearTimeout, setInterval, clearInterval, now: Date.now, timeout: AbortSignal.timeout };
  type Timer = { at: number; ms: number; f: () => void; again: boolean };
  const start = real.now(), timers = new Set<Timer>();
  let t = start, open = 0, turns = 0, queued = false, over = false, stuck = (_: Error) => {};
  const soon = () => { if (!queued) { queued = true; setImmediate(look); } };
  const look = () => {   // a few turns of the loop with nothing under way: then the time goes on
    queued = false;
    if (over || open) return;
    if (++turns < 5) return soon();
    turns = 0;
    const next = [...timers].sort((a, b) => a.at - b.at)[0];   // the sort is stable: two of one moment keep their order
    if (!next) { real.setTimeout(soon, 1); return; }
    if (next.at > start + 60_000) { stuck(new Error("a minute of the test's own time is over")); return; }
    t = Math.max(t, next.at);
    if (next.again) { timers.delete(next); next.at = t + next.ms; timers.add(next); } else timers.delete(next);
    next.f();
    soon();
  };
  const set = (again: boolean) => (f: (...a: any[]) => void, ms = 0, ...a: any[]) => {
    const x = { at: 0, ms: Math.max(1, ms), f: () => f(...a), again };
    const handle = { x, unref: () => handle, ref: () => handle, hasRef: () => false, refresh: () => { timers.delete(x); x.at = t + x.ms; timers.add(x); return handle; } };
    return handle.refresh();
  };
  const clear = (h: any) => { if (h?.x) timers.delete(h.x); else real.clearTimeout(h); };
  Object.assign(globalThis, { setTimeout: set(false), setInterval: set(true), clearTimeout: clear, clearInterval: clear,
    fetch: async (...a: Parameters<typeof fetch>) => {
      open++;
      try { const r = await real.fetch(...a); await r.clone().arrayBuffer(); return r; } finally { if (!--open) { turns = 0; soon(); } }
    } });
  Date.now = () => t;
  AbortSignal.timeout = (ms) => { const c = new AbortController(); setTimeout(() => c.abort(new DOMException("no answer in time", "TimeoutError")), ms); return c.signal; };
  soon();
  try { await Promise.race([body(), new Promise<never>((_, no) => { stuck = no; })]); } finally {
    over = true;
    const { now, timeout, ...rest } = real;
    Object.assign(globalThis, rest); Date.now = now; AbortSignal.timeout = timeout;
  }
});

type Word = "ok" | "slow" | "lost" | "refused" | "hang";
/** One service: a coordinator behind HTTP that can be restarted or be out of reach, and a facilitator that counts. */
async function service() {
  const s = { clock: 0, held: new Map<string, any>(), said: [] as any[], out: false as boolean | string, verifies: 0, settles: 0, runs: [] as string[],
    words: ["ok"] as Word[], invalid: null as string | null, lines: [] as string[], c: null as any, runMs: 0, unheard: 0,
    gate: null as Promise<void> | null, moving: null as Promise<void> | null, heard: (_op: string) => {} };
  const now = () => Date.now() + s.clock;
  const boot = () => { s.held.clear(); s.c = new Coordinator({ log: (l: string) => s.lines.push(l), payments: new front.Payments({ now, held: s.held }) }); };
  boot();
  const srv = createServer(async (q, r) => {
    const parts: Buffer[] = [];
    try { for await (const x of q) parts.push(x as Buffer); } catch { return; }
    const m = JSON.parse(Buffer.concat(parts).toString());
    if (s.out === true || s.out === m.op) { s.unheard++; r.writeHead(500).end(); return; }
    s.said.push(m); s.heard(m.op);
    const a: Response = await s.c.handle(new Request("https://x.invalid/_coordinator", { method: "POST", headers: q.headers as any, body: Buffer.concat(parts) }), SECRET);
    const body: any = a.status === 200 ? await a.json() : {};
    if (body.ask_again_ms) body.ask_again_ms = 10;
    r.writeHead(a.status, { "content-type": "application/json" }).end(JSON.stringify(body));
  });
  servers.push(srv);
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/_coordinator`;
  const facilitator = {
    verifyPayment: async () => { s.verifies++; return s.invalid ? { isValid: false, invalidReason: s.invalid } : { isValid: true }; },
    settlePayment: async () => {
      s.settles++;
      const w = s.words.length > 1 ? s.words.shift()! : s.words[0];
      if (w === "lost") throw new Error("no answer");
      if (w === "slow") await s.moving;
      if (w === "hang") return new Promise(() => {});
      if (w === "refused") return { success: false, errorReason: "invalid_transaction_state", transaction: "" };
      return { success: true, transaction: TX, network: "eip155:84532", payer: "0xthe-payer" };
    } };
  /** One container: its own admission, queue and hold on payments. */
  const container = (keepMs = 20, settlingMs = keepMs) => {
    const admission = new Admission({ url, secret: SECRET, callMs: 500, log: (l) => s.lines.push(l) }), queue = new RunQueue(4, 5_000);
    const shared = new SharedPayments(admission, keepMs, 30, settlingMs);
    const call = (more: any = {}): PaidCall<string> => ({ payments: new Payments({ now, ...(more.totalMs ? { totalMs: more.totalMs } : {}) }), arrived: more.arrived ?? now(),
      gone: more.gone ?? new AbortController().signal,
      run: (stop, first) => admission.run(queue, async () => { await first?.(); s.runs.push(HOST); await (s.gate ?? sleep(s.runMs)); return "the report"; }, more.host ?? HOST, stop, true),
      failed: (e) => ({ status: 503, error: `not charged: ${(e as Error).message}`, retryAfterS: 30 }) });
    return { admission, shared, call,
      pay: (p: any, id: string, more: any = {}) => requestIds.run(id, () => payShared(facilitator, p, more.reqs ?? REQS, call(more), shared)),
      redeem: (code: string, id = "c".repeat(32)) => requestIds.run(id, () => redeemShared(code, call(), shared)) };
  };
  return { s, boot, container, url };
}
const payment = () => ({ accepted: { network: "eip155:84532" }, payload: { signature: `0x${randomBytes(64).toString("hex")}1b`, authorization: { from: "0xthe-payer", nonce: "0x1" } } });
const ID = (n: number) => String(n).repeat(32), fields = (e: End<string>) => (e as any).fields, status = (e: End<string>) => (e as any).status;

timed("a paid request that cannot start before its deadline is refused before its payment is verified", async () => {
  const { s, container } = await service(), a = container(), b = container();
  let open = () => {};
  s.gate = new Promise((ok) => { open = ok; });
  const busy = [a.pay(payment(), ID(1)), b.pay(payment(), ID(2))];   // both places against the target
  while (s.runs.length < 2) await sleep(5);
  const before = s.verifies, late = await a.pay(payment(), ID(3), { totalMs: 100 });
  assert.equal(status(late), 503); assert.match((late as any).error, /no place came free before the deadline/);
  assert.deepEqual([fields(late).state, fields(late).retry_same_payment], ["not_charged", true]);
  assert.equal(s.verifies, before, "nothing is verified"); assert.equal(s.settles, 0);
  // and one that came with no time left at all
  assert.equal(status(await b.pay(payment(), ID(4), { arrived: Date.now() - PAID_TOTAL_MS - 1 })), 503);
  assert.equal(s.verifies, before);
  open();
  assert.deepEqual((await Promise.all(busy)).map((x) => x.kind), ["run", "run"]);
  assert.equal(s.held.size, 2, "a refused one is not held");
});

timed("the deadline is the offer's maxTimeoutSeconds less the margin, counted from the request's arrival", async () => {
  const { s, container } = await service(), a = container();
  const reqs = { maxTimeoutSeconds: SETTLE_MARGIN_S + 1 };   // one second for everything
  s.runMs = 30;
  assert.equal((await a.pay(payment(), ID(1), { reqs })).kind, "run");
  const late = await a.pay(payment(), ID(2), { reqs, arrived: Date.now() - 1_001 });
  assert.equal(fields(late).state, "not_charged"); assert.equal(s.settles, 1);
  s.runMs = 300;
  assert.equal(status(await a.pay(payment(), ID(3), { reqs, arrived: Date.now() - 900 })), 504, "the time before the wait counts");
  assert.equal((await a.pay(payment(), ID(4), { reqs, arrived: Date.now() - 200 })).kind, "run");
  // the earlier of the two holds: with today's offer it is the one of XC-405
  assert.ok(PAID_TOTAL_MS < (REQS.maxTimeoutSeconds - SETTLE_MARGIN_S) * 1000);
  assert.equal(status(await a.pay(payment(), ID(5), { arrived: Date.now() - PAID_TOTAL_MS + 100 })), 504);
  assert.equal(s.settles, 2);
});

timed("a run that ends in time is settled once", async () => {
  const { s, container } = await service(), a = container();
  const end = await a.pay(payment(), ID(1));
  assert.equal(end.kind, "run"); assert.equal((end as any).settled.transaction, TX);
  assert.deepEqual([s.verifies, s.runs.length, s.settles], [1, 1, 1]);
  const ops = s.said.map((m) => m.op).filter((o) => o !== "keep");
  assert.deepEqual(ops, ["claim", "claim", "ask", "end", "settling", "ended"], "claimed, a place, and a yes before the money moves");
});

timed("a run that ends after its deadline is not settled and not returned, and the answer says that nothing was charged", async () => {
  const { s, container } = await service(), a = container(), p = payment();
  s.runMs = 300;
  const end = await a.pay(p, ID(1), { totalMs: 100 });
  assert.equal(end.kind, "told"); assert.equal(status(end), 504); assert.match((end as any).error, /^not charged: the run did not end in time/);
  assert.deepEqual([s.runs.length, s.settles, s.held.size], [1, 0, 0]);
  // the time runs out, or the caller leaves, between the question and the yes: the money does not move
  s.runMs = 0;
  s.heard = (op) => { if (op === "settling") s.clock += PAID_TOTAL_MS; };
  const late = await a.pay(p, ID(2));
  assert.deepEqual([status(late), fields(late).state, s.settles, s.held.size], [504, "not_charged", 0, 0]);
  const gone = new AbortController();
  s.heard = (op) => { if (op === "settling") gone.abort(); };
  assert.equal((await a.pay(p, ID(3), { gone: gone.signal })).kind, "gone");
  assert.deepEqual([s.runs.length, s.settles, s.held.size], [3, 0, 0]);
});

timed("the same payment sent again while its run waits or runs is refused before verification with that run's id, in the same container and in another", async () => {
  const { s, container } = await service(), a = container(), b = container(), p = payment();
  s.runMs = 250;
  const others = [a.pay(payment(), ID(8)), b.pay(payment(), ID(9))];
  while (s.runs.length < 2) await sleep(5);
  const first = a.pay(p, ID(1));   // it waits: both places are taken
  while (s.held.size < 3) await sleep(5);
  const refused = async () => { for (const c of [a, b]) {
    const x = await c.pay(p, ID(2));
    assert.deepEqual([status(x), fields(x).state, fields(x).run_id, fields(x).retry_same_payment], [409, "running", ID(1), true]);
  } };
  assert.equal(s.verifies, 2); await refused(); assert.equal(s.verifies, 2, "while it waits");
  while (s.runs.length < 3) await sleep(5);
  await refused(); assert.equal(s.verifies, 3, "while it runs");
  // written another way it is the same payment
  const twin = { ...p, payload: { x: 1, authorization: p.payload.authorization, signature: p.payload.signature.toUpperCase().replace("0X", "0x") } };
  assert.equal(fields(await b.pay(twin, ID(3))).run_id, ID(1));
  assert.equal((await first).kind, "run"); await Promise.all(others);
  assert.deepEqual([s.runs.length, s.settles], [3, 3]);
  // sent to both at once it is run once
  const q = payment(), both = await Promise.all([a.pay(q, ID(4)), b.pay(q, ID(5))]);
  assert.deepEqual(both.map((x) => x.kind).sort(), ["run", "told"]); assert.deepEqual([s.runs.length, s.settles], [4, 4]);
});

timed("the same payment sent again after its run was settled, to any container, is refused with that run's id and a code, and nothing runs", async () => {
  const { s, container } = await service(), a = container(), b = container(), p = payment();
  assert.equal((await a.pay(p, ID(1))).kind, "run");
  const codes = new Set<string>();
  for (const c of [b, a, container()]) {
    const x = await c.pay(p, ID(2));
    assert.deepEqual([status(x), fields(x).state, fields(x).run_id], [409, "settled", ID(1)]);
    assert.match(fields(x).code, /^[0-9a-f]{32}$/); assert.ok(Date.parse(fields(x).valid_until) > Date.now()); codes.add(fields(x).code);
  }
  assert.equal(codes.size, 1, "one payment, one code"); assert.deepEqual([s.verifies, s.runs.length, s.settles], [1, 1, 1]);
});

timed("a code given by one container is taken once by another", async () => {
  const { s, container } = await service(), a = container(), b = container(), p = payment();
  await a.pay(p, ID(1));
  const { code } = fields(await a.pay(p, ID(2)));
  s.runMs = 100;
  const [x, y] = await Promise.all([b.redeem(code), a.redeem(code)]);
  assert.deepEqual([x.kind, y.kind].sort(), ["run", "told"]); assert.equal(fields(x.kind === "told" ? x : y).state, "running");
  (x.kind === "run" ? x : y as any).delivered(false);   // it was not handed over: the code is not used up
  // what became of the code is told to the coordinator behind the answer: until it is heard there, the code is in use
  const heard = async (c: typeof a) => {
    for (const until = Date.now() + 5_000; ; await sleep(5)) {
      const e = await c.redeem(code);
      if (e.kind !== "told" || fields(e).state !== "running" || Date.now() > until) return e;
    }
  };
  const again = await heard(b);
  assert.equal(again.kind, "run"); (again as any).delivered(true);
  for (const c of [a, b]) assert.equal(status(await heard(c)), 403);
  assert.equal(fields(await a.pay(p, ID(3))).code, null); assert.equal(s.settles, 1);
  assert.equal(status(await a.redeem("0".repeat(32))), 403); assert.equal(status(await a.redeem("x")), 403);
});

timed("a payment whose settlement ended unknown is settled again by another container without a run", async () => {
  const { s, container } = await service(), a = container(), b = container(), p = payment();
  s.words = ["lost", "lost", "refused", "ok"];
  const one = await a.pay(p, ID(1));
  assert.deepEqual([fields(one).state, fields(one).run_id, one.kind], ["unknown", ID(1), "told"]);
  for (const c of [b, a]) assert.equal(fields(await c.pay(p, ID(2))).state, "unknown", "no answer, and a refusal after it, end nothing");
  const last = await b.pay(p, ID(3));
  assert.deepEqual([fields(last).state, fields(last).run_id, fields(last).transaction], ["settled", ID(1), TX]);
  assert.deepEqual([s.verifies, s.runs.length, s.settles], [1, 1, 4]);
  assert.equal((await a.redeem(fields(last).code)).kind, "run", "the run it paid for");
  // a container that dies while it settles leaves the payment unknown, never free
  const q = payment();
  s.words = ["hang"];
  void container(60_000).pay(q, ID(4));
  while (s.settles < 5) await sleep(5);
  assert.equal(fields(await b.pay(q, ID(5))).state, "running");
  s.clock = front.SETTLE_MS; s.words = ["ok"];
  assert.equal(fields(await b.pay(q, ID(6))).state, "settled"); assert.equal(s.runs.length, 3);
});

timed("a payment whose run or settlement was refused can be sent again", async () => {
  const { s, container } = await service(), a = container(), b = container(), p = payment();
  s.invalid = "insufficient_funds";
  assert.equal((await a.pay(p, ID(1))).kind, "offer"); assert.deepEqual([s.held.size, s.runs.length], [0, 0]);
  s.invalid = null; s.words = ["refused", "ok"];
  const refused = await b.pay(p, ID(2));
  assert.equal(refused.kind, "offer"); assert.equal(fields(refused).state, "not_charged"); assert.equal(s.held.size, 0);
  const gone = new AbortController();
  s.runMs = 200;
  const left = a.pay(p, ID(3), { gone: gone.signal });
  while (s.runs.length < 2) await sleep(5);
  gone.abort();
  assert.equal((await left).kind, "gone"); assert.equal(s.held.size, 0);
  s.runMs = 0;
  assert.equal((await b.pay(p, ID(4))).kind, "run"); assert.equal(s.settles, 2);
});

timed("with the admission out of reach a paid request is refused before its payment is verified", async () => {
  const { s, boot, container } = await service(), a = container(), p = payment();
  s.out = true;
  for (let i = 0; i < 2; i++) {   // the second while the coordinator is left alone: a free check would start then, a paid run does not
    const x = await a.pay(p, ID(1));
    assert.deepEqual([status(x), fields(x).state, fields(x).retry_same_payment], [503, "unknown", true]);
    assert.match((x as any).error, /this request charged nothing; .*not known here: do not make a second one/);
  }
  assert.equal(status(await a.redeem("0".repeat(32))), 503);
  s.out = "ask";   // lost between the claim and the place in the queue
  assert.equal(status(await a.pay(p, ID(2))), 503);
  assert.deepEqual([s.verifies, s.runs.length, s.settles], [0, 0, 0]);
  s.out = "settling";   // lost before the money moves: the run was for nothing, and nobody is charged
  const x = await a.pay(p, ID(3));
  assert.deepEqual([status(x), fields(x).state, s.runs.length, s.settles], [503, "unknown", 1, 0]);
  s.out = false;
  assert.equal((await a.pay(p, ID(4))).kind, "run", "and the payment is as good as before");
  await sleep(30);
  assert.deepEqual([s.c.counts().running, s.c.counts().waiting], [0, 0], "a run that asked after an outage gives its place back");
  // lost after the money moved: the buyer has the run, and the outcome is told as soon as somebody hears it
  const q = payment();
  s.out = "ended";
  assert.equal((await a.pay(q, ID(5))).kind, "run");
  assert.deepEqual([...s.held.values()].map((h) => h.word).sort(), ["settled", "unknown"]);
  s.out = false;
  await sleep(120);
  assert.deepEqual([...s.held.values()].map((h) => h.word), ["settled", "settled"]);
  // whoever was charged and sends the payment again while nobody answers is never told that it was not charged
  s.out = true;
  for (const c of [a, container()]) { const y = await c.pay(q, ID(6)); assert.equal(fields(y).state, "unknown"); assert.doesNotMatch((y as any).error, /not charged/); }
  // what is said again and again holds the hash alone, counts from the settlement, and ends with a new start of the coordinator
  s.out = "ended";
  const r = payment(), before = s.said.length;
  assert.equal((await a.pay(r, ID(7))).kind, "run");
  s.clock += 300_000;
  s.out = false;
  await sleep(120);
  const late = s.said.slice(before).filter((m) => m.op === "ended");
  assert.equal(late.length, 1); assert.ok(late[0].ago_ms >= 300_000 && late[0].ago_ms < 301_000, `${late[0].ago_ms}`);
  s.clock += 299_000; await a.redeem("0".repeat(32)); assert.ok(s.held.size >= 1);
  s.clock += 1_500; await a.redeem("0".repeat(32));
  assert.equal(s.held.size, 0, "ten minutes after the settlement, not after the word was heard");
  s.out = "ended";
  assert.equal((await a.pay(payment(), ID(8))).kind, "run");
  boot(); s.out = false;
  const told = s.said.length;
  await sleep(200);
  assert.equal(s.said.slice(told).filter((m) => m.op === "ended").length, 1, "answered once with a new start: said no more"); assert.equal(s.held.size, 0);
  s.out = "ended";
  assert.equal((await a.pay(payment(), ID(9))).kind, "run");
  s.clock += front.HOLD_MS;
  await sleep(60);
  const unheard = s.unheard;
  await sleep(150);
  assert.equal(s.unheard, unheard, "after ten minutes nobody tells it any more");
});

timed("a coordinator that restarts lets nobody be charged twice", async () => {
  const { s, boot, container } = await service(), a = container(20), slow = container(60_000), b = container(), p = payment();
  // it hears of the run again from its container, before a copy comes
  let open = () => {};
  const shut = () => { s.gate = new Promise((ok) => { open = ok; }); };
  shut();
  const first = a.pay(p, ID(1));
  while (!s.runs.length) await sleep(5);
  boot();
  while (!s.held.size) await sleep(5);
  assert.deepEqual([fields(await b.pay(p, ID(2))).state, s.held.size], ["running", 1]);
  open();
  assert.equal((await first).kind, "run");
  // a copy comes first and has the payment: the first container gets no yes
  shut();
  const q = payment(), second = slow.pay(q, ID(3));
  while (s.runs.length < 2) await sleep(5);
  boot();
  const third = b.pay(q, ID(4));
  while (s.runs.length < 3) await sleep(5);
  open();
  const copy = await third, lost = await second;
  assert.deepEqual([copy.kind, lost.kind, fields(lost).state], ["run", "told", "unknown"]);
  assert.equal(s.settles, 2, "one settlement for each payment");
  // it restarts while the money moves, and a copy comes before any word of the first: the copy runs, and gets no yes
  s.gate = null; s.runMs = 0; s.words = ["slow", "ok"];
  let moved = () => {};
  s.moving = new Promise((ok) => { moved = ok; });
  const r = payment(), paying = container(60_000, 40).pay(r, ID(5));
  while (s.settles < 3) await sleep(1);
  boot();
  s.runMs = 200;
  const before = s.runs.length, twin = await b.pay(r, ID(6));
  assert.equal(s.runs.length, before + 1, "the copy had the payment first and ran");
  assert.deepEqual([twin.kind, fields(twin).state, s.settles], ["told", "unknown", 3], "never two at once");
  moved();
  assert.equal((await paying).kind, "run");
});

timed("what is held for a payment is a keyed hash, a run id, one word and a code, and names no payer", async () => {
  const { s, container } = await service(), a = container(), p = payment();
  await a.pay(p, ID(1)); await a.pay(p, ID(2));
  s.words = ["lost"]; await a.pay(payment(), ID(3));
  assert.equal(s.held.size, 2);
  for (const [key, h] of s.held) {
    assert.match(key, /^[0-9a-f]{64}$/);
    const { word, run, code, ...rest } = h;
    assert.ok(["settled", "unknown"].includes(word)); assert.match(run, /^[13]{32}$/); assert.ok(code === null || /^[0-9a-f]{32}$/.test(code));
    assert.deepEqual(Object.keys(rest).sort(), ["busy", "by", "spent", "until"], "beside them only who handles it and until when"); assert.equal(rest.by, null);
  }
  // nor is anything else of it ever sent there or logged
  for (const all of [JSON.stringify([...s.held]), JSON.stringify(s.said.filter((m) => m.by)), s.lines.join()]) {
    for (const secret of [p.payload.signature, p.payload.signature.slice(2), "the-payer", TX, HOST, "the report"]) assert.ok(!all.includes(secret), secret);
  }
});

timed("ten minutes after the settlement nothing of the payment is held", async () => {
  const { s, container } = await service(), a = container(), p = payment();
  await a.pay(p, ID(1));
  const { code } = fields(await a.pay(p, ID(2)));
  s.clock = 599_000;
  assert.equal(fields(await a.pay(p, ID(3))).state, "settled"); assert.equal(s.held.size, 1);
  s.clock = 600_001;
  assert.equal(status(await a.redeem(code)), 403); assert.equal(s.held.size, 0);
});

timed("a code that is used in its last minute is told of no longer than its ten minutes", async () => {
  const { s, container } = await service(), a = container(), p = payment();
  await a.pay(p, ID(1));
  const { code } = fields(await a.pay(p, ID(2)));
  s.clock = 540_000;
  const run = await a.redeem(code);
  assert.equal(run.kind, "run");
  s.out = "give";
  (run as any).delivered(true);
  while (s.unheard < 4) await sleep(5);   // nobody heard it: it is told again and again
  s.clock = 600_500;
  await sleep(60);
  const after = s.unheard;
  await sleep(150);
  assert.equal(s.unheard, after, "the code has ended, and nobody speaks of it any more");
});

timed("the same payment under another key of the deploy gives another hash", async () => {
  const { s, boot, container } = await service(), a = container(), b = container(), p = payment();
  await a.pay(p, ID(1)); await b.pay(p, ID(2));
  assert.equal(s.held.size, 1, "two containers agree on one hash");
  const [before] = s.held.keys();
  boot();
  await a.pay(p, ID(3));
  assert.equal(s.held.size, 1); assert.notEqual([...s.held.keys()][0], before);
  assert.ok(!s.said.some((m) => m.op === "claim" && m.hash === "" && m.epoch !== ""), "no hash without a key");
});

timed("the server's own route and tool go through the coordinator, and each takes the other's payment and code", async () => {
  const { s, url } = await service(), double = await startDouble(0);
  const listen = async (f: any) => { const x = createServer(f); servers.push(x); await new Promise<void>((ok) => x.listen(0, "127.0.0.1", ok)); return `http://127.0.0.1:${(x.address() as AddressInfo).port}`; };
  let runs = 0;
  const target = await listen((q: any, r: any) => { if (q.url === "/paid") runs++; r.writeHead(404).end(); }), base = await listen(handler);
  const ask = (more: any) => fetch(`${base}/full-run?url=${encodeURIComponent(`${target}/paid`)}`, { headers: more });
  const tool = async (_meta: any) => { const r = await fetch(`${base}/mcp`, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream", "x-request-id": ID(7) },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: PAID_TOOL, arguments: { url: `${target}/paid` }, _meta } }) }); return (await r.json() as any).result; };
  try {
    assert.match(paymentRule(), /^no coordinator is set/);
    setAdmission(new Admission({ url, secret: SECRET, callMs: 500, log: () => {} })); setRunQueue(new RunQueue(4, 5_000));
    assert.match(paymentRule(), /^one coordinator holds every payment/);
    const tier = await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: double.url, X402_PAID_NETWORKS: SOLANA_DEVNET, X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112",
      X402_PAID_AMOUNT: "10000", X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!);
    setPaidTier(tier);
    const pay = () => ({ x402Version: 2, accepted: tier.requirements[0], payload: { transaction: randomBytes(160).toString("base64") } }), header = (p: any) => ({ "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(p) });
    const p = pay(), first = await ask({ ...header(p), "x-request-id": ID(6) });
    assert.equal(first.status, 200); assert.equal(first.headers.get("x-request-id"), ID(6), "the answer carries the id of the run");
    const again = await tool({ "x402/payment": p });
    assert.deepEqual([again.structuredContent.state, again.structuredContent.run_id], ["settled", ID(6)]);
    const { code } = again.structuredContent;
    assert.equal((await ask({ [CODE_HEADER]: code })).status, 200);
    assert.equal((await tool({ [CODE_META]: code })).isError, true, "used up on the route");
    const q = pay();
    assert.notEqual((await tool({ "x402/payment": q })).isError, true);
    const copy = await ask(header(q));
    assert.equal(copy.status, 409); assert.equal((await copy.json() as any).run_id, ID(7));
    assert.equal(tier.payments.dump(), "[]", "this container holds none by itself"); assert.equal(s.held.size, 2);
    s.out = true;
    const before = runs, no = await ask(header(pay())), body: any = await no.json();
    assert.deepEqual([no.status, body.state, body.ran, no.headers.get("retry-after")], [503, "unknown", false, "30"]);
    assert.match(body.not_done, /charged before is not known/);
    assert.equal((await tool({ "x402/payment": pay() })).structuredContent.state, "unknown"); assert.equal(runs, before);
    assert.equal((await fetch(`${base}/check?url=${encodeURIComponent(`${target}/paid`)}`)).status, 200, "a free check goes on");
  } finally { setPaidTier(null); setAdmission(null); await double.close(); }
});

test("an error nobody expected tells a stranger no inner word, and a buyer that the outcome is not known", async () => {
  const double = await startDouble(0), lines: string[] = [], inner = "getaddrinfo ENOTFOUND shop.example for https://shop.example/paid?token=1";
  const srv = createServer(handler); servers.push(srv);
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`;
  setErrorLogForTests((l) => lines.push(l));
  try {
    const tier = await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: double.url, X402_PAID_NETWORKS: SOLANA_DEVNET, X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112",
      X402_PAID_AMOUNT: "10000", X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!);
    const payment = { x402Version: 2, accepted: tier.requirements[0], payload: { transaction: randomBytes(160).toString("base64") } };
    (tier.server as any).findMatchingRequirements = () => { throw new TypeError(inner); };
    (tier.server as any).createPaymentRequiredResponse = async () => { throw new Error(inner); };
    setPaidTier(tier);
    const tool = async (_meta: any) => { const r = await fetch(`${base}/mcp`, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: PAID_TOOL, arguments: { url: "https://shop.example/paid" }, _meta } }) }); return (await r.json() as any).result; };
    const route = async (headers: any) => { const r = await fetch(`${base}/full-run?url=${encodeURIComponent("https://shop.example/paid")}`, { headers }); assert.equal(r.status, 500); assert.equal(r.headers.get("retry-after"), "30"); return r.json() as any; };
    for (const [paid, got] of [[true, await route({ "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment as any) })], [true, (await tool({ "x402/payment": payment })).structuredContent],
      [false, await route({})], [false, (await tool({})).structuredContent]] as const) {
      assert.deepEqual([got.state, got.retry_same_payment, got.retry_after_s], [paid ? "unknown" : "not_charged", paid, 30]);
      if (paid) assert.match(got.error, /do not make a second one/); else assert.doesNotMatch(got.error, /payment/);
      assert.ok(!/ENOTFOUND|shop|token/.test(JSON.stringify(got)), "no inner word");
    }
    assert.equal(lines.length, 4);
    for (const l of lines) { assert.match(l, /^paid route: unexpected (TypeError|Error) at [\w.-]+\.js:\d+$/); assert.doesNotMatch(l, /shop|token|ENOTFOUND/); }
  } finally { setPaidTier(null); setErrorLogForTests(() => {}); await double.close(); }
});
