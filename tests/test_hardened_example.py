"""XC-340: docs/FIXES.md shows, for each check of --full, the lines of the hardened example that pass it."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDS = ("R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30", "R35")
LINK = re.compile(r"\[hardened-server\.ts, lines (\d+) to (\d+)\]\(https://github\.com/atsp-protocol/x402-conformance/blob/main/"
                  r"ts/example/hardened-server\.ts#L(\d+)-L(\d+)\)")


class HardenedExample(unittest.TestCase):
    def test_each_fixes_section_links_lines_of_the_example_that_exist(self) -> None:
        with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
            sections = dict(re.findall(r"^## (R\d+)\n((?:(?!^## ).*\n?)+)", f.read(), re.M))
        with open(os.path.join(ROOT, "ts", "example", "hardened-server.ts"), encoding="utf-8") as f:
            lines = f.read().split("\n")
        # Every section that links the example is held, not only the eight of --full: R32's link came later, and when
        # two slices that each moved the example's lines met, it pointed at R23's lines and nothing said so.
        linking = [rid for rid, body in sections.items() if "hardened-server.ts" in body]
        self.assertEqual([rid for rid in IDS if rid not in linking], [], "a check of --full links no lines of the example")
        for rid in linking:
            with self.subTest(rid):
                found = LINK.findall(sections[rid])
                self.assertEqual(len(found), 1, f"{rid}: one link to the example, not {len(found)}")
                m = LINK.search(sections[rid])
                assert m, f"{rid} links no lines of the example"
                first, last = int(m.group(1)), int(m.group(2))
                self.assertEqual((m.group(3), m.group(4)), (m.group(1), m.group(2)), "the text and the link name other lines")
                self.assertTrue(1 <= first < last <= len(lines))
                # the lines say themselves which check they are for, so an edit above them cannot move the link off
                self.assertRegex(lines[first - 1], rf"^\s*// {rid}: ")
                self.assertRegex("\n".join(lines[first - 1:last]), r"\n\s*[^/\s]", "the lines hold code")


if __name__ == "__main__":
    unittest.main()
