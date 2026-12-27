#!/usr/bin/env python3
"""XC-480: the pages name nothing that the published release lacks, and a correction reaches them at once.

    python3 tools/pages_match_release.py --check
        hold the pages of this tree against the latest release tag: a command, option, Action input or check that a page names
        and the release lacks needs the words 'from the next release' beside it. Exit 1 names each one that hasn't
    python3 tools/pages_match_release.py --build docs/site
        the site as it is published. docs/site holds this tree's site (the steps of .github/workflows/pages.yml made it). It
        moves to main/, named as unreleased, and the site of the latest release tag takes its place
    python3 tools/pages_match_release.py --correct ID --day YYYY-MM-DD
        write the text that docs/FIXES.md has for ID today into docs/corrections.json, for the latest release
    python3 tools/pages_match_release.py --live [--release vX.Y.Z]
        after a release: read the published pages, ask for each address of ours they name, and run each command they show with
        the published packages, against stand-ins on 127.0.0.1

WHAT OF THIS TREE REACHES THE PUBLISHED PAGES, and nothing else does:
  - the known faults of that release (docs/known-faults.json), on top of the pages;
  - a fix text that docs/corrections.json holds for that release, in place of the old one and marked with its day;
  - ROWS: what projects have put there and the site promises to show at once: the matrix, the badges with the two counts, and
    the history of the adoption numbers.
Every page that a program writes is written by the program of the tree it comes from.

/fixes/<version>/ is the page of a release's own fix texts, for every release from 2.1.0 on: a released build's results link
to it (src/x402conf/fix_page.py). tools/fix_pages.py of this tree writes it from the text at the tag, with that release's
corrections in their place and its known faults on top. So a result that somebody kept leads to a text of its own release, and
that text can be corrected.

While pyproject.toml's version is newer than every tag, this tree IS the next release: its pages go out with its tag, so they
are held against this tree, and the words 'from the next release' have to be gone."""
from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from collections.abc import Callable, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_surface as A  # noqa: E402
import check_ids as I  # noqa: E402
import first_steps as F  # noqa: E402
import fix_pages as X  # noqa: E402
import interdeps as D  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://atsp-protocol.github.io/x402-conformance"
README = "https://raw.githubusercontent.com/atsp-protocol/x402-conformance"
WORDS = "from the next release"
NEAR = 160   # letters between a name and the words, at most
FAULTS, CORRECTIONS = "docs/known-faults.json", "docs/corrections.json"
FEW = 5      # known faults that stand open at the head of a page; more are folded, with the address of their own page
CORRECTIONS_SCHEMA = "x402-conformance.corrections/1"
ROWS = ("matrix", "badge", "adoption/history.jsonl")   # below docs/site: tests hold it against what the row workflows commit
MATRIX = "docs/site/matrix/index.html"
FROM_FIXES = ("tools/agent_surface.py",)               # the programs that write a page of the site from docs/FIXES.md
PAGES = ("README.md", "AGENTS.md", "ts/README.md", "skills/x402-conformance/SKILL.md", "docs/site/llms.txt", "docs/USING.md",
         "docs/GUIDE.md", "docs/RUN-IT-YOURSELF.md", "docs/GET-LISTED.md", "docs/FIXES.md", "agent/index.json",
         "agent/adopt.json", "agent/adopt-2.json")
COMMANDS = "ts/src/commands.ts"   # the Node program's commands since 2.2.0; before, they stood in cli.ts
SOURCES = ("src/x402conf/spec.py", "src/x402conf/cli.py", "src/x402conf/facilitator_command.py",
           "src/x402conf/devnet/runner.py", "src/x402conf/parity/runner.py", "src/x402conf/pytest_plugin.py", "ts/src/cli.ts",
           "action.yml", COMMANDS)
TOOL = re.compile(r"(?<![\w./-])(?:x402conf-svm|x402-conformance-svm(?:@[\w.]+)?|x402conf)(?![\w./-])")
Json = dict[str, Any]


class Stop(Exception):
    """The site is not built, and the one before it stays up."""


# ---------------- the two trees ----------------
def latest(root: Path) -> str:
    tags = I.release_tags(str(root))
    if not tags:
        raise Stop("no release tag in this clone: fetch the tags (git fetch --tags) and run again")
    return tags[-1]


