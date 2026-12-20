"""XC-215: GET-LISTED snippets, content, generated page, passing job summary and older routes."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import agent_surface as AS  # noqa: E402
import maintainer_run as M  # noqa: E402
import matrix_rows as MR  # noqa: E402

MD = os.path.join(ROOT, "docs", "GET-LISTED.md")


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def load_yaml(text: str):
    try:
        import yaml
        return yaml.safe_load(text)
    except ImportError:
        code = ("import json,sys,yaml;d=yaml.safe_load(sys.stdin.read());"
                "d['on']=d.pop(True,d.get('on')) if isinstance(d,dict) else None;print(json.dumps(d))")
        p = subprocess.run(["/usr/bin/python3", "-c", code], input=text, capture_output=True, text=True, check=True)
        return json.loads(p.stdout)


def snippets() -> list[str]:
    return re.findall(r"```yaml\n(.*?)```", read("docs/GET-LISTED.md"), re.S)


class Snippets(unittest.TestCase):
    def test_every_snippet_parses_and_calls_the_workflow_with_declared_inputs_and_four_triggers(self):
        conformance = load_yaml(read(".github/workflows/conformance.yml"))
        declared = set((conformance.get("on") or conformance.get(True) or conformance.get("true"))["workflow_call"]["inputs"])
        blocks = snippets()
        self.assertGreaterEqual(len(blocks), 3)
        for block in blocks:
            doc = load_yaml(block)
            on = doc.get("on") or doc.get(True) or doc.get("true")
            self.assertEqual(set(on), {"push", "release", "schedule", "workflow_dispatch"})
            self.assertIn("main", on["push"]["branches"])
            job = next(iter(doc["jobs"].values()))
            tag = AS.major_tag(AS.tree_version(ROOT))  # XC-297: the tree's major, not a literal
            self.assertEqual(job["uses"], f"atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{tag}")
            with_ = job.get("with", {})
            self.assertLessEqual(set(with_), declared)
            self.assertIn("row", with_)
            self.assertIn("consent", with_)

    def test_each_mode_has_a_snippet_with_valid_consent(self):
        blocks = snippets()
        modes = [load_yaml(b)["jobs"][next(iter(load_yaml(b)["jobs"]))]["with"].get("mode") for b in blocks]
        self.assertIn("container", modes)
        self.assertIn("url", modes)
        for block in blocks:
            w = load_yaml(block)["jobs"][next(iter(load_yaml(block)["jobs"]))]["with"]
            words = set(str(w["consent"]).split(","))
            self.assertLessEqual({"listing", "data_license", "testnet_only", "badge"}, words)
            if w.get("mode") == "url":
                self.assertIn("unpaid_live", words)
                self.assertIn("url", w)

    def test_facilitator_and_resource_server_blocks_are_present(self):
        types = [load_yaml(b)["jobs"][next(iter(load_yaml(b)["jobs"]))]["with"].get("type") for b in snippets()]
        self.assertIn("server", types)
        self.assertIn("facilitator", types)


class Content(unittest.TestCase):
    def setUp(self):
        self.md = read("docs/GET-LISTED.md")

    def test_three_steps_and_never_done_and_leave(self):
        for word in ("Step 1", "Step 2", "Step 3", "x402-conformance", "topic", "push"):
            self.assertIn(word.lower(), self.md.lower())
        self.assertIn("What is never done", self.md)
        self.assertIn("No payment", self.md)
        self.assertIn("How to leave", self.md)

    def test_five_faq_answers_are_present(self):
        faq = self.md.split("## FAQ", 1)[1]
        questions = re.findall(r"\*\*(.+?)\*\*", faq)
        self.assertEqual(len(questions), 5)
        joined = faq.lower()
        for phrase in ("mainnet-only", "monorepo", "private repository", "60 days", "artifact"):
            self.assertIn(phrase, joined)

    def test_site_page_is_generated_from_the_markdown(self):
        html = read("docs/site/get-listed/index.html")
        self.assertEqual(html, MR.get_listed_page(ROOT))
        self.assertIn("<h1>Get listed in the x402-conformance matrix</h1>", html)
        tag = AS.major_tag(AS.tree_version(ROOT))  # XC-297
        self.assertIn(f"<code>atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{tag}</code>", html)


class JobSummary(unittest.TestCase):
    def summary(self, results: dict) -> str:
        d = Path(tempfile.mkdtemp(prefix="xc215-"))
        p = d / "s.md"
        M.write_job_summary({"GITHUB_STEP_SUMMARY": str(p)}, results)
        return p.read_text(encoding="utf-8")

    def test_passing_summary_says_when_proposed_and_listed_and_links_the_form(self):
        text = self.summary({"P1": {"status": "pass"}})
        self.assertIn("Passed every check it ran", text)
        self.assertIn("within about two hours", text)
        self.assertIn("24 hours later", text)
        self.assertIn("template=matrix-row.yml", text)
        self.assertIn("Add my row", text)
        self.assertNotIn("Not listed from this run", text)

    def test_failing_summary_is_the_fix_list_and_not_the_passing_text(self):
        text = self.summary({"P1": {"status": "fail"}})
        self.assertIn("Not listed from this run; fix these and push again.", text)
        self.assertNotIn("Passed every check it ran", text)


class OlderRoutes(unittest.TestCase):
    def test_both_older_templates_start_with_the_line(self):
        for rel in ("docs/templates/x402-conformance.yml", "docs/templates/x402-conformance-notify.yml"):
            first = read(rel).splitlines()[0]
            self.assertEqual(first, "Older route, still supported: see GET-LISTED.md")

    def test_get_listed_documents_the_older_routes(self):
        md = read("docs/GET-LISTED.md")
        self.assertIn("## Older routes", md)
        self.assertIn("x402-conformance-notify.yml", md)
        self.assertIn("x402-conformance.yml", md)


if __name__ == "__main__":
    unittest.main()
