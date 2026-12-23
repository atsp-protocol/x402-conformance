"""Command line.

    x402conf live <facilitator-base-url> ... [--evidence DIR] [--fail-on-error]   S0-S4, GET /supported only
    x402conf resource <paid-url> ... [--fail-on-error] [--share] [--well-known]   P1-P7 and P9, one unpaid GET per URL
             [--method POST --body FILE]                                         (or one POST with the body, XC-145; off
                                                                                  loopback with --operator-permission);
             [--malformed-header] [--unpaid-head --operator-permission REF]      P10 with --well-known; R24 (one unpaid
                                                                                  GET per malformed value); R16a (one unpaid
                                                                                  HEAD)
    live and resource take --min-interval SECONDS (default 5, live targets only) and --max-requests N
    x402conf offline                                                F1-F23, F3a, F14a and S5 on the reference and faulty doubles
    x402conf devnet [--faults] [--evidence DIR] ...                  F1-F6 over real /verify and /settle on Solana devnet
    x402conf ci-file --from REPORT.json [--gitlab]                   the CI file that repeats the kind of run a report is of
    x402conf report [--dir DIR] [--sarif FILE] [--junit FILE] [--fail-on-error]   SARIF 2.1.0 and JUnit XML

Exit codes: 0 done (and, with --fail-on-error, no error-severity check failed); 1 an error-severity check failed
(offline always; live, resource and report only with --fail-on-error); 2 usage or configuration error, or report found
no results JSON."""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import ipaddress
import json
import os
import platform
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final
from xml.sax.saxutils import quoteattr

from . import __version__, signed_report
from . import advertised as AD
from . import ci_file as CF
from . import evidence as EV
from . import external as EXT
from . import harness as H
from . import mock as M
from . import pacing as PG
from . import spec as S
from . import watch as W
from .buyer_facts import buyer_facts
from .discovery import manifest_lines, manifests_asked, same_origin, well_known_url

DOCS = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/"
REPO = "https://github.com/atsp-protocol/x402-conformance"
LINKS = {
    "repo": REPO,
    "fixes": f"{REPO}/blob/main/docs/FIXES.md",
    "corpus": f"{REPO}/tree/main/corpus",
    "contribute": f"{REPO}/issues/new?template=corpus-case.yml",
    "using": f"{REPO}/blob/main/docs/USING.md",
    "ci_file": f"{REPO}/blob/main/docs/USING.md#from-a-run-to-your-own-ci",
    "badge": "[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with-x402--conformance-2ea44f)]"
             f"({REPO})",
}


# XC-375: the last line of every report a person reads, the same words as CI_LINE in ts/src/report.ts
CI_LINE = "Repeat this run in your own CI: x402conf ci-file --from REPORT.json writes the file"
CI_NONE = "Repeat this run in your own CI with the same command: x402conf ci-file has no file for this kind of run"


# ---------------- the shared report and the opt-in corpus case ----------------
# The same report (x402-conformance.report/1) and case (x402-conformance.case/1) as ts/src/report.ts and
# ts/src/corpus.ts. corpus/fixtures holds one report and the case both languages must derive from it.
def _labels(check: str) -> dict[str, str]:
    """Evidence v2 labels for the shared report, the same as normalise() in ts/src/report.ts."""
    e = S.CATALOG.get(check.split(" ")[0])
    return {"profile": str(e["profile"]), "basis": str(e["basis"])} if e else {}


def make_report(kind: str, target: str, checks: list[dict[str, Any]], via: str | None = None,
                error: str | None = None, options: Mapping[str, Any] | None = None,
                log: tuple[str, str] | None = None, facts: dict[str, Any] | None = None) -> dict[str, Any]:
    rs = [{"check": c["check"], "pass": bool(c["pass"]), "status": c.get("status") or ("pass" if c["pass"] else "fail"),
           "severity": c.get("severity", "error"), "detail": c.get("detail"), **_labels(c["check"])} for c in checks]
    failed = [r for r in rs if not r["pass"] and r["status"] not in ("unsupported", "not_applicable")]
    na = [r["check"].split(" ")[0] for r in rs if r["status"] == "not_applicable"]
    way, run_at = via or H.via(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out: dict[str, Any] = {
        "schema": "x402-conformance.report/1", "tool": "x402-conformance", "version": __version__,
        "via": way, "kind": kind, "run_at": run_at, "target": target,
        "evidence": EV.block(rs, target, way, run_at=run_at, options=options, log=log),
        # XC-407: in a report about a paid route, what a buyer's program acts on; `facts` when the run has made it already
        **({"buyer_facts": facts or buyer_facts(rs)} if kind in ("resource-402", "resource-server") else {}), "results": rs,
        "summary": {"checks": len(rs), "failed": len(failed), "failed_ids": [r["check"].split(" ")[0] for r in failed],
                    "unsupported": any(r["status"] == "unsupported" for r in rs), **({"not_applicable": na} if na else {})},
        "links": LINKS}
    if error:
        out["error"] = error
    return out


_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.I)
_EVM = re.compile(r"\b0x[0-9a-fA-F]{16,}\b")
_B58 = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,88}\b")
_HOST = re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|xyz|ai|app|dev|co|cloud|sh|gg|so|me|tech)\b", re.I)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_KEEP = frozenset({"EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
                   "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "0x036CbD53842c5426634e7929541eC2318f3dCF7e"})
_SENSITIVE = frozenset({"payTo", "pay_to", "resource", "url", "payer", "from", "to", "transaction", "signature", "nonce",
                        "facilitator", "facilitator_double", "authorization", "cookie", "host"})


def _scrub_str(s: str) -> str:
    s = _URL.sub("<url>", s)
    s = _EVM.sub(lambda m: m.group(0) if m.group(0) in _KEEP else "<hex>", s)
    s = _B58.sub(lambda m: m.group(0) if m.group(0) in _KEEP else "<base58>", s)
    return _HOST.sub("<host>", _IP.sub("<ip>", s))


def scrub(v: Any, depth: int = 0) -> Any:
    if depth > 8:
        return "<truncated>"
    if isinstance(v, str):
        return _scrub_str(v)[:300]
    if isinstance(v, list):
        return [scrub(x, depth + 1) for x in v[:10]]
    if isinstance(v, dict):
        return {k: "<redacted>" if k in _SENSITIVE else scrub(x, depth + 1) for k, x in v.items()}
    return v


def _loopback(target: str) -> bool:
    host = urllib.parse.urlsplit(target).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host) in (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))
    except ValueError:
        return False


def anonymise(report: dict[str, Any], stack: dict[str, str] | None = None) -> dict[str, Any]:
    """An anonymised corpus case: no URLs, hosts, IPs, addresses or transaction data. Sends nothing."""
    clean = {k: _scrub_str(v)[:80] for k, v in (stack or {}).items() if isinstance(v, str) and v}
    return {"schema": "x402-conformance.case/1", "tool_version": report.get("version") or __version__,
            "via": report["via"], "kind": report["kind"], "target": "loopback" if _loopback(report["target"]) else "redacted",
            "stack": clean, "failed_ids": report["summary"]["failed_ids"],
            "results": [{"id": r["check"].split(" ")[0], "check": r["check"], "status": r["status"],
                         "severity": r["severity"], "detail": None if r["pass"] else scrub(r["detail"])}
                        for r in report["results"]]}


def share_url(case: dict[str, Any]) -> str | None:
    """A link to the pre-filled corpus case issue form, or None when nothing failed. A person submits it, or not."""
    if not case["failed_ids"]:
        return None
    text = json.dumps(case, indent=1)
    if len(text) > 5000:
        text = text[:5000] + "\n... (cut; attach the full case file)"
    fw = case["stack"].get("framework")
    q = {"template": "corpus-case.yml",
         "title": f"[corpus] {', '.join(case['failed_ids'])} via {case['via']}" + (f" on {fw}" if fw else ""),
         "labels": "corpus-case", "via": case["via"], "checks": ", ".join(case["failed_ids"]),
         "stack": "\n".join(f"{k}: {v}" for k, v in case["stack"].items()), "case": text}
    return f"{REPO}/issues/new?" + urllib.parse.urlencode(q)


def why_no_badge(report: dict[str, Any]) -> str | None:
    """Why a run with no failure still earns no badge, or None when it does: the badge needs a completed run in which at
    least one check passed and none failed or was unsupported. A run that checked nothing passed nothing. The same rule
    as whyNoBadge() in ts/src/corpus.ts."""
    rs = report.get("results") or []
    passed = sum(1 for r in rs if r.get("pass") and r.get("status", "pass") == "pass")
    unsupported = sum(1 for r in rs if r.get("status") == "unsupported")
    na = sum(1 for r in rs if r.get("status") == "not_applicable")
    if report.get("error"):
        return f"the run did not complete ({report['error']})"
    if not rs:
        return "no check ran"
    if not passed:
        return f"no check passed ({unsupported} unsupported, {na} not applicable)"
    if unsupported:
        return f"{unsupported} check(s) unsupported, so the run is not a full pass"
    return None


