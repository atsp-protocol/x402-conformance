"""XC-465: one shape for every result, and one way to call a command in both languages.

Which commands there are is read from the commands themselves, never from a list written here: a command that grades something
and has no run below fails the first test. Every server of these runs is on 127.0.0.1."""
from __future__ import annotations

import functools
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tests.ports import free_port

from x402conf import cli as C
from x402conf.discovery import Validator

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "corpus/report.schema.json").read_text(encoding="utf-8"))
TODAY = json.loads((ROOT / "tests/fixtures/one-shape-today.json").read_text(encoding="utf-8"))
ENV = {**{k: v for k, v in os.environ.items() if k != "X402CONF_VIA"}, "PYTHONPATH": str(ROOT / "src")}
CLI = ROOT / "ts/dist/src/cli.js"
START = ROOT / "ts/dist/test/start-example.js"
CLIENT = ROOT / "ts/dist/test/command-client.js"
Doc = dict[str, Any]

# Commands that grade something and can't be held here, each with the reason.
NOT_HERE = {
    "x402conf devnet": "it pays on Solana's test network, so it needs a network and a funded test key",
    "x402conf watch": "it writes a format of its own, x402-conformance.watch/1: what changed at one address since the run "
                      "before. Its `schema` names that format, and it leaves the address out, because its result may stand in "
                      "a public issue",
}
# A member that today's document has and the schema means otherwise. It keeps its meaning in every 2.x, and the same thing in
# the schema's form stands beside it at the place named here. The first test fails on a row that is no longer needed.
STANDS_ELSEWHERE = {
    "evidence": ("the name of the results format; the object of the schema stands in provenance.run or in each of `reports`",
                 lambda d: d["reports"][0]["evidence"] if "reports" in d else d["provenance"]["run"]),
    "results": ("one row for each address, or for each build of the self-test; the checks stand in each of `reports`",
                lambda d: [c for r in d["reports"] for c in r["results"]]),
}
HAS_ELSEWHERE = {
    "x402conf live": {"evidence", "results"}, "x402conf resource": {"evidence", "results"},
    "x402conf offline": {"evidence", "results"}, "x402conf demo": set(), "x402conf facilitator": set(),
    **{f"x402conf-svm {c}": {"evidence"} for c in (
        "probe", "live", "mcp", "upto", "batch", "siwx", "a2a", "discovery", "client")},
    "x402conf-svm resource": set(), "x402conf-svm demo": set(),
}

def python(*args: str, cwd: str | None = None) -> tuple[int, str, str]:
    p = subprocess.run([sys.executable, "-m", "x402conf", *args], env=ENV, cwd=cwd or ROOT, capture_output=True, text=True,
                       timeout=200)
    return p.returncode, p.stdout, p.stderr


def node(*args: str, cwd: str | None = None) -> tuple[int, str, str]:
    p = subprocess.run(["node", str(CLI), *args], env=ENV, cwd=cwd or ROOT, capture_output=True, text=True, timeout=200)
    return p.returncode, p.stdout, p.stderr


# ---------------- a run of each command, on a sound and on a faulty target ----------------
def bundled(fault: str | None, path: str, run: Callable[..., tuple[int, str, str]], *args: str) -> str:
    """A command that reads an address, against the bundled facilitator and paid route of `x402conf demo`."""
    srv, base = C._demo_server(fault)
    try:
        return run(*[a.replace("BASE", base) for a in args], base + path)[1]
    finally:
        srv.shutdown()
        srv.server_close()


def example(command: str, kind: str, fault: str, *args: str) -> str:
    """A command that puts a shop behind a stand-in, or reads one that runs already."""
    port = free_port()
    base, env = f"http://127.0.0.1:{port}", {**ENV, "PORT": str(port)}
    argv = [a.replace("BASE", base) for a in args]
    if command in ("a2a", "discovery", "live"):
        shop = ["node", str(START), kind, *([fault] if fault else [])]
        with subprocess.Popen(shop, env=env, stdout=subprocess.PIPE, text=True) as p:
            try:
                assert p.stdout is not None
                p.stdout.readline()
                return node(command, *argv)[1]
            finally:
                p.kill()
    start = f"exec env PORT={port} EXAMPLE_FAULT={fault} node " + (
        str(ROOT / "ts/dist/example/server.js") if kind == "server" else f"{START} {kind} {fault}")
    return node(command, *argv, "--port", "0", "--start", start)[1]


