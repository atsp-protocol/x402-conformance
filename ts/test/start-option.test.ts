// `live` and `resource` with --start: the shop and the stand-in it needs are started, the route is asked what it is always asked, and both are
// ended, whatever comes of the run. Nothing the user started himself is touched, and stdout holds the report alone.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startShop, StartError } from "../src/start-option.js";
import { freePort } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js"), SHOP = `node ${path.join(HERE, "started-shop.js")}`;
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const lives = (pid: number) => { try { process.kill(pid, 0); return true; } catch { return false; } };
const answers = async (url: string) => { try { await fetch(url, { signal: AbortSignal.timeout(2000) }); return true; } catch { return false; } };

/** Every process of the shop and the stand-in are gone. */
async function gone(notes: string, what: string): Promise<void> {
  const pids = readFileSync(path.join(notes, "pids"), "utf8").split(" ").map(Number);
  assert.equal(pids.length, 2);
  for (let i = 0; i < 60 && pids.some(lives); i++) await sleep(50);
  assert.deepEqual(pids.filter(lives), [], `${what}: a process of the shop is still there`);
  assert.equal(await answers(readFileSync(path.join(notes, "facilitator"), "utf8").split(" ")[0]), false, `${what}: the stand-in still answers`);
}

async function run(cmd: string, o: { mode?: string; flags?: string[]; port?: number; start?: string; signal?: NodeJS.Signals } = {}) {
  const notes = mkdtempSync(path.join(tmpdir(), "start-option-")), port = o.port ?? await freePort(), url = `http://127.0.0.1:${port}/paid`;
  const child = spawn(process.execPath, [CLI, cmd, ...(cmd === "probe" ? ["--port", "0", "--resource"] : ["--url"]), url, "--start", o.start ?? SHOP, ...(o.flags ?? [])],
    { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, NOTES: notes, MODE: o.mode ?? "", PORT: String(port) } });
  let out = "", err = "";
  child.stdout.on("data", (d) => { out += d; });
  child.stderr.on("data", (d) => { err += d; });
  const ended = new Promise<{ code: number | null; signal: string | null }>((ok) => child.on("close", (code, signal) => ok({ code, signal })));
  if (o.signal) {
    for (let i = 0; i < 400 && !existsSync(path.join(notes, "pids")); i++) await sleep(50);
    await sleep(200);
    child.kill(o.signal);
  }
  const r = await ended;
  return { ...r, out, err, notes, url, doc: (out ? JSON.parse(out) : null) as any };
}

