#!/usr/bin/env python3
"""Discovery of projects that added the x402-conformance topic and their newest passing suite run (XC-211).

    python3 tools/discover_rows.py [--root DIR] [--facts FILE] [--today YYYY-MM-DD] [--dry-run] [--record FILE]

The job prints one neutral line, 'matrix-discover: checked N repositories', and exits 0 whatever it found. Nothing
about a repository, a check id or a count of failures is printed. A run that does not pass changes nothing until 14
days have passed from the first non-passing run after the row's last passing run (K1), when a removal pull request
opens with body 'removed: no passing run in 14 days'. A listed repository that lost the topic gets 'removed at the
project's request'. Nothing merges here; the pull requests carry the 'matrix-row: auto' label and the 24-hour hold.

XC-344: the live half. facts_from_github downloads the signed run.json of the newest run and verifies it with
tools/attestation.py; open_pr opens only what tools/auto_listing.py finds eligible, from main and with only that row's
files, and records the labelled head in the comment the merge reads. A proposal the owner closed is not opened again
for that project (the veto): take the label off the closed pull request to allow a new one. When GitHub cannot be read,
nothing is proposed and the job says so and fails.
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import attestation as A  # noqa: E402

ROWS = "matrix/rows"
OUT = "matrix/attestations"
TOPIC = "x402-conformance"
AUTO = "matrix-row: auto"
BOT = "github-actions[bot]"
REMOVED_TOPIC = "removed at the project's request"
REMOVED_14 = "removed: no passing run in 14 days"
CALLER_DEFAULT = ".github/workflows/x402-conformance.yml"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
ARTIFACT = "x402-conformance-run"
MAX_ZIP = 5 * 1024 * 1024   # as tools/matrix_freshness.py
MAX_RUNS = 40               # runs of a listed row read back until one passed
CONSENTS = ("listing", "data_license", "testnet_only", "badge")
TYPES = {"server": "merchant-paid-api", "facilitator": "facilitator-self-hosted", "client": "client-wallet"}
BRANCH = "matrix-discover/"
GENERATED = ("README.md", "docs/MATRIX.md", "docs/ADOPTION.md", "docs/LAUNCH.md", "docs/site/matrix", "docs/site/badge")


class Unreadable(Exception):
    """GitHub did not answer a read that decides something: nothing is proposed from half of the facts."""


def _tool(name: str):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    return __import__(name)


class RateLimited(Exception):
    """The search API said the rate limit is reached."""


def derive_slug(owner: str, repo: str) -> str | None:
    """<owner>--<repo> lowercased; None when over 63 characters or either name itself holds '--'."""
    owner, repo = owner.lower(), repo.lower()
    if "--" in owner or "--" in repo:
        return None
    slug = f"{owner}--{repo}"
    if len(slug) > 63 or not SLUG.match(slug):
        return None
    return slug


def search(client, *, max_pages: int = 10, topic: str = TOPIC) -> list[dict]:
    """Search public repositories with the topic, skipping forks, archived and private ones, at most 10 pages."""
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        try:
            data = client(page)
        except RateLimited:
            print("matrix-discover: rate limit reached; stopped searching")
            break
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            break
        for r in items:
            if not isinstance(r, dict) or not isinstance(r.get("full_name"), str):
                continue
            if r.get("private") or r.get("fork") or r.get("archived"):
                continue
            if topic and isinstance(r.get("topics"), list) and topic not in r["topics"]:
                continue
            out.append(r)
        if len(items) < 100:
            break
    return out


def newest_completed(runs: object, default_branch: str, caller_workflow: str | None = None) -> dict | None:
    """The newest completed run on the default branch, whatever its conclusion; caller_workflow filters the path."""
    if not isinstance(runs, list):
        return None
    got = []
    for r in runs:
        if not isinstance(r, dict) or r.get("status") != "completed":
            continue
        if str(r.get("head_branch") or "") != str(default_branch):
            continue
        if caller_workflow and str(r.get("path") or "") != caller_workflow:
            continue
        got.append(r)
    if not got:
        return None
    return max(got, key=lambda r: (str(r.get("updated_at") or r.get("completed_at") or ""), int(r.get("id") or 0)))


def newest_per_workflow(runs: list, branch: str) -> list[dict]:
    """The newest completed run of each workflow file on the default branch, the default caller file first, then by age."""
    paths = {str(r.get("path") or "") for r in runs if isinstance(r, dict)} - {""}
    got = [r for r in (newest_completed(runs, branch, p) for p in paths) if r is not None]
    got.sort(key=lambda r: (str(r.get("updated_at") or ""), int(r.get("id") or 0)), reverse=True)
    return sorted(got, key=lambda r: str(r.get("path")) != CALLER_DEFAULT)


def caller_of(runs: list, facts: dict, branch: str) -> str | None:
    """The file that calls the suite, for a project without a row: the first of newest_per_workflow whose run left the
    suite's artifact. A newer run of the project's own tests hides nothing. None when no run left one."""
    arts = facts.get("artifacts") if isinstance(facts.get("artifacts"), dict) else {}
    return next((str(r.get("path")) for r in newest_per_workflow(runs, branch) if str(r.get("id")) in arts), None)


def load_rows(root: str) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    rdir = os.path.join(root, ROWS)
    for name in sorted(os.listdir(rdir)) if os.path.isdir(rdir) else []:
        if name.endswith(".json"):
            try:
                with open(os.path.join(rdir, name), encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict) and doc.get("slug"):
                rows[str(doc["slug"])] = doc
    return rows


def passing(run_json: object) -> bool:
    if not isinstance(run_json, dict):
        return False
    res = run_json.get("results")
    if not isinstance(res, dict) or not res:
        return False
    res = _tool("attestation").T.for_listing(res)   # XC-345: a check that decides no listing is not read here
    statuses = [e.get("status") if isinstance(e, dict) else None for e in res.values()]
    if any(s not in ("pass", "not_applicable", "not_run") for s in statuses):
        return False
    return "pass" in statuses


def verified_for(run: dict, facts: dict, slug: str) -> tuple[bool, dict | None, bool]:
    """(has verified passing run, run_json, expired) from the artifact record in facts."""
    arts = facts.get("artifacts") if isinstance(facts.get("artifacts"), dict) else {}
    art = arts.get(str(run.get("id")))
    if not isinstance(art, dict) or art.get("expired"):
        return False, None, bool(isinstance(art, dict) and art.get("expired"))
    if art.get("name") not in (None, "x402-conformance-run"):
        return False, None, False
    ver = art.get("verified") if isinstance(art.get("verified"), dict) else {}
    if ver.get("ok") is not True or ver.get("signer") != "suite-workflow":
        return False, None, False
    rj = ver.get("run_json")
    if not isinstance(rj, dict) or rj.get("row") != slug:
        return False, None, False
    return passing(rj), rj, False


def build_row(repo: dict, run_json: dict, slug: str, today: str, commit: str | None = None,
              caller: str | None = None) -> dict:
    """A row built only from the signed run.json and the repository's public metadata."""
    owner, name = repo["full_name"].split("/", 1)
    consent = run_json.get("consent") if isinstance(run_json.get("consent"), dict) else {}
    consented = {k: bool(consent.get(k)) for k in ("listing", "data_license", "testnet_only", "badge")}
    for k in ("hook", "unpaid_head", "unpaid_live", "unpaid_post", "maintainer_run", "reruns"):
        if consent.get(k) is True:
            consented[k] = True
    nets = run_json.get("networks") if isinstance(run_json.get("networks"), list) else []
    return {
        "schema": "x402-conformance.matrix-row/1", "slug": slug, "project": name,
        "type": str(run_json.get("row_type") or TYPES.get(str(run_json.get("type")), "merchant-paid-api")),
        "repo": str(repo.get("html_url") or f"https://github.com/{repo['full_name']}"), "site": None,
        "languages": [repo["language"]] if isinstance(repo.get("language"), str) and repo.get("language") else [],
        "chains": [], "networks": nets, "environments": ["testnet"],
        "testnet_endpoint": run_json.get("endpoint") if isinstance(run_json.get("endpoint"), str) else None,
        "version": str(run_json.get("version") or (commit or "0.0.0")[:7]),   # the signed run names no version: the commit
        "contact": "@" + str(owner)[:39], "consent": consented,
        "evidence": None, "tier": "external-verified", "attestation": f"{OUT}/{slug}.json",
        "repo_id": repo.get("id"), "owner_id": (repo.get("owner") or {}).get("id"),
        "caller_workflow": run_json.get("caller_workflow") or caller or CALLER_DEFAULT,
        "program_start": today, "program_end": None,
    }


