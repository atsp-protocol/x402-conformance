// XC-434: a server whose paid route takes POST alone, as an MCP server that answers tools/call with 402 does, is probed from the command
// line and by every check that fits it. The servers are the examples the GET tests use, sound and faulty, behind a front that takes POST
// with a JSON object and nothing else, and writes down what came (example/post-front.ts).
import { answered } from "./answered.js";
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, test } from "node:test";
import { cacheLeakByAnotherMethod } from "../src/cache.js";
import { probeCrash, SpawnedServer } from "../src/crash.js";
import { lookByGet, probeHead } from "../src/head.js";
import { BASE_SEPOLIA, startDouble, type Double } from "../src/double.js";
import { probeFlows } from "../src/flow.js";
import { probePreempt } from "../src/preempt.js";
import { routeInit, type Result, type RouteRequest } from "../src/probe.js";
import { probeReplicas } from "../src/concurrency.js";
import { probeSettleFault } from "../src/settle-fault.js";
import { probeVerifyFaults } from "../src/verify-faults.js";
import { CRASH_FAULTS } from "../example/crash-server.js";
import { FLOW_FAULTS, startFlowServer } from "../example/flow-server.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startPostFront, type PostFront } from "../example/post-front.js";
import { PREEMPT_FAULTS, startPreemptServer } from "../example/preempt-server.js";
import { newReplicaStore, startReplicaServer } from "../example/replica-server.js";
import { SETTLE_FAULTS, startSettleFaultServer } from "../example/settle-fault-server.js";
import { freePort } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "..", "src", "cli.js");
const DIR = mkdtempSync(path.join(tmpdir(), "x402c-434-"));
after(() => rmSync(DIR, { recursive: true, force: true }));
/** What an agent sends to call a paid tool. */
const CALL = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "report", arguments: {} } });
const POST: RouteRequest = { method: "POST", body: CALL };
const file = (name: string, text: string) => { const f = path.join(DIR, name); writeFileSync(f, text); return f; };
const BODY = file("call.json", CALL);
const status = (r: Result) => r.status ?? (r.pass ? "pass" : "fail"), id = (r: Result) => r.check.split(" ")[0];

const cli = (args: string[], env: Record<string, string> = {}) => new Promise<{ code: number; out: string; err: string }>((ok) => {
  execFile(process.execPath, [CLI, ...args], { timeout: 170_000, encoding: "utf8", maxBuffer: 1 << 26, env: { ...process.env, ...env } },
    (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err }));
});

/** One whole run of `probe` against the server that survives a crash; what reached the paid route is read from the server's own log. */
async function whole(front: "get" | "post", args: string[]): Promise<{ results: Result[]; seen: string[]; error?: string }> {
  const port = await freePort(), log = file(`${front}.log`, "");
  const r = await cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--start", `node ${path.join(HERE, "post-start.js")}`,
    "--full", "--retry", "--browser", "--crash", "--extended", ...args],
  { POST_PORT: String(port), POST_LOG: log, POST_STORE: path.join(DIR, `${front}-store.json`), POST_FRONT: front });
  assert.ok(r.out.startsWith("{"), r.err.slice(-600));
  return { ...JSON.parse(r.out), seen: readFileSync(log, "utf8").trim().split("\n") };
}
// Both runs at once, and once for the three tests that read them. They start when the first of those tests asks: a run that picks
// other tests of this file starts none, so nothing is left running when the file ends and its folder goes.
type Whole = Awaited<ReturnType<typeof whole>>;
let started: Promise<[Whole, Whole]> | undefined;
const runs = () => (started ??= Promise.all([whole("get", []), whole("post", ["--method", "POST", "--body", BODY])]));

