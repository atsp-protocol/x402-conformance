"""XC-474: `x402conf compare OLD NEW`: two reports of the same kind, and what is different. ts/src/compare.ts is its twin:
for the same two files both print the same bytes.

It reads two files and sends nothing. Either file may come from somebody else, so what stands in it is data: nothing of it is
run, a check is named by its id alone, and the few texts that are repeated (an address, a version, the name of an option) are
printed in plain ASCII between quotes, the way `report` prints a file's name, and cut when they are long."""
from __future__ import annotations

import json
import re
from typing import Any, Final

from .spec import retired_for

SCHEMA: Final = "x402-conformance.compare/1"
REPORT: Final = "x402-conformance.report/1"
MAX_BYTES: Final = 32 << 20
MAX_DEPTH: Final = 200
MAX_TEXT: Final = 300
KINDS: Final = ("resource-402", "resource-server", "facilitator-supported", "facilitator", "self-test", "client", "mcp-tool")
# What a document that names no kind says it is: what the commands wrote before they named one.
MODES: Final = {"resource-GET-only": "resource-402", "resource-unpaid": "resource-402", "resource-advertised": "resource-402",
                "live-unpaid": "resource-402", "mcp-unpaid": "mcp-tool",
                "mcp-paid": "mcp-tool", "live-GET-only": "facilitator-supported", "offline": "self-test"}
STATES: Final = ("pass", "fail", "unsupported", "not_applicable", "not_run")
_ID: Final = re.compile(r"([A-Z]{1,3})([0-9]{1,4})([a-z]?)(?=[ :]|\Z)")
_TOKEN: Final = re.compile(r'"[^"\\]*(?:\\[\s\S][^"\\]*)*"|[\[\]{}]')
WHY: Final = {"not_run": "not run there", "unsupported": "unsupported there", "not_applicable": "not applicable there",
              "newer_version": "a newer version has it"}
Json = dict[str, Any]


class NoCompare(ValueError):
    """The two files can't be compared; the text is the suite's own."""


def _plain(text: str) -> str:
    """A text of a file for a terminal: ASCII between quotes, every other character written as its number, cut when long."""
    s = json.dumps(text)
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + '..."'


def _kept(text: str) -> str:
    """The same text for --json: itself, or what is printed of it when it is long."""
    return text if len(json.dumps(text)) <= MAX_TEXT else _plain(text)


def _no_number(_: str) -> Any:
    raise ValueError("no JSON number")


def _number(text: str) -> float:
    return float(text)   # one form for every number, as in the other language; a number too large is infinite in both


def read(raw: bytes, name: str) -> Json:
    """The document of one file."""
    if len(raw) > MAX_BYTES:
        raise NoCompare(f"{name} is too large to be a report")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise NoCompare(f"{name} is no text in UTF-8") from None
    depth = 0
    for m in _TOKEN.finditer(text):
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(m[0], 0)
        if depth > MAX_DEPTH:
            raise NoCompare(f"{name} is nested too deep to be a report")
    try:
        doc = json.loads(text, parse_constant=_no_number, parse_int=_number, parse_float=_number)
    except (ValueError, RecursionError):
        raise NoCompare(f"{name} is no JSON") from None
    if not isinstance(doc, dict):
        raise NoCompare(f"{name} holds no report of this suite")
    return doc


def _kind(doc: Json, name: str) -> str:
    kind, mode = doc.get("kind"), doc.get("mode")
    if kind == "self-test" and doc.get("subject") == "client":   # so written until 2.1.0
        return "client"
    if kind == "resource-402" and mode in ("mcp-paid", "mcp-unpaid"):   # a paid tool's run, until 2.1.0
        return "mcp-tool"
    if isinstance(kind, str) and kind in KINDS:
        return kind
    if kind is None and isinstance(mode, str) and mode in MODES:
        return MODES[mode]
    if kind is None and mode is None and isinstance(doc.get("resource"), str) and "demo" not in doc:   # probe, until 2.1.0
        return "resource-server"
    raise NoCompare(f"{name} holds no report of this suite")


