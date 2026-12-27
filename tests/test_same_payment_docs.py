"""XC-467: what the texts say of a pass of R35, now that the copies meet every time and not by chance."""
from __future__ import annotations

import os
import re
import unittest

from x402conf.fix_texts import FIX_TEXTS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def flat(text: str) -> str:
    return " ".join(text.replace("*", "").replace("`", "").split())


def newest(page: str, heading: str) -> str:
    """The first section of a page whose heading begins so: the release this tree is."""
    m = re.search(rf"^{heading}[^\n]*\n(.*?)(?=^## |\Z)", read(page), re.S | re.M)
    assert m is not None, page
    return m.group(1)


class Pages(unittest.TestCase):
    def test_the_note_is_stricter_and_the_fix_text_says_what_a_pass_shows(self) -> None:
        note = newest("CHANGELOG.md", r"## [0-9]+\.[0-9]+\.[0-9]+ ")
        stricter = [flat(x) for x in re.findall(r"(?ms)^- Stricter:.*?(?=^- |\Z)", note)]
        self.assertEqual(len(stricter), 1, "one line that starts with Stricter:")
        self.assertRegex(stricter[0], r"XC-467\b")
        self.assertIn("R35, R12 and R13 no longer pass a racy shop by chance", stricter[0])
        self.assertIn("a pass of R35 by an older version is no proof", stricter[0])
        own = [flat(x) for x in re.findall(r"(?ms)^- XC-467:.*?(?=^- |\Z)", note)]
        self.assertEqual(len(own), 1, "the task's own entry")
        for part in ("holds its answers to /verify until every copy has asked, or 300 ms have passed",
                     "passed 2 of 16 runs", "THIS IS STRICTER", "waits 300 ms longer"):
            self.assertIn(part, own[0])
        m = re.search(r"^## R35\n(.*?)(?=^## |\Z)", read("docs/FIXES.md"), re.S | re.M)
        assert m is not None
        fix = flat(m.group(1))
        for part in ("What a pass shows.", "holds the answers to /verify until every copy has asked, or 300 ms have passed",
                     "the copies meet between your look-up and your record every time",
                     "It shows no more: copies that reach two instances are [R13](#r13)'s question",
                     "a pass by an older version is no proof"):
            self.assertIn(part, fix)
        # the short text a failed result carries is the first sentences of "How to fix it", unmoved: what a pass shows is no fix
        self.assertTrue(fix.split("How to fix it. ", 1)[1].startswith(flat(FIX_TEXTS["R35"])))
        self.assertNotIn("pass shows", FIX_TEXTS["R35"])
        self.assertIn("XC-467", flat(newest("docs/RELEASES.md", r"## [0-9]+\.[0-9]+\.[0-9]+")))


if __name__ == "__main__":
    unittest.main()