def _run_id_from_row(root: str, row: dict) -> str | None:
    att = row.get("attestation")
    if isinstance(att, str):
        try:
            doc = json.load(open(os.path.join(root, att), encoding="utf-8"))
            run = str(doc.get("run") or "")
            m = re.search(r"/actions/runs/(\d+)", run)
            if m:
                return m.group(1)
            ver = doc.get("run") if isinstance(doc.get("run"), dict) else {}
            if ver.get("id"):
                return str(ver["id"])
        except (OSError, ValueError):
            pass
    return None if row.get("run_id") is None else str(row.get("run_id"))


def _first_failing_since_last_pass(runs: list[dict], facts: dict, slug: str, default_branch: str,
                                   caller: str) -> str | None:
    """The date of the first verified non-passing run after the row's latest passing run, or None."""
    events = []
    for r in runs:
        if not isinstance(r, dict) or r.get("status") != "completed" or str(r.get("head_branch") or "") != default_branch:
            continue
        if str(r.get("path") or "") != caller:
            continue
        ok, rj, expired = verified_for(r, facts, slug)
        if expired:
            continue
        arts = facts.get("artifacts") if isinstance(facts.get("artifacts"), dict) else {}
        art = arts.get(str(r.get("id")))
        if not isinstance(art, dict) or not isinstance(art.get("verified"), dict):
            continue
        if art["verified"].get("signer") != "suite-workflow" or art["verified"].get("ok") is not True:
            continue
        if not isinstance(rj, dict) or rj.get("row") != slug:
            continue
        day = str(r.get("updated_at") or r.get("completed_at") or r.get("created_at") or "")[:10]
        events.append((str(r.get("id") or ""), day, ok))
    if not events:
        return None
    events.sort(key=lambda e: e[1])
    last_pass = 0
    for i, (_, _, ok) in enumerate(events):
        if ok:
            last_pass = i + 1
    fails = [day for _, day, ok in events[last_pass:] if not ok and day]
    return fails[0] if fails else None


