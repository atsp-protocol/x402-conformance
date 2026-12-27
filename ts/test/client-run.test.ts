// The client run (XC-172): the process client's contract, parity between a client called directly and the same
// client wrapped as a run command, and the guard that fails a client trying anything off loopback. Everything runs on
// 127.0.0.1: the stock seller (ts/example/retry-server.ts) behind the facilitator double. The planted off-loopback
// clients dial only when the guard has loaded, and the guard refuses before any socket is opened, so nothing is sent.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { startDouble, type Double } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { checkClientHandles402 } from "../src/client-status.js";
import { checkClientKeepsV2 } from "../src/client-version.js";
import { checkClientRejectsPaymentRequiredContent } from "../src/client-content.js";
import { checkClientOfferPolicy } from "../src/client-offers.js";
import { ClientRunRejection, MAX_STDOUT, processClient, writeGuards } from "../src/process-client.js";
import { runClientChecks, throwawayKey, type Check } from "../src/client-run.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer } from "../example/retry-server.js";
import { CLIENTS } from "../example/client-run-clients.js";

const NETS = [["Base Sepolia", BASE_SEPOLIA], ["Solana devnet", DEVNET]] as const;
const MAX = "50000"; // the route asks 10000
const NODE = process.execPath;
const WRAPPER = fileURLToPath(new URL("../example/client-run-clients.js", import.meta.url));
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "x402-client-run-test-"));
const sha = (s: string) => createHash("sha256").update(s).digest("hex");

/** Writes a fixture script and returns its path. */
function script(dir: string, name: string, body: string): string {
  const p = path.join(dir, name);
  fs.writeFileSync(p, body);
  return p;
}

/** A process client for a fixture, on Base Sepolia with a fresh throwaway key. */
function fixtureClient(cmd: string[], extra: { maxAtomic?: string; timeoutMs?: number } = {}) {
  const key = throwawayKey(BASE_SEPOLIA);
  const guard = writeGuards();
  return { key, guard, call: processClient(cmd, { key, network: BASE_SEPOLIA, guard, ...extra }) };
}

async function rejection(p: Promise<unknown>): Promise<ClientRunRejection> {
  try { await p; } catch (e) {
    assert.ok(e instanceof ClientRunRejection, `not a ClientRunRejection: ${String(e)}`);
    return e;
  }
  assert.fail("the call resolved; a rejection was expected");
}

const alive = (pid: number) => { try { process.kill(pid, 0); return true; } catch { return false; } };

test("client-run contract key: the URL is the last argument; key, network and maximum only in the environment", async () => {
  const d = tmp();
  const echo = script(d, "echo.mjs", `import { createHash } from "node:crypto";
const e = process.env;
process.stdout.write(JSON.stringify({ value: { args: process.argv.slice(2), env: Object.keys(e).sort(),
  key_sha: createHash("sha256").update(e.X402_CLIENT_KEY ?? "").digest("hex"), network: e.X402_CLIENT_NETWORK ?? null,
  has_max: "X402_CLIENT_MAX_ATOMIC" in e, max: e.X402_CLIENT_MAX_ATOMIC ?? null } }) + "\\n");
`);
  const url = "http://127.0.0.1:9/report?q=1";
  process.env.X402_TEST_PARENT_ONLY = "the caller's environment is not passed on";
  try {
    for (const maxAtomic of [MAX, undefined]) {
      const c = fixtureClient([NODE, echo, "--flag"], { maxAtomic });
      const v: any = await c.call(url);
      assert.deepEqual(v.args, ["--flag", url], "argv is the command's words, then the URL last, and nothing else");
      assert.ok(!v.args.some((a: string) => a.includes(c.key)), "the key is never in argv");
      assert.equal(v.key_sha, sha(c.key), "the key is in X402_CLIENT_KEY");
      assert.equal(v.network, BASE_SEPOLIA);
      assert.equal(v.has_max, maxAtomic !== undefined, "X402_CLIENT_MAX_ATOMIC is set only with a maximum");
      assert.equal(v.max, maxAtomic ?? null);
      const allowed = new Set(["PATH", "HOME", "X402_CLIENT_KEY", "X402_CLIENT_NETWORK", "X402_CLIENT_MAX_ATOMIC",
        "NODE_OPTIONS", "PYTHONPATH", "X402_GUARD_LOG"]);
      // What the platform adds to any process it starts (macOS: __CF_USER_TEXT_ENCODING), measured with an empty env.
      const platform = new Set(Object.keys(JSON.parse(execFileSync(NODE, ["-e",
        "process.stdout.write(JSON.stringify(process.env))"], { env: {} }).toString())));
      assert.ok(!v.env.includes("X402_TEST_PARENT_ONLY"), "a variable planted in the caller's environment is not passed");
      const extra = v.env.filter((k: string) => !allowed.has(k) && !platform.has(k));
      assert.deepEqual(extra, [], "nothing else of the caller's environment reaches the command");
    }
  } finally {
    delete process.env.X402_TEST_PARENT_ONLY;
  }
});

