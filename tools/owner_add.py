#!/usr/bin/env python3
# Copyright (c) 2026 Ryan Gillespie. Apache-2.0.
"""The owner's manual add (XC-217): a project we reported to, which agreed in writing and whose findings are fixed and
released, is listed from a passing run on the owner's own machine, signed with the owner's key. A run that does not
pass leaves nothing outside the machine.

    python3 tools/owner_add.py --slug SLUG --repo URL --category TYPE --version V --mode package|live
                               --consent-date YYYY-MM-DD --checklist FILE [--maintainer FILE] [--url URL]
                               [--limits FILE] [--suite DIR] [--private DIR] [--root DIR]

--mode package needs --maintainer FILE, the row schema's maintainer object (kind package: registry, name, start,
port; public data, never the checklist); its registry and name must be the checklist's release feed, so the version
gate (3) and the run read the same package. --mode live needs --url, the public paid URL; --limits FILE is the
sender's written limits, {"max_requests": N, "min_interval": S}, which may only lower the cap (8) and raise the
interval (5 s): anything else is refused before any request.

Runs only on the owner's machine: it refuses to start when CI or GITHUB_ACTIONS is set. The checklist is a private
JSON file outside the repository (refused when its path is inside the repository or git tracks it):
    {"hold": false, "unpaid_post": false, "feed": {"type": "npm|pypi|github-releases|github-tags", "name": "..."},
     "findings": [{"fixed_in": "1.2.0", ...}, ...]}
Only those named fields are read; nothing else in it is copied, printed or written. A finding is named by its position
in the list, never by an id (an id can be private or an advisory's); the evidence records only how many findings there
were and the versions that fixed them.

Order, and nothing is written before the last step:
  1. hold true: print 'waits', exit 3 (no reason, no request, no file).
  2. local gates: --consent-date, a fixed_in for every finding at or below --version, the grading suite at the pinned
     commit of matrix/queue/suite.json (XC-210).
  3. --version is the project's newest release, read from the public registry or GitHub releases through
     release_watch's fetch (XC-167); never from the project's own host.
  4. the run, graded by the suite at --suite (checked against the pin in step 2): --mode package runs the package in
     the XC-166 container (tools/maintainer_run.py run_package, suite_root --suite); --mode live runs --suite's own
     tools/url_run.py (XC-212: its refusals, the ownership proof, cap, pacing, no payment or signature header) in a
     separate process, with the consent listing and unpaid_live, and unpaid_post only when the checklist says
     unpaid_post true. A pinned suite without tools/url_run.py waits for the pin to move; nothing is sent. Every
     graded check must pass; checks a run did not run are not graded.
  5. pass: write matrix/rows/<slug>.json, evidence/owner-add/<slug>/evidence.json and payload.json (the DSSE payload:
     sha256 of the canonical evidence, payloadType application/vnd.x402conf.owner-add). The owner signs it with the
     contract's key and tool on his machine (the envelope is evidence.dsse.json) and opens the pull request himself;
     tools/verify-owner-add.mjs checks it in CI against guard/owner.pub.
A refused gate or a run that does not pass writes nothing into the repository and makes no request to GitHub beyond
the read in step 3; the result stays in --private (default: ~/x402-owner-add, outside the repository).
Exit: 0 written, 1 refused or not passed, 2 refused to start, 3 waits.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_watch as RW  # noqa: E402

PAYLOAD_TYPE = "application/vnd.x402conf.owner-add"
CATEGORIES = ("facilitator-self-hosted", "facilitator-hosted", "sdk", "merchant-paid-api", "client-wallet", "mcp-tool")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION = re.compile(r"^[A-Za-z0-9._+-]{1,40}$")
REPO = re.compile(r"^https://[A-Za-z0-9.-]+/[^\s<>|`]*$")
TIERS = {"package": "maintainer-package", "live": "maintainer-live"}


class Stop(Exception):
    """A refusal: (exit code, one line). The line never quotes the checklist."""

    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code, self.line = code, line


def canonical(v: Any) -> str:
    """The same canonical JSON as tools/verify-sig.mjs and verify-owner-add.mjs: sorted keys, no spaces, UTF-8 text.
    Floats are refused: the two languages print them differently."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        raise Stop(1, "owner_add: a float in the evidence cannot be hashed the same in Python and Node")
    if isinstance(v, list):
        return "[" + ",".join(canonical(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + canonical(v[k]) for k in sorted(v)) + "}"
    raise Stop(1, f"owner_add: cannot hash a {type(v).__name__}")


def sha256_canonical(v: Any) -> str:
    return hashlib.sha256(canonical(v).encode("utf-8")).hexdigest()


# XC-331: the evidence binds the row the owner added. The weekly freshness run later writes public release facts into
# the row's `release` block (tools/matrix_freshness.py), and, five months after its start, the date of its notice into
# `program_notice` (XC-336). They are not part of what the owner signed, so the bound hash leaves those two out, here and
# in tools/verify-owner-add.mjs. Any other change to the row unbinds the evidence.
UNBOUND_ROW_KEYS = ("release", "program_notice")


def row_sha256(row: dict[str, Any]) -> str:
    """The hash an owner-added row's evidence is bound to: the canonical row without what the weekly run writes."""
    return sha256_canonical({k: v for k, v in row.items() if k not in UNBOUND_ROW_KEYS})


def opts(argv: list[str]) -> dict[str, str]:
    names = ("--slug", "--repo", "--category", "--version", "--mode", "--consent-date", "--checklist", "--limits",
             "--suite", "--private", "--root", "--maintainer", "--url", "--first-report-date")
    o: dict[str, str] = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a not in names or i + 1 >= len(argv):
            raise Stop(2, f"owner_add: unknown or incomplete option {a!r}")
        o[a] = argv[i + 1]
        i += 2
    return o


def inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def tracked(path: Path) -> bool:
    """True when the file sits in any git work tree that tracks it."""
    r = subprocess.run(["git", "-C", str(path.parent), "ls-files", "--error-unmatch", path.name],
                       capture_output=True, text=True, check=False)
    return r.returncode == 0


def version_tuple(v: str) -> tuple[int, ...] | None:
    return RW.parse_version(v)


def at_or_below(a: str, b: str) -> bool:
    ta, tb = version_tuple(a), version_tuple(b)
    if ta is None or tb is None:
        return False
    return not RW.newer(ta, tb)


def read_checklist(path: Path) -> dict[str, Any]:
    """Only the named fields, copied by name. Nothing else in the file is kept."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(1, "owner_add: the checklist is not readable JSON") from None
    if not isinstance(doc, dict):
        raise Stop(1, "owner_add: the checklist must be a JSON object")
    findings = doc.get("findings")
    if not isinstance(findings, list):
        raise Stop(1, "owner_add: the checklist has no findings list")
    feed = doc.get("feed") if isinstance(doc.get("feed"), dict) else {}
    return {"hold": doc.get("hold") is True, "unpaid_post": doc.get("unpaid_post") is True,
            "reruns": doc.get("reruns") is True,
            "feed": {"type": feed.get("type"), "name": feed.get("name")},
            "findings": [{"fixed_in": f.get("fixed_in")} for f in findings if isinstance(f, dict)]}


def pinned_commit(root: Path) -> str:
    try:
        pin = json.loads((root / "matrix/queue/suite.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(1, "owner_add: matrix/queue/suite.json is not readable") from None
    c = pin.get("commit") if isinstance(pin, dict) else None
    if not isinstance(c, str) or not re.fullmatch(r"[0-9a-f]{40}", c):
        raise Stop(1, "owner_add: the suite is not pinned (matrix/queue/suite.json has no commit)")
    return c


def git_commit(suite: Path) -> str:
    r = subprocess.run(["git", "-C", str(suite), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def newest_release(feed: dict[str, Any], fetch: Callable[[str], Any]) -> str | None:
    url = RW.feed_url(feed)
    return RW.latest(feed["type"], fetch(url))


MAX_REQUESTS, MIN_INTERVAL = 8, 5.0  # XC-212's url mode; the sender's limits may only tighten them
GH_REPO = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")
URL = re.compile(r"^https://[A-Za-z0-9.-]+(/[^\s<>|`\\]*)?$")
# Runs the pinned suite's own url_run in a process of its own, so nothing graded comes from this checkout.
LIVE_DRIVER = """import json, sys
sys.path.insert(0, sys.argv[1] + "/tools")
import url_run
from x402conf.pacing import Pacer
a = json.loads(sys.argv[2])
doc = url_run.run(a["url"], consent=set(a["consent"]), repository=a["repository"],
                  pacer=Pacer(a["min_interval"], a["max_requests"]))
with open(a["out"], "w", encoding="utf-8") as f:
    json.dump(doc, f, default=str)
"""


def github_repository(repo: str) -> str:
    """owner/name of a GitHub repo URL: url_run's ownership proof compares the origin's manifest with it."""
    got = GH_REPO.fullmatch(repo)
    if not got:
        raise Stop(2, "owner_add: --mode live needs a https://github.com/<owner>/<name> --repo (url_run's ownership "
                      "proof)")
    return got.group(1)


def read_limits(path: str | None) -> tuple[int, float]:
    """Only max_requests and min_interval are read. A value that would raise the cap or shorten the interval is
    refused, never clamped."""
    if not path:
        return MAX_REQUESTS, MIN_INTERVAL
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(2, "owner_add: --limits is not readable JSON") from None
    cap = doc.get("max_requests", MAX_REQUESTS) if isinstance(doc, dict) else None
    gap = doc.get("min_interval", MIN_INTERVAL) if isinstance(doc, dict) else None
    if not (isinstance(cap, int) and not isinstance(cap, bool) and 1 <= cap <= MAX_REQUESTS
            and isinstance(gap, int | float) and not isinstance(gap, bool) and gap >= MIN_INTERVAL):
        raise Stop(2, f"owner_add: the sender's limits may only lower the cap ({MAX_REQUESTS}) and raise the interval "
                      f"({MIN_INTERVAL:g} s); nothing was sent")
    return cap, float(gap)


def read_maintainer(path: str | None, mode: str) -> dict[str, Any] | None:
    if not path:
        if mode == "package":
            raise Stop(2, "owner_add: --mode package needs --maintainer FILE (the row's maintainer object)")
        return None
    try:
        m = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(2, "owner_add: --maintainer is not readable JSON") from None
    if not isinstance(m, dict) or m.get("kind") != mode:
        raise Stop(2, f"owner_add: --maintainer must be the row's maintainer object of kind {mode}")
    return m


def suite_version(suite: Path) -> str | None:
    try:
        got = re.search(r'^__version__ = "([^"]+)"', (suite / "src/x402conf/__init__.py").read_text(encoding="utf-8"),
                        re.M)
    except OSError:
        return None
    return got.group(1) if got else None


def run_consent(cl: dict[str, Any]) -> list[str]:
    """One consent for the run and the row: never unpaid_head (the checklist records no such agreement)."""
    return ["listing", "unpaid_live"] + (["unpaid_post"] if cl["unpaid_post"] else [])


def run_timeout(cap: int, gap: float) -> int:
    """Long enough for every request the sender's limits allow (each up to 15 s, the suite's own request timeout, plus
    the interval), never below the 900 s the run had before."""
    return max(900, int(cap * (gap + 15) + 60))


def live_run(o: dict[str, str], private: Path, cl: dict[str, Any],
             proc: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    suite = Path(o.get("--suite") or ROOT)
    if not (suite / "tools" / "url_run.py").is_file():
        raise Stop(3, "owner_add: --mode live waits for the pin to move to a suite release with tools/url_run.py "
                      "(XC-212); nothing was sent")
    cap, gap = read_limits(o.get("--limits"))
    out = private / f"{o['--slug']}-url-run.json"
    out.unlink(missing_ok=True)
    args = {"url": o["--url"], "consent": run_consent(cl), "repository": github_repository(o["--repo"]),
            "max_requests": cap, "min_interval": gap, "out": str(out)}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_", "X402_", "PYTHON"))}
    env["PYTHONPATH"] = str(suite / "src")
    proc([sys.executable, "-B", "-c", LIVE_DRIVER, str(suite), json.dumps(args)], cwd=str(private), env=env,
         capture_output=True, timeout=run_timeout(cap, gap), check=False)
    try:
        doc = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(1, "owner_add: the live run did not complete; nothing written") from None
    results = doc.get("results") if isinstance(doc.get("results"), dict) else {}
    graded = {k: v for k, v in results.items() if isinstance(v, dict) and v.get("status") != "not_run"}
    nets = [n for n in doc.get("networks") or [] if isinstance(n, str)]
    return {"passed": doc.get("eligible") is True, "checks": [{"id": k, "pass": v.get("pass") is True}
                                                             for k, v in sorted(graded.items())],
            "suite": {"version": suite_version(suite)}, "requests": len(doc.get("requests") or []),
            "networks": nets, "url": o["--url"]}


def package_run(o: dict[str, str], private: Path, cl: dict[str, Any]) -> dict[str, Any]:
    import maintainer_run as MR
    from row_from_evidence import outcomes

    suite, root = Path(o.get("--suite") or ROOT), Path(o.get("--root") or ROOT)
    m = read_maintainer(o.get("--maintainer"), "package") or {}
    pkg = m.get("package") if isinstance(m.get("package"), dict) else {}
    if (cl["feed"]["type"], cl["feed"]["name"]) != (pkg.get("registry"), pkg.get("name")):
        raise Stop(1, "owner_add: the maintainer package is not the checklist's release feed; nothing was run")
    try:
        # gate (3) read this package's newest release from its registry: no second registry read
        plan = MR.package_plan({"version": o["--version"], "maintainer": m}, o["--version"], root, None,
                               fetch=lambda _url: 200)
    except MR.Refused as e:
        raise Stop(1, f"owner_add: {e}; nothing was run") from None
    doc = MR.run_package(plan, o["--version"], root, private, suite_root=suite)
    if doc is None:
        raise Stop(1, "owner_add: the package run did not complete; nothing written")
    checks = []
    for r in doc.get("results") if isinstance(doc.get("results"), list) else []:
        for c in (r.get("checks") if isinstance(r, dict) and isinstance(r.get("checks"), list) else [r]):
            got = outcomes({"results": [{"checks": [c]} if c is not r else c]})
            if got and got != ["na"]:   # XC-345: outcomes() leaves out a check that decides no listing
                cid = str(c.get("check") or c.get("id") or "") if isinstance(c, dict) else ""
                checks.append({"id": cid.split()[0] if cid else "?", "pass": got == ["pass"]})
    return {"passed": MR.all_passed(doc), "checks": checks, "suite": {"version": suite_version(suite)},
            "requests": 0}


def default_run(mode: str, o: dict[str, str], private: Path, cl: dict[str, Any]) -> dict[str, Any]:
    return live_run(o, private, cl) if mode == "live" else package_run(o, private, cl)


def today() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def testnets() -> frozenset[str]:
    import maintainer_run as MR

    return MR.TESTNETS


def build(o: dict[str, str], result: dict[str, Any], cl: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    mode = o["--mode"]
    nets = sorted(set(result.get("networks") or [])) if mode == "live" else []
    env = ["devnet"]
    if mode == "live":
        env = ["mainnet-only"] if any(n not in testnets() for n in nets) else ["testnet"]
    start = dt.date.fromisoformat(o["--consent-date"])
    report = o.get("--first-report-date")
    if report:
        report_day = dt.date.fromisoformat(report)
        if report_day < start:
            start = report_day
    end = RW.add_months(start, 6)
    row: dict[str, Any] = {
        "schema": "x402-conformance.matrix-row/1", "slug": o["--slug"], "project": o["--slug"], "type": o["--category"],
        "repo": o["--repo"], "languages": [], "chains": [], "networks": nets, "environments": env,
        "version": o["--version"], "tier": TIERS[mode],
        "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                    "basis": f"written agreement, {o['--consent-date']}"}}
    if cl.get("reruns"):
        row["consent"]["reruns"] = True
    row["program_start"], row["program_end"] = start.isoformat(), end.isoformat()
    if mode == "live":
        row["consent"].update({c: True for c in run_consent(cl) if c != "listing"})
    m = read_maintainer(o.get("--maintainer"), mode)
    if m is not None:
        row["maintainer"] = m
    checks = [{"id": str(c.get("id")), "pass": c.get("pass") is True} for c in result.get("checks", [])
              if isinstance(c, dict)]
    suite = result.get("suite") if isinstance(result.get("suite"), dict) else {}
    evidence = {"schema": "x402-conformance.owner-add-evidence/1", "slug": o["--slug"], "mode": mode,
                "version": o["--version"], "tier": TIERS[mode], "consent_date": o["--consent-date"], "ran_on": today(),
                "suite": {"commit": pinned_commit(Path(o.get("--root") or ROOT)), "version": suite.get("version")},
                "checks": checks, "passed": True, "requests": int(result.get("requests") or 0),
                **({"url": result["url"]} if mode == "live" and isinstance(result.get("url"), str) else {}),
                "findings_fixed": {"count": len(cl["findings"]),
                                   "fixed_in": sorted({f["fixed_in"] for f in cl["findings"]})},
                "row_sha256": row_sha256(row)}
    return row, evidence


def gate_and_run(o: dict[str, str], env: dict[str, str], fetch: Callable[[str], Any],
                 run: Callable[..., dict[str, Any]], suite_commit: Callable[[Path], str]) -> int:
    if env.get("CI") or env.get("GITHUB_ACTIONS"):
        raise Stop(2, "owner_add: runs only on the owner's own machine (CI or GITHUB_ACTIONS is set)")
    root = Path(o.get("--root") or ROOT)
    for k in ("--slug", "--repo", "--category", "--version", "--mode", "--checklist"):
        if not o.get(k):
            raise Stop(2, f"owner_add: {k} is required")
    if o["--mode"] not in TIERS:
        raise Stop(2, "owner_add: --mode is package or live")
    if o["--mode"] == "live" and not URL.fullmatch(o.get("--url") or ""):
        raise Stop(2, "owner_add: --mode live needs --url, a plain https URL")
    if o["--mode"] == "live":
        github_repository(o["--repo"])
        read_limits(o.get("--limits"))
    read_maintainer(o.get("--maintainer"), o["--mode"])
    if not SLUG.fullmatch(o["--slug"]) or o["--category"] not in CATEGORIES or not REPO.fullmatch(o["--repo"]) \
            or not VERSION.fullmatch(o["--version"]):
        raise Stop(2, "owner_add: --slug, --category, --repo or --version is not in the row schema's form")
    cpath = Path(o["--checklist"])
    if inside(cpath, root):
        raise Stop(2, "owner_add: the checklist is inside the repository; keep it in the owner's private folder")
    if not cpath.is_file():
        raise Stop(2, "owner_add: the checklist does not exist")
    if tracked(cpath):
        raise Stop(2, "owner_add: the checklist is tracked by git; keep it in an untracked private folder")
    cl = read_checklist(cpath)
    if cl["hold"]:
        raise Stop(3, "waits")
    day = o.get("--consent-date")
    if not day or not DAY.fullmatch(day):
        raise Stop(1, "owner_add: --consent-date YYYY-MM-DD is required (the day of the project's written agreement)")
    try:
        dt.date.fromisoformat(day)
    except ValueError:
        raise Stop(1, "owner_add: --consent-date is not a real day") from None
    if o.get("--first-report-date"):
        if not DAY.fullmatch(o["--first-report-date"]):
            raise Stop(2, "owner_add: --first-report-date must be YYYY-MM-DD")
        try:
            dt.date.fromisoformat(o["--first-report-date"])
        except ValueError:
            raise Stop(2, "owner_add: --first-report-date is not a real day") from None
    # findings are named by their position in the checklist only: a finding id can be a private or advisory id
    for n, f in enumerate(cl["findings"], 1):
        if not isinstance(f["fixed_in"], str) or version_tuple(f["fixed_in"]) is None:
            raise Stop(1, f"owner_add: finding {n} of the checklist has no released fixed_in version")
        if not at_or_below(f["fixed_in"], o["--version"]):
            raise Stop(1, f"owner_add: finding {n} of the checklist has fixed_in above --version {o['--version']}")
    pin = pinned_commit(root)
    if suite_commit(Path(o.get("--suite") or root)) != pin:
        raise Stop(1, f"owner_add: the grading suite is not at the pinned commit {pin[:12]} (matrix/queue/suite.json)")
    try:
        newest = newest_release(cl["feed"], fetch)
    except RW.Refused as e:
        raise Stop(1, f"owner_add: the release feed was refused ({RW.kind_of(e)})") from None
    except Exception as e:  # noqa: BLE001
        raise Stop(1, f"owner_add: the release feed could not be read ({RW.kind_of(e)})") from None
    # versions, not strings, as the fixed_in gate: tag v1.2.0 is release 1.2.0
    if newest is None or version_tuple(newest) is None or version_tuple(newest) != version_tuple(o["--version"]):
        raise Stop(1, f"owner_add: --version {o['--version']} is not the newest release ({newest})")
    private = Path(o.get("--private") or (Path.home() / "x402-owner-add"))
    if inside(private, root):
        raise Stop(2, "owner_add: --private is inside the repository")
    try:
        private.mkdir(parents=True, exist_ok=True)
        result = run(o["--mode"], o, private, cl)
    except Stop:
        raise
    except Exception as e:  # noqa: BLE001
        raise Stop(1, f"owner_add: the run did not complete ({type(e).__name__}); nothing written") from None
    checks = result.get("checks") if isinstance(result, dict) else None
    if not (isinstance(result, dict) and result.get("passed") is True and isinstance(checks, list) and checks
            and all(isinstance(c, dict) and c.get("pass") is True for c in checks)):
        raise Stop(1, "owner_add: the run did not pass; nothing written (the result stays in the private folder)")
    row, evidence = build(o, result, cl)
    import matrix_rows

    bad = matrix_rows.problems(row, str(root))
    if bad:
        raise Stop(1, f"owner_add: the row would not pass the schema ({len(bad)} problem(s), first: {bad[0][:120]}); "
                      "nothing written")
    payload = {"payloadType": PAYLOAD_TYPE, "payload_sha256": sha256_canonical(evidence)}
    rows = root / "matrix/rows"
    ev_dir = root / "evidence/owner-add" / o["--slug"]
    ev_dir.mkdir(parents=True, exist_ok=True)
    rows.mkdir(parents=True, exist_ok=True)
    (rows / f"{o['--slug']}.json").write_text(json.dumps(row, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (ev_dir / "evidence.json").write_text(json.dumps(evidence, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (ev_dir / "payload.json").write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    print(f"owner_add: written matrix/rows/{o['--slug']}.json and evidence/owner-add/{o['--slug']}/; sign "
          f"payload.json with the contract key (evidence.dsse.json), check it with node tools/verify-owner-add.mjs "
          f"{o['--slug']}, then open the pull request from this machine")
    import attestation as A  # noqa: PLC0415
    if said := A.hint(row, str(root)):   # XC-446: printed for the owner, never written
        print(f"owner_add: {said}")
    return 0


def main(argv: list[str] | None = None, env: dict[str, str] | None = None, fetch: Callable[[str], Any] | None = None,
         run: Callable[..., dict[str, Any]] | None = None, suite_commit: Callable[[Path], str] | None = None) -> int:
    try:
        return gate_and_run(opts(list(sys.argv[1:] if argv is None else argv)), dict(os.environ if env is None else env),
                            fetch or RW.fetch, run or default_run, suite_commit or git_commit)
    except Stop as s:
        print(s.line)
        return s.code


if __name__ == "__main__":
    sys.exit(main())
