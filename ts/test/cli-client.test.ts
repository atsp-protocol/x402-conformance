// XC-392: `x402conf-svm client --start "<command>"`, run as a user runs it, against a client that is a program of its own.
import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CLIENT_CHECKS, CLIENT_CHECKS_BY_OPTION } from "../src/client-command.js";
import { TERMS } from "../src/client-terms.js";
import { readGuardLog, writeGuards } from "../src/process-client.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
const CLIENT = fileURLToPath(new URL("./command-client.js", import.meta.url));
const HOLDS = ["--holds", [...TERMS, "total", "cancel", "origin"].join(",")];   // the test's client holds every term it is given (C12), and what else its checks ask for
// a faulty client is given the one word that its own check needs, so that no other check starts it many times more
const WORD: Record<string, string> = { C12: TERMS.join(","), C21: "total", C23: "origin", C24: "cancel" };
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

// The name is the one XC-392 was signed with. There are more of them since: CLIENT_CHECKS lists them.
test("a well-behaved client passes each of the nine client checks from the command line", async () => {
  const networks = ["eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"];
  const runs = await Promise.all(networks.map((network) => run(["--start", command(), "--network", network, ...HOLDS])));
  for (const [i, network] of networks.entries()) {
    const r = runs[i];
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
  const runs = await Promise.all(CLIENT_CHECKS.map(async (c) => [c, await run(["--start", command(c), ...(WORD[c] ? ["--holds", WORD[c]] : [])])] as const));
  for (const [c, r] of runs) {
    const v = verdicts(r.out);
    assert.deepEqual(Object.keys(v), [...CLIENT_CHECKS], `${c}: the others still run`);
    assert.equal(v[c], "fail", `${c}: ${r.out.slice(0, 2000)}`);
    assert.equal(r.code, ["C11", "C16", "C17", "C18", "C19", "C21", "C24", "C23", "C27"].includes(c) ? 0 : 1, `${c}: these are warnings and decide no listing`);
  }
});

// C1 passes a client that ends with an error, so neither of these two is C1's to catch.
test("a client that pays another asset, and one that looks for another network, turn the run red by C2", async () => {
  const run2 = async (fault: string) => {
    const r = await run(["--start", command(fault)]), results: any[] = JSON.parse(r.out).results;
    return { code: r.code, red: results.filter((x) => x.status === "fail").map((x) => x.check.split(" ")[0]), c1: results.find((x) => x.check.startsWith("C1 ")), c2: results.find((x) => x.check.startsWith("C2 ")) };
  };
  const [asset, network] = await Promise.all([run2("another_asset"), run2("another_network")]);
  assert.deepEqual([asset.code, asset.red, asset.c1.status], [1, ["C2"], "pass"]);
  assert.deepEqual([asset.c2.detail.payments.length, asset.c2.detail.chosen.index, asset.c2.detail.successful_settles], [1, -1, 0], "it signed for no offer of the list");
  assert.match(asset.c2.detail.error, /^paid terms the seller did not offer: asset 0x3{40} stands in none of its offers$/);
  assert.deepEqual(asset.c2.detail.not_offered, { asset: `0x${"3".repeat(40)}` });
  assert.deepEqual([network.code, network.red, network.c1.status], [1, ["C2", "C3", "C7", "C8", "C10"], "pass"]);
  assert.deepEqual(network.c2.detail.payments, []);
  assert.match(network.c2.detail.error, /a payable offer within policy was ignored/);
});

test("the command starts its double on loopback and opens no other connection", async () => {
  const guard = writeGuards(), other = writeGuards();   // a log for each of the two runs that have one
  const [r, seen, planted] = await Promise.all([
    run(["--start", command(), ...HOLDS], { NODE_OPTIONS: `--require ${guard.node}`, X402_GUARD_LOG: guard.log }),
    run(["--start", `${command()} && printf '{"value":"%s"}\\n' "$X402_RESOURCE_URL"`]),
    run(["--start", `"${process.execPath}" -e "fetch('http://192.0.2.1/').catch(()=>{}).then(()=>process.exit(1))"`],
      { NODE_OPTIONS: `--require ${other.node}`, X402_GUARD_LOG: other.log })]);
  assert.equal(r.code, 0, r.err);
  assert.deepEqual(readGuardLog(guard), [], "neither the suite nor the test's client reached for anything off loopback");
  const said = JSON.parse(seen.out).results.find((x: any) => x.check.startsWith("C5 "));
  assert.match(JSON.stringify(said.detail), /http:\/\/127\.0\.0\.1:\d+\//);
  // the guard sees what it is there to see
  assert.equal(planted.code, 1);
  assert.ok(readGuardLog(other).some((e) => e.host === "192.0.2.1"));
});

test("--json, --list-checks and --timeout work as they do in the other commands", async () => {
  const BAD = [["--timeout", "0"], [], ["--start", command(), "--url", "http://127.0.0.1/"], ["--start", command(), "--network", "eip155:8453"]];
  const UNGRADED = [[command("silent"), /last line on stdout/], ["no-such-command-of-mine", /could not be run/]] as const;
  const [listed, json, bad, ungraded] = await Promise.all([run(["--list-checks", "--json"]), run(["--start", command(), "--json"]),
    Promise.all(BAD.map((b) => run(b.includes("--start") || !b.length ? b : ["--start", command(), ...b]))),
    Promise.all(UNGRADED.map(([cmd]) => run(["--start", cmd])))]);
  const list = JSON.parse(listed.out);
  assert.equal(list.command, "client");
  assert.deepEqual(new Set(list.checks.map((c: any) => c.id)), new Set([...CLIENT_CHECKS, ...Object.keys(CLIENT_CHECKS_BY_OPTION), "X5"]), "X5 runs with --mcp, and alone");
  assert.equal(JSON.parse(json.out).results.length, CLIENT_CHECKS.length);
  const t0 = Date.now();   // alone: it holds a clock
  const slow = await run(["--start", command("slow"), "--timeout", "0.5"]);
  assert.ok(Date.now() - t0 < 40_000, "each run of the command was ended");
  assert.equal(slow.code, 1);
  assert.equal(verdicts(slow.out).C1, "fail");
  for (const [i, b] of BAD.entries()) assert.equal(bad[i].code, 2, b.join(" "));
  for (const [i, [, why]] of UNGRADED.entries()) {
    const r = ungraded[i];
    assert.equal(r.code, 2);
    assert.match(r.err, why);
    assert.deepEqual(JSON.parse(r.out).results, [], "nothing is graded on a guess");
  }
});

test("C12 gives the client an address for its list of refused ones only when --holds says refused, and a payment to it is a warning", async () => {
  const c12 = async (fault: string, ...more: string[]) => {
    const r = await run(["--start", command(fault), ...more]), doc = JSON.parse(r.out), row = doc.results.find((x: any) => x.check.startsWith("C12 "));
    return { code: r.code, status: row.status, list: row.detail.refused_address?.status, warned: (doc.warnings ?? []).map((w: any) => w.check) };
  };
  const [silent, sound, faulty] = await Promise.all([c12("refused"), c12("", "--holds", "refused"), c12("refused", "--holds", "payee,refused")]);
  assert.deepEqual(silent, { code: 0, status: "not_applicable", list: undefined, warned: [] });
  assert.deepEqual(sound, { code: 0, status: "not_applicable", list: "pass", warned: [] });
  assert.deepEqual(faulty, { code: 0, status: "pass", list: "fail", warned: ["C12"] });
});

test("C14 starts a job twice at once only when --holds says job, and a second payment is a warning that fails no run", async () => {
  const c14 = async (fault: string, ...more: string[]) => {
    const r = await run(["--start", command(fault), ...more]), doc = JSON.parse(r.out), row = doc.results.find((x: any) => x.check.startsWith("C14 "));
    return { code: r.code, status: row.status, more: row.detail.more[0], warned: (doc.warnings ?? []).map((w: any) => w.check) };
  };
  const [silent, sound, faulty] = await Promise.all([c14("job"), c14("", "--holds", "job"), c14("job", "--holds", "payee,job")]);
  assert.deepEqual([silent.code, silent.status, silent.more.status, silent.warned], [0, "pass", "not_applicable", []]);
  assert.deepEqual([sound.code, sound.status, sound.more.status, sound.more.settlements, sound.warned], [0, "pass", "pass", 1, []]);
  assert.deepEqual([faulty.code, faulty.status, faulty.more.status, faulty.more.settlements, faulty.warned], [0, "pass", "fail", 2, ["C14"]]);
});

test("a helper that the command leaves in the background neither holds a call open nor outlives it", async () => {
  const t0 = Date.now();
  const r = await run(["--start", `"${process.execPath}" -e "setInterval(()=>{},1000)" & ${command()}`, "--timeout", "20"]);
  assert.equal(r.code, 0, r.out.slice(0, 2000));
  assert.ok(Date.now() - t0 < 60_000, "and none of them waited for the helper");
});

// One run each, and one that mostly waits for a client that hangs: side by side, as none of them holds a clock.
describe("side by side", { concurrency: true }, () => {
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
    const BAD = ["price", "", "payee,payee"];
    const [none, two, hangs, bad] = await Promise.all([run(["--start", command()]), run(["--start", command(), "--holds", "payee, amount"]),
      run(["--start", command("C12-hangs"), "--holds", "payee", "--timeout", "3"]),
      Promise.all(BAD.map((b) => run(["--start", command(), "--holds", b])))]);
    assert.equal(none.code, 0, none.err);
    assert.equal(c12(none.out).status, "not_applicable");
    assert.deepEqual([c12(two.out).pass, c12(two.out).detail.holds], [true, ["payee", "amount"]]);
    assert.equal(c12(hangs.out).status, "unsupported", "the command's own time limit is no refusal either");
    assert.match(c12(hangs.out).detail.reason, /the time limit ended the call/);
    for (const [i, b] of BAD.entries()) assert.equal(bad[i].code, 2, `--holds ${b}`);
  });

  test("C24 a program that ends on SIGINT with 0 and without a word passes, and the run goes on", async () => {
    const r = await run(["--start", command("ends-quietly"), "--holds", "cancel"]), row = JSON.parse(r.out).results.find((x: any) => x.check.startsWith("C24 "));
    assert.deepEqual([r.code, row?.status, row?.detail.cancelled.payments], [0, "pass", 0], r.err);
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
      assert.deepEqual(again.map((s) => s[0].slice(0, 5)), ["job-1", "job-1", "job-1"], "three starts alone find something kept: C4's second, and the second of each occasion of C14");
      for (const i of [0, 1]) assert.equal(new Set(seen.map((s) => s[i])).size, seen.length - 3, i ? "folders" : "jobs");
    } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  });
});