test("probe with a method and a body grades a route that takes POST alone", async () => {
  const [get, post] = await runs();
  assert.deepEqual([get.error, post.error], [undefined, undefined]);
  const by = (rs: Result[]) => Object.fromEntries(rs.map((r) => [id(r), r]));
  const g = by(get.results), p = by(post.results);
  assert.deepEqual(Object.keys(p), Object.keys(g), "the same checks in the same order");
  // XC-497: the front refuses another method with 405, the one unpaid GET saw that, and the two checks that ask about GET do not apply
  for (const i of ["R16", "R17"]) {
    assert.equal(status(p[i]), "not_applicable");
    assert.match(String((p[i].detail as any).reason), /GET.*This route is paid by POST: one unpaid GET was answered 405, so it takes no GET/, i);
    assert.equal((p[i].detail as any).get_status, 405);
  }
  // the same server, the same verdict by either method; the double's own tests hold what each verdict means
  // R35 is asked of a server that looks the payment up before /verify and writes it down after. Since XC-467 the copies that arrive within
  // 300 ms meet in that gap, by either method; before, it was chance (2 of 16 runs passed). Each run holds its own verdict against what it counted.
  const settles = (r: Result) => (r.detail as any).settle_calls;
  for (const r of [g.R35, p.R35]) assert.equal(status(r), settles(r) === 1 ? "pass" : "fail", JSON.stringify(r.detail).slice(0, 600));
  for (const i of Object.keys(g).filter((x) => x !== "R16" && x !== "R17")) {
    if (!(i === "R35" || (i === "R28" && settles(g.R35) !== settles(p.R35)))) assert.equal(status(p[i]), status(g[i]), `${i}: ${JSON.stringify(p[i].detail).slice(0, 600)}`);
    assert.equal((p[i].detail as any).method, "POST", `${i} names the method`);
  }
  for (const i of ["R0", "R1", "R5", "R14", "R20b", "R23", "R27", "R30", "R31"]) assert.equal(status(p[i]), "pass", i);
  for (const i of ["R19", "R21"]) assert.match(JSON.stringify(p[i].detail), /nothing was (graded|paid)/, `${i} says why not`);
});

test("no request of that run reaches the paid route by another method", async () => {
  const { seen } = (await runs())[1];
  assert.ok(seen.length > 50, `${seen.length} requests`);
  assert.equal(seen[0], "POST body", "the first question, whether the server is up, included");
  // XC-497: ONE unpaid GET without a body, the look that shows whether R16 and R17 apply; it is never paid and never a verdict
  assert.deepEqual(seen.filter((l) => l !== "POST body" && l !== "POST body paid"), ["GET", "OPTIONS"], "one look, and R32's preflight is a browser's own");
});

test("without a method the requests are the ones they were", async () => {
  // Written down on 7519cc8e, before the options existed: the requests of the same run, equal ones after each other counted once (how
  // often a run asks whether the server is up is a matter of time). R37 (XC-453) adds seven payments before the HEAD: its control, its five
  // and the one without `accepted`. R40 and R41 add one group before the preflight: the payment they buy the goods with, and the same one six times more; what
  // goes to another spelling of the address is no request to the paid route and is not written down. R18 adds four payments to its own group:
  // for each of the two words that refuse a settled Solana payment at /verify, one whose answer is lost and the same one again.
  // R43 adds one more group, since R49 after the preflight and beside R31, whose own group moved with it: two payments and two malformed payment headers that have to end in an error answer; its
  // request with an Authorization header carries no payment and counts as a plain GET.
  // R44 and R45 add another: one purchase, and no more here, since the route is paid on Solana (R44) and gives no receipt (R45).
  // R41's last part, behind a payment service that says yes again, adds one: a purchase of its own and that payment four times more.
  // R46 to R48 add one more: three unpaid looks, then a sound payment and one that /settle refuses.
  // R9's payments that come together add six to R9's own group: three one after the other, and three at once.
  // R49 is the last: one unpaid look and a sound payment before R31 and R43, and after them R24's twelve malformed headers (two of them are empty and count as a plain GET), and a sound one.
  // Its question about false signatures adds one group behind it: an unpaid look, a sound payment, fifty false ones at once and a sound one.
  const was = "GET;GET paid;GET;GET paid;GET;GET paid;" + "GET;GET paid;".repeat(7) + "GET;HEAD paid;GET;GET paid;GET;GET paid;GET;GET paid;GET;GET paid;GET;GET paid;GET;"
    + "GET paid;GET;GET paid;GET;GET paid;GET;GET paid;GET;GET paid;GET;OPTIONS;" + "GET paid;GET;".repeat(9) + "GET paid";
  const { seen, results } = (await runs())[0];
  assert.equal(seen.filter((l, i) => l !== seen[i - 1]).join(";"), was);
  assert.ok(seen.filter((l) => l !== "GET").length === 168, `${seen.filter((l) => l !== "GET").length} requests that aren't a plain GET`);
  assert.ok(!results.some((r) => (r.detail as any)?.method), "and no result names a method");
});

