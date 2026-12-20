"""XC-298: conformance.yml's type client runs the client kind (XC-172) on the project's own client package, with no
network, no key and no network choice from the caller, and lists nothing."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import maintainer_run as MR  # noqa: E402


class ClientMode(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="x402-client-")
        self.addCleanup(shutil.rmtree, self.root, True)
        pkg = os.path.join(self.root, "project", "kit")
        os.makedirs(pkg)
        json.dump({"name": "fetch-kit", "version": "0.1.0"}, open(os.path.join(pkg, "package.json"), "w"))
        self.plans: list[dict] = []

    def runner(self, plan: dict, version: str, private: Path) -> dict:
        self.plans.append({**plan, "version": version})
        return {"results": [{"check": "C1", "pass": True}, {"check": "C3", "pass": True}]}

    def self_run(self, kind: str = "client", env: dict | None = None, out: str = "x402run") -> int:
        return MR.self_run(["package", "--row", "example-kit", "--base", "project", "--path", "kit", "--type", kind,
                            "--runtime", "node", "--start", "node run.mjs", "--port", "4020", "--out", out,
                            "--root", self.root], {"RUNNER_TEMP": self.root, **(env or {})},
                           client_runner=self.runner)

    def test_type_client_runs_the_client_kind_with_no_network(self) -> None:
        self.assertEqual(self.self_run(), 0)
        self.assertEqual(len(self.plans), 1, "the client kind ran once")
        plan = self.plans[0]
        self.assertEqual(Path(plan["dir"]).resolve(), Path(self.root, "project", "kit").resolve())
        self.assertEqual((plan["registry"], plan["version"]), ("npm", "0.1.0"))
        self.assertIn(plan["network"], MR.CLIENT_NETWORKS)
        cmd = MR.client_docker_cmd("image")
        self.assertEqual(cmd[cmd.index("--network") + 1], "none", "the only run has no network at all")
        doc = json.load(open(os.path.join(self.root, "x402run", "run.json")))
        self.assertEqual(doc["type"], "client")
        self.assertEqual(doc["consent"], {}, "a client run lists nothing")
        self.assertEqual(doc["results"]["client"], [{"check": "C1", "pass": True}, {"check": "C3", "pass": True}])

    def test_a_client_run_takes_its_run_command_and_no_key_from_the_caller(self) -> None:
        self.assertEqual(self.self_run(), 0)
        plan = self.plans[0]
        self.assertEqual(plan["run"], ["node", "run.mjs"], "the run words are --start")
        self.assertNotIn("key", json.dumps(MR.client_run_plan(plan)).lower(), "plan.json carries no key")
        for name in ("X402_CLIENT_KEY", "X402_CLIENT_NETWORK"):
            with self.subTest(env=name):
                self.plans.clear()
                self.assertEqual(self.self_run(env={name: "x"}, out=f"o-{name}"), 2, "a caller's key or network is refused")
                self.assertEqual(self.plans, [], "nothing ran")
                self.assertFalse(os.path.exists(os.path.join(self.root, f"o-{name}")))

    def test_a_type_other_than_server_facilitator_or_client_is_refused(self) -> None:
        for kind in ("wallet", "sdk", "CLIENT", ""):
            with self.subTest(kind=kind):
                self.assertEqual(self.self_run(kind=kind, out=f"o-{kind or 'empty'}"), 2)
        self.assertEqual(self.plans, [], "nothing ran")


    def test_a_self_run_reports_a_failing_check_where_a_maintainer_run_lists_nothing(self) -> None:
        out = {"results": [{"check": "C1 pays", "status": "pass", "pass": True},
                           {"check": "C3 v2", "status": "pass", "pass": True},
                           {"check": "C5 no offer as content", "status": "fail", "pass": False}]}
        plan = {"returns_response": False, "max_amount_atomic": None}
        private = Path(self.root)
        self.assertIsNone(MR.client_results(out, plan, private), "a maintainer run lists only a passing client")
        got = MR.client_results(out, plan, private, require_listable=False)
        self.assertEqual([(r["check"], r["pass"]) for r in got], [("C1", True), ("C3", True), ("C5", False)])


if __name__ == "__main__":
    unittest.main()
