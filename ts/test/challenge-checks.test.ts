// XC-346: P11 (a JSON body beside PAYMENT-REQUIRED carries the same terms as the header) and P12 (the first 402 comes
// within ten seconds), and two numbers more in checks that exist: P2 names the header it found in PAYMENT-REQUIRED's
// place, and P6 reports the header's whole line and all response headers together. The pinned spec has no rule for P11
// or P12: each fails as a warning and leaves the exit code as it was. tests/test_challenge_checks.py holds the Python
// check to the same answers.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startHardenedServer, BASE_SEPOLIA, DEVNET } from "../example/hardened-server.js";
import { startDouble } from "../src/double.js";
import { check402, checkPaymentRequired, type Answer } from "../src/resource.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const PAY_TO = "0x000000000000000000000000000000000000dEaD";
const ENTRY = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: USDC, payTo: PAY_TO, maxTimeoutSeconds: 300,
  extra: { name: "USDC", version: "2" } };
const OFFER = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [ENTRY] as unknown[] };
const V1 = { x402Version: 1, accepts: [{ scheme: "exact", network: "base-sepolia", maxAmountRequired: "10000", asset: USDC, payTo: PAY_TO,
  maxTimeoutSeconds: 300, resource: "x", description: "", extra: { name: "USDC", version: "2" } }] };
const header = (offer: unknown = OFFER) => Buffer.from(JSON.stringify(offer)).toString("base64");

/** A 402 as fetch402 hands it to check402: lower-case header names, the body as text, the time in ms. */
function answer(body: unknown = "", o: { ms?: number | null; headers?: Record<string, string>; offer?: unknown | null } = {}): Answer {
  const headers: Record<string, string> = { "content-type": "application/json", ...(o.headers ?? {}) };
  if (o.offer !== null) headers["payment-required"] = header(o.offer ?? OFFER);
  return { status: 402, headers, body: typeof body === "string" ? body : JSON.stringify(body), url: "http://127.0.0.1/paid",
    ...(o.ms === null ? {} : { ms: o.ms ?? 40 }) };
}
const check = (a: Answer, id: string) => check402(a).find((c) => c.check.split(" ")[0] === id) as any;

