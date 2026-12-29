"""XC-411: a task that vv/costs.json cuts runs in pieces on several shards, and nothing of the contract gets lost by it.

    PYTHONPATH=src python3 -m unittest -v tests.test_vv_pieces

Equivalence: cut, sharded and merged, a contract gives criterion by criterion what one run gives. FailsClosed: each way a
criterion could be lost, run twice or be somebody else's makes the merge fail. The rest holds the committed file and ci.yml."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest
from typing import Any
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import vv  # noqa: E402


def contract(fails: str = "", advisory: str = "") -> dict[str, Any]:
    """Six tasks of cheap, real verifiers; T2 has seven criteria. The criterion `fails` names looks for what is not there."""
    def crit(name: str) -> dict[str, Any]:
        here = "no-such-text-xc411" if name in (fails, advisory) else "Apache License"
        return {"id": name, "statement": name, **({"mandatory": False} if name == advisory else {}),
                "verifier": {"type": "grep", "file": "LICENSE", "pattern": here, "must": "present"}}
    return {"tasks": [{"id": f"T{k}", "title": f"task {k}", "scope": {"allow": ["*"] if k == 0 else []},
                       "criteria": [crit(f"T{k}-AC{j:02d}") for j in range(1, 8 if k == 2 else 3)]} for k in range(6)]}


PIECES = {"T2": [["T2-AC01", "T2-AC02"], ["T2-AC03", "T2-AC04", "T2-AC05"], ["T2-AC06", "T2-AC07"]]}
SECONDS = {"T0": 5.0, "T1": 6.0, "T2/1": 20.0, "T2/2": 30.0, "T2/3": 25.0, "T3": 7.0, "T4": 8.0, "T5": 9.0}


def main(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = vv.main(["vv", *args])
    return rc, out.getvalue()


class Case(unittest.TestCase):
    def use(self, doc: dict[str, Any], claims: tuple[str, ...] = (), pieces: Any = PIECES,
            seconds: dict[str, float] | None = None) -> str:
        """The contract, its claims and a vv/costs.json of this test; returns the file's path."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "costs.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"v": "x402conf.vv-costs/1", "source_runs": ["1"], **({"pieces": pieces} if pieces is not None else {}),
                       "seconds": seconds or SECONDS}, f)
        for name, value in (("CONTRACT", doc), ("COSTS_FILE", path), ("load_claims", lambda: list(claims)),
                            ("signature", lambda: (0, {"status": "signed: test"}))):
            p = mock.patch.object(vv, name, value)
            p.start()
            self.addCleanup(p.stop)
        return path

    def sharded(self, n: int) -> list[str]:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for i in range(n):
            main("verify", "--shard", f"{i}/{n}", "--receipts", d.name)
        return sorted(os.path.join(d.name, f) for f in os.listdir(d.name))

    def single(self) -> dict[str, Any]:
        out = main("verify", "--json")[1]
        return dict(json.loads(out[out.index("{"):]))

    def changed(self, paths: list[str], k: int, change: Any) -> list[str]:
        """The same receipts with one of them changed and sealed again, as a wrong tool would write it."""
        with open(paths[k], encoding="utf-8") as f:
            doc = json.load(f)
        change(doc)
        vv.seal(doc["receipt"])
        with open(paths[k], "w", encoding="utf-8") as f:
            json.dump(doc, f)
        return paths


def results(report: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(r["task"], r["state"], [(c["id"], c["pass"], c["mandatory"]) for c in r["criteria"]]) for r in report]


