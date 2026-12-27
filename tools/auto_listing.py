#!/usr/bin/env python3
"""List a conforming project automatically, only when its own CI ran the suite's workflow (XC-168).

    python3 tools/auto_listing.py check (--slug SLUG | --row-file ROW.json --doc VERIFIED.json)
                                        [--expect-commit SHA] [--dry-run] [--root DIR]
        print whether the row is eligible for the automatic path and every reason it is not. It opens, labels and
        merges nothing. --expect-commit stands in for the pinned commit (the end-to-end workflow only): a run that
        names a commit other than the pinned one is held to the check catalogue at that commit; the label and merge
        paths refuse it.
    python3 tools/auto_listing.py label --slug SLUG [--root DIR]
        run by .github/workflows/matrix-row.yml after it opens the row's pull request: fetch the project's signed run
        (the run linked in the issue), verify it (tools/attestation.py), commit the verified attestation to the row's
        branch, and label the pull request 'matrix-row: auto' at that head when the row is eligible; otherwise remove
        the label. The pull request then waits for the owner as before.
    python3 tools/auto_listing.py merge [--facts FACTS.json] [--record OUT.json] [--now ISO] [--root DIR]
        run hourly by .github/workflows/matrix-auto-merge.yml: merge each labelled pull request that passes every
        rule below, then start pages.yml. With --facts the pull requests come from the file and nothing is called on
        GitHub; what would be merged and dispatched is printed (and written to --record).

A row is eligible only when all of these hold; anything else stays on the hand path (the owner reviews and merges):
  - the run was signed by the suite's own workflow (signer 'suite-workflow'), at the pinned commit, on a
    GitHub-hosted runner, for the row's repository (tools/attestation.py verify records these from the certificate)
  - the suite is current, at least one check ran and every check that ran passed; a run with any other result is
    refused with the single neutral line of tools/attestation.py (NOT_LISTED, XC-165), naming no check and no count
  - no check the package run grades (GRADED below: the tier-1 external checks for a server, S0-S4 for a facilitator)
    is missing; every other applicable check is recorded 'needs the self-hosted run' and the row is listed at tier 1,
    never tier 2; every not-applicable check carries the reason the suite derives from the row type and the offer the
    probe read (derived_na below); there is no other way to declare a check not applicable
  - the row form is valid with all four consents, and the signed run.json names this row and carries all four
    consents (listing, data_license, testnet_only, badge): ticks in an issue alone never make a row automatic
  - XC-230: the signed run.json names the workflow run it came from (run: id, attempt and start time in UTC), and they
    are the run and the attempt the attestation's certificate names (runInvocationURI); a file without them is judged
    as before only when it names a suite release that did not write them (1.7.2 or earlier, LAST_WITHOUT_RUN)

A labelled pull request merges only when it was opened by github-actions[bot] from a branch of this repository,
changes only that row's files (matrix/rows/<slug>.json, matrix/attestations/<slug>.json and the files
tools/matrix_rows.py generates from them, which its --check proves are generated; README.md and docs/MATRIX.md
only inside their generated block, so any other byte of either that differs from the base is refused), has carried
the label for 24 hours
at an unchanged head, has no 'matrix-row: hold' label, and the eligibility recomputed from the files at that head
passes. The owner vetoes with 'matrix-row: hold' or by closing the pull request.

Nothing here prints a token, a gh output or an environment value: messages name the field that failed, never its
value.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

AUTO = "matrix-row: auto"
HOLD = "matrix-row: hold"
BOT = "github-actions[bot]"
HOLD_HOURS = 24
DEMO_SLUG = "atsp-protocol--x402-conformance-demo"
DEMO_HOLD_HOURS = 1
SUITE_WORKFLOW = "atsp-protocol/x402-conformance/.github/workflows/conformance.yml"
REPOSITORY = "atsp-protocol/x402-conformance"
ARTIFACT = "x402-conformance-run"
CONSENT_KEYS = ("listing", "data_license", "testnet_only", "badge")
STAMP = "matrix-row: auto at "
ROWS = "matrix/rows"
OUT = "matrix/attestations"
PIN = "matrix/queue/suite.json"
GENERATED = ("README.md", "docs/MATRIX.md", "docs/ADOPTION.md", "docs/LAUNCH.md", "docs/site/matrix/index.html",
             "docs/site/matrix/rows.json")
SHA = re.compile(r"^[0-9a-f]{40}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

# XC-230: run.json names its workflow run. LAST_WITHOUT_RUN is the last release whose run.json does not: a file that
# names it or an earlier release may lack the block; a later release writes it, and its file must carry it. The run and
# the attempt are compared with the ones the attestation's certificate names; the messages name no value of the file.
LAST_WITHOUT_RUN = (1, 7, 2)   # 1.7.2 was cut without XC-230: its run.json has no run block
RUN_KEYS = frozenset({"id", "attempt", "started"})
RUN_ID = re.compile(r"[1-9][0-9]{0,19}")
RUN_STARTED = re.compile(r"[0-9]{4}-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-6][0-9]Z")
RUN_URI = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/([1-9][0-9]{0,19})"
                     r"/attempts/([1-9][0-9]{0,19})")
R_NO_RUN = "the attested run.json does not name the workflow run it came from, which its suite release writes"
R_RUN_FORM = "the attested run.json names its workflow run in a form the suite does not write"
R_RUN_UNMATCHED = "the attestation names no run and attempt, so the run the run.json names cannot be matched to it"
R_OTHER_RUN = "the attested run.json names another workflow run than the one its attestation was made in"

# The row types the package run grades, and what it grades them as.
KIND = {"facilitator-self-hosted": "facilitator", "facilitator-hosted": "facilitator", "merchant-paid-api": "server",
        "sdk": "server", "mcp-tool": "server"}

FACILITATOR = ("S", "F")
SERVER = ("P", "R", "W", "D", "G", "U", "B", "X")
CLIENT_ONLY = ("R23",)
PAYMENT_ID = ("R12", "R13", "R14", "R20a", "R20c")
R_FACILITATOR = "the row is a facilitator: resource-server checks do not apply"
R_SERVER = "the row is a resource server: facilitator checks do not apply"
R_CLIENT = "client checks apply to clients and wallets, not to this row"
# XC-172: a client row's only not-applicable check is C5, for a client the row declares returns_response (a fetch
# wrapper that hands the Response back by design); C1, C2 and C3 are graded on every client row.
R_RETURNS = "the client returns the response to its caller"
CLIENT_GRADED = ("C1", "C2", "C3", "C5")
R_SIWX = "the offer carries no sign-in-with-x extension"
R_PAYID = "the offer carries no payment-identifier extension"
R_UPTO = "the offer has no upto scheme"
R_BATCH = "the offer carries no batch-settlement extension"
R_MCP = "the server is not an MCP tool server"
R_A2A = "the server does not use the A2A transport"
R_BAZAAR = "the 402 carries no bazaar extension"
R_WELLKNOWN = "the origin serves no /.well-known/x402"
R_PERMIT2 = "the offer has no EVM exact Permit2 transfer"
# What the package run grades from outside the container (unpaid requests to 127.0.0.1): a server the tier-1 external
# checks, a facilitator S0-S4 (GET /supported). Every other applicable check needs the project's own self-hosted run
# and is recorded not_run with this reason; it never counts as passed, and the row is listed at tier 1, not tier 2.
GRADED = {"server": frozenset({"P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10", "R16a", "R24"}),
          "facilitator": frozenset({"S0", "S1", "S2", "S3", "S4"})}
R_SELF_HOSTED = "needs the self-hosted run"
# XC-212, mode: url. A project's own CI checks its own deployed URL with unpaid requests only (tools/url_run.py): the
# 402 checks, P10 on its manifest and R16a only when its HEAD was consented. R24 is never sent in url mode (its requests
# carry a malformed PAYMENT-SIGNATURE), so it is not_run with R_SELF_HOSTED. Url mode is the only mode that accepts a
# mainnet network id; container (package) runs and every other path keep the testnet ids of maintainer_run.TESTNETS.
GRADED_URL = frozenset({"P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10"})
MODES = ("container", "url")
URL_CONSENT = "unpaid_live"
POST_CONSENT = "unpaid_post"


def graded_url(consent: object) -> frozenset[str]:
    """What a url-mode run grades, from the consent the run itself carries."""
    head = isinstance(consent, dict) and consent.get("unpaid_head") is True
    return GRADED_URL | ({"R16a"} if head else frozenset())


def family(cid: str) -> str:
    return re.match(r"[A-Z]+", cid).group(0) if re.match(r"[A-Z]+", cid) else ""  # type: ignore[union-attr]


def derived_na(kind: str, offer: object, ids: list[str]) -> dict[str, str]:
    """The checks that do not apply to a row of this kind with this offer, each with the one reason the suite
    accepts. maintainer_run.py writes these reasons; check() refuses any other not_applicable."""
    o = offer if isinstance(offer, dict) else {}
    ext = set(o.get("extensions") or []) if isinstance(o.get("extensions"), list) else set()
    schemes = set(o.get("schemes") or []) if isinstance(o.get("schemes"), list) else set()
    transport = o.get("transport") if isinstance(o.get("transport"), str) else "http"
    na: dict[str, str] = {}
    for cid in ids:
        f = family(cid)
        if f == "C" or cid in CLIENT_ONLY:
            na[cid] = R_CLIENT
        elif kind == "server" and f in FACILITATOR:
            na[cid] = R_SERVER
        elif kind == "facilitator" and f in SERVER:
            na[cid] = R_FACILITATOR
        elif kind != "server":
            continue
        elif f == "W" and "sign-in-with-x" not in ext:
            na[cid] = R_SIWX
        elif cid in PAYMENT_ID and "payment-identifier" not in ext:
            na[cid] = R_PAYID
        elif f == "U" and "upto" not in schemes:
            na[cid] = R_UPTO
        elif f == "B" and "batch-settlement" not in ext:
            na[cid] = R_BATCH
        elif f == "X" and transport != "mcp":
            na[cid] = R_MCP
        elif f == "G" and transport != "a2a":
            na[cid] = R_A2A
        elif cid in ("D1", "P9") and "bazaar" not in ext:
            na[cid] = R_BAZAAR
        elif cid == "P10" and o.get("well_known") is not True:
            na[cid] = R_WELLKNOWN
        elif cid == "R21" and o.get("permit2") is not True:
            na[cid] = R_PERMIT2
    return na


def client_listable(results: dict[str, dict[str, object]], *, returns_response: bool, has_max: bool) -> list[str]:
    """Every reason a client run (tools/maintainer_run.py, kind client) is not listed; empty when it is. results maps
    a check id to its status and, for a not-applicable one, its reason. Passing only (XC-165): C1 and C3 must pass; C2
    runs and must pass exactly when the row gives max_amount_atomic; C5 passes, or is not applicable with the one
    reason R_RETURNS when the row declares returns_response. Any other status, check or reason lists nothing."""
    bad: list[str] = []
    want = ["C1", "C3", "C5"] + (["C2"] if has_max else [])
    extra = sorted(set(results) - set(want))
    if extra:
        bad.append(f"result(s) for checks this client run does not grade: {', '.join(extra)}")
    for cid in want:
        e = results.get(cid)
        st = e.get("status") if isinstance(e, dict) else None
        if st == "pass":
            continue
        if st == "not_applicable" and cid == "C5" and returns_response and e.get("reason") == R_RETURNS:  # type: ignore[union-attr]
            continue
        if st == "not_applicable":
            bad.append(f"{cid} is not applicable to a client row" if cid != "C5" else
                       f"C5 is not applicable only with the reason '{R_RETURNS}', for a row that declares "
                       "returns_response")
        else:
            bad.append(f"{cid} did not pass" if st is not None else f"{cid} has no result")
    return bad


def load(path: str) -> object:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def repo_of(row: dict[str, object]) -> str:
    return str(row.get("repo") or "").rstrip("/").removeprefix("https://github.com/")


def run_of(doc: dict[str, object]) -> dict[str, object] | None:
    try:
        run = json.loads(str(doc.get("run_json")))
    except ValueError:
        return None
    return run if isinstance(run, dict) else None


def release_of(run: dict[str, object]) -> tuple[int, int, int] | None:
    s = run.get("suite")
    m = re.fullmatch(r"([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})", str(s.get("version") if isinstance(s, dict) else None))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def run_identity(run: dict[str, object], attested: object) -> str | None:
    """XC-230: None when the run.json names the run its attestation was made in, or is a file of a release that did
    not name it; otherwise the one reason."""
    if "run" not in run:
        rel = release_of(run)
        return R_NO_RUN if rel is not None and rel > LAST_WITHOUT_RUN else None
    blk = run["run"]
    if (not isinstance(blk, dict) or set(blk) != RUN_KEYS
            or not all(isinstance(blk[k], str) for k in RUN_KEYS)
            or not RUN_ID.fullmatch(blk["id"]) or not RUN_ID.fullmatch(blk["attempt"])
            or not RUN_STARTED.fullmatch(blk["started"])):
        return R_RUN_FORM
    m = RUN_URI.fullmatch(attested) if isinstance(attested, str) else None
    if m is None:
        return R_RUN_UNMATCHED
    return None if (blk["id"], blk["attempt"]) == (m.group(1), m.group(2)) else R_OTHER_RUN


def registry_ids(root: str) -> list[dict[str, object]]:
    """The check-id registry of the tree at root (docs/check-ids.json): every id with its first release. Empty when it
    cannot be read, and then no id is known to belong to an earlier release."""
    try:
        got = load(os.path.join(root, "docs", "check-ids.json"))
    except (OSError, ValueError):
        return []
    ids = got.get("ids") if isinstance(got, dict) else got
    return [e for e in ids if isinstance(e, dict)] if isinstance(ids, list) else []


def eligibility(row: object, doc: object, pin: dict[str, object], commit: str, root: str) -> list[str]:
    """Every reason the row is not eligible for the automatic path; empty when it is."""
    import attestation as A  # noqa: PLC0415
    import matrix_rows as M  # noqa: PLC0415
    bad: list[str] = []
    if not isinstance(row, dict):
        return ["the row file is missing or not a row"]
    slug = str(row.get("slug") or "")
    problems = M.problems(row, root)
    if problems:
        bad.append(f"the row form is not valid ({len(problems)} problem(s)); see tools/matrix_rows.py")
    consent = row.get("consent") if isinstance(row.get("consent"), dict) else {}
    lacking = [k for k in CONSENT_KEYS if consent.get(k) is not True]  # type: ignore[union-attr]
    if lacking:
        bad.append(f"the row lacks consent: {', '.join(lacking)}")
    if not SHA.match(commit):
        return bad + ["no suite release is pinned (matrix/queue/suite.json): nothing is listed automatically"]
    if not isinstance(doc, dict) or not doc:
        return bad + ["no verified attestation of the suite's workflow for this row"]
    if doc.get("signer") != "suite-workflow":
        return bad + ["signed by the project's own workflow, not the suite's (signer 'project-workflow')"]
    # XC-210: the signer digest must be the commit or a recorded tag object of ONE unexpired accepted release (the pin
    # or the one before it, for 30 days); the run's own suite commit is held to that release by suite_status below.
    expect = None if commit == pin.get("commit") else commit
    entries = A.accepted_entries(pin, A.today_utc(), expect)
    matched = doc.get("accepted") if isinstance(doc.get("accepted"), dict) else None
    pool = [e for e in entries if not matched or e.get("commit") == matched.get("commit")]  # type: ignore[union-attr]
    if not any(doc.get("signer_digest") == dg for e in pool for dg, _ in A.entry_digests(e)):
        bad.append("signed by the suite's workflow at another commit or tag object than an accepted release")
    if doc.get("runner") != "github-hosted":
        bad.append("the run was not on a GitHub-hosted runner")
    if doc.get("source_repository") != repo_of(row):
        bad.append("the attestation is from another repository than the row's")
    elif why := A.number_problem(row, doc.get("source_repository_number"), doc.get("source_owner_number"), root):
        bad.append(why)   # XC-446: the same name is not enough
        if isinstance(doc.get("source_repository_number"), str) and "has no entry" in why:
            bad.append(A.entry_to_add(slug, repo_of(row), doc["source_repository_number"], doc.get("source_owner_number") or 0))
    if doc.get("suite_status") != "current":
        bad.append("tested with an earlier suite release than the accepted ones")
    run = run_of(doc)
    if run is None:
        return bad + ["the attested run.json is missing or not JSON"]
    gate = A.passing(run)
    if gate:
        return [gate]  # passing only (XC-165): this one neutral line alone, no check id or count, nothing else
    if run.get("row") != slug:
        bad.append("the attested run.json names another row than this one")
    ident = run_identity(run, doc.get("run") if isinstance(doc, dict) else None)
    if ident:
        bad.append(ident)
    mode = run.get("mode", "container")
    if mode not in MODES:
        bad.append("the attested run.json names a mode the suite does not have (container or url)")
    rowc = consent if isinstance(consent, dict) else {}
    runc = run.get("consent") if isinstance(run.get("consent"), dict) else {}
    if mode == "url":
        if rowc.get(URL_CONSENT) is not True:  # type: ignore[union-attr]
            bad.append(f"a url-mode row needs consent.{URL_CONSENT}")
        if runc.get(URL_CONSENT) is not True:  # type: ignore[union-attr]
            bad.append(f"the attested url-mode run carries no {URL_CONSENT} consent")
        posts = [q for q in run.get("requests") or [] if isinstance(q, dict) and str(q.get("method", "")).upper() == "POST"]
        if posts and not (rowc.get(POST_CONSENT) is True and runc.get(POST_CONSENT) is True):  # type: ignore[union-attr]
            bad.append(f"the url-mode run sent a POST, which needs {POST_CONSENT} in both the attested consent and the row")
    else:
        from maintainer_run import TESTNETS  # noqa: PLC0415
        nets = [str(n) for n in (row.get("networks") or []) + (run.get("networks") or [])]  # type: ignore[operator]
        main = sorted({n for n in nets if n not in TESTNETS})
        if main:
            bad.append(f"a mainnet network id ({', '.join(main[:5])}) is accepted only in url mode")
    rc = run.get("consent")
    if not isinstance(rc, dict) or not rc:
        bad.append("the attested run.json carries no consent: ticks in the issue alone never list a row automatically")
    else:
        miss = [k for k in CONSENT_KEYS if rc.get(k) is not True]
        if miss:
            bad.append(f"the attested consent lacks: {', '.join(miss)}")
    kind = KIND.get(str(row.get("type")))
    if kind is None:
        bad.append("the package run grades resource servers and facilitators; this row type is not one")
    elif run.get("type") != kind:
        bad.append(f"the attested run graded another row type than this row's ({kind})")
    ids = [str(c) for c in (pin.get("checks") or [])]
    # XC-345: a run signed at the release before the pinned one never had the ids the pinned release added. Such an id
    # is not "missing" from it; a result it does carry is judged like any other. Without the registry nothing is excused.
    # And an id that decides no listing (x402conf.tiers) is no reason for or against a row.
    later: set[str] = set()
    if matched and matched.get("tag") != pin.get("tag"):
        known = registry_ids(root)
        later = set(ids) - set(A.T.ids_of_release(ids, matched.get("tag"), known)) if known else set()
    ids = [c for c in ids if A.T.decides_listing(c)]
    graded = graded_url(run.get("consent")) if run.get("mode") == "url" else GRADED.get(str(kind), frozenset())
    res = A.T.for_listing(run.get("results"))
    na = derived_na(str(kind), run.get("offer"), ids)
    ran = 0
    failed = False
    missing: list[str] = []
    undeclared: list[str] = []
    for cid in ids:
        e = res.get(cid)  # type: ignore[union-attr]
        st = e.get("status") if isinstance(e, dict) else None
        if st in ("pass", "fail", "warn"):
            ran += 1
            failed = failed or st != "pass"
        elif st == "not_applicable":
            if cid not in na or e.get("reason") != na[cid]:  # type: ignore[union-attr]
                undeclared.append(cid)
        elif (st == "not_run" and cid not in na and cid not in graded
              and e.get("reason") == R_SELF_HOSTED):  # type: ignore[union-attr]
            continue  # outside what the package run grades: shown as needing the self-hosted run
        elif e is None and cid in later:
            continue  # the release this run was signed at did not have the check yet
        else:
            missing.append(cid)
    extra = sorted(set(res) - set(ids))  # type: ignore[arg-type]
    if ran == 0:
        bad.append("no check ran")
    if failed:
        return [A.NOT_LISTED]  # unreachable after the gate above; kept fail-closed
    if missing:
        bad.append(f"{len(missing)} applicable check(s) missing: {', '.join(missing[:20])}")
    if undeclared:
        bad.append("not applicable without the reason the suite derives from the row type and offer: "
                   + ", ".join(undeclared[:20]))
    if extra:
        bad.append(f"{len(extra)} result(s) for checks the pinned suite does not have")
    return bad


def pinned_commit(pin: dict[str, object], expect: str | None) -> str:
    return expect if expect is not None else str(pin.get("commit") or "")


def check_files(root: str, slug: str) -> tuple[object, object]:
    rp = os.path.join(root, ROWS, f"{slug}.json")
    dp = os.path.join(root, OUT, f"{slug}.json")
    row = load(rp) if os.path.isfile(rp) else None
    doc = load(dp) if os.path.isfile(dp) else None
    return row, doc


def opts(argv: list[str], keys: tuple[str, ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k in keys:
        if k in argv:
            i = argv.index(k)
            if i + 1 >= len(argv):
                raise SystemExit(f"auto_listing: {k} needs a value")
            out[k] = argv[i + 1]
    return out


def check_ids(pin: dict[str, object], expect: str | None, root: str) -> list[str] | None:
    """The check ids a run is held to. A run at the pinned commit, and every run that names no commit, is held to the
    pinned release's own list. A run checked against --expect-commit at any other commit is held to the catalogue at
    that commit: before a release is pinned, and on a pull request that adds a check after one is, where the pinned
    list would count the new check's result as one the suite does not have. None if that catalogue can't be read."""
    if expect is None or expect == str(pin.get("commit") or ""):
        return [str(c) for c in (pin.get("checks") or [])]
    import pin_suite  # noqa: PLC0415 - tools/ is on the path wherever auto_listing runs
    return pin_suite.checks_at(root, expect)


def cmd_check(argv: list[str], root: str) -> int:
    o = opts(argv, ("--slug", "--row-file", "--doc", "--expect-commit"))
    pin = load(os.path.join(root, PIN))
    assert isinstance(pin, dict)
    if "--slug" in o:
        if not SLUG.match(o["--slug"]):
            print("auto_listing: not eligible: not a row slug")
            return 1
        row, doc = check_files(root, o["--slug"])
    elif "--row-file" in o and "--doc" in o:
        row = load(o["--row-file"]) if os.path.isfile(o["--row-file"]) else None
        doc = load(o["--doc"]) if os.path.isfile(o["--doc"]) else None
    else:
        print(__doc__)
        return 2
    expect = o.get("--expect-commit")
    if expect is not None and not SHA.match(expect):
        print("auto_listing: --expect-commit takes a 40-hex commit")
        return 2
    ids = check_ids(pin, expect, root)
    if ids is None:
        print(f"auto_listing: not eligible: the check catalogue at {expect} cannot be read in this clone")
        return 1
    bad = eligibility(row, doc, {**pin, "checks": ids}, pinned_commit(pin, expect), root)
    tag = " (dry run: nothing opened, labelled or merged)" if "--dry-run" in argv else ""
    if bad:
        print(f"auto_listing: not eligible{tag}; the row stays on the hand path:")
        for b in bad:
            print(f"auto_listing: - {b}")
        return 1
    print(f"auto_listing: eligible{tag}")
    return 0


# GitHub calls. Output of gh is parsed, never printed; its stderr is dropped.
def gh(args: list[str], root: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["gh", *args], cwd=root, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return p.returncode, p.stdout


def git(args: list[str], root: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return p.returncode, p.stdout.strip()


def cmd_label(argv: list[str], root: str) -> int:
    import attestation as A  # noqa: PLC0415
    import matrix_rows as M  # noqa: PLC0415
    o = opts(argv, ("--slug",))
    slug = o.get("--slug", "")
    if not SLUG.match(slug):
        print("auto_listing: label needs --slug")
        return 2
    branch = os.environ.get("BRANCH", "")
    rc, out = gh(["pr", "list", "--head", branch, "--state", "open", "--json", "number,labels,comments"], root)
    try:
        prs = json.loads(out) if rc == 0 else []
    except ValueError:
        prs = []
    if not prs or not isinstance(prs[0], dict) or not isinstance(prs[0].get("number"), int):
        print("auto_listing: no open pull request for this row; nothing labelled")
        return 0
    pr = prs[0]
    num = str(pr["number"])
    has = any(isinstance(lb, dict) and lb.get("name") == AUTO for lb in pr.get("labels") or [])
    row, evidence, _bad = M.from_issue(os.environ.get("ISSUE_BODY", ""), os.environ.get("ISSUE_URL", ""))
    m = M.RUN_URL.match(evidence)
    reasons: list[str] = []
    if row.get("slug") != slug:
        reasons.append("the issue's row is not this row")
    elif not m:
        reasons.append("no run of the suite's workflow is linked in the issue")
    else:
        d = tempfile.mkdtemp(prefix="x402-auto-")
        try:
            rc, _ = gh(["run", "download", m.group(2), "-R", m.group(1), "-n", ARTIFACT, "-D", d], root)
            f = os.path.join(d, "run.json")
            if rc != 0 or not os.path.isfile(f):
                reasons.append(f"the linked run has no artifact {ARTIFACT} with run.json")
            else:
                doc, why = A.verify_suite(f, slug, root, None)
                if doc is None:
                    reasons += why
                else:
                    A.apply_suite(doc, root)
        finally:
            shutil.rmtree(d, ignore_errors=True)
    if not reasons:
        pin = load(os.path.join(root, PIN))
        assert isinstance(pin, dict)
        row_f, doc_f = check_files(root, slug)
        reasons = eligibility(row_f, doc_f, pin, pinned_commit(pin, None), root)
    if reasons:
        if has:
            gh(["pr", "edit", num, "--remove-label", AUTO], root)
        print("auto_listing: not eligible for the automatic path; the pull request waits for the owner:")
        for r in reasons:
            print(f"auto_listing: - {r}")
        return 0
    git(["add", ROWS, OUT, *GENERATED, "docs/site/badge"], root)
    if git(["diff", "--cached", "--quiet"], root)[0] != 0:
        git(["commit", "-q", "-m", f"Attach the suite workflow's signed run to the matrix row {slug}"], root)
        if git(["push", "-q", "origin", branch], root)[0] != 0:
            print("auto_listing: pushing the verified attestation failed; nothing labelled")
            return 1
    _, head = git(["rev-parse", "HEAD"], root)
    if not SHA.match(head):
        return 1
    gh(["label", "create", AUTO, "--force"], root)
    gh(["label", "create", HOLD, "--force"], root)
    stamped = [c.get("body", "") for c in pr.get("comments") or [] if isinstance(c, dict)
               and (c.get("author") or {}).get("login") in (BOT, "github-actions")]
    if has and stamped and stamped[-1].strip() == STAMP + head:
        print(f"auto_listing: eligible; already labelled at {head}")
        return 0
    if has:  # a new head starts the 24 hours again
        gh(["pr", "edit", num, "--remove-label", AUTO], root)
    if gh(["pr", "edit", num, "--add-label", AUTO], root)[0] != 0:
        print("auto_listing: labelling the pull request failed")
        return 1
    gh(["pr", "comment", num, "--body", STAMP + head], root)
    print(f"auto_listing: eligible; labelled '{AUTO}' at {head}; it merges after {HOLD_HOURS} hours unless the "
          f"owner adds '{HOLD}' or closes it")
    return 0


def iso(t: object) -> datetime.datetime | None:
    try:
        return datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
    except ValueError:
        return None


def allowed_paths(slug: str) -> set[str]:
    return {f"{ROWS}/{slug}.json", f"{OUT}/{slug}.json", f"docs/site/badge/{slug}.svg", *GENERATED}


def rules(pr: dict[str, object], now: datetime.datetime, *, demo_hold: bool = False, root: str = ""
          ) -> tuple[str | None, list[str]]:
    """The row slug and every rule of the pull request itself that fails (before the recomputation)."""
    bad: list[str] = []
    files = [str(f) for f in pr.get("files") or []] if isinstance(pr.get("files"), list) else []
    rows = [f for f in files if re.fullmatch(rf"{ROWS}/[a-z0-9][a-z0-9-]{{0,62}}\.json", f)]
    slug = rows[0][len(ROWS) + 1:-5] if len(rows) == 1 else None
    if slug is None:
        bad.append("it does not change exactly one row file")
    else:
        extra = [f for f in files if f not in allowed_paths(slug)]
        if extra:
            bad.append(f"it changes {len(extra)} path(s) outside the row's files")
        if f"{OUT}/{slug}.json" not in files and not pr.get("removes"):
            bad.append("it carries no verified attestation for the row")
    if pr.get("author") != BOT:
        bad.append(f"it was not opened by {BOT}")
    if pr.get("head_repository") != pr.get("base_repository") or not pr.get("base_repository"):
        bad.append("its head is not a branch of this repository")
    labels = pr.get("labels") if isinstance(pr.get("labels"), list) else []
    if HOLD in labels:  # type: ignore[operator]
        bad.append(f"it has '{HOLD}'")
    if AUTO not in labels:  # type: ignore[operator]
        bad.append(f"it has no '{AUTO}' label")
    at = iso(pr.get("labelled_at"))
    hold = DEMO_HOLD_HOURS if (demo_hold and slug == DEMO_SLUG) else HOLD_HOURS
    if at is None or at.tzinfo is None or (now - at).total_seconds() < hold * 3600:
        bad.append(f"the label is younger than {hold} hours")
    if pr.get("labelled_by") != BOT:
        bad.append(f"the label was not set by {BOT}")
    head = str(pr.get("head_sha") or "")
    if not SHA.match(head) or pr.get("labelled_sha") != head and not (
            root and slug and only_brought_up(root, str(pr.get("labelled_sha") or ""), head, slug)):
        bad.append("the head changed after it was labelled")
    return slug, bad


def out(args: list[str], root: str) -> str | None:
    """What git says, or None when it says no."""
    p = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def only_brought_up(root: str, labelled: str, head: str, slug: str) -> bool:
    """XC-435: whether main was merged into the row's branch since it was labelled, and nothing else happened to it: each
    commit since is a merge whose first parent is the branch before and whose second is a commit of main, and the row and
    its attestation are the same bytes. Who made the commits is not asked: the bytes are. What else a commit could have
    slipped in is held by the checks of the merged tree. So the 24 hours belong to the row and not to the head."""
    if not SHA.match(labelled) or not SHA.match(head):
        return False
    lines = out(["rev-list", "--first-parent", "--parents", f"{labelled}..{head}"], root)
    if not lines:
        return False
    before = head
    for ln in lines.split("\n"):
        sha, *parents = ln.split()
        if sha != before or len(parents) != 2 or out(["merge-base", "--is-ancestor", parents[1], "HEAD"], root) is None:
            return False
        before = parents[0]
    own = (f"{ROWS}/{slug}.json", f"{OUT}/{slug}.json")
    return before == labelled and all(
        out(["rev-parse", "-q", "--verify", f"{labelled}:{f}"], root)
        == out(["rev-parse", "-q", "--verify", f"{head}:{f}"], root) for f in own)


def merged_tree(pr: dict[str, object], root: str, slug: str) -> tuple[str | None, list[str]]:
    """XC-435: a copy of what main will be when this pull request is merged: git's own merge of the two commits, written to
    a folder. Nothing of the head runs. (Until then the head's files were laid over today's main, which is neither: one
    sentence in main's README, or another row, turned every waiting row red.) With --facts that hold the files themselves
    (pr['tree']) they are laid over the base, as there are no commits to merge."""
    if isinstance(pr.get("tree"), dict):
        tree = head_tree(pr, root, slug)
        return tree, [] if tree else ["the head's files could not be read"]
    head = str(pr.get("head_sha") or "")
    if not SHA.match(head) or out(["cat-file", "-e", f"{head}^{{commit}}"], root) is None:
        return None, ["the head's files could not be read"]
    p = subprocess.run(["git", "-C", root, "merge-tree", "--write-tree", "--name-only", "HEAD", head],
                       capture_output=True, text=True)
    tree_id = p.stdout.split("\n", 1)[0].strip()
    if p.returncode != 0 or not SHA.match(tree_id):
        return None, ["it conflicts with main"]
    changed = (out(["diff", "--name-only", "--no-renames", "HEAD", tree_id], root) or "").split("\n")
    extra = [f for f in changed if f and f not in allowed_paths(slug)]
    if extra:
        return None, [f"merged, it changes {len(extra)} path(s) outside the row's files"]
    # a link is followed by every check below, and an executable reads like any other file: only the tree says what a file is
    plain = "100644 blob"
    odd = [f for f in changed if f and not (out(["ls-tree", tree_id, "--", f], root) or plain).startswith(plain)]
    if odd:
        return None, [f"merged, it makes something else than a plain file of {', '.join(odd)}"]
    d = tempfile.mkdtemp(prefix="x402-merged-")
    if subprocess.run(f"git -C '{root}' archive {tree_id} | tar -x -C '{d}'", shell=True, capture_output=True).returncode != 0:
        shutil.rmtree(d, ignore_errors=True)
        return None, ["the merged files could not be written"]
    return d, []


def head_tree(pr: dict[str, object], root: str, slug: str) -> str | None:
    """A copy of the base tree with the pull request's files at its head: from --facts (pr['tree']) or git."""
    d = tempfile.mkdtemp(prefix="x402-head-")
    rc = subprocess.run(f"git -C '{root}' archive HEAD | tar -x -C '{d}'", shell=True, capture_output=True).returncode
    if rc != 0:
        shutil.rmtree(d, ignore_errors=True)
        return None
    tree = pr.get("tree")
    for path in allowed_paths(slug):
        if isinstance(tree, dict):
            if path not in tree:
                continue
            data = str(tree[path]).encode()
        else:
            if git(["cat-file", "-e", f"{pr['head_sha']}:{path}"], root)[0] != 0:
                continue
            p = subprocess.run(["git", "-C", root, "show", f"{pr['head_sha']}:{path}"], capture_output=True)
            data = p.stdout
        os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
        with open(os.path.join(d, path), "wb") as f:
            f.write(data)
    return d


def removal_due(slug: str, root: str, facts: object = None) -> bool:
    """XC-344: whether tools/discover_rows.py, asked again now, still finds that this row has to go (the topic is gone, or
    14 days without a passing run). The label and the hold alone never remove a row."""
    import discover_rows as D  # noqa: PLC0415
    try:
        got = facts if isinstance(facts, dict) else D.facts_from_github(root)
    except D.Unreadable:
        return False
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    prs = D.discover(root, {**got, "open_prs": []}, str(got.get("today") or day))["prs"]
    return any(p["slug"] == slug and str(p["kind"]).startswith("remove") for p in prs)


def outside_block(md: bytes, start: str, end: str) -> bytes | None:
    """md without its one generated block (markers included); None when the markers are not there exactly once."""
    a, b = start.encode(), end.encode()
    if md.count(a) != 1 or md.count(b) != 1 or md.index(b) < md.index(a):
        return None
    return md[:md.index(a)] + md[md.index(b) + len(b):]


def outside_generated(root: str, tree: str) -> list[str]:
    """README.md, docs/MATRIX.md and docs/ADOPTION.md equal the base outside their generated block, byte for byte."""
    import matrix_rows as M  # noqa: PLC0415
    bad: list[str] = []
    for path, start, end, name in ((M.README, M.RSTART, M.REND, "README"), (M.MD_OUT, M.START, M.END, M.MD_OUT),
                                   (M.ADOPTION, M.ASTART, M.AEND, M.ADOPTION)):
        try:
            p = subprocess.run(["git", "-C", root, "show", f"HEAD:{path}"], capture_output=True, timeout=300)
            with open(os.path.join(tree, path), "rb") as f:
                head = f.read()
        except (OSError, subprocess.SubprocessError):
            bad.append(f"{name} outside the matrix block: the base or head file could not be read")
            continue
        base_out = outside_block(p.stdout, start, end) if p.returncode == 0 else None
        head_out = outside_block(head, start, end)
        if base_out is None or head_out is None or base_out != head_out:
            bad.append(f"{name} outside the matrix block: {path} differs from the base outside its generated block")
    return bad


def ci_checks(tree: str) -> list[str]:
    """The checks CI runs on matrix files, in the merged tree: the rows and table, the attestations, and the README."""
    bad: list[str] = []
    for name, cmd in (("tools/matrix_rows.py --check", ["tools/matrix_rows.py", "--check", "--root", tree]),
                      ("tools/launch_page.py --check", ["tools/launch_page.py", "--check", "--root", tree]),
                      ("tools/attestation.py check", ["tools/attestation.py", "check", "--root", tree])):
        p = subprocess.run([sys.executable, os.path.join(ROOT, *cmd[:1]), *cmd[1:]], capture_output=True)
        if p.returncode != 0:
            bad.append(f"{name} fails at the head, merged with main")
    readme = os.path.join(tree, "README.md")
    if not os.path.isfile(readme) or "docs/MATRIX.md" not in open(readme, encoding="utf-8").read():
        bad.append("the README's matrix block is missing at the head")
    return bad


def reverify(doc: dict[str, object], row: dict[str, object], commit: str, root: str) -> bool:
    """Run gh attestation verify again on the committed run.json bytes, at the pinned commit (live merge only)."""
    import attestation as A  # noqa: PLC0415
    d = tempfile.mkdtemp(prefix="x402-rv-")
    try:
        f = os.path.join(d, "run.json")
        with open(f, "w", encoding="utf-8", newline="") as fh:
            fh.write(str(doc.get("run_json")))
        pin = load(os.path.join(root, PIN))
        pin = pin if isinstance(pin, dict) else {}
        entries = A.accepted_entries(pin, A.today_utc(), None if commit == pin.get("commit") else commit)
        facts = A.signer_facts(f, repo_of(row), entries, root)
        return (facts.get("signer") == "suite-workflow"
                and not A.number_problem(row, facts.get("source_repository_number"), facts.get("source_owner_number"), root))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def live_facts(root: str) -> dict[str, object]:
    rc, out = gh(["pr", "list", "--state", "open", "--label", AUTO, "--json",
                  "number,author,headRefOid,headRepository,headRepositoryOwner,isCrossRepository,files,labels"], root)
    try:
        prs = json.loads(out) if rc == 0 else []
    except ValueError:
        prs = []
    rc, repo = gh(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], root)
    base = repo.strip() if rc == 0 else ""
    facts: list[dict[str, object]] = []
    for p in prs if isinstance(prs, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("number"), int):
            continue
        n = p["number"]
        login = (p.get("author") or {}).get("login")
        _, tl = gh(["api", f"repos/{base}/issues/{n}/timeline", "--paginate"], root)
        try:
            events = json.loads(tl) if tl else []
        except ValueError:
            events = []
        lab = [e for e in events if isinstance(e, dict) and e.get("event") == "labeled"
               and (e.get("label") or {}).get("name") == AUTO]
        stamps = [e for e in events if isinstance(e, dict) and e.get("event") == "commented"
                  and (e.get("user") or {}).get("login") == BOT and str(e.get("body", "")).startswith(STAMP)]
        head, changed = str(p.get("headRefOid") or ""), [f.get("path") for f in p.get("files") or [] if isinstance(f, dict)]
        gone = [f for f in changed if str(f).startswith(f"{ROWS}/") and git(["cat-file", "-e", head], root)[0] == 0
                and git(["cat-file", "-e", f"{head}:{f}"], root)[0] != 0]
        facts.append({
            "number": n, "removes": bool(gone),
            "author": BOT if login in ("app/github-actions", BOT) else login,
            "head_repository": base if p.get("isCrossRepository") is False else "fork",
            "base_repository": base,
            "head_sha": p.get("headRefOid"),
            "files": [f.get("path") for f in p.get("files") or [] if isinstance(f, dict)],
            "labels": [lb.get("name") for lb in p.get("labels") or [] if isinstance(lb, dict)],
            "labelled_at": lab[-1].get("created_at") if lab else None,
            "labelled_by": (lab[-1].get("actor") or {}).get("login") if lab else None,
            "labelled_sha": str(stamps[-1].get("body", ""))[len(STAMP):].strip() if stamps else None,
        })
    return {"pulls": facts}


