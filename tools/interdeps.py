#!/usr/bin/env python3
"""The interdependency map and the docs drift check.

    python3 tools/interdeps.py              write docs/INTERDEPENDENCY.md from the contract, the addenda and the tree
    python3 tools/interdeps.py --check      exit 1 if the committed docs/INTERDEPENDENCY.md is stale
    python3 tools/interdeps.py --drift      exit 1 on drift between the docs and the code (below)
    python3 tools/interdeps.py --versions X.Y.Z   exit 1 unless every package version is X.Y.Z
    python3 tools/interdeps.py --versions X.Y.Z --at REF   the same, read from the tree of git ref REF (a release tag)

The map lists every contract task (signed in proofline.json, or proposed in an unmerged addendum under
docs/proposals/) with its dependencies, requirements, scope and status, and every check id with its profile, spec
basis, upstream references, tasks, and the code, tests and docs that name it, with a mermaid graph of the tasks.
The output depends only on the tree: no timestamps, everything sorted.

Drift is any of:
  a doc names a check id that is neither built (src/x402conf/spec.py CATALOG) nor planned (named by a task)
  a built check id that no doc names
  a doc names a flag of x402conf, x402conf-svm or the pytest plugin that the code doesn't have
  a flag in the code that no doc names
  a doc's `with:` block for this Action names an input action.yml doesn't have
  an action.yml input that no doc names
  the package versions disagree

Files: every tracked file belongs to one component (COMPONENTS, first match wins) and the components are joined by
EDGES (a -> b: when a changes, b is updated with it or reviewed). --check also fails on a tracked file no component
covers and on a component that covers nothing.

    python3 tools/interdeps.py --gate --base REF [--head REF]
        the PR gate: for each component the diff touches, its direct downstream components of kind doc, contract or
        test must be touched too, or acknowledged in a commit message or the PR body (env PR_BODY) with a line
            Interdeps-Ack: <component>[, <component> ...] - <reason>
        upstream components, other downstream kinds and components two steps out are printed for review only

    python3 tools/interdeps.py --docs [--fix]
        docs alignment: exit 1 unless every current-state doc agrees with the tree. The generated blocks between
        <!-- docs-aligned:NAME --> markers (README counts and pins, the architecture status, the VV summary) are
        current; CHANGELOG.md starts with ## Unreleased and no doc names a version older than the latest release;
        docs/SPEC.md and docs/FIXES.md cover every built check; docs/VV.md has one row per criterion; the architecture
        page names every module; the README Action tables name every input and output; an F range in a current doc
        or a shipped text (RANGE_TEXTS) is the devnet F1 to F6 or the offline run's own range, read from
        harness.check_safety;
        no doc calls a signed task proposed; relative links and anchors resolve, except under
        docs/spec-snapshots/, which is the upstream's text; and --drift passes.
        --fix rewrites the generated blocks, the Unreleased task wording, docs/INTERDEPENDENCY.md and the generated
        COVERAGE, mutation, compatibility and matrix-row outputs, then checks again. It never writes proofline.json,
        a .sig file or guard/.

--root DIR runs against another tree (the tests use it on a copy)."""

from __future__ import annotations

import ast
import concurrent.futures
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys
from typing import Any

MAP = "docs/INTERDEPENDENCY.md"
PREFIXES = "SPFRBDGUWXC"  # the letters check ids start with
ID = re.compile(rf"(?<![A-Za-z0-9_/.-])([{PREFIXES}]\d{{1,2}}[a-z]?)(?![A-Za-z0-9_])")
RANGE = re.compile(rf"\b([{PREFIXES}])(\d{{1,2}})(?:-|\s+to\s+)\1?(\d{{1,2}})\b")
FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*)")
TOOLS = ("x402conf-svm", "x402-conformance-svm", "x402conf", "pytest")


def read(root: str, path: str) -> str:
    try:
        with open(os.path.join(root, path), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def tracked(root: str) -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout
    files = [f for f in out.splitlines() if f]
    if files:
        return sorted(set(files))  # a file mid-merge is listed once per stage
    out = []  # not a git tree (the tests' copies): every file, dotfiles included, outside .git and node_modules
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules", ".next", "__pycache__")
                   and not os.path.exists(os.path.join(d, x, "pyvenv.cfg"))]   # nor in a Python environment
        out += [os.path.relpath(os.path.join(d, n), root) for n in names if not n.endswith((".pyc", ".pyo"))]
    return sorted(out)


def glob_match(path: str, pat: str) -> bool:
    if pat.endswith("/**"):
        return path.startswith(pat[:-3] + "/")
    return fnmatch.fnmatchcase(path, pat)


