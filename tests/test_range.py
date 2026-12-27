"""The Range: every case trips the check it names, the index lists them, and the routes are bounded."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from x402conf import cli as C
from x402conf import harness as H
from x402conf import range as RG


class Range(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = RG.server(0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path: str) -> tuple[int, bytes]:
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.read()

    def test_the_index_lists_every_case_with_a_command(self) -> None:
        _, raw = self.get("/range")
        doc = json.loads(raw)
        self.assertEqual({c["id"] for c in doc["cases"]}, set(RG.BY_ID))
        for c in doc["cases"]:
            self.assertTrue(c["command"], c["id"])
            self.assertTrue(c["url"].startswith(self.base), c["id"])

    def test_every_p_case_trips_the_check_it_names(self) -> None:
        for case in (c for c in RG.CASES if c.kind == "p"):
            run = H.run_resource(f"{self.base}/range/{case.id}")
            got = {c["check"].split()[0]: c for c in run["checks"]}
            self.assertIn(case.id, got, case.id)
            self.assertFalse(got[case.id]["pass"], f"{case.id} should fail: {got[case.id]}")

    def test_every_warning_a_case_shows_is_one_its_entry_names(self) -> None:
        # The Range's Solana offers name two dead addresses on purpose, and the suite warns of both. The index says so in
        # one sentence, each case names what stands beside its one fault, and what a run SHOWS is held against that here:
        # a warning the entry does not name fails, and so does a named one that the run does not show.
        _, raw = self.get("/range")
        index = json.loads(raw)
        self.assertEqual(index["warnings_by_design"], RG.WARNS_BY_DESIGN)
        for part in ("P4, because its pay-to is the zero address of Solana", "P5, because its fee payer is the System "
                     "Program's address", "P4, because its pay-to is the burn address 0x...dEaD", "dead on purpose",
                     "never meant to be paid"):
            self.assertIn(part, index["warnings_by_design"])
        entries = {c["id"]: c for c in index["cases"]}
        shown_somewhere = False
        for case in (c for c in RG.CASES if c.kind == "p"):
            with self.subTest(case=case.id):
                run = H.run_resource(f"{self.base}/range/{case.id}")
                shown = {w["check"] for w in C.warnings_of(run["checks"])}
                own = {case.id} if "(warning)" in case.expected else set()   # a case whose one fault IS a warning
                self.assertEqual(shown - own, set(entries[case.id]["warns"]), f"{case.id} shows {sorted(shown)}")
                self.assertEqual(entries[case.id]["warns"], list(case.warns))
                if case.warns:
                    shown_somewhere = True
                    two = len(case.warns) == 2
                    self.assertTrue(entries[case.id]["expected"].endswith(
                        "; beside it P4 and P5 warn, by design" if two else "; beside it P4 warns, by design"))
                    # the closing line of that run counts what the entry promised, beside a failure or, where the case's one
                    # fault is itself a warning, with it
                    report = C.make_report("resource-402", run["target"], run["checks"], via="cli-py")
                    self.assertIn(f"No badge: 2 warnings stand (P4, {case.id}), each in its line above." if own else
                                  "Beside it: 2 warnings stand (P4, P5), each in its line above." if two else
                                  "Beside it: 1 warning stands (P4), in its line above.", C.funnel_footer(report))
                else:
                    self.assertEqual(entries[case.id]["expected"], case.expected)
                if own:   # nobody is asked to share a failure where none is
                    report = C.make_report("resource-402", run["target"], run["checks"], via="cli-py")
                    self.assertNotIn("Share this failure", C.funnel_footer(report))
        self.assertTrue(shown_somewhere)
        # a facilitator's answer offers no payment: no case of that kind names or shows a warning
        for case in (c for c in RG.CASES if c.kind == "s"):
            _, supported = self.get(f"/range/{case.id}/supported")
            self.assertEqual((C.warnings_of(H.check_supported(json.loads(supported))), case.warns), ([], ()), case.id)

    def test_every_s_case_trips_the_check_it_names(self) -> None:
        for case in (c for c in RG.CASES if c.kind == "s"):
            _, raw = self.get(f"/range/{case.id}/supported")
            got = {c["check"].split()[0]: c for c in H.check_supported(json.loads(raw))}
            self.assertIn(case.id, got, case.id)
            self.assertFalse(got[case.id]["pass"], f"{case.id} should fail: {got[case.id]}")

    def test_an_s_case_permalink_points_at_its_supported(self) -> None:
        _, raw = self.get("/range/S2")
        self.assertEqual(json.loads(raw)["supported"], f"{self.base}/range/S2/supported")

    def test_the_live_path_the_index_advertises(self) -> None:
        """For each S case, the command the index advertises ('x402conf live <base>/range/<id>') reaches the broken
        /supported and its check fails: run_live is what 'x402conf live' runs."""
        _, raw = self.get("/range")
        for c in json.loads(raw)["cases"]:
            if c["command"][1] != "live":
                continue
            run = H.run_live(c["command"][2])
            got = {x["check"].split()[0]: x for x in run["checks"]}
            self.assertIn(c["id"], got, c["id"])
            self.assertFalse(got[c["id"]]["pass"], f"{c['id']} should fail through the live path: {got[c['id']]}")

    def test_a_fixed_base_ignores_the_host_header(self) -> None:
        srv = RG.server(0, base="https://range.example")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            req = urllib.request.Request(f"http://127.0.0.1:{port}/range",
                                         headers={"Host": "evil.example", "X-Forwarded-Proto": "gopher"})
            doc = json.loads(urllib.request.urlopen(req, timeout=10).read())
            self.assertEqual(doc["base"], "https://range.example")
            self.assertTrue(all(c["url"].startswith("https://range.example/range/") for c in doc["cases"]))
            req = urllib.request.Request(f"http://127.0.0.1:{port}/range/P4", headers={"Host": "evil.example"})
            try:
                urllib.request.urlopen(req, timeout=10)
            except urllib.error.HTTPError as e:
                raw = e.read() + str(e.headers).encode()
            self.assertNotIn(b"evil.example", raw)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_binds_loopback_by_default(self) -> None:
        srv = RG.server(0)
        try:
            self.assertEqual(srv.server_address[0], "127.0.0.1")
        finally:
            srv.server_close()

    def test_an_unknown_case_is_404_and_a_p_case_has_no_supported(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/range/Z9")
        self.assertEqual(e.exception.code, 404)
        e.exception.close()
        with self.assertRaises(urllib.error.HTTPError) as e2:
            self.get("/range/P3/supported")
        e2.exception.close()


if __name__ == "__main__":
    unittest.main()
