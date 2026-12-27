#!/usr/bin/env python3
"""Turn a run's evidence bundle into one committed matrix row (XC-94).

    python3 tools/row_from_evidence.py BUNDLE_DIR --row NAME --consent URL [--root DIR]
    python3 tools/row_from_evidence.py --bundle DIR --row NAME --consent URL [--pr] [--no-matrix]
                                       [--update [--version V] [--source-run ID]]

A maintainer run's bundle (tools/maintainer_run.py, XC-166, XC-171) carries its tier in run.json ('maintainer-live',
'maintainer-package' or 'maintainer-facilitator'); the row keeps it. --pr commits the row on a new branch and opens the
pull request (the maintainer-run workflow's sign job); nothing merges automatically. --no-matrix skips regenerating the matrix.

BUNDLE_DIR is what the Action's evidence mode uploads (run.json as the tool wrote it, README.md, SHA256SUMS), or a
directory with a run.json from the CLI. --consent is the issue or pull request where the project agreed to be listed.
The tool checks the bundle, copies it to evidence/impl-matrix/NAME/, records the consent in its README, rewrites
SHA256SUMS and regenerates the matrix and badges with tools/compat_matrix.py --write. It refuses, and writes nothing:

  - a SHA256SUMS line that does not match its file
  - a run graded on a mainnet network
  - a facilitator that is not on loopback
  - a payment against a live (non-loopback) endpoint: any R check, which pays through the facilitator double
  - no consent URL, or one that is not an issue or pull request on github.com
  - a run.json that is not a probe run (results, each with a check and a status) or an external GET-only run
    (x402conf resource, the tier-1 run of the run queue, XC-98)
  - a row name that is not lower case letters, digits, '.', '_' or '-', or a row that exists without --update
  - --version V when the bundle's run.json does not record version V (V only asserts what the run recorded)

A rerun of a listed row (--update): the evidence folder is replaced, and the row's version in matrix/rows/NAME.json
moves to the version the run recorded, in the same change, so a row and its evidence never show two versions
(tools/matrix_rows.py --check refuses that pair). It happens only after the passing gate below: a run that does not
pass refreshes nothing. --source-run names the workflow run the bundle came from in the evidence README; the
run's own date (run.json run_at) is kept. source_run_problems() checks such a run.

Passing only (XC-165): a run that does not pass every check it ran is never listed. Any check that is not a pass or
not applicable (a fail, a warning, an unsupported check, an error with no checks) refuses the run with the single
line NOT_LISTED and exit code 3, before any other message, so no check id, count or detail of the run is printed, and
nothing is written. A run with no passing check refuses the same way with NO_RUN. The full results go to the project
privately; a later passing run lists it again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROWS = "evidence/impl-matrix"
ROW_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
CONSENT = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/(issues|pull)/\d+(#[\w-]+)?$")
LOOPBACK = ("127.0.0.1", "localhost", "::1")
NOT_LISTED = "not listed: a check failed; results go to the project privately"
NO_RUN = "not listed: no check ran"
REFUSED_NOT_PASSING = 3  # the exit code callers branch on, so they never forward this tool's output for such a run
MAINNET = frozenset({"solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "eip155:1", "eip155:8453", "eip155:137", "eip155:42161",
                     "eip155:10", "eip155:43114", "eip155:56", "eip155:1329", "eip155:143", "eip155:196", "eip155:480"})


OWNER = "mgillr"  # the only account that starts or re-runs a maintainer run (tools/maintainer_run.py)

def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def networks(doc: object) -> set[str]:
    out: set[str] = set()
    if isinstance(doc, dict):
        for k, v in doc.items():
            out |= {v} if k in ("network", "graded_on") and isinstance(v, str) else networks(v)
    elif isinstance(doc, list):
        for v in doc:
            out |= networks(v)
    return out


def host(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or ""


def outcomes(doc: object) -> list[str]:
    """One outcome per check the run reports: 'pass', 'na' or 'other'. Fail-closed: only an entry that says it passed
    (pass true and no other status, or status pass) or a probe check marked not_applicable counts as one of those;
    a fail, a warning, unsupported, not_run or anything unknown is 'other'. It follows the Action's reader
    (x402conf.cli.collect): an error with no checks is a failing row of its own, and an external check's status is
    not read, so only pass true passes there."""
    out: list[str] = []
    if not isinstance(doc, dict):
        return ["other"]
    if doc.get("error"):
        out.append("other")

    def one(c: object, na_ok: bool) -> str:
        if not isinstance(c, dict):
            return "other"
        st, ok = c.get("status"), c.get("pass")
        if na_ok and st == "not_applicable":  # the reader keeps a probe's not_applicable; an external check has none
            return "na"
        return "pass" if (ok is True and st in (None, "pass")) or (st == "pass" and "pass" not in c) else "other"
    src = os.path.join(ROOT, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from x402conf.tiers import decides_listing

    def counts(c: object) -> bool:   # XC-345: a check that decides no listing is no outcome of the run
        name = str(c.get("id") or c.get("check") or "") if isinstance(c, dict) else ""
        return decides_listing(name.split()[0] if name.split() else "")
    results = doc.get("results")
    for r in results if isinstance(results, list) else ["-"]:
        if isinstance(r, dict) and "checks" in r:
            checks = r.get("checks")
            if not isinstance(checks, list) or (r.get("error") and not checks):
                out.append("other")
            out += [one(c, False) for c in checks if counts(c)] if isinstance(checks, list) else []
        elif counts(r):
            out.append(one(r, True))
    return out


FACILITATOR_MODE = "facilitator-unpaid"


def facilitator_not_run_ok(doc: dict[str, object]) -> bool:
    """A facilitator run (XC-171) records the checks it did not run beside its results. Only F16 may be missing, and
    only for a reason the suite accepts (unpaid_facilitator.F16_NOT_RUN); anything else is not a pass. True for every
    other run."""
    if doc.get("mode") != FACILITATOR_MODE:
        return True
    src = os.path.join(ROOT, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from x402conf.unpaid_facilitator import F16_NOT_RUN

    nr = doc.get("not_run")
    return isinstance(nr, dict) and not set(nr) - {"F16"} and all(v in F16_NOT_RUN for v in nr.values())


def passing(run: str) -> str:
    """'' when the run at path run passed every check it ran, else the one neutral line to print."""
    try:
        doc = json.load(open(run, encoding="utf-8"))
    except (OSError, ValueError):
        return ""  # problems() says what is wrong with the file itself
    if not isinstance(doc, dict) or not isinstance(doc.get("results"), list):
        return ""  # not a run at all: problems() refuses it
    got = outcomes(doc)
    if "other" in got or not facilitator_not_run_ok(doc):
        return NOT_LISTED
    return "" if "pass" in got else NO_RUN


def problems(bundle: str, row: str, consent: str) -> list[str]:
    out: list[str] = []
    if not ROW_NAME.match(row):
        out.append(f"row name {row!r}: use lower case letters, digits, '.', '_' or '-'")
    if not consent or not CONSENT.match(consent):
        out.append("no consent: --consent must be the github.com issue or pull request where the project agreed to be listed")
    run = os.path.join(bundle, "run.json")
    if not os.path.isfile(run):
        return out + [f"{bundle}: no run.json"]
    sums = os.path.join(bundle, "SHA256SUMS")
    if os.path.isfile(sums):
        for line in open(sums, encoding="utf-8"):
            m = re.match(r"^([0-9a-f]{64})\s+\*?(\S+)\s*$", line.strip())
            if not m:
                continue
            p = os.path.join(bundle, m.group(2))
            if not os.path.isfile(p) or sha256(p) != m.group(1):
                out.append(f"{m.group(2)} does not match its hash in SHA256SUMS")
    try:
        doc = json.load(open(run, encoding="utf-8"))
    except ValueError:
        return out + ["run.json is not JSON"]
    results = doc.get("results") if isinstance(doc, dict) else None
    probe = isinstance(results, list) and bool(results) and all(
        isinstance(r, dict) and isinstance(r.get("check"), str) and ("status" in r or "pass" in r) for r in results)
    external = isinstance(doc, dict) and doc.get("mode") in ("resource-GET-only", "resource-unpaid", FACILITATOR_MODE)
    get_only = (external and isinstance(results, list)
                and bool(results) and all(isinstance(r, dict) and isinstance(r.get("checks"), list) and r["checks"]
                                          and all(isinstance(c, dict) and isinstance(c.get("check"), str) and "pass" in c
                                                  for c in r["checks"]) for r in results))
    if not (probe or get_only):
        out.append("run.json is not a probe run: it needs results, each with a check and a status (the Action's "
                   "resource-server.json or x402conf-svm probe --out), or the run queue's external unpaid run "
                   "(x402conf resource), or a maintainer run's facilitator run")
    main = sorted(networks(doc) & MAINNET)
    if main:
        out.append(f"the run was graded on a mainnet network ({', '.join(main)})")
    fac = str(doc.get("facilitator_double") or "")
    if fac and host(fac) not in LOOPBACK:
        out.append(f"the facilitator {fac} is not on loopback")
    target = str(doc.get("resource") or doc.get("target") or "")
    paid = [str(r.get("check", "")).split(" ")[0] for r in doc.get("results", [])
            if isinstance(r, dict) and re.match(r"^R\d", str(r.get("check", "")))]
    if target and host(target) not in LOOPBACK and paid:
        out.append(f"a payment against a live endpoint ({target}): {len(paid)} paid check(s); live runs are GET-only")
    return out


def client_problems(bundle: str, root: str) -> list[str]:
    """A client run (tools/maintainer_run.py, kind client, XC-172): tools/auto_listing.py's client_listable on its
    results, with returns_response and max_amount_atomic read from the project's row (matrix/rows/<slug>.json), never
    from the bundle. Empty for any other run."""
    try:
        doc = json.load(open(os.path.join(bundle, "run.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []  # problems() says what is wrong with the file itself
    if not isinstance(doc, dict) or doc.get("kind") != "client":
        return []
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from auto_listing import client_listable

    slug = str(doc.get("slug") or "")
    rp = os.path.join(root, "matrix", "rows", f"{slug}.json")
    try:
        row = json.load(open(rp, encoding="utf-8")) if ROW_NAME.match(slug) else None
    except (OSError, ValueError):
        row = None
    c = ((row or {}).get("maintainer") or {}).get("client") if isinstance(row, dict) else None
    if not isinstance(c, dict):
        return [f"a client run needs the project's row matrix/rows/{slug}.json with maintainer.client"]
    res: dict[str, dict[str, object]] = {}
    for r in doc.get("results") or []:
        cid = str(r.get("check", "")).split(" ")[0] if isinstance(r, dict) else ""
        if not cid or cid in res or (r.get("status") == "pass") != (r.get("pass") is True):
            return ["a client run's results each need one check id, and pass true exactly when the status is pass"]
        res[cid] = {"status": r.get("status"), "reason": r.get("reason")}
    return client_listable(res, returns_response=c.get("returns_response") is True,
                           has_max=c.get("max_amount_atomic") is not None)


MAINTAINER_TIERS = ("maintainer-live", "maintainer-package", "maintainer-facilitator")


def tier_of(bundle: str) -> str:
    try:
        t = json.load(open(os.path.join(bundle, "run.json"), encoding="utf-8")).get("tier")
    except (OSError, ValueError, AttributeError):
        return ""
    return t if t in MAINTAINER_TIERS else ""


MATRIX_ROWS = "matrix/rows"
WORKFLOW = ".github/workflows/maintainer-run.yml"
ARTIFACT = "x402-maintainer-run"


def run_version(bundle: str) -> str | None:
    try:
        v = json.load(open(os.path.join(bundle, "run.json"), encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return str(v) if v is not None else None


def set_row_version(root: str, row: str, version: str) -> tuple[str, bool]:
    """Move matrix/rows/<row>.json's version to the run's, keeping the file's own form: exactly one top-level
    '"version": "<old>"' is replaced. Returns (the reason it could not, or ''; whether the file changed)."""
    p = os.path.join(root, MATRIX_ROWS, f"{row}.json")
    if not os.path.isfile(p):
        return "", False
    text = open(p, encoding="utf-8").read()
    try:
        old = str(json.loads(text).get("version"))
    except (ValueError, AttributeError):
        return f"{MATRIX_ROWS}/{row}.json is not JSON", False
    if old == version:
        return "", False
    needle = f'"version": {json.dumps(old)}'
    if text.count(needle) != 1:
        return f"{MATRIX_ROWS}/{row}.json: its version is not written exactly once as {needle}", False
    with open(p, "w", encoding="utf-8") as f:
        f.write(text.replace(needle, f'"version": {json.dumps(version)}'))
    return "", True


def source_run_problems(run: dict, jobs: list, artifacts: list, repo: str, slug: str, version: str,
                        on_main: bool, digest: str | None) -> list[str]:
    """Why a workflow run may NOT supply the bundle of a sign step (empty = it may): it is this repository's
    maintainer-run workflow, dispatched by hand, with actor AND triggering actor the owner, at a commit on main, its
    run job succeeded, its title names this slug and version, and its one x402-maintainer-run artifact is unexpired
    with the digest of the bytes we hold. run, jobs and artifacts are the GitHub API's own objects."""
    bad = []
    if (run.get("repository") or {}).get("full_name") != repo:
        bad.append(f"the run is not from {repo}")
    if run.get("path") != WORKFLOW:
        bad.append(f"the run is not {WORKFLOW}")
    if run.get("event") != "workflow_dispatch":
        bad.append("the run was not dispatched by hand (workflow_dispatch)")
    for k in ("actor", "triggering_actor"):
        if (run.get(k) or {}).get("login") != OWNER:
            bad.append(f"the run's {k} is not {OWNER}")
    if not on_main:
        bad.append("the run's head_sha is not a commit on main")
    if run.get("display_title") != f"maintainer run {slug} {version}":
        bad.append(f"the run's title is not 'maintainer run {slug} {version}'")
    if [j.get("conclusion") for j in jobs if j.get("name") == "run"] != ["success"]:
        bad.append("the run's run job did not succeed")
    arts = [a for a in artifacts if a.get("name") == ARTIFACT]
    if len(arts) != 1 or arts[0].get("expired"):
        bad.append(f"the run has no single unexpired {ARTIFACT} artifact")
    elif not digest or arts[0].get("digest") != f"sha256:{digest}":
        bad.append("the artifact's digest is not the one GitHub recorded for it")
    return bad


