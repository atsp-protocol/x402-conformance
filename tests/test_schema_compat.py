"""XC-385: what a reader built for one version of a machine-readable file may assume of the next.

The planted changes are made to the report schema of this tree, the format with the most readers, in a copy; the table
and the CI job are the committed ones. A missing tag is an error, never a pass."""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
import unittest
from typing import Any

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import schema_compat as SC  # noqa: E402

REPORT = "corpus/report.schema.json"


def report() -> dict[str, Any]:
    return SC.load(ROOT, REPORT)


def removed(s: dict[str, Any]) -> None:
    del s["properties"]["summary"]["properties"]["failed_ids"]
    s["properties"]["summary"]["required"].remove("failed_ids")


def retyped(s: dict[str, Any]) -> None:
    s["properties"]["results"]["items"]["properties"]["pass"]["type"] = "string"


def fewer_values(s: dict[str, Any]) -> None:
    s["properties"]["kind"]["enum"].remove("self-test")


def newly_required(s: dict[str, Any]) -> None:
    s["required"].append("error")   # there today, and optional


BREAKING = {"a removed property": (removed, "/summary/failed_ids: the property was removed"),
            "a changed type": (retyped, "/results/[]/pass: the type changed from ['boolean'] to ['string']"),
            "a removed enumeration value": (fewer_values, '/kind: the value "self-test" was removed'),
            "a newly required property": (newly_required, "/error: the property is newly required")}