test("live and resource start the shop and the stand-in, grade and end both", { timeout: 200_000 }, async () => {
  for (const cmd of ["resource", "live"]) {
    const r = await run(cmd, { flags: ["--facilitator-env", "FACILITATOR_URL"] });
    assert.equal(r.code, 0, `${cmd}: ${r.err.slice(-1500)}`);
    assert.equal(r.doc.verdict, "pass");
    const ids = r.doc.checks.map((c: any) => c.check.split(" ")[0]);
    for (const id of cmd === "live" ? ["P1", "P2", "P4", "R16a", "R24"] : ["P1", "P2", "P4"]) assert.ok(ids.includes(id), `${cmd}: ${id} in ${ids}`);
    const [suite, own] = readFileSync(path.join(r.notes, "facilitator"), "utf8").split(" ");
    assert.equal(own, suite, "the variable of --facilitator-env holds the same address");
    assert.equal(r.doc.stand_in.url, suite);
    assert.ok(r.doc.stand_in.supported > 0, "the shop asked what is supported");
    assert.deepEqual([r.doc.stand_in.verify, r.doc.stand_in.settle, r.doc.stand_in.note], [0, 0, undefined], "no payment was sent");
    assert.equal(r.doc.provenance.run.options.started, true);
    assert.equal(r.doc.pacing.requests.length, cmd === "live" ? 16 : 1, "the route is asked what it is asked without --start");
    await gone(r.notes, `${cmd}, a good run`);
  }
  // a shop that asks for a payment to be settled while nobody pays: refused, and named
  const asks = await run("resource", { mode: "asks" });
  assert.equal(asks.code, 0, asks.err.slice(-1500));
  assert.deepEqual([asks.doc.stand_in.verify, asks.doc.stand_in.settle], [1, 1]);
  assert.match(asks.doc.stand_in.note, /this run sends no payment/);
  assert.match(asks.err, /1 time\(s\) to \/verify and 1 time\(s\) to \/settle/);
  const said = readFileSync(path.join(asks.notes, "said"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.deepEqual([said[0].isValid, said[1].success], [false, false]);

  const ends = await run("resource", { mode: "ends" });
  assert.equal(ends.code, 2, ends.err);
  assert.match(ends.doc.error, /^your server \(--start\) exited with code 3 before it answered at /);
  assert.equal(ends.doc.verdict, "not_graded");
  await gone(ends.notes, "a shop that ended by itself: its helper");

  for (const [cmd, signal] of [["live", "SIGINT"], ["resource", "SIGTERM"], ["probe", "SIGINT"]] as const) {
    const cut = await run(cmd, { mode: "silent", signal });
    assert.equal(cut.signal, signal, cut.err);
    await gone(cut.notes, `${cmd}, ${signal}`);
  }
  // a shop that never answers, with a shorter limit than the command's
  const notes = mkdtempSync(path.join(tmpdir(), "start-option-")), silent = `http://127.0.0.1:${await freePort()}/paid`;
  Object.assign(process.env, { NOTES: notes, MODE: "silent" });
  await assert.rejects(startShop({ command: SHOP, url: silent, waitMs: 3000 }), (e: Error) => e instanceof StartError
    && e.message.startsWith(`no answer from ${silent} within 3 s of --start`));
  await gone(notes, "the limit");
  delete process.env.NOTES; delete process.env.MODE;

  // what the user runs himself stays: the command isn't started, and his server goes on
  const port = await freePort(), mine = http.createServer((_q, s) => { s.end("mine"); });
  await new Promise<void>((ok) => mine.listen(port, "127.0.0.1", ok));
  try {
    const r = await run("resource", { port });
    assert.equal(r.code, 2);
    assert.match(r.doc.error, /already answering at .* before --start ran/);
    assert.ok(!existsSync(path.join(r.notes, "pids")), "the command was started");
    assert.equal(await (await fetch(r.url)).text(), "mine");
  } finally { mine.closeAllConnections(); mine.close(); }
  // and a host elsewhere is no server this run could start
  const far = spawn(process.execPath, [CLI, "resource", "--url", "https://example.invalid/paid", "--start", "exit 1"], { stdio: ["ignore", "ignore", "pipe"] });
  let err = "";
  far.stderr.on("data", (d) => { err += d; });
  assert.equal(await new Promise((ok) => far.on("close", ok)), 2);
  assert.match(err, /--start goes with an address on this machine/);
});

test("the shop's own output never reaches stdout", { timeout: 100_000 }, async () => {
  for (const cmd of ["resource", "live", "probe"]) {
    const notes = mkdtempSync(path.join(tmpdir(), "start-option-")), port = await freePort();
    const child = spawn(process.execPath, [CLI, cmd, cmd === "probe" ? "--resource" : "--url", `http://127.0.0.1:${port}/paid`, "--start", SHOP,
      ...(cmd === "probe" ? ["--port", "0", "--timeout", "3"] : [])], { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, NOTES: notes, MODE: "", PORT: String(port) } });
    let out = "", err = "";
    child.stdout.on("data", (d) => { out += d; });
    child.stderr.on("data", (d) => { err += d; });
    assert.equal(await new Promise((ok) => child.on("close", ok)), 0, `${cmd}: ${err.slice(-800)}`);
    assert.equal(JSON.parse(out).verdict, "pass", cmd);
    assert.doesNotMatch(out, /by the shop|still open/, cmd);
    const lines = err.split("\n");
    for (const printed of ['{"verdict": "pass", "printed": "by the shop"}', "a line on stderr", "no line end"]) {
      const at = lines.filter((l) => l.includes(printed));
      assert.ok(at.length > 0, `${cmd}: ${printed} stands on stderr`);
      for (const l of at) assert.ok(l.startsWith("[your server] "), `${cmd}: ${l}`);
    }
    await gone(notes, cmd);
  }
});
