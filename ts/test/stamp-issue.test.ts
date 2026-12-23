// XC-399: a stamp is made only from a passing live run that the suite's own workflow signed. The commands run as they
// are, in a small repository of their own with one release in it; `gh` is a stand-in that answers as GitHub's tool does
// for a certificate this test writes. The signing key is made here, held by the test alone and dropped with it.
import { after, test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { createHash, generateKeyPairSync, sign } from "node:crypto";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkStamp, STAMP_MEMBERS, stampExtension, type Stamp } from "../src/stamp.js";

const HERE = fileURLToPath(new URL("../../..", import.meta.url));   // the repository, from ts/dist/test
const REPO = "shop/api", URL_ = "https://api.shop.example/v1/report";
const PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
const NOW = Date.now(), HOUR = 3600_000;
const dirs: string[] = [];
after(() => { for (const d of dirs) rmSync(d, { recursive: true, force: true }); });
const temp = () => { const d = mkdtempSync(join(tmpdir(), "x402-stamp-")); dirs.push(d); return d; };

/** The parts the two commands need, as a repository with one release, whose pin names that release's commit. */
const k = generateKeyPairSync("ed25519");
const root = join(temp(), "suite");
for (const p of ["tools/stamp.mjs", "tools/attestation.py", "src/x402conf", "agent/catalog.json", "ts/dist/src/stamp.js", "ts/package.json"]) cpSync(join(HERE, p), join(root, p), { recursive: true });
mkdirSync(join(root, "ts/src"));
writeFileSync(join(root, "ts/src/stamp-keys.json"), JSON.stringify({ schema: "x402-conformance.stamp-keys/1", withdrawn: [], keys: [
  { kid: "s1", x: (k.publicKey.export({ format: "jwk" }) as any).x, from: iso(NOW - 48 * HOUR), until: iso(NOW + 48 * HOUR) },
  { kid: "old", x: (k.publicKey.export({ format: "jwk" }) as any).x, from: iso(NOW - 96 * HOUR), until: iso(NOW - 48 * HOUR) }] }));
const env = { ...Object.fromEntries(Object.entries(process.env).filter(([n]) => !n.startsWith("GIT_"))) };
const git = (...a: string[]) => execFileSync("git", ["-C", root, "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", ...a], { env, encoding: "utf8" }).trim();
git("init", "-q"); git("add", "-A"); git("commit", "-qm", "the release");
const COMMIT = git("rev-parse", "HEAD");
mkdirSync(join(root, "matrix/queue"), { recursive: true });
writeFileSync(join(root, "matrix/queue/suite.json"), JSON.stringify({ repository: "atsp-protocol/x402-conformance", tag: "v9.9.9", commit: COMMIT, version: "9.9.9",
  checks: [], accepted: [{ tag: "v9.9.9", commit: COMMIT, tag_object: null, v1_tag_object: null, until: null }] }));

const RUN = { schema: "x402-conformance.suite-run.run/1", row: "shop", type: "server", mode: "url", url: `${URL_}?q=1`, networks: ["eip155:8453"], consent: {},
  recipients: [{ network: "eip155:8453", payTo: PAY_TO }], offer: {}, suite: { repository: "atsp-protocol/x402-conformance", commit: COMMIT, version: "9.9.9" },
  requests: [{ at: iso(NOW - HOUR), method: "GET", url: "https://api.shop.example/.well-known/x402", status: 200 }, { at: iso(NOW - HOUR + 5000), method: "GET", url: `${URL_}?q=1`, status: 402 }],
  results: { P1: { status: "pass" }, P4: { status: "pass" }, P9: { status: "not_applicable", reason: "no bazaar" }, R24: { status: "not_run", reason: "url mode" } } };

interface Said { rc: number; out: string; dir: string; made: string[] }
/** One command in a folder of its own. `cert` is what the stand-in for gh says of the file; null: gh finds no signature. */
function command(args: (dir: string) => string[], files: Record<string, string | Buffer> = {}, cert: object | null = {}, more: object = {}): Said {
  const dir = temp(), bin = temp();
  for (const [n, v] of Object.entries(files)) writeFileSync(join(dir, n), v);
  const digest = files["run.json"] ? createHash("sha256").update(files["run.json"]).digest("hex") : "";
  const answer = JSON.stringify([{ verificationResult: { statement: { subject: [{ digest: { sha256: digest } }] }, signature: { certificate: {
    issuer: "https://token.actions.githubusercontent.com", buildSignerURI: "https://github.com/atsp-protocol/x402-conformance/.github/workflows/conformance.yml@refs/tags/v9.9.9",
    buildSignerDigest: COMMIT, runnerEnvironment: "github-hosted", sourceRepositoryURI: `https://github.com/${REPO}`,
    runInvocationURI: `https://github.com/${REPO}/actions/runs/1`, ...cert } } } }]);
  writeFileSync(join(bin, "gh"), cert ? `#!/bin/sh\ncat <<'X'\n${answer}\nX\n` : "#!/bin/sh\nexit 1\n");
  chmodSync(join(bin, "gh"), 0o755);
  const r = spawnSync(process.execPath, [join(root, "tools/stamp.mjs"), ...args(dir)], { cwd: dir, encoding: "utf8", env: { ...env, PATH: `${bin}:${process.env.PATH}`, PYTHONDONTWRITEBYTECODE: "1", ...more } });
  return { rc: r.status ?? -1, out: r.stdout + r.stderr, dir, made: readdirSync(dir).filter((n) => !(n in files)) };
}
const prepare = (run: unknown = RUN, cert?: object | null, extra: string[] = [], kid = "s1") =>
  command((d) => ["prepare", "--run", join(d, "run.json"), "--repo", REPO, "--kid", kid, "--out", join(d, "to-sign.txt"), ...extra],
    { "run.json": typeof run === "string" ? run : JSON.stringify(run) }, cert);
