"""XC-466: --start of `x402conf resource` and `x402conf live`: the server and the stand-in it needs are started, asked what
they are always asked, and ended, whatever comes of the run. Nothing the user started himself is touched.
ts/test/start-option.test.ts is its twin."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_facilitator_command import free_port

from x402conf import cli
from x402conf import start_option as ST

ROOT = Path(__file__).resolve().parent.parent
SHOP = f"exec {shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'tests/fixtures/started_shop.py'))}"
PAY_TO = "0x789Df09f16803E86c01b6DF944eDB852504a1510"


def lives(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def status(url: str) -> int:
    """0 when nobody answers."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        e.close()
        return e.code
    except OSError:
        return 0


def environ(notes: str, port: int, mode: str = "", **more: str) -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": str(ROOT / "src"), "NOTES": notes, "PORT": str(port), "MODE": mode, **more}


def begin(cmd: str, url: str, env: dict[str, str], *flags: str, start: str = SHOP) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-m", "x402conf", cmd, url, "--start", start, *flags], env=env, cwd=ROOT,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


class Start(unittest.TestCase):
    def setUp(self) -> None:
        self.notes = tempfile.mkdtemp(prefix="start-option-")
        self.addCleanup(shutil.rmtree, self.notes, True)

    def note(self, name: str) -> str:
        return Path(self.notes, name).read_text(encoding="utf-8")

    def gone(self, what: str) -> None:
        """Every process of the server and the stand-in are gone; the notes are cleared for the next run."""
        pids, until = [int(p) for p in self.note("pids").split()], time.monotonic() + 5
        self.assertEqual(len(pids), 2)
        while any(map(lives, pids)) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual([p for p in pids if lives(p)], [], f"{what}: a process of the server is still there")
        service = self.note("facilitator").split(" ")[0]
        self.assertEqual(status(service + "/supported"), 0, f"{what}: the stand-in still answers")
        for f in Path(self.notes).iterdir():
            f.unlink()

    def run_it(self, cmd: str, *flags: str, mode: str = "") -> tuple[int, dict[str, Any], str]:
        port = free_port()
        url = f"http://127.0.0.1:{port}" + ("/paid" if cmd == "resource" else "")
        p = begin(cmd, url, environ(self.notes, port, mode), *flags)
        out, err = p.communicate(timeout=90)
        return p.returncode, json.loads(out), err

    def test_resource_and_live_start_the_shop_and_end_it(self) -> None:
        for cmd, first in (("resource", "P1"), ("live", "S0")):
            code, doc, err = self.run_it(cmd, "--fail-on-error", "--facilitator-env", "FACILITATOR_URL")
            self.assertEqual((code, doc["verdict"]), (0, "pass"), err)
            self.assertIn(first, [c["check"].split()[0] for c in doc["results"][0]["checks"]])
            suite, own = self.note("facilitator").split(" ")
            self.assertEqual((own, doc["stand_in"]), (suite, {"url": suite, "supported": 1, "verify": 0, "settle": 0}))
            self.assertIs(doc["results"][0]["evidence"]["options"]["started"], True)
            self.assertEqual(doc["pacing"]["sent"], 1, "it is asked what it is asked without --start")
            asked = [json.loads(line) for line in self.note("asked").splitlines()]
            self.assertTrue(asked and all(m == "GET" and not paid for m, _, paid in asked), asked)
            for printed in ('{"verdict": "pass", "printed": "by the shop"}', "a line on stderr"):
                self.assertIn(ST.MARK + printed, err.splitlines())
            self.gone(cmd)
        code, doc, err = self.run_it("resource", mode="asks")
        self.assertEqual((code, doc["stand_in"]["verify"], doc["stand_in"]["settle"]), (0, 1, 1), err)
        self.assertIn("this run sends no payment", doc["stand_in"]["note"])
        self.assertIn(doc["stand_in"]["note"], err)
        verified, settled = json.loads(self.note("said"))
        self.assertEqual((verified["isValid"], settled["success"]), (False, False))
        self.gone("a server that asks for a settlement")

        port = free_port()   # what the user runs himself stays: the command isn't started, and his server goes on

        class Mine(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None: ...

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(204)
                self.end_headers()
        mine = HTTPServer(("127.0.0.1", port), Mine)
        threading.Thread(target=mine.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{port}/paid"
            p = begin("resource", url, environ(self.notes, port))
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 2, err)
            self.assertIn("already answering", json.loads(out)["error"])
            self.assertFalse(Path(self.notes, "pids").exists(), "the command was started")
            self.assertEqual(status(url), 204)
        finally:
            mine.shutdown()
            mine.server_close()

    def test_a_shop_that_never_answers_is_named_and_ended(self) -> None:
        port = free_port()
        url, out, err = f"http://127.0.0.1:{port}/paid", io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, environ(self.notes, port, "silent")), mock.patch.object(ST, "WAIT_S", 3.0), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["resource", url, "--start", SHOP])
        doc = json.loads(out.getvalue())
        self.assertEqual((code, doc["verdict"]), (2, "not_graded"))
        self.assertTrue(doc["error"].startswith(f"no answer from {url} within 3 s of --start"), doc["error"])
        self.assertIn(doc["error"], err.getvalue())
        self.gone("the limit")
        code, doc, said = self.run_it("live", mode="ends")
        self.assertEqual(code, 2, said)
        self.assertRegex(doc["error"], r"^your server \(--start\) exited with code 3 before it answered at ")
        self.gone("a server that ended by itself: its helper")
        for sig in (signal.SIGINT, signal.SIGTERM):
            p = begin("live", f"http://127.0.0.1:{port}", environ(self.notes, port, "silent"))
            until = time.monotonic() + 20
            while not Path(self.notes, "pids").exists() and time.monotonic() < until:
                time.sleep(0.05)
            p.send_signal(sig)
            _, said = p.communicate(timeout=30)
            self.assertEqual(p.returncode, -sig, said)
            self.gone(sig.name)

    def test_the_stock_shops_are_started_and_graded_with_no_network(self) -> None:
        """First what happens without a payment service in reach: neither stock shop answers with a price. Its variable names
        a closed port of this machine, so nothing is asked elsewhere."""
        for kind in ("express", "fastapi"):
            with self.subTest(kind):
                self.stock(kind)

    def stock(self, kind: str) -> None:
        if kind == "fastapi":   # the packages come from the job (ci.yml): red without them, never skipped
            missing = [m for m in ("x402", "fastapi", "uvicorn", "solders") if importlib.util.find_spec(m) is None]
            self.assertEqual(missing, [], 'pip install "x402[fastapi,evm,svm]==2.32.0" uvicorn==0.38.0')
        d = os.path.join(self.notes, kind)
        shutil.copytree(ROOT / "examples" / kind, d, ignore=shutil.ignore_patterns("node_modules", ".venv", "__pycache__"))
        if kind == "express":
            os.symlink(ROOT / "ts" / "node_modules", os.path.join(d, "node_modules"))
        program = "node server.mjs" if kind == "express" else f"{shlex.quote(sys.executable)} server.py"
        command = f"cd {shlex.quote(d)} && exec {program}"
        port = free_port()
        url = f"http://127.0.0.1:{port}/paid"
        env = environ(self.notes, port, EXAMPLE_NETWORK="eip155:84532", PAY_TO_EVM=PAY_TO)
        alone = subprocess.Popen(command, shell=True, start_new_session=True, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, env={**env, "X402_FACILITATOR_URL": f"http://127.0.0.1:{free_port()}"})
        try:
            said, until = 0, time.monotonic() + 60
            while not said and alone.poll() is None and time.monotonic() < until:
                time.sleep(0.2)
                said = status(url)
            self.assertNotEqual(said, 402, f"{kind}: it names its price with no payment service in reach")
            self.assertTrue(said >= 500 or alone.poll() is not None, f"{kind}: {said}")
        finally:
            with contextlib.suppress(OSError):
                os.killpg(alone.pid, signal.SIGKILL)
            alone.wait()
        p = begin("resource", url, env, "--fail-on-error", start=command)
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, err[-2000:])
        doc = json.loads(out)
        self.assertEqual(doc["verdict"], "pass")
        self.assertGreater(doc["stand_in"]["supported"], 0)
        self.assertEqual((doc["stand_in"]["verify"], doc["stand_in"]["settle"]), (0, 0))
        self.assertEqual(status(url), 0, f"{kind}: the shop still answers")


