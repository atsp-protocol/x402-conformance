"""XC-211: discovery search, newest completed run, eligible bot PRs, idempotence, slugs, K1 removal and caller workflow."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "tests")]
import discover_rows as D  # noqa: E402
import scratch  # noqa: E402  (not from tests: the double of gh runs this file as a program)

CALLER = ".github/workflows/x402-conformance.yml"


def run_json(slug: str, *, passing: bool = True, row: str | None = None) -> dict:
    res = {"P1": {"status": "pass"}} if passing else {"P1": {"status": "fail"}}
    return {"row": row if row is not None else slug, "consent": {"listing": True, "data_license": True,
                                                                 "testnet_only": True, "badge": True},
            "type": "server", "row_type": "merchant-paid-api", "networks": ["eip155:84532"],
            "results": res, "version": "1.2.3", "caller_workflow": CALLER}


def repo(full: str = "Example/Demo", **over: object) -> dict:
    d = {"full_name": full, "id": 101, "private": False, "fork": False, "archived": False,
         "html_url": f"https://github.com/{full}", "default_branch": "main", "language": "TypeScript",
         "topics": ["x402-conformance"]}
    d.update(over)
    return d


def run(rid: str = "9001", day: str = "2026-12-01", **over: object) -> dict:
    d = {"id": int(rid), "status": "completed", "conclusion": "success", "head_branch": "main",
         "path": CALLER, "updated_at": f"{day}T10:00:00Z"}
    d.update(over)
    return d


def art(rid: str = "9001", slug: str = "example--demo", **over: object) -> dict:
    d = {"name": "x402-conformance-run", "expired": False,
         "verified": {"ok": True, "signer": "suite-workflow", "run_json": run_json(slug)}}
    d.update(over)
    return d


def tree(rows: dict[str, dict] | None = None) -> str:
    root = tempfile.mkdtemp(prefix="xc211-")
    os.makedirs(os.path.join(root, "matrix", "rows"))
    os.makedirs(os.path.join(root, "matrix", "attestations"))
    for slug, row in (rows or {}).items():
        Path(root, "matrix", "rows", f"{slug}.json").write_text(json.dumps(row, indent=1))
    return root


def existing(slug: str = "example--demo", **over: object) -> dict:
    d = {"schema": "x402-conformance.matrix-row/1", "slug": slug, "project": "Demo", "type": "merchant-paid-api",
         "repo": "https://github.com/Example/Demo", "languages": ["TypeScript"], "chains": ["EVM"],
         "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.2.3", "contact": "@Example",
         "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
         "source_issue": "https://github.com/Example/Demo/issues/1", "evidence": None, "tier": "external-verified",
         "attestation": f"matrix/attestations/{slug}.json", "repo_id": 101, "caller_workflow": CALLER}
    d.update(over)
    return d


def main_with(root: str, facts: dict, today: str = "2026-12-20") -> tuple[int, str, dict]:
    d = tempfile.mkdtemp(prefix="xc211f-")
    fp, rec = os.path.join(d, "facts.json"), os.path.join(d, "rec.json")
    Path(fp).write_text(json.dumps(facts))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = D.main(["--root", root, "--facts", fp, "--today", today, "--dry-run", "--record", rec])
    return rc, out.getvalue(), json.loads(Path(rec).read_text())


class Search(unittest.TestCase):
    def test_skips_forks_archived_and_private_repositories(self):
        items = [repo("a/ok"), repo("b/fork", fork=True), repo("c/arch", archived=True), repo("d/priv", private=True)]
        got = D.search(lambda p: {"items": items})
        self.assertEqual([r["full_name"] for r in got], ["a/ok"])

    def test_stops_after_ten_pages(self):
        pages = []
        def client(p):
            pages.append(p)
            return {"items": [repo(f"o{r}/r", id=r) for r in range(100)]}
        got = D.search(client)
        self.assertEqual(pages, list(range(1, 11)))
        self.assertEqual(len(got), 1000)

    def test_stops_at_the_rate_limit_and_says_so_in_one_line(self):
        def client(p):
            if p == 2:
                raise D.RateLimited()
            return {"items": [repo(f"o{r}/r", id=r) for r in range(100)]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = D.search(client)
        self.assertEqual(len(got), 100)
        self.assertEqual(out.getvalue().strip(), "matrix-discover: rate limit reached; stopped searching")


class NewestCompleted(unittest.TestCase):
    def test_reads_newest_completed_default_branch_run_whatever_the_conclusion(self):
        runs = [run("1", "2026-12-01", conclusion="failure"), run("2", "2026-12-03", conclusion="success"),
                run("3", "2026-12-04", status="in_progress"), run("4", "2026-12-05", head_branch="other")]
        got = D.newest_completed(runs, "main")
        self.assertEqual(got["id"], 2)

    def test_filters_the_recorded_caller_workflow_path(self):
        runs = [run("1", "2026-12-01", path=CALLER), run("2", "2026-12-03", path=".github/workflows/other.yml")]
        self.assertEqual(D.newest_completed(runs, "main", CALLER)["id"], 1)

    def test_no_completed_run_is_none(self):
        self.assertIsNone(D.newest_completed([run("1", status="queued")], "main"))
        self.assertIsNone(D.newest_completed([], "main"))


class Eligible(unittest.TestCase):
    def test_eligible_run_opens_one_labelled_bot_pr_with_only_that_rows_files(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]}, "artifacts": {"9001": art()}}
        rc, out, rec = main_with(root, facts)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "matrix-discover: checked 1 repositories")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["kind"], pr["labels"], pr["slug"]), ("row", ["matrix-row: auto"], "example--demo"))
        self.assertEqual(set(pr["files"]), {"matrix/rows/example--demo.json", "matrix/attestations/example--demo.json"})
        self.assertEqual(pr["delete"], [])

    def test_existing_row_is_updated_by_a_new_passing_run(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9002")]}, "artifacts": {"9002": art("9002")}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(len(rec["prs"]), 1)
        self.assertEqual(rec["prs"][0]["kind"], "update")


class Idempotent(unittest.TestCase):
    def test_an_unchanged_run_id_opens_or_updates_nothing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        Path(root, old["attestation"]).write_text(json.dumps({"run": "https://github.com/Example/Demo/actions/runs/9001"}))
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001")]}, "artifacts": {"9001": art("9001")}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(out.strip(), "matrix-discover: checked 1 repositories")
        self.assertEqual(rec["prs"], [])

    def test_an_open_pr_recording_the_same_run_id_is_not_touched(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001")]}, "artifacts": {"9001": art("9001")},
                 "open_prs": [{"slug": "example--demo", "run_id": "9001"}]}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])


class NothingWritten(unittest.TestCase):
    def base(self) -> tuple[str, dict, str]:
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        good = {"repos": [repo()], "runs": {"Example/Demo": [run()]}, "artifacts": {"9001": art()}}
        _, out, _ = main_with(root, good)
        return root, good, out

    def test_a_non_passing_run_writes_nothing_and_stdout_is_identical(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", passing=False)})}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")

    def test_an_unverified_run_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "project-workflow",
                                                     "run_json": run_json("example--demo")})}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])

    def test_a_run_whose_row_differs_from_the_derived_slug_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", row="other--slug")})}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])

    def test_a_repository_with_the_topic_but_no_run_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": []}, "artifacts": {}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")

    def test_an_expired_artifact_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(expired=True)}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")


class Slug(unittest.TestCase):
    def test_slug_is_owner_repo_lowercased(self):
        self.assertEqual(D.derive_slug("Example", "Demo"), "example--demo")

    def test_over_63_characters_is_refused(self):
        self.assertIsNone(D.derive_slug("a" * 40, "b" * 30))

    def test_a_name_holding_double_dash_is_refused(self):
        self.assertIsNone(D.derive_slug("ex--ample", "demo"))
        self.assertIsNone(D.derive_slug("example", "de--mo"))

    def test_a_changed_repository_id_is_never_updated(self):
        old = existing(repo_id=999)
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo(id=101)], "runs": {"Example/Demo": [run("9002")]}, "artifacts": {"9002": art("9002")}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])


class TopicRemoved(unittest.TestCase):
    def test_listed_row_whose_repository_lost_the_topic_gets_a_removal_pr(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [], "runs": {}, "artifacts": {}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(out.strip(), "matrix-discover: checked 0 repositories")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["kind"], pr["body"], pr["labels"]), ("remove-topic", "removed at the project's request",
                                                                            ["matrix-row: auto"]))
        self.assertEqual(pr["delete"], ["matrix/rows/example--demo.json"])

    def test_the_removal_body_is_not_the_withdrawal_text(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        _, _, rec = main_with(root, {"repos": [], "runs": {}, "artifacts": {}})
        body = rec["prs"][0]["body"]
        self.assertNotIn("withdraw", body.lower())
        self.assertNotIn("failed", body.lower())


class FourteenDays(unittest.TestCase):
    def failing_facts(self, day: str = "2026-12-01") -> dict:
        return {"repos": [repo()], "runs": {"Example/Demo": [run("9001", day)]},
                "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                    "run_json": run_json("example--demo", passing=False)})}}

    def test_one_non_passing_run_changes_nothing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        before = Path(root, "matrix/rows/example--demo.json").read_bytes()
        _, _, rec = main_with(root, self.failing_facts("2026-12-01"), today="2026-12-01")
        self.assertEqual(rec["prs"], [])
        self.assertEqual(Path(root, "matrix/rows/example--demo.json").read_bytes(), before)

    def test_fourteen_days_after_the_first_non_passing_run_opens_a_removal_pr(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        _, _, rec = main_with(root, self.failing_facts("2026-12-01"), today="2026-12-15")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["body"], pr["labels"]), ("removed: no passing run in 14 days", ["matrix-row: auto"]))
        self.assertEqual(pr["delete"], ["matrix/rows/example--demo.json"])

    def test_a_passing_run_inside_the_fourteen_days_stops_the_clock(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = self.failing_facts("2026-12-01")
        facts["runs"]["Example/Demo"].append(run("9002", "2026-12-05", conclusion="success"))
        facts["artifacts"]["9002"] = art("9002", verified={"ok": True, "signer": "suite-workflow",
                                                           "run_json": run_json("example--demo")})
        _, _, rec = main_with(root, facts, today="2026-12-20")
        # the newer passing run is an update PR, not a removal
        self.assertEqual([p["kind"] for p in rec["prs"]], ["update"])

    def test_a_repository_with_no_completed_run_keeps_its_row(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        before = Path(root, "matrix/rows/example--demo.json").read_bytes()
        facts = {"repos": [repo()], "runs": {"Example/Demo": []}, "artifacts": {}}
        _, _, rec = main_with(root, facts, today="2027-02-01")
        self.assertEqual(rec["prs"], [])
        self.assertEqual(Path(root, "matrix/rows/example--demo.json").read_bytes(), before)


class CallerWorkflow(unittest.TestCase):
    def test_a_verified_non_passing_check_counts_as_not_passing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01")]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", passing=False)})}}
        _, _, rec = main_with(root, facts, today="2026-12-15")
        self.assertEqual([p["kind"] for p in rec["prs"]], ["remove-14"])

    def test_an_expired_artifact_is_skipped_and_another_workflow_is_ignored(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01")]},
                 "artifacts": {"9001": art(expired=True)}}
        _, _, rec = main_with(root, facts, today="2026-12-20")
        self.assertEqual(rec["prs"], [])
        facts2 = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01",
                                                                     path=".github/workflows/other.yml")]},
                  "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                      "run_json": run_json("example--demo", passing=False)})}}
        _, _, rec2 = main_with(root, facts2, today="2026-12-20")
        self.assertEqual(rec2["prs"], [])


# XC-344. A stand-in for gh: it answers from one JSON file what the discovery and the merge ask GitHub, and records what they
# do there. The tools themselves, git, a bare origin and the row files are real; nothing leaves the machine.
BOT = "github-actions[bot]"
SIGNER = "atsp-protocol/x402-conformance/.github/workflows/conformance.yml"


def _install(folder: str, state: dict) -> dict[str, str]:
    """Put `gh` on a PATH of its own; the environment to run the tools with."""
    os.makedirs(folder)
    exe, st = os.path.join(folder, "gh"), os.path.join(folder, "state.json")
    with open(exe, "w", encoding="utf-8") as f:
        f.write(f"#!/bin/sh\nexec '{sys.executable}' -B '{os.path.abspath(__file__)}' \"$@\"\n")
    os.chmod(exe, 0o755)
    _save(st, state)
    return {**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"], "GH_DOUBLE": st, "PYTHONDONTWRITEBYTECODE": "1"}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f)


def _flag(argv: list[str], *names: str) -> str | None:
    return next((argv[i + 1] for i, a in enumerate(argv[:-1]) if a in names), None)


def _git(state: dict, *args: str) -> str:
    return subprocess.run(["git", "-C", state["origin"], *args], capture_output=True, text=True).stdout.strip()


def _api(state: dict, path: str):
    if path.startswith("search/repositories"):
        page = int(path.rsplit("page=", 1)[1])
        pages = state["search"]
        return pages[page - 1] if page <= len(pages) else {"items": []}   # null = the read fails
    bare = path.split("?")[0].split("/")
    if bare[0] == "repos" and len(bare) == 3:
        return state["repositories"].get("/".join(bare[1:]))
    if bare[-1] == "runs":
        return {"workflow_runs": state["runs"].get("/".join(bare[1:3]), [])}
    if bare[-1] == "artifacts":
        return {"artifacts": [{k: v for k, v in a.items() if k != "text"} for a in state["artifacts"].get(bare[-2], [])]}
    if bare[-1] == "timeline":
        return next(p["timeline"] for p in state["prs"] if str(p["number"]) == bare[-2])
    raise SystemExit(f"the double does not know: gh api {path}")


def _view(state: dict, p: dict) -> dict:
    head = _git(state, "rev-parse", p["head"]) or p["oid"]
    return {"number": p["number"], "state": p["state"], "headRefName": p["head"], "isCrossRepository": False, "body": p["body"],
            "author": {"login": "app/github-actions"}, "headRefOid": head, "labels": [{"name": n} for n in p["labels"]],
            "files": [{"path": f} for f in _git(state, "diff", "--name-only", f"main...{head}").splitlines()]}


def gh_double(argv: list[str]) -> int:
    st = os.environ["GH_DOUBLE"]
    state = _load(st)
    cmd = tuple(argv[:2])
    if argv[0] == "api" and argv[1].endswith("/zip"):
        want = argv[1].split("/")[-2]
        text = next(a["text"] for got in state["artifacts"].values() for a in got if str(a["id"]) == want)
        if text is None:   # GitHub does not hand it out
            return 1
        with zipfile.ZipFile(sys.stdout.buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("run.json", text)
    elif argv[0] == "api":
        got = _api(state, argv[1])
        if got is None:
            return 1
        print(json.dumps(got))
    elif cmd == ("attestation", "verify"):
        digest = hashlib.sha256(open(argv[2], "rb").read()).hexdigest()
        s = state["signed"].get(digest)
        if s is None or s["workflow"] != _flag(argv, "--signer-workflow") or s["commit"] != _flag(argv, "--signer-digest"):
            return 1
        repo = str(_flag(argv, "--repo"))
        cert = {"issuer": "https://token.actions.githubusercontent.com", "buildSignerURI": f"https://github.com/{s['workflow']}@refs/tags/v1",
                "buildSignerDigest": s["commit"], "runnerEnvironment": "github-hosted", "sourceRepositoryURI": f"https://github.com/{repo}",
                "sourceRepositoryIdentifier": str((state["repositories"].get(repo) or {}).get("id") or 101),
                "sourceRepositoryOwnerIdentifier": "202",
                "runInvocationURI": f"https://github.com/{repo}/actions/runs/{s['run']}/attempts/1"}
        statement = {"subject": [{"digest": {"sha256": digest}}]}
        print(json.dumps([{"verificationResult": {"signature": {"certificate": cert}, "statement": statement}}]))
    elif cmd == ("repo", "view"):
        print("atsp-protocol/x402-conformance")
    elif cmd == ("pr", "list"):
        want, head, label = _flag(argv, "--state"), _flag(argv, "--head"), _flag(argv, "--label")
        got = [_view(state, p) for p in state["prs"] if (want == "all" or p["state"].lower() == want)
               and head in (None, p["head"]) and (label is None or label in p["labels"])]
        print("\n".join(str(p["number"]) for p in got[:1]) if _flag(argv, "--jq") else json.dumps(got))
    elif cmd == ("pr", "create"):
        head = str(_flag(argv, "--head"))
        state["prs"].append({"number": len(state["prs"]) + 1, "state": "OPEN", "head": head,
                             "oid": _git(state, "rev-parse", head),
                             "title": _flag(argv, "--title"), "body": _flag(argv, "--body"), "labels": [], "timeline": []})
    elif argv[0] == "pr":
        p = next(x for x in state["prs"] if str(x["number"]) == argv[2])
        event = {"created_at": state["now"], "actor": {"login": BOT}, "user": {"login": BOT}}
        if argv[1] == "merge":
            assert _flag(argv, "--match-head-commit") == _git(state, "rev-parse", p["head"])
            p["state"] = "MERGED"
        elif argv[1] == "comment":
            p["timeline"].append({**event, "event": "commented", "body": _flag(argv, "--body")})
        elif _flag(argv, "--add-label"):
            p["labels"].append(_flag(argv, "--add-label"))
            p["timeline"].append({**event, "event": "labeled", "label": {"name": _flag(argv, "--add-label")}})
        elif _flag(argv, "--remove-label"):
            p["labels"] = [n for n in p["labels"] if n != _flag(argv, "--remove-label")]
        else:
            p["title"], p["body"] = _flag(argv, "--title"), _flag(argv, "--body")
    elif cmd != ("workflow", "run"):
        raise SystemExit(f"the double does not know: gh {' '.join(argv)}")
    _save(st, state)
    return 0


DAY1, DAY1_LATER, DAY2 = "2026-12-22T08:00:00Z", "2026-12-23T07:59:00Z", "2026-12-23T08:01:00Z"


class World(unittest.TestCase):
    """A scratch copy of the matrix with a bare origin and the double, and the two jobs run as the workflows run them."""

    def setUp(self) -> None:
        import test_auto_listing as TA  # noqa: PLC0415 - it reads this module back
        self.TA = TA
        self.top = tempfile.mkdtemp(prefix="x402-disc-w-")
        self.addCleanup(shutil.rmtree, self.top, True)
        made, self.commit = TA.make_root(git=True)
        self.root, self.origin = os.path.join(self.top, "root"), os.path.join(self.top, "origin.git")
        shutil.move(made, self.root)
        os.remove(os.path.join(self.root, "matrix", "rows", f"{TA.SLUG}.json"))
        self.tool("matrix_rows.py", "--write")
        self.git("add", "-A")
        self.git("commit", "-qm", "without the example row")
        self.git("branch", "-M", "main")
        scratch.clone(self.root, self.origin, "--bare")
        self.git("remote", "add", "origin", self.origin)
        self.env = _install(os.path.join(self.top, "bin"), {
            "origin": self.origin, "now": DAY1, "search": [{"items": []}], "repositories": {}, "runs": {}, "artifacts": {},
            "signed": {}, "prs": []})

    def git(self, *args: str, cwd: str | None = None) -> str:
        return subprocess.run(["git", "-C", cwd or self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def tool(self, name: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", name), *args, "--root", self.root],
                              capture_output=True, text=True, env=getattr(self, "env", None), cwd=self.root)

    @property
    def state(self) -> dict:
        return _load(self.env["GH_DOUBLE"])

    def change(self, **over: object) -> None:
        _save(self.env["GH_DOUBLE"], {**self.state, **over})

    def project(self, full: str = "Example/Demo", rid: str = "9001", *, path: str = CALLER, signer: str | None = SIGNER,
                size: int = 900, expired: bool = False, day: str = "2026-12-21", **run_over: object) -> None:
        """A public project with the topic, and one more completed run that left the suite's signed artifact."""
        s, slug = self.state, full.lower().replace("/", "--")
        if full not in s["repositories"]:
            s["repositories"][full] = {"full_name": full, "id": 100 + len(s["repositories"]), "private": False, "fork": False,
                                       "archived": False, "html_url": f"https://github.com/{full}", "default_branch": "main",
                                       "language": "TypeScript", "topics": ["x402-conformance"]}
            s["search"][0]["items"].append(s["repositories"][full])
        text = json.dumps(self.TA.run_doc(self.commit, **{"row": slug, **run_over}), sort_keys=True)
        self.a_run(s, full, rid, path, day)
        s["artifacts"][rid] = [{"id": int(rid), "name": "x402-conformance-run", "expired": expired, "size_in_bytes": size,
                                "text": text}]
        if signer:
            s["signed"][hashlib.sha256(text.encode()).hexdigest()] = {"workflow": signer, "commit": self.commit, "run": rid}
        _save(self.env["GH_DOUBLE"], s)

    @staticmethod
    def a_run(s: dict, full: str, rid: str, path: str, day: str) -> None:
        s["runs"].setdefault(full, []).append({
            "id": int(rid), "status": "completed", "conclusion": "success", "head_branch": "main", "event": "push",
            "path": path,
            "head_sha": "c" * 40, "updated_at": f"{day}T10:00:00Z", "head_repository": {"full_name": full}})

    def discover(self, day: str = "2026-12-22") -> str:
        p = self.tool("discover_rows.py", "--today", day)
        self.assertEqual((p.returncode, p.stderr), (0, ""), p.stdout)
        return p.stdout

    def merge(self, now: str) -> str:
        self.git("fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*")
        p = self.tool("auto_listing.py", "merge", "--now", now)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def files(self, pr: dict) -> list[str]:
        return self.git("diff", "--name-only", f"main...{pr['head']}", cwd=self.origin).splitlines()

    def land(self, pr: dict) -> None:
        """What GitHub does when the bot's merge is accepted, seen again by the next job's checkout."""
        self.git("fetch", "-q", "origin", pr["head"])
        self.git("checkout", "-q", "-B", "main", "main")
        self.git("merge", "-q", "--squash", "FETCH_HEAD")
        self.git("commit", "-qm", "landed")
        self.git("fetch", "-q", self.root, "+main:main", cwd=self.origin)
        self.change(prs=[{**p, "state": "MERGED"} if p["number"] == pr["number"] else p for p in self.state["prs"]])

