// XC-483: a warning is seen. Each warning of a run stands in one line before the closing line, the report names them in a member
// at its top, and while one stands the closing line counts it and offers no badge. The same rule, and the same cases, as
// tests/test_warnings_seen.py for the Python port; the two commands are run side by side there.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { funnelFooter, makeReport, warningsOf } from "../src/index.js";
import { whyNoBadge } from "../src/corpus.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const failed = { check: "P5 x", pass: false };
const lint = { check: "P13 a lint", pass: false, severity: "warning" as const, detail: { problems: ["a first problem", "b"] } };
const aside = { check: "P1 x", pass: false, status: "not_applicable" as const, detail: { warning: "not a paid route" } };
const told = { check: "X2 x", pass: true, detail: { warnings: ["a  sentence\nin two lines", { warning: "one more" }] } };
const note = { check: "P11 x", pass: true, detail: { note: "a note is no warning" } };
const report = (rs: Array<Parameters<typeof makeReport>[2][number]>, via: Parameters<typeof makeReport>[3] = "library") =>
  makeReport("resource-402", "http://127.0.0.1:1/paid", rs, via);

test("every shape of a warning is one, each in one line, in the results' order; a note, an ungraded check and a deprecated one are none", () => {
  assert.deepEqual(warningsOf([failed, lint, aside, told, note]), [{ check: "P13", warning: "a first problem" },
    { check: "P1", warning: "not a paid route" }, { check: "X2", warning: "a sentence in two lines" }, { check: "X2", warning: "one more" }]);
  const idle = { check: "P10 x", pass: false, status: "not_run", severity: "warning", detail: { problems: ["p"] } };
  const retired = { check: "R15 x", pass: true, detail: { warnings: ["of a deprecated check"] } };
  assert.deepEqual(warningsOf([idle, retired, note]), []);
  // a warning check that failed and says nothing more is named by its title
  assert.deepEqual(warningsOf([{ check: "R33 a refusal comes before the money", pass: false, severity: "warning", detail: {} }]),
    [{ check: "R33", warning: "a refusal comes before the money: this did not hold" }]);
});

test("the report names them in its first member, and has no such member when none stands", () => {
  const r = report([{ check: "P1 x", pass: true }, told]);
  assert.deepEqual(r.warnings, [{ check: "X2", warning: "a sentence in two lines" }, { check: "X2", warning: "one more" }]);
  assert.equal(Object.keys(r)[0], "warnings");
  assert.equal("warnings" in report([{ check: "P1 x", pass: true }, note]), false);
  assert.equal(r.verdict, "pass", "a warning stays a warning");
});

test("each warning stands before the closing line, and the closing line counts them whatever else it says", () => {
  const alone = funnelFooter(report([{ check: "P1 x", pass: true }, told])).split("\n");
  const closing = alone.findIndex((l) => l.startsWith("No badge: "));
  assert.deepEqual(alone.slice(closing - 2, closing), ["WARNING X2: a sentence in two lines", "WARNING X2: one more"]);
  assert.equal(alone[closing], "No badge: 2 warnings stand (X2), each in its line above. A warning fails no run: the verdict and the exit "
    + "code are what they are without it. Read it before you ship.");
  assert.equal(alone.some((l) => /All checks passed|Add the badge/.test(l)), false);
  assert.equal(whyNoBadge(report([{ check: "P1 x", pass: true }, told])), "2 warnings stand (X2), each in its line above");
  // beside a failure
  const withFailure = funnelFooter(report([failed, lint, aside, told, note])).split("\n");
  const share = withFailure.findIndex((l) => l.startsWith("Share this failure"));
  assert.deepEqual(withFailure.slice(share - 4, share), ["WARNING P13: a first problem", "WARNING P1: not a paid route",
    "WARNING X2: a sentence in two lines", "WARNING X2: one more"]);
  // 'beside it' are the warnings of OTHER checks than the failed ones; a failed check that is itself of warning severity is said once
  assert.match(withFailure[share], / Beside it: 3 warnings stand \(P1, X2\), each in its line above\. P13 is of warning severity: it fails no run, and its line stands above\.$/);
  // a run whose one failed check is of warning severity failed nothing: no failure to share, one warning that stands
  const itself = funnelFooter(report([{ check: "P1 x", pass: true }, lint]));
  assert.doesNotMatch(itself, /Share this failure/);
  assert.match(itself, /No badge: 1 warning stands \(P13\), in its line above\. A warning fails no run/);
  // beside another reason for no badge
  const unsupported = { check: "P2 x", pass: false, status: "unsupported" as const };
  assert.ok(funnelFooter(report([{ check: "P1 x", pass: true }, unsupported, told])).split("\n")
    .includes("No badge: 1 check(s) unsupported, so the run is not a full pass. And 2 warnings stand (X2), each in its line above."));
});

test("a run without a warning ends as it did", () => {
  const f = funnelFooter(report([{ check: "P1 x", pass: true }, note])).split("\n");
  assert.equal(f.some((l) => l.startsWith("WARNING") || l.startsWith("No badge")), false);
  assert.equal(f.filter((l) => l.startsWith("All checks passed. Add the badge to your README: ")).length, 1);
  assert.equal(whyNoBadge(report([{ check: "P1 x", pass: true }, note])), null);
});

test("the command writes the warnings as the first thing in its report, for a seller whose payTo is the zero address", async () => {
  const zero = "0x0000000000000000000000000000000000000000";
  const offer = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [{ scheme: "exact", network: "eip155:84532",
    asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: zero, amount: "1000", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
  const server = http.createServer((_q, r) => {
    r.writeHead(402, { "content-type": "application/json", "payment-required": Buffer.from(JSON.stringify(offer)).toString("base64") });
    r.end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`;
    const said = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, "resource", "--url", url],
      (e, out, err) => ok({ code: e ? Number((e as { code?: number }).code ?? 1) : 0, out, err })));
    const doc = JSON.parse(said.out);
    assert.equal(Object.keys(doc)[0], "warnings");
    assert.equal(doc.warnings.length, 1);
    assert.equal(doc.warnings[0].check, "P4");
    assert.match(doc.warnings[0].warning, /is the zero address of eip155:84532, so a payment to it fails or is lost/);
    const lines = said.err.split("\n");
    const warned = lines.findIndex((l) => l.startsWith("WARNING P4: payTo "));
    const closing = lines.findIndex((l) => l.startsWith("No badge: 1 warning stands (P4), in its line above."));
    assert.ok(warned >= 0 && warned < closing, said.err);
    assert.deepEqual([said.code, doc.verdict], [0, "pass"]);
  } finally { await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }); }
});
