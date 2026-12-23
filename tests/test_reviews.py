"""XC-390: reviews of a check from outside the project. Every review here is made up, in a tree of its own."""
from __future__ import annotations

import json
import re
import shutil
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import reviews as R  # noqa: E402

GOOD: dict[str, Any] = {
    "check": "R3", "login": "An-Outsider", "name": "An Outsider", "profile": "https://example.org/me", "affiliation": "none",
    "commit": "ab" * 20, "date": "2027-01-02", "verdict": "agrees", "pull_request": 41}
CHECKS = R.catalogue(ROOT)


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for rel in ("GOVERNANCE.md", R.FRONT, R.REGISTER):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.root / rel)
        (self.root / "reviews").mkdir()

    def brought(self, *numbers: int, login: str = "An-Outsider") -> dict[str, Any]:
        """What GitHub would say: these pull requests were opened by `login` and brought every review file as it is now."""
        came = {f"reviews/{p.parent.name}/{p.name}": R.blob(p) for p in R.files(self.root)}
        return {str(n): {"login": login, "files": came} for n in numbers}

    def pulls(self, known: dict[str, Any]) -> None:
        (self.root / R.PULLS).write_text(json.dumps(known), encoding="utf-8")

    def put(self, at: str = "", **changed: Any) -> None:
        r = {k: v for k, v in {**GOOD, **changed}.items() if v is not None}
        file = self.root / "reviews" / (at or f"{r['check']}/{r['login']}.json")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(r), encoding="utf-8")
        self.pulls(self.brought(41))

    def run_tool(self, *args: str) -> tuple[int, str]:
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            rc = R.main([*args, "--root", str(self.root)])
        return rc, out.getvalue()

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def refused(self, why: str, at: str = "", **changed: Any) -> None:
        shutil.rmtree(self.root / "reviews")
        (self.root / "reviews").mkdir()
        self.put(at, **changed)
        rc, said = self.run_tool("--check")
        self.assertEqual(rc, 1, said)
        self.assertEqual(len(said.strip().splitlines()), 1, f"one reason, its own: {said}")
        self.assertIn(why, said)
        self.assertEqual(self.run_tool("--docs")[0], 1, "no page is written from it")


