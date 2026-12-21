"""XC-307: the icons render only from the approved mark, at their exact sizes, and --check fails on a stale or
unapproved set."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("brand_icons", ROOT / "tools" / "brand_icons.py")
brand_icons = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(brand_icons)  # type: ignore[union-attr]


def run(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = brand_icons.main(["--root", str(root), *args])
    return rc, out.getvalue()


class BrandIcons(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.brand = self.root / "docs" / "site" / "brand"
        shutil.copytree(ROOT / "docs" / "site" / "brand", self.brand)

    def drop_icons(self) -> None:
        for p in self.brand.glob("*.png"):
            p.unlink()

    def test_the_icons_render_only_from_the_approved_mark(self) -> None:
        self.drop_icons()
        mark = self.brand / "mark.svg"
        good, approval = mark.read_bytes(), (self.brand / "approval.json").read_text(encoding="utf-8")
        mark.write_bytes(good.replace(b"#0f172a", b"#0f172b"))   # one changed character is another mark
        rc, out = run(self.root)
        self.assertEqual((rc, list(self.brand.glob("*.png"))), (1, []), out)
        self.assertIn("not the approved one", out)
        mark.write_bytes(good)
        for bad in ("{}", json.dumps({"mark.svg": {"sha256": brand_icons.sha256(good)}})):   # no approval, or by nobody
            (self.brand / "approval.json").write_text(bad, encoding="utf-8")
            self.assertEqual((run(self.root)[0], list(self.brand.glob("*.png"))), (1, []))
        (self.brand / "approval.json").write_text(approval, encoding="utf-8")
        self.assertEqual(run(self.root)[0], 0)
        self.assertEqual(sorted(p.name for p in self.brand.glob("*.png")), ["icon-192.png", "icon-48.png", "icon-512.png"])

    def test_each_icon_is_square_at_its_exact_size(self) -> None:
        for size in (512, 192, 48):
            data = (ROOT / "docs" / "site" / "brand" / f"icon-{size}.png").read_bytes()
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))
            w, h, px = brand_icons.read_png(data)
            self.assertEqual((w, h, len(px)), (size, size, size * size * 4))
            at = lambda x, y, n=size, p=px: tuple(p[(int(y * n) * n + int(x * n)) * 4:][:4])  # noqa: E731
            self.assertEqual(at(0, 0)[3], 0, "the corner is clear")
            self.assertEqual(at(0.5, 0.15), (15, 23, 42, 255), "the square")
            self.assertEqual(at(220 / 512, 352 / 512), (255, 255, 255, 255), "the check mark")

    def test_check_fails_on_a_stale_or_unapproved_set(self) -> None:
        self.assertEqual(run(self.root, "--check")[0], 0)
        small = self.brand / "icon-48.png"
        good = small.read_bytes()
        w, _, px = brand_icons.read_png(good)
        small.write_bytes(brand_icons.png(bytes([px[0] ^ 1]) + px[1:], w))   # one pixel is enough
        self.assertIn("icon-48.png is stale", run(self.root, "--check")[1])
        small.write_bytes((self.brand / "icon-192.png").read_bytes())
        self.assertIn("icon-48.png is 192 by 192", run(self.root, "--check")[1])
        small.unlink()
        self.assertEqual(run(self.root, "--check")[0], 1)
        small.write_bytes(good)
        (self.brand / "approval.json").unlink()
        rc, out = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("records no approval", out)


if __name__ == "__main__":
    unittest.main()
