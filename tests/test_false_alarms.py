"""XC-485: no false alarm we know of comes back. docs/false-alarms.json names each one that the release notes name, with the
test that runs the check on the sound project it failed. The file is held against the notes, and the tests are run."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from x402conf.spec import CATALOG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SINCE = "2.1.0"   # the first release whose notes have a list of false alarms
ID = re.compile(r"\b(?:[A-Z]\d+[a-z]?)\b")


def read(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def entries() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = json.loads(read("docs/false-alarms.json"))["entries"]
    return out


def version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in text.split("."))


def named(notes: str) -> list[tuple[str, str, set[str]]]:
    """Each false alarm of the notes since SINCE: the release, the task, and the checks that its line names as the ones that
    were wrong. A line begins with the words, in small or capital letters, or with a task and then the words. A summary names
    several tasks, each with the checks in the words before its number."""
    out = []
    for m in re.finditer(r"(?ms)^## (\d+\.\d+\.\d+)\b.*?\n(.*?)(?=^## |\Z)", notes):
        if version(m[1]) < version(SINCE):
            continue
        for one, line in re.findall(r"(?mis)^- (?:(XC-\d+): )?false alarms?: (.*?)(?=^- |^#|\Z)", m[2]):
            said = " ".join(line.split())
            if one:   # the line of one task: every check it speaks of may be among the wrong ones
                out.append((m[1], one.upper(), {i for i in ID.findall(said) if i in CATALOG}))
                continue
            before = 0
            for t in re.finditer(r"XC-\d+", said):
                ids = {i for i in ID.findall(said[before:t.start()]) if i in CATALOG}
                out.append((m[1], t[0], ids if m[1] == SINCE or said[:1] != "X" else set()))
                before = t.end()
    return out


def missing(notes: str, have: list[dict[str, Any]]) -> list[str]:
    """What the notes name and the file doesn't."""
    out = []
    for release, task, ids in named(notes):
        mine = [e for e in have if e["task"] == task and e["mended"] == release]
        if not mine:
            out.append(f"{release}: {task} is a false alarm of the notes and has no entry")
        elif ids and not ids & {c for e in mine for c in e["checks"]}:
            out.append(f"{release}: {task}: the notes name {', '.join(sorted(ids))}, and no entry of it does")
    return out


def known_and_not_here(faults: list[dict[str, Any]], have: list[dict[str, Any]]) -> list[str]:
    """The false alarms of docs/known-faults.json that this file lacks: the two lists speak of the same ones."""
    mine = {(e["task"], c) for e in have for c in e["checks"]}
    return [f"{f['id']}: {f['task']}, {c}" for f in faults if f["kind"] == "false alarm" for c in f["where"]
            if c in CATALOG and (f["task"], c) not in mine]


def python_name(t: dict[str, str]) -> str:
    return "tests." + os.path.basename(t["file"])[:-3] + ("." + t["name"] if t.get("name") else "")


def run(command: list[str]) -> tuple[int, str]:
    p = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=280,
                       env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
    return p.returncode, p.stdout + p.stderr


class File(unittest.TestCase):
    def test_each_false_alarm_of_the_notes_has_its_entry_and_its_test_passes(self) -> None:
        have = entries()
        self.assertEqual(missing(read("CHANGELOG.md"), have), [])
        faults = json.loads(read("docs/known-faults.json"))["entries"]
        self.assertGreater(len([f for f in faults if f["kind"] == "false alarm"]), 15)
        self.assertEqual(known_and_not_here(faults, have), [])
        self.assertGreaterEqual(len(named(read("CHANGELOG.md"))), 12, "the notes are read")
        for e in have:
            with self.subTest(task=e["task"], checks=e["checks"]):
                self.assertEqual([c for c in e["checks"] if c not in CATALOG], [])
                self.assertTrue(e["was"] and e["in"] and e["tests"])
                self.assertIn(f"## {e['mended']} ", read("CHANGELOG.md"))
        python = sorted({python_name(t) for e in have for t in e["tests"] if t["file"].endswith(".py")})
        node: dict[str, list[str]] = {}
        for e in have:
            for t in e["tests"]:
                if t["file"].endswith(".ts"):
                    self.assertIn(t["name"].split("${")[0], read(t["file"]), t["file"])
                    node.setdefault(t["file"], []).append(t["name"])
        jobs = {"python": [sys.executable, "-m", "unittest", *python]}
        for file, names in node.items():
            built = "ts/dist/test/" + os.path.basename(file)[:-3] + ".js"
            only = [f"--test-name-pattern={re.escape(n)}" for n in names]
            jobs[file] = ["node", "--test", "--test-reporter=tap", *only, built]
        with ThreadPoolExecutor(4) as pool:
            done = dict(zip(jobs, pool.map(run, jobs.values()), strict=True))
        for name, (rc, out) in done.items():
            with self.subTest(name):
                self.assertEqual(rc, 0, out[-1500:])
                for want in node.get(name, []):   # a pattern that matches nothing passes nothing
                    self.assertRegex(out, rf"(?m)^\s*ok \d+ - .*{re.escape(want)}")
                self.assertNotIn("skipped=", out)

    def test_a_false_alarm_without_an_entry_is_red(self) -> None:
        notes, have = read("CHANGELOG.md"), entries()
        head = re.search(r"(?m)^## \d+\.\d+\.\d+ .*\n", notes)
        assert head
        release = re.findall(r"\d+\.\d+\.\d+", head[0])[0]
        planted = notes[:head.end()] + "\n- FALSE ALARM: R9 failed a sound shop (XC-9999).\n" + notes[head.end():]
        self.assertEqual(missing(planted, have), [f"{release}: XC-9999 is a false alarm of the notes and has no entry"])
        gone = [e for e in have if e["checks"] != ["R31"]]
        self.assertTrue(any("XC-525" in m for m in missing(notes, gone)), missing(notes, gone))
        one = {"id": "K99", "kind": "false alarm", "where": ["R9", "docs/FIXES.md"], "task": "XC-9999"}
        self.assertEqual(known_and_not_here([one, {**one, "kind": "let pass"}], have), ["K99: XC-9999, R9"])
        moved = [{**e, "checks": ["R1"]} if e["checks"] == ["R31"] else e for e in have]
        self.assertTrue(any("the notes name R31" in m for m in missing(notes, moved)), missing(notes, moved))


if __name__ == "__main__":
    unittest.main()
