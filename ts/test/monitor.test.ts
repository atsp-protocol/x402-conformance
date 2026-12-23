// XC-400: the seller's own count of payment outcomes, on contexts of the shape the SDK's settle hooks get.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SettleError } from "@x402/core/types";
import { paymentMonitor, MONITOR_FIELDS, MONITOR_HOURS, MONITOR_REASONS, MONITOR_ROWS_PER_HOUR, type MonitorCount } from "../src/monitor.js";

const NET = "eip155:84532", root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
/** A hook context. Each call is another payment unless one is given. */
const ctx = (over: object = {}): any => ({ paymentPayload: { x402Version: 2, payload: {} }, declaredExtensions: {},
  requirements: { scheme: "exact", network: NET, amount: "1000", asset: "0xa", payTo: "0xb" }, phase: "after-handler", ...over });
const yes = (over: object = {}) => ctx({ result: { success: true, transaction: "0x1", network: NET }, ...over });
const no = (errorReason?: string, over: object = {}) => ctx({ error: new Error(errorReason), result: { success: false, errorReason, transaction: "", network: NET }, ...over });
const thrown = (error: unknown, over: object = {}) => ctx({ error, ...over });
const said = (status: number, body: object) => new SettleError(status, { transaction: "", network: NET, ...body } as any);
const short = (rows: MonitorCount[]) => rows.map((r) => `${r.outcome} ${r.reason} ${r.count}`);
const sum = (rows: MonitorCount[]) => rows.reduce((n, r) => n + r.count, 0);
const ticks = () => new Promise<void>((ok) => setImmediate(ok));

test("a settlement the SDK reports as successful is counted as settled", async () => {
  const m = paymentMonitor(), before = `${new Date().toISOString().slice(0, 13)}:00Z`;
  await m.afterSettle(yes());
  await m.afterSettle(yes());
  const [row, ...rest] = m.totals();
  assert.deepEqual(rest, []);
  assert.ok([before, `${new Date().toISOString().slice(0, 13)}:00Z`].includes(row.hour), row.hour);
  assert.deepEqual({ ...row, hour: "" }, { hour: "", network: NET, scheme: "exact", phase: "after-handler", outcome: "settled", reason: "none", count: 2 });
});

test("a facilitator that says no is counted as refused whichever way the SDK reports it", async () => {
  const m = paymentMonitor();
  await m.settleFailure(no("insufficient_funds"));
  await m.settleFailure(thrown(said(400, { success: false, errorReason: "insufficient_funds" })));
  await m.settleFailure(no());   // a plain no, without a reason
  assert.deepEqual(short(m.totals()), ["refused insufficient_funds 2", "refused none 1"]);
});

test("no readable answer and a settlement still pending are counted as unknown and never as refused", async () => {
  const m = paymentMonitor();
  await m.settleFailure(thrown(new Error("Facilitator settle failed (502): <html>")));
  await m.settleFailure(thrown(undefined));
  await m.settleFailure(thrown("text"));
  await m.settleFailure(thrown(said(503, { success: true })));   // an HTTP error over a body that says success
  await m.settleFailure(no("settlement_pending"));
  await m.settleFailure(thrown(said(500, { success: false, errorReason: "settlement_pending", transaction: "0x1" })));
  await m.afterSettle(ctx({ result: undefined }));
  assert.deepEqual(short(m.totals()), ["unknown none 5", "unknown settlement_pending 2"]);
});

test("a failure reported after the same settlement succeeded is not counted again", async () => {
  const m = paymentMonitor(), one = yes();
  await m.afterSettle(one);
  await m.settleFailure({ ...one, result: undefined, error: new Error("the server failed later") });
  assert.deepEqual(short(m.totals()), ["settled none 1"]);
  // and the other way round: the first call counts
  const two = no("insufficient_funds");
  await m.settleFailure(two);
  await m.afterSettle(yes({ paymentPayload: two.paymentPayload }));
  assert.deepEqual(short(m.totals()), ["settled none 1", "refused insufficient_funds 1"]);
});

test("each settlement phase of one payment is counted under its own phase", async () => {
  const m = paymentMonitor(), paymentPayload = { x402Version: 2 };
  for (const phase of ["before-handler", "after-handler", "cancel", "after-handler"]) await m.afterSettle(yes({ paymentPayload, phase }));
  assert.deepEqual(m.totals().map((r) => [r.phase, r.count]), [["before-handler", 1], ["after-handler", 1], ["cancel", 1]]);
});

