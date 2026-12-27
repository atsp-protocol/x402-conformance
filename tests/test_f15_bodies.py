"""XC-476: F15 sends what ended a service: no payment at all, an empty payload, an empty authorization, and a caller that
hangs up in the middle of its body. Until now a service that ends on one of them passed, because it was never asked."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from typing import Any

from tests.test_facilitator_command import by_id, checked

from x402conf import harness as H
from x402conf import mock as M
from x402conf import spec as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENDS = ("ends_on_null", "ends_on_empty_payload", "ends_on_empty_authorization", "ends_on_cut")
IN_PROCESS = {"ends_on_null_payment": "null_payment", "ends_on_empty_authorization": "empty_authorization"}
BEFORE = ("non_object", "empty_object", "authorization_less")
WORDS = ("F15 a non-object, empty-object or authorization-less payload is refused in a structured way (HTTP 400 or 422, "
         "or isValid false with a reason, which is recorded), never an HTTP 5xx and never an uncaught exception (V2 9)")


def f15(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return next(x for x in rows if str(x["check"]).startswith("F15 "))


class Bodies(unittest.TestCase):
    def test_a_service_that_ends_on_one_of_the_four_bodies_fails_f15(self) -> None:
        # the facilitator command: four services, each ends on ONE of the four bodies
        said = {}
        for fault in ENDS:
            with self.subTest(fault):
                code, d = checked(fault)
                said[fault] = by_id(d)["F15"]
                self.assertEqual((code, said[fault]["status"]), (1, "fail"), said[fault]["detail"].get("error"))
        null = said["ends_on_null"]["detail"]
        first = null["cases"]["non_object /verify"]["why"]
        self.assertTrue(first.startswith("isValid false"), "it refused what F15 sent before")
        self.assertIn("null_payment /verify", null["error"])
        cut = said["ends_on_cut"]["detail"]
        self.assertEqual(cut["error"], "after it the service no longer answered /supported: cut_off /verify, cut_off /settle")
        self.assertIs(cut["cases"]["cut_off /verify"]["answers_after_it"], False)
        # offline, in process, where ending is an exception: the two bodies that can be handed to a library
        for build, body in IN_PROCESS.items():
            with self.subTest(build):
                r = f15(H.check_safety(M.FAULTS[build](), M.vectors()))
                self.assertFalse(r["pass"], r)
                self.assertEqual([k for k, v in r["detail"].items() if v.get("verdict") != "pass"], [body])
                for old in BEFORE:
                    self.assertEqual(r["detail"][old]["verdict"], "pass", f"{build} refuses {old} as it should")

    def test_a_sound_service_that_is_busy_or_paced_is_never_failed(self) -> None:
        # ANY answer to the look says that the service is up; gone is no answer at all. A service that answers every third
        # look with 503 passes; one that wants a slower pace is not judged, in the words it gets for a body.
        code, d = checked("busy_look")
        busy = by_id(d)["F15"]
        self.assertEqual((code, busy["status"]), (0, "pass"), busy["detail"].get("error"))
        _, d = checked("paces_the_look")
        paced = by_id(d)["F15"]
        self.assertNotEqual(paced["status"], "fail", paced["detail"])
        self.assertIn("wants a slower pace (429)", json.dumps(paced["detail"]))

    def test_the_sound_service_and_the_reference_pass(self) -> None:
        code, d = checked("")
        sound = by_id(d)["F15"]
        self.assertEqual((code, sound["status"]), (0, "pass"), sound["detail"])
        cases = sound["detail"]["cases"]
        self.assertEqual(sorted({k.split(" ")[0] for k in cases}), sorted([*BEFORE, "cut_off", *IN_PROCESS.values()]))
        self.assertEqual([cases[f"cut_off {p}"] for p in ("/verify", "/settle")], [{"answers_after_it": True}] * 2)
        ref = f15(H.check_safety(M.Reference(), M.vectors()))
        self.assertTrue(ref["pass"], ref)
        self.assertEqual(list(ref["detail"]), [*BEFORE, *IN_PROCESS.values()])
        for name, got in ref["detail"].items():
            self.assertEqual((got["verdict"], got["reason"]), ("pass", "invalid_payload"), name)
        # the offline command runs the same list: the reference passes F15 there, and each of the two builds is caught by it
        r = subprocess.run([sys.executable, "-m", "x402conf", "offline", "--json"], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}, timeout=280)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        runs = json.loads(r.stdout[r.stdout.index("{"):])["results"]
        self.assertTrue(f15(runs["reference"])["pass"])
        for build in IN_PROCESS:
            self.assertFalse(f15(runs[build])["pass"], build)


class Catalogue(unittest.TestCase):
    def test_the_builds_are_named_and_no_published_text_changed(self) -> None:
        entry = S.CATALOG["F15"]
        before = ["fault:http_500_non_object", "fault:http_500_empty", "fault:http_500_no_authorization"]
        warned = "py:tests.test_facilitator_command.Faults.test_a_nonce_that_a_false_signature_uses_up_is_a_warning_in_f15"
        self.assertEqual(entry["faulty"], [*before, *(f"fault:{b}" for b in IN_PROCESS), warned])
        for name in entry["faulty"][:-1]:
            self.assertIn(name.split(":", 1)[1], M.FAULTS)
        was = json.loads(subprocess.run(["git", "show", "v2.1.0:agent/catalog.json"], cwd=ROOT, capture_output=True, text=True,
                                        check=True).stdout)
        with open(os.path.join(ROOT, "agent", "catalog.json"), encoding="utf-8") as f:
            now = json.load(f)
        old, new = (next(c for c in doc["checks"] if c["id"] == "F15") for doc in (was, now))
        for member in ("id", "title", "profile", "basis", "property", "family", "first_release"):
            self.assertEqual(new.get(member), old.get(member), member)
        added = sorted(set(new["faulty_builds"]) - set(old["faulty_builds"]))
        self.assertEqual(added, sorted([*(f"fault:{b}" for b in IN_PROCESS), warned]))
        self.assertEqual(H.F15, WORDS)


if __name__ == "__main__":
    unittest.main()
