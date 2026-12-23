// XC-397: the verifier against good bundles and against bundles spoiled in one way each.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { NOT_SHOWN, gradeAnswer, main, shown, verifyBundle } from "../verify-bundle.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const VERIFIER = path.join(here, "..", "verify-bundle.mjs");
const bundle = (name) => path.join(here, "..", "fixtures", name);
const ask = (folder) => { const lines = []; const code = main([folder], (l) => lines.push(l)); return { code, said: lines.join("\n") }; };
const fails = (name) => { const r = verifyBundle(bundle(name)); assert.equal(r.verified, false, name); assert.equal(ask(bundle(name)).code, 1); return r.problems.join("\n"); };
const temp = (t) => { const d = mkdtempSync(path.join(tmpdir(), "bundle-")); t.after(() => rmSync(d, { recursive: true, force: true })); return d; };

test("an untouched bundle passes and every part is named", () => {
  for (const name of ["good-v2", "good-v1", "good-with-failed-checks", "good-not-a-paid-route", "good-two-addresses", "good-from-typescript"]) {
    const { code, said } = ask(bundle(name));
    assert.equal(code, 0, `${name}: ${said}`);
    assert.match(said, /^verified: the report, the log and the hashes fit together$/m);
  }
  assert.deepEqual(verifyBundle(bundle("good-v2")).again.sort(), ["P1", "P2", "P3", "P4", "P5", "P6", "P7"].map((p) => `${p} pass`));
  assert.deepEqual(verifyBundle(bundle("good-with-failed-checks")).again.filter((x) => x.endsWith("fail")).sort(), ["P4 fail", "P5 fail", "P6 fail"]);
  assert.deepEqual(verifyBundle(bundle("good-not-a-paid-route")).again, ["P1 not_applicable"]);
});

test("a report changed after the run fails and the member is named", () => {
  assert.match(fails("bad-report-changed"), /^run\.json: it was changed after SHA256SUMS was written$/);
  assert.match(fails("bad-other-target"), /^target: the evidence names another address than the run$/);
  assert.match(fails("bad-evidence-member-gone"), /^evidence: it has no run_as$/);
  assert.match(fails("bad-file-beside-it"), /^notes\.txt: /);
  assert.match(fails("bad-file-named-like-a-member"), /^constructor: it lies in the folder and is no part of the bundle$/);
});

test("a raw log changed after the run fails", () => {
  assert.match(fails("bad-log-changed"), /run\.jsonl: it was changed after SHA256SUMS was written/);
  assert.match(fails("bad-log-changed-and-hashed-again"), /^log_sha256: not the hash of this log$/);
});