test("a reason outside the list is counted as other and its text is kept nowhere", async () => {
  const taken: MonitorCount[] = [], m = paymentMonitor({ output: (c) => { taken.push(...c); } });
  const odd = ["0x209693Bc6afc0C5328bA36FaF03C514EF312287C has no funds", "insufficient_funds ", "INSUFFICIENT_FUNDS", "constructor", "__proto__"];
  for (const r of odd) { await m.settleFailure(no(r)); await m.settleFailure(thrown(said(400, { success: false, errorReason: r }))); }
  await m.settleFailure(no({ toString: () => "insufficient_funds" } as any));
  assert.equal(await m.flush(), true);
  assert.deepEqual(short(m.totals()), ["refused other 11"]);
  assert.deepEqual(short(taken), ["refused other 11"]);
  // and every reason in the list is named by the specification's error codes or by the pinned SDK
  const dir = path.join(root, "docs/spec-snapshots"), files: string[] = [];
  for (const d of readdirSync(dir)) files.push(path.join(dir, d, "specs/x402-specification-v2.md"));
  for (const p of ["core", "evm", "svm"]) {
    const dist = path.join(root, "ts/node_modules/@x402", p, "dist/esm");
    for (const f of readdirSync(dist, { recursive: true }) as string[]) if (f.endsWith(".mjs")) files.push(path.join(dist, f));
  }
  const text = files.filter((f) => existsSync(f)).map((f) => readFileSync(f, "utf8")).join("\n");
  for (const r of MONITOR_REASONS) assert.match(text, new RegExp(`["\`]${r}["\`]`), r);
  assert.equal(new Set(MONITOR_REASONS).size, MONITOR_REASONS.length);
});

test("no value planted in any field of the hook context reaches the totals or the output", async () => {
  const P = "PLANTED", deep = { a: P, b: { c: [P] } };
  const requirements = { scheme: "exact", network: NET, amount: P, asset: P, payTo: P, maxTimeoutSeconds: P, extra: deep, [P]: P };
  const result = { transaction: P, payer: P, amount: P, network: P, errorMessage: P, extra: deep, extensions: deep, [P]: P };
  const rest = { paymentPayload: { x402Version: 2, payload: deep, accepted: deep, resource: deep, extensions: deep, [P]: P },
    declaredExtensions: { [P]: deep }, transportContext: { request: { headers: deep, body: P, url: P } }, reason: P, [P]: P };
  const fresh = () => ({ ...rest, paymentPayload: { ...rest.paymentPayload } });
  const taken: unknown[] = [], m = paymentMonitor({ output: (c) => { taken.push(c); } });
  await m.afterSettle(ctx({ ...fresh(), requirements, result: { success: true, ...result } }));
  await m.settleFailure(ctx({ ...fresh(), requirements, error: Object.assign(new Error(P), result), result: { success: false, errorReason: P, ...result } }));
  await m.settleFailure(ctx({ ...fresh(), requirements, error: Object.assign(new Error(P), { stack: P, cause: P }) }));
  await m.settleFailure(ctx({ ...fresh(), requirements, error: said(400, { success: false, errorReason: P, ...result }) }));
  // a network, a scheme and a phase that have not the form of one are not kept either
  await m.afterSettle(ctx({ ...fresh(), phase: P, requirements: { ...requirements, network: `https://${P}/x`, scheme: `${P} x` }, result: { success: true, ...result } }));
  await m.afterSettle(ctx({ ...fresh(), requirements: { ...requirements, network: { [P]: P }, scheme: [P] }, result: { success: true, ...result } }));
  await m.flush();
  assert.equal(sum(m.totals()), 6);
  assert.equal(taken.length, 1);
  for (const kept of [m.totals(), taken]) assert.doesNotMatch(JSON.stringify(kept), /PLANTED/i);
  for (const row of [...m.totals(), ...(taken[0] as MonitorCount[])]) assert.deepEqual(Object.keys(row).sort(), [...MONITOR_FIELDS, "count"].sort());
});

test("a result without success is never counted as settled, whichever hook brings it", async () => {
  const m = paymentMonitor();
  const bad = [{ success: false, errorReason: "transaction_failed" }, { success: "true" }, { success: 1 }, {}, null, "success"];
  for (const result of bad) { await m.afterSettle(ctx({ result })); await m.settleFailure(ctx({ result })); }
  assert.equal(sum(m.totals()), 12);
  assert.deepEqual(m.totals().filter((r) => r.outcome === "settled"), []);
  await m.settleFailure(yes());   // and one that says success is, whichever brings it
  assert.equal(sum(m.totals().filter((r) => r.outcome === "settled")), 1);
});