class Reviews(Tree):
    def test_a_well_formed_review_is_counted(self) -> None:
        self.put()
        self.assertEqual(self.run_tool("--check"), (0, f"reviews: 1 review(s); 1 of {len(CHECKS)} checks have one\n"))
        self.put(check="R4", verdict="agrees-not-class", reason="it is hardening")
        self.assertEqual(self.run_tool("--docs")[0], 0)
        self.assertEqual(self.run_tool("--docs", "--check")[0], 0)
        self.assertIn("| R3 | 1 | [An-Outsider](https://github.com/An-Outsider): agrees with the reading", self.read(R.PAGE))
        self.assertEqual(json.loads(self.read(R.DATA))["by_check"]["R4"], {"reviews": 1, "verdicts": {"agrees-not-class": 1}})

    def test_a_review_of_an_unknown_check_is_refused(self) -> None:
        self.refused("there is no check Z9", check="Z9")
        self.refused("its folder is not its check", at="R4/An-Outsider.json")
        self.refused("its name is not the reviewer's login", at="R3/somebody.json")

    def test_a_review_by_a_maintainer_is_refused(self) -> None:
        self.assertIn("mgillr", R.maintainers(ROOT))
        self.put(login="MGillr")
        self.pulls(self.brought(41, login="MGillr"))
        rc, said = self.run_tool("--check")
        self.assertEqual(rc, 1)
        self.assertIn("MGillr is a maintainer of this project", said)
        (self.root / "GOVERNANCE.md").write_text("## Maintainers\nI do.\n\n## Decisions\n", encoding="utf-8")
        with self.assertRaises(SystemExit):   # with no name to hold a review against, nothing passes
            self.run_tool("--check")

    def test_a_verdict_outside_the_three_is_refused(self) -> None:
        self.refused("the verdict is one of agrees, disagrees, agrees-not-class", verdict="certified")

    def test_a_disagreement_without_a_reason_is_refused(self) -> None:
        self.refused("a review that disagrees says why", verdict="disagrees")

    def test_a_review_whose_pull_request_another_account_opened_is_refused(self) -> None:
        self.put()
        self.pulls(self.brought(41, login="somebody"))
        rc, said = self.run_tool("--check")
        self.assertEqual(rc, 1)
        self.assertIn("pull request 41 was opened by somebody, not by An-Outsider", said)
        self.pulls(self.brought(41, login="an-outsider"))   # GitHub's own spelling: one person is one name
        self.assertIn("opened by an-outsider, not by An-Outsider", self.run_tool("--check")[1])
        self.pulls({})
        self.assertIn("nobody has read yet who opened pull request 41", self.run_tool("--check")[1])

    def test_nobody_can_file_a_review_in_somebody_elses_name(self) -> None:
        self.put()
        at = "reviews/R3/An-Outsider.json"
        # an old pull request of the person named, which brought something else
        old = {"41": {"login": "An-Outsider", "files": {}}}
        self.pulls(old)
        self.assertIn("pull request 41 did not bring this file", self.run_tool("--check")[1])
        bad, asked = R.snapshot(self.root, lambda _: old["41"])
        self.assertEqual((bad, asked), ([f"{at}: pull request 41 did not bring this file"], 1))
        # a reviews/pulls.json that somebody brought along is asked again, and nothing of it is written over
        self.pulls(self.brought(41))
        self.assertEqual(self.run_tool("--check")[0], 0, "by the tree alone it looks right")
        truth = {"login": "somebody", "files": self.brought(41)["41"]["files"]}
        before = self.read(R.PULLS)
        bad, _ = R.snapshot(self.root, lambda _: truth)
        self.assertEqual(len(bad), 2, bad)
        self.assertIn("says something else than GitHub does", bad[0])
        self.assertIn("was opened by somebody, not by An-Outsider", bad[1])
        self.assertEqual(self.read(R.PULLS), before)
        # words changed after the review came in
        self.put(verdict="disagrees", reason="as it came")
        came = self.brought(41)
        self.put(verdict="disagrees", reason="as somebody else would have it")
        self.pulls(came)
        self.assertIn("somebody has changed it since", self.run_tool("--check")[1])

    def test_the_snapshot_asks_about_every_named_pull_request_once_and_stops_without_an_answer(self) -> None:
        self.put()
        self.put(check="R4")
        said, asked = self.brought(41)["41"], []

        def ask(number: int) -> dict[str, Any]:
            asked.append(number)
            return said
        for _ in range(2):
            self.assertEqual(R.snapshot(self.root, ask), ([], 1))
        self.assertEqual(asked, [41, 41], "once in a run for two reviews, and again in the next run")
        self.assertEqual(json.loads(self.read(R.PULLS)), {"41": said})
        self.assertEqual(self.run_tool("--check")[0], 0)
        before = self.read(R.PULLS)

        def gone(_: int) -> dict[str, Any]:
            raise ValueError("GitHub names no account for it any more")
        bad, _n = R.snapshot(self.root, gone)
        self.assertEqual(len(bad), 1)
        self.assertIn("pull request 41: GitHub gave no answer to go by", bad[0])
        self.assertEqual(self.read(R.PULLS), before)
        rows = [{"filename": f"reviews/R3/x{i}.json", "sha": "a", "status": "added"} for i in range(100)]
        pages = {"41": {"user": {"login": "x"}}, "41/files?per_page=100&page=1": rows, "41/files?per_page=100&page=2": [
            {"filename": "reviews/R4/x.json", "sha": "b", "status": "added"},
            {"filename": "docs/x.md", "sha": "c", "status": "added"},
            {"filename": "reviews/R5/x.json", "sha": "d", "status": "removed"}]}
        with mock.patch.object(R, "github", pages.__getitem__):
            self.assertEqual(R.asked_of_github(41), {"login": "x", "files": {
                **{r["filename"]: "a" for r in rows}, "reviews/R4/x.json": "b"}}, "every page is read")

    def test_a_disagreement_is_shown_with_its_reason(self) -> None:
        words = "I read it otherwise | <b>see</b> [this](https://evil.example) @somebody"
        self.put(verdict="disagrees", reason=words)
        self.assertEqual(self.run_tool("--docs")[0], 0)
        page = self.read(R.PAGE)
        self.assertIn(": disagrees: `" + words.replace("|", "\\|") + "`", page)
        self.assertNotIn("evil.example", re.sub(r"`[^`]*`", "", page), "a reviewer's words stay words")
        self.assertIn("; 1 of the reviews disagrees (", self.read(R.FRONT))
        self.assertNotIn("evil.example", self.read(R.FRONT))
        self.refused("without a backtick", reason="a ` b", verdict="disagrees")
        self.refused("text of one line", reason="a\nb", verdict="disagrees")

    def test_a_disagreement_opens_a_row_in_the_false_positive_register(self) -> None:
        before = self.read(R.REGISTER)
        self.assertIn("No outside review has disagreed so far.", before)
        self.put(verdict="disagrees", reason="I read it otherwise")
        self.run_tool("--docs")
        row = ("| [41](https://github.com/atsp-protocol/x402-conformance/pull/41) | R3 | "
               "[An-Outsider](https://github.com/An-Outsider) | `I read it otherwise` | ")
        after = self.read(R.REGISTER)
        self.assertIn(row + "open |", after)
        self.assertEqual(after.split(R.BEGIN)[0], before.split(R.BEGIN)[0], "the register's own table is written by hand")
        end = "\nNo external false-positive"
        by_hand = "| [41](https://github.com/atsp-protocol/x402-conformance/pull/41) | R3 | fix | `a.test` |\n"
        decided = after.replace(end, by_hand + end)
        (self.root / R.REGISTER).write_text(decided, encoding="utf-8")
        self.run_tool("--docs")
        self.assertIn(row + "decided: its row is above |", self.read(R.REGISTER))


