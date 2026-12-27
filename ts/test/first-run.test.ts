// XC-294: the TypeScript CLI's first run. With nothing failed, an unsupported check exits 0 and is named in a warning;
// --fail-on-unsupported restores exit 3. Every flag of the 1.7.0 surface still works, and every subcommand accepts
// --json, --list-checks and --timeout.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { withPorts } from "./ports.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const EXAMPLE = join(new URL("../example/server.js", import.meta.url).pathname);

function cli(args: string[]): Promise<{ code: number; out: string; err: string }> {
  return new Promise((ok) => {
    const p = spawn(process.execPath, [CLI, ...args]);
    let out = "", err = "";
    p.stdout.on("data", (d) => { out += d; });
    p.stderr.on("data", (d) => { err += d; });
    p.on("exit", (code) => ok({ code: code ?? -1, out, err }));
  });
}

/** A probe run of the example server with R1 passing and R3-R9 unsupported (it refuses after the first payment). */
const unsupportedRun = (extra: string[]) => withPorts(1, ([port]) => cli(["probe", "--resource",
  `http://127.0.0.1:${port}/paid`, "--port", "0", "--start", `PORT=${port} EXAMPLE_FAULT=refuse_after_first node ${EXAMPLE}`,
  ...extra]));

test("unsupported exits 0 unless fail-on-unsupported is set", async () => {
  const plain = await unsupportedRun([]);
  assert.equal(plain.code, 0, plain.err.slice(-400));
  const strict = await unsupportedRun(["--fail-on-unsupported"]);
  assert.equal(strict.code, 3, strict.err.slice(-400));
});

test("a run with an unsupported check prints a warning naming it", async () => {
  const r = await unsupportedRun([]);
  const line = r.err.split("\n").find((l) => l.includes("warning: unsupported, not graded:"));
  assert.ok(line, r.err.slice(-400));
  for (const id of ["R3", "R4", "R5", "R6", "R7", "R8", "R9"]) assert.match(line!, new RegExp(`\\b${id}\\b`));
});

test("every old flag still works", async () => {
  // The 1.7.0 surface (docs/compat/surface-1.7.0.json): every option is still parsed, never "unknown option".
  const base = JSON.parse(readFileSync(new URL("../../../docs/compat/surface-1.7.0.json", import.meta.url), "utf8"));
  const usage = (await cli(["--help"])).out;
  for (const flag of base.ts_cli.options as string[]) {
    assert.ok(usage.includes(flag) || ["-h", "--help", "--version"].includes(flag), `--help no longer names ${flag}`);
  }
  for (const sub of base.ts_cli.subcommands as string[]) {
    const r = await cli([sub, "--list-checks"]);
    assert.equal(r.code, 0, `${sub}: ${r.err}`);
  }
  // a flag that takes a value still takes it, and a usage error is still exit 2, not a crash
  assert.equal((await cli(["probe", "--port", "x", "--resource", "http://127.0.0.1:1/p"])).code, 2);
  assert.equal((await cli(["probe", "--bogus", "x"])).code, 2);
});

test("every subcommand accepts --json, --list-checks and --timeout", async () => {
  for (const sub of ["probe", "resource", "live", "mcp", "demo"]) {
    const r = await cli([sub, "--list-checks", "--json", "--timeout", "5"]);
    assert.equal(r.code, 0, `${sub}: ${r.err}`);
    const doc = JSON.parse(r.out);
    assert.equal(doc.command, sub);
    assert.ok(doc.checks.length > 0, sub);
    for (const c of doc.checks) assert.ok(c.id && c.profile && c.basis, JSON.stringify(c));
  }
  assert.equal((await cli(["resource", "--url", "http://127.0.0.1:1/p", "--timeout", "0"])).code, 2);
  const demo = await cli(["demo", "--json", "--timeout", "20"]);
  assert.equal(demo.code, 0, demo.err.slice(-300));
  assert.ok(Array.isArray(JSON.parse(demo.out).results));
});