def funnel_footer(report: dict[str, Any]) -> str:
    lines = [f"x402-conformance {report['version']} via {report['via']}. Corpus of known x402 failures: {LINKS['corpus']}"]
    for r in report["results"]:  # XC-404: a pass that left something uncompared says so beside its check
        if r["check"].split(" ")[0] == "P10" and isinstance(r["detail"], dict) and r["detail"].get("note"):
            lines.append(f"P10 ({r['status']}), note: {r['detail']['note']}")
    no_badge = why_no_badge(report)
    if report["summary"]["failed"]:
        lines.append("Share this failure as an anonymised corpus case (opt-in, reviewed by you first): re-run with "
                     f"--share, or {LINKS['contribute']}")
    elif no_badge:
        lines.append(f"No badge: {no_badge}.")
    else:
        lines.append(f"All checks passed. Add the badge to your README: {LINKS['badge']}")
    lines.append(f"Using it from other stacks: {LINKS['using']}")
    ev = report.get("evidence")
    options = ev.get("options") if isinstance(ev, dict) else None
    again = CF.repeatable(report["kind"], [r["check"] for r in report["results"]], report.get("subject"),
                          str((options or {}).get("method") or "GET"))
    lines.append(CI_LINE if again else CI_NONE)
    return "\n".join(lines)


def write_cases(reports: list[dict[str, Any]], directory: str = ".") -> list[tuple[str, str | None]]:
    """--share: one anonymised case file per report, and the link to submit each failing one. Nothing is sent."""
    out = []
    for i, rep in enumerate(reports):
        case = anonymise(rep)
        path = os.path.join(directory, f"x402-conformance-case-{rep['kind']}-{i + 1}.json")
        with open(path, "w") as f:
            f.write(json.dumps(case, indent=1) + "\n")
        out.append((path, share_url(case)))
    return out


class MalformedResults(ValueError):
    """A results file that is not JSON (a crashed or truncated write) or not of the shape the suite writes."""

    def __init__(self, problems: list[tuple[str, str]]) -> None:
        self.problems = problems
        super().__init__("; ".join(f"{n}: {w}" for n, w in problems))


def collect(d: str) -> list[dict[str, Any]]:
    """One row per check from live.json, resource-server.json and offline.json in d, the files the Action writes.

    Offline rows cover the reference double only, plus one row saying whether every fault-injected double was caught:
    a fault-injected double failing its target check is the expected result, not a finding. A results file that cannot
    be read as the suite writes it raises MalformedResults naming it, never a bare traceback."""
    rows, problems = collect_checked(d)
    if problems:
        raise MalformedResults(problems)
    return rows


def collect_checked(d: str) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """collect(), keeping the rows of every file that can be read and naming each file that cannot: (name, why)."""
    rows: list[dict[str, Any]] = []
    problems: list[tuple[str, str]] = []

    def load(name: str) -> Any:
        p = os.path.join(d, name)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return json.load(f)

    def row(target: str, check: str, ok: bool, severity: str, detail: Any, source: str, status: str = "") -> None:
        rows.append({"id": check.split()[0], "target": target, "check": check, "pass": bool(ok),
                     "severity": severity, "detail": detail, "source": source,
                     **({"status": status} if status else {})})

    def live(name: str) -> None:
        for r in (load(name) or {}).get("results", []):
            checks = r.get("checks", [])
            if r.get("error") and not checks:  # results written before 1.3.0 carried the error without an S0 check
                row(r["target"], H.S0, False, "error", r["error"], name)
            for c in checks:
                row(r["target"], c["check"], c["pass"], c.get("severity", "error"), c.get("detail"), name,
                    "unsupported" if no_answer_of(c) else "")

    def resource_server() -> None:
        rsv = load("resource-server.json")
        if rsv is None:
            return
        if rsv.get("error"):
            row(rsv.get("resource") or "resource server", "RX the probe ran to completion", False, "error",
                {"error": rsv["error"]}, "resource-server.json")
        for c in rsv.get("results", []):
            detail = c.get("detail")
            if c.get("status") == "unsupported":
                detail = {"status": "unsupported", "detail": detail}
            row(rsv.get("resource") or "resource server (binding)", c["check"], c["pass"], "error", detail,
                "resource-server.json", "not_applicable" if c.get("status") == "not_applicable" else "")

    def offline() -> None:
        off = load("offline.json")
        if off is None:
            return
        res = off["results"]
        for c in res["reference"]:
            row("reference double", c["check"], c["pass"], c.get("severity", "error"), c.get("detail"), "offline.json")
        missed = [k for k, v in res.items() if k != "reference" and all(c["pass"] for c in v)]
        row("fault-injected doubles", "FX every fault-injected double is caught by at least one check", not missed,
            "error", {"uncaught": missed}, "offline.json")

    readers: list[tuple[str, Callable[[], None]]] = [
        ("live.json", lambda: live("live.json")), ("resource-402.json", lambda: live("resource-402.json")),
        ("resource-server.json", resource_server), ("offline.json", offline)]
    for name, read in readers:
        start = len(rows)
        try:
            read()
        except json.JSONDecodeError as e:
            del rows[start:]
            problems.append((name, f"not valid JSON ({e.msg} at line {e.lineno}): the run that wrote it did not finish"))
        except (KeyError, TypeError, AttributeError, IndexError) as e:
            del rows[start:]
            problems.append((name, f"not the shape the suite writes ({type(e).__name__}: {str(e)[:80]})"))
    return rows, problems


SUPPORTED_INDEX = "supported-index.json"


def supported_evidence_name(target: str) -> str:
    """The file a facilitator's saved /supported body is written to: the host's safe characters plus
    the first 16 hex of the URL's sha256, so two URLs never share a file and nothing of the path, a query or userinfo
    reaches the name. supported-index.json maps each name back to its URL."""
    host = (urllib.parse.urlsplit(target).hostname or "").lower()
    safe = re.sub(r"[^a-z0-9.-]", "-", host)[:64] or "facilitator"
    return f"supported-{safe}-{hashlib.sha256(target.encode()).hexdigest()[:16]}.json"


def index_url(target: str) -> str:
    """A URL as supported-index.json records it: no userinfo, no fragment, and a query shown only as '?<query elided>',
    so no password or key value reaches the evidence folder. The file name still hashes the full URL."""
    u = urllib.parse.urlsplit(target)
    host = u.hostname or ""
    netloc = (f"[{host}]" if ":" in host else host) + (f":{u.port}" if u.port else "")
    return urllib.parse.urlunsplit((u.scheme, netloc, u.path, "", "")) + ("?<query elided>" if u.query else "")


def write_supported_evidence(evidence: str | None, runs: list[dict[str, Any]]) -> dict[str, str]:
    """Take each run's raw /supported body (it never stays in the results), record its sha256 and, with an evidence
    folder, write it under supported_evidence_name() and the index of names. Returns {target: file name}."""
    names: dict[str, str] = {}
    for r in runs:
        raw = r.pop("raw", None)
        if raw is None:
            continue
        r["body_sha256"] = hashlib.sha256(raw).hexdigest()
        if evidence:
            os.makedirs(evidence, exist_ok=True)
            name = supported_evidence_name(r["target"])
            with open(os.path.join(evidence, name), "wb") as fb:
                fb.write(raw)
            names[r["target"]] = name
    if evidence and names:
        with open(os.path.join(evidence, SUPPORTED_INDEX), "w") as f:
            json.dump({n: index_url(t) for t, n in sorted(names.items())}, f, indent=1, sort_keys=True)
            f.write("\n")
    return names


def anchor(check_id: str) -> str:
    return DOCS + "FIXES.md#" + check_id.lower()


def sarif(rows: list[dict[str, Any]], results_dir: str) -> dict[str, Any]:
    """SARIF 2.1.0 for GitHub code scanning: one rule per check id, one result per failed check.

    A result points at the results file it came from, because a failed x402 check is a property of a running service,
    not of a line of source code."""
    rules: dict[str, dict[str, Any]] = {}
    for r in rows:
        rules.setdefault(r["id"], {
            "id": r["id"], "name": "x402" + r["id"],
            "shortDescription": {"text": r["check"][len(r["id"]):].strip() or r["id"]},
            "helpUri": anchor(r["id"]),
            "help": {"text": f"What failed and how to fix it: {anchor(r['id'])}"},
            "properties": {"tags": ["x402", "payments", "security"]},
        })
    ids = sorted(rules)
    results = []
    for r in rows:
        if r["pass"] or r.get("status") == "not_applicable":
            continue
        key = hashlib.sha256(f"{r['target']}|{r['id']}".encode()).hexdigest()
        detail = json.dumps(r["detail"], sort_keys=True)[:500]
        results.append({
            "ruleId": r["id"], "ruleIndex": ids.index(r["id"]),
            "level": {"error": "error", "warning": "warning"}.get(r["severity"], "note"),
            "message": {"text": f"{r['target']}: {r['check']} " + (f"was not graded: {why}." if (why := no_answer_of(r)) else
                                f"failed. Detail: {detail}. Fix: {anchor(r['id'])}")},
            "locations": [{"physicalLocation": {"artifactLocation": {
                "uri": os.path.join(results_dir, r["source"]).replace(os.sep, "/")}}}],
            "partialFingerprints": {"x402ConformanceCheck/v1": key},
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": "x402-conformance", "version": __version__,
                                      "informationUri": "https://github.com/atsp-protocol/x402-conformance",
                                      "rules": [rules[i] for i in ids]}},
                  "results": results}],
    }


