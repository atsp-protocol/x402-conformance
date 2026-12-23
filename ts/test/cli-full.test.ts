// XC-252: probe --full exposes the route-and-double library checks through the CLI; the Action has a full input.
import { test } from "node:test";
import assert from "node:assert/strict";
import net from "node:net";
import { execFile } from "node:child_process";
import { readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const SERVER = new URL("../example/server.js", import.meta.url).pathname;
const ACTION = new URL("../../../action.yml", import.meta.url).pathname;

function freePort(): Promise<number> {
  return new Promise((ok, fail) => {
    const s = net.createServer();
    s.once("error", fail);
    s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => ok(p)); });
  });
}
// Two ports for one run: the server's and the facilitator double's. freePort() closes its socket before the probe binds,
// so two calls can return the same port; ask again until they differ.
async function twoPorts(): Promise<[number, number]> {
  const a = await freePort();
  for (let i = 0; i < 20; i++) { const b = await freePort(); if (b !== a) return [a, b]; }
  throw new Error(`freePort() returned ${a} twenty times`);
}
type Run = { code: number; stdout: string; stderr: string };
const run = (args: string[], timeout = 90_000) => new Promise<Run>((ok) => {
  execFile(process.execPath, [CLI, ...args], { timeout, encoding: "utf8" }, (err, stdout, stderr) => {
    ok({ code: err ? Number((err as any).code ?? 1) : 0, stdout: stdout ?? "", stderr: stderr ?? "" });
  });
});
// Why a run gave no results: its exit code and the end of what it printed, so a failure in CI names its cause.
function why(r: Run): string {
  const tail = (s: string) => s.trim().split("\n").slice(-15).join("\n");
  return `the probe exited ${r.code}\n--- stderr (last 15 lines)\n${tail(r.stderr) || "(empty)"}\n--- stdout (last 15 lines)\n` +
    `${tail(r.stdout) || "(empty)"}`;
}
// The ids the run wrote to `out`, or an assertion error that carries why() when it wrote none.
function resultIds(r: Run, out: string): Set<string> {
  let doc: any;
  try { doc = JSON.parse(readFileSync(out, "utf8")); } catch (e) { assert.fail(`no results file (${(e as Error).message})\n${why(r)}`); }
  const results = Array.isArray(doc?.results) ? doc.results : [];
  assert.ok(results.length > 0, `the results file has no results\n${why(r)}`);
  return new Set(results.map((x: any) => String(x.check).split(" ")[0]));
}

test("probe --full runs R12, R16, R17, R18, R23, R27, R28, R30 and R35 against the bundled example server", async () => {
  const [port, dport] = await twoPorts();
  const out = join(tmpdir(), `x402-cli-full-${process.pid}.json`);
  try {
    const r = await run(["probe", "--resource", `http://127.0.0.1:${port}/paid`,
      "--start", `PORT=${port} EXAMPLE_NETWORK=eip155:84532 node ${SERVER}`, "--full",
      "--port", String(dport), "--network", "eip155:84532", "--out", out]);
    const ids = resultIds(r, out);
    for (const id of ["R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30", "R35"]) {
      assert.ok(ids.has(id), `missing ${id}: ${[...ids].join(",")}\n${why(r)}`);
    }
  } finally { rmSync(out, { force: true }); }
});

test("a probe that fails puts its exit code and stderr in the assertion message", async () => {
  const [port, dport] = await twoPorts();
  const out = join(tmpdir(), `x402-cli-full-fails-${process.pid}.json`);
  try {
    // a --start command that exits at once: the server never answers, so the run writes no results
    const r = await run(["probe", "--resource", `http://127.0.0.1:${port}/paid`,
      "--start", `node -e "console.error('server-start-marker'); process.exit(7)"`, "--full",
      "--port", String(dport), "--network", "eip155:84532", "--out", out], 30_000);
    assert.notEqual(r.code, 0);
    assert.throws(() => {
      const ids = resultIds(r, out);
      for (const id of ["R12"]) assert.ok(ids.has(id), `missing ${id}\n${why(r)}`);
    }, (e: Error) => {
      assert.match(e.message, new RegExp(`the probe exited ${r.code}`));
      assert.ok(e.message.includes(r.stderr.trim().split("\n").slice(-1)[0] ?? ""), e.message);
      return true;
    });
  } finally { rmSync(out, { force: true }); }
});

test("probe --full help names --full and the checks it adds", async () => {
  const r = await run(["--help"], 10_000);
  assert.equal(r.code, 0);
  assert.match(r.stdout, /--full/);
  assert.match(r.stdout, /R27/);
  assert.match(r.stdout, /R30/);
});

test("probe --full without --resource is a usage error", async () => {
  const r = await run(["probe", "--full", "--cheap", "http://127.0.0.1:1/a", "--expensive", "http://127.0.0.1:1/b"], 10_000);
  assert.equal(r.code, 2);
  assert.match(r.stderr, /--full needs --resource/);
});

test("the Action declares full and passes it to probe", () => {
  const yml = readFileSync(ACTION, "utf8");
  assert.match(yml, /^  full:/m);
  assert.match(yml, /X402C_FULL: \$\{\{ inputs\.full \}\}/);
  assert.match(yml, /args\+=\(--full\)/);
});
