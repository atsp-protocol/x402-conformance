"""XC-380: the second version of the adoption workflow (agent/adopt-2.json) can be interrupted and started again. The runs go
through the kit's fixtures with a real git on a bare repository in a folder; nothing leaves this machine."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import adopt_runner as R  # noqa: E402
import agent_surface as AS  # noqa: E402
from x402conf.discovery import Validator  # noqa: E402

FOUR = ("done_when", "repeat", "receipt", "recover")
# Every command that may stand under done_when, look or receipt, by its first words. All of them only read.
READS = (("gh", "pr", "view"), ("gh", "repo", "view"), ("gh", "run", "list"), ("gh", "api", "-i"), ("git", "ls-remote"),
         ("git", "diff", "--quiet"), ("git", "rev-parse", "--verify"), ("git", "grep", "-q"))
WRITING = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input", "--output", "--web", "-w"}


def load(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def state_of(where: Path) -> dict[str, str]:
    """Every file under a prepared folder, with its hash."""
    return {str(p.relative_to(where)): hashlib.sha256(p.read_bytes()).hexdigest() for p in where.rglob("*") if p.is_file()}


class Workflow(unittest.TestCase):
    def setUp(self) -> None:
        self.first, self.second = load("agent/adopt.json"), load("agent/adopt-2.json")
        self.schema = load("agent/schemas/adopt-2.schema.json")

    def asked(self) -> list[tuple[str, list[str]]]:
        """Each command that is said only to read, with its step."""
        out = []
        for s in self.second["steps"]:
            questions = [s["done_when"], s.get("skip_if", {}), *s["receipt"], *(e["look"] for e in s["recover"])]
            out += [(s["id"], q["command"]) for q in questions if "command" in q]
        kinds = self.second["kinds"]
        out += [("name-the-kind", look["command"]) for k in kinds["known"] for look in k["looks"]]
        return [*out, ("name-the-kind", kinds["unclear"]["look"]["command"])]

    def test_every_step_carries_the_four_members_and_a_step_without_one_fails_the_schema(self) -> None:
        self.assertEqual(Validator(self.schema).validate(self.second), [])
        for i, step in enumerate(self.second["steps"]):
            for member in FOUR:
                self.assertIn(member, step, step["id"])
                less = copy.deepcopy(self.second)
                del less["steps"][i][member]
                self.assertTrue(Validator(self.schema).validate(less), f"{step['id']} without {member}")
        # what recover names is there: one command to go on with, and files that the step writes
        self.assertEqual(AS.resume_problems(self.second["steps"]), [])
        for change, says in ((lambda e: e.update(go_on_with="git stash"), "no one command begins with git stash"),
                             (lambda e: e["writes"].append("README.md"), "recover writes README.md")):
            wrong = copy.deepcopy(self.second["steps"])
            change(next(s for s in wrong if s["id"] == "register-ci")["recover"][0])
            self.assertTrue(any(says in p for p in AS.resume_problems(wrong)), says)

    def test_done_when_only_reads_and_a_step_that_leaves_nothing_says_so(self) -> None:
        for step, argv in self.asked():
            self.assertTrue(any(tuple(argv[:len(r)]) == r for r in READS), f"{step}: {argv}")
            self.assertFalse(WRITING & set(argv), f"{step}: {argv}")
        silent = {s["id"]: s for s in self.second["steps"] if "command" not in s["done_when"]}
        self.assertEqual(set(silent), {"name-the-kind", "check-your-post-route", "check-your-paid-tool", "check-your-buyer",
                                       "check-your-payment-service", "inspect-project", "run-the-demo",
                                       "check-your-paid-route", "probe-your-server",
                                       "read-the-default-branch", "listed"})
        for step in silent.values():
            self.assertTrue(step["done_when"]["nothing"].strip())
            self.assertEqual(step["repeat"], "safe", step["id"])
        # a report is there after a failed run too, so its file is never taken for a passed step
        for step in ("check-your-paid-route", "probe-your-server", "check-your-post-route", "check-your-paid-tool",
                     "check-your-buyer", "check-your-payment-service"):
            self.assertIn("after a failed run too", silent[step]["done_when"]["nothing"])
        # and asked for real, after a run: nothing in the project, on origin or on the forge is another afterwards
        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp) / "node-server"
            walk = R.reference(self.second, "node-server", where)
            before = state_of(where)
            for step in (s for s in walk.ci_steps() if not walk.for_another_kind(s)):
                for q in (step["done_when"], step.get("skip_if", {}), *step["receipt"], *(e["look"] for e in step["recover"])):
                    if "command" in q and step["id"] != "watch-the-ci-run":   # it comes after the user's merge
                        walk.run([walk.fill(a) for a in q["command"]])
            self.assertEqual(state_of(where), before)

    def test_repeat_is_one_of_three_words_and_a_users_own_act_is_never(self) -> None:
        self.assertEqual({s["repeat"] for s in self.second["steps"]}, {"safe", "check_first", "never"})
        planted = copy.deepcopy(self.second)
        planted["steps"][0]["repeat"] = "maybe"
        self.assertTrue(Validator(self.schema).validate(planted))
        acts = {s["id"] for s in self.second["steps"] for act in self.second["autonomy"]["user_actions"] if act in s["id"]}
        self.assertEqual(acts, {"wait-for-the-users-merge", "wait-for-the-listing-merge", "offer-star"})
        self.assertEqual({s["id"] for s in self.second["steps"] if s["repeat"] == "never"}, acts)
        # whatever changes something outside the project is asked about first
        for s in self.second["steps"]:
            if s["requires_consent"] and s["id"] not in acts:
                self.assertEqual(s["repeat"], "check_first", s["id"])
                self.assertIn("command", s["done_when"], s["id"])

    def test_every_receipt_value_names_where_it_is_read_back(self) -> None:
        for s in self.second["steps"]:
            names = [e["name"] for e in s["receipt"]]
            self.assertEqual(len(names), len(set(names)), s["id"])
            self.assertLessEqual(set(s["produces"]), set(names), f"{s['id']}: a value nobody says how to read back")
            for e in s["receipt"]:
                asked = e["command"][e["command"].index("--json") + 1].split(",")
                self.assertIn(next(k for k in e["member"].split(".") if not k.isdigit()), asked, f"{s['id']}: {e['name']}")
        receipt = {s["id"]: {e["name"] for e in s["receipt"]} for s in self.second["steps"]}
        self.assertEqual(receipt["register-ci"], {"BRANCH", "PR_NUMBER"})
        self.assertEqual(receipt["open-the-listing-pull-request"], {"LISTING_BRANCH", "LISTING_PR_NUMBER"})
        self.assertEqual(receipt["inspect-project"], {"DEFAULT_BRANCH", "OWNER_REPO", "REPO_URL"})

    def test_the_consent_the_users_acts_and_the_stop_rules_equal_those_of_the_first_version(self) -> None:
        for member in ("autonomy", "consent", "user_actions", "stop_rules", "suite", "paths"):
            self.assertEqual(self.second[member], self.first[member], member)
        for name, template in self.first["templates"].items():
            # but for --all, which came after the first was given out (XC-464): its copy stays as it was (XC-470)
            now = self.second["templates"][name]
            self.assertEqual({**now, "content": AS.first_text(name, now["content"])}, template, name)
        self.assertEqual(set(AS.SINCE_THE_FIRST), {"github-actions.yml", "github-actions-listing.yml", "pull-request.md"})
        # every step of the first is there, in its order; what the second has more is the kinds' (XC-470), with no consent
        known = {s["id"] for s in self.first["steps"]}
        more = [s for s in self.second["steps"] if s["id"] not in known]
        self.assertEqual({s["id"] for s in more}, {"name-the-kind", "check-your-post-route", "check-your-paid-tool",
                                                   "check-your-buyer", "check-your-payment-service"})
        for s in more:
            self.assertEqual((s["path"], s["requires_consent"], s["consent"], s["writes"]), ("ci", False, [], []), s["id"])
        shared = [s for s in self.second["steps"] if s["id"] in known]
        for a, b in zip(self.first["steps"], shared, strict=True):
            self.assertEqual(a["id"], b["id"])
            if a["id"] == "register-ci":   # a buyer has no paid route: the commit's message names none
                self.assertEqual(json.loads(json.dumps(a["commands"]).replace("run x402 conformance on the paid route",
                                                                              "run x402 conformance")), b["commands"])
                b = {**b, "commands": a["commands"]}
            if a["id"] == "probe-your-server":   # what --all does is said after the first's own note
                self.assertEqual((b["notes"][:1], len(a["notes"])), (a["notes"], 1))
                b = {**b, "notes": a["notes"]}
            changed = {k for k in a if a[k] != b[k]}
            self.assertLessEqual(changed, {"verify", "skip_if"}, a["id"])
            self.assertEqual(set(b) - set(a), set(FOUR), a["id"])
        # three rules differ: each would find the work of the first start in its way; and one no longer says that a project
        # without a GET route has nothing to adopt (XC-470)
        rules = {n for n, p in self.first["placeholders"].items() if p["resolve"] != self.second["placeholders"][n]["resolve"]}
        self.assertEqual(rules, {"BRANCH", "LISTING_BRANCH", "PR_BODY_FILE", "LOCAL_PAID_URL"})
        # a server that reads another variable: said before anything of the project is started
        for kind in ("seller-get", "seller-post"):
            needs = next(k["needs"] for k in self.second["kinds"]["known"] if k["id"] == kind)
            self.assertIn("--facilitator-env NAME", needs[0])
        runs = [" ".join(c) for s in self.second["steps"]
                for c in (*s["commands"], *(c for e in s["recover"] for c in e["first"]))]
        for never in ("pr merge", "--auto", "issue create"):
            self.assertFalse([c for c in runs if never in c], never)
        self.assertTrue(any("The star is offered once." in rule for rule in self.second["resume"]))

    def test_the_ci_run_is_the_one_of_this_merge(self) -> None:
        """An earlier adoption's run passed too, and says nothing about this one."""
        asked = next(s for s in self.second["steps"] if s["id"] == "watch-the-ci-run")["done_when"]["command"]
        self.assertEqual(asked[asked.index("--commit") + 1], "<MERGE_COMMIT>")
        self.assertIn("MERGE_COMMIT", {e["name"] for s in self.second["steps"] for e in s["receipt"]})
        self.assertNotIn("MERGE_COMMIT", self.first["placeholders"])

    def test_the_first_version_is_unchanged_and_still_valid(self) -> None:
        tag = subprocess.run(["git", "-C", str(ROOT), "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*.[0-9]*.[0-9]*"],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.first["schema"], "x402-conformance.adoption/1")
        self.assertEqual(Validator(load("agent/schemas/adopt.schema.json")).validate(self.first), [])
        self.assertFalse(set(FOUR) & {k for s in self.first["steps"] for k in s})
        self.assertNotIn("resume", self.first)
        self.assertNotIn("x402-conformance.adoption/2", json.dumps(self.first))
        self.assertTrue(Validator(load("agent/schemas/adopt.schema.json")).validate(self.second), "two versions, two schemas")
        self.assertTrue(tag, "the last release is needed here: fetch the tags")
        last = json.loads(subprocess.check_output(["git", "-C", str(ROOT), "show", f"{tag}:agent/adopt.json"], text=True))
        self.assertEqual([s["id"] for s in self.first["steps"]], [s["id"] for s in last["steps"]])
        for old, new in zip(last["steps"], self.first["steps"], strict=True):
            self.assertEqual((old["commands"], old["verify"]), (new["commands"], new["verify"]), old["id"])

    def test_the_index_names_both_versions_and_the_one_a_new_reader_takes(self) -> None:
        said = load("agent/index.json")["machine_readable"]
        site = "https://atsp-protocol.github.io/x402-conformance/"
        self.assertEqual(said["adoption_workflow"], site + "agent/adopt.json", "a reader built before finds what it knows")
        both = said["adoption_workflows"]
        self.assertEqual({load(url.removeprefix(site))["schema"]: url for url in both["versions"].values()}, both["versions"])
        self.assertEqual(both["a_new_reader_takes"], self.second["schema"])
        self.assertEqual(said["schemas"]["adoption/2"], site + "agent/schemas/adopt-2.schema.json")
        for page in ("AGENTS.md", "docs/site/llms.txt"):
            self.assertIn("agent/adopt-2.json", (ROOT / page).read_text(encoding="utf-8"), page)


