"""XC-422: C12 on the command line, and what its texts say and don't."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CLI, CLIENT = ROOT / "ts/dist/src/cli.js", ROOT / "ts/dist/test/command-client.js"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def client(*args: str) -> dict[str, Any]:
    node = shutil.which("node")
    if not node or not CLI.exists():
        raise AssertionError("node and ts/dist are needed: cd ts && npm ci && npm run build")
    p = subprocess.run([node, str(CLI), "client", *args], capture_output=True, text=True, timeout=300)
    return dict(json.loads(p.stdout))


def note() -> str:
    """The change note: the file under changes/ until a release takes it into CHANGELOG.md, then its entry there."""
    if (ROOT / "changes" / "xc-422.md").is_file():
        return read("changes/xc-422.md")
    found = re.search(r"^- XC-422:.*\n(?:  .*\n)*", read("CHANGELOG.md"), re.M)
    assert found, "CHANGELOG.md has no entry for XC-422"
    return found.group(0)


class C12(unittest.TestCase):
    def test_the_client_command_lists_and_runs_c12(self) -> None:
        listed = client("--list-checks", "--json")
        self.assertIn("C12", [c["id"] for c in listed["checks"]])
        start = f'node "{CLIENT}"'
        held = ("--holds", "payee,asset,scheme,amount,resource")
        for fault, want in (("", "pass"), (" C12", "fail")):
            row = next(r for r in client("--start", start + fault, *held)["results"] if r["check"].startswith("C12 "))
            self.assertEqual(row.get("status"), want, row)
        self.assertRegex(row["detail"]["error"], r"^amount: it signed a payment when the seller asked for one atomic unit more")

    def test_the_proposal_and_the_fix_text_are_there_and_offer_no_guard(self) -> None:
        proposal, fixes = read("docs/proposals/checks/C12.md"), read("docs/FIXES.md")
        fix = fixes.split("## C12\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Version 2, section 12.1, leaves spending controls to the implementation", proposal)
        self.assertIn("no fault of the SDK", " ".join(proposal.split()))
        for part in ("onBeforePaymentCreation", "Terms copied from the seller's own page change with the seller", "hardening"):
            self.assertIn(part, fix)
        source = read("ts/src/client-terms.ts")
        self.assertIn("it is no guard for one", source)
        # the package hands out the check and its words, and nothing that decides for a buyer
        line = next(ln for ln in read("ts/src/index.ts").splitlines() if "client-terms.js" in ln)
        inside = line.split("{", 1)[1].split("}", 1)[0]
        names = re.findall(r"\w+", inside.replace("type ", ""))
        self.assertEqual(set(names), {"checkClientKeepsTerms", "C12", "TERMS", "TERMS_MAX_ATOMIC", "AgreedTerms", "Term",
                                      "TermsClient", "TermsOptions"})
        texts = proposal + fix + source + note()
        offers = r"\b(our|this suite's) (guard|gate|protection)\b|\bwe protect\b|\bprotects (your|the) (buyer|money|wallet)"
        self.assertNotRegex(texts.lower(), offers)
        self.assertRegex("our guard protects your money", offers, "the pattern sees such words")


if __name__ == "__main__":
    unittest.main()
