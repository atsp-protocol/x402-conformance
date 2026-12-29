"""The agent surface: the generated files are current, and the adoption workflow is executable and consent-gated."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))

from tests import scratch  # noqa: E402
from tests.our_files import our_files  # noqa: E402

import agent_surface  # noqa: E402
import matrix_rows  # noqa: E402
from x402conf import __version__, spec  # noqa: E402

PLACEHOLDER = re.compile(r"<([A-Z][A-Z0-9_]*)>")
SHELL = (";", "&&", "||", "|", "$(", "`", ">", "<", "\n")


def _strip(arg: str) -> str:
    return PLACEHOLDER.sub("X", arg)


class AgentSurface(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        files = agent_surface.build(ROOT)
        cls.files = files
        cls.adopt = json.loads(files["agent/adopt.json"])
        cls.index = json.loads(files["agent/index.json"])
        cls.catalog = json.loads(files["agent/catalog.json"])
        cls.steps = {s["id"]: s for s in cls.adopt["steps"]}

    def _commands(self):
        for s in self.adopt["steps"]:
            for cmd in s["commands"]:
                yield s["id"], cmd
            yield s["id"], s["verify"]["command"]

    def test_the_generated_files_are_current(self) -> None:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "agent_surface.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_check_fails_on_a_stale_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.symlink(os.path.join(ROOT, "src"), os.path.join(tmp, "src"))
            os.makedirs(os.path.join(tmp, "docs"))
            shutil.copy(os.path.join(ROOT, "docs", "check-ids.json"), os.path.join(tmp, "docs", "check-ids.json"))
            for rel in ("SPEC.md", "FIXES.md", "spec-snapshots"):   # the catalogue's sources (XC-324)
                os.symlink(os.path.join(ROOT, "docs", rel), os.path.join(tmp, "docs", rel))
            shutil.copytree(os.path.join(ROOT, "agent", "templates"), os.path.join(tmp, "agent", "templates"))
            tool = os.path.join(ROOT, "tools", "agent_surface.py")
            self.assertEqual(subprocess.run([sys.executable, tool, "--root", tmp], capture_output=True).returncode, 0)
            r = subprocess.run([sys.executable, tool, "--root", tmp, "--check"], capture_output=True)
            self.assertEqual(r.returncode, 0)
            with open(os.path.join(tmp, "agent", "index.json"), "a", encoding="utf-8") as f:
                f.write(" ")
            r = subprocess.run([sys.executable, tool, "--root", tmp, "--check"], capture_output=True)
            self.assertEqual(r.returncode, 1)

    def test_a_basis_is_written_by_hand_in_one_place(self) -> None:
        """ts/src/catalog.ts takes its table from spec.CATALOG: a sentence changed there alone was out of step twice."""
        with open(os.path.join(ROOT, "ts/src/catalog.ts"), encoding="utf-8") as f:
            now = f.read()
        table = spec.CATALOG
        self.assertEqual(agent_surface.ts_catalog(now, table), now, "write it: python3 tools/agent_surface.py")
        moved = {**table, "R44": {**table["R44"], "basis": "another sentence"}, "Z9": {"profile": "resilience", "basis": "new"}}
        there = agent_surface.ts_catalog(now, moved)
        self.assertIn('"basis": "another sentence"', there)
        self.assertNotIn(table["R44"]["basis"], there)
        self.assertRegex(there, r'"Z9": \{\n  "profile": "resilience",\n  "basis": "new"\n \}\n\};')
        self.assertEqual(there.split("\n};\n", 1)[1], now.split("\n};\n", 1)[1], "the code below the table stays")

    def test_the_workflow_matches_its_published_schema(self) -> None:
        from x402conf.discovery import Validator

        with open(os.path.join(ROOT, "agent", "schemas", "adopt.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        self.assertEqual(Validator(schema).validate(self.adopt), [])

    def test_every_consent_step_names_a_declared_kind(self) -> None:
        kinds = set(self.adopt["consent"]["kinds"])
        gated = 0
        for s in self.adopt["steps"]:
            if not s["requires_consent"]:
                self.assertEqual(s["consent"], [], s["id"])   # XC-378: none is said, as an empty list
                continue
            gated += 1
            self.assertTrue(s.get("consent"), s["id"])
            self.assertLessEqual(set(s["consent"]), kinds, s["id"])
        self.assertGreaterEqual(gated, 2)

    def test_starring_is_the_users_own_act(self) -> None:
        # XC-287 (owner, 19 Dec 2026; Sheet B.1's recorded exception): the agent may star, but only with the user's
        # star consent, from one optional last step offered once; never on its own
        self.assertIn("star", self.adopt["consent"]["kinds"])
        star = self.adopt["user_actions"]["star"]
        self.assertEqual(star["actor"], "user")
        self.assertIn("only on the user's explicit yes", star["agent_rule"])
        starring = [step for step, cmd in self._commands() if "starred" in " ".join(cmd) and "PUT" in cmd]
        self.assertEqual(starring, ["offer-star"])
        offer = next(s for s in self.adopt["steps"] if s["id"] == "offer-star")
        self.assertTrue(offer["requires_consent"])
        self.assertEqual(offer["consent"], ["star"])
        self.assertEqual(self.adopt["steps"][-1]["id"], "offer-star")

    def test_skip_predicates_and_produced_values_are_well_formed(self) -> None:
        produced = set()
        for s in self.adopt["steps"]:
            produced |= set(s.get("produces", []))
        for s in self.adopt["steps"]:
            for name in s.get("consumes", []):
                self.assertIn(name, produced, s["id"])
            skip = s.get("skip_if")
            if skip:
                self.assertIsInstance(skip["command"], list)
                self.assertTrue(skip["reason"], s["id"])
                self.assertTrue(set(skip["expect"]) <= {"exit_code", "stdout_equals", "stdout_not_equals",
                                                        "stdout_contains", "stdout_not_contains", "file_exists"})
            expect = s["verify"]["expect"]
            self.assertTrue(set(expect) <= {"exit_code", "stdout_equals", "stdout_not_equals", "stdout_contains",
                                            "stdout_not_contains", "file_exists"})

    def test_commands_are_argv_arrays_and_never_shell_strings(self) -> None:
        for step, cmd in self._commands():
            self.assertIsInstance(cmd, list, step)
            self.assertTrue(cmd, step)
            for arg in cmd:
                self.assertIsInstance(arg, str, step)
                self.assertTrue(arg, step)
                for meta in SHELL:
                    self.assertNotIn(meta, _strip(arg), f"{step}: {arg!r} carries shell syntax")

    def test_every_placeholder_is_declared_and_used(self) -> None:
        declared = self.adopt["placeholders"]
        seen = set()
        for _, cmd in self._commands():
            for arg in cmd:
                seen |= set(PLACEHOLDER.findall(arg))
        for s in self.adopt["steps"]:
            for w in s["writes"]:
                seen |= set(PLACEHOLDER.findall(w["path"]))
        for t in self.adopt["templates"].values():
            seen |= set(PLACEHOLDER.findall(t["content"]))
        self.assertLessEqual(seen, set(declared))
        for name, d in declared.items():
            self.assertTrue(d["description"], name)
            self.assertTrue(d["used_by"], name)
            self.assertIn(name, seen)

    def test_the_workflow_template_is_a_valid_workflow(self) -> None:
        # it calls the reusable workflow with the consent line, and passes only inputs conformance.yml declares
        doc = yaml.safe_load(self.adopt["templates"]["github-actions-listing.yml"]["content"])   # XC-332: the listing path
        job = doc["jobs"]["listing"]
        tag = agent_surface.major_tag(agent_surface.tree_version())  # XC-297
        self.assertEqual(job["uses"], f"atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{tag}")
        self.assertEqual(job["with"]["consent"], "listing,data_license,testnet_only,badge")
        with open(os.path.join(ROOT, ".github", "workflows", "conformance.yml"), encoding="utf-8") as f:
            wf = yaml.safe_load(f)
        inputs = wf.get(True, wf.get("on"))["workflow_call"]["inputs"]
        self.assertLessEqual(set(job["with"]), set(inputs))
        self.assertTrue({k for k, v in inputs.items() if v.get("required")} <= set(job["with"]))

    def test_the_matrix_issue_template_has_every_section_the_parser_needs(self) -> None:
        body = self.adopt["templates"]["matrix-row-issue.md"]["content"]
        sections = matrix_rows.sections(body)
        for key, label in matrix_rows.LABELS.items():
            if key in ("evidence", "testnet_endpoint", "site", "start", "path"):
                continue
            self.assertIn(label, sections, key)
        self.assertIn("Consent", sections)

    def test_matrix_consent_boxes_are_the_forms_required_boxes(self) -> None:
        step = self.steps["add-the-topic"]
        boxes = step["consent_boxes"]
        with open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml"), encoding="utf-8") as f:
            form = yaml.safe_load(f)
        required = []
        for item in form["body"]:
            if item["type"] == "checkboxes":
                required += [o["label"] for o in item["attributes"]["options"] if o.get("required")]
        self.assertEqual(required, [b["text"] for b in boxes if b["required"]])
        body = self.adopt["templates"]["matrix-row-issue.md"]["content"]
        for b in boxes:
            self.assertIn(f"- [ ] {b['text']}", body)

    def test_the_release_counts_are_labelled(self) -> None:
        counts = self.catalog["counts"]
        self.assertEqual(counts["released"] + counts["unreleased"], counts["total"])
        self.assertEqual(counts["released"], sum(counts["by_first_release"].values()))
        self.assertEqual(self.index["checks"]["released"], counts["released"])
        self.assertEqual(self.index["checks"]["unreleased"], counts["unreleased"])

    def test_the_skill_is_loadable_and_names_real_tools(self) -> None:
        with open(os.path.join(ROOT, "skills", "x402-conformance", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\n"))
        front = yaml.safe_load(text.split("---", 2)[1])
        self.assertEqual(front.get("name"), "x402-conformance")
        self.assertTrue(front.get("description"))
        real: set[str] = set()
        with open(os.path.join(ROOT, "ts", "mcp", "src", "tools.ts"), encoding="utf-8") as f:
            real |= set(re.findall(r'name: "(x402_[a-z_]+)"', f.read()))
        # x402_adopt is registered from adopt.ts (ADOPT_TOOL), not from tools.ts
        with open(os.path.join(ROOT, "ts", "mcp", "src", "adopt.ts"), encoding="utf-8") as f:
            real |= set(re.findall(r'ADOPT_TOOL = "(x402_[a-z_]+)"', f.read()))
        self.assertLessEqual(set(re.findall(r"x402_[a-z_]+", text)), real)
        self.assertIn("Never pay", text)

    def test_the_catalogue_matches_the_suite(self) -> None:
        ids = {c["id"] for c in self.catalog["checks"]}
        self.assertEqual(ids, set(spec.CATALOG))
        self.assertEqual(self.catalog["counts"]["total"], len(spec.CATALOG))
        self.assertEqual(sum(self.catalog["counts"]["by_profile"].values()), len(spec.CATALOG))
        self.assertEqual(sum(self.catalog["counts"]["by_family"].values()), len(spec.CATALOG))
        for c in self.catalog["checks"]:
            self.assertTrue(c["controls"], c["id"])
            self.assertTrue(c["faulty_builds"], c["id"])
            self.assertIn(c["profile"], ("normative", "security-profile", "resilience"), c["id"])

    def test_the_index_points_at_real_files(self) -> None:
        self.assertEqual(self.index["version"], __version__)
        self.assertEqual(self.index["checks"]["total"], self.catalog["counts"]["total"])
        said = self.index["machine_readable"]
        for url in (said["adoption_workflow"], said["check_catalog"], said["llms_txt"], said["agents_md"], said["skill"],
                    *said["templates"].values(), *said["schemas"].values()):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, self.published(url) or "nowhere")), url)

    SITE = "https://atsp-protocol.github.io/x402-conformance/"
    REPO = "https://github.com/atsp-protocol/x402-conformance"
    # Hosts of our own that are no part of the site: a run of the site's build can't hold them.
    HOSTED = ("https://mcp.x402conformance.dev/", "https://range.x402conformance.dev/")

    def published(self, url: str) -> str | None:
        """The file of this repository that an address of ours answers with, as .github/workflows/pages.yml builds the site:
        docs/site at the root, agent/ under /agent/, and AGENTS.md beside it. None: nothing of ours is published there."""
        path = url.split("#", 1)[0]
        for start in (f"{self.REPO}/blob/main/", self.REPO.replace("github.com", "raw.githubusercontent.com") + "/main/"):
            if path.startswith(start):
                return path.removeprefix(start)
        if not path.startswith(self.SITE):
            return None
        rest = path.removeprefix(self.SITE)
        if rest == "agent/AGENTS.md":
            return "AGENTS.md"
        return rest if rest.startswith("agent/") else f"docs/site/{rest or 'index.html'}"

    def test_every_address_of_the_index_is_whole_and_is_published(self) -> None:
        """An agent reads this file on the site: a path of the repository is a 404 there (three were, until 2.2.0)."""
        with open(os.path.join(ROOT, ".github", "workflows", "pages.yml"), encoding="utf-8") as f:
            build = f.read()
        for line in ("cp -r agent/. docs/site/agent/", "cp AGENTS.md docs/site/agent/AGENTS.md", "path: docs/site"):
            self.assertIn(line, build, "the rule of published() is the site's build: change both")

        def words(o: object) -> list[str]:
            if isinstance(o, dict):
                return [w for v in o.values() for w in words(v)]
            if isinstance(o, list):
                return [w for v in o for w in words(v)]
            return [o] if isinstance(o, str) else []
        said = [w for key, value in self.index.items() if key != "start_here" for w in words(value)]
        held = 0
        for w in said:
            self.assertNotRegex(w, r"^[\w./-]+\.(json|md|txt|ya?ml|html)(#\S*)?$", "a path: a 404 for who reads it on the site")
            if not w.startswith(("http://", "https://")) or w.startswith(self.HOSTED):
                continue
            if w.rstrip("/") in (self.SITE.rstrip("/"), self.REPO):
                continue
            file = self.published(w)
            self.assertIsNotNone(file, f"{w}: nothing of ours is published there")
            self.assertTrue(os.path.isfile(os.path.join(ROOT, file or "")), f"{w}: {file} is not in the tree")
            held += 1
        self.assertGreaterEqual(held, 18, "the addresses this test holds")
        for dead in (f"{self.SITE}docs/site/llms.txt", f"{self.SITE}skills/x402-conformance/SKILL.md", f"{self.SITE}AGENTS.md"):
            self.assertFalse(os.path.isfile(os.path.join(ROOT, self.published(dead) or "")), f"the control: {dead} is a 404")



    # ---- the single-yes design: the user's merge of the agent's pull request is the one yes ----
    def test_the_agent_never_merges_never_opens_an_issue_never_stars(self) -> None:
        text = json.dumps(self.adopt)
        for step, cmd in self._commands():
            line = " ".join(cmd)
            self.assertNotIn("pr merge", line, step)   # XC-289 as re-cut: no step merges, with no exception
            self.assertNotIn("issue create", line, step)
            if step != "offer-star":   # XC-287: the one step that may star, gated on the star consent (Sheet B.1)
                self.assertNotIn("starred", line, step)
            self.assertNotIn("--auto", line, step)
        self.assertNotIn("land-ci", self.steps)
        self.assertNotIn("prepare-the-matrix-row", self.steps)
        self.assertNotIn("add-to-adoption", self.steps)
        self.assertEqual(self.adopt["user_actions"]["merge"]["actor"], "user")
        self.assertEqual(self.adopt["autonomy"]["standing_consent"]["covers"], ["repo-write", "ci-run"])
        self.assertIn("merge", self.adopt["autonomy"]["requires_human"])
        self.assertIn("Never merge a pull request: not your own, not on any wording", text)
        self.assertIn("--admin", text)

    def test_the_pull_request_description_names_the_four_consents_and_the_opt_out_first(self) -> None:
        body = self.adopt["templates"]["pull-request-listing.md"]["content"]   # XC-332: the listing path
        head = body.split("## ", 1)[0]  # everything before the first section heading
        for word in ("listing", "data_license", "testnet_only", "badge", "CC BY 4.0", "testnet"):
            self.assertIn(word, head)
        self.assertIn("delete the consent line", body.splitlines()[0])
        writes = [w["template"] for w in self.steps["open-the-listing-pull-request"]["writes"]]
        self.assertIn("pull-request-listing.md", writes)

    def test_the_topic_comes_after_who_merged_and_the_default_branch_read(self) -> None:
        ids = [s["id"] for s in self.adopt["steps"]]
        before = " ".join(" ".join(c) for s in self.adopt["steps"][:ids.index("add-the-topic")] for c in s.get("commands", []))
        self.assertIn("mergedBy", before)
        self.assertIn(".github/workflows/x402-conformance.yml", before)
        self.assertIn("--add-topic", " ".join(" ".join(c) for c in self.steps["add-the-topic"]["commands"]))

    def test_llms_names_no_star_and_states_the_release_count(self) -> None:
        with open(os.path.join(ROOT, "docs", "site", "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        # a star of GitHub's, starred, stargazers, each as a whole word; "start" and "Starlette" are other words, and the page
        # begins with "Start here" (XC-447). The pattern is the one of XC-268-AC04's command (Sheet I.19b).
        self.assertEqual([ln for ln in llms.splitlines() if re.search(r"(?i)\bstar(s|red|ring|gazers?)?\b", ln)], [])
        self.assertRegex(llms, r"[0-9]+ checks released")

    def criterion(self, page: str) -> subprocess.CompletedProcess[str]:
        """XC-268-AC04's own command, as the signed sheet in this tree has it, run where docs/site/llms.txt is `page`. Its first
        part alone: what follows the first ' && ' names the tests that call this."""
        def task(o: object) -> dict[str, object] | None:
            if isinstance(o, dict):
                if o.get("id") == "XC-268" and "criteria" in o:
                    return o
                o = list(o.values())
            for v in o if isinstance(o, list) else []:
                got = task(v)
                if got:
                    return got
            return None
        with open(os.path.join(ROOT, "proofline.json"), encoding="utf-8") as f:
            signed = task(json.load(f))
        assert signed is not None
        cmd = next(c["verifier"]["cmd"] for c in signed["criteria"] if c["id"] == "XC-268-AC04")  # type: ignore[index, union-attr]
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs", "site"))
            with open(os.path.join(d, "docs", "site", "llms.txt"), "w", encoding="utf-8") as f:
                f.write(page)
            return subprocess.run(["bash", "-c", str(cmd).split(" && ")[0]], cwd=d, capture_output=True, text=True, timeout=60)

    def test_a_line_that_asks_for_a_star_fails_the_criterions_own_command(self) -> None:
        with open(os.path.join(ROOT, "docs", "site", "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        for ask in ("Please star the repository.", "Give it a Star on GitHub", "We have 1,200 stars.",
                    "If you starred it, thank you.", "Join the stargazers", "Thanks for starring", "Be a stargazer"):
            with self.subTest(ask):
                got = self.criterion(llms + "\n" + ask + "\n")
                self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
                self.assertIn(ask, got.stdout, "it fails for the planted line, and names it")
        gone = self.criterion("## Start here\nno number of checks on this page\n")
        self.assertEqual(gone.returncode, 1, "the count of checks is still asked for")
        self.assertIn("star lines: []", gone.stdout)

    def test_start_here_and_the_option_start_pass_the_criterions_own_command(self) -> None:
        with open(os.path.join(ROOT, "docs", "site", "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        self.assertIn("## Start here", llms)
        self.assertIn("--start ", llms)
        made_up = ('## Start here\nstart your server\nprobe --start "<COMMAND>"\nrestart it; it started; starting\n'
                   "FastAPI stands on Starlette; FastAPI/Starlette; a stark choice\n117 checks released\n")
        for page in (llms, made_up):
            got = self.criterion(page)
            self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
            self.assertIn("star lines: []", got.stdout)


class HostedSurfaces(unittest.TestCase):
    """XC-305: the agent entry points name the hosted MCP surface and the Range, at the hosts.json addresses only."""

    def test_the_index_and_llms_txt_name_the_hosted_mcp_and_the_range_from_hosts_json(self) -> None:
        with open(os.path.join(ROOT, "deploy", "cloudflare", "hosts.json"), encoding="utf-8") as f:
            hosts = json.load(f)
        mcp, rng = hosts["mcp_base"] + "/mcp", hosts["range_base"] + "/range"
        with open(os.path.join(ROOT, "agent", "index.json"), encoding="utf-8") as f:
            entries = {e["kind"]: e for e in json.load(f)["entry_points"]}
        self.assertEqual((entries["mcp-hosted"]["url"], entries["mcp-hosted"]["transport"]), (mcp, "streamable-http"))
        self.assertEqual(entries["range"]["url"], rng)
        with open(os.path.join(ROOT, "docs", "site", "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        self.assertIn(mcp, llms)
        self.assertIn(rng, llms)
        # the addresses come from hosts.json, never typed: another file gives other addresses, and none of these
        with tempfile.TemporaryDirectory() as tmp:
            self._inputs(tmp)
            os.makedirs(os.path.join(tmp, "deploy", "cloudflare"))
            with open(os.path.join(tmp, "deploy", "cloudflare", "hosts.json"), "w", encoding="utf-8") as f:
                json.dump({"mcp_base": "https://mcp.example.test", "range_base": "https://range.example.test"}, f)
            files = agent_surface.build(tmp)
        for name in ("agent/index.json", "docs/site/llms.txt"):
            self.assertIn("https://mcp.example.test/mcp", files[name], name)
            self.assertIn("https://range.example.test/range", files[name], name)
            for real in hosts["mcp_base"], hosts["range_base"]:
                self.assertNotIn(real, files[name], name)

    def test_agents_md_the_readme_and_the_skill_name_both_hosted_addresses_from_hosts_json(self) -> None:
        with open(os.path.join(ROOT, "deploy", "cloudflare", "hosts.json"), encoding="utf-8") as f:
            hosts = json.load(f)
        want = {hosts["mcp_base"] + "/mcp", hosts["range_base"] + "/range"}
        built = agent_surface.build(ROOT)
        for name in ("AGENTS.md", "README.md", "skills/x402-conformance/SKILL.md"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                text = f.read()
            named = set(re.findall(r"https://[\w.-]*(?:x402conformance\.dev|workers\.dev)[^\s`)]*", text))
            if name == "README.md":   # its usage badges (XC-315) are read from the same MCP host, under /stats/badge/
                named = {u for u in named if not u.startswith(hosts["mcp_base"] + "/stats/badge/")}
            self.assertEqual(named, want, name)
            self.assertEqual(built[name], text, name)
            # another hosts.json gives other addresses, and none gives none: nothing here is typed
            other = agent_surface.with_hosted(text, {"mcp": "https://m.example.test/mcp",
                                                     "range": "https://r.example.test/range"})
            self.assertIn("https://m.example.test/mcp", other, name)
            self.assertIn("https://r.example.test/range", other, name)
            for changed in (other, agent_surface.with_hosted(text, {})):
                for url in want:
                    self.assertNotIn(url, changed, name)

    def test_without_hosts_json_the_surface_still_builds_and_names_no_hosted_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self._inputs(tmp)
            files = agent_surface.build(tmp)
        kinds = [e["kind"] for e in json.loads(files["agent/index.json"])["entry_points"]]
        self.assertIn("mcp", kinds)
        self.assertNotIn("mcp-hosted", kinds)
        self.assertNotIn("range", kinds)
        for name in ("agent/index.json", "docs/site/llms.txt"):
            self.assertNotRegex(files[name], r"workers\.dev|x402conformance\.dev|None/", name)
            self.assertNotIn("Hosted", files[name], name)

    def _inputs(self, tmp: str) -> None:
        os.symlink(os.path.join(ROOT, "src"), os.path.join(tmp, "src"))
        os.makedirs(os.path.join(tmp, "docs"))
        shutil.copy(os.path.join(ROOT, "docs", "check-ids.json"), os.path.join(tmp, "docs", "check-ids.json"))
        for rel in ("SPEC.md", "FIXES.md", "spec-snapshots"):   # the catalogue's sources (XC-324)
            os.symlink(os.path.join(ROOT, "docs", rel), os.path.join(tmp, "docs", rel))
        shutil.copytree(os.path.join(ROOT, "agent", "templates"), os.path.join(tmp, "agent", "templates"))


FOUR = "listing,data_license,testnet_only,badge"
CALL = re.compile(r"^(?P<indent> *)uses: (?:atsp-protocol/x402-conformance|\.)/\.github/workflows/conformance\.yml", re.M)


def _asked() -> dict[str, str]:
    """The permissions the called workflow's own job asks for, read from it."""
    with open(os.path.join(ROOT, ".github", "workflows", "conformance.yml"), encoding="utf-8") as f:
        job, = yaml.safe_load(f)["jobs"].values()
    return dict(job["permissions"])


