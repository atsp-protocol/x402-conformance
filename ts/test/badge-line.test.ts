// The footer's badge line: only a completed run in which at least one check passed and none failed or was unsupported
// earns "All checks passed". The same rule as tests/test_badge_line.py for the Python port.
import { test } from "node:test";
import assert from "node:assert/strict";
import net from "node:net";
import { execFile } from "node:child_process";
import { rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { funnelFooter, makeReport } from "../src/index.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const BADGE = "All checks passed";
const PASS = { check: "P1 x", pass: true };
const UNSUP = { check: "P2 x", pass: false, status: "unsupported" as const };
const NA = { check: "P3 x", pass: false, status: "not_applicable" as const };
const FAIL = { check: "P5 x", pass: false };
const report = (rs: Array<Parameters<typeof makeReport>[2][number]>, error?: string) =>
  makeReport("resource-402", "http://127.0.0.1:1/paid", rs, "library", error);

test("zero checks earn no badge", () => {
  const f = funnelFooter(report([]));
  assert.ok(!f.includes(BADGE), f);
  assert.match(f, /No badge: no check ran\./);
});
test("all unsupported earn no badge", () => {
  const f = funnelFooter(report([UNSUP, { ...UNSUP, check: "P4 x" }]));
  assert.ok(!f.includes(BADGE), f);
  assert.match(f, /No badge: no check passed \(2 unsupported, 0 not applicable\)\./);
});
test("all not applicable earn no badge", () => {
  const f = funnelFooter(report([NA]));
  assert.ok(!f.includes(BADGE), f);
  assert.match(f, /No badge: no check passed \(0 unsupported, 1 not applicable\)\./);
});
test("one pass and one unsupported earn no badge", () => {
  const f = funnelFooter(report([PASS, UNSUP]));
  assert.ok(!f.includes(BADGE), f);
  assert.match(f, /No badge: 1 check\(s\) unsupported, so the run is not a full pass\./);
});
test("a run that did not complete earns no badge", () => {
  const f = funnelFooter(report([PASS], "the server never answered"));
  assert.ok(!f.includes(BADGE), f);
  assert.match(f, /No badge: the run did not complete \(the server never answered\)\./);
});
test("all pass, and passes with not applicable, earn the badge", () => {
  assert.match(funnelFooter(report([PASS, { ...PASS, check: "P4 x" }])), /All checks passed\. Add the badge/);
  assert.match(funnelFooter(report([PASS, NA])), /All checks passed\./);
});
test("a failure asks to share and shows no badge line", () => {
  const f = funnelFooter(report([PASS, FAIL]));
  assert.match(f, /--share/);
  assert.ok(!f.includes(BADGE) && !f.includes("No badge"), f);
});

function freePort(): Promise<number> {
  return new Promise((ok, fail) => {
    const s = net.createServer();
    s.once("error", fail);
    s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => ok(p)); });
  });
}
test("probe whose server exits before it answers prints no badge line", async () => {
  const port = await freePort();
  let dport = await freePort();
  while (dport === port) dport = await freePort();
  const out = join(tmpdir(), `x402-badge-${process.pid}.json`);
  try {
    const r = await new Promise<{ code: number; stderr: string }>((ok) => {
      execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`,
        "--start", `node -e "process.exit(7)"`, "--port", String(dport), "--network", "eip155:84532", "--out", out],
      { timeout: 30_000, encoding: "utf8" }, (err, _o, stderr) => ok({ code: err ? Number((err as any).code ?? 1) : 0, stderr }));
    });
    assert.equal(r.code, 2, r.stderr);
    assert.ok(!r.stderr.includes(BADGE), r.stderr);
    assert.match(r.stderr, /No badge: /);
  } finally { rmSync(out, { force: true }); }
});
