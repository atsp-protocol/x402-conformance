"""A doc line that links a dated evidence run names the suite version that made it.

evidence/devnet was made by x402-conformance 1.1.0 and evidence/2026-10-20-v1.3.0 by 1.3.0. They are dated records, so
their old versions are right; the defect was docs citing them as results without saying which version ran. Every
Markdown link (README.md and docs/*.md) to an evidence folder that holds a run.json must carry, on the same line,
'x402-conformance <the version in that run.json's tool field>'."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# a relative link (evidence/x, ../evidence/x) or the README's absolute form, which PyPI needs
# (https://github.com/atsp-protocol/x402-conformance/tree/main/evidence/x)
LINK = re.compile(r"\]\((?:\.\./|https://github\.com/atsp-protocol/x402-conformance/(?:tree|blob)/main/)?"
                  r"(evidence/[A-Za-z0-9._-]+)/?\)")


def run_version(folder: str) -> str | None:
    p = os.path.join(ROOT, folder, "run.json")
    if not os.path.isfile(p):
        return None
    with open(p) as f:
        tool = json.load(f).get("tool", "")
    m = re.match(r"x402-conformance (\S+)$", tool)
    return m.group(1) if m else None


class EvidenceVersions(unittest.TestCase):
    def test_every_link_to_a_dated_run_names_its_version(self) -> None:
        missing, checked = [], 0
        for doc in [os.path.join(ROOT, "README.md")] + sorted(glob.glob(os.path.join(ROOT, "docs", "*.md"))):
            with open(doc, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for folder in LINK.findall(line):
                        version = run_version(folder)
                        if version is None:
                            continue
                        checked += 1
                        if f"x402-conformance {version}" not in line:
                            missing.append(f"{os.path.relpath(doc, ROOT)}:{n} links {folder} (made by {version})")
        self.assertGreaterEqual(checked, 5)
        self.assertEqual(missing, [], "\n".join(missing))


if __name__ == "__main__":
    unittest.main()
