// XC-352: a 402 whose headers are too large for Node is a result under P6, not a crash.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { headersTooLarge } from "../src/resource.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
function cli(...args: string[]): Promise<{ code: number | null; out: string; err: string }> {
  return new Promise((ok) => execFile(process.execPath, [CLI, ...args], { timeout: 60_000, maxBuffer: 32 << 20 },
    (e, out, err) => ok({ code: e ? (typeof (e as any).code === "number" ? (e as any).code : null) : 0, out, err })));
}

/** A paid route that answers every request 402, with `padding` more bytes in its PAYMENT-REQUIRED header. */
async function paid(padding: number): Promise<{ url: string; hits: () => number; close: () => Promise<void> }> {
  let hits = 0;
  const srv = http.createServer((rq, rs) => {
    hits++;
    const url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/paid`;
    const offer = { x402Version: 2, resource: { url, description: "x".repeat(padding), mimeType: "application/json" },
      accepts: [{ scheme: "exact", network: "eip155:84532", amount: "10000", maxTimeoutSeconds: 60,
        asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
        extra: { name: "USDC", version: "2" } }] };
    rs.writeHead(402, { "content-type": "application/json",
      "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(offer)).toString("base64") });
    rs.end(rq.method === "HEAD" ? undefined : JSON.stringify({ error: "payment required" }));
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", () => ok()));
  return { url: `http://127.0.0.1:${(srv.address() as AddressInfo).port}/paid`, hits: () => hits,
    close: () => new Promise((ok) => { srv.closeAllConnections(); srv.close(() => ok()); }) };
}
const byId = (out: string): Record<string, any> =>
  Object.fromEntries((JSON.parse(out).checks as any[]).map((c) => [String(c.check).split(" ")[0], c]));
const TOO_LARGE = 20_000;   // base64 makes it about 27 KB: over the 16 KB Node reads

test("live reports a header that Node refuses under P6 and ends without a stack trace", async () => {
  const s = await paid(TOO_LARGE);
  try {
    const r = await cli("live", "--url", s.url);
    assert.equal(r.code, 1, r.err.slice(-600));
    const checks = byId(r.out);
    assert.deepEqual(Object.keys(checks), ["P6"], "one result: nothing says that the route did not answer 402");
    assert.equal(checks.P6.pass, false);
    assert.match(checks.P6.detail.error, /larger than Node reads/);
    assert.match(JSON.parse(r.out).skipped.join(" "), /R16a and R24: the unpaid GET could not be read/);
    assert.doesNotMatch(r.err, /^\s+at .+:\d+:\d+\)?$/m, "no stack trace");
    assert.doesNotMatch(r.err + r.out, /UND_ERR|HeadersOverflowError/);
    assert.equal(s.hits(), 1, "no further request is sent to an answer nobody can read");
  } finally { await s.close(); }
});

test("live reads an answer inside the limit as before", async () => {
  const s = await paid(10);
  try {
    const r = await cli("live", "--url", s.url);
    const doc = JSON.parse(r.out), checks = byId(r.out);
    assert.deepEqual(Object.keys(checks).sort(), ["P1", "P11", "P12", "P15", "P2", "P3", "P4", "P5", "P6", "P7", "R16a", "R24"]);
    // P15 (XC-353) is graded here: the example offers Base Sepolia's USDC, a token of the table
    for (const id of ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P11", "P12", "P15"]) assert.equal(checks[id].pass, true, id);
    assert.equal(typeof checks.P6.detail.bytes, "number");
    assert.equal(doc.skipped, undefined);
    assert.equal(r.code, Object.values(checks).some((c) => !c.pass && c.severity !== "warning") ? 1 : 0);
  } finally { await s.close(); }
});

test("resource reports a header that Node refuses under P6", async () => {
  const s = await paid(TOO_LARGE);
  try {
    const r = await cli("resource", "--url", s.url);
    assert.equal(r.code, 1, r.err.slice(-600));
    const checks = byId(r.out);
    assert.deepEqual(Object.keys(checks), ["P6"], "P6 where it reported a failed P1");
    assert.equal(checks.P6.pass, false);
    assert.equal(checks.P6.severity, "error");
    assert.match(checks.P6.detail.error, /larger than Node reads/);
  } finally { await s.close(); }
  // both of Node's clients name it: fetch in the error's cause, node:http on the error itself
  assert.equal(headersTooLarge(Object.assign(new TypeError("fetch failed"), { cause: { code: "UND_ERR_HEADERS_OVERFLOW" } })), true);
  assert.equal(headersTooLarge({ code: "HPE_HEADER_OVERFLOW" }), true);
  assert.equal(headersTooLarge(new Error("connect ECONNREFUSED")), false);
});
