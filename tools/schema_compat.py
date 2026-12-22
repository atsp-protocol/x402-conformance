#!/usr/bin/env python3
"""What a reader built for one version of a machine-readable file may assume of the next (XC-385).

    python3 tools/schema_compat.py --check          compare every schema file under agent/schemas/ and corpus/ with the
                                                    same file at the last release tag, and hold agent/compat.json to them
    python3 tools/schema_compat.py --docs           write docs/COMPATIBILITY.md from agent/compat.json
    python3 tools/schema_compat.py --docs --check   exit 1 when that page is missing or stale

The rule is data in agent/compat.json and prose in the page written from it. Inside one major version (the number after
the last "/" of a format's name) a schema file may gain an optional property and nothing else that this tool can see:
it fails on a removed property, a changed type, a removed enumeration value (a const is an enumeration of one) and a
newly required property. A higher major number allows all four, and then the file's row in agent/compat.json names the
oldest version a current reader still reads.

The last release tag is the one matrix/queue/suite.json names, read with git show; a checkout without that tag is an
error (exit 2), never a pass. Exit 1: at least one problem, each on its own line."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf.discovery import Validator  # noqa: E402

TABLE = "agent/compat.json"
TABLE_SCHEMA = "agent/schemas/compat.schema.json"
PAGE = "docs/COMPATIBILITY.md"
PIN = "matrix/queue/suite.json"
FOLDERS = ("agent/schemas", "corpus")
NAME = re.compile(r"^(?P<name>[a-z0-9.-]+)/(?P<major>[1-9][0-9]*)$")
# The keywords under which a schema holds further schemas: by name, in a list, or one.
NAMED, LISTED = ("patternProperties",), ("oneOf", "anyOf", "allOf")
SINGLE = ("items", "then", "else")
# Keywords that can only ask more of a file. A schema that gains one, or changes one, may refuse a file it took before.
GAINED = (*LISTED, *SINGLE, "if", "not", "dependentRequired", "dependentSchemas", "dependencies", "propertyNames", "contains",
          "prefixItems", *NAMED)
WHOLE = ("if", "not", "dependentRequired", "dependentSchemas", "dependencies", "propertyNames", "contains", "prefixItems")
OPEN = ("additionalProperties", "unevaluatedProperties")
Schema = dict[str, Any]


class NoTag(Exception):
    """The release tag is not in this checkout, so there is nothing to compare with."""


def load(root: str, rel: str) -> Any:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return json.load(f)


def schema_files(root: str = ROOT) -> list[str]:
    """Every schema file under the two folders, by its path in the repository."""
    out = []
    for folder in FOLDERS:
        for at, _dirs, names in os.walk(os.path.join(root, folder)):
            out += [os.path.relpath(os.path.join(at, n), root).replace(os.sep, "/") for n in names
                    if n.endswith(".schema.json")]
    return sorted(out)


def fmt(schema: Schema) -> tuple[str, int]:
    """(name, major) of the format a schema describes, from the const of its own "schema" member."""
    const = ((schema.get("properties") or {}).get("schema") or {}).get("const")
    m = NAME.match(const) if isinstance(const, str) else None
    if not m:
        raise ValueError('its "schema" member has no const of the form name/N')
    return m["name"], int(m["major"])


def _resolve(s: Any, root: Schema) -> Schema:
    """The schema a $ref of the same document points at; anything that is no object is a schema that says nothing."""
    seen = set()
    while isinstance(s, dict) and isinstance(s.get("$ref"), str) and s["$ref"].startswith("#/") and s["$ref"] not in seen:
        seen.add(s["$ref"])
        at: Any = root
        for part in s["$ref"][2:].split("/"):
            at = at.get(part.replace("~1", "/").replace("~0", "~"), {}) if isinstance(at, dict) else {}
        s = {**at, **{k: v for k, v in s.items() if k != "$ref"}} if isinstance(at, dict) else {}
    return s if isinstance(s, dict) else {}


def _types(s: Schema) -> list[str] | None:
    t = s.get("type")
    return sorted([t] if isinstance(t, str) else t) if t is not None else None


def _values(s: Schema) -> list[str] | None:
    if "const" in s:
        return [json.dumps(s["const"], sort_keys=True)]
    return [json.dumps(v, sort_keys=True) for v in s["enum"]] if isinstance(s.get("enum"), list) else None


def breaks(old: Any, new: Any, old_root: Schema, new_root: Schema, at: str = "",
           seen: frozenset[tuple[str, str]] = frozenset()) -> list[str]:
    """What `new` takes from a reader or writer built for `old`, one line each."""
    ref = (str(old.get("$ref")) if isinstance(old, dict) else "", str(new.get("$ref")) if isinstance(new, dict) else "")
    if ref != ("None", "None") and ref in seen:   # a schema that holds itself was compared on the way here
        return []
    seen = seen | {ref}
    here = at or "the document"
    if new is False:
        return [] if old is False else [f"{here}: no value is allowed any more"]
    old, new = _resolve(old, old_root), _resolve(new, new_root)
    out: list[str] = []
    if _types(old) != _types(new):
        out.append(f"{here}: the type changed from {_types(old) or 'any'} to {_types(new) or 'any'}")
    was, now = _values(old), _values(new)
    if now is not None and at != "/schema":   # the format's own name is what the major number is read from
        if was is None:
            out.append(f"{here}: any value was allowed, and now only {', '.join(now)}")
        else:
            out += [f"{here}: the value {v} was removed" for v in was if v not in now]
    props, after = old.get("properties") or {}, new.get("properties") or {}
    out += [f"{at}/{p}: the property was removed" for p in props if p not in after]
    out += [f"{at}/{p}: the property is newly required" for p in new.get("required") or []
            if p not in (old.get("required") or [])]
    for p in props:
        if p in after:
            out += breaks(props[p], after[p], old_root, new_root, f"{at}/{p}", seen)
    # a requirement can come in by another door than `required`: a new condition, a new part of allOf, a closed object
    out += [f"{here}: {k} is new, and may refuse what was allowed" for k in GAINED if k in new and k not in old]
    out += [f"{here}: {k} changed, and may refuse what was allowed" for k in WHOLE
            if k in old and k in new and old[k] != new[k]]
    if "allOf" in old and len(new.get("allOf") or []) > len(old["allOf"]):
        out.append(f"{here}: allOf has a new part, and may refuse what was allowed")
    for k in OPEN:
        was_open, is_open = old.get(k, True) in (True, {}), new.get(k, True) in (True, {})
        if was_open and not is_open:
            out.append(f"{here}: a member the schema does not name was allowed ({k}), and now is refused or held to a form")
        elif not was_open and not is_open:
            out += breaks(old[k], new[k], old_root, new_root, f"{at}/{k}", seen)
    for k in NAMED:
        for n in (old.get(k) or {}):
            if n in (new.get(k) or {}):   # a definition ($defs) is compared where it is used
                out += breaks(old[k][n], new[k][n], old_root, new_root, f"{at}/{n}", seen)
    for k in SINGLE:
        if isinstance(old.get(k), dict) and isinstance(new.get(k), dict):
            out += breaks(old[k], new[k], old_root, new_root, f"{at}/{'[]' if k == 'items' else k}", seen)
    for k in LISTED:
        a, b = old.get(k) or [], new.get(k) or []
        if a and len(b) < len(a):
            out.append(f"{here}: a form under {k} was removed")
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            out += breaks(x, y, old_root, new_root, f"{at}/{k}[{i}]", seen)
    return out


def compare(old: Schema, new: Schema) -> list[str]:
    """The problems of one schema file against its form at the release: none when the major number was raised."""
    (was, a), (now, b) = fmt(old), fmt(new)
    if was != now:
        return [f"the format was renamed from {was} to {now}: a new name is a new file"]
    if b < a:
        return [f"the major number went back from {a} to {b}"]
    return [] if b > a else breaks(old, new, old, new)


def release_tag(root: str = ROOT) -> str:
    return str(load(root, PIN)["tag"])


def at_tag(rel: str, tag: str, root: str = ROOT) -> Schema | None:
    """The file at the tag, or None when the release did not have it."""
    def git(*a: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=False)
    if git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}").returncode:
        raise NoTag(f"the release tag {tag} is not in this checkout: fetch the tags (git fetch --tags)")
    if not git("ls-tree", "--name-only", tag, "--", rel).stdout.strip():
        return None
    got: Schema = json.loads(git("show", f"{tag}:{rel}").stdout)
    return got


def table_problems(table: Any, schemas: dict[str, Schema], table_schema: Schema,
                   released: dict[str, int]) -> list[str]:
    """agent/compat.json against the schema files it is about. `released` has each format's major number at the tag."""
    bad = [f"{TABLE}: {p}" for p in Validator(table_schema).validate(table)]
    if bad:
        return bad
    rows = {r["file"]: r for r in table["formats"]}
    if len(rows) != len(table["formats"]):
        bad.append(f"{TABLE}: a file has two rows")
    bad += [f"{rel}: no row in {TABLE}" for rel in schemas if rel not in rows]
    bad += [f"{TABLE}: a row for {rel}, which is no schema file of the tree" for rel in rows if rel not in schemas]
    for rel, schema in schemas.items():
        if rel not in rows:
            continue
        row, (name, major) = rows[rel], fmt(schema)
        if (row["format"], row["version"]) != (name, major):
            bad.append(f"{TABLE}: the row of {rel} says {row['format']}/{row['version']}, the file {name}/{major}")
        if major > released.get(rel, major) and "oldest_read" not in row:
            bad.append(f"{TABLE}: {rel} took a major step, so its row names the oldest version still read")
        if row.get("oldest_read", 1) > row["version"]:
            bad.append(f"{TABLE}: the row of {rel} reads nothing older than {row['oldest_read']}, which is not written yet")
    return bad


