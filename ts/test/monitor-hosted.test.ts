// XC-401: what leaves the seller's server when it turns the hosted monitor on, against receivers on loopback that behave badly.
import { after, test } from "node:test";
import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo, Socket } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { paymentMonitor, type MonitorCount } from "../src/monitor.js";
import { hostedOutput, monitorId, REPORT_FORMAT, REPORT_MAX_BYTES, REPORT_TIMEOUT_MS } from "../src/monitor-hosted.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../.."), NET = "eip155:84532";
const KEY = randomBytes(32).toString("hex");
interface Got { method: string; path: string; headers: http.IncomingHttpHeaders; body: string }
interface Receiver { url: string; got: Got[]; most: () => number; close(): Promise<void> }
const open: Receiver[] = [];
after(() => Promise.all(open.map((r) => r.close())));

/** A receiver that answers each report with the next of `answers`, the last one again and again; "hang" never answers. */
async function receiver(...answers: (number | "hang" | "drop")[]): Promise<Receiver> {
  const got: Got[] = []; let now = 0, most = 0;
  const s = http.createServer((q, r) => {
    let body = ""; most = Math.max(most, ++now);
    q.on("data", (d) => { body += d; });
    r.on("close", () => { now--; });
    q.on("end", () => {
      got.push({ method: q.method ?? "", path: q.url ?? "", headers: q.headers, body });
      const say = answers[Math.min(got.length, answers.length) - 1];
      if (say === "hang") return;
      if (say === "drop") { (q.socket as Socket).destroy(); return; }
      setTimeout(() => r.writeHead(say, say === 307 ? { location: `${url}/elsewhere` } : {}).end(), 20);
    });
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  const mine = { url: `${url}/monitor`, got, most: () => most, close: () => new Promise<void>((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
  open.push(mine);
  return mine;
}
const row = (over: Partial<MonitorCount> = {}): MonitorCount => ({ hour: "2026-12-23T01:00Z", network: NET, scheme: "exact",
  phase: "after-handler", outcome: "settled", reason: "none", count: 1, ...over });
const sale = (): any => ({ paymentPayload: { payload: { authorization: { from: "0xpayer-secret" }, signature: "0xsigned-secret" } },
  requirements: { scheme: "exact", network: NET, amount: "424242", asset: "0xasset-secret", payTo: "0xrecipient-secret" },
  phase: "after-handler", result: { success: true, transaction: "0xtransaction-secret", network: NET } });
const read = (g: Got) => JSON.parse(g.body);

test("the sender sends only when the seller gives both an address and a key, and has no address of its own", async () => {
  const real = globalThis.fetch; let asked = 0;
  globalThis.fetch = (async () => { asked++; throw new Error("nothing may be sent"); }) as typeof fetch;
  try {
    for (const none of [undefined, {}, { url: undefined, key: undefined }, { url: "", key: "" }]) assert.equal(hostedOutput(none), undefined);
    assert.throws(() => hostedOutput({ url: "https://receiver.example/monitor" }), /the key is missing/);
    assert.throws(() => hostedOutput({ key: KEY }), /the address is missing/);
    for (const key of ["short", KEY.toUpperCase().replace(/^./, "A"), `${KEY}00`, `${KEY}\n`]) {
      assert.throws(() => hostedOutput({ url: "https://receiver.example/monitor", key }), (e: Error) => !e.message.includes(key.trim()) && /64 lowercase hex/.test(e.message));
    }
    const m = paymentMonitor({ output: hostedOutput(), intervalMs: 5 });
    await m.afterSettle(sale());
    await new Promise((ok) => setTimeout(ok, 40));
    assert.equal(await m.flush(), true);
    assert.equal(asked, 0);
  } finally { globalThis.fetch = real; }
  const code = readFileSync(path.join(root, "ts/src/monitor-hosted.ts"), "utf8");
  assert.deepEqual(code.match(/\w+:\/\/|\b[\w-]+\.(?:com|dev|io|org|net|ch|app)\b/g), null, "no address stands in the package");
  assert.doesNotMatch(code, /process\.env|globalThis/, "and none is looked for");
});

test("a report holds the counts and the not confirmed number and nothing else, and names the id and never the key", async () => {
  const r = await receiver(204), m = paymentMonitor({ output: hostedOutput({ url: r.url, key: KEY }) });
  await m.afterSettle(sale()); await m.afterSettle(sale());
  assert.equal(await m.flush(), true);
  const id = createHash("sha256").update(Buffer.from(KEY, "hex")).digest("hex");
  assert.equal(await monitorId(KEY), id);
  // the same pair stands in tests/test_monitor_receiver.py: both sides hash the same bytes
  assert.equal(await monitorId("00".repeat(31) + "01"), "ec4916dd28fc4c10d78e287ca5d9cc51ee1ae73cbfde08c6b37324cbfaac8bc5");
  assert.equal(r.got.length, 1);
  const { method, path: at, headers, body } = r.got[0];
  assert.deepEqual([method, at, headers["content-type"], headers.authorization, headers.cookie], ["POST", "/monitor", "application/json", undefined, undefined]);
  assert.deepEqual(JSON.parse(body), { format: REPORT_FORMAT, id, not_confirmed: 0,
    counts: [{ network: NET, scheme: "exact", phase: "after-handler", outcome: "settled", reason: "none", count: 2 }] });
  const all = JSON.stringify([headers, body]);
  for (const secret of [KEY, "secret", "424242", "hour"]) assert.equal(all.includes(secret), false, secret);
  // the same count of two hours is one row, and a report never grows past what the receiver takes
  const send = hostedOutput({ url: r.url, key: KEY })!;
  await send([row({ count: 3 }), row({ hour: "2026-12-23T02:00Z", count: 4 })]);
  assert.deepEqual(read(r.got[1]).counts.map((c: any) => c.count), [7]);
  await send(Array.from({ length: 300 }, (_, i) => row({ network: `eip155:${i}`, count: i + 1 })));
  const large = read(r.got[2]);
  assert.ok(r.got[2].body.length <= REPORT_MAX_BYTES, String(r.got[2].body.length));
  assert.equal(large.counts.reduce((n: number, c: any) => n + c.count, 0), 300 * 301 / 2, "no count is lost by the limit");
  assert.deepEqual([large.counts[0].network, large.counts.at(-1).network, large.counts.at(-1).reason], ["eip155:299", "other", "other"]);
  assert.ok(large.counts.length > 40);
});

test("a receiver that hangs, refuses, redirects or is gone delays and fails no sale", async () => {
  const gone = await receiver(204); await gone.close();
  for (const [name, r] of Object.entries({ hangs: await receiver("hang"), drops: await receiver("drop"), refuses: await receiver(400), limits: await receiver(429),
    fails: await receiver(503), redirects: await receiver(307), says200: await receiver(200), gone })) {
    const before = r.got.length, m = paymentMonitor({ output: hostedOutput({ url: r.url, key: KEY }), intervalMs: 5 });
    await m.afterSettle(sale());
    await new Promise((ok) => setTimeout(ok, 15));   // a report is on its way
    const start = performance.now();
    for (let i = 0; i < 200; i++) await (i % 2 ? m.afterSettle(sale()) : m.settleFailure({ ...sale(), result: undefined, error: new Error("x") }));
    assert.ok(performance.now() - start < 250, `${name}: ${performance.now() - start} ms for 200 sales`);
    assert.equal(m.totals().reduce((n, c) => n + c.count, 0), 201, name);
    if (name !== "hangs") assert.equal(await m.flush(), false, name);
    if (name === "redirects") assert.ok(r.got.slice(before).every((g) => g.path === "/monitor"), "the redirect was not followed");
  }
});

test("one report is open at a time, it is given up after three seconds and never sent again", async () => {
  assert.equal(REPORT_TIMEOUT_MS, 3_000);
  const r = await receiver("hang", 204), send = hostedOutput({ url: r.url, key: KEY })!;
  const start = performance.now();
  const [first, second] = [send([row({ count: 5 })]), send([row({ count: 7 })])];
  await assert.rejects(first, /not confirmed/);
  const took = performance.now() - start;
  assert.ok(took >= 2_900 && took < 4_500, `given up after ${took} ms`);
  await second;
  assert.equal(r.most(), 1, "the second waited for the first");
  assert.equal(r.got.length, 2);
  assert.deepEqual(r.got.map((g) => read(g).counts[0].count), [5, 7], "the five were not sent again");
});

test("the counts of a report that was not confirmed are named as not confirmed in the next one", async () => {
  const r = await receiver(503, 400, 204, 204), send = hostedOutput({ url: r.url, key: KEY })!;
  await assert.rejects(send([row({ count: 5 }), row({ outcome: "refused", count: 1 })]));
  await assert.rejects(send([row({ count: 2 })]));
  await send([]);                      // nothing new, and still something to say
  await send([]);                      // nothing at all: nothing is sent
  await send([row({ count: 4 })]);
  assert.deepEqual(r.got.map((g) => [read(g).not_confirmed, read(g).counts.map((c: any) => c.count)]), [[0, [5, 1]], [6, [2]], [8, []], [0, [4]]]);
});

test("an address that is not https is refused unless it is loopback", () => {
  for (const url of ["http://receiver.example/monitor", "http://10.0.0.1/monitor", "http://localhost.example/monitor", "http://127.0.0.1.example/",
    "ftp://receiver.example/", "file:///etc/hosts", "receiver.example/monitor", "https://user:pw@receiver.example/monitor"])
    assert.throws(() => hostedOutput({ url, key: KEY }), TypeError, url);
  for (const url of ["https://receiver.example/monitor", "http://127.0.0.1:9/monitor", "http://localhost:9/monitor", "http://[::1]:9/monitor"])
    assert.equal(typeof hostedOutput({ url, key: KEY }), "function", url);
});