test("the hooks return nothing, never throw, and return before any output runs", async () => {
  let ran = 0;
  const m = paymentMonitor({ intervalMs: 1, output: () => { ran++; throw Object.assign(new Error("x"), { name: "AfterSettleAbortError" }); } });
  const angry = new Proxy({}, { get() { throw Object.assign(new Error("x"), { name: "AfterSettleAbortError" }); } });
  for (const hook of [m.afterSettle, m.settleFailure]) {
    for (const c of [yes(), no("invalid_payload"), angry, undefined, null, 7, {}, ctx({ requirements: undefined }), ctx({ requirements: angry }), ctx({ paymentPayload: null })]) {
      const back = hook(c as any);
      assert.equal(ran, 0, "the output ran inside a hook");
      assert.equal(await back, undefined);
    }
  }
  assert.equal(ran, 0, "the output ran before the hooks were done");
  while (ran < 2) await new Promise((ok) => setTimeout(ok, 2));   // it does run, later, and its error goes nowhere
});

test("an output that throws, rejects or never ends is called no second time while one call is open", async (t) => {
  t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
  const calls: string[][] = [];
  let end!: (how: "ok" | "no") => void;
  const m = paymentMonitor({ intervalMs: 1000, output: (c) => { calls.push(short(c)); return new Promise((ok, fail) => { end = (h) => h === "ok" ? ok(0) : fail(new Error("no")); }); } });
  await m.afterSettle(yes());
  t.mock.timers.tick(1000);
  assert.deepEqual(calls, [["settled none 1"]]);
  await m.afterSettle(yes());
  t.mock.timers.tick(5000);
  assert.equal(calls.length, 1, "called again while the first call was open");
  const late = m.flush();
  await ticks();
  t.mock.timers.tick(5000);
  assert.equal(await late, false, "flush gives up on an output that never ends");
  assert.equal(calls.length, 1);
  end("no");
  await ticks();
  t.mock.timers.tick(1000);
  assert.deepEqual(calls[1], ["settled none 1"], "the next call brings what is new since the last, once");
  await m.afterSettle(yes());
  const both = [m.flush(), m.flush()];   // flush waits for the open call, then makes one of its own
  end("ok");
  await ticks();
  assert.deepEqual(calls[2], ["settled none 1"]);
  end("ok");
  assert.deepEqual(await Promise.all(both), [true, true]);
  assert.equal(calls.length, 3);
  assert.deepEqual(short(m.totals()), ["settled none 3"], "the totals don't depend on the output");
  for (const output of [() => { throw new Error("x"); }, () => Promise.reject(new Error("x"))]) assert.equal(await paymentMonitor({ output }).flush(), false);
  assert.equal(await paymentMonitor().flush(), true);
  for (const intervalMs of [0, -1, 1.5, NaN, Infinity, 2 ** 31]) assert.throws(() => paymentMonitor({ intervalMs }), /intervalMs/);
  assert.throws(() => paymentMonitor({ output: "x" as any }), /output/);
});

test("the counts kept in memory stay inside their limits", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: Date.parse("2026-12-23T00:30:00Z") });
  const taken: MonitorCount[] = [], m = paymentMonitor({ output: (c) => { taken.push(...c); } });
  const at = (i: number) => yes({ requirements: { scheme: "exact", network: `eip155:${i}` } });
  for (let i = 0; i < MONITOR_ROWS_PER_HOUR + 10; i++) await m.afterSettle(at(i));
  await m.afterSettle(at(0));   // a row that is there still counts
  const other = { hour: "other", network: "other", scheme: "other", phase: "other", outcome: "other", reason: "other" };
  assert.equal(m.totals().length, MONITOR_ROWS_PER_HOUR + 1);
  assert.equal(m.totals()[0].count, 2);
  assert.deepEqual(m.totals().at(-1), { ...other, count: 10 });
  for (let h = 1; h < MONITOR_HOURS + 5; h++) { t.mock.timers.tick(3600_000); await m.afterSettle(yes()); }
  const rows = m.totals(), hours = new Set(rows.map((r) => r.hour));
  assert.equal(hours.size, MONITOR_HOURS + 1);
  assert.ok(!hours.has("2026-12-23T00:00Z") && hours.has("2026-12-25T04:00Z"), [...hours].join());
  assert.deepEqual(rows.at(-1), { ...other, count: 75 + 4 });
  t.mock.timers.setTime(Date.parse("2026-12-20T00:00:00Z"));   // a clock that was set back
  await m.afterSettle(yes());
  assert.equal(m.totals().at(-1)!.count, 80);
  assert.equal(sum(m.totals()), 75 + 52 + 1, "nothing is lost, it only loses its fields");
  await m.flush();
  assert.deepEqual(taken, m.totals(), "what waits for the output has the same limits");
});