/** One check on one build, as a GET route and behind the front as a POST route: both grades. */
type Build = { url: string; paid: string; hook?: string; executed?: () => number | Promise<number>; close(): Promise<void> };
async function both(build: (d: Double) => Promise<Build>, run: (url: string, d: Double, rr: RouteRequest, b: Build) => Promise<Result[]>): Promise<[string, string]> {
  const got: string[] = [];
  for (const rr of [{}, POST]) {
    const d = await startDouble(0), b = await build(d);
    let front: PostFront | null = null;
    try {
      if (rr.method) front = await startPostFront(b.url, [b.paid]);
      const [r] = await run((front?.base ?? new URL(b.url).origin) + b.paid, d, rr, b);
      got.push(status(r));
      if (front) {
        assert.ok(front.seen.length > 0 && front.seen.every((x) => x.method === "POST" && x.jsonBody), `${id(r)}: ${JSON.stringify(front.seen)}`);
        assert.equal((r.detail as any).method, "POST");
      }
    } finally { await front?.close(); await b.close(); await d.close(); }
  }
  return got as [string, string];
}

test("R27 and R25 with POST pass the sound server and fail each faulty one", async () => {
  const net = { network: BASE_SEPOLIA } as const;
  const gap = (f: GapFault) => both(async (d) => { const s = await startGapServer(d.url, f, BASE_SEPOLIA); return { url: s.url, paid: new URL(s.url).pathname, executed: s.executed, close: () => s.close() }; },
    (u, d, rr, b) => probeVerifyFaults(u, d, { ...net, timeoutMs: 800, executed: b.executed, ...rr }));
  assert.deepEqual(await gap(""), ["pass", "pass"]);
  const faults: GapFault[] = ["serve_after_verify_fail", "settle_after_verify_fail", "handler_before_paywall"];
  for (const [f, got] of await Promise.all(faults.map(async (f) => [f, await gap(f)] as const))) assert.deepEqual(got, ["fail", "fail"], `R27 ${f}`);
  const settle = (f: "" | "serve" | (typeof SETTLE_FAULTS)[number]) => both(async (d) => { const s = await startSettleFaultServer(d.url, f, BASE_SEPOLIA);
    return { url: s.url, paid: "/paid", hook: s.hook, close: () => s.close() }; }, (u, d, rr, b) => probeSettleFault(u, d, { ...net, hook: b.hook, ...rr }));
  assert.deepEqual(await Promise.all((["", "serve"] as const).map(settle)), [["pass", "pass"], ["pass", "pass"]]);
  for (const f of SETTLE_FAULTS) assert.deepEqual(await settle(f), ["fail", "fail"], `R25 ${f}`);
});

test("R13, R14, R19 and R21 with POST pass the sound server and fail each faulty one", async () => {
  const net = { network: BASE_SEPOLIA } as const;
  const flow = (f: "" | (typeof FLOW_FAULTS)[number]) => { let handled: Record<string, number> = {};
    return both(async (d) => { const s = await startFlowServer(d.url, f, BASE_SEPOLIA); handled = s.handled; return { url: s.base, paid: "/upfront", close: () => s.close() }; },
      (u, d, rr) => probeFlows(u, d, { ...net, executed: () => handled["/upfront"] ?? 0, ...rr })); };
  const preempt = (f: "" | (typeof PREEMPT_FAULTS)[number]) => both(async (d) => { const s = await startPreemptServer(d.url, f); return { url: s.base, paid: "/paid", close: () => s.close() }; },
    (u, d, rr) => probePreempt(u, d, rr));
  /** Two replicas, with one record between them (sound) or a record each (the fault). */
  const replicas = async (shared: boolean): Promise<[string, string]> => {
    const got: string[] = [];
    for (const rr of [{}, POST]) {
      const d = await startDouble(0), store = newReplicaStore();
      const two = [await startReplicaServer(d.url, { ...net, store }), await startReplicaServer(d.url, { ...net, store: shared ? store : newReplicaStore() })];
      const fronts = await Promise.all(two.map((s) => startPostFront(s.base, ["/report"], { get: !rr.method })));
      try {
        const [r] = await probeReplicas(`${fronts[0].base}/report`, `${fronts[1].base}/report`, d, { ...net, ...rr });
        got.push(status(r));
        assert.ok(fronts.every((f) => f.seen.length > 0 && f.seen.every((x) => x.method === (rr.method ?? "GET"))));
      } finally { for (const x of [...fronts, ...two]) await x.close(); await d.close(); }
    }
    return got as [string, string];
  };
  const crash = (f: "" | (typeof CRASH_FAULTS)[number]) => { let srv: SpawnedServer;
    return both(async (d) => {
      const port = await freePort();
      srv = new SpawnedServer(`node ${path.join(HERE, "..", "example", "crash-server.js")}`, { ...process.env, X402_FACILITATOR_URL: d.url, PORT: String(port),
        CRASH_FAULT: f, CRASH_STORE: path.join(DIR, `store-${f || "sound"}-${port}.json`), EXAMPLE_NETWORK: BASE_SEPOLIA }, "ignore");
      srv.start();
      const url = `http://127.0.0.1:${port}/paid`;
      await answered(url, { ready: (r) => r.status === 402 });
      return { url, paid: "/paid", close: async () => srv.stop() };
    }, (u, d, rr) => probeCrash(u, d, srv, { ...net, deadlineMs: 10_000, upMs: 20_000, ...rr })); };
  const [f, p, r, c] = await Promise.all([
    Promise.all((["", ...FLOW_FAULTS] as const).map(flow)), Promise.all((["", ...PREEMPT_FAULTS] as const).map(preempt)),
    Promise.all([true, false].map(replicas)), Promise.all((["", ...CRASH_FAULTS] as const).map(crash))]);
  for (const [name, got] of [["R19", f], ["R21", p], ["R13", r], ["R14", c]] as const) {
    assert.deepEqual(got[0], ["pass", "pass"], `${name}, the sound server`);
    got.slice(1).forEach((g, i) => assert.deepEqual(g, ["fail", "fail"], `${name}, faulty build ${i + 1}`));
  }
});