def cmd_merge(argv: list[str], root: str) -> int:
    if "--expect-commit" in argv:
        print("auto_listing: merge never takes --expect-commit; it always reads matrix/queue/suite.json")
        return 2
    o = opts(argv, ("--facts", "--record", "--now"))
    offline = "--facts" in o
    facts = load(o["--facts"]) if offline else live_facts(root)
    now = iso(o.get("--now") or (facts.get("now") if isinstance(facts, dict) else None)
              or datetime.datetime.now(datetime.timezone.utc).isoformat())
    if now is None or now.tzinfo is None:
        print("auto_listing: --now must be an ISO time with a zone")
        return 2
    pin = load(os.path.join(root, PIN))
    assert isinstance(pin, dict)
    actions: list[dict[str, object]] = []
    pulls = facts.get("pulls") if isinstance(facts, dict) else []
    demo_hold = os.environ.get("X402_DEMO_SHORT_HOLD", "").lower() in ("1", "true", "yes")
    for pr in pulls if isinstance(pulls, list) else []:
        if not isinstance(pr, dict):
            continue
        num = pr.get("number")
        slug, bad = rules(pr, now, demo_hold=demo_hold, root=root)
        if not bad and slug:
            tree, why_not = merged_tree(pr, root, slug)
            if tree is None:
                bad += why_not
            else:
                try:
                    hpin = load(os.path.join(tree, PIN))
                    assert isinstance(hpin, dict)
                    commit = pinned_commit(hpin, None)
                    if pr.get("removes"):   # XC-344: the row's files are gone at the head, and the reason still holds
                        for gone in (f"{ROWS}/{slug}.json", f"{OUT}/{slug}.json", f"docs/site/badge/{slug}.svg"):
                            if os.path.isfile(os.path.join(tree, gone)):
                                os.remove(os.path.join(tree, gone))
                        row, doc = {}, {}
                        due = removal_due(slug, root, pr.get("discover") if offline else None)
                        why = [] if due else ["the row is not due for removal any more"]
                    else:
                        row, doc = check_files(tree, slug)
                        why = eligibility(row, doc, hpin, commit, tree)
                    if why:
                        bad.append(f"eligibility recomputed at the head fails ({len(why)} reason(s))")
                        bad += [f"  {w}" for w in why]
                    else:
                        bad += ci_checks(tree)
                        bad += outside_generated(root, tree)
                        if not bad and not offline and not pr.get("removes") and not reverify(doc, row, commit, root):  # type: ignore[arg-type]
                            bad.append("the committed run's signature does not verify at the pinned commit")
                finally:
                    shutil.rmtree(tree, ignore_errors=True)
        if bad:
            print(f"auto_listing: #{num} not merged:")
            for b in bad:
                print(f"auto_listing: - {b}")
            continue
        if not offline:
            # what was tried is what is merged: this head (--match-head-commit) into this main; if main moved, next hour
            now_main = (out(["ls-remote", "origin", "refs/heads/main"], root) or "").split("\t")[0]
            if not now_main or now_main != out(["rev-parse", "HEAD"], root):
                print(f"auto_listing: #{num} not merged: main moved while it was checked; the next run looks again")
                continue
            rc, _ = gh(["pr", "merge", str(num), "--squash", "--match-head-commit", str(pr["head_sha"])], root)
            if rc != 0:
                print(f"auto_listing: #{num} merge refused by GitHub")
                continue
        actions.append({"merge": num, "head": pr["head_sha"], "slug": slug})
        print(f"auto_listing: #{num} merged ({slug}) at {pr['head_sha']}")
    if actions:
        if not offline:
            gh(["workflow", "run", "pages.yml", "--ref", "main"], root)
        actions.append({"dispatch": "pages.yml"})
        print("auto_listing: pages.yml dispatched (a merge by the workflow token starts no push workflow)")
    if "--record" in o:
        with open(o["--record"], "w", encoding="utf-8") as f:
            json.dump(actions, f, indent=1)
            f.write("\n")
    return 0


# Every flag the tool takes. opts() matches whole arguments, so --flag=value would be ignored without a word; main()
# refuses that spelling for any of these before a path runs.
FLAGS = ("--slug", "--row-file", "--doc", "--expect-commit", "--facts", "--record", "--now", "--root", "--dry-run")


def main(argv: list[str]) -> int:
    for a in argv:
        if "=" in a and a.split("=", 1)[0] in FLAGS:
            print(f"auto_listing: {a.split('=', 1)[0]} takes its value as the next argument; write it as two arguments,"
                  f" not {a!r}")
            print(__doc__)
            return 2
    root = os.path.abspath(opts(argv, ("--root",)).get("--root", ROOT))
    cmd = argv[:1]
    if cmd == ["check"]:
        return cmd_check(argv[1:], root)
    if cmd == ["label"]:
        if "--expect-commit" in argv:
            print("auto_listing: label never takes --expect-commit; it always reads matrix/queue/suite.json")
            return 2
        return cmd_label(argv[1:], root)
    if cmd == ["merge"]:
        return cmd_merge(argv[1:], root)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