def _checks(rows: Any, name: str) -> dict[str, str]:
    """Each check with its state. One id may stand in several rows (a route each): the worst of them counts. A deprecated
    check counts nowhere."""
    out: dict[str, str] = {}
    for r in rows if isinstance(rows, list) else [None]:
        said, passed = (r.get("status"), r.get("pass")) if isinstance(r, dict) else (None, None)
        m = _ID.match(r["check"]) if isinstance(r, dict) and isinstance(r.get("check"), str) else None
        state = said if isinstance(said, str) and said in STATES else None
        if state is None and isinstance(passed, bool):
            state = "pass" if passed else "fail"
        if m is None or state is None:
            raise NoCompare(f"{name}: its results are not those of a run")
        if retired_for(m[0]) is not None:
            continue
        was = out.get(m[0])
        rank = ("fail", "pass", "unsupported", "not_run", "not_applicable")
        out[m[0]] = state if was is None else min(was, state, key=rank.index)
    return out


def _runs(doc: Json, name: str) -> list[tuple[str, dict[str, str]]]:
    """(address, its checks) for each address of the report."""
    rows, inner = doc.get("results"), doc.get("reports")
    each = [r for part in (rows, inner) if isinstance(part, list) for r in part if isinstance(r, dict) and "target" in r]
    if any(d.get("error") is not None for d in (doc, *each)):
        raise NoCompare(f"{name} is of a run that broke off, or that had no answer from an address: what it holds is not the "
                        "whole run")
    if isinstance(inner, list) and inner:
        found = [(r.get("target"), r.get("results")) if isinstance(r, dict) else (None, None) for r in inner]
    elif isinstance(rows, dict) and "reference" in rows:
        found = [("the suite's own reference", rows["reference"])]
    elif isinstance(rows, list) and rows and all(isinstance(r, dict) and "checks" in r and "target" in r for r in rows):
        found = [(r["target"], r["checks"]) for r in rows]
    else:
        at = doc.get("target") if doc.get("target") is not None else doc.get("resource")
        found = [("" if at is None else at, rows if rows is not None else doc.get("checks"))]
    out: list[tuple[str, dict[str, str]]] = []
    for target, checks in found:
        if not isinstance(target, str):
            raise NoCompare(f"{name}: its results are not those of a run")
        if any(target == t for t, _ in out):
            raise NoCompare(f"{name}: it holds one address twice")
        out.append((target, _checks(checks, name)))
    return out


def _block(doc: Json) -> Json:
    """What produced the report: the object of evidence, wherever this document keeps it."""
    made = doc.get("provenance")
    rows = doc.get("results")
    first = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
    for b in (made.get("run") if isinstance(made, dict) else None, doc.get("evidence"), first.get("evidence")):
        if isinstance(b, dict):
            return b
    return {}


def _version(doc: Json, block: Json) -> str:
    for v in (doc.get("version"), block.get("suite_version")):
        if isinstance(v, str):
            return v
    tool = doc.get("tool")
    m = re.search(r" ([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})\Z", tool) if isinstance(tool, str) else None
    return m[1] if m else ""


def same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and bool(a == b)


def _older(a: str, b: str) -> bool:
    """Whether version a is an earlier one than b, both read as three numbers."""
    m = [re.fullmatch(r"([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", v) for v in (a, b)]
    return m[0] is not None and m[1] is not None and [int(x) for x in m[0].groups()] < [int(x) for x in m[1].groups()]


def _order(i: str) -> tuple[str, int, str]:
    m = _ID.match(i)
    return (m[1], int(m[2]), m[3]) if m else (i, 0, "")