def problems(root: str = ROOT) -> list[str]:
    tag, files = release_tag(root), schema_files(root)
    schemas = {rel: load(root, rel) for rel in files}
    bad, released = [], {}
    for rel, schema in schemas.items():
        try:
            fmt(schema)
            old = at_tag(rel, tag, root)
            if old is not None:
                released[rel] = fmt(old)[1]
                bad += [f"{rel}: {p} (against {tag})" for p in compare(old, schema)]
        except ValueError as e:
            bad.append(f"{rel}: {e}")
    listed = subprocess.run(["git", "-C", root, "ls-tree", "-r", "--name-only", tag, "--", *FOLDERS],
                            capture_output=True, text=True, check=True).stdout.split()
    bad += [f"{rel}: the file was removed since {tag}" for rel in listed if rel.endswith(".schema.json") and rel not in files]
    if bad:
        return bad
    return table_problems(load(root, TABLE), schemas, load(root, TABLE_SCHEMA), released)


def page(table: dict[str, Any]) -> str:
    first = f"{table['formats'][0]['format']}/{table['formats'][0]['version']}"
    def reads(r: dict[str, Any]) -> str:
        older = r.get("oldest_read", r["version"]) < r["version"]
        return f"`{r['format']}/{r['oldest_read']}`" if older else "this one"
    rows = "\n".join(f"| `{r['format']}/{r['version']}` | [{r['file']}](../{r['file']}) | {r['what']} | {reads(r)} |"
                     for r in table["formats"])
    rule = "\n".join(f"- {line}" for line in table["rule"])
    limits = "\n".join(f"- {line}" for line in table["not_checked"])
    return f"""# Compatibility of the machine-readable files

<!-- Written by tools/schema_compat.py --docs from agent/compat.json. Edit that file, not this page. -->

The files this project writes for programs carry a name with a number, for example
`{first}`. The number is the major version. This page says what a reader built
for one version may assume of the next.

## The rule

{rule}

## The formats

The oldest version read is the oldest one a current reader of this project still reads.

| format | schema | what it is | oldest version read |
|---|---|---|---|
{rows}

## How it is held

`python3 tools/schema_compat.py --check` compares every schema file under `agent/schemas/` and `corpus/` with the same
file at the last release, on every pull request. Inside one major version it fails on a removed property, a changed type,
a removed enumeration value and a newly required property. A schema file without a row in
[agent/compat.json](../agent/compat.json) fails too.

It compares the schemas and not the meaning. Not held by a machine:

{limits}

## For a reader

Read the name first and refuse a major version you do not know. Inside one you know, ignore a member you do not know, and
do not depend on an optional one being there. A schema that is closed to unknown members refuses a file from a newer
release of the same major version: validate a file with the schema of the release that wrote it, or of a later one.
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 on a break, or with --docs on a stale page")
    ap.add_argument("--docs", action="store_true", help=f"write {PAGE} from {TABLE}")
    a = ap.parse_args(argv)
    if a.docs:
        want, path = page(load(ROOT, TABLE)), os.path.join(ROOT, PAGE)
        if not a.check:
            with open(path, "w", encoding="utf-8") as f:
                f.write(want)
            print(f"wrote {PAGE}")
            return 0
        have = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        print(f"{PAGE} is current"
              if have == want else f"{PAGE} is missing or stale: run python3 tools/schema_compat.py --docs")
        return 0 if have == want else 1
    if not a.check:
        ap.error("give --check or --docs")
    try:
        bad = problems()
    except NoTag as e:
        print(f"nothing compared: {e}", file=sys.stderr)
        return 2
    for p in bad:
        print(p)
    if not bad:
        print(f"{len(schema_files())} schema files are compatible with their form at {release_tag()}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
