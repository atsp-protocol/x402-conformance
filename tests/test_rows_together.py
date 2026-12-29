"""XC-435: two rows that land one after the other leave no generated file wrong, and a labelled row is not stuck because main
moved. Real git repositories in a temporary folder and the real table writer (tests/test_keep_rows.py makes them); a stand-in
for gh and for the eligibility of a made-up row. No request leaves this machine."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for part in ("tests", "tools"):
    sys.path.insert(0, str(ROOT / part))
from tests import scratch  # noqa: E402

import auto_listing as AL  # noqa: E402
import test_keep_rows as TK  # noqa: E402

PR, BR = 900, "matrix-row/issue-5"


class Repo(TK.Keep):
    """The repository of test_keep_rows, with a row as the label step leaves it: every generated file is committed."""

    checks = staticmethod(AL.ci_checks)

    def waits(self, row: str) -> str:
        self.git(self.main, "checkout", "-q", "-b", BR)
        self.row(row)
        (self.main / "matrix/attestations" / row).write_text("{}\n", encoding="utf-8")
        self.write_tables()
        return self.saves("a row")

    def saves(self, what: str, *how: str) -> str:
        """Commits everything on the row's branch and pushes it; back on main afterwards. Its head."""
        self.git(self.main, "add", "-A")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", what, *how)
        self.git(self.main, "push", "-q", "origin", BR)
        head = self.git(self.main, "rev-parse", "HEAD")
        self.git(self.main, "checkout", "-q", "main")
        return head

    def words(self, text: str = "A sentence that landed on main.") -> None:
        with (self.main / "README.md").open("a", encoding="utf-8") as f:
            f.write(f"\n{text}\n")
        self.commit("words")
        self.git(self.main, "push", "-q", "origin", "main")

    def lists(self, row: str, labelled: str, moved: bool = False, **over: Any) -> tuple[str, list[tuple[str, ...]]]:
        """One hourly run on this repository: what it says, and what it asked gh to merge."""
        self.git(self.main, "fetch", "-q", "origin")
        head = self.head(BR)
        files = self.git(self.main, "diff", "--name-only", f"main...{head}").split("\n")
        pr = {"number": PR, "author": AL.BOT, "head_repository": "o/r", "base_repository": "o/r", "head_sha": head,
              "files": files, "labels": [AL.AUTO], "labelled_at": "2026-12-20T00:00:00Z", "labelled_by": AL.BOT,
              "labelled_sha": labelled, **over}
        asked: list[tuple[str, ...]] = []

        def gh(args: list[str], root: str) -> tuple[int, str]:
            asked.append(tuple(args))
            return 0, ""
        if moved:   # main moves between the look and the merge: this checkout is one commit behind
            self.words("later")
            self.git(self.main, "reset", "-q", "--hard", "HEAD~1")
        said, checks = io.StringIO(), self.checks

        def unsigned(tree: str) -> list[str]:   # the made-up row has no signed run: that one check is test_auto_listing's
            return [b for b in checks(tree) if not b.startswith("tools/attestation.py")]
        with mock.patch.object(AL, "live_facts", return_value={"pulls": [pr], "now": "2026-12-22T00:00:00Z"}), \
                mock.patch.object(AL, "gh", gh), mock.patch.object(AL, "eligibility", return_value=[]), \
                mock.patch.object(AL, "reverify", return_value=True), mock.patch.object(AL, "ci_checks", unsigned), \
                contextlib.redirect_stdout(said):
            AL.cmd_merge([], str(self.main))
        return said.getvalue(), [a for a in asked if a[:2] == ("pr", "merge")]


# the tests of test_keep_rows stay there: only its repository is wanted here
for name in [n for n in dir(TK.Keep) if n.startswith("test_")]:
    setattr(Repo, name, None)


