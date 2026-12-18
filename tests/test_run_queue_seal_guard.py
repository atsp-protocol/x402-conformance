"""The run queue sends nothing to a project's endpoint while the maintainer's sealing key is not set.

run-queue.yml seals a run's full results to vars.X402C_QUEUE_AGE_RECIPIENT; without that key the seal step fails and
the results reach no one. Before 17 Dec 2026 the run job sent its requests (up to eight) first and only then found the
key missing: the project got the requests and no result. Now the pick job picks nothing, and marks nothing running,
when the key is empty, and the run job refuses in its first step, before the step that sends any request.

The steps' own shell is run here with stub git and python3 that record their calls: no network, no GitHub.
"""
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(ROOT, ".github", "workflows", "run-queue.yml")


def steps(job: str) -> list[dict[str, Any]]:
    return list(yaml.safe_load(open(WF, encoding="utf-8"))["jobs"][job]["steps"])


def run_step(script: str, env: dict[str, str]) -> tuple[int, str, list[str], str]:
    """Runs one step's shell with stub git and python3 on PATH; returns rc, output, the stubbed calls, GITHUB_OUTPUT."""
    with tempfile.TemporaryDirectory() as d:
        calls = os.path.join(d, "calls.txt")
        for tool in ("git", "python3", "sudo", "tar", "age", "gh"):
            p = os.path.join(d, tool)
            with open(p, "w", encoding="utf-8") as f:
                f.write(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 0\n')
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        out = os.path.join(d, "gh_output")
        open(out, "w").close()
        e = {"PATH": d + os.pathsep + "/usr/bin:/bin", "GITHUB_OUTPUT": out, "RUNNER_TEMP": d, **env}
        cp = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, env=e, cwd=d)
        got = open(calls, encoding="utf-8").read().splitlines() if os.path.exists(calls) else []
        return cp.returncode, cp.stdout + cp.stderr, got, open(out, encoding="utf-8").read()


class SealKeyGuard(unittest.TestCase):
    def pick_script(self) -> tuple[str, dict[str, str]]:
        st = next(s for s in steps("pick") if "run_queue.py next" in str(s.get("run", "")))
        env = {k: "" for k in (st.get("env") or {})}
        return str(st["run"]), env

    def test_pick_with_no_key_picks_nothing_and_marks_nothing(self) -> None:
        script, env = self.pick_script()
        self.assertIn("RECIPIENT", env, "the pick step must read the sealing key (vars.X402C_QUEUE_AGE_RECIPIENT)")
        rc, out, calls, gho = run_step(script, {**env, "RECIPIENT": ""})
        self.assertEqual(rc, 0, out)
        self.assertFalse(any("run_queue.py next" in c for c in calls), calls)
        self.assertFalse(any(c.startswith("git push") for c in calls), calls)
        self.assertIn("slug=", gho)
        self.assertNotIn("slug=" + "x", gho)

    def test_pick_with_the_key_goes_on_to_next(self) -> None:
        script, env = self.pick_script()
        rc, out, calls, _ = run_step(script, {**env, "RECIPIENT": "age1example"})
        self.assertTrue(any("run_queue.py next" in c for c in calls), (calls, out))

    def test_the_run_job_refuses_before_any_request_with_no_key(self) -> None:
        st = steps("run")
        sends = next(i for i, s in enumerate(st) if "x402conf resource" in str(s.get("run", "")))
        guards = [i for i, s in enumerate(st[:sends]) if "X402C_QUEUE_AGE_RECIPIENT" in yaml.dump(s)]
        self.assertTrue(guards, "no step before the requests reads the sealing key")
        g = st[guards[0]]
        env = {k: "" for k in (g.get("env") or {})}
        rc, out, calls, _ = run_step(str(g["run"]), env)
        self.assertNotEqual(rc, 0, "with no key the guard step must fail the job before the requests")
        rc, out, calls, _ = run_step(str(g["run"]), {**env, **{k: "age1example" for k in env}})
        self.assertEqual(rc, 0, out)

    def enqueue(self, event: str, key: str) -> tuple[int, str, list[str]]:
        job = yaml.safe_load(open(WF, encoding="utf-8"))["jobs"]["enqueue"]
        st = next(s for s in job["steps"] if "run_queue.py enqueue" in str(s.get("run", "")))
        env = {k: "" for k in (st.get("env") or {})}
        env.update(GITHUB_EVENT_NAME=event, ISSUE_URL="https://github.com/o/r/issues/1",
                   COMMENT_BODY="/x402-conformance run slug=x", AUTHOR="a", ISSUE_AUTHOR="a", PAYLOAD="{}",
                   RECIPIENT=key, GH_TOKEN="t")
        rc, out, calls, _ = run_step(str(st["run"]), env)
        return rc, out, calls

    def test_enqueue_with_no_key_makes_no_branch_and_answers_on_the_issue(self) -> None:
        job = yaml.safe_load(open(WF, encoding="utf-8"))["jobs"]["enqueue"]
        self.assertEqual(job["permissions"].get("issues"), "write", "the held answer needs issues: write")
        rc, out, calls = self.enqueue("issue_comment", "")
        self.assertEqual(rc, 0, out)
        made = [c for c in calls if c.startswith(("git worktree", "git push", "git fetch")) or "run_queue.py" in c]
        self.assertEqual(made, [], calls)
        said = [c for c in calls if c.startswith("gh issue comment")]
        self.assertEqual(len(said), 1, calls)
        self.assertIn("https://github.com/o/r/issues/1", said[0])
        self.assertNotIn("/x402-conformance", said[0].split("--body", 1)[1][:30])  # the answer never re-triggers the queue

    def test_enqueue_from_a_dispatch_with_no_key_does_nothing(self) -> None:
        rc, out, calls = self.enqueue("repository_dispatch", "")
        self.assertEqual(rc, 0, out)
        self.assertEqual([c for c in calls if not c.startswith("git config")], [], calls)

    def test_enqueue_with_the_key_queues(self) -> None:
        rc, out, calls = self.enqueue("issue_comment", "age1example")
        self.assertTrue(any("run_queue.py enqueue" in c for c in calls), (calls, out))


if __name__ == "__main__":
    unittest.main()