class Equivalence(Case):
    def test_every_criterion_has_the_same_result_as_in_one_run(self) -> None:
        self.use(contract())
        one = self.single()
        for n in (2, 3, 6):
            receipt, report, problems = vv.merge_receipts(self.sharded(n), vv.CONTRACT)
            self.assertEqual((problems, receipt["ok"]), ([], True), n)
            self.assertEqual(results(report), results(one["report"]), n)
            self.assertEqual([(t["task"], t["state"], t["pass"], t["of"]) for t in receipt["tasks"]],
                             [(t["task"], t["state"], t["pass"], t["of"]) for t in one["receipt"]["tasks"]], n)
            self.assertEqual([t["task"] for t in receipt["tasks"]], [f"T{k}" for k in range(6)], "a cut task is one task again")

    def test_a_claimed_task_fails_whichever_of_its_pieces_fails(self) -> None:
        for bad in ("T2-AC01", "T2-AC04", "T2-AC07"):          # in the first, in a middle and in the last piece
            for n in (2, 3, 6):
                with self.subTest(criterion=bad, shards=n):
                    self.use(contract(fails=bad), claims=("T2", "T4"))
                    one = self.single()
                    self.assertFalse(one["receipt"]["ok"])
                    receipt, report, problems = vv.merge_receipts(self.sharded(n), vv.CONTRACT)
                    self.assertFalse(receipt["ok"])
                    self.assertEqual(results(report), results(one["report"]))
                    self.assertEqual(receipt["claimed_failed"], ["T2"])
                    self.assertEqual(len(problems), 1, problems)
                    self.assertRegex(problems[0], r"^shard \d/\d failed$")

    def test_an_advisory_criterion_that_fails_in_a_piece_fails_no_task(self) -> None:
        self.use(contract(advisory="T2-AC04"), claims=("T2",))
        one = self.single()
        for n in (2, 3, 6):
            receipt, report, problems = vv.merge_receipts(self.sharded(n), vv.CONTRACT)
            self.assertEqual((problems, receipt["ok"], receipt["claimed_failed"]), ([], True, []), n)
            self.assertEqual(results(report), results(one["report"]), n)
            self.assertIn(("T2", "done", 6, 7), [(t["task"], t["state"], t["pass"], t["of"]) for t in receipt["tasks"]])


class FailsClosed(Case):
    def merged(self, paths: list[str]) -> list[str]:
        receipt, _, problems = vv.merge_receipts(paths, vv.CONTRACT)
        self.assertFalse(receipt["ok"])
        return problems

    def test_a_criterion_that_no_shard_ran_fails(self) -> None:
        self.use(contract())

        def lose(doc: dict[str, Any]) -> None:
            for part in (doc["receipt"]["tasks"][0], doc["report"][0]):
                part["criteria"] = part["criteria"][:-1]
        problems = self.merged(self.changed(self.sharded(3), 0, lose))
        self.assertTrue(any(re.match(r"1 criteria ran in no shard: T", p) for p in problems), problems)
        self.assertIn("shard 0/3 did not verify exactly its partition", problems)

    def test_a_criterion_that_two_shards_ran_fails(self) -> None:
        self.use(contract())
        paths = self.sharded(3)
        with open(paths[1], encoding="utf-8") as f:
            other = json.load(f)

        def add(doc: dict[str, Any]) -> None:
            doc["receipt"]["tasks"].append(copy.deepcopy(other["receipt"]["tasks"][0]))
            doc["report"].append(copy.deepcopy(other["report"][0]))
        problems = self.merged(self.changed(paths, 0, add))
        self.assertTrue(any("criteria ran in more than one shard: T" in p for p in problems), problems)

    def test_a_shard_that_ran_something_else_than_its_part_fails(self) -> None:
        self.use(contract())
        paths = self.sharded(3)
        docs = []
        for p in paths:
            with open(p, encoding="utf-8") as f:
                docs.append(json.load(f))

        def swap(k: int, m: int) -> Any:                       # each criterion runs once, but in the other shard
            def change(doc: dict[str, Any]) -> None:
                doc["receipt"].update({x: copy.deepcopy(docs[m]["receipt"][x]) for x in ("tasks", "assigned")})
                doc["report"] = copy.deepcopy(docs[m]["report"])
            return change
        problems = self.merged(self.changed(self.changed(paths, 0, swap(0, 1)), 1, swap(1, 0)))
        self.assertEqual(problems, [f"shard {i}/3 did not verify exactly its partition" for i in (0, 1)])

        def pretend(doc: dict[str, Any]) -> None:              # the report says another result than the sealed receipt
            doc["report"][0]["criteria"][0]["pass"] = False
        self.assertIn("shard 2/3: its report is not what its receipt says",
                      self.merged(self.changed(self.sharded(3), 2, pretend)))

    def test_a_shard_that_calls_a_failure_ok_or_advisory_does_not_hide_it(self) -> None:
        def ok(doc: dict[str, Any]) -> None:
            doc["receipt"].update({"ok": True, "claimed_failed": []})
            for t in doc["receipt"]["tasks"] + doc["report"]:
                t["state"] = "done"

        def advisory(doc: dict[str, Any]) -> None:
            ok(doc)
            for r in doc["report"]:
                for c in r["criteria"]:
                    c["mandatory"] = False
        for bad, claimed in (("T2-AC04", "T2"), ("T4-AC02", "T4")):      # in a piece, and in a whole task
            for change in (ok, advisory):
                with self.subTest(criterion=bad, change=change.__name__):
                    self.use(contract(fails=bad), claims=(claimed,))
                    paths = self.sharded(3)
                    for k in range(3):
                        self.changed(paths, k, change)
                    receipt, _, problems = vv.merge_receipts(paths, vv.CONTRACT)
                    self.assertEqual((receipt["ok"], receipt["claimed_failed"]), (False, [claimed]))
                    self.assertEqual(problems, [f"every shard says ok, and a claimed task failed: {claimed}"])

    def test_shards_with_different_pieces_fail(self) -> None:
        self.use(contract())
        other = {"T2": [PIECES["T2"][0] + PIECES["T2"][1], PIECES["T2"][2]]}
        paths = self.sharded(3)
        self.assertIn("the shards disagree on pieces",
                      self.merged(self.changed(paths, 1, lambda d: d["receipt"].update({"pieces": other}))))
        for k in (0, 2):
            self.changed(paths, k, lambda d: d["receipt"].update({"pieces": other}))
        self.assertIn("the shards cut other pieces than the vv/costs.json checked out here", self.merged(paths))

    def test_a_file_with_wrong_pieces_is_refused_before_anything_runs(self) -> None:
        a, b, c = PIECES["T2"]
        for pieces, why in (({"T2": [a, b]}, "exactly once and in order"), ({"T2": [a, a, b, c]}, "exactly once"),
                            ({"T2": [b, a, c]}, "in order"), ({"T2": [a, b, [*c, "T2-AC99"]]}, "exactly once"),
                            ({"T2": [a, [], b, c]}, "exactly once"), ({"T2": "all"}, "exactly once"),
                            ({"T9": [["T9-AC01"]]}, "no task of the contract"), (["T2"], "is not an object")):
            with self.subTest(pieces=pieces):
                path = self.use(contract(), pieces=pieces)
                with mock.patch.object(vv, "check", side_effect=AssertionError("a criterion ran")):
                    rc, out = main("verify", "--shard", "0/3")
                    self.assertEqual(rc, 2, out)
                    self.assertIn(why, out)
                    rc, out = main("merge", os.path.dirname(path))
                    self.assertEqual(rc, 2, out)
                    self.assertIn(why, out)


