"""XC-377: our directory entries are read back: there, ours and current. Every answer here is a stand-in: nothing is sent."""
from __future__ import annotations

import datetime
import http.server
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import registry_live as live  # noqa: E402

OURS = json.loads((ROOT / "registry" / "metadata.json").read_text(encoding="utf-8"))
READ = {"host": "dir.example", "url": "https://dir.example/entry", "kind": "json",
        "fields": {"repository": "repo", "name": "name", "version": "version"}}


class Live(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "registry").mkdir()
        for f in ("metadata.json", "directories.json"):
            shutil.copy(ROOT / "registry" / f, self.root / "registry" / f)
        (self.root / "CHANGELOG.md").write_text("# Changelog\n## Unreleased\n\n## 3.1.0 (2027-01-10)\n- x\n", encoding="utf-8")
        self.entries({"here": {"state": "live", "read": READ}})
        self.asked: list[str] = []
        self.waited: list[float] = []

    def entries(self, e: dict[str, Any]) -> None:
        (self.root / "registry" / "live.json").write_text(json.dumps({"entries": e}), encoding="utf-8")

    def run_with(self, status: int = 200, today: str = "2027-02-01", **shown: str) -> dict[str, Any]:
        body = json.dumps({"repo": OURS["repository"], "name": OURS["name"], "version": "3.1.0", **shown}).encode()

        def fetch(url: str) -> tuple[int, bytes]:
            self.asked.append(url)
            return status, body
        return live.check(self.root, fetch, datetime.date.fromisoformat(today), self.waited.append)

    def test_every_entry_has_a_state_and_a_live_entry_says_where_it_is_read_and_what_must_match(self) -> None:
        self.assertEqual(live.state_problems(ROOT), [])
        entries = live.load(ROOT, live.LIVE)["entries"]
        directories = set(live.load(ROOT, live.SOURCE)["entries"])
        self.assertLessEqual(directories | {"mcp-registry", "npm-mcp", "npm-svm", "pypi"}, set(entries))
        for name in ("mcp-registry", "npm-mcp", "npm-svm", "pypi"):
            self.assertEqual(set(entries[name]["read"]["fields"]), {"repository", "name", "version"}, name)
        everything = {n: {"state": "not_submitted"} for n in (*directories, *live.ALWAYS)}
        for bad, says in (({"state": "perhaps"}, "pypi: its state"), ({"state": "submitted"}, "no day"),
                          ({"state": "live"}, "not https"),
                          ({"state": "live", "read": {**READ, "fields": {"name": "name"}}}, "where the repository")):
            self.entries({**everything, "pypi": bad})
            self.assertTrue(any(says in p for p in live.state_problems(self.root)), says)
        self.entries({n: e for n, e in everything.items() if n != "cursor"})
        self.assertEqual(live.state_problems(self.root), ["cursor: no state in registry/live.json"])

    def test_a_live_entry_that_is_gone_names_another_repository_or_shows_an_old_version_fails(self) -> None:
        self.assertTrue(self.run_with()["ok"])
        self.assertTrue(self.run_with(repo="git+" + OURS["repository"] + ".git")["ok"], "npm writes it so")
        cases: tuple[tuple[dict[str, Any], str], ...] = (
            ({"status": 404}, "gone"), ({"status": 410}, "gone"), ({"repo": "https://github.com/a/b"}, "not ours"),
            ({"name": "somebody/else"}, "shows the name"), ({"version": "3.0.9"}, "3.1.0 was released on 2027-01-10"))
        for how, says in cases:
            run = self.run_with(**how)
            self.assertFalse(run["ok"], says)
            self.assertIn(says, "; ".join(run["entries"][0]["problems"]))
        self.assertEqual(self.waited, [], "an answer is taken as it is")
        for status in (0, 429, 503):   # one hiccup is asked again after a minute, and is not called gone
            self.asked.clear()
            said = self.run_with(status=status)["entries"][0]["problems"]
            self.assertEqual((len(self.asked), len(said)), (2, 1))
            self.assertRegex(said[0], r"^could not be read: \S+ answered (nothing|429|503), twice, a minute apart$")
        self.assertEqual(self.waited, [60, 60, 60])
        good = json.dumps({"repo": OURS["repository"], "name": OURS["name"], "version": "3.1.0"}).encode()
        answers = [(503, b""), (200, good)]
        self.assertTrue(live.check(self.root, lambda _: answers.pop(0), datetime.date(2027, 2, 1), self.waited.append)["ok"])
        # what somebody else's page shows is quoted in our public issue: nobody is notified, nothing becomes a link
        planted = "@somebody [click](https://evil.example)\n\n# `x` " + "y" * 200
        for shown in ("name", "repo", "version"):
            text = live.report(self.run_with(**{shown: planted}))
            span = "`@somebody [click](https://evil.example) # x " + "y" * 200
            self.assertIn(span[:81] + "`", text)
            self.assertNotIn("somebody", text.replace(span[:81] + "`", ""))
            self.assertNotIn("\n#", text)
        with mock.patch.object(live, "check", return_value=self.run_with(status=404)):
            self.assertEqual(live.main(["--root", str(ROOT)]), 1)

    def test_a_request_to_a_host_that_is_not_the_directorys_own_is_refused_before_it_is_sent(self) -> None:
        for url in ("https://elsewhere.example/entry", "http://dir.example/entry", "https://dir.example.elsewhere.example/entry",
                    "https://dir.example:8443/entry", "file:///etc/passwd", ""):
            self.entries({"here": {"state": "live", "read": {**READ, "url": url}}})
            with self.assertRaises(live.Refused, msg=url):
                self.run_with()
        self.assertEqual(self.asked, [])

    def test_an_entry_not_yet_accepted_is_listed_as_waiting_and_never_fails(self) -> None:
        self.entries({"a": {"state": "submitted", "since": "2026-01-01", "note": "why"}, "b": {"state": "not_submitted"}})
        run = self.run_with(status=404, today="2031-01-01")
        self.assertTrue(run["ok"])
        self.assertEqual([(r["entry"], r["result"]) for r in run["entries"]], [("a", "waiting"), ("b", "not submitted")])
        self.assertIn("- a: waiting: since 2026-01-01; why", live.report(run))
        self.assertEqual(self.asked, [], "nothing is asked of a directory that has not taken it")

    def test_the_workflow_runs_weekly_and_after_a_release_never_on_a_pull_request_with_contents_read_and_issues_write_only(
            self) -> None:
        text = (ROOT / ".github" / "workflows" / "registry-live.yml").read_text(encoding="utf-8")
        starts = re.search(r"(?ms)^on:\n(.*?)^\S", text)
        assert starts is not None
        self.assertEqual(re.findall(r"(?m)^  (\w+):", starts.group(1)), ["schedule", "release", "workflow_dispatch"],
                         "these three alone start it: no pull request and no commit does")
        self.assertRegex(starts.group(1), r'(?m)^    - cron: "\d+ \d+ \* \* [0-6]"$')
        self.assertIn("  release:\n    types: [published]\n", text)
        self.assertIn("\npermissions:\n  issues: write\n  contents: read\n\n", text)
        self.assertEqual(text.count("permissions:"), 1)
        self.assertEqual(text.count("secrets."), 1)

    def test_a_version_behind_for_less_than_seven_days_does_not_fail_and_after_seven_days_does(self) -> None:
        for day, ok in (("2027-01-10", True), ("2027-01-17", True), ("2027-01-18", False)):
            run = self.run_with(today=day, version="3.0.0")
            self.assertEqual(run["ok"], ok, day)
            self.assertIn("it shows version `3.0.0`", live.report(run), "said in both cases")
        self.assertTrue(self.run_with(version="3.2.0")["ok"], "a newer one is not behind")

    def test_a_failure_opens_one_issue_and_a_recovery_closes_it(self) -> None:
        calls: list[tuple[str, str]] = []
        open_now: list[dict[str, Any]] = []

        def call(_self: Any, method: str, path: str, body: Any = None) -> Any:
            calls.append((method, path))
            if method == "GET":
                return [{"number": 8, "pull_request": {}}, *open_now]
            if (method, path) == ("POST", "/issues"):
                self.assertEqual(body["labels"], ["registry"])
                open_now.append({"number": 9})
            if method == "PATCH":
                self.assertEqual(body, {"state": "closed"})
                open_now.clear()
            return {}
        bad, good = self.run_with(status=404), self.run_with()
        with mock.patch.object(live.Issues, "call", call):
            keeper = live.Issues("o/r", "t")
            self.assertEqual([keeper.record(r) for r in (good, bad, bad, good, good)],
                             ["nothing to do", "opened", "commented", "closed", "nothing to do"])
        self.assertEqual(calls.count(("POST", "/issues")), 1)
        self.assertEqual(calls.count(("PATCH", "/issues/9")), 1)

    def test_the_check_sends_only_get_requests_and_signs_in_nowhere(self) -> None:
        seen: list[tuple[str, dict[str, str]]] = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen.append((self.command, {k.lower(): v for k, v in self.headers.items()}))
                self.send_response(302 if self.path == "/moved" else 200)
                self.send_header("Location", "/there")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a: Any) -> None:
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        at = f"http://127.0.0.1:{server.server_port}"
        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "made-up-for-this-test"}):
            self.assertEqual(live.http_get(f"{at}/entry"), (200, b"{}"))
            self.assertEqual(live.http_get(f"{at}/moved")[0], 302, "no redirect is followed")
        self.assertEqual([m for m, _ in seen], ["GET", "GET"])
        for _, headers in seen:
            self.assertEqual({"authorization", "cookie"} & set(headers), set())
            self.assertNotIn("made-up-for-this-test", str(headers))


if __name__ == "__main__":
    unittest.main()