test("probe refuses a body with GET, a file that is no JSON and a host off loopback without permission before it sends anything", async () => {
  let asked = 0;
  const s = http.createServer((_q, r) => { asked++; r.writeHead(402); r.end(); });
  await new Promise<void>((ok) => s.listen(0, "0.0.0.0", ok));
  const { port } = s.address() as AddressInfo, on = `http://127.0.0.1:${port}/paid`, off = `http://0.0.0.0:${port}/paid`;
  const started = path.join(DIR, "started"), start = ["--start", `node -e "require('fs').writeFileSync('${started}', '')"`];
  try {
    for (const [args, why] of [
      [["--resource", on, "--body", BODY], /--body needs --method POST/],
      [["--resource", on, "--method", "GET", "--body", BODY], /--body needs --method POST/],
      [["--resource", on, "--method", "HEAD"], /--method takes the method it is paid on/],
      [["--resource", on, "--method", "POST", "--body", file("no.json", "{ not json")], /holds no JSON/],
      [["--resource", on, "--method", "POST", "--body", path.join(DIR, "absent.json")], /could not be read/],
      [["--resource", off, "--method", "POST", "--body", BODY], /--method POST off loopback needs --operator-permission/],
      [["--cheap", on, "--expensive", on, "--method", "POST"], /--method and --body go with resource, or with probe --resource/],
    ] as [string[], RegExp][]) {
      const r = await cli(["probe", "--port", "0", ...args, ...start]);
      assert.equal(r.code, 2, args.join(" "));
      assert.match(r.err, why);
    }
    assert.equal(asked, 0, "no request was sent");
    assert.throws(() => readFileSync(started), "and no server was started");
  } finally { s.closeAllConnections(); s.close(); }
});

test("a body that is a JSON-RPC call says that it takes both kinds of answer, and another body says what it said", () => {
  const both = "application/json, text/event-stream", accept = (body: string, own?: Record<string, string>) => routeInit({ method: "POST", body }, own).headers.accept;
  assert.deepEqual([accept(CALL), accept(`[${CALL}]`), accept(CALL, { accept: "application/json" })], [both, both, both]);
  for (const b of ["{}", "null", "[]", "not json", '{"jsonrpc":"1.0"}']) assert.equal(accept(b), undefined, b);
  assert.equal(accept("{}", { accept: "application/json" }), "application/json");
  assert.deepEqual(routeInit(undefined), { method: "GET", headers: {} });
});

// XC-497: R16 and R17 ask about GET. On a route that is paid by another method ONE unpaid GET shows whether they apply; three cases.
test("a POST route that refuses GET: R16 and R17 do not apply, and the run is as complete as by GET", async () => {
  const [get, post] = (await runs()) as any[];
  const open = (rs: Result[]) => rs.filter((r) => status(r) === "unsupported").map(id).sort();
  assert.deepEqual(open(post.results), open(get.results), "the POST run leaves open what the GET run leaves open, and nothing more");
  assert.equal(post.complete, get.complete);
  assert.deepEqual([...post.not_tested].sort(), [...get.not_tested].sort());
  assert.ok(!post.not_tested.some((x: string) => /^R1[67]\b/.test(x)), JSON.stringify(post.not_tested));
});