class LiveReader(World):
    """XC-344: through the live reader, with a stand-in for gh; the tools, git and the files are real."""

    def test_a_verified_passing_run_becomes_a_proposal_that_passes_the_listing_check(self):
        self.project()
        self.assertEqual(self.discover(), "matrix-discover: checked 1 repositories\n")
        pr, = self.state["prs"]
        self.assertEqual((pr["title"], pr["labels"], pr["state"]), ("Matrix row: example--demo", ["matrix-row: auto"], "OPEN"))
        self.git("fetch", "-q", "origin", pr["head"])
        self.git("checkout", "-q", "--detach", "FETCH_HEAD")
        got = self.tool("auto_listing.py", "check", "--slug", "example--demo")
        self.assertEqual((got.returncode, got.stdout), (0, "auto_listing: eligible\n"))
        self.assertEqual(self.tool("matrix_rows.py", "--check").returncode, 0)
        self.assertEqual(self.tool("attestation.py", "check").returncode, 0)

    def test_an_unsigned_foreign_expired_or_oversized_artifact_gives_no_proposal(self):
        for i, over in enumerate(({"signer": None}, {"signer": "Example/P4/.github/workflows/own.yml"}, {"expired": True},
                                  {"size": D.MAX_ZIP + 1})):
            self.project(f"Example/P{i}", str(9001 + i), **over)
        self.assertEqual(self.discover(), "matrix-discover: checked 4 repositories\n")
        self.assertEqual(self.state["prs"], [])

    def test_a_project_that_cannot_be_read_stops_nobody_else(self):
        bad = {"Example/A-Refused": None, "Example/B-Nested": "[" * 200_000, "Example/C-Bomb": " " * (1 << 27)}
        for i, full in enumerate(bad):
            self.project(full, str(9001 + i))
        self.project("Example/Good", "9100")
        s = self.state
        for i, text in enumerate(bad.values()):
            s["artifacts"][str(9001 + i)][0]["text"] = text
        self.change(artifacts=s["artifacts"])
        self.assertEqual(self.discover(), "matrix-discover: checked 4 repositories\n")
        self.assertEqual([p["head"] for p in self.state["prs"]], ["matrix-discover/example--good"])

    def test_a_reader_that_returns_no_artifact_fails(self):
        self.project()
        real, D.signed_run = D.signed_run, lambda *a: None   # the reader as it stood until 2.0.0
        self.addCleanup(setattr, D, "signed_run", real)
        old = {k: os.environ.get(k) for k in ("PATH", "GH_DOUBLE")}
        def back() -> None:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
        self.addCleanup(back)
        os.environ.update({k: self.env[k] for k in old})
        blind = D.discover(self.root, D.facts_from_github(self.root), "2026-12-22")["prs"]
        D.signed_run = real
        seeing = D.discover(self.root, D.facts_from_github(self.root), "2026-12-22")["prs"]
        self.assertEqual((len(blind), len(seeing)), (0, 1))
        self.change(search=[None])   # and a GitHub that does not answer is never read as 'nobody has the topic'
        self.assertEqual(D.facts_from_github(self.root)["repos"], [])