def _refused_calls(text: str) -> list[int]:
    """The lines on which an example calls the reusable workflow without granting exactly what its job asks for, in the
    calling job or for the whole workflow. A called workflow can take no more than its caller grants, so GitHub refuses
    such a call before it starts. A fragment that begins inside the job must show the block too: people paste it."""
    asked, bad, lines = _asked(), [], text.split("\n")
    for m in CALL.finditer(text):
        at, indent = text.count("\n", 0, m.start()), m.group("indent")

        def inside(i: int, indent: str = indent) -> bool:
            return lines[i].startswith(indent) and not lines[i].startswith("```") or not lines[i].strip()
        first = last = at
        while first and inside(first - 1):
            first -= 1
        while last + 1 < len(lines) and inside(last + 1):
            last += 1
        granted = yaml.safe_load("\n".join(ln[len(indent):] for ln in lines[first:last + 1])).get("permissions")
        if granted is None:   # the job says nothing, so it has what the workflow grants, if the example shows that
            start = first
            while start and not lines[start - 1].startswith("```"):
                start -= 1
            top = re.search(r"^permissions:\n((?:  .*\n)+)", "\n".join(lines[start:first]) + "\n", re.M)
            granted = yaml.safe_load(top.group(1)) if top else None
        if granted != asked:
            bad.append(at + 1)
    return bad


