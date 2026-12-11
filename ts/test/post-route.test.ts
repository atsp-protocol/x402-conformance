// XC-145: a route that is paid on POST only (a JSON-RPC endpoint, say). The probes and the library take a method and a
// JSON body; every request a probe sends to the paid route then carries them, its payment header beside them. GET stays
// the default and a GET run is graded as before. The fixture refuses a POST without a JSON object body, and records
// every request, so each test can see what a probe sent.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { execFile } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { probe, type Result } from "../src/probe.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { probePending } from "../src/pending.js";
import { probeRetry } from "../src/retry.js";
import { probeAbort } from "../src/abort.js";
import { probeCacheLeak } from "../src/cache.js";
import { probeMalformedHeader } from "../src/header.js";
import { checkPaymentRequired, fetch402 } from "../src/resource.js";
import { runConformance } from "../src/testing.js";
import { startPostServer, type SeenRequest } from "../example/post-server.js";
import http from "node:http";
import type { AddressInfo } from "node:net";
import * as L from "../src/index.js";

const BODY = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tts.synthesize", params: { text: "hello" } });
const ids = (rs: Result[]) => rs.filter((r) => !r.pass).map((r) => r.check.split(" ")[0]);
const toPaid = (seen: SeenRequest[]) => seen.filter((s) => s.path === "/paid");

/** Every request a probe sent to the paid route was a POST with the JSON body. */
function allPostWithBody(seen: SeenRequest[], what: string) {
  const paid = toPaid(seen);
  assert.ok(paid.length > 0, `${what}: no request reached the route`);
  const off = paid.filter((s) => s.method !== "POST" || !s.jsonBody);
  assert.deepEqual(off, [], `${what}: requests without POST and the body`);
}

