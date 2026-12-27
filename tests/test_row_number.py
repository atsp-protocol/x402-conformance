# SPDX-License-Identifier: Apache-2.0
"""XC-446: a row of the matrix belongs to a repository by its number as well as by its name.
A name can pass to somebody else."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for part in ("tools", "tests", "src"):
    sys.path.insert(0, os.path.join(ROOT, part))
import attestation as A  # noqa: E402
import auto_listing as AL  # noqa: E402
import discover_rows as D  # noqa: E402
import run_queue as Q  # noqa: E402
import test_attestation as TAT  # noqa: E402
import test_auto_listing as TAL  # noqa: E402
import test_discover_rows as TD  # noqa: E402

SIGNED = {  # the entries that stand in the statement of XC-446-AC01, which the owner signed
    "a2a-live-node": (1483875417, 233728558), "agent-tip-jar": (1482580370, 30165792), "epochrail": (1475811100, 250815571),
    "inamprotocol": (1342581345, 319748821), "paydlux": (1438825703, 349975244), "sipiteno": (1499241009, 275484609),
    "sitesy": (1439854758, 350299155), "with-silex": (1462097525, 326363759)}
RIGHT, OTHER_REPO, OTHER_OWNER = (101, 202), (999, 202), (101, 777)


def book(root: str = ROOT) -> dict:
    with open(os.path.join(root, A.NUMBERS), encoding="utf-8") as f:
        return json.load(f)


def without_entry(root: str, slug: str) -> None:
    b = book(root)
    del b[slug]
    with open(os.path.join(root, A.NUMBERS), "w", encoding="utf-8") as f:
        json.dump(b, f)


def files(root: str) -> dict[str, str]:
    """Every file of the matrix, by its hash: what a program changed shows here."""
    out = {}
    for d, _, names in os.walk(os.path.join(root, "matrix")):
        for n in names:
            with open(os.path.join(d, n), "rb") as f:
                out[os.path.relpath(os.path.join(d, n), root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class Case(unittest.TestCase):
    def verifier(self, numbers: tuple[int, int] | None, root: str | None = None) -> tuple[dict | None, list[str]]:
        """tools/attestation.py verify on a signed full run whose certificate has these numbers."""
        if root is None:
            root = TAT.make_root()
            self.addCleanup(shutil.rmtree, root, True)
        f, g = TAT.make_attestation(root)
        with open(g, encoding="utf-8") as fh:
            gh = json.load(fh)
        cert = gh[0]["verificationResult"]["signature"]["certificate"]
        cert.pop("sourceRepositoryIdentifier"), cert.pop("sourceRepositoryOwnerIdentifier")
        if numbers:
            cert.update(sourceRepositoryIdentifier=str(numbers[0]), sourceRepositoryOwnerIdentifier=str(numbers[1]))
        with open(g, "w", encoding="utf-8") as fh:
            json.dump(gh, fh)
        return A.verify({"--slug": "example-pay", "--file": f, "--gh-json": g, "--now": "2026-10-25T20:00:00Z"}, root)

    def listing(self, numbers: tuple[int, int], root: str | None = None) -> list[str]:
        """Why the automatic listing refuses the example's row, whose signed run came from a repository with these numbers."""
        made, commit = TAL.make_root()
        self.addCleanup(shutil.rmtree, made, True)
        if root == "no entry":
            without_entry(made, TAL.SLUG)
        with open(os.path.join(made, AL.PIN), encoding="utf-8") as f:
            pin = json.load(f)
        doc = TAL.verified(commit, TAL.run_doc(commit), source_repository_number=str(numbers[0]),
                           source_owner_number=str(numbers[1]))
        return AL.eligibility(TAL.row_doc(), doc, pin, commit, made)

    def queue(self, numbers: tuple[int, int], entry: bool = True) -> tuple[dict | None, str]:
        """run_queue attest for the example's release, while its name on GitHub leads to a repository with these numbers."""
        root = TAT.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        if not entry:
            without_entry(root, "example-pay")
        ask = os.path.join(root, "ask.json")
        with open(ask, "w", encoding="utf-8") as f:
            json.dump({"kind": "attest", "slug": "example-pay", "repo": "example/example-pay", "ref": "v1.5.0",
                       "run": "123"}, f)
        said = io.StringIO()
        with mock.patch.object(A, "numbers_on_github", return_value=(str(numbers[0]), str(numbers[1]))), \
                contextlib.redirect_stdout(said):
            got = Q.attest({"--dispatch": ask, "--queue": os.path.join(root, "q"), "--now": "2026-10-25T20:00:00Z"}, root)
        return got, said.getvalue()

    def bot(self, row: dict, numbers: tuple[int, int], entry: tuple[int, int] | None = None) -> dict:
        """What the daily bot decides for a listed row with a new passing run of a repository with these numbers."""
        slug = "example--demo"
        root = TD.tree({slug: row})
        self.addCleanup(shutil.rmtree, root, True)
        named = {slug: {"repository": "Example/Demo", "repository_number": entry[0], "owner_number": entry[1]}} if entry else {}
        with open(os.path.join(root, A.NUMBERS), "w", encoding="utf-8") as f:
            json.dump(named, f)
        repo = TD.repo(id=numbers[0], owner={"id": numbers[1]})
        facts = {"repos": [repo], "runs": {"Example/Demo": [TD.run("9002")]}, "artifacts": {"9002": TD.art("9002")}}
        return D.discover(root, facts, "2026-12-20")


