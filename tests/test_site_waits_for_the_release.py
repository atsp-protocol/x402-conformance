"""The site of a version that is not released does not go out. From the merge of a release until its cut the tree names
commands that no registry serves yet; the deploy waits for the tag of the tree's own version, the run says so in a line
a person reads, and the cut starts the workflow itself. The step is RUN here, against a repository of this test."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest

import yaml
from tests.step_env import step_env

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def flow() -> dict:
    with open(os.path.join(ROOT, ".github", "workflows", "pages.yml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_step(script: str, version: str, tagged: bool) -> tuple[int, str, str]:
    """The step's own script in a clone whose origin has, or lacks, the tag of `version`: (rc, outputs, summary)."""
    with tempfile.TemporaryDirectory() as d:
        origin, clone = os.path.join(d, "origin"), os.path.join(d, "clone")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main"]
        subprocess.run([*git, "init", "-q", origin], check=True)
        with open(os.path.join(origin, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write(f'[project]\nname = "x"\nversion = "{version}"\n')
        subprocess.run([*git, "-C", origin, "add", "."], check=True)
        subprocess.run([*git, "-C", origin, "commit", "-qm", "one"], check=True)
        if tagged:
            subprocess.run([*git, "-C", origin, "tag", f"v{version}"], check=True)
        subprocess.run([*git, "-C", origin, "tag", "v0.0.1"], check=True)   # another version's tag is no release of this one
        subprocess.run([*git, "clone", "-q", origin, clone], check=True)
        out, summary = os.path.join(d, "out"), os.path.join(d, "summary")
        env = step_env(d, GITHUB_OUTPUT=out, GITHUB_STEP_SUMMARY=summary)
        r = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=clone, env=env, capture_output=True, text=True)

        def text(p: str) -> str:
            if not os.path.exists(p):
                return ""
            with open(p, encoding="utf-8") as f:
                return f.read()
        return r.returncode, text(out), text(summary) + r.stdout


class Site(unittest.TestCase):
    def test_the_site_of_an_unreleased_version_is_held_and_the_run_says_so(self) -> None:
        build, deploy = flow()["jobs"]["build"], flow()["jobs"]["deploy"]
        step = next(s for s in build["steps"] if s.get("id") == "released")
        self.assertEqual(build["outputs"]["released"], "${{ steps.released.outputs.released }}")
        self.assertEqual(deploy["if"], "github.ref == 'refs/heads/main' && needs.build.outputs.released == 'true'")
        self.assertEqual(deploy["needs"], "build")
        # the merge of a release: the tree says 9.9.9 and no such tag exists
        rc, out, said = run_step(step["run"], "9.9.9", tagged=False)
        self.assertEqual((rc, out.strip()), (0, "released=false"), said)
        for part in ("THE SITE IS NOT DEPLOYED BY THIS RUN", "this tree is version 9.9.9", "no tag v9.9.9 exists yet",
                     "The site stays as the last deploy left it", "The cut of 9.9.9 deploys it"):
            self.assertIn(part, said)
        # between releases, and at the cut: the tag is there
        rc, out, said = run_step(step["run"], "9.9.9", tagged=True)
        self.assertEqual((rc, out.strip()), (0, "released=true"), said)
        self.assertIn("Version 9.9.9 is released (the tag v9.9.9 exists): the site goes out, from the tree ", said)
        # a tree without a version stops the run: nothing is deployed on a guess
        rc, out, _ = run_step(step["run"].replace("['project']['version']", "['project'].get('nothing', 'x')"), "9.9.9", True)
        self.assertEqual((rc == 0, out), (False, ""))
        # and the cut can start it by hand
        self.assertIn("workflow_dispatch", flow()[True])

    def test_a_removal_that_cannot_wait_goes_out_from_main_as_it_was_before_the_release_came_in(self) -> None:
        # while a release is merged and not cut nothing of main goes out; the start by hand names another tree, the build
        # checks THAT tree out, and the step asks what that tree holds
        tree = flow()[True]["workflow_dispatch"]["inputs"]["tree"]
        self.assertEqual((tree["required"], tree["default"]), (False, ""))
        checkout = flow()["jobs"]["build"]["steps"][0]
        self.assertEqual(checkout["uses"], "actions/checkout@v4")
        self.assertEqual(checkout["with"]["ref"], "${{ inputs.tree || github.sha }}")
        with open(os.path.join(ROOT, ".github", "workflows", "pages.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("inputs.tree"), 1, "the name goes to the checkout alone, and into no shell line")
        step = next(s for s in flow()["jobs"]["build"]["steps"] if s.get("id") == "released")
        self.assertNotIn("inputs.", step["run"])
        self.assertNotIn("github.event", step["run"])
        self.assertEqual(step["shell"], "bash", "the Action runs it as this test does: bash -eo pipefail")
        with tempfile.TemporaryDirectory() as d:
            origin = os.path.join(d, "origin")
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main"]

            def at(*args: str) -> str:
                return subprocess.run([*git, "-C", origin, *args], check=True, capture_output=True, text=True).stdout.strip()

            def commit(version: str, name: str) -> str:
                with open(os.path.join(origin, "pyproject.toml"), "w", encoding="utf-8") as f:
                    f.write(f'[project]\nname = "x"\nversion = "{version}"\n')
                with open(os.path.join(origin, name), "w", encoding="utf-8") as f:
                    f.write(name)
                at("add", ".")
                at("commit", "-qm", name)
                return at("rev-parse", "HEAD")

            def step_on(name: str) -> tuple[int, str, str, str]:
                """The step in a checkout of the tree `name` as the Action makes it: ONE commit, that one branch, no tag."""
                clone, out, summary = (os.path.join(d, n) for n in ("clone", "out", "summary"))
                subprocess.run(["rm", "-rf", clone, out, summary], check=True)
                subprocess.run([*git, "clone", "-q", "--depth", "1", "--single-branch", "--no-tags", "--branch", name,
                                f"file://{origin}", clone], check=True, capture_output=True)
                env = step_env(d, GITHUB_OUTPUT=out, GITHUB_STEP_SUMMARY=summary)
                script = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]]
                r = subprocess.run(script, cwd=clone, env=env, capture_output=True, text=True)
                got = []
                for p in (out, summary):
                    if os.path.exists(p):
                        with open(p, encoding="utf-8") as f:
                            got.append(f.read())
                    else:
                        got.append("")
                return r.returncode, got[0].strip(), got[1], clone

            # main: the release 9.9.8 with its tag, then a row that was merged AFTER the tag
            subprocess.run([*git, "init", "-q", origin], check=True)
            tag = commit("9.9.8", "the-release")
            at("tag", "v9.9.8")
            row = commit("9.9.8", "a-row-merged-after-the-tag")
            # the next release's branch: a page of it, still under the old version; then its version line moves
            at("checkout", "-qb", "release")
            early = commit("9.9.8", "a-page-of-the-next-release")
            at("branch", "early", early)
            moved = commit("9.9.9", "the-version-line-moves")
            # and a removal that can't wait, made on main as it is
            at("checkout", "-qb", "fix", row)
            os.remove(os.path.join(origin, "a-row-merged-after-the-tag"))
            fix = commit("9.9.8", "one-row-taken-off")
            at("checkout", "-q", "main")

            # NOTHING WAITS YET: main goes out, as every merge does; a tree beside main does not, whatever it holds
            rc, out, said, _ = step_on("main")
            self.assertEqual((rc, out), (0, "released=true"), said)
            for beside in ("early", "fix"):
                rc, out, said, _ = step_on(beside)
                self.assertEqual((rc, out), (0, "released=false"), said)
                self.assertIn("this tree is not main, and main is not waiting for a release: nothing is held", said)
                self.assertIn("Merge the change into main: it goes out at once.", said)

            # THE RELEASE IS MERGED, BY ONE MERGE, AND NOT CUT
            at("merge", "-q", "--no-ff", "-m", "the release comes in", "release")
            rc, out, said, _ = step_on("main")
            self.assertEqual((rc, out), (0, "released=false"), said)
            self.assertIn("this tree is version 9.9.9, and no tag v9.9.9 exists yet", said)
            self.assertIn(f"make it on a branch of {row} (main as it was before version 9.9.9 came in, with every row merged "
                          "since the last release), and start this workflow by hand on main with that branch as its tree", said)
            for other in (tag, early, moved):
                self.assertNotIn(other, said, "not the tag's commit (the row would be gone), and no commit of the release")
            # the removal, made on the commit that the run names: it goes out, with the row's neighbours and without the release
            rc, out, said, clone = step_on("fix")
            self.assertEqual((rc, out), (0, "released=true"), said)
            self.assertIn(f"the site goes out, from the tree {fix[:12]}.", said)
            self.assertTrue(os.path.exists(os.path.join(clone, "the-release")))
            self.assertFalse(os.path.exists(os.path.join(clone, "a-row-merged-after-the-tag")), "the one row is off")
            self.assertFalse(os.path.exists(os.path.join(clone, "a-page-of-the-next-release")))
            # THE RELEASE'S OWN BRANCH BEFORE ITS VERSION MOVES, named by hand: its file still says 9.9.8, which is released,
            # and it holds a page of 9.9.9. Held, and the run names no commit of the release
            rc, out, said, _ = step_on("early")
            self.assertEqual((rc, out), (0, "released=false"), said)
            self.assertIn("this tree names version 9.9.8, which is released, but it holds 1 commit(s) of main that came in "
                          f"after {row}: commits of version 9.9.9, which is not released", said)
            self.assertIn(f"make it on a branch of {row} (main as it was", said)
            for other in (tag, early, moved):
                self.assertNotIn(other, said)
            # the release's branch itself: held as main is, and the same commit named
            rc, out, said, _ = step_on("release")
            self.assertEqual((rc, out), (0, "released=false"), said)
            self.assertIn(f"make it on a branch of {row} (main as it was", said)
            self.assertNotIn(early, said)

            # WHAT CAN'T BE ASKED HOLDS OR STOPS, AND NEVER RELEASES: main gone from the origin
            at("checkout", "-q", "fix")
            at("branch", "-qD", "main")
            rc, out, said, _ = step_on("fix")
            self.assertNotEqual(rc, 0)
            self.assertNotIn("released=true", out)

if __name__ == "__main__":
    unittest.main()
