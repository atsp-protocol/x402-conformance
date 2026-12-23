"""XC-396: a project signs its own report in its own CI, and anybody can check that signature.

GitHub's signing service can't be asked from a test, so the Action's steps are read from action.yml and the one before the
signature is run as it stands there. `gh` is a stand-in that answers as gh 2.92.0 did on 23 Dec 2026 for a file GitHub's own
CLI project had signed, and for one byte more, another repository and another commit: the same members, the same words."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from x402conf import cli
from x402conf import signed_report as SR

ROOT = Path(__file__).resolve().parent.parent
REPO, COMMIT = "acme/shop", "2f28d66fec4786d7e0fe6e549407932b73435b81"
FAKE_GH = '''#!/usr/bin/env python3
import hashlib, json, os, sys
a = sys.argv[1:]
assert a[:2] == ["attestation", "verify"] and a[a.index("--format") + 1] == "json", a
s = json.load(open(os.environ["FAKE_SIGNED"]))
def end(msg):
    sys.stderr.write("\\nError: " + msg + "\\n"); sys.exit(1)
if s.get("silent"): sys.exit(4)
sha = hashlib.sha256(open(a[2], "rb").read()).hexdigest()
if not s.get("lies"):
    if a[a.index("--repo") + 1] != s["repo"]: end("HTTP 404: Not Found (https://api.github.com/repos/x/attestations)")
    if sha != s["sha"]: end("no attestations found")
    if "--deny-self-hosted-runners" in a and s["runner"] != "github-hosted":
        end("expected RunnerEnvironment to be github-hosted, got " + s["runner"])
u = "https://github.com/" + s["repo"]
cert = {"issuer": "https://token.actions.githubusercontent.com", "runnerEnvironment": s["runner"], "sourceRepositoryURI": u,
        "sourceRepositoryDigest": s["commit"], "buildSignerURI": u + "/.github/workflows/release.yml@refs/tags/v1.2.0"}
print(json.dumps([{"attestation": {}, "verificationResult": {"signature": {"certificate": cert},
      "statement": {"predicateType": "https://slsa.dev/provenance/v1",
                    "subject": [{"name": "other", "digest": {"sha256": "0" * 64}},
                                {"name": "r", "digest": {"sha256": s["sha"]}}]}}}]))
'''


def report(failed: bool = False) -> dict[str, Any]:
    checks = [{"check": "P1 paid route answers 402", "pass": not failed}, {"check": "P4 amount", "pass": True}]
    return cli.make_report("resource-402", "http://127.0.0.1:4020/paid", checks)


def action() -> dict[str, Any]:
    import yaml
    return dict(yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8")))


class Sign(unittest.TestCase):
    def setUp(self) -> None:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.steps = action()["runs"]["steps"]
        self.choose = next(s for s in self.steps if s.get("id") == "sign-report")

    def step(self, files: dict[str, Any], asked: set[str] | None = None) -> tuple[int, str, list[str]]:
        """Run the Action's own step on these results files, all of them asked for unless `asked` names fewer: its exit code,
        its words, and the files it hands on."""
        res = self.d / "x402-conformance"
        res.mkdir(exist_ok=True)
        for name, doc in files.items():
            (res / name).write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        out = self.d / "out"
        out.write_text("")
        env = {"PATH": os.path.dirname(sys.executable) + ":" + os.environ["PATH"], "PYTHONPATH": str(ROOT / "src"),
               "X402C_DIR": "x402-conformance", "GITHUB_OUTPUT": str(out)}
        env |= {word: str(name in (files if asked is None else asked)).lower() for name, word in SR.RESULTS.items()}
        self.assertEqual(set(self.choose["env"]), {"PYTHONPATH", "X402C_DIR", *SR.RESULTS.values()})
        summary = next(s for s in self.steps if s.get("id") == "summary")["env"]
        self.assertEqual({w: self.choose["env"][w] for w in SR.RESULTS.values()}, {w: summary[w] for w in SR.RESULTS.values()})
        p = subprocess.run(["bash", "-eo", "pipefail", "-c", self.choose["run"]], cwd=self.d, env=env, capture_output=True,
                           text=True)
        m = re.fullmatch(r"(?s)reports<<(\w+)\n(.*)\n\1\n", out.read_text())
        return p.returncode, p.stdout + p.stderr, m[2].split("\n") if m else []

    def test_with_sign_report_the_report_file_itself_is_the_signed_subject(self) -> None:
        doc = json.dumps(report())
        rc, said, files = self.step({"resource-server.json": doc, "live.json": report(), "offline.json": {"results": {}}})
        self.assertEqual((rc, files), (0, ["x402-conformance/live.json", "x402-conformance/resource-server.json"]), said)
        self.assertEqual((self.d / files[1]).read_text(encoding="utf-8"), doc, "not a byte of it changes")
        sign = self.steps[self.steps.index(self.choose) + 1]
        self.assertRegex(sign["uses"], r"^actions/attest-build-provenance@v\d+$")
        self.assertEqual(sign["with"], {"subject-path": "${{ steps.sign-report.outputs.reports }}"})
        self.assertEqual(sign["if"], "always() && inputs.sign-report == 'true' && steps.sign-report.outputs.reports != ''")

    def test_without_it_nothing_is_signed_and_no_permission_is_asked(self) -> None:
        self.assertEqual(action()["inputs"]["sign-report"]["default"], "false")
        for s in self.steps:
            if "attest-build-provenance" in str(s.get("uses")) or s is self.choose:
                self.assertRegex(s["if"], r"inputs\.(sign-report|attest) == 'true'")
        import yaml
        for name in ("github-actions.yml", "github-actions-probe.yml"):
            text = (ROOT / "agent/templates" / name).read_text(encoding="utf-8")
            self.assertNotIn("sign-report", text)
            self.assertEqual(yaml.safe_load(text)["permissions"], {"contents": "read"}, name)

    def test_a_report_with_a_failed_check_is_signed_as_it_is(self) -> None:
        rc, said, files = self.step({"resource-402.json": report(failed=True)})
        self.assertEqual((rc, files), (0, ["x402-conformance/resource-402.json"]), said)
        self.assertTrue(self.choose["if"].startswith("always() && "), "the step before it ends red when a check failed")
        order = [s.get("id") for s in self.steps]
        self.assertLess(order.index("summary"), order.index("sign-report"))

    def test_a_report_without_the_evidence_block_is_refused(self) -> None:
        good, bare, part = report(), report(), report()
        del bare["evidence"]
        del part["evidence"]["catalogue_sha256"]
        for doc, why in ((bare, "no evidence block"), (part, "no catalogue_sha256"), ("{\"half", "not JSON")):
            rc, said, files = self.step({"resource-server.json": doc, "live.json": good})
            self.assertEqual((rc, files), (1, []), said)
            self.assertIn("::error", said)
            self.assertIn(why, said)
        self.assertIn("asked for no report", self.step({}, set())[1])

    def test_a_report_of_an_earlier_run_in_the_same_folder_is_not_signed(self) -> None:
        both = {"resource-server.json": report(), "live.json": report()}
        rc, said, files = self.step(both, asked={"live.json"})
        self.assertEqual((rc, files), (0, ["x402-conformance/live.json"]), said)
        self.assertIn("::warning title=x402 Conformance::sign-report: resource-server.json is not of this run", said)
        rc, said, files = self.step(both, asked={"live.json", "resource-402.json"})
        self.assertEqual((rc, files), (1, []), said)
        self.assertIn("resource-402.json: this run was asked for it and left none", said)

    def test_the_first_step_clears_what_an_earlier_run_left(self) -> None:
        # else a step that fails before its own check ran (no Python, no Node, no network) leaves the last run's file to sign
        clear = next(s for s in self.steps if s["name"].startswith("No report of an earlier run"))
        self.assertEqual(clear["if"], "inputs.sign-report == 'true'")
        self.assertIs(self.steps[0], clear, "before anything that can fail")
        # it asks for the same three things, in the same words, as the step that signs
        signs = next(s for s in self.steps if s.get("id") == "sign-report")
        wants = {k: v for k, v in signs["env"].items() if k.startswith("X402C_WANT_")}
        self.assertEqual({k: v for k, v in clear["env"].items() if k.startswith("X402C_WANT_")}, wants)
        self.assertEqual(len(wants), len(SR.RESULTS))
        res, other = self.d / "x402-conformance", ["mine.json", "offline.json"]
        res.mkdir()
        file = {"X402C_WANT_LIVE": "live.json", "X402C_WANT_402": "resource-402.json",
                "X402C_WANT_PROBE": "resource-server.json"}
        self.assertEqual(set(file.values()), set(SR.RESULTS))
        for asked in (set(file), {"X402C_WANT_402"}, {"X402C_WANT_LIVE", "X402C_WANT_PROBE"}, set()):
            with self.subTest(asked=sorted(asked)):
                for name in (*SR.RESULTS, *other):
                    (res / name).write_text("{}", encoding="utf-8")
                subprocess.run(["bash", "-eo", "pipefail", "-c", clear["run"]], cwd=self.d, check=True, env={
                    "PATH": os.environ["PATH"], "X402C_DIR": "x402-conformance",
                    **{k: "true" if k in asked else "false" for k in file}})
                # a job may use the Action twice: what this run isn't asked for is another one's report and stays
                self.assertEqual({p.name for p in res.iterdir()}, {*other, *(file[k] for k in set(file) - asked)})

    def test_the_docs_say_what_becomes_public_before_the_input_is_shown(self) -> None:
        page = (ROOT / "docs/USING.md").read_text(encoding="utf-8")
        text = page.split("## Sign your own report\n", 1)[1].split("\n## ", 1)[0]
        public = text.index("First, what becomes public")
        self.assertLess(public, text.index("sign-report"))
        for word in ("can't be taken back", "repository's name", "the workflow", "the commit", "the hash", "is not published"):
            self.assertIn(word, " ".join(text[public:text.index("sign-report")].split()))
        about = " ".join(action()["inputs"]["sign-report"]["description"].split())
        self.assertIn("WHAT BECOMES PUBLIC", about)
        self.assertIn("can't be taken back", about)
        self.assertIn("no certification", " ".join(text.split()))


class VerifySignature(unittest.TestCase):
    def setUp(self) -> None:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.report = self.d / "resource-server.json"
        self.report.write_text(json.dumps(report()), encoding="utf-8")
        gh = self.d / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(0o755)
        self.signed()

    def signed(self, **other: Any) -> None:
        sha = hashlib.sha256(self.report.read_bytes()).hexdigest()
        what = {"repo": REPO, "commit": COMMIT, "sha": sha, "runner": "github-hosted", **other}
        (self.d / "signed.json").write_text(json.dumps(what), encoding="utf-8")

    def ask(self, *more: str, repo: str = REPO, path: str | None = None) -> tuple[int, str]:
        env = {"PATH": path if path is not None else f"{self.d / 'bin'}:{os.environ['PATH']}",
               "FAKE_SIGNED": str(self.d / "signed.json")}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            rc = cli.main(["evidence", "verify-signature", str(self.report), "--repo", repo, *more])
        return rc, out.getvalue()

    def refused(self, got: tuple[int, str], why: str) -> None:
        self.assertEqual(got[0], 1, got[1])
        self.assertTrue(got[1].startswith("not verified: "), got[1])
        self.assertIn(why, got[1])
        self.assertNotRegex(got[1], r"(?m)^verified")

    def test_a_signed_report_passes_and_names_repository_commit_and_workflow(self) -> None:
        rc, said = self.ask()
        self.assertEqual(rc, 0, said)
        for word in ("verified: exactly this file", REPO, COMMIT, f"{REPO}/.github/workflows/release.yml@refs/tags/v1.2.0"):
            self.assertIn(word, said)
        self.assertEqual(self.ask("--commit", COMMIT)[0], 0)
        self.signed(lies=True)                               # GitHub's names don't tell upper case from lower
        self.assertEqual(self.ask(repo="Acme/Shop")[0], 0)

    def test_a_report_changed_by_one_byte_fails(self) -> None:
        self.report.write_bytes(self.report.read_bytes() + b"\n")
        self.refused(self.ask(), "no attestations found")
        sha = "f" * 64
        self.signed(lies=True, sha=sha)                      # gh says yes, and names another file's hash
        self.refused(self.ask(), "names no signature over this file")

    def test_a_file_name_that_starts_with_a_dash_is_a_file_and_no_option(self) -> None:
        dashed = self.d / "--owner=mallory"
        dashed.write_bytes(self.report.read_bytes())
        env = {"PATH": f"{self.d / 'bin'}:{os.environ['PATH']}", "FAKE_SIGNED": str(self.d / "signed.json")}
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.d)
        with mock.patch.dict(os.environ, env):
            self.assertEqual(SR.verify_signature("--owner=mallory", REPO)[0], 0)

    def test_a_signature_from_another_repository_fails(self) -> None:
        self.refused(self.ask(repo="acme/other"), "HTTP 404")
        self.signed(lies=True, repo="mallory/shop")
        self.refused(self.ask(), "names no signature over this file")

    def test_with_a_commit_given_a_signature_at_another_commit_fails(self) -> None:
        other = "0" * 40
        self.refused(self.ask("--commit", other), f"signed at commit {COMMIT}, not at {other}")
        self.assertEqual(self.ask("--commit", "main")[0], 2)

    def test_the_commit_is_named_as_the_signatures_word(self) -> None:
        self.assertIn("The commit is the signature's word: the report itself names no commit of the project", self.ask()[1])
        self.assertNotIn(COMMIT, self.report.read_text(encoding="utf-8"))

    def test_a_signature_from_a_self_hosted_runner_fails(self) -> None:
        self.signed(runner="self-hosted")
        self.refused(self.ask(), "RunnerEnvironment")
        self.signed(runner="self-hosted", lies=True)
        self.refused(self.ask(), "on a runner that GitHub hosts")

    def test_without_the_gh_tool_it_says_not_verified_and_ends_above_zero(self) -> None:
        self.refused(self.ask(path=str(self.d)), "gh tool is not installed")
        self.signed(silent=True)
        self.refused(self.ask(), "It says: nothing")
        self.report.write_text("{}", encoding="utf-8")
        self.refused(self.ask(), "no report as the suite writes one")

    def test_the_answer_says_what_the_signature_does_not_prove(self) -> None:
        good = self.ask()[1]
        self.report.write_bytes(self.report.read_bytes() + b"\n")
        for said in (good, self.ask()[1], self.ask(path=str(self.d))[1]):
            self.assertIn("altered inside the project's own CI before they were signed", said)
            self.assertIn("behaves the same today", said)
            self.assertIn("no certification", said)


if __name__ == "__main__":
    unittest.main()
