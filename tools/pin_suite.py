#!/usr/bin/env python3
"""Pin the suite release that listings are verified against (XC-168): matrix/queue/suite.json, read from git.

    python3 tools/pin_suite.py --tag vX.Y.Z [--root DIR]     write the pin from the tag
    python3 tools/pin_suite.py --check [--require-pinned] [--root DIR]

--tag resolves the tag to its commit and writes the tag, that commit, the version in the commit's pyproject.toml
(which must be the tag without its 'v') and the check ids of spec.CATALOG at that commit. It refuses a tag git does
not know and a commit without .github/workflows/conformance.yml, the reusable workflow listings are signed by.

--check reads git and passes on a null pin (tag, commit and version all null), printing 'not pinned'. On a set pin
it fails unless the tag resolves to the commit, .github/workflows/conformance.yml exists at that commit, the version
and the check ids equal that commit's, and, when .github/workflows/acceptance-listing.yml exists, every call it
makes to conformance.yml names the pinned tag. --require-pinned also fails on a null pin.

Nothing here reaches the network; git is read locally. CI fetches tags (fetch-depth: 0) before --check.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = "matrix/queue/suite.json"
WORKFLOW = ".github/workflows/conformance.yml"
ACCEPT = ".github/workflows/acceptance-listing.yml"
REPOSITORY = "atsp-protocol/x402-conformance"
TAG = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
CALL = re.compile(r"atsp-protocol/x402-conformance/\.github/workflows/conformance\.yml@([^\s'\"#]+)")
VERSION = re.compile(r'(?m)^version\s*=\s*"([^"]+)"\s*$')


class Refused(Exception):
    pass


def git(root: str, *args: str, binary: bool = False) -> bytes | str | None:
    """git's stdout, or None when git fails. stderr is dropped: it can quote a ref that was asked for."""
    p = subprocess.run(["git", "-C", root, *args], capture_output=True)
    if p.returncode != 0:
        return None
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def commit_of(root: str, tag: str) -> str | None:
    if not TAG.match(tag):
        return None
    out = git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    return str(out).strip() if out else None


def has_file(root: str, commit: str, path: str) -> bool:
    return git(root, "cat-file", "-e", f"{commit}:{path}") is not None


def version_at(root: str, commit: str) -> str | None:
    text = git(root, "show", f"{commit}:pyproject.toml")
    m = VERSION.search(str(text)) if text else None
    return m.group(1) if m else None


def checks_at(root: str, commit: str) -> list[str] | None:
    """The check ids of spec.CATALOG at the commit, in catalogue order. The catalogue is built with code, so the
    package at that commit is unpacked into a temporary directory and imported there in an isolated interpreter."""
    raw = git(root, "archive", "--format=tar", commit, "src/x402conf", binary=True)
    if not raw:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:  # type: ignore[arg-type]
            for m in tf.getmembers():
                if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                    return None
            tf.extractall(tmp, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        code = ("import json,sys; sys.path.insert(0, sys.argv[1]); from x402conf import spec; "
                "print(json.dumps([str(k) for k in spec.CATALOG]))")
        p = subprocess.run([sys.executable, "-I", "-c", code, os.path.join(tmp, "src")], capture_output=True, cwd=tmp)
    if p.returncode != 0:
        return None
    try:
        ids = json.loads(p.stdout)
    except ValueError:
        return None
    return ids if isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids) else None


def from_git(root: str, tag: str) -> dict[str, object]:
    commit = commit_of(root, tag)
    if not commit:
        raise Refused(f"no tag {tag!r} in this clone (a vX.Y.Z release tag; fetch tags first)")
    if not has_file(root, commit, WORKFLOW):
        raise Refused(f"{tag} ({commit}) has no {WORKFLOW}: listings cannot be signed by that release")
    version = version_at(root, commit)
    if version != tag[1:]:
        raise Refused(f"{tag} carries version {version!r} in pyproject.toml, not {tag[1:]!r}")
    checks = checks_at(root, commit)
    if not checks:
        raise Refused(f"cannot read spec.CATALOG at {tag} ({commit})")
    return {"tag": tag, "commit": commit, "version": version, "checks": checks}


def load_pin(root: str) -> dict[str, object]:
    try:
        with open(os.path.join(root, PIN), encoding="utf-8") as f:
            pin = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused(f"{PIN} is missing or not JSON") from e
    if not isinstance(pin, dict):
        raise Refused(f"{PIN} is not an object")
    return pin


def check(root: str, require: bool) -> str:
    pin = load_pin(root)
    keys = ("tag", "commit", "version")
    if all(pin.get(k) is None for k in keys):
        if require:
            raise Refused("not pinned: a suite release must be pinned (XC-169)")
        return "not pinned"
    if not all(isinstance(pin.get(k), str) and pin.get(k) for k in keys):
        raise Refused("the pin is partly set: tag, commit and version are all set or all null")
    if pin.get("repository") != REPOSITORY:
        raise Refused(f"the pin names repository {pin.get('repository')!r}, not {REPOSITORY}")
    tag = str(pin["tag"])
    want = from_git(root, tag)
    for k in ("commit", "version", "checks"):
        if pin.get(k) != want[k]:
            raise Refused(f"{PIN} {k} differs from git at {tag}")
    ap = os.path.join(root, ACCEPT)
    if os.path.isfile(ap):
        with open(ap, encoding="utf-8") as f:
            calls = CALL.findall(f.read())
        if not calls:
            raise Refused(f"{ACCEPT} does not call {REPOSITORY}/{WORKFLOW} at a tag")
        if any(c != tag for c in calls):
            raise Refused(f"{ACCEPT} calls conformance.yml at {sorted(set(calls) - {tag})}, not the pinned {tag}")
    return f"pinned {tag} at {want['commit']}: {len(want['checks'])} checks"  # type: ignore[arg-type]


def write(root: str, tag: str) -> str:
    pin = load_pin(root)
    pin.update(from_git(root, tag))
    pin["repository"] = REPOSITORY
    with open(os.path.join(root, PIN), "w", encoding="utf-8") as f:
        json.dump(pin, f, indent=1)
        f.write("\n")
    return f"pinned {tag} at {pin['commit']}"


def main(argv: list[str]) -> int:
    def val(flag: str) -> str | None:
        return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else None

    known = {"--tag", "--check", "--require-pinned", "--root"}
    flags = [a for a in argv if a.startswith("-")]
    if any(f not in known for f in flags) or any(argv.count(f) > 1 for f in known):
        print("pin_suite: unknown or repeated option", file=sys.stderr)
        return 2
    root = os.path.abspath(val("--root") or ROOT)
    try:
        if "--tag" in argv and "--check" not in argv and val("--tag"):
            print(f"pin_suite: {write(root, str(val('--tag')))}")
            return 0
        if "--check" in argv and "--tag" not in argv:
            print(f"pin_suite: {check(root, '--require-pinned' in argv)}")
            return 0
    except Refused as e:
        print(f"pin_suite: {e}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
