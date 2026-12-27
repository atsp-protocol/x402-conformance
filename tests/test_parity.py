"""XC-56: the cross-SDK parity oracle.

    PYTHONPATH=src python3 -m unittest -v tests.test_parity.Report       the report, offline and fast
    PYTHONPATH=src python3 -m unittest -v tests.test_parity.NoNetwork    every harness, with loopback recorders
    PYTHONPATH=src python3 -m unittest -v tests.test_parity.FaultsCaught each fault-injected harness is a divergence

Report checks tools/parity_report.py on small hand-made runs: a complete run validates, and each way a run can be
incomplete, off the pin, online or tampered with is refused. NoNetwork and FaultsCaught run the real harnesses
against the pinned SDK libraries.
"""
import base64
import copy
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from parity_report import (  # noqa: E402
    anchor_problems,
    coverage_problems,
    divergences,
    evidence_problems,
    run_problems,
    vector_problems,
    write_evidence,
)

SDKS = ("ts", "python", "go")

PIN = "6b6ee91fee027b540faabcb25774e73851006c3b"
CHECKS = [{"id": "F1", "anchor": {"spec_file": "specs/x402-specification-v2.md"}}, {"id": "R24", "anchor": None}]
DOC = {"schema": "x402conf.parity-vectors/1", "vectors": [
    {"id": "v-array", "target": "verify", "tags": ["malformed", "F15"], "anchor": "F1", "profile": "normative",
     "input": {"payload": [1, 2]}, "expect": {"isValid": False, "invalidReason": ["invalid_payload"], "threw": False}},
    {"id": "v-header", "target": "paid-route", "tags": ["status-mapping"], "anchor": "R24", "profile": "security-profile",
     "input": {"header": "%%%"}, "expect": {"status": [400, 402], "content_type": "application/json", "threw": False}},
]}


def result(vector: str, sdk: str, **kw: object) -> dict:
    base = {"vector": vector, "sdk": sdk, "status": None, "content_type": None, "isValid": None,
            "invalidReason": None, "threw": False, "error": None}
    return {**base, **kw}


def good_run() -> dict:
    res = []
    for sdk in ("ts", "python"):
        res.append(result("v-array", sdk, isValid=False, invalidReason="invalid_payload"))
        res.append(result("v-header", sdk, status=402, content_type="application/json; charset=utf-8"))
    return {"schema": "x402conf.parity-run/1", "pin": PIN, "offline": True, "fault": None,
            "sdks": {"ts": {"version": "2.28.0"}, "python": {"version": "2.25.0"}},
            "network": {"outbound_connections": 0, "signer_writes": 0, "signer_reads": 3}, "results": res}


