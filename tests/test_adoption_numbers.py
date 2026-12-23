"""XC-376: the adoption page: each number from its source, a history that only grows, and nobody named."""
from __future__ import annotations

import datetime
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import adoption_numbers as A  # noqa: E402

TODAY = datetime.date(2026, 12, 23)


def words(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


class Numbers(unittest.TestCase):
    page = (ROOT / A.PAGE).read_text(encoding="utf-8")
    history = (ROOT / A.HISTORY).read_text(encoding="utf-8")

    def tree(self) -> Path:
        """A copy of what the tool reads, with the page and an empty history."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel in (A.SOURCE, "deploy/cloudflare/hosts.json", A.PAGE):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, root / rel)
        (root / A.HISTORY).write_text("", encoding="utf-8")
        return root

    def reader(self, last_run: str = "2026-12-20", **answers: Any) -> tuple[A.Read, list[str]]:
        """Stand-ins for the public sources; every address that was asked for."""
        asked: list[str] = []

        def read(url: str) -> tuple[int, Any]:
            asked.append(url)
            if url.startswith("https://api.github.com/"):
                return answers.get("forge", (200, {"workflow_runs": [{"created_at": f"{last_run}T05:00:00Z"}]}))
            if url.endswith("/stats"):
                return answers.get("stats", (200, {"since": "2026-12-22", "windows": {"7d": {"mcp_sessions": 333}}}))
            package = url.rsplit("/", 1)[1]
            return answers.get("npm", (200, {"downloads": 100 + len(package), "start": "2026-12-15", "end": "2026-12-21",
                                             "package": package}))

        return read, asked

    def plant(self, root: Path, heading: str, row: str) -> None:
        text = (root / A.SOURCE).read_text(encoding="utf-8")
        first = A.rows(text, heading)[0]
        (root / A.SOURCE).write_text(text.replace(first, f"{first}\n{row}", 1), encoding="utf-8")

    def test_each_number_equals_its_source_and_a_planted_row_changes_it(self) -> None:
        root = self.tree()
        read, asked = self.reader()
        text = (root / A.SOURCE).read_text(encoding="utf-8")
        got = A.line(root, TODAY, read)
        # counted here in another way: the rows between a heading and the next one, less the table's head
        def counted(heading: str) -> int:
            part = text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
            return sum(ln.startswith("| ") and not ln.startswith("| project |") for ln in part.splitlines())

        self.assertEqual(got["runs_by_arrangement"], counted(A.ARRANGED))
        self.assertGreater(got["runs_by_arrangement"], 50)
        self.assertEqual(got["in_own_ci"], counted(A.IN_CI))
        self.assertEqual((got["mcp_sessions_7d"], got["counted_since"]), (333, "2026-12-22"))
        base = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))["mcp_base"]
        self.assertEqual({re.sub(r"(https://[^/]+/).*", r"\1", u) for u in asked},
                         {"https://api.github.com/", f"{base}/", "https://api.npmjs.org/"}, "public sources and no other")
        self.plant(root, A.ARRANGED, "| Example Pay | example-pay 1.0.0 | 1 January 2027 |")
        self.plant(root, A.IN_CI, "| Example | https://github.com/example/pay/actions/workflows/x402.yml | 1 January 2027 |")
        more = A.line(root, TODAY, read)
        self.assertEqual(more["runs_by_arrangement"], got["runs_by_arrangement"] + 1)
        self.assertEqual(more["in_own_ci"], got["in_own_ci"] + 1)
        self.assertIn("https://api.github.com/repos/example/pay/actions/workflows/x402.yml/runs?per_page=1", asked)
        # a source that can't be read gives no line, never a line with a hole
        for bad in ({"stats": (503, None)}, {"npm": (429, None)}, {"forge": (403, None)}, {"forge": (200, [])}):
            with self.assertRaises(A.NoLine):
                A.add(root, TODAY, self.reader(**bad)[0])
        self.assertEqual((root / A.HISTORY).read_text(encoding="utf-8"), "")

    def test_a_row_added_after_the_newest_line_makes_nothing_of_this_task_stale(self) -> None:
        root = self.tree()
        A.add(root, TODAY, self.reader()[0])
        before = (root / A.HISTORY).read_text(encoding="utf-8")
        self.plant(root, A.ARRANGED, "| Example Pay | example-pay 1.0.0 | 1 January 2027 |")
        self.assertEqual(A.shape_problems(before) + A.grown_problems([("a" * 40, before)], before)
                         + A.page_problems((root / A.PAGE).read_text(encoding="utf-8")), [])
        self.assertNotIn(A.SOURCE, self.page.replace("blob/main/docs/ADOPTION.md", ""), "the page takes no number from it")
        for number in re.findall(r"\b\d{2,}\b", words(self.page.split("<body>")[1].split("<script>")[0])):
            self.assertEqual(number, "30", "the page itself holds no number but the 30 days")

    def test_a_row_whose_workflow_has_not_run_in_30_days_is_not_counted_as_running_and_only_its_number_is_given(self) -> None:
        root = self.tree()
        total = A.line(root, TODAY, self.reader()[0])["in_own_ci"]
        for last_run, running in (("2026-11-23", True), ("2026-11-22", False)):   # 30 days and 31
            got = A.line(root, TODAY, self.reader(last_run)[0])
            self.assertEqual((got["in_own_ci"], got["in_own_ci_not_running"]), (total, 0) if running else (0, total))
        for gone in ((404, None), (200, {"workflow_runs": []})):
            self.assertEqual(A.line(root, TODAY, self.reader(forge=gone)[0])["in_own_ci"], 0)
        self.plant(root, A.IN_CI, "| Example | no link | 1 January 2027 |")
        got = A.line(root, TODAY, self.reader()[0])
        self.assertEqual((got["in_own_ci"], got["in_own_ci_not_running"]), (total, 1))
        with self.assertRaises(A.NoLine) as said:   # not even an error names whose workflow it was
            A.line(root, TODAY, self.reader(forge=(500, None))[0])
        self.assertNotIn("/", str(said.exception))
        self.assertIn('data-of="in_own_ci_not_running"', self.page)

    def test_the_history_only_grows_and_a_rewritten_past_line_fails_the_check(self) -> None:
        self.assertEqual(A.check(), [])
        root = self.tree()
        read = self.reader()[0]
        for day in (0, 7, 14):
            A.add(root, TODAY + datetime.timedelta(days=day), read)
        text = (root / A.HISTORY).read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        self.assertEqual((len(lines), A.shape_problems(text)), (3, []))
        with self.assertRaises(A.NoLine):   # one line a day at most
            A.add(root, TODAY + datetime.timedelta(days=14), read)
        held = [("a" * 40, lines[0]), ("b" * 40, "".join(lines[:2]))]
        self.assertEqual(A.grown_problems(held, text), [])
        for changed in (text.replace("333", "334", 1), "".join(lines[1:]), "".join(lines[:1]), ""):
            self.assertTrue(A.grown_problems(held, changed), changed[:60])
        for broken in (text + "{}\n", text + "text\n", text + lines[0], text[:-1], text.replace("333", "-1"),
                       text.replace('"date"', '"project": "x", "date"', 1)):
            self.assertTrue(A.shape_problems(broken), broken[-60:])
        # and through git itself, as CI sees it
        def git(*argv: str) -> None:
            subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid", *argv], cwd=root, check=True,
                           capture_output=True)

        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "three lines")
        self.assertEqual(A.check(root), [])
        (root / A.HISTORY).write_text(text.replace("333", "999", 1), encoding="utf-8")
        self.assertEqual(len(A.check(root)), 1)
        git("commit", "-q", "-a", "-m", "a past line rewritten")
        self.assertIn("is gone or changed", A.check(root)[0], "a rewrite that was committed is still seen")
        # a checkout that knows one commit alone can't see it, and says so in place of 'only grew'
        shallow = root.parent / f"{root.name}-shallow"
        self.addCleanup(shutil.rmtree, shallow, True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", root.as_uri(), str(shallow)], check=True, capture_output=True)
        self.assertEqual(len(A.check(shallow)), 1)
        self.assertIn("has not the whole history", A.check(shallow)[0])

    def test_the_page_names_no_project_and_shows_no_result(self) -> None:
        text = words(self.page).lower() + self.history.lower()
        source = (ROOT / A.SOURCE).read_text(encoding="utf-8")
        names = {re.sub(r"\[([^\]]+)\].*", r"\1", row.split("|")[1].strip()).lower()
                 for heading in (A.ARRANGED, A.IN_CI) for row in A.rows(source, heading)}
        self.assertGreater(len(names), 50)
        for name in names:
            self.assertNotRegex(text, rf"(?<![\w-]){re.escape(name)}(?![\w-])", name)
        for word in ("pass", "fail", "grade", "score", "rank", "best", "stopped"):
            self.assertNotRegex(text, rf"\b{word}")
        self.assertEqual({k for ln in self.history.splitlines() for k in json.loads(ln)}, set(A.MEMBERS))

    def test_the_page_says_what_is_not_counted_and_why(self) -> None:
        text = words(self.page)
        for said in ("A session is not a client", "keeps no address, so clients can't be counted",
                     "my own tests are in the number",
                     "The service stores neither the caller nor the URL, so nobody can say who came back",
                     "PyPI's own API gives no download count, so none is shown", "The suite reports nothing to me",
                     "They did not run it themselves"):
            self.assertIn(said, text)
        # a number of a counter that is younger than 7 days says so, at the number and in its row: day 1, day 6 and day 7
        rule = re.search(r"const part = .*", self.page)
        self.assertIsNotNone(rule)
        lines = [{"date": d, "counted_since": "2026-12-22"} for d in ("2026-12-23", "2026-12-28", "2026-12-29")]
        got = subprocess.run(["node", "-e", f"{rule.group(0)}\nconsole.log(JSON.stringify({json.dumps(lines)}.map(part)))"],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(got), ["since 2026-12-22, not yet 7 days"] * 2 + [""])
        script = self.page.split("<script>")[1]
        self.assertIn('part(now) && ", so this number is not yet 7 days"', script)
        self.assertIn("if (part(l))", script)

    def test_the_npm_downloads_are_shown_as_the_registrys_own_number_and_pypi_shows_none(self) -> None:
        self.assertIn("as the npm registry publishes them", words(self.page))
        self.assertIn("That is the registry's own number. It counts every download, mirrors and CI machines too.",
                      words(self.page))
        self.assertEqual(set(re.findall(r'data-npm="([^"]+)"', self.page)), set(A.PACKAGES))
        ours = {json.loads((ROOT / p / "package.json").read_text(encoding="utf-8"))["name"] for p in ("ts", "ts/mcp")}
        self.assertEqual(ours, set(A.PACKAGES))
        self.assertNotIn("pypi", self.history.lower())
        self.assertNotIn("pypi", (ROOT / "tools/adoption_numbers.py").read_text(encoding="utf-8").lower())

    def test_the_weekly_workflow_adds_one_line_by_pull_request_from_public_sources_and_merges_nothing(self) -> None:
        text = (ROOT / ".github/workflows/adoption-numbers.yml").read_text(encoding="utf-8")
        flow = yaml.safe_load(text)
        when = flow[True]   # YAML reads the key "on" as true
        self.assertEqual(len(when["schedule"][0]["cron"].split()), 5)
        self.assertRegex(when["schedule"][0]["cron"], r" \* \* [0-6]$")
        self.assertEqual(flow["permissions"], {"contents": "write", "pull-requests": "write"})
        steps = "\n".join(s.get("run", "") for s in flow["jobs"]["numbers"]["steps"])
        self.assertIn("tools/adoption_numbers.py --add", steps)
        self.assertIn("tools/adoption_numbers.py --check", steps)
        self.assertEqual(re.findall(r"git add (\S+)", steps), [A.HISTORY])
        self.assertIn("gh pr create", steps)
        for never in ("merge ", "--auto", "origin main", "secrets."):
            self.assertNotIn(never, steps)
        self.assertNotIn("secrets.", text)
        root = self.tree()
        A.add(root, TODAY, self.reader()[0])
        self.assertEqual(len((root / A.HISTORY).read_text(encoding="utf-8").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
