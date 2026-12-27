// XC-485: the sound projects, each run ONCE with everything that fits it, by the command line as its owner runs it: no red line, no
// warning of ours, and each check that does not apply says why. A check that fails one of them is a false alarm before anybody else
// has it. docs/false-alarms.json names the ones that got out, each with the test that holds it.
// Each project is paid at an address of the test's own (test-pay-to.ts). As it stands, with the example's address, it would show the one
// warning of the example address, and that one is right.
import { TEST_PAY_TO } from "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, test } from "node:test";
import { PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { startDouble } from "../src/double.js";
import { freePorts } from "./ports.js";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url)), DIST = path.join(ROOT, "ts/dist"), CLI = path.join(DIST, "src/cli.js");
const EVM = "eip155:84532", SOLANA = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const EVERYTHING = ["--all", "--one-route"];   // each of them sells one paid route alone
const DIR = fs.mkdtempSync(path.join(os.tmpdir(), "x402-sound-"));
after(() => fs.rmSync(DIR, { recursive: true, force: true }));

type Row = { check: string; status?: string; pass: boolean; severity?: string; detail?: any };
type Run = { code: number; doc: any; err: string; rows: Row[] };
const id = (r: Row) => r.check.split(" ")[0], status = (r: Row) => r.status ?? (r.pass ? "pass" : "fail");

const start = (command: string, args: string[], env: Record<string, string> = {}, cwd = ROOT) => new Promise<{ code: number; out: string; err: string }>((ok) =>
  execFile(command, args, { cwd, env: { ...process.env, ...env }, encoding: "utf8", timeout: 400_000, maxBuffer: 1 << 26 },
    (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
let runs = 0;
async function command(args: string[], env: Record<string, string>, cwd?: string): Promise<Run> {
  const out = path.join(DIR, `r${++runs}.json`), r = await start(process.execPath, [CLI, ...args, "--out", out], env, cwd);
  assert.ok(fs.existsSync(out), `no result: ${r.err.slice(-1500)}`);
  const doc = JSON.parse(fs.readFileSync(out, "utf8"));
  return { code: r.code, doc, err: r.err, rows: doc.results ?? doc.checks };
}

/** No red line and no warning of ours, nothing left open, and a reason for each check that does not apply. */
function green(name: string, run: Run, atLeast: string[]): void {
  const by = (s: string) => run.rows.filter((r) => status(r) === s).map((r) => ({ check: r.check, detail: r.detail }));
  assert.deepEqual(by("fail"), [], `${name}: red`);
  assert.deepEqual(by("unsupported"), [], `${name}: left open`);
  assert.deepEqual(run.doc.warnings ?? [], [], `${name}: a warning`);
  assert.equal(run.doc.complete, true, `${name}: complete`);
  for (const r of run.rows.filter((x) => status(x) === "not_applicable")) {
    assert.ok(String(r.detail?.reason ?? r.detail ?? "").length > 20, `${name}: ${r.check} does not apply and doesn't say why`);
  }
  const passed = new Set(run.rows.filter((r) => status(r) === "pass").map(id));
  assert.deepEqual(atLeast.filter((c) => !passed.has(c)), [], `${name}: these fit it and were not passed`);
  assert.equal(run.code, 0, `${name}: ${run.err.slice(-800)}`);
}

/** examples/payment-record as a reader copies it: the folder, the packages it names, and one command. */
async function copied(kind: "express" | "fastapi"): Promise<{ cwd: string; command: string }> {
  const cwd = path.join(DIR, kind);
  fs.cpSync(path.join(ROOT, "examples/payment-record", kind), cwd, { recursive: true, filter: (f) => path.basename(f) !== "node_modules" });
  if (kind === "express") {
    fs.symlinkSync(path.join(ROOT, "ts/node_modules"), path.join(cwd, "node_modules"));
    return { cwd, command: "node server.mjs" };
  }
  const py = await start("python3", ["-c", "from tests.test_payment_record import python_with_x402 as p; print(p())"], { PYTHONPATH: path.join(ROOT, "src") });
  assert.equal(py.code, 0, `the packages of the FastAPI example: ${py.err.slice(-800)}`);
  return { cwd, command: `${py.out.trim().split("\n").at(-1)} server.py` };
}

const CORE = ["R1", "R2", "R14", "R16", "R17", "R18", "R20b", "R23", "R27", "R30", "R35"];

test("the sound shops are green in everything that fits them, by GET and by POST", async () => {
  const body = path.join(DIR, "body.json");
  fs.writeFileSync(body, '{"city":"Bern"}');
  const model = `"${process.execPath}" "${path.join(DIST, "test/sound-start.js")}"`;
  const [express, fastapi] = await Promise.all([copied("express"), copied("fastapi")]);
  const shops: Array<{ name: string; command: string; network: string; cwd?: string; more?: string[]; env?: Record<string, string>; atLeast: string[] }> = [
    { name: "the model server on Base Sepolia", command: model, network: EVM, atLeast: CORE },
    { name: "the model server on Solana devnet", command: model, network: SOLANA, atLeast: CORE },
    { name: "the model server, POST alone", command: model, network: EVM, env: { SOUND: "post" }, more: ["--method", "POST", "--body", body],
      atLeast: CORE.filter((c) => c !== "R16" && c !== "R17") },   // both ask with GET, which this route does not take
    { name: "the payment record for Express", ...express, network: EVM, atLeast: CORE },
    { name: "the payment record for FastAPI", ...fastapi, network: EVM, atLeast: CORE },
  ];
  const ports = await freePorts(shops.length * 2);
  const done = await Promise.allSettled(shops.map(async (s, i) => {
    const run = await command(["probe", "--resource", `http://127.0.0.1:${ports[2 * i]}/paid`, "--port", String(ports[2 * i + 1]), "--network", s.network,
      "--start", s.command, ...EVERYTHING, ...(s.more ?? [])],
    { ...TEST_PAY_TO, PORT: String(ports[2 * i]), EXAMPLE_NETWORK: s.network, PAYMENTS_FILE: path.join(DIR, `payments-${i}.jsonl`), ...s.env }, s.cwd);
    green(s.name, run, s.atLeast);
  }));
  const wrong = done.flatMap((d) => (d.status === "rejected" ? [String((d.reason as Error)?.message ?? d.reason).slice(0, 4000)] : []));
  assert.equal(wrong.length, 0, wrong.join("\n\n"));
});

test("the sound client and the sound tool are green in everything that fits them", async () => {
  const cwd = path.join(DIR, "buyer");
  fs.cpSync(path.join(ROOT, "examples/buyer"), cwd, { recursive: true, filter: (f) => path.basename(f) !== "node_modules" });
  fs.symlinkSync(path.join(ROOT, "ts/node_modules"), path.join(cwd, "node_modules"));
  const client = await command(["client", "--start", "node pay-once.mjs", "--network", EVM], {}, cwd);   // it was given no agreed terms, and C12 says so
  green("the stock client with the kept payment", client, ["C1", "C2", "C4", "C5", "C7", "C10", "C13"]);

  const [port] = await freePorts(1), first = await startDouble(port), tool = await startMcpServer(`http://127.0.0.1:${port}`, "", EVM);
  await first.close();   // the tool has read what its payment service supports; the port is the command's now
  try {
    const run = await command(["mcp", "--url", tool.url, "--tool", PAID_TOOL, "--paid", "--port", String(port), "--arguments-nothing", '{"city":"nowhere"}'], {});
    green("the sound paid tool", run, ["X1", "X2", "X3", "X4"]);
  } finally { await tool.close(); }
});