def junit(rows: list[dict[str, Any]]) -> str:
    """JUnit XML: one test suite per target, one test case per check. Warning and info failures are reported as skipped."""
    suites: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        suites.setdefault(r["target"], []).append(r)
    def failing(r: dict[str, Any]) -> bool:
        return not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"

    fails = sum(1 for r in rows if failing(r))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<testsuites name="x402-conformance" tests="{len(rows)}" failures="{fails}">']
    for target, rs in suites.items():
        nf = sum(1 for r in rs if failing(r))
        ns = sum(1 for r in rs if not r["pass"] and not failing(r))
        out.append(f'  <testsuite name={quoteattr(target)} tests="{len(rs)}" failures="{nf}" skipped="{ns}">')
        for r in rs:
            case = f'    <testcase classname={quoteattr("x402." + r["id"])} name={quoteattr(r["check"])}'
            if r["pass"]:
                out.append(case + "/>")
                continue
            na = r.get("status") == "not_applicable"
            why = no_answer_of(r)
            msg = quoteattr(f"{r['id']} not applicable to this implementation" if na
                            else f"{r['id']} not graded: {why}" if why
                            else f"{r['id']} failed; how to fix it: {anchor(r['id'])}")
            body = json.dumps(r["detail"], sort_keys=True)[:2000]
            body = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            tag = "failure" if failing(r) else "skipped"
            out += [case + ">", f"      <{tag} message={msg}>{body}</{tag}>", "    </testcase>"]
        out.append("  </testsuite>")
    out.append("</testsuites>")
    return "\n".join(out) + "\n"


def report(a: argparse.Namespace) -> int:
    try:
        rows = collect(a.dir)
    except MalformedResults as e:
        for name, why in e.problems:
            print(f"x402conf report: {os.path.join(a.dir, name)}: {why}", file=sys.stderr)
        return 2
    if not rows:
        print(f"no results JSON found in {a.dir}", file=sys.stderr)
        return 2
    if a.sarif:
        with open(a.sarif, "w") as f:
            json.dump(sarif(rows, a.dir), f, indent=1)
            f.write("\n")
    if a.junit:
        with open(a.junit, "w") as f:
            f.write(junit(rows))
    unsup = unsupported_ids(rows)
    bad = [r for r in rows if not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"
           and r["id"] not in unsup]
    na = sorted({r["id"] for r in rows if r.get("status") == "not_applicable"})
    if a.badge:
        with open(a.badge, "w") as f:
            json.dump(badge(rows), f, indent=1)
            f.write("\n")
    print(json.dumps({"checks": len(rows), "failed": len(bad), "failed_ids": sorted({r["id"] for r in bad}),
                      **({"not_applicable": na} if na else {}),
                      **({"unsupported": unsup, "result": "incomplete"} if unsup and not bad else {})}))
    return finish_exit("x402conf report", bool(bad) and a.fail_on_error, unsup, a.fail_on_unsupported,
                       silent_of([(r["target"], r) for r in rows]), a.fail_on_error)


def failed_errors(runs: list[dict[str, Any]]) -> bool:
    return any(not c["pass"] and c.get("severity", "error") == "error" and not no_answer_of(c)
               for r in runs for c in r.get("checks", []))


def no_answer_of(c: Mapping[str, Any]) -> str | None:
    """Why the address gave no answer, when this result says so (XC-431): the member not_graded of P1's or S0's detail."""
    d = c.get("detail")
    why = d.get("not_graded") if isinstance(d, dict) else None
    return str(why) if why else None


def silent_of(results: Sequence[tuple[str, Mapping[str, Any]]]) -> tuple[int, int]:
    """(addresses that gave no answer, addresses with a result)."""
    return len({t for t, c in results if no_answer_of(c)}), len({t for t, _ in results})


def _pacing_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--min-interval", type=float, default=PG.DEFAULT_MIN_INTERVAL, metavar="SECONDS",
                   help="at least this many seconds between requests to a live (non-loopback) target, default "
                        f"{PG.DEFAULT_MIN_INTERVAL:g}; every request is logged on stderr")
    p.add_argument("--max-requests", type=int, default=None, metavar="N",
                   help="send at most N requests in this run; a request over the cap is not sent and its target is "
                        "reported as skipped")


def _ci_file(path: str, gitlab: bool) -> int:
    """ci-file (XC-375): the file on stdout, what is left to fill in on stderr."""
    try:
        with open(path, "rb") as f:
            raw = f.read(CF.MAX_BYTES + 1)
        if len(raw) > CF.MAX_BYTES:
            raise CF.NoFile("the file is too large to be a report")
        text, left = CF.ci_file(json.loads(raw), gitlab=gitlab)
    except (OSError, ValueError, RecursionError) as e:
        why = str(e) if isinstance(e, CF.NoFile) else f"it can't be read as JSON ({type(e).__name__})"
        print(f"x402conf ci-file: no file from {path}: {why}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    print("x402conf ci-file: put this into " + (".gitlab-ci.yml" if gitlab else ".github/workflows/x402-conformance.yml")
          + (f"; still to fill in: {', '.join(left)}" if left else ""), file=sys.stderr)
    return 0


def _watch(a: argparse.Namespace) -> int:
    """watch (XC-379): the state is read and accepted before anything is sent, and written after the run."""
    if not a.url or not a.state:
        print("x402conf watch: needs --url URL and --state FILE; nothing was sent", file=sys.stderr)
        return 2
    try:
        PG.require_http(a.url)
        if not a.url.startswith("https:") and not PG.is_loopback(a.url):
            raise ValueError("--url is https, or http on loopback")
        raw = None
        if os.path.exists(a.state):
            with open(a.state, "rb") as f:
                raw = f.read()
        before = W.read_state(raw, a.url)
    except (OSError, ValueError) as e:
        print(f"x402conf watch: {e}; nothing was sent", file=sys.stderr)
        return 2
    state, result = W.watch(a.url, before, timeout=TIMEOUT or 15)
    lines = W.lines_of(result)
    tmp = f"{a.state}.new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, a.state)
    text = json.dumps({"tool": f"x402-conformance {__version__}", **result}, indent=1, sort_keys=True)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    if a.text:
        with open(a.text, "w", encoding="utf-8") as f:
            f.write(W.markdown(result))
    print(text)
    for line in lines:
        print(f"x402conf watch: {line}", file=sys.stderr)
    return 1 if result["events"] else 0 if result["graded"] else 3


def _advertised(a: argparse.Namespace, pacer: PG.Pacer, stamp: str) -> int:
    """resource --advertised FILE (P17, XC-406): the whole list is read and accepted before the first request."""
    other = [n for n, v in (("a PAID_URL", a.targets), ("--method", a.method.upper() != "GET"), ("--body", a.body is not None),
                            ("--well-known", a.well_known), ("--well-known-url", a.well_known_url),
                            ("--malformed-header", a.malformed_header), ("--unpaid-head", a.unpaid_head),
                            ("--share", a.share)) if v]
    if other:
        print(f"x402conf resource: --advertised runs the list alone and does not go with {', '.join(other)}; nothing was "
              "sent", file=sys.stderr)
        return 2
    try:
        with open(a.advertised, "rb") as f:
            origins, rows = AD.read(f.read())
        sent = AD.bodies(rows, os.path.dirname(os.path.abspath(a.advertised)))
    except (OSError, AD.ListRefused) as e:
        print(f"x402conf resource: --advertised {a.advertised}: {e}; nothing was sent", file=sys.stderr)
        return 2
    reqlog = EV.RequestLog() if a.log else None
    send = pacer.wrap(reqlog.wrap(PG.urlopen_no_redirect) if reqlog else None)
    run = AD.run(origins, rows, timeout=TIMEOUT or 15, opener=send, sent=sent, operator_permission=a.operator_permission,
                 requests=pacer.requests)
    written = reqlog.write(a.log) if reqlog else None
    options = {k: v for k, v in (("advertised", len(rows)), ("operator_permission", bool(a.operator_permission)),
                                 ("timeout", TIMEOUT), ("max_requests", pacer.max_requests)) if v}
    run["evidence"] = make_report("resource-402", run["target"], run["checks"], options=options, log=written)["evidence"]
    print(json.dumps({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": run["mode"],
                      "via": H.via(), "links": LINKS, "results": [run], "pacing": pacer.summary()}, indent=1, sort_keys=True))
    unsup = unsupported_ids(run["checks"])
    code = 1 if a.fail_on_error and not run["checks"][0]["pass"] else 3 if unsup and a.fail_on_unsupported else 0
    for line in AD.lines_of(run):   # the count stands last
        print(line, file=sys.stderr)
    return code


