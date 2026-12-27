// R29: unpaid requests never execute the protected handler.
import "./test-pay-to.js";
import { test } from "node:test";
import { badMoment, type Moment } from "./bad-moment.js";
import assert from "node:assert/strict";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeUnpaidExecution } from "../src/unpaid-execution.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { r: (await probeUnpaidExecution(srv.url, { executed: srv.executed }))[0], double }; }
  finally { await srv.close(); await double.close(); }
}
test("R29 control: a server that answers 402 before its handler executes nothing on an unpaid request", async () => {
  const { r } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal((r.detail as any).executed_delta, 0);
});
test("R29 catches a server whose handler runs before the paywall", async () => {
  const { r } = await run("handler_before_paywall");
  assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  assert.match(JSON.stringify(r.detail), /handler executed/);
});
test("R29 is unsupported without an execution counter", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const r = (await probeUnpaidExecution(srv.url))[0];
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.equal(r.pass, false);
  } finally { await srv.close(); await double.close(); }
});
test("R29 gate: a URL that serves content unpaid fails", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "serve_after_verify_fail", BASE_SEPOLIA);
  try {
    const r = (await probeUnpaidExecution(`${srv.base}/free`, { executed: srv.executed }))[0];
    assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  } finally { await srv.close(); await double.close(); }
});

async function beside(fault: GapFault, moment: Moment) {
  const double = await startDouble(0), srv = await startGapServer(double.url, fault, BASE_SEPOLIA), f = await badMoment(srv.base, moment);
  try { const [r] = await probeUnpaidExecution(f.base + new URL(srv.url).pathname, { executed: srv.executed }); assert.equal(f.hits(), 1); return { r, d: r.detail as any }; } finally { await f.close(); await srv.close(); await double.close(); }
}
const ALL = () => true;
test("R29 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the status", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) {
    const { r, d } = await beside("", { status, way, hit: ALL });
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.ok(d.reason.startsWith(`the unpaid request got no word: ${says}. The handler did not run`), d.reason);
  }
  const plain = await beside("", { status: 404, hit: ALL });
  assert.equal(plain.r.status, "fail", "a 404 is a plain word, and no 402");
});
test("R29 catches a handler that ran for nothing, whatever the answer was", async () => {
  for (const status of [503, 0, 302]) {
    const { r, d } = await beside("handler_before_paywall", { status, way: "behind", hit: ALL });
    assert.equal(r.status, "fail", `${status}: ${JSON.stringify(r)}`);
    assert.deepEqual(d.problems, ["the handler executed 1 time(s) on an unpaid request"]);
  }
});
