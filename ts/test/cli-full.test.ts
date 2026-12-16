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
const run = (args: string[], timeout = 90_000) => new Promise<{ code: number; stdout: string; stderr: string }>((ok) => {
  execFile(process.execPath, [CLI, ...args], { timeout, encoding: "utf8" }, (err, stdout, stderr) => {
    ok({ code: err ? Number((err as any).code ?? 1) : 0, stdout: stdout ?? "", stderr: stderr ?? "" });
  });
});

test("probe --full runs R12, R16, R17, R18, R23, R27, R28 and R30 against the bundled example server", async () => {
  const port = await freePort(), dport = await freePort();
  const out = join(tmpdir(), `x402-cli-full-${process.pid}.json`);
  try {
    await run(["probe", "--resource", `http://127.0.0.1:${port}/paid`,
      "--start", `PORT=${port} EXAMPLE_NETWORK=eip155:84532 node ${SERVER}`, "--full",
      "--port", String(dport), "--network", "eip155:84532", "--out", out]);
    const doc = JSON.parse(readFileSync(out, "utf8"));
    const ids = new Set(doc.results.map((r: any) => String(r.check).split(" ")[0]));
    for (const id of ["R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30"]) assert.ok(ids.has(id), `missing ${id}: ${[...ids].join(",")}`);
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
