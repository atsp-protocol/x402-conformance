"""XC-479: the known faults of each release, in one public file that every result names. The commands themselves are run
here, the Python ones and the Node ones, against a seller of this test."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from x402conf import __version__

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
NODE = str(ROOT / "ts" / "dist" / "src" / "cli.js")
DATA = ROOT / "docs" / "known-faults.json"
FILE = "https://raw.githubusercontent.com/atsp-protocol/x402-conformance/main/docs/known-faults.json"

# The parts of a change log's section that name what an earlier release did wrong, by the words they begin with.
NAMED = re.compile(r"- (?:XC-458: )?(?:FALSE ALARMS?|False alarms|Stricter|STRICTER|Our advice|OUR ADVICE|SENT IN THE CLEAR|"
                   r"IF YOU COPIED)\b", re.S)
# Tasks that those parts name for another reason.
NO_FAULT_OF_A_RELEASE = {"XC-524": "the look-up on Solana is new",
                         "XC-488": "it shows that the guards of XC-502 hold; the shops without one are K50"}
UNRELEASED = {("R37", "XC-526"): "the check R37 is new in 2.2.0, and this was mended before it went out"}


def section(release: str) -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## {re.escape(release)} .*?\n(.*?)(?=^## )", text, re.M | re.S)
    assert found, release
    return found[1]


def bullets(text: str) -> list[str]:
    return re.split(r"^(?=- )", text, flags=re.M)


class File(unittest.TestCase):
    def test_it_holds_what_the_change_logs_name(self) -> None:
        import known_faults  # noqa: PLC0415  so that the runs below are red for their own reason without it
        data = json.loads(DATA.read_text(encoding="utf-8"))
        for release in ("2.1.0", "2.2.0"):
            mended = [e for e in data["entries"] if e["mended_in"] == release]
            parts = [b for b in bullets(section(release)) if NAMED.match(b)]
            self.assertGreaterEqual(len(parts), 2, release)
            for part in parts:
                for task in sorted(set(re.findall(r"XC-\d+", part)) - set(NO_FAULT_OF_A_RELEASE)):
                    if any(part.startswith(f"- STRICTER: {check}") and task == t for check, t in UNRELEASED):
                        continue
                    self.assertTrue([e for e in mended if e["task"] == task], f"{release} names {task}, and no entry does")
            # each false alarm's checks, as its own line in the log names them, stand in an entry
            for part in parts:
                if found := re.match(r"- FALSE ALARMS?: (\w+)\b.*\((XC-\d+)\)", part, re.S):
                    check, task = found.groups()
                    self.assertTrue([e for e in mended if check in e["where"] and e["kind"] == "false alarm"], (check, task))
        for e in data["entries"]:
            self.assertTrue(e["releases"] and e["where"] and e["mended_in"], e["id"])
        # every fault of a released check or text that the lessons name is told to whoever runs that release
        lessons = json.loads((ROOT / "docs" / "lessons.json").read_text(encoding="utf-8"))["entries"]
        told = {e["task"] for e in data["entries"]}
        self.assertEqual([x["id"] for x in lessons if x["releases"][0].isdigit() and x["mend"]["task"] not in told], [])
        self.assertIn(__version__, [*data["none_known"], *(r for e in data["entries"] for r in e["releases"])])
        said = known_faults.problems(ROOT, data)
        self.assertEqual([p for p in said if "is not claimed as done" not in p], [], "a fault of the list itself")
        self.assertEqual(said, [])
        for change, why in (({"releases": []}, "releases"), ({"mended_in": "2.0.0"}, "later"),
                            ({"where": ["R99"]}, "catalogue"),
                            ({"sentence": "It may be wrong."}, "left as it is"), ({"tests": []}, "tests"),
                            ({"wrong": "The fault of somebody/their-shop."}, "repository"), ({"task": "XC-99999"}, "claimed"),
                            ({"beside": ["red"]}, "beside"), ({"sentence": "a\nb can be left as it is"}, "sentence")):
            other = json.loads(json.dumps(data))
            other["entries"][1].update(change)
            said = known_faults.problems(ROOT, other)
            self.assertTrue(any(why in p for p in said), (change, said))
        clash = {**data, "none_known": [data["entries"][0]["releases"][0]]}
        self.assertTrue(known_faults.problems(ROOT, clash), "a release can't have a fault and none")

    def test_a_missing_claim_stops_no_writing_and_keeps_the_check_red(self) -> None:
        import known_faults  # noqa: PLC0415
        import lessons  # noqa: PLC0415
        made = {known_faults: known_faults.files(json.loads(DATA.read_text(encoding="utf-8"))), lessons: {lessons.PAGE: None}}
        for tool, waits in ((known_faults, "K1: XC-1 is not claimed as done, so it mended nothing yet"),
                            (lessons, "L1: says that XC-1 mended it, and that task is not claimed")):
            with self.subTest(tool.__name__), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                for f in (tool.DATA, "vv/claims.json", *made[tool]):
                    (root / f).parent.mkdir(parents=True, exist_ok=True)
                for f in (tool.DATA, "vv/claims.json"):
                    (root / f).write_bytes((ROOT / f).read_bytes())
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()), \
                        mock.patch.object(tool, "ROOT", root), \
                        mock.patch.object(tool, "catalogue", return_value=set(), create=True):
                    with mock.patch.object(tool, "problems", return_value=[waits, "K2: a sentence is missing"]):
                        self.assertEqual(tool.main([]), 1)
                        self.assertFalse(any((root / f).exists() for f in made[tool]), "a fault of the list is written nowhere")
                    with mock.patch.object(tool, "problems", return_value=[waits]):
                        self.assertEqual(tool.main([]), 0)
                        self.assertTrue(all((root / f).exists() for f in made[tool]))
                        self.assertEqual(tool.main(["--check"]), 1)
                    with mock.patch.object(tool, "problems", return_value=[]):
                        self.assertEqual(tool.main(["--check"]), 0)

    def test_the_page_is_made_from_it(self) -> None:
        import known_faults  # noqa: PLC0415
        data = json.loads(DATA.read_text(encoding="utf-8"))
        for path, text in known_faults.files(data).items():   # the page, and the copy that each package carries
            self.assertEqual((ROOT / path).read_text(encoding="utf-8"), text, path)
        self.assertEqual(json.loads((ROOT / "src/x402conf/fixtures/known-faults.json").read_text(encoding="utf-8")), data)
        page = known_faults.page(data)
        for e in data["entries"]:
            self.assertIn(e["wrong"], page)
            self.assertIn(e.get("sentence", ""), page)
        other = json.loads(json.dumps(data))
        other["entries"][0]["wrong"] = "another sentence"
        self.assertNotEqual(page, known_faults.page(other))

    def test_the_notice_of_a_release_is_made_from_the_same_file(self) -> None:
        import known_faults  # noqa: PLC0415
        data = json.loads(DATA.read_text(encoding="utf-8"))
        said = known_faults.notice(data, "2.1.0")
        for e in data["entries"]:
            self.assertEqual("2.1.0" in e["releases"], f"**{e['id']}**" in said, e["id"])
        self.assertIn(f"version {data['version']} of {data['date']}", said)
        self.assertIn("No fault of 2.2.0 is known", known_faults.notice(data, "2.2.0"))
        self.assertIn("says nothing of 9.9.9", known_faults.notice(data, "9.9.9"))


PASSES = "This pass does not show that the sum is right."
FAILS = "If your shop writes a zero in front, this red line can be left as it is."
ENTRIES: list[dict[str, Any]] = [
    {"id": "K1", "releases": [__version__], "where": ["P4", "R1"], "beside": ["fail"], "sentence": FAILS, "mended_in": "9.0.0"},
    {"id": "K2", "releases": ["1.0.0", __version__], "where": ["P2", "R0"], "beside": ["pass"], "sentence": PASSES,
     "mended_in": "9.0.0", "a_member_of_later": 1},
    {"id": "K3", "releases": [__version__], "where": ["P2"], "beside": ["fail"], "sentence": "of the other colour"},
    {"id": "K4", "releases": ["1.0.0"], "where": ["P2"], "beside": ["pass"], "sentence": "of another release"},
    {"id": "K5", "releases": [__version__], "where": ["a page"]},
]
NEWER = {"schema": "x402-conformance.known-faults/1", "version": 77, "date": "2027-01-31", "none_known": [], "entries": ENTRIES}


def offer() -> str:
    doc = {"x402Version": 2, "error": "", "resource": {"url": "http://127.0.0.1/"},
           "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "010000",
                        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "maxTimeoutSeconds": 60,
                        "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "extra": {"name": "USDC", "version": "2"}}]}
    return base64.b64encode(json.dumps(doc).encode()).decode()


class Host(BaseHTTPRequestHandler):
    """A seller at /paid, and at the other addresses a list of known faults, sound or not."""
    asked: list[str] = []

    def log_message(self, *_: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        self.asked.append(self.path)
        body = {"/list": json.dumps(NEWER).encode(), "/moved": b"", "/large": b" " * (1 << 21), "/text": b"<html>",
                "/other": json.dumps({**NEWER, "version": "x"}).encode()}.get(self.path, b"{}")
        status = {"/paid": 402, "/moved": 302, "/gone": 404}.get(self.path, 200)
        self.send_response(status)
        if status == 402:
            self.send_header("payment-required", offer())
        if status == 302:
            self.send_header("location", "/list")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:   # the reader has had enough
            pass


# Loaded before the command: every address that the process opens a connection to is written down.
WATCH_NODE = """const net = require("node:net"), fs = require("node:fs"), was = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...a) { const o = Array.isArray(a[0]) ? a[0][0] : a[0];
  fs.appendFileSync(process.env.CONNECTS, `${o.host ?? "localhost"}:${o.port}\\n`); return was.apply(this, a); };