class Kept(Repo):
    def current(self) -> int:
        out = self.d / "out"
        scratch.clone(self.origin, out, "-b", BR)
        return subprocess.run([sys.executable, "tools/matrix_rows.py", "--check"], cwd=out, capture_output=True).returncode

    def test_a_conflict_in_the_pages_or_the_adoption_page_is_solved_like_one_in_the_tables(self) -> None:
        a, b = self.names[1], self.names[3]   # both ran on one day: they meet in the matrix's own pages as well
        was = self.waits(a)
        self.lands(b)
        merged = subprocess.run(["git", "-C", str(self.main), "merge-tree", "--write-tree", "--name-only", "main", was],
                                capture_output=True, text=True)
        self.assertEqual(merged.returncode, 1)
        self.assertRegex(merged.stdout, r"(?m)^docs/ADOPTION\.md$")
        self.assertRegex(merged.stdout, r"(?m)^docs/site/matrix/\S+$")
        self.assertIn("brought up to date with main", self.went(BR))
        self.assertEqual(self.current(), 0)
        for n in (a, b):
            self.assertEqual((self.d / "out/matrix/rows" / n).read_bytes(), self.kept[n])

    def test_a_conflict_in_a_file_no_tool_writes_is_left_alone(self) -> None:
        self.waits(self.names[0])
        self.git(self.main, "checkout", "-q", BR)
        (self.main / "matrix/other.txt").write_text("theirs\n", encoding="utf-8")
        was = self.saves("beside")
        (self.main / "matrix/other.txt").write_text("ours\n", encoding="utf-8")
        self.lands(self.names[1])
        self.assertIn("left alone, a person has to look: conflict in `matrix/other.txt`", self.went(BR))
        self.assertEqual(self.head(BR), was)

    def test_a_clean_but_stale_branch_is_brought_up_to_date(self) -> None:
        was = self.waits(self.names[0])
        self.lands(self.names[2])
        real = TK.K.git

        def clean(where: Path, *a: str, check: bool = True) -> Any:
            """The merge as it goes when the two rows stand far apart: no conflict, main's side of what both changed."""
            how = (*a[:4], "merge", "-X", "theirs", *a[5:]) if "merge" in a else a
            return real(where, *how, check=check)
        with mock.patch.object(TK.K, "git", clean):
            self.assertIn("brought up to date with main", self.went(BR))
        self.assertNotEqual(self.head(BR), was)
        self.assertEqual(self.current(), 0)

    def test_a_clean_and_current_branch_keeps_its_head_after_every_landing(self) -> None:
        was = self.waits(self.names[0])
        for n in range(3):
            self.words(f"sentence {n}")
            self.assertEqual(self.went(BR), "No open row had a conflict with main. No branch was changed.")
        self.assertEqual(self.head(BR), was)