def open_pr(root: str, row: str, tier: str) -> int:
    branch = f"matrix/{row}-{tier or 'row'}"
    paths = [os.path.join(ROWS, row), "docs"]
    paths += [p for p in (os.path.join(MATRIX_ROWS, f"{row}.json"), "README.md") if os.path.exists(os.path.join(root, p))]
    msg = f"matrix: list {row} ({tier or 'evidence'})"
    # The sign job checks out with persist-credentials: false, so git gets GH_TOKEN through gh, and the runner has
    # no git identity, so the commit names the Actions bot.
    bot = ["-c", "user.name=github-actions[bot]", "-c", "user.email=41898299+github-actions[bot]@users.noreply.github.com"]
    for cmd in (["git", "checkout", "-b", branch], ["git", "add", "--", *paths], ["git", *bot, "commit", "-q", "-m", msg],
                ["gh", "auth", "setup-git"], ["git", "push", "-q", "origin", branch],
                ["gh", "pr", "create", "--head", branch, "--title", msg, "--body",
                 f"A {tier or 'evidence'} run of {row} passed every check it ran. Nothing merges automatically."]):
        rc = subprocess.run(cmd, cwd=root).returncode
        if rc:
            return rc
    return 0


def main(argv: list[str]) -> int:
    if "--bundle" in argv and argv.index("--bundle") + 1 < len(argv):
        i = argv.index("--bundle")
        argv = [argv[i + 1], *argv[:i], *argv[i + 2:]]
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    if "--pr" in argv:  # the step that holds a write token: a re-run of that job alone reuses the run's outputs
        who = {k: os.environ.get(k) for k in ("GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR")}
        if any(v != OWNER for v in who.values()):
            print(f"row_from_evidence: --pr runs only when GITHUB_ACTOR and GITHUB_TRIGGERING_ACTOR are both {OWNER}")
            print("row_from_evidence: refused, nothing written")
            return 1
    bundle = argv[0]
    opt = {k: argv[argv.index(k) + 1] for k in ("--row", "--consent", "--root", "--version", "--source-run")
           if k in argv and argv.index(k) + 1 < len(argv)}
    root = os.path.abspath(opt.get("--root", ROOT))
    row, consent = opt.get("--row", ""), opt.get("--consent", "")
    gate = passing(os.path.join(bundle, "run.json"))
    if gate:
        print(f"row_from_evidence: {gate}")
        return REFUSED_NOT_PASSING
    bad = problems(bundle, row, consent) + client_problems(bundle, root)
    dest = os.path.join(root, ROWS, row)
    if not bad and os.path.exists(dest) and "--update" not in argv:
        bad.append(f"{ROWS}/{row} exists: pass --update to refresh it")
    ran = run_version(bundle)
    if "--version" in opt and opt["--version"] != ran:
        bad.append(f"--version {opt['--version']}: the bundle's run.json records version {ran}")
    if "--source-run" in opt and not re.fullmatch(r"[0-9]{1,20}", opt["--source-run"]):
        bad.append("--source-run is a workflow run id (digits)")
    if bad:
        for b in bad:
            print(f"row_from_evidence: {b}")
        print("row_from_evidence: refused, nothing written")
        return 1
    os.makedirs(dest, exist_ok=True)
    shutil.copyfile(os.path.join(bundle, "run.json"), os.path.join(dest, "run.json"))
    readme = os.path.join(bundle, "README.md")
    text = open(readme, encoding="utf-8").read().rstrip("\n") if os.path.isfile(readme) else f"# {row}"
    tier = tier_of(bundle)
    if tier:
        text += f"\n\nTier: {tier}, a run by the suite's maintainer, Optitransfer, by arrangement with the project."
    text += f"\n\nListed with the project's consent: {consent}\n"
    if "--source-run" in opt:
        text += (f"\nSource run: https://github.com/atsp-protocol/x402-conformance/actions/runs/{opt['--source-run']} "
                 "(signed from that run's own bundle; its date is the run's own, run.json run_at)\n")
    with open(os.path.join(dest, "README.md"), "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(dest, "SHA256SUMS"), "w", encoding="utf-8") as f:
        f.write("".join(f"{sha256(os.path.join(dest, n))}  {n}\n" for n in ("README.md", "run.json")))
    rc = 0
    moved = False
    if "--update" in argv and ran is not None:
        why, moved = set_row_version(root, row, ran)
        if why:
            print(f"row_from_evidence: {why}")
            return 1
    if "--no-matrix" not in argv:
        rc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "compat_matrix.py"), "--write",
                             "--root", root]).returncode
        if rc == 0 and moved:  # the row's version moved: its README block, pages and site follow it
            rc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--write",
                                 "--root", root]).returncode
    print(f"row_from_evidence: {ROWS}/{row} written" + (f", tier {tier}" if tier else "")
          + "; commit it with docs/MATRIX.md, docs/compat-matrix.json and the badge")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import attestation as A  # noqa: PLC0415
    rowfile = os.path.join(root, "matrix", "rows", f"{row}.json")
    if os.path.isfile(rowfile) and (said := A.hint(json.load(open(rowfile, encoding="utf-8")), root)):
        print(f"row_from_evidence: {said}")   # XC-446: printed for a person, never written
    if rc == 0 and "--pr" in argv:
        rc = open_pr(root, row, tier)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
