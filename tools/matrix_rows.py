#!/usr/bin/env python3
"""Project rows of the matrix, from the 'Add or update my row' issue form (XC-96).

    python3 tools/matrix_rows.py --from-issue FILE --issue-url URL [--root DIR] [--github-output FILE]
        parse an issue body written by .github/ISSUE_TEMPLATE/matrix-row.yml, validate it against
        matrix/schema/row.schema.json and the public-safe rules below, and write matrix/rows/<slug>.json and the
        regenerated docs/MATRIX.md. With evidence JSON in the issue, the run goes through tools/row_from_evidence.py
        first (the same refusals) and becomes evidence/impl-matrix/<slug>/. Exit 1, writing nothing, on any problem.
    python3 tools/matrix_rows.py --write [--root DIR]    regenerate the listed-projects table in docs/MATRIX.md and
                                                         the README.md "Conformance matrix" block
    python3 tools/matrix_rows.py --counts DIR [--root DIR]   write the two count files of the README's badges into DIR
                                                         (matrix-count.json, adoption-count.json; XC-355), from the
                                                         tree. The build of the site runs it (.github/workflows/
                                                         pages.yml) and no count is committed (XC-381). Exit 1,
                                                         writing nothing, when one of them can't be made
    python3 tools/matrix_rows.py --aging [--today YYYY-MM-DD] [--root DIR]   the owner's private list: rows not tested on
                                                         the current suite for 30 days or more (terminal only, writes
                                                         nothing, never run by a workflow; XC-213)
    python3 tools/matrix_rows.py --labels FILE [--root DIR]   FILE is the repository's labels as `gh label list --json
                                                         name` writes them. Exit 1, naming each one, when a label that
                                                         an issue form or a workflow needs is not in it
    python3 tools/matrix_rows.py --check [--root DIR]    exit 1 when a row file breaks the schema or the rules, the
                                                         table is stale or hand-edited, or docs/MATRIX.md's own text
                                                         (headers and prose, not project names) has score, rank or
                                                         certification wording

Public-safe rules, on top of the schema: all three consents ticked (listing, CC BY 4.0 for public results, testnet-only
probes), no email address anywhere, no secret-looking value (a 64-hex string, a key or a mnemonic), only https links,
and a contact that is a public handle. The table never shows a score or a rank: environment and passed/run come only from
committed evidence, and every row links the form to add or update it.

Passing only (XC-165): a row shows the latest version whose run passed every check it ran. Results with a failing
check are never shown: such a row is left out of every table, page and badge, and --check names it so it is
withdrawn (tools/matrix_withdraw.py). A withdrawn slug, listed in matrix/withdrawn.json, keeps a grey 'not listed'
badge so a README that still embeds it shows that.
"""
from __future__ import annotations

import datetime
import html
import json
import os
import pathlib
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf import tiers as T  # noqa: E402
from x402conf.discovery import Validator  # noqa: E402

SCHEMA = "matrix/schema/row.schema.json"
ROWS = "matrix/rows"
MD_OUT = "docs/MATRIX.md"
COMPAT = "docs/compat-matrix.json"
PAGE_DIR = "docs/site/matrix"
BADGES = "docs/site/badge"
STALE_DAYS = 30
PIN = "matrix/queue/suite.json"
PROGRAM_MONTHS = 6
NOTICE_MONTHS = 5
START, END = "<!-- matrix-rows:start -->", "<!-- matrix-rows:end -->"
README = "README.md"
LAUNCH = "docs/LAUNCH.md"
README_ROWS = 20   # projects in the front page's table, the newest by run date; the Pages matrix has all (XC-292)
RSTART, REND = "<!-- matrix:start -->", "<!-- matrix:end -->"
ADOPTION = "docs/ADOPTION.md"
ASTART, AEND = "<!-- adoption-rows:start -->", "<!-- adoption-rows:end -->"
# README links are absolute: the PyPI page renders README.md without the repository, so a relative link is dead there
# (audit A7, XC-225).
BLOB = "https://github.com/atsp-protocol/x402-conformance/blob/main"
WITHDRAWN = "matrix/withdrawn.json"
NOT_LISTED = "not listed"
REPO = "https://github.com/atsp-protocol/x402-conformance"
FORM = f"{REPO}/issues/new?template=matrix-row.yml"
PAGES = "https://atsp-protocol.github.io/x402-conformance"
TYPES = {"facilitator (self-hosted)": "facilitator-self-hosted", "facilitator (hosted)": "facilitator-hosted",
         "sdk": "sdk", "merchant / paid api": "merchant-paid-api", "client / wallet": "client-wallet", "mcp tool": "mcp-tool"}
LABELS = {
    "project": "Project name", "type": "Type", "repo": "Repository URL", "site": "Docs or site URL",
    "languages": "Languages", "chains": "Chain families", "networks": "Networks (CAIP-2 ids)",
    "environments": "Environments you offer", "testnet_endpoint": "Testnet endpoint URL (if any)",
    "version": "Version or commit", "evidence": "Full-suite run with an attestation (optional)",
    "contact": "Public contact handle", "consent": "Consent",
}
RUN_URL = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/actions/runs/([0-9]{1,20})/?$")
CONSENTS = {"listing": "list this project", "data_license": "CC BY 4.0", "testnet_only": "testnet-only probes",
            "badge": "Display the badge in our README with attribution to Optitransfer/x402-conformance"}
HOOK = ("Free run program", "Install the notify hook")
MAINTAINER = ("Maintainer run", "Optitransfer may run the suite against the endpoint or package named here, by arrangement")
# XC-229: url mode through the form. A ticked box is written into the row's consent; an unticked one is never written,
# so a row without the ticks is as before. The signed run must carry the same consent (tools/auto_listing.py).
URL_MODE = ("url mode (a service that runs only in production)",
            {"unpaid_live": "unpaid_live: my CI may send unpaid GET requests to my own URL",
             "unpaid_post": "unpaid_post: my CI may send one unpaid POST"})
# The facilitator kind's written permission (XC-171), from the facilitator's operator. Written to the row only when
# ticked, so a row without it reads as before.
FACILITATOR_OPERATOR = ("Facilitator operator",
                        "I operate this facilitator and give Optitransfer written permission for the unpaid facilitator run")
UNPAID_HEAD = "also allow one unpaid HEAD request per tier-1 run"  # R16a off loopback needs the operator's permission
RERUNS = "rerun the same checks on each new release of my project and of the suite during the free period"
WORDING = re.compile(r"(?i)\bcertified\b|\boverall score\b|\brank(ed|ing)?\b|\b[0-9]{1,3}\s*/\s*100\b|\bscore\s*:")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET = re.compile(r"(?i)\b[0-9a-f]{64}\b|-----BEGIN|\bmnemonic\b|\bseed phrase\b|\bprivate key\b|\bsk_live_")