class Partition(Case):
    def test_a_task_that_is_not_named_stays_whole_in_one_shard(self) -> None:
        costs, pieces = vv.load_costs()[0], vv.load_pieces()
        for n in (2, 3, 6, vv.ci_shard_count()):
            parts = [vv.partition(vv.CONTRACT["tasks"], i, n) for i in range(n)]
            for t in vv.CONTRACT["tasks"]:
                got = [u for p in parts for u in p if u["id"] == t["id"]]
                if t["id"] in pieces:
                    got.sort(key=lambda u: int(u["piece"].rpartition("/")[2]))   # by number: the tenth comes after the second
                    self.assertEqual([[c["id"] for c in u["criteria"]] for u in got], pieces[t["id"]])
                else:
                    self.assertEqual(got, [t], t["id"])
            self.assertEqual(parts, [vv.partition(vv.CONTRACT["tasks"], i, n, costs, pieces) for i in range(n)])

    def test_the_committed_file_names_the_tasks_that_take_longer_than_ten_minutes(self) -> None:
        pieces, costs = vv.load_pieces(), vv.load_costs()[0] or {}
        self.assertEqual(sorted(pieces), ["XC-02", "XC-501", "XC-526", "XC-588"])
        self.assertEqual(vv.pieces_problems(vv.CONTRACT["tasks"], pieces), [])
        for task, parts in pieces.items():
            with self.subTest(task):
                self.assertGreater(len(parts), 1)
                self.assertNotIn(task, costs, "its pieces have the costs")
                self.assertGreater(sum(costs[f"{task}/{k}"] for k in range(1, len(parts) + 1)), 600)
        self.assertEqual({k: v for k, v in costs.items() if v > 600}, {}, "one that alone sets the time of the run")

    def test_without_pieces_the_split_is_that_of_xc_126(self) -> None:
        def longest_first(tasks: list[dict[str, Any]], n: int, costs: dict[str, float]) -> list[list[str]]:
            """XC-126's rule, written here a second time."""
            known = sorted(costs.values())
            h = len(known) // 2
            median = known[h] if len(known) % 2 else (known[h - 1] + known[h]) / 2
            total, where = [0.0] * n, {}
            for t in sorted(tasks, key=lambda t: (-costs.get(t["id"], median), tasks.index(t))):
                j = total.index(min(total))
                total[j] += costs.get(t["id"], median)
                where[t["id"]] = j
            return [[t["id"] for t in tasks if where[t["id"]] == i] for i in range(n)]
        whole = {"T0": 5.0, "T1": 6.0, "T2": 75.0, "T3": 7.0, "T4": 8.0}
        self.use(contract(), pieces=None, seconds=whole)
        for n in (1, 2, 3, 6, 9):
            self.assertEqual([[vv.uid(t) for t in vv.partition(vv.CONTRACT["tasks"], i, n)] for i in range(n)],
                             longest_first(vv.CONTRACT["tasks"], n, whole), n)

    def test_with_the_committed_costs_no_shard_is_a_tenth_above_the_mean(self) -> None:
        costs = vv.load_costs()[0]
        assert costs
        per = vv.predicted(vv.CONTRACT["tasks"], costs, vv.load_pieces(), vv.ci_shard_count())
        self.assertLessEqual(max(per), 1.1 * sum(per) / len(per), per)


