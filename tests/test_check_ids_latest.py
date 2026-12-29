"""XC-398: the published texts are held against the newest release too, not only against v1.6.0."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from tests import scratch  # noqa: E402

import check_ids as C  # noqa: E402


class Latest(unittest.TestCase):
    def test_ci_compares_with_the_latest_release_and_still_with_1_6_0(self) -> None:
        jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
        runs = [ln.strip() for j in jobs.values() for s in j["steps"] for ln in str(s.get("run", "")).splitlines()]
        for since in ("v1.6.0", "latest"):
            self.assertIn(f"python3 tools/check_ids.py --check --since {since}", runs)

    def test_a_text_changed_since_the_latest_release_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)

            def git(*a: str) -> None:
                who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "tag.gpgsign=false")
                subprocess.run(["git", "-C", d, *who, *a], check=True, capture_output=True)
            (root / "docs").mkdir()
            (root / "pyproject.toml").write_text('version = "1.9.0"\n', encoding="utf-8")
            (root / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
            scratch.init(d)
            git("add", ".")
            git("commit", "-q", "-m", "x")
            for tag in ("v1.6.0", "v1.9.0", "v1.10.0"):        # 1.10.0 is newer than 1.9.0
                git("tag", tag)
            old, new = ({"A1": {"basis": f"{w} words", "profile": "normative"}} for w in ("old", "new"))
            asked: list[str] = []

            def at(_root: str, ref: str) -> dict[str, dict[str, str]]:
                asked.append(ref)
                return {} if ref == "v1.6.0" else old           # younger than v1.6.0: the old comparison sees nothing
            for now, want in ((new, 1), (old, 0)):
                entry = C.make_entry("A1", now["A1"], "v1.9.0", "active")
                (root / "docs/check-ids.json").write_text(json.dumps({"ids": [entry]}, indent=2) + "\n", encoding="utf-8")
                out = io.StringIO()
                with mock.patch.object(C, "current_catalog", lambda _r, now=now: now), mock.patch.object(C, "catalog_at", at), \
                        contextlib.redirect_stdout(out):
                    self.assertEqual(C.main(["--check", "--since", "v1.6.0", "--root", d]), 0, out.getvalue())
                    asked.clear()
                    self.assertEqual(C.main(["--check", "--since", "latest", "--root", d]), want, out.getvalue())
                self.assertEqual(asked[0], "v1.10.0")
                self.assertEqual("silent A1" in out.getvalue(), want == 1)

    def test_a_deprecated_check_that_still_runs_is_deprecated_in_the_register(self) -> None:
        now = {"R1": {"basis": "x", "profile": "p"}, "R2": {"basis": "y", "profile": "p", "deprecated": "R3"}}
        got = C.build_registry(now, {}, {})
        self.assertEqual({e["id"]: e["status"] for e in got}, {"R1": "active", "R2": "deprecated"})
        ids = {e["id"]: e["status"] for e in json.loads((ROOT / "docs/check-ids.json").read_text(encoding="utf-8"))["ids"]}
        self.assertEqual([k for k, v in ids.items() if v == "deprecated"], ["R15", "R28"])

    def test_the_changelog_says_that_f15_and_f16_were_narrowed_in_1_8_0(self) -> None:
        text = " ".join((ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split())
        self.assertRegex(text, r"1\.8\.0 changed the published texts of F15 and F16 without a word here")
        self.assertIn("Their ids and today's texts stay", text)


if __name__ == "__main__":
    unittest.main()
