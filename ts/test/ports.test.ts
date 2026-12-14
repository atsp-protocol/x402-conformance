// The port helpers behind the CLI tests: fresh distinct ports, and a run that is repeated on new ports only when the
// CLI says a port was taken (#67).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";
import { join } from "node:path";
import { test } from "node:test";
import { claimWindow, freePorts, PORT_BASE, PORT_LOCKS, PORT_TAKEN, PORT_WINDOW, PORT_WINDOWS, withPorts, type CliResult } from "./ports.js";

const taken: CliResult = { code: 2, out: "", err: "x402conf-svm: port 5 on 127.0.0.1 is already in use; pick another with --port" };

test("freePorts hands out n distinct ports from this process's window, below every ephemeral range", async () => {
  const ports = await freePorts(4);
  assert.equal(new Set(ports).size, 4, String(ports));
  const first = PORT_BASE + claimWindow() * PORT_WINDOW;
  for (const p of ports) assert.ok(p >= first && p < first + PORT_WINDOW, `${p} is outside ${first} to ${first + PORT_WINDOW - 1}`);
  assert.ok(PORT_BASE > 1024 && PORT_BASE + PORT_WINDOWS * PORT_WINDOW <= 32768, "the windows must end below Linux's first ephemeral port");
});

test("a port the OS numbers itself is never one freePorts can hand out", async () => {
  // The race this replaces: another test's listen(0) got the number a subprocess was about to bind.
  for (let i = 0; i < 20; i++) {
    const s = net.createServer();
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    const p = (s.address() as net.AddressInfo).port;
    await new Promise<void>((ok) => s.close(() => ok()));
    assert.ok(p < PORT_BASE || p >= PORT_BASE + PORT_WINDOWS * PORT_WINDOW, `the OS handed out ${p}, inside the test windows`);
  }
});

test("freePorts passes over a port that something holds, and says so when the window cannot give n", async () => {
  const [held] = await freePorts(1);
  const s = net.createServer();
  await new Promise<void>((ok) => s.listen(held, "127.0.0.1", ok));
  try {
    const rest = await freePorts(PORT_WINDOW - 1);
    assert.equal(new Set(rest).size, PORT_WINDOW - 1);
    assert.ok(!rest.includes(held), `${held} is bound and was handed out again`);
    await assert.rejects(freePorts(PORT_WINDOW), /fewer than 40 free ports in this process's window/);
  } finally { await new Promise<void>((ok) => s.close(() => ok())); }
});

test("two test processes never claim the same window, and a window is released when its process exits", async () => {
  const mine = claimWindow();
  const child = spawn(process.execPath, ["--input-type=module", "-e",
    `import { claimWindow } from ${JSON.stringify(new URL("./ports.js", import.meta.url).href)}; console.log(claimWindow()); process.stdin.resume();`],
    { stdio: ["pipe", "pipe", "inherit"] });
  const theirs = Number(await new Promise<string>((ok, no) => { child.stdout.once("data", (d) => ok(String(d))); child.once("error", no); }));
  assert.ok(Number.isInteger(theirs) && theirs >= 0 && theirs < PORT_WINDOWS, String(theirs));
  assert.notEqual(theirs, mine);
  assert.ok(existsSync(join(PORT_LOCKS, `${theirs}.lock`)), "the other process holds no lock for its window");
  child.stdin.end();
  await new Promise<void>((ok) => child.once("exit", () => ok()));
  assert.ok(!existsSync(join(PORT_LOCKS, `${theirs}.lock`)), "the lock outlived its process");
  assert.ok(existsSync(join(PORT_LOCKS, `${mine}.lock`)));
});

test("the port-taken pattern matches the CLI's three messages and not a usage error", () => {
  assert.ok(PORT_TAKEN.test(taken.err));
  assert.ok(PORT_TAKEN.test("something is already answering at http://127.0.0.1:5/paid before --start ran"));
  assert.ok(PORT_TAKEN.test("Error: listen EADDRINUSE: address already in use 127.0.0.1:5"));
  assert.ok(!PORT_TAKEN.test("x402conf-svm: --port must be a number"));
});

test("withPorts runs again on fresh ports after a port-taken exit and returns the first other result", async () => {
  const seen: number[][] = [];
  const r = await withPorts(2, async (ports) => {
    seen.push(ports);
    return seen.length === 1 ? taken : { code: 1, out: "R14 FAIL", err: "" };
  });
  assert.equal(seen.length, 2);
  assert.equal(seen[0].length, 2);
  assert.notDeepEqual(seen[0], seen[1]);
  assert.equal(r.code, 1);
  assert.equal(r.out, "R14 FAIL");
});

test("withPorts never runs a pass, a real failure or a usage error again", async () => {
  for (const first of [{ code: 0, out: "pass", err: "" }, { code: 1, out: "FAIL R2", err: "" },
    { code: 2, out: "", err: "x402conf-svm: --port must be a number" }]) {
    let calls = 0;
    const r = await withPorts(1, async () => { calls++; return first; });
    assert.equal(calls, 1, JSON.stringify(first));
    assert.deepEqual(r, first);
  }
});

test("withPorts gives up after three attempts and says the ports were taken", async () => {
  let calls = 0;
  const r = await withPorts(1, async () => { calls++; return taken; });
  assert.equal(calls, 3);
  assert.equal(r.code, 2);
  assert.match(r.err, /already in use/);
  assert.match(r.err, /taken on all 3 attempts/);
});
