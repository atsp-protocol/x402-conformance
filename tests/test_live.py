"""S1-S4 over GET /supported bodies. No network: bodies are inline or come from the committed evidence."""

import base64
import contextlib
import glob
import io
import json
import os
import tempfile
import unittest
import urllib.error

from x402conf import __version__
from x402conf import cli as C
from x402conf import harness as H
from x402conf import spec as S

FP = "DeXterR2kQm8AvRHnNPatWkE46TfAcMeBDjb6FySoAb8"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fails(results):
    return {r["check"].split()[0] for r in results if not r["pass"]}


class Live(unittest.TestCase):
    def test_s_all_pass_on_conformant_body(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_DEVNET, "extra": {"feePayer": FP}}],
               "extensions": [], "signers": {"solana:*": [FP]}}
        self.assertEqual(fails(H.check_supported(doc)), set())

    def test_s1_shape(self):
        self.assertIn("S1", fails(H.check_supported({"kinds": {}})))

    def test_s2_non_caip2(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": "base sepolia"}], "extensions": [], "signers": {}}
        self.assertIn("S2", fails(H.check_supported(doc)))

    def test_s3_v1_name_in_v2(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": "solana-devnet"}], "extensions": [], "signers": {}}
        self.assertIn("S3", fails(H.check_supported(doc)))

    def test_s4_bad_fee_payer(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_MAINNET, "extra": {"feePayer": "x"}}],
               "extensions": [], "signers": {}}
        self.assertEqual(fails(H.check_supported(doc)), {"S4"})

    def test_s4_fee_payer_not_signer(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_MAINNET, "extra": {"feePayer": FP}}],
               "extensions": [], "signers": {"solana:*": ["11111111111111111111111111111111"]}}
        self.assertEqual(fails(H.check_supported(doc)), {"S4"})

    def test_s4_exact_network_signer_key(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_DEVNET, "extra": {"feePayer": FP}}],
               "extensions": [], "signers": {S.SOLANA_DEVNET: [FP]}}
        self.assertEqual(fails(H.check_supported(doc)), set())

    def test_s4_signer_under_other_network_does_not_count(self):
        doc = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_MAINNET, "extra": {"feePayer": FP}}],
               "extensions": [], "signers": {S.SOLANA_DEVNET: [FP]}}
        self.assertEqual(fails(H.check_supported(doc)), {"S4"})

    def test_live_mode_is_get_only(self):
        seen = []

        class R:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b'{"kinds":[],"extensions":[],"signers":{}}'

        def opener(req, timeout):
            seen.append(req.get_method())
            return R()

        H.run_live("https://f.example", opener=opener)
        self.assertEqual(seen, ["GET"])

    def test_committed_evidence_reproduces(self):
        """The committed bodies re-check to the committed verdicts."""
        runs = sorted(glob.glob(os.path.join(ROOT, "evidence", "*", "run.json")))
        self.assertTrue(runs)
        for run in runs:
            d = json.load(open(run))
            # runs since the index was added name each body through supported-index.json; earlier committed runs by the old rule
            index_path = os.path.join(os.path.dirname(run), C.SUPPORTED_INDEX)
            by_target = {u: n for n, u in json.load(open(index_path)).items()} if os.path.exists(index_path) else {}
            for r in d["results"]:
                if "body_sha256" not in r:
                    continue
                name = by_target.get(r["target"]) or "supported-" + r["target"].split("//", 1)[-1].replace("/", "_") + ".json"
                body = json.load(open(os.path.join(os.path.dirname(run), name)))
                self.assertEqual([c["pass"] for c in H.check_supported(body)], [c["pass"] for c in r["checks"]])

    # ---- 1.3.0 regressions ----
    def test_s1_v1_only_response_graded_as_v1(self):
        """A V1 facilitator (V1 7.3: kinds[] only) is not failed against the V2 shape."""
        doc = {"kinds": [{"x402Version": 1, "scheme": "exact", "network": "base-sepolia"},
                         {"x402Version": 1, "scheme": "exact", "network": "base"}]}
        res = H.check_supported(doc)
        self.assertEqual(fails(res), set())
        self.assertEqual(res[0]["detail"]["graded_as"], "v1")

    def test_s1_mixed_versions_need_v2_shape(self):
        doc = {"kinds": [{"x402Version": 1, "scheme": "exact", "network": "base"},
                         {"x402Version": 2, "scheme": "exact", "network": "eip155:8453"}]}
        self.assertIn("S1", fails(H.check_supported(doc)))

    def test_s4_not_signer_is_a_warning_and_missing_fee_payer_an_error(self):
        not_signer = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_MAINNET,
                                 "extra": {"feePayer": FP}}], "extensions": [], "signers": {}}
        bad = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_MAINNET, "extra": {}}],
               "extensions": [], "signers": {}}
        self.assertEqual(H.check_supported(not_signer)[3]["severity"], "warning")
        self.assertEqual(H.check_supported(bad)[3]["severity"], "error")

    def test_s0_a_200_whose_body_is_no_json(self):
        class Page:
            status = 200

            def read(self, *_a):
                return b"<html>hello</html>"

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return None
        r = H.run_live("https://f.example", opener=lambda req, timeout: Page())
        self.assertEqual([(c["check"].split()[0], c["pass"], c.get("status")) for c in r["checks"]], [("S0", False, None)])

    def test_s0_401_hints_at_credentials(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", None, None)  # type: ignore[arg-type]
        r = H.run_live("https://f.example", opener=opener)
        self.assertIn(H.AUTH_ENV, r["checks"][0]["detail"]["hint"])

    def test_auth_header_only_to_its_host_and_never_printed(self):
        secret = "Bearer sk-test-0123456789"
        env = {H.AUTH_ENV: secret, H.AUTH_HOST_ENV: "fac.example"}
        seen = {}

        def opener(req, timeout):
            seen[req.full_url] = req.get_header("Authorization")
            raise OSError("boom " + secret)
        a = H.run_live("https://fac.example", opener=opener, env=env)
        b = H.run_live("https://other.example", opener=opener, env=env)
        self.assertEqual(seen["https://fac.example/supported"], secret)
        self.assertIsNone(seen["https://other.example/supported"])
        self.assertNotIn(secret, json.dumps([a, b]))

    def test_auth_without_host_is_a_usage_error(self):
        with self.assertRaises(H.UsageError):
            H.run_live("https://f.example", env={H.AUTH_ENV: "Bearer x"})

    def _resp(self, status=402, pr=None, headers=None, body=b"{}"):
        h = dict(headers or {})
        if pr is not None:
            h["payment-required"] = base64.b64encode(json.dumps(pr).encode()).decode()
        return {"status": status, "headers": h, "body": body, "ms": 1}

    V2_EVM = {"x402Version": 2, "resource": {"url": "https://api.example/x"},
              "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                           "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x2096",
                           "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}]}

    def test_p_all_pass_on_spec_example(self):
        self.assertEqual(fails(H.check_402(self._resp(pr=self.V2_EVM))), set())

    def test_p6_header_budget(self):
        # XC-15-AC03: P6 warns above 8 KB and fails as an error above 16 KB; a normal challenge passes
        def with_extension(n):
            return dict(self.V2_EVM, extensions={"bazaar": {"info": {"example": "x" * n}, "schema": {}}})
        ok = [r for r in H.check_402(self._resp(pr=self.V2_EVM)) if r["check"].startswith("P6")]
        self.assertTrue(ok and ok[0]["pass"])
        warn = [r for r in H.check_402(self._resp(pr=with_extension(7000))) if r["check"].startswith("P6")][0]
        self.assertEqual((warn["pass"], warn["severity"]), (False, "warning"))
        err = [r for r in H.check_402(self._resp(pr=with_extension(13000))) if r["check"].startswith("P6")][0]
        self.assertEqual((err["pass"], err["severity"]), (False, "error"))
        self.assertEqual(fails(H.check_402(self._resp(pr=with_extension(13000)))), {"P6"})

    def test_p7_payment_flow_declared(self):
        # XC-15-AC04: an upto entry on Solana (escrow by default) must declare extra.paymentFlow (V2 6.1)
        upto = {"x402Version": 2, "resource": {"url": "https://api.example/x"},
                "accepts": [{"scheme": "upto", "network": S.SOLANA_DEVNET, "amount": "10000",
                             "asset": S.SOLANA_DEVNET_USDC, "payTo": FP, "maxTimeoutSeconds": 60,
                             "extra": {"feePayer": FP}}]}
        p7 = [r for r in H.check_402(self._resp(pr=upto)) if r["check"].startswith("P7")][0]
        self.assertEqual((p7["pass"], p7["severity"]), (False, "warning"))
        upto["accepts"][0]["extra"]["paymentFlow"] = "escrow"
        self.assertTrue([r for r in H.check_402(self._resp(pr=upto)) if r["check"].startswith("P7")][0]["pass"])
        upto["accepts"][0]["extra"]["paymentFlow"] = ""
        self.assertFalse([r for r in H.check_402(self._resp(pr=upto)) if r["check"].startswith("P7")][0]["pass"])

    def test_p4_json_number_and_trailing_newline_parity(self):
        # Same verdicts as ts/src/resource.ts: 60.0 is the JSON number 60 (JSON.parse cannot tell them apart), and a
        # trailing newline makes an amount or a network invalid (Python's $ would have matched before it).
        def entry(**kw):
            return dict(self.V2_EVM, accepts=[dict(self.V2_EVM["accepts"][0], **kw)])
        self.assertEqual(fails(H.check_402(self._resp(pr=entry(maxTimeoutSeconds=60.0)))), set())
        wire = json.dumps(self.V2_EVM).replace('"maxTimeoutSeconds": 60', '"maxTimeoutSeconds": 60.0')
        self.assertIn("60.0", wire)
        raw = {"payment-required": base64.b64encode(wire.encode()).decode()}
        self.assertEqual(fails(H.check_402(self._resp(headers=raw))), set())
        for bad in (60.5, 0.0, -60.0, True, "60"):
            self.assertEqual(fails(H.check_402(self._resp(pr=entry(maxTimeoutSeconds=bad)))), {"P4"}, bad)
        for word in (float("nan"), float("inf"), float("-inf")):   # XC-425: no JSON at all, so the header itself can't be read
            self.assertEqual(fails(H.check_402(self._resp(pr=entry(maxTimeoutSeconds=word)))), {"P2"}, word)
        self.assertEqual(fails(H.check_402(self._resp(pr=entry(amount="10000\n")))), {"P4"})
        self.assertEqual(fails(H.check_402(self._resp(pr=entry(network="eip155:84532\n")))), {"P4"})
        self.assertIsNone(S.CAIP2.match("eip155:84532\n"))

    def test_p1_served_without_payment(self):
        self.assertEqual(fails(H.check_402(self._resp(status=200))), {"P1"})

    def test_p2_missing_header(self):
        self.assertEqual(fails(H.check_402(self._resp())), {"P2"})

    def test_p3_p4_p5_field_problems(self):
        pr = json.loads(json.dumps(self.V2_EVM))
        pr["accepts"][0].update({"amount": "0.01", "network": "base-sepolia", "extra": {}})
        self.assertEqual(fails(H.check_402(self._resp(pr=pr))), {"P4", "P5"})
        pr2 = dict(self.V2_EVM, resource=None)
        self.assertIn("P3", fails(H.check_402(self._resp(pr=pr2))))

    def test_p_svm_needs_fee_payer(self):
        pr = {"x402Version": 2, "resource": {"url": "u"}, "accepts": [
            {"scheme": "exact", "network": S.SOLANA_DEVNET, "amount": "1", "asset": S.SOLANA_DEVNET_USDC,
             "payTo": FP, "maxTimeoutSeconds": 60, "extra": {}}]}
        self.assertEqual(fails(H.check_402(self._resp(pr=pr))), {"P5"})

    def test_p_v1_body_graded_as_v1(self):
        body = {"x402Version": 1, "error": "X-PAYMENT header is required", "accepts": [
            {"scheme": "exact", "network": "base-sepolia", "maxAmountRequired": "1000", "asset": "0xabc", "payTo": "0xdef",
             "resource": "https://api.example/x", "description": "d", "maxTimeoutSeconds": 60,
             "extra": {"name": "USDC", "version": "2"}}]}
        self.assertEqual(fails(H.check_402(self._resp(body=json.dumps(body).encode()))), set())

    def test_resource_mode_is_get_only(self):
        seen = []

        def opener(req, timeout):
            seen.append(req.get_method())
            raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", None, io.BytesIO(b"{}"))  # type: ignore[arg-type]
        H.run_resource("https://r.example/paid", opener=opener)
        self.assertEqual(seen, ["GET"])

    def _cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = C.main(list(args))
            except SystemExit as e:
                code = int(e.code or 0)
        return code, out.getvalue(), err.getvalue()

    def test_cli_version_and_help_list_every_mode(self):
        code, out, _ = self._cli("--version")
        self.assertEqual((code, out.strip()), (0, f"x402conf {__version__}"))
        code, out, _ = self._cli("--help")
        self.assertEqual(code, 0)
        for m in ("live", "resource", "offline", "report", "devnet"):
            self.assertIn(m, out)
        self.assertEqual(self._cli("bogus")[0], 2)

    def test_report_fail_on_error_and_fail_closed_on_probe_error(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://127.0.0.1:1/paid", "error": "EADDRINUSE", "results": []}, f)
            self.assertEqual(self._cli("report", "--dir", d)[0], 0)
            code, out, _ = self._cli("report", "--dir", d, "--fail-on-error")
            self.assertEqual(code, 1)
            self.assertIn("RX", json.loads(out)["failed_ids"])
            self.assertEqual(self._cli("report", "--dir", os.path.join(d, "missing"))[0], 2)

    def test_live_auth_usage_error_exits_2(self):
        os.environ[H.AUTH_ENV] = "Bearer x"
        try:
            self.assertEqual(self._cli("live", "https://f.example")[0], 2)
        finally:
            del os.environ[H.AUTH_ENV]

    def _summary(self, d, **want):
        env = {"X402C_DIR": d, "X402C_FAIL": "true", "GITHUB_OUTPUT": os.path.join(d, "out"),
               "GITHUB_STEP_SUMMARY": os.path.join(d, "summary.md")}
        env.update({k: "true" for k in want})
        with contextlib.redirect_stdout(io.StringIO()):
            code = C.action_summary(env)
        return code, open(env["GITHUB_OUTPUT"]).read().strip()

    def test_action_summary_fails_closed_when_the_probe_left_no_results(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._summary(d, X402C_WANT_PROBE=1), (1, "result=fail"))

    def test_action_summary_names_a_probe_that_could_not_be_built(self):
        # The probe step marks a failed build and exits 0 (fail-on-error decides the job); the summary names it.
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "probe-build-failed"), "w").close()
            env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_PROBE": "true", "GITHUB_OUTPUT": os.path.join(d, "out")}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = C.action_summary(env)
            self.assertEqual(code, 1)
            self.assertIn("building the probe failed", out.getvalue())
            self.assertNotIn("the requested run produced no results", out.getvalue())

    def test_a_failed_build_still_honours_fail_on_error_false(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "probe-build-failed"), "w").close()
            env = {"X402C_DIR": d, "X402C_FAIL": "false", "X402C_WANT_PROBE": "true", "GITHUB_OUTPUT": os.path.join(d, "out")}
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(C.action_summary(env), 0)
            self.assertEqual(open(env["GITHUB_OUTPUT"]).read().strip(), "result=fail")

    def test_a_failed_build_beside_last_runs_passing_results_still_fails(self):
        # A reused results directory: last run's resource-server.json passed, this run's build failed. The marker wins:
        # the old file is not this run's result.
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://127.0.0.1:1/p", "results": [{"check": f"R{i} x", "pass": True}
                                                                           for i in range(11)]}, f)
            open(os.path.join(d, "probe-build-failed"), "w").close()
            env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_PROBE": "true", "GITHUB_OUTPUT": os.path.join(d, "out")}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = C.action_summary(env)
            self.assertEqual(code, 1, out.getvalue())
            self.assertIn("building the probe failed", out.getvalue())
            self.assertEqual(open(env["GITHUB_OUTPUT"]).read().strip(), "result=fail")

    def test_a_failed_build_neither_shows_nor_judges_last_runs_probe_file(self):
        # beside the marker: a broken old file is not named as malformed, and a short old file is not 'stopped after N'
        short = {"resource": "http://127.0.0.1:1/p", "results": [{"check": "R1 x", "pass": True}]}
        for old in ('{"results": [', json.dumps(short)):
            with self.subTest(old=old[:20]), tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "resource-server.json"), "w") as f:
                    f.write(old)
                open(os.path.join(d, "probe-build-failed"), "w").close()
                env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_PROBE": "true",
                       "GITHUB_OUTPUT": os.path.join(d, "out"), "GITHUB_STEP_SUMMARY": os.path.join(d, "s.md")}
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(C.action_summary(env), 1)
                errors = [ln for ln in out.getvalue().splitlines() if ln.startswith("::error")]
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("building the probe failed", errors[0])
                self.assertNotIn("R1 x", open(env["GITHUB_STEP_SUMMARY"]).read())

    def test_the_action_clears_the_marker_and_last_runs_probe_results_before_the_build(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "action.yml")) as f:
            action = f.read()
        clear = 'rm -f "$X402C_DIR/probe-build-failed" "$X402C_DIR/resource-server.json"'
        self.assertIn(clear, action)
        # XC-294: the probe ships prebuilt; the marker is cleared before the step looks for it
        self.assertLess(action.index(clear), action.index('probe="$GITHUB_ACTION_PATH/action-dist/dist/src/probe.mjs"'))

    def test_the_action_marks_a_failed_build_and_warns_on_a_failed_report(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "action.yml")) as f:
            action = f.read()
        self.assertIn('touch "$X402C_DIR/probe-build-failed"', action)
        self.assertIn("::warning title=x402 Conformance::the SARIF and JUnit reports", action)
        self.assertNotIn('--junit "$X402C_DIR/junit.xml" || true', action)

    def test_action_summary_reports_unsupported(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://x/paid", "results": [
                    {"check": "R0 unpaid", "pass": False, "status": "unsupported", "detail": {}}]}, f)
            # XC-294 (recorded exception, Sheet C): incomplete, never pass; the job fails only with fail-on-unsupported.
            self.assertEqual(self._summary(d, X402C_WANT_PROBE=1), (0, "result=incomplete"))
            os.remove(os.path.join(d, "out"))
            self.assertEqual(self._summary(d, X402C_WANT_PROBE=1, X402C_FAIL_ON_UNSUPPORTED=1), (1, "result=incomplete"))

    def test_action_summary_passes_complete_results(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://x/paid", "results": [
                    {"check": f"R{i} ok", "pass": True, "status": "pass", "detail": {}} for i in range(11)]}, f)
            self.assertEqual(self._summary(d, X402C_WANT_PROBE=1), (0, "result=pass"))

    def test_action_summary_counts_r14_apart_from_r0_r10(self):
        r = lambda c, ok=True: {"check": f"{c} x", "pass": ok, "status": "pass" if ok else "fail", "detail": {}}  # noqa: E731
        for results, want in (([r(f"R{i}") for i in range(11)] + [r("R14")], (0, "result=pass")),
                              ([r(f"R{i}") for i in range(11)] + [r("R14", False)], (1, "result=fail")),
                              ([r(f"R{i}") for i in range(10)] + [r("R14")], (1, "result=fail"))):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "resource-server.json"), "w") as f:
                    json.dump({"resource": "http://x/paid", "results": results}, f)
                self.assertEqual(self._summary(d, X402C_WANT_PROBE=1), want, [x["check"] for x in results])


