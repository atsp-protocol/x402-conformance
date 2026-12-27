"""XC-530: the head of README.md and its pictures are what tools/readme_page.py makes of the page and of two recorded runs."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import readme_page as P  # noqa: E402

CLI = os.path.join(ROOT, "ts", "dist", "src", "cli.js")


class ReadmePage(unittest.TestCase):
    def tree(self, **change: Any) -> str:
        """A copy of what the program reads; `change` maps a file to what is done to its text."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for rel in ("README.md", *P.RUNS.values(), *(f"{P.PICTURES}/{n}" for n in P.pictures(ROOT)[0])):
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                f.write(change.get(rel.split("/")[-1].split(".")[0].replace("-", "_"), lambda t: t)(P.read(ROOT, rel)))
        return d

    def test_the_page_and_its_pictures_are_what_the_program_makes(self) -> None:
        self.assertEqual(P.main(["--check"]), 0)

    def test_a_changed_page_picture_or_record_is_seen_and_made_again(self) -> None:
        for change in ({"README": lambda t: t.replace("before a buyer does", "before anybody does")},
                       {"402": lambda t: t.replace("3/11", "4/11")},
                       {"demo_with_the_bug": lambda t: t.replace("  FAIL  R9 ", "  pass  R9 ")}):
            d = self.tree(**change)
            self.assertEqual(P.main(["--check", "--root", d]), 1, change)
            self.assertEqual(P.main(["--write", "--root", d]), 0)
            self.assertEqual(P.main(["--check", "--root", d]), 0)
        self.assertIn("4 of 11", P.read(d, f"{P.PICTURES}/receipt.svg"), "the number comes from the record")

    def test_it_goes_on_a_page_that_never_had_it_and_leaves_the_rest_word_for_word(self) -> None:
        now = P.read(ROOT, "README.md")
        body = re.sub(r'<p align="center"><img src="[^"]*(?:receipt|flow)\.svg".*?</p>\n', "",
                      now[now.index(P.BODY):], flags=re.S)
        badges = next(ln for ln in now.split("\n") if ln.startswith("[![")).replace(" [![", "\n[![")
        links = next(ln for ln in now.split("\n") if ln.startswith("**[Conformance matrix]"))
        old = f"# x402 Conformance\n\n**An older line.**\n\n{badges}\n\n{links}\n\n{body}"
        _, alt, version = P.pictures(ROOT)
        self.assertEqual(P.page(old, alt, version), now)
        self.assertEqual(P.page(now, alt, version), now)
        self.assertEqual(badges.count("[!["), 12)

    def test_the_pictures_are_plain_and_say_in_words_what_they_show(self) -> None:
        files, alt, _ = P.pictures(ROOT)
        readme = P.read(ROOT, "README.md")
        for name, svg in files.items():
            tree = ET.fromstring(svg)
            used = {e.tag.split("}")[1] for e in tree.iter()}
            self.assertEqual(used & {"script", "image", "foreignObject", "use", "a"}, set(), name)
            bare = svg.replace("http://www.w3.org/2000/svg", "")
            self.assertNotRegex(bare, r"https?:|url\((?!#)|@import|\son\w+=", name)
            self.assertIn(f"{P.SITE}readme/{name}", readme)
        asked = re.findall(rf"{re.escape(P.SITE)}(readme/[\w./-]+)", readme)
        self.assertEqual(sorted(set(asked)), sorted(f"readme/{n}" for n in files))
        for rel in asked:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "site", rel)), f"{rel} is asked for and not on the site")
        for words in alt.values():
            self.assertIn(f'alt="{words}"', readme)
        for name in ("402.svg", "receipt.svg", "flow.svg"):
            self.assertIn("@media (prefers-reduced-motion:reduce){*{animation:none!important}}", files[name])

    def test_the_two_pictures_say_different_faults_in_turn_each_with_a_check_of_ours(self) -> None:
        with open(os.path.join(ROOT, "agent", "catalog.json"), encoding="utf-8") as f:
            ours = {c["id"] for c in json.load(f)["checks"]}
        files, alt, _ = P.pictures(ROOT)
        checks = [c for said in P.SAYS.values() for c, _, _ in said]
        self.assertEqual(len(checks), len(set(checks)), "no fault stands in both")
        self.assertEqual(set(checks) - ours, set())
        for picture, said in P.SAYS.items():
            shown = " ".join(re.findall(r">([^<>]+)</text>", files[f"{picture}.svg"]))
            for check, one, two in said:
                self.assertIn(one, shown)
                self.assertIn(two, shown)
                self.assertIn(f">check {check}</text>", files[f"{picture}.svg"])
                self.assertIn(f"{one} {two}", alt[picture])

    def test_the_flow_shows_the_steps_and_says_that_other_work_is_by_arrangement(self) -> None:
        shown = re.findall(r">([^<>]+)</text>", P.pictures(ROOT)[0]["flow.svg"])
        for step in ("say one line", "look", "test", "pull request", "merge", "run", "report"):
            self.assertIn(step, shown)
        part = P.read(ROOT, "README.md").split("## For agents\n")[1].split("\n\n")[0]
        self.assertIn("readme/flow.svg", part)
        self.assertIn("Custom runs and advisory", part)
        self.assertRegex(re.sub(r"<[^>]+>", "", part), r"Custom runs and advisory by arrangement\.$")

    def test_a_record_that_lacks_a_check_its_version_or_its_exit_code_is_refused(self) -> None:
        good = P.read(ROOT, P.RUNS["bug"])
        for bad in (re.sub(r"  FAIL  R5 .*\n", "", good), good.replace("x402conf-svm", "something"),
                    good.replace("exit code", "code")):
            with self.assertRaises(ValueError):
                P.Run(bad)

    @unittest.skipUnless(os.path.isfile(CLI), "build ts/ first")
    def test_the_demo_of_this_tree_says_what_the_records_say(self) -> None:
        for kind, args in (("bug", ["--fault", "serve_on_any_settle"]), ("sound", [])):
            r = subprocess.run(["node", CLI, "demo", *args], capture_output=True, text=True, timeout=120)
            new, kept = P.Run(r.stdout + f"exit code {r.returncode}\n"), P.Run(P.read(ROOT, P.RUNS[kind]))
            self.assertEqual((new.rows, new.code, new.fault), (kept.rows, kept.code, kept.fault), kind)


if __name__ == "__main__":
    unittest.main()
