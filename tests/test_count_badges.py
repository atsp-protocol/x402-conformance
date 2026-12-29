"""XC-355: two count badges on the README. Each reads a small file on the project site in the form the badge service
takes: badge/matrix-count.json holds the number of rows of docs/site/matrix/rows.json, and badge/adoption-count.json
the number of table rows of docs/ADOPTION.md. A count is a number only: no project is named and no result is shown.
XC-381: the site's build makes both with tools/matrix_rows.py --counts, and neither is committed."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import scratch  # noqa: E402

import matrix_rows as M  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "matrix_rows.py")
PAGES = "https://atsp-protocol.github.io/x402-conformance"
REPO = "https://github.com/atsp-protocol/x402-conformance"


def read(root: str, rel: str) -> str:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def rows_by_hand(md: str) -> int:
    """The table rows of a page, counted another way than the tool does: table by table, each table's lines less its
    header and its rule line."""
    n = 0
    for table in re.findall(r"(?:^\|.*\n)+", md + "\n", re.M):
        lines = table.splitlines()
        if len(lines) >= 2 and set(lines[1].replace("|", "").strip()) <= set("-: "):
            n += len(lines) - 2
    return n


def copy_of_the_tree() -> str:
    """What the tool's --check reads, in a folder of its own."""
    root = tempfile.mkdtemp()
    # evidence/owner-add holds the evidence of an owner-added row (XC-217); without it such a row has no counts.
    for d in ("matrix", os.path.join("evidence", "impl-matrix"), os.path.join("evidence", "owner-add"), "docs"):
        if os.path.isdir(os.path.join(ROOT, d)):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d))
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(root, "README.md"))
    return root


def check(root: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, TOOL, "--check", "--root", root], capture_output=True, text=True)


def counts(root: str, dest: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, TOOL, "--counts", dest, "--root", root], capture_output=True, text=True)


def numbers(folder: str) -> tuple[int, int]:
    """The two numbers in a folder of count files: the matrix, the adoption page."""
    got = [json.loads(read(folder, os.path.basename(rel)))["message"] for rel in (M.COUNT_MATRIX, M.COUNT_ADOPTION)]
    return int(got[0]), int(got[1])