class Report(unittest.TestCase):
    def test_a_complete_offline_run_at_the_pin_validates(self) -> None:
        self.assertEqual(run_problems(good_run(), DOC, PIN), [])
        self.assertEqual(divergences(good_run(), DOC), [])

    def test_each_incomplete_or_off_pin_run_is_refused(self) -> None:
        cases = {
            "pin": lambda r: r.update(pin="0" * 40),
            "not offline": lambda r: r.update(offline=False),
            "outbound connections": lambda r: r["network"].update(outbound_connections=1),
            "asked to write": lambda r: r["network"].update(signer_writes=1),
            "expected exactly one": lambda r: r["results"].pop(),
            "threw is not a boolean": lambda r: r["results"][0].update(threw="no"),
            "not a vector or SDK": lambda r: r["results"].append(result("v-other", "ts")),
        }
        for want, spoil in cases.items():
            r = copy.deepcopy(good_run())
            spoil(r)
            got = run_problems(r, DOC, PIN)
            self.assertTrue(any(want in p for p in got), (want, got))

    def test_a_version_off_the_pin_is_refused(self) -> None:
        pins = {"sdks": {"ts": {"version": "2.28.0"}, "python": {"version": "2.24.0"}}}
        self.assertTrue(any("python" in p and "2.24.0" in p for p in run_problems(good_run(), DOC, PIN, pins)))

    def test_a_divergence_from_the_expected_outcome_names_the_vector_and_anchor(self) -> None:
        r = good_run()
        r["results"][0].update(isValid=True, invalidReason=None)
        got = [d for d in divergences(r, DOC) if d["kind"] == "expected"]
        self.assertTrue(got)
        self.assertEqual({(d["vector"], d["anchor"], d["sdk"]) for d in got}, {("v-array", "F1", "ts")})

    def test_sdks_that_disagree_with_each_other_are_a_cross_sdk_divergence(self) -> None:
        r = good_run()
        r["results"][1].update(status=500)
        cross = [d for d in divergences(r, DOC) if d["kind"] == "cross-sdk"]
        self.assertEqual([(d["vector"], d["field"]) for d in cross], [("v-header", "status")])
        self.assertEqual(cross[0]["observed"], {"ts": 500, "python": 402})

    def test_coverage_and_anchors(self) -> None:
        self.assertEqual(vector_problems(DOC), [])
        self.assertEqual(coverage_problems(DOC, ["malformed", "F15", "status-mapping"]), [])
        self.assertEqual(coverage_problems(DOC, ["wildcard-network"]), ["no vector is tagged wildcard-network"])
        self.assertEqual(anchor_problems(DOC, CHECKS), [])
        bad = copy.deepcopy(DOC)
        bad["vectors"][0]["anchor"] = "R24"  # a check with no spec anchor, on a vector not labelled security-profile
        self.assertEqual(len(anchor_problems(bad, CHECKS)), 1)

    def test_evidence_round_trips_and_a_changed_byte_is_caught(self) -> None:
        d = tempfile.mkdtemp()
        out = write_evidence(good_run(), DOC, d)
        self.assertEqual(os.path.basename(out), PIN)
        self.assertEqual(evidence_problems(d, DOC), [])
        p = os.path.join(out, "run.json")
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        doc["results"][0]["isValid"] = True
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
        self.assertTrue(any("hash does not match" in x for x in evidence_problems(d, DOC)))


def vectors() -> dict:
    with open(os.path.join(ROOT, "docs", "parity", "vectors.json"), encoding="utf-8") as f:
        return json.load(f)


# XC-174: each x402conf parity run first installs and builds the three harnesses (npm ci and tsc in
# ts/parity-harness, go build of examples/go/parity), then drives them. The first run in this module does all of it,
# as a user's run does. The later runs (the faults and the outbound probe) start the same CLI through _REUSE, which
# skips only those three install and build commands when the files the first run built are there; the harness
# commands, the drive, the faults and the report are the real ones. No test here is about the install.
_PREPARED = False
_REUSE = r"""
import os, sys
from x402conf.parity import runner
real = runner._run
BUILT = {("npm", "ci"): "ts/parity-harness/node_modules", ("npx", "tsc"): "ts/parity-harness/dist/src/harness.js"}


def _run(cmd, cwd, env=None):
    key = tuple(cmd[:2])
    if key in BUILT and os.path.exists(os.path.join(os.environ["X402_PARITY_ROOT"], BUILT[key])):
        return
    if key == ("go", "build") and "-o" in cmd and os.path.exists(cmd[cmd.index("-o") + 1]):
        return
    real(cmd, cwd, env)


runner._run = _run
from x402conf import cli
sys.exit(cli.main(["parity", *sys.argv[1:]]))
"""


_RUNS: dict[tuple[str, bool], str] = {}


