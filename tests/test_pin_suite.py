"""tools/pin_suite.py (XC-168): the suite pin in matrix/queue/suite.json is written from git and checked against git.
A listing is verified against the pinned commit's reusable workflow, so the pin must name a tag that resolves to that
commit, a commit that carries .github/workflows/conformance.yml, and that commit's catalogue."""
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
TOOL = os.path.join(ROOT, "tools", "pin_suite.py")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
NULL_PIN = {"schema": "x402-conformance.suite-pin/1", "repository": "atsp-protocol/x402-conformance",
            "tag": None, "commit": None, "version": None, "checks": ["S0"]}
SPEC = '''CATALOG = {"S0": {}, "P1": {}, **{f"R{i}": {} for i in range(3)}}
'''


def run(root, *args):
    p = subprocess.run([sys.executable, TOOL, *args, "--root", root], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def git(root, *args):
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True, env=env).stdout.strip()


class Pin(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        scratch.init(self.root, "-b", "main")
        self.put("src/x402conf/__init__.py", "")
        self.put("src/x402conf/spec.py", SPEC)
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.7.0"\n')
        self.put(".github/workflows/conformance.yml", "on: workflow_call\n")
        self.put("matrix/queue/suite.json", json.dumps(NULL_PIN))
        self.commit("release")
        git(self.root, "tag", "v1.7.0")
        self.release = git(self.root, "rev-parse", "HEAD")

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def commit(self, msg):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)

    def pin(self):
        with open(os.path.join(self.root, "matrix/queue/suite.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_tag_writes_tag_commit_version_and_catalogue(self):
        rc, out, err = run(self.root, "--tag", "v1.7.0")
        self.assertEqual(rc, 0, err)
        p = self.pin()
        self.assertEqual((p["tag"], p["commit"], p["version"]), ("v1.7.0", self.release, "1.7.0"))
        self.assertEqual(p["checks"], ["S0", "P1", "R0", "R1", "R2"])
        self.assertEqual(p["schema"], NULL_PIN["schema"])
        self.assertEqual(run(self.root, "--check")[0], 0)

    def test_unknown_tag_is_refused_and_nothing_written(self):
        rc, _, err = run(self.root, "--tag", "v9.9.9")
        self.assertEqual(rc, 1)
        self.assertIn("no tag", err)
        self.assertEqual(self.pin(), NULL_PIN)

    def test_tag_whose_version_differs_is_refused(self):
        git(self.root, "tag", "v1.7.1")
        rc, _, err = run(self.root, "--tag", "v1.7.1")
        self.assertEqual(rc, 1)
        self.assertIn("version", err)

    def test_check_fails_when_suite_json_differs_from_git(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        for key, value in (("commit", "f" * 40), ("version", "1.7.1"), ("checks", ["S0", "P1", "R0", "R1"])):
            p = self.pin()
            good = p[key]
            p[key] = value
            self.put("matrix/queue/suite.json", json.dumps(p))
            rc, _, err = run(self.root, "--check")
            self.assertEqual(rc, 1, key)
            self.assertIn(key, err)
            p[key] = good
            self.put("matrix/queue/suite.json", json.dumps(p))
        self.assertEqual(run(self.root, "--check")[0], 0)

    def test_check_passes_on_null_pin_and_prints_not_pinned(self):
        rc, out, _ = run(self.root, "--check")
        self.assertEqual(rc, 0)
        self.assertIn("not pinned", out)

    def test_require_pinned_fails_on_null_pin(self):
        rc, _, err = run(self.root, "--check", "--require-pinned")
        self.assertEqual(rc, 1)
        self.assertIn("not pinned", err)
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        self.assertEqual(run(self.root, "--check", "--require-pinned")[0], 0)

    def test_partly_set_pin_fails(self):
        p = dict(NULL_PIN, commit=self.release)
        self.put("matrix/queue/suite.json", json.dumps(p))
        self.assertEqual(run(self.root, "--check")[0], 1)

    def test_pin_whose_commit_has_no_reusable_workflow_fails(self):
        git(self.root, "rm", "-q", ".github/workflows/conformance.yml")
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.7.2"\n')
        self.commit("drop the workflow")
        git(self.root, "tag", "v1.7.2")
        commit = git(self.root, "rev-parse", "HEAD")
        self.put("matrix/queue/suite.json", json.dumps(dict(NULL_PIN, tag="v1.7.2", commit=commit, version="1.7.2",
                                                             checks=["S0", "P1", "R0", "R1", "R2"])))
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("conformance.yml", err)
        self.assertEqual(run(self.root, "--tag", "v1.7.2")[0], 1)

    def test_acceptance_listing_calling_another_tag_fails(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        call = "    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{}\n"
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.7.0"))
        self.assertEqual(run(self.root, "--check")[0], 0)
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.6.0"))
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("acceptance-listing", err)
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.7.0") + call.format("main"))
        self.assertEqual(run(self.root, "--check")[0], 1)

    def test_tag_that_moved_fails(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        self.put("README.md", "later\n")
        self.commit("later")
        git(self.root, "tag", "-f", "v1.7.0")
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("commit", err)


class _Releases(unittest.TestCase):
    """Two annotated releases, v1.7.0 then v1.8.0, and the major tag v1 on the newer one, as the owner cuts them.
    It reuses Pin's fixture and helpers, not its tests."""
    put = Pin.put
    commit = Pin.commit
    pin = Pin.pin

    def setUp(self):
        Pin.setUp(self)
        git(self.root, "tag", "-d", "v1.7.0")
        git(self.root, "tag", "-a", "v1.7.0", "-m", "1.7.0", self.release)
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.8.0"\n')
        self.commit("release 1.8.0")
        git(self.root, "tag", "-a", "v1.8.0", "-m", "1.8.0")
        self.r18 = git(self.root, "rev-parse", "HEAD")
        git(self.root, "tag", "-a", "v1", "-m", "v1", self.r18)

    def obj(self, tag):
        return git(self.root, "rev-parse", f"refs/tags/{tag}")


class Accepted(_Releases):
    """XC-210-AC01. --tag writes the new pin as current, moves the old one to previous with until = today + 30 days,
    keeps every earlier release for the days it was given (XC-459), and drops an expired entry."""

    def test_the_first_pin_is_the_only_accepted_entry(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")[0], 0)
        acc = self.pin()["accepted"]
        self.assertEqual([(e["tag"], e["commit"], e["until"]) for e in acc], [("v1.7.0", self.release, None)])

    def test_a_new_pin_moves_the_old_one_to_previous_for_thirty_days(self):
        run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")
        self.assertEqual(run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")[0], 0)
        acc = self.pin()["accepted"]
        self.assertEqual([(e["tag"], e["until"]) for e in acc], [("v1.8.0", None), ("v1.7.0", "2027-01-19")])
        self.assertEqual(self.pin()["tag"], "v1.8.0")

    def release_19(self):
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.9.0"\n')
        self.commit("release 1.9.0")
        git(self.root, "tag", "-a", "v1.9.0", "-m", "1.9.0")

    def accepted(self, tag, day):
        self.assertEqual(run(self.root, "--tag", tag, "--today", day)[0], 0)
        self.assertEqual(run(self.root, "--check", "--today", day)[0], 0)
        return [(e["tag"], e["until"]) for e in self.pin()["accepted"]]

    def test_every_earlier_release_keeps_the_days_it_was_given(self):
        self.release_19()
        self.accepted("v1.7.0", "2026-12-15")
        self.accepted("v1.8.0", "2026-12-20")
        three = [("v1.9.0", None), ("v1.8.0", "2027-01-21"), ("v1.7.0", "2027-01-19")]
        self.assertEqual(self.accepted("v1.9.0", "2026-12-22"), three, "a release two days later shortens nobody's days")
        self.assertEqual(self.accepted("v1.9.0", "2027-01-19"), three, "written again on the last day: the same days")
        self.assertEqual(self.accepted("v1.9.0", "2027-01-20"), three[:2])
        self.assertEqual(self.accepted("v1.9.0", "2027-01-22"), three[:1])

    def test_a_release_that_git_cannot_show_stops_the_pin_and_is_not_dropped_in_silence(self):
        self.release_19()
        self.accepted("v1.7.0", "2026-12-15")
        self.accepted("v1.8.0", "2026-12-20")
        for gone in ("v1.7.0", "v1.8.0"):   # one before the last pin, and the last pin itself
            with self.subTest(gone):
                obj = git(self.root, "rev-parse", f"refs/tags/{gone}").strip()
                git(self.root, "tag", "-d", gone)
                rc, _, err = run(self.root, "--tag", "v1.9.0", "--today", "2026-12-22")
                self.assertEqual(rc, 1)
                self.assertRegex(err, rf"{re.escape(gone)} is accepted until 2027-01-\d\d and can't be kept: no tag .*nothing")
                self.assertEqual(self.pin()["tag"], "v1.8.0")
                git(self.root, "update-ref", f"refs/tags/{gone}", obj)
        self.assertEqual(len(self.accepted("v1.9.0", "2026-12-22")), 3)

    def test_rewriting_the_same_pin_drops_an_expired_previous_entry(self):
        run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")
        run(self.root, "--tag", "v1.8.0", "--today", "2026-12-15")
        self.assertEqual(len(self.pin()["accepted"]), 2)
        run(self.root, "--tag", "v1.8.0", "--today", "2027-02-01")
        self.assertEqual([e["tag"] for e in self.pin()["accepted"]], ["v1.8.0"])


class AcceptedCheck(_Releases):
    """XC-210-AC02. --check fails on a release named twice, on an until more than 30 days away, on a tag that does not
    resolve to its commit, on a current entry
    that is not the pin, and on an until in the past for the --today given."""

    def setUp(self):
        super().setUp()
        run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")
        run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")
        self.assertEqual(run(self.root, "--check", "--today", "2026-12-20")[0], 0)

    def edit(self, f):
        p = self.pin()
        f(p)
        self.put("matrix/queue/suite.json", json.dumps(p))
        return run(self.root, "--check", "--today", "2026-12-20")

    def test_a_release_named_twice_fails(self):
        rc, _, err = self.edit(lambda p: p["accepted"].append(dict(p["accepted"][1])))
        self.assertEqual(rc, 1)
        self.assertIn("names a release twice", err)

    def test_an_until_more_than_30_days_away_fails(self):
        rc, _, err = self.edit(lambda p: p["accepted"][1].update(until="2027-01-20"))
        self.assertEqual(rc, 1)
        self.assertIn("more than 30 days", err)

    def test_a_tag_that_does_not_resolve_to_its_commit_fails(self):
        rc, _, err = self.edit(lambda p: p["accepted"][1].update(commit=self.r18))
        self.assertEqual(rc, 1)
        self.assertIn("does not resolve", err)

    def test_a_first_entry_that_is_not_the_pin_fails(self):
        rc, _, err = self.edit(lambda p: p["accepted"].reverse())
        self.assertEqual(rc, 1)
        self.assertIn("must start with the pin", err)

    def test_an_until_in_the_past_fails(self):
        self.assertEqual(run(self.root, "--check", "--today", "2027-01-19")[0], 0)
        rc, _, err = run(self.root, "--check", "--today", "2027-01-20")
        self.assertEqual(rc, 1)
        self.assertIn("window ended", err)


class TagObjects(_Releases):
    """XC-210-AC04. --tag records each accepted release's commit, release tag object and v1's tag object from the
    repository, and --check fails when a recorded tag object does not peel to its entry's commit."""

    def test_tag_records_the_release_and_v1_tag_objects(self):
        run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")
        e = self.pin()["accepted"][0]
        self.assertEqual((e["commit"], e["tag_object"], e["v1_tag_object"]), (self.r18, self.obj("v1.8.0"), self.obj("v1")))
        self.assertNotEqual(e["tag_object"], self.r18, "an annotated tag's object is not its commit")

    def test_v1_is_recorded_only_for_the_release_it_points_at(self):
        run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")
        self.assertIsNone(self.pin()["accepted"][0]["v1_tag_object"])
        run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")
        acc = self.pin()["accepted"]
        self.assertEqual(acc[0]["v1_tag_object"], self.obj("v1"))
        self.assertIsNone(acc[1]["v1_tag_object"])

    def test_a_tag_object_that_peels_to_another_commit_fails(self):
        run(self.root, "--tag", "v1.7.0", "--today", "2026-12-15")
        run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")
        for key in ("tag_object", "v1_tag_object"):
            p = self.pin()
            good = p["accepted"][0][key]
            p["accepted"][0][key] = self.obj("v1.7.0")
            self.put("matrix/queue/suite.json", json.dumps(p))
            rc, _, err = run(self.root, "--check", "--today", "2026-12-20")
            self.assertEqual(rc, 1, key)
            self.assertIn("does not peel", err)
            p["accepted"][0][key] = good
            self.put("matrix/queue/suite.json", json.dumps(p))
        self.assertEqual(run(self.root, "--check", "--today", "2026-12-20")[0], 0)


class MovedV1(_Releases):
    """XC-243-AC01 and AC02. v1 points at 1.8.0; the owner pushes kept-v1-at-1.8.0 on the v1 tag object, then moves v1
    to 1.9.0 and pins it. The 1.8.0 entry keeps the old v1 object, so a run signed through @v1 before the move is
    among the accepted signer digests inside the 30-day window and not after it. Without the keeping tag the entry has
    no v1 object, and --check names the keeping tag."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import attestation
        self.att = attestation
        self.assertEqual(run(self.root, "--tag", "v1.8.0", "--today", "2026-12-20")[0], 0)
        self.old_v1 = self.obj("v1")
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.9.0"\n')
        self.commit("release 1.9.0")
        git(self.root, "tag", "-a", "v1.9.0", "-m", "1.9.0")
        self.r19 = git(self.root, "rev-parse", "HEAD")

    def move_v1(self, keep):
        if keep:
            git(self.root, "tag", "kept-v1-at-1.8.0", self.old_v1)   # a tag name on the signed object itself
        git(self.root, "tag", "-d", "v1")
        git(self.root, "tag", "-a", "v1", "-m", "v1", self.r19)
        self.assertNotEqual(self.obj("v1"), self.old_v1)

    def accepted_digests(self, day):
        return {d for e in self.att.accepted_entries(self.pin(), day) for d, _ in self.att.entry_digests(e)}

    def test_the_kept_object_is_recorded_for_the_release_before(self):
        self.move_v1(keep=True)
        self.assertEqual(run(self.root, "--tag", "v1.9.0", "--today", "2027-01-05")[0], 0)
        acc = self.pin()["accepted"]
        self.assertEqual([(e["tag"], e["v1_tag_object"]) for e in acc], [("v1.9.0", self.obj("v1")), ("v1.8.0", self.old_v1)])
        rc, out, _ = run(self.root, "--check", "--today", "2027-01-05")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("note:", out)

    def test_a_run_signed_through_the_old_v1_is_accepted_inside_the_window_and_not_after(self):
        self.move_v1(keep=True)
        run(self.root, "--tag", "v1.9.0", "--today", "2027-01-05")
        until = self.pin()["accepted"][1]["until"]
        self.assertEqual(until, "2027-02-04")
        self.assertIn(self.old_v1, self.accepted_digests("2027-02-04"))
        self.assertNotIn(self.old_v1, self.accepted_digests("2027-02-05"))
        self.assertEqual(run(self.root, "--check", "--today", "2027-02-05")[0], 1)

    def test_without_the_keeping_tag_check_names_it(self):
        self.move_v1(keep=False)
        run(self.root, "--tag", "v1.9.0", "--today", "2027-01-05")
        self.assertIsNone(self.pin()["accepted"][1]["v1_tag_object"])
        self.assertNotIn(self.old_v1, self.accepted_digests("2027-01-05"))
        rc, out, _ = run(self.root, "--check", "--today", "2027-01-05")
        self.assertEqual(rc, 0, out)
        self.assertIn("kept-v1-at-1.8.0", out)

    def test_a_keeping_tag_on_an_object_of_another_release_is_not_taken(self):
        git(self.root, "tag", "kept-v1-at-1.8.0", self.obj("v1.7.0"))   # the 1.7.0 release object, not v1's for 1.8.0
        git(self.root, "tag", "-d", "v1")
        git(self.root, "tag", "-a", "v1", "-m", "v1", self.r19)
        run(self.root, "--tag", "v1.9.0", "--today", "2027-01-05")
        self.assertIsNone(self.pin()["accepted"][1]["v1_tag_object"])

    def test_a_recorded_kept_object_that_peels_elsewhere_still_fails_the_check(self):
        self.move_v1(keep=True)
        run(self.root, "--tag", "v1.9.0", "--today", "2027-01-05")
        p = self.pin()
        p["accepted"][1]["v1_tag_object"] = self.obj("v1")   # the new v1 object, which peels to 1.9.0
        self.put("matrix/queue/suite.json", json.dumps(p))
        rc, _, err = run(self.root, "--check", "--today", "2027-01-05")
        self.assertEqual(rc, 1)
        self.assertIn("does not peel", err)


if __name__ == "__main__":
    unittest.main()


class Description(unittest.TestCase):
    """XC-225 (audit C12): suite.json's description is written with the pin, so it never says that nothing is pinned
    while a release is. Uses Pin's repository fixture, not its tests."""
    setUp, put, commit, pin = Pin.setUp, Pin.put, Pin.commit, Pin.pin

    def test_tag_writes_the_description(self):
        self.put("matrix/queue/suite.json", json.dumps({**NULL_PIN, "description": "Until then the queue runs nothing."}))
        rc, _, err = run(self.root, "--tag", "v1.7.0")
        self.assertEqual(rc, 0, err)
        sys.path.insert(0, os.path.dirname(TOOL))
        try:
            import pin_suite
        finally:
            sys.path.pop(0)
        self.assertEqual(self.pin()["description"], pin_suite.DESCRIPTION)
        self.assertNotIn("runs nothing", self.pin()["description"])

    def test_the_committed_pin_carries_the_description(self):
        with open(os.path.join(ROOT, "matrix", "queue", "suite.json"), encoding="utf-8") as f:
            pin = json.load(f)
        sys.path.insert(0, os.path.dirname(TOOL))
        try:
            import pin_suite
        finally:
            sys.path.pop(0)
        self.assertEqual(pin.get("description"), pin_suite.DESCRIPTION)
