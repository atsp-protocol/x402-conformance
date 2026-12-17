// CodeQL first run on main (17 Dec 2026): js/polynomial-redos at client-header.ts and discovery.ts, and
// js/stack-trace-exposure at the eight loopback proxies. The first three tests are GUARDS on the helpers (they need
// upstream.ts, so they do not show main's behaviour); the red-first proof is the last two here (no rs.end(String(e)) in
// src/, the two regex trims gone: red on main) and test/proxy-error.test.ts (a REAL proxy: red on main).
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { AddressInfo } from "node:net";
import { trimTrailing, upstreamFailed, UPSTREAM_ERROR } from "../src/upstream.js";

const SRC = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "src");

test("guard: trimTrailing removes only the run at the end", () => {
  assert.equal(trimTrailing("abc==", "="), "abc");
  assert.equal(trimTrailing("a=b=", "="), "a=b");
  assert.equal(trimTrailing("===", "="), "");
  assert.equal(trimTrailing("", "="), "");
  assert.equal(trimTrailing("https://f.example///", "/"), "https://f.example");
  assert.equal(trimTrailing("no-trailer", "/"), "no-trailer");
});

test("guard: trimTrailing is linear on a long run that is not at the end", () => {
  const s = "=".repeat(200_000) + "x";
  const t0 = process.hrtime.bigint();
  assert.equal(trimTrailing(s, "="), s);
  assert.equal(trimTrailing("/".repeat(200_000) + "a", "/").length, 200_001);
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.ok(ms < 200, `took ${ms} ms`);
});

test("guard: a test-local proxy using upstreamFailed sends the fixed text and logs the cause to stderr", async () => {
  // an upstream port with nothing listening: take a port, close it
  const dead = http.createServer();
  await new Promise<void>((ok) => dead.listen(0, "127.0.0.1", ok));
  const port = (dead.address() as AddressInfo).port;
  await new Promise<void>((ok) => dead.close(() => ok()));
  const logged: string[] = [];
  const write = process.stderr.write.bind(process.stderr);
  (process.stderr as any).write = (chunk: any, ...rest: any[]) => { logged.push(String(chunk)); return true; };
  const proxy = http.createServer(async (_rq, rs) => {
    try {
      const up = await fetch(`http://127.0.0.1:${port}/secret-upstream-path`);
      rs.end(Buffer.from(await up.arrayBuffer()));
    } catch (e) {
      upstreamFailed(rs, e, "test proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  try {
    const r = await fetch(`http://127.0.0.1:${(proxy.address() as AddressInfo).port}/x`);
    const body = await r.text();
    assert.equal(r.status, 502);
    assert.equal(body, UPSTREAM_ERROR);
    assert.ok(!body.includes("secret-upstream-path") && !body.includes("fetch failed"), body);
    assert.ok(logged.some((l) => l.includes("test proxy") && l.includes("fetch failed")), logged.join(""));
  } finally {
    (process.stderr as any).write = write;
    await new Promise<void>((ok) => proxy.close(() => ok()));
  }
});

test("no loopback proxy in src/ writes an error's text to the client under test", () => {
  const bad: string[] = [];
  for (const f of fs.readdirSync(SRC).filter((n) => n.endsWith(".ts"))) {
    const t = fs.readFileSync(path.join(SRC, f), "utf8");
    if (/rs\.end\(String\(e\)\)/.test(t)) bad.push(f);
  }
  assert.deepEqual(bad, []);
});

test("the two trims CodeQL flagged no longer use a backtracking regex", () => {
  const ch = fs.readFileSync(path.join(SRC, "client-header.ts"), "utf8");
  const di = fs.readFileSync(path.join(SRC, "discovery.ts"), "utf8");
  assert.ok(!ch.includes('replace(/=+$/'), "client-header.ts still trims with /=+$/");
  assert.ok(!di.includes("replace(/\\/+$/"), "discovery.ts still trims with /\\/+$/");
});