def sections(body: str) -> dict[str, str]:
    """The issue form's rendering: '### <label>' then the answer; an empty answer is '_No response_'."""
    out: dict[str, str] = {}
    parts = re.split(r"^### +(.+?)\s*$", body.replace("\r\n", "\n"), flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        v = parts[i + 1].strip()
        out[parts[i].strip()] = "" if v == "_No response_" else v
    return out


def items(v: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,\n]", v) if x.strip()]


def slug(name: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")[:63]


def own_text(md: str) -> str:
    """docs/MATRIX.md without the values that come from projects: table body rows are dropped (their cells are project
    names, links, handles, versions and generated counts) and table headers and prose are kept. The wording rule
    applies to this text, so a project called, say, agent-score is listed under its own name without tripping it."""
    out, prev_table = [], False
    for line in md.splitlines():
        is_table = line.lstrip().startswith("|")
        if is_table and prev_table and not re.match(r"^\s*\|[\s:|-]+\|\s*$", line):
            prev_table = True
            continue
        out.append(line)
        prev_table = is_table
    return "\n".join(out)


def wording(md: str) -> list[str]:
    return [f"{MD_OUT} has score, rank or certification wording in its own text: {m.group(0)!r}"
            for m in WORDING.finditer(own_text(md))]


def add_months(day: str, n: int) -> str:
    d = datetime.date.fromisoformat(day)
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).day
    return datetime.date(y, m, min(d.day, last)).isoformat()


def from_issue(body: str, issue_url: str, today: str = "") -> tuple[dict[str, object], str, list[str]]:
    """The row, the link to a full-suite run with an attestation (if any), and the problems found reading the form."""
    s = sections(body)
    bad: list[str] = []
    for key, label in LABELS.items():
        if label not in s and key not in ("evidence", "testnet_endpoint", "site", "start", "path"):
            bad.append(f"the form has no '{label}' section")
    ticked = {k: bool(re.search(r"^- \[[xX]\] .*" + re.escape(w), s.get(LABELS["consent"], ""), re.M | re.I))
              for k, w in CONSENTS.items()}
    for k, ok in ticked.items():
        if not ok:
            bad.append(f"consent not given: '{CONSENTS[k]}' must be ticked; nothing is listed without it")
    ticked["hook"] = bool(re.search(r"^- \[[xX]\] .*" + re.escape(HOOK[1]), s.get(HOOK[0], ""), re.M | re.I))
    ticked["unpaid_head"] = bool(re.search(r"^- \[[xX]\] .*" + re.escape(UNPAID_HEAD), s.get(HOOK[0], ""), re.M | re.I))
    if re.search(r"^- \[[xX]\] .*" + re.escape(RERUNS), s.get(HOOK[0], ""), re.M | re.I):
        ticked["reruns"] = True
    ticked["maintainer_run"] = bool(re.search(r"^- \[[xX]\] .*" + re.escape(MAINTAINER[1]), s.get(MAINTAINER[0], ""),
                                              re.M | re.I))
    if re.search(r"^- \[[xX]\] .*" + re.escape(FACILITATOR_OPERATOR[1]), s.get(FACILITATOR_OPERATOR[0], ""), re.M | re.I):
        ticked["facilitator_operator"] = True
    for key, words in URL_MODE[1].items():
        if re.search(r"^- \[[xX]\] .*" + re.escape(words), s.get(URL_MODE[0], ""), re.M | re.I):
            ticked[key] = True
    endpoint = s.get(LABELS["testnet_endpoint"], "").strip()
    envs = items(s.get(LABELS["environments"], ""))
    if ticked["hook"] and not (endpoint and "testnet" in envs):
        bad.append("the free run program runs the external checks against your public testnet endpoint: give its URL "
                   "and offer testnet")
    if envs == ["mainnet-only"] and (endpoint or ticked["maintainer_run"]):
        # 'mainnet-only' is listed as live-not-run and nothing is probed: a form that asks for a run beside it says two things
        where, run_too = f"'{LABELS['testnet_endpoint']}'", ticked["maintainer_run"]
        said = ([f"gave {where}"] if endpoint else []) + (["ticked 'Maintainer run'"] if run_too else [])
        out = ([f"leave {where} empty"] if endpoint else []) + (["untick 'Maintainer run'"] if run_too else [])
        bad.append(f"you chose 'mainnet-only', which is listed and never run, and you {' and '.join(said)}. If I may run the "
                   f"checks on a test network, choose 'testnet' and name test networks alone in '{LABELS['networks']}'; "
                   f"if not, {' and '.join(out)}")
    t = s.get(LABELS["type"], "").strip().lower()
    evidence = s.get(LABELS["evidence"], "").strip()
    repo = s.get(LABELS["repo"], "").strip().rstrip("/")
    m = RUN_URL.match(evidence)
    if evidence and not (m and f"https://github.com/{m.group(1)}" == repo):
        bad.append("the full-suite run must be a link to a workflow run in your own repository, "
                   "https://github.com/<owner>/<repo>/actions/runs/<id>, that ran the Action with attest: true")
    row: dict[str, object] = {
        "schema": "x402-conformance.matrix-row/1",
        "slug": slug(s.get(LABELS["project"], "")),
        "project": s.get(LABELS["project"], "").strip(),
        "type": TYPES.get(t, t),
        "repo": s.get(LABELS["repo"], "").strip() or None,
        "site": s.get(LABELS["site"], "").strip() or None,
        "languages": items(s.get(LABELS["languages"], "")),
        "chains": items(s.get(LABELS["chains"], "")),
        "networks": items(s.get(LABELS["networks"], "")),
        "environments": items(s.get(LABELS["environments"], "")),
        "testnet_endpoint": s.get(LABELS["testnet_endpoint"], "").strip() or None,
        "version": s.get(LABELS["version"], "").strip(),
        "contact": s.get(LABELS["contact"], "").strip(),
        "consent": ticked,
        "source_issue": issue_url,
        "evidence": None, "tier": None, "attestation": None,
        "program_start": None, "program_end": None,
    }
    if LABELS["networks"] in s and not row["networks"]:
        # an issue can be edited until the field is empty, and the schema takes an empty list: a row without a network
        # tells a reader nothing, and the maintainer run's rule has nothing to hold it against
        bad.append(f"'{LABELS['networks']}' names no network: write the CAIP-2 id of each network your project runs on, for "
                   "example eip155:84532")
    if ticked["hook"] or ticked.get("reruns"):
        day = today or datetime.date.today().isoformat()
        row["program_start"], row["program_end"] = day, add_months(day, PROGRAM_MONTHS)
    return row, evidence, bad


def two_things(row: dict[str, object]) -> str:
    """A row of type 'MCP tool' that also gives an endpoint may mean the tool or the API behind it: a run of one says nothing
    about the other. The form can't know which, so the row is taken and its sender is told."""
    if row.get("type") != "mcp-tool" or not row.get("testnet_endpoint"):
        return ""
    return ("One thing to look at: the row is of type 'MCP tool' and also gives a testnet endpoint. A run of an MCP tool says "
            "nothing about the API behind it. If that address is the API and you want the API listed, change the type to "
            "'merchant / paid API' and give the API's own version. If it is the MCP server's address, leave it as it is.")


def maintainer_run_refusal(row: dict[str, object]) -> str:
    """What the maintainer run that this row ticks would refuse, in words for the project, or "". The form's check said
    'Your row is valid' of a row that ticked the maintainer run and named a main network; the run refuses such a row whole,
    and the project heard of it days later, from a person. The rule asked here is the run's own (tools/maintainer_run.py,
    row_refusal): the two can't say different things. A row without the tick is not held to it."""
    consent = row.get("consent")
    if not isinstance(consent, dict) or consent.get("maintainer_run") is not True:
        return ""
    from maintainer_run import NOT_TESTNET, row_refusal, testnets_of  # noqa: PLC0415
    asked = dict(row)
    if not isinstance(asked.get("maintainer"), dict) and str(row.get("type")).startswith("facilitator"):
        # What a run runs is arranged later, by a maintainer. Until then a facilitator's row is held to the longest list a run
        # of it could be given, so the form never refuses what a run would take.
        asked["maintainer"] = {"kind": "facilitator"}
    why = row_refusal(asked, str(row.get("slug")))
    if not why:
        return ""
    arranged = asked.get("maintainer")
    kind = arranged.get("kind") if isinstance(arranged, dict) else None
    networks = row.get("networks")
    off = sorted({str(n) for n in (networks if isinstance(networks, list) else [])} - testnets_of(kind))
    if why == NOT_TESTNET and off:
        return ("you ticked 'Maintainer run', and that run goes to test networks alone: it would refuse this row, which names "
                f"{', '.join(off)} (a main network, or one this suite does not know). Take {'it' if len(off) == 1 else 'them'} "
                "out of 'Networks (CAIP-2 ids)', or untick 'Maintainer run': a row that asks for no maintainer run may name a "
                "main network. The test networks are listed in docs/MATRIX.md")
    return f"you ticked 'Maintainer run', and that run would refuse this row: {why}"


def problems(row: object, root: str) -> list[str]:
    schema = json.load(open(os.path.join(root, SCHEMA), encoding="utf-8"))
    bad = Validator(schema).validate(row)
    text = json.dumps(row)
    if EMAIL.search(text):
        bad.append("an email address: use a public handle; the matrix never shows emails")
    if SECRET.search(text):
        bad.append("something that looks like a secret (a 64-hex value, a key or a mnemonic): remove it")
    if isinstance(row, dict):
        consent = row.get("consent") if isinstance(row.get("consent"), dict) else {}
        if "basis" in consent:  # type: ignore[operator]
            # XC-217: the owner's manual add commits no handle and no issue, and lists at a maintainer tier.
            # The schema keeps contact required for every form row; only the owner-added shape omits it.
            bad = [b for b in bad if b != "at /: required property 'contact' is missing"]
            for k in ("contact", "source_issue"):
                if k in row:
                    bad.append(f"{k}: a row with consent.basis (the owner's manual add) carries no {k}")
            if row.get("tier") not in (T.TIER_MPACKAGE, T.TIER_MLIVE):
                bad.append(f"tier: a row with consent.basis is listed at {T.TIER_MPACKAGE} or {T.TIER_MLIVE}")
        else:
            # XC-344: the bot's row (repo_id and caller_workflow) has the signed run as its consent, and no issue
            found = isinstance(row.get("repo_id"), int) and isinstance(row.get("caller_workflow"), str)
            for k in ("contact",) if found else ("contact", "source_issue"):
                if k not in row:
                    bad.append(f"{k}: required (only the owner's manual add, with consent.basis, has none)")
        if row.get("environments") and "mainnet-only" in row["environments"] and len(row["environments"]) > 1:
            bad.append("environments: mainnet-only cannot be combined with testnet or devnet")
        if row.get("tier") == T.TIER2 and not row.get("attestation"):
            bad.append("tier 2 (Full suite (self-hosted)) needs a verified attestation in matrix/attestations/")
        if row.get("tier") == T.TIER1 and not row.get("evidence") and not row.get("attestation"):
            bad.append("tier 1 (External-verified) needs the run queue's evidence or the suite workflow's signed run")
    return bad


def evidence_version_problems(r: dict[str, object], root: str) -> list[str]:
    """A row's version equals the version its evidence ran, when the evidence's run.json records one (a maintainer run):
    a row and its evidence move together (tools/row_from_evidence.py --update), so the page never shows one version
    beside another version's run."""
    ev = str(r.get("evidence") or "")
    rj = os.path.join(root, ev, "run.json")
    if not ev or not os.path.isfile(rj):
        return []
    try:
        ran = json.load(open(rj, encoding="utf-8")).get("version")
    except (ValueError, AttributeError):
        return [f"{ev}/run.json: not JSON"]
    if ran is None or norm(ran) == norm(r.get("version")):
        return []
    return [f"version {r.get('version')} but its evidence ran version {ran}: a row and its evidence move together "
            "(tools/row_from_evidence.py --update)"]


def load_rows(root: str) -> tuple[list[dict[str, object]], list[str]]:
    d = os.path.join(root, ROWS)
    out, bad = [], []
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not name.endswith(".json"):
            continue
        try:
            r = json.load(open(os.path.join(d, name), encoding="utf-8"))
        except ValueError:
            bad.append(f"{ROWS}/{name}: not JSON")
            continue
        bad += [f"{ROWS}/{name}: {p}" for p in problems(r, root)]
        if isinstance(r, dict) and r.get("slug") != name[:-5]:
            bad.append(f"{ROWS}/{name}: slug {r.get('slug')!r} does not match the file name")
        if isinstance(r, dict):
            bad += [f"{ROWS}/{name}: {p}" for p in evidence_version_problems(r, root)]
        out.append(r)
    return out, bad


def environment(r: dict[str, object], run: dict[str, object] | None) -> str:
    if run:
        return str(run.get("environment") or "devnet")
    envs = r.get("environments") or []
    if r.get("type") == "facilitator-hosted":   # in reach once its operator names a testnet address and permits the run
        consent = r.get("consent")
        permitted = isinstance(consent, dict) and consent.get("facilitator_operator") is True
        return "testnet" if permitted and r.get("testnet_endpoint") and "testnet" in envs else "out-of-reach"
    if envs == ["mainnet-only"]:
        return "live-not-run"
    return "testnet" if "testnet" in envs else "devnet"


def compat_rows(root: str) -> dict[str, dict[str, object]]:
    p = os.path.join(root, COMPAT)
    return {str(r["row"]): r for r in json.load(open(p, encoding="utf-8"))["rows"]} if os.path.isfile(p) else {}


def run_of(r: dict[str, object], compat: dict[str, dict[str, object]]) -> dict[str, object] | None:
    ev = str(r.get("evidence") or "")
    return compat.get(ev.rsplit("/", 1)[-1]) if ev else None


def norm(v: object) -> str:
    return str(v or "").strip().lower().lstrip("v")


def days(a: str, b: str) -> int:
    return (datetime.date.fromisoformat(b[:10]) - datetime.date.fromisoformat(a[:10])).days


def alignment(version: str, last_run: str | None, release: object, program_end: object = None) -> tuple[str, bool]:
    """Release alignment, and whether the row is stale. It is computed only from what is committed (the run date and
    the release check tools/matrix_freshness.py records), never from today's date, so the output is reproducible.
    current: the version tested is the latest release. behind (vX tested, vY latest): it is not. stale: no run within
    STALE_DAYS of the last release check, or behind for STALE_DAYS or more."""
    if not last_run:
        return "not run yet", False
    if not isinstance(release, dict) or not release.get("checked_at"):
        return "not checked yet", False
    checked = str(release["checked_at"])
    if program_end and checked > str(program_end) and last_run[:10] <= str(program_end):
        return f"stale (free run program ended {program_end})", True
    latest = release.get("latest")
    behind = bool(latest) and norm(latest) != norm(version)
    since = str(release.get("behind_since") or checked)
    if days(last_run, checked) > STALE_DAYS or (behind and days(since, checked) >= STALE_DAYS):
        return (f"stale (v{norm(version)} tested, v{norm(latest)} latest)" if behind else "stale"), True
    if behind:
        return f"behind (v{norm(version)} tested, v{norm(latest)} latest)", False
    return ("current" if latest else "current (no release published; default branch tested)"), False


def pin(root: str) -> dict[str, object]:
    p = os.path.join(root, PIN)
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}


