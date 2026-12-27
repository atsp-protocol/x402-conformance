#!/usr/bin/env node
// Check a result bundle without the program that made it. One file; it needs Node 20 or later and nothing else.
//
//   node verify-bundle.mjs FOLDER [--json]
//
// The format, and what every answer means: docs/RESULT-BUNDLE.md in https://github.com/atsp-protocol/x402-conformance.
// This file shares no code with the suite that writes the bundles. P1 to P7 are graded here a second time, from the raw
// answer in the log, by a reading of the x402 specification (v2, with its HTTP transport and the exact schemes for EVM and
// Solana) of this file's own. It reads the bundle's three files, opens no connection and starts no other program.
// Exit code: 0 the parts fit together; 1 they don't, or it can't be said; 2 the question was wrong.
import { createHash } from "node:crypto";
import { existsSync, lstatSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

// The sha256 of the check catalogue each release was published with. A release that isn't here can't be
// checked by this copy: take the verifier of a later release.
export const RELEASES = {
  "2.2.0": "7915f288b13ce37fd8d0f76d4bec56cb896b354eb98dc5e377284c9b9845ddc4",
  "2.1.0": "b797b0d2f97092ff2fe4da2ae4ea18a534958a4e863af64fa8f8e74e6f17fe80",
  "2.0.0": "ea0db43eccccf8bd5d543f89dea5668e098c49b7e416dd2f47353376582cc5a5",
};
export const REPORT = "run.json", SUMS = "SHA256SUMS";
const LOG_SCHEMA = "x402-conformance.request-log/1";
const BLOCK = ["suite_version", "source_commit", "catalogue_schema", "catalogue_sha256", "checks", "target", "run_as", "os",
  "runtime", "options", "run_at", "log_file", "log_sha256"];
const MAX_FILE = 64 * 1024 * 1024;
export const NOT_SHOWN = [
  "What a pass does not show: the parts fit together, no more. Whoever rewrites the report, the log and the hashes together is " +
    "not caught here, so without a signature nobody knows who made them, or that they are what the run saw.",
  "Of each result, pass, fail and the status are held against the raw answer. The words beside them (detail, basis, severity, http " +
    "and the like) are not, and may say anything.",
  "The makers of the suite wrote this verifier too. Until somebody else writes one from the page, no outside party has checked a result.",
];

class Stop extends Error { constructor(message, code = 1) { super(message); this.code = code; } }
const sha256 = (b) => createHash("sha256").update(b).digest("hex");
const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const filled = (v) => typeof v === "string" && v.length > 0;
/** Words of the bundle, for a person's screen: one line, at most 120 characters, and nothing that moves a cursor, hides or
 *  turns text. Everything that is printed from a bundle goes through this. */
export const shown = (v) => {
  const text = (typeof v === "string" ? v : JSON.stringify(v) ?? "nothing").replace(/[\p{C}\p{Zl}\p{Zp}]/gu, "?");
  return text.length > 120 ? `${text.slice(0, 120)}...` : text;
};
const idOf = (check) => String(check).split(" ")[0].replace(/:+$/, "");

// ---------------- the specification, read again ----------------
/** The PAYMENT-REQUIRED header's value: base64 of a JSON object (v2, HTTP transport). undefined: it isn't one. null: not said here. */
function decodeHeader(value) {
  const text = value.trim();
  if (!/^[A-Za-z0-9+/_-]+={0,2}$/.test(text)) return /^[\x21-\x7e]*$/.test(text) && !/[A-Za-z0-9]/.test(text) ? undefined : null;
  if (/[+/]/.test(text) && /[-_]/.test(text)) return null;                     // both alphabets in one value: not said
  if (text.replace(/=+$/, "").length % 4 === 1) return undefined;
  const bytes = Buffer.from(text.replace(/-/g, "+").replace(/_/g, "/"), "base64");
  const json = bytes.toString("utf8");
  if (!Buffer.from(json, "utf8").equals(bytes)) return undefined;
  return parseObject(json);
}
function parseObject(json) {
  let v;
  try { v = JSON.parse(json); } catch { return undefined; }
  if (depth(v) > 200) return null;
  return isObject(v) ? v : undefined;
}
function depth(root) {
  let most = 0;
  for (const stack = [[root, 1]]; stack.length;) {
    const [v, d] = stack.pop();
    if (v === null || typeof v !== "object") continue;
    most = Math.max(most, d);
    if (most > 200) return most;
    for (const inner of Object.values(v)) stack.push([inner, d + 1]);
  }
  return most;
}
const ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
/** A Solana public key: 32 bytes in base58. */
function solanaKey(v) {
  if (typeof v !== "string" || v.length < 32 || v.length > 44) return false;
  let n = 0n;
  for (const c of v) {
    const i = ALPHABET.indexOf(c);
    if (i < 0) return false;
    n = n * 58n + BigInt(i);
  }
  let bytes = 0;
  for (; n > 0n; n >>= 8n) bytes += 1;
  return /^1*/.exec(v)[0].length + bytes === 32;
}
const V1_EVM = new Set(["base", "base-sepolia", "avalanche", "avalanche-fuji", "polygon", "polygon-amoy", "ethereum", "sepolia",
  "iotex", "sei", "sei-testnet"]);
const V1_SOLANA = new Set(["solana", "solana-devnet"]);
const caip2 = (n) => typeof n === "string" && /^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}$/.test(n);
const family = (offer, version) => {
  const n = offer.network;
  if (version === 2) return caip2(n) ? n.split(":")[0] : "";
  return V1_EVM.has(n) ? "eip155" : V1_SOLANA.has(n) ? "solana" : "";
};
const PASS = "pass", FAIL = "fail", OPEN = "open";    // open: this file doesn't grade it, and says so

