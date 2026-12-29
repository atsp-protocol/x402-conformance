"""XC-387: a package names the commit it was built from, or says null. Each test works on a small clone of its own, with a
git identity of its own; nothing is published. The compiler and the build backend are fetched only where they are missing."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import scratch  # noqa: E402
from tools import source_commit as T  # noqa: E402

PY, TS = T.FILES
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
KEEP = (".gitignore", "README.md", "LICENSE", "pyproject.toml", "agent/catalog.json", "src/x402conf", "tools/source_commit.py",
        "ts/package.json", "ts/tsconfig.json", "ts/README.md", "ts/src")


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise AssertionError(f"{tool} is needed for this test: a missing tool fails, never skips")
    return path


def run(cmd: list[str], cwd: Path, ok: bool = True) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, timeout=300, check=False)
    if ok and r.returncode:
        raise AssertionError(f"{cmd} rc {r.returncode}\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r


def commit(root: Path, what: str) -> str:
    run(["git", "add", "-A"], root)
    run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "commit", "-q",
         "--allow-empty", "-m", what], root)
    return run(["git", "rev-parse", "HEAD"], root).stdout.strip()


class SourceCommit(unittest.TestCase):
    def folder(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="x402-commit-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def copy(self, ts: bool = False) -> Path:
        """The packages' sources in a folder of their own; with ts, the installed compiler is linked in."""
        d = self.folder() / "suite"
        for rel in KEEP:
            src, dst = ROOT / rel, d / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "source[_-]commit.txt"))
            else:
                shutil.copyfile(src, dst)
        if ts:
            if not (ROOT / "ts" / "node_modules").is_dir():
                run([need("npm"), "ci", "--no-audit", "--no-fund"], ROOT / "ts")
            (d / "ts" / "node_modules").symlink_to(ROOT / "ts" / "node_modules")
            (d / ".git" / "info").mkdir(parents=True, exist_ok=True)
        return d

    def clone(self, ts: bool = False) -> tuple[Path, str]:
        d = self.copy(ts)
        scratch.init(d)
        (d / ".git" / "info" / "exclude").write_text("ts/node_modules\n", encoding="utf-8")
        return d, commit(d, "one")

    def said(self, package: Path) -> str | None:
        """What this copy of the Python package says of itself, in a process of its own."""
        code = "import json;from x402conf.source_commit import source_commit as s;print(json.dumps(s()))"
        r = subprocess.run([sys.executable, "-c", code], cwd="/", capture_output=True, text=True, timeout=60, check=True,
                           env={**ENV, "PYTHONPATH": str(package.parent), "PYTHONDONTWRITEBYTECODE": "1"})
        got: str | None = json.loads(r.stdout)
        return got

    def said_ts(self, module: Path) -> str | None:
        r = run([need("node"), "--input-type=module", "-e",
                 f"const m=await import({json.dumps(module.as_uri())});console.log(JSON.stringify(m.sourceCommit()))"],
                Path("/"))
        got: str | None = json.loads(r.stdout)
        return got

    def pack(self, d: Path) -> Path:
        out = self.folder()
        run([need("npm"), "pack", "--silent", "--pack-destination", str(out)], d / "ts")
        with tarfile.open(next(out.glob("*.tgz"))) as t:
            t.extractall(out / "x", filter="data")
        return out / "x" / "package"

    def test_the_npm_package_that_is_packed_names_the_commit_it_was_packed_from(self) -> None:
        d, _first = self.clone(ts=True)
        (d / TS).write_text("0" * 40 + "\n", encoding="utf-8")   # left from an earlier build
        head = commit(d, "two")
        got = self.pack(d)
        self.assertEqual((got / "dist/src/source-commit.txt").read_text("utf-8").split()[0], head)
        self.assertEqual(self.said_ts(got / "dist/src/source-commit.js"), head)
        # packed where nobody knows the commit (a copy in a container): no file, not the one that was left there
        shutil.rmtree(d / ".git")
        bare = self.pack(d)
        self.assertFalse((bare / "dist/src/source-commit.txt").exists())
        self.assertIsNone(self.said_ts(bare / "dist/src/source-commit.js"))

    def test_the_wheel_that_is_built_after_the_tool_names_the_commit(self) -> None:
        d, head = self.clone()
        self.assertEqual(T.write(d), 0)
        out = self.folder()
        here = ["--no-index", "--no-build-isolation"] if importlib.util.find_spec("setuptools") else []
        run([sys.executable, "-m", "pip", "wheel", "--quiet", "--no-deps", *here, "-w", str(out), str(d)], d)
        with zipfile.ZipFile(next(out.glob("*.whl"))) as z:
            z.extractall(out / "x")
        self.assertEqual((out / "x/x402conf/source_commit.txt").read_text("utf-8").split()[0], head)
        self.assertEqual(self.said(out / "x/x402conf"), head)

    def test_without_the_file_a_checkout_asks_git_and_an_installed_package_says_null(self) -> None:
        d, head = self.clone()
        self.assertFalse((d / PY).exists())
        self.assertEqual(self.said(d / "src/x402conf"), head)
        self.assertIsNone(self.said(self.copy() / "src/x402conf"))
        broken = self.copy() / "src/x402conf"
        (broken / "source_commit.txt").write_text("v2.0.0\n", encoding="utf-8")
        self.assertIsNone(self.said(broken), "what is no commit is not repeated")

    def test_the_tool_refuses_a_tree_with_uncommitted_changes(self) -> None:
        d, head = self.clone()
        with (d / "README.md").open("a", encoding="utf-8") as f:
            f.write("changed\n")
        for pack in (False, True):
            self.assertEqual(T.write(d, pack=pack), 1)
            self.assertFalse((d / PY).exists() or (d / TS).exists())
        run(["git", "checkout", "-q", "--", "README.md"], d)
        self.assertEqual(T.write(d, commit="1" * 40), 1, "a commit that is not the checked-out one")
        self.assertEqual(T.write(d, commit=head), 0)
        self.assertEqual({(d / rel).read_text("utf-8").split()[0] for rel in T.FILES}, {head})
        self.assertEqual(T.write(self.copy()), 1, "no checkout, and not npm's step: refused")

    def test_the_two_files_are_ignored_by_git(self) -> None:
        d, _head = self.clone()
        self.assertEqual(T.write(d), 0)
        self.assertEqual(run(["git", "status", "--porcelain"], d).stdout, "")
        self.assertEqual(run(["git", "check-ignore", PY, TS], ROOT).stdout.split(), [PY, TS])
        self.assertEqual(run(["git", "ls-files", PY, TS], ROOT).stdout, "")

    def test_the_release_and_the_deploy_steps_run_the_tool_first(self) -> None:
        line = "python3 tools/source_commit.py"
        for page, build in (("docs/RELEASES.md", "python3 -m build"), ("deploy/cloudflare/DEPLOY.md", "npx wrangler deploy")):
            with self.subTest(page=page):
                text = (ROOT / page).read_text(encoding="utf-8")
                at = text.index(line)
                self.assertIn(build, text[at:at + 400], "the build stands right after the tool")
        self.assertTrue(json.loads((ROOT / "ts/package.json").read_text("utf-8"))["scripts"]["prepack"]
                        .startswith("python3 ../tools/source_commit.py --pack && "))

    def test_the_catalogue_hash_in_the_source_is_the_hash_of_the_catalogue(self) -> None:
        self.assertEqual(T.catalogue(check=True), 0, "run python3 tools/source_commit.py --catalogue")
        d = self.copy()
        with (d / T.CATALOGUE).open("a", encoding="utf-8") as f:
            f.write("\n")
        self.assertEqual(T.catalogue(d, check=True), 1)
        self.assertEqual((T.catalogue(d), T.catalogue(d, check=True)), (0, 0))

    def users_project(self) -> tuple[Path, str]:
        """Somebody's repository that carries both our packages, tracked, as a careless project commits them."""
        mine = self.folder() / "shop"
        shutil.copytree(self.copy() / "src/x402conf", mine / "src/x402conf")   # the same relative place as ours, on purpose
        scratch.init(mine)
        return mine, commit(mine, "a shop")

    def test_inside_a_users_own_repository_the_commit_is_null_and_never_theirs(self) -> None:
        mine, theirs = self.users_project()
        self.assertIsNone(self.said(mine / "src/x402conf"))
        (mine / PY).write_text("a" * 40 + "\n", encoding="utf-8")
        self.assertEqual(self.said(mine / "src/x402conf"), "a" * 40, "the file of the build, which is ours")
        d, _head = self.clone(ts=True)
        shutil.copytree(self.pack(d), mine / "node_modules/x402-conformance-svm")
        (mine / "node_modules/x402-conformance-svm/dist/src/source-commit.txt").unlink()
        commit(mine, "with node_modules")
        self.assertIsNone(self.said_ts(mine / "node_modules/x402-conformance-svm/dist/src/source-commit.js"))
        self.assertNotEqual(self.said(mine / "src/x402conf"), theirs)

    def test_in_a_checkout_git_wins_over_a_file_left_from_a_build_and_changes_give_null(self) -> None:
        d, first = self.clone(ts=True)
        self.assertEqual(T.write(d), 0)
        run([need("npm"), "run", "build", "--silent"], d / "ts")
        second = commit(d, "two")
        module = d / "ts/dist/src/source-commit.js"
        self.assertNotEqual(first, second)
        self.assertEqual((d / PY).read_text("utf-8").split()[0], first)
        self.assertEqual((self.said(d / "src/x402conf"), self.said_ts(module)), (second, second))
        (d / "left-by-pip.txt").write_text("untracked\n", encoding="utf-8")
        self.assertEqual((self.said(d / "src/x402conf"), self.said_ts(module)), (second, second))
        # asking writes nothing: a file whose time moved makes `git status` refresh the index, unless it is told not to
        index = d / ".git" / "index"
        os.utime(d / "README.md", (1, 1))
        before = index.read_bytes()
        self.assertEqual((self.said(d / "src/x402conf"), self.said_ts(module)), (second, second))
        self.assertEqual(index.read_bytes(), before, "the user's index is untouched")
        run(["git", "status"], d)
        self.assertNotEqual(index.read_bytes(), before, "an ordinary git status does write it")
        with (d / "README.md").open("a", encoding="utf-8") as f:
            f.write("changed\n")
        self.assertEqual((self.said(d / "src/x402conf"), self.said_ts(module)), (None, None))


if __name__ == "__main__":
    unittest.main()