class Offline(Tree):
    def test_check_opens_no_connection(self) -> None:
        self.put()

        def refuse(*_: Any, **__: Any) -> None:
            raise AssertionError("--check opened a connection")
        with mock.patch.object(socket, "socket", refuse), mock.patch.object(socket, "create_connection", refuse), \
                mock.patch.object(socket, "getaddrinfo", refuse):
            self.assertEqual(self.run_tool("--check")[0], 0)
            self.assertEqual(self.run_tool("--docs")[0], 0)
            with self.assertRaises(AssertionError):   # the guard sees what it is there to see
                R.asked_of_github(41)


class Page(Tree):
    def test_a_check_without_a_review_says_so(self) -> None:
        real = (ROOT / R.PAGE).read_text(encoding="utf-8")
        _, now = R.load(ROOT)
        for check in CHECKS:
            if not any(r["check"] == check for r in now):
                self.assertIn(f"| {check} | 0 | no outside review |", real)
        self.assertEqual(set(json.loads((ROOT / R.DATA).read_text(encoding="utf-8"))["by_check"]), set(CHECKS))

    def test_the_total_is_the_count_and_is_never_rounded_up(self) -> None:
        self.put()
        self.put(login="Second", pull_request=42)
        self.pulls({**self.brought(41), **self.brought(42, login="Second")})
        self.assertEqual(self.run_tool("--docs")[0], 0)
        words = f"1 of {len(CHECKS)} checks have a review by somebody outside the project"   # two reviews, one check
        self.assertIn(f"**{words}.**", self.read(R.PAGE))
        self.assertIn(words, self.read(R.FRONT))
        self.assertEqual(json.loads(self.read(R.DATA))["reviewed"], 1)
        for rel in (R.PAGE, R.FRONT, R.DATA, R.REGISTER):
            self.assertNotRegex(R.text(self.root, rel).split(R.BEGIN)[-1][:900], r"\d ?%|about \d|over \d|almost|nearly")
        more = self.read(R.PAGE).replace(f"1 of {len(CHECKS)}", f"2 of {len(CHECKS)}")
        (self.root / R.PAGE).write_text(more, encoding="utf-8")
        self.assertEqual(self.run_tool("--docs", "--check")[0], 1)

    def test_governance_says_how_to_become_a_reviewer(self) -> None:
        part = re.search(r"(?ms)^## Outside reviews\n(.*?)^## ", (ROOT / "GOVERNANCE.md").read_text(encoding="utf-8"))
        assert part is not None
        for words in ("[docs/REVIEWS.md](docs/REVIEWS.md)", "from your own GitHub account",
                      "reviews/<check id>/<your login>.json",
                      "I don't edit a review", "A review is unpaid",
                      "Don't touch `reviews/pulls.json`"):
            self.assertIn(words, part.group(1))


if __name__ == "__main__":
    unittest.main()
