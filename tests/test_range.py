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
