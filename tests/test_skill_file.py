"""XC-382: skills/x402-conformance/SKILL.md keeps to the Agent Skills format and names nothing that does not exist."""
import argparse
import json
import re
import shlex
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import agent_surface  # noqa: E402
from x402conf import __version__, cli, spec  # noqa: E402

SKILL = ROOT / agent_surface.SKILL_FILE


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def ts_cli() -> tuple[set, set]:
    """The commands and options of x402-conformance-svm, from the lists its own parser uses."""
    code = read("ts/src/cli.ts")
    listed = re.search(r"export const COMMANDS = \[(.*?)\]", read("ts/src/commands.ts")).group(1)
    commands = set(re.findall(r'"([a-z0-9-]+)"', listed))
    lists = re.findall(r"const (?:FLAGS|BOOL) = new Set\(\[(.*?)\]\)", code, re.S) + re.findall(r"FLAGS\.add\((.*?)\)", code)
    lists += re.findall(r'\[((?:"--[a-z-]+",? ?)+)\]\.includes\(argv\[i\]\)', code)
    lists += re.findall(r'argv\.includes\(("--(?:help|version)")\)', code)
    return commands | {"demo"}, set(re.findall(r'"(--[a-z-]+)"', " ".join(lists)))


def python_cli() -> dict:
    """Each command of x402conf with its options, from its own parser. The key "" holds the options before a command."""
    top = cli.parser()
    out = {"": {o for a in top._actions for o in a.option_strings}}
    for action in top._actions:
        if isinstance(action, argparse._SubParsersAction):
            out.update({name: {o for a in p._actions for o in a.option_strings} for name, p in action.choices.items()})
    return out


def command_problems(text: str) -> list:
    """What a text calls that isn't there: every inline command of ours in it, and the MCP server's config."""
    problems = []
    commands, options = ts_cli()
    ours = python_cli()
    names = {json.loads(read(p))["name"] for p in ("ts/package.json", "ts/mcp/package.json")}
    for code in re.findall(r"`((?:npx|pipx|x402conf|x402conf-svm) [^`]+)`", text):
        argv = shlex.split(code)
        if argv[:2] == ["npx", "-y"]:
            package, rest = argv[2], argv[3:]
            if package not in names:
                problems.append(f"no package of ours: {package}")
                continue
        elif argv[:4] == ["pipx", "run", "--spec", "x402-conformance"] and argv[4] == "x402conf":
            package, rest = "x402conf", argv[5:]
        elif argv[0] == "x402conf":
            package, rest = "x402conf", argv[1:]
        else:
            problems.append(f"not a way to start a command of ours: {code}")
            continue
        command = rest[0] if rest and not rest[0].startswith("-") else ""
        known = ours if package == "x402conf" else {name: options for name in commands | {""}}
        if command not in known:
            problems.append(f"{package} has no command {command}")
            continue
        problems += [f"{package} {command} has no option {o}" for o in rest if o.startswith("--") and o not in known[command]]
    for config in re.findall(r"`(\{ \"mcpServers\".*?\})`", text):
        for server in json.loads(config)["mcpServers"].values():
            if server["command"] != "npx" or server["args"][-1] not in names:
                problems.append(f"no server of ours: {server}")
    return problems