class Merged(Repo):
    def test_a_sentence_on_main_does_not_hold_a_row_that_waits(self) -> None:
        was = self.waits(self.names[0])
        self.words()
        said, merged = self.lists(self.names[0], was)
        self.assertEqual(merged, [("pr", "merge", str(PR), "--squash", "--match-head-commit", was)], said)

    def test_right_alone_and_wrong_with_main_is_refused(self) -> None:
        was = self.waits(self.names[0])
        self.lands(self.names[1])
        said, merged = self.lists(self.names[0], was)
        self.assertEqual(merged, [])
        self.assertIn("it conflicts with main", said)
        # and without a conflict: main's count of rows is one the merged files don't have
        real = subprocess.run

        def clean(cmd: Any, *a: Any, **k: Any) -> Any:
            if isinstance(cmd, list) and "merge-tree" in cmd:
                at = cmd.index("--write-tree")
                cmd = [*cmd[:at + 1], "-X", "theirs", *cmd[at + 1:]]
            return real(cmd, *a, **k)
        with mock.patch.object(AL.subprocess, "run", clean):
            said, merged = self.lists(self.names[0], was)
        self.assertEqual(merged, [])
        self.assertIn("tools/matrix_rows.py --check fails at the head, merged with main", said)

    def test_a_row_brought_up_to_date_keeps_its_24_hours(self) -> None:
        was = self.waits(self.names[0])
        self.lands(self.names[1])
        self.went(BR)
        self.words()                 # main goes on
        self.lands(self.names[2])
        self.went(BR)                # and once more
        now = self.head(BR)
        self.assertNotEqual(now, was)
        said, merged = self.lists(self.names[0], was)
        self.assertEqual(merged, [("pr", "merge", str(PR), "--squash", "--match-head-commit", now)], said)
        said, merged = self.lists(self.names[0], was, labelled_at="2026-12-21T12:00:00Z")
        self.assertEqual(merged, [])
        self.assertIn("the label is younger than 24 hours", said)

    def test_a_head_that_somebody_else_changed_is_refused_as_before(self) -> None:
        row = self.names[0]
        other = json.loads(self.kept[row])
        other["project"] = "somebody else"

        def evil_merge(change: Any) -> None:
            self.git(self.main, "checkout", "-q", BR)
            self.git(self.main, "merge", "-q", "--no-commit", "--no-ff", "main")
            change()
            self.saves("Bring the row up to date with main: the generated tables are written anew")

        def plain(change: Any) -> None:
            self.git(self.main, "checkout", "-q", BR)
            change()
            self.saves("a commit")

        def the_row() -> None:
            (self.main / "matrix/rows" / row).write_text(json.dumps(other, indent=1), encoding="utf-8")
            self.write_tables()

        def the_run() -> None:
            (self.main / "matrix/attestations" / row).write_text('{"x": 1}\n', encoding="utf-8")

        def a_file_of_its_own() -> None:
            (self.main / "tools/more.py").write_text("print()\n", encoding="utf-8")

        def words_in(path: str) -> Any:
            def change() -> None:
                with (self.main / path).open("a", encoding="utf-8") as f:
                    f.write("\nBuy this.\n")
            return change

        def nothing() -> None:
            pass

        def a_link(path: str) -> Any:
            def change() -> None:   # to a copy outside the repository, right to the last byte
                copy = self.d / f"copy-{Path(path).name}"
                copy.write_bytes((self.main / path).read_bytes())
                (self.main / path).unlink()
                (self.main / path).symlink_to(copy)
            return change

        def executable() -> None:
            (self.main / "README.md").chmod(0o755)
        late, wrong = "the head changed after it was labelled", "differs from the base outside its generated block"
        cases = {"its row changed in a commit": (plain, the_row, late), "a commit that changes nothing": (plain, nothing, late),
                 "its row changed inside a merge": (evil_merge, the_row, late),
                 "its run changed inside a merge": (evil_merge, the_run, late),
                 "a file of its own inside a merge": (evil_merge, a_file_of_its_own, "path(s) outside the row's files"),
                 **{f"words in {p} inside a merge": (evil_merge, words_in(p), wrong)
                    for p in ("README.md", "docs/MATRIX.md", "docs/ADOPTION.md")},
                 **{f"{p} made a link inside a merge": (evil_merge, a_link(p), f"something else than a plain file of {p}")
                    for p in ("docs/MATRIX.md", "docs/site/matrix/index.html", f"docs/site/badge/{row[:-5]}.svg")},
                 "a page made executable": (evil_merge, executable, "something else than a plain file of README.md")}
        was = self.waits(row)
        self.words()
        for name, (how, change, why) in cases.items():
            with self.subTest(name):
                self.git(self.main, "push", "-q", "-f", "origin", f"{was}:refs/heads/{BR}")
                self.git(self.main, "branch", "-q", "-f", BR, was)
                how(change)
                said, merged = self.lists(row, was)
                self.assertEqual(merged, [], name)
                self.assertIn(why, said)
        # a merge of a commit that is not main's
        self.git(self.main, "push", "-q", "-f", "origin", f"{was}:refs/heads/{BR}")
        self.git(self.main, "branch", "-q", "-f", BR, was)
        self.git(self.main, "checkout", "-q", "-b", "side", "main")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "not on main")
        self.git(self.main, "checkout", "-q", BR)
        self.git(self.main, "merge", "-q", "--no-edit", "--no-ff", "side")
        self.saves("on top", "--amend")
        said, merged = self.lists(row, was)
        self.assertEqual(merged, [])
        self.assertIn(late, said)

    def test_what_was_tried_is_what_is_merged(self) -> None:
        was = self.waits(self.names[0])
        said, merged = self.lists(self.names[0], was, moved=True)
        self.assertEqual(merged, [])
        self.assertIn("main moved while it was checked", said)

    def test_two_rows_are_never_one_pull_request(self) -> None:
        self.waits(self.names[0])
        self.git(self.main, "checkout", "-q", BR)
        self.row(self.names[1])
        self.write_tables()
        now = self.saves("a second row")
        said, merged = self.lists(self.names[0], now)
        self.assertEqual(merged, [])
        self.assertIn("it does not change exactly one row file", said)


if __name__ == "__main__":
    unittest.main()
