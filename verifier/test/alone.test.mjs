// XC-397: the verifier stands alone: Node's own modules, no path of the suite, one file in an empty folder.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, cpSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { builtinModules } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const VERIFIER = path.join(here, "..", "verify-bundle.mjs"), text = readFileSync(VERIFIER, "utf8");
/** Every module a text loads, however it loads it; a name that is made while it runs is returned as "?". */
const loads = (s) => [...s.matchAll(/\bfrom\s*["']([^"']+)["']|\bimport\s*["']([^"']+)["']|\b(?:import|require|createRequire|getBuiltinModule)\s*\(\s*(?:["']([^"']+)["']\s*\))?/g)]
  .map((m) => m[1] ?? m[2] ?? m[3] ?? "?");

test("the verifier imports only modules that come with node", () => {
  const found = loads(text);
  assert.ok(found.length >= 4, "it sees the imports");
  for (const name of found) assert.ok(name.startsWith("node:") && builtinModules.includes(name.slice(5)), name);
  assert.deepEqual(loads('import x from "x402"; const y = await import(z); import "./a.mjs"; require("b")'), ["x402", "?", "./a.mjs", "b"]);
});

test("the verifier names no path of the suite's code", () => {
  const paths = /x402conf\b|\bts\/|\bsrc\/|\btools\/|\bdist\b|\bagent\/|\.\.\/|\.py\b|\.ts\b/;
  assert.doesNotMatch(text, paths);
  for (const p of ['"../ts/dist/src/resource.js"', "src/x402conf/harness.py", "tools/name_guard.mjs"]) assert.match(p, paths);
});

test("it runs from a folder that holds nothing else", (t) => {
  const d = mkdtempSync(path.join(tmpdir(), "alone-")), b = mkdtempSync(path.join(tmpdir(), "bundle-"));
  t.after(() => { for (const x of [d, b]) rmSync(x, { recursive: true, force: true }); });
  copyFileSync(VERIFIER, path.join(d, "verify-bundle.mjs"));
  for (const name of ["good-v2", "bad-grade-lifted"]) {
    cpSync(path.join(here, "..", "fixtures", name), path.join(b, name), { recursive: true });
    const r = spawnSync(process.execPath, ["verify-bundle.mjs", path.join(b, name)], { cwd: d, env: {}, encoding: "utf8" });
    assert.equal(r.status, name.startsWith("good") ? 0 : 1, r.stdout + r.stderr);
  }
  assert.deepEqual(readdirSync(d), ["verify-bundle.mjs"]);
});
