// The front Worker never throws, whatever the container does: cold, never starting, throwing, hanging or failing.
// Run: node --test deploy/cloudflare/mcp-container/test/front.test.mjs
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { AGENT_INDEX, containerFetch, FORWARDED, handleFetch, READY_ASK_MS, refusal, START_HEADER, START_TIMEOUT_MS } from "../src/front.mjs";
import { PATH as COORDINATOR_PATH } from "../src/coordinator.mjs";
import { CORS, MCP_TTL_S, forCache } from "../../edge-cache.js";

const req = (path = "/mcp") => new Request("https://x402conf-mcp.example" + path);
const fast = { startTimeoutMs: 40, answerTimeoutMs: 40 };

test("the default bounded wait is finite", () => {
  assert.ok(Number.isFinite(START_TIMEOUT_MS) && START_TIMEOUT_MS > 0);
});

test("healthz is answered by the Worker, without touching the container", async () => {
  const env = { MCP: { getByName() { throw new Error("healthz must not touch the container"); } } };
  const r = await handleFetch(req("/healthz"), env);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), "ok");
});

test("a front that cannot reach the container answers 503, never throws", async () => {
  const env = { MCP: { getByName: () => ({ fetch: async () => { throw new Error("cold"); } }) } };
  const r = await handleFetch(req(), env);
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
});

/** The three facts of a refusal, the same in the body and in the headers. */
async function factsOf(r) {
  const b = await r.json();
  assert.match(b.request_id, /^[0-9a-f]{32}$/);
  assert.equal(r.headers.get("x-request-id"), b.request_id);
  assert.equal(r.headers.get("retry-after"), String(b.retry_after_s));
  assert.equal(r.headers.get("x-ran"), b.ran === null ? "unknown" : String(b.ran));
  assert.ok(b.not_done.length > 10);
  return b;
}

test("a 503 from the front says that nothing ran, when to come back, and carries a request id", async () => {
  const never = { running: false, start: async () => {}, getTcpPort: () => ({ fetch: async () => { throw new Error("no"); } }) };
  const broken = { running: false, start: async () => { throw new Error("no start"); }, getTcpPort: () => ({}) };
  for (const c of [never, broken]) {
    const b = await factsOf(await containerFetch(req(), c, fast));
    assert.equal(b.ran, false);
    assert.match(b.not_done, /no check was run and nothing was charged/);
    assert.equal(b.retry_after_s, 5);
  }
  // once the request was passed on nobody at the front can say whether it ran, and the answer does not claim it
  const seen = [];
  const silent = { running: true, getTcpPort: () => ({ fetch: async (q) => {
    if (new URL(q.url).pathname === "/healthz") return new Response("ok");
    seen.push(q.headers.get("x-request-id"));
    return new Promise(() => {});
  } }) };
  const lost = await factsOf(await containerFetch(req("/full-run"), silent, fast));
  assert.equal(lost.ran, null);
  assert.match(lost.not_done, /not known whether it ran.*never a second one/);
  assert.deepEqual(seen, [lost.request_id], "the server inside was given the same id");
  const noStub = await factsOf(await handleFetch(req(), { MCP: { getByName: () => ({ fetch: async () => { throw new Error("cold"); } }) } }));
  assert.equal(noStub.ran, null);
});

test("a 429 says that nothing ran, when to come back, and carries a request id", async () => {
  // the server inside limits; the front hands its answer on as it is, under the id the front gave the request
  const container = { running: true, getTcpPort: () => ({ fetch: async (q) => new URL(q.url).pathname === "/healthz" ? new Response("ok")
    : refusal(429, { error: "limited", notDone: "no tool was called, no check was run and nothing was charged", retryAfterS: 60,
      id: q.headers.get("x-request-id") }, { rpc: -32000 }) }) };
  const r = await containerFetch(req(), container, fast);
  assert.equal(r.status, 429);
  const b = await factsOf(r.clone());
  assert.equal(b.ran, false); assert.equal(b.retry_after_s, 60);
  const { ran, not_done, retry_after_s, request_id } = b;
  assert.deepEqual(b.error.data, { ran, not_done, retry_after_s, request_id }, "and where a JSON-RPC client looks");
  const mine = "0123456789abcdef".repeat(2);
  const named = await containerFetch(new Request(req(), { headers: { "x-request-id": mine } }), container, fast);
  assert.equal((await factsOf(named)).request_id, mine);
});

