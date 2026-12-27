// XC-486: what does not apply to a project is called not applicable, on evidence, with its reason, and counts nowhere; silence is no evidence.
// Whole runs by the command line, as a seller runs it. The table of all reasons is held by tests/test_applies.py.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { CATALOG } from "../src/catalog.js";
import type { Result } from "../src/probe.js";
import { freePort } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "..", "src", "cli.js");
type Run = { code: number; err: string; results: Result[]; complete: boolean; verdict: string; skipped?: { id: string; needs: string }[]; summary: { not_applicable?: string[] } };
const status = (r?: Result) => r && (r.status ?? (r.pass ? "pass" : "fail")), id = (r: Result) => r.check.split(" ")[0];
const of = (run: Run, i: string) => run.results.find((r) => id(r) === i), reason = (r?: Result) => String((r?.detail as { reason?: unknown } | undefined)?.reason);
const by = (run: Run, s: string) => run.results.filter((r) => status(r) === s).map(id);

const cli = (args: string[], env: Record<string, string> = {}) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, ...args],
  { timeout: 170_000, encoding: "utf8", maxBuffer: 1 << 26, env: { ...process.env, ...env } }, (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
async function probe(flags: string[], env: Record<string, string> = {}, start = "not-offered-start.js", portName = "PORT"): Promise<Run> {
  const port = await freePort();
  const r = await cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--start", `node ${path.join(HERE, start)}`, ...flags], { ...env, [portName]: String(port) });
  const at = r.out.lastIndexOf('{"tool"') >= 0 ? r.out.lastIndexOf('{"tool"') : r.out.indexOf("{");
  assert.ok(at >= 0, r.err.slice(-600));
  return { ...JSON.parse(r.out.slice(at)), code: r.code, err: r.err };
}

test("what a shop's own answer shows it does not offer is not applicable", async () => {
  const run = await probe(["--full", "--retry", "--one-route", "--fail-on-unsupported"], { NOT_OFFERED: "identifier" });
  for (const i of ["R12", "R20a", "R20c"]) {
    assert.equal(status(of(run, i)), "not_applicable", i);
    assert.match(reason(of(run, i)), /does not declare the payment-identifier extension/);
    assert.ok(run.summary.not_applicable!.includes(i), "named in the summary");
  }
  assert.deepEqual([run.code, run.verdict, run.complete], [0, "pass", true], "counted nowhere: no exit code, and nothing is left to do");
});

test("silence is no evidence: a second route nobody named leaves the run incomplete", async () => {
  const silent = await probe([]), told = await probe(["--one-route"]);
  assert.deepEqual([silent.code, silent.verdict, silent.complete], [0, "pass", false]);
  assert.match(silent.skipped!.find((s) => s.id === "R11")!.needs, /--cheap URL and --expensive URL.*--one-route/);
  assert.match(silent.err, /this report reads complete: false, because nobody said whether your server sells a second route/);
  assert.doesNotMatch(told.err, /complete: false/);
  assert.equal(of(silent, "R11"), undefined, "what was not asked has no result");
  assert.deepEqual([told.code, told.verdict, told.complete], [0, "pass", true]);
  assert.equal(status(of(told, "R11")), "not_applicable");
  assert.match(reason(of(told, "R11")), /the seller says that this server sells one route alone \(--one-route\)/);
  assert.ok(!told.skipped?.some((s) => s.id === "R11"));
  // the word excuses nothing where a second route IS named, and goes with a run that could need it
  for (const args of [["probe", "--cheap", "http://127.0.0.1:1/a", "--expensive", "http://127.0.0.1:1/b", "--one-route"],
    ["probe", "--resource", "http://127.0.0.1:1/a", "--by-query", "http://127.0.0.1:1/a?x=1,http://127.0.0.1:1/a?x=2", "--one-route"], ["resource", "--url", "http://127.0.0.1:1/a", "--one-route"]]) {
    const r = await cli(args);
    assert.equal(r.code, 2, args.join(" "));
    assert.match(r.err, /--one-route goes with probe --resource/);
  }
});

test("what applies and could not be graded stays unsupported", async () => {
  // a shop that offers another test network than the one this run may pay on: every paid check applies, and none could be asked
  const run = await probe(["--one-route", "--network", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"]);
  assert.equal(status(of(run, "R0")), "unsupported", run.err.slice(-300));
  assert.deepEqual(by(run, "not_applicable"), ["R11"], "nothing but the seller's own word");
  assert.equal(run.complete, false);
  assert.notEqual(run.verdict, "pass");
});

test("the checks a listing asks for are as they were", async () => {
  const listed = (run: Run) => run.results.filter((r) => CATALOG[id(r)] && CATALOG[id(r)].listing !== false && id(r) !== "R11").map((r) => [id(r), status(r)]);
  const before = await probe([]), after = await probe(["--one-route"]);
  assert.ok(listed(before).length >= 10);
  assert.deepEqual(listed(after), listed(before));
  assert.ok(listed(after).every(([, s]) => s === "pass"), "each of them is graded, and none is excused");
});

test("a sound shop asked by POST ends complete, as by GET", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "x402c-486-"));
  try {
    const run = async (front: "get" | "post") => {
      const body = path.join(dir, "call.json"), log = path.join(dir, `${front}.log`);
      writeFileSync(body, JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "report", arguments: {} } })); writeFileSync(log, "");
      return probe(["--full", "--retry", "--one-route", ...(front === "post" ? ["--method", "POST", "--body", body] : [])],
        { POST_LOG: log, POST_STORE: path.join(dir, `${front}-store.json`), POST_FRONT: front }, "post-start.js", "POST_PORT");
    };
    const get = await run("get"), post = await run("post");
    for (const i of ["R16", "R17"]) {
      assert.equal(status(of(post, i)), "not_applicable", i);
      assert.match(reason(of(post, i)), /This route is paid by POST: one unpaid GET was answered \d+/);
    }
    assert.deepEqual(by(post, "unsupported"), by(get, "unsupported"));
    assert.deepEqual([get.complete, post.complete], [true, true], `${by(get, "unsupported")}`);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
