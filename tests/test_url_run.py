"""XC-212: tools/url_run.py, a project's own CI checking its own deployed paid URL with unpaid requests only.

The site is a stand-in opener with urllib's signature that records every request it is handed (method, URL, every
header, the body) and answers from a table; the resolver is injected. Nothing here touches the network.
"""
from __future__ import annotations

import base64
import email.message
import io
import json
import os
import sys
import unittest
import urllib.error
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))

import url_run  # noqa: E402
from x402conf.pacing import Pacer  # noqa: E402

URL = "https://api.example.com/v1/paid"
WK = "https://api.example.com/.well-known/x402"
REPO = "Acme/paid-api"
PUBLIC = ["93.184.215.14"]


def pr_header(network: str = "eip155:8453") -> str:
    pr = {"x402Version": 2, "resource": {"url": URL},
          "accepts": [{"scheme": "exact", "network": network, "amount": "10000",
                       "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                       "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "maxTimeoutSeconds": 60,
                       "extra": {"name": "USD Coin", "version": "2"}}]}
    return base64.b64encode(json.dumps(pr).encode()).decode()


def manifest(repository: str = "github.com/acme/paid-api", post_body: Any = None) -> bytes:
    entry: dict[str, Any] = {"url": URL}
    if post_body is not None:
        entry["post_body"] = post_body
    return json.dumps({"x402Version": 2, "repository": repository, "resources": [entry]}).encode()


class Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = email.message.Message()
        for k, v in headers.items():
            self.headers[k] = v
        self._body = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._body.read(n)

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *a: object) -> None:
        pass


class Site:
    """Answers (method, url) from a table; records every request handed to it, whatever it is."""

    def __init__(self, table: dict[tuple[str, str], tuple[int, dict[str, str], bytes]]) -> None:
        self.table = table
        self.seen: list[dict[str, Any]] = []

    def __call__(self, req: Any, *a: Any, **kw: Any) -> Response:
        self.seen.append({"method": req.get_method(), "url": req.full_url,
                          "headers": {k.lower(): v for k, v in req.header_items()}, "data": req.data})
        status, headers, body = self.table.get((req.get_method(), req.full_url), (404, {}, b"not found"))
        if status >= 300:
            hdrs = email.message.Message()
            for k, v in headers.items():
                hdrs[k] = v
            raise urllib.error.HTTPError(req.full_url, status, "x", hdrs, io.BytesIO(body))
        return Response(status, headers, body)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def paywall(get_status: int = 402, post_status: int = 402, wk: bytes | None = None,
            extra: dict | None = None) -> Site:
    t: dict[tuple[str, str], tuple[int, dict[str, str], bytes]] = {
        ("GET", WK): (200, {"content-type": "application/json"}, manifest() if wk is None else wk),
        ("GET", URL): (get_status, {"payment-required": pr_header()} if get_status == 402 else {}, b"{}"),
        ("HEAD", URL): (402, {"payment-required": pr_header()}, b""),
        ("POST", URL): (post_status, {"payment-required": pr_header()} if post_status == 402 else {}, b"{}"),
    }
    t.update(extra or {})
    return Site(t)


def run(site: Site, consent: set[str] | None = None, url: str = URL, repo: str = REPO,
        resolve: Any = None, clock: Clock | None = None) -> dict[str, Any]:
    c = clock or Clock()
    pacer = Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0)
    return url_run.run(url, consent=consent or set(), repository=repo, opener=site,
                       resolve=resolve or (lambda host: PUBLIC), pacer=pacer)