def discover(root: str, facts: dict, today: str) -> dict:
    """Decide the bot pull requests from the facts (no network, no GitHub calls)."""
    repos = facts.get("repos") if isinstance(facts.get("repos"), list) else []
    all_runs = facts.get("runs") if isinstance(facts.get("runs"), dict) else {}
    prs_in = facts.get("open_prs") if isinstance(facts.get("open_prs"), list) else []
    rows = load_rows(root)
    # an open or a closed removal stands; a row's proposal the owner closed is a veto for that project (XC-344)
    removing = {p.get("slug") for p in prs_in if isinstance(p, dict) and p.get("kind") == "remove"}
    vetoed = {p.get("slug") for p in prs_in if isinstance(p, dict) and p.get("closed") and p.get("kind") != "remove"}
    seen: set[str] = set()
    prs: list[dict] = []
    left: list[str] = []
    for repo in repos:
        if not isinstance(repo, dict) or not isinstance(repo.get("full_name"), str):
            continue
        full = repo["full_name"]
        seen.add(full)
        owner, name = full.split("/", 1)
        slug = derive_slug(owner, name)
        if slug is None:
            continue
        row = rows.get(slug)
        if row is not None:   # renamed, transferred, another repository under the name, or a row without a number (XC-446)
            owned = repo["owner"] if isinstance(repo.get("owner"), dict) else {}
            why = A.number_problem(row, repo.get("id"), owned.get("id"), root)
            if why:
                left.append(why)
                continue
        runs = all_runs.get(full) if isinstance(all_runs.get(full), list) else []
        branch = str(repo.get("default_branch") or "main")
        caller = str(row.get("caller_workflow") or CALLER_DEFAULT) if row else caller_of(runs, facts, branch)
        if caller is None:
            continue
        run = newest_completed(runs, branch, caller)
        if run is None:
            continue
        ok, rj, expired = verified_for(run, facts, slug)
        if expired:
            continue
        arts = facts.get("artifacts") if isinstance(facts.get("artifacts"), dict) else {}
        art = arts.get(str(run.get("id")))
        if not isinstance(art, dict) or not isinstance(art.get("verified"), dict):
            continue
        ver = art["verified"]
        if ver.get("signer") != "suite-workflow" or ver.get("ok") is not True or not isinstance(rj, dict):
            continue
        if rj.get("row") != slug:
            continue
        rid = str(run.get("id"))
        if ok:
            consent = rj.get("consent") if isinstance(rj.get("consent"), dict) else {}
            if slug in vetoed or any(consent.get(k) is not True for k in CONSENTS):
                continue  # never named in a pull request
            recorded = _run_id_from_row(root, row) if row else None
            pr_same = any(isinstance(p, dict) and p.get("slug") == slug and str(p.get("run_id")) == rid for p in prs_in)
            if recorded == rid or pr_same:
                continue
            built = build_row(repo, rj, slug, today, commit=run.get("head_sha"), caller=run.get("path"))
            if row is not None:
                for k in ("source_issue", "program_start", "program_end", "program_notice", "release", "evidence"):
                    if row.get(k) is not None and built.get(k) is None:
                        built[k] = row[k]
            att_doc = art["doc"] if isinstance(art.get("doc"), dict) else {
                       "schema": "x402-conformance.suite-run/1", "slug": slug, "verified_at": today,
                       "signer": "suite-workflow", "run": f"{repo.get('html_url')}/actions/runs/{rid}",
                       "run_json": json.dumps(rj, sort_keys=True)}
            prs.append({"kind": "row" if row is None else "update", "slug": slug, "run_id": rid,
                        "labels": [AUTO], "title": f"Matrix row: {slug}",
                        "files": {f"{ROWS}/{slug}.json": json.dumps(built, indent=1, ensure_ascii=False) + "\n",
                                  f"{OUT}/{slug}.json": json.dumps(att_doc, indent=1, sort_keys=True) + "\n"},
                        "delete": [], "body": f"Matrix row for {slug} from its verified suite run {rid}."})
        elif row is not None:
            first_fail = _first_failing_since_last_pass(runs, facts, slug, str(repo.get("default_branch") or "main"),
                                                        caller or CALLER_DEFAULT)
            if first_fail:
                try:
                    days = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(first_fail)).days
                except ValueError:
                    days = 0
                if days >= 14 and slug not in removing:
                    prs.append({"kind": "remove-14", "slug": slug, "labels": [AUTO], "title": README_TITLE(slug),
                                "files": {}, "delete": [f"{ROWS}/{slug}.json"], "body": REMOVED_14,
                                "message": REMOVED_14})
    for slug, row in sorted(rows.items()):
        repo_url = str(row.get("repo") or "")
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/?$", repo_url)
        if not m:
            continue
        if m.group(1) in seen or slug in removing or m.group(1) in (facts.get("keeps_topic") or []):
            continue  # a search that was cut short, or an index that is behind, never removes a row
        if row.get("repo_id") is not None:
            prs.append({"kind": "remove-topic", "slug": slug, "labels": [AUTO],
                        "title": f"Remove matrix row {slug}: topic removed", "files": {},
                        "delete": [f"{ROWS}/{slug}.json"], "body": REMOVED_TOPIC, "message": REMOVED_TOPIC})
    return {"checked": len(repos), "prs": prs, **({"left_for_a_person": left} if left else {})}


