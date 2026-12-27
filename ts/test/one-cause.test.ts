// XC-475: a cache in front of a paywall is one fault and reddens many checks. The run names it once and first, with the checks that follow from it; no verdict moves.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { freePort } from "./ports.js";

const DIST = new URL("../", import.meta.url), CLI = new URL("src/cli.js", DIST).pathname, dir = mkdtempSync(join(tmpdir(), "x402-cause-"));
const SECRET = "the shop's own words <b>";
/** The stock express example behind a front: `sound` hands everything on, `cache` keeps the first 200 of a URL for everybody, `sells_nothing` answers a paid request 500. */
writeFileSync(join(dir, "shop.mjs"), `import http from "node:http"; import { startStockExpress } from ${JSON.stringify(new URL("example/express-server.js", DIST).href)};
import { behind } from ${JSON.stringify(new URL("src/upstream.js", DIST).href)};
const shop = await startStockExpress(process.env.X402_FACILITATOR_URL, "eip155:84532"), kept = new Map(), HOW = process.env.HOW;
http.createServer(async (q, r) => {
  if (HOW === "cache" && q.method === "GET" && kept.has(q.url)) { r.writeHead(200, { "content-type": "application/json", "x-note": ${JSON.stringify(SECRET)} }).end(kept.get(q.url)); return; }
  const h = {}; for (const [k, v] of Object.entries(q.headers)) if (typeof v === "string" && k !== "host" && k !== "connection") h[k] = v;
  if (HOW === "sells_nothing" && h["payment-signature"]) { r.writeHead(500).end("no"); return; }
  const up = await fetch(behind(q.url, shop.url), { method: q.method, headers: h, redirect: "manual" }), text = await up.text();
  if (HOW === "cache" && up.status === 200) kept.set(q.url, text);
  const out = {}; for (const [k, v] of up.headers) if (!/^(content-length|transfer-encoding|connection|content-encoding)$/.test(k)) out[k] = v;
  r.writeHead(up.status, out).end(q.method === "HEAD" ? undefined : text);
}).listen(Number(process.env.PORT), "127.0.0.1");
`);
const probed = async (how: string, more: string[] = []) => {
  const port = await freePort(), out = join(dir, `${how}-${port}.json`);
  const r = await new Promise<{ rc: number; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0",
    "--start", `HOW=${how} PORT=${port} exec node ${join(dir, "shop.mjs")}`, "--out", out, ...more], { timeout: 280_000 }, (e, _o, err) => ok({ rc: e ? Number((e as any).code ?? 99) : 0, err: String(err) })));
  return { ...r, doc: JSON.parse(readFileSync(out, "utf8")) };
};
const reds = (doc: any): string[] => doc.results.filter((r: any) => r.status === "fail").map((r: any) => r.id);

test("a cache before the paywall is named once and first", async () => {
  const { err, doc } = await probed("cache", ["--full"]);
  assert.equal(doc.causes.length, 1, err.slice(0, 1500));
  const [c] = doc.causes;
  assert.equal(c.check, "R17");
  assert.match(c.cause, /a request WITHOUT a payment, which it had answered 402 before\. That is what a cache in front of the paywall does/);
  assert.deepEqual(c.follows, reds(doc).filter((i) => i !== "R17"));
  assert.ok(c.follows.length >= 3, c.follows.join());
  for (const r of doc.results) assert.equal(r.detail?.follows_from, c.follows.includes(r.id) ? "R17" : undefined, r.id);
  assert.match(err.split("\n").filter((l) => /ONE CAUSE|fail|FAIL|red/.test(l))[0], /ONE CAUSE, \d+ red lines \(/, "before every other line about a check");
  assert.ok(!JSON.stringify(c).includes("own words"));
});

test("the verdicts and the exit code are what they were", async () => {
  // the same run by the library, which names no cause: the same checks with the same words
  const { startDouble } = await import("../src/double.js"), { probe } = await import("../src/probe.js"), { causesOf } = await import("../src/causes.js"), { startStockExpress } = await import("../example/express-server.js");
  const { rc, doc } = await probed("cache");
  assert.deepEqual([rc, doc.verdict], [1, "fail"]);
  const double = await startDouble(0), shop = await startStockExpress(double.url, "eip155:84532");
  try {
    const plain = await probe(shop.url, double, { network: "eip155:84532" }), words = plain.map((r) => [r.check, r.status, r.pass]);
    assert.deepEqual(await causesOf(shop.url, plain, double, 0), []);
    assert.deepEqual(plain.map((r) => [r.check, r.status, r.pass]), words);
  } finally { await shop.close(); await double.close(); }
  for (const r of doc.results.filter((x: any) => x.detail?.follows_from)) assert.deepEqual([r.status, r.pass], ["fail", false], r.id);
});

test("no cause is named where there is none", async () => {
  const sound = await probed("sound");
  assert.deepEqual([sound.rc, sound.doc.causes], [0, []], sound.err.slice(0, 900));
  const other = await probed("sells_nothing");       // red, and for another reason
  assert.deepEqual([other.rc, other.doc.causes], [1, []]);
  assert.ok(reds(other.doc).length > 0);
  assert.ok(!JSON.stringify(other.doc).includes("follows_from") && !/ONE CAUSE/.test(sound.err + other.err));
});
