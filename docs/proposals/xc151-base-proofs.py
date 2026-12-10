# Usage: python3 docs/proposals/xc151-base-proofs.py
#   (from a clone with ts/node_modules installed; PYBIN = a Python with pyyaml)
# Runs each rewritten verifier (and the old one) on the base commit before its feature and on the feature commit.
import json
import os
import shutil
import subprocess
import sys

R = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
W = os.environ.get("WT", "/tmp/xc151-worktrees")
GUARD = os.path.join(R, "tools/name_guard.mjs")
PY = os.environ.get("PYBIN", os.path.dirname(sys.executable))
add = json.load(open(os.path.join(R, "docs/proposals/contract-addendum-xc151-name-guard.json")))
ver = {c["field"][9:-10]: (c["from"]["cmd"], c["to"]["cmd"]) for c in add["changes"] if c["field"].endswith(".verifier")}
ext = {  # unsigned: new text only (old text is in their own files)
    "XC-131-AC05": (
        None,
        "cd ts && npx tsc -p . && node ../tools/name_guard.mjs dist/test/client-content.test.js -- "
        "'^C5 fetch-level not applicable' '^C5 fetch-level with a parse layer passes' "
        "'^C5 fetch-level undeclared fails'",
    ),
    "XC-134-AC02": (
        "cd ts && node --test --test-name-pattern='^paced fetch records status' dist/test/pace.test.js",
        "cd ts && node ../tools/name_guard.mjs dist/test/pace.test.js -- '^paced fetch records status'",
    ),
    "XC-136-AC01": (
        "cd ts && node --test --test-name-pattern='^payment-identifier not declared' "
        "dist/test/concurrency.test.js dist/test/retry.test.js",
        "cd ts && node ../tools/name_guard.mjs dist/test/concurrency.test.js dist/test/retry.test.js -- "
        "'^payment-identifier not declared: R12 ' '^payment-identifier not declared: R13 ' "
        "'^payment-identifier not declared: R20a ' '^payment-identifier not declared: R20c '",
    ),
    "XC-137-AC01": (
        "cd ts && node --test --test-name-pattern='^R18 decoded PAYMENT-RESPONSE' dist/test/pending.test.js",
        "cd ts && node ../tools/name_guard.mjs dist/test/pending.test.js -- '^R18 decoded PAYMENT-RESPONSE'",
    ),
}
ver.update(ext)
plan = [  # (criteria, base, feature or None)
    (["XC-128-AC01", "XC-128-AC03"], "175a1d75", "d48488a"),
    (["XC-130-AC01"], "4e2aabb1", "df14c15"),
    (["XC-129-AC01", "XC-129-AC02"], "d48488a", "f3648a2"),
    (["XC-131-AC02", "XC-131-AC03", "XC-131-AC04"], "f3648a2", "xc-131-c5-payment-required-content"),
    (["XC-131-AC05", "XC-134-AC02", "XC-136-AC01", "XC-137-AC01"], "f3648a2", None),
]


def strip(cmd):  # the build is done once per worktree; the guard comes from the XC-151 branch
    cmd = cmd.replace("npm ci --silent && npx tsc -p . && ", "").replace("npx tsc -p . && ", "")
    return cmd.replace("../tools/name_guard.mjs", GUARD)


built = {}


def tree(ref):
    if ref in built:
        return built[ref]
    d = os.path.join(W, ref.replace("/", "_")[:20])
    shutil.rmtree(d, ignore_errors=True)
    subprocess.run(["git", "-C", R, "worktree", "add", "-f", "--detach", d, ref], check=True, capture_output=True)
    os.symlink(os.path.join(R, "ts/node_modules"), os.path.join(d, "ts/node_modules"))
    b = subprocess.run("cd ts && npx tsc -p .", shell=True, cwd=d, capture_output=True, text=True)
    sha = subprocess.run(["git", "-C", d, "rev-parse", "--short=8", "HEAD"], capture_output=True, text=True).stdout.strip()
    built[ref] = (d, sha, b.returncode)
    return built[ref]


def rc(cmd, d):
    env = dict(os.environ, PATH=PY + ":" + os.environ["PATH"])
    return subprocess.run(strip(cmd), shell=True, cwd=d, capture_output=True, text=True, env=env).returncode


rows = []
for crits, base, feat in plan:
    for ref, want_new in ((base, "FAIL"), (feat, "PASS")):
        if ref is None:
            continue
        d, sha, brc = tree(ref)
        for c in crits:
            old, new = ver[c]
            o = rc(old, d) if old else None
            n = rc(new, d)
            got = "PASS" if n == 0 else "FAIL"
            old_res = "-" if o is None else ("PASS" if o == 0 else "FAIL")
            role = "base" if ref == base else "feature"
            rows.append((c, sha, role, old_res, got, want_new, "ok" if got == want_new else "WRONG", brc))
for d, _, _ in built.values():
    subprocess.run(["git", "-C", R, "worktree", "remove", "--force", d], capture_output=True)
print("| criterion | commit | role | old verifier | new verifier | expected | |")
print("| --- | --- | --- | --- | --- | --- | --- |")
for r in rows:
    tsc = "" if r[7] == 0 else " (tsc rc " + str(r[7]) + ")"
    print(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]}{tsc} |")
sys.exit(1 if any(r[6] != "ok" for r in rows) else 0)
