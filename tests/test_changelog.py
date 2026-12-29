"""XC-299: changelog fragments. Each pull request adds changes/<name>.md naming its task; the release assembles them;
the gate fails a pull request that changes source and adds no fragment, unless a commit says why."""

from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import scratch

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("changelog", ROOT / "tools" / "changelog.py")
changelog = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(changelog)  # type: ignore[union-attr]

BASE = "# Changelog\n\n## Unreleased\n- an earlier entry\n\n## 1.0.0 (2026-01-01)\n- the first release\n"


def repo() -> Path:
    root = Path(tempfile.mkdtemp())
    (root / "changes").mkdir()
    (root / "CHANGELOG.md").write_text(BASE, encoding="utf-8")
    return root


class Fragments(unittest.TestCase):
    def test_release_assembles_every_fragment_under_the_version_heading_and_empties_changes(self) -> None:
        root = repo()
        (root / "changes" / "a.md").write_text("XC-1: the first change\n", encoding="utf-8")
        (root / "changes" / "b.md").write_text("XC-2: the second change\n", encoding="utf-8")
        heading = changelog.release(root, "2.0.0", "2026-12-21")
        self.assertEqual(heading, "## 2.0.0 (2026-12-21)")
        text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        section = text.split(heading, 1)[1].split("\n## ", 1)[0]
        self.assertIn("- XC-1: the first change", section)
        self.assertIn("- XC-2: the second change", section)
        self.assertTrue(text.index("## Unreleased") < text.index(heading) < text.index("## 1.0.0"))
        self.assertEqual(list((root / "changes").glob("*.md")), [])

    def test_release_folds_into_a_section_the_version_already_has(self) -> None:
        root = repo()
        (root / "CHANGELOG.md").write_text("# Changelog\n## Unreleased\n- XC-8: left over\n  on two lines\n\n"
                                           "## 2.0.0 (2026-12-20)\n"
                                           "- XC-1: already here\n\n## 1.0.0 (2026-01-01)\n- first\n", encoding="utf-8")
        (root / "changes" / "a.md").write_text("XC-30: thirty\n", encoding="utf-8")
        (root / "changes" / "z.md").write_text("- XC-9: nine\n", encoding="utf-8")
        changelog.release(root, "2.0.0", "2026-12-22")
        self.assertEqual((root / "CHANGELOG.md").read_text(encoding="utf-8"),
                         "# Changelog\n## Unreleased\n\n## 2.0.0 (2026-12-22)\n- XC-9: nine\n- XC-30: thirty\n"
                         "- XC-8: left over\n"
                         "  on two lines\n- XC-1: already here\n\n## 1.0.0 (2026-01-01)\n- first\n")
        with self.assertRaises(SystemExit):   # nothing left: a second release changes nothing
            changelog.release(root, "2.0.0", "2026-12-23")

    def test_check_fails_on_a_fragment_that_is_empty_or_names_no_task(self) -> None:
        root = repo()
        (root / "changes" / "empty.md").write_text("   \n", encoding="utf-8")
        (root / "changes" / "notask.md").write_text("a change with no task named\n", encoding="utf-8")
        problems = changelog.fragment_problems(root)
        self.assertTrue(any("empty.md" in p for p in problems), problems)
        self.assertTrue(any("notask.md" in p for p in problems), problems)
        (root / "changes" / "good.md").write_text("XC-9: a good change\n", encoding="utf-8")
        self.assertFalse(any("good.md" in p for p in changelog.fragment_problems(root)))


class Gate(unittest.TestCase):
    def test_a_pull_request_that_changes_source_with_no_fragment_fails(self) -> None:
        self.assertTrue(changelog.gate_problems(["src/x402conf/check.py", "tests/test_check.py"], ["fix a check"]))
        self.assertTrue(changelog.gate_problems(["ts/mcp/src/server.ts"], ["change the server"]))

    def test_changelog_none_with_a_reason_in_a_commit_message_passes(self) -> None:
        self.assertEqual(changelog.gate_problems(["ts/mcp/src/server.ts"],
                                                 ["refactor the server\n\nChangelog: none - no behaviour change"]), [])
        # an empty reason is not a reason
        self.assertTrue(changelog.gate_problems(["src/x.py"], ["x\n\nChangelog: none - "]))

    def test_ci_runs_the_check_beside_the_gate_so_an_empty_fragment_fails(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("python3 tools/changelog.py --check && python3 tools/changelog.py --gate --base", ci)
        root = repo()
        (root / "changes" / "empty.md").write_text("\n", encoding="utf-8")
        self.assertEqual(changelog.main(["--root", str(root), "--check"]), 1)

    def test_deleting_a_fragment_is_not_adding_one(self) -> None:
        root = repo()
        def git(*a: str) -> None:
            subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *a],
                           check=True, capture_output=True)

        scratch.init(root, "-b", "main")
        (root / "src").mkdir()
        (root / "src" / "x.py").write_text("1\n", encoding="utf-8")
        (root / "changes" / "old.md").write_text("XC-1: old\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        git("switch", "-q", "-c", "work")
        (root / "src" / "x.py").write_text("2\n", encoding="utf-8")
        (root / "changes" / "old.md").unlink()
        git("commit", "-q", "-am", "change")
        self.assertEqual(changelog.main(["--root", str(root), "--gate", "--base", "main"]), 1)

    def test_a_pull_request_that_changes_no_source_needs_no_fragment(self) -> None:
        self.assertEqual(changelog.gate_problems(["docs/ROADMAP.md", "tests/test_x.py"], ["docs"]), [])
        self.assertEqual(changelog.gate_problems(["changes/a.md"], ["the fragment"]), [])
        self.assertEqual(changelog.gate_problems(["src/x.py", "changes/a.md"], ["fix, with a fragment"]), [])


if __name__ == "__main__":
    unittest.main()