def facilitator(fault: str) -> str:
    port = free_port()
    program = shlex.join([sys.executable, str(ROOT / "tests/facilitator_double.py")])
    start = f"FAULT={fault} PORT={port} exec {program}"
    return python("facilitator", "--start", start, "--url", f"http://127.0.0.1:{port}")[1]


def client(fault: str) -> str:
    return node("client", "--start", f"node {CLIENT} {fault}".strip())[1]


RUNS: dict[str, tuple[Callable[[], str], Callable[[], str]]] = {
    "x402conf demo": (lambda: python("demo", "--json")[1], lambda: python("demo", "--json", "--fault", "no_402")[1]),
    "x402conf live": (lambda: bundled(None, "", python, "live"), lambda: bundled("no_fee_payer", "", python, "live")),
    "x402conf resource": (lambda: bundled(None, "/paid", python, "resource"),
                          lambda: bundled("no_402", "/paid", python, "resource")),
    # the suite grades its own builds here: the sound one and every faulty one, in the same run
    "x402conf offline": (lambda: python("offline")[1],) * 2,
    "x402conf facilitator": (lambda: facilitator(""), lambda: facilitator("amount")),
    "x402conf-svm probe": (lambda: example("probe", "server", "", "--resource", "BASE/paid"),
                           lambda: example("probe", "server", "serve_unpaid", "--resource", "BASE/paid")),
    "x402conf-svm resource": (lambda: bundled(None, "/paid", node, "resource", "--url"),
                              lambda: bundled("no_402", "/paid", node, "resource", "--url")),
    "x402conf-svm live": (lambda: example("live", "gap", "", "--url", "BASE/paid"),
                          lambda: bundled("no_402", "/paid", node, "live", "--url")),
    "x402conf-svm mcp": (lambda: example("mcp", "mcp", "", "--url", "BASE/mcp", "--tool", "forecast", "--paid"),
                         lambda: example("mcp", "mcp", "rpc_error", "--url", "BASE/mcp", "--tool", "forecast", "--paid")),
    "x402conf-svm upto": (lambda: example("upto", "upto", "", "--resource", "BASE/metered?units=2000"),
                          lambda: example("upto", "upto", "no_cap", "--resource", "BASE/metered?units=2000")),
    "x402conf-svm batch": (lambda: example("batch", "batch", "", "--resource", "BASE/api"),
                           lambda: example("batch", "batch", "accept_replay", "--resource", "BASE/api")),
    "x402conf-svm siwx": (lambda: example("siwx", "siwx", "", "--resource", "BASE/report"),
                          lambda: example("siwx", "siwx", "no_nonce_store", "--resource", "BASE/report")),
    "x402conf-svm a2a": (lambda: example("a2a", "a2a", "", "--agent", "BASE/a2a", "--url", "BASE/generate"),
                         lambda: example("a2a", "a2a", "stale_price", "--agent", "BASE/a2a", "--url", "BASE/generate")),
    "x402conf-svm discovery": (lambda: example("discovery", "discovery", "", "--url", "BASE"),
                               lambda: example("discovery", "discovery", "v1_items", "--url", "BASE")),
    "x402conf-svm client": (lambda: client(""), lambda: client("C1")),
    "x402conf-svm demo": (lambda: node("demo", "--json")[1],
                          lambda: node("demo", "--json", "--fault", "serve_on_any_settle")[1]),
}