def tag_of(version: object) -> str:
    v = norm(version)
    return f"v{v}" if v else "untagged"


CLIENT_ORDER = ("C1", "C2", "C3", "C5")  # the client run's checks, in badge order (tools/maintainer_run.py)


# XC-217: a live row the owner added (consent.basis) ran unpaid on the project's own deployed URL; it says so. A
# maintainer-live row from a run against the project's testnet endpoint keeps XC-166's label.
OWNER_LIVE_LABEL = "Maintainer-verified (live unpaid)"


def tier_label_of(row: dict[str, object], tier: object) -> str:
    consent = row.get("consent") if isinstance(row.get("consent"), dict) else {}
    if tier == T.TIER_MLIVE and "basis" in consent:  # type: ignore[operator]
        return OWNER_LIVE_LABEL
    return T.TIER_LABEL.get(str(tier), "not run yet")


def badge_text(tier: str, suite_tag: str, passed: object, applicable: object, day: object,
               stale: bool, rerun: bool, checks: list[str] | None = None, label: str | None = None,
               covers: str | None = None) -> tuple[str, str]:
    """The two halves of a row's badge. Left: the tier, the suite tag (the suite version the row was tested with) and
    Optitransfer. Right: checks passed out of applicable checks and the date. A listed badge is always this one: the
    stale and rerun arguments no longer change it (XC-213, never shamed); the only grey badge is 'not listed'
    (XC-165). A client run (XC-172) names the checks graded pass instead of a count, in the order C1, C2, C3, C5."""
    what = f" \u00b7 {covers or T.FACILITATOR_COVERS}" if tier == T.TIER_MFACILITATOR else ""  # what it graded (XC-171)
    left = f"{label or T.TIER_LABEL[tier]}{what} \u00b7 x402-conformance {suite_tag} \u00b7 Optitransfer"
    graded = ", ".join(checks) if checks else f"{passed}/{applicable} checks"
    right = f"{graded} \u00b7 {day}"
    return left, right


def badge_svg(slug: str, left: str, right: str, grey: bool, example: bool = False, category: str = "") -> str:
    """No script, no remote resource, no logo; the link goes to the project's row on the Pages matrix."""
    lw, rw = 6 * len(left) + 14, 6 * len(right) + 14
    color = "#9e9e9e" if grey else "#2e7d32"
    href = f"{PAGES}/matrix/#{slug}"
    title = f"{left}: {slug}, {right}" + (" (example, not a real result)" if example else "")
    cat = f' data-category="{html.escape(category)}"' if category else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{lw + rw}" '
            f'height="20" role="img" aria-label="{html.escape(left)}: {html.escape(right)}"{cat}>\n'
            f'<title>{html.escape(title)}</title>\n<a xlink:href="{href}" href="{href}">\n'
            f'<rect width="{lw}" height="20" fill="#555"/>\n<rect x="{lw}" width="{rw}" height="20" fill="{color}"/>\n'
            f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">\n'
            f'<text x="{lw // 2}" y="14">{html.escape(left)}</text>\n'
            f'<text x="{lw + rw // 2}" y="14">{html.escape(right)}</text>\n</g>\n</a>\n</svg>\n')


ALT = "Tested with x402-conformance \u00b7 Optitransfer"


def snippets(slug: str) -> tuple[str, str]:
    """Copy-paste README snippets for one row: Markdown and HTML, each the badge plus the attribution line. The badge
    image itself shows the tier, so the snippet stays the same when a row moves from tier 1 to tier 2."""
    img, row = f"{PAGES}/badge/{slug}.svg", f"{PAGES}/matrix/#{slug}"
    md = f"[![{ALT}]({img})]({row}) Conformance tested by [Optitransfer/x402-conformance]({row})"
    h = (f'<a href="{row}"><img src="{img}" alt="{ALT}"></a> '
         f'Conformance tested by <a href="{row}">Optitransfer/x402-conformance</a>')
    return md, h


EXAMPLE = {
    "slug": "example", "project": "example-org/example-x402-server", "type": "merchant-paid-api",
    "repo": None, "site": None, "languages": ["TypeScript"], "chains": ["EVM"],
    "networks": ["eip155:84532"], "environment": "testnet", "tier": T.TIER1, "tier_label": T.TIER_LABEL[T.TIER1],
    "version": "1.4.0", "contact": "@example-org", "suite_tag": "v1.7.0", "suite_status": "current",
    "checks_passed": 9, "checks_applicable": 9, "exercised": 9, "not_applicable": 2,
    # counted as a listed row counts (tiers.denominator): a check that decides no listing is in no count (XC-345)
    "needs_self_hosted": sum(1 for i in T.pinned_checks() if T.decides_listing(i)) - 9 - 2,
    "na_reasons": {"P9": T.EXTERNAL_NA["P9"], "P10": T.EXTERNAL_NA["P10"]},
    "last_run": "2026-10-20", "tested_with": "tested with v1.7.0",
    "readme_badge": "shown", "free_run": True, "program_end": "2027-04-20",
    "evidence": "evidence/impl-matrix/<slug>/run.json", "example": True,
}
EXAMPLE_LABEL = "Example (illustrative, not a real result)"
CATEGORIES: dict[str, tuple[str, str]] = {
    "facilitator-self-hosted": ("facilitators", "Facilitators"),
    "facilitator-hosted": ("facilitators", "Facilitators"),
    "merchant-paid-api": ("services", "Service providers"),
    "sdk": ("sdks", "SDKs and libraries"),
    "client-wallet": ("clients", "Clients and wallets"),
    "mcp-tool": ("mcp", "MCP tools"),
}
CATEGORY_BLURB = "The category tabs on the Pages matrix and rows.json use the CATEGORIES table in tools/matrix_rows.py."
CATEGORY_TABS: tuple[tuple[str, str], ...] = (
    ("facilitators", "Facilitators"), ("services", "Service providers"), ("sdks", "SDKs and libraries"),
    ("clients", "Clients and wallets"), ("mcp", "MCP tools"))
NO_GRADED_CATEGORIES = frozenset({"mcp"})

SUITE_RUN = "x402-conformance.suite-run/1"  # tools/attestation.py verify --suite
SELF_HOSTED = "needs the self-hosted run"  # tools/auto_listing.py R_SELF_HOSTED
# XC-212: a row listed from a url-mode run (the project's own CI, unpaid requests to its own URL)
URL_LABEL = "Live unpaid (project CI)"
MAINNET_NOTE = "Unpaid checks (live, mainnet): paid steps not exercised"


OWNER_EVIDENCE = "evidence/owner-add"


def owner_results(r: dict[str, object], root: str) -> tuple[str, dict[str, object]] | None:
    """XC-217: an owner-added row (consent.basis) takes its counts, date and suite from evidence/owner-add/<slug>/,
    and only from evidence bound to this exact row (row_sha256 of the committed row, its release block left out:
    XC-331) that records a pass. The
    envelope over that evidence is checked in CI by tools/verify-owner-add.mjs."""
    consent = r.get("consent") if isinstance(r.get("consent"), dict) else {}
    tier = r.get("tier")
    if "basis" not in consent or tier not in (T.TIER_MLIVE, T.TIER_MPACKAGE):  # type: ignore[operator]
        return None
    rel = f"{OWNER_EVIDENCE}/{r.get('slug')}/evidence.json"
    try:
        ev = json.load(open(os.path.join(root, rel), encoding="utf-8"))
        if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from owner_add import row_sha256  # noqa: PLC0415

        bound = isinstance(ev, dict) and ev.get("row_sha256") == row_sha256(r) and ev.get("slug") == r.get("slug")
    except Exception:  # noqa: BLE001  (missing, unreadable or unhashable: no results)
        return None
    checks = ev.get("checks") if bound else None
    if not bound or ev.get("passed") is not True or not isinstance(checks, list) or not checks:
        return None
    res = {str(c.get("id")): {"status": "pass" if c.get("pass") is True else "fail"} for c in checks
           if isinstance(c, dict)}
    version = (ev.get("suite") or {}).get("version") if isinstance(ev.get("suite"), dict) else None
    st = "current" if pin(root).get("version") and norm(version) == norm(pin(root).get("version")) \
        else "earlier"
    return str(tier), {"counts": T.denominator(res, T.TIER2), "last_run": str(ev.get("ran_on") or "")[:10],
                       "suite_tag": tag_of(version), "suite_status": st, "na": {}, "results": res,
                       "evidence": f"{REPO}/blob/main/{rel}"}