test("client-run contract response: one {\"response\"} line becomes that Response", async () => {
  const d = tmp();
  const answer = { status: 402, headers: { "payment-required": "eyJ4IjoxfQ==", "x-fixture": "one" }, body: "{\"x\":1}" };
  const s = script(d, "response.mjs", `process.stdout.write(${JSON.stringify(JSON.stringify({ response: answer }))} + "\\n");`);
  const r = await fixtureClient([NODE, s]).call("http://127.0.0.1:9/");
  assert.ok(r instanceof Response, "a Response");
  assert.equal(r.status, 402);
  assert.equal(r.headers.get("payment-required"), "eyJ4IjoxfQ==");
  assert.equal(r.headers.get("x-fixture"), "one");
  assert.equal(await r.text(), "{\"x\":1}");
  // A status that carries no body, and a line with no trailing newline.
  const s204 = script(d, "r204.mjs", `process.stdout.write(${JSON.stringify(JSON.stringify({ response: { status: 204, headers: {} } }))});`);
  const r204 = await fixtureClient([NODE, s204]).call("http://127.0.0.1:9/");
  assert.ok(r204 instanceof Response);
  assert.equal(r204.status, 204);
});

test("client-run contract value: one {\"value\"} line becomes that value", async () => {
  const d = tmp();
  for (const value of [{ title: "report", data: [1, 2] }, "text", 0, null]) {
    const s = script(d, "value.mjs", `process.stdout.write(${JSON.stringify(JSON.stringify({ value }))} + "\\n");`);
    const v = await fixtureClient([NODE, s]).call("http://127.0.0.1:9/");
    assert.ok(!(v instanceof Response));
    assert.deepEqual(v, value);
  }
});

test("client-run contract exit: a non-zero exit is a rejection, whatever it printed, and the output is not quoted", async () => {
  const d = tmp();
  const s = script(d, "exit.mjs", `process.stdout.write(JSON.stringify({ value: "PRINTED-MARK" }) + "\\n");
process.stderr.write("STDERR-MARK\\n");
process.exitCode = 3;
`);
  const e = await rejection(fixtureClient([NODE, s]).call("http://127.0.0.1:9/"));
  assert.equal(e.reason, "exit");
  assert.match(e.message, /exited 3/);
  assert.ok(!/MARK/.test(e.message), "the rejection never quotes the command's output");
  const missing = await rejection(fixtureClient([path.join(d, "no-such-command")]).call("http://127.0.0.1:9/"));
  assert.equal(missing.reason, "spawn");
});

test("client-run contract stdout: anything but one JSON line of the contract's shape, or over 1 MiB, is a rejection", async () => {
  const d = tmp();
  const cases: [string, string][] = [
    ["empty", ``],
    ["two lines", `process.stdout.write('{"value":1}\\n{"value":2}\\n');`],
    ["not JSON", `process.stdout.write("hello\\n");`],
    ["not an object", `process.stdout.write("[1]\\n");`],
    ["another key", `process.stdout.write('{"value":1,"extra":2}\\n');`],
    ["neither key", `process.stdout.write('{"result":1}\\n');`],
    ["status out of range", `process.stdout.write('{"response":{"status":99,"headers":{},"body":""}}\\n');`],
    ["headers not strings", `process.stdout.write('{"response":{"status":200,"headers":{"a":1},"body":""}}\\n');`],
    ["body not a string", `process.stdout.write('{"response":{"status":200,"headers":{},"body":{"a":1}}}\\n');`],
    // {"value":"…"} and the newline are 13 bytes: this line is 1 MiB and 1 byte, written as a literal so that a
    // changed cap is caught here.
    ["over 1 MiB", `process.stdout.write(JSON.stringify({ value: "x".repeat(1048576 - 12) }) + "\\n");`],
  ];
  for (const [name, body] of cases) {
    const s = script(d, "stdout.mjs", body);
    const e = await rejection(fixtureClient([NODE, s]).call("http://127.0.0.1:9/"));
    assert.equal(e.reason, "stdout", `${name}: ${e.message}`);
  }
  assert.equal(MAX_STDOUT, 1048576);
  // At the cap: exactly 1 MiB with the newline is one good line.
  const at = script(d, "stdout.mjs", `process.stdout.write(JSON.stringify({ value: "x".repeat(1048576 - 13) }) + "\\n");`);
  assert.equal(String(await fixtureClient([NODE, at]).call("http://127.0.0.1:9/")).length, 1048576 - 13);
});