def _one_run(fault: str, probe: bool, reuse: bool) -> str:
    out = os.path.join(tempfile.mkdtemp(), "run.json")
    with open(os.path.join(ROOT, "docs", "parity", "pin"), encoding="utf-8") as f:
        pin = f.read().strip()
    args = ["--sdk", ",".join(SDKS), "--upstream-pin", pin, "--offline",
            "--out", out] + (["--fault", fault] if fault else []) + (["--probe-outbound"] if probe else [])
    head = [sys.executable, "-c", _REUSE] if reuse else [sys.executable, "-m", "x402conf", "parity"]
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"), X402_PARITY_ROOT=ROOT)
    p = subprocess.run(head + args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    if p.returncode:
        raise AssertionError(f"x402conf parity exited {p.returncode}: {p.stderr[-1500:]}")
    return out


def real_run(fault: str = "", probe: bool = False) -> str:
    """One x402conf parity run against the three pinned libraries; the path of its run file. The first call makes the
    plain run in full (install, build, drive), as a user's run does; the runs the tests use with a fault or the
    outbound probe then go in parallel through _REUSE (no install or build; each run has its own loopback double on
    an ephemeral port and its own harness processes), and every run is made once per module."""
    global _PREPARED
    if not _PREPARED:
        _RUNS[("", False)] = _one_run("", False, reuse=False)
        _PREPARED = True
        from concurrent.futures import ThreadPoolExecutor
        wanted = [(f, False) for f in FAULT_PATHS] + [("", True)]
        with ThreadPoolExecutor(max_workers=len(wanted)) as pool:
            futs = {k: pool.submit(_one_run, k[0], k[1], True) for k in wanted}
        for k, fu in futs.items():
            _RUNS[k] = fu.result()
    key = (fault, probe)
    if key not in _RUNS:
        _RUNS[key] = _one_run(fault, probe, reuse=True)
    return _RUNS[key]


def load_run(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def outcomes(run: dict) -> dict:
    return {(r["vector"], r["sdk"]): {k: r[k] for k in ("status", "content_type", "isValid", "invalidReason", "threw")}
            for r in run["results"]}


class StaleCache(unittest.TestCase):
    """A cached Python venv whose interpreter no longer starts is rebuilt, not reused (it failed AC02/AC03 on a machine
    whose base Python had been upgraded away)."""

    def test_a_venv_whose_interpreter_cannot_start_is_not_reused(self) -> None:
        from x402conf.parity.runner import venv_runs

        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(venv_runs(os.path.join(d, "bin", "python")))      # missing
            bad = os.path.join(d, "bin", "python")
            os.makedirs(os.path.dirname(bad))
            with open(bad, "w") as f:                                          # present, but it cannot start
                f.write("#!/bin/sh\nexit 134\n")
            os.chmod(bad, 0o755)
            self.assertFalse(venv_runs(bad))
            self.assertTrue(venv_runs(sys.executable))                         # a working interpreter is reused

    @unittest.skipIf(os.name == "nt", "Windows copies it, as `python -m venv` does there")
    def test_the_interpreter_of_a_kept_venv_is_linked_and_not_copied(self) -> None:
        """A copy of uv's interpreter on macOS doesn't start: it looks for its library beside itself."""
        from unittest import mock

        from x402conf.parity import runner

        with tempfile.TemporaryDirectory() as d, mock.patch.object(runner, "_run"):
            py = runner.kept_venv(os.path.join(d, "kept"), [], d)
            self.assertTrue(any(os.path.islink(os.path.join(os.path.dirname(py), n)) and not os.path.realpath(
                os.path.join(os.path.dirname(py), n)).startswith(os.path.realpath(d)) for n in os.listdir(os.path.dirname(py))))

    def test_a_venv_whose_install_failed_is_made_again(self) -> None:
        """Its interpreter starts and has none of the packages: without a network once, it stayed so for good."""
        from unittest import mock

        from x402conf.parity import runner

        with tempfile.TemporaryDirectory() as d:
            where = os.path.join(d, "kept")
            with mock.patch.object(runner, "_run", side_effect=RuntimeError("no network")), self.assertRaises(RuntimeError):
                runner.kept_venv(where, ["--requirement", "pins"], d)
            self.assertTrue(runner.venv_runs(os.path.join(where, "bin", "python")))
            with mock.patch.object(runner, "_run") as again:
                py = runner.kept_venv(where, ["--requirement", "pins"], d)
                self.assertEqual((again.call_count, again.call_args.args[0][0], again.call_args.args[0][-1]), (1, py, "pins"))
                self.assertEqual(runner.kept_venv(where, ["--requirement", "pins"], d), py)
                self.assertEqual(again.call_count, 1, "a whole one is kept")

    def test_prepare_rebuilds_a_cached_venv_whose_interpreter_cannot_start_and_reuses_one_that_starts(self) -> None:
        from unittest import mock

        from x402conf.parity import runner

        pins = {"sdks": {"python": {"package": "x402", "version": "0.0.0"}}}
        for broken in (True, False):
            with tempfile.TemporaryDirectory() as cache, self.subTest(broken=broken):
                env_dir = os.path.join(cache, "python-x402-0.0.0")
                py = os.path.join(env_dir, "bin", "python")
                os.makedirs(os.path.dirname(py))
                if broken:
                    with open(py, "w") as f:                                   # present, but it cannot start
                        f.write("#!/bin/sh\nexit 134\n")
                    os.chmod(py, 0o755)
                else:
                    os.symlink(sys.executable, py)                             # a cached venv that starts, and is whole
                    open(os.path.join(env_dir, ".installed"), "w").close()
                built, ran = [], []

                class Builder:
                    def __init__(self, _built: list = built, **kw: object) -> None:
                        _built.append(kw)

                    def create(self, d: str, _built: list = built) -> None:
                        _built.append(d)

                with mock.patch.object(runner.venv, "EnvBuilder", Builder), \
                        mock.patch.object(runner, "_run", lambda cmd, cwd, env=None, _ran=ran: _ran.append(cmd)):
                    cmd = runner.prepare("python", ROOT, cache, pins)
                self.assertEqual(cmd[0], py)
                if broken:
                    self.assertEqual(built, [{"with_pip": True, "clear": True, "symlinks": os.name != "nt"}, env_dir])
                    self.assertEqual(len(ran), 1)
                    self.assertIn("x402==0.0.0", ran[0])
                else:
                    self.assertEqual((built, ran), ([], []))


class NoNetwork(unittest.TestCase):
    """Each harness drives only library entry points, and nothing leaves the box."""

    def test_a_run_opens_no_connection_off_loopback_and_asks_the_signer_for_no_write(self) -> None:
        run = load_run(real_run())
        self.assertEqual(sorted(run["sdks"]), sorted(SDKS))
        for sdk, meta in run["sdks"].items():
            self.assertEqual(meta["outbound_attempts"], 0, sdk)
            self.assertEqual(meta["signer_writes"], 0, sdk)
        self.assertEqual(run_problems(run, vectors(), run["pin"]), [])

    def test_the_only_service_contacted_is_the_loopback_double_and_never_for_verify_or_settle(self) -> None:
        calls = load_run(real_run())["network"]["facilitator_double_calls"]
        self.assertTrue(set(calls) <= {"/supported"}, calls)

    def test_each_guard_counts_and_refuses_a_probe_off_loopback(self) -> None:
        run = load_run(real_run(probe=True))
        for sdk, meta in run["sdks"].items():
            self.assertEqual(meta["outbound_attempts"], 1, sdk)
        self.assertTrue(any("outbound connections recorded" in p for p in run_problems(run, vectors(), run["pin"])))


# The vectors each fault's path covers.
FAULT_PATHS = {
    "status": lambda v: v["target"] == "paid-route",
    "swallow-reason": lambda v: v["target"] == "verify",
    "wildcard-network": lambda v: bool({"wildcard-network", "unregistered-network"} & set(v["tags"])),
}


class FaultsCaught(unittest.TestCase):
    """A fault on one path is reported as a divergence, with its vector id and anchor, for every SDK."""

    def path(self, fault: str) -> set:
        return {v["id"] for v in vectors()["vectors"] if FAULT_PATHS[fault](v)}

    def test_each_fault_is_reported_for_every_sdk_with_vector_and_anchor(self) -> None:
        # Only divergences the control run does not have count: the stock libraries already diverge on some of these
        # vectors, and a fault that changed nothing must not pass. The Python library already matches the eip155
        # family from one registration, so its wildcard fault changes nothing; the next test asserts exactly that.
        doc = vectors()
        key = functools.partial(json.dumps, sort_keys=True)
        base = {key(d) for d in divergences(load_run(real_run()), doc)}
        for fault in FAULT_PATHS:
            ds = [d for d in divergences(load_run(real_run(fault)), doc)
                  if d["vector"] in self.path(fault) and key(d) not in base]
            for sdk in SDKS:
                if fault == "wildcard-network" and sdk == "python":
                    continue
                mine = [d for d in ds if d.get("sdk") == sdk or (d["kind"] == "cross-sdk" and sdk in d["observed"])]
                self.assertTrue(mine, (fault, sdk))
                self.assertTrue(all(d["vector"] and d["anchor"] for d in mine), (fault, sdk))

    def test_status_and_swallow_reason_change_every_sdk_on_their_path_only(self) -> None:
        base = outcomes(load_run(real_run()))
        for fault in ("status", "swallow-reason"):
            got, path = outcomes(load_run(real_run(fault))), self.path(fault)
            for sdk in SDKS:
                changed = {v for (v, s), o in got.items() if s == sdk and o != base[(v, s)]}
                self.assertTrue(changed, (fault, sdk))
                self.assertTrue(changed <= path, (fault, sdk, changed - path))

    def test_wildcard_registration_changes_ts_and_go_and_python_already_matches_the_family(self) -> None:
        # Registering two eip155 networks makes the TypeScript and Go libraries derive eip155:*. The Python library
        # derives it from a single registration (public: x402-foundation/x402#3936), so its fault run equals its
        # control run, and its control already lets an unregistered eip155 testnet past routing.
        base, got = outcomes(load_run(real_run())), outcomes(load_run(real_run("wildcard-network")))
        path = self.path("wildcard-network")
        for sdk in ("ts", "go"):
            changed = {v for (v, s), o in got.items() if s == sdk and o != base[(v, s)]}
            self.assertIn("verify-unregistered-network", changed, sdk)
            self.assertTrue(changed <= path, (sdk, changed - path))
        self.assertEqual({k: o for k, o in got.items() if k[1] == "python"},
                         {k: o for k, o in base.items() if k[1] == "python"})
        py = base[("verify-unregistered-network", "python")]
        self.assertFalse(py["threw"])
        self.assertNotIn(py["invalidReason"], ("invalid_network", "unsupported_scheme"))


if __name__ == "__main__":
    unittest.main()


class TamperedRoute(unittest.TestCase):
    """XC-257: the route control's approval is not a blanket yes. With one signature byte changed, every library
    must refuse the payment (402), so the approval comes from the signature check and nothing else."""

    def test_a_tampered_route_signature_gets_402_from_every_library(self) -> None:
        with open(os.path.join(ROOT, "docs", "parity", "pin"), encoding="utf-8") as f:
            pin = f.read().strip()
        with open(os.path.join(ROOT, "docs", "parity", "vectors.json"), encoding="utf-8") as f:
            vectors = json.load(f)
        for v in vectors["vectors"]:
            if v["id"] == "route-positive-control":
                payload = json.loads(base64.b64decode(v["input"]["header"]))
                sig = payload["payload"]["signature"]
                payload["payload"]["signature"] = sig[:10] + ("1" if sig[10] != "1" else "2") + sig[11:]
                v["input"]["header"] = base64.b64encode(json.dumps(payload).encode()).decode()
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "docs", "parity"))
        for name in ("pin", "pins.json"):
            shutil.copy(os.path.join(ROOT, "docs", "parity", name), os.path.join(tmp, "docs", "parity", name))
        with open(os.path.join(tmp, "docs", "parity", "vectors.json"), "w", encoding="utf-8") as f:
            json.dump(vectors, f)
        for d in ("ts", "examples"):  # the harnesses, linked in: the vectors are the only thing that changes
            os.symlink(os.path.join(ROOT, d), os.path.join(tmp, d))
        out = os.path.join(tmp, "run.json")
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
        p = subprocess.run([sys.executable, "-m", "x402conf", "parity", "--root", tmp, "--sdk", ",".join(SDKS),
                            "--upstream-pin", pin, "--offline", "--out", out],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
        self.assertEqual(p.returncode, 0, p.stderr[-1500:])
        run = load_run(out)
        statuses = {r["sdk"]: r["status"] for r in run["results"] if r["vector"] == "route-positive-control"}
        self.assertEqual(statuses, {sdk: 402 for sdk in SDKS}, statuses)
