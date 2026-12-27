"""`x402conf ci-file --from REPORT` (XC-375): the CI file that repeats the kind of run a report is of.

A report may come from anybody, and what is written here runs in the reader's own CI. So the file is one of a few fixed texts,
and of the report nothing gets into it but an address, when it has a plain form (https, a host, a path, no user, no query, no
character that means something to YAML, to a shell or to GitHub's expressions), and for a shop the options its run was given,
each in a fixed form of its own (`shop` in the data file). No result, no check id and no count goes into the file. What the
report can't know stays a placeholder, and its head says how each one is found.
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
LOCAL_BASE: Final = re.compile(r"http://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?/?\Z")
SELF: Final = re.compile(r"https://(?:localhost|127\.[0-9.]+|0\.0\.0\.0)(?:[:/]|\Z)", re.I)
MODES: Final = {"resource-GET-only": "resource-402", "resource-unpaid": "resource-402",
                "live-GET-only": "facilitator-supported"}
SLOT: Final = {"resource-server": "LOCAL_PAID_URL", "resource-402": "PAID_URL", "facilitator-supported": "FACILITATOR_URL",
               "resource-402-method": "PAID_URL", "resource-server-method": "LOCAL_ROUTE_URL",
               "mcp-tool": "LOCAL_MCP_URL", "mcp-tool-unpaid": "LOCAL_MCP_URL",
               "mcp-tool-remote": "MCP_URL", "facilitator": "LOCAL_FACILITATOR_URL"}
# The runs whose address is on the machine itself: it is taken from the report when it has this form, and never another.
ON_THIS_MACHINE: Final = ("resource-server", "resource-server-method", "mcp-tool", "mcp-tool-unpaid", "facilitator")
METHOD: Final = re.compile(r"(?:POST|PUT|PATCH|DELETE)\Z")
TOOL: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\Z")
# What the CI step of each kind grades. A report with any other check is of another run: a client's, a discovery API's, an
# agent's or an MCP tool's. A file for it would show a green tick that says nothing about what the report is of.
GRADES: Final = {"resource-server": re.compile(r"R\d"), "resource-402": re.compile(r"P\d|R16a\b|R24\b"),
                 "facilitator-supported": re.compile(r"S\d"), "self-test": re.compile(r"[FS]\d"),
                 "client": re.compile(r"C\d|R20b\b"), "mcp-tool": re.compile(r"[XP]\d"),
                 "facilitator": re.compile(r"[SF]\d")}
# A piece of a path that looks like a key: 20 or more letters and digits, mixed, or a UUID. An EVM address or hash is none.
_KEY: Final = re.compile(r"(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{20,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
                         re.I)
_HEX: Final = re.compile(r"0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?![0-9A-Za-z])")
OTHER_RUN: Final = ("the CI step can't repeat this kind of run (a discovery API, an agent, an MCP tool, the demo): "
                    "run the same command in a step of your own")
CLIENT_NETWORKS: Final = ("eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")
MAX_TARGETS: Final = 20
MAX_BYTES: Final = 32 * 1024 * 1024


def no_gitlab(command: str) -> str:
    """Where GitLab has no file: the command itself, which any CI can run. The twin of noGitlab in ts/src/ci-file.ts."""
    return ("there is no GitLab file for this kind of run. Put the command itself into a job of your own: " + command)


class NoFile(ValueError):
    """No file can be written from this report, and why."""


def repeatable(kind: str, checks: list[Any], subject: Any = None, method: str = "GET") -> bool:
    """Whether the CI step of this kind repeats a run that graded these checks."""
    return (kind in GRADES and subject is None and (method.upper() == "GET" or METHOD.match(method.upper()) is not None)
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


def _run(doc: Any) -> tuple[str, list[str], str, dict[str, Any], Any]:
    """(kind, addresses, method, options, tool) of a report: the report format itself, or what a command printed."""
    if not isinstance(doc, dict):
        raise NoFile("the file holds no report of this suite")
    rows = doc.get("results")
    if doc.get("mode") == "resource-advertised":   # first: the Node command's document is a report and says its mode as well
        raise NoFile("a run over a list of advertised addresses needs that list beside it: docs/ADVERTISED.md shows its CI "
                     "step")
    if doc.get("schema") == "x402-conformance.report/1":
        several = doc.get("targets")   # XC-465: a run over several addresses names each of them here
        kind, at = doc.get("kind"), several if isinstance(several, list) and several else [doc.get("target")]
    elif isinstance(rows, list) and doc.get("mode") in MODES:
        kind, at = MODES[doc["mode"]], [r.get("target") for r in rows if isinstance(r, dict)]
    elif isinstance(rows, dict) and "reference" in rows:
        kind, at = "self-test", []
    else:
        raise NoFile("the file holds no report of this suite")
    subject = doc.get("subject")
    if subject == "client" and (kind == "client" or (kind == "self-test" and rows)):   # so written until 2.1.0
        kind, subject = "client", None
    if kind == "resource-402" and doc.get("mode") in ("mcp-paid", "mcp-unpaid"):   # a paid tool's run, until 2.1.0
        kind = "mcp-tool"
    if doc.get("mode") == "mcp-wallet":
        raise NoFile("a run of mcp --pays needs your wallet, and a CI job of its own: repeat that command there, with a "
                     "test key that holds nothing")
    if not isinstance(kind, str) or kind not in DATA["templates"]["github"]:
        raise NoFile("the report is of a kind this command doesn't know")
    made = doc.get("provenance")
    ev = made.get("run") if isinstance(made, dict) else doc.get("evidence")
    given = ev.get("options") if isinstance(ev, dict) else None
    options: dict[str, Any] = dict(given) if isinstance(given, dict) else {}
    if not repeatable(kind, _checks(rows), subject):
        raise NoFile(OTHER_RUN)
    if kind == "client":
        at = _client_flags(options)
    if kind == "mcp-tool" and doc.get("mode") == "mcp-paid":
        options["paid"] = True
    method = doc.get("method") or options.get("method") or "GET"
    tool = options["tool"] if options.get("tool") is not None else doc.get("mcp_tool")
    return kind, [a for a in at if isinstance(a, str)], method if isinstance(method, str) else "GET", options, tool


def _client_flags(options: Any) -> list[Any]:
    """The two options that change what a client's run grades, each in one of a few fixed forms."""
    o = options if isinstance(options, dict) else {}
    network = f" --network {o['network']}" if o.get("network") in CLIENT_NETWORKS else ""
    return [network + (" --returns-response" if o.get("returns_response") is True else "")]