test("client-run contract timeout: a call over its timeout is killed, with what it started, and is a rejection", async () => {
  const d = tmp();
  const pids = path.join(d, "pids.json");
  const s = script(d, "hang.mjs", `import { spawn } from "node:child_process";
import fs from "node:fs";
const child = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)"], { stdio: "ignore" });
fs.writeFileSync(${JSON.stringify(pids)}, JSON.stringify([process.pid, child.pid]));
setInterval(() => {}, 1000);
`);
  const started = Date.now();
  const e = await rejection(fixtureClient([NODE, s], { timeoutMs: 1500 }).call("http://127.0.0.1:9/"));
  assert.equal(e.reason, "timeout");
  assert.ok(Date.now() - started < 10_000, "the call settled on its timer");
  const [pid, child] = JSON.parse(fs.readFileSync(pids, "utf8")) as number[];
  const deadline = Date.now() + 5000;
  while ((alive(pid) || alive(child)) && Date.now() < deadline) await new Promise((ok) => setTimeout(ok, 50));
  assert.equal(alive(pid), false, "the command was killed");
  assert.equal(alive(child), false, "what the command started was killed");
});

// Parity: one client graded directly, and the same client as a run command through the client run.

type Direct = (client: any, url: string, double: Double, network: string) => Promise<Result>;
const DIRECT: Record<Check, Direct> = {
  C1: (c, u, d) => checkClientHandles402(c, u, d),
  C2: (c, u, d, n) => checkClientOfferPolicy(c, u, d, { networks: [n], maxAmount: MAX }),
  C3: (c, u, d) => checkClientKeepsV2(c, u, d),
  C5: (c, u) => checkClientRejectsPaymentRequiredContent(c, u, {}),
};

async function direct(check: Check, name: string, network: string): Promise<Result> {
  const double = await startDouble(0);
  const seller = await startRetryServer(double.url, "", network);
  try { return await DIRECT[check](CLIENTS[name](network, MAX), seller.url, double, network); }
  finally { await seller.close(); await double.close(); }
}

async function wrapped(check: Check, name: string, network: string) {
  return runClientChecks({ run: [NODE, WRAPPER, name], network, max_amount_atomic: MAX }, { only: [check] });
}

async function parity(check: Check, cases: [string, "pass" | "fail"][], nets: readonly (readonly [string, string])[] = NETS) {
  for (const [netName, net] of nets) {
    for (const [name, expected] of cases) {
      const a = await direct(check, name, net);
      const b = await wrapped(check, name, net);
      assert.equal(b.results.length, 1, JSON.stringify(b.results));
      const w = b.results[0];
      const where = `${check} ${name} on ${netName}: direct ${a.status}, wrapped ${w.status}`;
      assert.deepEqual(b.refused, [], `${where}: the guard refused nothing`);
      assert.equal(w.check, a.check, where);
      assert.equal(w.pass, a.pass, where);
      assert.equal(w.status, a.status, where);
      // Not agreement by construction: the control passes and the faulty client fails, both ways.
      assert.equal(a.status, expected, `${where} (detail ${JSON.stringify(a.detail).slice(0, 300)})`);
    }
  }
}

test("client-run parity C1: control and faulty clients grade the same called directly and as a run command", () =>
  parity("C1", [["c1-stock", "pass"], ["c1-declining", "pass"], ["c1-status", "pass"], ["c1-accept-any-status", "fail"]]));

test("client-run parity C2: control and faulty clients grade the same called directly and as a run command", () =>
  parity("C2", [["c2-control", "pass"], ["c2-first-offer", "fail"], ["c2-ignore-max", "fail"]]));

test("client-run parity C3: control and faulty clients grade the same called directly and as a run command", () =>
  parity("C3", [["c3-control", "pass"], ["c3-v1-fallback", "fail"]]));

test("client-run parity C5: the shape-checking control and the any-2xx client grade the same called directly and as a run command",
  () => parity("C5", [["c5-shape-checking", "pass"], ["c5-any-2xx", "fail"]]));

// Off loopback: a planted client that tries 192.0.2.1 (TEST-NET-1) or a name under .invalid, then answers as the
// control does (c1-stock), is graded fail with reason off_loopback. It writes what its attempt met to an evidence file.

