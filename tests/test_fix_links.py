"""XC-473: a link to the fix page leads to the text of the release that ran: the site's page of that release from a released
build, main from a build between two releases, and never a page at a tag, which nobody can correct. And what the pages say,
held against what was run: how long R27 waits, the settle-failure hook that answers 'recovered', and no word that a stock
server passes without the run that shows it."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from x402conf import __version__

ROOT = Path(__file__).resolve().parent.parent
MAIN = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md"
PAGE = f"https://atsp-protocol.github.io/x402-conformance/fixes/{__version__}/"
CHANGE_LOG = "# Changelog\n## Unreleased\n{}\n## {} (2026-12-26)\n- what is in it\n"


class Links(unittest.TestCase):
    def tree(self, waits: str = "", fragment: bool = False) -> Path:
        """A copy of what a run needs of this tree, with a change log of its own."""
        self.assertTrue((ROOT / "ts/dist/src/cli.js").is_file(), "the Node suite is not built: cd ts && npm run build")
        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, root)
        for rel in ("src/x402conf", "ts/dist/src"):
            shutil.copytree(ROOT / rel, root / rel, ignore=shutil.ignore_patterns("__pycache__", "source_commit.txt"))
        (root / "tools").mkdir()
        (root / "ts/src").mkdir()
        for rel in ("tools/source_commit.py", "ts/src/source-commit.ts", "ts/package.json"):
            shutil.copy(ROOT / rel, root / rel)
        (root / "ts/node_modules").symlink_to((ROOT / "ts/node_modules").resolve())
        (root / "CHANGELOG.md").write_text(CHANGE_LOG.format(waits, __version__), encoding="utf-8")
        if fragment:
            (root / "changes").mkdir()
            (root / "changes/one.md").write_text("XC-1: a change that waits", encoding="utf-8")
        return root

    def outputs(self, root: Path, python: Path | None = None) -> dict[str, str]:
        """The five outputs of the Python commands and the Node command's report, of one address that fails a check."""
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        env = {**os.environ, "PYTHONPATH": str(python or root / "src"), "GITHUB_STEP_SUMMARY": str(out / "summary.md"),
               "X402C_DIR": str(out / "in"), "X402C_FAIL": "false"}
        run = {"tool": f"x402-conformance {__version__}", "target": "http://127.0.0.1/", "results": [
            {"check": "R3 x", "pass": False, "status": "fail", "severity": "error", "detail": {}}]}
        (out / "in").mkdir()
        (out / "in/resource-server.json").write_text(json.dumps(run), encoding="utf-8")
        made = ("import json, sys; from x402conf import cli, verdict; "
                "print(json.dumps({'fix': verdict.said('R3 x', 'fail'), 'links': cli.LINKS}))")
        said = {}
        for name, command in (
                ("result", [sys.executable, "-c", made]),
                ("report", [sys.executable, "-m", "x402conf", "report", "--dir", str(out / "in"), "--junit", str(out / "j.xml"),
                            "--sarif", str(out / "s.json")]),
                ("job summary", [sys.executable, "-c", "from x402conf import cli; cli.action_summary(); print(1)"]),
                ("node", ["node", "--input-type=module", "-e",
                          f"const r = await import({json.dumps((root / 'ts/dist/src/report.js').as_uri())}), "
                          f"v = await import({json.dumps((root / 'ts/dist/src/verdict.js').as_uri())}), "
                          f"c = await import({json.dumps((root / 'ts/dist/src/catalog.js').as_uri())}); "
                          "console.log(JSON.stringify([r.LINKS.fixes, r.fixUrl('R3'), v.saidOf('R3 x', 'fail'), "
                          "c.label({check: 'R3 x', pass: false})]));"])):
            p = subprocess.run(command, env=env, cwd=out, capture_output=True, text=True, timeout=120)
            said[name] = p.stdout
            self.assertTrue(p.stdout, p.stderr[-800:])
        for name, path in (("SARIF", "s.json"), ("JUnit", "j.xml"), ("job summary", "summary.md")):
            said[name] = (out / path).read_text(encoding="utf-8")
        del said["report"]   # what it prints is one line; its four files are the outputs
        return said

    def lead_to(self, said: dict[str, str], page: str, other: str) -> None:
        self.assertEqual(len(said), 5)
        for name, text in said.items():
            with self.subTest(name):
                self.assertIn(page if name == "job summary" else f"{page}#r3", text)
                self.assertNotIn(other, text)
                self.assertNotRegex(text, r"/(?:blob|tree)/v\d")

    def test_a_released_build_links_to_the_sites_page_of_its_release_in_every_output(self) -> None:
        self.lead_to(self.outputs(self.tree()), PAGE, MAIN)
        # a package has no change log: the second word beside its commit says it
        for word, page, other in ((" released", PAGE, MAIN), ("", MAIN, PAGE)):
            root = self.tree()
            (root / "CHANGELOG.md").unlink()
            for rel in ("src/x402conf/source_commit.txt", "ts/dist/src/source-commit.txt"):
                (root / rel).write_text("a" * 40 + word + "\n", encoding="utf-8")
            self.lead_to(self.outputs(root), page, other)

    def test_an_unreleased_build_links_to_main(self) -> None:
        for root in (self.tree("- a change that waits"), self.tree(fragment=True)):
            self.lead_to(self.outputs(root), MAIN, PAGE)
        root = self.tree()   # installed straight from a branch: neither a change log nor a commit
        (root / "CHANGELOG.md").unlink()
        self.lead_to(self.outputs(root), MAIN, PAGE)

    def test_the_page_of_a_release_has_its_known_faults_on_top_and_marks_what_was_corrected(self) -> None:
        sys.path.insert(0, str(ROOT / "tools"))
        import pages_match_release as M  # noqa: PLC0415
        root, site = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.addCleanup(shutil.rmtree, site)
        git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false",
               "-c", "tag.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], check=True)
        (root / "docs").mkdir()
        fault = {"id": "K1", "releases": ["2.1.0"], "where": ["R3"], "beside": ["fail"], "sentence": "R3 <was> wrong.",
                 "wrong": "x", "mended_in": "2.2.0"}
        (root / "docs/known-faults.json").write_text(json.dumps({"entries": [
            fault, {**fault, "releases": ["2.2.0"], "sentence": "of the other release"}]}), encoding="utf-8")
        for release in ("2.0.0", "2.1.0", "2.2.0"):   # the text of each release, and then main's
            (root / "docs/FIXES.md").write_text(
                f"# What failed\n\nThe intro, see [SPEC.md](SPEC.md).\n\n## R3\n**How to fix it.** As {release} says.\n\n"
                f"## R4\n**How to fix it.** Look at [R3](#r3) in `{release}`.\n", encoding="utf-8")
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", release], check=True)
            subprocess.run([*git, "tag", f"v{release}"], check=True)
        (root / "docs/FIXES.md").write_text("# What failed\n\n## R3\nMain's own words.\n", encoding="utf-8")
        M.fix_pages(root, site, [{"id": "R3", "release": "2.1.0", "corrected_on": "2027-01-05",
                                  "text": ["**How to fix it.** Right."]}])
        self.assertEqual(sorted(p.name for p in (site / "fixes").iterdir()), ["2.1.0", "2.2.0"])
        old, new = ((site / "fixes" / v / "index.html").read_text(encoding="utf-8") for v in ("2.1.0", "2.2.0"))
        self.assertIn("R3 &lt;was&gt; wrong. Mended in 2.2.0.", old)
        self.assertLess(old.index("Known faults of 2.1.0: 1"), old.index("The intro"), "on top")
        self.assertIn('<h2 id="r3">R3</h2>\n<p><em>This text was corrected on 5 January 2027.</em>\n'
                      '<strong>How to fix it.</strong> Right.', old)
        self.assertNotIn("As 2.1.0 says", old, "the wrong text is gone")
        self.assertIn('Look at <a href="#r3">R3</a> in <code>2.1.0</code>.', old)
        self.assertIn("As 2.2.0 says", new, "the correction is that one release's")
        self.assertNotIn("corrected on", new.split("<h2 id=")[1])
        for page in (old, new):
            self.assertNotIn("Main's own words", page)
            self.assertIn("blob/main/docs/SPEC.md", page)
            self.assertNotRegex(page, r"/(?:blob|tree)/v\d")


