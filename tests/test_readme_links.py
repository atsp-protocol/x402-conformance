"""README.md is also the PyPI page (pyproject: readme = "README.md"), where a relative link has no repository to resolve
against and breaks (deep-analysis D1, A08). Every Markdown link and every src/href in README.md is absolute (https://,
http:// or mailto:) or an in-page anchor (#...)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINK = re.compile(r"\]\(([^)\s]+)\)|(?:src|href)=\"([^\"]+)\"")


class ReadmeLinks(unittest.TestCase):
    def test_every_link_is_absolute_or_an_anchor(self) -> None:
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            lines = f.read().split("\n")
        bad, seen = [], 0
        for n, line in enumerate(lines, 1):
            for m in LINK.finditer(line):
                u = m.group(1) or m.group(2)
                seen += 1
                if not re.match(r"(https?:|mailto:|#)", u):
                    bad.append(f"README.md:{n}: {u}")
        self.assertGreater(seen, 20)
        self.assertEqual(bad, [], "relative links break on PyPI:\n" + "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
