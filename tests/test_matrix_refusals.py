"""XC-219: one test per refusal path, each through the tool that owns the rule."""
from __future__ import annotations

import email.message
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))
import auto_listing as AL  # noqa: E402
import discover_rows as D  # noqa: E402
import matrix_rows as MR  # noqa: E402
import url_run as U  # noqa: E402
from x402conf.pacing import Pacer  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_auto_listing as TAL  # noqa: E402
import test_matrix_rows as TMR  # noqa: E402

PUBLIC = ["93.184.215.14"]


class Refusals(unittest.TestCase):
    def test_consent_missing_is_refused_by_the_row_form(self):
        body = TMR.body().replace("- [X] I'm authorised", "- [ ] I'm authorised")
        row, _, bad = MR.from_issue(body, TMR.ISSUE, "2026-12-15")
        self.assertTrue(any("consent not given" in b for b in bad), bad)

    def test_signer_not_the_reusable_workflow_is_refused_by_auto_listing(self):
        root, commit = TAL.make_root()
        self.addCleanup(__import__("shutil").rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        doc = TAL.verified(commit, TAL.run_doc(commit), signer="project-workflow")
        bad = AL.eligibility(TAL.row_doc(), doc, pin, commit, root)
        self.assertTrue(any("project's own workflow" in b for b in bad), bad)

    def test_signed_at_a_commit_in_no_accepted_entry(self):
        root, commit = TAL.make_root()
        self.addCleanup(__import__("shutil").rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        doc = TAL.verified(commit, TAL.run_doc(commit), signer_digest="b" * 40)
        bad = AL.eligibility(TAL.row_doc(), doc, pin, commit, root)
        self.assertTrue(any("another commit" in b for b in bad), bad)

    def test_a_failing_check_is_refused(self):
        root, commit = TAL.make_root()
        self.addCleanup(__import__("shutil").rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        doc = TAL.verified(commit, TAL.run_doc(commit, results={"P1": {"status": "fail"}}))
        self.assertEqual(AL.eligibility(TAL.row_doc(), doc, pin, commit, root),
                         ["not listed: a check failed; results go to the project privately"])

    def test_no_ownership_proof_in_url_mode_stops_after_the_manifest(self):
        seen = []
        manifest = json.dumps({"repository": "github.com/someone/else", "resources": []}).encode()
        class Resp:
            status = 200
            headers = email.message.Message()
            def __init__(self, body):
                self._b = io.BytesIO(body)
            def read(self, n=-1):
                return self._b.read(n)
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        def opener(req, *a, **k):
            seen.append(req.full_url)
            return Resp(manifest)
        pacer = Pacer(5, 8, log=io.StringIO(), clock=lambda: 0.0, sleep=lambda s: None, wall=lambda: 0.0)
        doc = U.run("https://api.example.com/paid", consent={"listing", "unpaid_live"}, repository="acme/paid-api",
                    opener=opener, resolve=lambda h: PUBLIC, pacer=pacer)
        self.assertFalse(doc["ownership"]["proven"])
        self.assertEqual(doc["ownership"]["result"], "ownership not proven")
        self.assertEqual(len(seen), 1)
        self.assertFalse(doc["eligible"])

    def test_a_private_or_loopback_host_is_refused_before_any_request(self):
        for url in ("https://localhost/paid", "http://api.example.com/paid"):
            doc = U.run(url, consent={"listing", "unpaid_live"}, repository="acme/paid-api",
                       opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("request sent")),
                       resolve=lambda h: ["127.0.0.1"])
            self.assertIn("refused", doc)
            self.assertEqual(doc["requests"], [])

    def test_a_mainnet_id_in_container_mode_is_refused(self):
        root, commit = TAL.make_root()
        self.addCleanup(__import__("shutil").rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        row = TAL.row_doc()
        row["networks"] = ["eip155:8453"]
        doc = TAL.verified(commit, TAL.run_doc(commit, networks=["eip155:8453"]))
        bad = AL.eligibility(row, doc, pin, commit, root)
        self.assertTrue(any("mainnet network id" in b and "url mode" in b for b in bad), bad)

    def test_a_post_without_consent_or_a_signature_header_in_url_mode_is_refused(self):
        root, commit = TAL.make_root()
        self.addCleanup(__import__("shutil").rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        row = TAL.url_row() if hasattr(TAL, "url_row") else TAL.row_doc()
        row = {**row, "networks": ["eip155:8453"], "consent": {**row["consent"], "unpaid_live": True}}
        run = TAL.run_doc(commit, mode="url", consent={**TAL.CONSENT, "unpaid_live": True},
                          networks=["eip155:8453"], requests=[{"method": "POST", "url": "https://example.com/paid"}],
                          endpoint="https://example.com/paid")
        doc = TAL.verified(commit, run)
        bad = AL.eligibility(row, doc, pin, commit, root)
        self.assertTrue(any("sent a POST" in b for b in bad), bad)
        with self.assertRaises(U.Forbidden):
            U.guarded(lambda req, *a, **k: None, "https://api.example.com/paid")(
                __import__("urllib.request", fromlist=["Request"]).Request(
                    "https://api.example.com/paid", headers={"PAYMENT-SIGNATURE": "x"}))

    def test_a_repository_with_the_topic_but_no_run_writes_nothing(self):
        root = tempfile.mkdtemp(prefix="xc219-")
        self.addCleanup(__import__("shutil").rmtree, root, True)
        os.makedirs(os.path.join(root, "matrix", "rows"))
        facts = {"repos": [{"full_name": "acme/demo", "id": 1, "topics": ["x402-conformance"],
                            "default_branch": "main", "html_url": "https://github.com/acme/demo"}],
                 "runs": {"acme/demo": []}, "artifacts": {}}
        rec = D.discover(root, facts, "2026-12-15")
        self.assertEqual(rec["prs"], [])

    def test_a_slug_that_does_not_match_the_repository_writes_nothing(self):
        root = tempfile.mkdtemp(prefix="xc219-")
        self.addCleanup(__import__("shutil").rmtree, root, True)
        os.makedirs(os.path.join(root, "matrix", "rows"))
        rj = {"row": "other--slug", "results": {"P1": {"status": "pass"}}, "consent": TAL.CONSENT,
              "type": "server", "row_type": "merchant-paid-api", "networks": ["eip155:84532"], "version": "1.0.0"}
        facts = {"repos": [{"full_name": "acme/demo", "id": 1, "topics": ["x402-conformance"],
                            "default_branch": "main", "html_url": "https://github.com/acme/demo"}],
                 "runs": {"acme/demo": [{"id": 1, "status": "completed", "head_branch": "main",
                                         "path": D.CALLER_DEFAULT, "updated_at": "2026-12-01T00:00:00Z"}]},
                 "artifacts": {"1": {"expired": False, "verified": {"ok": True, "signer": "suite-workflow",
                                                                    "run_json": rj}}}}
        rec = D.discover(root, facts, "2026-12-15")
        self.assertEqual(rec["prs"], [])


if __name__ == "__main__":
    unittest.main()