/** One offer's required fields (v2 5.1.2; v1 5.1). */
function offerFields(offer, version) {
  if (!isObject(offer)) return FAIL;
  if (!["scheme", "network", "asset", "payTo"].every((k) => filled(offer[k]))) return FAIL;
  if (version === 2 && !caip2(offer.network)) return FAIL;
  if (version === 1 && !["resource", "description"].every((k) => typeof offer[k] === "string")) return FAIL;
  const seconds = offer.maxTimeoutSeconds;
  if (typeof seconds !== "number" || !Number.isInteger(seconds) || seconds <= 0) return FAIL;
  if (offer.extra !== undefined && offer.extra !== null && !isObject(offer.extra)) return FAIL;
  const amount = offer[version === 2 ? "amount" : "maxAmountRequired"];
  if (typeof amount !== "string") return FAIL;
  if (/^(0|[1-9][0-9]*)$/.test(amount)) return family(offer, version) === "xrpl" && amount === "0" ? OPEN : PASS;
  if (/^0[0-9]+$/.test(amount)) return OPEN;                                   // releases read a leading zero in two ways
  return version === 1 || ["eip155", "solana"].includes(family(offer, version)) ? FAIL : OPEN;
}
/** What the exact scheme needs beside them: the token's EIP-712 name and version (EVM), the fee payer (Solana). */
function offerExtra(offer, version) {
  if (!isObject(offer) || offer.scheme !== "exact") return PASS;
  if (offer.extra !== undefined && offer.extra !== null && !isObject(offer.extra)) return OPEN;   // P4's fault already
  const extra = offer.extra ?? {}, kind = family(offer, version);
  if (kind === "eip155") {
    const way = extra.assetTransferMethod === undefined ? "eip3009" : extra.assetTransferMethod;
    if (way === "eip3009") return typeof extra.name === "string" && typeof extra.version === "string" ? PASS : FAIL;
    return ["permit2", "erc7710"].includes(way) ? PASS : FAIL;
  }
  if (kind === "solana") return solanaKey(extra.feePayer) ? PASS : FAIL;
  return version === 1 || !caip2(offer.network) ? OPEN : PASS;                 // a network name this file has no list for
}
/** v2 6.1: a flow that isn't `authorization` is declared. Among the documented schemes that is upto on Solana. */
function offerFlow(offer) {
  if (!isObject(offer)) return PASS;
  const flow = isObject(offer.extra) ? offer.extra.paymentFlow : undefined;
  if (flow !== undefined && flow !== null) return filled(flow) ? PASS : FAIL;
  return offer.scheme === "upto" && String(offer.network).startsWith("solana:") ? FAIL : PASS;
}
const all = (verdicts) => verdicts.includes(FAIL) ? FAIL : verdicts.includes(OPEN) ? OPEN : PASS;