"""
WATCH_PYTHON = """import os, sys
def hook(event, args):
    if event == "socket.connect":
        with open(os.environ["CONNECTS"], "a") as f:
            f.write(f"{args[1][0]}:{args[1][1]}\\n")
sys.addaudithook(hook)
"""


class Ran:
    def __init__(self, code: int, text: str, err: str, connects: list[str]) -> None:
        self.code, self.err, self.connects = code, err, connects
        self.doc: dict[str, Any] = json.loads(text)

    def beside(self) -> dict[str, list[str]]:
        """The ids of the entries that stand beside each line of the report."""
        results = self.doc["results"]
        if results and "results" in results[0]:   # the Python commands take several addresses
            results = results[0]["results"]
        return {r["check"].split(" ")[0]: [k["id"] for k in r["known_fault"]] for r in results if "known_fault" in r}


class Result(unittest.TestCase):
    def setUp(self) -> None:
        Host.asked = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.at = f"127.0.0.1:{self.server.server_port}"
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "newer.json").write_text(json.dumps(NEWER), encoding="utf-8")
        (self.dir / "one-point-oh.json").write_text(json.dumps({**NEWER, "version": 77.0}), encoding="utf-8")
        (self.dir / "watch.cjs").write_text(WATCH_NODE, encoding="utf-8")
        (self.dir / "sitecustomize.py").write_text(WATCH_PYTHON, encoding="utf-8")

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.dir)

    def ran(self, command: list[str], out: Path | None = None) -> Ran:
        log = self.dir / "connects"
        log.write_text("", encoding="utf-8")
        env = {**os.environ, "CONNECTS": str(log), "PYTHONPATH": os.pathsep.join([str(self.dir), str(ROOT / "src")]),
               "NODE_OPTIONS": f"--require {self.dir / 'watch.cjs'}"}
        p = subprocess.run(command, env=env, cwd=self.dir, capture_output=True, text=True, timeout=120)
        self.assertTrue(p.stdout, p.stderr)
        return Ran(p.returncode, out.read_text(encoding="utf-8") if out else p.stdout, p.stderr,
                   log.read_text(encoding="utf-8").split())

    def python(self, *more: str, mode: str = "resource") -> Ran:
        address = [f"http://{self.at}/paid"] if mode == "resource" else []
        return self.ran([sys.executable, "-m", "x402conf", mode, *address, *more])

    def node(self, *more: str) -> Ran:
        # never passed over: without the built Node suite this fails and says what to do
        self.assertTrue(shutil.which("node") and os.path.exists(NODE), "the Node suite is not built: cd ts && npm run build")
        return self.ran(["node", NODE, "resource", "--url", f"http://{self.at}/paid", *more])

    def probe(self, *more: str) -> Ran:
        out = self.dir / "probe.json"
        return self.ran(["node", NODE, "probe", "--resource", f"http://{self.at}/paid", "--port", "0",
                         "--out", str(out), *more], out)

    def test_a_result_names_the_file_and_puts_the_sentence_beside_its_line(self) -> None:
        shipped = json.loads(DATA.read_text(encoding="utf-8"))
        newer = str(self.dir / "newer.json")
        for name, run in (("python", self.python), ("node", self.node), ("probe", self.probe)):
            with self.subTest(command=name):
                plain, told = run(), run("--known-faults", newer)
                said = plain.doc["known_faults"]
                self.assertEqual((said["file"], said["version"], said["date"], said["read_from"]),
                                 (FILE, shipped["version"], shipped["date"], "the package"))
                for part in (FILE, f"version {shipped['version']} of {shipped['date']}"):
                    self.assertIn(part, plain.err)
                said = told.doc["known_faults"]
                self.assertEqual((said["file"], said["version"], said["date"], said["read_from"], said["releases"]),
                                 (FILE, 77, "2027-01-31", "the file given", {__version__: ["K1", "K2", "K3", "K5"]}))
                red, green = ("R1", "R0") if name == "probe" else ("P4", "P2")
                self.assertEqual(told.beside(), {red: ["K1"], green: ["K2"]})
                self.assertIn(f"KNOWN FAULT beside {red} (fail): {FAILS} (K1, mended in 9.0.0)", told.err.splitlines())
                self.assertIn(f"KNOWN FAULT beside {green} (pass): {PASSES} (K2, mended in 9.0.0)", told.err.splitlines())
                # no verdict and no exit code moves by it
                self.assertEqual((told.code, told.doc["verdict"], told.doc["complete"]),
                                 (plain.code, plain.doc["verdict"], plain.doc["complete"]))
        # `report` speaks of the release that made the result, by the name and version it carries, and not of its own
        old = {"tool": "x402-conformance-svm 2.1.0", "version": "2.1.0", "target": "http://127.0.0.1/", "results": [
            {"check": "R18 x", "pass": False, "status": "fail", "severity": "error", "detail": {}},
            {"check": "R10 x", "pass": True, "status": "pass", "severity": "error", "detail": {}},
            {"check": "P1 x", "pass": True, "status": "pass", "severity": "error", "detail": {}}]}
        (self.dir / "old.json").write_text(json.dumps(old), encoding="utf-8")
        got = self.python("--dir", str(self.dir / "old.json"), "--junit", str(self.dir / "j.xml"), "--sarif",
                          str(self.dir / "s.json"), mode="report")
        self.assertIn("2.1.0", got.doc["known_faults"]["releases"])
        lines = [x for x in got.err.splitlines() if x.startswith("KNOWN FAULT")]
        self.assertTrue(any("beside R18 (fail)" in x and "can be left as it is" in x for x in lines), lines)
        self.assertTrue(any("beside R10 (pass)" in x and "This pass does not show" in x for x in lines), lines)
        self.assertFalse(any("beside P1" in x for x in lines), "that fault is the Python command's alone")
        self.assertIn("can be left as it is", (self.dir / "s.json").read_text(encoding="utf-8"))
        self.assertIn("This pass does not show", (self.dir / "j.xml").read_text(encoding="utf-8"))
        # a release that the list doesn't speak of gets no sentence, and hears so
        (self.dir / "old.json").write_text(json.dumps({**old, "tool": "x402-conformance-svm 9.9.9"}), encoding="utf-8")
        got = self.python("--dir", str(self.dir / "old.json"), mode="report")
        self.assertEqual(got.doc["known_faults"]["releases"], {"9.9.9": None})
        self.assertNotIn("KNOWN FAULT beside", got.err)

    def test_a_list_from_outside_reaches_the_summary_and_can_do_nothing_there(self) -> None:
        evil = ("@somebody look at <img src=https://x.example/a.png>, [a link](https://x.example/), `code`, www.x.example "
                "and <!-- x402-conformance:sticky -->")
        (self.dir / "newer.json").write_text(json.dumps({**NEWER, "entries": [{**ENTRIES[0], "sentence": evil}]}), "utf-8")
        got = self.python("--known-faults", str(self.dir / "newer.json"))
        self.assertEqual(got.beside(), {"P4": ["K1"]}, "the result itself holds the sentence")
        checks = {c["check"].split(" ")[0]: c for c in got.doc["results"][0]["checks"]}
        self.assertEqual([k["id"] for k in checks["P4"]["known_fault"]], ["K1"], "and so does the line the Action reads")
        out = self.dir / "out"
        out.mkdir()
        (out / "resource-402.json").write_text(json.dumps(got.doc), encoding="utf-8")
        summary = self.dir / "summary.md"
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "X402C_DIR": str(out), "X402C_WANT_402": "true",
               "X402C_FAIL": "true", "GITHUB_STEP_SUMMARY": str(summary)}
        subprocess.run([sys.executable, "-c", "from x402conf import cli; cli.action_summary()"], env=env, cwd=self.dir,
                       capture_output=True, text=True, timeout=60)
        for page in (summary, out / "pr-comment.md"):
            text = page.read_text(encoding="utf-8")
            (line,) = (x for x in text.splitlines() if "KNOWN FAULT beside P4" in x)
            self.assertRegex(line, r"^- `[^`]+`$", "one piece of code: no name is called, no link and no picture is made")
            self.assertEqual(text.count("<!-- x402-conformance:sticky -->"), page.name == "pr-comment.md", "our mark is ours")
        self.assertIn("version 77 of 2027-01-31, from the file given", summary.read_text(encoding="utf-8"),
                      "the list that the results name, and not the package's")

    def test_python_and_node_say_the_same(self) -> None:
        for more in ([], ["--known-faults", str(self.dir / "newer.json")], ["--known-faults", f"http://{self.at}/list"],
                     ["--known-faults", f"http://{self.at}/other"], ["--known-faults", f"http://{self.at}/gone"],
                     ["--known-faults", f"http://{self.at}/text"], ["--known-faults", f"http://{self.at}/large"],
                     ["--known-faults", str(self.dir / "none.json")],
                     ["--known-faults", str(self.dir / "one-point-oh.json")]):
            with self.subTest(more=more):
                py, js = self.python(*more), self.node(*more)
                self.assertEqual(py.doc["known_faults"], js.doc["known_faults"])
                self.assertEqual(py.beside(), js.beside())
                lines = [[x for x in said.err.splitlines() if x.lower().startswith("known fault")] for said in (py, js)]
                self.assertTrue(lines[0])
                self.assertEqual(*lines)

    def test_nothing_is_fetched_unasked(self) -> None:
        for name, run in (("python", self.python), ("node", self.node)):
            with self.subTest(command=name):
                Host.asked = []
                plain = run()
                self.assertEqual((set(plain.connects), Host.asked), ({self.at}, ["/paid"]))
                Host.asked = []
                run("--known-faults", str(self.dir / "newer.json"))
                self.assertEqual(Host.asked, ["/paid"])
                Host.asked = []
                told = run("--known-faults", f"http://{self.at}/list")
                self.assertEqual((set(told.connects), Host.asked), ({self.at}, ["/list", "/paid"]), "once, and no other host")
                self.assertEqual(told.doc["known_faults"]["read_from"], "the address given")
                # what can't be read is said, the package's own list is used, and nothing else moves
                for path, why in (("/moved", "302"), ("/gone", "404"), ("/text", "JSON"), ("/large", "too large"),
                                  ("/other", "version")):
                    Host.asked = []
                    got = run("--known-faults", f"http://{self.at}{path}")
                    self.assertEqual(Host.asked, [path, "/paid"])
                    said = got.doc["known_faults"]
                    self.assertEqual(said["read_from"], "the package")
                    self.assertEqual(said["version"], plain.doc["known_faults"]["version"])
                    self.assertIn(why, said["not_read"])
                    self.assertIn(said["not_read"], got.err)
                    self.assertEqual((got.code, got.doc["verdict"]), (plain.code, plain.doc["verdict"]))
                got = run("--known-faults", "http://known-faults.invalid/list")
                self.assertEqual(set(got.connects), {self.at}, "plain http goes to this machine alone: nothing was sent")
                self.assertIn("https", got.doc["known_faults"]["not_read"])


if __name__ == "__main__":
    unittest.main()
