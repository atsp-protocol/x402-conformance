"""A page that shows a command which starts a program names no program that isn't there, unless it says close by that the
program is the reader's own; and a page that promises a complete example says whose it is. (The faults: docs/USING.md showed
`node pay-once.mjs`, a file that no release holds; README.md's first block and AGENTS.md showed `node server.js` and nothing
near it said whose server that is; ts/README.md promised a client "a complete example" where the guide has a server's.)"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest

from tests.our_files import our_files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# not our pages: what is built or installed, and what holds other people's texts (the specification's snapshots, the corpus,
# the evidence of runs, fixtures)
SKIP_DIRS = {"dist", "action-dist", "work", "spec-snapshots", "corpus", "evidence", "fixtures",
             "store"}
# made from the contract, no page to copy from: the map holds the titles of its tasks, the table its criteria word for word
OF_THE_CONTRACT = {os.path.join("docs", "INTERDEPENDENCY.md"), os.path.join("docs", "VV.md")}
# a command with --start, and the file that its program is
START = re.compile(r"""--start[= ]+(?:"|&quot;|')?((?:node|python3?|npx tsx|tsx|uv run|uvicorn|bun|deno run)\s+"""
                   r"""[^"'&\n]*)""")
FILE = re.compile(r"([\w./-]+\.(?:mjs|cjs|js|ts|py))\b")
# how a page says that the program is the reader's own: of the thing that is started, never of the reader's client or
# shop at large
OWN = re.compile(r"your own (code|command|server|resource server|program|endpoints|machine)|your server's own start command"
                 r"|starts your server|points your server|stands for (a program of your own|your own)")
NEAR = 12   # lines before or after the first command on a page that names the file


def pages(root: str) -> list[str]:
    found = [os.path.relpath(f, root) for f in our_files(root, SKIP_DIRS) if f.suffix in (".md", ".txt", ".html")]
    return sorted(p for p in found if p not in OF_THE_CONTRACT)


def started(root: str) -> list[tuple[str, int, str, bool, bool]]:
    """Every program a page starts for the first time: the page, the line, the file, whether the file is in the tree (from the
    root or from the page's folder), and whether the page says within NEAR lines that it is the reader's own."""
    out = []
    for page in pages(root):
        with open(os.path.join(root, page), encoding="utf-8", errors="replace") as f:
            lines = f.read().split("\n")
        seen: set[str] = set()
        for i, line in enumerate(lines):
            for command in START.findall(line):
                for name in FILE.findall(command):
                    if name in seen:
                        continue
                    seen.add(name)
                    there = any(os.path.isfile(os.path.join(root, base, name)) for base in ("", os.path.dirname(page)))
                    own = any(OWN.search(near) for near in lines[max(0, i - NEAR):i + NEAR + 1])
                    out.append((page, i + 1, name, there, own))
    return out


def faults(root: str) -> list[str]:
    out = [f"{page}:{line}: the command starts {name}: no such file, and nothing within {NEAR} lines says whose it is"
           for page, line, name, there, own in started(root) if not there and not own]
    for page in pages(root):
        with open(os.path.join(root, page), encoding="utf-8", errors="replace") as f:
            flat = " ".join(f.read().split())
        for sentence in re.split(r"(?<=\.)\s+", flat):
            if "complete example" in sentence and not re.search(r"complete example for a (server|client)\b", sentence):
                out.append(f"{page}: 'a complete example' without saying whose: {sentence[-160:]}")
    return out


class Pages(unittest.TestCase):
    def test_no_page_starts_a_buyers_program_that_is_not_there_without_saying_it_is_the_readers_own(self) -> None:
        self.assertEqual(faults(ROOT), [])
        # the rule looked at something: these pages start a program that is the reader's own, and one promises an example
        looked = {(page, name) for page, _, name, there, _ in started(ROOT) if not there}
        for pair in (("README.md", "server.js"), ("AGENTS.md", "server.js"), (os.path.join("docs", "USING.md"), "pay-once.mjs"),
                     (os.path.join("docs", "USING.md"), "facilitator.js"), (os.path.join("docs", "GUIDE.md"), "server.js")):
            self.assertIn(pair, looked, f"{pair[0]} no longer starts {pair[1]}: nothing is held there")
        # a program that IS in the tree is found as such: the payment record's own servers, from their page's folder
        self.assertIn((os.path.join("examples", "payment-record", "README.md"), os.path.join("express", "server.mjs"), True),
                      {(page, name, there) for page, _, name, there, _ in started(ROOT)})
        with open(os.path.join(ROOT, "ts", "README.md"), encoding="utf-8") as f:
            self.assertIn("complete example for a server", " ".join(f.read().split()))

    def test_a_page_with_a_program_that_is_not_there_is_found(self) -> None:
        # the control: the same pages without the four sentences
        copy = tempfile.mkdtemp(prefix="x402-buyer-pages-")
        self.addCleanup(shutil.rmtree, copy, True)
        for page in pages(ROOT):
            os.makedirs(os.path.dirname(os.path.join(copy, page)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, page), os.path.join(copy, page))
        os.makedirs(os.path.join(copy, "examples", "payment-record", "express"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "examples", "payment-record", "express", "server.mjs"),
                    os.path.join(copy, "examples", "payment-record", "express", "server.mjs"))
        os.makedirs(os.path.join(copy, "examples", "payment-record", "fastapi"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "examples", "payment-record", "fastapi", "server.py"),
                    os.path.join(copy, "examples", "payment-record", "fastapi", "server.py"))
        self.assertEqual(faults(copy), [])
        cuts = ((os.path.join("docs", "USING.md"), "stands for a program of your own", "is the program"),
                ("README.md", "; server.js stands for your own server", ""),
                ("AGENTS.md", "   # server.js stands for your own server", ""),
                (os.path.join("ts", "README.md"), "a complete example for a server; for a client",
                 "a complete example; for a client"))
        for page, cut, put in cuts:
            with open(os.path.join(copy, page), encoding="utf-8") as f:
                text = f.read()
            self.assertEqual(text.count(cut), 1, f"{page}: the words this control cuts are not there once")
            with open(os.path.join(copy, page), "w", encoding="utf-8") as f:
                f.write(text.replace(cut, put))
        found = faults(copy)
        self.assertEqual(sorted(f.split(":")[0] for f in found), ["AGENTS.md", "README.md", os.path.join("docs", "USING.md"),
                                                                 os.path.join("ts", "README.md")], found)


if __name__ == "__main__":
    unittest.main()