test("a cold container that never runs answers 503 after the bounded wait", async () => {
  const container = { running: false, start: async () => {}, getTcpPort: () => ({ fetch: async () => new Response("x") }) };
  const t0 = Date.now();
  const r = await containerFetch(req(), container, fast);
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
  assert.ok(Date.now() - t0 < 2000, "it waited no longer than the deadline");
});

test("a start that throws answers 503", async () => {
  const container = { running: false, start: async () => { throw new Error("no image"); } };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a container fetch that rejects answers 503", async () => {
  const container = { running: true, getTcpPort: () => ({ fetch: async () => { throw new Error("down"); } }) };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a container fetch that hangs answers 503 at the deadline", async () => {
  const container = { running: true, getTcpPort: () => ({ fetch: () => new Promise(() => {}) }) };
  assert.equal((await containerFetch(req(), container, fast)).status, 503);
});

test("a cold container that starts is forwarded once", async () => {
  let started = 0;
  const container = { running: false, start: async () => { started += 1; container.running = true; },
    getTcpPort: () => ({ fetch: async () => new Response("up", { status: 200 }) }) };
  const r = await containerFetch(req(), container, fast);
  assert.equal(r.status, 200);
  assert.equal(started, 1);
});

// XC-356. A container whose server refuses its port `refuse` times after each start, as a listening port that is not
// open yet does. `asks` holds the time of every readiness ask, `calls` every request that is not one.
function cold({ refuse = 0, running = false, answer = () => new Response("up") } = {}) {
  let left = refuse;
  const c = { running, starts: 0, asks: [], calls: [],
    start: async () => { c.starts += 1; c.running = true; left = refuse; },
    stop: () => { c.running = false; },
    getTcpPort: () => ({ fetch: async (r) => {
      if (new URL(r.url).pathname === "/healthz") {
        c.asks.push(Date.now());
        if (left-- > 0) throw new Error("connection refused");
        return new Response("ok");
      }
      c.calls.push(r.url);
      return answer(r);
    } }) };
  return c;
}
const long = { startTimeoutMs: 5000, answerTimeoutMs: 1000 };

test("a cold container whose server refuses its port three times is waited for and the caller is answered 200", async () => {
  const c = cold({ refuse: 3 });
  const r = await containerFetch(req(), c, long);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), "up");
  assert.equal(c.asks.length, 4);
});

test("the request of the caller is forwarded once however many readiness asks the start took", async () => {
  const c = cold({ refuse: 3 });
  const post = new Request("https://x402conf-mcp.example/mcp", { method: "POST", body: "{}" });
  assert.equal((await containerFetch(post, c, long)).status, 200);
  assert.equal(c.calls.length, 1);
  // three callers of one start: one start, one line of asks, each request forwarded once
  const d = cold({ refuse: 2 });
  const all = await Promise.all(["/a", "/b", "/c"].map((p) => containerFetch(req(p), d, long)));
  assert.deepEqual(all.map((r) => r.status), [200, 200, 200]);
  assert.deepEqual([d.starts, d.asks.length, d.calls.length, new Set(d.calls).size], [1, 3, 3, 3]);
});

test("a server that is not ready inside the bounded wait is answered 503 with Retry-After", async () => {
  const c = cold({ refuse: Infinity });
  const t0 = Date.now();
  const r = await containerFetch(req(), c, { startTimeoutMs: 600, answerTimeoutMs: 1000 });
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
  assert.equal(c.calls.length, 0);
  assert.ok(Date.now() - t0 >= 590 && Date.now() - t0 < 2000);
  // a server that answers its health check with anything but 200 is not ready either
  const calls = [];
  const starting = { running: true, getTcpPort: () => ({ fetch: async (q) => { calls.push(new URL(q.url).pathname);
    return new Response("starting", { status: 503 }); } }) };
  assert.equal((await containerFetch(req(), starting, { startTimeoutMs: 300, answerTimeoutMs: 1000 })).status, 503);
  assert.deepEqual([...new Set(calls)], ["/healthz"], "the caller's request was not sent to it");
});

test("a ready container is not asked for readiness again and a failed forward on it is answered 503 at once", async () => {
  let down = false;
  const c = cold({ refuse: 1, answer: () => { if (down) throw new Error("down"); return new Response("up"); } });
  await containerFetch(req(), c, long);
  const asked = c.asks.length;
  assert.equal((await containerFetch(req(), c, long)).status, 200);
  down = true;
  const t0 = Date.now();
  const r = await containerFetch(req(), c, long);
  assert.equal(r.status, 503);
  assert.equal(r.headers.get("retry-after"), "5");
  assert.ok(Date.now() - t0 < 200, "it waited for nothing");
  assert.equal(c.asks.length, asked);
  assert.equal(c.calls.length, 3);
});

