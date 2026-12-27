// XC-451: a deprecated check runs and is shown, and is counted nowhere. R28 (R35 takes its place) and R15 (R36 does).
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { CATALOG, label, retiredFor, shown } from "../src/catalog.js";
import { explain, makeReport, passed } from "../src/report.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname, GAP = new URL("../example/server.js", import.meta.url).pathname;

test("a deprecated check is shown and counted in no summary, exit code or badge line", async () => {
  const old = Object.keys(CATALOG).filter((id) => retiredFor(id) !== null);
  assert.deepEqual(old.sort(), ["R15", "R28"]);
  for (const id of old) assert.ok(CATALOG[retiredFor(id)!], `${id} names a check that is there`);
  const row = (id: string, status: "pass" | "fail" | "unsupported") => ({ check: `${id} words`, pass: status === "pass", status, detail: { seen: 1 } });
  for (const status of ["pass", "fail", "unsupported"] as const) {
    const r = makeReport("resource-server", "http://127.0.0.1/paid", [row("R0", "pass"), row("R28", status), row("R15", status)]);
    assert.deepEqual([r.summary.checks, r.summary.passed, r.summary.failed, r.summary.unsupported], [1, 1, 0, false], status);
    assert.deepEqual([r.summary.failed_ids, r.summary.unsupported_ids, r.summary.not_applicable], [[], [], undefined]);
    assert.deepEqual(r.summary.deprecated, ["R28", "R15"]);
    assert.equal(passed(r), true, status);
    assert.equal(r.results.length, 3, "shown");
    assert.deepEqual([(r.results[1].detail as any).found, (r.results[1].detail as any).deprecated, (r.results[1].detail as any).seen], [status, "R35", 1]);
    assert.match(explain(r), /R28 is deprecated and counted nowhere; R35 takes its place/);
  }
  assert.equal(makeReport("resource-server", "x", [row("R35", "fail")]).summary.failed, 1, "the check that took its place counts");
  assert.deepEqual(shown(row("R0", "fail")), row("R0", "fail"));
  assert.equal(label(row("R28", "fail")).status, "not_applicable");
  // a reason of the check's own never hides that it is deprecated, and being shown twice changes nothing
  const own = shown({ check: "R28 words", pass: false, status: "unsupported", detail: { reason: "the route sells by time" } });
  assert.equal(own.detail.reason, "R28 is deprecated and counted nowhere; R35 takes its place. What it says of this run: the route sells by time");
  assert.deepEqual(shown(own), own);

  // the command: the stock example fails R28 in its long run; the exit code and the failing ids come from the others
  const dir = mkdtempSync(join(tmpdir(), "x402c-old-")), out = join(dir, "run.json");
  const port = await new Promise<number>((ok) => { const p = createServer().listen(0, "127.0.0.1", () => { const n = (p.address() as AddressInfo).port; p.close(() => ok(n)); }); });
  try {
    const code = await new Promise<number>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--full",
      "--start", `PORT=${port} EXAMPLE_NETWORK=eip155:84532 node ${GAP}`, "--out", out], { timeout: 170_000, maxBuffer: 32 << 20 },
    (e) => ok(e ? Number((e as any).code ?? -1) : 0)));
    const doc = JSON.parse(readFileSync(out, "utf8")), r28 = doc.results.find((r: any) => r.check.startsWith("R28 "));
    assert.deepEqual([r28.status, r28.pass, r28.detail.deprecated], ["not_applicable", false, "R35"]);
    assert.equal(code, 1, "the stock example keeps no record, so R18, R23 and R35 fail");
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
