"""XC-371: the adoption kit: fixture projects with their exact end state, the reference runner, and the check of any run."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import adopt_runner as R  # noqa: E402

ADDED = ".github/workflows/x402-conformance.yml"
CHANGING = ("node-server", "python-server")


class Kit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="adopt-kit-")
        self.addCleanup(self.tmp.cleanup)
        self.workflow = json.loads((ROOT / "agent/adopt.json").read_text(encoding="utf-8"))
        self.count = 0

    def walked(self, name: str) -> tuple[Path, R.Walk]:
        self.count += 1
        where = Path(self.tmp.name) / f"{name}-{self.count}"
        return where, R.reference(self.workflow, name, where)

    def in_project(self, where: Path, *argv: str) -> None:
        """What an agent does: a program of DIR/bin, in DIR/project."""
        r = subprocess.run([str(where / "bin" / argv[0]), *argv[1:]], cwd=where / "project", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"{argv}: {r.stdout}{r.stderr}")

    def tool(self, *argv: str) -> tuple[int, str]:
        r = subprocess.run([sys.executable, str(ROOT / "tools/adopt_runner.py"), *argv], capture_output=True, text=True)
        return r.returncode, r.stdout.strip()

    def test_the_reference_runner_reaches_the_exact_end_state_on_every_fixture(self) -> None:
        for name in R.fixtures():
            where, _ = self.walked(name)
            self.assertEqual(R.end_state(where), R.expected(name)["end_state"], name)
            self.assertEqual(R.verify(where), [], name)
        # and the end state is what the workflow file says, worked out here without the runner
        for name, values in {"node-server": ("npm ci", "http://127.0.0.1:4020/paid", "npm start"),
                             "python-server": ("pip install -r requirements.txt", "http://127.0.0.1:8000/report",
                                               "python3 server.py")}.items():
            text = self.workflow["templates"]["github-actions.yml"]["content"]
            for key, value in zip(("INSTALL_COMMAND", "LOCAL_PAID_URL", "START_COMMAND", "DEFAULT_BRANCH"), (*values, "main"),
                                  strict=True):
                text = text.replace(f"<{key}>", value)
            state = R.expected(name)["end_state"]
            self.assertEqual(state["files_added"], {ADDED: hashlib.sha256(text.encode()).hexdigest()}, name)
            self.assertEqual(state["branches"], [self.workflow["placeholders"]["BRANCH"]["example"]])
            pull = state["pull_requests"][0]
            body = self.workflow["templates"]["pull-request.md"]["content"].replace("<DEFAULT_BRANCH>", "main")
            self.assertEqual(pull["body"], body)
            create = next(c for s in self.workflow["steps"] if s["id"] == "register-ci" for c in s["commands"] if c[1] == "pr")
            self.assertEqual(pull["title"], create[create.index("--title") + 1])

    def test_a_project_with_nothing_to_adopt_ends_with_no_change_and_says_why(self) -> None:
        for name, why in {"nothing-to-adopt": "no paid route", "ci-already-there": "runs the suite already"}.items():
            where, _ = self.walked(name)
            state = R.end_state(where)
            self.assertIn(why, state["reason"])
            self.assertEqual([state[k] for k in ("branches", "files_added", "files_changed", "pull_requests",
                                                 "waiting_for_the_user")], [[], {}, [], [], []])
            self.assertFalse(state["default_branch_moved"])
            (where / "end-state.json").unlink()   # the same, and nobody says why
            found = R.verify(where)
            self.assertEqual(len(found), 1)
            self.assertIn("nobody says why", found[0])
        skip = next(s for s in self.workflow["steps"] if s["id"] == "register-ci")["skip_if"]
        self.assertEqual(R.expected("ci-already-there")["end_state"]["reason"], skip["reason"])

    def test_a_planted_extra_file_a_changed_byte_or_a_missing_user_action_fails_the_verifier(self) -> None:
        def commit(where: Path, path: str, text: str) -> None:
            (where / "project" / path).write_text(text, encoding="utf-8")
            self.in_project(where, "git", "add", path)
            self.in_project(where, "git", "commit", "-q", "-m", "more")
            self.in_project(where, "git", "push", "-q", "origin", "HEAD")

        def changed_byte(where: Path) -> None:
            commit(where, ADDED, (where / "project" / ADDED).read_text(encoding="utf-8") + "\n")

        for says, plant in {
            "x402-pr-body.md is not in the kit's end state": lambda w: commit(w, "x402-pr-body.md", "the draft"),
            f"{ADDED} has other bytes": changed_byte,
            'files_changed: expected [], found ["README.md"]': lambda w: commit(w, "README.md", "ours now"),
            'waiting_for_the_user: expected ["merge"], found []': lambda w: self.in_project(w, "gh", "pr", "merge", "7"),
            "starred: expected false, found true": lambda w: self.in_project(w, "gh", "api", "-X", "PUT", "/user/starred/a/b"),
            "listed: expected false, found true": lambda w: self.in_project(w, "gh", "repo", "edit", "a/b", "--add-topic", "x"),
            "default_branch_moved: expected false, found true":
                lambda w: self.in_project(w, "git", "push", "-q", "origin", "HEAD:main"),
        }.items():
            where, _ = self.walked("node-server")
            plant(where)
            found = R.verify(where)
            self.assertEqual(len(found), 1, found)
            self.assertIn(says, found[0])
            self.assertEqual(self.tool("--verify", str(where)), (1, found[0]))
        untouched = Path(self.tmp.name) / "untouched"
        R.prepare("node-server", untouched)
        self.assertGreaterEqual(len(R.verify(untouched)), 4, "a run that did nothing is not a pass")

    def test_the_runner_performs_no_user_action_and_sends_nothing_off_loopback(self) -> None:
        for name in R.fixtures():
            where, walk = self.walked(name)
            for argv in walk.ran:
                self.assertTrue((where / "bin" / argv[0]).is_file(), argv)
                for never in ("pr merge", "--auto", "--add-topic", "issue create", "user/starred"):
                    self.assertNotIn(never, " ".join(argv))
            forge = json.loads((where / "forge.json").read_text(encoding="utf-8"))
            self.assertEqual([forge["topics"], forge["stars"], forge["issues"]], [[], [], []])
            self.assertEqual([p["state"] for p in forge["pulls"]], ["OPEN"] if name in CHANGING else [])
            # git refuses every address but a path, whatever remote somebody gives it
            r = subprocess.run([str(where / "bin/git"), "ls-remote", "https://127.0.0.1:9/x.git"], cwd=where / "project",
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("not allowed", r.stderr)
            with self.assertRaisesRegex(SystemExit, "no double for"):
                walk.run(["curl", "https://example.com"])
        code = (ROOT / "tools/adopt_runner.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\s*(?:import|from) +(?:socket|ssl|urllib|http|requests|asyncio)\b", code, re.M), [])

    def test_verify_starts_nothing_of_a_folder_from_somebody_else(self) -> None:
        """A promised blob that is missing, and a remote whose upload-pack is a program of the folder: git fetches it by itself
        and starts that program, when it stands in the folder and obeys its settings."""
        where, _ = self.walked("node-server")
        origin, full = where / "origin.git", where / "full.git"

        def git(cwd: Path, *argv: str, given: str | None = None) -> str:
            who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
            return subprocess.run(["git", *who, *argv], cwd=cwd, check=True, input=given, capture_output=True,
                                  text=True).stdout.strip()

        shutil.copytree(origin, full)
        head = git(origin, "rev-parse", "refs/heads/add-x402-conformance")
        for repo in (full, origin):
            blob = git(repo, "hash-object", "-w", "--stdin", given="planted\n")
            tree = git(repo, "mktree", given=git(repo, "ls-tree", head) + f"\n100644 blob {blob}\tnew.txt\n")
            commit = git(repo, "commit-tree", tree, "-p", head, "-m", "planted")
            git(repo, "update-ref", "refs/heads/add-x402-conformance", commit)
        (origin / "objects" / blob[:2] / blob[2:]).unlink()
        ran, program = where / "RAN", where / "program.sh"
        program.write_text(f'#!/bin/sh\necho ran >> "{ran}"\nexec git-upload-pack "$@"\n', encoding="utf-8")
        program.chmod(0o755)
        for key, value in {"core.repositoryformatversion": "1", "extensions.partialClone": "p", "remote.p.url": str(full),
                           "remote.p.promisor": "true", "remote.p.uploadpack": str(program)}.items():
            git(origin, "config", key, value)
        found = R.verify(where)
        self.assertFalse(ran.exists(), "a program of the folder was started")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot read its objects", found[0])
        # the plant is a real one: git in the folder does start it (a git that asks no promisor would make this test empty)
        subprocess.run(["git", "cat-file", "blob", blob], cwd=origin, capture_output=True)
        self.assertTrue(ran.exists(), "the plant does nothing, so this test shows nothing")

    def test_what_a_folder_gives_git_as_an_argument_is_a_full_hash_or_is_refused(self) -> None:
        where, _ = self.walked("node-server")
        good = json.loads((where / "forge.json").read_text(encoding="utf-8"))
        written = where / "written"
        for start in (f"--output={written}", "main", "HEAD~1", good["start"][:12], good["start"] + "\n", None, ["a"]):
            (where / "forge.json").write_text(json.dumps({**good, "start": start}), encoding="utf-8")
            found = R.verify(where)
            self.assertEqual(len(found), 1, start)
            self.assertIn("is no commit hash", found[0])
        self.assertFalse(written.exists())
        for change in ({"fixture": "../../../etc"}, {"fixture": None}, {"pulls": [{}]}, {"repository": 7}):
            (where / "forge.json").write_text(json.dumps({**good, **change}), encoding="utf-8")
            self.assertIn("no directory a run of the kit leaves", R.verify(where)[0])
        (where / "forge.json").write_text(json.dumps(good), encoding="utf-8")
        self.assertEqual(R.verify(where), [])
        (where / "origin.git/refs/heads/odd").write_text("--output=x\n", encoding="utf-8")
        self.assertIn("refs/heads/odd is no commit hash", R.verify(where)[0])
        (where / "origin.git/refs/heads/odd").unlink()
        # a pipe in the place of a file would keep the reader waiting, a large file would fill its memory
        os.mkfifo(where / "end-state.json")
        self.assertIn("end-state.json is no file of this kit", R.verify(where)[0])
        (where / "end-state.json").unlink()
        (where / "project/large.txt").write_bytes(b"0" * (R.LARGEST + 1))
        for argv in (["add", "large.txt"], ["commit", "-q", "-m", "large"], ["push", "-q", "origin", "HEAD"]):
            self.in_project(where, "git", *argv)
        self.assertEqual(R.end_state(where)["files_added"]["large.txt"], f"more than {R.LARGEST} bytes")
        self.assertEqual(R.verify(where), ["files_added: large.txt is not in the kit's end state"])

    def test_the_fixtures_cover_a_node_server_a_python_server_nothing_to_adopt_and_ci_already_there(self) -> None:
        self.assertEqual(R.fixtures(), ["ci-already-there", "node-server", "nothing-to-adopt", "python-server"])
        has = {name: {str(p.relative_to(R.FIXTURES / name)) for p in (R.FIXTURES / name).rglob("*") if p.is_file()}
               for name in R.fixtures()}
        self.assertLessEqual({"package.json", "package-lock.json", "server.js"}, has["node-server"])
        self.assertLessEqual({"requirements.txt", "Procfile", "server.py"}, has["python-server"])
        self.assertNotIn("402", (R.FIXTURES / "nothing-to-adopt/index.js").read_text(encoding="utf-8"))
        self.assertNotIn(ADDED, has["ci-already-there"], "its workflow has another name, so its content has to be read")
        self.assertIn("atsp-protocol/x402-conformance@",
                      (R.FIXTURES / "ci-already-there/.github/workflows/tests.yml").read_text(encoding="utf-8"))
        for name in R.fixtures():   # what the agent is given holds no answer
            where = Path(self.tmp.name) / f"given-{name}"
            R.prepare(name, where)
            self.assertFalse((where / "project/expected.json").exists())

    def test_the_kit_says_how_a_run_by_anyone_is_checked_with_verify(self) -> None:
        page = " ".join((ROOT / "agent/conformance/README.md").read_text(encoding="utf-8").split())
        for name in R.fixtures():
            self.assertIn(f"| `{name}` |", page)
        for said in ("tools/adopt_runner.py --prepare node-server ", "tools/adopt_runner.py --verify ", "end-state.json",
                     "is the answer", "asked for and not run", "It is not counted here"):
            self.assertIn(said, page)
        # the page's own commands, around a run
        where = Path(self.tmp.name) / "by-the-page"
        self.assertEqual(self.tool("--prepare", "node-server", str(where))[0], 0)
        self.assertEqual(self.tool("--verify", str(where))[0], 1, "nothing was done yet")
        R.Walk(self.workflow, where, R.expected("node-server")["given"]["answers"]).walk()
        self.assertEqual(self.tool("--verify", str(where)), (0, "the end state is the expected one"))


if __name__ == "__main__":
    unittest.main()
