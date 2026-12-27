"""XC-222: the caller's job summary names each failed check with its FIXES.md link, and nothing goes to our side."""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import maintainer_run as M  # noqa: E402
from x402conf import harness as H  # noqa: E402

OFFER = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"},
         "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                      "payTo": "0x000000000000000000000000000000000000dEaD", "maxTimeoutSeconds": 300,
                      "extra": {"name": "USDC", "version": "2"}}]}


def raw_check(name: str, ok: bool) -> dict[str, Any]:
    return {"check": name, "pass": ok, "severity": "error", "detail": {}}


def root_with_project() -> Path:
    root = Path(tempfile.mkdtemp(prefix="xc222-"))
    (root / "project" / "demo").mkdir(parents=True)
    return root


def run_self(root: Path, out: str, summary: Path, files: dict[str, Any], **env: str) -> int:
    private = Path(tempfile.mkdtemp(prefix="xc222-tmp-"))
    e = {"RUNNER_TEMP": str(private), "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(root / "gh-out"),
         **env}
    return M.self_run(["package", "--row", "demo", "--base", "project", "--path", "demo", "--type", "server",
                       "--runtime", "python", "--start", "python3 server.py", "--port", "4020", "--out", out,
                       "--root", str(root)], e, grade=lambda plan, p: (files, OFFER))


class FixLinks(unittest.TestCase):
    def setUp(self) -> None:
        self.root = root_with_project()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.summary = self.root / "summary.md"

    def test_failing_run_summary_names_each_failed_check_with_its_fix_link(self) -> None:
        files = {"resource-402.json": {"results": [{"target": "http://127.0.0.1:4020/paid", "checks": [
            raw_check(H.P1, False), raw_check(H.P2, True), raw_check(H.P4, False)]}]}}
        rc = run_self(self.root, "x402run", self.summary, files)
        self.assertEqual(rc, 0)
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn("P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)", text)
        self.assertIn(M.FIXES + "p1", text)
        self.assertIn("P4 every accepts[] entry has the required fields with valid types (V2 5.1.2; V1 5.1)", text)
        self.assertIn(M.FIXES + "p4", text)
        self.assertIn("Not listed from this run; fix these and push again.", text)
        self.assertNotIn("P2 the PaymentRequired object", text)

    def test_passing_run_summary_names_no_failed_check(self) -> None:
        files = {"resource-402.json": {"results": [{"target": "http://127.0.0.1:4020/paid", "checks": [
            raw_check(H.P1, True), raw_check(H.P2, True)]}]}}
        self.assertEqual(run_self(self.root, "x402run", self.summary, files), 0)
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn("passed", text.lower())
        self.assertNotIn("Not listed from this run", text)
        self.assertNotRegex(text, r"(FIXES\.md|/fixes/[\d.]+/)#")

    def test_url_mode_failing_run_summary_names_the_failed_check(self) -> None:
        e = {"RUNNER_TEMP": str(self.root), "GITHUB_STEP_SUMMARY": str(self.summary),
             "X402_CONSENT": "unpaid_live", "GITHUB_REPOSITORY": "atsp-protocol/demo"}

        def runner(url: str, *, consent: set[str], repository: str) -> dict[str, Any]:
            del url, consent, repository
            return {"ownership": {"proven": True, "result": "ownership proven"},
                    "checks": [raw_check(H.P1, False), raw_check(H.P2, True)],
                    "offer": OFFER, "networks": ["eip155:84532"], "requests": []}
        rc = M.self_run(["package", "--row", "demo", "--base", "project", "--path", "demo", "--type", "server",
                         "--runtime", "python", "--start", "python3 server.py", "--port", "4020", "--out", "x402run",
                         "--root", str(self.root), "--mode", "url", "--url", "https://example.com/paid"], e,
                        url_runner=runner)
        self.assertEqual(rc, 0)
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn("P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)", text)
        self.assertIn(M.FIXES + "p1", text)
        self.assertIn("Not listed from this run; fix these and push again.", text)


class AnchorsResolve(unittest.TestCase):
    def test_every_fix_link_in_the_summary_resolves_to_docs_fixes(self) -> None:
        ids = [str(e["id"]) for e in json.loads((ROOT / "docs" / "check-ids.json").read_text())["checks"]]
        d = Path(tempfile.mkdtemp(prefix="xc222a-"))
        self.addCleanup(shutil.rmtree, d, True)
        summary = d / "summary.md"
        M.write_job_summary({"GITHUB_STEP_SUMMARY": str(summary)}, {cid: {"status": "fail"} for cid in ids})
        text = summary.read_text(encoding="utf-8")
        links = re.findall(r"(?:docs/FIXES\.md|/fixes/[\d.]+/)#([a-z0-9]+)", text)
        self.assertTrue(links)
        heads = {m.group(1).lower() for m in re.finditer(r"^##\s+([A-Za-z0-9]+)\s*$",
                                                         (ROOT / "docs" / "FIXES.md").read_text(encoding="utf-8"),
                                                         re.M)}
        self.assertEqual(sorted(set(links) - heads), [])


class NothingOnOurSide(unittest.TestCase):
    def setUp(self) -> None:
        self.root = root_with_project()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.summary = self.root / "summary.md"

    def test_the_run_contacts_nobody_at_github_com_atsp_protocol(self) -> None:
        calls: list[str] = []

        def opener(req: Any, *a: Any, **kw: Any) -> Any:
            calls.append(req.full_url if hasattr(req, "full_url") else str(req))
            raise AssertionError("the run sent a request: " + calls[-1])
        files = {"resource-402.json": {"results": [{"target": "http://127.0.0.1:4020/paid", "checks": [
            raw_check(H.P1, False)]}]}}
        with mock.patch("urllib.request.urlopen", side_effect=opener):
            self.assertEqual(run_self(self.root, "x402run", self.summary, files), 0)
        self.assertEqual([c for c in calls if "github.com/atsp-protocol" in c], [])
        self.assertEqual(calls, [])

    def test_the_run_writes_nothing_outside_its_output_folder(self) -> None:
        files = {"resource-402.json": {"results": [{"target": "http://127.0.0.1:4020/paid", "checks": [
            raw_check(H.P1, True)]}]}}
        other = Path(tempfile.mkdtemp(prefix="xc222s-"))
        self.addCleanup(shutil.rmtree, other, True)
        summary = other / "summary.md"
        before = {str(p.relative_to(self.root)) for p in self.root.rglob("*")}
        self.assertEqual(run_self(self.root, "x402run", summary, files), 0)
        after = {str(p.relative_to(self.root)) for p in self.root.rglob("*")}
        self.assertEqual(after - before, {"x402run", "x402run/run.json"})
        self.assertEqual(sorted(p.name for p in self.root.rglob("*") if p.is_file() and "x402run" not in p.parts),
                         [])


if __name__ == "__main__":
    unittest.main()
