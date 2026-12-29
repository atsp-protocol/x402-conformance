"""XC-333: the Python suite runs in shards in CI, and no test module can be left out of them. The shards are computed from
tests/ (tools/suite_shards.py); here that split, and the workflow that runs it, are held to it."""

from __future__ import annotations

import importlib.util
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("suite_shards", ROOT / "tools" / "suite_shards.py")
shards = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(shards)  # type: ignore[union-attr]

PYTHONS = {"3.10", "3.12", "3.13"}


def jobs() -> dict[str, Any]:
    return dict(yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))["jobs"])


def shard_problems(job: dict[str, Any]) -> list[str]:
    """Why this job would not run every shard on every Python version."""
    matrix = job["strategy"]["matrix"]
    out = [f"the matrix has '{k}', which can drop or add a cell" for k in ("exclude", "include") if k in matrix]
    if set(matrix["python"]) != PYTHONS:
        out.append(f"Python versions {matrix['python']}")
    runs = [s["run"] for s in job["steps"] if "tools/suite_shards.py" in s.get("run", "")]
    n = len(matrix["shard"])
    if matrix["shard"] != list(range(n)):
        out.append(f"shards {matrix['shard']}")
    if runs != [f"PYTHONPATH=src python tools/suite_shards.py --run ${{{{ matrix.shard }}}}/{n}"]:
        out.append(f"the step runs {runs}")
    if any(k in x for x in [job, *job["steps"]] for k in ("continue-on-error", "if")):
        out.append("a step or the job can be skipped or fail unseen")
    # a test that starts the built server must find it in its own shard, whichever modules share that shard
    steps = [s.get("run", "") for s in job["steps"]]
    built = [i for i, r in enumerate(steps) if all(f"{d} && npm ci --no-audit --no-fund && npm run build" in r
                                                   for d in ("cd ts", "cd mcp"))]
    ran = [i for i, r in enumerate(steps) if "tools/suite_shards.py" in r]
    if not built or not ran or built[0] > ran[0]:
        out.append("the shard does not build ts and ts/mcp before it runs its tests")
    # on the Node the other building jobs pin, not on whatever the runner brings that day
    node = [i for i, s in enumerate(job["steps"]) if str(s.get("uses", "")).startswith("actions/setup-node@")
            and str((s.get("with") or {}).get("node-version")) == "20"]
    if built and (not node or node[0] > built[0]):
        out.append("the shard builds on a Node that is not pinned")
    return out


