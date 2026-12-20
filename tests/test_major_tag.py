"""XC-297: every place an adopter copies a call from names the major tag of the version the tree states, derived from
the version string in one place (tools/agent_surface.py major_tag), so the 2.0.0 bump moves them all together."""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))
import agent_surface as AS  # noqa: E402
import matrix_rows as MR  # noqa: E402

CALL = re.compile(r"atsp-protocol/x402-conformance(?:/\.github/workflows/conformance\.yml)?@(v\d+)(?![\d.])")
GENERATED = ("agent/index.json", "agent/adopt.json", "docs/site/llms.txt", "docs/site/get-listed/index.html")


def adopter_paths() -> tuple[str, ...]:
    return AS.ADOPTER_FILES + tuple(p for p, _ in AS.TEMPLATE_FILES.values()) + GENERATED


def tags_in(root: str) -> dict[str, set[str]]:
    out = {}
    for rel in adopter_paths():
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            found = set(CALL.findall(f.read()))
        if found:
            out[rel] = found
    return out


class MajorTag(unittest.TestCase):
    def test_every_adopter_snippet_calls_the_major_tag_of_the_version_the_tree_states(self) -> None:
        want = AS.major_tag(AS.tree_version(ROOT))
        found = tags_in(ROOT)
        self.assertIn("README.md", found)
        self.assertIn("docs/GET-LISTED.md", found)
        self.assertIn("agent/adopt.json", found)
        for rel, tags in found.items():
            self.assertEqual(tags, {want}, rel)
        self.assertEqual(AS.main(["--check"]), 0)

    def test_a_tree_bumped_to_2_0_0_names_v2_wherever_an_adopter_copies_from(self) -> None:
        skip = shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.pyc")
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "tree")
            # only what agent_surface.build() and the get-listed page read, not the whole checkout (keeps this fast)
            for rel in ("src", "agent", "docs", "ts/README.md") + AS.ADOPTER_FILES:
                src, dst = os.path.join(ROOT, rel), os.path.join(tree, rel)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, ignore=skip, dirs_exist_ok=True)
                elif os.path.isfile(src):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
            pinned_re = re.compile(r"@v\d+\.\d+\.\d+")
            with open(os.path.join(tree, "README.md"), encoding="utf-8") as f:
                pinned = sorted(pinned_re.findall(f.read()))
            self.assertTrue(pinned, "the README names at least one pinned ref (@vX.Y.Z), or this check would be vacuous")
            init = os.path.join(tree, "src", "x402conf", "__init__.py")
            with open(init, encoding="utf-8") as f:
                text = f.read()
            with open(init, "w", encoding="utf-8") as f:
                f.write(AS.VERSION_RE.sub('__version__ = "2.0.0"', text, count=1))
            self.assertEqual(AS.tree_version(tree), "2.0.0")
            self.assertEqual(AS.main(["--root", tree]), 0)  # writes the moved files
            page = MR.get_listed_page(tree)  # the get-listed page is rendered from docs/GET-LISTED.md
            self.assertIsNotNone(page)
            with open(os.path.join(tree, "docs", "site", "get-listed", "index.html"), "w", encoding="utf-8") as f:
                f.write(page)
            found = tags_in(tree)
            self.assertGreaterEqual(len(found), 8)
            for rel, tags in found.items():
                self.assertEqual(tags, {"v2"}, rel)
            self.assertEqual(AS.main(["--check", "--root", tree]), 0)
            with open(os.path.join(tree, "README.md"), encoding="utf-8") as f:
                # the floating rewrite never touches a pinned ref: exactly the pins the README had before the bump
                self.assertEqual(sorted(pinned_re.findall(f.read())), pinned)

    def test_the_major_tag_is_derived_from_the_version_string_in_one_place(self) -> None:
        self.assertEqual(AS.major_tag("1.8.0"), "v1")
        self.assertEqual(AS.major_tag("2.0.0"), "v2")
        self.assertEqual(AS.major_tag("10.2.3"), "v10")
        with self.assertRaises(ValueError):
            AS.major_tag("next")
        # tools and src derive the tag; the tests that read the tree's own snippets compare with it. (Other tests
        # carry the tag only inside made-up fixture documents, which never reach an adopter.)
        asserting = {"tests/test_get_listed.py", "tests/test_agent_surface.py"}
        defs, literal = [], []
        for d in ("tools", "src", "tests"):
            for base, _, files in os.walk(os.path.join(ROOT, d)):
                for n in files:
                    if not n.endswith(".py") or n == "test_major_tag.py":
                        continue
                    p = os.path.join(base, n)
                    with open(p, encoding="utf-8") as f:
                        src = f.read()
                    if re.search(r"^def major_tag\(", src, re.M):
                        defs.append(os.path.relpath(p, ROOT))
                    rel = os.path.relpath(p, ROOT)
                    if CALL.search(src) and (d != "tests" or rel in asserting):
                        literal.append(os.path.relpath(p, ROOT))
        self.assertEqual(defs, ["tools/agent_surface.py"])
        self.assertEqual(literal, [], "a tool or test writes the floating tag literally instead of major_tag()")


if __name__ == "__main__":
    unittest.main()
