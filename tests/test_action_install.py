"""The Action installs nothing in a caller's job: it runs a prebuilt probe that is committed to this repository.

action.yml once built the TypeScript probe inside the CALLER's job (`npm ci` then `npm run build`), so an install script
of any package in the lockfile would have run there with the caller's token and environment. Since XC-294 the probe is
built once, here, by tools/build_action.py in a pinned image (action-dist/, its --check byte for byte and tracked by
git), and action.yml runs that file: no npm command runs in the caller's job at all.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def npm_commands(text):
    """Every npm invocation in the run: blocks of action.yml, one string each (continuation lines joined)."""
    code = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))   # comments are not commands
    joined = re.sub(r"\\\s*\n\s*", " ", code)
    return [m.group(0).strip() for m in re.finditer(r"\bnpm\s+[^\n&|;)]*", joined)]


class ActionInstall(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "action.yml").read_text(encoding="utf-8")
        self.cmds = npm_commands(self.text)

    def test_the_action_installs_nothing_in_the_callers_job(self):
        installs = [c for c in self.cmds if re.match(r"npm\s+(i|install|add|ci|run|exec)\b", c)]
        self.assertEqual(installs, [], "the Action runs the prebuilt probe; no npm install or build in the caller's job")

    def test_the_action_runs_the_committed_prebuilt_probe(self):
        import subprocess
        self.assertIn("action-dist/dist/src/probe.mjs", self.text)
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "action-dist/dist/src/probe.mjs"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "the prebuilt probe must be tracked by git, not only present on disk")

    def test_no_install_script_runs_in_the_callers_job(self):
        for c in self.cmds:
            if c.startswith("npm ci"):
                self.assertIn("--ignore-scripts", c, c)

    def test_the_build_tool_starts_docker_for_its_two_uses_alone(self):
        # --help and a mistyped word once started the container and wrote action-dist/ again
        import os
        import stat
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            called = Path(tmp) / "called"
            docker = Path(tmp) / "docker"
            docker.write_text(f'#!/bin/sh\necho x >> "{called}"\nexit 1\n', encoding="utf-8")
            docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
            env = {**os.environ, "PATH": tmp + os.pathsep + os.environ["PATH"]}

            def run(*words):
                return subprocess.run([sys.executable, str(ROOT / "tools" / "build_action.py"), *words], env=env,
                                      capture_output=True, text=True, timeout=60)
            shown = run("--help")
            self.assertEqual((shown.returncode, "--check" in shown.stdout), (0, True))
            for words in (["--chek"], ["--check", "x"], ["build"]):
                self.assertEqual(run(*words).returncode, 2, words)
            self.assertFalse(called.exists(), "none of these starts a container")
            run("--check")
            self.assertTrue(called.exists(), "--check still does")

    def test_the_lockfile_is_committed(self):
        self.assertTrue((ROOT / "ts" / "package-lock.json").is_file())

    def test_the_build_needs_no_install_script(self):
        import json
        pkg = json.loads((ROOT / "ts" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["scripts"]["build"], "tsc -p .")
        for hook in ("preinstall", "install", "postinstall", "prepare"):
            self.assertNotIn(hook, pkg.get("scripts", {}), f"ts/package.json has a {hook} script")


if __name__ == "__main__":
    unittest.main()
