"""tools/interdeps.py: the committed map is current and the docs match the code, and each kind of drift is caught.

Every negative test copies the tracked tree to a temporary directory, breaks one thing and runs the tool with
--root on the copy, so the checker is shown to fail on exactly what it claims to catch."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import scratch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "interdeps.py")
ROW = re.compile(r"^\| XC-M?\d+ \|[^|]*\| (XC-M?\d+-AC\d+[a-z]?): ")      # a docs/VV.md row, and its criterion
SPLIT = re.compile(r"(?<!\\)\|")                                 # the cell breaks of a row
NEW_CHECK = '    "R98": {"profile": "resilience", "basis": "x"},\n'


# XC-174: `interdeps --docs` spends most of its time in one generator check, `tools/mutation_matrix.py --check`, which
# loads the checks and runs every faulty double and named test (about 3.5 s). No test in this module is about that
# tool, and its answer depends only on the files below. So run() starts interdeps through this wrapper, which reuses
# the real answer for the same inputs: the key is a hash of every .py under src/ and tests/, ts/test/*.ts,
# tools/mutation_matrix.py and the committed docs/site/mutation-matrix.json, so a test that edits any of them gets a
# real run. Every other call, and every --write, runs as in production.
_CACHE = tempfile.mkdtemp(prefix="interdeps-mm-")
_WRAPPER = r"""
import hashlib, importlib.util, json, os, sys
tool, cache = sys.argv[1], os.environ["X402_INTERDEPS_TEST_CACHE"]
spec = importlib.util.spec_from_file_location("interdeps_under_test", tool)
m = importlib.util.module_from_spec(spec)
sys.modules["interdeps_under_test"] = m
spec.loader.exec_module(m)
real = m.run_tool
MM = "tools/mutation_matrix.py"


def inputs_hash(root):
    h = hashlib.sha256()
    for base, ext in (("src", ".py"), ("tests", ".py"), (os.path.join("ts", "test"), ".ts")):
        for dp, dn, fn in os.walk(os.path.join(root, base)):
            dn.sort()
            for f in sorted(fn):
                if f.endswith(ext):
                    q = os.path.join(dp, f)
                    h.update(os.path.relpath(q, root).encode() + b"\0")
                    with open(q, "rb") as fh:
                        h.update(fh.read())
    for f in (MM, "docs/site/mutation-matrix.json"):
        q = os.path.join(root, f)
        h.update(f.encode() + b"\0")
        if os.path.exists(q):
            with open(q, "rb") as fh:
                h.update(fh.read())
        else:
            h.update(b"<missing>")
    return h.hexdigest()


def run_tool(root, tool_, args):
    if tool_ != MM or "--write" in args:
        return real(root, tool_, args)
    key = hashlib.sha256("\0".join([tool_, *args, inputs_hash(root)]).encode()).hexdigest()
    path = os.path.join(cache, key + ".json")
    if os.path.exists(path):
        with open(path) as fh:
            rc, out = json.load(fh)
        return rc, out
    rc, out = real(root, tool_, args)
    with open(path, "w") as fh:
        json.dump([rc, out], fh)
    return rc, out


m.run_tool = run_tool
sys.argv = [tool, *sys.argv[2:]]
sys.exit(m.main(sys.argv))
"""


def tearDownModule() -> None:
    shutil.rmtree(_CACHE, ignore_errors=True)


def run(*args: str, root: str = ROOT) -> tuple[int, str]:
    env = {**os.environ, "X402_INTERDEPS_TEST_CACHE": _CACHE}
    p = subprocess.run([sys.executable, "-c", _WRAPPER, TOOL, "--root", root, *args], capture_output=True, text=True,
                       timeout=120, env=env)
    return p.returncode, p.stdout + p.stderr


def edit(root: str, path: str, old: str, new: str) -> None:
    f = os.path.join(root, path)
    with open(f, encoding="utf-8") as h:
        text = h.read()
    assert old in text, f"{old!r} not in {path}"
    with open(f, "w", encoding="utf-8") as h:
        h.write(text.replace(old, new, 1))


def append(root: str, path: str, text: str) -> None:
    with open(os.path.join(root, path), "a", encoding="utf-8") as h:
        h.write(text)


def _tool():
    """tools/interdeps.py as a module, for the functions that write a docs/VV.md cell."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("interdeps_tool", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _unspan(cell: str) -> str:
    """What a reader sees in an artefact cell made of code spans joined by <br>: the reverse of the tool's rule, written
    apart from it (the fence is the opening run of backticks; one space inside each end goes when both ends have one,
    as CommonMark strips it; \\| is the table's |)."""
    lines = []
    for part in cell.strip().split("<br>"):
        if not part:
            lines.append("")
            continue
        n = len(part) - len(part.lstrip("`"))
        assert n and part.endswith("`" * n), part
        body = part[n:-n].replace("\\|", "|")
        if body.startswith(" ") and body.endswith(" ") and body.strip(" "):
            body = body[1:-1]
        lines.append(body)
    return "\n".join(lines)