def export(root: Path, tag: str, dest: Path) -> Path:
    """The whole tree of a tag, as files."""
    packed = dest.with_suffix(".tar")
    dest.mkdir()
    subprocess.run(["git", "-C", str(root), "archive", "-o", str(packed), tag], check=True)
    subprocess.run(["tar", "-xf", str(packed), "-C", str(dest)], check=True)
    packed.unlink()
    return dest


def names(root: Path) -> dict[str, set[str]]:
    """What a tree has: 'command x402conf watch', 'option x402conf --state', 'input start', 'check R14', by kind."""
    ts = D.read(str(root), "ts/src/cli.ts")
    if (root / COMMANDS).exists():
        ts += D.read(str(root), COMMANDS)
    listed = re.findall(r'\[("probe", "resource", .*?)\]', ts, re.S)
    behind = re.findall(r"const BEHIND = \[(.*?)\]", ts, re.S)
    alone = re.findall(r'argv\[[02]\] === ("[\w-]+")', ts)
    parsers = "".join(D.read(str(root), f"src/x402conf/{f}.py") for f in ("cli", "facilitator_command"))
    commands = {f"x402conf {c}" for c in re.findall(r'add_parser\(\s*"([\w-]+)"', parsers)}
    commands |= {f"x402conf-svm {c}"
                 for said in (*listed, *behind, *alone)
                 for c in re.findall(r'"([\w-]+)"', said)}
    out = {
        "command": commands,
        "option": {f"{tool} {flag}" for tool, flags in D.code_flags(str(root)).items() for flag in flags}
                  | {"x402conf --version", "x402conf-svm --version"}
                  | {c for c in commands if " --" in c},   # one that stands alone, in a command's place
        "input": set(D.action_inputs(str(root))),
        "check": set(D.catalog(str(root))),
    }
    empty = [kind for kind, have in out.items() if not have]
    if empty or not listed:
        raise Stop(f"{root}: no {', '.join(empty) or 'command of the Node program'} could be read")
    return out


# ---------------- what a page says ----------------
class Unit:
    """A paragraph, a list item, a table row, a line of code or a JSON text: `code` is the part that is code."""

    def __init__(self, text: str, code: bool = False) -> None:
        self.text = " ".join(text.split())
        self.whole = code
        self.code = [self.text] if code else re.findall(r"`+([^`]+)`+", self.text)


def _markdown(text: str) -> Iterator[Unit]:
    part: list[str] = []
    fenced = False
    line_of_code = ""
    for line in [*text.split("\n"), ""]:
        fence = re.match(r"\s*(?:```|~~~)", line)
        if fenced and not fence:
            line_of_code += line.rstrip("\\") if line.endswith("\\") else line
            if not line.endswith("\\"):
                yield Unit(line_of_code, code=True)
                line_of_code = ""
            continue
        if fence or not line.strip() or re.match(r"\s*(?:[-*] |\d+\. |\||#)", line):
            if part:
                yield Unit("\n".join(part))
            part = []
        if fence:
            fenced = not fenced
        elif line.strip():
            part.append(line)


def _html(text: str) -> str:
    """A page as the Markdown it could have been: code in backticks, blocks on lines of their own."""
    text = re.sub(r"(?s)<(style|script)\b.*?</\1>|<!--.*?-->|<head>.*?</head>", "", text)
    text = re.sub(r"(?s)<pre[^>]*>(.*?)</pre>", lambda m: "\n\n```\n" + re.sub(r"<[^>]+>", "", m[1]) + "\n```\n\n", text)
    text = re.sub(r"</?code[^>]*>", "`", text)
    text = re.sub(r"(?i)</?(?:p|li|tr|h\d|div|ul|ol|table|summary|details|main|nav|br|footer)\b[^>]*>", "\n\n", text)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


def _json(value: Any) -> Iterator[Unit]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _json(v)
    elif isinstance(value, list):
        if value and all(isinstance(v, str) for v in value) and any(TOOL.fullmatch(v) for v in value):
            yield Unit(" ".join(shlex.quote(v) for v in value), code=True)   # an argv
        else:
            for v in value:
                yield from _json(v)
    elif isinstance(value, str):
        yield from _markdown(value) if "\n" in value else [Unit(value)]


