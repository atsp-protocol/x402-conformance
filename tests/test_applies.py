"""XC-486: what does not apply to a project is called not applicable, on evidence; silence is none. One table has them all."""

from __future__ import annotations

import json
import re
import unittest
from typing import Any

from tests.no_verdict import ROOT, SIDES, Place, places, reasons
from tests.test_facilitator_env_docs import given_to_the_probe

TABLE: dict[str, Any] = json.loads((ROOT / "corpus" / "no-verdict.json").read_text("utf-8"))
SAID = {r["reason"]: r for r in TABLE["reasons"]}
NEEDS = {"not_applicable": {"answer", "maker", "retired", "kept"}, "unsupported": {"not told", "not graded"}}


def rows_for(p: Place) -> list[dict[str, Any]]:
    """The table's rows that speak of this place."""
    found = [SAID[x] for x in reasons(p.text) if x in SAID]
    found += [n for n in TABLE["names"] if re.search(rf"\b{n['name']}\b", p.text)]
    found += [n for n in TABLE["names"] if n["name"] == "whyNotPaid" and re.search(r"reason: notPaid\b", p.text)]
    return found + [e for e in TABLE["places"] if e["file"] == p.file and e["holds"] in p.text]


class Table(unittest.TestCase):
    def test_every_reason_is_on_one_side_with_its_evidence(self) -> None:
        found = list(places())
        self.assertGreater(len(found), 200, "the reading of the source finds the places")
        for p in found:
            with self.subTest(f"{p.file}:{p.line}"):
                self.assertIn(p.side, [r["side"] for r in rows_for(p)], f"no row in corpus/no-verdict.json: {p.text[:300]}")
        rows = [*TABLE["reasons"], *TABLE["names"], *TABLE["places"]]
        for r in rows:
            self.assertIn(r["side"], SIDES)
            self.assertIn(r["evidence"], NEEDS[r["side"]], r)
            if r["evidence"] in ("maker", "not told", "kept"):
                self.assertTrue(r.get("option"), r)
            if r["evidence"] == "not told":
                self.assertIn(r["option"], r["reason"], "what the run was not told is named in the reason itself")
        self.assertEqual(len(SAID), len(TABLE["reasons"]), "each reason once")
        self.assertEqual([r for r in TABLE["reasons"] if r["evidence"] == "kept"
                          and not re.search("--holds|^--goods-from$", r["option"])], [])

    def test_a_reason_in_neither_is_red(self) -> None:
        new = Place("cache.ts", 1, "unsupported", 'return res(false, "unsupported", { reason: "nobody wrote this down" })')
        self.assertEqual(rows_for(new), [])
        moved = next(p for p in places() if "carries no signed receipt" in p.text)
        self.assertNotIn("unsupported", [r["side"] for r in rows_for(moved)], "a reason on the wrong side has no row either")

    def test_python_and_node_hold_the_same_table(self) -> None:
        """No row is left over, and a reason that both languages give stands on the same side in both."""
        node = [p for p in places() if p.file.endswith(".ts")]
        python = [p for p in places() if p.file.endswith(".py")]
        self.assertTrue(node and python)
        used = [id(r) for p in (*node, *python) for r in rows_for(p)]
        files = [f for f in (ROOT / "ts" / "src").glob("*.ts") if f.name != "corpus.ts"]
        source = "\n".join(f.read_text("utf-8") for f in files)
        for r in (*TABLE["reasons"], *TABLE["places"]):
            self.assertIn(id(r), used, f"a row that no source gives any more: {r}")
        for n in TABLE["names"]:
            self.assertIn(n["name"], source, "a name that no source has any more")
        side = {(x, p.side) for p in (*node, *python) for x in reasons(p.text) if x in SAID}
        both = {x for x, _ in side if (x, "unsupported") in side and (x, "not_applicable") in side}
        self.assertEqual(both, set())


