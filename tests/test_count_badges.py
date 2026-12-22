"""XC-355: two count badges on the README. Each reads a small file on the project site in the form the badge service
takes: docs/site/badge/matrix-count.json holds the number of rows of docs/site/matrix/rows.json, and
adoption-count.json the number of table rows of docs/ADOPTION.md. tools/matrix_rows.py --write makes both, and its
--check fails on a stale or hand-edited one. A count is a number only: no project is named and no result is shown."""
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


class CountBadges(unittest.TestCase):
    def test_each_count_equals_its_source(self) -> None:
        matrix = json.loads(read(ROOT, M.COUNT_MATRIX))
        adoption = json.loads(read(ROOT, M.COUNT_ADOPTION))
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

        def counts(md: str, rows_json: str) -> tuple[int, int]:
            with open(dest, "w", encoding="utf-8") as f:
                f.write(md)
            out = M.counts_of(rows, root, rows_json)
            return int(json.loads(out[M.COUNT_MATRIX])["message"]), int(json.loads(out[M.COUNT_ADOPTION])["message"])

        matrix, adoption = counts(page, data)
        self.assertEqual((matrix, adoption), (len(json.loads(data)["rows"]), rows_by_hand(page)))
        # one more row in the third table: the adoption count goes up by one, the matrix count stays
        head = "| project | release tested | date of the run |\n|---|---|---|\n"
        self.assertEqual(page.count(head), 1)
        planted = page.replace(head, head + "| Example Pay | example-pay 1.0.0 | 1 January 2027 |\n")
        self.assertEqual(counts(planted, data), (matrix, adoption + 1))
        # one more row in rows.json: the matrix count goes up by one, the adoption count stays
        more = json.loads(data)
        more["rows"].append({"slug": "example-pay"})
        self.assertEqual(counts(page, json.dumps(more)), (matrix + 1, adoption))
        # a header, a rule line and the placeholder of an empty table are no rows; text with a bar in it is no table
        empty = "\n\n## Another table\n\n| project | CI run | date listed |\n|---|---|---|\n| no project listed yet | | |\n"
        self.assertEqual(counts(page + empty, data), (matrix, adoption))
        self.assertEqual(M.table_rows("a | b\n\n| h |\n|---|\n| one |\n| two |\n\ntext\n| h2 | h3 |\n|:--|--:|\n"), 2)
        # without the page there is a matrix count and no adoption count
        os.remove(dest)
        self.assertEqual(sorted(M.counts_of(rows, root, data)), [M.COUNT_MATRIX])

    def test_a_stale_count_file_fails_the_check(self) -> None:
        root = copy_of_the_tree()
        self.addCleanup(shutil.rmtree, root, True)
        r = check(root)
        self.assertEqual(r.returncode, 0, r.stdout)

        def red(rel: str, text: str | None, names: str) -> None:
            p = os.path.join(root, rel)
            before = read(root, rel)
            if text is None:
                os.remove(p)
            else:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
            r = check(root)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(f"{names} is missing, stale or hand-edited: run python3 tools/matrix_rows.py --write", r.stdout)
            with open(p, "w", encoding="utf-8") as f:
                f.write(before)
            self.assertEqual(check(root).returncode, 0)

        for rel in (M.COUNT_MATRIX, M.COUNT_ADOPTION):
            doc = json.loads(read(root, rel))
            stale = dict(doc, message=str(int(doc["message"]) + 1))
            red(rel, json.dumps(stale, indent=1) + "\n", rel)                       # a stale number
            red(rel, json.dumps(dict(doc, label="winners"), indent=1) + "\n", rel)   # a hand-edited label
            red(rel, None, rel)                                                      # the file is gone
        # a row added to the adoption page by hand, without --write: its count file is the stale one
        page = read(root, "docs/ADOPTION.md")
        head = "| project | release tested | date of the run |\n|---|---|---|\n"
        red("docs/ADOPTION.md", page.replace(head, head + "| Example Pay | example-pay 1.0.0 | 1 January 2027 |\n"),
            M.COUNT_ADOPTION)


if __name__ == "__main__":
    unittest.main()
