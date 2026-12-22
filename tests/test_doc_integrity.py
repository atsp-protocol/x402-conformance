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


def _named(text: str) -> set[str]:
    """The shipped checks a text names, ranges such as 'F1 to F23' and 'R11a to R11g' included; a suffixed check is
    covered by a plain range that names its number (R20a by 'R0 to R20'), or by its own plain id (R20a by 'R20')."""
    def key(i: str) -> tuple[str, int, str]:
        m = re.fullmatch(r"([A-Z])(\d+)([a-z]?)", i)
        assert m, i
        return m.group(1), int(m.group(2)), m.group(3)

    out = set()
    for first, last in re.findall(r"\b([A-Z]\d+[a-z]?) to ([A-Z]\d+[a-z]?)\b", text):
        a, b = key(first), key(last)
        for i in SHIPPED:
            f, n, s = key(i)
            letters = a[2] or b[2]
            if f == a[0] and ((letters and n == a[1] and a[2] <= s <= b[2]) or (not letters and a[1] <= n <= b[1])):
                out.add(i)
    plain = set(re.findall(r"\b[A-Z]\d+[a-z]?\b", text))
    return out | (SHIPPED & plain) | {i for i in SHIPPED if key(i)[2] and f"{key(i)[0]}{key(i)[1]}" in plain}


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

    def test_the_roadmap_status_names_every_shipped_check(self):
        status = (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8").split("\n\n")[1].replace("\n", " ")
        self.assertEqual(sorted(SHIPPED - _named(status)), [], "checks that ship and the ROADMAP status leaves out")
        self.assertEqual(_named("S0 to S2, R11a to R11c and P9") & SHIPPED, {"S0", "S1", "S2", "R11a", "R11b", "R11c", "P9"})

    def test_the_roadmap_counts_the_repositories_adoption_lists(self):
        adoption = _section((ROOT / "docs" / "ADOPTION.md").read_text(encoding="utf-8"), "Repositories running the suite in CI")
        rows = len(re.findall(r"^\| \[", adoption, re.M))
        words = {1: "One project runs the suite in its own CI", 2: "Two projects run the suite in their own CI",
                 3: "Three projects run the suite in their own CI", 4: "Four projects run the suite in their own CI"}
        text = (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8").replace("\n", " ")
        self.assertIn(words.get(rows, f"{rows} projects run the suite in their own CI"), text)

    def test_not_covered_names_no_finished_task(self):
        done = set(json.loads((ROOT / "vv" / "claims.json").read_text(encoding="utf-8"))["done"])
        section = _section((ROOT / "docs" / "COVERAGE.md").read_text(encoding="utf-8"), "Not covered")
        self.assertEqual(set(re.findall(r"XC-\d+", section)) & done, set(), "Not covered names work that is done")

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


class TestKeys(unittest.TestCase):
    def test_the_threat_model_names_where_each_test_key_comes_from(self):
        text = (ROOT / "docs" / "THREAT-MODEL.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| T7 "))
        self.assertIn("the probes make theirs in memory", row)
        self.assertIn("only the devnet runner reads its keypairs from a directory outside the repository", row)
        self.assertNotIn("throwaway keypairs from a directory", row)


SITE_HOST = "atsp-protocol.github.io"


def read_from_another_host(html: str) -> set[str]:
    """The addresses (host and first path segment) a page's inline scripts name on a host other than the site's own.
    The host is compared whole: a host that only begins with the site's name is another host. JSON-LD is data."""
    reads: set[str] = set()
    for attrs, code in re.findall(r"<script\b([^>]*)>(.*?)</script\b[^>]*>", html, re.S | re.I):
        if "application/ld+json" not in attrs.lower():
            reads |= set(re.findall(r"https?://([a-z0-9.-]+(?:/[a-z0-9._-]+)?)", code, re.I))
    return {r for r in reads if r.split("/", 1)[0].lower() != SITE_HOST}


class BadgeTerms(unittest.TestCase):
    def test_the_badge_terms_name_what_the_site_reads_from_another_host(self):
        terms = " ".join((ROOT / "docs" / "BADGE.md").read_text(encoding="utf-8").split())
        reads: set[str] = set()
        for page in (ROOT / "docs" / "site").rglob("*.html"):
            reads |= read_from_another_host(page.read_text(encoding="utf-8"))
        self.assertTrue(reads, "the stats page reads the hosted counters")
        own = f'<script>fetch("https://{SITE_HOST}/x402-conformance/a.json")</script>'
        self.assertEqual(read_from_another_host(own), set())
        for planted in (f'<script>fetch("https://{SITE_HOST}.evil.example/a")</script>',
                        '<script>fetch("https://evil.example/a")</script >'):
            self.assertEqual(len(read_from_another_host(planted)), 1, planted)
        for r in reads:
            self.assertIn(r, terms, "docs/BADGE.md names each address the site reads from another host")


# XC-342: a reference to this repository names it in two forms: the Action (x402-conformance@vN) and the reusable
# workflow (x402-conformance/.github/workflows/conformance.yml@vN). Each equals the tree's major tag, or names one full
# release on purpose (vN.N.N).
REFERENCE = re.compile(r"x402-conformance(/\.github/workflows/conformance\.yml)?@(v\d+(?:\.\d+)*)")


def reference_files() -> list[pathlib.Path]:
    files = [ROOT / "README.md", ROOT / "AGENTS.md"]
    files += [p for p in (ROOT / "docs").rglob("*") if p.is_file() and p.suffix in (".md", ".html", ".txt", ".yml")]
    files += [p for p in (ROOT / "kits").rglob("*") if p.is_file() and p.suffix in (".md", ".yml", ".txt")]
    return files


def wrong_references(text: str, workflow_form: bool) -> list[str]:
    """The tags of one form in a text that are neither the tree's major tag nor a full release."""
    return [tag for form, tag in REFERENCE.findall(text)
            if bool(form) == workflow_form and tag != MAJOR and not re.fullmatch(r"v\d+\.\d+\.\d+", tag)]


class WorkflowReference(unittest.TestCase):
    def test_every_reference_of_the_workflow_form_equals_the_major_tag_or_names_a_release(self):
        seen = 0
        for p in reference_files():
            text = p.read_text(encoding="utf-8", errors="replace")
            seen += sum(1 for form, _ in REFERENCE.findall(text) if form)
            for workflow_form in (True, False):
                wrong = wrong_references(text, workflow_form)
                self.assertEqual(wrong, [], f"{p.relative_to(ROOT)}: must be {MAJOR} or a release")
        self.assertTrue(seen, "no reference of the workflow's form at all")

    def test_a_planted_workflow_reference_at_another_major_tag_fails(self):
        other = "v1" if MAJOR != "v1" else "v9"
        call = "uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@"
        self.assertEqual(wrong_references(call + other, True), [other])
        self.assertEqual(wrong_references(call + other, False), [], "the Action's form is counted apart")
        self.assertEqual(wrong_references("uses: atsp-protocol/x402-conformance@" + other, False), [other])
        for fine in (MAJOR, "v1.8.0", TREE_VERSION if TREE_VERSION.startswith("v") else "v" + TREE_VERSION):
            self.assertEqual(wrong_references(call + fine, True), [], fine)
        self.assertEqual(wrong_references(call + other + ".8", True), [other + ".8"], "two numbers name no release")


# XC-351: a third form names this repository by version, the image: ghcr.io/atsp-protocol/x402-conformance:N. It is held
# like the two above: the number of the tree's major tag, or one full release (N.N.N). A release moves :N only with its
# own major, so a page that names the major before runs the release before.
IMAGE = re.compile(r"ghcr\.io/atsp-protocol/x402-conformance:(\d+(?:\.\d+)*)")


def image_files() -> list[pathlib.Path]:
    """Where a reader is told which image to run: the pages of the two forms above, the two package pages, and the
    help texts of the Python package."""
    return (reference_files() + [ROOT / "ts" / "README.md", ROOT / "ts" / "mcp" / "README.md"]
            + sorted((ROOT / "src" / "x402conf").glob("*.py")))


def wrong_images(text: str) -> list[str]:
    """The image tags in a text that are neither the number of the tree's major tag nor a full release."""
    return [tag for tag in IMAGE.findall(text) if "v" + tag != MAJOR and not re.fullmatch(r"\d+\.\d+\.\d+", tag)]


class ImageReference(unittest.TestCase):
    def test_every_image_reference_equals_the_major_tags_number_or_names_a_release(self):
        seen = 0
        for p in image_files():
            text = p.read_text(encoding="utf-8", errors="replace")
            seen += len(IMAGE.findall(text))
            self.assertEqual(wrong_images(text), [], f"{p.relative_to(ROOT)}: the image tag must be {MAJOR[1:]} or a release")
        self.assertTrue(seen, "no image reference at all")

    def test_a_planted_image_reference_at_another_major_tag_fails(self):
        other = "1" if MAJOR != "v1" else "9"
        run = "docker run --rm ghcr.io/atsp-protocol/x402-conformance:"
        self.assertEqual(wrong_images(run + other + " help"), [other])
        self.assertEqual(wrong_images(run + other + "."), [other], "a full stop after the tag is no part of it")
        self.assertEqual(wrong_images(run + other + ".8 help"), [other + ".8"], "two numbers name no release")
        for fine in (MAJOR[1:], "1.8.0", TREE_VERSION.lstrip("v")):
            self.assertEqual(wrong_images(run + fine + " help"), [], fine)
        self.assertEqual(wrong_images("docker build -t x402-conformance:ci ."), [], "a local tag is no reference")


if __name__ == "__main__":
    unittest.main()
