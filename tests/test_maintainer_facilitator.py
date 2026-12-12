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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import maintainer_run as M  # noqa: E402
import matrix_rows as MR  # noqa: E402
import row_from_evidence as RE  # noqa: E402
from x402conf import tiers as T  # noqa: E402
from x402conf import unpaid_facilitator as U  # noqa: E402

OWNER_ENV = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr"}
FAC = "https://facilitator.example"
TID = "eip155:84532"
ISSUE = "https://github.com/example-org/demo-fac/issues/1"
SIGNER = "0x0000000000000000000000000000000000000001"
REF_SUPPORTED = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": TID}], "extensions": [],
                 "signers": {"eip155:*": [SIGNER]}}
FORBIDDEN_HEADERS = ("payment-signature", "x-payment", "authorization", "cookie", "proxy-authorization", "x-api-key")
FORBIDDEN_KEYS = ("signature", "authorization", "transaction", "payload")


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
        # /supported advertises a network that is not on the list and one that is: neither is ever sent.
        sup = {**REF_SUPPORTED, "kinds": [*REF_SUPPORTED["kinds"],
                                          {"x402Version": 2, "scheme": "exact", "network": "eip155:1"},
                                          {"x402Version": 2, "scheme": "exact", "network": "eip155:10143"},
                                          {"x402Version": 2, "scheme": "exact", "network": "eip155:11155111"}]}
        d = Double(supported=sup)
        try:
            doc, _ = direct(d)
            sent = {b["body"]["paymentRequirements"]["network"] for b in d.log if b["method"] == "POST"}
            payload_nets = {b["body"]["paymentPayload"].get("network") for b in d.log
                            if b["method"] == "POST" and isinstance(b["body"]["paymentPayload"], dict)} - {None}
            self.assertLessEqual(sent | payload_nets, set(M.TESTNETS))
            self.assertIn(TID, sent)
            self.assertNotIn("eip155:1", sent | payload_nets)
            for adv in ("eip155:10143", "eip155:11155111"):  # the two that sort first: both advertised, so skipped
                self.assertNotIn(adv, sent | payload_nets, "an advertised network was used for F16")
            f16 = [b for b in d.log if b["method"] == "POST" and b["body"]["paymentRequirements"]["network"] != TID]
            self.assertEqual(len(f16), 1)
            self.assertEqual(f16[0]["body"]["paymentRequirements"]["network"], "eip155:11155420")
            self.assertEqual(checks(doc)["F16"]["pass"], True)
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
            self.assertLessEqual(len(d.log), 8)
            self.assertEqual(len(d.log), 8)
            self.assertEqual([(x["method"], x["path"]) for x in d.log],
                             [("GET", "/supported")] + [("POST", "/verify")] * 3 + [("POST", "/settle")] * 3
                             + [("POST", "/verify")])
            ats = [x["at_s"] for x in doc["requests"]]
            self.assertEqual(len(ats), len(d.log))
            self.assertTrue(all(b - a >= U.MIN_INTERVAL for a, b in zip(ats, ats[1:], strict=False)), ats)
            self.assertEqual(len(c.slept), 7)
        finally:
            d.close()

    def test_bodies_are_fault_bodies_only(self) -> None:
        d = Double()
        try:
            direct(d)
            allowed = [p for _, p in U.f15_payloads(TID)]
            f16_net = "eip155:10143"  # the first eip155 testnet on the list, in sorted order, that is not the row's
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
                self.assertTrue(p in allowed or p == {"scheme": "exact", "network": f16_net}, p)
                if isinstance(p, dict):
                    self.assertLessEqual(set(p), {"scheme", "network"})
                text = json.dumps(body).lower()
                for k in FORBIDDEN_KEYS:
                    self.assertNotIn(f'"{k}"', text, f"a body named {k}")
                self.assertEqual(set(body["paymentRequirements"]),
                                 {"scheme", "network", "amount", "asset", "payTo", "maxTimeoutSeconds"})
        finally:
            d.close()

    def test_budget_is_eight(self) -> None:
        s = U.Session(FAC, lambda *a: (200, {}, b"{}"), Clock().clock, Clock().sleep)
        for _ in range(U.MAX_REQUESTS):
            s.send("GET", "/supported")
        with self.assertRaises(U.BudgetExceeded):
            s.send("GET", "/supported")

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
        for cid in ("S0", "S1", "S2", "F15", "F16"):
            self.assertIs(c[cid]["pass"], True, cid)
        self.assertEqual(doc["not_run"], {})
        self.assertEqual(c["F16"]["detail"]["why"], "invalid_network")

    def test_f15_verify_5xx_each_body(self) -> None:
        for shape in ("non_object", "empty_object", "authorization_less"):
            with self.subTest(shape=shape):
                _, c = self.graded(faults=(f"verify_500_{shape}",))
                self.assertIs(c["F15"]["pass"], False)
                self.assertIs(c["F15"]["detail"][f"verify:{shape}"]["closed"], False)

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

    def test_f16_accepts_unadvertised(self) -> None:
        _, c = self.graded(faults=("f16_accepts",))
        self.assertIs(c["F16"]["pass"], False)

    def test_f16_5xx(self) -> None:
        _, c = self.graded(faults=("f16_500",))
        self.assertIs(c["F16"]["pass"], False)

    def test_f16_unsupported_scheme_passes(self) -> None:
        self.assertEqual(U.grade_f16({"status": 200, "json": {"isValid": False,
                                                               "invalidReason": "unsupported_scheme"}})[0], "pass")
        self.assertEqual(U.grade_f16({"status": 400, "json": {"isValid": False,
                                                               "invalidReason": "invalid_network"}})[0], "pass")
        self.assertEqual(U.grade_f16({"status": 503, "json": {"isValid": False,
                                                               "invalidReason": "invalid_network"}})[0], "fail")

    def test_f16_payload_first_is_not_run(self) -> None:
        doc, c = self.graded(faults=("f16_payload_first",))
        self.assertNotIn("F16", c)
        self.assertEqual(doc["not_run"], {"F16": U.F16_PAYLOAD_FIRST})
        self.assertIs(c["F15"]["pass"], True)

    def test_f16_400_without_isvalid_false_fails(self) -> None:
        for fault in ("f16_bare_400", "f16_other_400", "f16_reason_no_isvalid"):
            with self.subTest(fault=fault):
                doc, c = self.graded(faults=(fault,))
                self.assertIn("F16", c, "F16 was not graded")
                self.assertIs(c["F16"]["pass"], False)
                self.assertEqual(doc["not_run"], {})
                self.assertIs(c["F15"]["pass"], True)

    def test_f16_400_invalid_payload_is_not_run(self) -> None:
        self.assertEqual(U.grade_f16({"status": 400, "json": {"isValid": False, "invalidReason": "invalid_payload"}}),
                         ("not_run", U.F16_PAYLOAD_FIRST))
        self.assertEqual(U.grade_f16({"status": 400, "json": None})[0], "fail")
        self.assertEqual(U.grade_f16({"status": 400, "json": {"invalidReason": "invalid_network"}})[0], "fail")

    def test_f16_no_unadvertised_testnet(self) -> None:
        d = Double()
        try:
            doc, _ = direct(d, nets=frozenset({TID, "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"}))
            self.assertEqual(doc["not_run"], {"F16": U.F16_NO_NETWORK})
            self.assertEqual(len(d.log), 7)
        finally:
            d.close()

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

    def test_passing_run_lists_with_badge(self) -> None:
        run = Run()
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
            self.assertEqual((c["passed"], c["failed"], c["applicable"]), (7, 0, 7))
            left, _ = MR.badge_text(tier, got["suite_tag"], c["passed"], c["applicable"], "2026-12-12", False, False)
            self.assertEqual(left, f"Maintainer-verified (facilitator) · S0-S4, F15, F16 · x402-conformance "
                                   f"{got['suite_tag']} · Optitransfer")
            self.assertEqual(T.TIER_LABEL[tier], "Maintainer-verified (facilitator)")
        finally:
            run.close()

    def test_other_badges_unchanged(self) -> None:
        for tier, label in ((T.TIER_MLIVE, "Maintainer-verified (live)"),
                            (T.TIER_MPACKAGE, "Maintainer-verified (package)"), (T.TIER1, "External-verified")):
            left, _ = MR.badge_text(tier, "v1.7.0", 1, 1, "2026-12-12", False, False)
            self.assertEqual(left, f"{label} · x402-conformance v1.7.0 · Optitransfer")

    def test_listing_grades_seven_and_defers_the_rest(self) -> None:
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
        self.assertEqual((c["passed"], c["failed"], c["not_run"]), (7, 0, 0))
        fac_other = [i for i in out if i not in T.FACILITATOR_GRADED and i[0] in "SF" and i[1].isdigit()]
        self.assertGreater(len(fac_other), 0)
        self.assertGreaterEqual(c["needs_self_hosted"], len([i for i in fac_other if i in T.pinned_checks()]))

    def test_listing_f16_not_run_keeps_its_reason(self) -> None:
        res = {cid: {"status": "pass"} for cid in T.FACILITATOR_GRADED if cid != "F16"}
        out = T.facilitator_results(res, {"F16": U.F16_PAYLOAD_FIRST})
        self.assertEqual(out["F16"], {"status": "not_run", "reason": U.F16_PAYLOAD_FIRST})
        c = T.denominator(out, T.TIER_MFACILITATOR)
        self.assertEqual((c["passed"], c["failed"], c["not_run"]), (6, 0, 1))

    def test_listing_fail_closed(self) -> None:
        for cid, st in (("F15", "fail"), ("S2", "warn"), ("S1", "not_run"), ("F16", "fail")):
            res = {i: {"status": "pass"} for i in T.FACILITATOR_GRADED}
            res[cid] = {"status": st}
            self.assertGreaterEqual(T.denominator(T.facilitator_results(res), T.TIER_MFACILITATOR)["failed"], 1, cid)

    def test_f16_not_run_still_lists(self) -> None:
        for fault, why in (("f16_payload_first", U.F16_PAYLOAD_FIRST),):
            with self.subTest(fault=fault):
                run = Run(faults=(fault,))
                try:
                    rc, out, err = run.main()
                    self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
                    self.assertTrue((run.bundle / "run.json").is_file(), "the run was not listed")
                    doc = json.loads((run.bundle / "run.json").read_text(encoding="utf-8"))
                    self.assertEqual(doc["not_run"], {"F16": why})
                    self.assertTrue(RE.facilitator_not_run_ok(doc))
                    self.assertEqual(RE.problems(str(run.bundle), "demo-fac-1.0.0", ISSUE), [])
                finally:
                    run.close()

    def test_graded_fail_writes_nothing(self) -> None:
        for faults in (("settle_success",), ("f16_accepts",), ("supported_500",), ("verify_500_empty_object",)):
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
