"""tools/merchant_rows.py (XC-92): a merchant or paid-API row is checked only after its project accepted; the run is
two paced GET requests (robots.txt, then the endpoint, unpaid), never a payment header, never a facilitator path;
robots.txt or a mainnet-only row stops it; and a passing run becomes the row's evidence through
tools/row_from_evidence.py, graded on testnet or devnet ids only.

No test sends anything off this machine: a fake opener stands in for the network and records what would have gone
out, the clock is injected, and the one test that uses a real socket talks to a server on 127.0.0.1."""
import base64
import contextlib
import copy
import email.message
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import merchant_rows as M  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import pacing as P  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "merchant_rows.py")
SLUG = "example-shop"
ENDPOINT = "https://sandbox.shop.example/api/paid"
ROBOTS = "https://sandbox.shop.example/robots.txt"
ISSUE = "https://github.com/atsp-protocol/x402-conformance/issues/7"
WALL = 1797249600.0  # 2026-12-14T12:00:00Z
EVM = {"scheme": "exact", "network": "eip155:84532", "amount": "1000",
       "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
       "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}


def load(*parts: str) -> dict:
    with open(os.path.join(*parts)) as f:
        return json.load(f)


def text_of(*parts: str) -> str:
    with open(os.path.join(*parts)) as f:
        return f.read()


def challenge(*accepts: dict) -> dict:
    return {"x402Version": 2, "resource": {"url": ENDPOINT}, "accepts": list(accepts or (EVM,))}


class Answer:
    """A 2xx answer in the shape urllib returns."""

    def __init__(self, status: int, body: bytes = b"", reads: list[int] | None = None) -> None:
        self.status, self.headers, self._body = status, email.message.Message(), body
        self.reads = reads if reads is not None else []

    def read(self, n: int = -1) -> bytes:
        self.reads.append(n)
        return self._body if n < 0 else self._body[:n]

    def __enter__(self) -> "Answer":
        return self

    def __exit__(self, *a: object) -> None:
        return None


class Net:
    """Stands in for the network. It records every request that reaches it (so a test can show that nothing was
    sent), answers robots.txt with `robots` (a status and a text) and the endpoint with a 402 carrying `pr`."""

    def __init__(self, robots: tuple[int, str] = (404, ""), pr: dict | None = None, status: int = 402,
                 location: str | None = None) -> None:
        self.robots, self.pr, self.status, self.location = robots, pr or challenge(), status, location
        self.sent: list[tuple[str, str, list[str]]] = []
        self.reads: list[int] = []   # the size of each read of a robots.txt body

    def __call__(self, req: urllib.request.Request, *a: object, **kw: object) -> Answer:
        self.sent.append((req.get_method(), req.full_url, sorted(k.lower() for k, _ in req.header_items())))
        hdrs = email.message.Message()
        if req.full_url.endswith("/robots.txt"):
            code, text = self.robots
            if code == 0:
                raise urllib.error.URLError("no route to host")
            if 200 <= code < 300:
                return Answer(code, text.encode(), self.reads)
            raise urllib.error.HTTPError(req.full_url, code, "robots", hdrs, io.BytesIO(b""))
        if self.status == 402:
            hdrs["Payment-Required"] = base64.b64encode(json.dumps(self.pr).encode()).decode()
            hdrs["Strict-Transport-Security"] = "max-age=63072000"
        if self.location:
            hdrs["Location"] = self.location
        raise urllib.error.HTTPError(req.full_url, self.status, "answer", hdrs, io.BytesIO(b""))

    def urls(self) -> list[str]:
        return [u for _, u, _ in self.sent]


class Clock:
    """A monotonic clock that moves only when the pacer sleeps."""

    def __init__(self, honest: bool = True) -> None:
        self.t, self.slept, self.honest = 5000.0, [], honest

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        if self.honest:
            self.t += s


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.outer = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.outer, True)
        for d in ("matrix", os.path.join("evidence", "impl-matrix"), "docs"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.root, d))
        self.out = os.path.join(self.outer, "bundle")
        self.net = Net()
        self.clock = Clock()

    def row(self, over: dict | None = None, drop: tuple[str, ...] = (), slug: str = SLUG) -> dict:
        r = {"schema": "x402-conformance.matrix-row/1", "slug": slug, "project": "Example Shop",
             "type": "merchant-paid-api", "repo": "https://github.com/example/example-shop", "site": None,
             "languages": ["TypeScript"], "chains": ["EVM"], "networks": ["eip155:84532"], "environments": ["testnet"],
             "testnet_endpoint": ENDPOINT, "version": "2.1.0", "contact": "@example",
             "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
             "source_issue": ISSUE, "evidence": None, "tier": None, "attestation": None,
             "program_start": None, "program_end": None}
        r.update(over or {})
        for k in drop:
            del r[k]
        os.makedirs(os.path.join(self.root, "matrix", "rows"), exist_ok=True)
        with open(os.path.join(self.root, "matrix", "rows", f"{slug}.json"), "w") as f:
            json.dump(r, f)
        return r

    def run_tool(self, slug: str = SLUG, out: str | None = None) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.run(slug, self.root, out or self.out, self.net, clock=self.clock, sleep=self.clock.sleep,
                       wall=lambda: WALL, log=io.StringIO())
        return rc, buf.getvalue()

    def listed(self) -> list[str]:
        return sorted(os.listdir(os.path.join(self.root, "evidence", "impl-matrix")))

    def assert_nothing_happened(self, before: list[str]) -> None:
        self.assertEqual(self.net.sent, [], "a request was sent")
        self.assertEqual(self.listed(), before, "evidence was written")
        self.assertFalse(os.path.exists(self.out), "a bundle was written")


