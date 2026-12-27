"""XC-393: the checks that a library call alone reached run from the command line. Every run is the command itself, with
node, against an example server that is a program of its own; the servers and the arguments are the walk's own."""
from __future__ import annotations

import http.client
import http.server
import json
import subprocess
import sys
import threading
import unittest
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import catalog_walk as walk  # noqa: E402

IDS = {"B1", "B2", "B3", "B4", "D1", "G1", "R11g", "R13", "R15", "R19", "R21", "R22", "R25", "R29", "R31", "R36",
       "R11h", "R40", "R41", "R42", "R43", "R44", "R45", "R46", "R47", "R48", "R49", "R50", "R51", "R52", "R53", "R54", "R55",
       "X3", "U1", "U2", "U3", "U4", "W1", "W2", "W3", "X2", "X4", "X6"}
SUBS = ("probe", "upto", "batch", "siwx", "mcp", "a2a", "discovery")
# red on their faulty build; the exit code stays 0. R50 is a warning too, but its faulty build ends with 1 for another
# reason: goods before the money are red in R3 to R10 as well
WARNINGS = {"R43", "R44", "R45", "R46", "R47", "R48", "R49", "R51", "R52", "R53", "R54", "X4", "X6", "B4"}
FAR = "http://shop.example"


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["node", str(walk.CLI), *args], capture_output=True, text=True, timeout=60)


def verdicts(doc: dict[str, Any]) -> dict[str, str]:
    rows = doc.get("results") or doc.get("checks") or []
    # a deprecated check is shown as not applicable, with what it found (XC-451)
    return {r["check"].split()[0]: str((r.get("detail") or {}).get("found") or ("pass" if r["pass"] else r["status"]))
            for r in rows}


class Front(http.server.ThreadingHTTPServer):
    """Passes each request on to a server on loopback, and counts them, and those that carry a payment or a signed message."""
    behind, asked, signed = 0, 0, 0
    daemon_threads = True


