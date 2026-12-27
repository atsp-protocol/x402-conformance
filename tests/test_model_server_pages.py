"""XC-487: the model server keeps its record in a file of its own, `payment-file.ts`. No page tells a reader to copy or take
`hardened-server.ts` without it, and the release's notes say that the record lies in a file and that a restart keeps it."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest

from tests.our_files import our_files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE, BESIDE = "hardened-server.ts", "payment-file.ts"
OFFERS = re.compile(   # what a reader is told to do
    r"\bcop(y|ied|ying)\b|\b(take|use|adopt|start (from|with)|base (it|yours|your \w+) on) (the|that|this|it|`)", re.I)
SKIP_DIRS = {"dist", "action-dist", "work"}
MAP_OF_TASKS = os.path.join("docs", "INTERDEPENDENCY.md")   # generated: titles of tasks and lists of files, no advice
WITH_HISTORY = {"CHANGELOG.md": r"(?m)^## 2\.1\.0\b", os.path.join("docs", "RELEASES.md"): r"(?m)^## 2\.1\.0\b"}
NOTES = (re.compile(r"record in a file"), re.compile(r"forgot every payment at a restart"))


def pages(root: str) -> list[str]:
    found = [os.path.relpath(f, root) for f in our_files(root, SKIP_DIRS) if f.suffix in (".md", ".txt")]
    return sorted(p for p in found if p != MAP_OF_TASKS)


def current(root: str, page: str) -> str:
    """The page's text; of a page that keeps the notes of old releases, the part above release 2.1.0: old notes stay."""
    with open(os.path.join(root, page), encoding="utf-8") as f:
        text = f.read()
    cut = WITH_HISTORY.get(page) and re.search(WITH_HISTORY[page], text)
    return text[:cut.start()] if cut else text


def offers(root: str) -> list[tuple[str, str, bool]]:
    """Every sentence that tells a reader to copy or take the file: the page, the sentence, and whether its paragraph names
    the file that keeps the record, to be copied with it."""
    out = []
    for page in pages(root):
        for paragraph in re.split(r"\n\s*\n|\n(?=- )", current(root, page)):
            if FILE not in paragraph:
                continue
            said = BESIDE in paragraph
            for sentence in re.split(r"(?<=\.)\s+", " ".join(paragraph.split())):
                if FILE in sentence and OFFERS.search(sentence):
                    out.append((page, sentence, said))
    return out


class Pages(unittest.TestCase):
    def test_no_page_offers_the_file_without_the_one_that_keeps_its_record(self) -> None:
        found = offers(ROOT)
        self.assertEqual([(page, sentence) for page, sentence, said in found if not said], [],
                         "a page tells a reader to copy or take the file without payment-file.ts beside it")
        # the rule looked at something: both pages of release notes tell a reader to take the file
        for page in ("CHANGELOG.md", os.path.join("docs", "RELEASES.md")):
            self.assertIn(page, {p for p, _, _ in found}, f"{page} no longer names the file for copying: nothing is held there")
        for page in WITH_HISTORY:
            for note in NOTES:
                self.assertRegex(" ".join(current(ROOT, page).split()), note, f"{page}: no word on the record and a restart")

    def test_a_page_that_offers_the_file_without_the_sentence_is_found(self) -> None:
        # the control: two pages of the test's own: one offers the file alone, one names the other with it
        copy = tempfile.mkdtemp(prefix="x402-pages-")
        self.addCleanup(shutil.rmtree, copy, True)
        with open(os.path.join(copy, "BARE.md"), "w", encoding="utf-8") as f:
            f.write("# A page\n\nFor a server that passes, copy `ts/example/hardened-server.ts`.\n")
        for n, words in enumerate(("Use", "Start from", "Adopt", "Base yours on", "Take")):   # advice in other words is advice
            with open(os.path.join(copy, f"W{n}.md"), "w", encoding="utf-8") as f:
                f.write(f"# A page\n\n{words} `ts/example/hardened-server.ts`.\n")
        self.assertEqual(sorted((page, said) for page, _, said in offers(copy)),
                         [("BARE.md", False), *((f"W{n}.md", False) for n in range(5))])
        for n in range(5):
            os.unlink(os.path.join(copy, f"W{n}.md"))
        with open(os.path.join(copy, "SAID.md"), "w", encoding="utf-8") as f:
            f.write("# A page\n\nFor a server that passes, copy `ts/example/hardened-server.ts` and\n"
                    "`ts/example/payment-file.ts`.\n\nElsewhere: take the new `hardened-server.ts`.\n")
        found = offers(copy)
        self.assertEqual(sorted((page, said) for page, _, said in found),
                         [("BARE.md", False), ("SAID.md", False), ("SAID.md", True)])
        self.assertEqual([s for p, s, said in found if p == "SAID.md" and not said],
                         ["Elsewhere: take the new `hardened-server.ts`."])


if __name__ == "__main__":
    unittest.main()