describe("POST route", { concurrency: 2 }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`POST route: probes reach the payment path with method POST, and every R0-R10 detail names it, on ${net}`, async () => {
      const d = await startDouble(0);
      const s = await startPostServer(d.url, net);
      try {
        const rs = await probe(s.url, d, { method: "POST", body: BODY, deadlineMs: 10_000 });
        assert.deepEqual(ids(rs), [], JSON.stringify(rs, null, 1));
        assert.equal(rs.length, 11);
        for (const r of rs) assert.equal((r.detail as any)?.method, "POST", `${r.check}: ${JSON.stringify(r.detail)}`);
        allPostWithBody(s.seen, "probe");
        assert.ok(s.seen.some((x) => x.paid), "a paid POST reached the route");
      } finally { await s.close(); await d.close(); }
    });
    test(`POST route: GET default unchanged: P1 fails on the route's 200, and R0 too, on ${net}`, async () => {
      const d = await startDouble(0);
      const s = await startPostServer(d.url, net);
      try {
        const rep = await checkPaymentRequired(s.url);
        const p1 = rep.results.find((r) => r.check.startsWith("P1 "))!;
        assert.equal(p1.status, "fail", JSON.stringify(p1));
        assert.equal((p1.detail as any).http, 200);
        assert.equal((p1.detail as any).method, undefined, "a GET run's detail does not name the method");
        const rs = await probe(s.url, d, { deadlineMs: 10_000 });
        assert.deepEqual(rs.map((r) => [r.check.split(" ")[0], r.status]), [["R0", "fail"]]);
        assert.equal((rs[0].detail as any).method, undefined);
        assert.ok(toPaid(s.seen).every((x) => x.method === "GET"), JSON.stringify(s.seen));
      } finally { await s.close(); await d.close(); }
    });
  }

  test("POST route: a GET answered 405 stays P1 not applicable (XC-129), as before", async () => {
    const d = await startDouble(0);
    const s = await startPostServer(d.url, DEVNET, 405);
    try {
      const rep = await checkPaymentRequired(s.url);
      const p1 = rep.results.find((r) => r.check.startsWith("P1 "))!;
      assert.equal(p1.status, "not_applicable", JSON.stringify(p1));
    } finally { await s.close(); await d.close(); }
  });

  test("POST route: the CLI sends a POST off loopback only with --operator-permission", async () => {
    // 0.0.0.0 is not loopback to the CLI's check, but a connection to it stays on this machine: if the check were
    // missing, the POST would reach this fixture, which records it, and never leave the host.
    const cli = new URL("../src/cli.js", import.meta.url).pathname;
    const d = await startDouble(0);
    const s = await startPostServer(d.url, DEVNET);
    const dir = mkdtempSync(path.join(tmpdir(), "post-route-"));
    const file = path.join(dir, "body.json");
    writeFileSync(file, BODY);
    const far = s.url.replace("127.0.0.1", "0.0.0.0");
    const run = (extra: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
      execFile(process.execPath, [cli, "resource", "--url", far, "--method", "POST", "--body", file, ...extra],
        { timeout: 20_000 }, (e, out, err) => ok({ code: e ? (e as any).code ?? 1 : 0, out, err }));
    });
    try {
      const refused = await run([]);
      assert.equal(refused.code, 2, refused.err);
      assert.match(refused.err, /needs --operator-permission/);
      assert.equal(s.seen.length, 0, "nothing was sent");
      // a DNS name that only starts with "127." is not loopback (XC-157's isLoopback); .example never resolves
      const named = await new Promise<{ code: number; err: string }>((ok) => {
        execFile(process.execPath, [cli, "resource", "--url", "http://127.evil.example/rpc", "--method", "POST",
          "--body", file], { timeout: 20_000 }, (e, _out, err) => ok({ code: e ? (e as any).code ?? 1 : 0, err }));
      });
      assert.equal(named.code, 2, named.err);
      assert.match(named.err, /needs --operator-permission/);
      const ok = await run(["--operator-permission", "https://example.org/consent/1", "--min-interval", "0"]);
      const doc = JSON.parse(ok.out);
      assert.deepEqual([doc.method, doc.operator_permission], ["POST", "https://example.org/consent/1"]);
      assert.deepEqual(s.seen.map((x) => [x.method, x.jsonBody]), [["POST", true]]);
      assert.ok(!ok.out.includes("tts.synthesize"), "the body is not written to the output");
    } finally { await s.close(); await d.close(); }
  });

  test("POST route: the library sends a POST off loopback only with operatorPermission, in every probe", async () => {
    // As the CLI test above: 0.0.0.0 is not loopback to the check, but a connection to it stays on this machine, so a
    // missing check would show up as a request this fixture records, never as one that leaves the host.
    const d = await startDouble(0);
    const s = await startPostServer(d.url, DEVNET);
    const far = s.url.replace("127.0.0.1", "0.0.0.0");
    const near = s.url;
    const post = { method: "POST", body: BODY };
    const refused = /POST request goes to a host off loopback only with the operator's written permission/;
    try {
      await assert.rejects(probe(far, d, post), refused);
      await assert.rejects(probeParallel(far, d, post), refused);
      await assert.rejects(probeReplicas(near, far, d, post), refused);
      await assert.rejects(probePending(far, d, post), refused);
      await assert.rejects(probeRetry(far, d, post), refused);
      await assert.rejects(probeAbort(far, d, post), refused);
      await assert.rejects(probeCacheLeak(far, d, post), refused);
      await assert.rejects(probeMalformedHeader(far, d, post), refused);
      await assert.rejects(fetch402(far, post), refused);
      await assert.rejects(checkPaymentRequired(far, post), refused);
      await assert.rejects(checkPaymentRequired("http://127.evil.example/rpc", post), refused);
      await assert.rejects(checkPaymentRequired(far, { ...post, operatorPermission: "  " }), refused);
      assert.equal(s.seen.length, 0, "nothing was sent");
      const ok = await checkPaymentRequired(far, { ...post, operatorPermission: "https://example.org/consent/1" });
      assert.deepEqual(s.seen.map((x) => [x.method, x.jsonBody]), [["POST", true]]);
      assert.ok(ok.results.length > 0);
    } finally { await s.close(); await d.close(); }
  });

  test("POST route: a body with GET is refused before any request is sent", async () => {
    const d = await startDouble(0);
    const s = await startPostServer(d.url, DEVNET);
    try {
      await assert.rejects(probe(s.url, d, { body: BODY }), /body needs a method other than GET/);
      await assert.rejects(probePending(s.url, d, { method: "GET", body: BODY }), /body needs a method other than GET/);
      assert.equal(s.seen.length, 0);
    } finally { await s.close(); await d.close(); }
  });

  test("POST route: the library's runConformance passes the method and body to the probes", async () => {
    let srv: Awaited<ReturnType<typeof startPostServer>> | undefined;
    const rep = await runConformance({ method: "POST", body: BODY, network: DEVNET,
      start: async (fac) => { srv = await startPostServer(fac, DEVNET); return { url: srv.url, close: () => srv!.close() }; } });
    assert.equal(rep.error, undefined);
    assert.deepEqual(rep.summary.failed_ids, [], JSON.stringify(rep.results, null, 1));
    allPostWithBody(srv!.seen, "runConformance");
  });

  // Every probe module XC-145 changes: each request it sends to the paid route carries POST and the body. Their grades
  // depend on the route (R12 and R13 need payment-identifier, R23 a disconnect); what is asserted is what was sent.
  const modules: [string, (url: string, d: Awaited<ReturnType<typeof startDouble>>) => Promise<unknown>][] = [
    ["R12", (u, d) => probeParallel(u, d, { method: "POST", body: BODY, parallel: 2 })],
    ["R13", (u, d) => probeReplicas(u, u, d, { method: "POST", body: BODY })],
    ["R17", (u, d) => probeCacheLeak(u, d, { method: "POST", body: BODY, timeoutMs: 5000 })],
    ["R18", (u, d) => probePending(u, d, { method: "POST", body: BODY, timeoutMs: 5000, retries: 1 })],
    ["R20", (u, d) => probeRetry(u, d, { method: "POST", body: BODY, clientTimeoutMs: 200, settleDelayMs: 500 })],
    ["R23", (u, d) => probeAbort(u, d, { method: "POST", body: BODY, settleStartMs: 3000 })],
    ["R24", (u) => probeMalformedHeader(u, { calls: [] }, { method: "POST", body: BODY })],
  ];
  for (const [id, run] of modules) {
    test(`POST route: ${id}'s probe sends every request to the route as POST with the body`, async () => {
      const d = await startDouble(0);
      const s = await startPostServer(d.url, DEVNET);
      try {
        const rs = await run(s.url, d) as Result[];
        allPostWithBody(s.seen, id);
        for (const r of rs) assert.equal((r.detail as any)?.method, "POST", `${r.check}: ${JSON.stringify(r.detail)}`);
      } finally { await s.close(); await d.close(); }
    });
  }

  // Owner rule 2: an unpaid request with a method other than GET goes to a host off loopback only with the operator's
  // written permission. The list is read from the library, not written by hand: every exported function is run against
  // a host off loopback, or is listed below with the reason it sends nothing to the host under test. A recording proxy
  // sees each request by its method on the wire, so a send site is found by what it sends, whatever builds the method.
  test("POST route: off loopback without the operator's permission, no exported probe or check sends anything but GET (enumerated)", async () => {
    const out = await offLoopbackSends();
    const names = Object.keys(L).filter((n) => typeof (L as any)[n] === "function").sort();
    const missing = names.filter((n) => !(n in out.runs) && !(n in SENDS_TO_NO_PROBED_HOST));
    assert.deepEqual(missing, [], "an exported function with no off-loopback run and no reason");
    const stale = Object.keys(out.runs).map((n) => n.split(" ")[0]).concat(Object.keys(SENDS_TO_NO_PROBED_HOST))
      .filter((n) => !names.includes(n));
    assert.deepEqual(stale, [], "names in the tables that the library no longer exports");
    for (const [name, o] of Object.entries(out.runs)) {
      assert.deepEqual(o.methods.filter((m) => m !== "GET"), [], `${name} sent an unpaid request other than GET off loopback`);
      if (!UNPAID_NON_GET.includes(name)) continue;
      assert.equal(o.methods.length, 0, `${name}: the refusal must come before the first request, not after it`);
      const refused = o.results.filter((r: any) => NOT_SENT.test(JSON.stringify(r?.detail ?? {})));
      assert.ok(refused.length > 0, `${name}: ${JSON.stringify(o.results).slice(0, 300)}`);
      for (const r of refused) assert.equal(r.status, "unsupported", `${name} ${r.check}`);
    }
    assert.deepEqual(UNPAID_NON_GET.filter((n) => !(n in out.runs)), [], "a gated send site with no run");
  });

  test("POST route: off loopback with the operator's permission, each probe that sends an unpaid POST or HEAD sends it", async () => {
    const out = await offLoopbackSends("https://example.org/consent/1", UNPAID_NON_GET);
    for (const name of UNPAID_NON_GET) {
      const o = out.runs[name];
      assert.ok(o.methods.some((m) => m === "POST" || m === "HEAD"), `${name} sent no POST or HEAD: ${o.methods}`);
      assert.ok(!o.results.some((r: any) => NOT_SENT.test(JSON.stringify(r?.detail ?? {}))), `${name} still refused`);
    }
  });

  test("POST route: x402conf-svm mcp runs off loopback only with --operator-permission, and records it", async () => {
    const cli = new URL("../src/cli.js", import.meta.url).pathname;
    const { startMcpServer, PAID_TOOL } = await import("../example/mcp-server.js");
    const d = await startDouble(0);
    const mcp = await startMcpServer(d.url, "", DEVNET);
    const p = await offLoopback(mcp.url);
    const far = p.at(mcp.url);
    const dir = mkdtempSync(path.join(tmpdir(), "post-route-mcp-"));
    const run = (extra: string[]) => new Promise<{ code: number; err: string }>((ok) => {
      execFile(process.execPath, [cli, "mcp", "--url", far, "--tool", PAID_TOOL, "--min-interval", "0", ...extra],
        { timeout: 20_000 }, (e, _out, err) => ok({ code: e ? (e as any).code ?? 1 : 0, err }));
    });
    try {
      const refused = await run([]);
      assert.equal(refused.code, 2, refused.err);
      assert.match(refused.err, /mcp off loopback needs --operator-permission/);
      assert.equal(p.methods.length, 0, "nothing was sent");
      const file = path.join(dir, "mcp.json");
      const ok = await run(["--operator-permission", "https://example.org/consent/1", "--out", file]);
      assert.equal(ok.code, 0, ok.err);
      const doc = JSON.parse((await import("node:fs")).readFileSync(file, "utf8"));
      assert.equal(doc.operator_permission, "https://example.org/consent/1");
      assert.ok(p.methods.includes("POST"), `${p.methods}`);
      assert.ok(doc.checks.some((c: any) => c.check.startsWith("X1") && c.pass), JSON.stringify(doc.checks).slice(0, 300));
    } finally { await p.close(); await mcp.close(); await d.close(); }
  });
});