class Pass(http.server.BaseHTTPRequestHandler):
    server: Front

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        to = http.client.HTTPConnection("127.0.0.1", self.server.behind, timeout=20)
        try:
            to.request(self.command, self.path, body, {k: v for k, v in self.headers.items() if k.lower() != "connection"})
            got = to.getresponse()
            data = got.read()
        except OSError:
            self.close_connection = True   # the server is not up yet: no answer, as without a front
            return
        finally:
            to.close()
        self.server.asked += 1
        self.server.signed += any(h in self.headers for h in ("payment-signature", "sign-in-with-x"))
        self.send_response(got.status)
        for k, v in got.getheaders():
            if k.lower() not in ("transfer-encoding", "content-length", "connection", "date", "server"):
                # one line in, one line out, whatever the server behind says
                self.send_header(k.replace("\r", "").replace("\n", ""), v.replace("\r", "").replace("\n", ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_HEAD = do_GET

    def log_message(self, *a: Any) -> None:
        pass


@contextmanager
def counting_front() -> Iterator[Front]:
    front = Front(("127.0.0.1", 0), Pass)   # on loopback alone; http://0.0.0.0 reaches it and is no loopback name
    front.behind = walk.free_port()
    threading.Thread(target=front.serve_forever, daemon=True).start()
    try:
        yield front
    finally:
        front.shutdown()
        front.server_close()


class Paths(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        todo = [(label, kind, tuple(args), fault) for label, kind, args, faults in walk.ROUTE_CASES
                for fault in ("", *faults.values())]
        with ThreadPoolExecutor(4) as pool:
            cls.ran = dict(zip(todo, pool.map(lambda j: walk.route_case(j[0], j[1], list(j[2]), j[3]), todo), strict=True))

    def test_every_listed_id_names_a_command(self) -> None:
        listed: dict[str, dict[str, Any]] = {}
        for sub in SUBS:
            for c in json.loads(cli(sub, "--list-checks", "--json").stdout)["checks"]:
                listed[c["id"]] = c
        self.assertEqual(IDS - set(listed), set())
        self.assertEqual({i for _, _, _, faults in walk.ROUTE_CASES for i in faults}, IDS, "each has a faulty build of its own")
        for i in ("R11g", "R13", "R15", "R36", "R19", "R21", "R22", "R25", "R29", "R31", "R40", "R41", "B2", "B3", "B4", "X2",
                  "X3", "X4", "X6",
                  "R11h", "R42", "R43", "R44", "R45", "R46", "R47", "R48", "R49", "R50", "R51", "R52", "R53", "R54"):
            self.assertTrue(listed[i]["needs"].startswith("--"), i)
        catalog = {c["id"]: c for c in json.loads((ROOT / "agent" / "catalog.json").read_text("utf-8"))["checks"]}
        for label, _, _, faults in walk.ROUTE_CASES:
            for i in faults:
                self.assertIn(f"`{label}`", catalog[i]["where_it_runs"])

    def test_each_id_passes_from_its_command_on_the_passing_control(self) -> None:
        for (label, kind, args, fault), doc in self.ran.items():
            if not fault:
                ids = next(set(f) for la, k, a, f in walk.ROUTE_CASES if (la, k, tuple(a)) == (label, kind, args))
                with self.subTest(command=label, server=kind):
                    self.assertEqual({i: verdicts(doc).get(i) for i in ids}, dict.fromkeys(ids, "pass"), doc.get("error"))
                    self.assertEqual(doc["rc"], 0, doc["stderr"][-300:])

    def test_each_id_fails_from_its_command_on_its_own_faulty_build(self) -> None:
        seen = set()
        for label, kind, args, faults in walk.ROUTE_CASES:
            for i, fault in faults.items():
                doc = self.ran[label, kind, tuple(args), fault]
                with self.subTest(check=i, fault=fault):
                    self.assertEqual(verdicts(doc).get(i), "fail", doc.get("error"))
                    self.assertEqual(doc["rc"], 0 if i in WARNINGS else 1)
                seen.add(i)
        self.assertEqual(seen, IDS)


class Limits(unittest.TestCase):
    def test_each_new_command_stays_on_loopback_and_the_doubles_by_default(self) -> None:
        paid = ["probe", "--resource", "http://127.0.0.1:9/paid"]
        for args in (["mcp", "--url", f"{FAR}/mcp", "--tool", "t", "--paid", "--operator-permission", "REF"],
                     ["a2a", "--agent", f"{FAR}/a2a", "--url", f"{FAR}/x"], [*paid, "--executed", f"{FAR}/n"],
                     [*paid, "--replica", f"{FAR}/paid"], [*paid, "--error-route", f"{FAR}/e"],
                     [*paid, "--status-route", f"201={FAR}/c"],
                     [*paid, "--fault-hook", f"{FAR}/f", "--operator-permission", "REF"]):
            with self.subTest(args=args[-3:]):
                r = cli(*args)
                self.assertEqual((r.returncode, r.stdout), (2, ""), "refused before anything is started or sent")
                self.assertIn("loopback", r.stderr.split("\n\n")[0])
        for bad in ("http://127.0.0.1:9/a?code=201", "301=http://127.0.0.1:9/a", "201="):
            self.assertEqual(cli(*paid, "--status-route", bad).returncode, 2, bad)

    def test_a_public_test_network_is_reached_only_with_the_flag_that_allows_it(self) -> None:
        # the same example servers, asked at an address that is not loopback, through a front that counts what carries a payment
        # or a signed message: nothing without --operator-permission, something with it
        for sub, kind, path, more in (("upto", "upto", "/metered?units=2000", ()), ("batch", "batch", "/api", ()),
                                      ("siwx", "siwx", "/report", ()), ("probe", "preempt", "/paid", ("--extended",))):
            for permission in ((), ("--operator-permission", "REF")):
                with self.subTest(command=sub, permission=bool(permission)), counting_front() as front:
                    start = f"exec env PORT={front.behind} node {walk.START_EXAMPLE} {kind}"
                    url = f"http://0.0.0.0:{front.server_port}{path}"
                    r = subprocess.run(["node", str(walk.CLI), sub, "--resource", url, *more, "--port", "0", "--timeout", "4",
                                        "--start", start, *permission],
                                       capture_output=True, text=True, timeout=150)
                    # without the permission some commands send what they may and grade that; batch and siwx can send
                    # nothing that grades anything: such a run ends with 2 and says so, and with no other 2
                    if r.returncode == 2:
                        self.assertIn("NOTHING WAS GRADED (exit 2)", r.stderr, r.stderr[-300:])
                        self.assertFalse(permission, "with the permission something is graded")
                    else:
                        self.assertIn(r.returncode, (0, 1), r.stderr[-300:])
                    nothing_to_grade = sub in ("batch", "siwx") and not permission
                    self.assertEqual(r.returncode == 2, nothing_to_grade, f"{sub} ended with {r.returncode}")
                    self.assertGreater(front.asked, 0, "the server was asked")
                    self.assertEqual(front.signed > 0, bool(permission), f"{front.signed} paid or signed requests")

    def test_a_body_that_cannot_be_read_is_refused_before_anything_starts(self) -> None:
        for flag, args in (("--body-cheap", ("/no/such/file", str(ROOT / "README.md"))),
                           ("--body-dear", (str(ROOT / "README.md"), "/no/such/file"))):
            r = cli("probe", "--resource", "http://127.0.0.1:9/paid", "--body-cheap", args[0], "--body-dear", args[1],
                    "--start", "echo started >&2")
            self.assertEqual((r.returncode, r.stdout), (2, ""))
            self.assertIn(f"{flag}: /no/such/file cannot be read (ENOENT)", r.stderr)
            self.assertNotIn("started", r.stderr.split("usage:")[0])

    def test_no_new_command_reaches_mainnet(self) -> None:
        for sub in ("upto", "batch"):
            for net in ("eip155:8453", "eip155:1", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"):
                r = cli(sub, "--resource", "http://127.0.0.1:9/x", "--network", net)
                self.assertEqual((r.returncode, r.stdout), (2, ""))
                self.assertIn("--network must be one of", r.stderr)


class Needs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        by = {(la, k): a for la, k, a, _ in walk.ROUTE_CASES}
        cls.batch = walk.route_case("x402conf-svm batch", "batch", by["x402conf-svm batch", "batch"], "")
        cls.hook = walk.route_case("x402conf-svm probe --fault-hook", "settle-fault",
                                   by["x402conf-svm probe --fault-hook", "settle-fault"], "", ("--fail-on-unsupported",))
        cls.plain = walk.route_case("x402conf-svm probe", "settle-fault", ["--resource", "BASE/paid"], "")

    def test_a_check_without_its_needed_input_is_skipped_with_the_reason(self) -> None:
        self.assertEqual([s["id"] for s in self.batch["skipped"]], ["B2", "B3", "B4"])
        self.assertTrue(all(s["needs"].startswith("--redeem") for s in self.batch["skipped"]))
        self.assertEqual({s["id"] for s in self.hook["skipped"]},
                         {"R19", "R21", "R31", "R40", "R41", "R43", "R44", "R45", "R46", "R47", "R48", "R49", "R53", "R29",
                          "R11g", "R13", "R15", "R36", "R22", "R11", "R11h",
                          "R42", "R51", "R52", "R54"})
        self.assertEqual(set(verdicts(self.hook)) & {s["id"] for s in self.hook["skipped"]}, set(), "no result is made up")
        self.assertEqual([s["id"] for s in self.plain["skipped"]], ["R11"],
                         "a run without the new flags says nothing of them; it names R11, which needs a second price (XC-453)")
        self.assertEqual(set(verdicts(self.plain)) & IDS, set())

    def test_a_skipped_check_does_not_turn_the_run_red(self) -> None:
        self.assertEqual(self.batch["rc"], 0)
        self.assertEqual(self.hook["rc"], 0, "not even with --fail-on-unsupported")
        broken = walk.route_case("x402conf-svm batch --redeem", "batch",
                                 ["--resource", "BASE/api", "--redeem", "echo nothing"], "")
        self.assertEqual(broken["rc"], 2, "a redemption command that says nothing usable is not the server's fault")
        self.assertEqual(broken["results"], [])
        self.assertIn("its last line on stdout is not", broken["error"])


if __name__ == "__main__":
    unittest.main()