def results_of(r: dict[str, object], run: dict[str, object] | None, root: str) -> tuple[str | None, dict[str, object]]:
    """The row's tier and what its committed results say. Tier 2 comes only from a verified attestation in
    matrix/attestations/, tier 1 only from the run queue's external run in evidence/impl-matrix/, and an owner-added
    row's maintainer tier only from its own evidence (XC-217)."""
    owner = owner_results(r, root)
    if owner is not None:
        return owner
    att = os.path.join(root, str(r.get("attestation") or "-"))
    if r.get("tier") == T.TIER1 and os.path.isfile(att):
        doc = json.load(open(att, encoding="utf-8"))
        if doc.get("schema") == SUITE_RUN:  # the suite's own workflow signed the package run (XC-168): tier 1
            a = json.loads(doc["run_json"])
            offer = a.get("offer") if isinstance(a.get("offer"), dict) else {}
            res = T.without_p5(a["results"], a.get("networks") or r.get("networks"), offer.get("schemes"))
            counts = T.denominator(res, T.TIER2)  # every check the run recorded, servers and facilitators alike
            counts["needs_self_hosted"] = sum(1 for v in res.values() if v.get("reason") == SELF_HOSTED)
            if any(not isinstance(v, dict) or v.get("status") not in ("pass", "not_applicable", "not_run")
                   for v in res.values()):  # passing only (XC-165): a warning, or a check outside the catalogue
                counts["failed"] = max(int(counts["failed"]), 1)
            url: dict[str, object] = {}
            if a.get("mode") == "url":
                from maintainer_run import TESTNETS  # noqa: PLC0415
                url["how"] = URL_LABEL
                if any(str(n) not in TESTNETS for n in a.get("networks") or []):
                    url["note"] = MAINNET_NOTE
            return T.TIER1, {**url, "counts": counts, "last_run": str(doc.get("verified_at") or "")[:10],
                             "suite_tag": tag_of(a["suite"].get("version")), "suite_status": doc.get("suite_status"),
                             "na": {k: v.get("reason") for k, v in res.items() if v.get("status") == "not_applicable"},
                             "results": res, "evidence": f"{REPO}/blob/main/{r['attestation']}"}
    if r.get("tier") == T.TIER2 and os.path.isfile(att):
        doc = json.load(open(att, encoding="utf-8"))
        a = doc["attestation"]
        res = T.without_p5(a["results"], a.get("networks") or r.get("networks"))
        return T.TIER2, {"counts": T.denominator(res, T.TIER2), "last_run": str(a.get("generated_at") or "")[:10],
                         "suite_tag": tag_of(a["suite"].get("version")), "suite_status": doc.get("suite_status"),
                         "na": {k: v.get("reason") for k, v in res.items() if v.get("status") == "not_applicable"},
                         "results": res, "evidence": f"{REPO}/blob/main/{r['attestation']}"}
    if run:
        tier = str(r.get("tier")) if r.get("tier") in T.MAINTAINER_TIERS else T.TIER1
        p = os.path.join(root, str(run["run"]))
        doc = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
        if tier == T.TIER_MFACILITATOR:  # S0-S4, F15 graded; the rest needs the self-hosted run (XC-171, XC-255)
            nr = doc.get("not_run") if isinstance(doc, dict) else None
            res = T.facilitator_results(T.results_from_run(p), nr if isinstance(nr, dict) else {}, T.nothing_to_grade(doc)) \
                if os.path.isfile(p) else {}
        else:
            res = T.tier1_results(T.results_from_run(p)) if os.path.isfile(p) else {}
            seen = [c["detail"].get("graded") for q in (doc.get("results") if isinstance(doc, dict) else None) or []
                    if isinstance(q, dict) for c in q.get("checks") or []
                    if str(c.get("check", "")).startswith("P5 ") and isinstance(c.get("detail"), dict)]
            res = T.without_p5(res, r.get("networks"), graded=[i for g in seen for i in g]
                               if seen and all(isinstance(g, list) for g in seen) else None)
        version = ((doc.get("versions") or {}).get("x402-conformance") if isinstance(doc, dict) else None)
        st = "current" if pin(root).get("version") and norm(version) == norm(pin(root).get("version")) \
            else "earlier"
        extra: dict[str, object] = {}
        counts = T.denominator(res, T.TIER_MFACILITATOR if tier == T.TIER_MFACILITATOR else T.TIER1)
        if isinstance(doc, dict) and doc.get("kind") == "client":  # XC-172: graded inside the container, C checks only
            res = {str(e.get("check", "")).split(" ")[0]: e for e in doc.get("results") or [] if isinstance(e, dict)}
            counts = T.denominator(res, T.TIER2)
            counts["needs_self_hosted"] = 0
            extra = {"client_checks": [c for c in CLIENT_ORDER if (res.get(c) or {}).get("status") == "pass"
                                       and (res.get(c) or {}).get("pass") is True]}
        return tier, {**extra, "counts": counts, "last_run": str(run.get("run_at") or "")[:10],
                         "suite_tag": tag_of(version), "suite_status": st,
                         "na": {k: v.get("reason") for k, v in res.items() if v.get("status") == "not_applicable"},
                         "results": res, "evidence": f"{REPO}/blob/main/{run['run']}"}
    return None, {}


def how_verified(label: str, tier: object) -> str:
    low = label.lower()
    if "live unpaid" in low:
        return "Live unpaid"
    if "package" in low:
        return "Package"
    if "maintainer" in low:
        return "Maintainer"
    if tier == T.TIER2:
        return "Container"
    if tier == T.TIER1:
        return "Live unpaid"
    return "not run yet"


PRIVATE = "private"  # a result the run recorded and this page does not show: it is with the project


def check_list(results: object) -> list[dict[str, str]]:
    """XC-354: one line for every check of the catalogue, from the row's own results, the same results its counts are
    made from. A check they do not hold reads not_run, and so does every check of a row that has no results: a row says
    no more than its run. (Until then the list was derived from the tier and the count of failures, so a check no run
    had recorded read "pass".)

    Passing only (XC-165) holds for every line: none reads fail or warn. A recorded fail or warn reads "private". So
    does a recorded pass of a check that decides no listing (XC-345): such a check can fail in a row that stays listed,
    and if only its failures read "private" the word would publish them. not_applicable and not_run read as recorded,
    for every check."""
    res = results if isinstance(results, dict) else {}
    out = []
    for cid in T.catalogue():
        e = res.get(cid)
        st = e.get("status") if isinstance(e, dict) else None
        if not isinstance(st, str) or st not in T.STATUSES:
            st = "not_run"
        elif st not in ("not_applicable", "not_run") and (st != "pass" or not T.decides_listing(cid)):
            st = PRIVATE
        out.append({"id": cid, "status": st})
    return out


SAID_BY_PROJECT = "as the project gives it"


def version_shown(r: dict[str, object], root: str) -> str:
    """The row's version, and whose word it is: a run by address, signed or ours, names no version of the project, so the
    page doesn't say that this version was tested. Where the evidence names one, evidence_version_problems holds both equal."""
    p = os.path.join(root, str(r.get("evidence") or ""), "run.json")
    named = None
    if r.get("evidence") and os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            named = json.load(f).get("version")
    return str(r["version"]) if named else f"{r['version']} ({SAID_BY_PROJECT})"


def view(rows: list[dict[str, object]], root: str) -> list[dict[str, object]]:
    """What is published for each accepted row: its public fields, its tier and the counts from its results."""
    compat = compat_rows(root)
    out = []
    for r in rows:
        run = run_of(r, compat)
        tier, got = results_of(r, run, root)
        c = got.get("counts") or {}
        if c.get("failed"):  # type: ignore[union-attr]
            continue  # never shown (XC-165): consistency() asks for the row to be withdrawn
        last = str(got.get("last_run") or "") or None
        out.append({
            "slug": r["slug"], "project": r["project"], "type": r["type"], "repo": r.get("repo"), "site": r.get("site"),
            "languages": r.get("languages") or [], "chains": r.get("chains") or [], "networks": r.get("networks") or [],
            "environment": environment(r, run), "tier": tier,
            "tier_label": got.get("how") or tier_label_of(r, tier),
            "version": r["version"], "version_shown": version_shown(r, root), "contact": r.get("contact"),
            "suite_tag": got.get("suite_tag"), "suite_status": got.get("suite_status"),
            "checks_passed": c.get("passed"), "checks_applicable": c.get("applicable"),  # type: ignore[union-attr]
            "exercised": c.get("exercised"),  # type: ignore[union-attr]
            "not_applicable": c.get("not_applicable"), "needs_self_hosted": c.get("needs_self_hosted"),  # type: ignore[union-attr]
            "na_reasons": got.get("na") or {}, "last_run": last,
            "tested_with": f"tested with {got.get('suite_tag')}" if tier else "not run yet",
            "readme_badge": readme_flag(r.get("release")),
            "free_run": bool((r.get("consent") or {}).get("hook")),  # type: ignore[union-attr]
            "program_end": r.get("program_end"),
            "evidence": got.get("evidence"),
            "badge": f"{PAGES}/badge/{r['slug']}.svg" if tier else None,
            "source_issue": r.get("source_issue"),
            "category": CATEGORIES.get(str(r["type"]), ("services", "Service providers"))[0],
            "category_label": CATEGORIES.get(str(r["type"]), ("services", "Service providers"))[1],
            "how": how_verified(str(got.get("how") or tier_label_of(r, tier)), tier),
            "attestation": f"{REPO}/blob/main/{r['attestation']}" if r.get("attestation") else None,
            "checks": check_list(got.get("results")),
            **({"client_checks": got["client_checks"]} if "client_checks" in got else {}),
            **({"note": got["note"]} if got.get("note") else {}),
        })
    return out


def readme_flag(release: object) -> str:
    v = release.get("readme_badge") if isinstance(release, dict) else None
    return "shown" if v is True else "missing (flagged)" if v is False else "not checked yet"


def counts(vs: list[dict[str, object]], key: str) -> str:
    c: dict[str, int] = {}
    for v in vs:
        vals = v[key] if isinstance(v[key], list) else [v[key]]
        for x in vals or ["none"]:
            c[str(x)] = c.get(str(x), 0) + 1
    return ", ".join(f"{k} {n}" for k, n in sorted(c.items())) or "none yet"


def denom(v: dict[str, object]) -> str:
    return f"{v['exercised']} exercised / {v['not_applicable']} NA / {v['needs_self_hosted']} needs self-hosted"


def count_note(v: dict[str, object]) -> str:
    """Which checks had nothing to grade and why, beside the count itself (XC-171, XC-433)."""
    return T.nothing_note(v.get("na_reasons"))


def suite_cell(v: dict[str, object]) -> str:
    return f"{v['suite_tag']}"


def md_row(v: dict[str, object]) -> str:
    md, _ = snippets(str(v["slug"]))
    if v.get("example"):
        name, last = f"**{EXAMPLE_LABEL}:** {v['project']}", f"{v['last_run']}: `{v['evidence']}`"
    else:
        link = v.get("repo") or v.get("site")
        name = f"[{v['project']}]({link})" if link else str(v["project"])
        last = f"[{v['last_run']}]({v['evidence']})"
    how = f"{v['tier_label']} ({v['note']})" if v.get("note") else str(v["tier_label"])
    return (f"| <a id=\"project-{v['slug']}\"></a>{name} | {v['type']} | {how} | {v['environment']} | "
            f"{v.get('version_shown', v['version'])} | {v['tested_with']} | "
            f"{v['checks_passed']}/{v['checks_applicable']}{count_note(v)} | "
            f"{denom(v)} | {suite_cell(v)} | {last} | "
            f"{v['readme_badge']} | `{md}` | [add or update]({FORM}) |")


def example_badge() -> tuple[str, str]:
    e = EXAMPLE
    return badge_text(T.TIER1, str(e["suite_tag"]), e["checks_passed"], e["checks_applicable"], e["last_run"], False, False)


