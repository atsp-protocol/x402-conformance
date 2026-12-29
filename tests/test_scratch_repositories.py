"""XC-602: no test is red by chance from git's own tidying. tests/scratch.py makes every repository of the tests."""
from __future__ import annotations

import ast
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import scratch

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
MAKES = ("init", "clone")
# git as a command of a shell line: at its start, or after ; & | or a line's end
SHELL = re.compile(r"(?:^|[;&|\n(])\s*git\b[^\n;&|]*?\s(?:init|clone)\b")


def _text(node: ast.AST) -> str | None:
    """The text of a string or an f-string, what it puts in as {}."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else "{}" for x in node.values)
    return None


def _is_git(node: ast.expr) -> bool:
    """git's name as the word of a command: "git", a list of its words put in with *, or a variable named after it."""
    return _text(node) == "git" or isinstance(node, ast.Starred) or isinstance(node, ast.Name) and "git" in node.id.lower()


def made_elsewhere(text: str) -> list[int]:
    """The lines on which a test makes or clones a repository by itself: 'init' or 'clone' as a word of a command, in a list, a
    tuple or the arguments of a call, or a shell line that begins with git, as a text or an f-string. A path such as
    join(d, "clone") is none, nor a text that an assertion looks for, nor a docstring.
    WHAT IT CAN'T SEE: a command put together in variables, and a helper that isn't named after git, such as
    self.g("init", d). Whoever writes one of these is not told."""
    tree = ast.parse(text)
    said: set[ast.AST] = set()   # texts that nobody runs
    for node in ast.walk(tree):
        name = ast.unparse(node.func).rsplit(".", 1)[-1] if isinstance(node, ast.Call) else ""
        if name.startswith("assert") or isinstance(node, ast.Expr) and _text(node.value) is not None:
            said |= set(ast.walk(node)) - {node}
    out = set()
    for node in ast.walk(tree):
        line = _text(node)
        if line is not None and node not in said and SHELL.search(line):
            out.add(node.lineno)   # type: ignore[attr-defined]
        words: list[ast.expr] = []
        called = False
        if isinstance(node, ast.List | ast.Tuple):
            words = node.elts
        elif isinstance(node, ast.Call) and ast.unparse(node.func).rsplit(".", 1)[-1] not in ("join", "joinpath", "Path"):
            words, called = node.args, "git" in ast.unparse(node.func).lower()
        for i, x in enumerate(words):
            if _text(x) in MAKES and node not in said:
                after = _text(words[i + 1]) if i + 1 < len(words) else None
                if called or (after or "").startswith("-") or any(_is_git(w) for w in words[:i]):
                    out.add(x.lineno)
    return sorted(out)


def config(at: Path, name: str) -> str:
    return subprocess.run(["git", "-C", str(at), "config", "--local", name], capture_output=True, text=True).stdout.strip()


class Made(unittest.TestCase):
    def test_each_is_made_in_the_one_place_with_both_switches_off(self) -> None:
        # not the one place, nor this file, whose planted lines are texts that nobody runs
        found = {f.name: lines for f in sorted(TESTS.glob("*.py")) if f.name not in ("scratch.py", Path(__file__).name)
                 for lines in [made_elsewhere(f.read_text(encoding="utf-8"))] if lines}
        self.assertEqual(found, {}, "a repository of a test is made by tests/scratch.py")
        uses = [f.name for f in TESTS.glob("test_*.py") if re.search(r"scratch\.(init|clone)\(", f.read_text(encoding="utf-8"))]
        self.assertGreater(len(uses), 20, "the search looked at the files that make them")
        with tempfile.TemporaryDirectory() as d:
            one, two, bare = Path(d, "one"), Path(d, "two"), Path(d, "bare.git")
            scratch.init(one, "-b", "main")
            (one / "a").write_text("a\n", encoding="utf-8")
            trace = Path(d, "trace")
            env = {**os.environ, "GIT_TRACE": str(trace)}
            who = ["git", "-C", str(one), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run([*who, "add", "-A"], check=True, env=env)
            subprocess.run([*who, "commit", "-q", "-m", "one"], check=True, env=env)
            scratch.clone(one, two)
            scratch.clone(one, bare, "--bare")
            for at in (one, two, bare):
                self.assertEqual([config(at, "gc.auto"), config(at, "maintenance.auto")], ["0", "false"], at.name)
            said = trace.read_text(encoding="utf-8")
            self.assertIn("commit", said)
            self.assertNotIn("maintenance run", said, "a commit there starts no tidying")

    def test_a_planted_one_made_elsewhere_is_named(self) -> None:
        for planted in ('subprocess.run(["git", "init", "-q", root], check=True)', 'run([*git, "clone", "-q", a, b])',
                        'git("init", "-q")', 'self.git(self.d, "clone", "-q", str(a), str(b))', 'git(where, "init")',
                        'cmd = ["git", "-C", d, "init"]', 'subprocess.run("cd x && git init .", shell=True)',
                        'subprocess.run(["bash", "-c", "git clone a b"])', 'subprocess.run(["git", "clone", a, b])',
                        'run(("git", "init", "-q", d))', 'run(f"git clone {a} {b}", shell=True)',
                        'run("git init -q " + d, shell=True)',
                        'run("git clone a b".split())', 'run([GIT, "clone", a, b])', 'run(f"cd {d} && git init")'):
            self.assertEqual(made_elsewhere(f"x = 1\n{planted}\n"), [2], planted)
        for free in ('scratch.init(root, "-b", "main")', 'scratch.clone(a, b, "--bare")', 'os.path.join(d, "clone")',
                     'Path(d, "init")', 'names = ("clone", "out")', 'self.assertIn("git clone", page)', 'x = d / "clone"',
                     'self.assertEqual(said, ["git clone a b"])', 'for n in ("clone", "out"): pass',
                     '"It says git clone twice"'):
            self.assertEqual(made_elsewhere(f"x = 1\n{free}\n"), [], free)

    def test_ci_runs_the_module_ten_times(self) -> None:
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        job = re.search(r"(?ms)^  ten-times:\n(.*?)(?=^  [a-z][a-z-]*:\n|\Z)", ci)
        assert job, "the job ten-times"
        loop = "for n in 1 2 3 4 5 6 7 8 9 10; do PYTHONPATH=src python3 -m unittest tests.test_discover_rows || exit 1; done"
        self.assertIn(loop, job[1])
        gate = re.search(r"(?ms)^  test:\n(.*?)(?=^  [a-z][a-z-]*:\n)", ci)
        assert gate
        self.assertIn("ten-times", gate[1], "the one check for the Python suite waits for it")


if __name__ == "__main__":
    unittest.main()