@functools.lru_cache(maxsize=1)
def documents() -> dict[str, tuple[Doc, Doc]]:
    """What each command wrote, on the sound and on the faulty target. The runs stand side by side and share nothing."""
    def one(at: tuple[str, int]) -> Doc:
        text = RUNS[at[0]][at[1]]()
        if "{" not in text:
            raise AssertionError(f"{at[0]} wrote no document")
        got: Doc = json.loads(text[text.index("{"):])
        return got
    asked = [(c, i) for c in RUNS for i in (0, 1) if (c, i) != ("x402conf offline", 1)]   # its one run holds both
    with ThreadPoolExecutor(max_workers=5) as pool:
        got = dict(zip(asked, pool.map(one, asked), strict=True))
    return {c: (got[c, 0], got.get((c, 1), got[c, 0])) for c in RUNS}


def commands_of_node() -> list[str]:
    """Every command of the Node program, from what it says about itself when it is asked for one that it doesn't have."""
    said = re.search(r"It has: ([a-z0-9, -]+)\.", node("no-such-command")[2])
    assert said is not None
    return said[1].split(", ")


def commands_of_python() -> list[str]:
    return list(C.parser()._subparsers._group_actions[0].choices)  # type: ignore[union-attr,arg-type]


def grading() -> set[str]:
    """Every command of both languages that grades something: those whose own --list-checks names a check."""
    out = {f"x402conf {c}" for c in C.RUNS if json.loads(C.list_checks(c))["checks"]}
    for c in commands_of_node():
        code, text, _ = node(c, "--list-checks")
        if code == 0 and json.loads(text)["checks"]:
            out.add(f"x402conf-svm {c}")
    return out


def says(doc: Any, at: str = "") -> set[str]:
    """The members of a document, each with the form of its value: `summary.failed: int`. A `detail` is the check's own."""
    if isinstance(doc, dict):
        out: set[str] = set()
        for k, v in doc.items():
            here = f"{at}.{k}" if at else k
            out.add(f"{here}: {'number' if type(v) in (int, float) else type(v).__name__}")
            if k not in ("detail", "raw", "http", "links", "resource"):
                out |= says(v, here)
        return out
    return {m for x in doc for m in says(x, f"{at}[]")} if isinstance(doc, list) else set()


NAMES = ("evidence", "schema", "kind", "mode", "subject", "demo")   # their value says what the document is


# What a signed task moved, and the change log names: a paid tool's run has a kind of its own (XC-470).
MOVED = {("x402conf-svm mcp", "kind", "resource-402"): "mcp-tool"}


