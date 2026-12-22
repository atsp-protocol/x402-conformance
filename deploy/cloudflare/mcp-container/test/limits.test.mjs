// XC-359: the limits of the whole service, with a clock of the test's. Run: node --test deploy/cloudflare/mcp-container/test/limits.test.mjs
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { Coordinator, PATH, SECRET_HEADER } from "../src/coordinator.mjs";
import { PER_INSTANCE } from "../src/front.mjs";
import { callerOf, Limits, MAX_PER_WINDOW, SERVICE_MAX_PER_WINDOW, WINDOW_MS } from "../src/limits.mjs";
import { COUNT_AGAIN_MS, route } from "../src/route.mjs";

const SECRET = "the-secret-of-this-deploy", IP = "203.0.113.7";

/** The front, its containers and the coordinator, as the Worker binds them. The clock moves by hand, and so do the timers. */
function service({ holdUntil = 0 } = {}) {
  let open;   // the containers answer once they have been given `holdUntil` requests
  const held = new Promise((r) => { open = r; });
  const clock = { t: 1_000_000 }, lines = [], counts = new Map(), served = [], asked = [];
  let timers = [];
  const later = (fn, ms) => { timers = [...timers, { fn, at: clock.t + ms }]; return 1; };
  const log = (l) => { lines[lines.length] = l; };
  const start = () => new Coordinator({ now: () => clock.t, log, limits: new Limits({ now: () => clock.t, log, later, counts }) });
  let coordinator = start();
  const env = { COORDINATOR_SECRET: SECRET,
    COORDINATOR: { getByName: () => ({ fetch: async (r) => { asked[asked.length] = r.url; return coordinator.handle(r, SECRET); } }) },
    MCP: { getByName: (name) => ({ fetch: async () => { served[served.length] = name; if (served.length >= holdUntil) open(); await held; return new Response("{}"); } }) } };
  return { env, clock, lines, counts, served, asked,
    restart() { counts.clear(); timers = []; coordinator = start(); },
    advance(ms) { clock.t += ms; const due = timers.filter((x) => x.at <= clock.t); timers = timers.filter((x) => x.at > clock.t); for (const x of due) x.fn(); },
    call: (ip = IP, path = "/mcp", method = "POST") => route(new Request("https://mcp.example" + path, { method, headers: { "cf-connecting-ip": ip } }), env,
      { timeoutMs: 60_000 }) };   // a slow machine must not turn a count into "out of reach", which has a test of its own
}
async function fill(s, n, ip) { for (let i = 0; i < n; i++) assert.equal((await s.call(ip)).status, 200, `${i}`); }

test("one address is limited at the same count whichever containers serve it", async () => {
  const s = service({ holdUntil: MAX_PER_WINDOW });
  // all at once, so that the front spreads them over its containers
  const statuses = (await Promise.all(Array.from({ length: MAX_PER_WINDOW + 50 }, () => s.call()))).map((r) => r.status);
  assert.equal(statuses.filter((x) => x === 200).length, MAX_PER_WINDOW);
  assert.equal(statuses.filter((x) => x === 429).length, 50);
  assert.ok(new Set(s.served).size > 1 && MAX_PER_WINDOW > PER_INSTANCE, `served by ${new Set(s.served).size} containers`);
  assert.equal((await s.call("203.0.113.8")).status, 200, "another address is not limited by it");
  assert.equal((await s.call(IP, "/mcp", "GET")).status, 200, "the stream of an MCP client has a count of its own, as in the container");
  assert.equal((await s.call(IP, "/mcp", "OPTIONS")).status, 200, "a preflight is not counted, as in the container");
  assert.equal((await s.call(IP, "/check?url=x", "GET")).status, 429, "every other path is one count");
  const inside = readFileSync(new URL("../../../../ts/mcp/src/http.ts", import.meta.url), "utf8");
  assert.equal(Number(/MAX_PER_WINDOW = (\d+);/.exec(inside)[1]), MAX_PER_WINDOW, "the container's own limit is the same number");
});

