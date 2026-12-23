// C4 (XC-416): what the check may touch. It ends the group it started and nothing else, it keeps its folder to itself and removes it,
// also when it is stopped half way, and nothing of it leaves loopback or reads a key.
import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkClientResumes } from "../src/client-resume.js";
import { startGroup } from "../src/process-group.js";
import { readGuardLog, writeGuards } from "../src/process-client.js";

const file = (rel: string) => fileURLToPath(new URL(rel, import.meta.url));
const CLIENT = file("./resume-client.js"), NODE = process.execPath;
const alive = (pid: number) => { try { process.kill(pid, 0); return true; } catch { return false; } };
const until = async (what: () => boolean, ms = 10_000) => {
  for (const t0 = Date.now(); Date.now() - t0 < ms;) { if (what()) return true; await new Promise((ok) => setTimeout(ok, 50)); }
  return what();
};
const scratch = () => fs.mkdtempSync(path.join(os.tmpdir(), "x402-c4-test-"));
const WAIT = "setInterval(()=>{},1000)";

test("only the process group that the check started is killed", async () => {
  const dir = scratch();
  // a stranger that looks just like the helper below: the same program, the same text
  const stranger: ChildProcess = spawn(NODE, ["-e", WAIT], { stdio: "ignore" });
  try {
    // the command leaves a helper behind, in its own group; its number goes into a file
    const from = Date.now();
    const r = await checkClientResumes(`"${NODE}" -e '${WAIT}' & echo $! >> "${dir}/helpers"; "${NODE}" "${CLIENT}" saved-id`);
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.ok(Date.now() - from < 25_000, "a helper in the background doesn't hold a run open until its time limit");
    const helpers = fs.readFileSync(`${dir}/helpers`, "utf8").trim().split("\n").map(Number);
    assert.equal(helpers.length, 3, "one for each of the three runs");
    assert.ok(await until(() => helpers.every((p) => !alive(p))), "what the command started is ended with it");
    assert.ok(alive(stranger.pid!), "a process that the check did not start goes on");
    // stopped half way: the group goes too, and so does the folder
    const cli = spawn(NODE, [file("../src/cli.js"), "client", "--start", `echo $$ "$X402_STATE_DIR" > "${dir}/now"; "${NODE}" -e '${WAIT}'`], { stdio: "ignore" });
    assert.ok(await until(() => fs.existsSync(`${dir}/now`) && fs.readFileSync(`${dir}/now`, "utf8").trim() !== ""));
    const [leader, state] = fs.readFileSync(`${dir}/now`, "utf8").trim().split(" ");
    assert.ok(alive(Number(leader)) && fs.existsSync(state));
    cli.kill("SIGTERM");
    assert.equal(await new Promise((ok) => cli.on("exit", (_c, s) => ok(s))), "SIGTERM", "it ends as it was told to");
    assert.ok(await until(() => !alive(Number(leader))), "the group doesn't outlive the program");
    assert.ok(!fs.existsSync(state), "nor does the folder");
    assert.ok(alive(stranger.pid!));
  } finally { stranger.kill("SIGKILL"); fs.rmSync(dir, { recursive: true, force: true }); }
});