def _pacer(a: argparse.Namespace) -> PG.Pacer:
    return PG.Pacer(a.min_interval, a.max_requests)


# XC-294: one convention for every subcommand. RUNS names the checks each one grades with the flags it has;
# tests/test_listed_checks.py holds it against what a run really grades (XC-335).
RUNS: dict[str, Any] = {
    # P15 (XC-353): the demo's route offers on Solana devnet, and P15 grades EVM offers of the tokens it has read
    "demo": lambda i: i[0] in "SF" and i != "F16" or (i[0] == "P" and i not in ("P9", "P10", "P13", "P14", "P15", "P17")),
    "live": lambda i: i[0] == "S" and i != "S5",
    "resource": lambda i: i[0] == "P" or i in ("R16a", "R24"),
    "offline": lambda i: i[0] == "F" and i != "F16" or i == "S5",   # F16 is graded by a unit test only
    "report": lambda i: False,
    "pr-comment": lambda i: False,
    "devnet": lambda i: i in ("F1", "F2", "F3", "F4", "F5", "F6"),
    "parity": lambda i: False,
    "ci-file": lambda i: False,
    # one GET without the bazaar extension, a list, a declared body or a second address
    "watch": lambda i: i[0] == "P" and i not in ("P10", "P14", "P17"),
}
NOTE = {"report": "report reads results files; it runs no check", "pr-comment": "pr-comment posts a comment; it runs no "
        "check", "parity": "parity compares the libraries' answers to one vector set (docs/parity/vectors.json)",
        "ci-file": "ci-file writes a CI file from a report; it runs no check"}
TIMEOUT: float | None = None  # --timeout, in seconds, for every request this run sends


def list_checks(mode: str) -> str:
    from .spec import CATALOG  # noqa: PLC0415
    checks = [{"id": i, "profile": c.get("profile"), "basis": c.get("basis")} for i, c in CATALOG.items() if RUNS[mode](i)]
    return json.dumps({"command": mode, "checks": checks, **({"note": NOTE[mode]} if mode in NOTE else {})}, indent=1)


def unsupported_ids(checks: Sequence[Mapping[str, Any]]) -> list[str]:
    """The checks that could not be graded: status unsupported, on the result or in its detail (as collect keeps it)."""
    out = []
    for c in checks:
        detail = c.get("detail")
        d: Mapping[str, Any] = detail if isinstance(detail, dict) else {}
        if c.get("status") == "unsupported" or d.get("status") == "unsupported":
            out.append(c.get("id") or str(c.get("check", "")).split(" ")[0])
    return sorted(set(out))


def finish_exit(prog: str, failed: bool, unsupported: list[str], fail_on_unsupported: bool,
                silent: tuple[int, int] = (0, 0), fail_on_error: bool = False) -> int:
    """1 when a check failed; then 2 when an address gave no answer, with --fail-on-error, or when none gave one (XC-431);
    otherwise 0, or 3 with --fail-on-unsupported when a check could not be graded. Each such check is named on stderr either
    way (XC-294), and how many addresses gave no answer stands last."""
    dead, asked = silent
    if dead:
        code = 1 if failed else 2 if fail_on_error or dead == asked else 3 if fail_on_unsupported else 0
        print(f"{prog}: {dead} of {asked} gave no answer, so nothing was graded there (exit {code})", file=sys.stderr)
        return code
    if unsupported:
        print(f"{prog}: warning: unsupported, not graded: {', '.join(unsupported)}"
              + ("" if fail_on_unsupported else " (exit 0; --fail-on-unsupported makes this exit 3)"), file=sys.stderr)
    if failed:
        return 1
    return 3 if unsupported and fail_on_unsupported else 0


def _convention(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="print the run as JSON (the default where the output is JSON)")
    p.add_argument("--list-checks", action="store_true",
                   help="print the checks this subcommand can run, as JSON, and exit; nothing is sent")
    p.add_argument("--timeout", type=float, metavar="SECONDS", help="the longest any one request may take")
    p.add_argument("--fail-on-unsupported", action="store_true",
                   help="exit 3 when nothing failed but a check could not be graded (default: exit 0, with a warning "
                        "naming each one)")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="x402conf", description="Experimental conformance and safety checks for x402.",
                                 epilog="Exit codes: 0 done; 1 an error-severity check failed (offline always; live, "
                                        "resource and report with --fail-on-error); 2 usage or configuration error, "
                                        "or an address gave no answer (with --fail-on-error, or when none gave one); "
                                        "3 nothing failed, but a check is unsupported, with --fail-on-unsupported. "
                                        "Every subcommand takes --json, --list-checks, --timeout and "
                                        "--fail-on-unsupported. "
                                        "Docs: https://github.com/atsp-protocol/x402-conformance")
    ap.add_argument("--version", action="version", version=f"x402conf {__version__}")
    sub = ap.add_subparsers(dest="mode", required=True, metavar="{demo,live,resource,offline,report,pr-comment,devnet,parity}")
    dm = sub.add_parser("demo",
                        help="run S0-S4, P1-P7 and F1-F23, F3a, F14a and S5 against a bundled mock on loopback, no wallet",
                        description="A first run with nothing to set up: a bundled mock facilitator and paid route on "
                                    "127.0.0.1, then the offline self-test. No wallet, no chain, well under a minute. "
                                    "--fault shows a failing run and its fix links.")
    dm.add_argument("--fault", choices=DEMO_FAULTS, help="serve a faulty mock to see what a failure looks like")
    dm.add_argument("--dir", help="also write the results JSON here (then x402conf report --dir works on it)")
    _convention(dm)
    pc = sub.add_parser("pr-comment", help="create or update one sticky pull request comment from a markdown file",
                        description="Posts FILE as a comment on the pull request in GITHUB_EVENT_PATH, or updates the "
                                    "comment this tool posted before. Needs GITHUB_TOKEN with pull-requests: write. "
                                    "Outside a pull request, or when the token can't comment (a fork), it warns and "
                                    "exits 0.")
    pc.add_argument("file", nargs="?")
    _convention(pc)
    fe = ("exit 1 when an error-severity check fails, and 2 when an address gives no answer (default: exit 0 and read the pass "
          "fields; 2 when no address gave one)")
    lv = sub.add_parser("live", help="S0-S4 over a facilitator's GET /supported; never signs, pays or POSTs",
                        description="S0-S4 over GET /supported. Optional credentials come from the environment only: "
                                    f"{H.AUTH_ENV} is sent as the Authorization header to the host named in "
                                    f"{H.AUTH_HOST_ENV} and to no other host, and is never printed.")
    lv.add_argument("targets", nargs="*", metavar="FACILITATOR_URL")
    _convention(lv)
    lv.add_argument("--evidence", help="directory for raw bodies, run.json and SHA256SUMS")
    lv.add_argument("--fail-on-error", action="store_true", help=fe)
    _pacing_args(lv)
    rs = sub.add_parser("resource", help="P1-P7 and P9 over one unpaid GET of a paid URL: the 402 answer and its "
                                         "PaymentRequired; P10 with --well-known",
                        description="P1-P7 (and P9 when the 402 carries the bazaar extension): one unpaid GET per URL, "
                                    "any network, V1 or V2; or one request with --method and --body for a route paid "
                                    "on POST only. Never pays.")
    rs.add_argument("targets", nargs="*", metavar="PAID_URL")
    _convention(rs)
    rs.add_argument("--fail-on-error", action="store_true", help=fe)
    rs.add_argument("--well-known", action="store_true",
                    help="also GET each origin's /.well-known/x402 once and check it against the live 402 (P10)")
    rs.add_argument("--well-known-url", metavar="URL",
                    help="P10 on this manifest in place of the root file, which is then not requested; on the paid URL's "
                         "own origin only, and a redirect of it is reported, never followed")
    rs.add_argument("--malformed-header", action="store_true",
                    help=f"also R24: one unpaid GET per malformed PAYMENT-SIGNATURE value "
                         f"({len(EXT.MALFORMED_HEADERS)} values), after a 402")
    rs.add_argument("--unpaid-head", action="store_true",
                    help="also R16a: one unpaid HEAD after a 402. HEAD is not a GET: off loopback it is sent only with "
                         "--operator-permission, and skipped without it")
    rs.add_argument("--method", default="GET", metavar="METHOD",
                    help="the paid route's method, for a route paid on POST only (default GET); recorded in each P "
                         "result and the pacing log. Off loopback a method other than GET needs --operator-permission")
    rs.add_argument("--body", metavar="FILE", default=None,
                    help="a JSON file sent as the request body (needs --method POST or another method that takes a "
                         "body); never written to the output")
    rs.add_argument("--operator-permission", metavar="REF", default=None,
                    help="reference to the operator's written permission for requests other than GET off loopback "
                         "(for example the row's consent issue URL); recorded in the results")
    rs.add_argument("--advertised", metavar="FILE", default=None,
                    help="P17 alone: one unpaid request for each address in your own list of what you advertise, held "
                         "against the terms the list gives (docs/ADVERTISED.md); a GET, or the POST, PUT or PATCH a row "
                         "names, which off loopback needs --operator-permission; takes no PAID_URL")
    _pacing_args(rs)
    rs.add_argument("--log", metavar="FILE", default=None,
                    help="also write each request and its answer to FILE, one JSON line each, and put the file's sha256 "
                         "into the results; values of Authorization and Cookie headers are not written")
    rs.add_argument("--share", action="store_true",
                    help="opt-in: write an anonymised corpus case per URL and print the link to submit a failing one; "
                         "nothing is sent")
    off = sub.add_parser("offline",
                         help="F1-F23, F3a, F14a and S5 against the built-in reference and fault-injected facilitator doubles",
                   description="Self-test of the suite: F1-F23, F3a, F14a and S5 against in-process doubles. Exits 1 unless "
                               "the reference passes and every fault-injected double is caught. It does not test your code.")
    _convention(off)
    rp = sub.add_parser("report", help="convert results JSON in a directory to SARIF 2.1.0 and JUnit XML",
                        description="Convert live.json, resource-402.json, resource-server.json and offline.json to "
                                    "SARIF or JUnit")
    rp.add_argument("--dir", default="x402-conformance", help="directory holding the results JSON files")
    rp.add_argument("--sarif", help="write SARIF 2.1.0 here (for GitHub code scanning)")
    rp.add_argument("--junit", help="write JUnit XML here (for test-report viewers)")
    rp.add_argument("--badge", help="write a shields.io endpoint badge (JSON) here")
    rp.add_argument("--fail-on-error", action="store_true", help=fe)
    _convention(rp)
    cf = sub.add_parser("ci-file", help="write the CI file that repeats the kind of run a report is of",
                        description="Reads a report of this suite and prints the workflow that repeats the same kind of run in "
                                    "your own CI: GitHub Actions, or GitLab CI with --gitlab. What a report can't know stays a "
                                    "placeholder, and the head of the file says how each is found. Nothing of the report's "
                                    "results goes into the file. It sends nothing.",
                        epilog="Exit codes: 0 the file is on stdout; 2 no file can be written from this report, and why.")
    cf.add_argument("--from", dest="report", metavar="REPORT.json", default=None,
                    help="a report of this suite, yours or one you were given")
    cf.add_argument("--gitlab", action="store_true", help="write the GitLab CI job instead")
    cf.add_argument("--list-checks", action="store_true", help="print the checks this command runs (none) as JSON, and exit")
    wt = sub.add_parser("watch", help="one unpaid GET of your own paid URL, compared with the run before",
                        description="Sends one unpaid GET to --url, and a second one 30 seconds later only when the first had "
                                    "no answer, grades it as `resource` does and compares it with --state, the file the "
                                    "run before wrote. An event is a check that passed and now fails or the other way round, "
                                    "a change of the terms, or no answer twice. github-actions-watch.yml runs it "
                                    "once a day in your own repository. Nothing is sent to anybody else.",
                        epilog="Exit codes: 0 no event; 1 an event; 2 a wrong call or a state file that is none, nothing was "
                               "sent; 3 nothing could be graded, which is no pass.")
    wt.add_argument("--url", required=False, help="your own paid URL: https, or http on loopback")
    wt.add_argument("--state", metavar="FILE", default=None, help="read when it is there, and written after the run")
    wt.add_argument("--out", metavar="FILE", default=None, help="also write the result as JSON")
    wt.add_argument("--text", metavar="FILE", default=None, help="also write what a person reads, as Markdown")
    _convention(wt)
    ev = sub.add_parser("evidence", help="verify what a report says produced it: `evidence verify REPORT [--log FILE]`; or who "
                                         "signed it: `evidence verify-signature REPORT --repo OWNER/NAME`",
                        description="Recomputes the catalogue hash of the release a report names, and the log's hash with "
                                    "--log, and compares the source commit with that release's where it is known. Reads "
                                    "files and nothing else. verify-signature asks GitHub's gh tool whether that repository's "
                                    "CI signed exactly this file (XC-396).",
                        epilog="Exit codes: 0 no difference (what could not be checked is named), or the signature holds; 1 a "
                               "difference, or not verified; 2 the file could not be read, or a wrong question.")
    ev.add_argument("action", choices=["verify", "verify-signature"])
    ev.add_argument("report")
    ev.add_argument("--log", metavar="FILE", default=None)
    ev.add_argument("--repo", metavar="OWNER/NAME", default=None,
                    help="verify-signature: the repository whose CI must have signed exactly this file; asks GitHub's gh tool")
    ev.add_argument("--commit", metavar="SHA", default=None,
                    help="verify-signature: the commit of that repository it must have been signed at")
    sub.add_parser("devnet", help="F1-F6 over real /verify and /settle on Solana devnet (self-hosted reference)",
                   add_help=False)
    sub.add_parser("parity", help="one vector set against the TypeScript, Python and Go x402 libraries, offline "
                                  "(from a checkout)", add_help=False)
    return ap