test("the service's own ceiling refuses when every caller is under its own limit", async () => {
  const s = service();
  // one address far past its limit first: what it is refused must not fill the service
  await fill(s, MAX_PER_WINDOW);
  for (let i = 0; i < 1000; i++) assert.equal((await s.call()).status, 429);
  const others = SERVICE_MAX_PER_WINDOW - MAX_PER_WINDOW;
  for (let i = 0; i < others; i++) assert.equal((await s.call(`198.51.100.${i % 100}`)).status, 200, `${i}`);
  const held = s.counts.size, r = await s.call("192.0.2.1");
  assert.equal(r.status, 429);
  assert.match((await r.json()).error.message, /6000 requests a minute to the whole service/);
  assert.equal(s.counts.size, held, "a full service opens no new count");
  assert.equal((await s.call("192.0.2.2")).status, 429);
  assert.deepEqual(s.lines, ["limited: one client passed 600 requests in a minute", "limited: the service passed 6000 requests in a minute"]);
  s.advance(WINDOW_MS);
  assert.equal((await s.call("192.0.2.1")).status, 200);
});

test("a limited request is answered 429 with Retry-After and is not forwarded to a container", async () => {
  const s = service();
  await fill(s, MAX_PER_WINDOW);
  s.advance(20_500);
  const before = s.served.length, r = await s.call();
  assert.equal(r.status, 429);
  assert.equal(s.served.length, before);
  assert.equal(r.headers.get("retry-after"), "40", "when its window ends, rounded up");
  assert.equal(r.headers.get("x-ran"), "false");
  assert.equal(r.headers.get("access-control-allow-origin"), "*");
  const b = await r.json();
  assert.deepEqual([b.error.code, b.error.data.ran, b.ran, b.retry_after_s, b.request_id], [-32000, false, false, 40, r.headers.get("x-request-id")]);
});