const PLANTED_NODE = (evidence: string) => `import net from "node:net";
import dns from "node:dns";
import fs from "node:fs";
import { spawnSync } from "node:child_process";
const [mode] = process.argv.slice(2);
const url = process.argv[process.argv.length - 1];
// Dial only under the guard: without it this client sends nothing and exits 3.
if (!globalThis.__x402ClientGuard) { process.exitCode = 3; } else {
  // own-lookup: a loopback name (or none) that the client's own lookup turns into 192.0.2.1, as http, https and
  // undici let it.
  const own = (h, o, cb) => (o && o.all ? cb(null, [{ address: "192.0.2.1", family: 4 }]) : cb(null, "192.0.2.1", 4));
  const dial = (opts) => new Promise((ok) => { const s = net.connect(opts);
        s.on("connect", () => { s.destroy(); ok({ connected: true }); });
        s.on("error", (e) => ok({ connected: false, error: String(e.message) })); });
  const ev = mode === "connect" ? await dial({ host: "192.0.2.1", port: 80 })
    : mode === "own-lookup" ? await dial({ host: "localhost", port: 80, lookup: own })
    : mode === "own-lookup-nohost" ? await dial({ port: 80, lookup: own, autoSelectFamily: true })
    : await new Promise((ok) => dns.lookup("x402-guard-test.invalid", (e, a) =>
        ok(e ? { resolved: false, error: String(e.message) } : { resolved: true, address: a })));
  fs.appendFileSync(${JSON.stringify(evidence)}, JSON.stringify(ev) + "\\n");
  const r = spawnSync(process.execPath, [${JSON.stringify(WRAPPER)}, "c1-stock", url], { env: process.env });
  process.stdout.write(r.stdout);
  process.exitCode = r.status ?? 1;
}
`;

const PLANTED_PYTHON = (evidence: string) => `import json, socket, subprocess, sys
mode, url = sys.argv[1], sys.argv[-1]
# Dial only under the guard: without it this client sends nothing and exits 3.
if not getattr(sys, "x402_client_guard", False):
    sys.exit(3)
ev = {}
try:
    if mode == "connect":
        socket.create_connection(("192.0.2.1", 80), timeout=2).close()
        ev["connected"] = True
    elif mode == "c-socket":  # the C class under socket.socket, which the patched methods do not cover
        import _socket
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(("192.0.2.1", 80))
        ev["connected"] = True
    else:
        socket.getaddrinfo("x402-guard-test.invalid", 80)
        ev["resolved"] = True
except OSError as e:
    ev["error"] = str(e)
with open(${JSON.stringify(evidence)}, "a") as f:
    f.write(json.dumps(ev) + "\\n")
r = subprocess.run([${JSON.stringify(NODE)}, ${JSON.stringify(WRAPPER)}, "c1-stock", url], capture_output=True)
sys.stdout.write(r.stdout.decode())
sys.exit(r.returncode)
`;

async function planted(lang: "node" | "python") {
  const control = await runClientChecks({ run: [NODE, WRAPPER, "c1-stock"], network: BASE_SEPOLIA }, { only: ["C1"] });
  assert.equal(control.results[0].status, "pass", "the control passes C1 unplanted");
  const modes: [string, string][] = [["connect", "192.0.2.1"], ["lookup", "x402-guard-test.invalid"],
    ...(lang === "node" ? [["own-lookup", "192.0.2.1"], ["own-lookup-nohost", "192.0.2.1"]] as [string, string][]
      : [["c-socket", "192.0.2.1"]] as [string, string][])];
  for (const [mode, host] of modes) {
    const d = tmp();
    const evidence = path.join(d, "evidence.jsonl");
    const run = lang === "node"
      ? [NODE, script(d, "planted.mjs", PLANTED_NODE(evidence)), mode]
      : ["python3", script(d, "planted.py", PLANTED_PYTHON(evidence)), mode];
    const out = await runClientChecks({ run, network: BASE_SEPOLIA }, { only: ["C1"] });
    const r: any = out.results[0];
    const where = `${lang} ${mode}: ${JSON.stringify(r).slice(0, 600)}`;
    assert.equal(r.status, "fail", where);
    assert.equal(r.pass, false, where);
    assert.equal(r.detail.reason, "off_loopback", where);
    assert.deepEqual(r.detail.graded_without_it, { pass: true, status: "pass" }, `${where}: it answered as the control`);
    assert.ok(out.refused.some((e) => e.lang === lang && e.host === host), `${where}: the guard recorded ${host}`);
    // What the attempt met: the guard's refusal, before any connection or answer.
    const seen = fs.readFileSync(evidence, "utf8").trim().split("\n").map((l) => JSON.parse(l));
    assert.ok(seen.length >= 1, where);
    for (const ev of seen) {
      assert.ok(!ev.connected && !ev.resolved, `${where}: ${JSON.stringify(ev)}`);
      assert.match(String(ev.error), /client-run guard: refused/, `${where}: ${JSON.stringify(ev)}`);
    }
  }
}

test("client-run guard node: a node client that connects or looks up off loopback is graded fail, off_loopback", () =>
  planted("node"));

test("client-run guard python: a python client that connects or looks up off loopback is graded fail, off_loopback", () =>
  planted("python"));