class Compat(unittest.TestCase):
    def breaking(self, name: str) -> None:
        old, new = report(), report()
        change, says = BREAKING[name]
        change(new)
        self.assertEqual(SC.compare(old, new), [says], "it fails for its own reason and no other")
        self.assertEqual(SC.compare(old, copy.deepcopy(old)), [], "the unchanged schema passes")

    def test_a_removed_property_fails_within_a_major_version(self) -> None:
        self.breaking("a removed property")

    def test_a_changed_type_fails_within_a_major_version(self) -> None:
        self.breaking("a changed type")

    def test_a_removed_enumeration_value_fails_within_a_major_version(self) -> None:
        self.breaking("a removed enumeration value")
        # a const is an enumeration of one, and a value list where any value was allowed takes all the others away
        old = {"properties": {"schema": {"const": "x/1"}, "a": {"const": 1}, "b": {"type": "string"}}}
        new = {"properties": {"schema": {"const": "x/1"}, "a": {"const": 2}, "b": {"type": "string", "enum": ["y"]}}}
        self.assertEqual(SC.compare(old, new), ["/a: the value 1 was removed",
                                                '/b: any value was allowed, and now only "y"'])

    def test_a_newly_required_property_fails_within_a_major_version(self) -> None:
        self.breaking("a newly required property")
        # one that is new and required at once fails as well, wherever it stands
        old, new = report(), report()
        items = new["properties"]["results"]["items"]
        items["properties"]["since"] = {"type": "string"}
        items["required"].append("since")
        self.assertEqual(SC.compare(old, new), ["/results/[]/since: the property is newly required"])
        # a requirement that comes in by another door: each refuses a report that was valid before
        need = {"required": ["error"]}
        doors: dict[str, Any] = {
            "allOf": [need], "anyOf": [need, {"required": ["links"]}], "oneOf": [need],
            "if": {}, "then": need, "else": need, "not": {"required": ["links"]},
            "dependentRequired": {"links": ["error"]}, "dependentSchemas": {"links": need},
            "dependencies": {"links": ["error"]}, "propertyNames": {"maxLength": 9},
            "patternProperties": {"^x": {"type": "null"}}}
        for door, rule in doors.items():
            for where in ("the document", "/summary"):
                with self.subTest(door=door, where=where):
                    new = report()
                    (new if where == "the document" else new["properties"]["summary"])[door] = rule
                    self.assertEqual(SC.compare(report(), new), [f"{where}: {door} is new, and may refuse what was allowed"])
        for k in ("additionalProperties", "unevaluatedProperties"):
            for shut in (False, {"type": "string"}):
                with self.subTest(closed=k, to=shut):
                    new = report()
                    new["properties"]["summary"][k] = shut
                    says = (f"/summary: a member the schema does not name was allowed ({k}), "
                            "and now is refused or held to a form")
                    self.assertEqual(SC.compare(report(), new), [says])
                    self.assertEqual(SC.compare(new, report()), [], "an object that is opened refuses nobody")
        first = {"properties": {"schema": {"const": "x/1"}, "a": {}}, "allOf": [{}], "not": {"required": ["b"]},
                 "additionalProperties": {"type": "string"}}
        longer, other, shut_now, never = (copy.deepcopy(first) for _ in range(4))
        longer["allOf"].append(need)
        other["not"] = {"required": ["a"]}
        shut_now["additionalProperties"] = False
        never["properties"]["a"] = False
        self.assertEqual([SC.compare(first, s) for s in (first, longer, other, shut_now, never)], [
            [], ["the document: allOf has a new part, and may refuse what was allowed"],
            ["the document: not changed, and may refuse what was allowed"],
            ["/additionalProperties: no value is allowed any more"], ["/a: no value is allowed any more"]])

    def test_an_added_optional_property_passes(self) -> None:
        old, new = report(), report()
        new["properties"]["another_object"] = {"type": "object", "required": ["release"],
                                         "properties": {"release": {"type": "string"}}}
        new["properties"]["results"]["items"]["properties"]["note"] = {"type": "string"}
        new["properties"]["kind"]["enum"].append("another-kind")
        self.assertEqual(SC.compare(old, new), [])

    def test_each_breaking_change_passes_once_the_major_number_is_raised(self) -> None:
        for name, (change, _says) in BREAKING.items():
            with self.subTest(change=name):
                new = report()
                change(new)
                new["properties"]["schema"]["const"] = "x402-conformance.report/2"
                self.assertEqual(SC.compare(report(), new), [])
        back, renamed = report(), report()
        back["properties"]["schema"]["const"] = "x402-conformance.report/2"
        self.assertEqual(SC.compare(back, report()), ["the major number went back from 2 to 1"])
        renamed["properties"]["schema"]["const"] = "x402-conformance.result/2"
        self.assertIn("renamed", SC.compare(report(), renamed)[0], "another name is no way round the rule")

    def test_a_change_behind_a_reference_or_a_condition_is_seen(self) -> None:
        old = SC.load(ROOT, "agent/schemas/adopt.schema.json")
        self.assertEqual(SC.compare(old, copy.deepcopy(old)), [])
        used = {m for m in re.findall(r"#/\$defs/(\w+)", json.dumps(old))}
        self.assertTrue(used)
        for name in sorted(used):
            with self.subTest(definition=name):
                new = copy.deepcopy(old)
                d = new["$defs"][name]
                d["type"] = "null"
                self.assertTrue(any("the type changed" in p for p in SC.compare(old, new)))
        a = {"properties": {"schema": {"const": "x/1"}}, "if": {}, "then": {"required": ["p"]}}
        b = {"properties": {"schema": {"const": "x/1"}}, "if": {}, "then": {"required": ["p", "q"]}}
        self.assertEqual(SC.compare(a, b), ["/then/q: the property is newly required"])
        loop = {"properties": {"schema": {"const": "x/1"}, "n": {"$ref": "#/$defs/n"}},
                "$defs": {"n": {"type": "object", "properties": {"n": {"$ref": "#/$defs/n"}}}}}
        self.assertEqual(SC.compare(loop, copy.deepcopy(loop)), [], "a schema that holds itself comes to an end")

    def test_without_the_release_tag_nothing_passes(self) -> None:
        with self.assertRaises(SC.NoTag):
            SC.at_tag(REPORT, "v0.0.0-not-a-release")