class Refusals(unittest.TestCase):
    """XC-212-AC01: refused before any request, with one line."""

    def refused(self, url: str, resolve: Any = None) -> str:
        site = paywall()
        r = run(site, url=url, resolve=resolve)
        self.assertEqual(site.seen, [], url)
        self.assertEqual(r["refused"].count("\n"), 0)
        self.assertFalse(r["eligible"])
        return str(r["refused"])

    def test_http(self) -> None:
        self.assertIn("https", self.refused("http://api.example.com/v1/paid"))

    def test_ip_literals(self) -> None:
        for u in ("https://93.184.215.14/paid", "https://[2606:2800:220:1::]/paid", "https://127.0.0.1/paid",
                  "https://[::1]/paid"):
            self.assertIn("IP", self.refused(u))

    def test_local_names(self) -> None:
        for host in ("localhost", "LOCALHOST.", "api.localhost", "printer.local", "db.internal", "x.test", "x.test."):
            self.refused(f"https://{host}/paid")

    def test_names_resolving_inward(self) -> None:
        for addr in ("10.0.0.5", "172.16.1.1", "192.168.1.1", "127.0.0.1", "169.254.169.254", "0.0.0.0", "::1",
                     "fe80::1", "fc00::1", "100.64.0.1", "240.0.0.1"):
            why = self.refused(URL, resolve=lambda h, a=addr: [a])
            self.assertIn(addr, why)

    def test_one_inward_address_among_public_ones(self) -> None:
        self.refused(URL, resolve=lambda h: ["93.184.215.14", "10.0.0.5"])

    def test_unresolvable(self) -> None:
        def fail(h: str) -> list[str]:
            raise OSError("no such host")
        self.refused(URL, resolve=fail)

    def test_no_repository(self) -> None:
        site = paywall()
        r = run(site, repo="")
        self.assertEqual(site.seen, [])
        self.assertIn("GITHUB_REPOSITORY", r["refused"])

    def test_public_https_name_is_not_refused(self) -> None:
        self.assertIsNone(url_run.refusal(URL, lambda h: PUBLIC))

    def test_default_resolver_refuses_localhost_name(self) -> None:
        # the real resolver, not a stand-in: a name that resolves to loopback is refused
        self.assertIsNotNone(url_run.refusal("https://localhost./paid"))
        self.assertIsNotNone(url_run.refusal("https://localtest.me.invalid/paid"))


