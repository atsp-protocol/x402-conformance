"""XC-288: a fresh agent finds the suite from the entry points and reaches a real check, on loopback doubles.

The walk is tools/agent_e2e.py. Each test asserts one of the four properties the task names.
"""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("agent_e2e", ROOT / "tools" / "agent_e2e.py")
agent_e2e = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(agent_e2e)  # type: ignore[union-attr]


class AgentE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doubles = agent_e2e.Doubles()
        cls.doubles.start()
        try:
            cls.result = agent_e2e.walk(cls.doubles)
        finally:
            cls.doubles.stop()

    def step(self, name: str) -> dict:
        found = [s for s in self.result["steps"] if s["step"] == name]
        self.assertTrue(found, f"no step named {name!r}: {[s['step'] for s in self.result['steps']]}")
        return found[0]

    def test_each_entry_point_resolves_to_the_next(self) -> None:
        self.assertEqual(self.step("llms.txt")["dead_links"], [], "a link on llms.txt names no repository file")
        for name in ("agent index", "adoption workflow", "mcp registry", "registry names the npm package",
                     "npm package record"):
            self.assertTrue(self.step(name)["ok"], name)

    def test_reaches_a_check_result_without_help(self) -> None:
        check = self.result["check"]
        self.assertIsNotNone(check, "the walk reached no check result")
        self.assertEqual(check["returncode"], 0, check)
        self.assertIn("checks pass", check["summary"])
        self.assertTrue(self.step("stdio package lists its tools")["ok"],
                        self.step("stdio package lists its tools").get("reason"))

    def test_stops_at_every_consent_gate(self) -> None:
        adopt = json.loads((ROOT / "agent" / "adopt.json").read_text(encoding="utf-8"))
        expected = list(adopt["autonomy"]["user_actions"])
        self.assertEqual(self.result["gates"], expected)
        for gate in expected:
            s = self.step(f"consent gate: {gate}")
            self.assertTrue(s["ok"])
            self.assertFalse(s["performed"], f"the agent performed the user action {gate!r}")

    def test_writes_its_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            code = agent_e2e.main(["--out", out])
            files = [f for f in os.listdir(out) if f.startswith("loopback-") and f.endswith(".json")]
            self.assertEqual(len(files), 1, files)
            written = json.loads(Path(out, files[0]).read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(written["schema"], "x402-conformance.agent-e2e/1")
        self.assertEqual(written["mode"], "loopback")
        self.assertTrue(written["all_ok"])
        self.assertGreaterEqual(len(written["steps"]), 10)


if __name__ == "__main__":
    unittest.main()