class Pages(unittest.TestCase):
    def test_the_glossary_the_tables_and_the_note_say_it(self) -> None:
        def page(name: str) -> str:
            return re.sub(r"\s+", " ", (ROOT / name).read_text("utf-8"))
        glossary = page("docs/GLOSSARY.md")
        for said in ("## Not applicable", "It needs evidence", "Silence is no evidence", "--one-route",
                     "is counted nowhere, leaves the run complete and changes no exit code", "corpus/no-verdict.json",
                     "A check that applies and could not be graded"):
            self.assertIn(said, glossary)
        for name, said in (("README.md", "a check that is `not_applicable` moves no code"),
                           ("docs/GUIDE.md", "moves no code |"), ("docs/USING.md", "`... --one-route`")):
            self.assertIn(said, page(name), name)
        for name in ("README.md", "ts/README.md", "docs/USING.md", "docs/GUIDE.md", "agent/templates/github-actions.yml",
                     "agent/templates/github-actions-listing.yml", "src/x402conf/fixtures/ci-file.json",
                     "tools/agent_surface.py"):
            self.assertIn("one-route", page(name), f"{name} hands out a first command and names the word beside it")
        self.assertIn("`verdict` speaks of what was graded alone", glossary)
        note = page("CHANGELOG.md")
        self.assertIn("A WORD IN RESULTS THAT PROGRAMS READ HAS MOVED", note)
        said = note[note.index("A WORD IN RESULTS THAT PROGRAMS READ HAS MOVED"):][:1700]
        for word in ("R12, R13, R20a and R20c", "R16 and R17", "R19", "R21", "--one-route", "R11",
                     "`--fail-on-unsupported` ends with 3 for fewer runs than before"):
            self.assertIn(word, said)

    def test_the_guide_names_every_option_of_the_probe_that_the_action_has_no_input_for(self) -> None:
        action, guide = ((ROOT / f).read_text("utf-8") for f in ("action.yml", "docs/GUIDE.md"))
        lines = (ROOT / "ts" / "src" / "cli.ts").read_text("utf-8").split("\n")
        first, last = (next(n for n, x in enumerate(lines) if x.startswith(f"  x402conf-svm {c} "))
                       for c in ("probe", "resource"))
        options = set(re.findall(r"--([a-z][a-z-]+)", "\n".join(lines[first:last])))
        # the usage calls these "<binding options>"
        options |= set(re.findall(r'"([a-z-]+)"', next(x for x in lines if x.startswith("const BINDING = "))))
        without = {o for o in options if not re.search(rf"--{o}(?![a-z-])", action)}
        part = guide[guide.index("**Options of `probe` without an input.**"):].split("\n\n")[0]
        named = set(re.findall(r"`--([a-z][a-z-]+)`", part))
        self.assertGreater(len(options), 35)
        self.assertEqual(named, without)

    def test_the_action_hands_the_word_to_the_probe(self) -> None:
        run = {"X402C_RESOURCE": "http://127.0.0.1:1/paid"}
        self.assertNotIn("--one-route", given_to_the_probe(**run))
        self.assertIn("--one-route", given_to_the_probe(**run, X402C_ONE_ROUTE="true"))
        for name, value, told in (("X402C_FACILITATOR_IS", "https://pay.example/x", ["--facilitator-is", "https://pay.example/x"]),
                                  ("X402C_LET_OUT", "db:5432", ["--let-out", "db:5432"]),
                                  ("X402C_PAYS_TIME", "true", ["--pays-for-a-time"]),
                                  ("X402C_PRIVATE", "true", ["--private-goods"]),
                                  ("X402C_SIGN_IN_PATH", "true", ["--sign-in-opens-the-path"]),
                                  ("X402C_GOODS_FROM", "120", ["--goods-from", "120"]),
                                  ("X402C_OFFERS", "eip155:1 eip155:2", ["--offers", "eip155:1", "--offers", "eip155:2"])):
            got = given_to_the_probe(**run, **{name: value})
            self.assertEqual(got[-len(told):], told)
        action = (ROOT / "action.yml").read_text("utf-8")
        self.assertIn("X402C_ONE_ROUTE: ${{ inputs.one-route }}", action)
        self.assertRegex(action, r"(?m)^  one-route:\n    description: >-\n")
        self.assertIn("| `one-route` | `false` |", (ROOT / "docs/GUIDE.md").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