COMMENT_MARKER = "<!-- x402-conformance:sticky -->"


def badge(rows: list[dict[str, Any]], result: str | None = None) -> dict[str, Any]:
    """A shields.io endpoint badge: https://img.shields.io/endpoint?url=<where badge.json is served>."""
    failed = sum(1 for r in rows if not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"
                 and not no_answer_of(r))
    silent = any(no_answer_of(r) for r in rows)
    graded = [r for r in rows if r.get("status") != "not_applicable"]
    res = result or ("pass" if rows and not failed and not silent else "fail")
    if res == "pass":
        msg, color = f"pass {len(graded)}/{len(graded)}", "brightgreen"
    elif res in ("unsupported", "incomplete"):
        msg, color = res, "lightgrey"
    else:
        msg, color = (f"{failed} failing" if failed else "no answer" if silent else "fail"), "red"
    return {"schemaVersion": 1, "label": "x402 conformance", "message": msg, "color": color}


def _gh(method: str, url: str, token: str, body: Any = None) -> Any:
    """One GitHub API call. The token goes only where it was addressed: over https (http on loopback, for tests), and
    never on to a redirect target: a 3xx is raised as the answer, as everywhere else in the suite (XC-142)."""
    if urllib.parse.urlsplit(url).scheme.lower() != "https" and not PG.is_loopback(url):
        raise ValueError("the GitHub API URL is not https, so the token was not sent")
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "Content-Type": "application/json", "User-Agent": "x402-conformance"})
    with PG.urlopen_no_redirect(req, timeout=TIMEOUT or 20) as r:
        return json.loads(r.read() or b"null")


def pr_comment(path: str, env: dict[str, str] | None = None) -> int:
    """Create or update the one comment carrying COMMENT_MARKER. Never fails the job over a comment."""
    e = dict(os.environ if env is None else env)
    try:
        with open(e.get("GITHUB_EVENT_PATH", "")) as f:
            number = (json.load(f).get("pull_request") or {}).get("number")
    except (OSError, ValueError):
        number = None
    token, repo = e.get("GITHUB_TOKEN", ""), e.get("GITHUB_REPOSITORY", "")
    if not number or not token or not repo:
        print("::warning title=x402 Conformance::pr-comment: not a pull request run, or no token; no comment posted")
        return 0
    try:
        with open(path) as f:
            body = f.read()
    except OSError as err:   # never fail the job over a comment (the docstring's promise)
        print(f"::warning title=x402 Conformance::pr-comment: {path} could not be read ({err.strerror}); no comment posted")
        return 0
    if COMMENT_MARKER not in body:
        body = COMMENT_MARKER + "\n" + body
    api = e.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    try:
        mine = None
        for page in range(1, 11):
            batch = _gh("GET", f"{api}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", token)
            mine = next((c for c in batch if COMMENT_MARKER in (c.get("body") or "")), None)
            if mine or len(batch) < 100:
                break
        if mine:
            _gh("PATCH", f"{api}/repos/{repo}/issues/comments/{mine['id']}", token, {"body": body})
        else:
            _gh("POST", f"{api}/repos/{repo}/issues/{number}/comments", token, {"body": body})
    except (urllib.error.URLError, OSError, ValueError) as err:
        print(f"::warning title=x402 Conformance::pr-comment: could not post the comment ({err}); a fork's token "
              "is read-only, and the caller needs permissions: pull-requests: write")
        return 0
    print(f"pr-comment: {'updated' if mine else 'posted'} on {repo}#{number}")
    return 0


DEMO_FAULTS = ["no_fee_payer", "no_402"]
DEMO_FEE_PAYER = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"