class SuiteShards(unittest.TestCase):
    def test_the_node_suite_runs_every_part_on_every_node(self) -> None:
        def problems(job: dict[str, Any]) -> list[str]:
            matrix, n = job["strategy"]["matrix"], len(job["strategy"]["matrix"]["part"])
            out = [f"the matrix has '{k}'" for k in ("exclude", "include") if k in matrix]
            if matrix["part"] != list(range(1, n + 1)) or matrix["node"] != ["20", "22", "24"]:
                out.append(f"parts {matrix['part']} on Node {matrix['node']}")
            want = f"cd ts && node test-run.mjs --part ${{{{ matrix.part }}}}/{n}"
            if [s["run"] for s in job["steps"] if "test-run.mjs" in s.get("run", "") and "if" not in s] != [want]:
                out.append("the step doesn't run its own part of every test file")
            browser = [s for s in job["steps"] if "vitest run" in s.get("run", "")]
            if [s.get("if") for s in browser] != ["matrix.part == 1"]:
                out.append("the browser's tests don't run once on each Node")
            if any("continue-on-error" in x for x in [job, *job["steps"]]):
                out.append("a failure can go unseen")
            return out
        job = jobs()["ts"]
        self.assertEqual(problems(job), [])
        for part in ([1, 2, 3], [0, 1, 2, 3], [1, 2, 3, 3]):
            planted = {**job, "strategy": {"matrix": {**job["strategy"]["matrix"], "part": part}}}
            self.assertNotEqual(problems(planted), [], part)

    def test_every_test_module_runs_in_exactly_one_shard(self) -> None:
        found = {p.stem for p in (ROOT / "tests").rglob("test_*.py")}   # not the tool's own list
        for n in (1, 4, 7):
            split = [shards.shard(i, n) for i in range(n)]
            self.assertEqual(sorted(m for s in split for m in s), sorted(found))
            self.assertEqual(shards.problems(split), [])
        n = len(jobs()["test-shard"]["strategy"]["matrix"]["shard"])
        self.assertTrue(all(shards.shard(i, n) for i in range(n)), "an empty shard")
        for bad in ("4/4", "-1/4", "0/0", "1", "a/b"):
            with self.subTest(bad), self.assertRaises(ValueError):
                shards.parse(bad)

    def test_every_python_version_runs_every_shard(self) -> None:
        job = jobs()["test-shard"]
        self.assertEqual(shard_problems(job), [])
        for key, value in (("shard", [0, 1, 2]), ("python", ["3.12"]), ("exclude", [{"python": "3.10", "shard": 1}])):
            with self.subTest(planted=key):
                planted = {**job, "strategy": {"matrix": {**job["strategy"]["matrix"], key: value}}}
                self.assertNotEqual(shard_problems(planted), [])
        # a shard that leans on a build another module made: tests/test_oauth.py failed so when a new test file moved it
        unbuilt = {**job, "steps": [s for s in job["steps"] if "npm run build" not in s.get("run", "")]}
        self.assertEqual(shard_problems(unbuilt), ["the shard does not build ts and ts/mcp before it runs its tests"])
        late = {**job, "steps": sorted(job["steps"], key=lambda s: "npm run build" in s.get("run", ""))}
        self.assertEqual(shard_problems(late), ["the shard does not build ts and ts/mcp before it runs its tests"])
        unpinned = {**job, "steps": [s for s in job["steps"] if "setup-node" not in str(s.get("uses", ""))]}
        self.assertEqual(shard_problems(unpinned), ["the shard builds on a Node that is not pinned"])

    def test_a_shard_has_the_packages_that_its_modules_ask_for(self) -> None:
        """Every module runs in a shard, so it installs what vv-shard does, by the same pins, but for the linters."""
        def pins(name: str) -> set[str]:
            lines = [s["run"] for s in jobs()[name]["steps"] if s.get("run", "").startswith("pip install ")]
            self.assertEqual(len(lines), 1, name)
            return set(shlex.split(lines[0])[2:])
        rest = {p for p in pins("vv-shard") if p.split("==")[0] not in ("ruff", "mypy", "pytest")}
        self.assertEqual(pins("test-shard"), rest)
        self.assertTrue(all("==" in p for p in rest), rest)

    def test_a_module_left_out_of_every_shard_fails(self) -> None:
        split = [shards.shard(i, 4) for i in range(4)]
        gone = split[2].pop()
        self.assertEqual(shards.problems(split), [f"{gone}: in no shard"])
        split[0].append(split[1][0])
        self.assertIn(f"{split[1][0]}: in 2 shards", shards.problems(split))
        # a new module needs no list to be edited; one that holds no test, or cannot be imported, fails its shard
        with tempfile.TemporaryDirectory() as d:
            one = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n"
            for name, text, code in (("test_new", one, 0), ("test_empty", "x = 1\n", 1),
                                     ("test_broken", "import no_such_module_here\n", 1)):
                Path(d, f"{name}.py").write_text(text, "utf-8")
                with mock.patch.object(shards, "TESTS", Path(d)):
                    self.assertEqual(shards.shard(0, 1), [name])
                r = subprocess.run([sys.executable, str(ROOT / "tools/suite_shards.py"), "--run", "0/1", "--tests", d],
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, code, r.stderr[-400:])
                Path(d, f"{name}.py").unlink()

    def test_one_check_waits_for_every_shard(self) -> None:
        all_jobs = jobs()
        gate = all_jobs["test"]
        self.assertNotIn("strategy", gate, "one check, not one per version")
        self.assertEqual(set(gate["needs"]), {"test-shard", "test-checks", "ten-times"})
        self.assertEqual(gate["if"], "${{ always() }}", "a skipped check would count as passed")
        step, = gate["steps"]
        self.assertEqual(step["env"], {"RESULTS": "${{ needs.test-shard.result }} ${{ needs.test-checks.result }} "
                                                   "${{ needs.ten-times.result }}"})
        for results, code in (("success success success", 0), ("failure success success", 1), ("success failure success", 1),
                              ("success success failure", 1), ("cancelled success success", 1), ("success skipped success", 1),
                              ("success success skipped", 1), ("success success", 1), ("", 1)):
            with self.subTest(results):
                r = subprocess.run(["bash", "-e", "-c", step["run"]], env={"RESULTS": results, "PATH": "/usr/bin:/bin"},
                                   capture_output=True, timeout=30)
                self.assertEqual(r.returncode != 0, code != 0)
        # the contract's shards wait for no job, and its verdict waits for each of them (XC-411)
        self.assertEqual(all_jobs["vv"]["needs"], ["vv-shard"])


if __name__ == "__main__":
    unittest.main()
