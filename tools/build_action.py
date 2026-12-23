#!/usr/bin/env python3
"""The GitHub Action's prebuilt probe (XC-294): action-dist/, so the Action installs and compiles nothing on the user's
runner.

The probe bundles third-party code, so it is built only inside a container image pinned by digest, with a pinned
esbuild, from ts/package-lock.json exactly (npm ci, no install scripts):

    action-dist/dist/src/probe.mjs        the probe CLI, one file (the same layout as ts/dist, so it finds its version)
    action-dist/package.json              name and version only
    action-dist/THIRD-PARTY-LICENSES      the licence text of every package in the bundle

    python3 tools/build_action.py           build action-dist/ (needs Docker)
    python3 tools/build_action.py --check   rebuild in the same image and exit 1 unless every file is byte for byte the
                                            committed one
    python3 tools/build_action.py --help    this text; it starts nothing
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "action-dist")
IMAGE = "node@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202"  # node:24-slim, linux/amd64
ESBUILD = "0.24.2"
FILES = ("dist/src/probe.mjs", "package.json", "THIRD-PARTY-LICENSES")

# Runs inside the container: /src is the repository (read-only), /out is written. No network after npm ci.
SCRIPT = f"""set -eu
cp -r /src/ts /work
cd /work
npm ci --ignore-scripts --no-audit --no-fund --silent
npx --yes tsc -p .
npm install --no-save --ignore-scripts --no-audit --no-fund --silent esbuild@{ESBUILD}
mkdir -p /out/dist/src
npx esbuild dist/src/cli.js --bundle --platform=node --format=esm --target=node20 --legal-comments=none \\
  --log-level=warning --metafile=/out/meta.json --outfile=/out/dist/src/probe.mjs \\
  --banner:js="import {{ createRequire as __cr }} from 'node:module'; const require = __cr(import.meta.url);"
node -e '
const fs = require("fs"), path = require("path");
const meta = JSON.parse(fs.readFileSync("/out/meta.json", "utf8"));
const pkgs = new Set();
for (const f of Object.keys(meta.inputs)) {{
  const m = f.match(/node_modules\\/((?:@[^/]+\\/)?[^/]+)\\//);
  if (m) pkgs.add(m[1]);
}}
let text = "Third-party packages bundled in action-dist/dist/src/probe.mjs, with their licence texts.\\n";
for (const p of [...pkgs].sort()) {{
  const dir = path.join("node_modules", p);
  const pj = JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf8"));
  const lic = fs.readdirSync(dir).filter((n) => /^(licen[cs]e|copying)/i.test(n)).sort();
  text += "\\n==== " + p + " " + pj.version + " (" + (pj.license || "see below") + ")\\n";
  text += lic.length ? fs.readFileSync(path.join(dir, lic[0]), "utf8").trim() + "\\n" : "(no licence file in the package)\\n";
}}
fs.writeFileSync("/out/THIRD-PARTY-LICENSES", text);
const ts = JSON.parse(fs.readFileSync("package.json", "utf8"));
fs.writeFileSync("/out/package.json", JSON.stringify({{ name: ts.name, version: ts.version, private: true }}, null, 1) + "\\n");
'
rm /out/meta.json
chown -R OWNER /out
"""


def build(out: str) -> None:
    if not shutil.which("docker"):
        raise SystemExit("build_action: Docker is needed: the probe bundles third-party code and is built only in "
                         "the pinned image")
    os.makedirs(out, exist_ok=True)
    # The container runs as root; on Linux the files it writes into /out would then be root's, and the caller (a CI
    # runner's user) could not delete its own scratch folder. The last step hands /out back to the caller.
    script = SCRIPT.replace("cp -r /src/ts /work", "cp -r /src/ts/. /work").replace(
        "chown -R OWNER /out", f"chown -R {os.getuid()}:{os.getgid()} /out")
    cmd = ["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{ROOT}:/src:ro", "-v", f"{out}:/out",
           "--tmpfs", "/work:exec", "-w", "/", IMAGE, "sh", "-c", script]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode:
        raise SystemExit(f"build_action: the build failed in {IMAGE}:\n{r.stderr[-2000:]}")


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0
    if argv not in ([], ["--check"]):   # a mistyped word must not start a build
        print("usage: python3 tools/build_action.py [--check | --help]", file=sys.stderr)
        return 2
    if "--check" in argv:
        # inside the repository, not the system temp folder: Docker Desktop shares the checkout, not /var/folders
        with tempfile.TemporaryDirectory(prefix=".action-check-", dir=ROOT) as d:
            build(d)
            stale = [f for f in FILES if not os.path.exists(os.path.join(OUT, f))
                     or open(os.path.join(OUT, f), "rb").read() != open(os.path.join(d, f), "rb").read()]
        for f in stale:
            print(f"build_action: action-dist/{f} is not what the pinned build makes: run python3 tools/build_action.py")
        # The Action runs the COMMITTED bundle: a file that is right on disk but left out of git (.gitignore's dist/ rule
        # did this once) is as bad as a stale one.
        untracked = [f for f in FILES if subprocess.run(["git", "-C", ROOT, "ls-files", "--error-unmatch",
                                                         f"action-dist/{f}"], capture_output=True).returncode != 0]
        for f in untracked:
            print(f"build_action: action-dist/{f} is not tracked by git: git add -f action-dist/{f}")
        stale += untracked
        if not stale:
            print(f"build_action: action-dist/ is byte for byte the pinned build ({len(FILES)} files)")
        return 1 if stale else 0
    build(OUT)
    print(f"build_action: wrote action-dist/ ({', '.join(FILES)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
