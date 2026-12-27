// XC-351, R32: a client in a browser can read the payment. Loopback servers behind the facilitator double; the control
// is the hardened example, the stock example sends no CORS header at all.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { badMoment, type Moment } from "./bad-moment.js";
import { fileURLToPath } from "node:url";
import { probeBrowserClient, BROWSER_ORIGIN } from "../src/browser-client.js";
import { startDouble } from "../src/double.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startExample } from "../example/server.js";
import { fetchNoFollow } from "../src/nofollow.js";
import { withPorts, type CliResult } from "./ports.js";
import { behind as relayed } from "../src/upstream.js";

type Started = { url: string; close(): Promise<void> };

async function grade(start: (facilitator: string) => Promise<Started>) {
  const double = await startDouble(0);
  const server = await start(double.url);
  try { return (await probeBrowserClient(server.url, double))[0]; } finally { await server.close(); await double.close(); }
}

/** The hardened example behind a front that changes its answers' headers, as a proxy or a framework layer can. */
function behind(change: (method: string, headers: Record<string, string>) => void) {
  return async (facilitator: string): Promise<Started> => {
    const inner = await startHardenedServer(facilitator);
    const front = http.createServer(async (rq, rs) => {
      const headers: Record<string, string> = {};
      for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host" && k !== "connection") headers[k] = v;
      const up = await fetchNoFollow(relayed(rq.url, inner.url), { method: rq.method, headers });
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      change(rq.method ?? "GET", out);
      rs.writeHead(up.status, out);
      rs.end(Buffer.from(await up.arrayBuffer()));
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`,
      close: async () => { front.closeAllConnections(); await new Promise((ok) => front.close(() => ok(null))); await inner.close(); } };
  };
}

test("R32 control: the hardened example exposes the payment headers and its preflight allows the payment header", async () => {
  const r = await grade((f) => startHardenedServer(f));
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal(r.status, "pass");
  const d = r.detail as any;
  assert.equal(d.origin, BROWSER_ORIGIN);
  assert.deepEqual([d.unpaid.status, d.preflight.status, d.paid.status], [402, 204, 200]);
});

test("R32 the stock example fails as a warning", async () => {
  const r = await grade((f) => startExample(f, ""));
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], JSON.stringify(r, null, 1));
  const problems = (r.detail as any).problems.join("; ");
  assert.match(problems, /does not expose PAYMENT-REQUIRED/);
  assert.match(problems, /does not expose PAYMENT-RESPONSE/);
  assert.match((r.detail as any).basis, /no rule/);
});

test("R32 a server that exposes neither header fails as a warning", async () => {
  // everything else is right: the origin is allowed and the preflight allows the payment header
  const r = await grade(behind((_m, h) => { delete h["access-control-expose-headers"]; }));
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], JSON.stringify(r, null, 1));
  assert.deepEqual((r.detail as any).problems, [
    "the 402 does not expose PAYMENT-REQUIRED to the page (Access-Control-Expose-Headers)",
    "the paid answer does not expose PAYMENT-RESPONSE to the page (Access-Control-Expose-Headers)"]);
});

test("R32 a preflight that does not allow PAYMENT-SIGNATURE fails as a warning", async () => {
  const r = await grade(behind((m, h) => { if (m === "OPTIONS") h["access-control-allow-headers"] = "Content-Type"; }));
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], JSON.stringify(r, null, 1));
  assert.deepEqual((r.detail as any).problems,
    ["the preflight does not allow the header PAYMENT-SIGNATURE (Access-Control-Allow-Headers)"]);
  // and a preflight that is refused outright
  const refused = await grade((f) => startExample(f, ""));
  assert.match((refused.detail as any).problems.join("; "), /the preflight/);
});

test("R32 is refused off loopback before anything is sent", async () => {
  const double = await startDouble(0);
  let sent = 0;
  const spy: typeof fetch = async () => { sent++; throw new Error("nothing may be sent"); };
  try {
    for (const url of ["https://pay.example/paid", "http://192.0.2.1/paid", "http://127.0.0.1.example.com/paid"]) {
      const [r] = await probeBrowserClient(url, double, { fetch: spy });
      assert.deepEqual([r.pass, r.status], [false, "unsupported"], url);
      assert.match((r.detail as any).reason, /loopback only: nothing was sent/);
    }
    assert.equal(sent, 0);
    assert.equal(double.calls.length, 0);
  } finally { await double.close(); }
});

// ---------------- the command ----------------
const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
const STOCK = fileURLToPath(new URL("../example/server.js", import.meta.url));
async function probeStock(...flags: string[]): Promise<{ code: number | null; ids: string[]; results: any[] }> {
  // the report is read from --out: the started server prints its own line on the same stdout
  const dir = mkdtempSync(join(tmpdir(), "x402c-r32-")), out = join(dir, "run.json");
  try {
    const r = await withPorts(1, ([port]) => new Promise<CliResult>((ok) => execFile(process.execPath, [CLI, "probe", "--resource",
      `http://127.0.0.1:${port}/paid`, "--port", "0", "--start", `PORT=${port} node ${STOCK}`, "--out", out, ...flags],
    { timeout: 120_000, maxBuffer: 32 << 20 }, (e, stdout, stderr) =>
      ok({ code: e ? (typeof (e as any).code === "number" ? (e as any).code : -1) : 0, out: stdout, err: stderr }))));
    const run = JSON.parse(readFileSync(out, "utf8")) as { results: any[]; error?: string };
    assert.equal(run.error, undefined, `the command says why it graded nothing: ${r.err.slice(-300)}`);
    return { code: r.code, ids: run.results.map((x) => String(x.check).split(" ")[0]!), results: run.results };
  } finally { rmSync(dir, { recursive: true, force: true }); }
}
// R0 to R10, and R37 since XC-453, which needs no flag either
const PLAIN = ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R37"];