test("P11 a body with other terms than the header is a warning", () => {
  const cases: [string, string][] = [["amount", "20000"], ["amount", "0.01"], ["network", "eip155:8453"],
    ["asset", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"], ["payTo", "0x1111111111111111111111111111111111111111"]];
  for (const [field, value] of cases) {
    const p11 = check(answer({ ...OFFER, accepts: [{ ...ENTRY, [field]: value }] }), "P11");
    assert.equal(p11.pass, false, field);
    assert.equal(p11.severity, "warning", "the pinned spec has no rule: never an error");
    assert.deepEqual(p11.detail.differing[0].fields, [field], "it names the field");
    assert.ok(p11.detail.error.includes(field));
    assert.deepEqual(p11.detail.differing[0].body, { [field]: value });
    assert.deepEqual(p11.detail.differing[0].header, { [field]: (ENTRY as any)[field] });
  }
  // a V1 body beside the V2 header: its amount is maxAmountRequired, and it is held to the header too
  const v1 = check(answer({ ...V1, accepts: [{ ...V1.accepts[0], maxAmountRequired: "90000" }] }), "P11");
  assert.deepEqual([v1.pass, v1.detail.differing[0].fields], [false, ["amount"]]);
  // the other checks read the header as before
  const all = check402(answer({ ...OFFER, accepts: [{ ...ENTRY, amount: "20000" }] }));
  assert.deepEqual(all.filter((c) => !c.pass).map((c) => c.check.split(" ")[0]), ["P11"]);
});

test("P11 control", () => {
  const second = { ...ENTRY, network: DEVNET, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", payTo: "11111111111111111111111111111112",
    extra: { feePayer: "11111111111111111111111111111112" } };
  const two = { ...OFFER, accepts: [ENTRY, second] };
  const agreeing: [string, unknown, unknown][] = [
    ["the same object", OFFER, OFFER],
    ["the amount as a number", { ...OFFER, accepts: [{ ...ENTRY, amount: 10000 }] }, OFFER],
    ["an EVM address in another letter case", { ...OFFER, accepts: [{ ...ENTRY, payTo: PAY_TO.toLowerCase(), asset: USDC.toLowerCase() }] }, OFFER],
    ["a V1 body for the same offer", V1, OFFER],
    ["fewer offers than the header", OFFER, two],
    ["the offers in another order", { ...two, accepts: [second, ENTRY] }, two],
    ["a V1 name the suite has no table for is not compared", { ...V1, accepts: [{ ...V1.accepts[0], network: "base" }] },
      { ...OFFER, accepts: [{ ...ENTRY, network: "eip155:8453" }] }],
  ];
  for (const [name, body, offer] of agreeing) {
    const p11 = check(answer(body, { offer }), "P11");
    assert.equal(p11.pass, true, `${name}: ${JSON.stringify(p11.detail)}`);
    assert.equal("differing" in p11.detail, false, name);
  }
  assert.equal(check(answer(OFFER, { offer: two }), "P11").detail.note, "the body lists 1 of the header's 2 offers");
  for (const raw of ["", "{}", '{"error":"payment required"}', "<html>Payment Required</html>", '"pay"', '{"accepts":']) {
    const p11 = check(answer(raw), "P11");
    assert.equal(p11.pass, true, raw);
    assert.equal(p11.detail.compared, 0, raw);
  }
  // a number no double can hold is a stranger's text like any other: it is another amount, and nothing throws
  const huge = check(answer(JSON.stringify(OFFER).replace('"amount":"10000"', '"amount":1' + "0".repeat(400))), "P11");
  assert.deepEqual([huge.pass, huge.detail.differing[0].fields], [false, ["amount"]]);
  // no PAYMENT-REQUIRED header (a V1 answer, or none at all): there is nothing to hold a body against
  assert.equal(check(answer(V1, { offer: null }), "P11"), undefined);
  assert.equal(check(answer("", { offer: null }), "P11"), undefined);
});

test("P12 a 402 after more than ten seconds is a warning", () => {
  for (const [ms, ok] of [[0, true], [640, true], [10_000, true], [10_001, false], [33_040, false]] as [number, boolean][]) {
    const p12 = check(answer("", { ms }), "P12");
    assert.deepEqual([p12.pass, p12.severity], [ok, "warning"], String(ms));
    assert.deepEqual(p12.detail, { ms, limit_ms: 10_000 });
  }
  assert.equal(check(answer("", { ms: null }), "P12"), undefined, "an answer recorded without its time is not graded");
  const slow = check402(answer("", { ms: 33_040 }));
  assert.deepEqual(slow.filter((c) => !c.pass).map((c) => c.check.split(" ")[0]), ["P12"]);
  // it is the 402 that is timed: another status gets no P12, and a 402 without a readable offer is still timed
  assert.deepEqual(check402({ ...answer("", { ms: 33_040 }), status: 200 }).map((c) => c.check.split(" ")[0]), ["P1"]);
  assert.equal(check(answer("", { ms: 20_000, offer: null }), "P12").pass, false);
});

test("P2 names the header it found", () => {
  const other = { "x-payment-required": header(), "x-payment-hash": "abc", "x402-version": "2", etag: "1" };
  const p2 = check(answer("{}", { offer: null, headers: other }), "P2");
  assert.equal(p2.pass, false);
  assert.equal(p2.severity, "error", "its verdict is unchanged");
  assert.deepEqual(p2.detail.found_instead, ["x-payment-hash", "x-payment-required", "x402-version"]);
  assert.equal(JSON.stringify(p2.detail).includes(header()), false, "names only, never a value");
  assert.deepEqual(check(answer("{}", { offer: null }), "P2").detail,
    { found_in: null, error: "no PAYMENT-REQUIRED header, and the body is not a V1 PaymentRequired" }, "nothing of the kind: as it was");
  assert.equal("found_instead" in check(answer("", { headers: other }), "P2").detail, false, "the header is in place");
  assert.equal("found_instead" in check(answer(V1, { offer: null, headers: other }), "P2").detail, false, "a V1 body is read");
  // P6: the header's whole line and all response headers together, its limits and verdicts unchanged
  const resp = answer("", { headers: { "x-pad": "p".repeat(100) } });
  const size = resp.headers["payment-required"].length;
  assert.deepEqual(check(resp, "P6").detail, { bytes: size, warn_above: 8192, error_above: 16384,
    line_bytes: "PAYMENT-REQUIRED: ".length + size,
    all_headers_bytes: Object.entries(resp.headers).reduce((n, [k, v]) => n + k.length + v.length + 4, 0) });
  for (const [pad, ok, severity] of [[0, true, "warning"], [9_000, false, "warning"], [17_000, false, "error"]] as [number, boolean, string][]) {
    const big = { ...OFFER, resource: { url: "http://127.0.0.1/paid", description: "d".repeat(pad) } };
    const p6 = check(answer("", { offer: big, headers: { "x-pad": "p".repeat(20_000) } }), "P6");
    assert.deepEqual([p6.pass, p6.severity], [ok, severity], String(pad));
    assert.ok(p6.detail.all_headers_bytes > 20_000);
  }
});

test("the hardened example passes P11 and P12", async () => {
  for (const network of [DEVNET, BASE_SEPOLIA]) {
    const double = await startDouble(0);
    const server = await startHardenedServer(double.url, network);
    try {
      const report = await checkPaymentRequired(server.url);
      const got = Object.fromEntries(report.results.map((r) => [r.check.split(" ")[0], r.status]));
      assert.deepEqual([got.P11, got.P12], ["pass", "pass"], `${network}: ${JSON.stringify(report.results.filter((r) => !r.pass))}`);
      assert.deepEqual(report.results.filter((r) => !r.pass), [], network);
    } finally { await server.close(); await double.close(); }
  }
});

/** A paid URL on loopback whose 402 carries OFFER in the header and `body` beside it. */
async function serve(body: string): Promise<{ url: string; close(): Promise<void> }> {
  const srv = http.createServer((_rq, rs) => {
    rs.writeHead(402, { "PAYMENT-REQUIRED": header(), "content-type": "application/json" });
    rs.end(body);
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(srv.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { srv.closeAllConnections(); srv.close(() => ok()); }) };
}
const run = (args: string[]) => new Promise<{ code: number; doc: any }>((ok) => {
  execFile(process.execPath, [CLI, ...args], { timeout: 60_000, encoding: "utf8" }, (err, stdout) => {
    let doc: any = null;
    try { doc = JSON.parse(stdout); } catch { doc = null; }
    ok({ code: err ? Number((err as any).code ?? 1) : 0, doc });
  });
});

test("a warning on a new check leaves the exit code of resource and of live as it was", async () => {
  const agrees = await serve(JSON.stringify(OFFER));
  const differs = await serve(JSON.stringify({ ...OFFER, accepts: [{ ...ENTRY, amount: "20000" }] }));
  try {
    for (const cmd of ["resource", "live"]) {
      const good = await run([cmd, "--url", agrees.url, "--min-interval", "0"]);
      const bad = await run([cmd, "--url", differs.url, "--min-interval", "0"]);
      const p11 = (doc: any) => doc.checks.find((c: any) => String(c.check).startsWith("P11 "));
      assert.deepEqual([p11(good.doc).pass, p11(bad.doc).pass, p11(bad.doc).severity], [true, false, "warning"], cmd);
      assert.equal(bad.code, good.code, `${cmd}: a warning on P11 changed the exit code`);
      assert.equal(good.code, 0, `${cmd}: the control`);
      assert.ok(bad.doc.checks.some((c: any) => String(c.check).startsWith("P12 ")), `${cmd}: the run is timed`);
    }
  } finally { await agrees.close(); await differs.close(); }
});