class Rebinding(unittest.TestCase):
    """XC-212-AC01 at connect time: the address checked is the address connected to. A name that
    answers a public address to the refusal and an inward one to the request never reaches the inward one."""

    def setUp(self) -> None:
        import socket
        self.connects: list[tuple[str, int]] = []
        real = socket.create_connection

        def spy(addr: tuple[str, int], *a: Any, **kw: Any) -> Any:
            self.connects.append((str(addr[0]), int(addr[1])))
            raise OSError("no network in tests")

        socket.create_connection = spy  # type: ignore[assignment]
        self.addCleanup(setattr, socket, "create_connection", real)

    def test_flipping_resolver_never_connects_inward(self) -> None:
        answers = iter([["93.184.215.14"], ["127.0.0.1"], ["169.254.169.254"], ["127.0.0.1"]])
        c = Clock()
        r = url_run.run(URL, consent=set(), repository=REPO, resolve=lambda h: next(answers),
                        pacer=Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
        self.assertEqual(self.connects, [])
        self.assertFalse(r["eligible"])
        self.assertIn("not a public address", r["stopped"])

    def test_connects_to_the_checked_address_by_ip(self) -> None:
        c = Clock()
        r = url_run.run(URL, consent=set(), repository=REPO, resolve=lambda h: ["93.184.215.14"],
                        pacer=Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
        self.assertEqual(self.connects, [("93.184.215.14", 443)])   # the IP, never the name resolved again
        self.assertFalse(r["eligible"])
        self.assertIn("no answer", r["stopped"])

    def test_ipv4_is_tried_before_ipv6_when_both_answers_exist(self) -> None:
        c = Clock()
        r = url_run.run(URL, consent=set(), repository=REPO,
                        resolve=lambda h: ["2a09:8280:1::227:e2ac:0", "66.241.125.73"],
                        pacer=Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
        self.assertEqual(self.connects, [("66.241.125.73", 443), ("2a09:8280:1::227:e2ac:0", 443)])
        self.assertFalse(r["eligible"])
        self.assertIn("no answer", r["stopped"])
        self.assertNotEqual(r["ownership"].get("result"), "ownership not proven")

    def test_connect_failure_is_recorded_in_the_run(self) -> None:
        c = Clock()
        r = url_run.run(URL, consent=set(), repository=REPO,
                        resolve=lambda h: ["2a09:8280:1::227:e2ac:0", "66.241.125.73"],
                        pacer=Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
        self.assertTrue(str(r["ownership"].get("result", "")).startswith("no answer: "))
        self.assertTrue(str(r["stopped"]).startswith("no answer: "))


class Ownership(unittest.TestCase):
    """XC-212-AC02: the first request is the origin's /.well-known/x402; no matching 'repository' -> exactly one."""

    def test_no_manifest(self) -> None:
        site = paywall(extra={("GET", WK): (404, {}, b"")})
        r = run(site)
        self.assertEqual([(s["method"], s["url"]) for s in site.seen], [("GET", WK)])
        self.assertFalse(r["ownership"]["proven"])
        self.assertFalse(r["eligible"])

    def test_other_repository(self) -> None:
        for repo_field in ("github.com/acme/other", "github.com/acme/paid-api-fork", "https://github.com/acme/paid-api",
                           "", None):
            site = paywall(wk=json.dumps({"repository": repo_field}).encode())
            r = run(site)
            self.assertEqual(len(site.seen), 1, repo_field)
            self.assertEqual(r["ownership"]["result"], "ownership not proven")
            self.assertFalse(r["eligible"])

    def test_not_json(self) -> None:
        site = paywall(wk=b"<html>")
        self.assertFalse(run(site)["eligible"])
        self.assertEqual(len(site.seen), 1)

    def test_redirected_manifest_is_not_followed(self) -> None:
        site = paywall(extra={("GET", WK): (302, {"location": "https://evil.example/x402"}, b"")})
        r = run(site)
        self.assertEqual(len(site.seen), 1)
        self.assertFalse(r["ownership"]["proven"])

    def test_matching_repository_case_insensitive(self) -> None:
        site = paywall(wk=manifest("GitHub.com/ACME/Paid-API"))
        r = run(site)
        self.assertTrue(r["ownership"]["proven"])
        self.assertEqual(site.seen[0]["url"], WK)
        self.assertEqual(site.seen[1]["url"], URL)
        self.assertTrue(r["eligible"])


PAYMENTISH = ("payment-signature", "x-payment", "payment", "authorization", "signature")


class NoPayment(unittest.TestCase):
    """XC-212-AC03."""

    def assert_clean(self, site: Site) -> None:
        for s in site.seen:
            bad = [h for h in s["headers"] if any(p in h for p in PAYMENTISH)]
            self.assertEqual(bad, [], s)
            self.assertTrue(s["url"].startswith("https://api.example.com/"), s["url"])

    def test_default_consent_sends_only_gets(self) -> None:
        site = paywall()
        r = run(site)
        self.assertEqual({s["method"] for s in site.seen}, {"GET"})
        self.assert_clean(site)
        self.assertEqual(r["results"]["R16a"]["status"], "not_run")

    def test_head_only_with_consent(self) -> None:
        site = paywall()
        r = run(site, {"unpaid_head"})
        self.assertEqual([s["method"] for s in site.seen].count("HEAD"), 1)
        self.assertTrue(r["results"]["R16a"]["pass"])
        self.assert_clean(site)

    def test_no_signature_header_ever(self) -> None:
        site = paywall()
        r = run(site, {"unpaid_head", "unpaid_post"})
        self.assert_clean(site)
        self.assertEqual(r["results"]["R24"]["status"], "not_run")

    def test_facilitator_in_offer_never_contacted(self) -> None:
        pr = json.loads(base64.b64decode(pr_header()))
        pr["accepts"][0]["extra"]["facilitator"] = "https://facilitator.example.org"
        hdr = base64.b64encode(json.dumps(pr).encode()).decode()
        site = paywall(extra={("GET", URL): (402, {"payment-required": hdr}, b"{}")})
        run(site, {"unpaid_head", "unpaid_post"})
        self.assertTrue(all("facilitator" not in s["url"] for s in site.seen))
        self.assert_clean(site)

    def test_3xx_recorded_not_followed(self) -> None:
        site = paywall(extra={("GET", URL): (307, {"location": "https://elsewhere.example/pay"}, b"")})
        r = run(site, {"unpaid_head"})
        self.assertEqual([s["url"] for s in site.seen], [WK, URL])
        got = [q for q in r["requests"] if q["url"] == URL][0]
        self.assertEqual((got["status"], got["location"]), (307, "https://elsewhere.example/pay"))

    def test_guard_refuses_a_payment_header(self) -> None:
        site = paywall()
        g = url_run.guarded(site, URL)
        import urllib.request
        for h in ("PAYMENT-SIGNATURE", "X-PAYMENT", "Authorization"):
            with self.assertRaises(url_run.Forbidden):
                g(urllib.request.Request(URL, headers={h: "x"}))
        with self.assertRaises(url_run.Forbidden):
            g(urllib.request.Request("https://other.example.com/v1/paid"))
        self.assertEqual(site.seen, [])

    def test_2xx_to_the_unpaid_get_stops_the_run(self) -> None:
        site = paywall(get_status=200)
        r = run(site, {"unpaid_head", "unpaid_post"})
        self.assertEqual([(s["method"], s["url"]) for s in site.seen], [("GET", WK), ("GET", URL)])
        self.assertIn("served without payment", r["stopped"])
        self.assertFalse(r["eligible"])


class Cap(unittest.TestCase):
    """XC-212-AC04."""

    def test_at_most_8_and_5_s_apart(self) -> None:
        c = Clock()
        stamps: list[float] = []
        r = run(_Timed(paywall(wk=manifest(post_body={"q": 1})), c, stamps), {"unpaid_head", "unpaid_post"}, clock=c)
        self.assertEqual(len(stamps), 4)          # manifest GET, route GET, HEAD, POST
        self.assertLessEqual(len(r["requests"]), 8)
        self.assertTrue(all(b - a >= 5 for a, b in zip(stamps, stamps[1:], strict=False)), stamps)
        self.assertEqual(r["pacing"]["max_requests"], 8)
        self.assertEqual(r["pacing"]["min_interval_s"], 5.0)

    def test_budget_is_8_whatever_the_caller_passes(self) -> None:
        with self.assertRaises(ValueError):
            url_run.run(URL, consent=set(), repository=REPO, opener=paywall(), resolve=lambda h: PUBLIC,
                        pacer=Pacer(5, 50, log=io.StringIO()))
        with self.assertRaises(ValueError):
            url_run.run(URL, consent=set(), repository=REPO, opener=paywall(), resolve=lambda h: PUBLIC,
                        pacer=Pacer(1, 8, log=io.StringIO()))

    def test_a_caller_may_only_lower_the_cap_and_raise_the_interval(self) -> None:
        # a sender's own limits can only tighten the run (XC-217-AC07 builds on this)
        for cap, gap in ((9, 5), (8, 4.9), (None, 5)):
            with self.assertRaises(ValueError, msg=(cap, gap)):
                url_run.run(URL, consent=set(), repository=REPO, opener=paywall(), resolve=lambda h: PUBLIC,
                            pacer=Pacer(gap, cap, log=io.StringIO()))
        for cap, gap in ((3, 5), (8, 10), (1, 60)):
            c = Clock()
            r = url_run.run(URL, consent=set(), repository=REPO, opener=paywall(), resolve=lambda h: PUBLIC,
                            pacer=Pacer(gap, cap, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
            self.assertLessEqual(len(r["requests"]), cap)
            self.assertEqual((r["pacing"]["max_requests"], r["pacing"]["min_interval_s"]), (cap, float(gap)))

    def test_r24_recorded_not_run(self) -> None:
        r = run(paywall(), {"unpaid_head", "unpaid_post"})
        self.assertEqual(r["results"]["R24"]["status"], "not_run")
        self.assertTrue(r["results"]["R24"]["reason"])

    def test_run_keeps_the_raw_checks_and_the_offer_for_the_listing(self) -> None:
        r = run(paywall(), {"unpaid_head"})
        ids = [c["check"].split()[0] for c in r["checks"]]
        self.assertTrue({"P1", "P2", "P3", "P4", "P5", "P7", "P10", "R16a"} <= set(ids), ids)
        self.assertTrue(all({"check", "pass", "severity"} <= set(c) for c in r["checks"]))
        self.assertEqual(r["offer"], {"extensions": [], "schemes": ["exact"], "permit2": False, "well_known": True,
                                      "transport": "http"})
        stopped = run(paywall(get_status=200))
        self.assertEqual([(c["check"].split()[0], c["pass"]) for c in stopped["checks"]], [("P1", False)])

    def test_run_records_mode_url_networks_and_every_request(self) -> None:
        r = run(paywall(), {"unpaid_head"})
        self.assertEqual(r["mode"], "url")
        self.assertEqual(r["url"], URL)
        self.assertEqual(r["networks"], ["eip155:8453"])
        self.assertEqual([(q["method"], q["url"], q["status"]) for q in r["requests"]],
                         [("GET", WK, 200), ("GET", URL, 402), ("HEAD", URL, 402)])
        self.assertTrue(all(q["at"] for q in r["requests"]))
        for cid in ("P1", "P2", "P3", "P4", "P5", "P7", "P10"):
            self.assertIn(cid, r["results"])


class _Timed:
    def __init__(self, site: Site, c: Clock, stamps: list[float]) -> None:
        self.site, self.c, self.stamps = site, c, stamps

    def __call__(self, req: Any, *a: Any, **kw: Any) -> Response:
        self.stamps.append(self.c.now())
        return self.site(req, *a, **kw)


class UnpaidPost(unittest.TestCase):
    """XC-212-AC10."""

    BODY = {"query": "weather", "city": "Zurich"}

    def posts(self, site: Site) -> list[dict[str, Any]]:
        return [s for s in site.seen if s["method"] == "POST"]

    def test_no_consent_no_post(self) -> None:
        site = paywall(wk=manifest(post_body=self.BODY))
        r = run(site, {"unpaid_head"})
        self.assertEqual(self.posts(site), [])
        self.assertEqual(r["post"]["status"], "not_run")

    def test_one_post_with_declared_body(self) -> None:
        site = paywall(get_status=405, wk=manifest(post_body=self.BODY))
        r = run(site, {"unpaid_post"})
        p = self.posts(site)
        self.assertEqual(len(p), 1)
        self.assertEqual(p[0]["url"], URL)
        self.assertEqual(p[0]["headers"]["content-type"], "application/json")
        self.assertEqual(json.loads(p[0]["data"]), self.BODY)
        self.assertEqual(site.seen.index(p[0]), 2)              # after the ownership GET and the route GET
        self.assertEqual(r["results"]["P1"]["detail"]["from"], "POST")   # graded from the POST's 402
        self.assertTrue(r["results"]["P1"]["pass"])
        self.assertLessEqual(len(site.seen), 8)

    def test_bad_post_body_sends_no_post(self) -> None:
        for body in (None, [1, 2], "text", 7, {"blob": "x" * 5000}):
            site = paywall(wk=manifest(post_body=body))
            r = run(site, {"unpaid_post"})
            self.assertEqual(self.posts(site), [], body)
            self.assertEqual(r["post"]["status"], "not_run", body)
            self.assertTrue(r["post"]["reason"])

    def test_no_post_before_ownership(self) -> None:
        site = paywall(wk=manifest("github.com/acme/other", post_body=self.BODY))
        run(site, {"unpaid_post"})
        self.assertEqual(self.posts(site), [])

    def test_body_of_another_url_entry_is_not_used(self) -> None:
        wk = json.dumps({"repository": "github.com/acme/paid-api",
                         "resources": [{"url": "https://api.example.com/v1/other", "post_body": self.BODY}]}).encode()
        site = paywall(wk=wk)
        r = run(site, {"unpaid_post"})
        self.assertEqual(self.posts(site), [])
        self.assertEqual(r["post"]["status"], "not_run")


if __name__ == "__main__":
    unittest.main()