def units(path: str, text: str) -> list[Unit]:
    if path.endswith(".json"):
        return list(_json(json.loads(text)))
    if path.endswith((".yml", ".yaml")):
        return [Unit(line, code=True) for line in text.split("\n")]
    return list(_markdown(_html(text) if path.endswith(".html") else text))


def pages(root: Path) -> dict[str, str]:
    found = [*PAGES, *sorted(p.relative_to(root).as_posix() for p in (root / "docs/site").rglob("*.html")),
             *sorted(p.relative_to(root).as_posix() for p in (root / "agent/templates").glob("*"))]
    return {p: (root / p).read_text(encoding="utf-8") for p in found if (root / p).is_file()}


def named(unit: Unit, tree: dict[str, set[str]], release: dict[str, set[str]]) -> Iterator[tuple[str, str, int]]:
    """(kind, name, place) of all that this unit names and the release lacks."""
    text = unit.text
    for m in D.ID.finditer(text):
        if m[1] in tree["check"] - release["check"]:
            yield "check", m[1], m.start()
    for m in D.RANGE.finditer(text):
        for c in sorted(D.check_ids_in(m[0]) & tree["check"] - release["check"]):
            yield "check", c, m.start()
    for m in re.finditer(r"(?<![\w-])([a-z][a-z0-9-]+)(?:`|:(?=\s|$))", text):   # an input of the Action, as code or as a key
        if m[1] in tree["input"] - release["input"] and (unit.whole or text[m.start() - 1:m.start()] == "`"):
            yield "input", m[1], m.start()
    # a command line of ours: every option on it, and the word after the program
    for said in unit.code if unit.code else [text]:
        at = text.find(said)
        for m in TOOL.finditer(said):
            tool = "x402conf" if m[0] == "x402conf" else "x402conf-svm"
            rest = re.split(r"&&|\|\||[;|`]", said[m.end():])[0]
            word = re.match(r"\s+([a-z][a-z0-9-]*)(?![\w./:-])", rest)
            if word and f"{tool} {word[1]}" not in release["command"] and (unit.code or f"{tool} {word[1]}" in tree["command"]):
                yield "command", f"{tool} {word[1]}", at + m.start()
            for f in D.FLAG.finditer(rest):
                if f"{tool} {f[1]}" not in release["option"]:
                    yield "option", f"{tool} {f[1]}", at + m.end() + f.start()
    # and an option named by itself
    fresh = {o.split(" ", 1)[1]: o for o in sorted(tree["option"] - release["option"])}
    old = {o.split(" ", 1)[1] for o in release["option"]}
    for f in D.FLAG.finditer(text):
        if f[1] in fresh and f[1] not in old:
            yield "option", fresh[f[1]], f.start()


def unmarked(path: str, text: str, tree: dict[str, set[str]], release: dict[str, set[str]]) -> list[str]:
    out: list[str] = []
    own = ""   # in docs/FIXES.md: the check whose section says at its head that it is new; its name is free there
    for unit in units(path, text):
        said = [m.start() for m in re.finditer(WORDS, unit.text)]
        lacks = list(dict.fromkeys(named(unit, tree, release)))
        head = re.match(r"## (\w+)", unit.text)
        if head:
            own = head[1] if said else ""
        for kind, name, at in lacks:
            if (kind, name) != ("check", own) and not any(unit.whole or abs(s - at) <= NEAR for s in said):
                out.append(f"{path}: the {kind} {name} is in no release yet, and '{WORDS}' doesn't stand beside it")
        if said and not lacks:
            out.append(f"{path}: '{WORDS}' stands beside nothing that the release lacks: {unit.text[:80]}")
    return list(dict.fromkeys(out))


def with_words(page: str, release: dict[str, set[str]]) -> str:
    """The matrix page as it is published. It lists every check of main under each project, with 'not_run' for a new one."""
    return re.sub(r"<li>(\w+): not_run</li>",
                  lambda m: m[0] if m[1] in release["check"] else f"<li>{m[1]}: not_run, {WORDS}</li>", page)


