"""The hygiene check's author rule and GitHub's synthetic pull-request merge commit.

A pull request is tested on refs/pull/N/merge: a merge commit GitHub makes, authored by whoever opened the pull request.
When a workflow opened it, that author is github-actions[bot], so every bot-opened row pull request failed the author
rule though every commit in it was the owner's. The rule may skip exactly that commit and nothing else: HEAD, with two
parents (the base and the pull request's head), the message 'Merge <head> into <base>' and GitHub as committer. A real
commit by any other author still fails, and the owner list is not widened.

    PYTHONPATH=src python3 -m unittest -v tests.test_vv_hygiene
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import scratch  # noqa: E402

import vv  # noqa: E402

OWNER = ("mgillr", "36207807+mgillr@users.noreply.github.com")
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
GITHUB = ("GitHub", "github@example.invalid")   # GitHub commits as committer name GitHub; the check reads the name only


def git(repo: str, *args: str, author: tuple[str, str] = OWNER, committer: tuple[str, str] | None = None) -> str:
    c = committer or author
    env = {**os.environ, "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1],
           "GIT_COMMITTER_NAME": c[0], "GIT_COMMITTER_EMAIL": c[1], "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: str, name: str, author: tuple[str, str] = OWNER) -> str:
    with open(os.path.join(repo, name), "w") as f:
        f.write(name + "\n")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"add {name}", author=author)
    return git(repo, "rev-parse", "HEAD")


class HygieneAuthors(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        scratch.init(self.repo, "-b", "main")
        self.base = commit(self.repo, "base.txt")
        git(self.repo, "checkout", "-q", "-b", "row")
        self.head = commit(self.repo, "row.txt")
        git(self.repo, "checkout", "-q", "main")
        self.base = commit(self.repo, "main2.txt")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def merge(self, message: str, author: tuple[str, str], committer: tuple[str, str]) -> None:
        git(self.repo, "merge", "-q", "--no-ff", "--no-edit", "-m", message, self.head, author=author, committer=committer)

    def authors_hits(self) -> list[dict]:
        with mock.patch.object(vv, "ROOT", self.repo):
            return [h for h in vv.hygiene() if "authors other than the owner" in h["kind"]]

    def test_synthetic_pull_request_merge_is_skipped(self) -> None:
        # exactly GitHub's test merge: HEAD, two parents, 'Merge <head> into <base>', committed by GitHub
        self.merge(f"Merge {self.head} into {self.base}", BOT, GITHUB)
        self.assertEqual(self.authors_hits(), [])

    def test_bot_merge_with_another_message_still_fails(self) -> None:
        self.merge(f"Merge branch 'row' into main ({self.head})", BOT, GITHUB)
        self.assertEqual(len(self.authors_hits()), 1)

    def test_bot_merge_not_committed_by_github_still_fails(self) -> None:
        self.merge(f"Merge {self.head} into {self.base}", BOT, BOT)
        self.assertEqual(len(self.authors_hits()), 1)

    def test_synthetic_merge_below_head_is_not_skipped(self) -> None:
        # only HEAD can be GitHub's test merge; the same commit further down the history is a real merge
        self.merge(f"Merge {self.head} into {self.base}", BOT, GITHUB)
        commit(self.repo, "later.txt")
        self.assertEqual(len(self.authors_hits()), 1)

    def test_bot_commit_inside_the_pull_request_still_fails(self) -> None:
        git(self.repo, "checkout", "-q", "row")
        self.head = commit(self.repo, "bot.txt", author=BOT)
        git(self.repo, "checkout", "-q", "main")
        self.merge(f"Merge {self.head} into {self.base}", BOT, GITHUB)
        hits = self.authors_hits()
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("github-actions[bot]", hits[0]["kind"])

    def test_owner_list_not_widened(self) -> None:
        commit(self.repo, "x.txt", author=BOT)
        self.assertEqual(len(self.authors_hits()), 1)


class HygieneOneCommit(unittest.TestCase):
    """The owner's ruling of 18 Dec 2026: ONE commit (77c63488, the squash merge of #330) is exempt from the author rule,
    by its full sha and its author together. Any other bot-authored commit still fails, and so does that sha with any
    other author."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        scratch.init(self.repo, "-b", "main")
        commit(self.repo, "base.txt")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def authors_hits(self, exempt: tuple[str, str] | None = None) -> list[dict]:
        with mock.patch.object(vv, "ROOT", self.repo), \
                mock.patch.object(vv, "HYGIENE_ONE_COMMIT", exempt or vv.HYGIENE_ONE_COMMIT):
            return [h for h in vv.hygiene() if "authors other than the owner" in h["kind"]]

    def test_the_named_commit_is_the_one_the_owner_ruled(self) -> None:
        self.assertEqual(vv.HYGIENE_ONE_COMMIT, ("77c63488f76bb142bc400a175fc5987581efc491", "github-actions[bot]"))

    def test_any_other_bot_commit_still_fails(self) -> None:
        commit(self.repo, "bot.txt", author=BOT)   # a second bot commit: not the named sha
        hits = self.authors_hits()
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("github-actions[bot]", hits[0]["kind"])

    def test_the_exemption_matches_exactly_its_sha_and_author(self) -> None:
        sha = commit(self.repo, "bot.txt", author=BOT)
        self.assertEqual(self.authors_hits((sha, BOT[0])), [])                       # that sha, that author: skipped
        self.assertEqual(len(self.authors_hits((sha, "someone-else"))), 1)           # that sha, another author: fails
        self.assertEqual(len(self.authors_hits(("0" * 40, BOT[0]))), 1)              # that author, another sha: fails

    def test_an_owner_commit_with_the_named_sha_shape_changes_nothing(self) -> None:
        sha = commit(self.repo, "owner.txt")
        self.assertEqual(self.authors_hits((sha, BOT[0])), [])   # the owner's own commit was never a hit
        commit(self.repo, "bot.txt", author=BOT)
        self.assertEqual(len(self.authors_hits((sha, BOT[0]))), 1)


if __name__ == "__main__":
    unittest.main()
