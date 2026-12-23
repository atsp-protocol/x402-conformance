// XC-392: `x402conf-svm client --start "<command>"`, run as a user runs it, against a client that is a program of its own.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CLIENT_CHECKS } from "../src/client-command.js";
import { TERMS } from "../src/client-terms.js";
import { readGuardLog, writeGuards } from "../src/process-client.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
const CLIENT = fileURLToPath(new URL("./command-client.js", import.meta.url));
const HOLDS = ["--holds", TERMS.join(",")];   // C12: the test's client holds every term it is given
const command = (fault = "") => `"${process.execPath}" "${CLIENT}" ${fault}`.trim();

function run(args: string[], env: NodeJS.ProcessEnv = {}): Promise<{ code: number | null; out: string; err: string }> {
  return new Promise((ok) => {
    const c = spawn(process.execPath, [CLI, "client", ...args], { env: { ...process.env, ...env } });
    let out = "", err = "";
    c.stdout.on("data", (d) => { out += d; });
    c.stderr.on("data", (d) => { err += d; });
    c.on("close", (code) => ok({ code, out, err }));
  });
}
const verdicts = (out: string): Record<string, string> =>
  Object.fromEntries(JSON.parse(out).results.map((r: any) => [r.check.split(" ")[0], r.pass ? "pass" : r.status ?? "fail"]));

// The name is the one XC-392 was signed with. Since XC-416 and XC-422 there are eleven, C4 and C12 among them.
test("a well-behaved client passes each of the nine client checks from the command line", async () => {
  for (const network of ["eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"]) {
    const r = await run(["--start", command(), "--network", network, ...HOLDS]);
    assert.deepEqual(verdicts(r.out), Object.fromEntries(CLIENT_CHECKS.map((c) => [c, "pass"])), r.out.slice(0, 3000));
    assert.equal(r.code, 0);
    const doc = JSON.parse(r.out);
    assert.equal(doc.schema, "x402-conformance.report/1");
    assert.equal(doc.subject, "client");
    assert.equal(doc.network, network);
    assert.ok(doc.results.every((x: any) => x.fix && x.basis && x.profile));
  }
});

test("each faulty client fails its own check from the command line", { timeout: 300_000 }, async () => {
  const runs = await Promise.all(CLIENT_CHECKS.map(async (c) => [c, await run(["--start", command(c), ...HOLDS])] as const));
  for (const [c, r] of runs) {
    const v = verdicts(r.out);
    assert.deepEqual(Object.keys(v), [...CLIENT_CHECKS], `${c}: the others still run`);
    assert.equal(v[c], "fail", `${c}: ${r.out.slice(0, 2000)}`);
    assert.equal(r.code, c === "C11" ? 0 : 1, `${c}: C11 is a warning and decides no listing`);
  }
});

