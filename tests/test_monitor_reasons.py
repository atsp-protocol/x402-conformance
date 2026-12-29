"""XC-603: the reasons that the monitor counts by name, in the package and in the receiver, against the specification."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import spec_read  # noqa: E402

SENDER, RECEIVER = "ts/src/monitor.ts", "deploy/cloudflare/mcp-container/src/monitor.mjs"
NEW = "invalid_exact_evm_facilitator_insufficient_balance"


def names(path: str) -> list[str]:
    text = (ROOT / path).read_text(encoding="utf-8")
    found = re.search(r"\b(?:MONITOR_)?REASONS\b[^=\n]*= \[(.*?)\];", text, re.S)
    if found is None:
        raise AssertionError(f"{path} has no list of reasons")
    return re.findall(r'"([^"]+)"', found[1])


def section_9(text: str) -> list[str]:
    """The error codes that section 9 lists, in its order."""
    part = re.search(r"(?ms)^## 9\. Error Handling$(.*?)(?=^## |\Z)", text)
    if part is None:
        raise AssertionError("the specification has no section 9 of that name")
    return re.findall(r"(?m)^- \*\*`([a-z0-9_]+)`\*\*:", part[1])


def specification() -> str:
    """As it stands in the snapshot that the code names."""
    commit = spec_read.read_against(str(ROOT))
    return (ROOT / f"docs/spec-snapshots/{commit}/specs/x402-specification-v2.md").read_text(encoding="utf-8")


def missing(text: str) -> dict[str, list[str]]:
    """For each of the two lists, what section 9 of this text has and the list's first part has not, or the other way round."""
    codes, out = section_9(text), {}
    for path in (SENDER, RECEIVER):
        if odd := sorted(set(codes) ^ set(names(path)[:len(codes)])):
            out[path] = odd
    return out


class Lists(unittest.TestCase):
    def test_both_have_the_new_name(self) -> None:
        for path in (SENDER, RECEIVER):
            self.assertEqual(names(path).count(NEW), 1, path)
        self.assertIn(f"- `{NEW}`", (ROOT / "docs/MONITOR.md").read_text(encoding="utf-8"))

    def test_the_receiver_knows_each_name_the_package_sends(self) -> None:
        sent = names(SENDER)
        self.assertGreater(len(sent), 35)
        self.assertEqual(len(sent), len(set(sent)))
        self.assertEqual(set(sent) - set(names(RECEIVER)), set(), "a report with one of these would be refused as a whole")


class Snapshot(unittest.TestCase):
    def test_both_hold_section_9_of_the_snapshot(self) -> None:
        self.assertGreaterEqual(len(section_9(specification())), 17)
        self.assertEqual(missing(specification()), {})

    def test_a_planted_new_name_is_named_as_missing(self) -> None:
        text = specification()
        last = f"- **`{section_9(text)[-1]}`**:"
        planted = missing(text.replace(last, f"- **`a_new_reason`**: Something new.\n{last}", 1))
        self.assertEqual({path: "a_new_reason" in odd for path, odd in planted.items()}, {SENDER: True, RECEIVER: True})
        gone = missing(text.replace(f"- **`{NEW}`**:", "- gone:", 1))
        self.assertEqual({path: NEW in odd for path, odd in gone.items()}, {SENDER: True, RECEIVER: True}, "one taken out")


if __name__ == "__main__":
    unittest.main()
