"""XC-464: the first command for a seller is the one with every check that fits, it says that it ends the server, and the
command answers to the package's name as well."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from x402conf import ci_file as CF

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import agent_surface  # noqa: E402

ON_PURPOSE = re.compile(r"\bends?\b[^.]{0,60}\bon purpose\b")
SHORTER = ("--full", "--retry", "--crash", "--browser", "--extended")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class Pages(unittest.TestCase):
    def says(self, text: str, where: str) -> None:
        self.assertRegex(" ".join(text.replace("#", " ").split()), ON_PURPOSE, where)

    def test_the_first_command_for_a_seller_uses_all_and_says_what_it_does(self) -> None:
        # what tools/agent_surface.py writes; its own --check holds the committed files to it
        made = agent_surface.build(str(ROOT))
        seller = next(line for line in made["docs/site/llms.txt"].split("\n- **") if line.startswith("Seller."))
        self.assertIn(' probe --resource http://127.0.0.1:<PORT>/<PAID_ROUTE> --start "<COMMAND>" --all --out result.json`',
                      seller)
        self.says(seller, "llms.txt")
        first = json.loads(made["agent/index.json"])["start_here"][0]
        self.assertEqual((first["for"], first["command"].count("--all")), ("seller", 1))
        self.assertEqual([f for f in SHORTER if f in first["command"]], [])
        self.says(first["use"], "agent/index.json")
        # the adoption path: its own run, the workflow it adds, and the pull request that adds it
        # (the version a new reader takes: the first one stays as it was given out, tests/test_adoption_kinds.py)
        step = next(s for s in json.loads(made["agent/adopt-2.json"])["steps"] if s["id"] == "probe-your-server")
        self.assertIn("--all", step["verify"]["command"], "it passes the step by it")
        self.assertIn("--all", " ".join(step["notes"]))
        self.says(" ".join(step["notes"]), step["id"])
        self.says(read("agent/templates/pull-request.md"), "pull-request.md")
        for name in ("github-actions.yml", "github-actions-listing.yml"):
            self.assertIn('          all: "true"\n', read(f"agent/templates/{name}"))
        # the files that ci-file writes, for both CI systems
        report = {"schema": "x402-conformance.report/1", "kind": "resource-server", "results": [],
                  "target": "http://127.0.0.1:4020/paid"}
        for gitlab, words in ((False, '          all: "true"\n'), (True, '--start "$X402_START" --all ')):
            text, _ = CF.ci_file(report, gitlab=gitlab)
            self.assertIn(words, text)
            self.says(text, f"ci-file, gitlab={gitlab}")
        # the pages a person reads first: the first command with --start is the one with --all
        for name in ("README.md", "ts/README.md", "docs/USING.md", "docs/GUIDE.md"):
            page = read(name)
            line = next(x for x in page.splitlines() if "x402-conformance-svm probe --resource" in x)
            self.assertIn(" --all", line, name)
            self.says(page, name)
        self.assertLessEqual(len(read("README.md").splitlines()), 120)
        # the Action's input: off by default, handed to the probe, and it says what it does
        action = read("action.yml")
        block = action.split("\n  all:\n", 1)[1].split("\n  full:\n", 1)[0]
        self.assertIn('default: "false"', block)
        self.says(block, "action.yml")
        self.assertIn("X402C_ALL: ${{ inputs.all }}", action)
        self.assertIn('if [ "$X402C_ALL" = "true" ] && [ -n "$X402C_RESOURCE" ]; then args+=(--all); fi', action)
        self.assertIn("| `all` | `false` |", read("docs/GUIDE.md"))

    def test_the_command_answers_to_the_packages_name(self) -> None:
        package, lock = json.loads(read("ts/package.json")), json.loads(read("ts/package-lock.json"))
        both = {"x402conf-svm": "dist/src/cli.js", package["name"]: "dist/src/cli.js"}
        self.assertEqual((package["name"], package["bin"], lock["packages"][""]["bin"]), ("x402-conformance-svm", both, both))
        said = set()
        with tempfile.TemporaryDirectory() as tmp:
            for name, file in package["bin"].items():
                link = os.path.join(tmp, name)   # as an install links it
                os.symlink(ROOT / "ts" / file, link)
                p = subprocess.run(["node", link, "--version"], capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr[-600:])
                said.add(p.stdout.strip())
        self.assertEqual(said, {package["version"]})


if __name__ == "__main__":
    unittest.main()
