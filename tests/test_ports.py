"""tests/ports.py: no two processes are handed one port, and no test hands on a number that the system may give away."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from tests import ports

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
# The two tests that count do it in a range that nobody else asks for and in which no connection is ever made: a window that a
# killed server gave back a moment ago would have ports that are still waiting.
APART = "from tests import ports; ports.BASE, ports.WINDOWS = 10000, 20"
ASK = (f"import json, sys; {APART}; "
       "print(json.dumps([ports.free_port() for _ in range(60)]), flush=True); sys.stdin.read()")

# One port of the window is held by somebody who listens, and one by somebody who has it and does not listen.
TURN = f"import json, socket\n{APART}" + """
first, held = ports._window(), []
for port in (first + 5, first + 40):
    s = socket.socket()
    s.bind(("127.0.0.1", port))
    if not held:
        s.listen(1)
    held.append(s)
n = ports.WINDOW - 1 - len(held)
print(json.dumps({"taken": [first + 5, first + 40], "round": [ports.free_port() for _ in range(n)],
                  "again": [ports.free_port() for _ in range(n)]}))
"""


class Ports(unittest.TestCase):
    def test_processes_side_by_side_are_never_handed_one_port(self) -> None:
        # the same place to begin at, as two processes whose numbers lie a hundred apart have it
        same = "import os; os.getpid = lambda: 7; "
        run = [subprocess.Popen([sys.executable, "-c", same + ASK], cwd=ROOT, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True) for _ in range(4)]
        try:
            got = [json.loads(p.stdout.readline()) for p in run if p.stdout]
        finally:
            for p in run:
                p.communicate("")
        flat = [port for g in got for port in g]
        self.assertEqual((len(flat), len(set(flat))), (240, 240), got)

    def test_a_port_comes_again_only_after_the_window_was_used_and_a_taken_one_is_passed_over(self) -> None:
        # In a process of its own: what the tests before this one left open in theirs would be passed over as well.
        r = subprocess.run([sys.executable, "-c", TURN], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        said = json.loads(r.stdout)
        round_, again, taken = said["round"], said["again"], said["taken"]
        self.assertEqual(len(set(round_)), len(round_), "one came twice before the window was through")
        self.assertEqual(len(round_), ports.WINDOW - 1 - len(taken))
        self.assertFalse(set(round_) & set(taken), "one that somebody holds")
        self.assertEqual(again, round_, "then they come again, in the same turn")

    def test_two_walks_at_once_are_never_handed_one_port(self) -> None:
        # in a range of their own: a whole shard runs in one process, and that holds windows of the real one already
        ask = ("import json, os, sys; os.getpid = lambda: 7; sys.path.insert(0, 'tools'); import catalog_walk as w; "
               "w.PORT_RANGE = range(7000, 7000 + 4 * w.PORT_WINDOW); "
               "print(json.dumps([w.free_port() for _ in range(60)]), flush=True); sys.stdin.read()")
        run = [subprocess.Popen([sys.executable, "-c", ask], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
               for _ in range(3)]
        try:
            lines = [p.stdout.readline() for p in run if p.stdout]
            self.assertTrue(all(lines), "a walk was given no window: its own words stand on stderr")
            got = [json.loads(line) for line in lines]
        finally:
            for p in run:
                p.communicate("")
        flat = [port for g in got for port in g]
        self.assertEqual((len(flat), len(set(flat))), (180, 180), got)

    def test_the_four_ranges_of_ports_do_not_meet(self) -> None:
        import catalog_walk
        node = (ROOT / "ts/test/ports.ts").read_text(encoding="utf-8")
        said = re.search(r"PORT_BASE = (\d+), PORT_WINDOW = (\d+), PORT_WINDOWS = (\d+);", node)
        assert said
        base, window, windows = map(int, said.groups())
        ranges = [(ports.BASE, ports.BASE + ports.WINDOW * ports.WINDOWS), (base, base + window * windows),
                  (catalog_walk.PORT_RANGE.start, catalog_walk.PORT_RANGE.stop), (32768, 65536)]
        for (_, end), (begin, _) in zip(ranges, ranges[1:], strict=False):
            self.assertLessEqual(end, begin, ranges)

    def test_no_number_of_the_system_is_handed_on(self) -> None:
        """A socket on port 0 is for whoever keeps it open. Whoever hands the number on asks tests/ports.py."""
        # each of these three stays open for as long as it is asked
        kept = {"tests/test_first_look.py": 1, "tests/test_offline.py": 1, "tests/test_uptime.py": 1}
        found: dict[str, int] = {}
        for folder in ("tests", "tools"):
            for f in sorted((ROOT / folder).glob("*.py")):
                n = len(re.findall(r"\.bind\(\(['\"][^'\"]*['\"], 0\)\)", f.read_text(encoding="utf-8")))
                if n:
                    found[f.relative_to(ROOT).as_posix()] = n
        self.assertEqual(found, kept, "use tests/ports.py: free_port()")
        for folder in ("tests", "tools"):
            own = [f.name for f in (ROOT / folder).glob("*.py")
                   if re.search(r"(?m)^\s*def free_port\(", f.read_text(encoding="utf-8"))]
            self.assertEqual(own, {"tests": ["ports.py"], "tools": ["catalog_walk.py"]}[folder], "one counter for each range")


if __name__ == "__main__":
    unittest.main()
