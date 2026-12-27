// R40 and R41 on the small example server (ts/example/gap-server.ts), sound and with the fault of each, and from the command line: probe
// --extended runs both, hands on the method, the body and --executed's counter, and names them as skipped when only another flag is given.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { probeAgainElsewhere, R40, R41 } from "../src/again-elsewhere.js";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { freePort } from "./ports.js";
import "./test-pay-to.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "..", "src", "cli.js");
const status = (r: Result | undefined) => r?.status ?? (r?.pass ? "pass" : "fail");

async function run(fault: GapFault, network: typeof BASE_SEPOLIA | typeof DEVNET, laterMs = 1200): Promise<Result[]> {
  const double = await startDouble(0), s = await startGapServer(double.url, fault, network);
  try {
    const out = await probeAgainElsewhere(s.url, double, { network, laterMs, executed: s.executed });
    assert.deepEqual(out.map((r) => r.check), [R40, R41]);
    return out;
  } finally { await s.close(); await double.close(); }
}

test("R40 and R41 control: the small example server passes both", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) {
    const out = await run("", network);
    assert.deepEqual(out.map(status), ["pass", "pass"], JSON.stringify(out));
  }
});

test("R40 catches a server that hands out the goods at another spelling of its address", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) {
    const out = await run("letter_wall", network, 50);
    assert.deepEqual(out.map(status), ["fail", "pass"], JSON.stringify(out));
    assert.deepEqual((out[0].detail as any).unpaid_goods_at, ["/paid/", "//paid", "/PAID", "/%70aid"]);
  }
});

test("R40 catches a server that hands out the goods behind the name of its front file", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) {
    const out = await run("front_file", network, 50);
    assert.deepEqual(out.map(status), ["fail", "pass"], JSON.stringify(out));
    assert.deepEqual((out[0].detail as any).unpaid_goods_at, ["/index.php/paid"]);
    assert.ok(!JSON.stringify((out[1].detail as any).tries).includes("index.php"), "it is asked unpaid alone");
  }
});

test("R41 catches a server that serves a payment again when it comes back later", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) {
    const out = await run("late_duplicate", network);
    assert.deepEqual(out.map(status), ["pass", "fail"], JSON.stringify(out));
    assert.match(String((out[1].detail as any).error), /the same payment later/);
  }
});

async function cli(fault: string, flags: (control: string) => string[]) {
  const port = await freePort(), control = await freePort();
  const r = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`,
    "--port", "0", "--timeout", "4", ...flags(`http://127.0.0.1:${control}`), "--start", `node ${path.join(HERE, "start-example.js")} gap ${fault}`.trim()],
  { timeout: 120_000, encoding: "utf8", maxBuffer: 1 << 26, env: { ...process.env, PORT: String(port), CONTROL_PORT: String(control) } },
  (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
  const doc = JSON.parse(r.out.slice(Math.max(r.out.lastIndexOf('{"tool"'), r.out.indexOf("{")))) as { results: Result[]; skipped?: { id: string; needs: string }[] };
  return { ...doc, code: r.code, of: (id: string) => doc.results.find((x) => x.check.startsWith(`${id} `)) };
}

test("probe --extended runs R40 and R41 with the route's method and body and the counter of --executed", async () => {
  const body = path.join(mkdtempSync(path.join(tmpdir(), "again-")), "body.json");
  writeFileSync(body, '{"tier":"cheap"}');
  const run = await cli("", (at) => ["--extended", "--executed", `${at}/executed`, "--method", "POST", "--body", body]);
  for (const id of ["R40", "R41"]) {
    assert.equal(status(run.of(id)), "pass", JSON.stringify(run.of(id)));
    assert.equal((run.of(id)!.detail as any).method, "POST");
  }
  assert.ok((run.of("R41")!.detail as any).tries.every((t: any) => t.handler_ran === 0), "the counter was asked around every try");
  assert.equal(run.code, 0);
});

test("a plain probe passes both faulty servers, and --extended ends red on the one check each", async () => {
  for (const [fault, id] of [["letter_wall", "R40"], ["late_duplicate", "R41"]]) {
    const plain = await cli(fault, () => []);
    assert.deepEqual([plain.code, plain.of("R40"), plain.of("R41")], [0, undefined, undefined], fault);
    const run = await cli(fault, () => ["--extended"]);
    assert.deepEqual(run.results.filter((r) => status(r) === "fail").map((r) => r.check.split(" ")[0]), [id], fault);
    assert.equal(run.code, 1, fault);
  }
});

test("a run with another flag alone names R40 and R41 as skipped, with what they need", async () => {
  const run = await cli("", (at) => ["--executed", `${at}/executed`]);
  for (const id of ["R40", "R41"]) {
    assert.match(run.skipped?.find((s) => s.id === id)?.needs ?? "", /^--extended/);
    assert.equal(run.of(id), undefined);
  }
  assert.equal(run.code, 0);
});
