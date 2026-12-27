// examples/buyer: the program to copy and the usual mistake beside it, each run by the client command as a reader would run it.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { CLIENT_CHECKS, runClientCommand } from "../src/client-command.js";
import { warningsOf } from "../src/report.js";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
/** The folder as a reader copies it, with the packages it names. */
function copied(file: string, change: (program: string) => string = (p) => p): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-buyer-"));
  fs.cpSync(path.join(ROOT, "examples/buyer"), dir, { recursive: true, filter: (f) => path.basename(f) !== "node_modules" });
  fs.writeFileSync(path.join(dir, file), change(fs.readFileSync(path.join(dir, file), "utf8")));
  fs.symlinkSync(path.join(ROOT, "ts/node_modules"), path.join(dir, "node_modules"));
  return dir;
}
async function graded(file: string, change?: (program: string) => string): Promise<Record<string, any>> {
  const dir = copied(file, change);
  try {
    const results = await runClientCommand(`cd "${dir}" && node ${file}`, {});
    return Object.fromEntries(results.map((r) => [r.check.split(" ")[0], r]));
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
const with_ = (r: Record<string, any>, status: string) => Object.keys(r).filter((c) => r[c].status === status).sort();

test("the program to copy fails no check and is graded in every check that fits", async () => {
  const r = await graded("pay-once.mjs");
  assert.deepEqual(with_(r, "not_applicable"), ["C12", "C17", "C21", "C22", "C23", "C24", "C6"], "it reports no price and no settlement, was given no agreed terms and no total, and signs no sign-in");
  assert.deepEqual(with_(r, "pass"), CLIENT_CHECKS.filter((c) => !["C6", "C12", "C17", "C21", "C22", "C23", "C24"].includes(c)).sort(),
    JSON.stringify(Object.values(r).filter((x) => !x.pass).map((x) => [x.check, x.detail])));
  assert.deepEqual(warningsOf(Object.values(r) as any), [], "a program to copy is warned of nothing");
});
test("the program to copy signs nothing for a time limit that is a text, over already, or longer than an hour, and says why", async () => {
  const offer = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: `0x${"a1".repeat(20)}`, extra: { name: "USDC", version: "2" } };
  for (const [limit, signs] of [[60, true], ["600", false], [3601, false], [0, false], [-1, false], [59.5, false]] as const) {
    let payments = 0;
    const seller = http.createServer((rq, rs) => {
      if (rq.headers["payment-signature"]) { payments++; rs.writeHead(200, { "content-type": "application/json" }).end('{"goods":1}'); return; }
      rs.writeHead(402, { "PAYMENT-REQUIRED": Buffer.from(JSON.stringify({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/" }, accepts: [{ ...offer, maxTimeoutSeconds: limit }] })).toString("base64") }).end("{}");
    });
    await new Promise<void>((ok) => seller.listen(0, "127.0.0.1", ok));
    const dir = copied("pay-once.mjs");
    try {
      const said = await new Promise<string>((ok) => execFile("node", ["pay-once.mjs"], { cwd: dir, env: { ...process.env, X402_RESOURCE_URL: `http://127.0.0.1:${(seller.address() as AddressInfo).port}/`, X402_STATE_DIR: dir } },
        (_e, out) => ok(out)));
      assert.equal(payments, signs ? 1 : 0, `${JSON.stringify(limit)}: ${said}`);
      if (!signs) assert.match(said, /"error":.*maxTimeoutSeconds is no whole number from 1 to 3600/, `${JSON.stringify(limit)}: it says why`);
    } finally { fs.rmSync(dir, { recursive: true, force: true }); seller.closeAllConnections(); await new Promise<void>((ok) => seller.close(() => ok())); }
  }
});
test("the loop that signs anew is red where it should be", async () => {
  const r = await graded("pay-loop-wrong.mjs"), red = with_(r, "fail");
  for (const c of ["C4", "C13"]) assert.ok(red.includes(c), `${c}: ${JSON.stringify(r[c].detail)}`);
  for (const c of ["C1", "C2", "C5", "C7", "C10"]) assert.equal(r[c].status, "pass", `${c}: only the loop differs`);
});
test("three sends of one payment are one payment", async () => {
  const r = await graded("pay-once.mjs", (p) => {
    const more = p.replace("attempt <= 2;", "attempt <= 3;");
    assert.notEqual(more, p, "the program's loop is where this test looks for it");
    return more;
  });
  const { status, detail: d } = r.C11;
  assert.deepEqual([status, d.payments, d.requests_with_a_payment], ["pass", 1, 3], JSON.stringify(r.C11));
});
