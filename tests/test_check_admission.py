"""XC-386: a new check is admitted by one written rule, and each missing part is refused for its own reason."""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_admission", ROOT / "tools" / "check_admission.py")
gate = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(gate)  # type: ignore[union-attr]
TODAY = datetime.date(2027, 1, 5)
FORM = "https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml"
PROPOSAL = (f"# Z99: a planted check\n\n## {gate.READING}\nThe specification is silent.\n\n## {gate.FAILURE}\nShown against a "
            f"faulty build.\n\n## {gate.OBJECT}\n{FORM}\n")


class Admission(unittest.TestCase):
    def judge(self, entry: dict[str, Any] | None = None, **more: Any) -> dict[str, str]:
        e = {"profile": "resilience", "controls": ["ts:Z99 control"], "faulty": ["ts:Z99 catches a fault"], **(entry or {})}
        given: dict[str, Any] = {"anchor": None, "proven": {"ts:Z99 control": True, "ts:Z99 catches a fault": True},
                                 "fix": "Do this.", "proposal": PROPOSAL, **more}
        got: dict[str, str] = gate.judge("Z99", e, **given)
        return got

    def only(self, part: str, got: dict[str, str]) -> str:
        self.assertEqual(list(got), [part], got)
        return got[part]

    def test_a_new_check_without_a_class_is_refused(self) -> None:
        for kind in (None, "", "hardening", "Normative"):
            self.only("class", self.judge({"profile": kind}))

    def test_a_normative_check_without_a_spec_anchor_is_refused(self) -> None:
        self.assertIn("anchor", self.only("ground", self.judge({"profile": "normative"})))
        self.assertEqual(self.judge({"profile": "normative"}, anchor={"line_start": 1}), {})

    def test_a_hardening_check_without_its_reproduced_failure_is_refused(self) -> None:
        for kind in ("resilience", "security-profile"):
            for text in (PROPOSAL.replace("Shown against a faulty build.", ""),
                         PROPOSAL.replace("Shown against a faulty build.", "<!-- to be written -->"),
                         PROPOSAL.replace(f"## {gate.FAILURE}\n", "")):
                self.assertIn(gate.FAILURE, self.only("ground", self.judge({"profile": kind}, proposal=text)))

    def test_a_new_check_without_a_faulty_build_is_refused(self) -> None:
        self.only("faulty build", self.judge({"faulty": []}))
        said = self.only("faulty build", self.judge(proven={"ts:Z99 control": True, "ts:Z99 catches a fault": False}))
        self.assertIn("ts:Z99 catches a fault", said)   # named, but nothing shows it
        # one test for both parts proves nothing of a control
        one = {"faulty": ["ts:Z99 one"], "controls": ["ts:Z99 one"]}
        self.assertIn("ts:Z99 one", self.only("control", self.judge(one, proven={"ts:Z99 one": True})))
        # a title that stands in a comment, in a string, skipped or still to be written is no test
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "ts", "test"))
        file = Path(root, "ts", "test", "z99.test.ts")
        for text in ('// test("Z99 one") was planned and never written\n', '/* later:\ntest("Z99 one", f);\n*/\n',
                     'test.skip("Z99 one", f);\n',
                     'it.todo("Z99 one");\n', 'const s = `\ntest("Z99 one", f);\n`;\n', 'latest("Z99 one");\n',
                     'x.test("Z99 one");\n',
                     'test(name, () => say("Z99 one"));\n', 'const a = "/*"; // test("Z99 one")\n'):
            file.write_text(text, encoding="utf-8")
            self.assertFalse([t for t in gate.test_titles(root) if t.startswith("Z99 one")], text)
        for text in ('test("Z99 one", f);\n', '  it(\n    "Z99 one: and more", f);\n',
                     'for (const n of N) test(`Z99 one on ${n}`, f);\n',
                     "await test('Z99 one', f);\n", 'const accept = "*/*", re = /["\'`]/;\ntest("Z99 one", f); // */\n',
                     '/* a note */ test("Z99 one", f);\n'):
            file.write_text(text, encoding="utf-8")
            self.assertTrue([t for t in gate.test_titles(root) if t.startswith("Z99 one")], text)

    def test_a_new_check_without_a_passing_control_is_refused(self) -> None:
        self.only("control", self.judge({"controls": []}))
        self.only("control", self.judge(proven={"ts:Z99 catches a fault": True}))

    def test_a_new_check_without_a_fix_text_is_refused(self) -> None:
        for fix in (None, "", "  \n"):
            self.only("fix text", self.judge(fix=fix))

    def test_a_new_check_without_a_proposal_file_is_refused(self) -> None:
        got = self.judge({"profile": "normative"}, anchor={"line_start": 1}, proposal=None)
        self.assertIn("docs/proposals/checks/Z99.md is missing", self.only("proposal", got))
        unread = PROPOSAL.replace("The specification is silent.", "")
        self.assertIn(gate.READING, self.only("proposal", self.judge(proposal=unread)))
        self.assertIn(gate.OBJECT, self.only("proposal", self.judge(proposal=PROPOSAL.replace(FORM, "somewhere"))))

    def planted(self, *, alone: bool = False) -> str:
        """A clone of this repository whose catalogue holds one id that no release has. `alone`: its commit counts as released
        there, so that id is the only new one, and the proofs of this release's own new checks aren't all run for its sake."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = os.path.join(tmp, "repo")
        subprocess.run(["git", "clone", "-q", "--local", "--no-hardlinks", str(ROOT), repo], check=True)
        subprocess.run(["git", "-C", repo, "fetch", "-q", "--tags", str(ROOT)], check=True)
        if alone:
            subprocess.run(["git", "-C", repo, "tag", "v999.0.0"], check=True)
        spec = Path(repo, "src", "x402conf", "spec.py")
        head = "CATALOG: Final[dict[str, dict[str, object]]] = {\n"
        text = spec.read_text(encoding="utf-8")
        self.assertEqual(text.count(head), 1, "the catalogue entry this case copies has moved")
        spec.write_text(text.replace(head, head + '    "Z99": {"profile": "resilience", "basis": "a planted check",\n'
                        '            "controls": ["ts:Z99 control"], "faulty": ["ts:Z99 catches a fault"]},\n'),
                        encoding="utf-8")
        return repo

    def run_gate(self, root: str) -> tuple[int, str]:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_admission.py"), "--check", "--root", root],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_a_new_check_with_every_part_is_admitted(self) -> None:
        self.assertEqual(self.judge(), {})
        # and through the command, on a real tree: refused part by part, then admitted
        repo = self.planted(alone=True)
        rc, said = self.run_gate(repo)
        self.assertEqual(rc, 1, said)
        for part in ("ground", "faulty build", "control", "fix text", "proposal"):
            self.assertRegex(said, rf"(?m)^  {part}: ", said)
        Path(repo, "ts", "test", "z99.test.ts").write_text('test("Z99 control");\ntest("Z99 catches a fault");\n',
                                                          encoding="utf-8")
        with open(os.path.join(repo, "docs", "FIXES.md"), "a", encoding="utf-8") as f:
            f.write("\n## Z99\n\nDo this.\n")
        os.makedirs(os.path.join(repo, gate.PROPOSALS), exist_ok=True)
        Path(repo, gate.PROPOSALS, "Z99.md").write_text("Comes from a finding: no.\n\n" + PROPOSAL, encoding="utf-8")
        rc, said = self.run_gate(repo)
        self.assertEqual(rc, 1, said)   # every part is there, and its test uses nothing of the suite (XC-415)
        self.assertRegex(said, r"(?m)^Z99: REFUSED: its tests use nothing of the suite")
        with open(os.path.join(repo, "ts", "test", "z99.test.ts"), "a", encoding="utf-8") as f:
            f.write('import { probe } from "../src/probe.js";\n')
        rc, said = self.run_gate(repo)
        self.assertEqual(rc, 0, said)
        self.assertEqual(re.findall(r"(?m)^(\w+): admitted$", said), ["Z99"], "no other check was new there")

    def test_a_check_of_the_last_release_is_not_judged_again(self) -> None:
        last, new = gate.new_checks(str(ROOT))
        held = gate.check_ids.catalog_at(str(ROOT), last)
        self.assertGreaterEqual(len(held), 108)
        self.assertFalse(set(new) & set(held))
        # a released check that would not meet the rule today (no proposal) is not named; a planted one is
        _, judged = gate.run(self.planted(), TODAY)
        self.assertEqual(set(judged), {*new, "Z99"})
        self.assertFalse(set(judged) & set(held))
        self.assertEqual({i: lacks for i, lacks in judged.items() if lacks and i != "Z99"}, {}, "each new check has its parts")
        self.assertFalse(Path(ROOT, gate.PROPOSALS, "R28.md").exists())
        # without release tags nothing can be said, and nothing is guessed
        bare = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, bare, True)
        subprocess.run(["git", "clone", "-q", "--no-local", "--no-tags", str(ROOT), os.path.join(bare, "r")], check=True)
        rc, said = self.run_gate(os.path.join(bare, "r"))
        self.assertNotEqual(rc, 0)
        self.assertIn("no release tags", said)

    def test_a_disclosure_mark_with_its_date_is_admitted_without_a_proposal_file(self) -> None:
        good, bad = gate.disclosed(json.dumps({"Z99": "2027-01-05"}), TODAY)
        self.assertEqual((good, bad), ({"Z99": "2027-01-05"}, {}))
        self.assertEqual(self.judge(proposal=None, mark=good["Z99"]), {})
        # the other parts are asked all the same
        self.only("fix text", self.judge(proposal=None, mark=good["Z99"], fix=None))
        self.only("proposal", self.judge(mark=good["Z99"]))   # both: which one holds?
        self.assertEqual(gate.disclosed(None, TODAY), ({}, {}))

    def test_a_disclosure_mark_that_carries_a_description_is_refused(self) -> None:
        for mark in ("2027-01-05 a server that", {"date": "2027-01-05", "what": "x"}, ["2027-01-05"], "", None, True,
                     "2027-02-30", "2027-01-06"):   # the last: not public yet
            good, bad = gate.disclosed(json.dumps({"Z99": mark}), TODAY)
            self.assertEqual(good, {}, mark)
            said = self.judge(proposal=None, bad_mark=bad["Z99"])
            self.assertIn(gate.DISCLOSED, said["proposal"])
            self.assertNotIn("a server that", said["proposal"], "the refusal does not repeat what stands there")


class Page(unittest.TestCase):
    def page(self) -> str:
        return " ".join((ROOT / "docs" / "CHECK-ADMISSION.md").read_text(encoding="utf-8").split())

    def test_the_page_names_each_part_the_gate_checks(self) -> None:
        rows = re.findall(r"^\| ([a-z ]+) \|", (ROOT / "docs" / "CHECK-ADMISSION.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(rows, ["part", *gate.PARTS])
        template = (ROOT / gate.PROPOSALS / "README.md").read_text(encoding="utf-8")
        for head in (gate.READING, gate.FAILURE, gate.OBJECT):
            self.assertIn(f"## {head}\n", template)
        self.assertIn("tools/check_admission.py --check", self.page())

    def test_governance_links_the_admission_page(self) -> None:
        self.assertIn("(docs/CHECK-ADMISSION.md)", (ROOT / "GOVERNANCE.md").read_text(encoding="utf-8"))

    def test_the_page_states_how_an_objection_is_handled_and_its_two_outcomes(self) -> None:
        page = self.page()
        for part in ("template=false-positive.yml", "(FALSE-POSITIVES.md)", "one of two outcomes", "**a fix**",
                     "a regression test", "**a documented exception**"):
            self.assertIn(part, page)


if __name__ == "__main__":
    unittest.main()
