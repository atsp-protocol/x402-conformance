// The commit this copy of the suite was built from (XC-387), or null: the same rule as src/x402conf/source_commit.py.
// In a checkout of this repository git says it and a file left from a build is not read; with uncommitted changes to
// tracked files it is null. An installed package mostly stands inside its user's own repository, so git counts only where
// this package's own source is tracked at its own place. Elsewhere the file tools/source_commit.py wrote is read.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SHA = /^[0-9a-f]{40}$/;
export const OURS = ["src/x402conf/source_commit.py", "tools/source_commit.py", "ts/src/source-commit.ts"];
const HERE = dirname(fileURLToPath(import.meta.url));   // ts/dist/src in a checkout, dist/src in the package

function git(root: string, ...args: string[]): string | null {
  // `git status` would refresh the index, a write under the user's lock; without optional locks it only reads
  const env = { ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("GIT_"))), GIT_OPTIONAL_LOCKS: "0" };
  try {
    return execFileSync("git", ["-C", root, ...args], { env, encoding: "utf8", timeout: 20_000, stdio: ["ignore", "pipe", "ignore"] });
  } catch { return null; }
}

export function sourceCommit(here: string = HERE): string | null {
  const root = resolve(here, "../../..");
  if (git(root, "rev-parse", "--show-prefix") === "\n" && git(root, "ls-files", "--error-unmatch", "--", ...OURS) !== null) {
    const head = git(root, "rev-parse", "HEAD")?.trim() ?? "";
    return SHA.test(head) && git(root, "status", "--porcelain", "--untracked-files=no") === "" ? head : null;
  }
  // the package has the file beside this module; the hosted image is built from ts/src and has it there
  for (const p of [join(here, "source-commit.txt"), resolve(here, "../../src/source-commit.txt")]) {
    try {
      const text = readFileSync(p, "utf8").trim().split(/\s+/)[0];   // a second word says whether it is a release (fix-page.ts)
      return SHA.test(text) ? text : null;
    } catch { /* not there */ }
  }
  return null;
}
