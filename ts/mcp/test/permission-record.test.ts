// XC-318: a hosted assessment is GET-only unless the target's origin serves a permission record.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, beforeEach, describe, test } from "node:test";
import { probeMalformedHeader } from "x402-conformance-svm";
import { installGuard, setResolveForTests, setSendForTests } from "../src/http.js";
import { fullRun } from "../src/paid.js";
import { fetchPermission, PERMISSION_PATH, R24_LABEL } from "../src/permission.js";

let server: Server;
let base = "";
let record: string | null = null;        // the body served at PERMISSION_PATH, or 404
const seen: { method: string; path: string; malformed: boolean }[] = [];
const PR = Buffer.from(JSON.stringify({ x402Version: 2, error: "payment required", resource: { url: "x" },
  accepts: [] })).toString("base64");

before(async () => {
  server = createServer((req, res) => {
    const path = new URL(req.url ?? "/", "http://x").pathname;
    const malformed = req.headers["payment-signature"] !== undefined || req.headers["x-payment"] !== undefined;
    seen.push({ method: req.method ?? "", path, malformed });
    if (path === PERMISSION_PATH) {
      if (record === null) { res.writeHead(404).end(); return; }
      res.writeHead(200, { "content-type": "application/json" }).end(record);
      return;
    }
    if (path.startsWith("/discovery/")) { res.writeHead(404).end(); return; }
    if (malformed) { res.writeHead(400, { "content-type": "application/json" }).end('{"error":"bad header"}'); return; }
    res.writeHead(402, { "PAYMENT-REQUIRED": PR, "content-type": "application/json" }).end("{}");
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
after(() => { server.closeAllConnections(); server.close(); });
beforeEach(() => { record = null; seen.length = 0; });

const rec = (over: Record<string, unknown> = {}) => JSON.stringify({ origin: base,
  checks: { R16a: ["HEAD"], R24: ["GET"], D1: ["GET"] }, purpose: "conformance test", authorised_by: "the operator",
  expires: new Date(Date.now() + 3600_000).toISOString(), ...over });
const byId = (report: any, id: string) => report.results.filter((r: any) => r.check.startsWith(`${id} `));
const gatedTraffic = () => seen.filter((s) => s.method === "HEAD" || s.malformed || s.path.startsWith("/discovery/"));

describe("hosted permission records (XC-318)", () => {
  test("without a permission record the hosted run is GET-only and R16a, R24 and D1 are not_run with the reason", async () => {
    const { data } = await fullRun({ url: `${base}/paid`, facilitator: base }, "mcp");
    for (const id of ["R16a", "R24", "D1"]) {
      const [r] = byId(data, id);
      assert.ok(r, id);
      assert.equal(r.pass, false, id);
      assert.equal(r.detail.not_run, true, id);
      assert.match(r.detail.reason, /no permission record/, id);
    }
    assert.deepEqual(gatedTraffic(), [], "only GETs, none with a payment header, and no discovery request");
    assert.ok(seen.every((s) => s.method === "GET"));
  });

  test("free-text operator_permission no longer unlocks any off-loopback check", async () => {
    const { data } = await fullRun({ url: `${base}/paid`, facilitator: base,
      operator_permission: "the operator emailed me written permission" }, "mcp");
    for (const id of ["R16a", "R24", "D1"]) assert.equal(byId(data, id)[0].detail.not_run, true, id);
    assert.deepEqual(gatedTraffic(), []);
  });

  test("a record the target origin serves for this origin, unexpired, unlocks exactly the checks it names", async () => {
    record = rec({ checks: { R16a: ["HEAD"] } });
    const { data } = await fullRun({ url: `${base}/paid`, facilitator: base }, "mcp");
    const r16 = byId(data, "R16a")[0];
    assert.notEqual(r16.detail.not_run, true, "R16a ran");
    assert.ok(seen.some((s) => s.method === "HEAD"), "the HEAD was sent");
    assert.equal(byId(data, "R24")[0].detail.not_run, true, "R24 is not named");
    assert.equal(byId(data, "D1")[0].detail.not_run, true, "D1 is not named");
    assert.ok(!seen.some((s) => s.malformed || s.path.startsWith("/discovery/")));
  });

  test("a record for another origin, an expired record or one naming other methods unlocks nothing", async () => {
    for (const bad of [rec({ origin: "https://another.example" }),
      rec({ expires: new Date(Date.now() - 1000).toISOString() }),
      rec({ checks: { R16a: ["GET"], R24: ["POST"], D1: ["HEAD"] } })]) {
      record = bad;
      seen.length = 0;
      const { data } = await fullRun({ url: `${base}/paid`, facilitator: base }, "mcp");
      for (const id of ["R16a", "R24", "D1"]) assert.equal(byId(data, id)[0].detail.not_run, true, `${id}: ${bad}`);
      assert.deepEqual(gatedTraffic(), [], bad);
    }
  });

  test("the report records the permission record url and sha-256 for every check it unlocked", async () => {
    record = rec();
    const sha = createHash("sha256").update(record).digest("hex");
    const { data } = await fullRun({ url: `${base}/paid`, facilitator: base }, "mcp");
    for (const id of ["R16a", "R24", "D1"]) {
      const rows = byId(data, id);
      assert.ok(rows.length > 0, id);
      for (const r of rows) assert.deepEqual(r.detail.permission_record, { url: base + PERMISSION_PATH, sha256: sha }, id);
    }
  });

  test("R24's label in the permission module equals the suite probe's", async () => {
    const rows = await probeMalformedHeader(`${base}/paid`, { calls: [] });
    assert.ok(rows.length > 0);
    assert.equal(rows[0].check, R24_LABEL);
  });

  // Last: installGuard replaces this process's fetch, as start() does in the hosted process. The control shows the
  // record fetch does reach the guard's sender for a public address, so the refusals are not a sender never used.
  test("the permission record fetch goes through the outbound guard and a private address is refused", async () => {
    const sent: string[] = [];
    const names: Record<string, string> = { "internal.example": "127.0.0.1", "public.example": "93.184.216.34" };
    setResolveForTests(async (host) => [names[host] ?? "127.0.0.1"]);
    setSendForTests(async (url) => { sent.push(String(url)); return new Response("{}", { status: 404 }); });
    const real = globalThis.fetch;
    installGuard();
    try {
      for (const target of ["http://169.254.169.254/latest/meta-data", "http://127.0.0.1:8080/paid", "http://internal.example/paid"]) {
        const p = await fetchPermission(target);
        assert.equal(p.ok, false, target);
        assert.match(p.ok ? "" : p.reason, /private or local/, target);
        const { data } = await fullRun({ url: target }, "mcp");
        for (const id of ["R16a", "R24"]) assert.equal(byId(data, id)[0].detail.not_run, true, `${id} ${target}`);
      }
      assert.deepEqual(sent, [], "nothing was sent to a private address");
      await fetchPermission("https://public.example/paid");
      assert.deepEqual(sent, [`https://public.example${PERMISSION_PATH}`], "control: a public address is sent");
    } finally { globalThis.fetch = real; }
  });
});
