// THE GATE ON THE PAGES: a file that a page or a fix text sends a reader to is played in the stories of money-stories.test.ts, or it stands here
// with the reason why it isn't. And a shop that is known to fail a story says at its head what a shop that sells takes in its place.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { CLIENT, files, NO_SHOP, OTHER_SCHEME } from "./shops.js";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url)), read = (p: string) => fs.readFileSync(path.join(ROOT, p), "utf8");
/** Shops that are played: every file of ts/example that is in no list of shops.ts, and these folders. */
const PLAYED = new Set(["examples/payment-record", "examples/express", "examples/hono", ...files.filter((f) => !(f in NO_SHOP) && !(f in OTHER_SCHEME)).map((f) => `ts/example/${f.replace(/\.js$/, ".ts")}`)]);
const SAME = "the same guard as examples/express; tests/test_examples_open_payment.py starts it and takes the guard out";
/** What is not played, each with its one reason. */
const NOT_PLAYED: Record<string, string> = {
  ...Object.fromEntries(Object.entries({ ...NO_SHOP, ...OTHER_SCHEME }).map(([f, why]) => [`ts/example/${f.replace(/\.js$/, ".ts")}`, why])),
  ...Object.fromEntries(fs.readdirSync(path.join(ROOT, "ts/example")).filter((f) => CLIENT.test(f.replace(/\.ts$/, ".js"))).map((f) => [`ts/example/${f}`, "a client: it buys"])),
  "examples/buyer": "it buys: tests/test_buyer_example.py", "examples/next": SAME, "examples/fastapi": SAME, "examples/flask": SAME, "examples/go": SAME,
  "examples/python": "the packages as the compatibility matrix measures them, no shop to copy", "examples/advertised": "a list of what a seller advertises: it never asks /settle",
};
function pages(dir = "docs"): string[] {
  return fs.readdirSync(path.join(ROOT, dir), { withFileTypes: true }).flatMap((e) => e.isDirectory() ? pages(`${dir}/${e.name}`) : /\.(md|txt|html)$/.test(e.name) ? [`${dir}/${e.name}`] : []);
}
/** The examples that a text names, as they stand in the lists: a file of ts/example, or a folder of examples/. */
export const named = (text: string): string[] => [...new Set([...text.matchAll(/\b(ts\/example\/[\w-]+\.ts|examples\/[\w-]+)/g)].map((m) => m[1]))];
const unknown = (names: string[]) => names.filter((n) => !PLAYED.has(n) && !(n in NOT_PLAYED));

test("every example a page names is in the stories or sells nothing", () => {
  const texts = ["README.md", "ts/README.md", "AGENTS.md", "src/x402conf/fix_texts.py", "ts/src/fix-texts.ts", ...pages().filter((p) => p !== "docs/INTERDEPENDENCY.md")];
  let seen = 0;
  for (const p of texts) {
    const there = named(read(p)).filter((n) => fs.existsSync(path.join(ROOT, n)));   // an old release's note may name a file that is gone
    seen += there.length;
    assert.deepEqual(unknown(there), [], `${p}: play it in money-stories.test.ts, or say here why not`);
  }
  assert.ok(seen > 40, `${seen} names`);
  for (const [n, why] of Object.entries(NOT_PLAYED)) assert.ok(why.length > 7 && fs.existsSync(path.join(ROOT, n)), `${n} is gone, or has no reason`);
});
test("a file that fails a story says so at its head, and the page says what not to copy", () => {
  const forgets = [...PLAYED].filter((n) => n.startsWith("ts/example/") && n !== "ts/example/crash-server.ts");   // crash-server.ts keeps its record in a file and fails none
  for (const n of forgets) assert.match(read(n).split("\n").slice(0, 34).join("\n"), /examples\/payment-record/, `${n}: its head names no shop to sell with`);
  for (const f of ["express", "hono"]) assert.match(read(`examples/${f}/server.mjs`).split("\n").slice(0, 3).join("\n"), /examples\/payment-record/, f);
  for (const s of read("docs/FIXES.md").split(/^(?=## )/m).slice(1)) {
    if (named(s).some((n) => forgets.includes(n))) assert.match(s, /examples\/payment-record/, s.split("\n")[0]);
  }
});
test("an example that stands in neither list is refused", () => {
  assert.deepEqual(unknown(named("see `ts/example/brand-new-server.ts` and examples/shiny/server.mjs, not `ts/example/crash-server.ts`")), ["ts/example/brand-new-server.ts", "examples/shiny"]);
});
