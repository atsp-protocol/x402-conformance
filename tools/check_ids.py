"""Stable check ids (XC-53).

The catalogue in src/x402conf/spec.py is the source. This writes the ids list in
docs/check-ids.json, one object per id: profile, one-line property, spec basis, first
release and status. Other top-level keys, including checks, are left in place. An id that no release tag holds
is 'unreleased', or 'v<version>' while pyproject.toml's version has no tag yet (a release in preparation).
An id is never reused or removed. A change of meaning needs a new id. A deprecation
keeps the original property and is listed in CHANGELOG.md.

  python3 tools/check_ids.py
  python3 tools/check_ids.py --check --since v1.6.0

--check fails when the committed registry is stale, when an id published at the
--since tag is missing, or when that id's property changed without a deprecation entry.

A label ("profile") is held as the property is, with ONE narrow way through: a check that was called normative and rests on
no rule may lose that label, if we say so in public. Then the text is the same to the letter, its place in a listing is the
same, and docs/known-faults.json has exactly one entry on that label, which names every release that had it and no other, and
as mended_in a later one. --check prints a line for each such label. Anything else stays 'silent'.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from typing import Any

REGISTRY = "docs/check-ids.json"
SPEC = "src/x402conf/spec.py"
TAG = re.compile(r"v\d+\.\d+\.\d+")


def oneline(text: str) -> str:
    return " ".join(text.split())


def deprecation_mentioned(changelog: str, cid: str) -> bool:
    """A deprecation entry names the id and says it is deprecated."""
    word = re.compile(rf"\b{re.escape(cid)}\b")
    for line in changelog.splitlines():
        if word.search(line) and re.search(r"deprecat", line, re.I):
            return True
    return False


def numbers(release: str) -> tuple[int, ...]:
    return tuple(int(n) for n in release.split(".")) if re.fullmatch(r"\d+\.\d+\.\d+", release) else ()


def lowered(cid: str, was: dict[str, Any], now: dict[str, Any], had: list[str], faults: list[dict[str, Any]]) -> str | None:
    """The one entry of the known faults by which this label may go, or None: a check that claimed too much and says so.
    `had`: every release, by the tags, whose catalogue calls it normative."""
    if was.get("profile") != "normative" or now.get("profile") not in ("security-profile", "resilience"):
        return None
    if now.get("property") != oneline(str(was.get("basis") or "")) or now.get("listing", True) != was.get("listing", True):
        return None
    told = [e for e in faults if cid in e.get("where", []) and "called normative" in str(e.get("wrong"))]
    if len(told) != 1 or not had or sorted(told[0].get("releases", [])) != sorted(had):
        return None
    later = all(numbers(str(told[0].get("mended_in"))) > numbers(r) for r in had)
    return str(told[0]["id"]) if later else None


def meaning_problems(since: dict[str, dict[str, Any]], registry: list[dict[str, Any]], changelog: str,
                     label: Callable[[str, dict[str, Any], dict[str, Any]], str | None] = lambda *_: None) -> list[str]:
    """Removed id, reused id, or a property change with no deprecation entry.

    A reused id is the same id with a new property after a deprecation entry: the entry
    does not license a new meaning. A silent change is a new property with no entry.
    """
    by_id = {str(e.get("id")): e for e in registry}
    out: list[str] = []
    for cid, meta in since.items():
        if cid not in by_id:
            out.append(f"removed {cid}")
            continue
        got = by_id[cid]
        same = got.get("property") == oneline(str(meta.get("basis") or "")) and got.get("profile") == meta.get("profile")
        if same or label(cid, meta, got):
            continue
        if got.get("property") != oneline(str(meta.get("basis") or "")) and deprecation_mentioned(changelog, cid):
            out.append(f"reused {cid}")
        else:
            out.append(f"silent {cid}")
    return out


def _catalog_module(root: str) -> Any:
    sys.path.insert(0, os.path.join(root, "tools"))
    import interdeps  # noqa: E402

    return interdeps


def catalog_from_source(root: str, src: str) -> dict[str, dict[str, Any]]:
    """Parse a spec.py CATALOG the same way tools/interdeps.py does."""
    interdeps = _catalog_module(root)
    with tempfile.TemporaryDirectory() as d:
        dest = os.path.join(d, "src", "x402conf")
        os.makedirs(dest)
        with open(os.path.join(dest, "spec.py"), "w", encoding="utf-8") as f:
            f.write(src)
        return interdeps.catalog(d)


def catalog_at(root: str, rev: str) -> dict[str, dict[str, Any]]:
    try:
        src = subprocess.check_output(
            ["git", "-C", root, "show", f"{rev}:{SPEC}"], text=True, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return {}
    return catalog_from_source(root, src)


def current_catalog(root: str) -> dict[str, dict[str, Any]]:
    return _catalog_module(root).catalog(root)


def release_tags(root: str) -> list[str]:
    raw = subprocess.check_output(["git", "-C", root, "tag", "-l", "v[0-9]*"], text=True)
    tags = [t for t in raw.split() if TAG.fullmatch(t)]

    def key(tag: str) -> tuple[int, ...]:
        return tuple(int(p) for p in tag[1:].split("."))

    return sorted(set(tags), key=key)


def pending_release(root: str, tags: list[str]) -> str | None:
    """The release in preparation: 'v<version>' when pyproject.toml's version has no tag yet, else None. The release
    pull request sets that version before the owner tags it, so the tag's own tree names its new ids as released in it,
    and regenerating after the tag gives the same value."""
    with open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as f:
        m = re.search(r'^version = "(\d+\.\d+\.\d+)"', f.read(), re.M)
    if not m:
        return None
    if not tags:
        # a clone without tags (shallow, a tarball) would name every id for this version: refuse, never guess
        raise SystemExit("check_ids: no release tags in this clone: fetch the tags (git fetch --tags) and run again")
    tag = "v" + m.group(1)

    def key(t: str) -> tuple[int, ...]:
        return tuple(int(p) for p in t[1:].split("."))

    if tag in tags or key(tag) < key(tags[-1]):
        return None  # a tagged version, or one older than the newest release: nothing is in preparation
    return tag


def first_releases(root: str, current: dict[str, dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    tags = release_tags(root)
    for tag in tags:
        for cid in catalog_at(root, tag):
            found.setdefault(cid, tag)
    pending = pending_release(root, tags)
    for cid in current:
        found.setdefault(cid, pending or "unreleased")
    return found


def called_normative(root: str, cid: str) -> list[str]:
    """Every release, by the tags, whose catalogue calls this check normative."""
    return [tag[1:] for tag in release_tags(root) if catalog_at(root, tag).get(cid, {}).get("profile") == "normative"]


def make_entry(cid: str, meta: dict[str, Any], first: str, status: str) -> dict[str, str]:
    basis = oneline(str(meta.get("basis") or ""))
    return {
        "id": cid,
        "profile": str(meta.get("profile") or ""),
        "property": basis,
        "basis": basis,
        "first_release": first,
        "status": status,
        **({"listing": False} if meta.get("listing") is False else {}),   # XC-345: it decides no listing
    }


def build_registry(current: dict[str, dict[str, Any]], since: dict[str, dict[str, Any]],
                   first: dict[str, str]) -> list[dict[str, str]]:
    # a check with a follower still runs, and the register calls it deprecated (XC-398)
    out = [make_entry(cid, meta, first.get(cid, "unreleased"), "deprecated" if meta.get("deprecated") else "active")
           for cid, meta in current.items()]
    for cid, meta in since.items():
        if cid not in current:
            out.append(make_entry(cid, meta, first.get(cid, "unreleased"), "deprecated"))
    return out


def read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_registry(path: str, ids: list[dict[str, str]]) -> None:
    existing: dict[str, Any] = {}
    if os.path.isfile(path):
        loaded = read_json(path)
        if not isinstance(loaded, dict):
            raise SystemExit(f"{path} is not a JSON object; refusing to replace it")
        existing = loaded
    existing["ids"] = ids
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2)
        f.write("\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Write or check the stable check-id registry.")
    p.add_argument("--check", action="store_true", help="fail if the registry is stale or an id changed meaning")
    p.add_argument("--since", default="",
                   help="release tag whose published ids must still match, e.g. v1.6.0; latest: the newest one")
    p.add_argument("--root", default=".")
    args = p.parse_args(argv)
    root = os.path.abspath(args.root)
    current = current_catalog(root)
    since: dict[str, dict[str, Any]] = {}
    if args.since == "latest":
        tags = release_tags(root)
        if not tags:
            print("no release tags in this clone: fetch the tags (git fetch --tags) and run again")
            return 1
        args.since = tags[-1]
    if args.since:
        if subprocess.call(
                ["git", "-C", root, "rev-parse", "--verify", "--quiet", args.since + "^{commit}"],
                stdout=subprocess.DEVNULL) != 0:
            print(f"tag {args.since} is not in this clone")
            return 1
        since = catalog_at(root, args.since)
    if not args.check:
        if not args.since:
            print("pass --since so first_release is taken from the tags")
            return 1
        ids = build_registry(current, since, first_releases(root, current))
        write_registry(os.path.join(root, REGISTRY), ids)
        print(f"wrote {len(ids)} ids to {REGISTRY}")
        return 0
    path = os.path.join(root, REGISTRY)
    if not os.path.isfile(path):
        print(f"missing {REGISTRY}")
        return 1
    committed = read_json(path).get("ids")
    expected = build_registry(current, since, first_releases(root, current))
    problems: list[str] = []
    if committed != expected:
        problems.append(f"stale {REGISTRY}")
    if args.since:
        changelog = open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8").read()
        list_of_faults = os.path.join(root, "docs", "known-faults.json")
        faults = read_json(list_of_faults)["entries"] if os.path.isfile(list_of_faults) else []   # none told: no way through
        said: list[str] = []

        def label(cid: str, was: dict[str, Any], now: dict[str, Any]) -> str | None:
            if was.get("profile") == now.get("profile"):
                return None
            by = lowered(cid, was, now, called_normative(root, cid), faults)
            if by:
                said.append(f"label of {cid}: {was['profile']} to {now['profile']}, {by}")
            return by

        problems.extend(meaning_problems(since, committed or [], changelog, label))
        print("\n".join(said), end="\n" if said else "")
    if problems:
        print("\n".join(problems))
        return 1
    print(f"ok {len(expected)} ids")
    return 0


if __name__ == "__main__":
    sys.exit(main())