class Numbers(Case):
    def test_the_entries_of_the_signed_statement(self) -> None:
        have = book()
        for slug, numbers in SIGNED.items():
            self.assertEqual((have[slug]["repository_number"], have[slug]["owner_number"]), numbers, slug)

    def test_every_row_has_an_entry(self) -> None:
        have = book()
        rows = sorted(n[:-5] for n in os.listdir(os.path.join(ROOT, A.ROWS)) if n.endswith(".json"))
        self.assertGreaterEqual(len(rows), len(SIGNED))
        for slug in rows:
            row = A.load(os.path.join(ROOT, A.ROWS, f"{slug}.json"))
            assert isinstance(row, dict)
            self.assertTrue(A.has_number(row, ROOT), f"{slug} has no number: add its entry to {A.NUMBERS}")
            if slug in have:
                self.assertEqual(have[slug]["repository"], A.repo_of(row), slug)

    def test_the_owners_signatures_still_hold(self) -> None:
        by_hand = sorted(os.listdir(os.path.join(ROOT, "evidence", "owner-add")))
        self.assertTrue(by_hand)
        p = subprocess.run(["node", "tools/verify-owner-add.mjs", *by_hand], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(p.stdout.strip().splitlines()), len(by_hand))

    def test_a_row_without_an_entry_is_left_alone(self) -> None:
        """Even the right repository changes nothing, in none of the four, and none of them writes the entry."""
        root = TAT.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        without_entry(root, "example-pay")
        was = files(root)
        doc, bad = self.verifier(RIGHT, root)
        self.assertIsNone(doc)
        self.assertIn("has no entry in matrix/repository-numbers.json", " ".join(bad))
        self.assertEqual(files(root), was)
        self.assertTrue(any("has no entry" in b for b in self.listing(RIGHT, "no entry")))
        got, said = self.queue(RIGHT, entry=False)
        self.assertIsNone(got)
        self.assertIn("has no entry", said)
        rec = self.bot(TD.existing(repo_id=None), RIGHT)
        self.assertEqual(rec["prs"], [])
        self.assertIn("has no entry", " ".join(rec["left_for_a_person"]))
        said_too = io.StringIO()
        with contextlib.redirect_stdout(said_too):
            rc = Q.publish({"--slug": "example-pay", "--ref": "v1.5.0", "--bundle": root}, root)
        self.assertEqual((rc, files(root)), (1, was), said_too.getvalue())
        self.assertIn("publish: example-pay has no entry", said_too.getvalue())   # and not for the bundle that isn't one

    def test_the_tools_print_the_entry(self) -> None:
        """The tools that make a row say what to add, and write nothing: the text and each tool's call of it."""
        root = TAT.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        without_entry(root, "example-pay")
        was, row = files(root), A.load(os.path.join(root, A.ROWS, "example-pay.json"))
        assert isinstance(row, dict)
        with mock.patch.object(A, "numbers_on_github", return_value=("101", "202")):
            said = A.hint(row, root) or ""
        entry = '"example-pay": {"repository": "example/example-pay", "repository_number": 101, "owner_number": 202}'
        self.assertIn(entry, said)
        self.assertEqual(files(root), was)
        TAT.give_number(root, "example-pay", "example/example-pay")
        self.assertIsNone(A.hint(row, root))
        self.assertTrue(any("add to matrix/repository-numbers.json" in b for b in self.listing(RIGHT, "no entry")))
        for tool in ("owner_add.py", "row_from_evidence.py"):
            with open(os.path.join(ROOT, "tools", tool), encoding="utf-8") as f:
                self.assertIn("A.hint(", f.read(), tool)


