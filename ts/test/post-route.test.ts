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
});