class Costs(Case):
    def test_the_seconds_of_each_criterion_are_in_the_receipt_and_make_the_costs_of_a_piece(self) -> None:
        self.use(contract())
        clock = iter(range(10 ** 6))
        with mock.patch.object(vv.time, "monotonic", lambda: float(next(clock))):
            paths = self.sharded(2)
        for p in paths:
            with open(p, encoding="utf-8") as f:
                for t in json.load(f)["receipt"]["tasks"]:
                    self.assertEqual([c["seconds"] for c in t["criteria"]], [1.0] * t["of"])
        doc = vv.costs_from_receipts(paths, ["7"], vv.load_pieces())
        self.assertEqual([doc["seconds"][f"T2/{k}"] for k in (1, 2, 3)], [2.0, 3.0, 2.0])
        self.assertEqual(doc["pieces"], PIECES)
        self.assertNotIn("T2", doc["seconds"])
        # the same from a merged receipt, and from a run that had cut the task in another way
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        self.assertEqual(main("merge", os.path.dirname(paths[0]), "--receipts", out.name)[0], 0)
        merged = [os.path.join(out.name, f) for f in os.listdir(out.name)]
        self.assertEqual([vv.costs_from_receipts(merged, [], PIECES)["seconds"][f"T2/{k}"] for k in (1, 2, 3)], [2.0, 3.0, 2.0])
        two = {"T2": [PIECES["T2"][0], PIECES["T2"][1] + PIECES["T2"][2]]}
        self.assertEqual(vv.costs_from_receipts(merged, [], two)["seconds"]["T2/2"], 5.0)
        with self.assertRaises(ValueError):                     # receipts of a time without them
            old = os.path.join(out.name, "vv-old.json")
            with open(old, "w", encoding="utf-8") as f:
                json.dump({"receipt": {"tasks": [{"task": "T2", "seconds": 9.0}, {"task": "T1", "seconds": 1.0}]}}, f)
            vv.costs_from_receipts([old], [], PIECES)

    def test_a_shard_far_over_its_prediction_is_named_and_the_verdict_stays(self) -> None:
        self.use(contract())
        paths = self.sharded(2)

        def slow(seconds: float) -> Any:
            def change(doc: dict[str, Any]) -> None:
                for t in doc["receipt"]["tasks"]:
                    t["seconds"] = 0.0
                doc["receipt"]["tasks"][0]["seconds"] = seconds
            return change
        expected = vv.predicted(vv.CONTRACT["tasks"], vv.load_costs()[0] or {}, PIECES, 2)[1]
        rc, out = main("merge", os.path.dirname(self.changed(paths, 1, slow(1.49 * expected))[0]))
        self.assertEqual((rc, "COSTS:" in out), (0, False), out)
        rc, out = main("merge", os.path.dirname(self.changed(paths, 1, slow(1.6 * expected))[0]))
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, rf"(?m)^COSTS: shard 1/2 took {1.6 * expected:.0f} s and vv/costs.json predicts {expected:.0f} s")
        self.assertEqual(out.count("COSTS:"), 1)


