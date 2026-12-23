"""XC-227: nothing that worked in 1.7.0 is removed, and an empty consent lists nothing."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import maintainer_run as M  # noqa: E402
import surface  # noqa: E402

SNAP = os.path.join(ROOT, "docs", "compat", "surface-1.7.0.json")


class Surface(unittest.TestCase):
    def setUp(self):
        self.want = json.load(open(SNAP, encoding="utf-8"))
        self.cur = surface.collect(None)

    def test_every_1_7_0_surface_entry_exists_at_head(self):
        self.assertEqual(surface.missing_entries(self.want, self.cur), [])
        self.assertTrue(self.want["python_cli"]["subcommands"])
        self.assertTrue(self.want["ts_exports"]["index"])

    def test_a_removed_option_fails_the_test(self):
        broken = json.loads(json.dumps(self.cur))
        # one that a release has: an option that is new since then may be taken back, and may stand first in the list
        removed = self.want["python_cli"]["options"][0]
        broken["python_cli"]["options"].remove(removed)
        self.assertTrue(any(removed in m for m in surface.missing_entries(self.want, broken)))
        broken2 = json.loads(json.dumps(self.cur))
        broken2["mcp_tools"] = broken2["mcp_tools"][:-1]
        self.assertTrue(surface.missing_entries(self.want, broken2))


class NoConsentNoListing(unittest.TestCase):
    def test_empty_consent_writes_nothing_and_contacts_nobody(self):
        d = Path(tempfile.mkdtemp(prefix="xc227-"))
        root = d / "repo"
        (root / "matrix" / "rows").mkdir(parents=True)
        row = {"schema": "x402-conformance.matrix-row/1", "slug": "demo-pkg", "version": "1.2.3",
               "networks": ["eip155:84532"], "consent": {"listing": True, "maintainer_run": False},
               "maintainer": {"kind": "package", "package": {"registry": "npm", "name": "demo-x402-pkg",
                                                              "start": ["node", "server.js", "4400"],
                                                              "port": 4400, "path": "/paid"}}}
        (root / "matrix" / "rows" / "demo-pkg.json").write_text(json.dumps(row), encoding="utf-8")
        pkg = root / "project" / "demo-pkg"
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": "demo-x402-pkg", "version": "1.2.3"}), encoding="utf-8")
        temp = d / "runner-temp"
        temp.mkdir()
        out = d / "github-output"
        out.write_text("")
        env = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr",
               "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(out), "PATH": os.environ.get("PATH", ""),
               "X402_CONSENT": ""}
        calls = []
        real_urlopen = __import__("urllib.request").request.urlopen
        def recording(req, *a, **kw):
            calls.append(str(getattr(req, "full_url", req)))
            return real_urlopen(req, *a, **kw)
        so, se = io.StringIO(), io.StringIO()
        with mock.patch("urllib.request.urlopen", side_effect=recording):
            with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
                rc = M.main(["package", "--slug", "demo-pkg", "--version", "1.2.3", "--out", "mrun",
                             "--root", str(root), "--path", "project/demo-pkg"], env=env)
        self.assertEqual(rc, 2, so.getvalue() + se.getvalue())
        self.assertIn("consent.maintainer_run", se.getvalue() + so.getvalue())
        self.assertFalse((root / "mrun").exists())
        self.assertEqual({p for p in root.rglob("*") if p.is_file()},
                         {root / "matrix" / "rows" / "demo-pkg.json", pkg / "package.json"})
        self.assertEqual([c for c in calls if "github.com/atsp-protocol" in c], [])
        self.assertEqual(out.read_text(), "")
        self.assertEqual(list(temp.iterdir()), [])



    def test_no_consent_leaves_row_and_attestation_tree_unchanged(self):
        # A surface-preservation run never creates a listing artefact in the tree without consent.
        d = Path(tempfile.mkdtemp(prefix="xc227b-"))
        rows = d / "matrix" / "rows"
        rows.mkdir(parents=True)
        row = {"schema": "x402-conformance.matrix-row/1", "slug": "demo-pkg", "version": "1.2.3",
               "networks": ["eip155:84532"], "consent": {"listing": True, "maintainer_run": False},
               "maintainer": {"kind": "package", "package": {"registry": "npm", "name": "demo-x402-pkg",
                                                              "start": ["node", "server.js", "4400"],
                                                              "port": 4400, "path": "/paid"}}}
        p = rows / "demo-pkg.json"
        p.write_text(json.dumps(row), encoding="utf-8")
        before = {str(x): x.read_bytes() for x in d.rglob("*") if x.is_file()}
        temp = d / "rt"
        temp.mkdir()
        out = d / "gh-output"
        out.write_text("")
        env = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr", "RUNNER_TEMP": str(temp),
               "GITHUB_OUTPUT": str(out), "PATH": os.environ.get("PATH", ""), "X402_CONSENT": ""}
        calls = []
        with mock.patch("urllib.request.urlopen", side_effect=lambda req, *a, **k: calls.append(str(req))):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = M.main(["package", "--slug", "demo-pkg", "--version", "1.2.3", "--out", "mrun",
                             "--root", str(d), "--path", "project/demo-pkg"], env=env)
        self.assertEqual(rc, 2)
        after = {str(x): x.read_bytes() for x in d.rglob("*") if x.is_file() and "gh-output" not in str(x)
                 and not str(x).startswith(str(temp))}
        self.assertEqual(after, {k: v for k, v in before.items() if "gh-output" not in k and not k.startswith(str(temp))})
        self.assertEqual(calls, [])
        self.assertFalse((d / "matrix" / "attestations").exists())
        self.assertFalse(any("pr" == x.name.lower() for x in d.rglob("*")))

if __name__ == "__main__":
    unittest.main()