/** P1 to P7 from one raw answer: { P1: "pass" | "fail" | "not_applicable" | "open", ... }. A check that has nothing to look at
 *  is not in the answer. `open` is never a pass: it is listed as not graded again. */
export function gradeAnswer(entry) {
  if (!Number.isInteger(entry.status)) return {};
  const named = entry.headers.filter(([k]) => String(k).toLowerCase() === "payment-required").map(([, v]) => String(v));
  const wholeBody = entry.body_bytes_read === Buffer.byteLength(entry.body ?? "", "utf8");
  const body = wholeBody ? parseObject(entry.body ?? "") : null;
  if (entry.status !== 402) {
    if (body === null) return { P1: OPEN };
    const x402 = isObject(body) && "x402Version" in body && (Array.isArray(body.accepts) || "error" in body);
    const elsewhere = entry.status >= 300 && entry.status < 500 && !named.length && !x402;
    return { P1: elsewhere ? "not_applicable" : FAIL };
  }
  if (named.length > 1) return { P1: PASS, P2: OPEN, P3: OPEN, P4: OPEN, P5: OPEN, P6: OPEN, P7: OPEN };
  const out = { P1: PASS };
  let required, version1 = false;
  if (named.length && named[0] !== "") {
    required = decodeHeader(named[0]);
    out.P6 = Buffer.byteLength(named[0], "utf8") <= 8192 ? PASS : FAIL;
  } else {
    if (body === null) return { P1: PASS, P2: OPEN, P3: OPEN, P4: OPEN, P5: OPEN };
    version1 = isObject(body) && body.x402Version === 1;
    required = version1 ? body : undefined;
  }
  if (required === null) return { ...out, P2: OPEN, P3: OPEN, P4: OPEN, P5: OPEN, P7: OPEN };
  out.P2 = required ? PASS : FAIL;
  if (!required) return out;
  const version = required.x402Version, offers = required.accepts;
  const known = version === 1 || version === 2, some = Array.isArray(offers) && offers.length > 0;
  out.P3 = known && some && (version === 1 || isObject(required.resource) && typeof required.resource.url === "string") ? PASS : FAIL;
  if (!known || !some) return out;
  out.P4 = all(offers.map((o) => offerFields(o, version)));
  out.P5 = all(offers.map((o) => offerExtra(o, version)));
  if (version === 2) out.P7 = all(offers.map(offerFlow));
  return out;
}

// ---------------- the bundle ----------------
function readFile(folder, name) {
  const file = path.join(folder, name);
  if (!existsSync(file)) throw new Stop(`this is no result bundle: ${shown(name)} is not in it`);
  const s = lstatSync(file);
  if (!s.isFile()) throw new Stop(`${shown(name)} is not a plain file`);
  if (s.size > MAX_FILE) throw new Stop(`${shown(name)} is larger than 64 MiB`);
  return readFileSync(file);
}
/** The report's runs, each with the object that says what produced it: one for each address under `results`, or one for the
 *  whole report, with its checks under `results` or `checks`. */