def README_TITLE(slug: str) -> str:
    return f"Remove matrix row {slug}: no passing run in 14 days"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--facts")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--record")
    a = ap.parse_args(argv)
    facts: dict = {}
    if a.facts:
        facts = json.load(open(a.facts, encoding="utf-8"))
    elif not a.dry_run:
        try:
            facts = facts_from_github(a.root)
        except Unreadable as e:
            print(f"matrix-discover: {e}; nothing proposed")
            return 1
    rec = discover(os.path.abspath(a.root), facts, a.today)
    if a.record:
        with open(a.record, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
    if not a.dry_run and facts:
        for pr in rec["prs"]:
            open_pr(pr, a.root)
    for why in rec.get("left_for_a_person", []):
        print(f"matrix-discover: {why}")
    print(f"matrix-discover: checked {rec['checked']} repositories")
    return 0


def gh_json(path: str):
    """One GitHub read; None when it failed."""
    p = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    try:
        return json.loads(p.stdout) if p.returncode == 0 else None
    except ValueError:
        return None


def own_runs(full: str, branch: str) -> list[dict]:
    """The newest completed runs on the default branch made by the repository itself: never a fork's pull request, whose
    branch may carry the same name."""
    d = gh_json(f"repos/{full}/actions/runs?branch={quote(branch, safe='')}&status=completed&per_page=100")
    if not isinstance(d, dict) or not isinstance(d.get("workflow_runs"), list):
        raise Unreadable("a repository's runs could not be read")
    return [r for r in d["workflow_runs"] if isinstance(r, dict) and not str(r.get("event") or "").startswith("pull_request")
            and (r.get("head_repository") or {}).get("full_name", full) == full]


def run_file(blob: bytes, limit: int) -> bytes | None:
    """run.json out of the artifact's zip, and nothing else of it: at most limit bytes are ever unpacked. A project's
    artifact is a stranger's file."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z, z.open("run.json") as f:
            data = f.read(limit + 1)
    except (zipfile.BadZipFile, zlib.error, KeyError, EOFError, OSError, RuntimeError, NotImplementedError):
        return None
    return data if len(data) <= limit else None


def signed_run(full: str, run: dict, slug: str, root: str) -> dict | None:
    """The suite's artifact of one run, downloaded and verified: who signed it, the run.json and, when it passed, the
    record tools/attestation.py writes for a row. None when the run left no such artifact, or one that is too large."""
    att = _tool("attestation")
    rid = str(run.get("id"))
    d = gh_json(f"repos/{full}/actions/runs/{rid}/artifacts?per_page=100")
    if not isinstance(d, dict) or not isinstance(d.get("artifacts"), list):
        raise Unreadable("a run's artifacts could not be read")
    mine = [a for a in d["artifacts"] if isinstance(a, dict) and a.get("name") == ARTIFACT]
    if not mine:
        return None
    live = [a for a in mine if not a.get("expired")]
    if not live:
        return {"name": ARTIFACT, "expired": True}
    art = max(live, key=lambda a: int(a.get("id") or 0))   # a run started again leaves one more
    if int(art.get("size_in_bytes") or 0) > MAX_ZIP:
        return None
    out = {"name": ARTIFACT, "expired": False, "verified": {"ok": False, "signer": None, "run_json": None}}
    tmp = tempfile.mkdtemp(prefix="x402-disc-")
    try:
        p = subprocess.run(["gh", "api", f"repos/{full}/actions/artifacts/{art.get('id')}/zip"], capture_output=True)
        if p.returncode != 0:
            raise Unreadable("a run's artifact could not be downloaded")
        data = run_file(p.stdout, att.MAX_RUN)
        try:
            rj = json.loads((data or b"").decode("utf-8"))
        except (ValueError, RecursionError):
            return out
        f = os.path.join(tmp, "run.json")
        with open(f, "wb") as fh:
            fh.write(data or b"")
        row = {"slug": slug, "repo": f"https://github.com/{full}"}
        doc, _ = att.verify_suite(f, slug, root, None, row=row)
        if doc is None:   # a run that did not pass is refused there; who signed it still counts for the 14 days
            pin = json.load(open(os.path.join(root, att.PIN), encoding="utf-8"))
            signer = att.signer_facts(f, full, att.accepted_entries(pin, att.today_utc()), root).get("signer")
        else:
            signer = doc.get("signer")
            out["doc"] = doc
        out["verified"] = {"ok": signer == "suite-workflow", "signer": signer, "run_json": rj}
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def proposals_on_github() -> list[dict]:
    """The bot's own proposals that are open, or were closed without a merge (the owner's veto)."""
    p = subprocess.run(["gh", "pr", "list", "--state", "all", "--label", AUTO, "--limit", "1000", "--json",
                        "number,state,headRefName,isCrossRepository,body"], capture_output=True, text=True)
    try:
        got = json.loads(p.stdout) if p.returncode == 0 else None
    except ValueError:
        got = None
    if not isinstance(got, list):
        raise Unreadable("our own pull requests could not be read")
    out = []
    for x in got:
        ref = str(x.get("headRefName") or "")
        if x.get("isCrossRepository") or not ref.startswith(BRANCH) or x.get("state") not in ("OPEN", "CLOSED"):
            continue
        m = re.search(r"verified suite run (\d+)", str(x.get("body") or ""))
        out.append({"slug": ref[len(BRANCH):], "kind": "row" if m else "remove", "run_id": m.group(1) if m else None,
                    "closed": x["state"] == "CLOSED", "number": x.get("number")})
    return out


def project_facts(full: str, branch: str, slug: str, row: dict | None, root: str) -> tuple[list[dict], dict[str, dict]]:
    """One project's runs, and the verified artifacts of those that decide something."""
    runs = own_runs(full, branch)
    if row is None:
        for run in newest_per_workflow(runs, branch)[:MAX_RUNS]:
            got = signed_run(full, run, slug, root)
            if got is not None:
                return runs, {str(run["id"]): got}
        return runs, {}
    artifacts: dict[str, dict] = {}
    caller = str(row.get("caller_workflow") or CALLER_DEFAULT)
    mine = sorted((x for x in runs if x.get("path") == caller), key=lambda x: int(x.get("id") or 0), reverse=True)
    for run in mine[:MAX_RUNS]:   # back to the last run that passed: the 14 days count from the first one after it
        if str(run.get("id")) == _run_id_from_row(root, row):
            break
        got = signed_run(full, run, slug, root)
        if got is not None:
            artifacts[str(run["id"])] = got
            if passing(got.get("verified", {}).get("run_json")):
                break
    return runs, artifacts


