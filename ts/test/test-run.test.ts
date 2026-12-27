// npm test: with a file it runs that file alone, and without one every test file and vitest's.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const TS = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const { NODE_TEST_CONTEXT: _inside, ...env } = process.env;   // a run inside a run would report to this one
const npmTest = (...args: string[]) => { const r = spawnSync(process.execPath, [path.join(TS, "test-run.mjs"), ...args], { cwd: TS, env, encoding: "utf8" }); return { code: r.status, out: r.stdout, err: r.stderr }; };

test("npm test runs the named file alone, everything without a name, and refuses a name that is no test file", () => {
  assert.match(JSON.parse(readFileSync(path.join(TS, "package.json"), "utf8")).scripts.test, /^tsc -p \. && node test-run\.mjs$/);
  const files = readdirSync(path.join(TS, "dist/test")).filter((f) => f.endsWith(".test.js")).sort().map((f) => `dist/test/${f}`);
  assert.deepEqual(npmTest("--list").out.trim().split("\n"), [...files, "vitest"]);
  assert.ok(files.length > 150);
  assert.equal(npmTest("--list", "--run", "test/pay-to-form.test.ts").out, "dist/test/pay-to-form.test.js\n");
  const one = npmTest("--run", "test/pay-to-form.test.ts");
  assert.equal(one.code, 0, one.out + one.err);
  assert.match(one.out, /tests [1-9]\d*\n/);
  for (const wrong of ["test/none.test.ts", "none", "../package.json"]) {
    const r = npmTest("--run", wrong);
    assert.deepEqual([r.code, r.out, r.err], [2, "", `npm test: no such test file: ${wrong}\n`]);
  }
});
test("npm test in parts: every file in exactly one, none left empty, the two longest never together, and a part that is none is refused", () => {
  const files = npmTest("--list").out.trim().split("\n").filter((f) => f !== "vitest");
  for (const n of [1, 4, 10]) {
    const parts = Array.from({ length: n }, (_, i) => npmTest("--list", "--part", `${i + 1}/${n}`).out.trim().split("\n"));
    assert.deepEqual(parts.flat().sort(), files, `${n} parts`);
    assert.ok(parts.every((p) => p.length > 0));
    if (n > 1) assert.ok(!parts.some((p) => p.includes("dist/test/cli-client.test.js") && p.includes("dist/test/buyer-example.test.js")), `${n} parts`);
  }
  for (const wrong of ["0/4", "5/4", "1", "a/b", ""]) assert.deepEqual([npmTest("--list", "--part", wrong).code, npmTest("--list", "--part", wrong).out], [2, ""], wrong);
  assert.equal(npmTest("--part", "1/4", "--run", "test/pay-to-form.test.ts").code, 2);
});