def corrections(root: Path) -> list[Json]:
    if not (root / CORRECTIONS).is_file():
        return []
    doc = json.loads((root / CORRECTIONS).read_text(encoding="utf-8"))
    entries = doc.get("entries") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or doc.get("schema") != CORRECTIONS_SCHEMA:
        raise Stop(f"{CORRECTIONS}: not a list of corrections")
    for e in entries:
        good = (isinstance(e, dict) and set(e) == {"id", "release", "corrected_on", "text"}
                and all(isinstance(e[k], str) for k in ("id", "release", "corrected_on")) and isinstance(e["text"], list)
                and all(isinstance(line, str) and not line.startswith("## ") for line in e["text"]))
        if not good:
            raise Stop(f"{CORRECTIONS}: an entry has id, release, corrected_on and text (its lines), no more: {str(e)[:80]}")
        try:
            datetime.date.fromisoformat(e["corrected_on"])
        except ValueError:
            raise Stop(f"{CORRECTIONS}: {e['id']}: {e['corrected_on'][:20]} is no day") from None
        if "**How to fix it.**" not in "\n".join(e["text"]):
            raise Stop(f"{CORRECTIONS}: {e['id']}: the text has no 'How to fix it'")
    twice = [k for k in {(e["id"], e["release"]) for e in entries} if sum((e["id"], e["release"]) == k for e in entries) > 1]
    if twice:
        raise Stop(f"{CORRECTIONS}: {twice[0][0]} is there twice for {twice[0][1]}")
    return entries


def problems(root: Path) -> list[str]:
    tag = latest(root)
    tree = names(root)
    with tempfile.TemporaryDirectory() as d:
        for f in SOURCES:
            Path(d, f).parent.mkdir(parents=True, exist_ok=True)
            Path(d, f).write_text(D.read_at(str(root), tag, f), encoding="utf-8")
        released = names(Path(d))
    waits = I.pending_release(str(root), I.release_tags(str(root)))
    held = tree if waits else released
    texts = pages(root)
    if MATRIX in texts:
        texts[MATRIX] = with_words(texts[MATRIX], held)
    out = [p for path, text in texts.items() for p in unmarked(path, text, tree, held)]
    for e in corrections(root):   # it stands on the pages of that release alone
        if f"v{e['release']}" == tag:
            if e["id"] not in released["check"]:
                out.append(f"{CORRECTIONS}: {tag} has no check {e['id']}")
            out += unmarked(f"{CORRECTIONS}, {e['id']}", "\n".join(e["text"]), tree, released)
    try:   # this tree's texts, as its own release's page will show them
        X.page((root / "docs/FIXES.md").read_text(encoding="utf-8"), "next", [])
    except X.CantShow as e:
        out.append(str(e))
    for e in corrections(root):
        try:
            X.blocks("\n".join(e["text"]))
        except X.CantShow as why:
            out.append(f"{CORRECTIONS}, {e['id']} of {e['release']}: {why}")
    out += [f"{p}: a link to blob/<tag>: a page links to blob/main" for p, text in texts.items() if TAG_LINK.search(text)]
    return out


# ---------------- the site ----------------
TAG_LINK = re.compile(r"github\.com/atsp-protocol/x402-conformance/(?:blob|tree)/v\d")


def day(iso: str) -> str:
    d = datetime.date.fromisoformat(iso)
    return f"{d.day} {d:%B} {d.year}"


def with_corrections(text: str, entries: list[Json], version: str) -> str:
    """A release's own docs/FIXES.md with each text that was corrected for it in place of the old one, marked with its day."""
    for e in entries:
        if e["release"] != version:
            continue
        section = re.compile(rf"(^## {re.escape(e['id'])}[ \t]*\n).*?(?=^## |\Z)", re.S | re.M)
        body = f"*This text was corrected on {day(e['corrected_on'])}.*\n" + "\n".join(e["text"]).strip("\n") + "\n\n"
        text, n = section.subn(lambda m, body=body: m[1] + body, text)
        if n != 1:
            raise Stop(f"{CORRECTIONS}: {version} has no fix text for {e['id']}")
    return text


def corrected(tree: Path, entries: list[Json], version: str) -> None:
    """Put each corrected fix text into the release's own docs/FIXES.md and let the release's own programs write their pages."""
    path = tree / "docs/FIXES.md"
    if any(e["release"] == version for e in entries):
        path.write_text(with_corrections(path.read_text(encoding="utf-8"), entries, version), encoding="utf-8")
        for program in FROM_FIXES:
            run_of(tree, program, "--root", str(tree))