class OptIn(Case):
    """XC-92-AC01: no row, unticked consent, another type or no testnet endpoint: refused before any request."""

    def refused(self, needle: str, slug: str = SLUG) -> None:
        before = self.listed()
        rc, out = self.run_tool(slug)
        self.assertEqual(rc, M.REFUSED, out)
        self.assertIn("refused, nothing was requested", out)
        self.assertIn(needle, out)
        self.assert_nothing_happened(before)

    def test_an_accepted_row_is_let_through_so_the_refusals_below_are_about_what_they_change(self) -> None:
        self.row()
        row, endpoint = M.opted_in(SLUG, self.root)
        self.assertEqual((row["slug"], endpoint), (SLUG, ENDPOINT))
        self.assertEqual(self.net.sent, [])

    def test_a_slug_with_no_row_is_refused(self) -> None:
        self.refused("no matrix/rows/example-shop.json")
        self.row()  # another project's row is not this slug's
        self.refused("no matrix/rows/other-shop.json", slug="other-shop")

    def test_a_slug_that_is_not_a_slug_never_becomes_a_path(self) -> None:
        self.row()
        for slug in ("../rows/example-shop", "example-shop.json", "Example-Shop", "", "a/b"):
            with self.subTest(slug=slug):
                self.refused("is not a row slug", slug=slug)

    def test_each_unticked_consent_is_refused(self) -> None:
        for name in M.CONSENTS:
            for value in (False, None, "true", 1):
                with self.subTest(consent=name, value=value):
                    consent = {c: True for c in M.CONSENTS}
                    consent[name] = value
                    self.row({"consent": consent})
                    self.refused(f"consent is not ticked ({name})")
        self.row({"consent": {}})
        self.refused("consent is not ticked (listing, data_license, testnet_only, badge)")
        self.row(drop=("consent",))
        self.refused("consent is not ticked (listing, data_license, testnet_only, badge)")

    def test_a_row_of_another_type_is_refused(self) -> None:
        for t in ("sdk", "facilitator-self-hosted", "facilitator-hosted", "client-wallet", "mcp-tool"):
            with self.subTest(type=t):
                self.row({"type": t})
                self.refused(f"is of type '{t}', not merchant-paid-api")

    def test_a_row_with_no_testnet_endpoint_is_refused(self) -> None:
        for value in (None, "", "   "):
            with self.subTest(endpoint=value):
                self.row({"testnet_endpoint": value})
                self.refused("the row has no testnet endpoint")
        self.row(drop=("testnet_endpoint",))
        self.refused("the row has no testnet endpoint")
        self.row({"environments": ["mainnet-only", "testnet"]})
        self.refused("the row offers no testnet or devnet environment")

    def test_an_endpoint_that_is_not_a_public_https_url_is_refused(self) -> None:
        for url, why in (
                ("http://sandbox.shop.example/api/paid", "not a plain https URL"),
                ("https://user:pw@sandbox.shop.example/api/paid", "not a plain https URL"),
                ("https://sandbox.shop.example/api/paid#x", "not a plain https URL"),
                ("https://127.0.0.1/api/paid", "not a public host"),
                ("https://localhost/api/paid", "not a public host"),
                ("https://10.0.0.8/api/paid", "not a public host"),
                ("https://169.254.169.254/latest/meta-data", "not a public host"),
                ("https://db.internal/api/paid", "not a public host"),
                ("https://sandbox.shop.example:8443/api/paid", "not on the https port"),
                ("https://sandbox.shop.example/facilitator/verify", "a /verify, /settle or /supported path"),
                ("https://sandbox.shop.example/SETTLE/", "a /verify, /settle or /supported path"),
                ("https://sandbox.shop.example/supported?x=1", "a /verify, /settle or /supported path"),
                ("https://sandbox.shop.example/robots.txt", "the robots.txt itself")):
            with self.subTest(url=url):
                self.row({"testnet_endpoint": url})
                self.refused(why)

    def test_a_row_without_the_issue_where_the_project_agreed_is_refused(self) -> None:
        for issue in (None, "", "https://example.com/issues/7", "https://github.com/example/example-shop"):
            with self.subTest(issue=issue):
                self.row({"source_issue": issue})
                self.refused("source_issue is not the github.com issue or pull request")

    def test_a_file_that_is_not_this_slugs_valid_row_is_refused(self) -> None:
        self.row({"slug": "another-shop"})
        self.refused("is not the row of example-shop")
        with open(os.path.join(self.root, "matrix", "rows", f"{SLUG}.json"), "w") as f:
            f.write("{not json")
        self.refused("is not JSON")
        self.row({"contact": "owner@shop.example"})
        self.refused("is not a valid row")

    def test_the_command_line_refuses_the_same_way_and_exits_1(self) -> None:
        p = subprocess.run([sys.executable, TOOL, "--run", "no-such-shop", "--root", self.root],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("refused, nothing was requested: no matrix/rows/no-such-shop.json", p.stdout)
        p = subprocess.run([sys.executable, TOOL, "--root", self.root], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_a_bundle_directory_inside_the_repository_or_already_there_is_refused(self) -> None:
        self.row()
        before = self.listed()
        for out in (os.path.join(self.root, "evidence", "impl-matrix", SLUG), os.path.join(self.root, "b"), self.outer):
            with self.subTest(out=out):
                rc, text = self.run_tool(out=out)
                self.assertEqual(rc, M.REFUSED, text)
                self.assertIn("--out must be a new directory outside the repository", text)
                self.assertEqual((self.net.sent, self.listed()), ([], before))


GOOD_LOG = {"min_interval_s": 5.0, "max_requests": 3, "sent": 2, "requests": [
    {"n": 1, "at": "2026-12-14T12:00:00Z", "method": "GET", "url": ROBOTS, "waited_s": 0.0, "status": 404,
     "headers": ["accept", "user-agent"], "elapsed_s": 0.0},
    {"n": 2, "at": "2026-12-14T12:00:05Z", "method": "GET", "url": ENDPOINT, "waited_s": 5.0, "status": 402,
     "headers": ["accept", "user-agent"], "elapsed_s": 5.0}]}


class Passive(Case):
    """XC-92-AC02: only GET (robots.txt and the endpoint), at most 3 per host, at least 5 s apart, no facilitator
    path, no payment header, and the checker rejects a log that breaks any of these."""

    def test_a_run_sends_two_gets_robots_first_then_the_endpoint_with_no_payment_header(self) -> None:
        self.row()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.OK, out)
        self.assertEqual([(m, u) for m, u, _ in self.net.sent], [("GET", ROBOTS), ("GET", ENDPOINT)])
        for _, url, names in self.net.sent:
            self.assertEqual(names, ["accept", "user-agent"], url)
        self.assertFalse(M.PAYMENT_HEADERS & {n for _, _, names in self.net.sent for n in names})

    def test_the_two_requests_are_five_seconds_apart_and_the_log_says_so(self) -> None:
        self.row()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.OK, out)
        self.assertEqual(self.clock.slept, [5.0])
        log = load(self.out, "run.json")["pacing"]
        self.assertEqual((log["min_interval_s"], log["max_requests"], log["sent"]), (5.0, 3, 2))
        self.assertEqual([(e["method"], e["url"], e["status"]) for e in log["requests"]],
                         [("GET", ROBOTS, 404), ("GET", ENDPOINT, 402)])
        self.assertEqual([e["elapsed_s"] for e in log["requests"]], [0.0, 5.0])
        self.assertEqual(log["requests"][1]["waited_s"], 5.0)
        self.assertEqual([e["headers"] for e in log["requests"]], [["accept", "user-agent"]] * 2)

    def test_the_log_of_a_run_passes_the_checker_and_so_does_its_saved_bundle(self) -> None:
        self.assertEqual(M.passive_problems(GOOD_LOG, ENDPOINT), [])
        self.row()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.OK, out)
        doc = load(self.out, "run.json")
        self.assertEqual(M.passive_problems(doc["pacing"], ENDPOINT), [])
        p = subprocess.run([sys.executable, TOOL, "--check", self.out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("passive: GET only, paced, no payment header, no facilitator path", p.stdout)
        doc["pacing"]["requests"][1]["method"] = "POST"
        with open(os.path.join(self.out, "run.json"), "w") as f:
            json.dump(doc, f)
        p = subprocess.run([sys.executable, TOOL, "--check", self.out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("request 2: POST, and a passive run sends only GET", p.stdout)

    def test_the_checker_rejects_each_broken_log_for_its_own_reason(self) -> None:
        def third(url: str = ENDPOINT + "?again", t: float = 10.0) -> dict:
            return {**GOOD_LOG["requests"][1], "n": 3, "url": url, "elapsed_s": t}

        def edit(i: int, **kv: object) -> dict:
            log = copy.deepcopy(GOOD_LOG)
            log["requests"][i].update(kv)
            return log

        def less(i: int, key: str) -> dict:
            log = copy.deepcopy(GOOD_LOG)
            del log["requests"][i][key]
            return log
        four = copy.deepcopy(GOOD_LOG)
        four["requests"] += [third(t=10.0), third(ENDPOINT + "?more", 15.0)]
        four["sent"] = 4
        twice = copy.deepcopy(GOOD_LOG)
        twice["requests"].append(third(ENDPOINT, 10.0))
        twice["sent"] = 3
        swapped = copy.deepcopy(GOOD_LOG)
        swapped["requests"].reverse()
        swapped["requests"][0]["elapsed_s"], swapped["requests"][1]["elapsed_s"] = 0.0, 5.0
        cases = [
            ("a POST", edit(1, method="POST"), "request 2: POST, and a passive run sends only GET"),
            ("a HEAD", edit(1, method="HEAD"), "request 2: HEAD, and a passive run sends only GET"),
            ("four requests to one host", four, "more than 3 requests to one host"),
            ("4.999 s apart", edit(1, elapsed_s=4.999), "request 2: 4.999 s after the one before to the same host, under 5 s"),
            ("no gap at all", edit(1, elapsed_s=0.0), "request 2: 0.000 s after the one before to the same host, under 5 s"),
            ("/verify", edit(1, url="https://sandbox.shop.example/verify"), "request 2: a /verify, /settle or /supported path"),
            ("/settle", edit(1, url="https://sandbox.shop.example/x/settle/"),
             "request 2: a /verify, /settle or /supported path"),
            ("/supported", edit(1, url="https://sandbox.shop.example/Supported?a=1"),
             "request 2: a /verify, /settle or /supported path"),
            ("PAYMENT-SIGNATURE", edit(1, headers=["accept", "PAYMENT-SIGNATURE"]), "request 2: a payment header"),
            ("X-PAYMENT", edit(1, headers=["x-payment"]), "request 2: a payment header"),
            ("no header names", less(1, "headers"), "request 2: no header names recorded"),
            ("no time", less(1, "elapsed_s"), "request 2: no time recorded"),
            ("a time that is not a number", edit(1, elapsed_s="5.0"), "request 2: no time recorded"),
            ("no method", less(0, "method"), "request 1: no method or URL recorded"),
            ("another URL", edit(1, url="https://sandbox.shop.example/other"),
             "request 2: neither the row's endpoint nor its robots.txt"),
            ("another host", edit(1, url="https://elsewhere.example/api/paid"),
             "request 2: neither the row's endpoint nor its robots.txt"),
            ("the endpoint before robots.txt", swapped, "request 1: robots.txt is read first"),
            ("the endpoint asked twice", twice, "request 3: the same URL asked twice"),
            ("a count that does not match", {**copy.deepcopy(GOOD_LOG), "sent": 1},
             "the log says 1 sent and lists 2 request(s)"),
            ("no request", {**copy.deepcopy(GOOD_LOG), "sent": 0, "requests": []}, "the pacing log records no request"),
            ("not a log", None, "the pacing log records no request"),
        ]
        self.assertEqual(M.passive_problems(GOOD_LOG, ENDPOINT), [])
        for name, log, want in cases:
            with self.subTest(case=name):
                self.assertIn(want, M.passive_problems(log, ENDPOINT))

    def test_a_request_that_is_not_passive_is_refused_before_it_is_sent(self) -> None:
        def req(url: str = ENDPOINT, method: str = "GET", data: bytes | None = None,
                headers: dict | None = None) -> urllib.request.Request:
            return urllib.request.Request(url, data=data, method=method, headers=headers or {})
        for name, r, want in (
                ("POST", req(method="POST", data=b"{}"), "a passive run sends GET with no body"),
                ("HEAD", req(method="HEAD"), "a passive run sends GET with no body"),
                ("GET with a body", req(data=b"x"), "a passive run sends GET with no body"),
                ("PAYMENT-SIGNATURE", req(headers={"PAYMENT-SIGNATURE": "x"}), "never sends a payment header"),
                ("X-PAYMENT", req(headers={"x-payment": "x"}), "never sends a payment header"),
                ("/verify", req("https://sandbox.shop.example/verify"), "never asks a /verify, /settle or /supported path"),
                ("/settle", req("https://sandbox.shop.example/settle"), "never asks a /verify, /settle or /supported path"),
                ("/supported", req("https://sandbox.shop.example/supported"),
                 "never asks a /verify, /settle or /supported path"),
                ("another path", req("https://sandbox.shop.example/.well-known/x402"),
                 "asks only the row's endpoint and its robots.txt"),
                ("another host", req("https://facilitator.example/api/paid"),
                 "asks only the row's endpoint and its robots.txt")):
            with self.subTest(case=name):
                net = Net()
                via = M.Passive(ENDPOINT, net, clock=self.clock, sleep=self.clock.sleep, log=io.StringIO())
                with self.assertRaises(M.Refused) as e:
                    via(r)
                self.assertIn(want, str(e.exception))
                self.assertIn("was not sent", str(e.exception))
                self.assertEqual((net.sent, via.refused, via.log()["sent"]), ([], [str(e.exception)], 0))
        via = M.Passive(ENDPOINT, self.net, clock=self.clock, sleep=self.clock.sleep, log=io.StringIO())
        with self.assertRaises(urllib.error.HTTPError):  # the control: the endpoint itself goes out
            via(req())
        self.assertEqual((self.net.urls(), via.refused), ([ENDPOINT], []))

    def test_a_fourth_request_is_never_sent(self) -> None:
        via = M.Passive(ENDPOINT, self.net, clock=self.clock, sleep=self.clock.sleep, log=io.StringIO())
        for url in (ROBOTS, ENDPOINT, ENDPOINT):
            with self.assertRaises(urllib.error.HTTPError):
                via(urllib.request.Request(url))
        with self.assertRaises(P.RequestBudgetExceeded):
            via(urllib.request.Request(ENDPOINT))
        self.assertEqual(len(self.net.sent), 3)
        self.assertEqual(self.clock.slept, [5.0, 5.0])

    def test_a_run_that_was_not_paced_is_not_listed(self) -> None:
        # A clock whose sleep does not move it: the requests leave with no gap. The opener's own checks cannot see
        # that; the checker on the finished log does, and nothing is written.
        self.row()
        self.clock = Clock(honest=False)
        before = self.listed()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.REFUSED, out)
        self.assertIn("request 2: 0.000 s after the one before to the same host, under 5 s", out)
        self.assertIn("the run was not passive: nothing written", out)
        self.assertEqual(self.listed(), before)
        self.assertFalse(os.path.exists(self.out))
        self.assertIsNone(load(self.root, "matrix", "rows", f"{SLUG}.json")["evidence"])

    def test_a_redirect_is_the_answer_and_nothing_follows_it(self) -> None:
        # The real opener, against a server on loopback: /paid answers 302 to /settle on the same server.
        seen: list[str] = []

        class Redirects(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                seen.append(self.path)
                self.send_response(302)
                self.send_header("Location", "/settle")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a: object) -> None:
                return None
        srv = http.server.HTTPServer(("127.0.0.1", 0), Redirects)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_address[1]}/paid"
        via = M.Passive(url, log=io.StringIO())
        with self.assertRaises(urllib.error.HTTPError) as e:
            via(urllib.request.Request(url, headers={"user-agent": H.user_agent()}))
        self.assertEqual((e.exception.code, seen), (302, ["/paid"]))
        entry = via.log()["requests"][0]
        self.assertEqual((entry["status"], entry["location"]), (302, "/settle"))
        # and in a run: the 302 is graded as the answer (not a 402), so nothing is listed, and nothing went to Location
        self.row()
        self.net = Net(status=302, location="https://elsewhere.example/settle")
        rc, out = self.run_tool()
        self.assertEqual(rc, M.NOT_LISTED, out)
        self.assertEqual(self.net.urls(), [ROBOTS, ENDPOINT])


class Refusals(Case):
    """XC-92-AC03: robots.txt that disallows the path stops the run with 'not run: robots'; a mainnet-only accepted
    row is live-not-run and nothing is fetched."""

    def not_run(self, want: str) -> str:
        before = self.listed()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.NOT_RUN, out)
        self.assertIn(want, out)
        self.assertEqual(self.listed(), before)
        self.assertFalse(os.path.exists(self.out))
        row = load(self.root, "matrix", "rows", f"{SLUG}.json")
        self.assertEqual((row["evidence"], row["tier"]), (None, None))
        return out

    def test_robots_txt_that_disallows_the_path_stops_the_run_before_the_endpoint_is_asked(self) -> None:
        self.row()
        for text in ("User-agent: *\nDisallow: /api/\n", "User-agent: *\nDisallow: /\n",
                     "User-agent: x402-conformance\nDisallow: /api/paid\n\nUser-agent: *\nAllow: /\n"):
            with self.subTest(robots=text):
                self.net = Net(robots=(200, text))
                out = self.not_run("merchant_rows: example-shop: not run: robots (robots.txt disallows the path)")
                self.assertEqual([(m, u) for m, u, _ in self.net.sent], [("GET", ROBOTS)])
                self.assertNotIn("listed", out)

    def test_a_mainnet_only_accepted_row_is_live_not_run_and_nothing_is_fetched(self) -> None:
        for endpoint in (None, ENDPOINT):
            with self.subTest(endpoint=endpoint):
                self.row({"environments": ["mainnet-only"], "networks": ["eip155:8453"], "testnet_endpoint": endpoint})
                out = self.not_run("merchant_rows: example-shop: mainnet only, not run")
                self.assertEqual(self.net.sent, [])
                self.assertEqual(out.count("\n"), 1)

    def test_robots_txt_that_cannot_be_read_stops_the_run_too(self) -> None:
        self.row()
        for code, why in ((500, "robots.txt answered HTTP 500"), (503, "robots.txt answered HTTP 503"),
                          (403, "robots.txt answered HTTP 403"), (401, "robots.txt answered HTTP 401"),
                          (429, "robots.txt answered HTTP 429"), (301, "robots.txt answered HTTP 301"),
                          (0, "robots.txt was not read (URLError: no route to host)")):
            with self.subTest(code=code):
                self.net = Net(robots=(code, ""))
                self.not_run(f"not run: robots ({why}")
                self.assertEqual(self.net.urls(), [ROBOTS])

    def test_no_robots_txt_or_one_that_allows_the_path_lets_the_run_go_on(self) -> None:
        self.row()
        for n, robots in enumerate(((404, ""), (410, ""), (200, ""), (200, "User-agent: *\nDisallow: /admin\n"),
                                    (200, "User-agent: *\nDisallow:\n"))):
            with self.subTest(robots=robots):
                self.net, self.clock, self.out = Net(robots=robots), Clock(), os.path.join(self.outer, f"b{n}")
                rc, out = self.run_tool()
                self.assertEqual(rc, M.OK, out)
                self.assertEqual(self.net.urls(), [ROBOTS, ENDPOINT])

    def test_robots_rules_are_read_as_rfc_9309_reads_them(self) -> None:
        star = "User-agent: *\n"
        for text, url, want in (
                ("", ENDPOINT, True),
                (star + "Disallow: /api/", ENDPOINT, False),
                (star + "Disallow: /api/paid", ENDPOINT + "?item=3", False),
                (star + "Disallow: /private", ENDPOINT, True),
                (star + "Disallow:", ENDPOINT, True),
                (star + "Allow: /\nDisallow: /api/paid", ENDPOINT, False),          # the longest match decides
                (star + "Disallow: /\nAllow: /api/paid", ENDPOINT, True),
                (star + "Disallow: /api/paid\nAllow: /api/paid", ENDPOINT, True),   # Allow wins a tie
                (star + "Disallow: /*/paid$", ENDPOINT, False),                     # * and $
                (star + "Disallow: /api/paid$", ENDPOINT + "?item=3", True),
                (star + "Disallow: /*?", ENDPOINT + "?item=3", False),
                (star + "Disallow: /api/%70aid", ENDPOINT, False),                  # one spelling for an escape
                (star + "Disallow: /API/", ENDPOINT, True),                         # paths are case-sensitive
                ("user-agent: *\r\nDISALLOW: /api/   # the paid routes\r\n", ENDPOINT, False),
                ("User-agent: x402-conformance\nDisallow: /\n\nUser-agent: *\nAllow: /", ENDPOINT, False),
                ("User-agent: *\nDisallow: /\n\nUser-agent: x402-conformance\nAllow: /", ENDPOINT, True),
                ("User-agent: X402-Conformance/1.7\nDisallow: /api", ENDPOINT, False),
                ("User-agent: x402\nDisallow: /api", ENDPOINT, False),
                ("User-agent: otherbot\nUser-agent: x402-conformance\nDisallow: /api", ENDPOINT, False),
                ("User-agent: x402-conformance\nDisallow: /a\n\nUser-agent: x402-conformance\nDisallow: /api/p", ENDPOINT,
                 False),                                                            # groups for one token are combined
                ("User-agent: otherbot\nDisallow: /\n\nUser-agent: *\nDisallow: /admin", ENDPOINT, True),
                ("User-agent: c\nAllow: /\n\nUser-agent: *\nDisallow: /", ENDPOINT, False),  # 'c' does not name this tool
                ("User-agent: x\nAllow: /\n\nUser-agent: *\nDisallow: /", ENDPOINT, False),  # nor does 'x'
                ("User-agent: conformance\nAllow: /\n\nUser-agent: *\nDisallow: /", ENDPOINT, False),
                ("Disallow: /\n", ENDPOINT, True),                                  # a rule before any user-agent line
                ("Sitemap: https://sandbox.shop.example/s.xml\n" + star + "Crawl-delay: 9\nDisallow: /api", ENDPOINT, False),
        ):
            with self.subTest(robots=text, url=url):
                self.assertIs(M.rfc9309_allows(text, url), want)

    def test_either_reading_of_robots_txt_stops_the_run(self) -> None:
        # RFC 9309 allows this path (the longer Allow wins); a first-match reader meets Disallow: / first. The tool
        # stops when either reading says no.
        text = "User-agent: *\nDisallow: /\nAllow: /api/paid\n"
        self.assertTrue(M.rfc9309_allows(text, ENDPOINT))
        self.assertFalse(M.first_match_allows(text, ENDPOINT))
        self.assertFalse(M.robots_allows(text, ENDPOINT))
        # and the other way round: a first-match reader stops at Allow: /, RFC 9309 takes the longer Disallow
        text = "User-agent: *\nAllow: /\nDisallow: /api/paid\n"
        self.assertFalse(M.rfc9309_allows(text, ENDPOINT))
        self.assertTrue(M.first_match_allows(text, ENDPOINT))
        self.assertFalse(M.robots_allows(text, ENDPOINT))
        # in a run: the first of the two texts stops it with only robots.txt asked
        self.row()
        self.net = Net(robots=(200, "User-agent: *\nDisallow: /\nAllow: /api/paid\n"))
        self.not_run("not run: robots (robots.txt disallows the path)")
        self.assertEqual(self.net.urls(), [ROBOTS])
        self.assertTrue(M.robots_allows("User-agent: *\nDisallow: /admin\n", ENDPOINT))
        self.assertTrue(M.robots_allows("", ENDPOINT))

    def test_a_robots_txt_longer_than_500_kib_stops_the_run_because_not_all_of_it_was_read(self) -> None:
        self.row()
        head, limit = "User-agent: *\nAllow: /\n", 500 * 1024
        self.assertEqual(M.ROBOTS_MAX, limit)
        at_the_limit = head + "#" * (limit - len(head))
        for text, allowed, why in ((at_the_limit, True, "robots.txt allows the path"),
                                   (at_the_limit + "#", False, "robots.txt is longer than 500 KiB"),
                                   (at_the_limit + "\nDisallow: /api/\n", False, "robots.txt is longer than 500 KiB"),
                                   ("User-agent: *\nDisallow: /api/\n" + "#" * limit, False, "longer than 500 KiB")):
            with self.subTest(size=len(text), allowed=allowed):
                self.net = Net(robots=(200, text))
                got = M.read_robots(ENDPOINT, self.net)
                self.assertEqual((got["allowed"], got["http"]), (allowed, 200), got)
                self.assertIn(why, got["reason"])
                self.assertEqual(self.net.reads, [limit + 1])   # one read, and never the whole of a longer file
        self.net = Net(robots=(200, at_the_limit + "#"))
        self.not_run("not run: robots (robots.txt is longer than 500 KiB, so not all of its rules were read")
        self.assertEqual(self.net.urls(), [ROBOTS])


class ToRow(Case):
    """XC-92-AC04: the bundle becomes the row's committed evidence through tools/row_from_evidence.py, graded on
    testnet or devnet ids only."""

    def test_a_passing_run_becomes_the_rows_evidence_and_the_matrix_checks(self) -> None:
        self.row()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.OK, out)
        self.assertIn("row_from_evidence: evidence/impl-matrix/example-shop written", out)
        dest = os.path.join(self.root, "evidence", "impl-matrix", SLUG)
        self.assertEqual(sorted(os.listdir(dest)), ["README.md", "SHA256SUMS", "run.json"])
        self.assertIn(f"Listed with the project's consent: {ISSUE}", text_of(dest, "README.md"))
        self.assertEqual(text_of(dest, "run.json"), text_of(self.out, "run.json"))
        doc = load(dest, "run.json")
        self.assertEqual((doc["mode"], doc["row"], doc["target"], doc["run_at"]),
                         ("resource-GET-only", SLUG, ENDPOINT, "2026-12-14T12:00:00Z"))
        self.assertEqual(doc["offers"], [{"scheme": "exact", "network": "eip155:84532"}])
        self.assertEqual(doc["robots"], {"url": ROBOTS, "agent": "x402-conformance", "allowed": True, "http": 404,
                                         "reason": "no robots.txt"})
        ids = [c["check"].split(" ")[0] for c in doc["results"][0]["checks"]]
        # P15 (XC-353) is graded here: the offer names Base Sepolia's USDC, a token of the table
        self.assertEqual(sorted(ids), ["P1", "P11", "P12", "P15", "P2", "P3", "P4", "P5", "P6", "P7"])
        self.assertTrue(all(c["pass"] is True for c in doc["results"][0]["checks"]))
        row = load(self.root, "matrix", "rows", f"{SLUG}.json")
        self.assertEqual((row["evidence"], row["tier"], row["version"]),
                         ("evidence/impl-matrix/example-shop", "external-verified", "2.1.0"))
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--check", "--root", self.root],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        md = text_of(self.root, "docs", "MATRIX.md")
        self.assertIn("Example Shop", md)
        self.assertIn("| merchant-paid-api | External-verified | testnet | 2.1.0 (as the project gives it) |", md)
        self.assertIn("| 7/7 |", md)

    def test_the_grading_is_the_one_x402conf_resource_does(self) -> None:
        self.row()
        rc, out = self.run_tool()
        self.assertEqual(rc, M.OK, out)
        mine = load(self.out, "run.json")["results"]
        theirs = H.run_resource(ENDPOINT, opener=Net())
        # XC-407: the block for a buyer's program restates the results of a run for whoever reads its report. It grades
        # nothing, and this tool writes evidence for a row, so it has none; everything else is compared.
        self.assertNotIn("buyer_facts", mine[0])
        self.assertIn("buyer_facts", theirs)
        theirs.pop("buyer_facts")
        self.assertEqual([{**r, "ms": 0} for r in mine], [{**theirs, "ms": 0}])

    def test_a_run_that_does_not_pass_changes_nothing_and_says_one_neutral_line(self) -> None:
        self.row()
        before = self.listed()
        md = text_of(self.root, "docs", "MATRIX.md")
        self.net = Net(pr=challenge({k: v for k, v in EVM.items() if k != "payTo"}))
        rc, out = self.run_tool()
        self.assertEqual(rc, M.NOT_LISTED, out)
        self.assertEqual(out, f"merchant_rows: example-shop: no change to the row; the full results are in {self.out}, "
                              "for the project, privately\n")
        self.assertEqual(self.listed(), before)
        self.assertEqual(text_of(self.root, "docs", "MATRIX.md"), md)
        row = load(self.root, "matrix", "rows", f"{SLUG}.json")
        self.assertEqual((row["evidence"], row["tier"]), (None, None))
        checks = load(self.out, "run.json")["results"][0]["checks"]
        self.assertEqual([c["check"].split(" ")[0] for c in checks if c["pass"] is not True], ["P4"])
        # the same for an endpoint that does not answer 402 at all
        self.net, self.clock, self.out = Net(status=204), Clock(), os.path.join(self.outer, "b2")
        rc, out = self.run_tool()
        self.assertEqual((rc, self.listed()), (M.NOT_LISTED, before), out)

    def test_an_answer_that_offers_a_network_outside_the_testnet_list_is_not_graded(self) -> None:
        self.row()
        before = self.listed()
        for net in ("eip155:8453", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "eip155:1", "eip155:99999999", "base"):
            with self.subTest(network=net):
                self.net, self.clock = Net(pr=challenge(EVM, {**EVM, "network": net})), Clock()
                rc, out = self.run_tool()
                self.assertEqual(rc, M.NOT_RUN, out)
                self.assertEqual(out, "merchant_rows: example-shop: not run: the endpoint offers a network that is not a "
                                      "testnet or devnet id\n")
                self.assertEqual(self.listed(), before)
                self.assertFalse(os.path.exists(self.out))
        self.assertEqual(M.outside_testnet([{"scheme": "exact", "network": n} for n in
                                            ("eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "base-sepolia",
                                             "solana-devnet")]), [])

    def test_row_from_evidence_is_the_only_way_in_and_it_still_refuses_a_mainnet_id(self) -> None:
        # The second line: a bundle that names a mainnet network is refused by row_from_evidence itself, whatever
        # this tool decided, because the offers are recorded under the key it reads.
        row = self.row()
        doc = M.passive_run(SLUG, ENDPOINT, Net(), clock=self.clock, sleep=self.clock.sleep, wall=lambda: WALL,
                            log=io.StringIO())
        doc["offers"].append({"scheme": "exact", "network": "eip155:8453"})
        M.write_bundle(self.out, doc, row)
        before = self.listed()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.to_row(self.out, row, self.root)
        self.assertEqual(rc, M.REFUSED, buf.getvalue())
        self.assertIn("the run was graded on a mainnet network (eip155:8453)", buf.getvalue())
        self.assertEqual(self.listed(), before)


if __name__ == "__main__":
    unittest.main()