def facts_from_github(root: str) -> dict:
    """Real GitHub reads through gh (used in the workflow)."""
    def client(page: int):
        d = gh_json(f"search/repositories?q=topic:{TOPIC}+is:public&per_page=100&page={page}")
        if d is None:
            raise RateLimited()
        return d
    rows = load_rows(root)
    repos = search(client)
    runs: dict[str, list] = {}
    artifacts: dict[str, dict] = {}
    for r in repos:
        full = r["full_name"]
        slug = derive_slug(*full.split("/", 1))
        if slug is None:
            continue
        try:
            runs[full], arts = project_facts(full, str(r.get("default_branch") or "main"), slug, rows.get(slug), root)
        except Unreadable:   # one project that cannot be read is left as it is, and stops nobody else
            continue
        artifacts.update(arts)
    # a row that the search did not name loses nothing until its own repository says that the topic is gone
    named, keeps = {r["full_name"] for r in repos}, []
    for row in rows.values():
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/?$", str(row.get("repo") or ""))
        if m and row.get("repo_id") is not None and m.group(1) not in named:
            d = gh_json(f"repos/{m.group(1)}")
            if not isinstance(d, dict) or TOPIC in (d.get("topics") or []):
                keeps.append(m.group(1))
    return {"repos": repos, "runs": runs, "artifacts": artifacts, "open_prs": proposals_on_github(), "keeps_topic": keeps}