class CountBadges(unittest.TestCase):
    def test_each_count_equals_its_source(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(counts(ROOT, out).returncode, 0)
            matrix, adoption = (json.loads(read(out, os.path.basename(p))) for p in (M.COUNT_MATRIX, M.COUNT_ADOPTION))
        rows = json.loads(read(ROOT, "docs/site/matrix/rows.json"))["rows"]
        page = read(ROOT, "docs/ADOPTION.md")
        self.assertEqual(matrix["message"], str(len(rows)))
        self.assertEqual(adoption["message"], str(rows_by_hand(page)))
        self.assertGreater(len(rows), 0)
        self.assertGreater(rows_by_hand(page), len(rows), "the page holds the listed rows and the three other tables")
        # the form the badge service takes, and a number only: no project is named and no result is shown
        for doc, label in ((matrix, "projects on the matrix"), (adoption, "rows on the adoption page")):
            self.assertEqual(sorted(doc), ["color", "label", "message", "schemaVersion"])
            self.assertEqual((doc["schemaVersion"], doc["label"], doc["color"]), (1, label, "blue"))
            self.assertRegex(doc["message"], r"^\d+$")
        # the README shows both, beside the usage badges: the first links the matrix page, the second the adoption page
        readme = read(ROOT, "README.md")
        line = next(ln for ln in readme.splitlines() if "stats/badge/checks_run.json" in ln)
        endpoint = "https://img.shields.io/endpoint?url="
        self.assertIn(f"[![projects on the matrix]({endpoint}{PAGES}/badge/matrix-count.json)]({PAGES}/matrix/)", line)
        self.assertIn(f"[![rows on the adoption page]({endpoint}{PAGES}/badge/adoption-count.json)]"
                      f"({REPO}/blob/main/docs/ADOPTION.md)", line)

    def test_a_planted_row_changes_each_count(self) -> None:
        # a copy of the tree with its evidence: the page's generated block lists a row only with the row's signed run
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)
        rows, problems = M.load_rows(root)
        self.assertEqual(problems, [])
        data = read(root, "docs/site/matrix/rows.json")
        page = read(root, "docs/ADOPTION.md")
        dest = os.path.join(root, "docs", "ADOPTION.md")

        def said(md: str, rows_json: str) -> tuple[int, int]:
            with open(dest, "w", encoding="utf-8") as f:
                f.write(md)
            out = M.counts_of(rows, root, rows_json)
            return int(json.loads(out[M.COUNT_MATRIX])["message"]), int(json.loads(out[M.COUNT_ADOPTION])["message"])

        matrix, adoption = said(page, data)
        self.assertEqual((matrix, adoption), (len(json.loads(data)["rows"]), rows_by_hand(page)))
        # one more row in the third table: the adoption count goes up by one, the matrix count stays
        head = "| project | release tested | date of the run |\n|---|---|---|\n"
        self.assertEqual(page.count(head), 1)
        planted = page.replace(head, head + "| Example Pay | example-pay 1.0.0 | 1 January 2027 |\n")
        self.assertEqual(said(planted, data), (matrix, adoption + 1))
        # one more row in rows.json: the matrix count goes up by one, the adoption count stays
        more = json.loads(data)
        more["rows"].append({"slug": "example-pay"})
        self.assertEqual(said(page, json.dumps(more)), (matrix + 1, adoption))
        # a header, a rule line and the placeholder of an empty table are no rows; text with a bar in it is no table
        empty = "\n\n## Another table\n\n| project | CI run | date listed |\n|---|---|---|\n| no project listed yet | | |\n"
        self.assertEqual(said(page + empty, data), (matrix, adoption))
        self.assertEqual(M.table_rows("a | b\n\n| h |\n|---|\n| one |\n| two |\n\ntext\n| h2 | h3 |\n|:--|--:|\n"), 2)
        # without the page there is a matrix count and no adoption count
        os.remove(dest)
        self.assertEqual(sorted(M.counts_of(rows, root, data)), [M.COUNT_MATRIX])

    def test_a_committed_count_file_fails_the_check(self) -> None:
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual(check(root).returncode, 0, check(root).stdout)
        made = counts(root, os.path.join(root, "docs", "site", "badge"))
        self.assertEqual(made.returncode, 0, made.stdout)
        r = check(root)  # both are right to the digit, and still have no place there
        self.assertEqual(r.returncode, 1, r.stdout)
        for rel in (M.COUNT_MATRIX, M.COUNT_ADOPTION):
            self.assertIn(f"{rel} is made when the site is published and never committed: remove it", r.stdout)
        subprocess.run([sys.executable, TOOL, "--write", "--root", root], check=True, capture_output=True)
        self.assertEqual(check(root).returncode, 0, "--write takes them away")

    def test_the_site_build_writes_both_counts_from_the_tree_it_publishes_and_runs_for_a_change_of_the_adoption_page(
            self) -> None:
        import yaml  # noqa: PLC0415
        flow = yaml.safe_load(read(ROOT, ".github/workflows/pages.yml"))
        self.assertIn("docs/ADOPTION.md", flow[True]["push"]["paths"])
        steps = flow["jobs"]["build"]["steps"]
        at = [i for i, s in enumerate(steps) if "--counts" in s.get("run", "")]
        up = [i for i, s in enumerate(steps) if "upload-pages-artifact" in s.get("uses", "")]
        self.assertEqual((len(at), len(up)), (1, 1))
        self.assertLess(at[0], up[0])
        self.assertEqual(steps[up[0]]["with"]["path"], "docs/site")
        self.assertLessEqual(set(steps[at[0]]), {"name", "run"}, "a condition or continue-on-error would let the site up")
        # the step as it is written, run in a copy of the tree
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)
        for d in ("tools", "src", "agent"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d), ignore=shutil.ignore_patterns("__pycache__"))
        subprocess.run(["bash", "-e", "-c", steps[at[0]]["run"]], cwd=root, check=True, capture_output=True)
        self.assertEqual(numbers(os.path.join(root, "docs", "site", "badge")),
                         (len(json.loads(read(root, "docs/site/matrix/rows.json"))["rows"]),
                          rows_by_hand(read(root, "docs/ADOPTION.md"))))

    def test_two_row_pull_requests_merged_one_after_the_other_give_the_count_of_the_merged_tree(self) -> None:
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)

        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com",
                                   "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout

        def write() -> None:
            subprocess.run([sys.executable, TOOL, "--write", "--root", root], check=True, capture_output=True)

        def published() -> tuple[int, int]:
            with tempfile.TemporaryDirectory() as out:
                self.assertEqual(counts(root, out).returncode, 0)
                return numbers(out)
        # main without its first listed row that can go alone (a row whose evidence records a consent can't: the tool
        # refuses a consent that no row links); one pull request brings it back, and two add a row by hand to the adoption
        # page, each to a table of its own
        slug = next(r["slug"] for r in json.loads(read(root, "docs/site/matrix/rows.json"))["rows"]
                    if r["tier"] != "maintainer-facilitator")
        rel = f"matrix/rows/{slug}.json"
        row, listed = read(root, rel), published()
        os.remove(os.path.join(root, rel))
        write()
        old = "docs/committed-as-before.json"  # the adoption count as it was before XC-381: a number in the tree

        def commit(name: str) -> None:
            with open(os.path.join(root, old), "w", encoding="utf-8") as f:
                f.write(f"{published()[1]}\n")
            git("add", "-A")
            git("commit", "-q", "-m", name)
        scratch.init(root, "-b", "main")
        commit("main")
        before = published()
        heads = ["| project | release tested | date of the run |\n|---|---|---|\n",
                 "| facilitator | results | date |\n|---|---|---|\n"]
        for i, head in enumerate(heads):
            git("checkout", "-q", "-b", f"by-hand-{i}", "main")
            page = read(root, "docs/ADOPTION.md")
            self.assertEqual(page.count(head), 1)
            with open(os.path.join(root, "docs", "ADOPTION.md"), "w", encoding="utf-8") as f:
                f.write(page.replace(head, head + "| Example Pay | " + "x | " * (head.splitlines()[0].count("|") - 2) + "\n"))
            self.assertEqual(published(), (before[0], before[1] + 1))
            commit(f"by-hand-{i}")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "-m", "one", "by-hand-0")
        git("merge", "-q", "--no-ff", "-m", "two", "by-hand-1")  # no conflict: both wrote the same number
        self.assertEqual(published(), (before[0], before[1] + 2), "the count of the merged tree")
        self.assertEqual(int(read(root, old)), before[1] + 1, "a committed number is one short, and git said nothing")
        with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
            f.write(row)
        write()
        git("add", "-A")
        self.assertNotIn("count.json", git("diff", "--cached", "--name-only"), "a row carries no count")
        self.assertEqual(published(), (listed[0], listed[1] + 2))

    def test_a_count_that_cannot_be_made_stops_the_build(self) -> None:
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)
        out = os.path.join(root, "out")
        page = read(root, "docs/ADOPTION.md")
        os.remove(os.path.join(root, "docs", "ADOPTION.md"))
        r = counts(root, out)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("adoption-count.json can't be made", r.stdout)
        self.assertFalse(os.path.exists(out), "neither file is written")
        with open(os.path.join(root, "docs", "ADOPTION.md"), "w", encoding="utf-8") as f:
            f.write(page)
        with open(os.path.join(root, "matrix", "rows", "broken.json"), "w", encoding="utf-8") as f:
            f.write("{")
        self.assertNotEqual(counts(root, out).returncode, 0)
        self.assertFalse(os.path.exists(out), "a row that can't be read gives no number either")
        self.assertEqual(subprocess.run([sys.executable, TOOL, "--counts"], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
