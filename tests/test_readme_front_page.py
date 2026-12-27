"""XC-292: a lean README front page. At most 120 lines beside the project rows of its
matrix table; every heading of the README as it stood when the task was signed
is one link away, on a page that holds the same heading; the research, private-pipeline and advisory lines stay; the
front page has its five parts. Nothing was deleted: the old sections moved, unchanged, to docs/GUIDE.md."""
from __future__ import annotations

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from agent_surface import major_tag, tree_version  # noqa: E402

REPO = "https://github.com/atsp-protocol/x402-conformance"

# The headings of README.md at main 7f31e2d, when XC-292 was signed: fixed here, never read from git at run time.
OLD_HEADINGS = [
    "x402 Conformance",
    "60-second quickstart",
    "Security research and confidential assessments",
    "Who should use this",
    "What it catches",
    "Install",
    "CLI",
    "GitHub Action",
    "x402 Conformance: pass",
    "Results",
    "Devnet, 2026-10-20, F1-F6 over real `/verify` and `/settle`",
    "Conformance matrix",
    "Roadmap",
    "How this repo is verified",
    "Add the badge",
    "Who uses it",
    "Safety",
    "Security",
    "Contributing",
    "Licence",
]


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def links(text: str) -> list[str]:
    return re.findall(r"\]\((https?://[^)\s]+)\)", text)


def own_lines(readme: str) -> int:
    """The lines of the page, the project rows of its matrix table not counted: a page with many projects isn't a long one."""
    block = readme[readme.index("<!-- matrix:start -->"):readme.index("<!-- matrix:end -->")].splitlines()
    table = [ln for ln in block if ln.startswith("|")]
    return len(readme.splitlines()) - len(table[2:])


class ReadmeFrontPage(unittest.TestCase):
    def test_the_readme_is_at_most_120_lines(self) -> None:
        self.assertLessEqual(own_lines(read("README.md")), 120)

    def test_every_heading_of_the_old_readme_is_one_link_away(self) -> None:
        """Each old heading is on the README itself, or on a page of this repository the README links."""
        readme = read("README.md")
        pages = {u[len(f"{REPO}/blob/main/"):].split("#")[0] for u in links(readme) if u.startswith(f"{REPO}/blob/main/")}
        pages = sorted(p for p in pages if p.endswith(".md") and os.path.exists(os.path.join(ROOT, p)))
        for h in OLD_HEADINGS:
            pattern = rf"(?m)^#{{1,4}} {re.escape(h)}$"
            where = [p for p in ["README.md", *pages] if re.search(pattern, read(p))]
            self.assertTrue(where, f"'{h}' is on no page one link from the README")

    def test_the_research_pipeline_and_advisory_lines_stay(self) -> None:
        readme = read("README.md")
        sec = readme[readme.index("## Security research and confidential assessments"):]
        sec = sec[:sec.index("\n## ", 1)]
        for phrase in ("privately first", "coordinated disclosure", "written permission", "private checks",
                       "custom private runs and advisory work", "basic run stays free"):
            self.assertIn(phrase, sec.replace("\n", " ").lower(), phrase)
        self.assertIn(f"{REPO}/blob/main/docs/GUIDE.md#security-research-and-confidential-assessments", sec)
        guide = read("docs/GUIDE.md")
        self.assertIn("Behind the public checks is a security research pipeline run through coordinated disclosure.", guide)

    def test_the_front_page_has_its_five_parts(self) -> None:
        readme = read("README.md")
        for part in ("## 60-second quickstart", "## For agents", "## What it checks", "## Get listed", "## Install"):
            self.assertIn(part, readme)
        # The Action's major tag follows the tree's version (XC-297): @v1 on 1.x, @v2 from 2.0.0.
        uses = f"uses: atsp-protocol/x402-conformance@{major_tag(tree_version(ROOT))}"
        for agent in ("AGENTS.md", "llms.txt", "x402-conformance-mcp", uses):
            self.assertIn(agent, readme)
        self.assertIn("<!-- matrix:start -->", readme)
        self.assertIn("https://atsp-protocol.github.io/x402-conformance/get-listed/", readme)

    def test_the_agents_section_introduces_the_machine_readable_workflow(self) -> None:
        """The workflow file is named first, with one line a user gives an agent; that address is one the site serves."""
        readme = read("README.md")
        part = readme[readme.index("## For agents"):readme.index("## What it checks")]
        site = "https://atsp-protocol.github.io/x402-conformance/agent/adopt.json"
        self.assertIn(f"> Follow {site} to add x402-conformance to this project.", part)
        self.assertLess(part.index("agent/adopt.json"), part.index("AGENTS.md"))
        for path in ("agent/adopt.json", "agent/index.json", "agent/schemas/adopt.schema.json"):
            self.assertIn(f"{REPO}/blob/main/{path}", part)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, path)), path)
        self.assertIn("cp -r agent/. docs/site/agent/", read(".github/workflows/pages.yml"), "the site serves agent/")
        # what the section says of the workflow is what the file says
        adopt = json.loads(read("agent/adopt.json"))
        self.assertIn("merge", adopt["autonomy"]["requires_human"])
        self.assertIn("lists nothing", adopt["paths"]["ci"])
        self.assertIn("second pull request", adopt["paths"]["listing"])

    def test_the_quickstart_names_the_checks_the_demo_grades(self) -> None:
        from x402conf import cli, spec  # noqa: PLC0415
        line = next(ln for ln in read("README.md").splitlines() if ln.startswith("pipx run ") and "x402conf demo" in ln)
        said = {f"{f}{n}" for f, a, b in re.findall(r"([SP])(\d+)-[SP](\d+)", line) for n in range(int(a), int(b) + 1)}
        said |= set(re.findall(r"\bP\d+\b(?!-)", line))
        graded = {i for i in spec.CATALOG if i[0] in "SP" and i != "S5" and cli.RUNS["demo"](i)}
        self.assertEqual(said & set(spec.CATALOG), graded, "S5 is part of the offline self-test")

    def test_every_catalogue_check_is_named_on_the_front_page(self) -> None:
        from x402conf import spec  # noqa: PLC0415
        readme = read("README.md")
        missing = [c for c in spec.CATALOG if not re.search(rf"(?<![A-Za-z0-9]){re.escape(c)}(?![0-9a-z])", readme)]
        self.assertEqual(missing, [], "add these to the families table")


if __name__ == "__main__":
    unittest.main()