def open_pr(pr: dict, root: str) -> bool:
    """Open or update one pull request with gh, in a branch of our repository that starts from main and holds only this
    row's files. A row is opened only when tools/auto_listing.py finds it eligible. False when nothing was opened."""
    al = _tool("auto_listing")
    slug, branch = pr["slug"], f"{BRANCH}{pr['slug']}"

    def git(*args: str) -> tuple[int, str]:
        p = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
        return p.returncode, p.stdout.strip()

    def gh(*args: str) -> tuple[int, str]:
        p = subprocess.run(["gh", *args], cwd=root, capture_output=True, text=True)
        return p.returncode, p.stdout.strip()

    _, base = git("rev-parse", "HEAD")
    try:
        if git("checkout", "-q", "-f", "-B", branch, base)[0] != 0:
            return False
        for rel, text in (pr.get("files") or {}).items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
                f.write(text)
        gone = list(pr.get("delete") or [])
        for rel in gone + ([f"{OUT}/{slug}.json"] if gone else []):
            if os.path.isfile(os.path.join(root, rel)):
                os.remove(os.path.join(root, rel))
        if subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--write", "--root", root],
                          capture_output=True).returncode != 0:
            return False
        if not gone:
            pin = al.load(os.path.join(root, al.PIN))
            row, doc = al.check_files(root, slug)
            if al.eligibility(row, doc, pin, al.pinned_commit(pin, None), root):
                return False
        git("add", "-A", "--", ROWS, OUT, *[g for g in GENERATED if os.path.exists(os.path.join(root, g))])
        if git("diff", "--cached", "--quiet")[0] == 0:
            return False
        if git("-c", "user.name=mgillr", "-c", "user.email=36207807+mgillr@users.noreply.github.com", "commit", "-qm",
               pr.get("message") or f"Matrix row: {slug}")[0] != 0:
            return False
        _, head = git("rev-parse", "HEAD")
        if git("push", "-q", "-f", "origin", branch)[0] != 0:
            return False
    finally:
        git("checkout", "-q", "-f", "--detach", base)
    rc, num = gh("pr", "list", "--head", branch, "--state", "open", "--json", "number", "--jq", ".[0].number // empty")
    if rc != 0:
        return False
    if num:   # a new head starts the 24 hours again
        gh("pr", "edit", num, "--title", pr["title"], "--body", pr.get("body") or "")
        gh("pr", "edit", num, "--remove-label", AUTO)
    else:
        if gh("pr", "create", "--base", "main", "--head", branch, "--title", pr["title"], "--body",
              pr.get("body") or "")[0] != 0:
            return False
        _, num = gh("pr", "list", "--head", branch, "--state", "open", "--json", "number", "--jq", ".[0].number // empty")
    if not num or gh("pr", "edit", num, "--add-label", AUTO)[0] != 0:
        return False
    return gh("pr", "comment", num, "--body", al.STAMP + head)[0] == 0


if __name__ == "__main__":
    sys.exit(main())