class Runner(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="adopt-resume-")
        self.addCleanup(tmp.cleanup)
        self.tmp, self.workflow, self.count = Path(tmp.name), load("agent/adopt-2.json"), 0

    def prepared(self, name: str = "node-server") -> Path:
        self.count += 1
        where = self.tmp / f"{name}-{self.count}"
        R.prepare(name, where)
        return where

    def walk(self, where: Path, **more: Any) -> R.Walk:
        name = json.loads((where / "forge.json").read_text(encoding="utf-8"))["fixture"]
        walk = R.Walk(self.workflow, where, R.expected(name)["given"]["answers"], **more)
        try:
            walk.walk()
        except R.Stopped:
            pass
        return walk

    def forge(self, where: Path, **change: Any) -> dict[str, Any]:
        path = where / "forge.json"
        doc: dict[str, Any] = {**json.loads(path.read_text(encoding="utf-8")), **change}
        path.write_text(json.dumps(doc), encoding="utf-8")
        return doc

    def git(self, where: Path, *argv: str) -> None:
        subprocess.run([str(where / "bin/git"), *argv], cwd=where / "project", check=True, capture_output=True)

    def test_stopped_before_inside_or_after_any_step_and_started_again_it_reaches_the_same_end_state_with_one_branch_and_one_pull_request(self) -> None:  # noqa: E501
        for name in R.fixtures(R.SECOND_FORMAT):
            want = R.expected_state(name, R.SECOND_FORMAT)
            places = R.interrupted_everywhere(self.workflow, name)
            for n, (at, got, problems) in enumerate(places):
                self.assertEqual((got, problems), (want, []), f"{name}: cut off in {at} after {n} acts")
            cut = Counter(at for at, _, _ in places)
            self.assertEqual(cut.pop(""), 1, "the last one ran to its end")
            if want["pull_requests"]:
                self.assertEqual((len(want["branches"]), len(want["pull_requests"])), (1, 1))
                # every step up to the user's own act, and the one that changes something at each of its commands and files
                kind = R.reference(self.workflow, name, self.tmp / f"whole-{name}")
                walked = [s["id"] for s in self.workflow["steps"] if not kind.for_another_kind(s)]
                self.assertEqual(list(cut), walked[:walked.index("wait-for-the-users-merge") + 1])
                step = next(s for s in self.workflow["steps"] if s["id"] == "register-ci")
                self.assertGreater(cut["register-ci"], len(step["commands"]) + len(step["writes"]))

    def test_it_goes_on_from_what_done_when_reads_and_not_from_what_it_was_told(self) -> None:
        everything = frozenset(s["id"] for s in self.workflow["steps"])
        # told that all is done, with nothing done: it does the work
        where = self.prepared()
        walk = self.walk(where, told=everything)
        self.assertEqual(R.verify(where), [])
        self.assertIn("register-ci", walk.corrected)
        # told nothing, with everything done: it changes nothing
        before = state_of(where / "origin.git")
        again = self.walk(where)
        self.assertEqual((state_of(where / "origin.git"), R.verify(where)), (before, []))
        changing = (["git", "push"], ["git", "commit"], ["git", "switch"], ["gh", "pr"])
        self.assertFalse([a for a in again.ran if a[:2] in changing and "view" not in a])
        self.assertEqual(again.values["PR_NUMBER"], "7")
        # the user has merged and the branch is gone: done stays done
        forge = self.forge(where)
        forge["pulls"][0]["state"] = "MERGED"
        self.forge(where, pulls=forge["pulls"])
        self.git(where, "push", "-q", "origin", "HEAD:main")
        self.git(where, "switch", "-q", "main")
        self.git(where, "branch", "-D", "add-x402-conformance")
        self.git(where, "push", "-q", "origin", "--delete", "add-x402-conformance")
        merged = R.Walk(self.workflow, where, {"PAID_URL": "http://127.0.0.1:4020/paid"})
        with self.assertRaisesRegex(SystemExit, "watch-the-ci-run"):   # the kit's forge runs no CI: the walk ends there
            merged.walk()
        self.assertEqual(len(self.forge(where)["pulls"]), 1)
        # taken out again by the user, and asked for anew: the old pull request says nothing about today
        self.git(where, "reset", "-q", "--hard", "origin/main")
        self.git(where, "rm", "-q", ".github/workflows/x402-conformance.yml")
        self.git(where, "commit", "-q", "-m", "take the check out")
        self.git(where, "push", "-q", "origin", "main")
        for _ in range(2):   # and a second start of it makes no third
            self.assertEqual(self.walk(where).values["BRANCH"], "add-x402-conformance-2")
            self.assertEqual([(p["head"], p["state"]) for p in self.forge(where)["pulls"]],
                             [("add-x402-conformance", "MERGED"), ("add-x402-conformance-2", "OPEN")])
        # merged on the forge and not yet known to this clone: still done
        where = self.prepared()
        self.walk(where)
        subprocess.run(["git", "--git-dir", str(where / "origin.git"), "update-ref", "refs/heads/main",
                        "refs/heads/add-x402-conformance"], check=True)
        self.forge(where, pulls=[{**self.forge(where)["pulls"][0], "state": "MERGED"}])
        late = R.Walk(self.workflow, where, {"PAID_URL": "http://127.0.0.1:4020/paid"})
        with self.assertRaisesRegex(SystemExit, "watch-the-ci-run"):
            late.walk()
        self.assertEqual((late.values["BRANCH"], len(self.forge(where)["pulls"])), ("add-x402-conformance", 1))
        # closed by the user, who said no: nothing is opened in its place
        where = self.prepared()
        self.walk(where)
        self.forge(where, pulls=[{**self.forge(where)["pulls"][0], "state": "CLOSED"}])
        self.git(where, "switch", "-q", "main")
        self.git(where, "branch", "-D", "add-x402-conformance")
        self.git(where, "push", "-q", "origin", "--delete", "add-x402-conformance")
        self.walk(where)
        self.assertEqual([p["state"] for p in self.forge(where)["pulls"]], ["CLOSED"])
        # somebody else's branch of that name is left as it is, on the first start and on the second
        where = self.prepared()
        self.git(where, "switch", "-q", "-c", "add-x402-conformance")
        (where / "project/notes.txt").write_text("the user's own\n", encoding="utf-8")
        for argv in (["add", "notes.txt"], ["commit", "-q", "-m", "mine"], ["switch", "-q", "main"]):
            self.git(where, *argv)
        stopped = self.walk(where, stop_after=len(self.walk(self.prepared()).ran) - 6)
        self.assertEqual(stopped.values["BRANCH"], "add-x402-conformance-2")
        self.assertEqual(self.walk(where).values["BRANCH"], "add-x402-conformance-2")
        self.assertEqual([p["head"] for p in self.forge(where)["pulls"]], ["add-x402-conformance-2"])
        self.assertEqual(R.end_state(where)["branches"], ["add-x402-conformance-2"])

    def test_it_writes_no_state_file_into_the_project(self) -> None:
        allowed = {".github/workflows/x402-conformance.yml", "x402-pr-body.md", "x402-pr-body-2.md", "resource-402.json",
                   "resource-server.json"}   # the workflow's own files, and the suite's two reports
        acts = self.walk(self.prepared()).acts
        for after in (*range(0, acts, 5), acts):
            where = self.prepared()
            before = {p for p in state_of(where / "project") if not p.startswith(".git/")}
            self.walk(where, stop_after=after)
            self.walk(where)
            new = {p for p in state_of(where / "project") if not p.startswith(".git/")} - before
            self.assertLessEqual(new, allowed, after)
            self.assertEqual({p.name for p in where.iterdir()}, {"project", "origin.git", "forge.json", "bin"}, after)
            self.assertLessEqual(set(R.end_state(where)["files_added"]), {".github/workflows/x402-conformance.yml"})

    def test_a_step_that_failed_is_tried_once_more_at_most_and_then_the_runner_stops(self) -> None:
        def created(walk: R.Walk) -> int:
            return sum(a[:3] == ["gh", "pr", "create"] for a in walk.ran)
        # refused once: the second try goes on where the first stopped, and pushes nothing twice
        where = self.prepared()
        self.forge(where, refuse={"pr create": 1})
        walk = self.walk(where)
        self.assertEqual((created(walk), R.verify(where)), (2, []))
        self.assertEqual(sum(a[:2] == ["git", "push"] for a in walk.ran), 1)
        self.assertEqual(sum(a[:2] == ["git", "commit"] for a in walk.ran), 1)
        # refused every time: two tries, and then it says what failed
        where = self.prepared()
        self.forge(where, refuse={"pr create": 99})
        walk = R.Walk(self.workflow, where, R.expected("node-server")["given"]["answers"])
        with self.assertRaisesRegex(SystemExit, re.escape("stopped, register-ci failed twice: gh pr create") + ".*HTTP 502"):
            walk.walk()
        self.assertEqual(created(walk), 2)
        self.assertEqual(self.forge(where)["pulls"], [])
        # and the first version, which knows no second try, is walked as before
        first = R.Walk(load("agent/adopt.json"), self.prepared(), R.expected("node-server")["given"]["answers"])
        self.forge(first.where, refuse={"pr create": 1})
        with self.assertRaisesRegex(SystemExit, "register-ci"):
            first.walk()
        self.assertEqual(created(first), 1)


if __name__ == "__main__":
    unittest.main()
