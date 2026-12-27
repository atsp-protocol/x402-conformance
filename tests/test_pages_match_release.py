"""XC-480: the pages name nothing that the published release lacks, and a correction reaches them at once. The site is built
here by the workflow's own steps, in a clone of a repository that this test makes from the tree; nothing leaves this machine."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from tests.step_env import step_env

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
TOOL = ROOT / "tools/pages_match_release.py"
if TOOL.is_file():
    import first_steps as F
    import pages_match_release as M

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main", "-c",
       "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
PARTS = ("docs", "agent", "src", "tools", "deploy/cloudflare", "matrix", "evidence/impl-matrix", "evidence/owner-add", "skills",
         "corpus", "ts/src", ".github", "README.md", "AGENTS.md", "CHANGELOG.md", "action.yml", "pyproject.toml",
         "ts/README.md")


def version() -> str:
    m = re.search(r'(?m)^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert m
    return m[1]


class Repo:
    """A repository made of this tree, on main, with the tag of this tree's version. Its version is a released one."""

    def __init__(self, at: Path) -> None:
        self.at, self.origin = at, at / "origin"
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "--", *PARTS], check=True,
                                capture_output=True, text=True).stdout.splitlines()
        for f in listed:
            if (ROOT / f).is_file():
                (self.origin / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / f, self.origin / f)
                if f.endswith((".md", ".json", ".html", ".txt", ".yml")) and M.WORDS in self.read(f):
                    # here this tree IS the release: what comes with the next one on main has come
                    self.write(f, re.sub(rf"\s*[(,]?\s*{M.WORDS}\)?", "", self.read(f)))
        self.write("docs/corrections.json", '{"schema": "x402-conformance.corrections/1", "entries": []}\n')
        (self.origin / "docs/known-faults.json").unlink(missing_ok=True)
        self.git("init", "-q")
        self.commit("the release")
        self.git("tag", f"v{version()}")

    def git(self, *args: str) -> str:
        return subprocess.run([*GIT, "-C", str(self.origin), *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, said: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", said)

    def read(self, f: str) -> str:
        return (self.origin / f).read_text(encoding="utf-8")

    def write(self, f: str, text: str) -> None:
        (self.origin / f).parent.mkdir(parents=True, exist_ok=True)
        (self.origin / f).write_text(text, encoding="utf-8")

    def swap(self, f: str, old: str, new: str) -> None:
        assert old in self.read(f), (f, old)
        self.write(f, self.read(f).replace(old, new, 1))

    def published(self, branch: str = "main") -> tuple[Path, str]:
        """What the workflow uploads: its own steps, from the question of the release to the upload, in a checkout as it
        makes one."""
        import yaml
        flow = yaml.safe_load((ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8"))
        steps = flow["jobs"]["build"]["steps"]
        first = next(i for i, s in enumerate(steps) if s.get("id") == "released")
        last = next(i for i, s in enumerate(steps) if "upload-pages-artifact" in s.get("uses", ""))
        clone, out = self.at / "clone", self.at / "out"
        shutil.rmtree(clone, ignore_errors=True)
        out.unlink(missing_ok=True)
        subprocess.run([*GIT, "clone", "-q", "--depth", "1", "--single-branch", "--no-tags", "--branch", branch,
                        f"file://{self.origin}", str(clone)], check=True, capture_output=True)
        env = step_env(self.at, GITHUB_OUTPUT=str(out), GITHUB_STEP_SUMMARY=str(self.at / "summary"),
                       SUPPORT_CONTACT="help@example.invalid")
        for step in steps[first:last]:
            script = ["bash", "-eo", "pipefail", "-c", step["run"]]
            p = subprocess.run(script, cwd=clone, env=env, capture_output=True, text=True)
            assert p.returncode == 0, (step["name"], p.stdout, p.stderr)
        return clone / steps[last]["with"]["path"], out.read_text(encoding="utf-8").strip()


def files(site: Path) -> dict[str, bytes]:
    """The published pages: everything but the copy of main."""
    found = {p.relative_to(site).as_posix(): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    return {k: v for k, v in found.items() if not k.startswith("main/")}


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(TOOL.is_file(), "nothing holds the pages against the release, or builds the site from its tag")

    @contextlib.contextmanager
    def repo(self) -> Iterator[Repo]:
        with tempfile.TemporaryDirectory() as d:
            yield Repo(Path(d))


class Pages(Case):
    def test_a_planted_name_the_release_lacks_is_found(self) -> None:
        with self.repo() as r:
            self.assertEqual(M.problems(r.origin), [], "at the tag, and after it, the same bytes are clean")
            # main goes on: a command, an option, an input of the Action and a check that the tag doesn't have
            r.swap("src/x402conf/cli.py", '    dm = sub.add_parser("demo",',
                   '    sub.add_parser("planted").add_argument("--planted")\n    dm = sub.add_parser("demo",')
            r.swap("src/x402conf/spec.py", 'CATALOG: Final[dict[str, dict[str, object]]] = {',
                   'CATALOG: Final[dict[str, dict[str, object]]] = {\n    "R99": {"profile": "normative", "basis": "x"},')
            r.swap("action.yml", "  resource-url:\n", "  planted-input:\n    default: \"\"\n  resource-url:\n")
            lacks = ("command x402conf planted", "option x402conf --planted", "input planted-input", "check R99")
            line = "Run `x402conf planted --planted 1`, give the Action `planted-input` and read R99"
            tree, release = M.names(r.origin), M.names(ROOT)

            def planted(page: str, was: str, said: str) -> list[str]:
                if page.endswith(".json"):
                    was = json.dumps({**json.loads(was), "planted": said})
                elif page.endswith(".html"):
                    was = was.replace("</body>", "<p>" + re.sub("`(.+?)`", r"<code>\1</code>", said) + "</p></body>")
                else:
                    was += f"\n\n{said}\n"
                return M.unmarked(page, was, tree, release)
            for page, was in M.pages(r.origin).items():
                with self.subTest(page=page):
                    if page == M.MATRIX:   # it lists every check of the tree, and says the words itself when it is published
                        self.assertIn("<li>R36: not_run, from the next release</li>", M.with_words(
                            "<li>R36: not_run</li>", {**release, "check": release["check"] - {"R36"}}))
                    found = planted(page, was, line + ".")
                    for name in lacks:
                        self.assertIn(f"{page}: the {name} is in no release yet, and 'from the next release' doesn't stand "
                                      "beside it", found)
                    self.assertEqual(planted(page, was, line + " (from the next release)."), [])
            # and the tool itself compares the tree with the tag
            was = r.read("docs/site/llms.txt")
            r.write("docs/site/llms.txt", was + f"\n{line}.\n")
            self.assertEqual([p.split(" is in")[0] for p in M.problems(r.origin)], [f"docs/site/llms.txt: the {n}" for n in (
                "check R99", "input planted-input", "command x402conf planted", "option x402conf --planted")])
            r.write("docs/site/llms.txt", was)
            # the words far from the name, or beside another one, are not beside it
            r.write("AGENTS.md", r.read("AGENTS.md") + f"\n{line}. {'And more of it. ' * 20}It comes from the next release.\n")
            self.assertIn("check R99", " ".join(M.problems(r.origin)))
            # a name that neither tree has
            r.write("AGENTS.md", "Run `x402conf nowhere --nothing`.\n")
            self.assertEqual([p.split(" is in")[0] for p in M.problems(r.origin)],
                             ["AGENTS.md: the command x402conf nowhere", "AGENTS.md: the option x402conf --nothing"])
            # the next release is being prepared: its pages go out with its tag, and the words have to go
            r.write("AGENTS.md", line + " (from the next release).\n")
            self.assertEqual(M.problems(r.origin), [])
            r.swap("pyproject.toml", f'version = "{version()}"', 'version = "9.9.9"')
            self.assertEqual([p.split(": ")[1] for p in M.problems(r.origin)],
                             ["'from the next release' stands beside nothing that the release lacks"])
            r.write("AGENTS.md", line + ".\n")
            self.assertEqual(M.problems(r.origin), [])

    def test_a_fix_text_that_its_page_cannot_show_is_found_before_the_site_is_built(self) -> None:
        with self.repo() as r:
            self.assertEqual(M.problems(r.origin), [])
            was = r.read("docs/FIXES.md")
            r.write("docs/FIXES.md", was.replace("## R1\n", "## R1\n1. A numbered list.\n\n", 1))
            self.assertIn("a form that this page can't show", " ".join(M.problems(r.origin)))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(M.main(["--root", str(r.origin), "--correct", "R1", "--day", "2026-12-24"]), 1)
            self.assertIn("can't show", err.getvalue())
            self.assertEqual(json.loads(r.read("docs/corrections.json"))["entries"], [], "nothing was written")
            r.write("docs/FIXES.md", was)
            r.write("docs/corrections.json", json.dumps({"schema": M.CORRECTIONS_SCHEMA, "entries": [
                {"id": "R1", "release": version(), "corrected_on": "2026-12-24",
                 "text": ["**How to fix it.** x", "", "| a | b |"]}]}))
            self.assertIn("a form that this page can't show", " ".join(M.problems(r.origin)))

    def test_every_command_that_the_help_names_is_known(self) -> None:
        said = subprocess.run([sys.executable, "-m", "x402conf", "--help"], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PYTHONPATH": str(ROOT / "src")}).stdout
        listed = re.search(r"\{([\w,-]+)\}", said)
        assert listed, said
        self.assertEqual({f"x402conf {c}" for c in listed[1].split(",")} - M.names(ROOT)["command"], set())
        with self.repo() as r:   # and in a release that has no such file yet, none is made up
            (r.origin / "src/x402conf/facilitator_command.py").unlink()
            self.assertNotIn("x402conf facilitator", M.names(r.origin)["command"])

    def test_the_pages_of_today_name_nothing_unreleased_without_saying_so(self) -> None:
        self.assertEqual(M.problems(ROOT), [])
        self.assertGreater(len(M.pages(ROOT)), 20)
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("run: python3 tools/pages_match_release.py --check\n", ci)


FAULT = "R14 calls a sound shop <unsound> when it answers late."


def with_a_correction(r: Repo) -> None:
    """On main: a known fault of the published release and one of an old one, and a fix text that was corrected for it."""
    r.write("docs/known-faults.json", json.dumps({"schema": "x", "version": "1", "date": "2026-12-25", "entries": [
        {"id": "KF-1", "releases": [version()], "where": ["R14"], "sentence": FAULT, "mended_in": "9.9.9"},
        {"id": "KF-2", "releases": ["1.0.0"], "where": ["R1"], "sentence": "an old fault", "mended_in": "1.1.0"},
        {"id": "KF-3", "releases": [version()], "where": ["F2"], "wrong": "The advice for F2 was wrong.", "mended_in": "9.9.9",
         "task": "XC-1", "tests": []}]}))
    text = r.read("docs/FIXES.md")
    new = ("**What failed.** The new words.\n**How to fix it.** Ask for the payment by its own name, and never take "
           "'duplicate' for 'paid', on any answer.\n\n")
    r.write("docs/FIXES.md", re.sub(r"(^## R18\n).*?(?=^## )", lambda m: m[1] + new, text, flags=re.M | re.S))
    M.correct(r.origin, "R18", "2026-12-24")


class Corrections(Case):
    def test_a_correction_for_the_published_version_is_on_its_pages_without_a_tag(self) -> None:
        with self.repo() as r:
            tags = r.git("tag")
            with_a_correction(r)
            r.commit("a correction")
            site, out = r.published()
            self.assertEqual((out, r.git("tag")), ("released=true", tags))
            pages = [*(p for p in files(site) if p.endswith(".html") and not p.startswith("fixes/")), "llms.txt",
                     "agent/AGENTS.md"]
            self.assertGreater(len(pages), 7)
            for page in pages:
                text = (site / page).read_text(encoding="utf-8")
                said = FAULT.replace("<", "&lt;").replace(">", "&gt;") if page.endswith(".html") else FAULT
                self.assertIn(f"R14: {said} Mended in 9.9.9.", text, page)
                self.assertIn("F2: The advice for F2 was wrong. Mended in 9.9.9.", text, f"{page}: an entry without a sentence")
                self.assertIn(f"Known faults of version {version()}: 2", text, page)
                self.assertEqual("<details open>" in text, page.endswith(".html"), page)
                head = "<h1" if page.endswith(".html") else "\n## "
                self.assertLess(text.index("Known faults"), text.index(head), f"{page}: at its top")
            index = json.loads((site / "agent/index.json").read_text(encoding="utf-8"))
            self.assertEqual([f["id"] for f in index["known_faults"]], ["KF-1", "KF-3"])
            self.assertNotIn("task", index["known_faults"][1])
            fixes = {c["id"]: c["fix"]["text"] for c in json.loads((site / "agent/catalog.json").read_text())["checks"]}
            self.assertEqual(fixes["R18"].split("\n")[:2],
                             ["*This text was corrected on 24 December 2026.*", "**What failed.** The new words."])
            self.assertEqual([i for i, t in fixes.items() if "corrected on" in t], ["R18"])
            # both pages still begin as they have to: with a command
            with tempfile.TemporaryDirectory() as d:
                for page, served in (("docs/site/llms.txt", "llms.txt"), ("agent/index.json", "agent/index.json")):
                    Path(d, page).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(site / served, Path(d, page))
                self.assertEqual(F.static_problems(Path(d)), [])
            # more than five are folded on a page of HTML, with their number and the address of their own page
            doc = json.loads(r.read("docs/known-faults.json"))
            doc["entries"] += [{**doc["entries"][2], "id": f"KF-{n}", "wrong": f"Fault {n}."} for n in range(4, 8)]
            r.write("docs/known-faults.json", json.dumps(doc))
            r.commit("more faults")
            site = r.published()[0]
            for page in pages:
                text = (site / page).read_text(encoding="utf-8")
                self.assertIn(f"Known faults of version {version()}: 6", text, page)
                self.assertNotIn("<details open><summary>Known", text, page)
                self.assertEqual("blob/main/docs/KNOWN-FAULTS.md" in text, page != "llms.txt", page)
                self.assertEqual("F2: Fault 7. Mended in 9.9.9." in text, page != "agent/AGENTS.md", page)
            self.assertEqual(len(json.loads((site / "agent/index.json").read_text(encoding="utf-8"))["known_faults"]), 6)
            # a merge of either file starts the workflow
            flow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
            self.assertRegex(flow, r"paths: \[[^\]]*docs/known-faults\.json, docs/corrections\.json, [^\]]*tools/fix_pages\.py")

    def test_nothing_else_of_main_reaches_them(self) -> None:
        with self.repo() as r:
            before = files(r.published()[0])
            # one change of every kind that main can carry
            with_a_correction(r)
            r.write("docs/known-faults.json", '{"entries": []}')
            r.swap("docs/FIXES.md", "## R14\n", "## R14\nPLANTED: not said to be a correction.\n")
            doc = json.loads(r.read("docs/corrections.json"))
            doc["entries"].append({**doc["entries"][0], "id": "R1", "release": "1.0.0"})
            r.write("docs/corrections.json", json.dumps(doc))
            site_pages = ("index.html", "llms.txt", "get-listed/index.html", "stats.html", "adoption/index.html", "sitemap.xml",
                          "openapi.json", "reviews.json", "readme/402.svg", "robots.txt")
            for page in (*(f"docs/site/{p}" for p in site_pages), "agent/index.json", "agent/adopt.json", "agent/adopt-2.json",
                         "agent/catalog.json", "agent/templates/github-actions.yml", "AGENTS.md"):
                if page.endswith(".json"):
                    r.swap(page, "{", '{"PLANTED": 1, ')
                else:
                    r.write(page, r.read(page) + "PLANTED\n")
            r.swap("tools/legal_pages.py", 'PAGES = {"privacy": "Privacy"', 'PAGES = {"privacy": "PLANTED"')
            for new in ("docs/site/new/index.html", "agent/new.json", "docs/site/fixes/9.9.9/index.html"):
                page = "<html><head></head><body><h1>PLANTED</h1></body></html>"
                r.write(new, page if new.endswith("html") else '{"PLANTED": 1}')
            # and the rows: what projects have put there
            r.write("docs/site/badge/a-new-row.svg", "<svg/>")
            r.swap("docs/site/matrix/rows.json", '"rows": [', '"note": "a-new-row", "rows": [')
            r.swap("docs/site/matrix/index.html", "</body>", "<p>a-new-row</p></body>")
            r.write("docs/site/adoption/history.jsonl", r.read("docs/site/adoption/history.jsonl") + '{"date": "2026-12-26"}\n')
            r.write("docs/ADOPTION.md", r.read("docs/ADOPTION.md") + "\n| who | what |\n|---|---|\n| a-new-row | x |\n")
            r.commit("main goes on")
            site, out = r.published()
            self.assertEqual(out, "released=true")
            after = files(site)
            self.assertEqual(sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)),
                             ["adoption/history.jsonl", "agent/catalog.json", "badge/a-new-row.svg",
                              "badge/adoption-count.json", f"fixes/{version()}/index.html", "matrix/index.html",
                              "matrix/rows.json"])
            old, new = (json.loads(x["agent/catalog.json"]) for x in (before, after))
            for a, b in zip(old["checks"], new["checks"], strict=True):
                self.assertEqual(a["id"] != "R18", a == b, a["id"])
            self.assertEqual([k for k, v in after.items() if b"PLANTED" in v], [])
            self.assertIn(b"PLANTED", (site / "main/index.html").read_bytes(), "the control: main's copy has it")
            # a row that is taken off main is off the site with its merge
            (r.origin / "docs/site/badge/a-new-row.svg").unlink()
            r.commit("a row is withdrawn")
            self.assertFalse((r.published()[0] / "badge/a-new-row.svg").exists())
        # ROWS is what the workflows that list projects and count adoption commit below docs/site, and no more
        committed: set[str] = set()
        for flow in (ROOT / ".github/workflows").glob("*.yml"):
            for line in re.findall(r"git add (docs/site.*|matrix/rows.*)", flow.read_text(encoding="utf-8")):
                committed |= {w.removeprefix("docs/site/") for w in line.split() if w.startswith("docs/site/")}
        self.assertEqual(committed, set(M.ROWS))


class Published(BaseHTTPRequestHandler):
    """The site as it is published, and the README of its release."""
    pages: dict[str, str] = {}

    def do_GET(self) -> None:
        text = self.pages.get(self.path)
        self.send_response(200 if text is not None else 404)
        self.end_headers()
        self.wfile.write((text or "").encode())

    def log_message(self, *_: Any) -> None:
        pass


# npx and pipx as a reader has them, serving a release that lacks --planted: they write down what they were asked to install
STAND_IN = '''#!{python}
import json, os, sys
with open(os.environ["ASKED"], "a") as f: f.write(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]) + "\\n")
if "--planted" in sys.argv: sys.stderr.write("no such option: --planted"); sys.exit(2)
if any("mcp@" in a for a in sys.argv):
    print(json.dumps({{"result": {{"serverInfo": json.loads(sys.stdin.readline())["method"]}}}}))
    sys.exit()
said = json.dumps({{"verdict": "pass", "results": [{{"id": "P1"}}]}})
if "--out" in sys.argv: open(sys.argv[sys.argv.index("--out") + 1], "w").write(said)
else: print(said)
'''


class Site(Case):
    def test_it_is_built_from_the_release_and_main_lies_beside_it(self) -> None:
        with self.repo() as r:
            r.swap("docs/site/index.html", "<h1>", "<h1>AHEAD ")
            r.swap("docs/site/llms.txt", "# x402", "# AHEAD x402")
            # a program of main writes main's pages, and the release's own program those of the release
            r.swap("tools/legal_pages.py", 'PAGES = {"privacy": "Privacy"', 'PAGES = {"privacy": "AHEAD"')
            r.commit("main goes on")
            site, out = r.published()
            self.assertEqual(out, "released=true")
            for page in ("index.html", "llms.txt", "legal/privacy/index.html"):
                self.assertNotIn("AHEAD", (site / page).read_text(encoding="utf-8"), page)
                self.assertIn("AHEAD", (site / "main" / page).read_text(encoding="utf-8"), page)
            told = f"The pages of the published release, {version()}: {M.SITE}/"
            pages = [*(site / "main").rglob("*.html"), site / "main/llms.txt", site / "main/agent/AGENTS.md"]
            pages += [site / "main/agent" / f for f in ("index.json", "adopt.json", "adopt-2.json", "catalog.json")]
            self.assertGreater(len(pages), 11)
            for p in pages:
                text = p.read_text(encoding="utf-8")
                self.assertIn("UNRELEASED: this copy is made from the branch main", text, str(p))
                self.assertIn(told, text, str(p))
            self.assertNotIn("UNRELEASED", " ".join(v.decode("utf-8", "replace") for v in files(site).values()))
            # its two entry pages lead to its own files; the release's lead to the release's
            self.assertIn(f"{M.SITE}/main/agent/catalog.json", (site / "main/llms.txt").read_text(encoding="utf-8"))
            self.assertNotIn(f"{M.SITE}/main/", (site / "llms.txt").read_text(encoding="utf-8"))
            for name in ("robots.txt", "sitemap.xml"):
                self.assertTrue((site / name).is_file())
                self.assertFalse((site / "main" / name).exists())
            # the README's pictures answer, no link goes to blob/<tag>, and the release has its page of fix texts
            for svg in ("402", "receipt", "title-dark", "title-light"):
                self.assertTrue((site / f"readme/{svg}.svg").is_file())
            for name, data in files(site).items():
                self.assertNotRegex(data.decode("utf-8", "replace"), r"x402-conformance/(blob|tree)/v\d", name)
            self.assertEqual([p.name for p in (site / "fixes").iterdir()], [version()])
            # every relative link of both copies leads to a page
            for p in site.rglob("*.html"):
                for link in re.findall(r'\bhref="(?!#|https?:|mailto:|data:)([^"#?]+)', p.read_text(encoding="utf-8")):
                    self.assertTrue((p.parent / link).exists(), f"{p.relative_to(site)}: {link}")

            # THE CUT: main has the next version. It is held until the tag is there; started by hand right after, it goes out
            for f in ("pyproject.toml", "src/x402conf/__init__.py"):
                r.swap(f, f'"{version()}"', '"9.9.9"')
            r.write("docs/site/readme/new.svg", "<svg/>")
            r.commit("the next release comes in")
            self.assertEqual(r.published()[1], "released=false")
            r.git("tag", "v9.9.9")
            site, out = r.published()
            self.assertEqual(out, "released=true")
            self.assertIn("AHEAD", (site / "index.html").read_text(encoding="utf-8"))
            self.assertTrue((site / "readme/new.svg").is_file(), "a picture that the README of 9.9.9 names answers at once")

            # what can't be built stops, and docs/site is as it was
            clone = r.at / "clone"
            shutil.rmtree(site / "main")
            r.write("docs/corrections.json", json.dumps({"schema": M.CORRECTIONS_SCHEMA, "entries": [
                {"id": "R999", "release": "9.9.9", "corrected_on": "2026-12-24", "text": ["**How to fix it.** x"]}]}))
            shutil.copy(r.origin / "docs/corrections.json", clone / "docs/corrections.json")
            was, err = files(site), io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(M.main(["--root", str(clone), "--build", str(site)]), 1)
            self.assertIn("9.9.9 has no fix text for R999", err.getvalue())
            self.assertEqual(files(site), was)

    def test_the_job_can_fill_every_place_of_every_command_that_the_pages_show(self) -> None:
        # seen before the release, and not by the job after it
        texts = {name: (ROOT / name).read_text(encoding="utf-8") for name in (*M.SERVED, "README.md")}
        commands = M.shown(texts)
        self.assertGreater(len([c for c in commands if "<" in c]), 8, commands)
        first = [c["command"] for c in json.loads(texts["agent/index.json"])["start_here"]]
        for command in commands:
            if shlex.split(command) not in first:   # those are tools/first_steps.py's, with a test of their own
                with self.subTest(command):
                    self.assertNotRegex(" ".join(M.filled(command, "127.0.0.1:1", "2")), r"<[A-Za-z][^>]*>|\.\.\.")

    def test_the_job_installs_what_is_published_and_runs_the_commands(self) -> None:
        import yaml
        flow = yaml.safe_load((ROOT / ".github/workflows/first-steps.yml").read_text(encoding="utf-8"))
        self.assertEqual(flow[True]["release"], {"types": ["published"]})
        step = next(s for s in flow["jobs"]["first-steps"]["steps"] if "pages_match_release.py --live" in s.get("run", ""))
        self.assertEqual(step["env"], {"RELEASE": "${{ github.event.release.tag_name }}"})
        server = ThreadingHTTPServer(("127.0.0.1", 0), Published)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        here = {"docs/site/index.html": '<body><pre>x402conf offline</pre><a href="https://elsewhere.example/x">y</a></body>',
                "docs/site/get-listed/index.html": "<body></body>", "docs/site/matrix/index.html": "<body></body>",
                "agent/index.json": (ROOT / "agent/index.json").read_text(encoding="utf-8").replace(M.SITE, base),
                "docs/site/llms.txt": f"A page: {base}/llms.txt.\n\nIt says `x402conf watch --url <your paid URL> --state "
                                      "w.json`, and names `x402conf`.\n\n    prose\n\n- `npx -y x402-conformance-mcp`\n",
                "agent/adopt.json": '{"run": ["npx", "-y", "x402-conformance-svm", "resource", "--url", "<PAID_URL>"]}',
                "agent/adopt-2.json": "{}", "AGENTS.md": "x"}
        doc = json.loads(here["agent/index.json"])
        doc = {k: v for k, v in doc.items() if k in ("schema", "version", "start_here")}
        here["agent/index.json"] = json.dumps(doc).replace(F.OURS[1], f"{base}/repository")
        Published.pages = {path: here[name] for name, path in M.SERVED.items()}
        Published.pages["/repository/tree/main/examples/buyer"] = "x"
        Published.pages[f"/v{version()}/README.md"] = '```\nx402conf report --dir DIR --sarif out.sarif  # last\n```\n'
        with tempfile.TemporaryDirectory() as d:
            for name in ("npx", "pipx"):
                Path(d, name).write_text(STAND_IN.format(python=sys.executable), encoding="utf-8")
                Path(d, name).chmod(0o755)
            asked = Path(d, "asked")
            env = {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}", "ASKED": str(asked), "FIRST_STEPS_PAUSE": "0"}

            def job(has: Any = lambda *_: True, release: str = f"v{version()}") -> list[str]:
                asked.unlink(missing_ok=True)
                def dead(url: str, ask: Any = F.dead) -> str | None:
                    self.assertTrue(url.startswith(f"{base}/"), f"this test would have asked {url}")
                    return ask(url)
                with mock.patch.dict(os.environ, env), mock.patch.object(F, "dead", dead):
                    return M.live(release, base, base, has)
            self.assertEqual(job(), [])
            ran = [json.loads(x) for x in asked.read_text(encoding="utf-8").splitlines()]
            v = version()
            for argv in ran:   # each one asks a registry for the published version, by its number
                self.assertIn(argv[:3], (["npx", "-y", f"x402-conformance-svm@{v}"], ["npx", "-y", f"x402-conformance-mcp@{v}"],
                                         ["pipx", "run", "--spec"]))
                if argv[0] == "pipx":
                    self.assertEqual(argv[3:5], [f"x402-conformance=={v}", "x402conf"])
                self.assertNotRegex(" ".join(argv), r"https://|<", "every place is filled with a stand-in on this machine")
            self.assertEqual([a[3 if a[0] == "npx" else 5:][:1] for a in ran],
                             [["probe"], ["probe"], ["mcp"], ["client"], ["live"], ["resource"], ["offline"],
                              ["watch"], [], ["resource"],
                              ["report"]])
            # a command that the release lacks, on any page, is red; so is a dead address, and a version that no registry serves
            Published.pages["/llms.txt"] += f"\n`x402conf live https://a.example --planted`\n\n{base}/gone\n"
            said = job()
            self.assertEqual(said[0], f"{base}/gone: HTTP 404")
            self.assertEqual(said[1:], ["`pipx run --spec x402-conformance x402conf live https://a.example --planted`: exit 2: "
                                        "no such option: --planted"])
            self.assertEqual(job(has=lambda *_: False), [f"no registry serves x402-conformance {v}",
                                                         f"no registry serves x402-conformance-svm {v}"])
            # the site was not put out after the tag: said as that, and no other version is run in its place
            self.assertEqual(job(release="v9.9.9"), [f"the site is version {v}, and the release is v9.9.9: start the workflow "
                                                     "pages, then this one again"])
            self.assertFalse(asked.exists())


if __name__ == "__main__":
    unittest.main()