def compare(old: Json, new: Json) -> Json:
    """What is different between two documents, as --json prints it."""
    kind, other = _kind(old, "OLD"), _kind(new, "NEW")
    if kind != other:
        raise NoCompare(f"the two files are reports of different kinds: {kind} and {other}")
    before, after = _runs(old, "OLD"), _runs(new, "NEW")
    was, now = _block(old), _block(new)
    v = (_version(old, was), _version(new, now))
    options = [b["options"] if isinstance(b.get("options"), dict) else {} for b in (was, now)]
    names = sorted((k for k in {*options[0], *options[1]}
                    if k not in options[0] or k not in options[1] or not same(options[0][k], options[1][k])), key=json.dumps)
    targets = [[t for t, _ in before], [t for t, _ in after]]
    asked: list[Json] = []
    if sorted(targets[0], key=json.dumps) != sorted(targets[1], key=json.dumps):
        asked.append({"what": "target", "old": [_kept(t) for t in targets[0]], "new": [_kept(t) for t in targets[1]]})
    if names:
        asked.append({"what": "options", "names": [_kept(k) for k in names]})
    if v[0] != v[1]:
        asked.append({"what": "version", "old": _kept(v[0]), "new": _kept(v[1])})
    if len(before) == len(after) == 1:   # one address each: they are the pair, also where a port or a host is another
        pairs = [(after[0][0], before[0][1], after[0][1])]
    else:
        there = dict(before)
        pairs = [(t, there[t], c) for t, c in after if t in there]
    out: Json = {"schema": SCHEMA, "kind": kind, "same_question": not asked, "question": asked, "mended": [], "worse": [],
                 "still_failing": [], "in_one_alone": [], "graded_in_both": 0}
    graded = 0
    for target, a, b in pairs:
        at = {"target": _kept(target)} if len(pairs) > 1 else {}
        for i in sorted({*a, *b}, key=_order):
            x, y = a.get(i), b.get(i)
            if x in ("pass", "fail") and y in ("pass", "fail"):
                graded += 1
                if (x, y) != ("pass", "pass"):
                    out["still_failing" if x == y else "mended" if y == "pass" else "worse"].append({"check": i, **at})
            elif x in ("pass", "fail") or y in ("pass", "fail"):
                here, state, gone = ("old", x, y) if x in ("pass", "fail") else ("new", y, x)
                lacks, has = (v[1], v[0]) if here == "old" else (v[0], v[1])
                why = gone or ("newer_version" if _older(lacks, has) and not names else "not_run")
                out["in_one_alone"].append({"check": i, **at, "graded_in": here, "result": state, "why": why})
    if not graded:
        raise NoCompare("no check was graded in both, so there is nothing to compare")
    out["graded_in_both"] = graded
    out["exit_code"] = 1 if out["worse"] else 0
    return out


def lines(d: Json) -> list[str]:
    """The same for a person."""
    def at(row: Json) -> str:
        return str(row["check"]) + (f" at {_plain(row['target'])}" if "target" in row else "")

    def of(texts: list[str]) -> str:
        return ", ".join(_plain(t) if t else "none named" for t in texts)
    out = []
    if d["question"]:
        out.append("THE TWO RUNS DID NOT ASK THE SAME THING, so what follows says less than it seems to:")
        for q in d["question"]:
            if q["what"] == "options":
                out.append(f"  options that differ: {of(q['names'])}")
            elif q["what"] == "target":
                out.append(f"  target: {of(q['old'])} before, {of(q['new'])} now")
            else:
                out.append(f"  version: {of([q['old']])} before, {of([q['new']])} now")
    else:
        out.append("The two runs asked the same thing: the same target, options and version.")
    n = d["graded_in_both"]
    out.append(f"{d['kind']}: {n} {'check' if n == 1 else 'checks'} graded in both runs.")
    for key, words in (("worse", "WORSE, passed before and fails now"), ("mended", "MENDED, failed before and passes now"),
                       ("still_failing", "STILL FAILS, before and now")):
        if d[key]:
            out.append(f"{words}: {', '.join(at(r) for r in d[key])}")
    for here, words in (("old", "GRADED BEFORE ALONE"), ("new", "GRADED NOW ALONE")):
        rows = [r for r in d["in_one_alone"] if r["graded_in"] == here]
        if rows:
            out.append(f"{words}: " + ", ".join(f"{at(r)} ({r['result']}; {WHY[r['why']]})" for r in rows))
    out.append("A check that passed before fails now (exit 1)." if d["worse"] else "Nothing got worse (exit 0).")
    return out


def run(old: bytes | None, new: bytes | None, as_json: bool) -> tuple[int, str, str]:
    """(exit code, stdout, stderr). None is a file that could not be read."""
    try:
        for raw, name in ((old, "OLD"), (new, "NEW")):
            if raw is None:
                raise NoCompare(f"{name} could not be read")
        assert old is not None and new is not None
        d = compare(read(old, "OLD"), read(new, "NEW"))
    except NoCompare as e:
        said = json.dumps({"schema": SCHEMA, "error": str(e), "exit_code": 2}, indent=1) + "\n" if as_json else ""
        return 2, said, f"compare: the two files can't be compared: {e} (exit 2)\n"
    return d["exit_code"], (json.dumps(d, indent=1) if as_json else "\n".join(lines(d))) + "\n", ""


def load(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read(MAX_BYTES + 1)
    except OSError:
        return None