/** A paid route that takes POST. It answers an unpaid GET as `get` says and a HEAD as `head` says: a status, or null for no answer. */
async function shopThat(get: number | null, head: number | null = get): Promise<{ url: string; asked: () => string[]; close(): Promise<void> }> {
  const asked: string[] = [];
  const server = http.createServer((rq, rs) => {
    if (rq.method !== "POST") asked.push(rq.method ?? "");
    const say = rq.method === "POST" ? 402 : rq.method === "HEAD" ? head : get;
    if (say === null) return void rq.socket.destroy();
    rs.writeHead(say, { "content-type": "application/json", ...(say >= 300 && say < 400 ? { location: "/elsewhere" } : {}), ...(say === 405 ? { allow: "GET, POST" } : {}) });
    rs.end(rq.method === "HEAD" ? undefined : "{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, asked: () => asked,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
/** R16 and R17 by the same one look, as the command does it. */
async function askedOfGet(url: string, double: Double): Promise<Result[]> {
  const look = await lookByGet(url, "POST");
  return [...await probeHead(url, double, { ...POST, look }), cacheLeakByAnotherMethod("POST", look)];
}

test("a POST route that answers GET without a price: R16 and R17 do not apply, and say which status showed it", async () => {
  const double = await startDouble(0);
  try {
    for (const seen of [200, 204]) {
      const s = await shopThat(seen);
      try {
        for (const r of await askedOfGet(s.url, double)) {
          assert.equal(status(r), "not_applicable", `${seen}: ${JSON.stringify(r.detail)}`);
          assert.match(String((r.detail as any).reason), new RegExp(`one unpaid GET was answered ${seen} without a price, so it is not paid by GET`));
          assert.equal((r.detail as any).get_status, seen);
        }
        assert.deepEqual(s.asked(), ["GET"], "one look for both checks, and it is a GET");
      } finally { await s.close(); }
    }
    for (const refused of [404, 405, 501]) {
      const s = await shopThat(refused);
      try {
        for (const r of await askedOfGet(s.url, double)) {
          assert.equal(status(r), "not_applicable", `${refused}`);
          assert.match(String((r.detail as any).reason), new RegExp(`one unpaid GET was answered ${refused}, so it takes no GET`));
        }
      } finally { await s.close(); }
    }
    assert.equal(double.calls.length, 0, "a look pays nothing and asks the payment service nothing");
  } finally { await double.close(); }
});

test("a POST route that is paid by GET too: R16 and R17 stay open and say to run it by GET; a look that shows neither changes nothing", async () => {
  const double = await startDouble(0);
  try {
    // paid by GET; and the two kinds a look by HEAD would get wrong: HEAD refused with 405 and Allow: GET, POST; HEAD not routed at all
    for (const head of [402, 405, 404]) {
      const paid = await shopThat(402, head);
      try {
        for (const r of await askedOfGet(paid.url, double)) {
          assert.equal(status(r), "unsupported", `HEAD ${head}: ${JSON.stringify(r.detail)}`);
          assert.match(String((r.detail as any).reason), /one unpaid GET was answered 402: it is paid by GET too\. Run the probe once more without --method/);
        }
        assert.deepEqual(paid.asked(), ["GET"]);
      } finally { await paid.close(); }
    }
    // a redirect is not followed and says nothing of a price; a refusal that speaks of something else, an error, no answer
    for (const neither of [301, 308, 400, 401, 403, 500, 503, null]) {
      const s = await shopThat(neither);
      try {
        for (const r of await askedOfGet(s.url, double)) {
          assert.equal(status(r), "unsupported", `${neither}: ${JSON.stringify(r.detail)}`);
          assert.match(String((r.detail as any).reason), /which shows neither that it is paid by GET nor that it isn't/);
        }
      } finally { await s.close(); }
    }
    // off loopback the look needs the permission that the POST run needs anyway: without it no request leaves this machine
    const away = await lookByGet("https://shop.example/paid", "POST");
    assert.equal(away.status, null);
    assert.match(String(away.not_sent), /shop\.example is off loopback, so nothing was sent/);
    const r = cacheLeakByAnotherMethod("POST", away);
    assert.equal(status(r), "unsupported");
    assert.ok(!("get_status" in (r.detail as object)), "no status is named where nothing was sent");
  } finally { await double.close(); }
});