# Pages that aren't asked, each with the reason. Every other page is, a new one too.
LEFT_OUT = {"docs/RELEASES.md": "what was so at a date", "docs/LESSONS.md": "what went wrong, and when",
            "docs/INTERDEPENDENCY.md": "a tool writes it", "docs/VV.md": "a tool writes it"}
PAGES = sorted({"README.md", "AGENTS.md", "ts/README.md", *(os.path.relpath(p, ROOT) for p in glob.glob(
    os.path.join(ROOT, "docs", "**", "*.md"), recursive=True))} - set(LEFT_OUT))
STOCK_SERVER = re.compile(r"\b[Ss]tock\b[^.|;:]{0,60}?(?:\bserver\b|\bexamples?\b|\boffer\b|middleware)")
PASSES = re.compile(r"\bpass(?:es)?\b")
# What names a run: a test, a dated run, the CI job, a file of evidence, or the page that lists the runs.
RUN = re.compile(r"[\w-]+\.test\.ts|tests[./]test_\w+|evidence/|\bCI runs?\b|MATRIX\.md|\brun on \d+ \w+ 20\d\d", re.IGNORECASE)
# A sentence about what is yet to be done, or what a control has to do, claims no pass.
PLAN = re.compile(r"is done when|A legitimate control that passes")