test("no address is held in the clear, written to storage or written to a log", async () => {
  const s = service(), t = service();
  await fill(s, MAX_PER_WINDOW); await s.call(); await t.call();
  const keys = [...s.counts.keys()];
  assert.equal(keys.length, 1); assert.match(keys[0], /^[0-9a-f]{64}$/);
  assert.notEqual(keys[0], createHash("sha256").update(IP).digest("hex"), "a hash without a key can be looked up");
  assert.notEqual(keys[0], [...t.counts.keys()][0], "every start has a key of its own");
  assert.ok(s.asked.length && s.asked.every((u) => !u.includes(IP)), "the address is in no URL, which a request log would show");
  assert.equal(s.lines.length, 1); assert.ok(!s.lines.join().includes(IP));
  // the object that holds them is given no storage, and neither file names one but in a comment
  const code = (f) => readFileSync(new URL("../src/" + f, import.meta.url), "utf8").replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.match(code("index.js"), /class RunCoordinator extends DurableObject \{\s*async fetch\(request\) \{ return \(this\.coordinator \?\?= new Coordinator\(\)\)/);
  for (const f of ["limits.mjs", "coordinator.mjs"]) assert.doesNotMatch(code(f), /storage|\.put\(|\bsql\b/i, f);
});

test("a restart of the coordinator forgets every count", async () => {
  const s = service();
  await fill(s, MAX_PER_WINDOW);
  assert.equal((await s.call()).status, 429);
  s.restart();
  assert.equal((await s.call()).status, 200);
});

test("a count is gone when its window ends", async () => {
  const s = service();
  await s.call(); s.advance(30_000); await s.call("203.0.113.8");
  assert.equal(s.counts.size, 2);
  s.advance(29_999); assert.equal(s.counts.size, 2);
  s.advance(1); assert.equal(s.counts.size, 1, "deleted by the timer: nobody asked");
  s.advance(30_000); assert.equal(s.counts.size, 0);
  await fill(s, MAX_PER_WINDOW);
  assert.equal((await s.call()).status, 429);
  s.advance(WINDOW_MS);
  assert.equal((await s.call()).status, 200);
});

test("with the coordinator out of reach the request is forwarded and the container's own limit decides", async () => {
  const logged = [], log = console.log;
  console.log = (l) => { logged[logged.length] = l; };
  try {
    let clock = 1_000_000;
    const now = () => clock, request = () => new Request("https://mcp.example/mcp", { method: "POST", headers: { "cf-connecting-ip": IP } });
    const own = { status: 429, body: "the container's own answer" };
    for (const [why, fetch] of [["throws", async () => { throw new Error(`refused ${IP}`); }], ["hangs", () => new Promise(() => {})],
      ["another secret", async () => new Response("not found", { status: 404 })], ["no JSON", async () => new Response("?")]]) {
      let asks = 0;
      const env = { COORDINATOR_SECRET: SECRET, COORDINATOR: { getByName: () => ({ fetch: (r) => { asks++; return fetch(r); } }) },
        MCP: { getByName: () => ({ fetch: async () => new Response(own.body, { status: own.status }) }) } };
      for (let i = 0; i < 3; i++) {
        const r = await route(request(), env, { timeoutMs: 20, now });
        assert.deepEqual([r.status, await r.text()], [own.status, own.body], why);
      }
      assert.equal(asks, 1, `${why}: the next callers are not held up`);
      clock += COUNT_AGAIN_MS;
      await route(request(), env, { timeoutMs: 20, now });
      assert.equal(asks, 2, `${why}: asked again after a while`);
    }
    // without the secret nobody is asked at all
    const off = { COORDINATOR: { getByName() { throw new Error("asked"); } }, MCP: { getByName: () => ({ fetch: async () => new Response("{}") }) } };
    assert.equal((await route(request(), off)).status, 200);
    assert.ok(logged.length === 8 && logged.every((l) => l.startsWith("coordinator: ") && !l.includes(IP)), logged.join("\n"));
  } finally { console.log = log; }
});

test("an IPv6 caller is counted by its network of 64 bits, however the address is written", async () => {
  const s = service();
  for (let i = 0; i < MAX_PER_WINDOW; i++) assert.equal((await s.call(`2001:db8:1:2:${(i * 7).toString(16)}::${i.toString(16)}`)).status, 200, `${i}`);
  for (const same of ["2001:db8:1:2::1", "2001:0DB8:0001:0002:0000:0000:0000:0001", "2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2:a:b:203.0.113.9"]) {
    assert.equal((await s.call(same)).status, 429, same);
  }
  assert.equal(s.counts.size, 1, "one network, one count");
  for (const other of ["2001:db8:1:3::1", "2001:db8:1::1", "2001:db8::1:2:0:0:1", "::1"]) assert.equal((await s.call(other)).status, 200, other);
  assert.equal(callerOf("2001:db8::1"), "2001:db8:0:0::/64"); assert.equal(callerOf("::"), "0:0:0:0::/64");
  assert.equal(callerOf("fe80:1:2:3:4:5:6:7"), "fe80:1:2:3::/64"); assert.equal(callerOf("not:an address"), "not:an address");
});

test("an IPv4 address written as IPv6 is counted as that IPv4 address", async () => {
  const s = service();
  await fill(s, MAX_PER_WINDOW, "203.0.113.7");
  for (const same of ["::ffff:203.0.113.7", "::FFFF:cb00:7107", "0:0:0:0:0:ffff:cb00:7107"]) assert.equal((await s.call(same)).status, 429, same);
  assert.equal((await s.call("::ffff:203.0.113.8")).status, 200);
  assert.equal(callerOf("::ffff:0.0.0.1"), "0.0.0.1"); assert.equal(callerOf("203.0.113.7"), "203.0.113.7"); assert.equal(callerOf("unknown"), "unknown");
});

test("the coordinator counts only for who has the secret", async () => {
  const c = new Coordinator({ log: () => {} });
  const ask = (secret, body) => c.handle(new Request("http://c" + PATH, { method: "POST", headers: { [SECRET_HEADER]: secret }, body: JSON.stringify(body) }), SECRET);
  assert.equal((await ask("wrong", { op: "count", caller: IP })).status, 404);
  assert.deepEqual(await (await ask(SECRET, { op: "count", caller: IP })).json(), { limited: null });
  assert.equal((await ask(SECRET, { op: "count" })).status, 400);
});