def table(rows: list[dict[str, object]], root: str) -> str:
    vs = view(rows, root)
    tested = [v for v in vs if v["tier"]]
    md, h = snippets("<slug>")
    el, er = example_badge()
    lines = [START, "",
             "Opt-in only: a project appears here after it accepts, through the "
             f"[Add or update my row]({FORM}) form or a pull request. Generated by `python3 tools/matrix_rows.py "
             "--write` from `matrix/rows/*.json`; CI fails when it is out of date. The full searchable table of accepted "
             f"projects is on the [Pages matrix]({PAGES}/matrix/).", "",
             "Two tiers. **External-verified**: the run queue runs the checks that work from outside a project's "
             "stack against its public testnet endpoint, with no spend, on each new release. **Full suite "
             "(self-hosted)**: the project runs the whole suite in its own CI with the Action on each release, and "
             "the queue verifies the signed attestation; it never runs it. Each row shows its tier, checks passed out "
             "of applicable checks, the denominator (exercised / not applicable / needs the self-hosted run, out of "
             f"{len(T.catalogue())} in the catalogue), the suite tag and the date.", "",
             "Listed projects display the badge in their README with the line \"Conformance tested by "
             "Optitransfer/x402-conformance\", both linking to their row. The badge reads \"External-verified \u00b7 "
             "x402-conformance <tag> \u00b7 Optitransfer\" or \"Full suite (self-hosted) \u00b7 x402-conformance <tag> "
             "\u00b7 Optitransfer\", with checks passed out of applicable and the date of the run. It is not a "
             "certification and not an endorsement, and "
             "carries no x402 logo. The weekly check reads each project's public README and flags a row whose README "
             f"no longer links it. The example row's badge reads \"{el}\" | \"{er}\". "
             "Copy-paste README snippet, per row (each row below has its own):", "",
             f"- Markdown: `{md}`", f"- HTML: `{h}`", "",
             "**Coverage of accepted projects**", "",
             "| by | accepted projects |", "|---|---|",
             f"| total | {len(vs)} accepted, {len(tested)} with results |",
             f"| tier | {counts(tested, 'tier_label') if tested else 'none yet'} |",
             f"| type | {counts(vs, 'type')} |", f"| chain | {counts(vs, 'chains')} |",
             f"| language | {counts(vs, 'languages')} |", f"| environment | {counts(vs, 'environment')} |", "",
             "**Accepted projects with evidence**", "",
             "Each row shows the suite version it was tested with and the date of that run. "
             "tools/matrix_freshness.py checks each project's latest release every week and queues a rerun for it.", "",
             "A row shows the latest version whose run passed every check it ran; only such a run is listed, and the "
             "results of any other run go to the project privately.", "",
             "| project | type | tier | environment | version | tested with | passed/applicable "
             "| denominator | suite | last run | badge in README | README snippet | add or update |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
             md_row(EXAMPLE)]
    if not tested:
        lines.append(f"| no accepted project yet | | | | | | | | | | | | [add your row]({FORM}) |")
    lines += [md_row(v) for v in tested]
    lines += ["", END]
    return "\n".join(lines)


def esc(x: object) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def html_row(v: dict[str, object]) -> str:
    how = f"{v['tier_label']} ({v['note']})" if v.get("note") else str(v["tier_label"])
    if v.get("example"):
        name = f'<strong>{EXAMPLE_LABEL}:</strong> {esc(v["project"])}'
        last = f'{esc(v["last_run"])}: <code>{esc(v["evidence"])}</code>'
    else:
        link = v.get("repo") or v.get("site")
        name = f'<a href="{esc(link)}">{esc(v["project"])}</a>' if link else esc(v["project"])
        last = f'<a href="{esc(v["evidence"])}">{esc(v["last_run"])}</a>' if v["evidence"] else "-"
    ran = v["tier"] is not None
    res = (f'{v["checks_passed"]}/{v["checks_applicable"]}{esc(count_note(v))}</td><td>{esc(denom(v))}'
           if ran else "not run yet</td><td>-")
    na = "; ".join(f"{k}: {r}" for k, r in (v.get("na_reasons") or {}).items())  # type: ignore[union-attr]
    badge = (f'<a href="{PAGES}/matrix/#{esc(v["slug"])}"><img src="{PAGES}/badge/{esc(v["slug"])}.svg" '
             f'alt="{ALT}"></a> <a href="{PAGES}/matrix/#{esc(v["slug"])}">Conformance tested by '
             f'Optitransfer/x402-conformance</a>') if ran else "-"
    cls = ' class="example"' if v.get("example") else ""
    return (f'<tr id="{esc(v["slug"])}"{cls}><td>{name}</td><td>{esc(v["type"])}</td><td>{esc(how)}</td>'
            f'<td>{esc(v["environment"])}</td>'
            f'<td>{esc(", ".join(v["languages"]))}</td><td>{esc(", ".join(v["networks"]))}</td>'  # type: ignore[arg-type]
            f'<td>{esc(v.get("version_shown", v["version"]))}</td><td>{esc(v["tested_with"])}</td><td>{res}</td>'
            f'<td title="{esc(na)}">{esc(suite_cell(v)) if ran else "-"}</td><td>{last}</td>'
            f'<td>{badge}</td><td>{esc(v["readme_badge"])}</td><td>{esc(v["contact"])}</td>'
            f'<td><a href="{FORM}">add or update</a></td></tr>')