def read(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def entry(check: str) -> str:
    found = re.search(rf"(?ms)^## {re.escape(check)}\n(.*?)(?=^## |\Z)", read("docs/FIXES.md"))
    assert found, f"docs/FIXES.md has no entry {check}"
    return " ".join(found.group(1).split())


def claims_without_a_run(text: str) -> list[str]:
    """Each sentence that says of a stock server that it passes, where its own paragraph, or row of a table, names no run."""
    out = []
    for block in re.split(r"\n\s*\n|\n(?=\||- |#|\s+- )", text):
        flat = " ".join(block.split())
        for sentence in re.split(r"(?<=[.;|])\s", flat):
            if STOCK_SERVER.search(sentence) and PASSES.search(sentence) and not PLAN.search(sentence) and not RUN.search(flat):
                out.append(sentence)
    return out


class Pages(unittest.TestCase):
    def test_the_three_sentences_stand_where_the_task_says(self) -> None:
        with self.subTest("R27 names its wait, and it is the one in the code"):
            wait = re.search(r"opts\.timeoutMs \?\? ([\d_]+);", read("ts/src/verify-faults.ts"))
            assert wait, "ts/src/verify-faults.ts has no default wait any more"
            self.assertEqual(int(wait[1]), 4000)
            self.assertIn("waits four seconds for your server's answer, unless the caller sets another time (`timeoutMs`)",
                          entry("R27"))
        for check in ("R2", "R8", "R9"):
            with self.subTest(f"{check} names the hook"):
                self.assertRegex(entry(check), r"`onSettleFailure`.{0,80}`recovered: true`")
        for page in PAGES:
            with self.subTest(f"{page}: a stock server that passes, and in which run"):
                # the sheet of one check speaks of that check alone: a run that it names anywhere is the run
                whole = page.startswith("docs/proposals/checks/") and RUN.search(read(page))
                self.assertEqual([] if whole else claims_without_a_run(read(page)), [])

    def test_the_rule_on_a_claim_reads_both_ways(self) -> None:
        bare = "The stock `@x402/express` server passes."
        self.assertEqual(claims_without_a_run(f"It fails. {bare}"), [bare])
        self.assertEqual(claims_without_a_run(bare[:-1] + " (`ts/test/binding.test.ts`)."), [])


if __name__ == "__main__":
    unittest.main()
