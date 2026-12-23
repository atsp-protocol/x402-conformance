"""XC-379: a project watches its own paid URL from its own CI. A server of ours on loopback, a repository made for the test
and a stand-in for gh: the template's steps are run as they stand."""

from __future__ import annotations

import base64
import contextlib
import copy
import http.client
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from x402conf import cli
from x402conf import harness as H
from x402conf import pacing as PG
from x402conf import watch as W

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "agent/templates/github-actions-watch.yml"
CRUMB = "crumb-of-the-answer"
OFFER = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "1000",
    "maxTimeoutSeconds": 60,
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    "extra": {"name": "USDC", "version": "2"},
}


class Seller:
    """Answers as `state` says: a status, the offers, and how many requests get no answer at all."""

    def __init__(self) -> None:
        self.status, self.offers, self.silent = 402, [copy.deepcopy(OFFER)], 0
        self.seen: list[tuple[str, str, dict[str, str]]] = []
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                shop.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
                if shop.silent:
                    shop.silent -= 1
                    self.connection.close()
                    return
                pr = {
                    "x402Version": 2,
                    "error": CRUMB,
                    "accepts": shop.offers,
                    "resource": {"url": shop.at, "description": CRUMB, "mimeType": "text/plain"},
                }
                self.send_response(shop.status)
                if shop.status == 402:
                    self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(pr).encode()).decode())
                self.send_header("X-Crumb", CRUMB)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            do_GET = do_POST = do_HEAD = answer

            def log_message(self, *_a: Any) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.handle_error = lambda *_a: None  # type: ignore[method-assign]
        self.at = f"http://127.0.0.1:{self.srv.server_address[1]}/paid"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.shop = Seller()
        self.addCleanup(self.shop.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / "state.json"
        self.slept: list[float] = []

    def look(self, *flags: str) -> tuple[int, dict[str, Any], str]:
        """(exit code, the result, what a person reads) of one `x402conf watch`; its pause is only counted."""
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch.object(W, "watch", lambda *a, _w=W.watch, **k: _w(*a, sleep=self.slept.append, **k)),
        ):
            code = cli.main(["watch", "--url", self.shop.at, "--state", str(self.state), *flags])
        return code, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()

    def kinds(self, result: dict[str, Any]) -> list[str]:
        return [e["kind"] for e in result["events"]]