class Skill(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SKILL.read_text(encoding="utf-8")
        self.front, self.body = self.text.removeprefix("---\n").split("\n---\n", 1)

    def test_the_front_matter_keeps_to_the_formats_rules_and_carries_the_licence_and_the_version(self) -> None:
        self.assertTrue(self.text.startswith("---\n"))
        fields = dict(re.findall(r"^([a-z-]+): ?(.*)$", self.front, re.M))
        self.assertEqual(set(fields), {"name", "description", "license", "metadata"})
        self.assertEqual(fields["name"], SKILL.parent.name)
        self.assertRegex(fields["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(fields["name"]), 64)
        self.assertTrue(0 < len(fields["description"]) <= 1024)
        self.assertIn("Use ", fields["description"], "it says when to use it")
        self.assertNotRegex(fields["description"], r": | #", "a plain YAML value")
        self.assertEqual(fields["license"], json.loads(read("ts/package.json"))["license"])
        self.assertEqual(re.findall(r"^  (\w+): (.*)$", self.front, re.M), [("version", f'"{__version__}"')])

    def test_every_command_and_option_it_names_exists_in_the_cli(self) -> None:
        self.assertGreaterEqual(len(re.findall(r"`(?:npx|pipx) [^`]+`", self.body)), 3)
        self.assertEqual(command_problems(self.body), [])

    def test_every_tool_hosted_tool_address_and_check_id_it_names_exists(self) -> None:
        tools = read("ts/mcp/src/tools.ts")
        real = set(re.findall(r'name: "(x402_[a-z_]+)"', tools)) | set(re.findall(r'ADOPT_TOOL = "(x402_[a-z_]+)"',
                                                                                 read("ts/mcp/src/adopt.ts")))
        self.assertLessEqual(set(re.findall(r"x402_[a-z_]+", self.body)), real)
        # the hosted server's tools: the list the hosted build registers, without the demo, as tests/test_stats.py reads it
        listed = re.search(r"export const AGENT_TOOLS[^=]*= \[(.*?)\]", tools, re.S).group(1)
        names = dict(re.findall(r'export const (\w+Tool)\b[^=]*= \{\s*name: "(x402_[a-z_]+)"', tools))
        hosted = {names[c] for c in re.findall(r"\w+Tool\b", listed)} - {"x402_demo"}
        said = self.body[self.body.index("With nothing to install"):self.body.index("Without MCP")]
        self.assertEqual(set(re.findall(r"x402_[a-z_]+", said)), hosted)
        hosts = json.loads(read("deploy/cloudflare/hosts.json"))
        files = ("agent/index.json", "agent/adopt.json", "agent/catalog.json", "llms.txt")
        served = {f"{agent_surface.SITE}/{f}" for f in files}
        for url in set(re.findall(r"https?://[^\s`<>)]+", self.body)):
            self.assertIn(url, served | {hosts["mcp_base"] + "/mcp", hosts["range_base"] + "/range"})
        for check in re.findall(r"\b([A-Z]\d+[a-z]?)\b", self.body):
            self.assertIn(check, spec.CATALOG)

    def test_a_planted_command_that_does_not_exist_fails(self) -> None:
        for planted, says in {"`npx -y x402-conformance-svm scan`": "has no command scan",
                              "`npx -y x402-conformance-svm resource --address x`": "has no option --address",
                              "`npx -y x402-conformance-tool demo`": "no package of ours",
                              "`pipx run --spec x402-conformance x402conf resource --deep x`": "has no option --deep",
                              "`x402conf resorce x`": "has no command resorce",
                              "`pipx run x402-conformance`": "not a way to start"}.items():
            found = command_problems(self.body + planted)
            self.assertEqual(len(found), 1, planted)
            self.assertIn(says, found[0])

    def test_the_four_pages_name_the_install_command_and_say_that_the_installer_reports_installs(self) -> None:
        command = "npx skills add atsp-protocol/x402-conformance"
        self.assertEqual(agent_surface.SKILL_INSTALL, command)
        for said in ("another party's program", "reports each install to its maker", "`DISABLE_TELEMETRY=1` to turn that off",
                     "turns off its security audits as well"):
            self.assertIn(said, agent_surface.SKILL_TEXT)
        built = agent_surface.build(str(ROOT))
        for page in ("README.md", "docs/USING.md", "AGENTS.md", "docs/site/llms.txt"):
            text = read(page)
            self.assertEqual(text.count(agent_surface.SKILL_TEXT), 1, page)
            self.assertEqual(text.count("skills add"), 1, f"{page}: one source")
            self.assertEqual(built[page], text, page)
        # a page that types its own is written over
        self.assertIn(command, agent_surface.with_skill("<!-- skill -->npx other<!-- /skill -->"))
        # and nothing here runs the installer
        for path in [*(ROOT / ".github").rglob("*.yml"), *(ROOT / "tools").glob("*.sh")]:
            self.assertNotIn("skills add", path.read_text(encoding="utf-8"), str(path))


if __name__ == "__main__":
    unittest.main()