class Shape(unittest.TestCase):
    maxDiff = None

    def test_every_command_of_both_languages_writes_a_report_the_schema_accepts(self) -> None:
        self.assertEqual(grading(), set(RUNS) | set(NOT_HERE), "a command that grades something and has no run here")
        self.assertEqual(set(HAS_ELSEWHERE), set(RUNS))
        problems = []
        for command, docs in documents().items():
            for target, doc in zip(("sound", "faulty"), docs, strict=True):
                where = f"{command}, {target}"
                problems += [f"{where}: no {m}" for m in SCHEMA["required"] if m not in doc]
                if any(m not in doc for m in SCHEMA["required"]):
                    continue
                # what the schema doesn't accept as it stands is what the table above names, and nothing more or less
                named = HAS_ELSEWHERE[command]
                for m in sorted(named):
                    form = Validator({"properties": {m: SCHEMA["properties"][m]}})
                    self.assertTrue(form.validate({m: doc[m]}), f"{where}: {m} is in the schema's form now, so it needs no row")
                meant = {**doc, **{m: STANDS_ELSEWHERE[m][1](doc) for m in named}}
                problems += [f"{where}: {p}" for p in Validator(SCHEMA).validate(meant)]
                for r in doc.get("reports", []):   # the report of one address, as it stands: nothing to read elsewhere
                    problems += [f"{where}: a report in reports: {p}" for p in Validator(SCHEMA).validate(r)]
                if "reports" in doc:
                    self.assertEqual(doc["targets"], [r["target"] for r in doc["reports"]], where)
                    self.assertEqual({r["kind"] for r in doc["reports"]}, {doc["kind"]}, where)
                failed = [i for r in doc.get("reports", [doc]) for i in r["summary"]["failed_ids"]]
                self.assertEqual(set(doc["summary"]["failed_ids"]), set(failed), where)
        self.assertEqual(problems, [])

        srv, base = C._demo_server(None)
        second, free = C._demo_server("no_402")   # several addresses: one report at the top, and the addresses' own inside it
        try:
            code, text, _ = python("resource", base + "/paid", free + "/paid", "--min-interval", "0")
        finally:
            for s in (srv, second):
                s.shutdown()
                s.server_close()
        doc = json.loads(text)
        self.assertEqual(code, 0)
        self.assertEqual((doc["schema"], doc["kind"]), ("x402-conformance.report/1", "resource-402"))
        self.assertEqual(doc["targets"], [base + "/paid", free + "/paid"])
        self.assertEqual([r["target"] for r in doc["reports"]], doc["targets"])
        self.assertEqual([p for r in doc["reports"] for p in Validator(SCHEMA).validate(r)], [])
        self.assertEqual(doc["summary"]["checks"], sum(r["summary"]["checks"] for r in doc["reports"]))
        self.assertEqual(doc["summary"]["failed"], sum(r["summary"]["failed"] for r in doc["reports"]))
        self.assertEqual(doc["verdict"], "fail")

    def test_no_member_of_today_is_gone(self) -> None:
        # The record was made with this file's own runs on the commit before the change.
        self.assertEqual(set(TODAY), set(RUNS))
        gone = []
        for command, docs in documents().items():
            for target, doc in zip(("sound", "faulty"), docs, strict=True):
                was = TODAY[command][target]
                now: dict[str, set[str]] = {}
                for m in says(doc):
                    now.setdefault(m.split(": ")[0], set()).add(m.split(": ")[1])
                for name, form in (m.split(": ") for m in was["members"]):   # NoneType: not known in that run
                    if name not in now or not {form, "NoneType"} & now[name] and form != "NoneType":
                        gone.append(f"{command}, {target}: {name}, a {form}")
                gone += [f"{command}, {target}: {k} said {v!r} and says {doc.get(k)!r}" for k, v in was["says"].items()
                         if doc.get(k) != MOVED.get((command, k, v), v)]
        self.assertEqual(gone, [])