function refused(s: Said, why: RegExp) {
  assert.equal(s.rc, 1, s.out);
  assert.match(s.out, why);
  assert.deepEqual(s.made, [], "nothing is written");
}

test("prepare refuses a run that is not signed by the suite workflow", () => {
  refused(prepare(RUN, null), /not signed by the suite's own workflow/);
  for (const cert of [{ buildSignerURI: `https://github.com/${REPO}/.github/workflows/own.yml@refs/heads/main` }, { buildSignerDigest: "d".repeat(40) },
    { runnerEnvironment: "self-hosted" }, { sourceRepositoryURI: "https://github.com/another/repo" }, { issuer: "https://issuer.example" }]) {
    refused(prepare(RUN, cert), /not signed by the suite's own workflow/);
  }
  refused(prepare({ ...RUN, suite: { ...RUN.suite, commit: "e".repeat(40) } }), /names another commit/);
});

test("prepare refuses a run in which a check that ran did not pass", () => {
  for (const [id, status] of [["P4", "fail"], ["P11", "warn"], ["P11", "fail"], ["P5", "something new"]]) {
    refused(prepare({ ...RUN, results: { ...RUN.results, [id]: { status } } }), /did not pass/);
  }
  refused(prepare({ ...RUN, results: { R24: { status: "not_run" } } }), /none ran/);
});

test("prepare refuses a run in container mode and one that names no recipient", () => {
  for (const mode of ["container", undefined]) refused(prepare({ ...RUN, mode }), /url mode/);
  for (const recipients of [undefined, []]) refused(prepare({ ...RUN, recipients }), /names no recipient/);
});

test("prepare writes the bytes to sign and nothing else", () => {
  const s = prepare();
  assert.equal(s.rc, 0, s.out);
  assert.deepEqual(s.made, ["to-sign.txt"]);
  const text = readFileSync(join(s.dir, "to-sign.txt"), "utf8"), [head, body, ...rest] = text.split(".");
  assert.deepEqual(rest, []);
  assert.deepEqual(JSON.parse(Buffer.from(head, "base64url").toString()), { alg: "Ed25519", kid: "s1" });
  const stamp: Stamp = JSON.parse(Buffer.from(body, "base64url").toString());
  assert.deepEqual(Object.keys(stamp), STAMP_MEMBERS);
  assert.deepEqual([stamp.target_origin, stamp.endpoint, stamp.method, stamp.recipients], ["https://api.shop.example", "/v1/report", "GET", RUN.recipients], "the query is left out");
  assert.deepEqual([stamp.suite_version, stamp.source_commit, stamp.passed, stamp.not_applicable], ["9.9.9", COMMIT, ["P1", "P4"], ["P9"]]);
  assert.equal(stamp.catalogue_sha256, createHash("sha256").update(readFileSync(join(root, "agent/catalog.json"))).digest("hex"));
  assert.equal(stamp.run_sha256, createHash("sha256").update(JSON.stringify(RUN)).digest("hex"));
  assert.equal(Date.parse(stamp.expires_at) - Date.parse(stamp.run_at), 90 * 24 * HOUR);
  const short = prepare(RUN, undefined, ["--days", "30"]);
  const b: Stamp = JSON.parse(Buffer.from(readFileSync(join(short.dir, "to-sign.txt"), "utf8").split(".")[1], "base64url").toString());
  assert.equal(Date.parse(b.expires_at) - Date.parse(b.run_at), 30 * 24 * HOUR);
  assert.notEqual(b.id, stamp.id);
  for (const d of ["91", "0", "x"]) refused(prepare(RUN, undefined, ["--days", d]), /--days is 1 to 90/);
  refused(prepare(RUN, undefined, [], "old"), /may not sign today/);
  refused(prepare(RUN, undefined, [], "none"), /holds no key/);
  refused(prepare({ ...RUN, requests: RUN.requests.map((r) => ({ ...r, at: iso(NOW - 91 * 24 * HOUR) })) }), /too old/);
  refused(prepare({ ...RUN, recipients: Array.from({ length: 8 }, (_, i) => ({ network: `eip155:${i}`, payTo: PAY_TO })) }), /would take \d+ bytes .* 8 recipient/);
});

test("the stamp names the method that was graded: the GET when it was a 402, else the POST, never the HEAD", () => {
  const at = (n: number) => iso(NOW - HOUR + n * 5000), asked = (method: string, status: number, n: number) => ({ at: at(n), method, url: RUN.url, status });
  const method = (requests: object[]) => {
    const s = prepare({ ...RUN, requests: [RUN.requests[0], ...requests] });
    assert.equal(s.rc, 0, s.out);
    const stamp: Stamp = JSON.parse(Buffer.from(readFileSync(join(s.dir, "to-sign.txt"), "utf8").split(".")[1], "base64url").toString());
    return [stamp.method, stamp.run_at];
  };
  assert.deepEqual(method([asked("GET", 402, 1), asked("HEAD", 402, 2)]), ["GET", at(1)]);
  assert.deepEqual(method([asked("GET", 402, 1), asked("HEAD", 402, 2), asked("POST", 402, 3)]), ["GET", at(1)]);
  assert.deepEqual(method([asked("GET", 405, 1), asked("HEAD", 402, 2), asked("POST", 402, 3)]), ["POST", at(3)]);
  refused(prepare({ ...RUN, requests: [asked("GET", 405, 1), asked("HEAD", 402, 2)] }), /neither the GET nor the POST/);
});

test("prepare refuses a key file with a date or a list that cannot be read", () => {
  const file = join(root, "ts/src/stamp-keys.json"), kept = readFileSync(file, "utf8"), good = JSON.parse(kept);
  try {
    for (const bad of [{ from: undefined }, { from: "2020-01-01" }, { until: undefined }, { until: "2099-01-01" }]) {
      writeFileSync(file, JSON.stringify({ ...good, keys: [{ ...good.keys[0], ...bad }] }));
      refused(prepare(), /not of its form/);
    }
    writeFileSync(file, JSON.stringify({ ...good, withdrawn: undefined }));
    refused(prepare(), /not of its form/);
  } finally { writeFileSync(file, kept); }
});

const bytes = () => readFileSync(join(prepare().dir, "to-sign.txt"), "utf8");
const seal = (text: string, signature: Buffer) => command((d) => ["seal", "--bytes", join(d, "to-sign.txt"), "--signature", join(d, "signature.bin"), "--out", join(d, "stamp.txt")],
  { "to-sign.txt": text, "signature.bin": signature });

test("seal refuses a signature that the public key does not bear out", () => {
  const text = bytes(), good = sign(null, Buffer.from(text), k.privateKey);
  refused(seal(text, sign(null, Buffer.from(text), generateKeyPairSync("ed25519").privateKey)), /the check says altered/);
  refused(seal(text, sign(null, Buffer.from(`${text}\n`), k.privateKey)), /the check says altered/);
  const flipped = Buffer.from(good); flipped[3] ^= 1;
  refused(seal(text, flipped), /the check says altered/);
  refused(seal(text, Buffer.from(good.toString("base64"))), /64 raw bytes/);
  refused(seal("not what prepare wrote", good), /not the ones prepare wrote/);
});

test("seal writes a stamp that the check finds valid", () => {
  const text = bytes(), s = seal(text, sign(null, Buffer.from(text), k.privateKey));
  assert.equal(s.rc, 0, s.out);
  assert.deepEqual(s.made, ["stamp.txt"]);
  const jws = readFileSync(join(s.dir, "stamp.txt"), "utf8").trim();
  const r = checkStamp({ accepts: RUN.recipients, extensions: stampExtension(jws).declaration }, { url: `${URL_}?another=1`, keys: JSON.parse(readFileSync(join(root, "ts/src/stamp-keys.json"), "utf8")) });
  assert.equal(r.answer, "valid", r.says);
  assert.deepEqual(r.stamp?.repository, `github.com/${REPO}`);
});

test("neither command takes a key or the path of one", () => {
  const pem = k.privateKey.export({ type: "pkcs8", format: "pem" }) as string;
  for (const name of ["key", "private-key", "key-file", "pem", "seed", "sign"]) {
    for (const cmd of ["prepare", "seal"]) {
      const s = command((d) => [cmd, `--${name}`, join(d, "k.pem")], { "k.pem": pem });
      assert.deepEqual([s.rc, s.made], [2, []], s.out);
      assert.match(s.out, new RegExp(`unknown, repeated or incomplete option --${name}`));
    }
  }
  // nor from the environment: the same refusal of an unsigned file, with a key lying about
  const text = bytes();
  const s = command((d) => ["seal", "--bytes", join(d, "to-sign.txt"), "--signature", join(d, "k.pem"), "--out", join(d, "stamp.txt")],
    { "to-sign.txt": text, "k.pem": pem }, {}, { STAMP_KEY: pem, X402_STAMP_KEY: pem, AGENTKEY_HOME: "/nonexistent" });
  refused(s, /64 raw bytes/);
  const source = readFileSync(join(HERE, "tools/stamp.mjs"), "utf8");
  for (const word of ["createPrivateKey", "generateKeyPair", "process.env", "sign("]) assert.ok(!source.includes(word), `${word} in tools/stamp.mjs`);
  assert.ok(existsSync(join(HERE, "tools/stamp.mjs")));
});