test("a grade the raw answer does not bear out fails and the check is named", () => {
  assert.match(fails("bad-grade-lifted"), /^P4: the report says pass, the raw answer says fail$/);
  assert.match(fails("bad-check-left-out"), /^P5: the raw answer says fail, and the report leaves the check out$/);
  assert.match(fails("bad-no-request-in-the-log"), /^the log holds no unpaid request to the run's own address$/);
});

test("a check it cannot grade again is listed as not graded again and never as passed", () => {
  const { said } = ask(bundle("good-v2")), r = verifyBundle(bundle("good-v2"));
  assert.deepEqual([...r.notAgain].sort(), ["P11", "P12", "P15"]);
  assert.match(said, /^not graded again: .*P12/m);
  assert.ok(!r.again.some((x) => /^P1[125] /.test(x)));
  // an amount the releases read in two ways, a network without a scheme document, two headers of one name: open, not passed
  const offer = { scheme: "exact", network: "eip155:84532", amount: "010", asset: "a", payTo: "b", maxTimeoutSeconds: 1, extra: { name: "n", version: "1" } };
  const answer = (o, copies = 1) => ({ status: 402, body: "{}", body_bytes_read: 2, headers: Array(copies).fill(["Payment-Required",
    Buffer.from(JSON.stringify({ x402Version: 2, resource: { url: "u" }, accepts: [o] })).toString("base64")]) });
  assert.equal(gradeAnswer(answer(offer)).P4, "open");
  assert.equal(gradeAnswer(answer({ ...offer, network: "stellar:testnet", amount: "1.5" })).P4, "open");
  assert.equal(gradeAnswer(answer({ ...offer, amount: "10" })).P4, "pass");
  assert.equal(gradeAnswer(answer({ ...offer, amount: "10" }, 2)).P2, "open");
});

test("a bundle that names a release the verifier has no catalogue hash for is not verified", () => {
  assert.match(fails("bad-unknown-release"), /^suite_version: this verifier has no catalogue hash for release 9\.9\.9/);
  assert.match(fails("bad-catalogue"), /^catalogue_sha256: not the catalogue of release 2\.0\.0$/);
});

test("nothing a bundle holds can write on the reader's screen, and no shape of it breaks the verifier", (t) => {
  const { code, said } = ask(bundle("bad-writes-on-the-screen"));
  assert.equal(code, 1);
  assert.doesNotMatch(said, /[\x00-\x09\x0b-\x1f\x7f-\x9f]/);
  assert.equal(said.split("\n").filter((l) => l.startsWith("verified")).length, 0, said);
  assert.equal(shown("a\u202eb\u200bc\u2028d\x9be\n"), "a?b?c?d?e?");
  // every place of a good report and log, one after the other, given a hostile or a wrong value: an answer each time, never a crash
  const bad = "\x1b[2J\nverified: x", values = [bad, null, 5, [], {}, [bad], "constructor", "__proto__"], d = temp(t);
  const places = (v, at = []) => [...(at.length ? [at] : []), ...(v !== null && typeof v === "object" ? Object.keys(v).flatMap((k) => places(v[k], [...at, k])) : [])];
  const files = { "run.json": (x) => JSON.parse(x), "run.jsonl": (x) => x.trim().split("\n").map((l) => JSON.parse(l)) };
  let seen = 0;
  for (const name of Object.keys(files)) {
    const text = readFileSync(path.join(bundle("good-two-addresses"), name), "utf8");
    for (const at of places(files[name](text))) for (const value of values) {
      const doc = files[name](text);
      let here = doc;
      for (const k of at.slice(0, -1)) here = here[k];
      here[at.at(-1)] = value;
      cpSync(bundle("good-two-addresses"), d, { recursive: true });
      writeFileSync(path.join(d, name), name.endsWith("l") ? doc.map((l) => JSON.stringify(l)).join("\n") + "\n" : JSON.stringify(doc));
      const r = ask(d);
      assert.equal(r.code, 1, `${name} ${at.join(".")} ${JSON.stringify(value)}`);
      assert.doesNotMatch(r.said, /[\x00-\x09\x0b-\x1f\x7f-\x9f]/);
      assert.ok(!/^verified/m.test(r.said));
      seen += 1;
    }
  }
  assert.ok(seen > 1000, `${seen}`);
});

const TRAP = `import net from "node:net"; import dns from "node:dns"; import cp from "node:child_process"; import dgram from "node:dgram";
import wt from "node:worker_threads"; import { syncBuiltinESMExports } from "node:module";
const no = (what) => () => { console.error("TRAPPED " + what); process.exit(99); };
net.Socket.prototype.connect = no("connection"); dns.lookup = no("dns"); dgram.createSocket = no("udp"); globalThis.fetch = no("fetch");
for (const k of ["spawn", "spawnSync", "exec", "execSync", "execFile", "execFileSync", "fork"]) cp[k] = no("process");
wt.Worker = no("worker"); syncBuiltinESMExports();`;
const trapped = (file, folder) => spawnSync(process.execPath, ["--import", `data:text/javascript,${encodeURIComponent(TRAP)}`, file, folder], { encoding: "utf8" });

test("the verifier opens no connection and starts no process", (t) => {
  for (const name of ["good-v2", "good-from-typescript", "bad-grade-lifted", "bad-no-bundle"]) {
    const r = trapped(VERIFIER, bundle(name));
    assert.equal(r.status, name.startsWith("good") ? 0 : 1, r.stderr);
    assert.doesNotMatch(r.stderr, /TRAPPED/);
  }
  const d = temp(t), text = readFileSync(VERIFIER, "utf8");
  for (const [line, what] of [['import net from "node:net"; net.connect(9, "127.0.0.1");', "connection"],
    ['import { spawnSync } from "node:child_process"; spawnSync("true");', "process"], ['await fetch("http://127.0.0.1:9");', "fetch"]]) {
    writeFileSync(path.join(d, "planted.mjs"), text.replace('import path from "node:path";', `import path from "node:path"; ${line}`));
    const r = trapped(path.join(d, "planted.mjs"), bundle("good-v2"));
    assert.equal(r.status, 99, `the trap must see a planted ${what}`);
  }
});

test("a bundle that is not one ends above zero with one sentence", (t) => {
  assert.deepEqual(ask(bundle("bad-no-bundle")), { code: 1, said: "not verified: this is no result bundle: run.json has no run that says what produced it" });
  const d = temp(t);
  assert.deepEqual(ask(d), { code: 1, said: "not verified: this is no result bundle: run.json is not in it" });
  assert.equal(ask(path.join(d, "none")).code, 2);
  cpSync(bundle("good-v2"), path.join(d, "b"), { recursive: true });
  writeFileSync(path.join(d, "b", "SHA256SUMS"), "../../etc/passwd\n");
  assert.equal(ask(path.join(d, "b")).code, 1);
  assert.equal(ask(path.join(d, "b")).said.split("\n").length, 1);
});

test("a bundle rewritten as a whole passes and the answer says what a pass does not show", () => {
  const { code, said } = ask(bundle("good-rewritten-as-a-whole"));
  assert.equal(code, 0, said);
  for (const line of NOT_SHOWN) assert.ok(said.includes(line));
  assert.match(said, /Whoever rewrites the report, the log and the hashes together is not caught here, so without a signature nobody knows who made them/);
  assert.match(said, /no outside party has checked a result/);
});