/** A recording proxy on loopback, reached as http://0.0.0.0:<port>: the probes see a host off loopback (0.0.0.0 is not
 * localhost, 127/8 or ::1), and no packet leaves the machine. It forwards each request to `target` and records the
 * method of each one that carries no payment (an unpaid request); paid requests are XC-157's, checked in signer.test. */
async function offLoopback(target: string) {
  const t = new URL(target);
  const methods: string[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    const chunks: Buffer[] = [];
    for await (const c of rq) chunks.push(c as Buffer);
    const body = Buffer.concat(chunks);
    const paid = !!(rq.headers["payment-signature"] || rq.headers["x-payment"] || body.includes('"x402/payment"'));
    if (!paid) methods.push(String(rq.method));
    const up = http.request({ host: t.hostname, port: t.port, path: rq.url, method: rq.method,
      headers: { ...rq.headers, host: t.host } }, (r) => { rs.writeHead(r.statusCode ?? 502, r.headers); r.pipe(rs); });
    up.on("error", () => { if (!rs.headersSent) rs.writeHead(502); rs.end(); });
    up.end(body);
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const port = (proxy.address() as AddressInfo).port;
  return { methods, at: (u: string) => { const x = new URL(u); x.protocol = "http:"; x.hostname = "0.0.0.0"; x.port = String(port); return x.toString(); },
    close: () => new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); }) };
}

