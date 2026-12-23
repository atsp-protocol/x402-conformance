"""XC-400: the monitor's page agrees with ts/src/monitor.ts, and the monitor sends nothing and grades nothing."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def words(text: str) -> str:
    return " ".join(text.split())


class Monitor(unittest.TestCase):
    page = (ROOT / "docs" / "MONITOR.md").read_text(encoding="utf-8")
    code = (ROOT / "ts" / "src" / "monitor.ts").read_text(encoding="utf-8")

    def test_the_page_says_what_the_monitor_does_not_see_before_the_first_example(self) -> None:
        first = words(self.page.split("```", 1)[0])
        self.assertIn("## What it does not see", first)
        for said in ("refused at verification, or stopped before the facilitator was asked to settle",
                     "Whether the buyer got what it paid for", "Settlements before the last restart",
                     "each process counts its own", "for sellers on the TypeScript SDK", "A count is no check"):
            self.assertIn(said, first)
        pinned = json.loads((ROOT / "ts" / "package.json").read_text(encoding="utf-8"))["devDependencies"]["@x402/express"]
        self.assertIn(f"`@x402/express` {pinned}", first)
        self.assertIn("must call `flush` itself", words(self.page))

    def test_the_page_names_every_field_every_outcome_and_every_reason_the_code_has(self) -> None:
        def listed(name: str) -> list[str]:
            found = re.search(name + r"[^=]*= \[(.*?)\]", self.code, re.S)
            self.assertIsNotNone(found, name)
            return re.findall(r'"([^"]+)"', found.group(1))

        fields = re.findall(r"^\| `(\w+)` \|", self.page, re.M)
        self.assertEqual(fields, listed("MONITOR_FIELDS") + ["count"])
        self.assertEqual(re.findall(r"^- `(\w+)`: ", self.page, re.M), listed("MONITOR_OUTCOMES"))
        reasons = self.page.split("## The reasons", 1)[1]
        self.assertEqual(re.findall(r"^- `(\w+)`$", reasons, re.M), listed("MONITOR_REASONS"))
        for phase in listed("MONITOR_PHASES"):
            self.assertIn(f"`{phase}`", self.page)
        self.assertIn("MONITOR_HOURS = 48", self.code)
        self.assertIn("MONITOR_ROWS_PER_HOUR = 64", self.code)
        self.assertIn("the newest 48 hours and 64 rows for each hour", words(self.page))
        self.assertIn("MONITOR_INTERVAL_MS = 300_000", self.code)
        self.assertIn("every five minutes", words(self.page))
        self.assertIn("MONITOR_FLUSH_MS = 5_000", self.code)
        self.assertIn("more than five seconds", words(self.page))

    def test_the_monitor_opens_no_connection_and_names_no_host(self) -> None:
        # it imports nothing at all, so what it could open would have to be a global
        self.assertEqual(re.findall(r"^\s*(?:import|export)\b.*\bfrom\b.*$|\bimport\s*\(|\brequire\s*\(", self.code, re.M), [])
        for word in ("fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "process", "globalThis",
                     "eval", "Function("):
            self.assertNotIn(word, self.code)
        self.assertEqual(re.findall(r"\w+://|\b[\w-]+\.(?:com|dev|io|org|net|ch|app)\b", self.code), [])

    def test_the_package_exports_the_monitor_under_its_own_path_and_no_check_imports_it(self) -> None:
        package = json.loads((ROOT / "ts" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["exports"]["./monitor"],
                         {"types": "./dist/src/monitor.d.ts", "default": "./dist/src/monitor.js"})
        users = [str(p.relative_to(ROOT)) for d in ("ts/src", "ts/mcp/src", "src", "tools") for p in (ROOT / d).rglob("*")
                 if p.suffix in (".ts", ".mjs", ".py") and p.name != "monitor.ts"
                 and re.search(r"""["'][^"']*/monitor(?:\.js)?["']|paymentMonitor""", p.read_text(encoding="utf-8"))]
        # the hosted output (XC-401) reads the row's type and nothing else; tools/openapi.py names the receiver's path
        self.assertEqual(sorted(set(users) - {"tools/interdeps.py", "tools/openapi.py"}), ["ts/src/monitor-hosted.ts"])
        self.assertEqual(re.findall(r"^import .*$", (ROOT / "ts/src/monitor-hosted.ts").read_text(encoding="utf-8"), re.M),
                         ['import type { MonitorCount } from "./monitor.js";'])


if __name__ == "__main__":
    unittest.main()
