"""XC-215: GET-LISTED snippets, content, generated page, passing job summary and older routes."""
from __future__ import annotations

import html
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


def tracked(*patterns: str) -> list[str]:
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", *patterns], capture_output=True, text=True, check=True).stdout
    return [f for f in out.split("\0") if f]


def fences(md: str) -> list[str]:
    """The code blocks of a Markdown page, without the page's own indentation."""
    return [re.sub(rf"(?m)^{m[1]}", "", m[2]) for m in re.finditer(r"(?ms)^( *)```[^\n`]*\n(.*?)^ *```$", md)]


def code_blocks(page: str) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", b)) for b in re.findall(r"(?s)<pre[^>]*>(.*?)</pre>", page)]


def wrong_lines(workflow: str, taken: set[str]) -> set[str]:
    """The lines at a workflow's left edge that are neither a comment, a document mark nor a key GitHub takes there."""
    edge = [line for line in workflow.split("\n") if re.match(r"[^\s#]", line) and line.strip() != "---"]
    return {line for line in edge if line.split(":")[0].strip("\"'") not in taken or ":" not in line}


class OlderRoutes(unittest.TestCase):
    def test_both_older_templates_start_with_the_line(self):
        for rel in ("docs/templates/x402-conformance.yml", "docs/templates/x402-conformance-notify.yml"):
            first = read(rel).splitlines()[0]
            self.assertEqual(first, "# Older route, still supported: see GET-LISTED.md")

    def test_every_workflow_we_hand_out_has_only_the_keys_github_takes(self):
        # GitHub refuses a workflow with any other key at its top. Read: the template files, the ones in agent/adopt.json, and
        # every code block of a page that is a whole workflow (it has a line "on:")
        taken = {"name", "run-name", "on", "permissions", "env", "defaults", "concurrency", "jobs"}
        texts = {rel: read(rel) for rel in tracked("*.yml", "*.yaml")}
        for rel, part in json.loads(read("agent/adopt.json"))["templates"].items():
            texts[f"agent/adopt.json {rel}"] = part["content"]
        for rel in tracked("*.md"):
            texts.update({f"{rel} #{n}": b for n, b in enumerate(fences(read(rel)), 1)})
        for rel in tracked("docs/site/*.html"):
            texts.update({f"{rel} #{n}": b for n, b in enumerate(code_blocks(read(rel)), 1)})
        flows = {k: t for k, t in texts.items() if re.search(r"^on:", t, re.M) and "\njobs:" in t}
        for one in ("docs/templates/x402-conformance.yml", "docs/templates/x402-conformance-notify.yml",
                    "docs/GET-LISTED.md #1", "docs/site/get-listed/index.html #3", "agent/adopt.json github-actions.yml"):
            self.assertIn(one, flows)
        bad = {k: sorted(x) for k, t in flows.items() if (x := wrong_lines(t, taken))}
        self.assertEqual(bad, {})
        # the two faults of 1.8.0 and 2.0.0, planted
        good = read("agent/templates/github-actions.yml")
        self.assertEqual(wrong_lines("Older route: see the page\n" + good, taken), {"Older route: see the page"})
        self.assertEqual(wrong_lines("yaml\n" + good, taken), {"yaml"})

    def test_a_code_block_of_the_page_is_the_guides_line_for_line(self):
        page, guide = code_blocks(read("docs/site/get-listed/index.html")), fences(read("docs/GET-LISTED.md"))
        self.assertGreaterEqual(len(page), 3)
        self.assertEqual(page, guide)

    def test_get_listed_documents_the_older_routes(self):
        md = read("docs/GET-LISTED.md")
        self.assertIn("## Older routes", md)
        self.assertIn("x402-conformance-notify.yml", md)
        self.assertIn("x402-conformance.yml", md)


if __name__ == "__main__":
    unittest.main()
