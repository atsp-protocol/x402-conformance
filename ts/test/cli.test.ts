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
  // XC-130 (amended): ts/README.md is in scope. Every README line about the malformed payment headers names the list's
  // length, never the five values R24 sent before XC-90.
  const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"];
  for (const rel of ["../../README.md", "../../../README.md"]) {
    const text = readFileSync(new URL(rel, import.meta.url), "utf8");
    for (const line of text.split("\n").filter((l) => /malformed/i.test(l))) {
      assert.doesNotMatch(line, /\bfive\b/i, `${rel}: ${line}`);
    }
  }
  const row = readFileSync(new URL("../../README.md", import.meta.url), "utf8").split("\n").find((l) => l.startsWith("| R24 |"));
  assert.ok(row && (row.includes(` ${WORDS[N]} malformed`) || row.includes(` ${N} malformed`)), `ts/README.md R24 row: ${row}`);
});