export function runsOf(doc) {
  if (!isObject(doc)) return [];
  const list = Array.isArray(doc.results) ? doc.results : Array.isArray(doc.checks) ? doc.checks : [];
  const targets = list.filter((r) => isObject(r) && Array.isArray(r.checks) && typeof r.target === "string");
  if (targets.length) return targets.length === list.length && targets.every((r) => r.checks.every((c) => isObject(c) && filled(c.check))) ? targets.map((r) => ({ target: r.target, checks: r.checks, block: r.evidence })) : [];
  const block = isObject(doc.evidence) ? doc.evidence : isObject(doc.provenance) ? doc.provenance.run : undefined;
  return isObject(block) && list.length && list.every((r) => isObject(r) && filled(r.check))
    ? [{ target: doc.target ?? doc.resource ?? block.target, checks: list, block }] : [];
}
function readLog(raw) {
  const lines = raw.toString("utf8").split("\n").filter((l) => l.trim());
  let entries;
  try { entries = lines.map((l) => JSON.parse(l)); } catch { throw new Stop("the log is not one JSON object a line"); }
  if (entries.shift()?.schema !== LOG_SCHEMA) throw new Stop(`the log's first line does not name the format ${LOG_SCHEMA}`);
  const pairs = (h) => Array.isArray(h) && h.every((x) => Array.isArray(x) && x.length === 2 && x.every((y) => typeof y === "string"));
  for (const e of entries) if (!isObject(e) || !pairs(e.headers) || !pairs(e.request_headers) || typeof e.url !== "string" || typeof e.body !== "string")
    throw new Stop("a line of the log is no request with its answer");
  return entries;
}
/** The first unpaid request of a run to its own address, with the method it says it used. */
function firstAsked(entries, run) {
  const method = String(run.block.options?.method ?? "GET").toUpperCase();
  return entries.find((e) => e.url === run.target && e.method === method
    && !e.request_headers.some(([k]) => ["payment-signature", "x-payment"].includes(String(k).toLowerCase())));
}
const reported = (c) => c.status === "not_applicable" ? "not_applicable" : c.status === "unsupported" || c.status === "not_run" ? c.status
  : c.pass === true ? PASS : FAIL;