const NOT_SENT = /a (POST|HEAD) request goes to a host off loopback only with the operator's written permission \(--operator-permission\); 0\.0\.0\.0:\d+ is off loopback, so nothing was sent/;

/** The probes that send an unpaid request other than GET of their own: R11c's POST, G1's message/send, every request of
 * an MCP session, and R16a's HEAD. Off loopback without the permission each is unsupported before its first request. */
const UNPAID_NON_GET = ["probeBinding (R11c, by method)", "checkA2aMirrorsHttp", "checkMcpPaymentRequired", "checkMcpSeller",
  "unpaidToolCall", "probeMcpTransport", "McpSession", "probeUnpaidHead"];

/** Exported functions that send nothing to the host under test, each with the reason. */
const SENDS_TO_NO_PROBED_HOST: Record<string, string> = {
  PortInUseError: "an error class", RequestBudgetExceeded: "an error class",
  SpawnedServer: "starts and stops the caller's own server command; the requests are probeCrash's, run below",
  commandControl: "runs the caller's kill and restart commands; it sends no request",
  createPacedFetch: "wraps the caller's fetch: it sends only what its caller asks for, as each paced run here does",
  startDouble: "starts the facilitator double on loopback", startSchemeDouble: "starts the scheme double on loopback",
  checkClientHandles402: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientKeepsV2: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientOfferPolicy: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientRejectsPaymentRequiredContent: "a client check: the caller's client fetches a loopback route it starts",
  checkClientRetry: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  check402: "grades an answer passed in", checkMcpOffer: "grades a PaymentRequired object passed in",
  checkId: "reads a check's id from its name", explain: "formats a result", fixUrl: "builds a link",
  funnelFooter: "formats text", isLoopback: "reads a URL", itemProblems: "grades an object passed in",
  makeReport: "builds a report", markedPrivate: "reads headers passed in", normalise: "rewrites a result",
  notApplicable: "builds a result", offerOf: "reads an answer passed in", parseRpc: "parses text passed in",
  passed: "reads results", paymentRef: "builds a reference", paymentRequiredProblems: "grades an answer passed in",
  requirementProblems: "grades an object passed in", anonymise: "rewrites a case", scrub: "rewrites text",
  shareUrl: "builds a link; the caller opens it", userAgent: "builds a header value",
  doubleTransaction: "builds a fake transaction", batchPayload: "builds a payload", uptoPayload: "builds a payload",
  permit2Payload: "builds a payload",
};

