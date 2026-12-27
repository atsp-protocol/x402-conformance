"""XC-482: small faults of our own tools, each seen in a run. None changes a verdict."""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.ports import free_port

from x402conf import cli

ROOT = Path(__file__).resolve().parent.parent
BUILT = "needs node and the built suite"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))


def load(path: str) -> Any:
    spec = importlib.util.spec_from_file_location(Path(path).stem + "_house", ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Kits(unittest.TestCase):
    def test_container_names_carry_the_process(self) -> None:
        kits = importlib.import_module("test_adoption_kits")
        here, there = kits.container_names("express"), kits.container_names("express", os.getpid() + 1)
        self.assertEqual(set(here) & set(there), set(), "two runs on one machine end each other's containers")
        self.assertIn(str(os.getpid()), here[0])
        source = (ROOT / "tests/test_adoption_kits.py").read_text(encoding="utf-8")
        self.assertEqual((source.count('"x402c-kit-'), source.count('"--name", "')), (1, 0), "a name is made in one place")

    def test_first_time_removes_what_it_built(self) -> None:
        """The image alone. Docker's build cache is shared by everything on the machine, so it is left to its owner."""
        first = load("tools/first_time.py")
        for fails in (False, True):
            asked: list[tuple[str, ...]] = []

            def docker(*args: str, asked: list[tuple[str, ...]] = asked, **_: Any) -> subprocess.CompletedProcess[str]:
                asked.append(args)
                return subprocess.CompletedProcess(args, 0, "", "")

            class Row:
                def __init__(self, *_: Any) -> None:
                    pass

                def go(self, fails: bool = fails) -> dict[str, Any]:
                    if fails:
                        raise first.RowError("planted")
                    row = next(iter(first.table(ROOT)["rows"]))
                    return {"row": row, "planted": False, "result": "green", "why": "", "seconds": 0}

            with self.subTest(fails=fails), mock.patch.object(first, "docker", docker), mock.patch.object(first, "Run", Row), \
                    mock.patch.object(first, "once", lambda rows: {k: [k] for k in rows}):
                with contextlib.suppress(first.RowError):
                    first.run(ROOT, planted=(False,))
                built = [a[a.index("-t") + 1] for a in asked if a[0] == "build"]
                self.assertEqual(len(built), 1)
                self.assertIn(str(os.getpid()), built[0], "another run's image is not taken away")
                self.assertEqual([a for a in asked if a[:2] == ("image", "rm")], [("image", "rm", "-f", built[0])])
                self.assertEqual(asked[-1][:2], ("image", "rm"), "after the last row")


class Samples(unittest.TestCase):
    def test_a_new_link_turns_no_sample_stale(self) -> None:
        make = load("verifier/fixtures/make.py")
        links = {k: f"https://example.test/{k}" for k in make.LINKS}
        doc = {"links": {**links, "a_link_of_tomorrow": "https://example.test/new"}, "results": [], "of_tomorrow": 1}
        self.assertEqual(make.only_the_format(doc), {"links": links, "results": []})


class Action(unittest.TestCase):
    def test_the_comment_counts_as_the_summary_does(self) -> None:
        """A check that had nothing to look at is no passed one, in the job summary and in the comment beside it."""
        def row(cid: str, ok: bool, status: str) -> dict[str, Any]:
            return {"check": f"{cid} a title", "pass": ok, "status": status, "severity": "error", "detail": {"reason": "r"}}
        with tempfile.TemporaryDirectory() as d:
            doc = {"schema": "x402-conformance.report/1", "kind": "resource-server", "target": "http://127.0.0.1:4020/paid",
                   "results": [row(f"R{n}", True, "pass") for n in range(11)] + [row("R12", False, "not_applicable")],
                   "summary": {"checks": 12, "failed": 0, "failed_ids": []}}
            Path(d, "resource-server.json").write_text(json.dumps(doc), encoding="utf-8")
            env = {"X402C_DIR": d, "X402C_WANT_PROBE": "true", "GITHUB_STEP_SUMMARY": str(Path(d, "summary.md")),
                   "GITHUB_OUTPUT": str(Path(d, "out.txt"))}
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.action_summary(env), 0)
            said = {n: Path(d, n).read_text(encoding="utf-8") for n in ("summary.md", "pr-comment.md") if Path(d, n).is_file()}
        self.assertIn("11/12 checks pass. 1 had nothing to grade.", said["pr-comment.md"])
        self.assertEqual((said["summary.md"].count("| pass |"), said["summary.md"].count("| not applicable |")), (11, 1))

    @unittest.skipUnless(shutil.which("node") and (ROOT / "ts/dist/src/cli.js").is_file(), "needs node and the built suite")
    def test_a_sound_shop_that_a_check_does_not_apply_to_is_green_in_the_action(self) -> None:
        """The file is the probe's own, of a sound example without a payment identifier: R12 does not apply to it (XC-497)."""
        port = free_port()
        with tempfile.TemporaryDirectory() as d:
            shop = Path(d, "shop.mjs")
            shop.write_text(f"import {json.dumps(str(ROOT / 'ts/dist/test/test-pay-to.js'))};\n"
                            f"const m = await import({json.dumps(str(ROOT / 'ts/dist/example/record-server.js'))});\n"
                            "await m.startRecordServer(process.env.X402_FACILITATOR_URL, '', Number(process.env.PORT));\n",
                            encoding="utf-8")
            out = Path(d, "resource-server.json")
            ran = subprocess.run(["node", str(ROOT / "ts/dist/src/cli.js"), "probe", "--resource", f"http://127.0.0.1:{port}/paid",
                                  "--start", f"node {shop}", "--port", "0", "--full", "--out", str(out)],
                                 capture_output=True, text=True, timeout=120, env={**os.environ, "PORT": str(port)})
            self.assertEqual(ran.returncode, 0, ran.stderr[-600:])
            self.assertIn("R12", json.loads(out.read_text(encoding="utf-8"))["summary"]["not_applicable"])
            env = {"X402C_DIR": d, "X402C_WANT_PROBE": "true", "GITHUB_STEP_SUMMARY": str(Path(d, "summary.md")),
                   "GITHUB_OUTPUT": str(Path(d, "out.txt"))}
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(cli.action_summary(env), 0, said.getvalue())
            table, comment = (Path(d, n).read_text(encoding="utf-8") for n in ("summary.md", "pr-comment.md"))
            self.assertIn("result=pass", Path(d, "out.txt").read_text(encoding="utf-8"))
            self.assertRegex(table, r"\| R12 [^|]*\| not applicable \|")
            self.assertNotIn("failed check", comment)
            self.assertRegex(comment, r"[1-9]\d* had nothing to grade")


