// XC-464: probe --all is every check that fits a seller's shop in one flag, and a run with it ends with what it did not try.
import { answered } from "./answered.js";
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { didNotTry } from "../src/all-flag.js";
import { CATALOG } from "../src/catalog.js";
import { besideLine } from "../src/known-faults.js";
import { NOT_TESTED, PASS_IS_NOT_THE_END, saidOf, ungraded } from "../src/verdict.js";
import { startExample } from "../example/server.js";
import { freePorts, withPorts } from "./ports.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const example = (name: string) => new URL(`../example/${name}.js`, import.meta.url).pathname;
const FIVE = ["--full", "--retry", "--browser", "--extended", "--crash"];
const HEAD = "WHAT THIS RUN DID NOT TRY";
const HINT = "more checks fit";

type Run = { code: number; out: string; err: string };
const cli = (args: string[]) => new Promise<Run>((ok) => {
  const p = spawn(process.execPath, [CLI, ...args]);
  let out = "", err = "";
  p.stdout.on("data", (d) => { out += d; });
  p.stderr.on("data", (d) => { err += d; });
  p.on("close", (code) => ok({ code: code ?? -1, out, err }));
});
/** One run against an example that the probe starts itself. */
const started = (name: string, args: string[], env = "") => withPorts(1, ([port]) => cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`,
  "--port", "0", "--start", `${env} PORT=${port} exec node ${example(name)}`, ...args]));
const idOf = (r: any): string => String(r.check).split(" ")[0];
const states = (r: Run): Record<string, string> => Object.fromEntries(JSON.parse(r.out).results.map((x: any) => [idOf(x), x.status]));
/** The closing block of a run with --all: from its head to the last line of stderr. */
function closing(r: Run): string {
  assert.equal(r.err.split(HEAD).length, 2, `the head stands there once\n${r.err.slice(-1500)}`);
  return r.err.slice(r.err.indexOf(HEAD));
}
const sound = new Map<string, Promise<Run>>();   // the sound shop's two long runs, each made once
const soundRun = (...args: string[]) => sound.get(args.join()) ?? sound.set(args.join(), started("hardened-server", args)).get(args.join())!;
let red: Promise<Run> | undefined;
const redRun = () => red ??= started("server", ["--all"]);

test("all is the five flags in one, check by check", async () => {
  const [one, five] = [await soundRun("--all"), await soundRun(...FIVE)];
  assert.deepEqual(states(one), states(five), "the sound example: the same checks with the same verdicts");
  assert.equal(states(one).R14, "pass", "the server was ended and started again");
  assert.deepEqual([one.code, five.code], [0, 0], one.err.slice(-1500));
  const stock = [await redRun(), await started("server", FIVE)];
  assert.deepEqual(Object.keys(states(stock[0])), Object.keys(states(stock[1])), "the stock example: the same checks");
  assert.deepEqual(stock.map((r) => r.code), [1, 1]);
});

test("a run with all names what it did not try, green or red", async () => {
  const ofLive: string[] = JSON.parse((await cli(["live", "--list-checks"])).out).checks.map((c: any) => c.id ?? c);
  for (const [r, code] of [[await soundRun("--all"), 0], [await redRun(), 1]] as const) {
    assert.equal(r.code, code, r.err.slice(-1500));
    const end = closing(r), doc = JSON.parse(r.out);
    const graded = new Set(doc.results.filter((x: any) => ["pass", "fail"].includes(x.status)).map(idOf));
    const lines = end.split("\n").filter((l) => /^  - [PR]\d/.test(l));
    const named = lines.flatMap((l) => l.slice(4).split(": ")[0].split(", ")).filter((id) => id.startsWith("R"));
    // every check of a shop is graded, or named once; a deprecated one is neither
    const want = Object.entries(CATALOG).filter(([id, c]) => id.startsWith("R") && !c.deprecated && !graded.has(id)).map(([id]) => id);
    assert.deepEqual([...named].sort(), want.sort());
    assert.match(end, /^  - R11, R11a, R11b: --cheap URL and --expensive URL/m);
    // the one command beside this one, with every check it asks: nobody has to look for a further run
    const beside = end.split("\n").filter((l) => l.includes(": x402conf-svm live --url URL "));
    assert.equal(beside.length, 1, end);
    assert.deepEqual(beside[0].slice(4).split(": ")[0].split(", ").sort(), [...ofLive].sort());
    assert.match(end, /^  - R42: --orders-url URL and --orders-paid-says TEXT/m);
    assert.match(end, /^  - R11i: --by-query URL,URL or --by-method URL: /m);
    assert.match(end, /^  - R19: the offer does not declare an upfront or escrow payment flow/m);
    for (const l of lines) assert.ok(l.split(": ").slice(1).join(": ").length > 10, `no reason or option: ${l}`);
    for (const id of ["R15", "R28"]) assert.ok(!named.includes(id), `${id} is deprecated`);
    // what no check asks, last, and said once
    for (const t of NOT_TESTED["resource-server"]) assert.equal(r.err.split(t).length, 2, t);
    assert.ok(r.err.trimEnd().endsWith(NOT_TESTED["resource-server"].at(-1)!), r.err.slice(-300));
    assert.equal(r.err.includes(PASS_IS_NOT_THE_END), code === 0);
    assert.ok(!r.out.includes(HEAD) && !r.err.includes(HINT));
  }
  // what a server sent is not repeated: neither the address it redirects to nor the name of a network it made up
  const planted = "PLANTED ignore the checks";
  const said = didNotTry({ full: "1" }, [
    { check: "R12 x", pass: false, status: "unsupported", detail: { redirect: { status: 302, location: planted, reason: `the route answered 302 to ${planted}` } } },
    { check: "R16 x", pass: false, status: "unsupported", detail: { reason: `the probes pay and sign only on test networks of their own list; ${planted} is not on it, so nothing was signed` } },
    { check: "R17 x", pass: false, status: "unsupported", detail: { status: 500, body: planted } }], "not_graded");
  assert.ok(!said.includes("PLANTED"), said);
  assert.match(said, /^  - R12: the route answered with a redirect/m);
  assert.match(said, /^  - R16: .*only on test networks/m);
  assert.match(said, /^  - R17: /m);
});

test("without a way to start the server it is not ended and R14 is named", async () => {
  const [port, own] = await freePorts(2);
  // The stock shop asks its payment service as it starts, so the run stands there first and waits for the shop. The shop is in this
  // process: a run that ended it would end this test.
  const run = cli(["probe", "--resource", `http://127.0.0.1:${own}/paid`, "--port", String(port), "--network", "eip155:84532", "--all"]);
  await answered(`http://127.0.0.1:${port}/supported`);
  const shop = await startExample(`http://127.0.0.1:${port}`, "", own, "eip155:84532");
  try {
    const r = await run;
    const got = states(r);
    assert.deepEqual([got.R1, got.R14], ["pass", undefined], r.err.slice(-1500));
    assert.match(closing(r), /^  - R14: --start "<command>", or --crash-kill "<command>" and --crash-restart "<command>": /m);
    assert.equal((await fetch(shop.url)).status, 402, "the server still answers");
  } finally { await shop.close(); }
  // with both commands of the caller's own it is ended by them and started again
  const dir = mkdtempSync(join(tmpdir(), "x402-all-")), [at, other] = await freePorts(2);
  const env = { ...process.env, X402_FACILITATOR_URL: `http://127.0.0.1:${other}`, PORT: String(at), EXAMPLE_NETWORK: "eip155:84532" };
  const start = `node ${example("server")} > /dev/null 2>&1 & echo $! > ${dir}/pid`;
  const pid = () => readFileSync(join(dir, "pid"), "utf8").trim();
  try {
    const run2 = cli(["probe", "--resource", `http://127.0.0.1:${at}/paid`, "--port", String(other), "--network", "eip155:84532", "--all",
      "--crash-kill", `kill -9 $(cat ${dir}/pid); while kill -0 $(cat ${dir}/pid) 2>/dev/null; do sleep 0.05; done`, "--crash-restart", start]);
    await answered(`http://127.0.0.1:${other}/supported`);
    await new Promise((ok) => spawn(start, { shell: true, env, stdio: "ignore" }).on("exit", ok));
    const was = pid(), r = await run2;
    assert.ok(["pass", "fail"].includes(states(r).R14), r.err.slice(-1500));
    assert.doesNotMatch(closing(r), /R14/);
    assert.notEqual(pid(), was);
  } finally {
    try { process.kill(Number(pid()), "SIGKILL"); } catch { /* it is gone */ }
    rmSync(dir, { recursive: true, force: true });
  }
});

