#!/usr/bin/env python3
"""Discovery of projects that added the x402-conformance topic and their newest passing suite run (XC-211).

    python3 tools/discover_rows.py [--root DIR] [--facts FILE] [--today YYYY-MM-DD] [--dry-run] [--record FILE]

The job prints one neutral line, 'matrix-discover: checked N repositories', and exits 0 whatever it found. Nothing
about a repository, a check id or a count of failures is printed. A run that does not pass changes nothing until 14
days have passed from the first non-passing run after the row's last passing run (K1), when a removal pull request
opens with body 'removed: no passing run in 14 days'. A listed repository that lost the topic gets 'removed at the
project's request'. Nothing merges here; the pull requests carry the 'matrix-row: auto' label and the 24-hour hold.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROWS = "matrix/rows"
OUT = "matrix/attestations"
TOPIC = "x402-conformance"
AUTO = "matrix-row: auto"
BOT = "github-actions[bot]"
REMOVED_TOPIC = "removed at the project's request"
REMOVED_14 = "removed: no passing run in 14 days"
CALLER_DEFAULT = ".github/workflows/x402-conformance.yml"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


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


def passing(run_json: object) -> bool:
    if not isinstance(run_json, dict):
        return False
    res = run_json.get("results")
    if not isinstance(res, dict) or not res:
        return False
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


def build_row(repo: dict, run_json: dict, slug: str, today: str) -> dict:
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
        "type": str(run_json.get("row_type") or "merchant-paid-api"),
        "repo": str(repo.get("html_url") or f"https://github.com/{repo['full_name']}"), "site": None,
        "languages": [repo["language"]] if isinstance(repo.get("language"), str) and repo.get("language") else [],
        "chains": [], "networks": nets, "environments": ["testnet"],
        "testnet_endpoint": run_json.get("endpoint") if isinstance(run_json.get("endpoint"), str) else None,
        "version": str(run_json.get("version") or "0.0.0"),
        "contact": "@" + str(owner)[:39], "consent": consented, "source_issue": None,
        "evidence": None, "tier": "external-verified", "attestation": f"{OUT}/{slug}.json",
        "repo_id": repo.get("id"), "caller_workflow": run_json.get("caller_workflow") or CALLER_DEFAULT,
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
    rdir = os.path.join(root, ROWS)
    rows: dict[str, dict] = {}
    if os.path.isdir(rdir):
        for name in sorted(os.listdir(rdir)):
            if name.endswith(".json"):
                try:
                    doc = json.load(open(os.path.join(rdir, name), encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(doc, dict) and doc.get("slug"):
                    rows[str(doc["slug"])] = doc
    seen: set[str] = set()
    prs: list[dict] = []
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
        if row is not None and row.get("repo_id") is not None and repo.get("id") is not None \
                and str(row.get("repo_id")) != str(repo.get("id")):
            continue  # renamed or transferred: never updated by the bot
        caller = str(row.get("caller_workflow") or CALLER_DEFAULT) if row else None
        runs = all_runs.get(full) if isinstance(all_runs.get(full), list) else []
        run = newest_completed(runs, str(repo.get("default_branch") or "main"), caller)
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
            recorded = _run_id_from_row(root, row) if row else None
            pr_same = any(isinstance(p, dict) and p.get("slug") == slug and str(p.get("run_id")) == rid for p in prs_in)
            if recorded == rid or pr_same:
                continue
            built = build_row(repo, rj, slug, today)
            if row is not None:
                for k in ("source_issue", "program_start", "program_end", "program_notice", "release", "evidence"):
                    if row.get(k) is not None and built.get(k) is None:
                        built[k] = row[k]
            att_doc = {"schema": "x402-conformance.suite-run/1", "slug": slug, "verified_at": today,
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
                if days >= 14:
                    prs.append({"kind": "remove-14", "slug": slug, "labels": [AUTO], "title": README_TITLE(slug),
                                "files": {}, "delete": [f"{ROWS}/{slug}.json"], "body": REMOVED_14,
                                "message": REMOVED_14})
    for slug, row in sorted(rows.items()):
        repo_url = str(row.get("repo") or "")
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/?$", repo_url)
        if not m:
            continue
        if m.group(1) not in seen and row.get("repo_id") is not None:
            prs.append({"kind": "remove-topic", "slug": slug, "labels": [AUTO],
                        "title": f"Remove matrix row {slug}: topic removed", "files": {},
                        "delete": [f"{ROWS}/{slug}.json"], "body": REMOVED_TOPIC, "message": REMOVED_TOPIC})
    return {"checked": len(repos), "prs": prs}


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
        facts = facts_from_github(a.root)
    rec = discover(os.path.abspath(a.root), facts, a.today)
    if a.record:
        with open(a.record, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
    if not a.dry_run and facts:
        for pr in rec["prs"]:
            open_pr(pr, a.root)
    print(f"matrix-discover: checked {rec['checked']} repositories")
    return 0


def facts_from_github(root: str) -> dict:
    """Real GitHub reads through gh API (used in the workflow)."""
    def gh_json(path: str):
        p = subprocess.run(["gh", "api", path], capture_output=True, text=True)
        return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None
    def client(page: int):
        d = gh_json(f"search/repositories?q=topic:{TOPIC}+is:public&per_page=100&page={page}")
        if d is None:
            raise RateLimited()
        return d
    repos = search(client)
    runs: dict[str, list] = {}
    artifacts: dict[str, dict] = {}
    for r in repos:
        rr = gh_json(f"repos/{r['full_name']}/actions/runs?per_page=30")
        runs[r["full_name"]] = (rr or {}).get("workflow_runs", [])
    return {"repos": repos, "runs": runs, "artifacts": artifacts}


def open_pr(pr: dict, root: str) -> None:
    """Open the pull request with gh, in a branch of our repository, labelled matrix-row: auto."""
    branch = f"matrix-discover/{pr['slug']}"
    files = pr.get("files") or {}
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    for rel in pr.get("delete") or []:
        try:
            os.remove(os.path.join(root, rel))
        except OSError:
            pass
    subprocess.run(["git", "-C", root, "checkout", "-B", branch], capture_output=True)
    subprocess.run(["git", "-C", root, "add", "-A"], capture_output=True)
    subprocess.run(["git", "-C", root, "-c", "user.name=mgillr", "-c",
                    "user.email=36207807+mgillr@users.noreply.github.com", "commit", "-qm",
                    pr.get("message") or f"Matrix row: {pr['slug']}"], capture_output=True)
    subprocess.run(["git", "-C", root, "push", "-f", "origin", branch], capture_output=True)
    body = pr.get("body") or ""
    subprocess.run(["gh", "pr", "create", "--base", "main", "--head", branch, "--title", pr["title"],
                    "--body", body, "--label", AUTO], cwd=root, capture_output=True)


if __name__ == "__main__":
    sys.exit(main())