class Funnel(unittest.TestCase):
    """The shared report, the via tag and the opt-in corpus case, as in ts/src/report.ts and ts/src/corpus.ts."""

    def test_anonymise_matches_the_typescript_fixture(self):
        with open(os.path.join(ROOT, "corpus/fixtures/anonymise-input.json")) as f:
            i = json.load(f)
        with open(os.path.join(ROOT, "corpus/fixtures/anonymise-expected.json")) as f:
            expected = json.load(f)
        case = C.anonymise(i["report"], i["stack"])
        self.assertEqual(case, expected)
        text = json.dumps(case)
        for leak in ("seller", "9xQeWvG8", "0x209693", "10.1.2.3", "key=abc", "https://"):
            self.assertNotIn(leak, text)

    def test_via_and_user_agent(self):
        self.assertEqual(H.via({}), "cli-py")
        self.assertEqual(H.via({"X402CONF_VIA": "pytest"}), "pytest")
        self.assertEqual(H.via({"X402CONF_VIA": "evil; rm -rf"}), "cli-py")
        self.assertEqual(H.user_agent({"X402CONF_VIA": "docker"}),
                         f"x402-conformance/{__version__} (+https://github.com/atsp-protocol/x402-conformance; via=docker)")

    def test_report_and_share_url(self):
        ok = C.make_report("resource-402", "http://127.0.0.1:1/paid", [{"check": "P1 x", "pass": True}], via="pytest")
        self.assertEqual(ok["schema"], "x402-conformance.report/1")
        self.assertEqual(ok["summary"], {"checks": 1, "failed": 0, "failed_ids": [], "unsupported": False})
        self.assertIsNone(C.share_url(C.anonymise(ok)))
        self.assertIn("Add the badge", C.funnel_footer(ok))
        bad = C.make_report("resource-402", "https://x.example.com/p", [{"check": "P5 x", "pass": False, "detail": {}}])
        link = C.share_url(C.anonymise(bad, {"framework": "fastapi"}))
        assert link is not None
        self.assertTrue(link.startswith("https://github.com/atsp-protocol/x402-conformance/issues/new?template=corpus-case.yml"))
        self.assertIn("checks=P5", link)
        self.assertIn("--share", C.funnel_footer(bad))

    def test_resource_share_writes_the_case_and_sends_nothing(self):
        def opener(req, timeout):
            self.assertIn("via=cli-py", req.get_header("User-agent"))
            raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", {}, io.BytesIO(b"not json"))  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            out, err = io.StringIO(), io.StringIO()
            try:
                with mock_opener(opener) as calls, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = C.main(["resource", "http://127.0.0.1:9/paid", "--share"])
            finally:
                os.chdir(cwd)
            # XC-142: the run went through the mock (one unpaid GET), so nothing reached 127.0.0.1:9
            self.assertEqual(calls, ["http://127.0.0.1:9/paid"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["via"], "cli-py")
            with open(os.path.join(d, "x402-conformance-case-resource-402-1.json")) as f:
                case = json.load(f)
            self.assertEqual(case["failed_ids"], ["P2"])
            self.assertEqual(case["target"], "loopback")
            self.assertIn("nothing was sent", err.getvalue())
            self.assertIn("issues/new?template=corpus-case.yml", err.getvalue())


@contextlib.contextmanager
def mock_opener(opener):
    """Replace the opener the suite sends with when no opener is passed (pacing.urlopen_no_redirect, XC-142) and
    urllib.request.urlopen, and count the calls, so a test can assert its mock was reached and nothing was sent."""
    import urllib.request

    from x402conf import pacing

    calls = []

    def counted(*a, **kw):
        calls.append(a[0].full_url if a and hasattr(a[0], "full_url") else a[0] if a else None)
        return opener(*a, **kw)

    real, real_nr = urllib.request.urlopen, pacing.urlopen_no_redirect
    urllib.request.urlopen = counted  # type: ignore[assignment]
    pacing.urlopen_no_redirect = counted  # type: ignore[assignment]
    try:
        yield calls
    finally:
        urllib.request.urlopen = real  # type: ignore[assignment]
        pacing.urlopen_no_redirect = real_nr  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