def _as_given(text: str, side: str, options: dict[str, Any]) -> str:
    """A shop's file with what its run was given (481 (e)), so that the fresh job asks the same thing. A value goes in when it
    has its form, a word when it is `true`; an address of the owner's stays a placeholder. The twin: asGiven."""
    shop = DATA["shop"]
    lines, flags, taken = "", "", set()
    for c in shop["carry"]:
        v = options.get(c["option"])
        if "form" in c:
            each = v if c.get("many") and isinstance(v, list) else [v]
            if not each or len(each) > MAX_TARGETS or not all(
                    isinstance(x, str) and re.fullmatch(c["form"], x) for x in each):
                continue
        elif v is True:
            each = [f"<{c['asks']}>" if "asks" in c else '"true"']
        else:
            continue
        taken.add(c["option"])
        lines += f"          {c['input']}: {' '.join(each)}\n"
        flags += "".join(f" {c['flag']}" if x == '"true"' else f" {c['flag']} {x}" for x in each)
    if {"cheap", "expensive"} <= taken or "one_route" in taken:
        text = text.replace(shop["hint"][side], "")
    text = text.replace(shop["at"][side], shop["at"][side] + (lines if side == "github" else flags))
    left = [c["flag"] for c in shop["carry"] if c["option"] in options and options[c["option"]] is not False
            and c["option"] not in taken
            and not (c["option"] == "network" and options["network"] == "auto")]
    left += [f"--{o.replace('_', '-')}" for o in shop["by_hand"] if o in options]
    if left:
        at = shop["at"]["github"] if side == "github" else shop["script"]
        said = shop["left_out"][side] + ", ".join(left)
        text = text.replace(at, f"{said}\n{at}") if at in text else f"{text} {said.strip()}"   # behind the command alone
    return text


def ci_file(doc: Any, *, gitlab: bool = False) -> tuple[str, list[str]]:
    """(the file's text, the placeholders left in it). NoFile when the report has no such run."""
    kind, targets, method, options, tool = _run(doc)
    if kind in ("resource-402", "resource-server") and method.upper() != "GET":
        kind += "-method"
    if kind == "mcp-tool" and options.get("paid") is not True:
        kind = "mcp-tool-unpaid" if targets and all(LOCAL.match(a) for a in targets) else "mcp-tool-remote"
    own = DATA["commands"].get(kind)
    text = own if own is not None and gitlab else DATA["templates"]["gitlab" if gitlab else "github"].get(kind)
    if text is None:
        raise NoFile("the GitLab template has no such run; leave out --gitlab, or run the command itself in a job of your "
                     "own")
    if own is not None:
        text = text.replace("<COMMAND_LINE>", own)
        body = " --body <BODY_FILE>" if options.get("body") is True else ""
        text = text.replace("<METHOD_FLAGS>", f" --method {method.upper()}{body}" if kind.endswith("-method") else "")
        text = text.replace("<METHOD>", method.upper())   # the Action's own places for the two
        if not body:
            text = text.replace("          resource-body: <BODY_FILE>\n", "")
        text = text.replace("<TOOL_FLAGS>", (" --no-initialize" if options.get("no_initialize") is True else "")
                            + (" --arguments '<ARGUMENTS>'" if options.get("arguments") is True else ""))
        if isinstance(tool, str) and TOOL.match(tool):
            text = text.replace("<TOOL_NAME>", tool)
    if kind == "client":
        text, targets = text.replace("<CLIENT_FLAGS>", targets[0]), []
    if kind.startswith("resource-server"):
        text = _as_given(text, "gitlab" if gitlab else "github", options)
    near = kind in ON_THIS_MACHINE
    form = LOCAL_BASE if kind == "facilitator" else LOCAL if near else PUBLIC
    good = list(dict.fromkeys(a for a in targets if form.match(a) and not SELF.match(a) and not _KEY.search(_HEX.sub("", a))))
    most = 1 if own is not None else MAX_TARGETS   # a command of its own takes one address: of several none is taken for all
    if kind in SLOT and good and len(good) == len(dict.fromkeys(targets)) and len(good) <= most:
        text = text.replace(f"<{SLOT[kind]}>", good[0] if near or own is not None else " ".join(good))
    if own is not None and gitlab:
        raise NoFile(no_gitlab(text))
    left = [n for n in DATA["rules"] if f"<{n}>" in text]
    if left:
        head = "# Before you commit it, put your own value in place of each of these:\n"
        first, rest = text.split("\n", 1)
        text = f"{first}\n{head}" + "".join(f"#   {n}: {DATA['rules'][n]}\n" for n in left) + rest
    return text, left
