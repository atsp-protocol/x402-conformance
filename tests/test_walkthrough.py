"""XC-311: the walkthrough's captions come only from its script, every step names a host from hosts.json, and the recorded
manifest names the script it was made from."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("record", ROOT / "tools" / "walkthrough" / "record.py")
record = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(record)  # type: ignore[union-attr]


class Walkthrough(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = json.loads((ROOT / "tools" / "walkthrough" / "script.json").read_text(encoding="utf-8"))

    def test_every_step_has_a_caption_and_a_host_from_hosts_json(self) -> None:
        self.assertEqual(record.step_problems(self.script, record.hosts(ROOT)), [])
        for s in self.script["steps"]:
            self.assertTrue(s["caption"].strip(), s["id"])
            self.assertIn(s["host"], record.hosts(ROOT), s["id"])

    def test_the_captions_come_from_the_script_and_cover_every_step(self) -> None:
        cues = [line for line in record.vtt(self.script).split("\n") if " --> " in line]
        self.assertEqual(len(cues), len(self.script["steps"]))
        texts = [t for t in record.vtt(self.script).split("\n\n")[1:]]
        for s, block in zip(self.script["steps"], texts, strict=True):
            self.assertIn(s["caption"], block)
        committed = (ROOT / "docs" / "site" / "walkthrough" / "captions.vtt").read_text(encoding="utf-8")
        self.assertEqual(committed, record.vtt(self.script))

    def test_the_recorded_hash_names_its_script(self) -> None:
        manifest = json.loads((ROOT / "docs" / "site" / "walkthrough" / "manifest.json").read_text(encoding="utf-8"))
        raw = (ROOT / "tools" / "walkthrough" / "script.json").read_bytes()
        self.assertEqual(manifest["script_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(manifest["script"], "tools/walkthrough/script.json")

    def test_a_step_on_a_host_outside_hosts_json_is_refused(self) -> None:
        bad = json.loads(json.dumps(self.script))
        bad["steps"][0]["host"] = "https://example.com"
        self.assertTrue(record.step_problems(bad, record.hosts(ROOT)))


if __name__ == "__main__":
    unittest.main()