def run_of(tree: Path, program: str, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run([sys.executable, str(tree / program), *args], cwd=tree, env=env, capture_output=True, text=True)
    if p.returncode:
        raise Stop(f"the release's own {program} ended with {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}")


def known_faults(root: Path, version: str) -> list[Json]:
    if not (root / FAULTS).is_file():
        return []
    doc = json.loads((root / FAULTS).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise Stop(f"{FAULTS}: it has no entries")
    kept = ("id", "where", "only_in", "wrong", "sentence", "mended_in")   # what a reader needs of an entry
    return [{k: e[k] for k in kept if k in e} for e in doc["entries"] if version in e["releases"]]


def on_top(page: Path, title: str, lines: list[str], more: str = "") -> None:
    """A notice at the head of a page of text or HTML, above its first heading of the second rank. `more` is the address where
    the lines stand too, when they are many: then a page of HTML has them folded."""
    text = page.read_text(encoding="utf-8")
    if page.suffix == ".html":
        items = "".join(f"<li>{html.escape(x)}</li>" for x in lines)
        body = html.escape(title)
        if lines:
            link = f'<p><a href="{more}">All of them on one page</a></p>' if more else ""
            body = f"<details{'' if more else ' open'}><summary>{body}</summary>{link}<ul>{items}</ul></details>"
        note = ('<div role="note" class="release-note" style="border-left:4px solid #9a6700;padding:.4rem .9rem;margin:1rem">'
                f"{body}</div>\n")
        text, n = re.subn(r"(<body[^>]*>\n?)", lambda m: m[1] + note, text, count=1)
    else:
        note = "\n".join([f"**{title}**", *(["", *(f"- {x}" for x in lines)] if lines else [])]) + "\n\n"
        text, n = re.subn(r"(?m)^## ", lambda m: note + m[0], text, count=1)
    if n != 1:
        raise Stop(f"{page.name}: no place for a notice")
    page.write_text(text, encoding="utf-8")


def read_pages(site: Path) -> list[Path]:
    return [*sorted(site.rglob("*.html")), site / "llms.txt", site / "agent/AGENTS.md"]


def index_member(site: Path, after: str, key: str, value: Any) -> None:
    path = site / "agent/index.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    out: Json = {}
    for k, v in doc.items():
        out[k] = v
        if k == after:
            out[key] = value
    if key not in out:
        raise Stop(f"agent/index.json has no {after}")
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def with_faults(site: Path, faults: list[Json], version: str) -> None:
    if not faults:
        return
    lines = [(", ".join(f["where"]) + ": " if f.get("where") else "") + (f.get("sentence") or f["wrong"])
             + (f" Mended in {f['mended_in']}." if f.get("mended_in") else "") for f in faults]
    many = f"{F.OURS[1]}/blob/main/docs/KNOWN-FAULTS.md" if len(lines) > FEW else ""
    for page in read_pages(site):
        title = f"Known faults of version {version}: {len(lines)}"
        if many and page.name == "AGENTS.md":
            on_top(page, f"{title}. All of them on one page: {many}", [])
        else:
            on_top(page, title, lines, many)
    index = json.loads((site / "agent/index.json").read_text(encoding="utf-8"))
    index_member(site, "start_here" if "start_here" in index else "site", "known_faults", faults)   # new with 2.2.0


def unreleased(site: Path, version: str) -> None:
    """The copy of main says at its head what it is, and its two entry pages lead to its own files."""
    said = ("UNRELEASED: this copy is made from the branch main, and can name commands, options and checks that no published "
            f"package has. The pages of the published release, {version}: {SITE}/")
    for page in read_pages(site):
        on_top(page, said, [])
        if page.suffix == ".html":
            text = page.read_text(encoding="utf-8")
            page.write_text(text.replace("<head>", '<head>\n<meta name="robots" content="noindex">', 1), encoding="utf-8")
    index_member(site, "schema", "unreleased", said)
    for name, member in (("adopt.json", "stop_rules"), ("adopt-2.json", "stop_rules"), ("catalog.json", "catalogue_scope")):
        path = site / "agent" / name   # their schemas take no new member: the words go into one they have
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc[member] = [said, *doc[member]] if isinstance(doc[member], list) else f"{said} {doc[member]}"
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for page in (site / "llms.txt", site / "agent/index.json"):
        text = page.read_text(encoding="utf-8")
        page.write_text(re.sub(re.escape(SITE) + r"/(?=agent/|llms\.txt|get-listed/)", f"{SITE}/main/", text), encoding="utf-8")
    for name in ("robots.txt", "sitemap.xml"):
        (site / name).unlink(missing_ok=True)


def fix_pages(root: Path, site: Path, entries: list[Json]) -> None:
    """The fix texts of every release from 2.1.0 on. An address that a result names is never taken away."""
    known = json.loads((root / FAULTS).read_text(encoding="utf-8")) if (root / FAULTS).is_file() else {"entries": []}
    for tag in I.release_tags(str(root)):
        version = tag[1:]
        if tuple(int(n) for n in version.split(".")) < X.FIRST:
            continue
        text = with_corrections(D.read_at(str(root), tag, "docs/FIXES.md"), entries, version)
        at = site / "fixes" / version / "index.html"
        at.parent.mkdir(parents=True, exist_ok=True)
        try:
            at.write_text(X.page(text, version, X.faults_of(known, version)), encoding="utf-8")
        except X.CantShow as e:
            raise Stop(f"{version}: {e}") from None


def lay(tree: Path, site: Path) -> None:
    """A tree's own site, as the steps of pages.yml make it: docs/site, agent/ below /agent/ with AGENTS.md, the legal pages."""
    shutil.copytree(tree / "docs/site", site)
    shutil.copytree(tree / "agent", site / "agent", dirs_exist_ok=True)
    shutil.copy(tree / "AGENTS.md", site / "agent/AGENTS.md")
    run_of(tree, "tools/legal_pages.py", "--root", str(tree), "--out", str(site / "legal"))


def build(root: Path, site: Path) -> str:
    tag = latest(root)
    version = tag[1:]
    if not (site / "agent/index.json").is_file() or (site / "main").exists():
        raise Stop(f"{site} doesn't hold this tree's site: the steps before this one lay it")
    faults, entries = known_faults(root, version), corrections(root)
    with tempfile.TemporaryDirectory() as d:
        tree = export(root, tag, Path(d, "release"))
        corrected(tree, entries, version)
        done, main = Path(d, "site"), Path(d, "main")
        lay(tree, done)
        shutil.copytree(site, main)
        for rel in ROWS:
            old, new = done / rel, main / rel
            if old.is_dir():
                shutil.rmtree(old)
            old.unlink(missing_ok=True)
            if new.is_dir():
                shutil.copytree(new, old)
            elif new.is_file():
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(new, old)
        page = Path(d, MATRIX.replace("docs/", "", 1))
        if page.is_file():
            page.write_text(with_words(page.read_text(encoding="utf-8"), names(tree)), encoding="utf-8")
        with_faults(done, faults, version)
        fix_pages(root, done, entries)
        unreleased(main, version)
        shutil.copytree(main, done / "main")
        for page in done.rglob("*"):
            if page.suffix in (".html", ".txt", ".json", ".md") and TAG_LINK.search(page.read_text(encoding="utf-8")):
                raise Stop(f"{page.relative_to(done)} links to blob/<tag>")
        shutil.rmtree(site)
        shutil.copytree(done, site)
    n = sum(e["release"] == version for e in entries)
    return f"the site of {tag}, with {len(faults)} known faults and {n} corrected fix texts; this tree's site is below /main/"


def correct(root: Path, check: str, iso: str) -> None:
    section = A.fix_sections((root / "docs/FIXES.md").read_text(encoding="utf-8")).get(check)
    if section is None:
        raise Stop(f"docs/FIXES.md has no section {check}")
    try:
        X.blocks(section)
    except X.CantShow as e:
        raise Stop(str(e)) from None
    version = latest(root)[1:]
    kept = [e for e in corrections(root) if (e["id"], e["release"]) != (check, version)]
    new = {"id": check, "release": version, "corrected_on": iso, "text": section.split("\n")}
    doc = {"schema": CORRECTIONS_SCHEMA, "entries": [*kept, new]}
    (root / CORRECTIONS).write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    corrections(root)


# ---------------- after a release ----------------
SERVED = {"docs/site/index.html": "/", "docs/site/llms.txt": "/llms.txt", "docs/site/get-listed/index.html": "/get-listed/",
          "docs/site/matrix/index.html": "/matrix/", "agent/index.json": "/agent/index.json",
          "agent/adopt.json": "/agent/adopt.json", "agent/adopt-2.json": "/agent/adopt-2.json", "AGENTS.md": "/agent/AGENTS.md"}
PREFIX = re.compile(r"^(?:npx -y (x402-conformance-svm)(?:@[\w.]+)?|pipx run --spec x402-conformance(?:[=@][\w.=]+)? x402conf"
                    r"|uvx --from x402-conformance x402conf|x402conf-svm|x402conf)(?= |$)")
MCP = re.compile(r"^npx -y x402-conformance-mcp$")
HELLO = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "first-steps", "version": "1"}}}) + "\n"


