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
import { behind, trimTrailing, upstreamFailed, UPSTREAM_ERROR } from "../src/upstream.js";
import { checkClientEchoesExtensions } from "../src/client-echo.js";
import { startDouble } from "../src/double.js";
import { parseProof } from "../src/chain-proof.js";
import { waysIn } from "../src/free-way-in.js";
import { credentialOf } from "../src/wallet-tool.js";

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

// 26 Dec 2026, CodeQL on the pull request of 2.2.0: one pattern for the whole line took 19 to 24 seconds for each of these. Only whoever types such a line waited.
test("a header line, a credential or a free address of 131,000 letters is read in no time", () => {
  const run = (c: string) => c.repeat(131_000), t0 = performance.now();
  assert.match(String(parseProof(`!:!${run("\t")}\n!`)), /takes a header and its form/);
  assert.match(String(parseProof(`!:!${run("\t")}a`)), /needs \{tx\}/);
  assert.equal(credentialOf(`!:!${run(" ")}\u00e9`), null);
  assert.equal(credentialOf(`!:!${run(" ")}a`)?.[1].length, 131_002);
  assert.equal(waysIn(`http://h/${run("/")}a`, "http://h/paid").length, 4);
  const ms = performance.now() - t0;
  assert.ok(ms < 2_000, `took ${ms} ms`);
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

const heard = async () => {
  const lines: string[] = [], s = http.createServer((rq, rs) => { lines.push(String(rq.url)); rs.end("{}"); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { lines, port: (s.address() as AddressInfo).port, close: () => new Promise((ok) => { s.closeAllConnections(); s.close(ok); }) };
};
test("a relay asks the shop it stands before, and no other host that the request line names", async () => {
  const shop = await heard(), other = await heard(), double = await startDouble();
  try {
    const ask = (relay: string, line: string) => new Promise<void>((ok) => {
      http.request({ host: "127.0.0.1", port: new URL(relay).port, path: line, headers: { "payment-signature": "e30=" } }, (r) => { r.resume(); r.on("end", () => ok()); }).on("error", () => ok()).end();
    });
    await checkClientEchoesExtensions(async (url: string) => {
      for (const line of [`//127.0.0.1:${other.port}/x`, `http://127.0.0.1:${other.port}/x`, `/\\127.0.0.1:${other.port}/x`, "/paid?a=1"]) await ask(url, line);
      return new Response("{}");
    }, `http://127.0.0.1:${shop.port}/paid`, double);
    assert.deepEqual(other.lines, [], "nothing leaves for another host");
    assert.ok(shop.lines.length >= 4 && shop.lines.includes("/paid?a=1"), shop.lines.join(" "));
  } finally { await shop.close(); await other.close(); await double.close(); }
});
test("a relay's address for every ordinary request line is the one it was", () => {
  const shop = new URL("http://127.0.0.1:4021/paid?old=1"), bare = (u: URL) => u.href.replace(/\?$/, "");
  for (const line of [undefined, "/", "/paid", "/paid?a=1&b=%2F", "/a/../b", "/a%20b?c=d?e", "/?", "/x?u=http://y/z", "/%7Bid%7D", "/a//b"]) assert.equal(bare(behind(line, shop)), bare(new URL(line ?? "/", shop)), String(line));
});
test("no relay in src/ makes an address out of a whole request line", () => {
  const found = fs.readdirSync(SRC).filter((f) => f.endsWith(".ts") && /new URL\(rq\.url[^)]*, *target\)/.test(fs.readFileSync(path.join(SRC, f), "utf8")));
  assert.deepEqual(found, []);
});

// 27 Dec 2026, by a browser: a page that knew the relay's port sent the user's browser there, and a cookie of another program on 127.0.0.1 reached the shop.
test("a relay takes no cookie of a browser to the shop, and a program's own cookie as it came", async () => {
  const got: Record<string, unknown>[] = [], double = await startDouble(0);
  const shop = http.createServer((q, r) => { got.push({ cookie: q.headers.cookie, site: q.headers["sec-fetch-site"], mode: q.headers["sec-fetch-mode"], mine: q.headers["x-mine"] }); r.end("{}"); });
  await new Promise<void>((ok) => shop.listen(0, "127.0.0.1", ok));
  try {
    await checkClientEchoesExtensions(async (url) => {
      const ask = (headers: Record<string, string>) => new Promise<void>((ok, no) => http.get(url, { headers }, (r) => { r.resume(); r.on("end", () => ok()); }).on("error", no));
      for (const site of ["cross-site", "same-site", "none"]) await ask({ "sec-fetch-site": site, "x-mine": "1", cookie: "other_app=secret" });
      await ask({ cookie: "login=mine" });
      return fetch(url, { headers: { cookie: "login=mine" } });   // Node's own fetch has a Sec-Fetch-Mode, and no Sec-Fetch-Site
    }, `http://127.0.0.1:${(shop.address() as AddressInfo).port}/paid`, double);
    assert.deepEqual(got.slice(0, 3).map((g) => [g.cookie, g.site, g.mine]), ["cross-site", "same-site", "none"].map((site) => [undefined, site, "1"]));
    assert.deepEqual(got.slice(3).map((g) => [g.cookie, g.site]), [["login=mine", undefined], ["login=mine", undefined]]);
    assert.equal(got[4].mode, "cors");
  } finally { shop.closeAllConnections(); shop.close(); await double.close(); }
});

test("every relay in src/ takes its headers from the one function", () => {
  const read = (f: string) => fs.readFileSync(path.join(SRC, f), "utf8");
  const relays = fs.readdirSync(SRC).filter((f) => /await fetchNoFollow\(behind\(rq\.url/.test(read(f)));
  assert.equal(relays.length, 11, relays.join());
  assert.deepEqual(relays.filter((f) => !read(f).includes("headersOf(rq)") || read(f).includes("Object.entries(rq.headers)")), []);
});
