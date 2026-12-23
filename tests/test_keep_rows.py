"""XC-427: open rows stay mergeable, and a row check that breaks off is said in its issue. Real git repositories in a temporary
folder and the real table writer; a stand-in for gh. No request leaves this machine."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import keep_rows as K  # noqa: E402
from owner_add import row_sha256  # noqa: E402

FLOW = (ROOT / ".github/workflows/matrix-row-keep.yml").read_text(encoding="utf-8")
RUN = {"run": "123", "title": "Matrix row: a project",
       "url": "https://github.com/atsp-protocol/x402-conformance/actions/runs/123"}


def made_up(slug: str) -> dict[str, Any]:
    """A row that a run by arrangement put into the tables."""
    consent: dict[str, Any] = dict.fromkeys(("listing", "data_license", "testnet_only", "badge", "unpaid_live"), True)
    return {"schema": "x402-conformance.matrix-row/1", "slug": slug, "project": slug, "type": "merchant-paid-api",
            "repo": f"https://github.com/example/{slug}", "languages": [], "chains": [], "networks": ["eip155:84532"],
            "environments": ["testnet"], "version": "1.0.0", "tier": "maintainer-live",
            "consent": {**consent, "basis": "written agreement, 2026-12-15"},
            "program_start": "2026-12-15", "program_end": "2027-06-15"}


class FakeGh:
    """The answers of gh this tool asks for; everything it is asked to do is kept."""

    def __init__(self, **answers: Any) -> None:
        self.answers, self.done = answers, []

    def __call__(self, *a: str) -> str:
        self.done.append(a)
        if a[:2] == ("issue", "view") and a[-1] == "state":
            return json.dumps({"state": self.answers["states"].get(a[2], "OPEN")})
        if a[:2] == ("issue", "comment"):
            self.answers["comments"].append({"body": a[a.index("--body") + 1]})
            return ""
        names = {("pr", "list"): "prs", ("issue", "view"): "comments", ("run", "view"): "jobs", ("issue", "list"): "issues"}
        got = self.answers[names[a[:2]]]
        if isinstance(got, Exception):
            raise got
        return json.dumps({names[a[:2]]: got} if a[1] == "view" else got)


class Keep(unittest.TestCase):
    def git(self, where: Path, *a: str) -> str:
        env = {"PATH": os.environ["PATH"], "HOME": str(self.d), "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "-C", str(where), "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                               "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                              check=True, capture_output=True, text=True, env=env).stdout.strip()

    def write_tables(self) -> None:
        p = subprocess.run([sys.executable, "tools/matrix_rows.py", "--write"], cwd=self.main, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def commit(self, what: str) -> None:
        if (self.main / "matrix/rows").is_dir():
            self.write_tables()
        self.git(self.main, "add", "-A")
        self.git(self.main, "commit", "-q", "-m", what)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.main, self.origin = self.d / "main", self.d / "origin.git"
        skip = shutil.ignore_patterns("__pycache__", "spec-snapshots")
        for part in ("matrix", "docs", "tools", "src", "evidence/impl-matrix"):
            shutil.copytree(ROOT / part, self.main / part, ignore=skip)
        shutil.copy(ROOT / "README.md", self.main)
        # Rows made up here, so that no project's coming or going changes a test. The two tables go by name: one, two and three
        # are neighbours there. The matrix's own pages go by the day of the run: a row that is listed already stands between
        # them. The fourth ran on two's day, with none between, so it conflicts with two in those pages as well.
        days = {"aaa-between-1": 2, "aaa-between-2": 4, "zzz-1-one": 1, "zzz-2-two": 3, "zzz-3-three": 5, "zzz-4-four": 3}
        self.kept = {}
        for slug, day in days.items():   # each with the run that lists it, bound to the row's bytes
            row = made_up(slug)
            f = self.main / "evidence/owner-add" / slug / "evidence.json"
            f.parent.mkdir(parents=True)
            f.write_text(json.dumps({"slug": slug, "row_sha256": row_sha256(row), "passed": True,
                                     "checks": [{"id": "P1", "pass": True}], "ran_on": f"2020-01-0{day}",
                                     "suite": {"version": "2.0.0"}}), encoding="utf-8")
            self.kept[f"{slug}.json"] = json.dumps(row, indent=1).encode()
        for name in list(self.kept)[:2]:
            (self.main / "matrix/rows" / name).write_bytes(self.kept.pop(name))
        self.names = list(self.kept)
        self.git(self.d, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(self.main, "init", "-q", "-b", "main")
        self.git(self.main, "remote", "add", "origin", str(self.origin))
        self.commit("start")

    def row(self, name: str) -> None:
        (self.main / "matrix/rows" / name).write_bytes(self.kept[name])

    def branch(self, number: int, *files: tuple[str, str], row: str | None = None, name: str | None = None) -> str:
        """An open row branch off today's main; back on main afterwards. Its head."""
        name = name or f"matrix-row/issue-{number}"
        self.git(self.main, "checkout", "-q", "-b", name)
        for path, text in files:
            (self.main / path).write_text(text, encoding="utf-8")
        if row:   # as matrix-row.yml commits it
            self.row(row)
            self.write_tables()
            self.git(self.main, "add", "matrix", "docs/MATRIX.md", "docs/site/badge", "docs/site/matrix", "README.md")
            self.git(self.main, "commit", "-q", "-m", "a row")
            self.git(self.main, "checkout", "-q", "-f", "HEAD")
        else:
            self.git(self.main, "add", "-A")
            self.git(self.main, "commit", "-q", "-m", "a row")
        self.git(self.main, "push", "-q", "origin", name)
        head = self.git(self.main, "rev-parse", "HEAD")
        self.git(self.main, "checkout", "-q", "main")
        return head

    def lands(self, row: str) -> str:
        self.row(row)
        self.commit("another row lands")
        self.git(self.main, "push", "-q", "origin", "main")
        return self.git(self.main, "rev-parse", "HEAD")

    def head(self, name: str) -> str:
        return self.git(self.origin, "rev-parse", f"refs/heads/{name}")

    def went(self, *branches: str, states: dict[str, str] | None = None, cross: bool = False) -> str:
        prs = [{"number": 900 + i, "headRefName": b, "isCrossRepository": cross} for i, b in enumerate(branches)]
        return "\n".join(K.keep(FakeGh(prs=prs, states=states or {}), self.main))

    def test_a_conflict_in_the_tables_alone_is_solved_and_the_row_stays_as_it_was(self) -> None:
        was = self.branch(5, row=self.names[0])
        with (self.main / "README.md").open("a", encoding="utf-8") as f:   # main's own words change meanwhile, too
            f.write("\nA sentence that landed on main.\n")
        now = self.lands(self.names[1])
        self.went("matrix-row/issue-5")
        head = self.head("matrix-row/issue-5")
        # one commit, on top of both
        self.assertEqual(self.git(self.origin, "rev-list", "--parents", "-n", "1", head).split(), [head, was, now])
        out = self.d / "out"
        self.git(self.d, "clone", "-q", "-b", "matrix-row/issue-5", str(self.origin), str(out))
        self.assertEqual((out / "matrix/rows" / self.names[0]).read_bytes(), self.kept[self.names[0]])
        self.assertEqual((out / "matrix/rows" / self.names[1]).read_bytes(), self.kept[self.names[1]])
        self.assertIn("A sentence that landed on main.", (out / "README.md").read_text(encoding="utf-8"))
        check = subprocess.run([sys.executable, "tools/matrix_rows.py", "--check"], cwd=out, capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        # it can be merged now, and that changes nothing more
        after = self.git(self.origin, "merge-tree", "--write-tree", "main", head)
        self.assertEqual(after, self.git(self.origin, "rev-parse", f"{head}^{{tree}}"))

    def test_a_branch_without_a_conflict_gets_no_commit_and_keeps_its_clock(self) -> None:
        was = self.branch(6, ("matrix/note.txt", "beside the tables\n"))
        self.lands(self.names[1])
        self.assertEqual(self.went("matrix-row/issue-6"), "No open row had a conflict with main. No branch was changed.")
        self.assertEqual(self.head("matrix-row/issue-6"), was)

    def test_a_conflict_in_another_file_is_left_alone_and_named(self) -> None:
        was = [self.branch(7, ("matrix/other.txt", "theirs\n"), row=self.names[0]), self.branch(8, row=self.names[3])]
        (self.main / "matrix/other.txt").write_text("ours\n", encoding="utf-8")
        self.lands(self.names[1])
        other, pages = self.went("matrix-row/issue-7", "matrix-row/issue-8").splitlines()
        self.assertIn("left alone, a person has to look: conflict in `matrix/other.txt`", other)
        self.assertRegex(pages, r"left alone, a person has to look: conflict in `docs/site/matrix/\S+`")
        self.assertIn("run `python3 tools/matrix_rows.py --write`", pages)
        self.assertEqual([self.head("matrix-row/issue-7"), self.head("matrix-row/issue-8")], was)

    def test_nothing_is_pushed_with_force(self) -> None:
        self.branch(5, row=self.names[0])
        self.lands(self.names[1])
        real, moved = K.git, []

        def raced(where: Path, *a: str, check: bool = True) -> Any:
            if a[0] == "push":   # the project corrects its form at this very moment
                self.assertNotRegex(" ".join(a), r"force|(^| )-f|\+")
                self.git(self.main, "checkout", "-q", "matrix-row/issue-5")
                self.git(self.main, "commit", "-q", "--allow-empty", "-m", "the project's own correction")
                self.git(self.main, "push", "-q", "origin", "matrix-row/issue-5")
                moved.append(self.git(self.main, "rev-parse", "HEAD"))
                self.git(self.main, "checkout", "-q", "main")
            return real(where, *a, check=check)
        with mock.patch.object(K, "git", raced):
            said = self.went("matrix-row/issue-5")
        self.assertIn("not changed: the branch moved meanwhile", said)
        self.assertEqual([self.head("matrix-row/issue-5")], moved)

    def test_another_branch_and_a_closed_issue_are_not_touched(self) -> None:
        names = ["matrix-row/issue-5x", "other/issue-5", "matrix-row/issue-8"]
        was = [self.branch(0, row=self.names[0], name=n) for n in names]
        self.lands(self.names[1])
        said = self.went(*names, states={"8": "CLOSED"})
        self.assertIn("No branch was changed", said)
        self.assertIn("No branch was changed", self.went("matrix-row/issue-8", cross=True))   # the same name in a fork
        self.assertEqual([self.head(n) for n in names], was)

    def test_the_summary_names_each_changed_branch_and_says_that_no_check_has_started(self) -> None:
        self.branch(5, row=self.names[0])
        self.branch(6, row=self.names[2])
        self.lands(self.names[1])
        said = self.went("matrix-row/issue-5", "matrix-row/issue-6").splitlines()
        self.assertEqual([s.split(":")[0] for s in said], ["- `matrix-row/issue-5`, #900", "- `matrix-row/issue-6`, #901"])
        for line in said:
            self.assertIn("Its checks have not started: a maintainer starts them by closing and reopening the pull request",
                          line)


class Word(unittest.TestCase):
    def gh(self, *failed: str, titles: tuple[str, ...] = (RUN["title"],), jobs: Any = None) -> FakeGh:
        steps = [{"name": n, "conclusion": "failure"} for n in failed] + [{"name": "Set up job", "conclusion": "success"}]
        return FakeGh(jobs=jobs if jobs is not None else [{"steps": steps}], comments=[],
                      issues=[{"number": 40 + i, "title": t} for i, t in enumerate(titles)])

    def written(self, g: FakeGh) -> list[str]:
        return [c["body"] for c in g.answers["comments"]]

    def test_a_failed_run_is_said_once_in_its_issue(self) -> None:
        g = self.gh("Check the issue", titles=("another", RUN["title"]))
        for _ in range(2):
            K.say(g, **RUN)
        self.assertEqual(len(self.written(g)), 1)
        self.assertIn(("issue", "comment", "41"), [a[:3] for a in g.done])
        K.say(g, "124", RUN["title"], RUN["url"].replace("123", "124"))   # another run is another line
        self.assertEqual(len(self.written(g)), 2)

    def test_the_line_promises_no_listing_and_repeats_nothing_of_the_issue(self) -> None:
        title = "`$(id)` [click](https://evil.example) @everyone"
        g = self.gh("Check the issue", titles=(title,))
        said = K.say(g, "123", title, RUN["url"])
        line = self.written(g)[0]
        self.assertIn("The fault is on our side, not in your form, and a maintainer looks at it.", line)
        self.assertNotRegex(line, "(?i)will be listed|your row is valid|soon|within")
        for word in ("$(id)", "evil.example", "@everyone"):
            self.assertNotIn(word, line + "".join(said))

    def test_none_or_several_issues_of_that_title_get_no_line_and_the_summary_says_so(self) -> None:
        for titles, word in (((), "no open issues"), (("another",), "no open issues"), ((RUN["title"],) * 2, "2 open issues")):
            g = self.gh("Check the issue", titles=titles)
            self.assertIn(word, K.say(g, **RUN)[0])
            self.assertEqual(self.written(g), [])

    def test_a_form_that_needs_changes_gets_no_second_comment(self) -> None:
        g = self.gh("Needs changes")
        self.assertIn("the run said so in the issue", K.say(g, **RUN)[0])
        self.assertEqual(self.written(g), [])
        for other in (self.gh("Needs changes", "Set up job"), self.gh(), self.gh(jobs=[{}]),
                      self.gh(jobs=subprocess.CalledProcessError(1, "gh"))):
            K.say(other, **RUN)
            self.assertEqual(len(self.written(other)), 1)


class Workflow(unittest.TestCase):
    def test_its_rights_triggers_and_commands_are_these_and_no_others(self) -> None:
        on = FLOW[FLOW.index("\non:\n"):FLOW.index("\npermissions: {}\n")]
        self.assertEqual(" ".join(on.split()), 'on: push: branches: [main] paths: ["matrix/**", "README.md", "docs/MATRIX.md"] '
                         "workflow_run: workflows: [matrix-row] types: [completed]")
        rights = [" ".join(b.split()) for b in re.findall(r"\n    permissions:\n((?:      \S.*\n)+)", FLOW)]
        self.assertEqual(rights, ["contents: write issues: read pull-requests: read",
                                  "actions: read contents: read issues: write"])
        self.assertEqual(re.findall(r"run: (.*)", FLOW), ["python3 tools/keep_rows.py keep", "python3 tools/keep_rows.py say"])
        for line in FLOW.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)
        tool = (ROOT / "tools/keep_rows.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'ask\("(\w+)", "(\w+)"', tool)),
                         {("pr", "list"), ("issue", "view"), ("run", "view"), ("issue", "list"), ("issue", "comment")})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(K.main(["merge"]), 2)

    def test_matrix_row_yml_is_not_changed(self) -> None:
        contract = json.loads((ROOT / "proofline.json").read_text(encoding="utf-8"))
        held = next(c for t in contract["tasks"] for c in t["criteria"] if c["id"] == "XC-168-AC16")
        p = subprocess.run(["bash", "-c", held["verifier"]["cmd"]], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": "src"})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("keep_rows", (ROOT / ".github/workflows/matrix-row.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