class Interdeps(unittest.TestCase):
    copy: str
    tmp: tempfile.TemporaryDirectory[str]

    @classmethod
    def setUpClass(cls) -> None:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "src-tree")
        for f in files.splitlines():
            if not os.path.isfile(os.path.join(ROOT, f)):
                continue
            os.makedirs(os.path.dirname(os.path.join(cls.src, f)) or cls.src, exist_ok=True)
            shutil.copy2(os.path.join(ROOT, f), os.path.join(cls.src, f))
        # the copy holds the working tree, so the map the tool writes there is the one to compare against
        rc, out = run(root=cls.src)
        assert rc == 0, out

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self._copy = ""

    @property
    def copy(self) -> str:
        """This test's own copy of the tree, made on first use (XC-174: nine tests here only read the real tree)."""
        if not self._copy:
            self._copy = tempfile.mkdtemp(dir=self.tmp.name)
            os.rmdir(self._copy)
            shutil.copytree(self.src, self._copy)
        return self._copy

    # ---------------- the real tree ----------------
    def test_committed_map_is_current(self) -> None:
        rc, out = run("--check")
        self.assertEqual(rc, 0, out)

    def test_no_drift_in_the_tree(self) -> None:
        rc, out = run("--drift")
        self.assertEqual(rc, 0, out)

    def test_versions_match_the_python_package(self) -> None:
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as h:
            m = re.search(r'^version\s*=\s*"([^"]+)"', h.read(), re.M)
        assert m
        rc, out = run("--versions", m.group(1))
        self.assertEqual(rc, 0, out)

    def test_map_has_a_mermaid_graph_every_task_and_every_built_check(self) -> None:
        with open(os.path.join(ROOT, "docs", "INTERDEPENDENCY.md"), encoding="utf-8") as h:
            text = h.read()
        self.assertRegex(text, r"(?m)^```mermaid$")
        with open(os.path.join(ROOT, "proofline.json"), encoding="utf-8") as h:
            for t in json.load(h)["tasks"]:
                self.assertIn(f"| {t['id']} ", text)
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from x402conf import spec as S

        for c in S.CATALOG:
            self.assertRegex(text, rf"(?m)^\| {re.escape(c)} \| built \|")

    def test_two_claims_on_separate_branches_regenerate_maps_that_merge_cleanly(self) -> None:
        """The Mermaid class statements are one task per line, so two pull requests that each claim a different task
        and regenerate the map merge without a conflict (each changes its own class line and its own table row)."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from unittest import mock

        import interdeps as I

        real = I.read
        base = json.loads(real(ROOT, "vv/claims.json"))
        open_ids = [t["id"] for t in I.tasks(ROOT) if t["_status"] == "signed"]
        done = set(base["done"])
        # two open tasks with a done task between them in contract order, so their class lines are not neighbours
        order = [t["id"] for t in I.tasks(ROOT)]
        a = b = None
        for x in open_ids:
            for y in open_ids:
                i, j = order.index(x), order.index(y)
                if i < j and any(order[k] in done for k in range(i + 1, j)):
                    a, b = x, y
                    break
            if a:
                break
        self.assertTrue(a and b, "need two open tasks with a done task between them")

        def build_with(extra: list[str]) -> str:
            def rd(r: str, p: str) -> str:
                if p == "vv/claims.json":
                    return json.dumps(dict(base, done=base["done"] + extra))
                return real(r, p)
            with mock.patch.object(I, "read", rd):
                return I.build(ROOT)

        d = tempfile.mkdtemp(prefix="interdeps-merge-")
        self.addCleanup(shutil.rmtree, d, True)
        paths = {}
        for name, extra in (("base", []), ("a", [a]), ("b", [b]), ("both", [a, b])):
            paths[name] = os.path.join(d, name + ".md")
            with open(paths[name], "w", encoding="utf-8") as h:
                h.write(build_with(extra))
        r = subprocess.run(["git", "merge-file", "-p", paths["a"], paths["base"], paths["b"]],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"claiming {a} and {b} on two branches conflicts in the map")
        with open(paths["both"], encoding="utf-8") as h:
            self.assertEqual(r.stdout, h.read())

    def test_the_build_is_deterministic(self) -> None:
        run(root=self.copy)
        with open(os.path.join(self.copy, "docs", "INTERDEPENDENCY.md"), encoding="utf-8") as h:
            first = h.read()
        run(root=self.copy)
        with open(os.path.join(self.copy, "docs", "INTERDEPENDENCY.md"), encoding="utf-8") as h:
            self.assertEqual(h.read(), first)

    # ---------------- the control: an untouched copy passes ----------------
    def test_control_an_untouched_copy_passes(self) -> None:
        for args in (("--check",), ("--drift",)):
            rc, out = run(*args, root=self.copy)
            self.assertEqual(rc, 0, f"{args}: {out}")

    # ---------------- a stale map ----------------
    def test_a_hand_edited_map_is_stale(self) -> None:
        append(self.copy, "docs/INTERDEPENDENCY.md", "\nan edit by hand\n")
        rc, out = run("--check", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("stale", out)

    def test_a_new_file_in_a_component_keeps_the_map_current(self) -> None:
        # Two pull requests that each add a file must not stale each other's committed map.
        append(self.copy, "docs/proposals/contract-addendum-zz-probe.json", "{}\n")
        rc, out = run("--check", root=self.copy)
        self.assertEqual(rc, 0, out)

    def test_a_new_check_without_regenerating_the_map_is_stale(self) -> None:
        edit(self.copy, "src/x402conf/spec.py", '    "R14": {', NEW_CHECK + '    "R14": {')
        rc, out = run("--check", root=self.copy)
        self.assertEqual(rc, 1, out)

    def test_a_new_contract_task_without_regenerating_the_map_is_stale(self) -> None:
        f = os.path.join(self.copy, "proofline.json")
        with open(f, encoding="utf-8") as h:
            c = json.load(h)
        c["tasks"].append({"id": "XC-99", "title": "a task added later", "phase": "implement", "criteria": []})
        with open(f, "w", encoding="utf-8") as h:
            json.dump(c, h)
        rc, out = run("--check", root=self.copy)
        self.assertEqual(rc, 1, out)

    # ---------------- check ids ----------------
    def test_a_doc_naming_an_unknown_check_id_is_drift(self) -> None:
        append(self.copy, "docs/USING.md", "\nR99 checks something that does not exist.\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("check id R99 is named in docs/USING.md but is neither built nor planned", out)

    def test_a_built_check_no_doc_names_is_drift(self) -> None:
        edit(self.copy, "src/x402conf/spec.py", '    "R14": {', NEW_CHECK + '    "R14": {')
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("check id R98 is built but no doc names it", out)

    def test_a_planned_check_named_by_a_task_is_not_drift(self) -> None:
        # R12 and R13 are planned by XC-17's title; naming them in a doc is fine
        append(self.copy, "docs/USING.md", "\nR12 and R13 are planned.\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 0, out)

    # ---------------- CLI flags ----------------
    def test_a_doc_naming_a_flag_the_cli_lacks_is_drift(self) -> None:
        append(self.copy, "README.md", "\n```\nx402conf live https://f.example --no-such-flag\n```\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("x402conf flag --no-such-flag is in README.md but not in the code", out)

    def test_a_doc_naming_a_flag_the_node_cli_lacks_is_drift(self) -> None:
        append(self.copy, "ts/README.md", "\n`npx x402-conformance-svm probe --resource http://x/paid --turbo`\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("x402conf-svm flag --turbo is in ts/README.md but not in the code", out)

    def test_a_flag_no_doc_names_is_drift(self) -> None:
        edit(self.copy, "src/x402conf/cli.py", 'rp.add_argument("--dir"',
             'rp.add_argument("--undocumented-switch", action="store_true")\n    rp.add_argument("--dir"')
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("x402conf flag --undocumented-switch is in the code but no doc names it", out)

    def test_a_node_cli_flag_no_doc_names_is_drift(self) -> None:
        edit(self.copy, "ts/src/cli.ts", 'const BOOL = new Set(["--share",', 'const BOOL = new Set(["--quietly", "--share",')
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("x402conf-svm flag --quietly is in the code but no doc names it", out)

    # ---------------- Action inputs ----------------
    def test_a_doc_using_an_input_the_action_lacks_is_drift(self) -> None:
        append(self.copy, "docs/USING.md", "\n```yaml\n      - uses: atsp-protocol/x402-conformance@v1\n"
                                           "        with:\n          resource-url: http://127.0.0.1:4020/paid\n"
                                           "          no-such-input: yes\n```\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("Action input no-such-input is in docs/USING.md but not in action.yml", out)
        self.assertNotIn("Action input resource-url is in", out)

    def test_an_input_no_doc_names_is_drift(self) -> None:
        edit(self.copy, "action.yml", "\n  crash:\n",
             "\n  undocumented-input:\n    description: x\n    required: false\n    default: \"\"\n  crash:\n")
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("Action input undocumented-input is in action.yml but no doc names it", out)

    # ---------------- versions ----------------
    def test_versions_that_disagree_are_drift(self) -> None:
        f = os.path.join(self.copy, "ts", "mcp", "package.json")
        with open(f, encoding="utf-8") as h:
            p = json.load(h)
        p["version"] = "0.0.1"
        with open(f, "w", encoding="utf-8") as h:
            json.dump(p, h)
        rc, out = run("--drift", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("package versions disagree", out)
        self.assertIn("ts/mcp/package.json=0.0.1", out)

    def test_versions_other_than_the_one_asked_for_fail(self) -> None:
        rc, out = run("--versions", "0.0.0", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("not 0.0.0", out)

    def test_versions_at_a_ref_read_that_ref_not_the_working_tree(self) -> None:
        # A release task's version criterion names a tag; the check must hold after the next bump, so it reads the tag.
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as h:
            m = re.search(r'^version\s*=\s*"([^"]+)"', h.read(), re.M)
        assert m
        current = m.group(1)
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", self.copy]
        scratch.init(self.copy)
        subprocess.run([*g, "add", "-A"], check=True)
        subprocess.run([*g, "commit", "-q", "-m", "release"], check=True)
        subprocess.run([*g, "tag", "vtest"], check=True)
        f = os.path.join(self.copy, "ts", "mcp", "package.json")
        with open(f, encoding="utf-8") as h:
            p = json.load(h)
        p["version"] = "0.0.1"
        with open(f, "w", encoding="utf-8") as h:
            json.dump(p, h)
        rc, out = run("--versions", current, root=self.copy)
        self.assertEqual(rc, 1, out)  # the working tree moved on
        rc, out = run("--versions", current, "--at", "vtest", root=self.copy)
        self.assertEqual(rc, 0, out)  # the tag still is the release
        self.assertIn("at vtest", out)
        rc, out = run("--versions", "0.0.1", "--at", "vtest", root=self.copy)
        self.assertEqual(rc, 1, out)
        rc, out = run("--versions", current, "--at", "no-such-ref", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("no versioned files", out)

    # ---------------- files, components and the PR gate ----------------
    def test_every_tracked_file_is_in_a_component(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import interdeps as I

        self.assertEqual(I.coverage(ROOT), [])

    def test_a_file_no_component_covers_fails_the_check(self) -> None:
        append(self.copy, "stray.txt", "x\n")
        run(root=self.copy)
        rc, out = run("--check", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("stray.txt: no component covers it", out)

    def test_the_gate_fails_only_on_direct_downstream_docs_contracts_and_tests(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import interdeps as I

        g = I.gate(["src/x402conf/spec.py"], "")
        self.assertEqual(g["changed"], ["catalog"])
        self.assertEqual(g["missing"],
                         ["changelog", "docs", "interdeps-map", "mutation-matrix", "py-tests", "readme", "vv-doc"])
        self.assertIn("ts-catalog", g["review"])  # code downstream: review only
        self.assertIn("ts-tests", g["review"])  # two steps out: review only
        self.assertEqual(I.gate(["docs/USING.md"], "")["missing"], ["interdeps-map", "readme", "site"])
        self.assertNotIn("catalog", I.gate(["docs/USING.md"], "")["missing"])  # upstream never fails
        self.assertEqual(I.gate(["README.md"], "Interdeps-Ack: interdeps-map, site - wording only")["missing"], [])

    def test_an_ack_needs_a_reason_and_a_known_component(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import interdeps as I

        self.assertEqual(I.acks("Interdeps-Ack: docs\nInterdeps-Ack: docs -\n"), {})
        self.assertEqual(I.gate(["README.md"], "Interdeps-Ack: site, nope - checked")["unknown_acks"], ["nope"])

    def test_the_gate_reads_the_diff_and_the_pr_body(self) -> None:
        def git(*a: str) -> None:
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                           cwd=self.copy, check=True, capture_output=True)

        scratch.init(self.copy, "-b", "main")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        append(self.copy, "README.md", "\nmore\n")
        git("commit", "-q", "-am", "readme")
        rc, out = run("--gate", "--base", "HEAD~1", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("MISSING interdeps-map", out)
        env = dict(os.environ, PR_BODY="Interdeps-Ack: interdeps-map, site - wording only")
        p = subprocess.run([sys.executable, TOOL, "--root", self.copy, "--gate", "--base", "HEAD~1"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


    # ---------------- docs alignment: --docs and --docs --fix ----------------
    def test_docs_are_aligned_in_the_tree(self) -> None:
        rc, out = run("--docs")
        self.assertEqual(rc, 0, out)

    def test_docs_control_an_untouched_copy_passes(self) -> None:
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 0, out)

    def test_a_stale_generated_block_fails_and_fix_rewrites_it(self) -> None:
        with open(os.path.join(self.copy, "README.md"), encoding="utf-8") as h:
            before = h.read()
        m = re.search(r"<!-- docs-aligned:counts -->\n(.*?)\n<!-- /docs-aligned:counts -->", before, re.S)
        assert m
        edit(self.copy, "README.md", m.group(1), "The catalogue has 3 checks.")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs-aligned:counts block is stale", out)
        rc, out = run("--docs", "--fix", root=self.copy)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.copy, "README.md"), encoding="utf-8") as h:
            self.assertEqual(h.read(), before)

    def test_a_new_claim_changes_the_counts_and_fix_follows_it(self) -> None:
        path = os.path.join(self.copy, "vv", "claims.json")
        with open(path, encoding="utf-8") as h:
            claims = json.load(h)
        with open(os.path.join(self.copy, "proofline.json"), encoding="utf-8") as h:
            new = next(t["id"] for t in json.load(h)["tasks"] if t["id"] not in claims["done"])
        claims["done"].append(new)
        with open(path, "w", encoding="utf-8") as h:
            json.dump(claims, h, indent=1)
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        rc, out = run("--docs", "--fix", root=self.copy)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.copy, "docs", "VV.md"), encoding="utf-8") as h:
            self.assertIn(f"{len(claims['done'])} tasks are claimed done", h.read())

    def test_fix_never_writes_the_signed_contract(self) -> None:
        def digest() -> list[bytes]:
            out = []
            for f in ("proofline.json", "proofline.json.sig", "guard/owner.pub"):
                p = os.path.join(self.copy, f)
                if os.path.exists(p):
                    with open(p, "rb") as h:
                        out.append(h.read())
            return out

        before = digest()
        edit(self.copy, "docs/VV.md", "tasks are claimed done", "tasks are done")
        run("--docs", "--fix", root=self.copy)
        self.assertEqual(digest(), before)

    def test_a_built_check_without_a_spec_row_fails(self) -> None:
        with open(os.path.join(self.copy, "docs", "SPEC.md"), encoding="utf-8") as h:
            row = next(x for x in h.read().splitlines() if x.startswith("| F13 |"))
        edit(self.copy, "docs/SPEC.md", row + "\n", "")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/SPEC.md: no row for F13", out)

    def test_a_vv_row_that_lost_a_cell_break_or_gained_one_fails(self) -> None:
        with open(os.path.join(self.copy, "docs", "VV.md"), encoding="utf-8") as h:
            row = next(x for x in h.read().splitlines() if "| XC-97-AC09: " in x)
        lost = row.replace("` | CI `vv` receipt", "` receipt", 1)
        assert lost != row
        edit(self.copy, "docs/VV.md", row, lost)
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/VV.md: the row for XC-97-AC09 has 4 columns, the header has 5", out)
        edit(self.copy, "docs/VV.md", lost, row.replace(" | XC-97-AC09: ", " | XC-97-AC09: a | b ", 1))
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/VV.md: the row for XC-97-AC09 has 6 columns, the header has 5", out)

    def test_a_vv_row_that_is_not_the_signed_command_fails_and_fix_rewrites_it(self) -> None:
        with open(os.path.join(self.copy, "docs", "VV.md"), encoding="utf-8") as h:
            row = next(x for x in h.read().splitlines() if "| XC-08-AC01: " in x)
        cells = SPLIT.split(row)
        cells[4] = " `tests/test_offline.py` "
        edit(self.copy, "docs/VV.md", row, "|".join(cells))
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/VV.md: the artefact cell of XC-08-AC01 is not its signed command verifier as this page "
                      "writes one: run python3 tools/interdeps.py --docs --fix", out)
        rc, out = run("--docs", "--fix", root=self.copy)
        self.assertEqual(rc, 0, out)
        self.assertIn("docs-aligned: fixed docs/VV.md (criterion and artefact cells)", out)
        with open(os.path.join(self.copy, "docs", "VV.md"), encoding="utf-8") as h, \
                open(os.path.join(ROOT, "docs", "VV.md"), encoding="utf-8") as real:
            self.assertEqual(h.read(), real.read())

    def test_a_signed_task_called_proposed_in_unreleased_fails_and_fix_rewrites_it(self) -> None:
        edit(self.copy, "CHANGELOG.md", "## Unreleased\n", "## Unreleased\n- Something new (proposed task XC-33).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("calls XC-33 proposed", out)
        rc, out = run("--docs", "--fix", root=self.copy)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.copy, "CHANGELOG.md"), encoding="utf-8") as h:
            self.assertIn("- Something new (task XC-33).", h.read())

    def test_a_module_the_architecture_page_does_not_name_fails(self) -> None:
        append(self.copy, "ts/src/brand-new.ts", "export const x = 1;\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("doesn't name `ts/src/brand-new.ts`", out)

    def test_an_action_input_missing_from_the_readme_table_fails(self) -> None:
        # the Action tables moved, unchanged, from README.md to the full guide it links (XC-292)
        edit(self.copy, "docs/GUIDE.md", "| `row` | empty |", "| row | empty |")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("Action inputs table has no row for `row`", out)

    def test_a_stale_offline_range_and_a_broken_anchor_fail(self) -> None:
        append(self.copy, "docs/USING.md", "\nRun the F1-F11 self-test, see [the matrix](MATRIX.md#no-such-section).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("names F1-F11", out)
        self.assertIn("docs/MATRIX.md has no #no-such-section", out)

    # XC-224 part 1: README links to this repository's own files are absolute (they also render on PyPI and npm), and
    # an absolute link to this repository's blob or tree is held to the same rule as a relative one: its path must
    # exist in the tree and its anchor in the file.
    SELF = "https://github.com/atsp-protocol/x402-conformance"

    def test_an_absolute_self_link_to_a_missing_file_fails(self) -> None:
        append(self.copy, "docs/USING.md", f"\nSee [gone]({self.SELF}/blob/main/docs/NO-SUCH-FILE.md).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/NO-SUCH-FILE.md does not exist", out)

    def test_an_absolute_self_link_to_a_missing_anchor_fails(self) -> None:
        append(self.copy, "docs/USING.md", f"\nSee [the matrix]({self.SELF}/blob/main/docs/MATRIX.md#no-such-section).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/MATRIX.md has no #no-such-section", out)

    def test_an_absolute_self_tree_link_to_a_missing_folder_fails(self) -> None:
        append(self.copy, "docs/USING.md", f"\nSee [gone]({self.SELF}/tree/main/no-such-folder).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("no-such-folder does not exist", out)

    def test_inline_code_that_looks_like_a_link_is_not_checked_but_a_link_with_code_text_is(self) -> None:
        append(self.copy, "docs/USING.md", "\nThe regex `[\\x22](x402_[a-z_]+)[\\x22]` is code, not a link.\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 0, out)
        append(self.copy, "docs/USING.md", "\nSee [`the gone file`](docs/NO-SUCH-FILE.md).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("NO-SUCH-FILE.md does not exist", out)

    def test_control_absolute_self_links_that_resolve_pass(self) -> None:
        append(self.copy, "docs/USING.md", f"\nSee [the matrix]({self.SELF}/blob/main/docs/MATRIX.md) and "
                                           f"[the tools]({self.SELF}/tree/main/tools).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 0, out)

    def test_a_self_link_with_a_query_is_still_checked(self) -> None:
        append(self.copy, "docs/USING.md", f"\nSee [gone]({self.SELF}/blob/main/docs/NO-SUCH-FILE.md?plain=1).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/NO-SUCH-FILE.md does not exist", out)

    def test_a_self_link_that_climbs_out_of_the_repository_fails(self) -> None:
        # ../.. would normalise to a path outside the tree; it is refused, never looked up on the host's disk
        append(self.copy, "docs/USING.md", f"\nSee [out]({self.SELF}/blob/main/../../etc/hosts).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertEqual(rc, 1, out)
        self.assertIn("leaves the repository", out)

    def test_another_repository_link_is_not_checked(self) -> None:
        append(self.copy, "docs/USING.md", "\nSee [x](https://github.com/coinbase/x402/blob/main/NO-SUCH.md).\n")
        rc, out = run("--docs", root=self.copy)
        self.assertNotIn("NO-SUCH.md", out)

    def test_the_readme_counts_line_links_absolutely(self) -> None:
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as h:
            text = h.read()
        self.assertIn(f"]({self.SELF}/blob/main/docs/COVERAGE.md)", text)
        self.assertIn(f"]({self.SELF}/blob/main/docs/VV.md)", text)

    def test_the_map_lists_the_action_parameters(self) -> None:
        with open(os.path.join(ROOT, "docs", "INTERDEPENDENCY.md"), encoding="utf-8") as h:
            text = h.read()
        self.assertIn("## Action parameters: upstream and downstream", text)
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import interdeps as I

        for i in I.action_inputs(ROOT):
            self.assertRegex(text, rf"(?m)^\| `{re.escape(i)}` \| ")


class VvRows(unittest.TestCase):
    """docs/VV.md: the criterion and artefact cells of a row are the signed statement and the signed verifier, written
    by one rule. The tool's row functions read only proofline.json and docs/VV.md, so each test works on a directory
    that holds those two files."""

    def setUp(self) -> None:
        self.tool = _tool()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "docs"))
        for f in ("proofline.json", os.path.join("docs", "VV.md")):
            shutil.copy2(os.path.join(ROOT, f), os.path.join(self.root, f))
        with open(os.path.join(self.root, "proofline.json"), encoding="utf-8") as h:
            self.crits = {a["id"]: a for t in json.load(h)["tasks"] for a in t["criteria"]}
        with open(os.path.join(self.root, "docs", "VV.md"), encoding="utf-8") as h:
            self.page = h.read()
        self.rows = {m.group(1): x for x in self.page.split("\n") if (m := ROW.match(x))}

    def first(self, want) -> str:
        return next(i for i, a in self.crits.items() if want(a["verifier"]))

    def breaks(self, cid: str, cell: int, text: str, says: str) -> None:
        """With one cell of one row replaced, the check gives exactly one line, naming the criterion and the cell, and
        the fix gives back the committed page byte for byte."""
        cells = SPLIT.split(self.rows[cid])
        cells[cell] = text
        broken = "|".join(cells)
        self.assertNotEqual(broken, self.rows[cid])
        with open(os.path.join(self.root, "docs", "VV.md"), "w", encoding="utf-8") as h:
            h.write(self.page.replace(self.rows[cid], broken, 1))
        self.assertEqual(self.tool.vv_rows(self.root)[0],
                         [f"docs/VV.md: the {says} as this page writes one: run python3 tools/interdeps.py --docs --fix"])
        self.assertEqual(self.tool.vv_rows(self.root, fix=True), ([], self.page))

    def test_the_committed_rows_are_the_signed_statements_and_verifiers(self) -> None:
        self.assertEqual(sorted(self.rows), sorted(self.crits))
        for cid, a in self.crits.items():
            cells = SPLIT.split(self.rows[cid].strip())
            self.assertEqual(cells[3].strip(), self.tool.vv_criterion(a), cid)
            self.assertEqual(cells[4].strip(), self.tool.vv_artefact(a["verifier"]), cid)
        self.assertEqual(self.tool.vv_rows(self.root), ([], self.page))
        self.assertEqual(self.tool.vv_rows(self.root, fix=True), ([], self.page))

    def test_a_row_that_quotes_a_file_or_another_command_in_place_of_the_signed_command_fails(self) -> None:
        cid = self.first(lambda v: v["type"] == "command" and not re.search(r"[\n|`]", v["cmd"]))
        cmd = self.crits[cid]["verifier"]["cmd"]
        for other in ("`tests/test_offline.py`", f"`{cmd} -v`", f"`{cmd[:-1]}`", f"`{cmd}` and more", "", f"``{cmd}``",
                      cmd):
            with self.subTest(other=other):
                self.breaks(cid, 4, f" {other} ", f"artefact cell of {cid} is not its signed command verifier")

    def test_a_many_line_command_is_one_code_span_a_line_and_a_flattened_one_fails(self) -> None:
        many = [i for i, a in self.crits.items() if "\n" in a["verifier"].get("cmd", "")]
        self.assertGreaterEqual(len(many), 10)
        for cid in many:
            cmd = self.crits[cid]["verifier"]["cmd"]
            cell = SPLIT.split(self.rows[cid].strip())[4]
            self.assertEqual(_unspan(cell), cmd, cid)
            says = f"artefact cell of {cid} is not its signed command verifier"
            self.breaks(cid, 4, " `" + cmd.replace("\n", " ").replace("|", "\\|") + "` ", says)
            self.breaks(cid, 4, cell.replace("<br>", "", 1), says)

    def test_a_grep_file_metric_scope_or_pushed_cell_that_is_not_the_signed_verifier_fails(self) -> None:
        for kind in ("grep", "file_exists", "metric", "scope", "pushed"):
            cid = self.first(lambda v, k=kind: v["type"] == k)
            cell = SPLIT.split(self.rows[cid])[4]
            for text in (" ", " `x` ", cell.replace("present", "absent") if "present" in cell else cell + "x "):
                with self.subTest(kind=kind, text=text):
                    self.breaks(cid, 4, text, f"artefact cell of {cid} is not its signed {kind} verifier")

    def test_a_reworded_statement_fails(self) -> None:
        cid = self.first(lambda v: v["type"] == "command")
        cell = SPLIT.split(self.rows[cid])[3]
        for text in (cell.rstrip() + " (roughly) ", f" {cid}: ", cell.replace(": ", ": x", 1)):
            with self.subTest(text=text):
                self.breaks(cid, 3, text, f"criterion cell of {cid} is not its signed statement")

    def test_a_statement_with_markup_characters_is_written_with_each_one_escaped(self) -> None:
        marked = [i for i, a in self.crits.items() if re.search(r"<[a-z]+>|__", a["statement"])]
        self.assertGreaterEqual(len(marked), 5)
        for cid in marked:
            cell = SPLIT.split(self.rows[cid].strip())[3].strip()
            self.assertNotRegex(cell, r"(?<!\\)[<_]", cid)
            self.assertEqual(re.sub(r"\\(.)", r"\1", cell), f"{cid}: {self.crits[cid]['statement']}")

    def test_a_verifier_type_with_no_rule_is_named_and_the_fix_leaves_its_row_alone(self) -> None:
        cid = self.first(lambda v: v["type"] == "pushed")
        path = os.path.join(self.root, "proofline.json")
        with open(path, encoding="utf-8") as h:
            doc = json.load(h)
        for t in doc["tasks"]:
            for a in t["criteria"]:
                if a["id"] == cid:
                    a["verifier"] = {"type": "attested"}
        with open(path, "w", encoding="utf-8") as h:
            json.dump(doc, h)
        problems, text = self.tool.vv_rows(self.root, fix=True)
        self.assertEqual(problems, [f"docs/VV.md: no rule for writing a verifier of type 'attested' ({cid}): add one to "
                                    f"vv_artefact"])
        self.assertEqual(text, self.page)

    def test_a_page_with_no_artefact_column_fails(self) -> None:
        with open(os.path.join(self.root, "docs", "VV.md"), "w", encoding="utf-8") as h:
            h.write(self.page.replace("| artefact |", "| how |", 1))
        self.assertEqual(self.tool.vv_rows(self.root)[0], ["docs/VV.md: the table has no criterion or no artefact column"])

    def test_cells_are_written_so_that_a_table_and_a_code_span_keep_every_character(self) -> None:
        code, artefact = self.tool.vv_code, self.tool.vv_artefact
        self.assertEqual(code("a | b"), "`a \\| b`")
        self.assertEqual(code("^\\| S1 \\|"), "`^\\\\| S1 \\\\|`")
        self.assertEqual(code("x `y` z"), "``x `y` z``")
        self.assertEqual(code("```mermaid"), "```` ```mermaid ````")
        self.assertEqual(code(" x "), "`  x  `")
        self.assertEqual(code("   "), "`   `")
        self.assertEqual(code("  x"), "`  x`")
        self.assertEqual(code(""), "")
        self.assertEqual(artefact({"type": "command", "cmd": "a <<'PY'\n  b | c\n\nPY"}),
                         "`a <<'PY'`<br>`  b \\| c`<br><br>`PY`")
        self.assertEqual(artefact({"type": "grep", "file": "f", "pattern": "p|q", "must": "absent"}),
                         "`f` must be absent for `p\\|q`")
        self.assertEqual(artefact({"type": "metric", "cmd": "c", "key": "k", "op": "==", "value": 0}), "`c` → `k == 0`")
        self.assertEqual(artefact({"type": "file_exists", "path": "a/b"}), "`a/b`")
        self.assertEqual(artefact({"type": "scope"}), "changed files ⊆ scope.allow")
        self.assertEqual(artefact({"type": "pushed"}), "HEAD on origin/main")
        self.assertIsNone(artefact({"type": "attested"}))
        statement = "rows/<slug>.json, __future__, a|b, 5 * 2, $f & [x] `y` ~z \\"
        self.assertEqual(self.tool.vv_criterion({"id": "XC-1-AC01", "statement": statement}),
                         "XC-1-AC01: rows/\\<slug>.json, \\_\\_future\\_\\_, a\\|b, 5 \\* 2, \\$f \\& \\[x] \\`y\\` \\~z "
                         "\\\\")
        for cmd in ("a", "a\nb", "a\n\n  b | `c`\n", " lead and trail ", "``` ` ``", "x\n   \ny", "\\|"):
            self.assertEqual(_unspan(artefact({"type": "command", "cmd": cmd})), cmd, cmd)


if __name__ == "__main__":
    unittest.main()
