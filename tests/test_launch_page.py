"""XC-295: docs/LAUNCH.md names only published matrix rows that carry a listing consent record, and is current."""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("launch_page", ROOT / "tools" / "launch_page.py")
launch_page = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(launch_page)  # type: ignore[union-attr]


def copy_matrix(dst: Path) -> None:
    (dst / "docs" / "site" / "matrix").mkdir(parents=True)
    (dst / "matrix" / "rows").mkdir(parents=True)
    shutil.copy(ROOT / "docs" / "site" / "matrix" / "rows.json", dst / "docs" / "site" / "matrix" / "rows.json")
    for f in (ROOT / "matrix" / "rows").glob("*.json"):
        shutil.copy(f, dst / "matrix" / "rows" / f.name)


class LaunchPage(unittest.TestCase):
    def test_the_page_is_built_only_from_consented_published_rows_and_the_range(self) -> None:
        rows = launch_page.published_rows(ROOT)
        pub = json.loads((ROOT / "docs" / "site" / "matrix" / "rows.json").read_text(encoding="utf-8"))
        published = {str(e.get("slug")) for e in (pub if isinstance(pub, list) else pub.get("rows", []))}
        for r in rows:
            self.assertIn(r["slug"], published)
            self.assertIs(r["consent"]["listing"], True)
        text = launch_page.page(ROOT)
        has_range = (ROOT / launch_page.RANGE_SOURCE).is_file()
        self.assertEqual("## The Range" in text, has_range)
        self.assertNotIn("not part of this page", text)
        for r in rows:
            self.assertIn(r.get("project", r["slug"]), text)

    def test_every_client_named_has_a_listing_consent_record(self) -> None:
        text = launch_page.page(ROOT)
        for r in launch_page.published_rows(ROOT):
            record = json.loads((ROOT / "matrix" / "rows" / f"{r['slug']}.json").read_text(encoding="utf-8"))
            if r.get("project", r["slug"]) in text:
                self.assertIs(record["consent"]["listing"], True, r["slug"])

    def test_no_row_without_listing_consent_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy_matrix(root)
            target = next(iter(launch_page.published_rows(root)))
            path = root / "matrix" / "rows" / f"{target['slug']}.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            record["consent"]["listing"] = False
            path.write_text(json.dumps(record), encoding="utf-8")
            text = launch_page.page(root)
            self.assertNotIn(target.get("project", target["slug"]), text)
            self.assertNotIn(target["slug"], [r["slug"] for r in launch_page.published_rows(root)])

    def test_a_row_without_a_consent_file_is_not_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy_matrix(root)
            target = next(iter(launch_page.published_rows(root)))
            (root / "matrix" / "rows" / f"{target['slug']}.json").unlink()
            self.assertNotIn(target["slug"], [r["slug"] for r in launch_page.published_rows(root)])
            self.assertNotIn(target.get("project", target["slug"]), launch_page.page(root))

    def test_a_null_tier_is_an_empty_cell_never_the_word_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy_matrix(root)
            path = root / "matrix" / "rows" / "epochrail.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            record["tier"] = None
            path.write_text(json.dumps(record), encoding="utf-8")
            text = launch_page.page(root)
            row = next(line for line in text.splitlines() if line.startswith("| EpochRail"))
            self.assertNotIn("None", text)
            self.assertEqual(row.split("|")[4].strip(), "")

    def test_the_range_section_is_derived_from_range_py_when_it_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy_matrix(root)
            (root / "src" / "x402conf").mkdir(parents=True)
            (root / "src" / "x402conf" / "range.py").write_text('"""A hosted catalogue of broken answers.\n\nMore."""\n',
                                                                encoding="utf-8")
            text = launch_page.page(root)
            self.assertIn("## The Range", text)
            self.assertIn("A hosted catalogue of broken answers.", text)
            self.assertIn("https://github.com/atsp-protocol/x402-conformance/blob/main/src/x402conf/range.py", text)
            self.assertNotIn("](src/", text)  # a relative link from docs/ resolves to nothing

    def test_the_page_is_current(self) -> None:
        self.assertEqual(launch_page.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
