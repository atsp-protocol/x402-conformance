"""XC-321: the public docs agree with the code they describe.

Every fact checked here is read from the tree: the version from src/x402conf/__init__.py, the major tag from
tools/agent_surface.major_tag, the shipped checks from docs/check-ids.json. A doc can drift and the gate fails.
"""

import importlib.util
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _agent_surface():
    spec = importlib.util.spec_from_file_location("agent_surface", ROOT / "tools" / "agent_surface.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


AS = _agent_surface()
TREE_VERSION = AS.tree_version(str(ROOT))
MAJOR = AS.major_tag(TREE_VERSION)

_catalogue = json.loads((ROOT / "docs" / "check-ids.json").read_text(encoding="utf-8"))
SHIPPED = {c["id"] for c in (_catalogue["ids"] if isinstance(_catalogue, dict) else _catalogue)}
# Words that name a shipped family's transport or topic in prose.
SHIPPED_TOPICS = ("MCP", "A2A", "discovery", "SIWX", "sign-in", "Permit2")


def _section(text: str, heading: str) -> str:
    """The body of a level-2 section, up to the next level-2 heading."""
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        raise AssertionError(f"no section {heading!r}")
    return m.group(1)


def _ids_in(text: str) -> set[str]:
    return set(re.findall(r"\b[A-Z]\d{1,2}a?\b", text))


class DocIntegrity(unittest.TestCase):
    def test_every_action_reference_equals_the_trees_major_tag(self):
        files = [ROOT / "README.md", ROOT / "AGENTS.md"]
        files += [p for p in (ROOT / "docs").rglob("*") if p.is_file() and p.suffix in (".md", ".html", ".txt", ".yml")]
        files += [p for p in (ROOT / "kits").rglob("*") if p.is_file() and p.suffix in (".md", ".yml", ".txt")]
        found = {}
        for p in files:
            for tag in re.findall(r"x402-conformance@(v\d+)", p.read_text(encoding="utf-8", errors="replace")):
                found.setdefault(tag, []).append(str(p.relative_to(ROOT)))
        self.assertTrue(found, "no Action reference at all")
        wrong = {tag: where[:3] for tag, where in found.items() if tag != MAJOR}
        self.assertEqual(wrong, {}, f"every x402-conformance@vN reference must be {MAJOR}")

    def test_the_roadmap_names_the_trees_version_as_current(self):
        text = (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
        m = re.search(r"\*\*Where it stands\.\*\* (\d+\.\d+\.\d+) is the current release", text)
        self.assertIsNotNone(m, "the ROADMAP status line names no current release")
        self.assertEqual(m.group(1), TREE_VERSION)

    def test_not_covered_names_no_shipped_check(self):
        text = (ROOT / "docs" / "COVERAGE.md").read_text(encoding="utf-8")
        section = _section(text, "Not covered")
        shipped_named = _ids_in(section) & SHIPPED
        self.assertEqual(shipped_named, set(), "Not covered names checks that ship")
        topics = [t for t in SHIPPED_TOPICS if t.lower() in section.lower()]
        self.assertEqual(topics, [], "Not covered names shipped topics")

    def test_the_threat_model_puts_no_shipped_check_out_of_scope(self):
        text = (ROOT / "docs" / "THREAT-MODEL.md").read_text(encoding="utf-8")
        section = _section(text, "Out of scope")
        self.assertEqual(_ids_in(section) & SHIPPED, set(), "Out of scope names shipped checks")
        self.assertNotIn("facilitator checks for EVM", section, "EVM facilitator checks ship (F20, F23)")

    def test_releases_and_package_manifests_agree_on_the_latest_version(self):
        manifests = [
            ROOT / "pyproject.toml",
            ROOT / "src" / "x402conf" / "__init__.py",
            ROOT / "ts" / "package.json",
            ROOT / "ts" / "mcp" / "package.json",
            ROOT / "action-dist" / "package.json",
        ]
        versions = {}
        for p in manifests:
            t = p.read_text(encoding="utf-8")
            m = re.search(r'(?:^version = "|__version__ = "|"version": ")(\d+\.\d+\.\d+)', t, re.M)
            self.assertIsNotNone(m, f"no version in {p.relative_to(ROOT)}")
            versions[str(p.relative_to(ROOT))] = m.group(1)
        self.assertEqual(set(versions.values()), {TREE_VERSION}, versions)
        releases = (ROOT / "docs" / "RELEASES.md").read_text(encoding="utf-8")
        latest = re.search(r"^\| \[(\d+\.\d+\.\d+)\]", releases, re.M)
        self.assertIsNotNone(latest)
        self.assertEqual(latest.group(1), TREE_VERSION)


if __name__ == "__main__":
    unittest.main()