test("an answer held for a start carries the start header with the milliseconds waited and an answer from a ready container carries none", async () => {
  const c = cold({ refuse: 2 });
  const t0 = Date.now();
  const first = await containerFetch(req(), c, long);
  const took = Date.now() - t0;
  const ms = first.headers.get(START_HEADER);
  assert.match(ms, /^[1-9]\d*$/);
  assert.ok(Number(ms) >= 2 * READY_ASK_MS - 10 && Number(ms) <= took, `${ms} of ${took}`);
  assert.equal((await containerFetch(req(), c, long)).headers.get(START_HEADER), null);
  // the first caller's time ends during the start; the second, who waited too, meets an answer on the next ask
  const d = cold({ refuse: 2 });
  const [gone, stayed] = await Promise.all([containerFetch(req(), d, { startTimeoutMs: 400, answerTimeoutMs: 100 }),
    containerFetch(req(), d, long)]);
  assert.deepEqual([gone.status, stayed.status], [503, 200]);
  assert.ok(Number(stayed.headers.get(START_HEADER)) >= 400);
  // a copy of the Worker that does not know the container yet, and finds it ready: nobody was held
  const warm = cold({ running: true });
  const both = await Promise.all([containerFetch(req(), warm, long), containerFetch(req(), warm, long)]);
  assert.deepEqual(both.map((r) => [r.status, r.headers.get(START_HEADER)]), [[200, null], [200, null]]);
});

test("an answer stored in the edge cache does not carry the start header", async () => {
  const held = await containerFetch(req(), cold({ refuse: 1 }), long);
  assert.ok(held.headers.get(START_HEADER));
  // what index.js stores: the text of the answer under the one header it names, never the answer's own headers
  const stored = forCache(await held.text(), MCP_TTL_S, { "content-type": "application/json" });
  assert.equal(stored.headers.get(START_HEADER), null);
  assert.deepEqual([...stored.headers.keys()].sort(), ["cache-control", "content-type"]);
});

test("readiness asks are at least 250 ms apart", async () => {
  assert.equal(READY_ASK_MS, 250);
  const c = cold({ refuse: 4 });
  await Promise.all([containerFetch(req(), c, long), containerFetch(req(), c, long)]);
  // a wait that ended without an answer, and the next caller right after it
  const d = cold({ refuse: Infinity });
  const short = { startTimeoutMs: 300, answerTimeoutMs: 100 };
  await containerFetch(req(), d, short); await containerFetch(req(), d, short);
  for (const { asks } of [c, d]) {
    assert.ok(asks.length >= 2);
    for (let i = 1; i < asks.length; i++) assert.ok(asks[i] - asks[i - 1] >= 249, `${asks[i] - asks[i - 1]} ms`);
  }
});

test("a container that has stopped is asked for readiness again at its next start", async () => {
  const c = cold({ refuse: 1 });
  await containerFetch(req(), c, long);
  assert.equal(c.asks.length, 2);
  c.stop();
  const again = await containerFetch(req(), c, long);
  assert.equal(again.status, 200);
  assert.ok(again.headers.get(START_HEADER));
  assert.deepEqual([c.starts, c.asks.length, c.calls.length], [2, 4, 2]);
});

test("a container that dies during its start is started again for the callers who still wait", async () => {
  let starts = 0; const at = [];
  const c = { running: false, start() { starts += 1; at.push(Date.now()); c.running = true;
      if (starts === 1) setTimeout(() => { c.running = false; }, 300); },
    getTcpPort: () => ({ fetch: async (r) => {
      if (starts < 2 || !c.running) throw new Error("connection refused");
      return new Response(new URL(r.url).pathname === "/healthz" ? "ok" : "up"); } }) };
  // a caller every 100 ms, before and after the death, each with 3 s of its own
  const callers = [];
  for (let i = 0; i < 8; i++) {
    callers.push(containerFetch(req(), c, { startTimeoutMs: 3000, answerTimeoutMs: 1000 }));
    await new Promise((r) => setTimeout(r, 100));
  }
  const all = await Promise.all(callers);
  assert.deepEqual([...new Set(all.map((r) => r.status))], [200]);
  assert.ok(all.every((r) => Number(r.headers.get(START_HEADER)) > 0));
  assert.equal(starts, 2);
  assert.ok(at[1] - at[0] >= 990, "two starts are at least a second apart");
});

