"""The Range: every case trips the check it names, the index lists them, and the routes are bounded."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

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
