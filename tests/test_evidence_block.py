"""XC-387: a report says in one object what produced it, the same from both command lines, and verify checks it.
One loopback paid route answers both; the TypeScript suite is built when its output is missing."""
from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from x402conf import cli
from x402conf import evidence as E
from x402conf.discovery import Validator

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "ts" / "dist" / "src" / "cli.js"
OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}
CRUMB = "crumb=not-for-a-log"   # what the route sets; its value must not reach a log
CI = ("GITHUB_ACTIONS", "CI", E.RUN_AS_ENV, "X402CONF_VIA")   # the tests themselves run in CI
LOCAL = {k: v for k, v in os.environ.items() if k not in CI}
HEAD = "c" * 40


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise AssertionError(f"{tool} is needed for this test: a missing tool fails, never skips")
    return path


class Paid(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a: object) -> None:
        pass

    def do_GET(self) -> None:
        pr = {"x402Version": 2, "error": "payment required", "accepts": [OFFER],
              "resource": {"url": f"http://{self.headers['Host']}/paid", "description": "d", "mimeType": "text/plain"}}
        body = json.dumps(pr).encode()
        self.send_response(402)
        self.send_header("PAYMENT-REQUIRED", base64.b64encode(body).decode())
        self.send_header("Set-Cookie", CRUMB)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Base(unittest.TestCase):
    dir: Path
    url: str
    docs: dict[str, dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Paid)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        cls.addClassCleanup(srv.server_close)
        cls.addClassCleanup(srv.shutdown)
        cls.dir = Path(tempfile.mkdtemp(prefix="x402-evidence-"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.url = f"http://127.0.0.1:{srv.server_address[1]}/paid"
        cls.docs = {"python": cls.python(), "typescript": cls.typescript()}

    @classmethod
    def python(cls, env: dict[str, str] | None = None) -> dict[str, Any]:
        """The command in this process, so the commit it names can be given: this checkout may have changes."""
        out, log = io.StringIO(), str(cls.dir / ("python-ci.jsonl" if env else "python.jsonl"))
        with mock.patch.dict(os.environ, {**LOCAL, **(env or {})}, clear=True), mock.patch.object(E, "commit", lambda: HEAD), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            assert cli.main(["resource", cls.url, "--min-interval", "0", "--log", log]) == 0
        doc: dict[str, Any] = json.loads(out.getvalue())
        return doc

    @classmethod
    def typescript(cls, env: dict[str, str] | None = None) -> dict[str, Any]:
        if not CLI.is_file():
            for cmd in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
                subprocess.run([need("npm"), *cmd], cwd=ROOT / "ts", check=True, capture_output=True, timeout=900)
        r = subprocess.run([need("node"), str(CLI), "resource", "--url", cls.url, "--min-interval", "0", "--log",
                            str(cls.dir / ("typescript-ci.jsonl" if env else "typescript.jsonl")),
                            "--out", str(cls.dir / "typescript.json")],
                           env={**LOCAL, **(env or {})}, capture_output=True, text=True, timeout=120, check=False)
        assert r.returncode == 0, r.stderr
        doc: dict[str, Any] = json.loads((cls.dir / "typescript.json").read_text(encoding="utf-8"))
        return doc

    def block(self, name: str) -> dict[str, Any]:
        found = E.blocks(self.docs[name])
        self.assertEqual(len(found), 1, name)
        return found[0]

    def schema(self) -> Validator:
        return Validator(json.loads((ROOT / "corpus/report.schema.json").read_text("utf-8")))

    def report(self, name: str = "python") -> dict[str, Any]:
        """A report/1 as the command makes it, with the object of the run."""
        checks = self.docs["python"]["results"][0]["checks"]
        return {**cli.make_report("resource-402", self.url, checks), "evidence": copy.deepcopy(self.block(name))}


class Block(Base):
    def test_the_python_report_carries_every_member(self) -> None:
        b = self.block("python")
        self.assertEqual(set(b), set(E.MEMBERS))   # the command prints its members sorted
        self.assertEqual([k for k, v in b.items() if v in (None, "", [])], [])
        self.assertEqual((b["source_commit"], b["target"], b["run_as"]), (HEAD, self.url, "cli"))
        self.assertTrue({"P1", "P4"} <= set(b["checks"]))
        self.assertEqual(self.schema().validate(self.report()), [])
        # the name of the results format stays where a reader looks for it
        self.assertEqual(self.docs["python"]["evidence"], "x402-conformance-evidence/2")

    def test_the_typescript_report_carries_the_same_members(self) -> None:
        b, py = self.block("typescript"), self.block("python")
        self.assertEqual(set(b), set(py))
        # this checkout may have changes that are not committed, and then its commit is null by the rule of XC-387-AC07
        self.assertEqual([k for k, v in b.items() if v in (None, "", []) and k != "source_commit"], [])
        for same in ("suite_version", "catalogue_schema", "catalogue_sha256", "target", "run_as", "options"):
            self.assertEqual(b[same], py[same], same)
        self.assertEqual(self.schema().validate(self.report("typescript")), [])
        r = self.library()
        self.assertEqual(tuple(json.loads(r)), E.MEMBERS, "the library's report")

    def library(self) -> str:
        js = (f"const m=await import({json.dumps((ROOT / 'ts/dist/src/index.js').as_uri())});"
              "console.log(JSON.stringify(Object.keys(m.makeReport('resource-402','http://127.0.0.1/x',[]).evidence)))")
        return subprocess.run([need("node"), "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60,
                              check=True).stdout

    def test_the_catalogue_hash_is_the_hash_of_the_catalogue_file_of_that_release(self) -> None:
        want = hashlib.sha256((ROOT / "agent/catalog.json").read_bytes()).hexdigest()
        self.assertEqual({self.block(n)["catalogue_sha256"] for n in self.docs}, {want})
        schema = json.loads((ROOT / "agent/catalog.json").read_text("utf-8"))["schema"]
        self.assertEqual({self.block(n)["catalogue_schema"] for n in self.docs}, {schema})

    def test_the_log_hash_is_the_hash_of_the_log_that_was_written(self) -> None:
        for name in self.docs:
            with self.subTest(name):
                raw, b = (self.dir / f"{name}.jsonl").read_bytes(), self.block(name)
                self.assertEqual((b["log_file"], b["log_sha256"]), (f"{name}.jsonl", hashlib.sha256(raw).hexdigest()))
                first, *lines = (json.loads(x) for x in raw.decode().splitlines())
                self.assertEqual(first["schema"], E.LOG_SCHEMA)
                self.assertEqual([(x["n"], x["method"], x["url"], x["status"]) for x in lines], [(1, "GET", self.url, 402)])
                self.assertEqual(json.loads(lines[0]["body"])["accepts"], [OFFER])
                self.assertNotIn(CRUMB, raw.decode())
                self.assertIn("(not written)", raw.decode())

    def test_a_run_inside_the_action_names_its_way_of_running_as_ci(self) -> None:
        inside = {"GITHUB_ACTIONS": "true"}
        self.assertEqual([E.blocks(d)[0]["run_as"] for d in (self.python(inside), self.typescript(inside))], ["ci", "ci"])
        self.assertEqual([E.run_as(v, {}) for v in ("action", "gitlab", "cli-py", "mcp")], ["ci", "ci", "cli", "mcp"])
        self.assertEqual(E.run_as("mcp", {E.RUN_AS_ENV: "hosted"}), "hosted")


class Verify(Base):
    def setUp(self) -> None:
        """A place that knows the release: its pin names the commit the run gave. No checkout, so the package's own hash."""
        self.root = Path(tempfile.mkdtemp(prefix="x402-pin-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "matrix/queue").mkdir(parents=True)
        self.pin(HEAD)
        self.log = (self.dir / "python.jsonl").read_bytes()

    def pin(self, commit: str) -> None:
        pin = {"tag": f"v{cli.__version__}", "version": cli.__version__, "commit": commit}
        (self.root / "matrix/queue/suite.json").write_text(json.dumps(pin), encoding="utf-8")

    def changed(self, member: str, value: Any) -> list[str]:
        doc = self.report()
        doc["evidence"][member] = value
        return E.verify(doc, self.log, self.root)[0]

    def test_an_untouched_report_verifies(self) -> None:
        self.assertEqual(E.verify(self.report(), self.log, self.root), ([], []))
        self.assertEqual(E.verify(self.docs["python"], self.log, self.root), ([], []), "the command's own document")
        ts = self.docs["typescript"]
        E.blocks(ts)[0]["source_commit"] = HEAD
        self.assertEqual(E.verify(ts, (self.dir / "typescript.jsonl").read_bytes(), self.root), ([], []))
        self.assertIn("log not checked", E.verify(self.report(), None, self.root)[1][0])
        self.assertEqual(len(E.verify({"results": []}, None, self.root)[0]), 1, "nothing to verify is no pass")

    def test_a_target_without_its_object_or_with_another_s_fails(self) -> None:
        doc = copy.deepcopy(self.docs["python"])
        doc["results"].append(copy.deepcopy(doc["results"][0]))
        self.assertEqual(E.verify(doc, self.log, self.root), ([], []))
        del doc["results"][1]["evidence"]
        self.assertEqual(E.verify(doc, self.log, self.root)[0], [f"evidence: result 2 ({self.url}) has none"])
        doc = copy.deepcopy(self.docs["python"])
        doc["results"][0]["evidence"].update(target="https://other.example/paid", checks=["P1", "R33"])
        self.assertEqual(E.verify(doc, self.log, self.root)[0],
                         ["target: result 1 says otherwise", "checks: result 1 says otherwise"])
        self.assertEqual(self.changed("checks", ["R33"]), ["checks: the report says otherwise"])

    def test_a_changed_catalogue_hash_fails(self) -> None:
        self.assertEqual([p.split(":")[0] for p in self.changed("catalogue_sha256", "0" * 64)], ["catalogue_sha256"])
        self.assertIn("is not known here", self.changed("suite_version", "9.9.9")[0])

    def test_a_changed_log_fails(self) -> None:
        self.assertEqual([p.split(":")[0] for p in E.verify(self.report(), self.log + b" ", self.root)[0]], ["log_sha256"])
        self.assertEqual([p.split(":")[0] for p in self.changed("log_sha256", None)], ["log_sha256"])

    def test_a_changed_commit_fails(self) -> None:
        bad = self.changed("source_commit", "d" * 40)
        self.assertEqual(len(bad), 1)
        self.assertRegex(bad[0], r"^source_commit: not built from release \d+\.\d+\.\d+ ")
        doc = self.report()
        doc["evidence"]["source_commit"] = None
        self.assertEqual(E.verify(doc, self.log, self.root), ([], ["source_commit: commit not checked, the report has none"]))
        (self.root / "matrix/queue/suite.json").unlink()
        self.assertIn("commit not checked", E.verify(self.report(), self.log, self.root)[1][0])

    def test_verify_reads_files_and_opens_no_connection(self) -> None:
        good, bad = self.dir / "good.json", self.dir / "bad.json"
        doc = self.report()
        doc["evidence"]["source_commit"] = None   # the command reads this checkout's own pin
        good.write_text(json.dumps(doc), encoding="utf-8")
        doc["evidence"]["catalogue_sha256"] = "0" * 64
        bad.write_text(json.dumps(doc), encoding="utf-8")
        log = str(self.dir / "python.jsonl")

        def refuse(*a: object, **kw: object) -> None:
            raise AssertionError("a connection was opened")
        out = io.StringIO()
        known = mock.patch.object(E, "released_catalogue", lambda release, root=None: E.CATALOGUE_SHA256)
        with mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "getaddrinfo", refuse), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with known:
                self.assertEqual(cli.main(["evidence", "verify", str(good), "--log", log]), 0)
                self.assertEqual(cli.main(["evidence", "verify", str(bad), "--log", log]), 1)
            self.assertIn(cli.main(["evidence", "verify", str(good)]), (0, 1), "with the release's own tag, from git's objects")
            self.assertEqual(cli.main(["evidence", "verify", str(self.dir / "none.json")]), 2)
        self.assertIn("FAIL catalogue_sha256:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