def page(rows: list[dict[str, object]], root: str) -> tuple[str, str]:
    """docs/site/matrix/index.html (category tabs, filters, drawers) and rows.json."""
    vs = [v for v in view(rows, root) if v.get("category") not in NO_GRADED_CATEGORIES]
    vs = sorted(vs, key=lambda v: str(v.get("last_run") or ""), reverse=True)
    data = json.dumps({"schema": "x402-conformance.matrix-pages/2", "license": "CC BY 4.0",
                       "attribution": f"Optitransfer/x402-conformance, {REPO}", "catalogue": len(T.catalogue()),
                       "categories": {k: lbl for k, lbl in CATEGORY_TABS}, "category_map": CATEGORIES,
                       "example": EXAMPLE, "rows": vs}, indent=1, ensure_ascii=False) + "\n"
    counts = {k: sum(1 for v in vs if v.get("category") == k) for k, _ in CATEGORY_TABS}
    tabs = []
    panels = []
    for i, (key, label) in enumerate(CATEGORY_TABS):
        sel = "true" if i == 0 else "false"
        tabs.append(f'<button role="tab" id="tab-{key}" aria-controls="panel-{key}" aria-selected="{sel}" '
                    f'data-cat="{key}" type="button">{esc(label)} ({counts[key]})</button>')
        extra = ""
        if key in NO_GRADED_CATEGORIES:
            extra = (f'<p class="soon">Coming soon: there is no graded check set on the CI route yet. '
                     f'<a href="{FORM}">Add or update your row</a> to be ready when it opens.</p>')
        elif counts[key] == 0:
            extra = f'<p class="soon">No projects in this category yet. <a href="{FORM}">How to get listed</a>.</p>'
        panels.append(f'<div role="tabpanel" id="panel-{key}" data-cat="{key}"{" hidden" if i else ""}>{extra}</div>')
    nets: dict[str, int] = {}
    langs: dict[str, int] = {}
    hows: dict[str, int] = {}
    for v in vs:
        for n in v.get("networks") or []:
            nets[str(n)] = 1
        for lang in v.get("languages") or []:
            langs[str(lang)] = 1
        hows[str(v.get("how"))] = 1
    def opts(d: dict[str, int]) -> str:
        return "".join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in sorted(d))
    body: list[str] = []
    # the labelled illustrative example row (not in rows.json, never counted)
    ex = EXAMPLE
    body.append(f'<tr id="example" class="example" data-cat="services" data-net="eip155:84532" '
                f'data-lang="TypeScript" data-how="Live unpaid"><td><strong>{EXAMPLE_LABEL}:</strong> {esc(ex["project"])}</td>'
                f'<td><span class="chip">{esc(", ".join(ex["networks"]))}</span></td><td>{esc(ex["tier_label"])}</td>'
                f'<td>{ex["checks_passed"]} of {ex["checks_applicable"]}</td><td>{esc(ex["tested_with"])}</td>'
                f'<td>{esc(ex["last_run"])}</td><td><img src="../badge/example.svg" alt="{ALT}"></td></tr>')
    body.append(f'<tr class="drawer-row" data-cat="services"><td colspan="7"><details id="drawer-example">'
                f'<summary>Details</summary><p>Illustrative example, not a real result. Checks: {len(T.catalogue())} '
                f'in the catalogue.</p></details></td></tr>')
    for v in vs:
        name = (f'<a href="{esc(v.get("repo") or v.get("site"))}">{esc(v["project"])}</a>'
                if (v.get("repo") or v.get("site")) else esc(v["project"]))
        chips = " ".join(f'<span class="chip">{esc(n)}</span>' for n in v.get("networks") or [])
        badge = (f'<img src="../badge/{esc(v["slug"])}.svg" alt="{ALT}">' if v.get("tier") else "-")
        run_link = (f'<a href="{esc(v["evidence"])}">run {esc(v["last_run"])}</a>' if v.get("evidence") else "-")
        att_link = (f'<a href="{esc(v["attestation"])}">attestation</a>' if v.get("attestation") else "-")
        checks = "".join(f'<li>{esc(c["id"])}: {esc(c["status"])}</li>' for c in v.get("checks") or [])
        body.append(
            f'<tr id="{esc(v["slug"])}" class="data-row" data-cat="{esc(v["category"])}" '
            f'data-net="{esc(" ".join(v.get("networks") or []))}" data-lang="{esc(" ".join(v.get("languages") or []))}" '
            f'data-how="{esc(v["how"])}"><td>{name}</td><td>{chips or "-"}</td><td>{esc(v["how"])}</td>'
            f'<td>{esc(v.get("checks_passed"))} of {esc(v.get("checks_applicable"))}{esc(count_note(v))}</td>'
            f'<td>{esc(v["tested_with"])}</td><td>{esc(v.get("last_run") or "-")}</td><td>{badge}</td></tr>')
        body.append(
            f'<tr class="drawer-row" data-cat="{esc(v["category"])}"><td colspan="7">'
            f'<details id="drawer-{esc(v["slug"])}"><summary>Details for {esc(v["project"])}</summary>'
            f'<p class="run-link">{run_link} · {att_link}</p><ul class="checks">{checks}</ul></details></td></tr>')
    if not vs:
        body.append(f'<tr><td colspan="7">No accepted projects yet. <a href="{FORM}">Add your row</a>.</td></tr>')
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>x402-conformance matrix: accepted projects</title>
<meta name="description" content="Opt-in x402-conformance matrix: consented projects that passed every check they ran.">
<meta property="og:title" content="x402-conformance matrix: accepted projects">
<meta property="og:description" content="Opt-in x402-conformance matrix: consented projects that passed every check they ran.">
<meta property="og:url" content="{PAGES}/matrix/">
<style>
:root{{--fg:#1f2328;--muted:#57606a;--bg:#fff;--line:#d1d9e0;--chip:#eaeef2;--link:#0969da}}
body{{font-family:system-ui,sans-serif;margin:0;color:var(--fg);background:var(--bg);}}
main{{max-width:96rem;margin:0 auto;padding:1rem;}} a{{color:var(--link);}}
nav a{{margin-right:1rem;white-space:nowrap;}}
table{{border-collapse:collapse;width:100%;table-layout:fixed;}} td,th{{border:1px solid var(--line);
  padding:.3rem .45rem;text-align:left;font-size:.85rem;vertical-align:top;overflow-wrap:anywhere;}}
th{{background:#f6f8fa;color:var(--fg);}} tr:target{{background:#fff8c4;}}
tr.example{{font-style:italic;background:#f4f4f4;}}
.chip{{display:inline-block;background:var(--chip);color:var(--fg);padding:.05em .4em;border-radius:4px;margin:.05em;}}
.tabs{{display:flex;flex-wrap:wrap;gap:.3rem;margin:.75rem 0;}}
[role=tab]{{padding:.4rem .7rem;border:1px solid var(--line);background:#f6f8fa;color:var(--fg);cursor:pointer;}}
[role=tab][aria-selected=true]{{background:#0969da;color:#fff;}}
.filters{{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0;}}
input,select{{padding:.35rem;max-width:100%;}} img{{max-width:100%;height:auto;}}
.soon{{color:var(--muted);}} .checks{{columns:2;font-size:.8rem;}} details summary{{cursor:pointer;}}
@media (max-width:600px){{.checks{{columns:1;}} td,th{{font-size:.75rem;padding:.2rem;}}}}
</style>
</head>
<body>
<main>
<nav><a href="../matrix/">Matrix</a> <a href="../get-listed/">Get listed</a> <a href="../">Home</a></nav>
<h1>x402-conformance matrix</h1>
<p>Projects that accepted to be listed, opt-in only, in two tiers; checks are mappings to spec text and a listing is
not a certification. <a href="{FORM}">Add or update your row</a>. Data: <a href="rows.json">rows.json</a>, CC BY 4.0,
"Optitransfer/x402-conformance", <a href="{REPO}">{REPO}</a>.</p>
<p>Under each row, Details lists every check of the catalogue as its run recorded it: pass, not_applicable or not_run.
A line that reads private is a result this page does not show: a check that decides no listing reads so whenever its
run graded it, whether it passed or not.</p>
<div class="tabs" role="tablist" aria-label="Project categories">{''.join(tabs)}</div>
{''.join(panels)}
<div class="filters">
<label>Search <input id="q" type="search" placeholder="project, type, tier, chain, language"></label>
<label>Network <select id="f-net"><option value="">All</option>{opts(nets)}</select></label>
<label>Language <select id="f-lang"><option value="">All</option>{opts(langs)}</select></label>
<label>How verified <select id="f-how"><option value="">All</option>{opts(hows)}</select></label>
</div>
<table id="rows">
<thead><tr><th scope="col">project</th><th scope="col">networks</th><th scope="col">how verified</th>
<th scope="col">checks passed of run</th><th scope="col">tested with</th><th scope="col">last verified</th>
<th scope="col">badge</th></tr></thead>
<tbody>
{chr(10).join(body)}
</tbody>
</table>
<script>
(function () {{
  var active = "facilitators";
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role=tab]'));
  var panels = Array.prototype.slice.call(document.querySelectorAll('[role=tabpanel]'));
  var rows = Array.prototype.slice.call(document.querySelectorAll("#rows tbody tr.data-row, #rows tbody tr.drawer-row"));
  function apply() {{
    var q = document.getElementById("q").value.toLowerCase();
    var net = document.getElementById("f-net").value, lang = document.getElementById("f-lang").value;
    var how = document.getElementById("f-how").value;
    rows.forEach(function (tr) {{
      var ok = (tr.getAttribute("data-cat") === active)
        && (!net || (tr.getAttribute("data-net") || "").split(" ").indexOf(net) >= 0)
        && (!lang || (tr.getAttribute("data-lang") || "").split(" ").indexOf(lang) >= 0)
        && (!how || tr.getAttribute("data-how") === how || tr.classList.contains("drawer-row"))
        && (!q || tr.textContent.toLowerCase().indexOf(q) >= 0);
      tr.hidden = !ok;
    }});
  }}
  function select(key) {{
    active = key;
    tabs.forEach(function (t) {{ t.setAttribute("aria-selected", t.getAttribute("data-cat") === key ? "true" : "false"); }});
    panels.forEach(function (p) {{ p.hidden = p.getAttribute("data-cat") !== key; }});
    apply();
  }}
  tabs.forEach(function (t) {{
    t.addEventListener("click", function () {{ select(t.getAttribute("data-cat")); }});
    t.addEventListener("keydown", function (e) {{
      var i = tabs.indexOf(t), n = i + (e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0);
      if (n >= 0 && n < tabs.length && n !== i) {{
        e.preventDefault(); tabs[n].focus(); select(tabs[n].getAttribute("data-cat"));
      }}
    }});
  }});
  ["q", "f-net", "f-lang", "f-how"].forEach(function (id) {{
    document.getElementById(id).addEventListener("input", apply);
    document.getElementById(id).addEventListener("change", apply);
  }});
  apply();
}})();
</script>
</main>
</body>
</html>
"""
    return doc, data

def withdrawn(root: str) -> list[str]:
    """Slugs withdrawn by tools/matrix_withdraw.py: slugs only, no reason, no result."""
    p = os.path.join(root, WITHDRAWN)
    got = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else []
    return sorted({str(x) for x in got if isinstance(x, str) and SLUG_RE.match(x)}) if isinstance(got, list) else []


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
WITHDRAWN_LEFT = "x402-conformance \u00b7 Optitransfer"


def badges(rows: list[dict[str, object]], root: str) -> dict[str, str]:
    el, er = example_badge()
    out = {f"{BADGES}/{EXAMPLE['slug']}.svg": badge_svg(str(EXAMPLE["slug"]), el, er, False, True,
                                                          category="services")}
    for w in withdrawn(root):  # a listed row with results (below) takes its badge back
        out[f"{BADGES}/{w}.svg"] = badge_svg(w, WITHDRAWN_LEFT, NOT_LISTED, True)
    for v in view(rows, root):
        if v["tier"]:
            left, right = badge_text(str(v["tier"]), str(v["suite_tag"]), v["checks_passed"], v["checks_applicable"],
                                     v["last_run"], False, False, v.get("client_checks"),  # type: ignore[arg-type]
                                     label=OWNER_LIVE_LABEL if v["tier_label"] == OWNER_LIVE_LABEL else None,
                                     covers=T.facilitator_covers({c["id"]: c["status"]
                                                                  for c in v["checks"]}))  # type: ignore[attr-defined]
            out[f"{BADGES}/{v['slug']}.svg"] = badge_svg(str(v["slug"]), left, right, False,
                                                           category=str(v.get("category") or ""))
    return out


def readme_block(rows: list[dict[str, object]], root: str) -> str:
    """The README's "Conformance matrix" block, between RSTART and REND; CI fails when it differs."""
    all_v = view(rows, root)
    tested = [v for v in all_v if v["tier"]]
    cat_counts = {k: sum(1 for v in all_v if v.get("category") == k) for k, _ in CATEGORY_TABS}
    cats = ", ".join(f"{lbl} ({cat_counts[k]})" for k, lbl in CATEGORY_TABS)
    waiting = len(all_v) - len(tested)   # listed with consent, no run yet: counted above, in no line of the table
    note = "" if not waiting else f"{waiting} of them {'waits for its' if waiting == 1 else 'wait for their'} first run and " \
        f"{'is' if waiting == 1 else 'are'} not in the table below. "
    lines = [RSTART, "",
             f"Categories: {cats}. {note}" + CATEGORY_BLURB,
             "",
             "Projects listed with their consent. A listing means the checks its run exercised passed; checks are "
             "mappings to spec text, and a listing is not a certification of x402 conformance. A row shows the latest "
             "version whose run passed every check it ran. Generated by `python3 tools/matrix_rows.py --write`; the "
             f"full table is on the [Pages matrix]({PAGES}/matrix/) and in [docs/MATRIX.md]({BLOB}/docs/MATRIX.md).", "",
             "| project | type | tier | version | checks passed/run | suite tag | date | badge |",
             "|---|---|---|---|---|---|---|---|"]
    by_run = sorted(tested, key=lambda v: (str(v["last_run"]), str(v["slug"])), reverse=True)
    newest = {str(v["slug"]) for v in by_run[:README_ROWS]}
    for v in (v for v in tested if v["slug"] in newest):   # in the order of the matrix: by name, never by result
        link = v.get("repo") or v.get("site")
        name = f"[{v['project']}]({link})" if link else str(v["project"])
        img, row = f"{PAGES}/badge/{v['slug']}.svg", f"{PAGES}/matrix/#{v['slug']}"
        lines.append(f"| {name} | {v['type']} | {v['tier_label']} | {v['version_shown']} | "
                     f"{v['checks_passed']}/{v['checks_applicable']}{count_note(v)} | {v['suite_tag']} | {v['last_run']} | "
                     f"[![{ALT}]({img})]({row}) |")
    if not tested:
        lines.append("| no project listed yet | | | | | | | |")
    if len(tested) > README_ROWS:
        lines += ["", f"The newest {README_ROWS} by the date of their run. "
                  f"All {len(tested)} projects: [the matrix]({PAGES}/matrix/)."]
    lines += ["", REND]
    return "\n".join(lines)


def with_readme(md: str, block: str) -> str | None:
    i, j = md.find(RSTART), md.find(REND)
    return md[:i] + block + md[j + len(REND):] if i >= 0 and j > i else None


def adoption_block(rows: list[dict[str, object]], root: str) -> str:
    """XC-221: one line per listed row in docs/ADOPTION.md, from the same rows and signed run as the matrix."""
    tested = [v for v in view(rows, root) if v["tier"]]
    lines = [ASTART, "", "| project | CI run | date listed |", "|---|---|---|"]
    for v in tested:
        link = v.get("repo") or v.get("site")
        name = f"[{v['project']}]({link})" if link else str(v["project"])
        ev = v.get("evidence")
        run = f"[run]({ev})" if ev else "-"
        lines.append(f"| {name} | {run} | {v['last_run'] or '-'} |")
    if not tested:
        lines.append("| no project listed yet | | |")
    lines += ["", AEND]
    return "\n".join(lines)


def with_adoption(md: str, block: str) -> str:
    i, j = md.find(ASTART), md.find(AEND)
    if i >= 0 and j > i:
        return md[:i] + block + md[j + len(AEND):]
    note = ("These entries come from the same signed runs as the matrix rows; generated by "
            "`python3 tools/matrix_rows.py --write`.")
    section = "## Listed matrix projects\n\n" + note + "\n\n"
    return md.rstrip("\n") + "\n\n" + section + block + "\n"


def with_table(md: str, t: str) -> str:
    i, j = md.find(START), md.find(END)
    if i >= 0 and j > i:
        return md[:i] + t + md[j + len(END):]
    return md.rstrip("\n") + "\n\n## Listed projects\n\n" + t + "\n"


def consistency(rows: list[dict[str, object]], root: str) -> list[str]:
    """Every consented evidence row belongs to an accepted row, and every row's evidence exists."""
    compat = compat_rows(root)
    linked = {str(r.get("evidence") or "").rsplit("/", 1)[-1] for r in rows if r.get("evidence")}
    bad = [f"evidence/impl-matrix/{n} records consent but no matrix/rows/*.json links it"
           for n, c in sorted(compat.items()) if c.get("consent") and n not in linked]
    bad += [f"{ROWS}/{r['slug']}.json: its evidence {r['evidence']} is not in {COMPAT}"
            for r in rows if r.get("evidence") and run_of(r, compat) is None]
    bad += [f"{ROWS}/{r['slug']}.json: the slug 'example' is reserved for the illustrative row"
            for r in rows if r.get("slug") == EXAMPLE["slug"]]
    shown = {v["slug"] for v in view(rows, root)}
    bad += [f"{ROWS}/{r['slug']}.json: not listed: a check failed; withdraw the row (tools/matrix_withdraw.py)"
            for r in rows if r["slug"] not in shown]
    return bad


def _md_to_html(md: str) -> str:
    """A small Markdown renderer for docs/GET-LISTED.md (headings, lists, code fences, links, paragraphs)."""
    out: list[str] = []
    in_code = False
    in_list = False
    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            if in_list:
                out.append("</ul>")
                in_list = False
            if not in_code:
                out.append("<pre><code>")   # the fence's language is no part of what a reader copies
                in_code = True
            else:
                out[-1] += "</code></pre>"
                in_code = False
            continue
        if in_code:
            out[-1] += html.escape(line) + "\n"
            continue
        if not line.strip():
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        inline = html.escape(line)
        inline = re.sub(r"`([^`]+)`", lambda m: f"<code>{m.group(1)}</code>", inline)
        inline = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', inline)
        inline = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", inline)
        if line.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h3>{inline[4:]}</h3>")
        elif line.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h2>{inline[3:]}</h2>")
        elif line.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h1>{inline[2:]}</h1>")
        elif line.lstrip().startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + inline.lstrip()[2:] + "</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{inline}</p>")
    if in_list:
        out.append("</ul>")
    if in_code:
        out[-1] += "</code></pre>"
    return "\n".join(out)


def get_listed_page(root: str) -> str | None:
    p = os.path.join(root, "docs", "GET-LISTED.md")
    if not os.path.isfile(p):
        return None
    body = _md_to_html(open(p, encoding="utf-8").read())
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Get listed in the x402-conformance matrix</title>
<meta name="description" content="Get your project listed in the opt-in x402-conformance matrix.">
<meta property="og:title" content="Get listed in the x402-conformance matrix">
<meta property="og:description" content="How to get your project listed in the opt-in x402-conformance matrix.">
<meta property="og:url" content="{PAGES}/get-listed/">
<style>
body{{font-family:system-ui,sans-serif;margin:0;color:#1f2328;background:#fff}}
main{{max-width:60rem;margin:0 auto;padding:1rem}} a{{color:#0969da}}
pre{{background:#f6f8fa;padding:.8rem;overflow-x:auto}} code{{font-size:.9em}} nav a{{margin-right:1rem}}
</style>
</head>
<body>
<main>
<nav><a href="../matrix/">Matrix</a> <a href="../get-listed/">Get listed</a> <a href="../">Home</a></nav>
{body}
</main>
</body>
</html>
"""


# XC-355: two counts on the site, in the form the badge service reads (an endpoint badge: schemaVersion 1, a label, the
# count as its message, one colour). A count is a number only: no project is named and no result is shown.
# XC-381: they are made when the site is published and never committed. Two pull requests that each add a row would both
# write the same new number, and git merges the same change twice without a conflict.
COUNT_MATRIX, COUNT_ADOPTION = f"{BADGES}/matrix-count.json", f"{BADGES}/adoption-count.json"
COUNT_LABELS = {COUNT_MATRIX: "projects on the matrix", COUNT_ADOPTION: "rows on the adoption page"}
TABLE_RULE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+\s*")   # a rule line: hyphens, with or without the colons
NO_ROW_YET = "| no project listed yet |"     # the line adoption_block writes when nothing is listed: not a row


def table_rows(md: str) -> int:
    """The table rows of a Markdown page: every line of a table but its header (the line above a rule line), the rule
    line itself, and the placeholder of an empty generated table. A project that stands in two tables is two rows."""
    lines, n = md.splitlines(), 0
    for i, line in enumerate(lines):
        if not line.startswith("|") or TABLE_RULE.fullmatch(line) or line.startswith(NO_ROW_YET):
            continue
        if i + 1 < len(lines) and TABLE_RULE.fullmatch(lines[i + 1]):
            continue
        n += 1
    return n


def count_badge(label: str, n: int) -> str:
    return json.dumps({"schemaVersion": 1, "label": label, "message": str(n), "color": "blue"}, indent=1) + "\n"


def counts_of(rows: list[dict[str, object]], root: str, data: str) -> dict[str, str]:
    """The two counts: the rows of rows.json (`data`, as page() made it), and the table rows of docs/ADOPTION.md
    as --write leaves that page, with its generated block current. A root without the page has no adoption count."""
    out = {COUNT_MATRIX: count_badge(COUNT_LABELS[COUNT_MATRIX], len(json.loads(data)["rows"]))}
    ap = os.path.join(root, ADOPTION)
    if os.path.isfile(ap):
        md = with_adoption(open(ap, encoding="utf-8").read(), adoption_block(rows, root))
        out[COUNT_ADOPTION] = count_badge(COUNT_LABELS[COUNT_ADOPTION], table_rows(md))
    return out


def write_counts(root: str, dest: str) -> list[str]:
    """Both count files into the folder dest, or neither and what is wrong."""
    rows, bad = load_rows(root)
    if bad:
        return bad
    made = counts_of(rows, root, page(rows, root)[1])
    bad = [f"{os.path.basename(rel)} can't be made: {ADOPTION} is not there" for rel in COUNT_LABELS if rel not in made]
    if bad:
        return bad
    os.makedirs(dest, exist_ok=True)
    for rel, text in made.items():
        with open(os.path.join(dest, os.path.basename(rel)), "w", encoding="utf-8") as f:
            f.write(text)
    return []


def outputs(rows: list[dict[str, object]], root: str) -> dict[str, str]:
    doc, data = page(rows, root)
    out = {f"{PAGE_DIR}/index.html": doc, f"{PAGE_DIR}/rows.json": data, **badges(rows, root)}
    gl = get_listed_page(root)
    if gl is not None:
        out["docs/site/get-listed/index.html"] = gl
        pages = [f"{PAGES}/", f"{PAGES}/matrix/", f"{PAGES}/get-listed/", f"{PAGES}/stats.html",
                 f"{PAGES}/adoption/"]
        out["docs/site/sitemap.xml"] = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"  <url><loc>{u}</loc></url>\n" for u in pages) + "</urlset>\n")
    return out


def write_md(root: str) -> list[str]:
    rows, bad = load_rows(root)
    p = os.path.join(root, MD_OUT)
    md = open(p, encoding="utf-8").read()
    with open(p, "w", encoding="utf-8") as f:
        f.write(with_table(md, table(rows, root)))
    rp = os.path.join(root, README)
    if os.path.isfile(rp):  # a root without a README (a test root) has no block to keep
        text = open(rp, encoding="utf-8").read()
        new = with_readme(text, readme_block(rows, root))
        if new is None:
            bad.append(f"{README} has no {RSTART} ... {REND} block: add the two markers")
        elif new != text:
            with open(rp, "w", encoding="utf-8") as f:
                f.write(new)
    want = outputs(rows, root)
    bdir = os.path.join(root, BADGES)
    os.makedirs(bdir, exist_ok=True)
    os.makedirs(os.path.join(root, PAGE_DIR), exist_ok=True)
    for name in os.listdir(bdir):
        if f"{BADGES}/{name}" in COUNT_LABELS or name.endswith(".svg") and f"{BADGES}/{name}" not in want:
            os.remove(os.path.join(bdir, name))
    for rel, text in want.items():
        dest = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(text)
    ap = os.path.join(root, ADOPTION)
    if os.path.isfile(ap):
        text = open(ap, encoding="utf-8").read()
        new = with_adoption(text, adoption_block(rows, root))
        if new != text:
            with open(ap, "w", encoding="utf-8") as f:
                f.write(new)
    if os.path.isfile(os.path.join(root, LAUNCH)):   # the launch page is made from the same rows (XC-482)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import launch_page  # noqa: PLC0415
        with open(os.path.join(root, LAUNCH), "w", encoding="utf-8") as f:
            f.write(launch_page.page(pathlib.Path(root)))
    return bad + consistency(rows, root)


LABEL_KEY = re.compile(r"^labels:[ \t]*(.*)$", re.M)
LABEL_ITEM = re.compile(r"^[ \t]*-[ \t]+(.+?)[ \t]*$")
LABEL_READ = re.compile(r"github\.event\.issue\.labels\.\*\.name,\s*'([^']+)'|github\.event\.label\.name\s*==\s*'([^']+)'")
LABEL_ARG = re.compile(r"""(?<![\w-])--label[ =](?:"([^"$\n]+)"|'([^'$\n]+)'|([A-Za-z0-9][\w:.-]*))""")


def form_labels(text: str) -> list[str] | None:
    """The labels an issue form names in its top-level `labels:` key, written as an inline list, a block list or one
    comma-separated string. [] when the form has no such key; None when it has one this could not read, so the
    caller fails and never passes over a form it did not understand."""
    m = LABEL_KEY.search(text)
    if not m:
        return []
    rest = m.group(1).split(" #")[0].strip()
    if rest.startswith("["):
        if not rest.endswith("]"):
            return None
        if not rest[1:-1].strip():
            return []  # an empty list: the form asks for no label
        items = rest[1:-1].split(",")
    elif rest:
        items = rest.strip("\"'").split(",")
    else:
        items = []
        for line in text[m.end():].split("\n")[1:]:
            item = LABEL_ITEM.match(line)
            if item:
                items.append(item.group(1))
            elif line.strip():
                break
    out = [x.strip().strip("\"'").strip() for x in items]
    return out if out and all(out) else None


def labels_needed(root: str) -> tuple[dict[str, list[str]], list[str]]:
    """The labels the repository must already have, each with the files that need it, and the forms whose labels
    could not be read.

    An issue form names its labels, and GitHub leaves out one the repository does not have, without saying so. A
    workflow whose condition reads that label then never starts: a project files the form and nothing happens. `gh pr
    create --label` and `gh issue create --label` refuse a label that does not exist. So three places count: a form's
    `labels:` key, a label a workflow condition reads, and a label passed with `--label`. A label a workflow only
    adds with `--add-label` is left out: the workflow creates it first."""
    need: dict[str, list[str]] = {}
    unread: list[str] = []
    for sub in (".github/ISSUE_TEMPLATE", ".github/workflows"):
        folder = os.path.join(root, sub)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith((".yml", ".yaml")):
                continue
            text = open(os.path.join(folder, name), encoding="utf-8").read()
            if sub.endswith("ISSUE_TEMPLATE"):
                got = form_labels(text)
                if got is None:
                    unread.append(f"{sub}/{name}")
                found = got or []
            else:
                found = [next(g for g in m.groups() if g) for r in (LABEL_READ, LABEL_ARG) for m in r.finditer(text)]
            for label in found:
                if f"{sub}/{name}" not in need.setdefault(label, []):
                    need[label].append(f"{sub}/{name}")
    return need, unread


def labels_missing(need: dict[str, list[str]], have: list[str]) -> list[str]:
    """The needed labels the repository does not have. GitHub compares label names without regard to case."""
    got = {h.casefold() for h in have}
    return sorted(n for n in need if n.casefold() not in got)


def main(argv: list[str]) -> int:
    if "--from-issue" in argv:   # a refusal is written under the project's issue (XC-430)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from plain_block import refusals_as_block
        return refusals_as_block(lambda: run(argv))
    return run(argv)


def run(argv: list[str]) -> int:  # noqa: C901
    opt = {k: argv[argv.index(k) + 1] for k in ("--root", "--from-issue", "--issue-url", "--github-output", "--today",
                                                "--labels", "--counts")
           if k in argv and argv.index(k) + 1 < len(argv)}
    root = os.path.abspath(opt.get("--root", ROOT))
    if "--labels" in argv:
        try:
            have = [str(x["name"]) for x in json.load(open(opt["--labels"], encoding="utf-8"))]
        except (KeyError, OSError, TypeError, ValueError) as e:
            print(f"matrix-rows: cannot read the label list ({type(e).__name__}): pass the file that "
                  "`gh label list --limit 200 --json name` writes")
            return 2
        need, unread = labels_needed(root)
        for form in unread:
            print(f"matrix-rows: could not read the labels of {form}: write them as a list or a comma-separated string")
        if unread:
            return 1
        if not need:
            print("matrix-rows: found no label that a form or a workflow needs under .github: nothing was checked")
            return 1
        missing = labels_missing(need, have)
        for label in missing:
            print(f"matrix-rows: the repository has no label '{label}', needed by {', '.join(need[label])}: "
                  f"create it (gh label create '{label}')")
        print(f"matrix-rows: {len(need)} label(s) needed by the forms and workflows, {len(missing)} missing")
        return 1 if missing else 0
    if "--from-issue" in opt:
        body = open(opt["--from-issue"], encoding="utf-8").read()
        row, run_link, bad = from_issue(body, opt.get("--issue-url", ""), opt.get("--today", ""))
        bad += problems(row, root)
        if bad:
            print("Your row could not be added yet:\n")
            print("\n".join(f"- {b}" for b in bad))
            print(f"\nEdit the issue to fix it, and the check runs again. Form: {FORM}")
            return 1
        existing = os.path.join(root, ROWS, f"{row['slug']}.json")
        if os.path.isfile(existing):
            prev = json.load(open(existing, encoding="utf-8"))
            if prev.get("source_issue") != row["source_issue"]:
                print(f"Your row could not be added yet:\n\n- {ROWS}/{row['slug']}.json belongs to another issue "
                      f"({prev.get('source_issue')}); update it from that issue, or choose another project name")
                return 1
            # Results, tier and program dates are written by the tools, never by the form: an update keeps them.
            for k in ("release", "evidence", "tier", "attestation", "program_start", "program_end", "program_notice"):
                if prev.get(k):
                    row[k] = prev[k]
            # What a maintainer run runs is agreed with the project and written by a maintainer (XC-166): the form has
            # no field for it, so an update from the form keeps it. It goes when the form no longer carries the
            # maintainer-run consent, and a live arrangement goes when the form names another testnet endpoint: a
            # run must never reach an endpoint the project has replaced.
            arranged = prev.get("maintainer")
            if isinstance(arranged, dict):
                gone = ""
                if row["consent"].get("maintainer_run") is not True:  # type: ignore[union-attr]
                    gone = "the form no longer carries the maintainer-run consent"
                elif arranged.get("kind") == "live" and arranged.get("endpoint") != row.get("testnet_endpoint"):
                    gone = "the form now names another testnet endpoint"
                if gone:
                    print(f"note: the maintainer run arrangement was removed: {gone}. A maintainer arranges it again "
                          "with the project.")
                else:
                    row["maintainer"] = arranged
        # Before the word 'valid': what the ticked maintainer run would refuse, asked of the run's own rule, with the
        # arrangement an update keeps. Nothing is written for such a row.
        held = maintainer_run_refusal(row)
        if held:
            print(f"Your row could not be added yet:\n\n- {held}")
            print(f"\nEdit the issue to fix it, and the check runs again. Form: {FORM}")
            return 1
        os.makedirs(os.path.join(root, ROWS), exist_ok=True)
        with open(os.path.join(root, ROWS, f"{row['slug']}.json"), "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1, ensure_ascii=False)
            f.write("\n")
        bad = write_md(root)
        m = RUN_URL.match(run_link)
        if opt.get("--github-output"):
            with open(opt["--github-output"], "a", encoding="utf-8") as f:
                f.write(f"slug={row['slug']}\nattest_repo={m.group(1) if m else ''}\nattest_run={m.group(2) if m else ''}\n")
        print(f"Your row is valid: {ROWS}/{row['slug']}.json. A maintainer reviews the pull request before it is listed."
              + (" The attestation of your full-suite run is verified next." if m else ""))
        if two_things(row):
            print(two_things(row))
        return 1 if bad else 0
    if "--aging" in argv:  # XC-213: private, prints to the terminal only, writes nothing, never run by a workflow
        today = opt.get("--today") or datetime.date.today().isoformat()
        rows, _ = load_rows(root)
        hits = [v for v in view(rows, root) if v["tier"] and v.get("suite_status") != "current" and v.get("last_run")
                and days(str(v["last_run"]), today) >= STALE_DAYS]
        for v in hits:
            print(f"{v['slug']}: tested with {v['suite_tag']} on {v['last_run']}, "
                  f"{days(str(v['last_run']), today)} days ago, not on the current suite")
        print(f"aging: {len(hits)} row(s) untested on the current suite for {STALE_DAYS} days or more (nothing written)")
        return 0
    if "--counts" in argv:
        if "--counts" not in opt or opt["--counts"].startswith("--"):
            print("matrix-rows: --counts needs the folder to write into")
            return 2
        bad = write_counts(root, opt["--counts"])
        for b in bad:
            print(f"matrix-rows: {b}")
        return 1 if bad else 0
    if "--write" in argv:
        bad = write_md(root)
        for b in bad:
            print(f"matrix-rows: {b}")
        return 1 if bad else 0
    if "--check" in argv:
        rows, bad = load_rows(root)
        md = open(os.path.join(root, MD_OUT), encoding="utf-8").read()
        if START not in md or END not in md:
            bad.append(f"{MD_OUT} has no listed-projects table: run python3 tools/matrix_rows.py --write")
        elif md != with_table(md, table(rows, root)):
            bad.append(f"the listed-projects table in {MD_OUT} is stale or hand-edited: "
                       "run python3 tools/matrix_rows.py --write")
        bad += wording(md)
        rp = os.path.join(root, README)
        if os.path.isfile(rp):
            text = open(rp, encoding="utf-8").read()
            new = with_readme(text, readme_block(rows, root))
            if new is None:
                bad.append(f"{README} has no {RSTART} ... {REND} block: add the two markers")
            elif new != text:
                bad.append(f"the conformance matrix block in {README} is stale or hand-edited: "
                           "run python3 tools/matrix_rows.py --write")
        ap = os.path.join(root, ADOPTION)
        if os.path.isfile(ap):
            atext = open(ap, encoding="utf-8").read()
            if ASTART not in atext or AEND not in atext:
                bad.append(f"{ADOPTION} has no {ASTART} ... {AEND} block: run python3 tools/matrix_rows.py --write")
            elif with_adoption(atext, adoption_block(rows, root)) != atext:
                bad.append(f"the adoption block in {ADOPTION} is stale or hand-edited: "
                           "run python3 tools/matrix_rows.py --write")
        bad += consistency(rows, root)
        want = outputs(rows, root)
        for rel, text in sorted(want.items()):
            p = os.path.join(root, rel)
            if not os.path.isfile(p) or open(p, encoding="utf-8").read() != text:
                bad.append(f"{rel} is missing, stale or hand-edited: run python3 tools/matrix_rows.py --write")
        bdir = os.path.join(root, BADGES)
        for name in sorted(os.listdir(bdir)) if os.path.isdir(bdir) else []:
            if name.endswith(".svg") and f"{BADGES}/{name}" not in want:
                bad.append(f"{BADGES}/{name} has no listed row: run python3 tools/matrix_rows.py --write")
            if f"{BADGES}/{name}" in COUNT_LABELS:
                bad.append(f"{BADGES}/{name} is made when the site is published and never committed: remove it")
        if FORM not in "\n".join(md.splitlines()[:12]):
            bad.append(f"{MD_OUT} must link the 'Add or update your row' form near the top")
        for b in bad:
            print(f"matrix-rows: {b}")
        print(f"matrix rows: {len(rows)} row(s), {len(bad)} problem(s)")
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
