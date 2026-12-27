// XC-497: what a shop's own answer shows it does not offer is not applicable to it, and its run is no less complete for that. Before,
// such a check said "unsupported", the run read complete: false, and a sound shop was left with something to do that nobody can do.
// Two whole runs by the command line, as a seller runs it: the model server with every flag, and the same shop without the optional
// payment-identifier extension by the page's own command. The single checks' own tests hold each reason.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import type { Result } from "../src/probe.js";
import { freePort } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "..", "src", "cli.js");
type Run = { code: number; err: string; results: Result[]; complete: boolean; verdict: string; not_tested: string[] };

async function probe(flags: string[], env: Record<string, string> = {}): Promise<Run> {
  const port = await freePort();
  const r = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource",
    `http://127.0.0.1:${port}/paid`, "--port", "0", "--network", "eip155:84532", "--start", `node ${path.join(HERE, "not-offered-start.js")}`, ...flags],
  { timeout: 170_000, encoding: "utf8", maxBuffer: 1 << 26, env: { ...process.env, ...env, PORT: String(port) } },
  (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
  const at = r.out.lastIndexOf('{"tool"') >= 0 ? r.out.lastIndexOf('{"tool"') : r.out.indexOf("{");
  assert.ok(at >= 0, r.err.slice(-600));
  return { ...JSON.parse(r.out.slice(at)), code: r.code, err: r.err };
}
const status = (r: Result) => r.status ?? (r.pass ? "pass" : "fail"), id = (r: Result) => r.check.split(" ")[0];
const by = (run: Run, s: string) => run.results.filter((r) => status(r) === s).map(id);

test("the sound example with every flag ends complete: what it does not offer is not applicable", async () => {
  const run = await probe(["--full", "--retry", "--crash", "--browser", "--extended", "--one-route"]);
  assert.deepEqual(by(run, "unsupported"), [], run.err.slice(-400));
  assert.deepEqual(by(run, "fail"), []);
  for (const i of ["R19", "R21"]) {
    const r = run.results.find((x) => id(x) === i)!;
    assert.equal(status(r), "not_applicable", i);
    assert.match(String((r.detail as { reason?: string }).reason), i === "R19" ? /does not declare an upfront or escrow payment flow/ : /assetTransferMethod is permit2/);
  }
  assert.equal(run.complete, true);
  assert.equal(run.code, 0);
  assert.doesNotMatch(run.err, /unsupported, not graded/, "no warning that sends the seller looking for something to do");
});

test("a sound shop without the payment-identifier extension ends complete by the page's own command", async () => {
  const run = await probe(["--full", "--retry", "--one-route"], { NOT_OFFERED: "identifier" });
  assert.deepEqual(by(run, "unsupported"), [], run.err.slice(-400));
  assert.deepEqual(by(run, "fail"), []);
  for (const i of ["R12", "R20a", "R20c"]) {
    const r = run.results.find((x) => id(x) === i)!;
    assert.equal(status(r), "not_applicable", i);
    assert.match(String((r.detail as { reason?: string }).reason), /does not declare the payment-identifier extension/);
  }
  assert.equal(run.complete, true);
  assert.equal(run.code, 0);
  // and the same shop WITH the extension is graded as before: the three are verdicts there
  const full = await probe(["--full", "--retry", "--one-route"]);
  for (const i of ["R12", "R20a", "R20c"]) assert.equal(status(full.results.find((x) => id(x) === i)!), "pass", i);
  assert.equal(full.complete, true);
});
