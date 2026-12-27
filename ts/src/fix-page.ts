// XC-473: where the fix texts of THIS release stand. src/x402conf/fix_page.py is its twin and says why.
// A released build leads to the project site's page of its own release; a build between two releases, or one that can't tell, to main.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { OURS } from "./source-commit.js";

export const MAIN = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md";
export const SITE = "https://atsp-protocol.github.io/x402-conformance/fixes/";
const HERE = dirname(fileURLToPath(import.meta.url));   // ts/dist/src in a checkout, action-dist/dist/src in the Action, dist/src in the package
const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

/** Whether a tree of this repository holds nothing that waits for a release; null when it is no such tree. */
export function treeIsReleased(root: string): boolean | null {
  if (![...OURS, "CHANGELOG.md"].every((f) => existsSync(join(root, f)))) return null;
  const dir = join(root, "changes");
  if (existsSync(dir) && readdirSync(dir).some((f) => f.endsWith(".md"))) return false;
  const parts = readFileSync(join(root, "CHANGELOG.md"), "utf8").split(/^## /m), waits = parts.find((p) => /^Unreleased[ \t]*\n/.test(p));
  return !(waits && waits.slice(waits.indexOf("\n")).trim()) && parts.some((p) => p.split(/\s/)[0] === VERSION);
}

export function released(here: string = HERE): boolean {
  try {
    const tree = treeIsReleased(resolve(here, "../../.."));
    if (tree !== null) return tree;
  } catch { return false; }
  for (const p of [join(here, "source-commit.txt"), resolve(here, "../../src/source-commit.txt")]) {
    try { return readFileSync(p, "utf8").split(/\s+/).includes("released"); } catch { /* not there */ }
  }
  return false;
}

/** The page of the fix texts, without an anchor. */
export const FIXES: string = released() ? `${SITE}${VERSION}/` : MAIN;
export const fixUrl = (id: string): string => `${FIXES}#${id.toLowerCase()}`;
