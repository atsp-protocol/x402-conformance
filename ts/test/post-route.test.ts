// XC-145: a route that is paid on POST only (a JSON-RPC endpoint, say). The probes and the library take a method and a
// JSON body; every request a probe sends to the paid route then carries them, its payment header beside them. GET stays
// the default and a GET run is graded as before. The fixture refuses a POST without a JSON object body, and records
// every request, so each test can see what a probe sent.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { execFile } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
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
import * as T from "../src/testing.js";
import ts from "typescript";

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
  // written permission. Every sender is found, not listed by hand from memory: in the source, each function of ts/src
  // that holds a way to send (fetch, fetchNoFollow, a fetch passed in, node:http or https used as a value) must be in
  // SENDERS with how it is gated; at run time, every public function runs against a host off loopback through a proxy
  // that sees each unpaid request by its method on the wire, whatever builds that method.
  test("POST route: unpaid send gate: every sender is enumerated in the source (each function of ts/src that holds a way to send, found by value)", () => {
    const found = sourceSenders(new URL("../../src/", import.meta.url).pathname);
    const missing = Object.keys(found).filter((k) => !(k in SENDERS)).map((k) => `${k} (${found[k].join(", ")})`);
    assert.deepEqual(missing, [], "a function of ts/src that can send a request and is not in SENDERS with its gate");
    const stale = Object.keys(SENDERS).filter((k) => !(k in found));
    assert.deepEqual(stale, [], "SENDERS names a function that no longer sends, or no longer exists");
    // A new send inside a listed function changes its count: read that send's gate, then change the count.
    const moved = Object.keys(found).filter((k) => k in SENDERS && found[k].length !== SENDERS[k][0])
      .map((k) => `${k}: ${found[k].length} (${found[k].join(", ")}), SENDERS says ${SENDERS[k][0]}`);
    assert.deepEqual(moved, [], "a listed function's number of ways to send changed");
    for (const k of ["binding.ts:get", "crash.ts:request", "mcp-transport.ts:McpSession.constructor", "header.ts:probeMalformedHeaderRun"])
      assert.ok(k in found, `the finder no longer sees ${k}: it would miss a sender like it`);
  });

  test("POST route: unpaid send gate: at run time, off loopback without the permission, no public function of either entry point sends anything but GET", async () => {
    const out = await offLoopbackSends();
    const names = publicFunctions();
    const ran = new Set(Object.keys(out.runs).map((k) => k.split(" ")[0]));
    const missing = names.filter((n) => !ran.has(n) && !(n in SENDS_TO_NO_PROBED_HOST));
    assert.deepEqual(missing, [], "a public function with no off-loopback run and no reason");
    const stale = Object.keys(out.runs).map((n) => n.split(" ")[0]).concat(Object.keys(SENDS_TO_NO_PROBED_HOST))
      .filter((n) => !names.includes(n));
    assert.deepEqual(stale, [], "names in the tables that the package no longer exports");
    for (const [name, o] of Object.entries(out.runs)) {
      assert.equal(o.threw, undefined, `${name} threw: ${o.threw}`);
      assert.deepEqual(o.methods.filter((m) => m !== "GET"), [], `${name} sent an unpaid request other than GET off loopback`);
    }
    for (const name of UNPAID_NON_GET) assertRefused(out.runs[name], name);
    // R32's preflight is an OPTIONS request, and no permission lifts that: off loopback the probe sends nothing at all.
    const r32 = out.runs.probeBrowserClient;
    assert.deepEqual([r32.methods, r32.results.map((r: any) => r.status)], [[], ["unsupported"]], JSON.stringify(r32));
    assert.match(JSON.stringify(r32.results[0].detail), /runs on loopback only: nothing was sent/);
  });

  test("POST route: unpaid send gate: R11c swap challenge off loopback is unsupported before any request without the permission, with no throw, and sends its POST with it", async () => {
    await gatedSite(["probeBinding (R11c, by method)"]);
  });

  test("POST route: unpaid send gate: G1 A2A message/send off loopback is unsupported before any request without the permission, with no throw, and sends its POST with it", async () => {
    await gatedSite(["checkA2aMirrorsHttp"]);
  });

  test("POST route: unpaid send gate: MCP session POST off loopback is unsupported before any request without the permission, with no throw, and is sent with it", async () => {
    await gatedSite(["McpSession", "unpaidToolCall", "checkMcpPaymentRequired", "checkMcpSeller", "probeMcpTransport", "probeMcpOwnTerms", "probeMcpAfterSale",
      "createPacedFetch (passed to unpaidToolCall)"]);
  });

  test("POST route: unpaid send gate: R16a HEAD off loopback is unsupported before any request without the permission, with no throw, and is sent with it", async () => {
    await gatedSite(["probeUnpaidHead", "createPacedFetch (passed to probeUnpaidHead)"]);
  });

  test("POST route: unpaid send gate: the mcp CLI (x402conf-svm mcp) runs off loopback only with --operator-permission, and records it", async () => {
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

/** Each named run off loopback: without the permission it resolves (no throw), the proxy saw no request at all, and
 * each refused result is unsupported with the reason naming the host; with the permission its POST or HEAD is sent. */
async function gatedSite(sites: string[]) {
  const without = await offLoopbackSends(undefined, sites);
  for (const name of sites) assertRefused(without.runs[name], name);
  const withIt = await offLoopbackSends("https://example.org/consent/1", sites);
  for (const name of sites) {
    const o = withIt.runs[name];
    assert.equal(o.threw, undefined, `${name} threw with the permission: ${o.threw}`);
    assert.ok(o.methods.some((m) => m === "POST" || m === "HEAD"), `${name} sent no POST or HEAD with the permission: ${o.methods}`);
    assert.ok(!o.results.some((r: any) => NOT_SENT.test(JSON.stringify(r?.detail ?? {}))), `${name} still refused`);
  }
}

function assertRefused(o: { results: any[]; methods: string[]; threw?: string } | undefined, name: string) {
  assert.ok(o, `${name}: no run`);
  assert.equal(o.threw, undefined, `${name} threw instead of grading unsupported: ${o.threw}`);
  assert.equal(o.methods.length, 0, `${name}: the refusal must come before the first request, not after it`);
  const refused = o.results.filter((r: any) => NOT_SENT.test(JSON.stringify(r?.detail ?? {})));
  assert.ok(refused.length > 0, `${name}: ${JSON.stringify(o.results).slice(0, 300)}`);
  for (const r of refused) assert.equal(r.status, "unsupported", `${name} ${r.check}`);
}

/** Every function the package exports, from both entry points ("." and "./testing"). */
function publicFunctions(): string[] {
  const all = { ...L, ...T } as Record<string, unknown>;
  return Object.keys(all).filter((n) => typeof all[n] === "function").sort();
}

/** A recording proxy on loopback, reached as http://0.0.0.0:<port>: the probes see a host off loopback (0.0.0.0 is not
 * localhost, 127/8 or ::1), and no packet leaves the machine. It forwards each request to `target` and records the
 * method of each one that carries no payment (an unpaid request); paid requests are XC-157's, checked in signer.test. */
async function offLoopback(target: string) {
  const t = new URL(target);
  const methods: string[] = [];
  const proxy = http.createServer(async (rq, rs) => {
    const chunks: Buffer[] = [];
    try { for await (const c of rq) chunks.push(c as Buffer); } catch { return; }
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

/** The runs that send an unpaid request other than GET of their own: R11c's POST, G1's message/send, every request of
 * an MCP session, and R16a's HEAD, also with a fetch passed in. Off loopback without the permission each is unsupported
 * before its first request. */
const UNPAID_NON_GET = ["probeBinding (R11c, by method)", "checkA2aMirrorsHttp", "checkMcpPaymentRequired", "checkMcpSeller",
  "unpaidToolCall", "probeMcpTransport", "probeMcpOwnTerms", "probeMcpAfterSale", "McpSession", "probeUnpaidHead", "createPacedFetch (passed to probeUnpaidHead)",
  "createPacedFetch (passed to unpaidToolCall)", "probeBodyBinding", "probeItemBinding", "probeEmptyAnswer"];

/** Public functions that send nothing to the host under test, each with the reason. */
const SENDS_TO_NO_PROBED_HOST: Record<string, string> = {
  PortInUseError: "an error class", RequestBudgetExceeded: "an error class",
  ClientRunRejection: "an error class",
  processClient: "runs the caller's client command as a process under the guard; the client's request goes to a seller the client run starts on loopback, and the guard refuses any other host",
  writeGuards: "writes the guard files", guardEnv: "builds the environment that loads the guard",
  readGuardLog: "reads the guard's log file", readAnswer: "parses the client command's stdout",
  SpawnedServer: "starts and stops the caller's own server command; the requests are probeCrash's, run below",
  commandControl: "runs the caller's kill and restart commands; it sends no request",
  startDouble: "starts the facilitator double on loopback", startSchemeDouble: "starts the scheme double on loopback",
  startChainDouble: "starts the stand-in for a node on loopback",
  writesPayments: "writes what the double settled onto the stand-in for a node, in this process; it sends no request",
  checkClientHandles402: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientKeepsV2: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientOfferPolicy: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  checkClientRejectsPaymentRequiredContent: "a client check: the caller's client fetches a loopback route it starts",
  checkClientReportsPrice: "a client check: it starts a recording proxy on loopback and lets the caller's client fetch through it",
  checkClientRedirect: "a client check: it starts a recording proxy and a second origin on loopback and lets the caller's client pay through them",
  checkClientHeaderEncoding: "a client check: it starts a recording proxy on loopback and lets the caller's client pay through it",
  checkClientEchoesExtensions: "a client check: it starts a recording proxy on loopback and lets the caller's client pay through it",
  checkClientLostAnswer: "a client check: it takes no address, and the sellers it starts on loopback are its own",
  checkClientKeepsTerms: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientUnknownScheme: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientAbsurdPrice: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientTinyPrice: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientOddChallenges: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientKeepsTotal: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientKeepsOrigin: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientCancelled: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientReportsReceipt: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientSignIn: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientSecondAddress: "a client check: it takes no address, and the sellers it starts on loopback are its own",
  checkClientTrust: "a client check: it takes no address, and what it starts on loopback is its own",
  checkClientFlows: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkMcpBuyer: "a client check: it takes no address, and the seller it starts on loopback is its own",
  checkClientResumes: "a client check: it starts a seller on loopback and the user's command, which pays it",
  checkClientEndedOnArrival: "a client check: it starts a seller on loopback and the user's command, which pays it",
  checkClientStopsPaying: "a client check: it starts a recording proxy on loopback, lets the caller's client pay it and passes no payment on",
  echoProblems: "compares two objects passed in",
  headerCause: "reads a header value passed in",
  checkClientRetry: "a client check: it starts a seller on loopback and lets the caller's client pay it",
  check402: "grades an answer passed in", checkMcpOffer: "grades a PaymentRequired object passed in",
  bazaarLint: "grades a PaymentRequired object passed in",
  buyerFacts: "restates results passed in",
  answeredByTheHostedService: "sets a word this process puts into its own reports; sends nothing",
  checkId: "reads a check's id from its name", explain: "formats a result", fixUrl: "builds a link",
  funnelFooter: "formats text", isLoopback: "reads a URL", itemProblems: "grades an object passed in",
  warningsOf: "reads the warnings out of results",
  makeReport: "builds a report", markedPrivate: "reads headers passed in", normalise: "rewrites a result",
  notApplicable: "builds a result", offerOf: "reads an answer passed in", parseRpc: "parses text passed in",
  passed: "reads results", paymentRef: "builds a reference", paymentKey: "builds a reference", paymentRequiredProblems: "grades an answer passed in",
  requirementProblems: "grades an object passed in", anonymise: "rewrites a case", scrub: "rewrites text",
  shareUrl: "builds a link; the caller opens it", userAgent: "builds a header value",
  doubleTransaction: "builds a fake transaction", batchPayload: "builds a payload", uptoPayload: "builds a payload",
  permit2Payload: "builds a payload", saveReport: "writes a report file; sends nothing",
  assertX402Conformance: "reads a report passed in",
};

const ROUTE = "a route probe's request: GET unless the caller's RouteRequest names a method, which refuseRoute refuses " +
  "off loopback without the permission at the probe's entry, before anything is sent";
const GATED = "sends an unpaid request other than GET of its own; off loopback without the permission it is refused " +
  "before the first request (the unpaid send gate tests)";
const GET_ONLY = "unpaid requests are GET; a paid one carries a payment, under XC-157's signer gate";
const CLIENT = "a client check: the request goes to a seller the check starts on loopback";
const CLI = "the CLI: its parse refuses a method other than GET off loopback without --operator-permission, and mcp " +
  "without it (the CLI tests)";
const OWN = "the demo seller on loopback calling its own facilitator double; nothing goes to a host under test";
const WRAPPER = "a fetch wrapper: it sends only what its caller asks for, and each caller above is gated";
const LOOPBACK_ONLY = "R32 runs on loopback only: probeBrowserClient answers unsupported for any other host before run() " +
  "is called, with or without the permission, so its OPTIONS preflight never goes to a host off loopback (the run-time test below)";

/** Every function of ts/src that holds a way to send a request, by file and name: how many ways it names (each
 * fetchNoFollow, fetch or network module it names) and how it is gated. */
const SENDERS: Record<string, [number, string]> = {
  "leaves-early.ts:read": [2, ROUTE + " (node:http or https chosen as a value)"], "leaves-early.ts:probeLeavesEarly": [1, ROUTE],
  "abort.ts:payAndDisconnect": [2, ROUTE + " (node:http or https chosen as a value)"], "abort.ts:resend": [1, ROUTE], "abort.ts:probeAbortRun": [1, ROUTE],
  "binding.ts:get": [1, GATED + "; the leaf for R11's requests: it refuses any method other than GET without the permission"],
  "browser-client.ts:probeBrowserClient": [1, LOOPBACK_ONLY], "browser-client.ts:run": [3, LOOPBACK_ONLY],
  "cache.ts:startCache": [1, ROUTE + " (R17's cache on loopback forwards the probe's own requests)"],
  "cache.ts:probeCacheLeakRun": [3, ROUTE],
  "causes.ts:causesOf": [1, "XC-475: one unpaid request by the run's own method, after a sale of this very run; off loopback under whyRouteRefused"],
  "facilitator-hook.ts:(module)": [16, "no check: it runs in the seller's own process under --facilitator-is and stands in front of these ways out, to stop what pays or leaves the machine; it sends nothing of its own"],
  "facilitator-hook.ts:request": [1, "the same: it hands on the shop's own request, to the stand-in when it was for the named payment service"],
  "cli.ts:(module)": [2, "holds what --log puts around the question whether the server is up, and sends nothing"],
  "cli.ts:answers": [2, "waits for the server of --resource, with GET or the method of --method, which the CLI's parse refuses off loopback without the permission"],
  "start-option.ts:taken": [1, "one connection to the address of --start, without a byte: is anything there already? startShop refuses a host off loopback first"],
  "start-option.ts:answers": [1, "waits for the server of --start with GET alone; startShop refuses a host off loopback first"],
  "cli.ts:pacedFetch": [4, CLI + " (atOnce is the log without the pace, for the paid calls of mcp --paid, which the parse holds to loopback)"], "evidence.ts:requestLog": [5, CLI + " (--log: it passes each request of the command on as it is, and keeps a copy)"],
  "advertised.ts:run": [5, "asks each row of the seller's own list once: GET, or the POST, PUT or PATCH a row names, which off loopback is not asked without the permission"],
  "cli.ts:advertisedMain": [1, CLI], "cli.ts:main": [1, CLI + " (--log: it puts the recorder below in front of fetchNoFollow, and sends nothing itself)"],
  "cli.ts:resourceMain": [1, CLI], "cli.ts:liveMain": [3, CLI], "cli.ts:mcpMain": [3, CLI],
  "client-content.ts:checkClientRejectsPaymentRequiredContent": [1, CLIENT], "client-offers.ts:checkClientOfferPolicy": [3, CLIENT],
  "client-offers-more.ts:call": [2, CLIENT + " (its proxy passes on unpaid requests alone, each as a GET)"], "client-offers-more.ts:askMoreOffers": [1, CLIENT],
  "client-status.ts:checkClientHandles402": [3, CLIENT], "client-version.ts:checkClientKeepsV2": [2, CLIENT],
  "client-price.ts:checkClientReportsPrice": [1, CLIENT], "client-header.ts:checkClientHeaderEncoding": [2, CLIENT],
  "client-redirect.ts:checkClientRedirect": [2, CLIENT],
  "client-echo.ts:checkClientEchoesExtensions": [2, CLIENT + " (through the check's recording proxy, which passes each request on as a GET)"],
  "client-repeat.ts:call": [2, CLIENT + " (through the check's recording proxy, which passes each request on as a GET and never a payment)"],
  "client-repeat.ts:checkClientStopsPaying": [1, CLIENT],
  "retry.ts:checkClientRetry": [3, CLIENT],
  "client-lost-answer.ts:one": [1, CLIENT], "client-lost-answer.ts:checkClientLostAnswer": [1, CLIENT],
  "client-run.ts:runClientChecks": [3, CLIENT + " (the client's process runs under the guard, which refuses any host off loopback)"],
  "concurrency.ts:offer": [1, ROUTE], "concurrency.ts:send": [1, ROUTE],
  "id-elsewhere.ts:quote": [1, GATED], "id-elsewhere.ts:askIdElsewhere": [1, GATED],
  "crash.ts:request": [2, ROUTE + " (node:http or https chosen as a value)"],
  "wallet-tool.ts:reachedByOthers": [1, "a connection to an address of this very machine, opened and closed without a byte: do others reach the server too?"],
  "wallet-tool.ts:sender": [3, "X6 runs on loopback only: probeWalletTool answers unsupported for any other host before it opens a session (the run-time test below)"],
  "delivery.ts:payOnce": [2, ROUTE], "refused-order.ts:probeRefusedOrder": [1, ROUTE], "own-terms.ts:probeOwnTerms": [1, ROUTE], "refused-payer.ts:askRefusedPayer": [2, ROUTE], "own-terms.ts:probeMcpOwnTerms": [2, GATED],
  "again-elsewhere.ts:probeAgainElsewhere": [2, ROUTE], "yes-again.ts:yesAgain": [1, ROUTE], "after-sale.ts:probeAfterSale": [1, ROUTE], "after-sale.ts:probeMcpAfterSale": [2, GATED], "repeated-header.ts:probeRepeatedHeader": [2, ROUTE], "told-plainly.ts:probeToldPlainly": [1, ROUTE], "shut-out.ts:probeShutOut": [1, ROUTE], "chain-proof.ts:probeChainProof": [1, ROUTE], "still-sells.ts:probeStillSells": [1, ROUTE], "free-way-in.ts:freeWayIn": [1, ROUTE],
  "flow.ts:run": [2, ROUTE], "preempt.ts:ask": [1, ROUTE],
  "behind.ts:probeBehind": [1, ROUTE],
  "block-depth.ts:probeBlockDepth": [1, ROUTE],
  "preempt.ts:run": [1, ROUTE], "schemes.ts:get": [1, GET_ONLY], "escrow.ts:probeEscrow": [1, GET_ONLY], "siwx.ts:request": [2, GET_ONLY + " (node:http or https chosen as a value)"],
  "siwx.ts:probeSiwx": [1, GET_ONLY], "status.ts:payOnce": [2, GET_ONLY], "discovery.ts:getJson": [1, "D1 sends GET only"],
  "head.ts:probeHead": [2, "R16: its unpaid request is GET, and with another method it sends nothing of its own; its HEAD carries a payment, under XC-157's signer gate"],
  "head.ts:lookByGet": [1, "XC-497: ONE unpaid GET that shows whether a route paid by another method is paid by GET too; off loopback under whyRouteRefused with that method, so with the permission its run needs"],
  "discovery.ts:checkA2aMirrorsHttp": [2, GATED], "head-unpaid.ts:probeUnpaidHead": [3, GATED],
  "mcp-transport.ts:McpSession.constructor": [2, GATED + "; every request of the session goes through its post()"],
  "mcp-transport.ts:unpaidToolCall": [3, GATED], "mcp-transport.ts:probeMcpTransport": [3, GATED],
  "header.ts:probeMalformedHeader": [1, ROUTE + " (its options may carry a fetch; through probeMalformedHeaderRun)"],
  "mcp-transport.ts:checkMcpPaymentRequired": [1, GATED + " (its options may carry a fetch; through McpSession)"],
  "header.ts:probeMalformedHeaderRun": [3, ROUTE], "header.ts:getUnpaid": [1, ROUTE],
  "settle-fault.ts:send": [1, ROUTE + "; and R25's POST to the operator's fault hook, which it sends only to a hook on loopback"],
  "monitor-hosted.ts:send": [1, "no check: the seller's own server posts its counts to the address the seller sets, https or loopback, with no payment"],
  "mock-server.ts:post": [1, OWN], "mock-server.ts:startMockResource": [1, OWN],
  "nofollow.ts:fetchNoFollow": [2, WRAPPER], "nofollow.ts:send": [2, WRAPPER], "nofollow.ts:(module)": [1, "holds the recorder of --log, and sends nothing"],
  "nofollow.ts:recordRequests": [2, "sets the recorder of --log, and sends nothing"],
  "pace.ts:createPacedFetch": [5, WRAPPER],
  "pending.ts:send": [1, ROUTE], "pending.ts:probePendingRun": [1, ROUTE],
  "probe.ts:get": [1, ROUTE], "resource.ts:fetch402": [3, ROUTE + " (fetch402 asks refuseRoute itself)"],
  "resource.ts:checkPaymentRequired": [1, ROUTE + " (through fetch402)"],
  "retry.ts:send": [1, ROUTE], "retry.ts:probeRetryRun": [1, ROUTE],
  "body-binding.ts:challenge": [1, GATED], "body-binding.ts:probeBodyBinding": [1, GATED],
  "seller-told.ts:ask": [1, GATED], "seller-told.ts:probeEmptyAnswer": [2, GATED],
  "duplicate-headers.ts:rawRequest": [2, GATED + " (node:http or https chosen as a value)"], "duplicate-headers.ts:probeDuplicateHeaders": [1, GATED],
  "known-faults.ts:fetched": [1, "one GET for the list of the suite's own known faults, at the address that --known-faults names; nothing of a host under test"],
  "same-payment.ts:probeIdenticalPayment": [2, ROUTE],
  "route-checks.ts:count": [1, "reads the caller's own counter (--executed) with GET; off loopback routeProblem refuses the flag without the permission"],
  "settlement-response.ts:probeSettlementResponse": [2, ROUTE],
  "unpaid-execution.ts:probeUnpaidExecution": [1, ROUTE],
  "verify-faults.ts:run": [2, ROUTE],
};

/** The functions of ts/src (by "file:name") that hold a way to send: fetchNoFollow or fetch named anywhere in them, as a
 * call or as a value (a default, an option, `opts.fetch`), a fetch passed in under a written type (`typeof fetch`, a function type that answers a Response, or an
 * interface or type alias of the file that holds one), or a node:http, https, http2, net, tls or dgram import used
 * as anything but a server or a type. Read with the TypeScript parser, so a comment or a string never counts. */
function sourceSenders(dir: string): Record<string, string[]> {
  const NET = /^node:(http|https|http2|net|tls|dgram)$/;
  const NOT_SENDING = /^(createServer|Server|STATUS_CODES|METHODS|isIP|isIPv4|isIPv6)$/;
  const by: Record<string, string[]> = {};
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".ts") && !x.endsWith(".d.ts")).sort()) {
    const src = ts.createSourceFile(f, readFileSync(path.join(dir, f), "utf8"), ts.ScriptTarget.Latest, true);
    const net = new Set<string>();
    for (const st of src.statements) {
      if (!ts.isImportDeclaration(st) || !ts.isStringLiteral(st.moduleSpecifier) || !NET.test(st.moduleSpecifier.text)) continue;
      const c = st.importClause;
      if (!c || c.isTypeOnly) continue;
      if (c.name) net.add(c.name.text);
      const nb = c.namedBindings;
      if (nb && ts.isNamespaceImport(nb)) net.add(nb.name.text);
      if (nb && ts.isNamedImports(nb)) for (const e of nb.elements) if (!e.isTypeOnly && !NOT_SENDING.test(e.name.text)) net.add(e.name.text);
    }
    // A fetch passed in under a written type: a function type that answers a Response, `typeof fetch` (also
    // `typeof globalThis.fetch`), or a type of this file whose body holds one (an options interface, a type alias).
    const fetchShaped = (n: ts.Node): boolean => (ts.isFunctionTypeNode(n) && /\bResponse\b/.test(n.type.getText(src)))
      || (ts.isTypeQueryNode(n) && /(^|\.)fetch$/.test(n.exprName.getText(src))) || (ts.forEachChild(n, fetchShaped) ?? false);
    const shapedTypes = new Set<string>();
    for (const st of src.statements)
      if ((ts.isInterfaceDeclaration(st) || ts.isTypeAliasDeclaration(st)) && fetchShaped(st)) shapedTypes.add(st.name.text);
    // Module scope is an owner too, so an alias made there (`const send = fetch`, a re-export) is listed, not dropped.
    const top = `${f}:(module)`;
    // fetchNoFollow under any local name (`import { fetchNoFollow as f }`).
    const noFollow = new Set(["fetchNoFollow"]);
    for (const st of src.statements) {
      const nb = ts.isImportDeclaration(st) ? st.importClause?.namedBindings : undefined;
      if (nb && ts.isNamedImports(nb))
        for (const e of nb.elements) if ((e.propertyName ?? e.name).text === "fetchNoFollow") noFollow.add(e.name.text);
    }
    const visit = (node: ts.Node, owner: string | null) => {
      // Imports and exports name a sender without holding it; an interface or type alias is read through shapedTypes.
      if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node) || ts.isInterfaceDeclaration(node)
          || ts.isTypeAliasDeclaration(node)) return;
      let name = owner;
      if (owner && ts.isFunctionTypeNode(node) && /\bResponse\b/.test(node.type.getText(src))) (by[owner] ??= []).push("fetch-shaped type");
      if (owner && ts.isTypeQueryNode(node) && ts.isQualifiedName(node.exprName) && node.exprName.right.text === "fetch")
        (by[owner] ??= []).push("typeof fetch");
      if (owner && ts.isTypeReferenceNode(node) && ts.isIdentifier(node.typeName) && shapedTypes.has(node.typeName.text))
        (by[owner] ??= []).push(`type ${node.typeName.text}`);
      if ((ts.isFunctionDeclaration(node) || ts.isMethodDeclaration(node)) && node.name) {
        const cls = ts.isMethodDeclaration(node) && ts.isClassDeclaration(node.parent) ? `${node.parent.name?.text}.` : "";
        name = `${f}:${cls}${node.name.getText(src)}`;
      } else if (ts.isConstructorDeclaration(node)) name = `${f}:${(node.parent as ts.ClassDeclaration).name?.text}.constructor`;
      else if (owner === top && ts.isVariableDeclaration(node) && node.initializer
          && (ts.isArrowFunction(node.initializer) || ts.isFunctionExpression(node.initializer))) name = `${f}:${node.name.getText(src)}`;
      if (owner && ts.isIdentifier(node)) {
        const p = node.parent;
        const typePos = ts.isTypeReferenceNode(p) || ts.isTypeQueryNode(p) || ts.isQualifiedName(p) || ts.isPropertySignature(p);
        const isPropName = ts.isPropertyAccessExpression(p) && p.name === node;
        let hit: string | null = null;
        if (ts.isTypeQueryNode(p) && node.text === "fetch") hit = "typeof fetch";   // a fetch passed in, as a parameter or option
        else if (!typePos && !isPropName && noFollow.has(node.text)) hit = "fetchNoFollow";
        else if (!typePos && node.text === "fetch") hit = isPropName ? ".fetch" : "fetch";
        else if (!typePos && !isPropName && net.has(node.text)) {
          const use = ts.isPropertyAccessExpression(p) && p.expression === node ? p.name.text : "(as a value)";
          if (!NOT_SENDING.test(use)) hit = `${node.text}.${use}`;
        }
        if (hit) (by[owner] ??= []).push(hit);
      }
      ts.forEachChild(node, (c) => visit(c, name));
    };
    visit(src, top);
  }
  return Object.fromEntries(Object.entries(by).map(([k, v]) => [k, v.sort()]));
}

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
  const servers: { close: () => Promise<void> | void }[] = [ex, bind, a2a, disc, mcp];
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
    probeOwnTerms: async () => L.probeOwnTerms(await via(ex.url), d, { ...t, ...op }),
    probeStillSells: async () => L.probeStillSells(await via(ex.url), d, { ...t, ...op }),
    probeLeavesEarly: async () => L.probeLeavesEarly(await via(ex.url), d, { ...t, ...op, goodsFrom: 0 }),
    probeToldPlainly: async () => L.probeToldPlainly(await via(ex.url), d, { ...t, ...op }),
    probeChainProof: async () => { const c = await L.startChainDouble(); try { return await L.probeChainProof(await via(ex.url), d, c, { ...t, ...op }); } finally { await c.close(); } },
    probeBlockDepth: async () => { const c = await L.startChainDouble(); try { return await L.probeBlockDepth(await via(ex.url), d, c, { blocks: 6, ...t, ...op }); } finally { await c.close(); } },
    probeRepeatedHeader: async () => L.probeRepeatedHeader(await via(ex.url), d, { ...t, ...op }),
    probeRefusedOrder: async () => L.probeRefusedOrder(await via(ex.url), d, { ...t, ...op }),
    probeAgainElsewhere: async () => L.probeAgainElsewhere(await via(ex.url), d, { ...t, laterMs: 100, ...op }),
    probeAfterSale: async () => L.probeAfterSale(await via(ex.url), d, { ...t, ...op }),
    probeBehind: async () => { const u = await via(ex.url); return L.probeBehind(u, d, { behind: u, ...t, ...op }); },
    probeStatus: async () => L.probeStatus({ paid: { url: await via(ex.url), status: 200 } } as any, d, { ...t, ...op }),
    probeBinding: async () => L.probeBinding({ cheap: await via(`${bind.base}/cheap`),
      expensive: await via(`${bind.base}/expensive`) }, d, DEVNET, op),
    // probeBinding stops after a refused R11 control, so R11c runs on its own.
    "probeBinding (R11c, by method)": async () => L.probeBinding({ byMethod: await via(`${bind.base}/item`) }, d, DEVNET, op),
    probeFlows: async () => L.probeFlows(await via(ex.url), d, op),
    probeCrash: async () => L.probeCrash(await via(ex.url), d, noop, { deadlineMs: 4000, upMs: 4000, ...op }),
    probeSiwx: async () => L.probeSiwx(await via(ex.url), d, { ...t, ...op } as any),
    probePreempt: async () => L.probePreempt(await via(ex.url), d, { ...t, ...op }),
    probeSettleFault: async () => L.probeSettleFault(await via(ex.url), d, { hook: "http://127.0.0.1:9/fault", deadlineMs: 4000, ...op }),
    probeEscrow: async () => L.probeEscrow({ paid: await via(ex.url) }, sd, { ...t, ...op }),
    probeUpto: async () => L.probeUpto(await via(ex.url), sd, { ...t, ...op }),
    probeBatch: async () => L.probeBatch(await via(ex.url), sd, { ...t, redeem: async () => [], ...op }),
    probeBodyBinding: async () => L.probeBodyBinding(await via(ex.url), d, { timeoutMs: 4000, ...op }),
    probeItemBinding: async () => { const u = await via(ex.url); return L.probeItemBinding({ url: u, body: "{}" }, { url: u, body: "{}" }, d, { timeoutMs: 4000, ...op }); },
    probeRefusedPaymentOrders: async () => { const u = await via(ex.url); return L.probeRefusedPaymentOrders(u, d, { orders: u, paidSays: "paid", timeoutMs: 4000, ...op }); },
    probeRefusedEffects: async () => { const u = await via(ex.url); return L.probeRefusedEffects(u, d, { effects: u, timeoutMs: 4000, ...op }); },
    probeEmptyAnswer: async () => L.probeEmptyAnswer(await tool(), {}, d, { ...t, ...op }),
    probeDuplicateHeaders: async () => L.probeDuplicateHeaders(await via(ex.url), d, { timeoutMs: 4000, ...op }),
    probeIdenticalPayment: async () => L.probeIdenticalPayment(await via(ex.url), d, { timeoutMs: 4000, ...op }),
    probeSettlementResponse: async () => L.probeSettlementResponse(await via(ex.url), d, { timeoutMs: 4000, ...op }),
    probeUnpaidExecution: async () => L.probeUnpaidExecution(await via(ex.url), { executed: () => 0, timeoutMs: 4000, ...op }),
    probeVerifyFaults: async () => L.probeVerifyFaults(await via(ex.url), d, { timeoutMs: 800, ...op }),
    probeBrowserClient: async () => L.probeBrowserClient(await via(ex.url), d, { ...t, ...op }),
    probeMcpTransport: async () => L.probeMcpTransport(await tool(), d, { ...t, ...op }),
    probeWalletTool: async () => L.probeWalletTool({ ...await tool(), arguments: { url: "{seller}" } }, t),
    probeMcpOwnTerms: async () => L.probeMcpOwnTerms(await tool(), d, { ...t, ...op }),
    probeMcpAfterSale: async () => L.probeMcpAfterSale(await tool(), d, { ...t, ...op }),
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
    runConformance: async () => (await T.runConformance({ network: DEVNET, deadlineMs: 4000, start: async (fac) => {
      const s = await startExample(fac, "", 0, DEVNET); servers.push(s); return { url: await via(s.url) };
    } })).results,
    // A fetch passed in does not go around the gate: the paced fetch, as the CLI's live and mcp modes pass it.
    "createPacedFetch (passed to probeUnpaidHead)": async () => L.probeUnpaidHead(await via(ex.url),
      { ...t, ...op, fetch: L.createPacedFetch({ minIntervalMs: 0, log: () => {} }) }),
    "createPacedFetch (passed to unpaidToolCall)": async () => (await L.unpaidToolCall(await tool(),
      { ...t, ...op, fetch: L.createPacedFetch({ minIntervalMs: 0, log: () => {} }) })).results,
    McpSession: async () => {
      const a = await new L.McpSession(await via(mcp.url), 4000, undefined, permission).initialize();
      return [{ check: "MCP initialize", status: a.refused ? "unsupported" : "answered", detail: { reason: a.refused } }];
    },
  };
  const runs: Record<string, { results: any[]; methods: string[]; threw?: string }> = {};
  try {
    for (const [name, run] of Object.entries(RUN)) {
      if (only && !only.includes(name)) continue;
      const from = proxies.length;
      let got: any = [];
      let threw: string | undefined;
      try { got = await run(); } catch (e) { threw = e instanceof Error ? `${e.name}: ${e.message}` : String(e); }
      runs[name] = { results: Array.isArray(got) ? got : [got], methods: proxies.slice(from).flatMap((p) => p.methods), threw };
    }
  } finally {
    for (const p of proxies) await p.close();
    for (const s of servers) await s.close();
    await sd.close(); await d.close();
  }
  return { runs };
}