test("a container that dies at every start ends in 503 for each caller, with no more than one start a second", async () => {
  let starts = 0;
  const c = { running: false, start() { starts += 1; c.running = true; setTimeout(() => { c.running = false; }, 50); },
    getTcpPort: () => ({ fetch: async () => { throw new Error("connection refused"); } }) };
  const t0 = Date.now(); const callers = []; const took = [];
  for (let i = 0; i < 12; i++) {                 // callers keep coming for longer than one of them may wait
    const began = Date.now();
    callers.push(containerFetch(req(), c, { startTimeoutMs: 1200, answerTimeoutMs: 100 })
      .then((r) => { took.push(Date.now() - began); return r.status; }));
    await new Promise((r) => setTimeout(r, 200));
  }
  assert.deepEqual([...new Set(await Promise.all(callers))], [503]);
  assert.ok(Math.max(...took) < 1700, `a caller waited ${Math.max(...took)} ms`);
  assert.ok(starts >= 2 && starts <= 1 + Math.ceil((Date.now() - t0) / 1000), `${starts} starts`);
});

// XC-384: which addresses go to the container.
const BASE = "https://x402conf-mcp.example";
/** A namespace of containers that notes what reached it. */
function pool() {
  const seen = [];
  return { seen, MCP: { getByName: () => ({ fetch: async (q) => {
    seen.push(`${q.method} ${new URL(q.url).pathname}`);
    return new Response("from the container");
  } }) } };
}
const UNKNOWN = ["/", "/robots.txt", "/favicon.ico", "/.well-known/nothing.json", "/mcp/", "/MCP", "/check/x", "/full-run2", "/wp-login.php?x=/mcp"];

test("a GET or HEAD for an unknown address is answered 404 without touching the container", async () => {
  const env = pool();
  for (const method of ["GET", "HEAD"]) for (const path of UNKNOWN) {
    const r = await handleFetch(new Request(BASE + path, { method }), env);
    assert.equal(r.status, 404, `${method} ${path}`);
    assert.equal(r.headers.get(START_HEADER), null);
    if (method === "HEAD") assert.equal(await r.text(), "");
  }
  // the exception for an event stream is a GET's alone
  const head = await handleFetch(new Request(BASE + "/nowhere", { method: "HEAD", headers: { accept: "text/event-stream" } }), env);
  assert.equal(head.status, 404);
  assert.deepEqual(env.seen, []);
});

test("the 404 names the MCP address and the agent index and a page can read it", async () => {
  for (const [env, mcp] of [[{ MCP_BASE: "https://mcp.example" }, "https://mcp.example/mcp"], [{}, `${BASE}/mcp`]]) {
    const r = await handleFetch(req("/nowhere"), { ...pool(), ...env });
    assert.equal(r.headers.get("content-type"), "application/json");
    for (const [name, value] of Object.entries(CORS)) assert.equal(r.headers.get(name), value, name);
    assert.match(r.headers.get("x-request-id"), /^[0-9a-f]{32}$/);
    const text = await r.text();
    assert.ok(!text.includes("\n"), "one line");
    assert.deepEqual(JSON.parse(text), { error: "nothing is served at this address", mcp, agent_index: AGENT_INDEX });
  }
  // the agent index is the page the site serves from agent/index.json
  assert.ok(AGENT_INDEX.startsWith("https://") && AGENT_INDEX.endsWith("/agent/index.json"));
  assert.ok(readFileSync(new URL("../../../../docs/site/llms.txt", import.meta.url), "utf8").includes(AGENT_INDEX), "the address the site itself names");
});

/** Every address the server's own source answers by GET: each path written in http.ts, but "/" (its default for a request
 *  without one) and /healthz (the front's own), and the sign-in addresses. */
