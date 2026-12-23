"""`x402conf ci-file --from REPORT` (XC-375): the CI file that repeats the kind of run a report is of.

A report may come from anybody, and what is written here runs in the reader's own CI. So the file is one of a few fixed texts,
and the only thing of the report that can get into it is an address, when it has a plain form: https, a host, a path, no user,
no query, no character that means something to YAML, to a shell or to GitHub's expressions. No result, no check id and no
count goes into the file. What the report can't know stays a placeholder, and its head says how each one is found.
ts/src/ci-file.ts writes the same bytes."""
from __future__ import annotations

import json
import re
from importlib import resources
from typing import Any, Final

DATA: Final[dict[str, Any]] = json.loads(resources.files("x402conf").joinpath("fixtures/ci-file.json").read_text("utf-8"))
_PATH: Final = r"/[A-Za-z0-9._~/%-]{0,500}"
PUBLIC: Final = re.compile(r"https://[A-Za-z0-9](?:[A-Za-z0-9.-]{0,250}[A-Za-z0-9])?(?::[0-9]{1,5})?(?:" + _PATH + r")?\Z")
LOCAL: Final = re.compile(r"http://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?" + _PATH + r"\Z")
SELF: Final = re.compile(r"https://(?:localhost|127\.[0-9.]+|0\.0\.0\.0)(?:[:/]|\Z)", re.I)
MODES: Final = {"resource-GET-only": "resource-402", "resource-unpaid": "resource-402",
                "live-GET-only": "facilitator-supported"}
SLOT: Final = {"resource-server": "LOCAL_PAID_URL", "resource-402": "PAID_URL", "facilitator-supported": "FACILITATOR_URL"}
# What the CI step of each kind grades. A report with any other check is of another run: a client's, a discovery API's, an
# agent's or an MCP tool's. A file for it would show a green tick that says nothing about what the report is of.
GRADES: Final = {"resource-server": re.compile(r"R\d"), "resource-402": re.compile(r"P\d|R16a\b|R24\b"),
                 "facilitator-supported": re.compile(r"S\d"), "self-test": re.compile(r"[FS]\d")}
# A piece of a path that looks like a key: 20 or more letters and digits, mixed, or a UUID. An EVM address or hash is none.
_KEY: Final = re.compile(r"(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{20,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
                         re.I)
_HEX: Final = re.compile(r"0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?![0-9A-Za-z])")
OTHER_RUN: Final = ("the CI step can't repeat this kind of run (a client, a discovery API, an agent, an MCP tool, the demo): "
                    "run the same command in a step of your own")
MAX_TARGETS: Final = 20
MAX_BYTES: Final = 32 * 1024 * 1024


class NoFile(ValueError):
    """No file can be written from this report, and why."""


def repeatable(kind: str, checks: list[Any], subject: Any = None, method: str = "GET") -> bool:
    """Whether the CI step of this kind repeats a run that graded these checks."""
    return (kind in GRADES and subject is None and (kind != "resource-402" or method.upper() == "GET")
            and all(isinstance(c, str) and GRADES[kind].match(c) for c in checks))


def _checks(rows: Any) -> list[Any]:
    """The names of the checks in a report's results, or in those of each target."""
    out: list[Any] = []
    for r in (rows if isinstance(rows, list) else [x for v in rows.values() for x in v] if isinstance(rows, dict) and all(
            isinstance(v, list) for v in rows.values()) else []):
        inner = r.get("checks") if isinstance(r, dict) else None
        out += [c.get("check") for c in inner if isinstance(c, dict)] if isinstance(inner, list) else [
            r["check"]] if isinstance(r, dict) and "check" in r else []
    return out


def _run(doc: Any) -> tuple[str, list[str], str]:
    """(kind, addresses, method) of a report: the report format itself, or what a command printed."""
    if not isinstance(doc, dict):
        raise NoFile("the file holds no report of this suite")
    rows = doc.get("results")
    if doc.get("schema") == "x402-conformance.report/1":
        kind, at = doc.get("kind"), [doc.get("target")]
    elif doc.get("mode") == "resource-advertised":
        raise NoFile("a run over a list of advertised addresses needs that list beside it: docs/ADVERTISED.md shows its CI "
                     "step")
    elif isinstance(rows, list) and doc.get("mode") in MODES:
        kind, at = MODES[doc["mode"]], [r.get("target") for r in rows if isinstance(r, dict)]
    elif isinstance(rows, dict) and "reference" in rows:
        kind, at = "self-test", []
    else:
        raise NoFile("the file holds no report of this suite")
    if not isinstance(kind, str) or kind not in DATA["templates"]["github"]:
        raise NoFile("the report is of a kind this command doesn't know")
    made = doc.get("provenance")
    ev = made.get("run") if isinstance(made, dict) else doc.get("evidence")
    options = ev.get("options") if isinstance(ev, dict) else None
    if not repeatable(kind, _checks(rows), doc.get("subject")):
        raise NoFile(OTHER_RUN)
    method = doc.get("method") or (options.get("method") if isinstance(options, dict) else None) or "GET"
    return kind, [a for a in at if isinstance(a, str)], method if isinstance(method, str) else "GET"


def ci_file(doc: Any, *, gitlab: bool = False) -> tuple[str, list[str]]:
    """(the file's text, the placeholders left in it). NoFile when the report has no such run."""
    kind, targets, method = _run(doc)
    text = DATA["templates"]["gitlab" if gitlab else "github"].get(kind)
    if text is None:
        raise NoFile("the GitLab template has no such run; leave out --gitlab, or run the command itself in a job of your "
                     "own")
    if kind == "resource-402" and method.upper() != "GET":
        raise NoFile("the run asked with another method than GET, and the CI step sends GET alone: run `x402conf resource` "
                     "with --method, --body and --operator-permission in a step of your own")
    form = LOCAL if kind == "resource-server" else PUBLIC
    good = list(dict.fromkeys(a for a in targets if form.match(a) and not SELF.match(a) and not _KEY.search(_HEX.sub("", a))))
    if kind in SLOT and good and len(good) == len(dict.fromkeys(targets)) and len(good) <= MAX_TARGETS:
        text = text.replace(f"<{SLOT[kind]}>", " ".join(good) if kind != "resource-server" else good[0])
    left = [n for n in DATA["rules"] if f"<{n}>" in text]
    if left:
        head = "# Before you commit it, put your own value in place of each of these:\n"
        first, rest = text.split("\n", 1)
        text = f"{first}\n{head}" + "".join(f"#   {n}: {DATA['rules'][n]}\n" for n in left) + rest
    return text, left