# ---------------- inputs ----------------
def tasks(root: str) -> list[dict[str, Any]]:
    """Signed tasks from proofline.json, then proposed ones from addenda that aren't merged yet."""
    signed = json.loads(read(root, "proofline.json") or "{}").get("tasks", [])
    out = [dict(t, _status="signed") for t in signed]
    have = {t["id"] for t in out}
    for f in sorted(glob.glob(os.path.join(root, "docs", "proposals", "*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        if "merged" in str(d.get("status", "")):
            continue
        for t in d.get("tasks", []):
            if t["id"] not in have:
                out.append(dict(t, _status="proposed", _file=os.path.relpath(f, root)))
                have.add(t["id"])
    claims = set(json.loads(read(root, "vv/claims.json") or "{}").get("done", []))
    for t in out:
        if t["_status"] == "signed" and t["id"] in claims:
            t["_status"] = "done"
    return sorted(out, key=lambda t: task_key(t["id"]))


def task_key(tid: str) -> tuple[int, int, str]:
    m = re.match(r"XC-(M?)(\d+)", tid)
    return (1 if m and m.group(1) else 0, int(m.group(2)) if m else 0, tid)


def catalog(root: str) -> dict[str, dict[str, Any]]:
    """The CATALOG literal in src/x402conf/spec.py, read without importing it."""
    src = read(root, "src/x402conf/spec.py")
    tree = ast.parse(src)
    consts: dict[str, Any] = {}
    for node in tree.body:
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target if isinstance(node, ast.AnnAssign) else None
        if not isinstance(target, ast.Name) or node.value is None:
            continue
        if target.id == "CATALOG":
            # the constants go in as globals: before Python 3.12 a comprehension can't see the caller's locals
            env: dict[str, Any] = {"__builtins__": {"range": range}, **consts}
            return dict(eval(compile(ast.Expression(node.value), "spec.py", "eval"), env))  # noqa: S307
        try:
            consts[target.id] = ast.literal_eval(node.value)
        except ValueError:
            pass
    return {}


def check_ids_in(text: str) -> set[str]:
    text = re.sub(r"(?m)^(#+\s+)P\d\.", r"\1", text)  # a priority heading ("### P0. ...") is not a check id
    ids = set(ID.findall(text))
    for p, a, b in RANGE.findall(text):
        if int(a) < int(b) <= int(a) + 20:
            ids.update(f"{p}{i}" for i in range(int(a), int(b) + 1))
    return ids


def planned(ts: list[dict[str, Any]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for t in ts:
        for c in check_ids_in(t.get("title", "")):
            out.setdefault(c, []).append(t["id"])
    return out


def doc_files(root: str) -> list[str]:
    docs = ["README.md", "CONTRIBUTING.md", "ts/README.md", "ts/mcp/README.md"]
    docs += [os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "docs", "**", "*.md"), recursive=True)]
    # Vendored upstream specs quote names such as "W5 wallet" that are not check ids.
    docs = [d for d in docs if not d.startswith("docs/spec-snapshots/")]
    return sorted(d for d in set(docs) if d != MAP and os.path.isfile(os.path.join(root, d)))


def code_flags(root: str) -> dict[str, set[str]]:
    py: set[str] = set()
    # x402conf devnet and x402conf parity hand their flags to their runners
    for f in ("src/x402conf/cli.py", "src/x402conf/facilitator_command.py", "src/x402conf/devnet/runner.py",
              "src/x402conf/parity/runner.py"):
        py.update(re.findall(r"add_argument\(\s*\"(--[a-z][a-z0-9-]*)\"", read(root, f)))
    ts_src = read(root, "ts/src/cli.ts")
    ts: set[str] = set()
    for m in re.finditer(r"new Set\(\[(.*?)\]\)", ts_src, re.S):
        ts.update(re.findall(r"\"(--[a-z][a-z0-9-]*)\"", m.group(1)))
    b = re.search(r"const BINDING = \[(.*?)\]", ts_src, re.S)
    if b:
        ts.update(f"--{x}" for x in re.findall(r"\"([a-z][a-z0-9-]*)\"", b.group(1)))
    ts.update(re.findall(r"argv\.includes\(\"(--[a-z][a-z0-9-]*)\"\)", ts_src))
    ts.update(re.findall(r"argv\[0\] === \"(--[a-z][a-z0-9-]*)\"", ts_src))
    ts.update(re.findall(r"\"(--[a-z][a-z0-9-]*)\"(?=[^\n]*\]\.includes\(argv)", ts_src))
    plugin = set(re.findall(r"addoption\(\s*\"(--[a-z][a-z0-9-]*)\"", read(root, "src/x402conf/pytest_plugin.py")))
    return {"x402conf": py | {"--help"}, "x402conf-svm": ts | {"--help"}, "pytest": plugin}


def doc_flags(root: str) -> dict[str, dict[str, set[str]]]:
    """Flags the docs give on a command line of one of our CLIs: {tool: {flag: {doc, ...}}}."""
    out: dict[str, dict[str, set[str]]] = {"x402conf": {}, "x402conf-svm": {}, "pytest": {}}
    for d in doc_files(root):
        for line in read(root, d).splitlines():
            for seg in re.split(r"`|&&|\|\||;|\|", line):
                words = seg.split()
                tool = next((w for w in words if w in TOOLS), None)
                if not tool:
                    continue
                key = "x402conf-svm" if tool in ("x402conf-svm", "x402-conformance-svm") else tool
                for f in FLAG.findall(seg[seg.index(tool):]):
                    if key == "pytest" and not f.startswith("--x402"):
                        continue
                    out[key].setdefault(f, set()).add(d)
    return out


def action_inputs(root: str) -> list[str]:
    src = read(root, "action.yml")
    m = re.search(r"^inputs:\n(.*?)^\S", src, re.S | re.M)
    return sorted(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", m.group(1), re.M)) if m else []


def doc_action_inputs(root: str) -> dict[str, set[str]]:
    """Keys under `with:` in a step that uses this Action, in the docs' yaml."""
    out: dict[str, set[str]] = {}
    for d in doc_files(root):
        lines = read(root, d).splitlines()
        for i, line in enumerate(lines):
            if not re.search(r"uses:\s*atsp-protocol/x402-conformance@", line):
                continue
            ind = len(line) - len(line.lstrip(" -"))
            j = i + 1
            while j < len(lines) and lines[j].strip() and (len(lines[j]) - len(lines[j].lstrip(" "))) >= ind \
                    and not lines[j].lstrip().startswith("- "):
                if lines[j].strip() == "with:":
                    w = len(lines[j]) - len(lines[j].lstrip(" "))
                    k = j + 1
                    while k < len(lines) and (len(lines[k]) - len(lines[k].lstrip(" "))) > w and lines[k].strip():
                        m = re.match(r"\s*([a-z][a-z0-9-]*):", lines[k])
                        if m and len(lines[k]) - len(lines[k].lstrip(" ")) == w + 2:
                            out.setdefault(m.group(1), set()).add(d)
                        k += 1
                j += 1
    return out


def read_at(root: str, ref: str, path: str) -> str:
    """The file as committed at git ref `ref` (a release tag), or "" when the ref or the path does not exist there."""
    p = subprocess.run(["git", "-C", root, "show", f"{ref}:{path}"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def versions(root: str, at: str | None = None) -> dict[str, str]:
    """Every package version string, from the working tree or, with `at`, from the tree of that git ref, so a release
    task's version criterion is checked against the release it names rather than against whatever is checked out."""
    def rd(path: str) -> str:
        return read_at(root, at, path) if at else read(root, path)

    v: dict[str, str] = {}
    m = re.search(r"^version\s*=\s*\"([^\"]+)\"", rd("pyproject.toml"), re.M)
    if m:
        v["pyproject.toml"] = m.group(1)
    m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", rd("src/x402conf/__init__.py"))
    if m:
        v["src/x402conf/__init__.py"] = m.group(1)
    for f in ("ts/package.json", "ts/mcp/package.json"):
        if rd(f):
            v[f] = json.loads(rd(f)).get("version", "")
    for f in ("ts/package-lock.json", "ts/mcp/package-lock.json"):
        if rd(f):
            lock = json.loads(rd(f))
            v[f] = lock.get("version", "")
            v[f + " packages[\"\"]"] = lock.get("packages", {}).get("", {}).get("version", "")
    if rd("ts/mcp/server.json"):
        s = json.loads(rd("ts/mcp/server.json"))
        v["ts/mcp/server.json"] = s.get("version", "")
        for i, p in enumerate(s.get("packages", [])):
            tag = p.get("identifier", "").rsplit(":", 1)[-1] if p.get("registryType") == "oci" else ""
            v[f"ts/mcp/server.json packages[{i}]"] = p.get("version") or tag
    return v


# ---------------- files and components ----------------
# (id, kind, globs, what). The first component whose glob matches a file owns it, so specific ones come first.
COMPONENTS: list[tuple[str, str, tuple[str, ...], str]] = [
    ("interdeps", "code", ("tools/interdeps.py",), "this map's generator, drift check and PR gate"),
    ("governance", "doc", ("GOVERNANCE.md", "tools/check_ids.py", "tools/check_admission.py"),
     "how the project is run, and the tool that writes and checks the stable check-id registry"),
    ("spec-anchors", "code", ("tools/spec_anchors.py",),
     "pins each normative check id to a line of the vendored upstream spec and checks the USENIX crosswalk"),
    ("interdeps-map", "doc", ("docs/INTERDEPENDENCY.md",), "this map"),
    ("interdeps-tests", "test", ("tests/test_interdeps.py", "tests/test_interdeps_shipped_ranges.py"), "the generator's tests"),
    ("adoption-kits", "code", ("tools/adoption_kits.py", "kits/**"),
     "the per-SDK adoption kits: the CI workflow, badge and pull request text for another repository"),
    ("launch-page", "code", ("tools/launch_page.py", "docs/LAUNCH.md"),
     "XC-295: the launch write-up, built only from published matrix rows with a listing consent record"),
    ("launch-page-tests", "test", ("tests/test_launch_page.py",), "the launch page's four tests"),
    ("load-page", "code", ("tools/load_page.py", "docs/LOAD.md"),
     "XC-362: the page of the load runs, one row for each record, written from the records"),
    ("load-page-tests", "test", ("tests/test_load_page.py",), "the load page's six tests"),
    ("agent-load", "code", ("tools/agent_load.py", "evidence/agent-load/**"),
     "XC-304: one live run of 100 simulated agents on our hosted surfaces, and its record"),
    ("agent-load-tests", "test", ("tests/test_agent_load.py",), "the 100-agent harness, against loopback doubles"),
    ("paid-front", "code", ("tools/paid_front_image.py",), "the paid route behind the front's own code, with the real image"),
    ("open-cells", "code", ("tools/open_cells.py", "docs/site/open-cells.json"),
     "XC-391: the open cells of the coverage in one list, and a roadmap that calls nothing future that has shipped"),
    ("open-cells-tests", "test", ("tests/test_open_cells.py",), "the open cells and the roadmap gate, with planted lines"),
    ("cold-start", "code", ("tools/cold_start_probe.py", "evidence/cold-start/**"),
     "XC-356: one measured first call to the hosted MCP server after a start, and its record"),
    ("keep-rows", "code", ("tools/keep_rows.py", ".github/workflows/matrix-row-keep.yml"),
     "XC-427: open matrix rows stay mergeable, and a row check that breaks off is said in its issue"),
    ("keep-rows-tests", "test", ("tests/test_keep_rows.py", "tests/test_rows_together.py"),
     "XC-427, XC-435: twelve and ten tests on repositories made for them"),
    ("adoption-numbers", "code",
     ("tools/adoption_numbers.py", "docs/site/adoption/**", ".github/workflows/adoption-numbers.yml"),
     "XC-376: the adoption page, its history of one line a week, and the workflow that opens a pull request with it"),
    ("adoption-numbers-tests", "test", ("tests/test_adoption_numbers.py",), "XC-376: the adoption page's eight tests"),
    ("corpus-tools", "code", ("tools/corpus_build.py", "tools/corpus_admit.py"),
     "XC-388: makes a case for every check from our own faulty builds, replays every case, holds each to one rule"),
    ("corpus-tests", "test", ("tests/test_corpus_cases.py",), "XC-388: the rule, the replay and the counts, planted cases too"),
    ("ai-catalog", "code", ("tools/ai_catalog.py", "evidence/hosted-catalog/**"),
     "XC-383: writes the hosted server's AI catalog and server card, reads both once after the deploy, and the record"),
    ("ai-catalog-tests", "test", ("tests/test_ai_catalog.py",), "XC-383: the AI catalog's seven tests"),
    ("hosted-plan", "code", ("tools/hosted_plan_probe.py", "evidence/hosted-plan/**"),
     "XC-372: one read of the hosted adoption plan after the deploy that brings it, and its record"),
    ("hosted-plan-tests", "test", ("tests/test_hosted_plan_probe.py",), "the hosted plan's probe, against loopback stand-ins"),
    ("independence-tests", "test", ("tests/test_independence.py",),
     "XC-409: what decides a listing, a row, a badge, a stamp or a verdict reads no payment, and the pages say so"),
    ("cold-start-tests", "test", ("tests/test_cold_start_probe.py",), "the cold-start probe, against loopback stand-ins"),
    ("agent-e2e", "code", ("tools/agent_e2e.py", "evidence/agent-e2e/**", ".github/workflows/agent-e2e-live.yml"),
     "XC-288: a fresh agent walks the entry points on loopback doubles and runs a demo check; XC-301: the same walk "
     "against the deployed surfaces, nightly; their transcripts"),
    ("agent-e2e-tests", "test", ("tests/test_agent_e2e.py",), "the agent walk's four tests"),
    ("registry-live", "code", ("tools/registry_live.py", "registry/live.json", ".github/workflows/registry-live.yml"),
     "XC-377: each entry of ours in a registry or directory with its state; the live ones are read back once a week"),
    ("first-steps", "code", ("tools/first_steps.py", ".github/workflows/first-steps.yml"),
     "XC-447: every address and command of the two entry pages, tried once after each release"),
    ("workflow-parser", "code", ("tools/workflow-parser/**",),
     "GitHub's own parser over every workflow that is run or handed out"),
    ("fix-pages", "code", ("tools/fix_pages.py",), "the page of each release's fix texts on the site"),
    ("pages-match", "code", ("tools/pages_match_release.py", "docs/corrections.json"),
     "XC-480: the published site is the latest release's, with main's rows, known faults and corrected fix texts; what a page "
     "names and no release has is said to come with the next one"),
    ("pages-match-tests", "test", ("tests/test_pages_match_release.py",), "a tag's site, main beside it; what a page names"),
    ("first-steps-tests", "test", ("tests/test_first_steps.py",), "what a reader meets first: pages, results, exit codes"),
    ("verifier", "code", ("verifier/verify-bundle.mjs", "docs/RESULT-BUNDLE.md"),
     "XC-397: the format of a result bundle and a verifier that shares no code with the suite"),
    ("verifier-tests", "test", ("verifier/test/**", "verifier/fixtures/**", "tests/test_result_bundle.py"),
     "the verifier alone, against good and spoiled bundles, and held against the suite's own grades"),
    ("signed-report-tests", "test", ("tests/test_signed_report.py",),
     "XC-396: what the Action signs, and who signed a report somebody was given; gh is a stand-in"),
    ("buyer-facts-tests", "test", ("tests/test_buyer_facts.py",),
     "XC-407: buyer_facts restates results and nothing else, the same from both languages"),
    ("json-numbers-tests", "test", ("tests/test_json_numbers.py",),
     "XC-425: Infinity, NaN and a version of true, the same verdicts from both languages"),
    ("watch-tests", "test", ("tests/test_watch.py",),
     "XC-379: the watch and its workflow, step by step, against a server, a repository and a gh of our own"),
    ("row-number-tests", "test", ("tests/test_row_number.py",),
     "XC-446: a row counts for one repository by its number; the bot, the verifier, the listing and the queue refuse another"),
    ("agreement-promise-tests", "test", ("tests/test_agreement_promise.py",),
     "XC-452: the owner's promise to somebody who gave their code, word for word, and the 90 days for everybody else"),
    ("payment-record-tests", "test", ("tests/test_payment_record.py", "tests/fixtures/payment-record/**"),
     "XC-449: the payment record for Express and FastAPI: crash, full disk, copies, wrong answers of a payment service"),
    ("ci-file-tests", "test", ("tests/test_ci_file.py",),
     "XC-375: from a report to a CI file; its steps run on a server of ours"),
    ("registry-live-tests", "test", ("tests/test_registry_live.py",), "the read-back of our entries, against stand-ins"),
    ("reviews", "code", ("tools/reviews.py", "reviews/**", "docs/REVIEWS.md", "docs/site/reviews.json"),
     "XC-390: reviews of a check from outside the project, held to who opened the pull request, and their count"),
    ("reviews-tests", "test", ("tests/test_reviews.py",), "the rules of a review, planted ones refused, and the pages"),
    ("first-time", "code", ("tools/first_time.py", "docs/ci/first-time.json", "docs/ci/fixtures/**",
                            ".github/workflows/first-time.yml"),
     "XC-373: every CI system and stack the docs name, run from our template on a small project, and with a planted fault"),
    ("first-time-tests", "test", ("tests/test_first_time.py",), "the table, the verdicts and the runs of every row"),
    ("uptime", "code", ("tools/uptime.py", ".github/workflows/uptime.yml"),
     "XC-314: about every 30 minutes, healthz, an MCP initialize and the Range's P1 on the hosts.json hosts; one issue opened "
     "on a failure and closed on recovery; the site reads the latest run"),
    ("uptime-tests", "test", ("tests/test_uptime.py",), "the uptime monitor's four tests"),
    ("oauth-tests", "test", ("tests/test_oauth.py",),
     "XC-309: sign-in on the hosted MCP surface against a loopback identity-provider double, six tests"),
    ("walkthrough", "code", ("tools/walkthrough/**", "docs/site/walkthrough/**"),
     "XC-311: the scripted walkthrough: its script, the captions and manifest built from it, and the recorder"),
    ("walkthrough-tests", "test", ("tests/test_walkthrough.py",), "the walkthrough's tests"),
    ("usage-tests", "test", ("tests/test_stats.py",), "XC-315: the hosted usage counters' eight tests"),
    ("legal-pages", "code", ("tools/legal_pages.py", "docs/legal/**"),
     "XC-306: the privacy, terms and support texts, the record of their approval, and the tool that builds the pages"),
    ("legal-pages-tests", "test", ("tests/test_legal_pages.py",), "the legal pages' five tests"),
    ("store-packages", "code", ("tools/store_packages.py", "store/**", ".mcp.json", "gemini-extension.json"),
     "XC-310: the packages for the remote app stores, generated from the shared metadata, the hosted address and the icons; "
     "XC-339: the two agent config files at the root, from the same generator"),
    ("store-packages-tests", "test", ("tests/test_store_packages.py",), "the store packages' six tests"),
    ("brand", "code", ("tools/brand_icons.py", "docs/site/brand/**"),
     "XC-307: the square mark, the record of its approval, and the icons rendered from it"),
    ("brand-tests", "test", ("tests/test_brand_icons.py",), "the icon set's three tests"),
    ("changelog-fragments", "code", ("tools/changelog.py", "changes/**"),
     "XC-299: changelog fragments, assembled at release, and the gate for source changes without one"),
    ("changelog-fragments-tests", "test", ("tests/test_changelog.py",), "the changelog fragments' tests"),
    ("catalog-walk", "code", ("tools/catalog_walk.py", "evidence/catalog-walk/**"),
     "XC-330: every check of agent/catalog.json walked on the route the catalogue names, and the record of it"),
    ("walks", "code", ("tools/walks.py", "evidence/walks/**", "ts/test/walk-stories.ts"),
     "XC-481: seals a round of walks, reads a walk's log and holds the rounds; the judge's run of the money stories"),
    ("walks-tests", "test", ("tests/test_walks.py",), "a planted record for each rule of a walk and of a round"),
    ("catalog-walk-tests", "test", ("tests/test_every_route.py",), "the walk's four tests"),
    ("full-catalog-tests", "test", ("tests/test_full_catalog.py",),
     "XC-324: every public field of agent/catalog.json equals its source, one versioned shape, the same bytes everywhere"),
    ("agent-surface", "code", ("tools/agent_surface.py", "tools/schema_compat.py", "AGENTS.md", "agent/**", "skills/**"),
     "the machine-readable agent surface: the adoption workflow, the check catalogue and its templates, "
     "generated by tools/agent_surface.py and checked in CI"),
    ("coverage", "code", ("tools/build_coverage.py", "tools/coverage_ledger.py", "tools/evidence_guard.py",
                          "tools/release_gate.py", "tools/release_verify.py", "tools/lessons.py", "docs/lessons.json",
                          "tools/known_faults.py", "docs/known-faults.json",
                          "tools/readme_page.py", "docs/site/readme/**", "evidence/readme-demo/**",
                          "docs/coverage-ledger.json"),
     "the generator of the check table in docs/COVERAGE.md, the coverage ledger checker, the shared "
     "evidence guard, the look at what the registries serve, the page of our own faults and the known faults of each release"),
    ("known-faults-tests", "test", ("tests/test_known_faults.py",),
     "XC-479: the list holds what the change logs name, every result names it, and nothing is fetched unasked, six tests"),
    ("testbed", "code", ("testbed/**", "tools/testbed.py", ".github/workflows/testbed.yml"),
     "XC-489: the test codebase: small projects, what a run of each has to show, the tool and the jobs that hold them"),
    ("testbed-tests", "test", ("tests/test_testbed.py",),
     "XC-489: every project twice, the ways the gate fails, the source of every row and what the folder covers, sixteen tests"),
    ("stamp", "code", ("tools/stamp.mjs",),
     "XC-399: makes a stamp from a signed passing url-mode run, in two commands around the owner's own signing"),
    ("monitor-tests", "test", ("tests/test_monitor.py",), "XC-400: the monitor's page agrees with its code, four tests"),
    ("monitor-receiver-tests", "test", ("tests/test_monitor_receiver.py",),
     "XC-401: the hosted receiver of the monitor's counts, and what the pages say of it, sixteen tests"),
    ("adopt-kit", "code", ("tools/adopt_runner.py",),
     "XC-371: the reference runner of the adoption workflow, its doubles, and the check of any agent's run"),
    ("adopt-kit-tests", "test", ("tests/test_adopt_conformance.py",), "XC-371: the adoption kit\'s eight tests"),
    ("adopt-resume-tests", "test", ("tests/test_adopt_resume.py",),
     "XC-380: the second version of the workflow, and the runner cut off everywhere and started again, twelve tests"),
    ("skill-file-tests", "test", ("tests/test_skill_file.py",),
     "XC-382: the skill file keeps to its format and names nothing that does not exist, five tests"),
    ("adopt-placeholders-tests", "test", ("tests/test_adopt_placeholders.py",),
     "XC-370: every placeholder of the adoption workflow says how its value is found and checked, five tests"),
    ("adopt-steps-tests", "test", ("tests/test_adopt_steps.py",),
     "XC-378: every step of the adoption workflow states all of its members, six tests"),
    ("surface", "code", ("tools/surface.py",),
     "the public-surface snapshot tool and its 1.7.0 compatibility baseline, checked in CI"),
    ("system-map", "code", ("tools/system_map.py",),
     "the system map gate: every stage has code, unit tests and an end-to-end test that names its tool"),
    ("traceability", "code", ("tools/traceability.py",),
     "the generator of docs/TRACEABILITY.md: every check classified normative (with its spec anchor) or hardening"),
    ("contract", "contract", ("proofline.json", "proofline.json.sig", "guard/owner.pub"),
     "the owner-signed contract, its signature and key"),
    ("proposals", "contract", ("docs/proposals/**",), "proposed, unsigned contract addenda"),
    ("claims", "data", ("vv/claims.json",), "the tasks claimed done"),
    ("vv", "code", ("tools/vv.py", "tools/verify-sig.mjs", "tools/name_guard.mjs", "tools/no_follow_guard.py", "vv/costs.json",
              "tools/suite_shards.py", "tools/suite_times.py"),
     "the V&V runner, its shard costs and the signature check"),
    ("doc-examples", "code", ("tools/doc_examples.py",),
     "the runnable docs examples: the fences marked in the docs, run against the bundled mock in CI"),
    ("vv-doc", "doc", ("docs/VV.md",), "the V&V matrix"),
    ("catalog", "code", ("src/x402conf/spec.py", "src/x402conf/types.py"), "the check catalogue and its types"),
    ("pytest-plugin", "code", ("src/x402conf/pytest_plugin.py",), "the pytest plugin"),
    ("parity", "code", ("src/x402conf/parity/**", "tools/parity_report.py", "ts/parity-harness/**",
                        "examples/python/parity_harness.py", "examples/go/parity/**"),
     "the cross-SDK parity oracle: the runner, the report and one harness per SDK at the pinned upstream release"),
    ("devnet", "code", ("src/x402conf/devnet/**", "src/x402conf/fixtures/**"),
     "the devnet runner, its node helpers and fixtures"),
    ("py-suite", "code", ("src/x402conf/**", "pyproject.toml", "tools/token_domains.py", "tools/source_commit.py"),
     "the Python suite: CLI, harness, mock and package, and the reader of its token-domain table (XC-353)"),
    ("py-tests", "test", ("tests/**",), "the Python tests"),
    ("quickstarts", "code", ("tools/quickstart.sh", "examples/.gitignore", "examples/express/**", "examples/hono/**",
                            "examples/next/**", "examples/fastapi/**", "examples/flask/**", "examples/go/**"),
     "the framework quickstarts: one minimal paid route per stack at a pinned SDK version, and the script that goes "
     "from a clean checkout to a first result"),
    ("py-examples", "code", ("examples/**",), "the Python example server"),
    ("ts-catalog", "code", ("ts/src/catalog.ts",), "the TypeScript catalogue, kept identical to the Python one"),
    ("ts-cli", "code", ("ts/src/cli.ts",), "the x402conf-svm CLI"),
    ("ts-suite", "code", ("ts/src/**", "ts/package.json", "ts/package-lock.json", "ts/tsconfig.json", "ts/LICENSE"),
     "the TypeScript suite, library and matchers"),
    ("ts-tests", "test", ("ts/test/**", "ts/vitest/**", "ts/vitest.config.mjs", "ts/test-run.mjs"),
     "the TypeScript tests and the vitest matchers"),
    ("ts-examples", "code", ("ts/example/**",), "the TypeScript example servers"),
    ("ts-readme", "doc", ("ts/README.md",), "the npm package README"),
    ("mcp-readme", "doc", ("ts/mcp/README.md",), "the MCP package README"),
    ("mcp-tests", "test", ("ts/mcp/test/**",), "the MCP tests"),
    ("mcp", "code", ("ts/mcp/**",), "the MCP server and the AI SDK and LangChain tools"),
    ("action", "code", ("action.yml", "action-dist/**", "tools/build_action.py"),
     "the GitHub Action and its prebuilt probe"),
    ("distribution", "deploy",
     ("ts/docker/**", "ts/ci/**", ".github/workflows/mcp-registry.yml", ".github/workflows/pages.yml",
      "registry/**", "smithery.yaml", "tools/registry_metadata.py", "tools/openapi.py", "glama.json", "deploy/cloudflare/**",
      "tools/range_worker.py"),
     "the Docker image, the GitLab CI component, the MCP Registry, the glama manifest and Pages publishing, the "
     "directory entries, and the Cloudflare deploy kit (the hosted discovery files included)"),
    ("mutation-matrix", "test", ("tools/mutation_matrix.py", "docs/site/mutation-matrix.json", "tools/suite_mutants.py",
      "evidence/suite-mutants.json"),
     "the mutation matrix: which faulty build each check is proven to catch, built from the catalogue, on the site; and "
     "the other way round, the wrong rules of the reference that no offline check sees (XC-454)"),
    ("site", "doc", ("docs/site/**",), "the project site"),
    ("lean", "code", ("lean/**", "tools/lean_axioms.py"), "the Lean models and the axiom check"),
    ("corpus-schemas", "data", ("corpus/*.schema.json",), "the corpus case and report schemas"),
    ("corpus", "data", ("corpus/**",), "the corpus of anonymised cases and its fixtures"),
    ("evidence", "data", ("evidence/**",), "hashed evidence from live and devnet runs"),
    ("impl-matrix", "code", (".github/workflows/impl-matrix.yml", "tools/impl_matrix_agree.py"),
     "the implementation matrix workflow: the probe against stock servers at pinned versions, one job per evidence row"),
    ("compat-matrix", "code", ("tools/compat_matrix.py", "tools/row_from_evidence.py",
                                "tools/maintainer_run.py", "tools/url_run.py", ".github/workflows/maintainer-run.yml",
                                ".github/workflows/compat-matrix.yml",
                       "tools/matrix_rows.py", "tools/plain_block.py", "matrix/**", ".github/workflows/matrix-row.yml",
                       "tools/matrix_freshness.py", ".github/workflows/matrix-freshness.yml",
                       "tools/run_queue.py", ".github/workflows/run-queue.yml", "tools/attestation.py",
                       "tools/matrix_withdraw.py", "tools/release_watch.py", "tools/merchant_rows.py",
                       "tools/auto_listing.py", "tools/pin_suite.py", "tools/owner_add.py", "tools/verify-owner-add.mjs",
                       "tools/discover_rows.py", ".github/workflows/matrix-discover.yml",
                       ".github/workflows/conformance.yml",
                       ".github/workflows/matrix-auto-merge.yml", ".github/workflows/e2e-listing.yml",
                       ".github/workflows/acceptance-listing.yml"),
     "the compatibility matrix: docs/compat-matrix.json and the table in docs/MATRIX.md, generated from the "
     "implementation-matrix runs and rebuilt on a schedule"),
    ("readme", "doc", ("README.md", "RELEASES.md"), "the project README and the release map"),
    ("changelog", "doc", ("CHANGELOG.md",), "the changelog"),
    ("docs", "doc", ("docs/**",), "architecture, spec mapping, threat model, usage, adoption, matrix and roadmap"),
    ("community", "doc", ("CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", ".github/ISSUE_TEMPLATE/**",
                          ".github/pull_request_template.md", ".github/CODEOWNERS"),
     "contributing, conduct, security and templates"),
    ("legal", "doc", ("LICENSE", "NOTICE", "DATA-LICENSE", "CITATION.cff"),
     "the code licence and notice, the CC BY 4.0 data licence for public results, and the citation file"),
    ("ci", "gate", (".github/workflows/ci.yml", ".github/workflows/codeql.yml", ".github/codeql/codeql-config.yml",
                    ".github/truedone.yml", ".gitignore",
                    "requirements-dev.txt"),
     "CI: lint, tests, Lean, the TS and MCP builds, V&V, red-green and this map"),
]
GATE_KINDS = ("doc", "contract", "test")
U, R = "update", "review"
EDGES: list[tuple[str, str, str]] = [
    ("interdeps", "interdeps-map", U), ("interdeps", "interdeps-tests", R), ("interdeps", "ci", R),
    ("interdeps-tests", "ci", R), ("coverage", "interdeps-map", U), ("coverage", "docs", U), ("coverage", "py-tests", R),
    ("surface", "interdeps-map", U), ("surface", "docs", U), ("surface", "py-tests", R),
    ("system-map", "interdeps-map", U), ("system-map", "docs", U), ("system-map", "ci", R), ("system-map", "py-tests", R),
    ("catalog", "coverage", R), ("catalog", "traceability", R), ("catalog", "agent-surface", R),
    ("agent-surface", "interdeps-map", U), ("agent-surface", "ci", R), ("agent-surface", "py-tests", R),
    ("traceability", "docs", U),
    ("traceability", "interdeps-map", U), ("traceability", "ci", R),
    ("contract", "interdeps-map", U), ("contract", "vv", R), ("contract", "vv-doc", R),
    ("contract", "claims", R), ("proposals", "interdeps-map", U), ("proposals", "contract", R),
    ("claims", "interdeps-map", U), ("claims", "vv", R), ("vv", "ci", R), ("vv", "vv-doc", R),
    ("ts-cli", "quickstarts", R), ("quickstarts", "docs", R), ("quickstarts", "ci", R),
    ("docs", "doc-examples", R), ("ts-cli", "doc-examples", R), ("py-suite", "doc-examples", R), ("doc-examples", "ci", R),
    ("catalog", "interdeps-map", U), ("catalog", "ts-catalog", U), ("catalog", "docs", R), ("catalog", "readme", R),
    ("catalog", "mutation-matrix", U), ("py-suite", "mutation-matrix", R), ("ts-tests", "mutation-matrix", R),
    ("mutation-matrix", "site", R), ("mutation-matrix", "ci", R),
    ("catalog", "py-tests", R), ("catalog", "py-suite", R), ("catalog", "vv-doc", R), ("catalog", "changelog", R),
    ("ts-catalog", "ts-tests", R), ("ts-catalog", "catalog", R), ("py-suite", "py-tests", R),
    ("py-suite", "interdeps-map", U), ("py-suite", "readme", R), ("py-suite", "docs", R), ("py-suite", "pytest-plugin", R),
    ("py-suite", "action", R), ("py-suite", "py-examples", R), ("devnet", "py-tests", R), ("devnet", "evidence", R),
    ("devnet", "docs", R), ("pytest-plugin", "py-tests", R), ("pytest-plugin", "readme", R), ("ts-cli", "ts-tests", R),
    ("ts-cli", "ts-readme", R), ("ts-cli", "interdeps-map", U), ("ts-cli", "action", R), ("ts-suite", "ts-tests", R),
    ("ts-suite", "ts-readme", R), ("ts-suite", "mcp", R), ("ts-suite", "ts-examples", R), ("ts-suite", "distribution", R),
    ("ts-suite", "interdeps-map", U), ("mcp", "mcp-tests", R), ("mcp", "mcp-readme", R), ("mcp", "distribution", R),
    ("mcp", "interdeps-map", U), ("action", "readme", R), ("action", "docs", R), ("action", "interdeps-map", U),
    ("action", "ci", R), ("lean", "docs", R), ("lean", "ci", R), ("corpus-schemas", "corpus", R),
    ("corpus-schemas", "py-tests", R), ("corpus", "docs", R), ("evidence", "docs", R), ("py-examples", "docs", R),
    ("ts-examples", "ts-readme", R), ("readme", "site", R), ("docs", "site", R), ("docs", "readme", R),
    ("docs", "interdeps-map", U), ("readme", "interdeps-map", U), ("ts-readme", "interdeps-map", U),
    ("mcp-readme", "interdeps-map", U), ("community", "interdeps-map", U), ("ci", "community", R),
    ("distribution", "readme", R),
    ("ts-cli", "impl-matrix", R), ("ts-examples", "impl-matrix", R), ("py-examples", "impl-matrix", R),
    ("impl-matrix", "evidence", R),
    ("evidence", "compat-matrix", R), ("compat-matrix", "docs", R), ("compat-matrix", "ci", R),
    ("parity", "docs", R), ("parity", "py-tests", R), ("parity", "evidence", R), ("parity", "ci", R),
    ("parity", "interdeps-map", U), ("py-suite", "parity", R),
]
ACK = re.compile(r"^[ \t]*Interdeps-Ack:[ \t]*(?P<ids>[A-Za-z0-9_.-]+(?:[ \t]*,[ \t]*[A-Za-z0-9_.-]+)*)"
                 r"[ \t]+-[ \t]+(?P<why>\S.*)$", re.M)


def owner(path: str) -> str | None:
    """The first component whose glob matches the path."""
    return next((c for c, _k, globs, _w in COMPONENTS if any(glob_match(path, g) for g in globs)), None)


def coverage(root: str) -> list[str]:
    """Tracked files no component covers, components that cover nothing, and bad edges."""
    files = tracked(root)
    ids = [c for c, *_ in COMPONENTS]
    out = [f"{f}: no component covers it" for f in files if owner(f) is None and f != ".git"]
    owned = {owner(f) for f in files}
    out += [f"component {c} covers no tracked file" for c in ids if c not in owned]
    seen = set()
    for a, b, k in EDGES:
        if a not in ids or b not in ids:
            out.append(f"edge {a} -> {b}: unknown component")
        if k not in (U, R) or a == b or (a, b) in seen:
            out.append(f"edge {a} -> {b}: bad kind, a loop or listed twice")
        seen.add((a, b))
    return out


def acks(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in ACK.finditer(text or ""):
        for i in re.split(r"\s*,\s*", m.group("ids").strip()):
            out[i] = m.group("why").strip()
    return out


def gate(paths: list[str], text: str) -> dict[str, Any]:
    """A touched component fails the gate only for its direct downstream components of kind doc, contract or test
    that are neither touched nor acknowledged. Everything else it reaches is listed for review and never fails."""
    hit = {o for p in paths if (o := owner(p))}
    kind = {c: k for c, k, *_ in COMPONENTS}
    need: dict[str, list[str]] = {}
    review: dict[str, list[str]] = {}
    for a, b, k in EDGES:
        if a in hit and b not in hit:
            (need if kind[b] in GATE_KINDS else review).setdefault(b, []).append(f"downstream of {a} ({k})")
        if b in hit and a not in hit:
            review.setdefault(a, []).append(f"upstream of {b} ({k})")
    near = hit | set(need) | set(review)
    for a, b, k in EDGES:
        if a in near - hit and b not in near:
            review.setdefault(b, []).append(f"two steps out, via {a} ({k})")
    ack = acks(text)
    return {"changed": sorted(hit), "required": dict(sorted(need.items())), "review": dict(sorted(review.items())),
            "missing": sorted(set(need) - set(ack)), "unknown_acks": sorted(set(ack) - set(kind))}


def run_gate(root: str, base: str, head: str) -> int:
    def git(*a: str) -> str:
        p = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
        if p.returncode:
            raise SystemExit(f"git {' '.join(a)} failed: {p.stderr.strip()}")
        return p.stdout
    paths = [x for x in git("diff", "--name-only", "--no-renames", f"{base}...{head}").splitlines() if x]
    g = gate(paths, git("log", "--format=%B", f"{base}..{head}") + "\n" + os.environ.get("PR_BODY", ""))
    touched = ", ".join(g["changed"]) or "none"
    print(f"interdeps gate: {len(paths)} changed file(s) touch {len(g['changed'])} component(s): {touched}")
    for c, why in g["required"].items():
        print(f"  {'ok ' if c not in g['missing'] else 'MISSING'} {c}: {'; '.join(why)}")
    if g["review"]:
        print(f"  review only ({len(g['review'])} component(s), these never fail the gate):")
        for c, why in g["review"].items():
            print(f"    {c}: {'; '.join(why)}")
    for c in g["unknown_acks"]:
        print(f"  Interdeps-Ack names an unknown component: {c}")
    if g["missing"] or g["unknown_acks"]:
        if g["missing"]:
            print("\nTouch these components in the same PR, or acknowledge them in the PR body or a commit message:\n")
            print(f"Interdeps-Ack: {', '.join(g['missing'])} - <why they need no change>")
        return 1
    print("interdeps gate: ok")
    return 0


# ---------------- the map ----------------
def short(s: str, n: int = 48) -> str:
    s = s.replace('"', "'")
    return s if len(s) <= n else s[:n].rstrip() + "..."


def cell(xs: Any) -> str:
    xs = list(xs)
    return ", ".join(xs) if xs else "-"


def build(root: str) -> str:
    ts = tasks(root)
    ids = {t["id"] for t in ts}
    needed: dict[str, list[str]] = {}
    for t in ts:
        for d in t.get("depends_on", []):
            needed.setdefault(d, []).append(t["id"])
    cat = catalog(root)
    plan = planned(ts)
    files = tracked(root)
    code = [f for f in files if (f.startswith(("src/", "ts/src/", "ts/mcp/src/", "ts/example/")) or f == "action.yml")
            and f.endswith((".py", ".ts", ".yml"))]
    tests = [f for f in files if f.startswith(("tests/", "ts/test/", "ts/mcp/test/")) and f.endswith((".py", ".ts"))
             and f != "tests/test_interdeps.py"]  # its fixtures name made-up and planned ids
    docs = doc_files(root)
    named: dict[str, dict[str, list[str]]] = {}
    for kind, group in (("code", code), ("tests", tests), ("docs", docs)):
        for f in group:
            for c in check_ids_in(read(root, f)):
                named.setdefault(c, {}).setdefault(kind, []).append(f)

    o = ["# Interdependency map", "",
         "Generated by `python3 tools/interdeps.py` from `proofline.json`, the unmerged addenda in `docs/proposals/`, "
         "`vv/claims.json`, `src/x402conf/spec.py` and the tracked tree. Don't edit it by hand: "
         "`python3 tools/interdeps.py --check` fails in CI when it is stale, and `--drift` fails when the docs and the "
         "code disagree on check ids, CLI flags, Action inputs or versions.", "",
         "Status: done means the task is claimed in `vv/claims.json` and `tools/vv.py` holds it to every mandatory "
         "criterion; signed means it is in the owner-signed contract and still open; proposed means it sits in an "
         "unmerged addendum and binds nothing yet.", "", "## Task graph", "", "```mermaid", "graph LR"]
    node = {"done": ("[", "]"), "signed": ("[", "]"), "proposed": ("(", ")")}
    for t in ts:
        a, b = node[t["_status"]]
        o.append(f'  {t["id"].replace("-", "_")}{a}"{t["id"]}<br/>{short(t["title"])}"{b}')
    for t in ts:
        for d in t.get("depends_on", []):
            o.append(f'  {d.replace("-", "_")} --> {t["id"].replace("-", "_")}')
    o.append("  classDef done fill:#e6f4ea,stroke:#2e7d32")
    o.append("  classDef proposed stroke-dasharray: 4 3")
    # One class statement per task, not one line for all: two pull requests that each claim a task then change two
    # different lines of the map, and git merges them without a conflict.
    for st in ("done", "proposed"):
        o += [f'  class {t["id"].replace("-", "_")} {st}' for t in ts if t["_status"] == st]
    o += ["```", "", "Green boxes are done, plain boxes signed and open, round dashed boxes proposed.", ""]
    missing = sorted({d for t in ts for d in t.get("depends_on", []) if d not in ids})
    if missing:
        o += [f"Dependencies on tasks that are in no contract or addendum here: {', '.join(missing)}.", ""]

    o += ["## Tasks", "",
          "| task | phase | status | depends on | needed by | requirements | criteria | scope |",
          "|---|---|---|---|---|---|---|---|"]
    for t in ts:
        crit = t.get("criteria", [])
        kinds: dict[str, int] = {}
        for c in crit:
            k = c.get("verifier", {}).get("type", "?")
            kinds[k] = kinds.get(k, 0) + 1
        scope = "; ".join(f"`{p}`" for p in t.get("scope", {}).get("allow", [])) or "-"
        o.append(f"| {t['id']} {t['title']} | {t.get('phase', '-')} | {t['_status']} | {cell(t.get('depends_on', []))} | "
                 f"{cell(sorted(needed.get(t['id'], []), key=task_key))} | {cell(t.get('requirements', []))} | "
                 f"{len(crit)} ({', '.join(f'{k} {n}' for k, n in sorted(kinds.items()))}) | {scope} |")

    o += ["", "## Checks", "",
          "Built checks are the entries in `src/x402conf/spec.py` CATALOG (and `ts/src/catalog.ts`, which a test "
          "keeps identical). Planned checks are named in a task title and not built yet. The code, tests and docs "
          "columns list the tracked files that name the check id.", "",
          "| check | status | profile | spec basis | upstream | tasks | code | tests | docs |",
          "|---|---|---|---|---|---|---|---|---|"]
    every = sorted(set(cat) | set(plan), key=lambda c: (PREFIXES.index(c[0]), int(re.sub(r"\D", "", c)), c))
    for c in every:
        e = cat.get(c, {})
        n = named.get(c, {})
        up = str(e.get("upstream", "")).replace("x402-foundation/x402", "")
        o.append(f"| {c} | {'built' if e else 'planned'} | {e.get('profile', '-')} | "
                 f"{str(e.get('basis', '-')).replace('|', '/')} | {up or '-'} | "
                 f"{cell(sorted(set(plan.get(c, [])), key=task_key))} | {cell(n.get('code', []))} | "
                 f"{cell(n.get('tests', []))} | {cell(n.get('docs', []))} |")
    o += ["", "Upstream references are issue and PR numbers in x402-foundation/x402.", ""]

    o += ["## Components", "",
          "Every tracked file belongs to one component (`COMPONENTS` in `tools/interdeps.py`, first match wins). An update "
          "edge means the downstream component changes in the same change, a review edge means it is read and changed if "
          "the change reaches it. The PR gate (`--gate`) fails only when a touched component's direct downstream doc, "
          "contract or test component is neither touched nor acknowledged with `Interdeps-Ack: <component> - <reason>`; "
          "everything else it reaches is listed for review.", "", "```mermaid", "graph LR"]
    for c, k, _g, _w in COMPONENTS:
        o.append(f'  {c.replace("-", "_")}["{c}<br/>{k}"]')
    for a, b, k in EDGES:
        o.append(f'  {a.replace("-", "_")} {"==>" if k == U else "-.->"} {b.replace("-", "_")}')
    # No per-component file count: it changes whenever two pull requests add files in parallel, and each merge would
    # leave the other's committed map stale. The patterns are the structure; --check still fails on a file no
    # component covers and on a component that covers none.
    o += ["```", "", "| component | kind | covers | what |", "|---|---|---|---|"]
    for c, k, g, w in COMPONENTS:
        o.append(f"| {c} | {k} | {'; '.join(f'`{x}`' for x in g)} | {w} |")
    o += ["", "| from | to | kind |", "|---|---|---|"] + [f"| {a} | {b} | {k} |" for a, b, k in EDGES]
    gaps = [f for f in files if owner(f) is None]
    if gaps:
        o += ["", "Files no component covers: " + ", ".join(f"`{f}`" for f in gaps)]
    o.append("")

    o += ["## Entry points", "", "Every entry point is a thin wrapper over the same suite and corpus.", "",
          "| entry point | code | in this tree | how users reach it |", "|---|---|---|---|"]
    for name, path, how in ENTRY_POINTS:
        o.append(f"| {name} | `{path}` | {'yes' if path in files else 'not yet'} | `{how}` |")
    o += ["", "## CLI flags and Action inputs", "", "| surface | names |", "|---|---|"]
    for tool, fl in sorted(code_flags(root).items()):
        o.append(f"| {tool} | {', '.join(f'`{f}`' for f in sorted(fl))} |")
    o.append(f"| action.yml inputs | {', '.join(f'`{i}`' for i in action_inputs(root))} |")
    o += action_params(root)
    o += ["", "## Versions", "", "| file | version |", "|---|---|"]
    for f, v in sorted(versions(root).items()):
        o.append(f"| `{f}` | {v} |")
    return "\n".join(o) + "\n"


def action_params(root: str) -> list[str]:
    """Upstream and downstream of each Action step: the inputs it consumes, the files it writes and the step outputs
    it sets, read from action.yml, then each input with the steps that consume it."""
    act = read(root, "action.yml")
    if "\n  steps:" not in act:
        return []
    steps = re.split(r"(?m)^    - name: ", act.split("\n  steps:", 1)[1])[1:]
    rows, users = [], {}
    for st in steps:
        name = st.split("\n", 1)[0].strip()
        ins = sorted(set(re.findall(r"inputs\.([a-z][a-z0-9-]*)", st)))
        files = sorted(set(re.findall(r"\$X402C_DIR/([\w.-]+)", st)) - {"evidence"})
        outs = sorted(set(re.findall(r"echo \"([a-z][a-z0-9-]*)=", st)))
        ids = sorted(check_ids_in(name), key=lambda c: (PREFIXES.index(c[0]), int(re.sub(r"\D", "", c)), c))
        for i in ins:
            users.setdefault(i, []).append(name)
        rows.append(f"| {name.replace('|', '/')} | {cell(ids)} | {cell([f'`{i}`' for i in ins])} | "
                    f"{cell([f'`{f}`' for f in files])} | {cell([f'`{x}`' for x in outs])} |")
    o = ["", "## Action parameters: upstream and downstream", "",
         "Read from `action.yml`: each step, the check ids its name gives, the inputs it consumes (upstream), and what it "
         "produces for the steps and jobs after it (downstream): the files it names under `results-dir` and the step "
         "outputs it sets. The Action's own outputs (`result`, `sarif`, `junit`, `badge`, `pr-comment`, `evidence-dir`, "
         "`attestation`) point at those files.", "",
         "| step | checks | consumes inputs | writes under results-dir | sets outputs |", "|---|---|---|---|---|"] + rows
    o += ["", "| input | consumed by |", "|---|---|"]
    for i in action_inputs(root):
        o.append(f"| `{i}` | {'; '.join(users.get(i, [])) or 'no step (documentation only)'} |")
    return o



def _major_tag() -> str:
    """The Action's floating tag, from the one place it is derived (agent_surface.major_tag, XC-297)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import agent_surface
    return agent_surface.major_tag(agent_surface.tree_version())


ENTRY_POINTS = [
    ("CLI x402conf (PyPI)", "src/x402conf/cli.py", "pip install x402-conformance"),
    ("CLI x402-conformance-svm (npm)", "ts/src/cli.ts", "npx x402-conformance-svm"),
    ("GitHub Action", "action.yml", f"uses: atsp-protocol/x402-conformance@{_major_tag()}"),
    ("TypeScript library and matchers", "ts/src/testing.ts", "import from x402-conformance-svm"),
    ("MCP server", "ts/mcp/src/server.ts", "npx x402-conformance-mcp"),
    ("Vercel AI SDK tools", "ts/mcp/src/ai-sdk.ts", "x402-conformance-mcp/ai-sdk"),
    ("LangChain.js tools", "ts/mcp/src/langchain.ts", "x402-conformance-mcp/langchain"),
    ("pytest plugin", "src/x402conf/pytest_plugin.py", "pytest -p x402conf"),
    ("Docker image", "ts/docker/Dockerfile", "docker run ghcr.io/atsp-protocol/x402-conformance"),
    ("GitLab CI component", "ts/ci/gitlab/x402-conformance.yml", "include: component"),
]


# ---------------- drift ----------------
def drift(root: str) -> list[str]:
    problems: list[str] = []
    ts = tasks(root)
    cat = catalog(root)
    known = set(cat) | set(planned(ts))
    for t in ts:
        known |= check_ids_in(t.get("title", "") + " " + t.get("description", ""))
    docs = doc_files(root)
    in_docs: dict[str, set[str]] = {}
    for d in docs:
        for c in check_ids_in(read(root, d)):
            in_docs.setdefault(c, set()).add(d)
    for c in sorted(set(in_docs) - known):
        problems.append(f"check id {c} is named in {', '.join(sorted(in_docs[c]))} but is neither built nor planned")
    for c in sorted(set(cat) - set(in_docs)):
        problems.append(f"check id {c} is built but no doc names it")
    text = "\n".join(read(root, d) for d in docs)
    have = code_flags(root)
    named = doc_flags(root)
    for tool in sorted(have):
        for f in sorted(set(named[tool]) - have[tool]):
            problems.append(f"{tool} flag {f} is in {', '.join(sorted(named[tool][f]))} but not in the code")
        for f in sorted(have[tool] - {"--help"}):
            if not re.search(rf"(?<![\w-]){re.escape(f)}(?![\w-])", text):
                problems.append(f"{tool} flag {f} is in the code but no doc names it")
    inputs = set(action_inputs(root))
    used = doc_action_inputs(root)
    for i in sorted(set(used) - inputs):
        problems.append(f"Action input {i} is in {', '.join(sorted(used[i]))} but not in action.yml")
    for i in sorted(inputs):
        if not re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", text):
            problems.append(f"Action input {i} is in action.yml but no doc names it")
    v = versions(root)
    if len(set(v.values())) > 1:
        problems.append("package versions disagree: " + ", ".join(f"{f}={x}" for f, x in sorted(v.items())))
    return problems


# ---------------- docs alignment (--docs, --docs --fix) ----------------
# The numbers and tables the docs derive from the code and the contract, checked after every commit. A block between
#     <!-- docs-aligned:NAME -->  and  <!-- /docs-aligned:NAME -->
# is generated here and rewritten by --fix; everything else is hand-written and only checked. Signed files
# (proofline.json, *.sig, guard/**) are read, never written.
BLOCK = re.compile(r"(<!-- docs-aligned:([a-z0-9-]+) -->\n)(.*?)(\n<!-- /docs-aligned:\2 -->)", re.S)
NEVER_WRITE = ("proofline.json", ".sig", "guard/")
# Docs that describe main as it is now. Release notes and the released CHANGELOG sections are history and are not
# held to the current state; the CHANGELOG's Unreleased section is.
CURRENT = ("README.md", "RELEASES.md", "docs/ARCHITECTURE.md", "docs/COVERAGE.md", "docs/ROADMAP.md", "docs/MATRIX.md",
           "docs/USING.md", "docs/RUN-IT-YOURSELF.md", "docs/BADGE.md", "docs/ADOPTION.md", "docs/THREAT-MODEL.md",
           "ts/mcp/README.md", "CONTRIBUTING.md", "SECURITY.md")
# Shipped text outside the docs that names check ranges: the Action, the CLI help, the MCP tools, the npm README, the
# site and the bug form. The F range rule reads these too (XC-173).
RANGE_TEXTS = ("action.yml", "src/x402conf/cli.py", "src/x402conf/harness.py", "ts/mcp/src/tools.ts", "ts/README.md",
               "docs/site/index.html", ".github/ISSUE_TEMPLATE/bug.yml")
# Every module the architecture page has to name. A row may name a file, its directory (with the trailing slash) or,
# for the Lean models, the file name.
MODULE_GLOBS = ("src/x402conf/*.py", "src/x402conf/devnet/*.py", "ts/src/*.ts", "tools/*", "lean/X402Conformance/*.lean")
MODULE_SKIP = ("src/x402conf/__init__.py", "src/x402conf/__main__.py", "src/x402conf/devnet/__init__.py")
GENERATORS = (  # (tool, args to check, args to write) run with --root; the interdependency map is written last
    ("tools/build_coverage.py", ("--check",), ()),
    ("tools/mutation_matrix.py", ("--check",), ("--write",)),
    ("tools/compat_matrix.py", ("--check",), ("--write",)),
    ("tools/matrix_rows.py", ("--check",), ("--write",)),
    ("tools/load_page.py", ("--check",), ()),
    ("tools/reviews.py", ("--docs", "--check"), ("--docs",)),
    ("tools/coverage_ledger.py", ("--check",), ("--write",)),
    ("tools/open_cells.py", ("--write", "--check"), ("--write",)),
    ("tools/open_cells.py", ("--roadmap", "--check"), ("--roadmap", "--check")),
)


def released(root: str) -> str:
    """The latest release: the first dated `## X.Y.Z (YYYY-MM-DD)` heading in CHANGELOG.md."""
    m = re.search(r"^## (\d+\.\d+\.\d+) \(\d{4}-\d{2}-\d{2}\)", read(root, "CHANGELOG.md"), re.M)
    return m.group(1) if m else ""


def unreleased(text: str) -> tuple[int, int]:
    """Start and end offsets of the CHANGELOG's `## Unreleased` section, or (-1, -1)."""
    m = re.search(r"^## Unreleased[^\n]*\n", text, re.M)
    if not m:
        return -1, -1
    n = re.search(r"^## ", text[m.end():], re.M)
    return m.start(), m.end() + n.start() if n else len(text)


def contract_state(root: str) -> dict[str, Any]:
    c = json.loads(read(root, "proofline.json") or "{}")
    signed = c.get("tasks", [])
    claims = set(json.loads(read(root, "vv/claims.json") or "{}").get("done", []))
    crit = [a for t in signed for a in t.get("criteria", [])]
    return {"tasks": len(signed), "criteria": len(crit), "mandatory": sum(1 for a in crit if a.get("mandatory")),
            "done": sorted((t["id"] for t in signed if t["id"] in claims), key=task_key),
            "open": sorted((t["id"] for t in signed if t["id"] not in claims), key=task_key),
            "signed": {t["id"] for t in signed},
            "proposed": sorted((t["id"] for t in tasks(root) if t["_status"] == "proposed"), key=task_key)}


def id_list(ids: list[str]) -> str:
    """XC-51, XC-52, XC-53 -> 'XC-51 to XC-53'; runs of three or more consecutive numbers are shortened."""
    out: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if len(run) >= 3:
            out.append(f"{run[0]} to {run[-1]}")
        else:
            out.extend(run)
        run.clear()

    for i in ids:
        m, p = re.fullmatch(r"XC-(\d+)", i), re.fullmatch(r"XC-(\d+)", run[-1]) if run else None
        if m and p and int(m.group(1)) == int(p.group(1)) + 1:
            run.append(i)
            continue
        flush()
        (run if m else out).append(i)
    flush()
    return ", ".join(out)


# This repository on GitHub. README links to its own files are absolute, so they work where the README is shown off
# GitHub (PyPI, npm); broken_links maps them back to paths and holds them to the same rule as relative links.
SELF = "https://github.com/atsp-protocol/x402-conformance"


def open_cells(root: str) -> int:
    """The number tools/open_cells.py wrote (XC-391); its own --check, one of GENERATORS, holds the file to the code."""
    return int(json.loads(read(root, "docs/site/open-cells.json") or '{"count": 0}')["count"])


def render_blocks(root: str) -> dict[tuple[str, str], str]:
    cat = catalog(root)
    prof = {p: sum(1 for e in cat.values() if e.get("profile") == p) for p in ("normative", "security-profile", "resilience")}
    fams = sorted({c[0] for c in cat})
    st = contract_state(root)
    rel = released(root)
    major = rel.split(".")[0] if rel else "1"
    counts = (f"The catalogue has {len(cat)} checks in {len(fams)} families: {prof['normative']} normative, "
              f"{prof['security-profile']} security profile and {prof['resilience']} resilience "
              f"([docs/COVERAGE.md]({SELF}/blob/main/docs/COVERAGE.md)); "
              f"{open_cells(root)} cells of the coverage are open ([the list]({SELF}/blob/main/docs/COVERAGE.md#open-cells)). "
              f"The contract, `proofline.json`, has {st['tasks']} tasks and "
              f"{st['criteria']} acceptance criteria; {len(st['done'])} tasks are claimed done, and CI holds each of them "
              f"to every criterion ([docs/VV.md]({SELF}/blob/main/docs/VV.md)).")
    # XC-224-AC04 as signed: the README's counts line names no unsigned addendum; the pending ones are named in VV.md
    vv = (f"**At a glance** (generated from `proofline.json` and `vv/claims.json`): {st['tasks']} tasks and "
          f"{st['criteria']} acceptance criteria, {st['mandatory']} of them mandatory, one row each below. "
          f"{len(st['done'])} tasks are claimed done. {len(st['open'])} signed tasks are open: {id_list(st['open'])}.")
    if st["proposed"]:
        vv += f" {len(st['proposed'])} more are proposed in unsigned addenda ({id_list(st['proposed'])})."
    return {
        ("README.md", "counts"): counts,
        ("README.md", "pins"): (f"Pin `x402-conformance=={rel}`, `x402-conformance-svm@{rel}` or the Action at `@v{rel}` if "
                                f"you want a fixed version; `@v{major}` follows the latest {major}.x release."),
        ("docs/ARCHITECTURE.md", "status"): (f"Status: experimental. The latest release is {rel}; this page describes "
                                             "`main`. Expect changes."),
        ("docs/VV.md", "summary"): vv,
    }


def fix_changelog(root: str, text: str) -> str:
    """In the Unreleased section, a task that is now signed into proofline.json is no longer 'proposed'."""
    a, b = unreleased(text)
    if a < 0:
        return text
    signed = contract_state(root)["signed"]

    def sub(m: re.Match[str]) -> str:
        if m.group(3) not in signed:
            return m.group(0)
        return ("Task " if m.group(2) == "P" and not m.group(1) else "task ") + m.group(3)

    return text[:a] + re.sub(r"\b(the )?([Pp])roposed task (XC-M?\d+)", sub, text[a:b]) + text[b:]


def ids_near(segment: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(r"XC-(\d+) to XC-(\d+)", segment):
        out += [f"XC-{n}" for n in range(int(m.group(1)), int(m.group(2)) + 1)]
    return out + re.findall(r"XC-M?\d+", segment)


def stale_proposed(root: str, path: str, text: str, signed: set[str]) -> list[str]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"\b[Pp]roposed\b", line):
            seg = re.split(r"\||(?<=[a-z0-9)])\. ", line[max(0, m.start() - 120):m.start()])[-1]
            seg += line[m.end():m.end() + 12].split("|")[0] if line[m.end():].startswith(" task") else ""
            hit = sorted(set(ids_near(seg)) & signed, key=task_key)
            if hit:
                out.append(f"{path}:{n}: calls {', '.join(hit)} proposed, but it is signed into proofline.json")
    return out


def spec_rows(text: str) -> set[str]:
    have: set[str] = set()
    for m in re.finditer(r"^\| ?([A-Z]\d+[a-z]?)(?:-([A-Z])?(\d+))? ?\|", text, re.M):
        first = m.group(1)
        have.add(first)
        if m.group(3):
            p, lo = first[0], int(re.sub(r"\D", "", first))
            have |= {f"{p}{i}" for i in range(lo, int(m.group(3)) + 1)}
    return have


def align_problems(root: str) -> list[str]:
    p: list[str] = []
    files = tracked(root)
    cat = catalog(root)
    st = contract_state(root)
    # generated blocks
    for (path, name), body in render_blocks(root).items():
        text = read(root, path)
        blocks = {m.group(2): m.group(3) for m in BLOCK.finditer(text)}
        if name not in blocks:
            p.append(f"{path}: no docs-aligned:{name} block (add the two marker comments, then run --docs --fix)")
        elif blocks[name] != body:
            p.append(f"{path}: the docs-aligned:{name} block is stale: run python3 tools/interdeps.py --docs --fix")
    ch = read(root, "CHANGELOG.md")
    if not re.match(r"# Changelog\n## Unreleased\b", ch):
        p.append("CHANGELOG.md: the first section is not `## Unreleased`")
    if fix_changelog(root, ch) != ch:
        p.append("CHANGELOG.md: the Unreleased section calls a signed task proposed: run --docs --fix")
    # versions: every package agrees, and none is behind the latest release in the CHANGELOG
    v, rel = versions(root), released(root)
    key = lambda s: tuple(int(x) for x in re.findall(r"\d+", s))  # noqa: E731
    for f, x in sorted(v.items()):
        if rel and x and key(x) < key(rel):
            p.append(f"version: {f} is {x}, behind the latest release in CHANGELOG.md ({rel})")
    # SPEC.md, FIXES.md and COVERAGE.md name every built check
    rows = spec_rows(read(root, "docs/SPEC.md"))
    for c in sorted(cat, key=lambda c: (PREFIXES.index(c[0]), int(re.sub(r"\D", "", c)), c)):
        base = re.sub(r"[a-z]$", "", c)
        if c not in rows and base not in rows:
            p.append(f"docs/SPEC.md: no row for {c}")
        if not re.search(rf"(?m)^#+ [^\n]*(?<![A-Za-z0-9]){re.escape(c)}(?![0-9a-z])", read(root, "docs/FIXES.md")):
            p.append(f"docs/FIXES.md: no section for {c}")
    # VV.md: one row per criterion, none for a criterion the contract doesn't have
    vv = read(root, "docs/VV.md")
    want = {a["id"]: a.get("statement", "") for t in json.loads(read(root, "proofline.json") or "{}").get("tasks", [])
            for a in t.get("criteria", [])}
    # A criterion id may carry one lowercase letter after the digits, as a split half does (XC-02-AC09b). The same
    # optional suffix is allowed wherever a criterion id is read off a docs/VV.md row (VV_ROW below).
    CRIT = r"XC-M?\d+-AC\d+[a-z]?"
    got = re.findall(rf"^\| XC-M?\d+ \|[^|]*\| ({CRIT}): ", vv, re.M)
    for a in sorted(set(want) - set(got)):
        p.append(f"docs/VV.md: no row for {a}")
    for a in sorted(set(got) - set(want)):
        p.append(f"docs/VV.md: a row for {a}, which is not in proofline.json")
    for a in sorted({a for a in got if got.count(a) > 1}):
        p.append(f"docs/VV.md: more than one row for {a}")
    # every row has as many columns as the header (a cell break lost in an edit shifts the evidence column)
    sep = re.search(r"(?m)^\|(?:\s*-+\s*\|)+\s*$", vv)
    ncol = sep.group(0).count("|") - 1 if sep else 0
    for line in vv.splitlines():
        m = re.match(rf"^\| XC-M?\d+ \|[^|]*\| ({CRIT}): ", line)
        n = len(re.split(r"(?<!\\)\|", line.strip())) - 2
        if m and n != ncol:
            p.append(f"docs/VV.md: the row for {m.group(1)} has {n} columns, the header has {ncol} "
                     f"(an unescaped | or a lost cell break)")
    # the criterion and artefact cells are the signed statement and the signed verifier
    p += vv_rows(root)[0]
    # the architecture page names every module
    arch = read(root, "docs/ARCHITECTURE.md")
    for f in files:
        if f in MODULE_SKIP or not any(fnmatch.fnmatchcase(f, g) for g in MODULE_GLOBS) or "/__pycache__/" in f:
            continue
        parents = [f[:i + 1] for i in range(len(f)) if f[i] == "/"]
        if f"`{f}`" not in arch and not any(f"`{d}`" in arch for d in parents[1:]) and \
                not (f.endswith(".lean") and f"`{os.path.basename(f)}`" in arch):
            p.append(f"docs/ARCHITECTURE.md: the components table doesn't name `{f}`")
    # the Action tables name every input and output: on the README front page or in the full guide it links (XC-292)
    readme = read(root, "README.md") + "\n" + read(root, "docs/GUIDE.md")
    act = read(root, "action.yml")
    outs = re.findall(r"^  ([a-z][a-z0-9-]*):$", act.split("\noutputs:", 1)[1].split("\nruns:", 1)[0], re.M) \
        if "\noutputs:" in act else []
    for i in action_inputs(root):
        if not re.search(rf"(?m)^\| [^|]*`{re.escape(i)}`[^|]*\|", readme):
            p.append(f"README.md / docs/GUIDE.md: the Action inputs table has no row for `{i}`")
    for o in outs:
        if not re.search(rf"(?m)^\| `{re.escape(o)}` \|", readme):
            p.append(f"README.md / docs/GUIDE.md: the Action outputs table has no row for `{o}`")
    # current-state docs and shipped text: an F range is the devnet F1 to F6 or the offline run's F1 to its last check; or the
    # line names exactly the checks that the offline run asks, its gaps left out (F1-F15, F20-F24)
    offline = offline_fs(root)
    fmax = max(offline, default=0)
    for path in CURRENT + RANGE_TEXTS:
        text = read(root, path)
        if path == "docs/COVERAGE.md":
            text = re.sub(r"<!-- generated from.*?<!-- end generated -->", "", text, flags=re.S)
        for n, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"(?<![A-Za-z0-9])F1(?:-| to )F(\d+)\b", line):
                if int(m.group(1)) not in (6, fmax) and named_fs(line) != offline:
                    p.append(f"{path}:{n}: names {m.group(0)}; the offline self-test is F1 to F{fmax} and devnet F1 to F6")
        p += stale_proposed(root, path, text, st["signed"])
    a, b = unreleased(ch)
    if a >= 0:
        p += stale_proposed(root, "CHANGELOG.md (Unreleased)", ch[a:b], st["signed"])
    # relative links and anchors in the tracked Markdown
    p += broken_links(root, files)
    return p


def named_fs(line: str) -> set[int]:
    """The numbers of the F checks that a line names: F1-F15 and F1 to F15 are fifteen of them, F3a is F3."""
    ends = re.findall(r"(?<![A-Za-z0-9])F(\d+)a?(?:(?:-| to )F(\d+))?\b", line)
    return {n for a, b in ends for n in range(int(a), int(b or a) + 1)}


def offline_fmax(root: str) -> int:
    """The last numbered F check `x402conf offline` runs. A catalogue check no mode runs (F16 in 1.7.0) does not extend it."""
    return max(offline_fs(root), default=0)


def offline_fs(root: str) -> set[int]:
    """The numbered F checks `x402conf offline` runs, read from harness.check_safety: its result titles ("F3 ...") and its
    _fN( calls."""
    src = read(root, "src/x402conf/harness.py")
    body = src.split("\ndef check_safety(", 1)[1].split("\ndef ", 1)[0] if "\ndef check_safety(" in src else ""
    return {int(n) for n in re.findall(r'"F(\d+)a? ', body) + re.findall(r"\b_f(\d+)a?\(", body)}


def anchors(text: str) -> set[str]:
    out = set(re.findall(r'<a id="([^"]+)"', text))
    for h in re.findall(r"^#+ (.*)$", re.sub(r"```.*?```", "", text, flags=re.S), re.M):
        out.add(re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-"))
    return out


def broken_links(root: str, files: list[str]) -> list[str]:
    out = []
    # Vendored upstream specs link to files and headings this snapshot does not contain.
    skip = ("corpus/cases/", "evidence/", "docs/proposals/", "docs/spec-snapshots/")
    md = [f for f in files if f.endswith(".md") and not f.startswith(skip)]
    for f in md:
        text = re.sub(r"```.*?```", "", read(root, f), flags=re.S)
        # inline code is not a link: a criterion's regex in a VV cell (`[\x22](x402_[a-z_]+)`) only looks like one. A
        # real link whose text is code ([`docs/X.md`](docs/X.md)) keeps its ](...) and is still checked.
        text = re.sub(r"`[^`\n]*`", "", text)
        for m in re.finditer(r"\]\(([^)\s]+)\)", text):
            u = m.group(1)
            own = re.match(rf"^{re.escape(SELF)}/(?:blob|tree)/[^/?#]+/([^?#]*)(?:\?[^#]*)?(#.*)?$", u)
            if own:
                # an absolute link to this repository's own file or folder: checked like a relative one, from the root
                path, anc = own.group(1).rstrip("/"), (own.group(2) or "#")[1:]
                tgt = os.path.normpath(path) if path else "."
                if tgt == ".." or tgt.startswith("../") or os.path.isabs(tgt):
                    out.append(f"{f}: link to {u}: the path leaves the repository")
                    continue
            elif re.match(r"^[a-z]+:", u):
                continue
            else:
                path, _, anc = u.partition("#")
                tgt = os.path.normpath(os.path.join(os.path.dirname(f), path)) if path else f
            if not os.path.exists(os.path.join(root, tgt)):
                out.append(f"{f}: link to {u}: {tgt} does not exist")
            elif anc and tgt.endswith(".md") and anc.lower() not in anchors(read(root, tgt)):
                out.append(f"{f}: link to {u}: {tgt} has no #{anc}")
    return out


def run_tool(root: str, tool: str, args: tuple[str, ...]) -> tuple[int, str]:
    if not os.path.exists(os.path.join(root, tool)):
        return 0, ""
    r = subprocess.run([sys.executable, os.path.join(root, tool), *args, "--root", root], capture_output=True, text=True,
                       timeout=600)
    return r.returncode, (r.stdout + r.stderr).strip()


# docs/VV.md rows. The criterion and artefact cells of a row are written from the signed contract by one rule, so a
# row cannot quote a file, an older command or a flattened heredoc in place of what was signed:
#   criterion  "<id>: <statement>"
#   artefact   command      the signed cmd as code, one code span per line of it, the lines joined by <br>
#              grep         `<file>` must be <present|absent> for `<pattern>`
#              file_exists  `<path>`
#              metric       `<cmd>` → `<key> <op> <value>`
#              scope        changed files ⊆ scope.allow
#              pushed       HEAD on origin/main
# In either cell every | is written \| (a table cell cannot hold a bare one). A code span takes a fence one backtick
# longer than the longest run of backticks in its text. The statement is plain text, so each of \ ` * _ < [ ~ & $ in
# it takes a backslash too. GitHub then shows both cells character for character as signed.
VV_ROW = re.compile(r"^\| XC-M?\d+ \|[^|]*\| (XC-M?\d+-AC\d+[a-z]?): ")
VV_CELL = re.compile(r"(?<!\\)\|")


def vv_code(text: str) -> str:
    """text as one Markdown code span inside a table cell. Empty text gives nothing: there is no empty code span."""
    if not text:
        return ""
    fence = "`" * (max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    # CommonMark strips one space from each end of a span that has both, and a backtick at an end would join the fence
    pad = " " if text[0] == "`" or text[-1] == "`" or (text[0] == " " == text[-1] and text.strip(" ")) else ""
    return fence + pad + text.replace("|", "\\|") + pad + fence


def vv_lines(text: str) -> str:
    return "<br>".join(vv_code(line) for line in text.split("\n"))


def vv_artefact(verifier: dict) -> str | None:
    """The artefact cell for a signed verifier; None for a verifier type this page has no rule for."""
    kind = verifier.get("type")
    if kind == "command":
        return vv_lines(str(verifier.get("cmd", "")))
    if kind == "grep":
        return f"{vv_lines(str(verifier.get('file', '')))} must be {verifier.get('must')} for " \
               f"{vv_lines(str(verifier.get('pattern', '')))}"
    if kind == "file_exists":
        return vv_lines(str(verifier.get("path", "")))
    if kind == "metric":
        return f"{vv_lines(str(verifier.get('cmd', '')))} → " \
               f"{vv_code(' '.join(str(verifier.get(k)) for k in ('key', 'op', 'value')))}"
    return {"scope": "changed files ⊆ scope.allow", "pushed": "HEAD on origin/main"}.get(str(kind))


def vv_criterion(crit: dict) -> str:
    """The criterion cell: the signed statement as plain text. Each character Markdown would read as markup takes a
    backslash, so <slug> is not dropped as a tag and __future__ is not set in bold."""
    return f"{crit['id']}: " + "<br>".join(re.sub(r"([\\`*_<\[~&|$])", r"\\\1", str(crit.get("statement", ""))).split("\n"))


def vv_columns(text: str) -> tuple[dict[str, int], int]:
    """Column name to piece index, and the number of pieces, as VV_CELL splits the header row above the separator."""
    lines = text.splitlines()
    at = next((i for i, x in enumerate(lines) if re.match(r"^\|(?:\s*-+\s*\|)+\s*$", x)), 0)
    head = VV_CELL.split(lines[at - 1].strip()) if at else []
    return {c.strip(): i for i, c in enumerate(head) if c.strip()}, len(head)


def vv_rows(root: str, fix: bool = False) -> tuple[list[str], str]:
    """Problems in the criterion and artefact cells of docs/VV.md, and the page with those cells rewritten when fix."""
    text = read(root, "docs/VV.md")
    crits = {a["id"]: a for t in json.loads(read(root, "proofline.json") or "{}").get("tasks", [])
             for a in t.get("criteria", []) if isinstance(a, dict) and "id" in a}
    cols, width = vv_columns(text)
    problems: list[str] = []
    if not {"criterion", "artefact"} <= set(cols):
        return (["docs/VV.md: the table has no criterion or no artefact column"] if crits else []), text
    out = []
    for line in text.split("\n"):
        m = VV_ROW.match(line)
        cells = VV_CELL.split(line.strip())
        if not m or m.group(1) not in crits or len(cells) != width:
            out.append(line)            # a row of the wrong width or for no criterion is reported by the checks above
            continue
        crit = crits[m.group(1)]
        want = {"criterion": vv_criterion(crit), "artefact": vv_artefact(crit.get("verifier") or {})}
        if want["artefact"] is None:
            problems.append(f"docs/VV.md: no rule for writing a verifier of type "
                            f"{(crit.get('verifier') or {}).get('type')!r} ({m.group(1)}): add one to vv_artefact")
            out.append(line)
            continue
        for name in ("criterion", "artefact"):
            if cells[cols[name]].strip() != want[name]:
                if fix:
                    cells[cols[name]] = f" {want[name]} "
                else:
                    what = "signed statement" if name == "criterion" else \
                        f"signed {(crit.get('verifier') or {}).get('type')} verifier"
                    problems.append(f"docs/VV.md: the {name} cell of {m.group(1)} is not its {what} as this page "
                                    f"writes one: run python3 tools/interdeps.py --docs --fix")
        out.append("|".join(cells) if fix else line)
    return problems, "\n".join(out)


def docs_fix(root: str) -> list[str]:
    """Rewrite every generated block and table, then the interdependency map. Returns the files it changed."""
    changed: list[str] = []
    by_file: dict[str, dict[str, str]] = {}
    for (path, name), body in render_blocks(root).items():
        by_file.setdefault(path, {})[name] = body
    for path, blocks in by_file.items():
        old = read(root, path)
        new = BLOCK.sub(lambda m, b=blocks: m.group(1) + b.get(m.group(2), m.group(3)) + m.group(4), old)
        if path == "CHANGELOG.md":
            new = fix_changelog(root, new)
        if new != old:
            write(root, path, new)
            changed.append(path)
    old = read(root, "docs/VV.md")
    new = vv_rows(root, fix=True)[1]
    if new != old:
        write(root, "docs/VV.md", new)
        changed.append("docs/VV.md (criterion and artefact cells)")
    old = read(root, "CHANGELOG.md")
    if fix_changelog(root, old) != old:
        write(root, "CHANGELOG.md", fix_changelog(root, old))
        changed.append("CHANGELOG.md")
    for tool, check, fix in GENERATORS:
        if run_tool(root, tool, check)[0] != 0:
            rc, out = run_tool(root, tool, fix)
            changed.append(f"{tool} ({'rewrote its output' if rc == 0 else 'failed: ' + out[-200:]})")
    if read(root, MAP) != build(root):
        write(root, MAP, build(root))
        changed.append(MAP)
    return changed


def write(root: str, path: str, text: str) -> None:
    assert not path.startswith(NEVER_WRITE) and not path.endswith(NEVER_WRITE), f"refusing to write signed file {path}"
    with open(os.path.join(root, path), "w", encoding="utf-8") as f:
        f.write(text)


def run_docs(root: str, fix: bool) -> int:
    if fix:
        for c in docs_fix(root):
            print(f"docs-aligned: fixed {c}")
    problems = align_problems(root)
    # The generators' --check runs only read, and each is its own subprocess of several seconds: run them side by side and
    # report in GENERATORS order, so the output is what the one-after-another loop printed (XC-02's discover run calls
    # --docs many times).
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(GENERATORS)) as pool:
        checked = list(pool.map(lambda g: run_tool(root, g[0], g[1]), GENERATORS))
    for (tool, check, _fix), (rc, out) in zip(GENERATORS, checked, strict=True):
        if rc:
            problems.append(f"{tool} {' '.join(check)}: {out.splitlines()[-1] if out else 'failed'}")
    if read(root, MAP) != build(root):
        problems.append(f"{MAP} is stale: run python3 tools/interdeps.py --docs --fix")
    problems += [f"drift: {x}" for x in drift(root)]
    for x in problems:
        print("docs-aligned:", x, file=sys.stderr)
    print(f"docs-aligned: {len(problems)} problem(s)" + ("" if problems or fix else "; every generated block is current"))
    if problems and not fix:
        print("docs-aligned: run python3 tools/interdeps.py --docs --fix, review the diff, fix the rest by hand",
              file=sys.stderr)
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if "--root" in argv:
        root = os.path.abspath(argv[argv.index("--root") + 1])
    if "--gate" in argv:
        if "--base" not in argv:
            print("usage: tools/interdeps.py --gate --base REF [--head REF]", file=sys.stderr)
            return 2
        head = argv[argv.index("--head") + 1] if "--head" in argv else "HEAD"
        return run_gate(root, argv[argv.index("--base") + 1], head)
    if "--docs" in argv:
        return run_docs(root, "--fix" in argv)
    if "--check" in argv:
        want = build(root)
        bad = coverage(root)
        for x in bad:
            print("coverage:", x, file=sys.stderr)
        if read(root, MAP) != want:
            print(f"{MAP} is stale: run python3 tools/interdeps.py and commit it", file=sys.stderr)
            return 1
        if bad:
            return 1
        print(f"{MAP} is up to date and every tracked file is in a component")
        return 0
    if "--drift" in argv:
        p = drift(root)
        for x in p:
            print("drift:", x, file=sys.stderr)
        print(f"{len(p)} drift problem(s)")
        return 1 if p else 0
    if "--versions" in argv:
        want_v = argv[argv.index("--versions") + 1] if argv.index("--versions") + 1 < len(argv) else ""
        at = argv[argv.index("--at") + 1] if "--at" in argv and argv.index("--at") + 1 < len(argv) else None
        v = versions(root, at)
        if at and not v:
            print(f"version: git ref {at} has no versioned files (does the ref exist here?)", file=sys.stderr)
        bad = {f: x for f, x in v.items() if x != want_v}
        for f, x in sorted(bad.items()):
            print(f"version: {f} is {x}, not {want_v}", file=sys.stderr)
        print(f"{len(v) - len(bad)}/{len(v)} version(s) are {want_v}" + (f" at {at}" if at else ""))
        return 1 if bad or not v or not want_v else 0
    with open(os.path.join(root, MAP), "w", encoding="utf-8") as f:
        f.write(build(root))
    print(f"wrote {MAP}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