def fetch(url: str) -> str:
    ask = urllib.request.Request(url, headers={"user-agent": "x402-conformance first-steps"})
    with urllib.request.urlopen(ask, timeout=30) as r:  # noqa: S310  an address of our own pages
        return str(r.read().decode("utf-8"))


def ours(texts: dict[str, str], site: str) -> list[str]:
    """Every address of ours that the pages name, once each. Another party's address is not asked for."""
    starts = (site, *F.OURS, README, "https://mcp.x402conformance.dev/", "https://range.x402conformance.dev/")
    found = [a.split("#", 1)[0].rstrip(".,;:*\\") for text in texts.values()
             for a in re.findall(r"https?://[^\s)\"'`<>\]\\]+", html.unescape(text))]
    return list(dict.fromkeys(a for a in found if a.startswith(starts) and not re.search(r"[{}$]", a)))


def shown(texts: dict[str, str]) -> list[str]:
    """Every command of ours that a page shows as code, once each, in the one form of its program."""
    out: dict[tuple[str, ...], str] = {}
    for path, text in texts.items():
        for unit in units(path, text):
            for said in unit.code:
                said = re.sub(r"\s+#.*$", "", said.strip().removeprefix("- run: ").removeprefix("$ "))
                m = PREFIX.match(said)
                if MCP.match(said):
                    out[tuple(shlex.split(said))] = said
                elif m and (unit.whole or " --" in said or "://" in said or m[0].startswith(("npx", "pipx", "uvx"))):
                    node = "svm" in m[0]
                    head = "npx -y x402-conformance-svm" if node else "pipx run --spec x402-conformance x402conf"
                    command = head + said[m.end():]
                    if said[m.end():].strip():
                        out.setdefault(tuple(shlex.split(re.sub(r"<your [\w ]+>", "<PAID_URL>", command))), command)
    return sorted(out.values(), key=lambda c: " report " in c)   # it reads what the others wrote