class CiOnlyPath(unittest.TestCase):
    """XC-332: a project gets the checks in its CI and is asked for nothing else; the listing is a second pull request."""

    def setUp(self) -> None:
        self.adopt = json.loads(agent_surface.build(ROOT)["agent/adopt.json"])
        self.steps = {s["id"]: s for s in self.adopt["steps"]}
        self.templates = {n: t["content"] for n, t in self.adopt["templates"].items()}

    def test_the_first_path_is_ci_only_and_asks_no_listing_consent(self) -> None:
        order = [s.get("path") for s in self.adopt["steps"]]
        self.assertEqual(set(order), {"ci", "listing", "end"})
        self.assertEqual(order, sorted(order, key=["ci", "listing", "end"].index), "the CI path comes first, whole")
        first = [s for s in self.adopt["steps"] if s["path"] == "ci"]
        ids = [s["id"] for s in first]
        self.assertLess(ids.index("register-ci"), ids.index("wait-for-the-users-merge"))
        self.assertEqual(ids[-1], "watch-the-ci-run")
        self.assertEqual({k for s in first for k in s.get("consent", [])}, {"repo-write", "ci-run"})
        said = json.dumps(first)
        self.assertNotIn("add-topic", said)
        self.assertNotIn(FOUR, said)
        # what the user merges says so before anything else, and asks for nothing
        self.assertEqual([w["template"] for w in self.steps["register-ci"]["writes"]],
                         ["github-actions.yml", "pull-request.md"])
        body = self.templates["pull-request.md"]
        self.assertRegex(body.splitlines()[0], r"does not list your project")
        for word in ("your yes", "CC BY", "data_license", "consent line"):
            self.assertNotIn(word, body)

    def test_the_ci_only_workflow_carries_no_consent_line(self) -> None:
        text = self.templates["github-actions.yml"]
        for word in ("consent", "id-token", "attestations", "secrets", "conformance.yml@", "<ROW_SLUG>"):
            self.assertNotIn(word, text)
        doc = yaml.safe_load(text)
        self.assertEqual(doc["permissions"], {"contents": "read"})
        job, = doc["jobs"].values()
        self.assertNotIn("permissions", job)
        step = job["steps"][-1]
        tag = agent_surface.major_tag(agent_surface.tree_version())
        self.assertEqual(step["uses"], f"atsp-protocol/x402-conformance@{tag}")
        with open(os.path.join(ROOT, "action.yml"), encoding="utf-8") as f:
            self.assertLessEqual(set(step["with"]), set(yaml.safe_load(f)["inputs"]))
        self.assertEqual((step["with"]["resource-url"], step["with"]["start"]), ("<LOCAL_PAID_URL>", "<START_COMMAND>"))

    def test_the_listing_is_a_separate_path_with_its_four_consents_unchanged(self) -> None:
        listing = [s["id"] for s in self.adopt["steps"] if s["path"] == "listing"]
        self.assertEqual(listing, ["open-the-listing-pull-request", "wait-for-the-listing-merge", "read-the-default-branch",
                                   "add-the-topic", "listed"])
        opened = self.steps["open-the-listing-pull-request"]
        self.assertIn("The user asked for a public listing", opened["preconditions"][0])
        self.assertEqual([w["template"] for w in opened["writes"]], ["github-actions-listing.yml", "pull-request-listing.md"])
        # the four consents, as the pull request of 2.0.0's first form named them
        head = self.templates["pull-request-listing.md"].split("## ", 1)[0]
        self.assertTrue(head.startswith("**Merging this pull request is your yes to four things."))
        self.assertEqual(re.findall(r"^\d\. \*\*(\w+):\*\*", head, re.M), FOUR.split(","))
        self.assertIn(f"delete the consent line (`consent: {FOUR}`)", head)
        # the listing adds a job; the project keeps the checks it already has, and the call can start
        jobs = yaml.safe_load(self.templates["github-actions-listing.yml"])["jobs"]
        self.assertEqual(jobs["x402"], yaml.safe_load(self.templates["github-actions.yml"])["jobs"]["x402"])
        self.assertEqual(jobs["listing"]["with"]["consent"], FOUR)
        self.assertEqual(_refused_calls(self.templates["github-actions-listing.yml"]), [])


    def test_the_listing_branch_starts_from_the_merged_check(self) -> None:
        # the step's own git commands, in a clone that has not seen the first pull request's merge on the server
        path = ".github/workflows/x402-conformance.yml"
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
                   "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@example.invalid"}

            def git(where: str, *args: str) -> str:
                return subprocess.run(["git", *args], cwd=os.path.join(tmp, where), env=env, check=True, capture_output=True,
                                      text=True, timeout=60).stdout

            def put(where: str, template: str) -> None:
                full = os.path.join(tmp, where, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(self.templates[template])
            server = os.path.join(tmp, "server")
            scratch.init(server, "--bare", "-b", "main")
            scratch.clone(server, os.path.join(tmp, "github"))
            git("github", "switch", "-q", "-c", "main")
            git("github", "commit", "-q", "--allow-empty", "-m", "a project")
            git("github", "push", "-q", "origin", "main")
            scratch.clone(server, os.path.join(tmp, "agent"))
            put("github", "github-actions.yml")
            git("github", "add", "-A")
            git("github", "commit", "-q", "-m", "the first pull request, merged")
            git("github", "push", "-q", "origin", "main")
            step = self.steps["open-the-listing-pull-request"]
            fill = {"<LISTING_BRANCH>": "list", "<DEFAULT_BRANCH>": "main", "origin/<DEFAULT_BRANCH>": "origin/main"}
            commands = [[fill.get(a, a) for a in c[1:]] for c in step["commands"] if c[0] == "git"]
            at = [c[0] for c in commands].index("add")
            for c in commands[:at]:
                git("agent", *c)
            put("agent", "github-actions-listing.yml")
            for c in commands[at:]:
                git("agent", *c)
            git("github", "fetch", "-q", "origin")
            git("github", "merge", "-q", "--no-ff", "-m", "the listing pull request", "origin/list")   # a conflict fails here
            with open(os.path.join(tmp, "github", path), encoding="utf-8") as f:
                self.assertEqual(f.read(), self.templates["github-actions-listing.yml"])


class CallerPermissions(unittest.TestCase):
    """XC-332: every example that calls the reusable workflow can start. They could not from 1.8.0 on: nothing here
    started one as a project does, and our own end-to-end run granted what the examples left out."""

    def setUp(self) -> None:
        with open(os.path.join(ROOT, "agent", "templates", "github-actions-listing.yml"), encoding="utf-8") as f:
            self.good = f.read()
        block = re.search(r"    permissions:\n(?:      .*\n)+", self.good)
        assert block
        self.block = block.group(0)

    def test_every_example_that_calls_the_workflow_grants_what_its_job_asks_for(self) -> None:
        found = {}
        for folder in ("agent", "docs", "kits"):
            for file in our_files(os.path.join(ROOT, folder)):
                name, path = file.name, str(file)
                rel = os.path.relpath(path, ROOT)
                # records of what was once proposed, signed or run are not examples to copy
                if rel.startswith(tuple(os.path.join("docs", x) for x in ("proposals", "reports", "spike", "VV.md"))) \
                        or not name.endswith((".md", ".yml", ".txt", ".html")):
                    continue
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                if name.endswith(".html"):   # the generated page: a yaml block opens differently and doubles its lines
                    text = html.unescape(text).replace("<pre><code>yaml\n", "```\n")
                    text = re.sub(r"\n\n(?= *\S)", "\n", text)
                if CALL.search(text):
                    found[rel] = len(CALL.findall(text))
                    self.assertEqual(_refused_calls(text), [], rel)
        for name, t in json.loads(agent_surface.build(ROOT)["agent/adopt.json"])["templates"].items():
            self.assertEqual(_refused_calls(t["content"]), [], name)
        self.assertEqual(found, {"agent/templates/github-actions-listing.yml": 1, "docs/GET-LISTED.md": 3, "docs/MATRIX.md": 2,
                                 "docs/RUN-IT-YOURSELF.md": 1, "docs/site/get-listed/index.html": 3, "kits/fetch/ci.yml": 1},
                         "an example was added or lost: is it read here?")

    def test_an_example_planted_without_the_permissions_fails(self) -> None:
        self.assertEqual(_refused_calls(self.good), [])
        top = "permissions:\n  contents: read\n"
        self.assertIn(top, self.good)
        for what, text in (("no block", self.good.replace(self.block, "")),   # the workflow's own contents: read is left
                           ("no attestations", self.good.replace("      attestations: write\n", "")),
                           ("no contents", self.good.replace(self.block, self.block.replace("      contents: read\n", ""))),
                           ("write-all", self.good.replace(self.block, "    permissions: write-all\n")),
                           ("a fragment without it", "```yaml\n" + self.good[self.good.index(
                               "    uses: atsp-protocol/x402-conformance/"):] + "```\n")):
            with self.subTest(what):
                self.assertEqual(len(_refused_calls(text)), 1)
        # granted once, for the whole workflow: GitHub accepts it, so it is no fault
        whole = self.good.replace(self.block, "").replace(top, "permissions:\n" + "".join(
            f"  {k}: {v}\n" for k, v in _asked().items()))
        self.assertEqual(_refused_calls(whole), [])

    def test_the_ci_only_workflow_grants_contents_read_and_nothing_else(self) -> None:
        with open(os.path.join(ROOT, "agent", "templates", "github-actions.yml"), encoding="utf-8") as f:
            text = f.read()
        doc = yaml.safe_load(text)
        self.assertEqual(doc["permissions"], {"contents": "read"})
        self.assertFalse([j for j in doc["jobs"].values() if "permissions" in j])
        self.assertIsNone(CALL.search(text))


class AdoptFacilitator(unittest.TestCase):
    """XC-300: the CI template runs the server in the suite's container, which passes it no environment, so the
    adoption's start command names the server's own facilitator; the local probe's start command keeps its double."""

    def setUp(self) -> None:
        self.adopt = json.load(open(os.path.join(ROOT, "agent", "adopt.json"), encoding="utf-8"))
        # XC-332: only the listing job runs the server in the suite's container; the CI-only workflow starts it with the
        # probe, which does pass it X402_FACILITATOR_URL
        listing = open(os.path.join(ROOT, "agent", "templates", "github-actions-listing.yml"), encoding="utf-8").read()
        self.ci = "jobs:\n" + listing[listing.index("  listing:\n"):]

    def test_the_start_command_gives_the_server_its_own_facilitator(self) -> None:
        start = yaml.safe_load(self.ci)["jobs"]["listing"]["with"]["start"]
        self.assertEqual(start, "<CI_START_COMMAND>", "the CI template has its own start placeholder")
        desc, example = agent_surface.PLACEHOLDERS["CI_START_COMMAND"]
        self.assertIn("passes it no environment", desc)
        self.assertIn("public testnet facilitator", desc)
        self.assertRegex(example, r"^FACILITATOR_URL=https://\S+ \S")
        self.assertIn("CI_START_COMMAND", json.dumps(self.adopt["placeholders"]))

    def test_no_text_says_the_container_passes_x402_facilitator_url(self) -> None:
        self.assertNotIn("START_COMMAND>", self.ci.replace("<CI_START_COMMAND>", ""))
        self.assertNotIn("X402_FACILITATOR_URL", agent_surface.PLACEHOLDERS["CI_START_COMMAND"][0])
        self.assertNotIn("must read X402_FACILITATOR_URL", json.dumps(self.adopt))
        # the local probe does pass the double's address, and says so
        self.assertIn("X402_FACILITATOR_URL", agent_surface.PLACEHOLDERS["START_COMMAND"][0])

    def test_the_pull_request_text_names_the_servers_call_to_its_facilitator(self) -> None:
        pr = open(os.path.join(ROOT, "agent", "templates", "pull-request-listing.md"), encoding="utf-8").read()
        self.assertIn("your server itself reaches the public testnet facilitator its start command names", pr)

if __name__ == "__main__":
    unittest.main()