class Table(unittest.TestCase):
    def setUp(self) -> None:
        self.table = SC.load(ROOT, SC.TABLE)
        self.schemas = {rel: SC.load(ROOT, rel) for rel in SC.schema_files()}
        self.own = SC.load(ROOT, SC.TABLE_SCHEMA)

    def held(self, table: Any, schemas: Any = None, released: dict[str, int] | None = None) -> list[str]:
        return SC.table_problems(table, schemas or self.schemas, self.own, released or {})

    def test_every_schema_file_has_a_row(self) -> None:
        self.assertGreaterEqual(len(self.schemas), 5)
        self.assertEqual(sorted(r["file"] for r in self.table["formats"]), sorted(self.schemas))
        self.assertEqual(self.held(self.table), [])

    def test_a_schema_file_without_a_row_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("agent/schemas/deeper", "corpus"):
                os.makedirs(os.path.join(tmp, folder))
            for rel in ("agent/schemas/deeper/new.schema.json", "corpus/other.schema.json", "corpus/no-schema.json"):
                with open(os.path.join(tmp, rel), "w", encoding="utf-8") as f:
                    json.dump({"properties": {"schema": {"const": "x402-conformance.new/1"}}}, f)
            found = SC.schema_files(tmp)
            self.assertEqual(found, ["agent/schemas/deeper/new.schema.json", "corpus/other.schema.json"])
            more = {**self.schemas, found[0]: SC.load(tmp, found[0])}
        self.assertEqual(self.held(self.table, more), [f"{found[0]}: no row in {SC.TABLE}"])
        fewer = {k: v for k, v in self.schemas.items() if k != REPORT}
        self.assertEqual(self.held(self.table, fewer), [f"{SC.TABLE}: a row for {REPORT}, which is no schema file of the tree"])

    def test_the_table_validates_against_its_own_schema(self) -> None:
        self.assertEqual(SC.Validator(self.own).validate(self.table), [])
        for change in (lambda t: t["formats"][0].pop("what"), lambda t: t["formats"][0].update(version="1"),
                       lambda t: t.update(extra=1), lambda t: t["formats"][0].update(file="docs/x.schema.json")):
            wrong = copy.deepcopy(self.table)
            change(wrong)
            self.assertTrue(self.held(wrong))

    def test_after_a_major_step_the_row_names_the_oldest_version_still_read(self) -> None:
        schemas, table = copy.deepcopy(self.schemas), copy.deepcopy(self.table)
        schemas[REPORT]["properties"]["schema"]["const"] = "x402-conformance.report/2"
        row = next(r for r in table["formats"] if r["file"] == REPORT)
        released = {REPORT: 1}
        self.assertEqual(self.held(table, schemas, released),
                         [f"{SC.TABLE}: the row of {REPORT} says x402-conformance.report/1, the file x402-conformance.report/2",
                          f"{SC.TABLE}: {REPORT} took a major step, so its row names the oldest version still read"])
        row["version"] = 2
        self.assertEqual(len(self.held(table, schemas, released)), 1, "the new number alone is not enough")
        for oldest in (1, 2):
            row["oldest_read"] = oldest
            self.assertEqual(self.held(table, schemas, released), [])
        row["oldest_read"] = 3
        self.assertEqual(len(self.held(table, schemas, released)), 1, "a version that is not written yet")
        # the catalogue took its step before this table was made: its row says so too
        self.assertIn("oldest_read", next(r for r in self.table["formats"] if r["version"] > 1))


class Ci(unittest.TestCase):
    def test_the_ci_job_that_runs_the_check_fetches_the_tags(self) -> None:
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            jobs = yaml.safe_load(f)["jobs"]
        runs = {name: job for name, job in jobs.items()
                if any("tools/schema_compat.py --check" in str(s.get("run", "")) for s in job.get("steps", []))}
        self.assertEqual(len(runs), 1, "one job runs the check")
        for name, job in runs.items():
            steps = job["steps"]
            check = next(i for i, s in enumerate(steps) if "tools/schema_compat.py --check" in str(s.get("run", "")))
            before = [s for s in steps[:check] if str(s.get("uses", "")).startswith("actions/checkout@")]
            self.assertTrue(before, f"{name}: no checkout before the check")
            self.assertEqual(before[0].get("with", {}).get("fetch-depth"), 0, f"{name}: a shallow checkout has no tags")
            self.assertIn("--docs --check", str(steps[check]["run"]), "the page is held in the same step")
            self.assertNotIn("continue-on-error", steps[check])


if __name__ == "__main__":
    unittest.main()