def filled(command: str, base: str, port: str) -> list[str]:
    """The command with the places a reader fills in: our stand-ins on 127.0.0.1."""
    script = f"{sys.executable} {'buyer.py' if ' client ' in command else 'shop.py'}"
    here = f"http://127.0.0.1:{port}/paid"
    # the kinds of project that agent/adopt-2.json knows
    places = {"<LOCAL_POST_URL>": here, "<LOCAL_MCP_URL>": f"http://127.0.0.1:{port}/mcp", "<BODY_FILE>": "body.json",
              "<LOCAL_FACILITATOR_URL>": f"http://127.0.0.1:{port}", "<TOOL_NAME>": "paid", "<ARGUMENTS>": "{}",
              "<TOOL_START_COMMAND>": script, "<CLIENT_COMMAND>": script, "<FACILITATOR_COMMAND>": script}
    for place, ours_here in places.items():
        command = command.replace(place, ours_here)
    command = re.sub(r"<your (?:own )?paid URL>|<PAID_URL>|<LOCAL_PAID_URL>|http://127\.0\.0\.1:(?:\d+|<PORT>)/[\w<>-]+",
                     here if "--start" in command else f"http://{base}/paid", command)
    command = re.sub(r"https://[^\s\"']+", f"http://{base}" if re.search(r"x402conf live|svm live", command)
                     else f"http://{base}/paid", command)
    command = re.sub(r"<COMMAND>|<START_COMMAND>|(?<=[\"'])node [\w./-]+\.m?js(?=[\"'])", script, command)
    return shlex.split(command.replace("--dir DIR", "--dir ."))


