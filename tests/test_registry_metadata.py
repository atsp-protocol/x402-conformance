"""XC-283: every directory entry carries the same name, description, links and transports as registry/metadata.json,
and the generated entries are current."""
from __future__ import annotations

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import registry_metadata as R  # noqa: E402


class RegistryMetadata(unittest.TestCase):
    def test_every_entry_matches_the_source(self) -> None:
        m = R.source()
        sj = json.load(open(os.path.join(ROOT, "ts", "mcp", "server.json"), encoding="utf-8"))
        self.assertEqual((sj["name"], sj["title"], sj["description"], sj["websiteUrl"], sj["repository"]["url"]),
                         (m["name"], m["title"], m["description"], m["website"], m["repository"]))
        self.assertEqual({p["transport"]["type"] for p in sj["packages"]}, set(m["transports"]))
        d = json.load(open(os.path.join(ROOT, "registry", "directories.json"), encoding="utf-8"))
        self.assertEqual(set(d["entries"]), set(R.DIRECTORIES))
        for name, e in d["entries"].items():
            self.assertEqual((e["id"], e["name"], e["description"], e["repository"], e["website"], e["transports"]),
                             (m["name"], m["title"], m["description"], m["repository"], m["website"], m["transports"]), name)
        sm = open(os.path.join(ROOT, "smithery.yaml"), encoding="utf-8").read()
        self.assertIn("type: stdio", sm)
        self.assertEqual(re.findall(r"'-y', '([^']+)'", sm), [m["npm_package"]])
        self.assertIn(m["npm_package"], " ".join(p["identifier"] for p in sj["packages"]))

    def test_the_generated_entries_are_current(self) -> None:
        self.assertEqual(R.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