class Call(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        srv, self.base = C._demo_server(None)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def test_python_takes_url_and_out_as_node_does(self) -> None:
        paid = self.base + "/paid"
        for command, url in (("resource", paid), ("live", self.base)):
            with self.subTest(command):
                out = self.dir / f"{command}.json"
                code, text, err = python(command, "--url", url, "--out", str(out))
                self.assertEqual(code, 0, err)
                self.assertEqual(out.read_text(encoding="utf-8"), text, "the file holds what was printed")
                alone = python(command, url)
                self.assertEqual((alone[0], json.loads(alone[1])["targets"]), (0, [url]), "the form of today")
                self.assertEqual(json.loads(text)["targets"], [url])
                many = python(command, url, "--url", url + "?b", "--min-interval", "0")
                self.assertEqual(json.loads(many[1])["targets"], [url, url + "?b"], "both forms at once")
                self.assertEqual(python(command)[0], 2, "no address at all")
                code, text, err = python(command, "--url", url, "--out", str(self.dir / "none/x.json"))
                self.assertEqual((code, text), (2, ""))
                self.assertIn("nothing was sent", err)
        rows = self.dir / "list.json"
        rows.write_text("[]", encoding="utf-8")
        code, _, err = python("resource", "--advertised", str(rows), "--url", paid)
        self.assertEqual(code, 2)
        self.assertIn("does not go with a PAID_URL", err)
        served, free = C._demo_server("no_402")
        self.addCleanup(served.server_close)
        self.addCleanup(served.shutdown)
        code, _, err = python("resource", "--url", free + "/paid", "--fail-on-error", "--out", str(self.dir / "red.json"))
        red = json.loads((self.dir / "red.json").read_text(encoding="utf-8"))
        self.assertEqual((code, red["verdict"]), (1, "fail"), "written on a failure too")
        out = self.dir / "facilitator.json"
        code, text, _ = python("facilitator", "--url", self.base, "--out", str(out))
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), json.loads(text))

    def test_node_takes_the_address_alone_as_python_does(self) -> None:
        paid = self.base + "/paid"

        def ids(text: str) -> list[str]:
            return [r["check"] for r in json.loads(text)["results"]]
        for command in ("resource", "live"):
            with self.subTest(command):
                today = node(command, "--url", paid)
                for form in ((command, paid), (command, "--min-interval", "0", paid),
                             (command, paid, "--out", str(self.dir / "a.json"))):
                    code, text, err = node(*form)
                    self.assertEqual((code, ids(text), json.loads(text)["target"]), (today[0], ids(today[1]), paid), err)
                for form in ((command, paid, paid), (command, "--url", paid, paid), (command, paid, "--url", paid), (command,)):
                    code, text, err = node(*form)
                    self.assertEqual((code, text), (2, ""), form)
                self.assertIn("one address", node(command, paid, paid)[2])
        code, text, err = node("probe", paid)   # it pays the route, so it is asked for by its name
        self.assertEqual((code, text), (2, ""))

    def test_report_reads_any_file_name_and_says_what_it_looked_for(self) -> None:
        paid = self.base + "/paid"
        for run, args, name in ((node, ("resource", "--url", paid), "live.json"),
                                (node, ("resource", "--url", paid), "my shop, tuesday"),
                                (python, ("resource", paid), "resource-server.json"), (python, ("offline",), "live.json"),
                                (python, ("live", self.base), "offline.json"), (python, ("demo", "--json"), "x")):
            with self.subTest(name=name, args=args[0]):
                folder = self.dir / f"{len(list(self.dir.iterdir()))}"
                folder.mkdir()
                text = run(*args)[1]
                (folder / name).write_text(text, encoding="utf-8")
                want = python("report", "--dir", str(folder / name))
                self.assertEqual(want[0], 0, want[2])
                self.assertGreaterEqual(json.loads(want[1])["checks"], 5)
                self.assertEqual(python("report", "--dir", str(folder))[:2], want[:2], "in a folder as by itself")
        nothing = self.dir / "nothing"
        nothing.mkdir()
        (nothing / "live.json").write_text("{}", encoding="utf-8")
        for path in (nothing, nothing / "live.json", self.dir / "is-not-there"):
            code, _, err = python("report", "--dir", str(path))
            self.assertEqual(code, 2)
            self.assertIn("looked for: a result of this suite, under any name", err)

    def test_the_usage_line_names_every_command(self) -> None:
        usage = python("--help")[1].split("\n\n")[0]
        for command in commands_of_python():
            self.assertRegex(usage, rf"[{{,]\s*{command}\s*[,}}]")
        self.assertLessEqual(set(C.RUNS), set(commands_of_python()))
        said = node("--help")[1]
        line = re.search(r"\n  x402conf-svm \{([a-z0-9,-]+)\} ", said)
        assert line is not None
        commands = line[1].split(",")
        self.assertEqual(commands, commands_of_node(), "both lines are made from one table")
        forms = re.findall(r"(?m)^  x402conf-svm ([a-z][a-z0-9-]*)", said)
        self.assertEqual(set(commands), set(forms), "each has its form below")
        for command in commands:   # and the table names no command that the program doesn't have
            self.assertNotIn("is no command of this program", node(command)[2])


def record() -> dict[str, Any]:
    """tests/fixtures/one-shape-today.json: what each command's document held before XC-465."""
    def of(d: Doc) -> Doc:
        return {"members": sorted(says(d)), "says": {k: d[k] for k in NAMES if isinstance(d.get(k), str | bool)}}
    return {c: {"sound": of(sound), "faulty": of(faulty)} for c, (sound, faulty) in documents().items()}


if __name__ == "__main__":
    unittest.main()
