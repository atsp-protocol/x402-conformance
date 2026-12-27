"""XC-321: the public docs agree with the code they describe.

Every fact checked here is read from the tree: the version from src/x402conf/__init__.py, the major tag from
tools/agent_surface.major_tag, the shipped checks from docs/check-ids.json. A doc can drift and the gate fails.
"""

import importlib.util
import json
import pathlib
import re
import unittest

from tests.our_files import our_files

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
        files += [p for p in our_files(ROOT / "docs") if p.suffix in (".md", ".html", ".txt", ".yml")]
        files += [p for p in our_files(ROOT / "kits") if p.suffix in (".md", ".yml", ".txt")]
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
        self.assertNotRegex(text[m.start():m.end() + 40], r"\d{4}-\d\d-\d\d", "its day stands in RELEASES.md alone")
        self.assertEqual(m.group(1), TREE_VERSION)

    def test_the_list_of_known_faults_is_no_older_than_the_release_it_ships_with(self):
        day = re.search(rf"(?m)^## {re.escape(TREE_VERSION)} \((\d{{4}}-\d\d-\d\d)\)$",
                        (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIsNotNone(day, "CHANGELOG.md has no day for this version")
        listed = json.loads((ROOT / "docs" / "known-faults.json").read_text(encoding="utf-8"))["date"]
        self.assertGreaterEqual(listed, day.group(1), "every report tells its reader the day of the list")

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
    files += [p for p in our_files(ROOT / "docs") if p.suffix in (".md", ".html", ".txt", ".yml")]
    files += [p for p in our_files(ROOT / "kits") if p.suffix in (".md", ".yml", ".txt")]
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


# XC-342, as amended on 22 Dec 2026: the same repository is named by version in three more forms, and each is held like
# the two above, to the tree's major tag or to one full release.
#   the image                    ghcr.io/atsp-protocol/x402-conformance:N (a release moves :N only with its own major,
#                                so a page that names the major before runs the release before)
#   the tag alone in backticks   `@vN`, as a page writes it once it has named the Action
#   a file read at a tag         raw.githubusercontent.com/atsp-protocol/x402-conformance/vN/..., and a blob, tree or raw
#                                address of github.com at a tag
# They are read where a reader is told what to run: the pages of the two forms above, the two package pages, the help
# texts of the Python package and the GitLab template.
IMAGE = re.compile(r"ghcr\.io/atsp-protocol/x402-conformance:(\d+(?:\.\d+)*)")
BARE = re.compile(r"`@(v\d+(?:\.\d+)*)`")
FILE_AT = re.compile(r"(?:raw\.githubusercontent\.com/atsp-protocol/x402-conformance"
                     r"|github\.com/atsp-protocol/x402-conformance/(?:blob|tree|raw))/(v\d+(?:\.\d+)*)/")
GITLAB_TEMPLATE = ROOT / "ts" / "ci" / "gitlab" / "x402-conformance.gitlab-ci.yml"
# The release history is left out for the tag alone: its notes name the tags of their own time, and say on purpose what
# a caller of the major tag before gets.
HISTORY = ROOT / "docs" / "RELEASES.md"


def version_files() -> list[pathlib.Path]:
    return (reference_files() + [ROOT / "ts" / "README.md", ROOT / "ts" / "mcp" / "README.md"]
            + sorted((ROOT / "src" / "x402conf").glob("*.py")) + [GITLAB_TEMPLATE])


def not_this_major(tags: list[str]) -> list[str]:
    """The tags (vN, vN.N, ...) that are neither the tree's major tag nor a full release."""
    return [tag for tag in tags if tag != MAJOR and not re.fullmatch(r"v\d+\.\d+\.\d+", tag)]


def wrong_images(text: str) -> list[str]:
    return [tag[1:] for tag in not_this_major(["v" + n for n in IMAGE.findall(text)])]


def wrong_bare_tags(text: str) -> list[str]:
    return not_this_major(BARE.findall(text))


def wrong_file_addresses(text: str) -> list[str]:
    return not_this_major(FILE_AT.findall(text))


class OtherForms(unittest.TestCase):
    def held(self, form: "re.Pattern[str]", wrong, files: list[pathlib.Path], what: str) -> None:
        seen = 0
        for p in files:
            self.assertTrue(p.is_file(), p)
            text = p.read_text(encoding="utf-8", errors="replace")
            seen += len(form.findall(text))
            self.assertEqual(wrong(text), [], f"{p.relative_to(ROOT)}: {what} must be at {MAJOR} or a release")
        self.assertTrue(seen, f"no {what} at all")


class ImageReference(OtherForms):
    def test_every_image_reference_equals_the_major_tags_number_or_names_a_release(self):
        self.held(IMAGE, wrong_images, version_files(), "the image's tag")
        self.assertIn(f":{MAJOR[1:]}\n", GITLAB_TEMPLATE.read_text(encoding="utf-8"), "the template's own image")

    def test_a_planted_image_reference_at_another_major_tag_fails(self):
        other = "1" if MAJOR != "v1" else "9"
        run = "docker run --rm ghcr.io/atsp-protocol/x402-conformance:"
        self.assertEqual(wrong_images(run + other + " help"), [other])
        self.assertEqual(wrong_images(run + other + "."), [other], "a full stop after the tag is no part of it")
        self.assertEqual(wrong_images(run + other + ".8 help"), [other + ".8"], "two numbers name no release")
        for fine in (MAJOR[1:], "1.8.0", TREE_VERSION.lstrip("v")):
            self.assertEqual(wrong_images(run + fine + " help"), [], fine)
        self.assertEqual(wrong_images("docker build -t x402-conformance:ci ."), [], "a local tag is no reference")


class BareTag(OtherForms):
    def test_every_tag_written_alone_equals_the_major_tag_or_names_a_release(self):
        self.assertIn(HISTORY, version_files(), "the release history is no longer where this test leaves it out")
        self.held(BARE, wrong_bare_tags, [p for p in version_files() if p != HISTORY], "a tag written alone")

    def test_a_planted_tag_alone_at_another_major_fails(self):
        other = "v1" if MAJOR != "v1" else "v9"
        self.assertEqual(wrong_bare_tags(f"pin a release or follow `@{other}`;"), [other])
        self.assertEqual(wrong_bare_tags(f"follow `@{other}.8`"), [other + ".8"], "two numbers name no release")
        for fine in (MAJOR, "v1.8.0", TREE_VERSION if TREE_VERSION.startswith("v") else "v" + TREE_VERSION):
            self.assertEqual(wrong_bare_tags(f"follow `@{fine}`"), [], fine)
        self.assertEqual(wrong_bare_tags("made with `@main`, and mail me @v1"), [], "a branch, and no backticks")


class FileAtATag(OtherForms):
    def test_every_file_read_at_a_tag_is_read_at_the_major_tag_or_a_release(self):
        self.held(FILE_AT, wrong_file_addresses, version_files(), "the address of a file read at a tag")
        # the template and the line that includes it name the same tag, so no reader gets one release's template
        # with another's image
        using = (ROOT / "docs" / "USING.md").read_text(encoding="utf-8")
        at = f"raw.githubusercontent.com/atsp-protocol/x402-conformance/{MAJOR}/ts/ci/gitlab/{GITLAB_TEMPLATE.name}"
        self.assertIn(at, using, "the guide's include line")
        self.assertIn(at, GITLAB_TEMPLATE.read_text(encoding="utf-8"), "the template's own address")

    def test_a_planted_file_address_at_another_major_tag_fails(self):
        other = "v1" if MAJOR != "v1" else "v9"
        raw = "  - remote: https://raw.githubusercontent.com/atsp-protocol/x402-conformance/"
        self.assertEqual(wrong_file_addresses(raw + other + "/ts/ci/gitlab/t.yml"), [other])
        self.assertEqual(wrong_file_addresses(raw + other + ".8/ts/ci/gitlab/t.yml"), [other + ".8"])
        blob = "https://github.com/atsp-protocol/x402-conformance/blob/"
        self.assertEqual(wrong_file_addresses(blob + other + "/docs/USING.md"), [other])
        for fine in (MAJOR, "v1.8.0", "main"):
            self.assertEqual(wrong_file_addresses(raw + fine + "/ts/ci/gitlab/t.yml"), [], fine)
            self.assertEqual(wrong_file_addresses(blob + fine + "/docs/USING.md"), [], fine)
        self.assertEqual(wrong_file_addresses("https://example.com/x402-conformance/" + other + "/a"), [], "another host")


# The README's family table names every check of the catalogue, family by family. On 22 Dec 2026 a merge of slices that
# each added an id to one row kept one side, and the P, F and R rows lost nine ids while every test passed.
FAMILY_ROW = re.compile(r"^\| ([A-Z]) \| [^|]+ \| ([A-Za-z0-9, ]+) \|\s*$", re.M)


def family_rows(text: str) -> dict[str, list[str]]:
    return {letter: [i.strip() for i in ids.split(",")] for letter, ids in FAMILY_ROW.findall(text)}


def family_problems(text: str, catalogue: list[str]) -> list[str]:
    """Where the table and the catalogue differ: a family with no row, an id a row lacks, an id no check has."""
    rows, out = family_rows(text), []
    want: dict[str, list[str]] = {}
    for cid in catalogue:
        want.setdefault(cid[0], []).append(cid)
    for letter in sorted(set(want) | set(rows)):
        have = rows.get(letter)
        if have is None:
            out.append(f"{letter}: the catalogue has this family and the table has no row for it")
            continue
        lacks = [i for i in want.get(letter, []) if i not in have]
        extra = [i for i in have if i not in want.get(letter, [])]
        twice = sorted({i for i in have if have.count(i) > 1})
        out += [f"{letter}: the row lacks {', '.join(lacks)}"] if lacks else []
        out += [f"{letter}: the row names {', '.join(extra)}, which no check has"] if extra else []
        out += [f"{letter}: the row names {', '.join(twice)} twice"] if twice else []
    return out


class FamilyTable(unittest.TestCase):
    def catalogue(self) -> list[str]:
        spec = importlib.util.spec_from_file_location("x402conf_spec_for_readme", ROOT / "src" / "x402conf" / "spec.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return list(mod.CATALOG)

    def test_the_readme_family_table_names_exactly_the_catalogues_checks(self):
        ids = self.catalogue()
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(family_problems(text, ids), [])
        self.assertEqual(sum(len(v) for v in family_rows(text).values()), len(ids))

    def test_a_row_that_lost_an_id_in_a_merge_fails(self):
        ids = ["P1", "P2", "P11", "F3", "F3a", "R1"]
        table = "| P | a paid URL | P1, P2, P11 |\n| F | facilitator | F3, F3a |\n| R | resource server | R1 |\n"
        self.assertEqual(family_problems(table, ids), [])
        self.assertEqual(family_problems(table.replace(", P11", ""), ids), ["P: the row lacks P11"])
        self.assertEqual(family_problems(table.replace("F3, F3a", "F3"), ids), ["F: the row lacks F3a"])
        self.assertEqual(family_problems(table.replace("| R1 |", "| R1, R99 |"), ids),
                         ["R: the row names R99, which no check has"])
        self.assertEqual(family_problems(table.replace("P1, P2", "P1, P1, P2"), ids), ["P: the row names P1 twice"])
        self.assertEqual(family_problems(table.replace("| R | resource server | R1 |\n", ""), ids),
                         ["R: the catalogue has this family and the table has no row for it"])


if __name__ == "__main__":
    unittest.main()
