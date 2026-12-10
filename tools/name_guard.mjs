#!/usr/bin/env node
// name_guard: run `node --test` for named tests and fail unless each named test really ran and passed (XC-151).
//
//   node tools/name_guard.mjs <test file>... <alternative>...         (paths as node --test takes them)
//   node tools/name_guard.mjs <test file>... -- <alternative>...      (the same; '--' is optional)
//   node tools/name_guard.mjs --self-test
//
// The test files are the leading arguments that end in .js, .mjs or .cjs; every argument after them is an alternative.
// Each <alternative> is one JavaScript regular expression for a test's own name, with no unescaped '|' in it: write
// '^C5 (a|b)' as two alternatives, '^C5 a' and '^C5 b', so that each one must match on its own.
//
// It runs node --test once, with the TAP reporter and one --test-name-pattern per alternative, and exits 0 only if:
//   - node --test exited 0;
//   - every alternative matches the own name of at least one passing TEST (a leaf; describe blocks are suites and do
//     not count), not marked SKIP or TODO, and not the file-level line node prints for a file in which nothing matched;
//   - no test whose own name matches an alternative failed.
// Otherwise it exits 1 and names each alternative that matched nothing; 2 on a usage error.
//
// Why: `node --test --test-name-pattern=<p>` exits 0 when <p> matches no test at all (the file itself is reported as one
// passing test), so a verifier written that way passes on a base where the tests do not exist yet (XC-128 / XC-129,
// 10 Dec 2026). An alternation passes when only one branch matches. Node reports a matching describe block as a pass and
// runs all of its children, matched or not.
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** Parse node's TAP output into result lines: { ok, name, directive, kind, indent }. */
export function parseTap(text) {
  const lines = text.split("\n");
  const out = [];
  let prev = null; // the previous TAP line that is not YAML, a comment or blank
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const m = raw.match(/^(\s*)(not ok|ok) \d+ - (.*)$/);
    if (m) {
      const indent = m[1].length;
      let name = m[3];
      let directive = null;
      const d = name.match(/^(.*?) # (SKIP|TODO)\b.*$/i);
      if (d) { name = d[1]; directive = d[2].toUpperCase(); }
      name = name.replace(/\\#/g, "#");
      // A suite's own result line follows its children's plan line ('1..n') at a deeper indent; a test's follows its
      // own '# Subtest:' line. The YAML 'type:' field, when node writes it, must agree.
      let kind = prev && prev.plan && prev.indent > indent ? "suite" : "test";
      for (let j = i + 1; j < lines.length && j < i + 6; j++) {
        const t = lines[j].match(/^\s*type: '(suite|test)'/);
        if (t) { if (t[1] !== kind) kind = t[1]; break; }
        if (/^\s*(not ok|ok) \d+ - /.test(lines[j])) break;
      }
      out.push({ ok: m[2] === "ok", name, directive, kind, indent });
      prev = { plan: false, indent };
      continue;
    }
    const p = raw.match(/^(\s*)\d+\.\.\d+\s*$/);
    if (p) { prev = { plan: true, indent: p[1].length }; continue; }
    if (/^\s*# Subtest:/.test(raw)) prev = { plan: false, indent: raw.match(/^\s*/)[0].length };
  }
  return out;
}

/** Judge a run: { pass, counts: {alt: n}, failed: [names], reasons: [...] }. */
export function judge(tapText, nodeStatus, files, alts) {
  const results = parseTap(tapText);
  const fileNames = new Set(files.flatMap((f) => [f, path.resolve(f), path.basename(f)]));
  const res = alts.map((a) => new RegExp(a));
  const counts = Object.fromEntries(alts.map((a) => [a, 0]));
  const failed = [];
  for (const r of results) {
    if (r.kind !== "test" || r.directive) continue;
    if (fileNames.has(r.name) || /\.(m|c)?js$/.test(r.name)) continue; // the file-level line
    const hit = res.map((re, k) => (re.test(r.name) ? alts[k] : null)).filter(Boolean);
    if (!hit.length) continue;
    if (r.ok) for (const a of hit) counts[a]++;
    else failed.push(r.name);
  }
  const reasons = [];
  if (nodeStatus !== 0) reasons.push(`node --test exited ${nodeStatus}`);
  for (const a of alts) if (counts[a] === 0) reasons.push(`no passing test matches ${JSON.stringify(a)}`);
  for (const n of failed) reasons.push(`a matching test failed: ${JSON.stringify(n)}`);
  return { pass: reasons.length === 0, counts, failed, reasons };
}

function usage(msg) {
  console.error(`name_guard: ${msg}\nusage: node tools/name_guard.mjs <test file>... [--] <alternative>...  |  --self-test`);
  return 2;
}

export function run(argv, { cwd = process.cwd(), quiet = false } = {}) {
  let files, alts;
  const sep = argv.indexOf("--");
  if (sep >= 0) { files = argv.slice(0, sep); alts = argv.slice(sep + 1); }
  else {
    let k = 0;
    while (k < argv.length && /\.(m|c)?js$/.test(argv[k])) k++;
    files = argv.slice(0, k); alts = argv.slice(k);
  }
  if (!files.length || !alts.length) return usage("give at least one test file (.js, .mjs or .cjs), then at least one alternative");
  for (const a of alts) {
    if (/(^|[^\\])\|/.test(a)) return usage(`alternative ${JSON.stringify(a)} contains '|': give each branch as its own alternative`);
    try { new RegExp(a); } catch (e) { return usage(`alternative ${JSON.stringify(a)} is not a valid regular expression: ${e.message}`); }
  }
  const args = ["--test", "--test-reporter=tap", ...alts.flatMap((a) => ["--test-name-pattern", a]), ...files];
  const r = spawnSync(process.execPath, args, { cwd, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  const v = judge(r.stdout || "", r.status ?? 1, files, alts);
  if (!quiet) {
    for (const a of alts) console.log(`${v.counts[a] > 0 ? "ok  " : "FAIL"} ${v.counts[a]} passing test(s) match ${JSON.stringify(a)}`);
    for (const reason of v.reasons) console.log(`name_guard: ${reason}`);
    console.log(`name_guard: ${v.pass ? "PASS" : "FAIL"}`);
  }
  return v.pass ? 0 : 1;
}

// Planted reds and one green, each on its own temporary test file. Exits 0 only if every case gives its expected code.
function selfTest() {
  const dir = mkdtempSync(path.join(tmpdir(), "name-guard-"));
  const file = (name, body) => { const f = path.join(dir, name); writeFileSync(f, `import { test, describe } from "node:test";\n${body}\n`); return f; };
  const good = file("good.test.mjs", `test("C5 alpha", () => {}); test("C5 beta", () => {});`);
  const suite = file("suite.test.mjs", `describe("C5 suite", () => { test("inner one", () => {}); });`);
  const skip = file("skip.test.mjs", `test("C5 skipped", { skip: true }, () => {}); test("C5 todo", { todo: true }, () => {});`);
  const bad = file("bad.test.mjs", `test("C5 alpha", () => {}); test("C5 broken", () => { throw new Error("planted"); });`);
  const cases = [
    ["green: both alternatives match a passing test", [good, "--", "^C5 alpha$", "^C5 beta$"], 0],
    ["green: the same without '--'", [good, "^C5 alpha$", "^C5 beta$"], 0],
    ["red: the same without '--', one alternative matching nothing", [good, "^C5 alpha$", "^C5 gamma$"], 1],
    ["red: an alternative matches no test (node --test alone exits 0 here)", [good, "--", "^C5 gamma$"], 1],
    ["red: one alternative of two matches nothing", [good, "--", "^C5 alpha$", "^C5 gamma$"], 1],
    ["red: only a describe block matches (its child's name does not)", [suite, "--", "^C5 suite$"], 1],
    ["red: only SKIP and TODO tests match", [skip, "--", "^C5 skipped$", "^C5 todo$"], 1],
    ["red: a matching test fails", [bad, "--", "^C5 alpha$", "^C5 broken$"], 1],
    ["usage: '|' inside an alternative", [good, "--", "^C5 (alpha|beta)$"], 2],
    ["usage: no alternative given", [good, "--"], 2],
    ["usage: no test file given", ["^C5 alpha$"], 2],
  ];
  let bad_ = 0;
  for (const [what, argv, want] of cases) {
    const got = run(argv, { quiet: true });
    console.log(`${got === want ? "ok  " : "FAIL"} ${what} (exit ${got}, want ${want})`);
    if (got !== want) bad_++;
  }
  rmSync(dir, { recursive: true, force: true });
  console.log(`name_guard self-test: ${bad_ ? "FAIL" : "PASS"} (${cases.length} cases)`);
  return bad_ ? 1 : 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2);
  process.exit(argv[0] === "--self-test" ? selfTest() : run(argv));
}