class Twins(unittest.TestCase):
    def test_both_languages_name_the_same_networks_and_refuse_in_the_same_words(self) -> None:
        node = shutil.which("node")
        assert node, "node is needed"
        names = ["", "1ST", "A-B", "A\nB", "PATH", "NODE_OPTIONS", "LD_X", "DYLD_X", "PYTHONPATH", "FACILITATOR_URL"]
        networks = ["a b", "eip155:31337"]
        script = ("import * as D from './ts/dist/src/double.js'; import * as H from './ts/dist/src/handed.js';"
                  "import { MARK } from './ts/dist/src/marked.js';"
                  "const [names, networks] = JSON.parse(process.argv[1]);"
                  "console.log(JSON.stringify([[...D.NETWORKS, ...D.LISTED_NETWORKS], D.DOUBLE_FEE_PAYER, D.UNLISTED_HINT,"
                  " MARK,"
                  " names.map((name) => H.variableProblem(name)), networks.map(H.networkProblem)]))")
        said = subprocess.run([node, "--input-type=module", "-e", script, json.dumps([names, networks])], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertEqual(json.loads(said.stdout), [
            list(ST.LISTED), ST.FEE_PAYER, ST.UNLISTED, ST.MARK, [ST.variable_problem(n) for n in names],
            [ST.network_problem(n) for n in networks]])

    def test_no_line_of_a_shop_stands_without_the_mark(self) -> None:
        """A log breaks a line at a bare carriage return too, and a line that begins with '::' is a command there."""
        printed = "one\r::error::two\r\nthree\n::warning::four\rfive"
        want = "".join(f"{ST.MARK}{x}\n" for x in ("one", "::error::two", "three", "::warning::four", "five"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ST._pass_on(io.BytesIO(printed.encode()))
        self.assertEqual(err.getvalue(), want)
        script = ("import { Readable } from 'node:stream'; import { passOn } from './ts/dist/src/marked.js';"
                  "let said = ''; const from = Readable.from([process.argv[1]], { objectMode: false });"
                  "passOn(from, (t) => { said += t; });"
                  "from.on('close', () => setImmediate(() => process.stdout.write(said)));")
        p = subprocess.run(["node", "--input-type=module", "-e", script, printed], cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(p.stdout.decode(), want, p.stderr)

    def test_the_options_are_refused_before_anything_is_started(self) -> None:
        here = "http://127.0.0.1:1/paid"
        for argv, words in (([here, "--facilitator-env", "A"], "goes with --start"),
                            ([here, "--offers", "eip155:1"], "goes with --start"),
                            (["https://example.invalid/paid", "--start", "exit 1"], "an address on this machine"),
                            ([here, "--start", " "], "with a command"),
                            ([here, "--start", "exit 1", "--facilitator-env", "PATH"], "a loader reads"),
                            ([here, "--start", "exit 1", "--offers", "x"], "is no network name")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), \
                    mock.patch.object(ST, "Command", side_effect=AssertionError("it was started")):
                self.assertEqual(cli.main(["resource", *argv]), 2, argv)
            self.assertIn(words, err.getvalue())


if __name__ == "__main__":
    unittest.main()