test("the command starts its double on loopback and opens no other connection", async () => {
  const guard = writeGuards();
  const r = await run(["--start", command(), ...HOLDS], { NODE_OPTIONS: `--require ${guard.node}`, X402_GUARD_LOG: guard.log });
  assert.equal(r.code, 0, r.err);
  assert.deepEqual(readGuardLog(guard), [], "neither the suite nor the test's client reached for anything off loopback");
  const seen = await run(["--start", `${command()} && printf '{"value":"%s"}\\n' "$X402_RESOURCE_URL"`]);
  const said = JSON.parse(seen.out).results.find((x: any) => x.check.startsWith("C5 "));
  assert.match(JSON.stringify(said.detail), /http:\/\/127\.0\.0\.1:\d+\//);
  // the guard sees what it is there to see
  const planted = await run(["--start", `"${process.execPath}" -e "fetch('http://192.0.2.1/').catch(()=>{}).then(()=>process.exit(1))"`],
    { NODE_OPTIONS: `--require ${guard.node}`, X402_GUARD_LOG: guard.log });
  assert.equal(planted.code, 1);
  assert.ok(readGuardLog(guard).some((e) => e.host === "192.0.2.1"));
});

test("--json, --list-checks and --timeout work as they do in the other commands", async () => {
  const list = JSON.parse((await run(["--list-checks", "--json"])).out);
  assert.equal(list.command, "client");
  assert.deepEqual(new Set(list.checks.map((c: any) => c.id)), new Set(CLIENT_CHECKS));
  const json = await run(["--start", command(), "--json"]);
  assert.equal(JSON.parse(json.out).results.length, CLIENT_CHECKS.length);
  const t0 = Date.now();
  const slow = await run(["--start", command("slow"), "--timeout", "0.5"]);
  assert.ok(Date.now() - t0 < 40_000, "each run of the command was ended");
  assert.equal(slow.code, 1);
  assert.equal(verdicts(slow.out).C1, "fail");
  for (const bad of [["--timeout", "0"], [], ["--start", command(), "--url", "http://127.0.0.1/"], ["--start", command(), "--network", "eip155:8453"]]) {
    assert.equal((await run(bad.includes("--start") || !bad.length ? bad : ["--start", command(), ...bad])).code, 2, bad.join(" "));
  }
  for (const [cmd, why] of [[command("silent"), /last line on stdout/], ["no-such-command-of-mine", /could not be run/]] as const) {
    const r = await run(["--start", cmd]);
    assert.equal(r.code, 2);
    assert.match(r.err, why);
    assert.deepEqual(JSON.parse(r.out).results, [], "nothing is graded on a guess");
  }
});

test("the command reads, makes and stores no key", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-client-"));
  const secret = "0x" + "ab12cd34".repeat(8);
  try {
    const r = await run(["--start", `cd "${dir}" && ${command()} && test -z "$X402_CLIENT_KEY"`],
      { HOME: dir, MY_WALLET_KEY: secret, X402_CLIENT_KEY: "" });
    assert.equal(r.code, 0, r.err);
    assert.ok(!(r.out + r.err).includes(secret.slice(2, 12)), "a key in the caller's environment is not repeated");
    assert.deepEqual(fs.readdirSync(dir), [], "nothing is written");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  const help = (await run(["--help"])).out.replace(/\s+/g, " ");
  assert.ok(help.includes("Give your client a key that holds nothing, not one with money"), "a faulty client signs what C2 offers");
  const source = fs.readFileSync(fileURLToPath(new URL("../src/client-command.js", import.meta.url)), "utf8");
  assert.doesNotMatch(source, /_KEY\b|randomSecretKey|randomPrivateKey|throwawayKey|writeFile|noble/);
});

test("C12 is graded from the command line for the terms --holds names, and is not applicable without them", async () => {
  const c12 = (out: string) => JSON.parse(out).results.find((r: any) => r.check.startsWith("C12 "));
  const none = await run(["--start", command()]);
  assert.equal(none.code, 0, none.err);
  assert.equal(c12(none.out).status, "not_applicable");
  const two = await run(["--start", command(), "--holds", "payee, amount"]);
  assert.deepEqual([c12(two.out).pass, c12(two.out).detail.holds], [true, ["payee", "amount"]]);
  const hangs = await run(["--start", command("C12-hangs"), "--holds", "payee", "--timeout", "3"]);
  assert.equal(c12(hangs.out).status, "unsupported", "the command's own time limit is no refusal either");
  assert.match(c12(hangs.out).detail.reason, /the time limit ended the call/);
  for (const bad of ["price", "", "payee,payee"]) assert.equal((await run(["--start", command(), "--holds", bad])).code, 2, `--holds ${bad}`);
});

test("a helper that the command leaves in the background neither holds a call open nor outlives it", async () => {
  const t0 = Date.now();
  const r = await run(["--start", `"${process.execPath}" -e "setInterval(()=>{},1000)" & ${command()}`, "--timeout", "20"]);
  assert.equal(r.code, 0, r.out.slice(0, 2000));
  assert.ok(Date.now() - t0 < 60_000, "eleven checks, and none of them waited for the helper");
});

test("every call is a job of its own with an empty folder, and only C4's restart gets the ones of the start before it", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-jobs-"));
  try {
    const note = `echo "$X402_JOB $X402_STATE_DIR $(ls "$X402_STATE_DIR" | wc -l)" >> "${dir}/seen"; `;
    const r = await run(["--start", note + command(), "--holds", "payee,amount"]);
    assert.equal(r.code, 0, r.out.slice(0, 2000));
    const seen = fs.readFileSync(`${dir}/seen`, "utf8").trim().split("\n").map((l) => l.trim().split(/\s+/));
    assert.ok(seen.length > 15, `${seen.length} calls`);
    const again = seen.filter((s) => s[2] !== "0");
    assert.deepEqual(again.map((s) => s[0].slice(0, 5)), ["job-1"], "one start alone finds something kept: C4's second");
    for (const i of [0, 1]) assert.equal(new Set(seen.map((s) => s[i])).size, seen.length - 1, i ? "folders" : "jobs");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
