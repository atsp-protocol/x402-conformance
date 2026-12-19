// The hosted entry: only the read-only tools, a per-IP limit, and an outbound guard that refuses anything local.
import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, describe, test } from "node:test";
import { allowed, guardedFetch, handler, isPrivateAddress } from "../src/http.js";
import { AGENT_TOOLS } from "../src/tools.js";

describe("the outbound guard", () => {
  test("refuses loopback, private, link-local, metadata, multicast and IPv6 local addresses", () => {
    for (const a of ["127.0.0.1", "10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.1.1", "169.254.169.254",
      "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1", "fc00::1", "::ffff:127.0.0.1",
      "64:ff9b::7f00:1", "2001:db8::1", "not-an-address"])
      assert.equal(isPrivateAddress(a), true, a);
  });
  test("allows public addresses", () => {
    for (const a of ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
      assert.equal(isPrivateAddress(a), false, a);
  });
  test("guardedFetch refuses a non-http scheme, credentials and local hosts before sending", async () => {
    await assert.rejects(guardedFetch("file:///etc/passwd"), /http or https/);
    await assert.rejects(guardedFetch("ftp://example.com/x"), /http or https/);
    await assert.rejects(guardedFetch("http://user:pass@example.com/"), /credentials/);
    await assert.rejects(guardedFetch("http://127.0.0.1:1/"), /private or local/);
    await assert.rejects(guardedFetch("http://169.254.169.254/latest/meta-data/"), /private or local/);
    await assert.rejects(guardedFetch("http://[::1]:1/"), /private or local/);
    await assert.rejects(guardedFetch("http://localhost:1/"), /private or local/);
  });
});

describe("the rate limit", () => {
  test("allows 30 requests a minute per address, then refuses, then allows again", () => {
    const ip = "203.0.113.250", t = 1_000_000;
    for (let i = 0; i < 30; i++) assert.equal(allowed(ip, t + i), true, String(i));
    assert.equal(allowed(ip, t + 30), false);
    assert.equal(allowed(ip, t + 61_000), true);
  });
});

describe("the hosted MCP surface", () => {
  let srv: Server, url = "";
  before(async () => {
    srv = createServer(handler);
    await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
    url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/mcp`;
  });
  after(async () => { srv.closeAllConnections(); await new Promise((ok) => srv.close(ok)); });

  const rpc = async (msg: unknown, headers: Record<string, string> = {}) => {
    const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json",
      accept: "application/json, text/event-stream", ...headers }, body: JSON.stringify(msg) });
    return { status: r.status, body: await r.json().catch(() => null) };
  };

  test("healthz answers ok", async () => {
    const r = await fetch(url.replace("/mcp", "/healthz"));
    assert.equal(r.status, 200);
    assert.equal(await r.text(), "ok");
  });
  test("serves only the read-only agent tools", async () => {
    const init = await rpc({ jsonrpc: "2.0", id: 1, method: "initialize",
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "0" } } });
    assert.equal(init.status, 200, JSON.stringify(init.body));
    await rpc({ jsonrpc: "2.0", method: "notifications/initialized" });
    const listed = await rpc({ jsonrpc: "2.0", id: 2, method: "tools/list" });
    const names = (listed.body as any).result.tools.map((t: any) => t.name).sort();
    assert.deepEqual(names, AGENT_TOOLS.map((t) => t.name).sort());
    for (const n of ["x402_probe_resource_server", "x402_start_facilitator_double"]) assert.ok(!names.includes(n));
  });
  test("refuses a malformed body with a JSON-RPC error, never a crash", async () => {
    const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json",
      accept: "application/json, text/event-stream" }, body: "{" });
    assert.equal(r.status, 400);
    assert.equal((await r.json() as any).error.code, -32700);
  });
});
