"""PyPI renders README.md without the repository around it: a relative link there is dead on the package page.
Every Markdown link target in README.md must be absolute (http/https or a fragment)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(([^)\s]+)")


class ReadmeLinks(unittest.TestCase):
    def test_every_link_target_is_absolute(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        relative = sorted({t for t in LINK.findall(text) if not t.startswith(("http://", "https://", "#", "mailto:"))})
        self.assertEqual(relative, [], "relative README links break on PyPI: " + ", ".join(relative))


if __name__ == "__main__":
    unittest.main()