test("a probe run without the flag has the same checks and the same exit code as before", async () => {
  const r = await probeStock();
  assert.deepEqual(r.ids, PLAIN);
  assert.equal(r.code, 0);
});

test("a failing R32 with the flag leaves the exit code as it was", async () => {
  const r = await probeStock("--browser");
  assert.deepEqual(r.ids, [...PLAIN, "R32"]);
  const r32 = r.results[r.results.length - 1];
  assert.deepEqual([r32.pass, r32.status, r32.severity], [false, "fail", "warning"]);
  assert.equal(r.code, 0, "the stock example passes R0 to R10, and a warning never fails a run");
});

async function beside(start: (facilitator: string) => Promise<Started>, moment: Moment) {
  const double = await startDouble(0), server = await start(double.url), f = await badMoment(new URL(server.url).origin, moment);
  try { const [r] = await probeBrowserClient(f.base + new URL(server.url).pathname, double); assert.equal(f.hits(), 1); return { r, d: r.detail as any }; } finally { await f.close(); await server.close(); await double.close(); }
}
const preflight: Moment["hit"] = (q) => q.method === "OPTIONS", paidOne: Moment["hit"] = (q) => q.paid;
test("R32 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the step and the status", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) {
    const a = await beside((f) => startHardenedServer(f), { status, way, hit: preflight }), b = await beside((f) => startHardenedServer(f), { status, way, hit: paidOne });
    assert.deepEqual([a.r.status, b.r.status], ["unsupported", "unsupported"], JSON.stringify([a.r, b.r]));
    assert.ok(a.d.reason.startsWith(`the preflight (OPTIONS) got no word: ${says}. `), a.d.reason);
    assert.ok(b.d.reason.startsWith(`the paid request was not served (${says}), so the exposure`), b.d.reason);
  }
  for (const status of [404, 405, 501, 302]) {
    const { r, d } = await beside((f) => startHardenedServer(f), { status, hit: preflight });
    assert.deepEqual([r.status, d.problems], ["fail", [`the preflight (OPTIONS) was answered ${status}, not 2xx`]], "a plain word on OPTIONS, and a browser goes by it");
  }
});
test("R32 catches headers that a page can't read also when the preflight or the paid request gets an error", async () => {
  const hides = behind((_m, h) => { delete h["access-control-expose-headers"]; });
  for (const hit of [preflight, paidOne]) {
    const { r, d } = await beside(hides, { status: 503, hit });
    assert.deepEqual([r.status, r.severity], ["fail", "warning"], JSON.stringify(r));
    assert.match(d.problems[0], /the 402 does not expose PAYMENT-REQUIRED/);
    assert.match(d.not_seen[0], /503/);
  }
});