class Watch(Case):
    def test_the_first_run_writes_the_state_raises_no_event_and_names_every_check_that_fails(self) -> None:
        self.shop.offers[0]["maxTimeoutSeconds"] = 0
        code, got, said = self.look()
        self.assertEqual((code, got["first_run"], got["events"], got["failing"], got["all_pass"]), (0, True, [], ["P4"], False))
        self.assertIn("failing now: P4", said)
        self.assertEqual(json.loads(self.state.read_text())["checks"]["P4"], "fail")
        code, got, said = self.look()
        self.assertEqual((code, got["first_run"], got["events"]), (0, False, []))
        self.assertIn("no change since the last run", said)

    def test_a_check_that_passed_and_now_fails_is_an_event(self) -> None:
        self.look()
        self.shop.offers[0]["maxTimeoutSeconds"] = 0
        code, got, said = self.look()
        self.assertEqual((code, self.kinds(got)), (1, ["check"]))
        self.assertIn("P4 passed before and fails now.", said)
        self.assertEqual(self.look()[1]["events"], [], "said once, not every day")

    def test_a_check_that_failed_and_now_passes_is_an_event(self) -> None:
        self.shop.offers[0]["maxTimeoutSeconds"] = 0
        self.look()
        self.shop.offers[0]["maxTimeoutSeconds"] = 60
        code, got, said = self.look()
        self.assertEqual((code, self.kinds(got), got["all_pass"]), (1, ["check"], True))
        self.assertIn("P4 failed before and passes now.", said)

    def test_a_changed_network_asset_recipient_or_amount_is_an_event(self) -> None:
        other = {
            "network": "eip155:8453",
            "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
            "payTo": "0x1111111111111111111111111111111111111111",
            "amount": "2000",
        }
        for field, value in other.items():
            with self.subTest(field=field):
                self.shop.offers = [copy.deepcopy(OFFER)]
                self.state.unlink(missing_ok=True)
                self.look()
                self.shop.offers[0][field] = value
                code, got, said = self.look()
                self.assertEqual((code, got["terms_changed"], self.kinds(got).count("terms")), (1, True, 1))
                self.assertIn(f"{field} {OFFER[field]}", said)
                self.assertIn(f"{field} {value}", said)
        # the same offers in another order are no change, one more is; and what isn't one of the four terms is none
        two = [copy.deepcopy(OFFER), {**copy.deepcopy(OFFER), "amount": "5"}]
        self.shop.offers = two
        self.state.unlink()
        self.look()
        self.shop.offers = two[::-1]
        self.shop.offers[0]["maxTimeoutSeconds"] = 90
        self.assertEqual(self.look()[1]["events"], [])
        self.shop.offers = two[:1]
        self.assertTrue(self.look()[1]["terms_changed"])
        # a value of no plain form is never shown: a mention, markup or a line of its own can't reach a public issue
        self.shop.offers = [{**copy.deepcopy(OFFER), "payTo": "@everybody\n# crumb](x)", "asset": ["crumb"]}]
        code, got, said = self.look("--text", str(self.tmp / "said.md"))
        self.assertTrue(got["terms_changed"])
        for text in (said, json.dumps(got), (self.tmp / "said.md").read_text(), self.state.read_text()):
            self.assertNotIn("crumb", text)
            self.assertIn("unreadable-", text)
        # nor can a value of the plain form become a link: GitHub makes one of a bare www. word, of GH-1 and of a commit's hash
        for link in ("www.refund-x402.example", "GH-1", "0123456789abcdef0123456789abcdef01234567", "a.example"):
            self.shop.offers[0]["payTo"] = link
            self.look("--text", str(self.tmp / "said.md"))
            text = (self.tmp / "said.md").read_text()
            self.assertIn(f"`{link}`", text)
            spans = re.sub(r"`[^`\n]+`", "", text)
            for value in (link, *OFFER.values()):
                if isinstance(value, str) and value != "exact":
                    self.assertNotIn(value, spans, "every value of an offer stands in a code span")
        self.shop.offers[0]["payTo"] = "@somebody else"
        self.assertTrue(self.look()[1]["terms_changed"], "and it is seen when it changes")

    def test_one_missed_answer_is_asked_again_after_30_seconds_and_only_two_misses_are_an_event(self) -> None:
        self.look()
        self.shop.silent = 1
        code, got, _ = self.look()
        self.assertEqual((code, got["requests"], got["events"], self.slept), (0, 2, [], [30.0]))
        before = json.loads(self.state.read_text())
        self.shop.silent = 2
        code, got, said = self.look()
        self.assertEqual((code, got["requests"], self.kinds(got), got["all_pass"]), (1, 2, ["no_answer"], False))
        self.assertIn("This is no pass", said)
        now = json.loads(self.state.read_text())
        self.assertEqual((now["checks"], now["terms"]), (before["checks"], before["terms"]), "what was known stays")
        self.shop.silent = 2
        code, got, _ = self.look()
        self.assertEqual((code, got["events"]), (3, []), "still silent: no second event, and still no pass")
        # an answer that is no HTTP is none either, and what the server wrote in its place is not repeated
        with mock.patch.object(PG, "urlopen_no_redirect", side_effect=http.client.BadStatusLine(f"@everybody {CRUMB}")):
            self.state.write_text(json.dumps(before))
            code, got, said = self.look("--text", str(self.tmp / "said.md"))
        self.assertEqual((code, self.kinds(got)), (1, ["no_answer"]))
        self.assertIn("BadStatusLine", said)
        for text in (said, json.dumps(got), (self.tmp / "said.md").read_text(), self.state.read_text()):
            self.assertNotIn(CRUMB, text)
        # it answers again, and what changed meanwhile is held against what was known
        self.shop.offers[0]["amount"] = "7"
        self.assertTrue(self.look()[1]["terms_changed"])

    def test_the_state_holds_ids_status_terms_and_time_and_no_body_and_no_header(self) -> None:
        self.look()
        raw = self.state.read_text()
        state = json.loads(raw)
        self.assertEqual(set(state), {"schema", "url_sha256", "at", "answered", "graded", "checks", "terms"})
        self.assertEqual(state["terms"], [{k: OFFER[k] for k in W.FIELDS}])
        self.assertEqual(set(state["checks"].values()), {"pass"})
        self.assertRegex(state["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        for word in (CRUMB, "127.0.0.1", "/paid", "PAYMENT-REQUIRED"):
            self.assertNotIn(word, raw)
        # another URL has a state of its own, and a file that is none of ours is neither used nor written over
        self.assertIsNone(W.read_state(raw.encode(), "https://a.example/other"))
        for bad in (
            "{",
            "[]",
            '{"schema": "x"}',
            json.dumps({**state, "checks": {"P1": "crumb"}}),
            json.dumps({**state, "checks": {"<b>": "pass"}}),
        ):
            self.state.write_text(bad)
            self.shop.seen.clear()
            self.assertEqual((self.look()[0], self.shop.seen, self.state.read_text()), (2, [], bad))

    def test_a_run_that_cannot_grade_says_so_and_is_never_read_as_a_pass(self) -> None:
        for first in (True, False):
            for status in (404, 301):
                with self.subTest(first=first, status=status):
                    self.state.unlink(missing_ok=True)
                    self.shop.status = 402
                    if not first:
                        self.look()
                    known = json.loads(self.state.read_text())["checks"] if not first else {}
                    self.shop.status = status
                    code, got, said = self.look()
                    self.assertEqual((code, got["graded"], got["all_pass"], got["events"]), (3, False, False, []))
                    self.assertIn(f"could not be graded: the URL answered {status}", said)
                    self.assertIn("This is no pass", said)
                    self.assertNotIn("every graded check passes", said)
                    self.assertEqual(json.loads(self.state.read_text())["checks"], known)

    def test_one_unpaid_get_is_sent_a_second_only_when_unanswered_and_nothing_goes_to_any_other_host(self) -> None:
        asked: list[str] = []

        def through(req: Any, *a: Any, _send: Any = PG.urlopen_no_redirect, **k: Any) -> Any:
            asked.append(req.full_url)
            return _send(req, *a, **k)

        with mock.patch.object(PG, "urlopen_no_redirect", through):
            for status, silent, want in ((402, 0, 1), (404, 0, 1), (302, 0, 1), (500, 0, 1), (402, 1, 2), (402, 2, 2)):
                self.shop.status, self.shop.silent = status, silent
                self.shop.seen.clear()
                asked.clear()
                self.look()
                self.assertEqual(asked, [self.shop.at] * want, (status, silent))
                self.assertEqual({(m, p) for m, p, _ in self.shop.seen}, {("GET", "/paid")})
                for _m, _p, headers in self.shop.seen:
                    self.assertFalse({"payment-signature", "x-payment", "authorization"} & set(headers))
        # it grades as `resource` does, and a URL that is none, or plain http on another host, is never asked
        self.shop.status = 402
        self.shop.offers[0]["maxTimeoutSeconds"] = 0
        mine = self.look()[1]["failing"]
        self.assertEqual(mine, [c["check"].split(" ")[0] for c in H.run_resource(self.shop.at)["checks"] if not c["pass"]])
        for url in ("file:///etc/passwd", "http://a.example/paid", ""):
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["watch", "--url", url, "--state", str(self.state)]), 2)


