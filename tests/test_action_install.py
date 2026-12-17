"""The Action installs only from its lockfile and runs no dependency's install script in a caller's job.

action.yml builds the TypeScript probe inside the CALLER's job (`npm ci` then `npm run build` in the Action's ts/). An
install script of any package in ts/package-lock.json would run there with the caller's token and environment.
`npm ci` installs exactly the lockfile (it fails when package.json and the lock disagree); `--ignore-scripts` stops
preinstall/install/postinstall scripts. The build itself is `tsc -p .`, which needs no install script.
Dev dependencies stay installed: the build needs typescript and @types/node, and the probe imports viem/accounts and
@x402/extensions/sign-in-with-x at run time for the SIWX checks (src/siwx.ts, src/binding.ts).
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

    def test_the_action_has_an_npm_step(self):
        self.assertTrue(any(c.startswith("npm ci") for c in self.cmds), self.cmds)

    def test_every_install_is_npm_ci_from_the_lockfile(self):
        installs = [c for c in self.cmds if re.match(r"npm\s+(i|install|add|ci)\b", c)]
        self.assertTrue(installs, self.cmds)
        for c in installs:
            self.assertTrue(c.startswith("npm ci"), f"not a lockfile install: {c}")

    def test_no_install_script_runs_in_the_callers_job(self):
        for c in self.cmds:
            if c.startswith("npm ci"):
                self.assertIn("--ignore-scripts", c, c)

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