def ran(command: str, version: str, base: str, port: str, has: Callable[[str, str], bool], work: Path) -> str | None:
    """Run one command that a page shows. None when it did what the page says it does: it ran."""
    env = {**os.environ, "PORT": port, "PYTHONPATH": str(ROOT / "src")}
    if MCP.match(command):
        argv, stdin = ["npx", "-y", f"x402-conformance-mcp@{version}"], HELLO
    else:
        argv, stdin = F.program(filled(command, base, port), version, has), ""
    left = [w for w in argv if re.search(r"<[A-Za-z][^>]*>|\.\.\.", w)]
    if left:
        return f"a place that this tool can't fill: {left[0][:60]}"
    before = {f: f.read_bytes() for f in work.glob("*.json")}
    try:
        p = subprocess.run(argv, cwd=work, env=env, input=stdin, capture_output=True, text=True, timeout=420)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"it could not be run ({type(e).__name__})"
    if stdin:
        return None if '"serverInfo"' in p.stdout else f"exit {p.returncode} and no answer: {' '.join(p.stderr.split())[:200]}"
    said = p.stdout + "".join(f.read_text(encoding="utf-8") for f in work.glob("*.json") if f.read_bytes() != before.get(f))
    if p.returncode in (0, 1) and said.strip() or p.returncode == 2 and '"not_graded"' in said:
        return None
    return f"exit {p.returncode}: {' '.join(p.stderr.split())[:200]}"


def live(release: str = "", site: str = SITE, readme: str = README,
         has: Callable[[str, str], bool] = F.registry_has) -> list[str]:
    """The published pages, read where a reader finds them: each address of ours answers and each command shown runs."""
    out: list[str] = []
    try:
        texts = {name: fetch(site + path) for name, path in SERVED.items()}
        index = json.loads(texts["agent/index.json"])
        version = str(index["version"])
        texts["README.md"] = fetch(f"{readme}/v{version}/README.md")
    except (OSError, ValueError, KeyError) as e:
        return [f"the published pages could not be read: {type(e).__name__} {str(e)[:120]}"]
    if release and release != f"v{version}":
        return [f"the site is version {version}, and the release is {release}: start the workflow pages, then this one again"]
    if release:   # the packages are out before the release is published: nothing is taken from the checkout then
        packages = ("x402-conformance", "x402-conformance-svm")
        out += [f"no registry serves {p} {version}" for p in packages if not has(p, version)]
        if out:
            return out
    out += [f"{url}: {why}" for url in ours(texts, site) if (why := F.dead(url))]
    out += F.commands_problems(index, version, has)
    first = [c["command"] for c in index["start_here"]]
    stand = ThreadingHTTPServer(("127.0.0.1", 0), F._Stand)
    threading.Thread(target=stand.serve_forever, daemon=True).start()
    with ThreadingHTTPServer(("127.0.0.1", 0), F._Stand) as free:
        port = str(free.server_port)
    try:
        with tempfile.TemporaryDirectory(prefix="first-steps-") as d:
            work = Path(d)
            (work / "shop.py").write_text(F.SHOP, encoding="utf-8")
            (work / "buyer.py").write_text(F.BUYER, encoding="utf-8")
            (work / "body.json").write_text("{}", encoding="utf-8")
            for command in shown(texts):
                known = shlex.split(re.sub(r"<your [\w ]+>", "<PAID_URL>", command)) in first
                if not known and (why := ran(command, version, f"127.0.0.1:{stand.server_port}", port, has, work)):
                    out.append(f"`{command}`: {why}")
    finally:
        stand.shutdown()
        stand.server_close()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    does = ap.add_mutually_exclusive_group(required=True)
    does.add_argument("--check", action="store_true")
    does.add_argument("--build", metavar="DIR")
    does.add_argument("--correct", metavar="ID")
    does.add_argument("--live", action="store_true")
    ap.add_argument("--day", default="")
    ap.add_argument("--release", default="", help="the release that the site has to be of, as its tag: v2.2.0")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    try:
        if a.build:
            print(f"pages_match_release: {build(root, Path(a.build).resolve())}")
            return 0
        if a.correct:
            correct(root, a.correct, a.day)
            return 0
        found = live(a.release) if a.live else problems(root)
    except Stop as e:
        print(f"pages_match_release: {e}", file=sys.stderr)
        return 1
    fine = "the published pages lead to what is published" if a.live else "no page names what no release has without saying so"
    print("\n".join(found) or f"pages_match_release: {fine}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
