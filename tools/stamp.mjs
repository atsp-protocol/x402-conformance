#!/usr/bin/env node
// Copyright (c) 2026 Ryan Gillespie. Apache-2.0.
// Make a stamp from a signed run (XC-399, docs/STAMP.md). Two commands, and the owner's own signing between them:
//
//   node tools/stamp.mjs prepare --run run.json --repo OWNER/NAME --kid KEY_ID --out to-sign.txt [--days N]
//   node tools/stamp.mjs seal --bytes to-sign.txt --signature signature.bin --out stamp.txt
//
// prepare takes the run.json of the suite's reusable workflow in url mode, checks as the matrix does that this workflow
// signed it (tools/attestation.py: at an accepted release, on a runner GitHub hosts, for that repository), and that every
// check that ran passed; then it writes the exact bytes to be signed, and nothing else.
// seal takes the 64 bytes of the Ed25519 signature over them, checks it with the public key in ts/src/stamp-keys.json and
// writes the stamp. Neither command takes a private key or the path of one, and neither sends anything anywhere, except
// that prepare asks GitHub's own tool about the run's signature.
//
// Needs the built suite (cd ts && npm ci && npm run build). Exit 0 written, 1 refused, 2 wrong use.
import { createHash, randomBytes } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkStamp, readKeys, readStamp, STAMP_DAYS, STAMP_HEADER_MAX, STAMP_SCHEMA, stampHeaderBytes, stampKeys } from "../ts/dist/src/stamp.js";

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const FLAGS = { prepare: ["run", "repo", "kid", "out", "days"], seal: ["bytes", "signature", "out"] };
class Refused extends Error {}
const refuse = (why) => { throw new Refused(why); };
const b64 = (v) => Buffer.from(JSON.stringify(v)).toString("base64url");
const iso = (ms) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
const DAY = 86_400_000;