class Name(Case):
    def test_the_bot_leaves_the_row(self) -> None:
        for row, entry in ((TD.existing(repo_id=101), None), (TD.existing(repo_id=None), RIGHT)):
            rec = self.bot(row, OTHER_REPO, entry)
            self.assertEqual(rec["prs"], [])
            self.assertIn("another repository", " ".join(rec["left_for_a_person"]))

    def test_the_verifier_refuses(self) -> None:
        for numbers in (OTHER_REPO, None):   # and a certificate that names none
            doc, bad = self.verifier(numbers)
            self.assertIsNone(doc)
            self.assertIn("another repository than the row's", " ".join(bad))

    def test_the_automatic_listing_refuses(self) -> None:
        bad = self.listing(OTHER_REPO)
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("another repository than the row's (its number differs)", bad[0])

    def test_a_listed_row_is_not_confirmed_by_another_repository_of_the_same_name(self) -> None:
        """The second look before a merge (reverify): the signature is good, the name is right, the number is not."""
        root, commit = TAL.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        doc = TAL.verified(commit, TAL.run_doc(commit))
        for numbers, holds in ((RIGHT, True), (OTHER_REPO, False), (OTHER_OWNER, False)):
            facts = {"signer": "suite-workflow", "source_repository_number": str(numbers[0]),
                     "source_owner_number": str(numbers[1])}
            with mock.patch.object(A, "signer_facts", return_value=facts):
                self.assertIs(AL.reverify(doc, TAL.row_doc(), commit, root), holds, numbers)

    def test_the_queue_refuses(self) -> None:
        got, said = self.queue(OTHER_REPO)
        self.assertIsNone(got)
        self.assertIn("another repository than the row's", said)

    def test_the_right_number_goes_through(self) -> None:
        doc, bad = self.verifier(RIGHT)
        self.assertEqual(bad, [])
        self.assertIsNotNone(doc)
        self.assertEqual(self.listing(RIGHT), [])
        got, said = self.queue(RIGHT)
        self.assertEqual((got or {}).get("repo"), "example/example-pay", said)
        for row, entry in ((TD.existing(repo_id=101), None), (TD.existing(repo_id=None), RIGHT)):
            rec = self.bot(row, RIGHT, entry)
            self.assertEqual(len(rec["prs"]), 1, rec)
            self.assertNotIn("left_for_a_person", rec)

    def test_a_moved_repository_waits_for_a_person(self) -> None:
        """The number is the row's and the owner is another one: nothing changes, and the answer names that way."""
        told = "moved to another owner, so the row waits for a person"
        self.assertIn(told, " ".join(self.verifier(OTHER_OWNER)[1]))
        self.assertIn(told, " ".join(self.listing(OTHER_OWNER)))
        got, said = self.queue(OTHER_OWNER)
        self.assertIsNone(got)
        self.assertIn(told, said)
        for row, entry in ((TD.existing(repo_id=None), RIGHT), (TD.existing(repo_id=101, owner_id=202), None)):
            rec = self.bot(row, OTHER_OWNER, entry)
            self.assertEqual(rec["prs"], [])
            self.assertIn(told, " ".join(rec["left_for_a_person"]))

    def test_a_row_of_the_bot_holds_the_owners_number_too(self) -> None:
        """A repository keeps its number when it passes to another account. The bot's row names both, and so does its schema."""
        repo = {"full_name": "example/demo", "id": 101, "owner": {"id": 202, "login": "example"}}
        row = D.build_row(repo, {}, "example--demo", "2026-12-24")
        self.assertEqual((row["repo_id"], row["owner_id"]), RIGHT)
        self.assertIsNone(A.number_problem(row, *RIGHT, ROOT))
        self.assertIn("moved to another owner", A.number_problem(row, *OTHER_OWNER, ROOT) or "")
        self.assertIn("another repository", A.number_problem(row, *OTHER_REPO, ROOT) or "")
        with open(os.path.join(ROOT, "matrix", "schema", "row.schema.json"), encoding="utf-8") as f:
            self.assertIn("owner_id", json.load(f)["properties"])


if __name__ == "__main__":
    unittest.main()
