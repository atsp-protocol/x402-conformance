"""XC-303: 'http' is a via value in all three lists, and the hosted HTTP route reports it while the MCP tool reports
'mcp'. The second test runs the TypeScript test that drives both routes on loopback, building the packages it needs
when they are not built (as the parity tests build their harnesses, XC-174); it never skips."""
from __future__ import annotations

import json
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TS_TEST = "the http full run reports via http and the mcp tool via mcp"


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def ts_vias() -> list[str]:
    m = re.search(r"export const VIAS: readonly Via\[\] = \[(.*?)\];", _read("ts/src/report.ts"), re.S)
    assert m, "VIAS not found in ts/src/report.ts"
    return re.findall(r'"([^"]+)"', m.group(1))


def py_vias() -> list[str]:
    m = re.search(r"^VIAS = \((.*?)\)", _read("src/x402conf/harness.py"), re.S | re.M)
    assert m, "VIAS not found in src/x402conf/harness.py"
    return re.findall(r'"([^"]+)"', m.group(1))


def schema_vias() -> list[str]:
    return json.loads(_read("corpus/report.schema.json"))["properties"]["via"]["enum"]


def ensure_built() -> None:
    if os.path.isfile(os.path.join(ROOT, "ts", "mcp", "dist", "test", "paid-tier.test.js")):
        return
    for folder in ("ts", os.path.join("ts", "mcp")):
        for cmd in (["npm", "ci", "--no-audit", "--no-fund"], ["npm", "run", "build"]):
            subprocess.run(cmd, cwd=os.path.join(ROOT, folder), check=True, timeout=900)


class Via(unittest.TestCase):
    def test_the_three_via_lists_are_the_same_and_name_http(self) -> None:
        ts, py, schema = ts_vias(), py_vias(), schema_vias()
        self.assertEqual(ts, py)
        self.assertEqual(ts, schema)
        self.assertIn("http", ts)
        self.assertIn("mcp", ts)

    def test_the_http_full_run_reports_via_http_and_the_mcp_tool_via_mcp(self) -> None:
        ensure_built()
        p = subprocess.run(["node", "--test", "--test-reporter=tap", f"--test-name-pattern={TS_TEST}",
                            "dist/test/paid-tier.test.js"], cwd=os.path.join(ROOT, "ts", "mcp"),
                           capture_output=True, text=True, timeout=900)
        self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-1000:])
        self.assertIn("# pass 1", p.stdout)
        self.assertIn("# fail 0", p.stdout)


if __name__ == "__main__":
    unittest.main()