/** The suite's word on who signed the file: tools/attestation.py, the same that lists a row. */
function signedBySuite(file, repo) {
  const dir = mkdtempSync(join(tmpdir(), "x402-stamp-"));
  try {
    writeFileSync(join(dir, "row.json"), JSON.stringify({ slug: "stamp", repo: `https://github.com/${repo}` }));
    try {
      execFileSync("python3", [join(ROOT, "tools/attestation.py"), "verify", "--suite", "--file", file, "--row-file", join(dir, "row.json"),
        "--out", join(dir, "verified.json"), "--root", ROOT], { stdio: ["ignore", "pipe", "pipe"], timeout: 600_000 });
    } catch (e) {
      refuse(`the run was refused: ${String(e.stdout ?? "").trim().split("\n")[0] || "tools/attestation.py gave no answer"}`);
    }
    return JSON.parse(readFileSync(join(dir, "verified.json"), "utf8"));
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

/** The sha256 of the check catalogue of the release the run was made with, from that release's commit. */
function catalogueAt(commit) {
  try {
    return createHash("sha256").update(execFileSync("git", ["-C", ROOT, "show", `${commit}:agent/catalog.json`],
      { maxBuffer: 1 << 26, stdio: ["ignore", "pipe", "ignore"] })).digest("hex");
  } catch { return refuse(`the release's commit ${commit} is not in this checkout: fetch the tags`); }
}

function prepare(o) {
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(o.repo)) refuse("--repo is OWNER/NAME");
  const days = o.days === undefined ? STAMP_DAYS : Number(o.days);
  if (!Number.isInteger(days) || days < 1 || days > STAMP_DAYS) refuse(`--days is 1 to ${STAMP_DAYS}, counted from the run`);
  const keys = readKeys(stampKeys()) ?? refuse("ts/src/stamp-keys.json is not of its form: a date or a list in it cannot be read");
  const key = keys.keys.find((k) => k.kid === o.kid) ?? refuse(`ts/src/stamp-keys.json holds no key ${JSON.stringify(o.kid)}`);
  const raw = readFileSync(o.run);
  let run;
  try { run = JSON.parse(raw.toString("utf8")); } catch { refuse("the run is not JSON"); }
  if (run?.mode !== "url") refuse("only a run in url mode, on the project's own live address, can carry a stamp");
  // the matrix lets a warning of a newer check pass; a stamp does not: it names what passed, and everything that ran did
  const entries = Object.entries(run.results ?? {});
  const ids = (s) => entries.filter(([, v]) => v?.status === s).map(([id]) => id);
  const other = entries.filter(([, v]) => !["pass", "not_applicable", "not_run"].includes(v?.status)).map(([id]) => id);
  if (other.length || !ids("pass").length) refuse("a check that ran did not pass, or none ran: no stamp; the result is the project's alone");
  const recipients = Array.isArray(run.recipients) ? run.recipients : [];
  if (!recipients.length) refuse("the run names no recipient: it was made with a release from before stamps, or the offer names none");
  // the request that was graded, by the rule of tools/url_run.py: the GET when it was answered 402, else the POST; never the HEAD
  const answered = (method) => (Array.isArray(run.requests) ? run.requests : []).find((r) => r?.status === 402 && r.url === run.url && r.method === method);
  const paid = answered("GET") ?? answered("POST") ?? refuse("neither the GET nor the POST of the run was answered 402");
  const facts = signedBySuite(o.run, o.repo);
  if (facts.signer !== "suite-workflow") refuse("the run is not signed by the suite's own workflow at an accepted release");
  if (facts.run_sha256 !== createHash("sha256").update(raw).digest("hex")) refuse("the file changed while it was checked");
  if (run.suite?.commit !== facts.pinned.commit) refuse("the run names another commit of the suite than the one that signed it");
  const url = new URL(run.url), now = Date.now(), at = Math.floor(Date.parse(paid.at) / 1000) * 1000;
  const ends = at + days * DAY;
  if (!(now >= Date.parse(key.from) && now <= Date.parse(key.until))) refuse(`the key ${o.kid} may not sign today`);
  if (!(at <= now && now < ends)) refuse("the run is too old, or dated in the future");
  const stamp = { schema: STAMP_SCHEMA, id: `st_${randomBytes(8).toString("hex")}`, target_origin: url.origin, endpoint: url.pathname,
    method: paid.method, recipients: recipients.map((r) => ({ network: r.network, payTo: r.payTo })),
    suite_version: facts.pinned.version ?? refuse("the release has no version"), source_commit: facts.pinned.commit,
    catalogue_sha256: catalogueAt(facts.pinned.commit), passed: ids("pass"), not_applicable: ids("not_applicable"), settlement_status: "not_run",
    run_at: iso(at), repository: `github.com/${o.repo}`, run_sha256: facts.run_sha256, issued_at: iso(now), expires_at: iso(ends) };
  if (!readStamp(stamp)) refuse("the run does not make a stamp of the form the check reads");
  const bytes = `${b64({ alg: "Ed25519", kid: o.kid })}.${b64(stamp)}`;
  const size = stampHeaderBytes(`${bytes}.${"A".repeat(86)}`);
  if (size >= STAMP_HEADER_MAX) refuse(`the stamp would take ${size} bytes of the seller's header, and may take less than ${STAMP_HEADER_MAX}: ${recipients.length} recipient(s), an address of ${run.url.length} characters`);
  writeFileSync(o.out, bytes, { flag: "wx" });
  console.log(JSON.stringify(stamp, null, 1));
  console.log(`prepare: ${bytes.length} bytes to sign are in ${o.out}`);
}

function seal(o) {
  const bytes = readFileSync(o.bytes, "utf8"), signature = readFileSync(o.signature);
  if (signature.length !== 64) refuse("the signature is the 64 raw bytes of Ed25519, no text form of it");
  const jws = `${bytes}.${signature.toString("base64url")}`;
  let stamp;
  try { stamp = readStamp(JSON.parse(Buffer.from(bytes.split(".")[1], "base64url").toString("utf8"))); } catch { stamp = null; }
  if (!stamp) refuse("the bytes are not the ones prepare wrote");
  const answer = checkStamp({ accepts: stamp.recipients, extensions: { "x402-conformance-stamp": { info: { stamp: jws } } } },
    { url: stamp.target_origin + stamp.endpoint, method: stamp.method });
  if (!answer.valid) refuse(`the check says ${answer.answer}: ${answer.says}`);
  writeFileSync(o.out, `${jws}\n`, { flag: "wx" });
  console.log(`seal: stamp ${stamp.id} for ${stamp.method} ${stamp.target_origin}${stamp.endpoint}, until ${stamp.expires_at}, is in ${o.out}`);
}

function options(argv) {
  const [cmd, ...rest] = argv, known = FLAGS[cmd], o = {};
  for (let i = 0; known && i < rest.length; i += 2) {
    const k = rest[i].replace(/^--/, "");
    if (!rest[i].startsWith("--") || !known.includes(k) || k in o || rest[i + 1] === undefined) return [null, `unknown, repeated or incomplete option ${rest[i]}`];
    o[k] = rest[i + 1];
  }
  const missing = known?.filter((k) => k !== "days" && !(k in o)) ?? [];
  return !known ? [null, "prepare or seal"] : missing.length ? [null, `missing --${missing.join(", --")}`] : [cmd, o];
}

const [cmd, o] = options(process.argv.slice(2));
if (!cmd) { console.error(`stamp: ${o}\nusage: node tools/stamp.mjs prepare --run F --repo OWNER/NAME --kid ID --out F [--days N] | seal --bytes F --signature F --out F`); process.exitCode = 2; }
else {
  try { (cmd === "prepare" ? prepare : seal)(o); } catch (e) {
    console.error(`stamp: ${e instanceof Refused ? e.message : `${e.code ?? e.name}: ${e.path ?? e.message}`}; nothing was written`);
    process.exitCode = 1;
  }
}
