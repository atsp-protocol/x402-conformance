"""XC-306: the legal pages build only from approved text, a stated retention period and a support address that is never
committed."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("legal_pages", ROOT / "tools" / "legal_pages.py")
legal_pages = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(legal_pages)  # type: ignore[union-attr]
CONTACT = "help" + "@" + "example.test"


class LegalPages(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.legal = self.root / "docs" / "legal"
        shutil.copytree(ROOT / "docs" / "legal", self.legal)
        self.site = self.root / "docs" / "site" / "legal"

    def build(self, contact: str | None = CONTACT) -> tuple[int, str]:
        env = {k: v for k, v in os.environ.items() if k != "SUPPORT_CONTACT"}
        if contact is not None:
            env["SUPPORT_CONTACT"] = contact
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = legal_pages.main(["--root", str(self.root)])
        return rc, out.getvalue()

    def refused(self, why: str, contact: str | None = CONTACT) -> None:
        rc, out = self.build(contact)
        self.assertEqual(rc, 1, out)
        self.assertIn(why, out)
        self.assertFalse(self.site.exists(), "a refused build writes nothing")

    def test_the_pages_build_only_from_text_whose_approval_is_recorded(self) -> None:
        path = self.legal / "approval.json"
        good = json.loads(path.read_text(encoding="utf-8"))
        for name in ("privacy.md", "terms.md", "support.md"):
            path.write_text(json.dumps({k: v for k, v in good.items() if k != name}), encoding="utf-8")
            self.refused(f"{name} has no recorded approval")
            path.write_text(json.dumps({**good, name: {"sha256": good[name]["sha256"]}}), encoding="utf-8")
            self.refused(f"{name} has no recorded approval")   # approved by nobody, at no time
        path.unlink()
        self.refused("approval.json is missing")
        path.write_text(json.dumps(good), encoding="utf-8")
        rc, out = self.build()
        self.assertEqual(rc, 0, out)
        pages = {p: (self.site / p / "index.html").read_text(encoding="utf-8") for p in ("privacy", "terms", "support")}
        self.assertIn(f'<a href="mailto:{CONTACT}">{CONTACT}</a>', pages["support"])
        for page in pages.values():
            self.assertNotIn("{{", page)
            self.assertNotIn("**", page)

    def test_a_changed_file_is_unapproved_again(self) -> None:
        for name in ("privacy.md", "terms.md", "support.md"):
            path = self.legal / name
            good = path.read_bytes()
            path.write_bytes(good + b"\n")
            self.refused(f"{name} is not the approved text")
            path.write_bytes(good)

    def test_the_build_refuses_without_the_retention_value_or_the_support_secret(self) -> None:
        for bad in (None, "", "   ", "not an address", CONTACT + '"><script>'):
            self.refused("SUPPORT_CONTACT", bad)
        path = self.legal / "legal.json"
        for bad in ("{}", '{"retention_days": null}', '{"retention_days": 0}', '{"retention_days": "90"}', "[]", ""):
            path.write_text(bad, encoding="utf-8")
            self.refused("no retention_days")
        path.write_text('{"retention_days": 30}', encoding="utf-8")   # another period than the text states
        self.refused("legal.json 30")

    def test_each_number_of_days_is_held_against_its_own_subject(self) -> None:
        text = (ROOT / "docs" / "legal" / "privacy.md").read_text(encoding="utf-8")
        self.assertEqual(legal_pages.retention_days(ROOT, text), 90)
        self.assertEqual((text.count("35 days"), text.count("90 days")), (1, 1))
        kept = (ROOT / "deploy/cloudflare/mcp-container/src/monitor.mjs").read_text(encoding="utf-8")
        self.assertIn(f"export const KEEP_DAYS = {legal_pages.MONITOR_DAYS};", kept)
        swapped = text.replace("90 days", "x days").replace("35 days", "90 days").replace("x days", "35 days")
        bad = [text.replace(old, new) for old, new in (("35 days", "36 days"), ("35 days", "90 days"), ("35 days", "a while"),
                                                       ("90 days", "35 days"), ("90 days", "a while"))]
        for wrong in (*bad, swapped, text + "\nLogs are kept for 7 days.\n"):
            with self.assertRaises(legal_pages.Refused):
                legal_pages.retention_days(ROOT, wrong)
        # a page without the monitor is held against legal.json alone, as before
        self.assertEqual(legal_pages.retention_days(ROOT, "We keep the logs for 90 days."), 90)

    def test_the_privacy_policy_names_the_sign_in_data_its_retention_and_no_stored_token(self) -> None:
        text = " ".join((ROOT / "docs" / "legal" / "privacy.md").read_text(encoding="utf-8").split())
        for part in ("GitHub login and numeric id", "the scope of the token", "We keep nothing", "expires after one hour",
                     "No token outlives the session"):
            self.assertIn(part, text)
        # the hour is the code's own
        oauth = (ROOT / "ts" / "mcp" / "src" / "oauth.ts").read_text(encoding="utf-8")
        self.assertRegex(oauth, r"TOKEN_TTL_S = 3600\b")

    def test_no_e_mail_address_is_committed_in_the_legal_sources_or_pages(self) -> None:
        files = [p for d in ("docs/legal", "docs/site/legal") for p in (ROOT / d).rglob("*") if p.is_file()]
        self.assertGreaterEqual(len(files), 5)
        for p in files + [ROOT / "tools" / "legal_pages.py", ROOT / ".github" / "workflows" / "pages.yml"]:
            found = re.findall(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}", p.read_text(encoding="utf-8"))
            self.assertEqual(found, [], str(p.relative_to(ROOT)))
        workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        self.assertIn("SUPPORT_CONTACT: ${{ secrets.SUPPORT_CONTACT }}", workflow)


if __name__ == "__main__":
    unittest.main()