/** Reads the folder and says what holds: { verified, problems, again, notAgain }. Throws Stop when it is no bundle. */
export function verifyBundle(folder) {
  if (!existsSync(folder) || !lstatSync(folder).isDirectory()) throw new Stop(`there is no folder ${shown(folder)}`, 2);
  const files = new Map([[REPORT, readFile(folder, REPORT)]]);              // a Map: a file may be named like a member of Object
  const sums = new Map();
  for (const line of readFile(folder, SUMS).toString("utf8").split("\n").filter(Boolean)) {
    const m = /^([0-9a-f]{64}) [ *]([^/\\]+)$/.exec(line);
    if (!m || sums.has(m[2])) throw new Stop(`${SUMS} has a line that is no hash and file name, or a name twice`);
    sums.set(m[2], m[1]);
  }
  let doc;
  try { doc = JSON.parse(files.get(REPORT).toString("utf8")); } catch { throw new Stop(`this is no result bundle: ${REPORT} is not JSON`); }
  const runs = runsOf(doc);
  if (!runs.length || runs.some((r) => !isObject(r.block) || typeof r.target !== "string")) throw new Stop(`this is no result bundle: ${REPORT} has no run that says what produced it`);
  const problems = [], again = [], notAgain = [];
  const logName = runs[0].block.log_file;
  if (!filled(logName) || /[/\\]/.test(logName) || [REPORT, SUMS].includes(logName)) throw new Stop("this is no result bundle: the report names no log beside it");
  files.set(logName, readFile(folder, logName));
  for (const [name, bytes] of files) {
    if (!sums.has(name)) problems.push(`${shown(name)}: ${SUMS} has no hash for it`);
    else if (sums.get(name) !== sha256(bytes)) problems.push(`${shown(name)}: it was changed after ${SUMS} was written`);
  }
  for (const name of [...sums.keys()].filter((n) => !files.has(n))) problems.push(`${shown(name)}: ${SUMS} names it and no part of a bundle has that name`);
  for (const name of readdirSync(folder).filter((n) => !files.has(n) && n !== SUMS)) problems.push(`${shown(name)}: it lies in the folder and is no part of the bundle`);
  const entries = readLog(files.get(logName));
  for (const run of runs) {
    const { block, target, checks } = run, where = runs.length > 1 ? `${shown(target)}: ` : "";
    const missing = BLOCK.filter((m) => !Object.hasOwn(block, m));
    if (missing.length) { problems.push(`${where}evidence: it has no ${missing.join(", ")}`); continue; }
    if (!Array.isArray(block.checks) || !isObject(block.options)) { problems.push(`${where}evidence: checks is no list, or options no object`); continue; }
    if (block.target !== target) problems.push(`${where}target: the evidence names another address than the run`);
    const ran = [...new Set(checks.filter((c) => !["not_run", "unsupported"].includes(c.status)).map((c) => idOf(c.check)))];
    if (JSON.stringify([...block.checks].sort()) !== JSON.stringify([...ran].sort())) problems.push(`${where}checks: the evidence names other checks than the results`);
    if (block.log_file !== logName || block.log_sha256 !== sha256(files.get(logName))) problems.push(`${where}log_sha256: not the hash of this log`);
    if (!Object.hasOwn(RELEASES, block.suite_version)) problems.push(`${where}suite_version: this verifier has no catalogue hash for release ${shown(block.suite_version)}, so nothing is said about it`);
    else if (RELEASES[block.suite_version] !== block.catalogue_sha256) problems.push(`${where}catalogue_sha256: not the catalogue of release ${shown(block.suite_version)}`);
    const asked = firstAsked(entries, run), mine = asked ? gradeAnswer(asked) : {};
    if (!asked && ran.some((id) => /^P[1-7]$/.test(id))) problems.push(`${where}the log holds no unpaid request to the run's own address`);
    for (const c of checks) {
      const id = idOf(c.check), said = reported(c);
      if (!Object.hasOwn(mine, id) || mine[id] === OPEN) {
        if (asked && /^P[1-7]$/.test(id) && mine[id] !== OPEN && [PASS, FAIL].includes(said)) problems.push(`${where}${id}: the report says ${said}, and the raw answer holds nothing it could be graded by`);
        else notAgain.push(`${where}${shown(id)}`);
      } else if (mine[id] !== said) problems.push(`${where}${id}: the report says ${said}, the raw answer says ${mine[id]}`);
      else again.push(`${where}${id} ${said}`);
    }
    for (const id of Object.keys(mine).filter((k) => mine[k] !== OPEN && !checks.some((c) => idOf(c.check) === k)))
      problems.push(`${where}${id}: the raw answer says ${mine[id]}, and the report leaves the check out`);
  }
  return { verified: problems.length === 0, problems, again, notAgain };
}

export function main(argv, out = console.log) {
  const json = argv.includes("--json"), args = argv.filter((a) => a !== "--json");
  if (args.length !== 1 || args[0].startsWith("-")) { out("usage: node verify-bundle.mjs FOLDER [--json]"); return 2; }
  let r;
  try { r = verifyBundle(args[0]); } catch (e) {
    if (!(e instanceof Stop)) throw e;
    out(json ? JSON.stringify({ verified: false, problems: [e.message] }) : `not verified: ${e.message}`);
    return e.code;
  }
  if (json) { out(JSON.stringify({ ...r, not_shown: NOT_SHOWN }, null, 1)); return r.verified ? 0 : 1; }
  out(r.verified ? "verified: the report, the log and the hashes fit together" : "not verified");
  for (const p of r.problems) out(`  FAIL ${p}`);
  out(`graded again from the raw answer, with the same result: ${r.again.join(", ") || "nothing"}`);
  out(`not graded again: ${r.notAgain.join(", ") || "nothing"}`);
  for (const line of NOT_SHOWN) out(line);
  return r.verified ? 0 : 1;
}
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) process.exitCode = main(process.argv.slice(2));