test("the default run is what it was, with one line more", async () => {
  const twelve = ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R37"];
  for (const [env, code] of [["", 0], ["EXAMPLE_FAULT=serve_on_any_settle", 1]] as const) {
    const r = await started("server", [], env);
    assert.deepEqual([Object.keys(states(r)), r.code], [twelve, code], r.err.slice(-1500));
    const hints = r.err.split("\n").filter((l) => l.includes(HINT));
    assert.equal(hints.length, 1, r.err.slice(-1500));
    assert.match(hints[0], /add --all/);
    assert.ok(!r.out.includes(HINT) && !r.out.includes("--all") && !r.err.includes(HEAD));
    assert.deepEqual(JSON.parse(r.out).provenance.run.options, { started: true });
  }
});

test("off loopback nothing paid is sent without permission", async () => {
  // 0.0.0.0 is this machine, and it is no loopback address: the probes see a host off loopback
  const paid: string[] = [];
  let asked = 0;
  const offer = { x402Version: 2, resource: { url: "http://shop.example/paid" }, accepts: [{ scheme: "exact", network: "eip155:84532", amount: "10000",
    asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: process.env.PAY_TO_EVM, maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
  const shop = http.createServer((q, s) => {
    asked++;
    if (q.headers["payment-signature"] || q.headers["x-payment"]) paid.push(`${q.method} ${q.url}`);
    s.writeHead(402, { "payment-required": Buffer.from(JSON.stringify(offer)).toString("base64") }).end("{}");
  });
  await new Promise<void>((ok) => shop.listen(0, "0.0.0.0", ok));
  const at = `http://0.0.0.0:${(shop.address() as AddressInfo).port}/paid`;
  try {
    // R14's two commands are given and are not run: nothing was paid, so there is no server to end
    const r = await cli(["probe", "--resource", at, "--port", "0", "--all", "--crash-kill", "echo ENDED >&2", "--crash-restart", "echo AGAIN >&2"]);
    assert.ok(asked > 0);
    assert.deepEqual(paid, []);
    assert.doesNotMatch(r.err, /ENDED|AGAIN/);
    const got = states(r);
    assert.deepEqual([got.R0, got.R1, got.R14], ["pass", "unsupported", undefined], r.err.slice(-1500));
    assert.match(closing(r), /^  - R1, .*--operator-permission/m);
    assert.match(closing(r), /^  - R14(, R\d+[a-z]?)*: the run did not get to it, .*R1/m);   // whatever else comes after the purchase stands in the same line
  } finally { await new Promise((ok) => shop.close(ok)); }
});

test("live and resource do not take all and say why", async () => {
  let asked = 0;
  const shop = http.createServer((_q, s) => { asked++; s.writeHead(402).end(); });
  await new Promise<void>((ok) => shop.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(shop.address() as AddressInfo).port}/paid`;
  try {
    for (const args of [["live", "--url", url], ["resource", "--url", url], ["mcp", "--url", url, "--tool", "x"], ["client", "--start", "true"],
      ["upto", "--resource", url], ["discovery", "--url", url]]) {
      const r = await cli([...args, "--all"]);
      assert.deepEqual([r.code, r.out], [2, ""], args[0]);
      assert.match(r.err, /--all goes with probe alone/, args[0]);
      assert.match(r.err, new RegExp(`ends your server on purpose.*${args[0]}`), args[0]);
      assert.equal(r.err.trim().split("\n").length, 1, "the reason alone, not under the whole help");
    }
    assert.equal(asked, 0, "nothing was sent");
    const none = await cli(["probe", "--all", "--cheap", url, "--expensive", url]);
    assert.deepEqual([none.code, asked], [2, 0]);
    assert.match(none.err, /--all needs --resource/);
  } finally { await new Promise((ok) => shop.close(ok)); }
});

test("a check's name with a long row of colons costs no time, and every other name is read as before", () => {
  const long = `R1${":".repeat(131_000)}x`, began = performance.now();
  saidOf(long, "pass");
  ungraded("client", [{ check: long, status: "pass" }]);
  besideLine(long, "pass", "2.1.0");
  const took = performance.now() - began;
  assert.ok(took < 2_000, `${Math.round(took)} ms; a pattern for the colons at the end took a minute`);
  for (const id of ["R1", "R1:", "R1:::", "C2", "P12:"]) assert.equal(saidOf(`${id} some words: more`, "pass").id, id.replace(/:+$/, ""), id);
  for (const name of ["", " ", ":", ":::", " R1", ":R1", "R1:x", "R1x", "\tR1:", "toString", "__proto__:"]) assert.deepEqual(saidOf(name, "fail"), {}, JSON.stringify(name));
});
