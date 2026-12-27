// npm test: every test file with node's own runner, then the ones that vitest runs. `npm test -- --run test/x.test.ts` runs the files that are named and no
// other one; a name that is no test file ends with 2. `--list` says what would run, and runs nothing.
// `--part I/N`, for CI: part I of N of the test files, 1 to N, without vitest's. The longest go first, each to the lightest part, so no two of them share one.
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Seconds at GitHub, 26 Dec 2026, of the files above 20 s: their tests added up, from the logs of the first runs of 2.2.0's pull request (no-word-everywhere: timed by
// hand). They only decide which part a file goes to: a wrong number makes a part slower, and a new file is in one all the same.
const SECONDS = {
  "cli-client": 503, "buyer-example": 315, "client-examples": 251, "first-steps": 212, "one-cause": 190, "refused-effects": 185, "all-flag": 177,
  "no-word-checks": 177, "chain-proof": 161, "money-stories": 149, "client-arrival": 145, "mcp-transport": 145, "mcp-seller": 143, "sound-projects":
  135, "id-elsewhere": 124, "no-word-everywhere-1": 121, "first-charge": 111, "no-word-everywhere-4": 106, "applies": 94, "client-said": 89,
  "one-balance": 85, "own-terms": 78, "client-trust": 75, "delivery": 70, "no-word-everywhere-3": 67, "probe": 67, "again-elsewhere-builds": 66,
  "block-depth": 60, "money-stories-pages": 57, "hardened-example": 56, "no-word-released": 55, "client-second-address": 52, "stored-answer": 52,
  "leaves-early": 50, "not-offered": 50, "signer": 49, "facilitator-command": 48, "no-word-everywhere-2": 48, "probe-post": 47, "client-ends-well":
  45, "c4-resume": 44, "facilitator-is": 44, "start-option": 44, "same-payment-hold": 40, "payments-between": 39, "delivery-r36": 38,
  "header-names-the-settlement": 38, "fix-texts-run": 37, "request-log": 35, "schemes": 35, "again-elsewhere": 33, "listed-networks": 33,
  "repeated-header": 32, "testing": 31, "mcp-hang": 30, "retry": 29, "resource": 28, "facilitator-env": 27, "client-run": 26, "mcp-own-terms": 24,
  "concurrency": 23, "seller-told": 23, "mcp-lost-answer": 22, "bought-time": 21, "c4-resume-limits": 21, "preempt": 21, "first-run": 20,
  "settles-this-payment": 20 };
const here = fileURLToPath(new URL(".", import.meta.url));
const run = (command, args) => { const r = spawnSync(command, args, { cwd: here, stdio: "inherit" }); if (r.status !== 0) process.exit(r.status ?? 1); };
const at = process.argv.indexOf("--part"), part = at < 0 ? null : /^([1-9]\d*)\/([1-9]\d*)$/.exec(process.argv[at + 1] ?? "");
if (at >= 0 && (!part || Number(part[1]) > Number(part[2]))) { console.error("npm test: --part takes I/N with I from 1 to N, such as 1/10"); process.exit(2); }
const named = process.argv.slice(2).filter((a, i) => a !== "--run" && a !== "--list" && (at < 0 || (i + 2 !== at && i + 2 !== at + 1)));
if (part && named.length) { console.error("npm test: --part takes all files, so none can be named beside it"); process.exit(2); }
const files = named.map((n) => n.match(/^(?:\.\/)?test\/([\w-]+)\.test\.ts$/)?.[1] ?? "").map((n) => `dist/test/${n}.test.js`);
const wrong = named.filter((_, i) => !existsSync(here + files[i]));
if (wrong.length) { console.error(`npm test: no such test file: ${wrong.join(", ")}`); process.exit(2); }
const all = () => readdirSync(here + "dist/test").filter((f) => f.endsWith(".test.js")).sort().map((f) => `dist/test/${f}`);
const dealt = (n) => {
  const parts = Array.from({ length: n }, () => ({ load: 0, files: [] })), took = (f) => SECONDS[f.slice("dist/test/".length, -".test.js".length)] ?? 1;
  for (const f of all().sort((a, b) => took(b) - took(a) || (a < b ? -1 : 1))) { const p = parts.reduce((x, y) => (y.load < x.load ? y : x)); p.files.push(f); p.load += took(f); }
  return parts.map((p) => p.files);
};
const chosen = named.length ? files : part ? dealt(Number(part[2]))[Number(part[1]) - 1] : all(), browser = !named.length && !part;
if (process.argv.includes("--list")) { console.log([...chosen, ...(browser ? ["vitest"] : [])].join("\n")); process.exit(0); }
run(process.execPath, ["--test", "--test-reporter=spec", ...chosen]);
if (browser) run(process.execPath, [here + "node_modules/vitest/vitest.mjs", "run", "--config", "vitest.config.mjs", "--passWithNoTests"]);
