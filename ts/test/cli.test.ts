// XC-130: R24's value count and request totals in the help text come from the list the probe sends.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { execFile, spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { liveRequestCount, MALFORMED_HEADERS } from "../src/header.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const N = Object.keys(MALFORMED_HEADERS).length;

test("R24 help count: the live help gives R24's value count and the totals from liveRequestCount", () => {
  const r = spawnSync(process.execPath, [CLI, "--help"], { encoding: "utf8" });
  const help = r.stdout + r.stderr;
  assert.match(help, new RegExp(`\\(R24, ${N} values\\)`));
  assert.ok(help.includes(`${liveRequestCount({ head: true, v1: false, v2: true })} requests on a V2 route`), help);
  assert.ok(help.includes(`${liveRequestCount({ head: true, v1: true, v2: true })} when it advertises V1 and V2`), help);
  assert.doesNotMatch(help, /five values/);
  assert.equal(liveRequestCount({ head: true, v1: false, v2: true }), N + 4);
  assert.equal(liveRequestCount({ head: false, v1: false, v2: true }), N + 3);
  assert.equal(liveRequestCount({ head: true, v1: true, v2: true }), 2 * N + 4);
});

test("R24 help count: live sends exactly that many requests to a V2 route on loopback", async () => {
  let hits = 0;
  const offer = { x402Version: 2, resource: { url: "" }, accepts: [{ scheme: "exact", network: "eip155:84532", amount: "10000",
    asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x14C7e188bA0a77C6aB7f83aefa71A60Dc49b5A4E", maxTimeoutSeconds: 60,
    extra: { name: "USDC", version: "2" } }] };
  const srv = http.createServer((rq, rs) => {
    hits++;
    rs.writeHead(402, { "content-type": "application/json",
      "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(offer)).toString("base64") });
    rs.end(rq.method === "HEAD" ? undefined : JSON.stringify({ error: "payment required" }));
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", () => ok()));
  const url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/paid`;
  offer.resource.url = url;
  await new Promise<void>((ok) => execFile(process.execPath, [CLI, "live", "--url", url], { timeout: 60_000 }, () => ok()));
  srv.close();
  assert.equal(hits, liveRequestCount({ head: true, v1: false, v2: true }));
});

test("R24 help count: no README gives R24 another count of malformed values than the list it sends", () => {
  // XC-130 (amended): ts/README.md is in scope. Every count a README writes next to "malformed" is the list's length, and
  // the request totals both READMEs give for live are liveRequestCount's (a V2 route; one that advertises V1 and V2).
  const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"];
  const v2 = liveRequestCount({ head: true, v1: false, v2: true }), both = liveRequestCount({ head: true, v1: true, v2: true });
  const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8");
  // XC-292: the README front page links the full guide, which holds the sections that give these counts.
  const ts = read("../../README.md"), root = read("../../../README.md") + "\n" + read("../../../docs/GUIDE.md");
  let counted = 0;
  for (const [name, text] of [["ts/README.md", ts], ["README.md + docs/GUIDE.md", root]]) {
    for (const m of text.matchAll(/\b(\w+)\s+malformed\b/gi)) {
      const w = m[1].toLowerCase(), n = /^\d+$/.test(w) ? Number(w) : WORDS.indexOf(w);
      if (n < 0) continue;                                   // "five" is a number word; "the", "and", "R24's" are not
      counted++;
      assert.equal(n, N, `${name}: "${m[0]}" is not the list's ${N}`);
    }
  }
  assert.ok(counted >= 3, `expected the count in ts/README.md (twice) and README.md, found ${counted}`);
  const t = ts.match(/\((\d+) requests to a V2 route,\s+(\d+) when the route\s+advertises V1 and V2/);
  assert.ok(t, "ts/README.md gives live's request totals");
  assert.deepEqual([Number(t![1]), Number(t![2])], [v2, both], "ts/README.md's totals");
  const r = root.match(/in (\d+) requests \((\d+) when the route advertises both V1 and V2\)/);
  assert.ok(r, "README.md or docs/GUIDE.md gives live's request totals");
  assert.deepEqual([Number(r![1]), Number(r![2])], [v2, both], "README.md / docs/GUIDE.md totals");
});

test("an option that a command takes and doesn't use is told, and the run goes on as it did", async () => {
  // 2.1.0 took these four without a word. Refusing them now would end a run that works, so each is said in one line.
  const srv = http.createServer((_rq, rs) => { rs.writeHead(404); rs.end(); });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", () => ok()));
  const url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/paid`;
  const run = (...args: string[]) => new Promise<string>((ok) => execFile(process.execPath, [CLI, ...args], { timeout: 60_000 }, (_e, _out, err) => ok(err)));
  try {
    for (const [option, ...args] of [["--retry", "resource", "--url", url, "--retry"], ["--retry", "live", "--url", url, "--retry"],
      ["--method", "mcp", "--url", url, "--tool", "t", "--method", "POST"], ["--body", "mcp", "--url", url, "--tool", "t", "--body", "no-such-file"]]) {
      assert.match(await run(...args), new RegExp(`^x402conf-svm: ${option} does nothing with ${args[0]}: `, "m"), args.join(" "));
    }
    assert.doesNotMatch(await run("resource", "--url", url, "--timeout", "5"), /does nothing with/);
  } finally { srv.closeAllConnections(); srv.close(); }
});