/** Every exported probe and check that sends a request, each through its own proxy off loopback. `only` runs a subset. */
async function offLoopbackSends(permission?: string, only?: string[]) {
  const { startExample } = await import("../example/server.js");
  const { startBindingServer } = await import("../example/binding-server.js");
  const { startA2aAgent, startDiscoveryServer } = await import("../example/discovery-server.js");
  const { startMcpServer, PAID_TOOL } = await import("../example/mcp-server.js");
  const d = await startDouble(0);
  const sd = await L.startSchemeDouble(0);
  const op = permission ? { operatorPermission: permission } : {};
  const ex = await startExample(d.url, "", 0, DEVNET);
  const bind = await startBindingServer(d.url, "", DEVNET, 0);
  const a2a = await startA2aAgent(d.url);
  const disc = await startDiscoveryServer();
  const mcp = await startMcpServer(d.url, "", DEVNET);
  const servers = [ex, bind, a2a, disc, mcp];
  const proxies: Awaited<ReturnType<typeof offLoopback>>[] = [];
  const via = async (u: string) => { const p = await offLoopback(u); proxies.push(p); return p.at(u); };
  const noop = { kill: async () => {}, restart: async () => {} };
  const t = { timeoutMs: 4000 };
  const tool = async () => ({ url: await via(mcp.url), tool: PAID_TOOL });
  const RUN: Record<string, () => Promise<any>> = {
    probe: async () => L.probe(await via(ex.url), d, { deadlineMs: 4000, ...op }),
    probeRetry: async () => L.probeRetry(await via(ex.url), d, { clientTimeoutMs: 200, settleDelayMs: 300, ...op }),
    probeHead: async () => L.probeHead(await via(ex.url), d, { ...t, ...op }),
    probeParallel: async () => L.probeParallel(await via(ex.url), d, { parallel: 2, ...op }),
    probeReplicas: async () => { const u = await via(ex.url); return L.probeReplicas(u, u, d, op); },
    probePending: async () => L.probePending(await via(ex.url), d, { ...t, retries: 1, ...op }),
    probeCacheLeak: async () => L.probeCacheLeak(await via(ex.url), d, { ...t, ...op }),
    probeAbort: async () => L.probeAbort(await via(ex.url), d, { settleStartMs: 1500, ...op } as any),
    probeDelivery: async () => L.probeDelivery({ error: await via(ex.url) }, d, { ...t, ...op }),
    probeStatus: async () => L.probeStatus({ paid: { url: await via(ex.url), status: 200 } } as any, d, { ...t, ...op }),
    probeBinding: async () => L.probeBinding({ cheap: await via(`${bind.base}/cheap`),
      expensive: await via(`${bind.base}/expensive`) }, d, DEVNET, op),
    // probeBinding stops after a refused R11 control, so R11c runs on its own.
    "probeBinding (R11c, by method)": async () => L.probeBinding({ byMethod: await via(`${bind.base}/item`) }, d, DEVNET, op),
    probeFlows: async () => L.probeFlows(await via(ex.url), d, op),
    probeCrash: async () => L.probeCrash(await via(ex.url), d, noop, { deadlineMs: 4000, upMs: 4000, ...op }),
    probeSiwx: async () => L.probeSiwx(await via(ex.url), d, { ...t, ...op } as any),
    probePreempt: async () => L.probePreempt(await via(ex.url), d, { ...t, ...op }),
    probeUpto: async () => L.probeUpto(await via(ex.url), sd, { ...t, ...op }),
    probeBatch: async () => L.probeBatch(await via(ex.url), sd, { ...t, redeem: async () => [], ...op }),
    probeMcpTransport: async () => L.probeMcpTransport(await tool(), d, { ...t, ...op }),
    probeUnpaidHead: async () => L.probeUnpaidHead(await via(ex.url), { ...t, ...op }),
    probeMalformedHeader: async () => L.probeMalformedHeader(await via(ex.url), { calls: [] } as any, op),
    checkPaymentRequired: async () => (await L.checkPaymentRequired(await via(ex.url), op)).results,
    fetch402: async () => [await L.fetch402(await via(ex.url))],
    checkDiscovery: async () => L.checkDiscovery(await via(disc.base), t),
    checkA2aMirrorsHttp: async () => L.checkA2aMirrorsHttp({ a2aUrl: await via(`${a2a.base}/a2a`),
      httpUrl: await via(`${a2a.base}/generate`) }, { ...t, ...op }),
    checkMcpPaymentRequired: async () => L.checkMcpPaymentRequired(await tool(), { ...t, ...op }),
    checkMcpSeller: async () => L.checkMcpSeller(await tool(), { ...t, ...op }),
    unpaidToolCall: async () => (await L.unpaidToolCall(await tool(), { ...t, ...op })).results,
    McpSession: async () => {
      const a = await new L.McpSession(await via(mcp.url), 4000, undefined, permission).initialize();
      return [{ check: "MCP initialize", status: a.refused ? "unsupported" : "answered", detail: { reason: a.refused } }];
    },
  };
  const runs: Record<string, { results: any[]; methods: string[] }> = {};
  try {
    for (const [name, run] of Object.entries(RUN)) {
      if (only && !only.includes(name)) continue;
      const from = proxies.length;
      const got = await run();
      runs[name] = { results: Array.isArray(got) ? got : [got], methods: proxies.slice(from).flatMap((p) => p.methods) };
    }
  } finally {
    for (const p of proxies) await p.close();
    for (const s of servers) await s.close();
    await sd.close(); await d.close();
  }
  return { runs };
}