function served(http, oauth) {
  const paths = [...http.matchAll(/["'`](\/[^"'`\s]*)["'`]/g)].map((m) => m[1]).filter((p) => p !== "/" && p !== "/healthz");
  const list = /export const OAUTH_PATHS = \[([^\]]*)\]/.exec(oauth);
  assert.ok(paths.length && list, "the source is no longer written the way this test reads it");
  return [...new Set([...paths, ...[...list[1].matchAll(/"([^"]+)"/g)].map((m) => m[1])])].sort();
}

test("every address the server answers by GET is forwarded and the list equals the one in the server source", async () => {
  const [http, oauth] = ["http", "oauth"].map((f) => readFileSync(new URL(`../../../../ts/mcp/src/${f}.ts`, import.meta.url), "utf8"));
  assert.deepEqual([...FORWARDED].sort(), served(http, oauth));
  // an address added to the server alone is seen, whichever way it is written
  for (const [h, o] of [[http + '\nif (path === "/monitor") {}', oauth], [http + "\nif (path.startsWith('/monitor')) {}", oauth],
    [http, oauth.replace('"/token"]', '"/token", "/monitor"]')]]) assert.ok(served(h, o).includes("/monitor"));
  const env = pool();
  for (const method of ["GET", "HEAD"]) for (const path of FORWARDED) {
    assert.equal((await handleFetch(new Request(`${BASE}${path}?url=x`, { method }), env)).status, 200, `${method} ${path}`);
    assert.equal(env.seen.pop(), `${method} ${path}`);
  }
});

test("a GET that asks for an event stream is forwarded whatever its address", async () => {
  const env = pool();
  for (const accept of ["text/event-stream", "application/json, text/event-stream", "Text/Event-Stream;q=0.9"]) for (const path of UNKNOWN) {
    await handleFetch(new Request(BASE + path, { headers: { accept } }), env);
    assert.equal(env.seen.pop(), `GET ${new URL(BASE + path).pathname}`, `${accept} ${path}`);
  }
});

test("a POST to any address is forwarded as before", async () => {
  const env = pool();
  for (const method of ["POST", "OPTIONS", "DELETE"]) for (const path of [...UNKNOWN, "/mcp", "/register", "/token"]) {
    await handleFetch(new Request(BASE + path, { method }), env);
    assert.equal(env.seen.pop(), `${method} ${new URL(BASE + path).pathname}`);
  }
});

test("an address of the front itself is answered as before", async () => {
  // the whole front (index.js), with a stand-in for the one import that exists at Cloudflare alone
  const kit = mkdtempSync(join(tmpdir(), "front-"));
  after(() => rmSync(kit, { recursive: true, force: true }));
  cpSync(fileURLToPath(new URL("../../", import.meta.url)), kit, { recursive: true, filter: (p) => !p.includes("node_modules") });
  writeFileSync(join(kit, "package.json"), '{"type":"module"}');
  const file = join(kit, "mcp-container", "src", "index.js"), named = 'import { DurableObject } from "cloudflare:workers";';
  const source = readFileSync(file, "utf8");
  assert.ok(source.includes(named));
  writeFileSync(file, source.replace(named, "class DurableObject {}"));
  const { default: front } = await import(pathToFileURL(file).href);
  const totals = { windows: { day: {}, week: {}, month: {}, total: {} } };
  const env = { ...pool(), MCP_BASE: "https://mcp.example", RANGE_BASE: "https://range.example", SUITE_VERSION: "0.0.0",
    STATS: { getByName: () => ({ fetch: async () => Response.json(totals) }), idFromName: () => "all", get: () => ({ fetch: async () => Response.json(totals) }) } };
  const own = ["/healthz", "/llms.txt", "/openapi.json", "/agent/catalog.json", "/mcp/server-card", "/.well-known/agent.json",
    "/.well-known/agent-card.json", "/.well-known/ai-catalog.json", "/stats"];
  for (const path of own) {
    const got = await front.fetch(new Request(BASE + path), env, {});
    assert.equal(got.status, 200, path);
    assert.ok((await got.text()).length > 1, path);
    // and a HEAD is that answer without its body: no 404 for a page that is there
    const head = await front.fetch(new Request(BASE + path, { method: "HEAD" }), env, {});
    assert.equal(head.status, 200, `HEAD ${path}`);
    assert.equal(head.headers.get("content-type"), got.headers.get("content-type"), path);
    assert.notEqual(head.headers.get("content-length"), "0", path);
    if (path !== "/healthz") assert.equal(await head.text(), "", path);
  }
  assert.equal((await front.fetch(new Request(`${BASE}/.well-known/x402`), env, {})).status, 404, "not configured: its own 404, as before");
  const inner = await front.fetch(new Request(BASE + COORDINATOR_PATH), env, {});
  assert.deepEqual([inner.status, await inner.text()], [404, "not found"], "the coordinator's address keeps its own answer");
  assert.deepEqual(env.seen, []);
  assert.equal((await front.fetch(new Request(`${BASE}/robots.txt`), env, {})).status, 404);
  assert.deepEqual(env.seen, [], "nor does an unknown one reach a container through the whole front");
  assert.equal(await (await front.fetch(new Request(`${BASE}/full-run`, { method: "HEAD" }), env, {})).text(), "from the container");
});