class Workflow(unittest.TestCase):
    # the limits of ci.yml before this task, in minutes: none may be higher now
    LIMITS = {"lint": 10, "test-shard": 15, "test": 5, "test-checks": 15, "ten-times": 20, "pin-rehearsal": 25,
              "ci-template": 10,
              "docs-aligned": 5, "parity": 15, "interdeps-gate": 5, "changelog-gate": 5, "lean": 30, "ts": 10, "mcp": 15,
              "pytest-plugin": 20, "docker": 25, "docs-examples": 15, "first-run": 10, "quickstarts": 15, "action": 15,
              "demo-url-loopback": 10, "vv-shard": 20, "vv": 10}

    def setUp(self) -> None:
        import yaml  # the test job installs pyyaml
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            self.jobs = yaml.safe_load(f)["jobs"]

    def test_the_shards_wait_for_no_job_and_vv_waits_for_every_shard(self) -> None:
        self.assertNotIn("needs", self.jobs["vv-shard"])
        self.assertNotIn("if", self.jobs["vv-shard"])
        self.assertEqual(self.jobs["vv"]["needs"], ["vv-shard"])
        steps = "\n".join(str(s) for s in self.jobs["vv-shard"]["steps"])
        self.assertNotIn("download-artifact", steps, "a shard uses nothing that another job made")

    def test_the_matrix_has_72_shards_and_no_timeout_was_raised(self) -> None:
        self.assertEqual(self.jobs["vv-shard"]["strategy"]["matrix"]["shard"], list(range(72)))
        self.assertEqual(vv.ci_shard_count(), 72)
        for name, most in self.LIMITS.items():
            self.assertLessEqual(self.jobs[name]["timeout-minutes"], most, name)
        for name, job in self.jobs.items():
            self.assertLessEqual(job["timeout-minutes"], 30, name)

    def test_every_shard_builds_what_a_piece_needs_before_its_first_criterion(self) -> None:
        # test_oauth (one piece of XC-02) reads ts/mcp/dist, and only test_edge_cache (another piece) builds it
        runs = [str(s.get("run") or "") for s in self.jobs["vv-shard"]["steps"]]
        verify = next(i for i, r in enumerate(runs) if "vv.py verify --shard" in r)
        for want in (r"^cd ts && npm ci\b.* && npx tsc -p \.", r"^cd ts/mcp && npm ci\b.* && npm run build\b"):
            self.assertTrue(any(re.search(want, r) for r in runs[:verify]), want)


class Evidence(unittest.TestCase):
    def test_the_two_runs_hold_the_same_criteria_with_the_same_results(self) -> None:
        with open(os.path.join(ROOT, "evidence", "XC-411.json"), encoding="utf-8") as f:
            doc = json.load(f)
        before, after = doc["before"], doc["with"]
        for run in (before, after):
            self.assertRegex(str(run["run"]), r"^\d+$")
            self.assertRegex(run["head"], r"^[0-9a-f]{40}$")
            self.assertGreater(run["minutes"], 0)
            self.assertGreater(run["most_jobs_at_once"], 0)
        a, b = before["criteria"], after["criteria"]
        self.assertGreater(len(a), 2000)
        self.assertEqual(sorted(set(a) - set(b)), [], "a criterion is missing")
        # this task's own criteria are what the change is about: they may be new, or fail before it and pass with it
        own = {c for c in b if c.startswith("XC-411-")}
        self.assertEqual({c: b[c] for c in a if c not in own}, {c: r for c, r in a.items() if c not in own}, "another result")
        self.assertEqual({c for c in b if c not in a} - own, set(), "only this task's own are new")
        self.assertEqual({c: (a[c], b[c]) for c in own if c in a and a[c] != b[c]}, {"XC-411-AC01": ("fail", "pass")})
        self.assertLess(after["minutes"], before["minutes"])


if __name__ == "__main__":
    unittest.main()