GH = r'''#!/usr/bin/env python3
"""gh for the test: issues in a file, the few calls the template makes, and nothing else."""
import json, os, sys
P = os.environ["FAKE_GH"]; D = json.load(open(P)); a = sys.argv[1:]; opt = lambda n: a[a.index(n) + 1] if n in a else None
if D.get("broken"): sys.exit("gh: no connection")
def say(n): return next(i for i in D["issues"] if i["number"] == int(n))
if a[:2] == ["issue", "list"]:
    hit = [i for i in D["issues"] if i["state"] == "open" and opt("--label") in i["labels"]]
    print(hit[0]["number"] if hit else "")
elif a[:2] == ["label", "create"]: D["labels"] = sorted({*D["labels"], a[2]})
elif a[:2] == ["issue", "create"]:
    assert opt("--label") in D["labels"], "a label that isn't there"
    said = [open(opt("--body-file")).read()]
    D["issues"].append({"number": len(D["issues"]) + 1, "state": "open", "labels": [opt("--label")], "said": said})
    print("https://github.com/o/r/issues/%d" % len(D["issues"]))
elif a[:2] == ["issue", "comment"]: say(a[2])["said"].append(open(opt("--body-file")).read())
elif a[:2] == ["issue", "edit"]:
    assert opt("--add-label") in D["labels"]; say(a[2])["labels"].append(opt("--add-label"))
elif a[:2] == ["issue", "view"]: print(json.dumps("x402-watch-terms" in say(a[2])["labels"]))
elif a[:2] == ["issue", "close"]: say(a[2]).update(state="closed"); say(a[2])["said"].append(opt("--comment"))
else: sys.exit("gh: this stand-in doesn't know " + " ".join(a))
json.dump(D, open(P, "w"))
'''


