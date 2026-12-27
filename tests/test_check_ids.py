"""tools/check_ids.py (XC-53): a removed id, a reused id and a silently changed property are each detected."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from check_ids import lowered, meaning_problems, write_registry  # noqa: E402

SINCE = {"F1": {"profile": "normative", "basis": "pays once"}}


def entry(prop: str, status: str = "active") -> dict[str, str]:
    return {"id": "F1", "profile": "normative", "property": prop, "basis": prop,
            "first_release": "v1.6.0", "status": status}


class CheckIds(unittest.TestCase):
    def test_removed_id_is_detected(self) -> None:
        got = meaning_problems(SINCE, [], "")
        self.assertIn("removed F1", got)

    def test_reused_id_is_detected(self) -> None:
        # A deprecation entry keeps the old meaning. It does not let the same id say something else.
        got = meaning_problems(SINCE, [entry("pays twice")], "deprecated F1, the old property stays")
        self.assertIn("reused F1", got)
        self.assertFalse(any(p.startswith("silent") for p in got))

    def test_silent_property_change_is_detected(self) -> None:
        got = meaning_problems(SINCE, [entry("pays twice")], "")
        self.assertIn("silent F1", got)

    def test_unchanged_property_is_clean(self) -> None:
        self.assertEqual(meaning_problems(SINCE, [entry("pays once")], ""), [])

    def test_a_label_that_claimed_too_much_may_go_when_we_say_so_and_in_no_other_way(self) -> None:
        was, now = {"profile": "normative", "basis": "pays once"}, {**entry("pays once"), "profile": "resilience"}
        told = {"id": "K9", "where": ["F1"], "releases": ["1.6.0", "2.1.0"], "mended_in": "2.2.0",
                "wrong": "F1 was called normative. No rule names it."}

        def got(was: dict = was, now: dict = now, faults: list | None = None, had: tuple = ("1.6.0", "2.1.0")) -> list[str]:
            return meaning_problems({"F1": was}, [now], "", lambda c, a, b: lowered(
                c, a, b, list(had), [told] if faults is None else faults))
        self.assertEqual(got(), [])
        self.assertEqual(meaning_problems({"F1": was}, [now], ""), ["silent F1"])
        self.assertEqual(got(now={**now, "profile": "security-profile"}), [])
        for why, case in {
                "no entry": {"faults": []},
                "an entry for another id": {"faults": [{**told, "where": ["F2"]}]},
                "an entry on another fault of it": {"faults": [{**told, "wrong": "F1 failed a sound service."}]},
                "two entries": {"faults": [told, {**told, "id": "K10"}]},
                "an entry that lacks a release that had it": {"had": ("1.6.0", "2.0.0", "2.1.0")},
                "an entry that names a release that hadn't": {"had": ("2.1.0",)},
                "mended in a release that had it": {"faults": [{**told, "mended_in": "2.1.0"}]},
                "no release to mend it": {"faults": [{**told, "mended_in": "soon"}]},
                "no release had it": {"had": ()},
                "the text changed with it": {"now": {**now, "property": "pays twice"}},
                "its place in a listing changed": {"now": {**now, "listing": False}},
                "the label goes up": {"was": {**was, "profile": "resilience"}, "now": entry("pays once")},
                "from one hardening label to the other": {"was": {**was, "profile": "security-profile"}},
                "a label that there isn't": {"now": {**now, "profile": "advice"}}}.items():
            with self.subTest(why):
                self.assertEqual(got(**case), ["silent F1"])

    def test_write_keeps_other_top_level_keys(self) -> None:
        checks = [{"id": "not-a-check", "profile": "normative", "anchor": {"line_start": 1}}]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "check-ids.json")
            with open(path, "w", encoding="utf-8") as h:
                json.dump({"ids": [{"id": "old"}], "checks": checks, "note": "keep"}, h)
            write_registry(path, [entry("pays once")])
            with open(path, encoding="utf-8") as h:
                got = json.load(h)
        self.assertEqual(got["checks"], checks)
        self.assertEqual(got["note"], "keep")
        self.assertEqual(got["ids"], [entry("pays once")])

    def test_write_refuses_a_non_object(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "check-ids.json")
            with open(path, "w", encoding="utf-8") as h:
                h.write("[]\n")
            with self.assertRaises(SystemExit):
                write_registry(path, [entry("pays once")])
            with open(path, encoding="utf-8") as h:
                self.assertEqual(h.read(), "[]\n")



class PendingRelease(unittest.TestCase):
    """An id in no release tag is named for the release in preparation (pyproject's version with no tag yet), so the
    tag's own tree does not call its new checks unreleased; regenerating after the tag gives the same bytes."""

    def setUp(self) -> None:
        import shutil
        import subprocess
        self.sp = subprocess
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "clone", "-q", "--local", "--no-hardlinks", ROOT, self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "fetch", "-q", "--tags", ROOT], check=True)

    def run_ids(self, *args: str) -> int:
        # as CI runs it: the ids published at v1.6.0 must still match
        return self.sp.run([sys.executable, os.path.join(ROOT, "tools", "check_ids.py"), "--root", self.repo,
                            "--since", "v1.6.0", *args], capture_output=True, text=True).returncode

    def registry(self) -> dict[str, str]:
        with open(os.path.join(self.repo, "docs", "check-ids.json"), encoding="utf-8") as f:
            return {e["id"]: e["first_release"] for e in json.load(f)["ids"]}

    def set_version(self, v: str) -> None:
        import re
        p = os.path.join(self.repo, "pyproject.toml")
        with open(p, encoding="utf-8") as f:
            t = f.read()
        with open(p, "w", encoding="utf-8") as f:
            f.write(re.sub(r'^version = "[^"]+"', f'version = "{v}"', t, count=1, flags=re.M))

    def add_new_id(self) -> None:
        # one id in no release tag, as a check merged after a release is: right after a release every real id is in
        # a tag, so without this the cases below would have nothing new to name and could not hold on main
        p = os.path.join(self.repo, "src", "x402conf", "spec.py")
        with open(p, encoding="utf-8") as f:
            t = f.read()
        anchor = "CATALOG: Final[dict[str, dict[str, object]]] = {\n"
        self.assertEqual(t.count(anchor), 1, "the catalogue entry this case copies has moved")
        new = ('    "Z99": {"profile": "security-profile",\n'
               '            "basis": "a throwaway id that is in no release tag",\n'
               '            "controls": ["ts:Z99 control"],\n'
               '            "faulty": ["ts:Z99 catches a fault"]},\n')
        with open(p, "w", encoding="utf-8") as f:
            f.write(t.replace(anchor, anchor + new))

    def test_a_tagged_version_leaves_new_ids_unreleased(self) -> None:
        # pyproject set to the newest release tag in the clone itself, whatever version this checkout carries (on a
        # release branch it is the next version, which has no tag yet)
        import re
        tags = [t for t in self.sp.run(["git", "-C", self.repo, "tag", "-l", "v[0-9]*"], capture_output=True,
                                       text=True).stdout.split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
        newest = max(tags, key=lambda t: tuple(int(p) for p in t[1:].split(".")))
        self.set_version(newest[1:])
        self.add_new_id()
        with open(os.path.join(self.repo, "pyproject.toml"), encoding="utf-8") as f:
            v = re.search(r'^version = "([^"]+)"', f.read(), re.M).group(1)  # type: ignore[union-attr]
        self.assertIn("v" + v, tags, "this case needs pyproject at a tagged version")
        self.assertEqual(self.run_ids(), 0)
        reg = self.registry()
        self.assertIn("unreleased", reg.values())
        self.assertEqual(reg.get("Z99"), "unreleased")
        self.assertEqual(self.run_ids("--check"), 0)

    def test_a_release_in_preparation_names_its_ids_and_the_tag_keeps_the_bytes(self) -> None:
        self.set_version("9.9.9")
        self.add_new_id()
        self.assertEqual(self.run_ids(), 0)
        before = open(os.path.join(self.repo, "docs", "check-ids.json"), "rb").read()
        reg = self.registry()
        self.assertNotIn("unreleased", reg.values())
        self.assertIn("v9.9.9", reg.values())
        self.assertEqual(reg.get("Z99"), "v9.9.9")
        self.assertEqual(self.run_ids("--check"), 0)
        # tag that tree as the owner would, then regenerate: the same bytes, and --check still green
        for cmd in (["add", "-A"], ["-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "9.9.9"],
                    ["tag", "v9.9.9"]):
            self.sp.run(["git", "-C", self.repo, *cmd], check=True)
        self.assertEqual(self.run_ids(), 0)
        after = open(os.path.join(self.repo, "docs", "check-ids.json"), "rb").read()
        self.assertEqual(before, after)
        self.assertEqual(self.run_ids("--check"), 0)


    def test_a_clone_without_tags_is_refused_not_guessed(self) -> None:
        bare = os.path.join(self.tmp, "notags")
        self.sp.run(["git", "clone", "-q", "--no-local", "--no-tags", ROOT, bare], check=True)
        self.assertEqual(self.sp.run(["git", "-C", bare, "tag", "-l"], capture_output=True, text=True).stdout.strip(), "")
        r = self.sp.run([sys.executable, os.path.join(ROOT, "tools", "check_ids.py"), "--root", bare, "--check"],
                        capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no release tags in this clone", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