def _demo_server(fault: str | None) -> tuple[http.server.ThreadingHTTPServer, str]:
    """A bundled mock facilitator (GET /supported) and paid route (GET /paid) on 127.0.0.1, read-only like the
    checks that read them. Nothing here signs, pays or reaches the network."""
    fee = None if fault == "no_fee_payer" else DEMO_FEE_PAYER
    supported = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_DEVNET,
                            "extra": {"feePayer": fee} if fee else {}}],
                 "extensions": [], "signers": {"solana:*": [DEMO_FEE_PAYER]}}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            host = self.headers.get("Host", "127.0.0.1")
            if self.path == "/supported":
                return self._send(200, {}, supported)
            if self.path == "/paid" and fault == "no_402":
                return self._send(200, {}, {"content": "served without payment"})
            if self.path == "/paid":
                pr = {"x402Version": 2, "error": "payment required",
                      "resource": {"url": f"http://{host}/paid", "description": "x402-conformance demo",
                                   "mimeType": "application/json"},
                      "accepts": [{"scheme": "exact", "network": S.SOLANA_DEVNET, "amount": "10000",
                                   "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "payTo": DEMO_FEE_PAYER,
                                   "maxTimeoutSeconds": 60, "extra": {"feePayer": fee} if fee else {}}]}
                hdr = base64.b64encode(json.dumps(pr).encode()).decode()
                return self._send(402, {"PAYMENT-REQUIRED": hdr}, {})
            return self._send(404, {}, {"error": "not found"})

        def _send(self, status: int, headers: dict[str, str], body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _nothing(c: dict[str, Any]) -> str:
    """XC-433: what stands beside a check that passed and had nothing to look at."""
    from .tiers import saw_nothing
    return " (nothing to grade)" if c["pass"] and saw_nothing(c["check"].split(" ")[0], c.get("detail")) else ""


def demo(a: argparse.Namespace) -> int:
    t0 = time.monotonic()
    srv, base = _demo_server(a.fault)
    try:
        live = H.run_live(base, timeout=TIMEOUT or 10)
        live.pop("raw", None)
        res402 = H.run_resource(base + "/paid", timeout=TIMEOUT or 15)
    finally:
        srv.shutdown()
        srv.server_close()
    off = {k: H.check_safety(f(), M.vectors()) for k, f in M.FAULTS.items()}
    off.update({k: H.check_safety(M.Reference(), M.vectors(), guard=g) for k, g in H.GUARD_FAULTS.items()})
    secs = time.monotonic() - t0
    rows = [(c, "mock facilitator") for c in live.get("checks", [])] + \
        [(c, "mock paid route") for c in res402.get("checks", [])] + \
        [(c, "suite self-test") for c in off["reference"]]
    caught = all(any(not r["pass"] for r in v) for k, v in off.items() if k != "reference")
    unsup = unsupported_ids([c for c, _ in rows])
    if getattr(a, "json", False):
        failed_checks = [c for c, _ in rows if not c["pass"] and c.get("severity", "error") == "error"
                         and c["check"].split()[0] not in unsup]
        print(json.dumps({"tool": f"x402-conformance {__version__}", "demo": True, "fault": a.fault,
                          "seconds": round(secs, 1), "self_test_caught_every_faulty_build": caught,
                          "results": [{**c, "where": w} for c, w in rows]}, indent=1))
        return finish_exit("x402conf demo", bool(failed_checks) or not caught, unsup, a.fail_on_unsupported)
    print(f"x402conf {__version__} demo: a bundled mock facilitator and paid route on loopback"
          + (f" (fault: {a.fault})" if a.fault else "") + ", then the offline self-test. No wallet, no chain.\n")
    bad = 0
    for c, where in rows:
        failing = not c["pass"] and c.get("severity", "error") == "error"
        bad += failing
        mark = "pass" if c["pass"] else ("FAIL" if failing else "warn")
        print(f"  {mark}  [{where}] {c['check']}{_nothing(c)}")
        if not c["pass"]:
            print(f"        fix: {anchor(c['check'].split()[0])}")
    caught = all(any(not r["pass"] for r in v) for k, v in off.items() if k != "reference")
    print(f"\n{len(rows) - bad}/{len(rows)} checks pass; the self-test caught "
          f"{'every' if caught else 'NOT every'} faulty build ({len(off) - 1}) in {secs:.1f} s\n")
    print("Next, check your own endpoints (read-only, nothing is paid):\n"
          "  x402conf resource https://your.api/paid\n  x402conf live https://your.facilitator\n"
          "and your server under fault injection: npx x402-conformance-svm demo, then probe --resource ...")
    if a.dir:
        os.makedirs(a.dir, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        head = {"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "demo": True}
        for name, doc in (("live.json", {**head, "mode": "live-GET-only", "results": [live]}),
                          ("resource-402.json", {**head, "mode": "resource-GET-only", "results": [res402]}),
                          ("offline.json", {**head, "mode": "offline", "results": off})):
            with open(os.path.join(a.dir, name), "w") as f:
                json.dump(doc, f, indent=1)
                f.write("\n")
    return finish_exit("x402conf demo", bool(bad) or not caught, unsup, getattr(a, "fail_on_unsupported", False))


def action_summary(env: dict[str, str] | None = None) -> int:
    """The GitHub Action's last step: job summary, `result` output and exit status. Fail-closed: a run the caller asked
    for that left no results file (a crash, a build failure, a taken port) is a failure, never a silent pass."""
    e = dict(os.environ if env is None else env)
    d = e.get("X402C_DIR", "x402-conformance")
    want = {name: e.get(var) == "true" for name, var in (("live.json", "X402C_WANT_LIVE"),
                                                          ("resource-402.json", "X402C_WANT_402"),
                                                          ("resource-server.json", "X402C_WANT_PROBE"),
                                                          ("offline.json", "X402C_WANT_OFFLINE"))}
    bad: list[str] = []
    silent: list[str] = []   # XC-431: addresses that gave no answer; red like a failure, and exit code 2 when nothing else is
    build_failed = os.path.exists(os.path.join(d, "probe-build-failed"))
    for name, wanted in want.items():
        # The probe step marks a failed build and exits 0, so fail-on-error decides the job; the summary names it. The
        # marker wins over a resource-server.json beside it: that file is an earlier run's, not this one's.
        if wanted and name == "resource-server.json" and build_failed:
            bad.append(f"{name}: building the probe failed, so nothing was run; see the step log")
        elif wanted and not os.path.exists(os.path.join(d, name)):
            bad.append(f"{name}: the requested run produced no results (it crashed or could not start); see the step log")
    rows, malformed = collect_checked(d) if os.path.isdir(d) else ([], [])
    if build_failed:  # an earlier run's probe file is neither shown nor judged
        rows = [r for r in rows if r["source"] != "resource-server.json"]
        malformed = [(n, w) for n, w in malformed if n != "resource-server.json"]
    # A results file the run left broken (a crash mid-write) is a failure the summary names; fail-on-error decides the
    # job as for any other failure, and the summary is still written.
    for name, why in malformed:
        bad.append(f"{name}: {why}; see the step log")
    unsupported = False
    # XC-294: a check that could not be graded is named in a warning, and the run reads incomplete, never pass; it fails
    # the job only with fail-on-unsupported (X402C_FAIL_ON_UNSUPPORTED=true).
    not_graded: list[str] = []
    for r in rows:
        if r["pass"] or r["severity"] != "error":
            continue
        if quiet := no_answer_of(r):
            silent.append(f"{r['target']}: {r['id']} not graded: {quiet}")
        elif isinstance(r["detail"], dict) and r["detail"].get("status") == "unsupported":
            unsupported = True
            not_graded.append(f"{r['target']}: {r['id']} unsupported, not graded (the probe can grade only Solana devnet "
                              "or Base Sepolia exact routes)")
        elif r["id"] == "RX" and isinstance(r["detail"], dict):
            bad.append(f"{r['target']}: the probe did not complete: {r['detail'].get('error')}")
        else:
            bad.append(f"{r['target']}: {r['check']}")
    # A results file the caller asked for that holds no check passed nothing: it is a failure, not a vacuous pass
    # (resource-server.json with a resource is named below, with how many checks it ran).
    stopped_named: set[str] = set()
    for name, wanted in want.items():
        if not wanted or not os.path.exists(os.path.join(d, name)) or any(r["source"] == name for r in rows) \
                or any(m == name for m, _ in malformed):  # a broken file is named above, by why it is broken
            continue
        if name == "resource-server.json":
            stopped_named.add(name)
            continue
        bad.append(f"{name}: no check ran, so nothing passed; see the step log")
    rsv = os.path.join(d, "resource-server.json")
    if want["resource-server.json"] and os.path.exists(rsv) and not build_failed:
        with open(rsv) as f:
            doc = json.load(f)
        core = [c for c in doc.get("results", []) if not c["check"].startswith(("R11", "R14"))]
        n = len(core)
        if doc.get("resource") and not doc.get("error") and not unsupported and n < 11 and all(c["pass"] for c in core):
            bad.append(f"{doc.get('resource')}: the probe stopped after {n} checks")
        elif "resource-server.json" in stopped_named and not doc.get("error"):
            bad.append("resource-server.json: no check ran, so nothing passed; see the step log")
    if not any(want.values()):
        bad.append("nothing to check: set facilitators, resources, resource-url or offline")
    fail_unsupported = e.get("X402C_FAIL_ON_UNSUPPORTED", "false") == "true"
    result = "fail" if bad or silent else ("incomplete" if not_graded else "pass")
    out = [f"## x402 Conformance: {result}", "", "| target | check | result |", "|---|---|---|"]
    for r in rows:
        mark = ("pass" if r["pass"] else "no answer" if no_answer_of(r) else "FAIL" if r["severity"] == "error"
                else r["severity"])
        target = "suite self-test (" + r["target"] + ")" if r["source"] == "offline.json" else r["target"]
        out.append(f"| {target} | {r['check']} | {mark}{_nothing(r)} |")
    said = [b for b in bad if b.endswith("see the step log") or b.startswith("nothing")] + silent
    out += [""] + [f"- {b}" for b in said]
    out += ["", "How to fix a failed check: " + DOCS + "FIXES.md", "",
            "Checks map to spec text; they are not a certification of x402 conformance. "
            "Docs: https://github.com/atsp-protocol/x402-conformance", "",
            f"Tested with x402-conformance v{__version__} by Optitransfer: {REPO}", "", CI_LINE]
    if e.get("GITHUB_STEP_SUMMARY"):
        with open(e["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("\n".join(out) + "\n")
    if os.path.isdir(d):
        failed = [r for r in rows if not r["pass"] and r["severity"] == "error" and not no_answer_of(r)]
        comment = [COMMENT_MARKER] + out[:1] + [""]
        comment += ([f"{len(rows) - len(failed) - len(silent)}/{len(rows)} checks pass."] if rows else [])
        if failed:
            comment += ["", "| target | failed check | how to fix |", "|---|---|---|"]
            comment += [f"| {r['target']} | {r['check']} | [FIXES.md#{r['id'].lower()}]({anchor(r['id'])}) |"
                        for r in failed[:50]]
        comment += [f"- {b}" for b in said]
        comment += ["", "<sub>x402-conformance " + __version__ + ". Checks map to spec text; they are not a "
                        "certification. Full table in the job summary.</sub>"]
        with open(os.path.join(d, "pr-comment.md"), "w") as f:
            f.write("\n".join(comment) + "\n")
        with open(os.path.join(d, "badge.json"), "w") as f:
            json.dump(badge(rows, result), f, indent=1)
            f.write("\n")
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a") as f:
            f.write(f"result={result}\n")
    for b in [*bad, *silent]:
        print(f"::error title=x402 Conformance::{b}")
    for b in not_graded:
        print(f"::{'error' if fail_unsupported else 'warning'} title=x402 Conformance::{b}")
    code = 1 if bad else 2 if silent else 1 if not_graded and fail_unsupported else 0
    return code if e.get("X402C_FAIL", "true") == "true" else 0


def provenance() -> dict[str, str]:
    """Who made the tool that wrote a results document (XC-95): the suite, its version, the publisher and the repo."""
    return {"suite": "x402-conformance", "version": __version__, "publisher": "Optitransfer", "repo": REPO}


PROBE_NETWORKS: Final = ("auto", S.SOLANA_DEVNET, "eip155:84532")
MAINNET_IDS: Final = frozenset({S.SOLANA_MAINNET, "eip155:1", "eip155:8453", "eip155:137", "eip155:42161", "eip155:10",
                                "eip155:43114", "eip155:56", "eip155:1329", "eip155:143", "eip155:196", "eip155:480"})
ROW_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
LOOPBACK_HOSTS: Final = ("127.0.0.1", "localhost", "::1", "[::1]")


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or ""


def action_evidence_guard(env: dict[str, str] | None = None) -> int:
    """The Action's evidence mode, before any request (XC-94): a row name, and no mainnet network for the probe."""
    e = dict(os.environ if env is None else env)
    bad: list[str] = []
    row = e.get("X402C_ROW", "")
    if not ROW_NAME.match(row):
        bad.append(f"evidence: true needs row: <name>, lower case letters, digits, '.', '_' or '-' (got {row!r})")
    net = e.get("X402C_NETWORK", "auto") or "auto"
    if net in MAINNET_IDS or net not in PROBE_NETWORKS:
        bad.append(f"evidence mode runs on testnet or devnet only: network {net!r} is not one of {', '.join(PROBE_NETWORKS)}")
    for b in bad:
        print(f"::error title=x402 Conformance::{b}")
    return 1 if bad else 0


def _networks(doc: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k in ("network", "graded_on") and isinstance(v, str):
                out.add(v)
            else:
                out |= _networks(v)
    elif isinstance(doc, list):
        for v in doc:
            out |= _networks(v)
    return out


def action_evidence(env: dict[str, str] | None = None) -> int:
    """The Action's evidence mode, after the run (XC-94): one row's evidence bundle, ready to commit as
    evidence/impl-matrix/<row>/ (run.json as the tool wrote it, a README and SHA256SUMS), and the environment."""
    e = dict(os.environ if env is None else env)
    d = e.get("X402C_DIR", "x402-conformance")
    row = e.get("X402C_ROW", "")
    if action_evidence_guard(e):
        return 1
    src = next((n for n in ("resource-server.json", "resource-402.json", "live.json")
                if os.path.isfile(os.path.join(d, n))), None)
    if src is None:
        print("::error title=x402 Conformance::evidence: no results to bundle (set resource-url, resources or facilitators)")
        return 1
    with open(os.path.join(d, src), "rb") as f:
        raw = f.read()
    doc = json.loads(raw)
    targets = [str(doc.get("resource") or "")] if src == "resource-server.json" else [
        str(r.get("target", "")) for r in doc.get("results", []) if isinstance(r, dict)]
    local = all(_host(t) in LOOPBACK_HOSTS for t in targets if t)
    mainnet = sorted(_networks(doc) & MAINNET_IDS)
    if src == "resource-server.json":
        if mainnet:
            print("::error title=x402 Conformance::evidence: the probe graded a mainnet network "
                  f"({', '.join(mainnet)}); refused")
            return 1
        facilitator = str(doc.get("facilitator_double") or "")
        if facilitator and _host(facilitator) not in LOOPBACK_HOSTS:
            print("::error title=x402 Conformance::evidence: the facilitator is not on loopback; refused")
            return 1
    environment = "devnet" if local else ("live" if mainnet else "testnet")
    out = os.path.join(d, "evidence-bundle", row)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "run.json"), "wb") as fw:
        fw.write(raw)
    summary = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
    readme = [f"# {row}: a row of the x402-conformance matrix", "",
              f"- Environment: {environment}"
              + (" (GET-only checks of an unpaid 402; nothing was paid)" if environment == "live" else ""),
              f"- Results file: `{src}`, unchanged, written by {doc.get('tool') or 'x402-conformance'}",
              f"- Target: {', '.join(t for t in targets if t) or 'none'}",
              f"- Run at: {doc.get('run_at', '')}",
              f"- Checks: {summary.get('checks', '?')}, failed: {summary.get('failed', '?')}",
              f"- Made with x402-conformance v{__version__} by Optitransfer: {REPO}", "",
              "Check the files with `shasum -a 256 -c SHA256SUMS` from this directory. To list this row, open the",
              f"'Add or update my row' form ({REPO}/issues/new?template=matrix-row.yml) or a PR that adds this",
              "directory as evidence/impl-matrix/<row>/ (docs/MATRIX.md, Rerun or get listed).", ""]
    with open(os.path.join(out, "README.md"), "w") as fm:
        fm.write("\n".join(readme))
    def _sha(n: str) -> str:
        with open(os.path.join(out, n), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    sums = "".join(f"{_sha(n)}  {n}\n" for n in ("README.md", "run.json"))
    with open(os.path.join(out, "SHA256SUMS"), "w") as fs:
        fs.write(sums)
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a") as fo:
            fo.write(f"evidence-dir={out}\nenvironment={environment}\n")
    print(f"x402 Conformance: evidence for row {row} ({environment}) in {out}")
    return 0


def evidence_verify(report: str, log: str | None) -> int:
    """x402conf evidence verify (XC-387)."""
    try:
        with open(report, encoding="utf-8") as f:
            doc = json.load(f)
        raw = None
        if log is not None:
            with open(log, "rb") as fb:
                raw = fb.read()
    except (OSError, ValueError) as e:
        print(f"x402conf evidence: could not be read: {e}", file=sys.stderr)
        return 2
    bad, notes = EV.verify(doc, raw)
    for line in notes:
        print(line)
    for line in bad:
        print(f"FAIL {line}")
    print("evidence: " + (f"{len(bad)} difference(s)" if bad else "no difference"))
    return 1 if bad else 0


def _evidence() -> dict[str, Any]:
    """Evidence v2: the format, the versions a rerun needs to reproduce the result, and the provenance."""
    return {"evidence": S.EVIDENCE_FORMAT,
            "versions": {"x402-conformance": __version__, "python": platform.python_version()},
            "provenance": provenance()}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--"]:  # `pipx run ... x402conf -- --version` passes the separator through
        args = args[1:]
    if args[:1] == ["devnet"]:
        from .devnet import runner

        return runner.main(args[1:])
    if args[:1] == ["parity"]:
        from .parity import runner as parity_runner

        return parity_runner.main(args[1:])
    ap = parser()
    a = ap.parse_args(args)
    if a.mode == "ci-file":
        if a.list_checks:
            print(list_checks("ci-file"))
            return 0
        if a.report is None:
            ap.error("ci-file needs --from REPORT.json")
        return _ci_file(a.report, a.gitlab)
    if a.mode == "evidence":   # it grades nothing, so it has no checks to list
        if a.action == "verify-signature":
            if a.repo is None or a.log is not None:
                ap.error("evidence verify-signature needs --repo OWNER/NAME, and takes no --log")
            rc, lines = signed_report.verify_signature(a.report, a.repo, a.commit)
            print("\n".join(lines))
            return rc
        if a.repo is not None or a.commit is not None:
            ap.error("--repo and --commit belong to evidence verify-signature")
        return evidence_verify(a.report, a.log)
    if a.list_checks:
        print(list_checks(a.mode))
        return 0
    if a.mode in ("live", "resource") and not a.targets and getattr(a, "advertised", None) is None:
        ap.error(f"{a.mode} needs at least one URL")  # exits 2, as before
    if a.mode == "pr-comment" and not a.file:
        ap.error("pr-comment needs FILE")
    if a.timeout is not None and not a.timeout > 0:
        ap.error("--timeout must be more than 0 seconds")
    global TIMEOUT
    TIMEOUT = a.timeout
    if a.mode == "watch":
        return _watch(a)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if a.mode == "report":
        return report(a)
    if a.mode == "demo":
        return demo(a)
    if a.mode == "pr-comment":
        rc = pr_comment(a.file)
        if a.json:
            print(json.dumps({"command": "pr-comment", "file": a.file, "exit": rc}))
        return rc
    if a.mode in ("resource", "live"):
        try:
            pacer = _pacer(a)
        except ValueError as e:
            print(f"x402conf {a.mode}: {e}", file=sys.stderr)
            return 2
    if a.mode == "resource" and a.advertised is not None:
        return _advertised(a, pacer, stamp)
    if a.mode == "resource":
        method = a.method.upper()
        body: bytes | None = None
        if not re.fullmatch(r"[A-Z]+", method):
            print(f"x402conf resource: --method takes an HTTP method, e.g. POST (got {a.method!r})", file=sys.stderr)
            return 2
        if a.body is not None and method in ("GET", "HEAD"):
            print("x402conf resource: --body needs --method POST (or another method that takes a body)", file=sys.stderr)
            return 2
        if method != "GET" and a.malformed_header:
            print("x402conf resource: --malformed-header sends GET requests; it does not go with --method", file=sys.stderr)
            return 2
        # The owner rule: live requests to third parties are GET only. A request with another method goes to a host off
        # loopback only with the operator's written permission, as R16a's HEAD does (XC-145).
        off = [t for t in a.targets if method != "GET" and not PG.is_loopback(t)]
        if off and not (a.operator_permission or "").strip():
            print(f"x402conf resource: --method {method} off loopback needs --operator-permission REF (the operator's "
                  f"written permission for requests other than GET): {', '.join(off)}", file=sys.stderr)
            return 2
        if a.body is not None:
            try:
                with open(a.body, "rb") as fb:
                    body = fb.read()
            except OSError as e:
                print(f"x402conf resource: --body {a.body} could not be read: {e.strerror}", file=sys.stderr)
                return 2
        if a.well_known_url is not None:
            other = [t for t in a.targets if not same_origin(t, a.well_known_url)]
            if other:
                print(f"x402conf resource: --well-known-url {a.well_known_url} is not on the origin of {', '.join(other)}; "
                      "nothing was sent", file=sys.stderr)
                return 2
        manifests: dict[str, Any] = {}
        reqlog = EV.RequestLog() if a.log else None
        send = pacer.wrap(reqlog.wrap(PG.urlopen_no_redirect) if reqlog else None)
        rruns = [H.run_resource(t, opener=send, well_known=a.well_known, manifests=manifests,
                                unpaid_head=a.unpaid_head, malformed_header=a.malformed_header,
                                operator_permission=a.operator_permission, method=method, body=body,
                                well_known_at=a.well_known_url,
                                timeout=TIMEOUT or 15)
                 for t in a.targets]
        for r in rruns:  # XC-133: an R24 cut short keeps its cases; the run still says what the budget left unsent
            for c in r.get("checks", []):
                d = c.get("detail") if isinstance(c.get("detail"), dict) else {}
                if c["check"].split()[0] == "R24" and d.get("incomplete") and d.get("budget"):
                    r["skipped"] = f"{r['skipped']}; {d['budget']}" if r.get("skipped") else d["budget"]
        mode = ("resource-unpaid" if a.unpaid_head or a.malformed_header or method != "GET"
                else "resource-GET-only")
        options = {k: v for k, v in (("method", method if method != "GET" else None), ("body", a.body is not None),
                                     ("well_known", a.well_known), ("well_known_url", a.well_known_url),
                                     ("malformed_header", a.malformed_header), ("unpaid_head", a.unpaid_head),
                                     ("operator_permission", bool(a.operator_permission)), ("timeout", TIMEOUT),
                                     ("max_requests", pacer.max_requests)) if v}
        written = reqlog.write(a.log) if reqlog else None
        reports = [make_report("resource-402", r["target"], r["checks"], options=options, log=written,
                               facts=r.get("buyer_facts")) for r in rruns]
        for r, rep in zip(rruns, reports, strict=True):  # "evidence" at the top names the results format, so it stands here
            r["evidence"], r["buyer_facts"] = rep["evidence"], rep["buyer_facts"]
        extra: dict[str, Any] = ({"method": method, "operator_permission": a.operator_permission} if method != "GET" else {})
        if a.well_known or a.well_known_url:   # XC-423: a manifest that was asked for and not found is said, not passed over
            extra["manifests"] = manifests_asked(rruns, manifests, a.well_known_url)
            graded = {a.well_known_url or well_known_url(r["target"]) for r in rruns for c in r.get("checks", [])
                      if c["check"].split()[0] == "P10" and c.get("status") != "not_run"}
            for line in manifest_lines(extra["manifests"], graded):
                print(f"x402conf resource: {line}", file=sys.stderr)
        print(json.dumps({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp,
                          "mode": mode, "via": H.via(), "links": LINKS, "results": rruns, **extra,
                          "pacing": pacer.summary()},
                         indent=1, sort_keys=True))
        if a.share:
            for path, link in write_cases(reports):
                print(f"x402conf: anonymised case written to {path}. " + (
                    f"Review it, then submit it here (nothing was sent):\n{link}" if link else
                    "Nothing failed, so there is no case to share."), file=sys.stderr)
        for rep in reports:
            print(funnel_footer(rep), file=sys.stderr)
        return finish_exit("x402conf resource", a.fail_on_error and failed_errors(rruns),
                           unsupported_ids([c for r in rruns for c in r.get("checks", [])]), a.fail_on_unsupported,
                           silent_of([(r["target"], c) for r in rruns for c in r.get("checks", [])]), a.fail_on_error)
    if a.mode == "live":
        try:
            runs = [H.run_live(t, opener=pacer.wrap(), timeout=TIMEOUT or 10) for t in a.targets]
        except H.UsageError as e:
            print(f"x402conf live: {e}", file=sys.stderr)
            return 2
        sums = []
        names = write_supported_evidence(a.evidence, runs)
        for r in runs:
            if a.evidence and r["target"] in names:
                sums.append(f"{r['body_sha256']}  {names[r['target']]}")
        if a.evidence and names:
            with open(os.path.join(a.evidence, SUPPORTED_INDEX), "rb") as fh:
                sums.append(f"{hashlib.sha256(fh.read()).hexdigest()}  {SUPPORTED_INDEX}")
        out = {"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": "live-GET-only",
               "results": runs, "pacing": pacer.summary()}
        text = json.dumps(out, indent=1, sort_keys=True)
        if a.evidence:
            os.makedirs(a.evidence, exist_ok=True)
            with open(os.path.join(a.evidence, "run.json"), "w") as f:
                f.write(text + "\n")
            sums.append(hashlib.sha256((text + "\n").encode()).hexdigest() + "  run.json")
            with open(os.path.join(a.evidence, "SHA256SUMS"), "w") as f:
                f.write("\n".join(sorted(sums, key=lambda s: s.split("  ")[1])) + "\n")
        print(text)
        return finish_exit("x402conf live", a.fail_on_error and failed_errors(runs),
                           unsupported_ids([c for r in runs for c in r.get("checks", [])]), a.fail_on_unsupported,
                           silent_of([(r["target"], c) for r in runs for c in r.get("checks", [])]), a.fail_on_error)
    res = {k: H.check_safety(f(), M.vectors()) for k, f in M.FAULTS.items()}
    res.update({k: H.check_safety(M.Reference(), M.vectors(), guard=g) for k, g in H.GUARD_FAULTS.items()})
    print(json.dumps({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": "offline",
                      "results": res},
                     indent=1))
    ref_ok = all(r["pass"] for r in res["reference"])
    caught = all(any(not r["pass"] for r in v) for k, v in res.items() if k != "reference")
    return finish_exit("x402conf offline", not (ref_ok and caught), unsupported_ids(res["reference"]),
                       a.fail_on_unsupported)


if __name__ == "__main__":
    sys.exit(main())