class Rows(unittest.TestCase):
    def test_a_new_row_writes_the_launch_page(self) -> None:
        rows, launch = importlib.import_module("matrix_rows"), importlib.import_module("launch_page")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for part in ("matrix", "docs", "deploy/cloudflare"):
                if (ROOT / part).is_dir():
                    shutil.copytree(ROOT / part, root / part, symlinks=True)
            shutil.copy(ROOT / "README.md", root)
            listed = launch.published_rows(root)
            self.assertTrue(listed)
            gone = str(listed[0]["slug"])
            (root / "matrix/rows" / f"{gone}.json").unlink()
            rows.write_md(str(root))
            self.assertEqual((root / "docs/LAUNCH.md").read_text(encoding="utf-8"), launch.page(root))
        for flow in ("matrix-row", "matrix-freshness", "run-queue"):
            text = (ROOT / ".github/workflows" / f"{flow}.yml").read_text(encoding="utf-8")
            adds = [line for line in text.splitlines() if re.search(r"git add matrix/rows ", line)]
            self.assertTrue(adds, flow)
            for line in adds:
                self.assertIn(" docs/LAUNCH.md", line, flow)
        self.assertIn("docs/LAUNCH.md", importlib.import_module("auto_listing").GENERATED)
        self.assertIn("docs/LAUNCH.md", importlib.import_module("keep_rows").TABLES)


class Catalogue(unittest.TestCase):
    def test_each_of_r11_to_r29_names_what_it_needs(self) -> None:
        """The option by which the command asks each of them stands in `needs`, for a program that reads the catalogue."""
        checks = json.loads((ROOT / "agent/catalog.json").read_text(encoding="utf-8"))["checks"]
        seen = 0
        for c in checks:
            m = re.fullmatch(r"R(\d+)[a-h]?", c["id"])
            if not m or not 11 <= int(m[1]) <= 29 or c["status"] == "deprecated":
                continue
            seen += 1
            self.assertRegex(c["route"]["needs"], r"\(--[a-z]|the command live|a paid URL", c["id"])
        self.assertGreater(seen, 25)


class Parity(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node") and (ROOT / "ts/dist/src/cli.js").is_file(), "needs node and the built suite")
    def test_a_broken_first_answer_reads_the_same_in_both(self) -> None:
        broken = importlib.import_module("test_broken_first_answer")
        for name in ("half-a-status-line", "a-status-line-alone"):
            self.assertIn(name, broken.BROKEN)
        case = next(c for c in vars(broken).values() if isinstance(c, type) and hasattr(c, "test_node_says_the_same"))
        result = unittest.TestResult()
        case("test_node_says_the_same").run(result)
        self.assertEqual(([t for _, t in result.failures + result.errors], result.testsRun), ([], 1))


class Leftovers(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node") and (ROOT / "ts/dist/test/start-example.js").is_file(), BUILT)
    def test_an_example_server_ends_when_the_test_that_started_it_is_killed(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        start = f"node {ROOT / 'ts/dist/test/start-example.js'} status"
        a_test = ("import os, subprocess, sys, time; os.environ['STARTED_BY'] = str(os.getpid()); "
                  "subprocess.Popen(sys.argv[1], shell=True); time.sleep(60)")
        env = {**os.environ, "PORT": str(port), "STARTED_BY": ""}
        parent = subprocess.Popen([sys.executable, "-c", a_test, start], env=env,
                                  stdout=subprocess.DEVNULL, start_new_session=True)

        def answers() -> bool:
            with socket.socket() as c:
                c.settimeout(1)
                return c.connect_ex(("127.0.0.1", port)) == 0
        try:
            until = time.monotonic() + 30
            while not answers():
                self.assertLess(time.monotonic(), until, "the example never came up")
                time.sleep(0.1)
            os.kill(parent.pid, signal.SIGKILL)   # the test alone, as a time limit or a closed terminal ends it
            parent.wait()
            until = time.monotonic() + 20
            while answers():
                self.assertLess(time.monotonic(), until, "the example still answers after its test is gone")
                time.sleep(0.2)
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):   # macOS says the second of a group that is gone
                os.killpg(parent.pid, signal.SIGKILL)
            parent.wait()


if __name__ == "__main__":
    unittest.main()
