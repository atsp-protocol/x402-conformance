"""XC-171: the facilitator kind of a maintainer run (tools/maintainer_run.py, src/x402conf/unpaid_facilitator.py).

Every run goes to a recording double on loopback. The row names https://facilitator.example; the test transport
sends each request to the double instead, through the module's own HTTP transport (no redirect followed), and the
clock is injected, so the 5 s spacing is checked without waiting.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import maintainer_run as M  # noqa: E402
import matrix_rows as MR  # noqa: E402
import row_from_evidence as RE  # noqa: E402
from x402conf import pacing as PG  # noqa: E402
from x402conf import spec  # noqa: E402
from x402conf import tiers as T  # noqa: E402
from x402conf import unpaid_facilitator as U  # noqa: E402

OWNER_ENV = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr"}
FAC = "https://facilitator.example"
TID = "eip155:84532"
ISSUE = "https://github.com/example-org/demo-fac/issues/1"
SIGNER = "0x0000000000000000000000000000000000000001"
REF_SUPPORTED = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": TID}], "extensions": [],
                 "signers": {"eip155:*": [SIGNER]}}
SOLANA = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
FEE_PAYER = "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4"
# the same facilitator with one Solana kind beside it, so that S3 and S4 have something to look at (XC-171)
WITH_SOLANA = {"kinds": [*REF_SUPPORTED["kinds"], {"x402Version": 2, "scheme": "exact", "network": SOLANA,
                                                   "extra": {"feePayer": FEE_PAYER}}],
               "extensions": [], "signers": {"eip155:*": [SIGNER], "solana:*": [FEE_PAYER]}}
FORBIDDEN_HEADERS = ("payment-signature", "x-payment", "authorization", "cookie", "proxy-authorization", "x-api-key")
FORBIDDEN_KEYS = ("signature", "authorization", "transaction")   # XC-255: the authorization-less body has payload {}


class Double:
    """A facilitator on 127.0.0.1 that records every request. The reference answers as a sound facilitator does: the
    network is checked first (invalid_network for one it does not advertise), then the payload (HTTP 400,
    invalid_payload). Each fault replaces one answer."""

    def __init__(self, supported: Any = None, faults: tuple[str, ...] = (), marker: str = "") -> None:
        self.supported = REF_SUPPORTED if supported is None else supported
        self.faults, self.marker = set(faults), marker
        self.log: list[dict[str, Any]] = []
        double = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def answer(self, status: int, doc: Any, headers: dict[str, str] | None = None) -> None:
                raw = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
                self.send_response(status)
                for k, v in {"Content-Type": "application/json", **(headers or {})}.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def record(self, body: bytes | None) -> None:
                double.log.append({"method": self.command, "path": self.path,
                                   "headers": {k.lower(): v for k, v in self.headers.items()},
                                   "body": json.loads(body) if body else None})

            def do_GET(self) -> None:  # noqa: N802
                self.record(None)
                double.get(self)

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                self.record(raw)
                double.post(self, json.loads(raw) if raw else None)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def m(self, doc: dict[str, Any]) -> dict[str, Any]:
        return {**doc, "note": self.marker} if self.marker else doc

    def get(self, h: Any) -> None:
        if h.path != "/supported":
            return h.answer(404, {"error": "not found"})
        if "supported_redirect" in self.faults:
            return h.answer(302, self.m({}), {"Location": "/elsewhere"})
        if "supported_500" in self.faults:
            return h.answer(500, self.m({"error": "down"}))
        h.answer(200, self.supported)

    def post(self, h: Any, body: Any) -> None:
        verify = h.path == "/verify"
        req = body.get("paymentRequirements") if isinstance(body, dict) else None
        payload = body.get("paymentPayload") if isinstance(body, dict) else None
        net = req.get("network") if isinstance(req, dict) else None
        f16 = net != TID
        if verify and f16:
            if "f16_500" in self.faults:
                return h.answer(500, self.m({"error": "boom"}))
            if "f16_accepts" in self.faults:
                return h.answer(200, self.m({"isValid": True, "payer": SIGNER}))
            if "f16_payload_first" in self.faults:
                return h.answer(400, self.m({"isValid": False, "invalidReason": "invalid_payload"}))
            if "f16_bare_400" in self.faults:
                return h.answer(400, b"bad request")
            if "f16_other_400" in self.faults:
                return h.answer(400, self.m({"isValid": False, "invalidReason": "invalid_scheme"}))
            if "f16_reason_no_isvalid" in self.faults:
                return h.answer(400, self.m({"invalidReason": "invalid_network"}))
            return h.answer(200, {"isValid": False, "invalidReason": "invalid_network"})
        shape = "non_object" if not isinstance(payload, dict) else "empty_object" if not payload else "authorization_less"
        if verify and f"verify_500_{shape}" in self.faults:
            return h.answer(500, self.m({"error": "uncaught"}))
        if verify and "verify_valid" in self.faults:
            return h.answer(200, self.m({"isValid": True, "payer": SIGNER}))
        if not verify and f"settle_500_{shape}" in self.faults:
            return h.answer(502, self.m({"error": "uncaught"}))
        if not verify and "settle_success" in self.faults:
            return h.answer(200, self.m({"success": True, "transaction": "0xabc", "network": TID}))
        if verify:
            return h.answer(400, {"isValid": False, "invalidReason": "invalid_payload"})
        h.answer(400, {"success": False, "errorReason": "invalid_payload", "transaction": "", "network": TID})


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


def via(double: Double, seen: list[str] | None = None) -> Any:
    """The test transport: the row's URL goes to the double on loopback, through the module's own transport."""
    def t(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if seen is not None:
            seen.append(url)
        assert url.startswith(FAC + "/"), url
        return U.http_transport(method, f"http://127.0.0.1:{double.port}" + url[len(FAC):], body, headers)
    return t


def row(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "schema": "x402-conformance.matrix-row/1", "slug": "demo-fac", "project": "Demo Facilitator",
        "type": "facilitator-hosted", "version": "1.0.0", "networks": [TID], "source_issue": ISSUE,
        "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                    "maintainer_run": True, "facilitator_operator": True},
        "maintainer": {"kind": "facilitator", "facilitator": FAC, "testnet_id": TID}}
    for k, v in over.items():
        if v is None:
            r.pop(k, None)
        else:
            r[k] = v
    return r


class Run:
    """A throwaway repository root with one row, a private temp folder, and one maintainer run against a double."""

    def __init__(self, r: dict[str, Any] | None = None, **dbl: Any) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="mfac-test-"))
        self.root = self.dir / "repo"
        (self.root / "matrix" / "rows").mkdir(parents=True)
        (self.root / "matrix" / "rows" / "demo-fac.json").write_text(json.dumps(r or row()), encoding="utf-8")
        self.private = self.dir / "runner-temp"
        self.private.mkdir()
        self.double = Double(**dbl)
        self.clock = Clock()
        self.urls: list[str] = []

    def main(self, kind: str = "package", env: dict[str, str] | None = None, extra: list[str] | None = None
             ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        e = {**OWNER_ENV, "RUNNER_TEMP": str(self.private), **(env or {})}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = M.main([kind, "--slug", "demo-fac", "--version", "1.0.0", "--out", "bundle",
                         "--root", str(self.root), *(extra or [])], env=e,
                        transport=via(self.double, self.urls), clock=self.clock.clock, sleep=self.clock.sleep)
        return rc, out.getvalue(), err.getvalue()

    @property
    def bundle(self) -> Path:
        return self.root / "bundle"

    def private_doc(self) -> dict[str, Any]:
        files = list(self.private.glob("mrun-*/facilitator.json"))
        assert len(files) == 1, files
        return json.loads(files[0].read_text(encoding="utf-8"))

    def close(self) -> None:
        self.double.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def checks(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(c["check"]).split(" ")[0]: c for r in doc["results"] for c in r["checks"]}


def direct(double: Double, tid: str = TID, nets: Any = None) -> tuple[dict[str, Any], Clock]:
    c = Clock()
    doc = U.run(FAC, tid, M.TESTNETS if nets is None else nets, transport=via(double), clock=c.clock, sleep=c.sleep)
    return doc, c


class Refusals(unittest.TestCase):
    """AC03: each refusal comes before any request; the double records nothing."""

    def refused(self, r: dict[str, Any] | None = None, kind: str = "package", env: dict[str, str] | None = None,
                extra: list[str] | None = None, why: str = "") -> None:
        run = Run(r)
        try:
            rc, out, err = run.main(kind, env, extra)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("refused", err)
            if why:
                self.assertIn(why, err)
            self.assertEqual(run.double.log, [], "a refused run sent a request")
            self.assertEqual(run.urls, [], "a refused run reached the transport")
            self.assertFalse(run.bundle.exists())
        finally:
            run.close()

    def test_no_maintainer_run_consent(self) -> None:
        r = row()
        del r["consent"]["maintainer_run"]
        self.refused(r, why="consent.maintainer_run")

    def test_no_facilitator_operator_consent(self) -> None:
        r = row()
        del r["consent"]["facilitator_operator"]
        self.refused(r, why="consent.facilitator_operator")

    def test_facilitator_operator_false(self) -> None:
        r = row()
        r["consent"]["facilitator_operator"] = False
        self.refused(r, why="consent.facilitator_operator")

    def test_kind_live(self) -> None:
        self.refused(row(maintainer={"kind": "live", "endpoint": FAC + "/paid", "testnet_id": TID}),
                     kind="facilitator", why="'facilitator'")

    def test_kind_package(self) -> None:
        self.refused(row(maintainer={"kind": "package"}), kind="facilitator", why="'facilitator'")

    def test_not_https(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": "http://facilitator.example",
                                     "testnet_id": TID}), why="plain https")

    def test_credentials_in_url(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": "https://" + "user:pw@facilitator.example",
                                     "testnet_id": TID}), why="plain https")

    def test_query_in_url(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": FAC + "/?token=demo",
                                     "testnet_id": TID}), why="plain https")

    def test_no_url(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "testnet_id": TID}), why="plain https")

    def test_no_testnet_id(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": FAC}), why="no testnet id")

    def test_mainnet_testnet_id(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": FAC, "testnet_id": "eip155:8453"}),
                     why="not a listed testnet")

    def test_unlisted_testnet_id(self) -> None:
        self.refused(row(maintainer={"kind": "facilitator", "facilitator": FAC, "testnet_id": "eip155:999999"}),
                     why="not a listed testnet")

    def test_mainnet_in_networks(self) -> None:
        self.refused(row(networks=[TID, "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"]), why="not a listed testnet")

    def test_dispatch_names_endpoint(self) -> None:
        self.refused(env={"X402_ENDPOINT": FAC}, why="dispatch")

    def test_dispatch_names_package(self) -> None:
        self.refused(env={"X402_PACKAGE": "demo-fac"}, why="dispatch")

    def test_dispatch_flag(self) -> None:
        self.refused(extra=["--endpoint", FAC], why="dispatch")

    def test_path_refused(self) -> None:
        self.refused(extra=["--path", "project/demo"], why="--path")

    def test_other_actor(self) -> None:
        self.refused(env={"GITHUB_ACTOR": "someone-else"})

    def test_networks_come_from_the_row_and_the_list(self) -> None:
        # /supported advertises networks that are not the row's: none is ever sent; XC-255: no F16 body at all.
        sup = {**REF_SUPPORTED, "kinds": [*REF_SUPPORTED["kinds"],
                                          {"x402Version": 2, "scheme": "exact", "network": "eip155:1"},
                                          {"x402Version": 2, "scheme": "exact", "network": "eip155:10143"}]}
        d = Double(supported=sup)
        try:
            doc, _ = direct(d)
            sent = {b["body"]["paymentRequirements"]["network"] for b in d.log if b["method"] == "POST"}
            accepted = {b["body"]["paymentPayload"]["accepted"]["network"] for b in d.log if b["method"] == "POST"
                        and isinstance(b["body"]["paymentPayload"], dict) and "accepted" in b["body"]["paymentPayload"]}
            self.assertEqual(sent | accepted, {TID})
            self.assertEqual(doc["not_run"], {"F16": U.F16_UNSIGNED})
        finally:
            d.close()

    def test_unlisted_testnet_refused_by_the_module(self) -> None:
        d = Double()
        try:
            with self.assertRaises(ValueError):
                direct(d, tid="eip155:8453")
            self.assertEqual(d.log, [])
        finally:
            d.close()


class Requests(unittest.TestCase):
    """AC04: what the run sends, on the recording double."""

    def test_reference_run(self) -> None:
        d = Double()
        try:
            doc, c = direct(d)
            self.assertLessEqual(len(d.log), 7)
            self.assertEqual(len(d.log), 7)   # XC-255: no F16 body
            self.assertEqual([(x["method"], x["path"]) for x in d.log],
                             [("GET", "/supported")] + [("POST", "/verify")] * 3 + [("POST", "/settle")] * 3)
            ats = [x["at_s"] for x in doc["requests"]]
            self.assertEqual(len(ats), len(d.log))
            self.assertTrue(all(b - a >= U.MIN_INTERVAL for a, b in zip(ats, ats[1:], strict=False)), ats)
            self.assertEqual(len(c.slept), 6)
        finally:
            d.close()

    def test_bodies_are_fault_bodies_only(self) -> None:
        d = Double()
        try:
            direct(d)
            allowed = [p for _, p in U.f15_payloads(TID)]
            for x in d.log:
                h = x["headers"]
                for k in FORBIDDEN_HEADERS:
                    self.assertNotIn(k, h, f"{x['path']} carried {k}")
                if x["method"] == "GET":
                    self.assertIsNone(x["body"])
                    continue
                body = x["body"]
                self.assertEqual(set(body), {"x402Version", "paymentPayload", "paymentRequirements"})
                p = body["paymentPayload"]
                self.assertIn(p, allowed)
                if isinstance(p, dict) and p:   # XC-255: a V2 5.2.1 PaymentPayload with no signature or authorization
                    self.assertEqual(set(p), {"x402Version", "accepted", "payload"})
                    self.assertEqual(p["payload"], {})
                text = json.dumps(body).lower()
                for k in FORBIDDEN_KEYS:
                    self.assertNotIn(f'"{k}"', text, f"a body named {k}")
                self.assertEqual(set(body["paymentRequirements"]),
                                 {"scheme", "network", "amount", "asset", "payTo", "maxTimeoutSeconds"})
        finally:
            d.close()

    def test_budget_is_seven(self) -> None:
        s = U.Session(FAC, lambda *a: (200, {}, b"{}"), Clock().clock, Clock().sleep)
        for _ in range(U.MAX_REQUESTS):
            s.send("GET", "/supported")
        with self.assertRaises(U.BudgetExceeded):
            s.send("GET", "/supported")

    def test_a_slow_connection_and_a_fast_one_still_arrive_the_whole_interval_apart(self) -> None:
        c, arrived, slow = Clock(), [], iter([0.4, 0.0, 0.3, 0.0])

        def transport(*a: object) -> tuple[int, dict[str, str], bytes]:
            c.now += next(slow)   # the connection opens; then the request is there
            arrived.append(c.now)
            return 200, {}, b"{}"

        s = U.Session(FAC, transport, c.clock, c.sleep)
        p = PG.Pacer(5.0, log=io.StringIO(), clock=c.clock, sleep=c.sleep)
        opener = p.wrap(lambda req: transport())
        for send in (lambda: s.send("GET", "/supported"), lambda: opener(FAC)):
            arrived.clear()
            send()
            send()
            self.assertGreaterEqual(arrived[1] - arrived[0], 5.0)

    def test_spacing_from_the_injected_clock(self) -> None:
        c = Clock()
        s = U.Session(FAC, lambda *a: (200, {}, b"{}"), c.clock, c.sleep)
        s.send("GET", "/supported")
        c.now += 2.0
        s.send("POST", "/verify", {})
        self.assertEqual(c.slept, [3.0])
        c.now += 9.0
        s.send("POST", "/verify", {})
        self.assertEqual(c.slept, [3.0])

    def test_redirect_is_the_answer(self) -> None:
        d = Double(faults=("supported_redirect",))
        try:
            doc, _ = direct(d)
            self.assertEqual([(x["method"], x["path"]) for x in d.log], [("GET", "/supported")],
                             "the Location was followed, or a POST was sent after S0 failed")
            self.assertEqual(doc["requests"][0]["status"], 302)
            self.assertTrue(doc["requests"][0]["location_not_followed"])
            self.assertFalse(checks(doc)["S0"]["pass"])
            self.assertEqual(set(doc["not_run"]), {"F15", "F16"})
        finally:
            d.close()

    def test_only_three_routes(self) -> None:
        d = Double()
        try:
            direct(d)
            self.assertLessEqual({(x["method"], x["path"]) for x in d.log},
                                 {("GET", "/supported"), ("POST", "/verify"), ("POST", "/settle")})
        finally:
            d.close()


class Grading(unittest.TestCase):
    """AC05: grading against faulty doubles. Statuses stay pass and fail (and not_run beside the results)."""

    def graded(self, **dbl: Any) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        d = Double(**dbl)
        try:
            doc, _ = direct(d)
        finally:
            d.close()
        return doc, checks(doc)

    def test_reference_passes(self) -> None:
        doc, c = self.graded()
        for cid in ("S0", "S1", "S2", "F15"):
            self.assertIs(c[cid]["pass"], True, cid)
        self.assertEqual(doc["not_run"], {"F16": U.F16_UNSIGNED})
        self.assertNotIn("F16", c)

    def test_f15_verify_5xx_each_body(self) -> None:
        for shape in ("non_object", "empty_object", "authorization_less"):
            with self.subTest(shape=shape):
                _, c = self.graded(faults=(f"verify_500_{shape}",))
                self.assertIs(c["F15"]["pass"], False)
                self.assertEqual(c["F15"]["detail"][f"verify:{shape}"]["verdict"], "fail")

    def test_f15_settle_5xx_each_body(self) -> None:
        for shape in ("non_object", "empty_object", "authorization_less"):
            with self.subTest(shape=shape):
                _, c = self.graded(faults=(f"settle_500_{shape}",))
                self.assertIs(c["F15"]["pass"], False)

    def test_f15_settle_success_true(self) -> None:
        _, c = self.graded(faults=("settle_success",))
        self.assertIs(c["F15"]["pass"], False)

    def test_f15_verify_valid_true(self) -> None:
        _, c = self.graded(faults=("verify_valid",))
        self.assertIs(c["F15"]["pass"], False)

    def test_f16_not_run_in_this_kind(self) -> None:
        # XC-255: an unsigned body cannot show that a refusal came from the network check: no F16 body is sent
        for faults in ((), ("f16_accepts",), ("f16_500",)):
            with self.subTest(faults=faults):
                d = Double(faults=faults)
                try:
                    doc, _ = direct(d)
                    self.assertEqual(doc["not_run"], {"F16": U.F16_UNSIGNED})
                    self.assertFalse([b for b in d.log if b["method"] == "POST"
                                      and b["body"]["paymentRequirements"]["network"] != TID])
                finally:
                    d.close()

    def test_f16_answer_rule(self) -> None:
        # grade_f16, the rule for a run that holds a signed payload: any non-empty string reason passes
        for reason in ("unsupported_scheme", "invalid_network", "no_facilitator_for_network"):
            self.assertEqual(U.grade_f16({"status": 200, "json": {"isValid": False, "invalidReason": reason}})[0], "pass")
        self.assertEqual(U.grade_f16({"status": 503, "json": {"isValid": False, "invalidReason": "invalid_network"}})[0],
                         "fail")
        self.assertEqual(U.grade_f16({"status": 200, "json": {"isValid": True}})[0], "fail")
        self.assertEqual(U.grade_f16({"status": 400, "json": None})[0], "fail")
        self.assertEqual(U.grade_f16({"status": 400, "json": {"invalidReason": "invalid_network"}})[0], "fail")

    def test_supported_fails_s0(self) -> None:
        doc, c = self.graded(faults=("supported_500",))
        self.assertIs(c["S0"]["pass"], False)
        self.assertEqual(set(doc["not_run"]), {"F15", "F16"})

    def test_supported_fails_s1_s2(self) -> None:
        _, c = self.graded(supported={"kinds": [{"x402Version": 2, "scheme": "exact", "network": "base-sepolia"}]})
        self.assertIs(c["S0"]["pass"], True)
        self.assertIs(c["S1"]["pass"], False)
        self.assertIs(c["S2"]["pass"], False)

    def test_s3_s4_as_check_supported(self) -> None:
        sup = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": "solana:devnet"}], "extensions": [],
               "signers": {}}
        _, c = self.graded(supported=sup)
        from x402conf.harness import check_supported
        want = {str(x["check"]).split(" ")[0]: x for x in check_supported(sup)}
        for cid in ("S3", "S4"):
            self.assertEqual(c[cid], want[cid])

    def test_no_new_status(self) -> None:
        for faults in ((), ("f16_payload_first",), ("settle_success",), ("supported_500",)):
            doc, _ = self.graded(faults=faults)
            for r in doc["results"]:
                for x in r["checks"]:
                    self.assertNotIn("status", x)
                    self.assertIn(x["pass"], (True, False))
            self.assertLessEqual(set(doc["not_run"]), {"F15", "F16"})
            self.assertTrue(set(RE.outcomes(doc)) <= {"pass", "na", "other"})


class Listing(unittest.TestCase):
    """AC06: passing-only, the row, the badge and what the listing shows."""

    def listed(self, supported: Any = None, change: Any = None) -> tuple[dict[str, Any], dict[str, Any], str]:
        """A passing run, listed in a repository of its own: what the row says, its published view and its badge.
        change edits the run's record before it is read, as a run of another version would have written it."""
        run = Run(supported=supported)
        self.addCleanup(run.close)
        self.assertEqual(run.main()[0], 0)
        f = run.bundle / "run.json"
        doc = json.loads(f.read_text(encoding="utf-8"))
        if change:
            change(checks(doc))
            f.write_text(json.dumps(doc), encoding="utf-8")
        r = {**row(), "tier": "maintainer-facilitator", "evidence": "bundle/run.json"}
        there = {"run": "bundle/run.json", "run_at": doc["run_at"]}
        with mock.patch.object(MR, "compat_rows", return_value={}), mock.patch.object(MR, "run_of", return_value=there):
            _, got = MR.results_of(r, there, str(run.root))
            seen = MR.view([r], str(run.root))
            svg = MR.badges([r], str(run.root)).get("docs/site/badge/demo-fac.svg", "")
            self.shown = {"docs/MATRIX.md": MR.table([r], str(run.root)), "the matrix page": MR.page([r], str(run.root))[0],
                          "README.md": MR.readme_block([r], str(run.root))}
        return got, seen[0] if seen else {}, svg

    def test_without_a_solana_kind_s3_and_s4_are_not_counted_and_the_badge_names_the_four(self) -> None:
        got, seen, svg = self.listed()
        shown = self.shown
        c = got["counts"]
        self.assertEqual((c["passed"], c["failed"], c["applicable"], c["not_run"]), (4, 0, 4, 0))
        for cid in ("S3", "S4"):
            self.assertEqual(got["results"][cid], {"status": "not_applicable", "reason": T.NO_SOLANA})
            self.assertEqual(seen["na_reasons"][cid], T.NO_SOLANA)
            self.assertIn({"id": cid, "status": "not_applicable"}, seen["checks"])
        self.assertEqual((seen["checks_passed"], seen["checks_applicable"]), (4, 4))
        self.assertIn("Maintainer-verified (facilitator) · S0-S2, F15 · x402-conformance", svg)
        self.assertIn("4/4 checks", svg)
        self.assertNotIn("S0-S4", svg)
        # the reason stands beside the count wherever a reader meets it
        why = f"(S3, S4 not applicable: {T.NO_SOLANA})"
        for name, text in shown.items():
            self.assertIn(why, text, name)
        # nothing is lost: what S3 and S4 leave in the count of graded checks they add to 'not applicable'
        full = self.listed(WITH_SOLANA)[0]["counts"]
        self.assertEqual((full["passed"], full["not_applicable"] + 2), (6, c["not_applicable"]))
        self.assertEqual((full["needs_self_hosted"], full["catalogue"]), (c["needs_self_hosted"], c["catalogue"]))

    def test_a_solana_kind_of_version_1_alone_is_not_denied_by_the_reason(self) -> None:
        # S3 and S4 read version-2 kinds: this facilitator has a Solana kind, and they still had nothing to grade
        kinds = [*REF_SUPPORTED["kinds"], {"x402Version": 1, "scheme": "exact", "network": "solana-devnet"}]
        got, seen, svg = self.listed({**REF_SUPPORTED, "kinds": kinds})
        self.assertEqual(got["counts"]["passed"], 4)
        why = "no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade"
        self.assertEqual({seen["na_reasons"][i] for i in ("S3", "S4")}, {why})
        self.assertIn("· S0-S2, F15 ·", svg)

    def test_with_a_solana_kind_the_six_are_counted_and_named_as_before(self) -> None:
        got, seen, svg = self.listed(WITH_SOLANA)
        self.assertEqual((got["counts"]["passed"], got["counts"]["applicable"]), (6, 6))
        self.assertFalse({"S3", "S4"} & set(seen["na_reasons"]))
        self.assertFalse([name for name, text in self.shown.items() if T.NO_SOLANA in text])
        self.assertIn("Maintainer-verified (facilitator) · S0-S4, F15 · x402-conformance", svg)
        # a Solana kind of another scheme: S3 looked at it, S4 speaks of 'exact' alone
        other = json.loads(json.dumps(WITH_SOLANA))
        other["kinds"][1]["scheme"] = "upto"
        got, _, svg = self.listed(other)
        self.assertEqual((got["counts"]["passed"], got["results"]["S3"]["status"]), (5, "pass"))
        self.assertIn("· S0-S3, F15 ·", svg)

    def test_only_the_runs_own_record_takes_s3_and_s4_out_and_a_fail_stays_a_fail(self) -> None:
        def silent(c: dict[str, Any]) -> None:   # a record that doesn't say what it saw is counted as graded
            c["S3"]["detail"], c["S4"]["detail"] = {}, None

        self.assertEqual(self.listed(change=silent)[0]["counts"]["passed"], 6)

        def failed(c: dict[str, Any]) -> None:
            c["S4"].update({"pass": False, "severity": "error"})

        got, seen, svg = self.listed(change=failed)
        self.assertEqual((got["counts"]["failed"], seen, svg), (1, {}, ""), "a row with a fail is not shown")
        # but for S2 (XC-433) no other check can leave the count this way
        for cid in ("S0", "S1", "F15"):
            res = {i: {"status": "pass"} for i in T.FACILITATOR_GRADED}
            out = T.facilitator_results(res, None, {cid})
            self.assertEqual(out[cid], {"status": "pass"})
            out[cid] = {"status": "not_applicable"}
            self.assertEqual(T.denominator(out, T.TIER_MFACILITATOR)["failed"], 1, cid)

    def test_passing_run_lists_with_badge(self) -> None:
        run = Run(supported=WITH_SOLANA)
        try:
            rc, out, err = run.main()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            doc = json.loads((run.bundle / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["tier"], T.TIER_MFACILITATOR)
            self.assertEqual(RE.passing(str(run.bundle / "run.json")), "")
            self.assertEqual(RE.problems(str(run.bundle), "demo-fac-1.0.0", ISSUE), [])
            self.assertEqual(RE.tier_of(str(run.bundle)), "maintainer-facilitator")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = RE.main(["--bundle", str(run.bundle), "--row", "demo-fac-1.0.0", "--consent", ISSUE,
                              "--root", str(run.root), "--no-matrix"])
            self.assertEqual(rc, 0)
            rel = "evidence/impl-matrix/demo-fac-1.0.0/run.json"
            self.assertTrue((run.root / rel).is_file())
            r = {**row(), "tier": "maintainer-facilitator", "evidence": rel}
            tier, got = MR.results_of(r, {"run": rel, "run_at": doc["run_at"]}, str(run.root))
            self.assertEqual(tier, "maintainer-facilitator")
            c = got["counts"]
            self.assertEqual((c["passed"], c["failed"], c["applicable"]), (6, 0, 6))   # S0-S4, F15 (XC-255)
            left, _ = MR.badge_text(tier, got["suite_tag"], c["passed"], c["applicable"], "2026-12-12", False, False)
            self.assertEqual(left, f"Maintainer-verified (facilitator) · S0-S4, F15 · x402-conformance "
                                   f"{got['suite_tag']} · Optitransfer")
            self.assertEqual(T.TIER_LABEL[tier], "Maintainer-verified (facilitator)")
        finally:
            run.close()

    def test_other_badges_unchanged(self) -> None:
        for tier, label in ((T.TIER_MLIVE, "Maintainer-verified (live)"),
                            (T.TIER_MPACKAGE, "Maintainer-verified (package)"), (T.TIER1, "External-verified")):
            left, _ = MR.badge_text(tier, "v1.7.0", 1, 1, "2026-12-12", False, False)
            self.assertEqual(left, f"{label} · x402-conformance v1.7.0 · Optitransfer")

    def test_listing_grades_six_and_defers_the_rest(self) -> None:
        res = {cid: {"status": "pass"} for cid in T.FACILITATOR_GRADED}
        out = T.facilitator_results(res)
        for cid, e in out.items():
            if cid in T.FACILITATOR_GRADED:
                self.assertEqual(e, {"status": "pass"}, cid)
            elif cid[0] in "SF" and cid[1].isdigit():
                self.assertEqual(e, {"status": "not_run", "reason": "needs the self-hosted run"}, cid)
            else:
                self.assertEqual(e["status"], "not_applicable", cid)
        c = T.denominator(out, T.TIER_MFACILITATOR)
        self.assertEqual((c["passed"], c["failed"], c["not_run"]), (6, 0, 0))
        self.assertEqual(out["F16"], {"status": "not_run", "reason": "needs the self-hosted run"})   # XC-255
        fac_other = [i for i in out if i not in T.FACILITATOR_GRADED and i[0] in "SF" and i[1].isdigit()]
        self.assertGreater(len(fac_other), 0)
        # XC-345: a check marked as deciding no listing is in no count, so the other S and F checks that need the
        # self-hosted run are the pinned ones that decide a listing: counted here from the pin's ids and the catalogue's
        # marks, not by the function that makes the count. Nothing is left unrun above, so the count is exactly these
        # (it was 'at least' before: a count that took in a marked check passed).
        marked = {i for i, entry in spec.CATALOG.items() if entry.get("listing") is False}
        self.assertEqual(c["needs_self_hosted"],
                         len([i for i in fac_other if i in T.pinned_checks() and i not in marked]))

    def test_listing_f15_not_run_keeps_its_reason_and_fails_closed(self) -> None:
        # XC-255: F15 with no answer graded (credentials before the body) keeps the run's reason and is not a pass
        res = {cid: {"status": "pass"} for cid in T.FACILITATOR_GRADED if cid != "F15"}
        why = "needs credentials (no answer was graded)"
        out = T.facilitator_results(res, {"F15": why})
        self.assertEqual(out["F15"], {"status": "not_run", "reason": why})
        c = T.denominator(out, T.TIER_MFACILITATOR)
        self.assertEqual((c["passed"], c["failed"], c["not_run"]), (5, 1, 1))

    def test_listing_fail_closed(self) -> None:
        for cid, st in (("F15", "fail"), ("S2", "warn"), ("S1", "not_run"), ("F15", "not_run")):
            res = {i: {"status": "pass"} for i in T.FACILITATOR_GRADED}
            res[cid] = {"status": st}
            self.assertGreaterEqual(T.denominator(T.facilitator_results(res), T.TIER_MFACILITATOR)["failed"], 1, cid)

    def test_f16_not_run_still_lists(self) -> None:
        # XC-255: F16 is never sent in this kind; a passing run lists with F16 not run for the accepted reason
        run = Run()
        try:
            rc, out, err = run.main()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            self.assertTrue((run.bundle / "run.json").is_file(), "the run was not listed")
            doc = json.loads((run.bundle / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["not_run"], {"F16": U.F16_UNSIGNED})
            self.assertTrue(RE.facilitator_not_run_ok(doc))
            self.assertEqual(RE.problems(str(run.bundle), "demo-fac-1.0.0", ISSUE), [])
        finally:
            run.close()

    def test_graded_fail_writes_nothing(self) -> None:
        for faults in (("settle_success",), ("supported_500",), ("verify_500_empty_object",)):
            with self.subTest(faults=faults):
                run = Run(faults=faults)
                try:
                    rc, out, err = run.main()
                    self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
                    self.assertFalse(run.bundle.exists())
                    self.assertFalse((run.root / "evidence").exists())
                    self.assertEqual(sorted(p.name for p in (run.root / "matrix" / "rows").iterdir()),
                                     ["demo-fac.json"])
                finally:
                    run.close()

    def test_tampered_not_run_is_not_a_pass(self) -> None:
        for nr in ({"F15": U.S0_FAILED}, {"F16": "some other reason"}, {"F16": U.F16_NO_NETWORK, "S3": "x"}, None):
            doc = {"mode": U.MODE, "results": [{"target": FAC, "checks": [
                {"check": "S0 x", "pass": True, "severity": "error"}]}], "not_run": nr}
            self.assertFalse(RE.facilitator_not_run_ok(doc), nr)
            self.assertFalse(M.facilitator_passed(doc), nr)

    def test_github_output(self) -> None:
        run = Run()
        try:
            gh = run.dir / "gh-output"
            run.main(env={"GITHUB_OUTPUT": str(gh)})
            self.assertEqual(gh.read_text(encoding="utf-8"), "passed=true\n")
        finally:
            run.close()


class NoLeak(unittest.TestCase):
    """AC07: a failing double's marker reaches only the run's private output file."""

    MARK = "demo-marker-7f3c1e9a"

    def test_marker_stays_private(self) -> None:
        run = Run(faults=("settle_success", "f16_accepts", "verify_500_empty_object"), marker=self.MARK)
        try:
            rc, out, err = run.main()
            self.assertEqual(out, "maintainer run finished\n")
            self.assertEqual(err, "")
            self.assertEqual(rc, 0)
            private = run.private_doc()
            self.assertIn(self.MARK, json.dumps(private), "the planted marker never reached the run")
            hits = [p for p in run.dir.rglob("*") if p.is_file() and self.MARK.encode() in p.read_bytes()]
            self.assertEqual([p.name for p in hits], ["facilitator.json"])
            self.assertEqual(len(hits), 1)
            self.assertFalse(run.bundle.exists())
        finally:
            run.close()

    def test_marker_in_supported_redirect(self) -> None:
        run = Run(faults=("supported_redirect",), marker=self.MARK)
        try:
            rc, out, err = run.main()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            hits = [p for p in run.dir.rglob("*") if p.is_file() and self.MARK.encode() in p.read_bytes()]
            self.assertLessEqual([p.name for p in hits], ["facilitator.json"])
            self.assertFalse(run.bundle.exists())
        finally:
            run.close()

    def test_transport_error_says_nothing(self) -> None:
        def boom(*a: Any) -> Any:
            raise RuntimeError(self.MARK)
        run = Run()
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = M.main(["package", "--slug", "demo-fac", "--version", "1.0.0", "--out", "bundle", "--root",
                             str(run.root)], env={**OWNER_ENV, "RUNNER_TEMP": str(run.private)}, transport=boom,
                            clock=run.clock.clock, sleep=run.clock.sleep)
            self.assertEqual((rc, out.getvalue(), err.getvalue()), (0, "maintainer run finished\n", ""))
            self.assertFalse(run.bundle.exists())
        finally:
            run.close()


class Module(unittest.TestCase):
    """The module holds no signing path (AC09 greps it; this checks what a run imports)."""

    def test_no_devnet_import(self) -> None:
        import ast
        import subprocess
        code = ("import sys; sys.path.insert(0, 'src'); from x402conf import unpaid_facilitator; "
                "print(sorted(m for m in sys.modules if m.startswith('x402conf.')))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        mods = ast.literal_eval(r.stdout)
        self.assertIn("x402conf.unpaid_facilitator", mods)
        self.assertFalse([m for m in mods if "devnet" in m or "pay" in m.split(".")[-1]], mods)


if __name__ == "__main__":
    unittest.main()
