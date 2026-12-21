"""The agent surface: the generated files are current, and the adoption workflow is executable and consent-gated."""

from __future__ import annotations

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
                self.assertNotIn("consent", s, s["id"])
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
        doc = yaml.safe_load(self.adopt["templates"]["github-actions.yml"]["content"])
        job = doc["jobs"]["x402"]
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
        paths = [self.index["machine_readable"]["adoption_workflow"], self.index["machine_readable"]["check_catalog"],
                 self.index["machine_readable"]["llms_txt"], self.index["machine_readable"]["agents_md"]]
        paths += list(self.index["machine_readable"]["templates"].values())
        paths += list(self.index["machine_readable"]["schemas"].values())
        for path in paths:
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)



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
        body = self.adopt["templates"]["pull-request.md"]["content"]
        head = body.split("## ", 1)[0]  # everything before the first section heading
        for word in ("listing", "data_license", "testnet_only", "badge", "CC BY 4.0", "testnet"):
            self.assertIn(word, head)
        self.assertIn("delete the consent line", body.splitlines()[0])
        writes = [w["template"] for w in self.steps["register-ci"]["writes"]]
        self.assertIn("pull-request.md", writes)

    def test_the_topic_comes_after_who_merged_and_the_default_branch_read(self) -> None:
        ids = [s["id"] for s in self.adopt["steps"]]
        before = " ".join(" ".join(c) for s in self.adopt["steps"][:ids.index("add-the-topic")] for c in s.get("commands", []))
        self.assertIn("mergedBy", before)
        self.assertIn(".github/workflows/x402-conformance.yml", before)
        self.assertIn("--add-topic", " ".join(" ".join(c) for c in self.steps["add-the-topic"]["commands"]))

    def test_llms_names_no_star_and_states_the_release_count(self) -> None:
        with open(os.path.join(ROOT, "docs", "site", "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        self.assertEqual([ln for ln in llms.splitlines() if re.search(r"(?i)\bstar", ln)], [])
        self.assertRegex(llms, r"[0-9]+ checks released")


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


class AdoptFacilitator(unittest.TestCase):
    """XC-300: the CI template runs the server in the suite's container, which passes it no environment, so the
    adoption's start command names the server's own facilitator; the local probe's start command keeps its double."""

    def setUp(self) -> None:
        self.adopt = json.load(open(os.path.join(ROOT, "agent", "adopt.json"), encoding="utf-8"))
        self.ci = open(os.path.join(ROOT, "agent", "templates", "github-actions.yml"), encoding="utf-8").read()

    def test_the_start_command_gives_the_server_its_own_facilitator(self) -> None:
        start = yaml.safe_load(self.ci)["jobs"]["x402"]["with"]["start"]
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
        pr = open(os.path.join(ROOT, "agent", "templates", "pull-request.md"), encoding="utf-8").read()
        self.assertIn("your server itself reaches the public testnet facilitator its start command names", pr)

if __name__ == "__main__":
    unittest.main()