class Proposals(World):
    """XC-344: who is named in a pull request, and what it holds."""

    def test_a_project_without_all_four_consents_is_never_named(self):
        four = {"listing": True, "data_license": True, "testnet_only": True, "badge": True}
        for i, k in enumerate(four):
            self.project(f"Example/No{i}", str(9001 + i), consent={**four, k: False})
        self.discover()
        self.assertEqual(self.state["prs"], [])
        self.assertEqual(self.git("branch", "--list", "matrix-discover/*", cwd=self.origin), "")

    def test_another_workflows_newer_run_does_not_hide_the_suites_run(self):
        self.project("Example/Demo")
        self.project("Example/Other", "9002", path=".github/workflows/checks.yml")   # a caller file with another name
        s = self.state
        for n, full in enumerate(("Example/Demo", "Example/Other")):
            self.a_run(s, full, str(9900 + n), ".github/workflows/unit-tests.yml", "2026-12-22")
        self.change(runs=s["runs"])
        self.discover()
        self.assertEqual([p["head"].split("/")[1] for p in self.state["prs"]], ["example--demo", "example--other"])
        rows = [json.loads(self.git("show", f"{p['head']}:matrix/rows/{p['head'].split('/')[1]}.json", cwd=self.origin))
                for p in self.state["prs"]]
        self.assertEqual([r["caller_workflow"] for r in rows], [CALLER, ".github/workflows/checks.yml"])

    def test_two_proposals_in_one_job_hold_only_their_own_files(self):
        self.project("Example/One", "9001")
        self.project("Example/Two", "9002")
        self.discover()
        for pr, mine, other in zip(self.state["prs"], ("one", "two"), ("two", "one"), strict=True):
            got = self.files(pr)
            self.assertIn(f"matrix/rows/example--{mine}.json", got)
            self.assertFalse([f for f in got if f"example--{other}" in f], got)
            self.assertNotIn(f"example--{other}", self.git("show", f"{pr['head']}:docs/MATRIX.md", cwd=self.origin))

    def test_a_search_cut_short_removes_nothing(self):
        self.project()
        self.discover()
        self.land(self.state["prs"][0])
        self.change(search=[None])
        self.discover()
        self.assertEqual(len(self.state["prs"]), 1)
        s = self.state   # the same empty search, and the repository itself says that the topic is gone: that is a removal
        s["repositories"]["Example/Demo"]["topics"] = []
        self.change(repositories=s["repositories"])
        self.discover()
        self.assertEqual([p["body"] for p in self.state["prs"][1:]], ["removed at the project's request"])

    def test_the_row_name_in_our_steps_is_the_one_the_bot_looks_for(self):
        want = D.derive_slug("Example", "Example-Pay")
        adopt = json.loads(Path(ROOT, "agent", "adopt.json").read_text(encoding="utf-8"))
        self.assertEqual(adopt["placeholders"]["ROW_SLUG"]["example"], want)
        page = Path(ROOT, "docs", "GET-LISTED.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^ +row: (\S+)$", page, re.M)), {want})
        self.assertIn("<owner>--<repo>", page)
        self.assertIn("<owner>--<repo>", adopt["placeholders"]["ROW_SLUG"]["description"])

if __name__ == "__main__":
    if "GH_DOUBLE" in os.environ:
        sys.exit(gh_double(sys.argv[1:]))
    unittest.main()