class Template(Case):
    def setUp(self) -> None:
        super().setUp()
        import yaml

        self.text = TEMPLATE.read_text(encoding="utf-8")
        self.doc = yaml.safe_load(self.text)
        self.day = 0
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        # pipx run --spec X x402conf ARGS: this checkout's command, without its pause
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); from x402conf import cli, watch; watch.AGAIN_S = 0;"
            "assert sys.argv[2:4] == ['run', '--spec'] and sys.argv[5] == 'x402conf'; sys.exit(cli.main(sys.argv[6:]))"
        )
        (bin_ / "pipx").write_text(
            f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -c {shlex.quote(code)} {shlex.quote(str(ROOT / "src"))} "$@"\n'
        )
        (bin_ / "gh").write_text(GH.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
        for f in bin_.iterdir():
            f.chmod(0o755)
        self.gh = self.tmp / "gh.json"
        self.gh.write_text(json.dumps({"issues": [], "labels": []}))
        self.remote, self.work = self.tmp / "remote.git", self.tmp / "work"
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("init", "-q", str(self.work))
        self.git("-C", str(self.work), "remote", "add", "origin", str(self.remote))
        self.env = {
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "HOME": str(self.tmp),
            "FAKE_GH": str(self.gh),
            "WATCH_URL": self.shop.at,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def git(self, *a: str) -> str:
        return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout.strip()

    def run_day(self) -> str:
        """One run of the workflow, step by step as written; the name of the step that failed, or ''."""
        self.day += 1
        temp = self.tmp / f"run{self.day}"
        temp.mkdir()
        (job,) = self.doc["jobs"].values()
        for s in job["steps"]:
            if "uses" in s:
                self.assertEqual(s["uses"], "actions/checkout@v4")
                continue
            p = subprocess.run(
                ["bash", "-eo", "pipefail", "-c", s["run"]],
                cwd=self.work,
                capture_output=True,
                text=True,
                timeout=60,
                env={**self.env, "RUNNER_TEMP": str(temp), "GITHUB_STEP_SUMMARY": str(temp / "summary.md")},
            )
            if p.returncode:
                self.said = p.stdout + p.stderr
                return str(s["name"])
        return ""

    def issues(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = json.loads(self.gh.read_text())["issues"]
        return found

    def kept(self) -> dict[str, Any]:
        state: dict[str, Any] = json.loads(self.git("-C", str(self.remote), "show", "x402-watch:state.json"))
        return state

    def break_it(self, broken: bool = True) -> None:
        self.shop.offers[0]["maxTimeoutSeconds"] = 0 if broken else 60

    def test_the_workflow_runs_once_a_day_and_keeps_the_state_on_a_branch_of_the_same_repository(self) -> None:
        on = self.doc[True]
        self.assertEqual(set(on), {"schedule", "workflow_dispatch"})
        (when,) = on["schedule"]
        self.assertRegex(when["cron"], r"^\d+ \d+ \* \* \*$")
        self.assertEqual(self.doc["permissions"], {"contents": "write", "issues": "write"})
        self.assertNotIn("secrets.", self.text)
        for s in self.doc["jobs"]["watch"]["steps"]:
            self.assertNotIn("${{", str(s.get("run")), "no expression in a shell line")
        self.assertEqual(self.run_day(), "")
        self.assertEqual((self.issues(), self.kept()["checks"]["P1"]), ([], "pass"))
        self.assertEqual(self.run_day(), "")
        self.assertEqual(self.git("-C", str(self.remote), "for-each-ref", "--format=%(refname)"), "refs/heads/x402-watch")
        self.assertEqual(self.git("-C", str(self.remote), "rev-list", "--count", "x402-watch"), "2")
        self.assertEqual(self.git("-C", str(self.remote), "ls-tree", "-r", "--name-only", "x402-watch"), "state.json")
        # a state that can't be read is no first run: nothing is asked, or a change would go unseen
        self.shop.seen.clear()
        self.remote.rename(self.tmp / "gone.git")
        self.assertEqual((self.run_day(), self.shop.seen), ("The state of the last run", []))

    def test_an_event_opens_one_issue_and_a_second_event_adds_to_it(self) -> None:
        self.run_day()
        self.break_it()
        self.assertEqual(self.run_day(), "")
        (one,) = self.issues()
        self.assertEqual((one["state"], one["labels"], len(one["said"])), ("open", ["x402-watch"], 1))
        self.assertIn("P4 passed before and fails now.", one["said"][0])
        self.run_day()
        self.assertEqual(len(self.issues()[0]["said"]), 1, "no change, no word")
        self.shop.silent = 2
        self.assertEqual(self.run_day(), "")
        (one,) = self.issues()
        self.assertEqual((one["state"], len(one["said"])), ("open", 2))
        self.shop.silent = 2
        self.assertEqual(self.run_day(), "A run that graded nothing is no pass")
        self.assertEqual(len(self.issues()[0]["said"]), 2)
        # an issue that couldn't be written: the old state stays, and the next run says the same change
        self.run_day()
        doc = json.loads(self.gh.read_text())
        self.break_it(False)
        self.gh.write_text(json.dumps({**doc, "broken": True}))
        self.assertEqual(self.run_day(), "One issue for what changed")
        self.assertEqual(self.kept()["checks"]["P4"], "fail")
        self.gh.write_text(json.dumps(doc))
        self.assertEqual(self.run_day(), "")
        self.assertIn("P4 failed before and passes now.", self.issues()[0]["said"][-2])

    def test_the_issue_is_closed_when_every_check_passes_again(self) -> None:
        self.run_day()
        self.break_it()
        self.run_day()
        self.shop.status = 404
        self.assertEqual(self.run_day(), "A run that graded nothing is no pass")
        self.assertEqual(self.issues()[0]["state"], "open", "a run that graded nothing closes nothing")
        self.shop.status = 402
        self.break_it(False)
        self.assertEqual(self.run_day(), "")
        (one,) = self.issues()
        self.assertEqual((one["state"], one["said"][-1]), ("closed", "Every check passes again."))
        self.break_it()
        self.run_day()
        self.assertEqual([i["state"] for i in self.issues()], ["closed", "open"], "a new event gets a new issue")

    def test_an_issue_about_changed_terms_stays_open_until_a_person_closes_it(self) -> None:
        self.run_day()
        self.shop.offers[0]["payTo"] = "0x1111111111111111111111111111111111111111"
        self.assertEqual(self.run_day(), "")
        self.assertEqual((self.issues()[0]["state"], self.issues()[0]["labels"]), ("open", ["x402-watch", "x402-watch-terms"]))
        self.assertIn("payTo `0x1111111111111111111111111111111111111111`", self.issues()[0]["said"][0])
        for _ in range(2):
            self.assertEqual(self.run_day(), "")
        self.assertEqual(self.issues()[0]["state"], "open")

    def page(self) -> str:
        page = (ROOT / "docs/USING.md").read_text(encoding="utf-8")
        return " ".join(page.split("## Watch your own paid URL\n", 1)[1].split("\n## ", 1)[0].split())

    def test_the_page_says_that_no_result_no_url_and_no_count_reaches_this_project(self) -> None:
        self.assertIn("no result, no URL and no count reaches this project", self.page())
        self.assertIn(
            "No result, no URL and no count goes to the x402-conformance project.",
            " ".join(self.text.replace("#", " ").split()),
        )
        self.assertNotIn("x402conformance.dev", self.text)

    def test_the_page_and_the_template_say_that_in_a_public_repository_the_issue_the_state_and_the_log_are_public(self) -> None:
        head = " ".join(self.text.split("\nname:", 1)[0].replace("#", " ").split())
        page = self.page()
        for text in (head, page):
            for word in (
                "public repository",
                "the issue",
                "the branch",
                "the log",
                "failing check ids",
                "changed terms",
                "private repository",
            ):
                self.assertIn(word, text)
        self.assertLess(page.index("public repository"), page.index("github-actions-watch.yml"), "said before the setup")


if __name__ == "__main__":
    unittest.main()
