// The hosted entry: only the read-only tools, a per-IP limit, and an outbound guard that refuses anything local.
import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import { readFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { after, before, describe, test } from "node:test";
import { HOSTED_TOOLS, allowed, clientAddress, guardedFetch, handler, installGuard, isPrivateAddress, pinnedLookup,
  setResolveForTests, setSendForTests } from "../src/http.js";
import { AGENT_TOOLS } from "../src/tools.js";

describe("the outbound guard", () => {
  test("refuses loopback, private, link-local, metadata, multicast and IPv6 local addresses", () => {
    for (const a of ["127.0.0.1", "10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.1.1", "169.254.169.254",
      "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1", "fc00::1", "::ffff:127.0.0.1",
      "64:ff9b::7f00:1", "2001:db8::1", "not-an-address",
      // IPv6 forms that embed or tunnel an IPv4 address, or are not routable (second read of #379)
      "::7f00:1", "::a00:1", "2002:7f00:1::1", "2002:a9fe:a9fe::1", "64:ff9b:1::7f00:1", "100::1",
      "2001:0:4136:e378:8000:63bf:3fff:fdd2", "::ffff:7f00:1", "0:0:0:0:0:0:0:1", "::127.0.0.1", "3fff::1"])
      assert.equal(isPrivateAddress(a), true, a);
  });
  test("allows public addresses", () => {
    for (const a of ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "2a00:1450:4009:81f::200e", "2001:4860:4860::8888"])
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

describe("the guard's fix", () => {
  test("fetches through the installed guard without re-entering it", async () => {
    const realFetch = globalThis.fetch;
    let sent = 0, resolved = 0;
    setResolveForTests(async () => { resolved++; return ["93.184.216.34"]; });
    setSendForTests(async () => { sent++; return new Response("ok", { status: 200 }); });
    try {
      installGuard();
      const r = await globalThis.fetch("https://example.test/paid");
      assert.equal(await r.text(), "ok");
      assert.equal(sent, 1, "one request sent");
      assert.equal(resolved, 1, "the guard ran once, not again for its own request");
    } finally {
      globalThis.fetch = realFetch;
    }
  });
  test("connects to the address it checked", async () => {
    let answers = 0, used: any = null;
    // a name that answers public first and loopback on any later lookup: the request must use the first, checked one
    setResolveForTests(async () => (answers++ === 0 ? ["93.184.216.34"] : ["127.0.0.1"]));
    setSendForTests(async (_u, init) => { used = init.lookup; return new Response("ok"); });
    await guardedFetch("https://rebind.test/");
    assert.equal(answers, 1);
    const got: any[] = await new Promise((ok) => used("rebind.test", { all: true }, (_e: any, a: any) => ok(a)));
    assert.deepEqual(got, [{ address: "93.184.216.34", family: 4 }]);
    const one: any[] = await new Promise((ok) => pinnedLookup("93.184.216.34")("x", {}, (...a: any[]) => ok(a)));
    assert.deepEqual(one.slice(1), ["93.184.216.34", 4]);
  });
  test("limits by the client address the proxy reports", () => {
    const req = (cf: string | undefined, peer: string) =>
      ({ headers: cf ? { "cf-connecting-ip": cf } : {}, socket: { remoteAddress: peer } }) as any;
    assert.equal(clientAddress(req("198.51.100.7", "10.0.0.1"), "cloudflare"), "198.51.100.7");
    assert.equal(clientAddress(req("198.51.100.7", "10.0.0.1"), undefined), "10.0.0.1", "the header is not trusted unless set");
    assert.equal(clientAddress(req("not-an-ip", "10.0.0.1"), "cloudflare"), "10.0.0.1");
    // two callers behind the same proxy address get their own buckets
    const t = 5_000_000;
    for (let i = 0; i < 30; i++) assert.equal(allowed(clientAddress(req("198.51.100.8", "10.0.0.1"), "cloudflare"), t + i), true);
    assert.equal(allowed(clientAddress(req("198.51.100.8", "10.0.0.1"), "cloudflare"), t + 30), false);
    assert.equal(allowed(clientAddress(req("198.51.100.9", "10.0.0.1"), "cloudflare"), t + 31), true);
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
    assert.deepEqual(names, HOSTED_TOOLS.map((t) => t.name).sort());
    assert.ok(!names.includes("x402_demo"), "the demo needs a loopback server the guard refuses");
    assert.equal(HOSTED_TOOLS.length, AGENT_TOOLS.length - 1);
    for (const n of ["x402_probe_resource_server", "x402_start_facilitator_double"]) assert.ok(!names.includes(n));
  });
  test("refuses a malformed body with a JSON-RPC error, never a crash", async () => {
    const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json",
      accept: "application/json, text/event-stream" }, body: "{" });
    assert.equal(r.status, 400);
    assert.equal((await r.json() as any).error.code, -32700);
  });
});

describe("the hosted image carries what the package build carries", () => {
  // The owner's deploy builds ts/docker/Dockerfile.http. Without these copies the live explain tool returns no corpus
  // cases and no spec anchor, silently (XC-286 on the hosted surface). This reads the Dockerfile at the repository root.
  test("Dockerfile.http copies the agent surface, the check registry and the corpus into dist, as the package build does", () => {
    const df = readFileSync(new URL("../../../../ts/docker/Dockerfile.http", import.meta.url), "utf8");
    for (const want of ["COPY agent ./agent", "COPY docs/check-ids.json ./docs/check-ids.json",
      "COPY corpus/cases ./corpus/cases", "cp -r ../../agent dist/agent",
      "cp ../../docs/check-ids.json dist/check-ids.json", "cp ../../corpus/cases/*.json dist/corpus/"])
      assert.ok(df.includes(want), want);
  });
});