test("the state folder is made for the run and removed after it", async () => {
  const dir = scratch();
  try {
    const note = `echo "$X402_JOB $X402_STATE_DIR $(ls "$X402_STATE_DIR" | wc -l) $(ls -ld "$X402_STATE_DIR" | cut -c1-10)" >> "${dir}/seen"; `;
    const r = await checkClientResumes(`${note}"${NODE}" "${CLIENT}" saved-id`);
    assert.equal(r.status, "pass", JSON.stringify(r));
    const seen = fs.readFileSync(`${dir}/seen`, "utf8").trim().split("\n").map((l) => l.trim().split(/\s+/));
    assert.deepEqual(seen.map((s) => [s[0].slice(0, 5), s[2]]), [["job-1", "0"], ["job-1", "1"], ["job-2", "0"]], "the second run finds what the first one kept");
    assert.deepEqual(seen[0].slice(0, 2), seen[1].slice(0, 2), "the restart keeps the name and the folder");
    assert.notEqual(seen[2][1], seen[0][1], "another order has a folder of its own");
    for (const s of seen) {
      assert.equal(s[3], "drwx------", "nobody else reads it");
      assert.ok(path.basename(s[1]).startsWith("x402-client-state-") && !fs.existsSync(s[1]), `${s[1]} is gone`);
    }
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test("nothing is sent off loopback and no key file is read", async () => {
  const guard = writeGuards(), home = scratch(), watch = path.join(home, "watch.cjs"), log = path.join(home, "opened");
  const secret = "0x" + "ab12cd34".repeat(8);
  try {
    for (const f of [".config/solana/id.json", ".x402/key", "wallet.json"]) {
      fs.mkdirSync(path.dirname(path.join(home, f)), { recursive: true });
      fs.writeFileSync(path.join(home, f), secret);
    }
    // every file that a program of this run opens is written down
    fs.writeFileSync(watch, `const fs=require("fs"),real=fs.openSync,add=fs.appendFileSync;let busy=false;
      const saw=(p)=>{if(busy)return;busy=true;try{add(${JSON.stringify(log)},String(p)+"\\n")}finally{busy=false}};
      for(const n of ["openSync","readFileSync","open","readFile","createReadStream"]){const f=fs[n];fs[n]=function(p){saw(p);return f.apply(this,arguments)}}
      const pr=fs.promises;for(const n of ["open","readFile"]){const f=pr[n];pr[n]=function(p){saw(p);return f.apply(this,arguments)}}`);
    const run = (start: string) => new Promise<{ code: number | null; out: string }>((ok) => {
      const c = spawn(NODE, [file("../src/cli.js"), "client", "--start", start], { stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, HOME: home, MY_WALLET_KEY: secret, NODE_OPTIONS: `--require ${guard.node} --require ${watch}`, X402_GUARD_LOG: guard.log } });
      let out = "";
      c.stdout.on("data", (d) => { out += d; });
      c.stderr.on("data", (d) => { out += d; });
      c.on("close", (code) => ok({ code, out }));
    });
    const r = await run(`"${NODE}" "${file("./command-client.js")}"`);
    assert.equal(r.code, 0, r.out.slice(0, 2000));
    assert.match(r.out, /recovered: the second run got the answer/);
    assert.deepEqual(readGuardLog(guard), [], "nothing reached for a host that is not loopback");
    assert.ok(!r.out.includes(secret.slice(2, 12)), "a key of the caller's is not repeated");
    const opened = () => (fs.existsSync(log) ? fs.readFileSync(log, "utf8").split("\n") : []).filter((p) => p.startsWith(home) && p !== watch);
    assert.deepEqual(opened(), [], "nothing in the caller's home is read");
    // both guards see what they are there to see
    await run(`"${NODE}" -e "require('fs').readFileSync(process.env.HOME+'/.x402/key');fetch('http://192.0.2.1/').catch(()=>{}).then(()=>process.exit(1))"`);
    assert.ok(readGuardLog(guard).some((e) => e.host === "192.0.2.1"));
    assert.ok(opened().some((p) => p.endsWith(".x402/key")));
  } finally { fs.rmSync(home, { recursive: true, force: true }); }
});

test("once the command has ended, its number is not signalled again: it may belong to another program by then", async () => {
  const real = process.kill, sent: number[] = [];
  process.kill = ((pid: number, signal?: NodeJS.Signals | number) => { sent.push(pid); return real.call(process, pid, signal); }) as typeof process.kill;
  try {
    const g = startGroup("exit 0", process.env, "ignore");
    await new Promise((ok) => g.child.on("exit", ok));
    assert.deepEqual(sent, [-g.child.pid!], "the rest of the group is ended with its leader, once");
    g.end();
    g.end();
    assert.deepEqual(sent, [-g.child.pid!], "and nothing is sent to that number after it");
  } finally { process.kill = real; }
});

test("a client that keeps its record in a place of its own is judged the same the second time the check is run", async () => {
  const dir = scratch(), own = `mkdir -p "${dir}/$X402_JOB"; X402_STATE_DIR="${dir}/$X402_JOB" "${NODE}" "${CLIENT}" refuses`;
  try {
    for (const time of ["first", "second"]) {
      const r = await checkClientResumes(own);
      assert.equal(r.status, "pass", `the ${time} time: ${JSON.stringify(r)}`);
      assert.match(String((r.detail as any).outcome), /^refused: /);
    }
    assert.equal(fs.readdirSync(dir).length, 4, "two jobs in each run, and no name twice");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
