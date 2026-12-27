#!/usr/bin/env python3
"""A reference runner for agent/adopt.json and agent/adopt-2.json, and the check of anybody's run (XC-371, XC-380,
agent/conformance/README.md).

    python3 tools/adopt_runner.py                          walk every fixture and hold each end state to its expected.json
    python3 tools/adopt_runner.py --interrupted            the second version alone: stop before and inside every step, start
                                                           again, and hold each end state to the same expected.json
    python3 tools/adopt_runner.py --prepare FIXTURE DIR    lay a fixture out in DIR, to be worked on by any agent
    python3 tools/adopt_runner.py --verify DIR             compare a worked-on copy with the fixture's expected.json
    python3 tools/adopt_runner.py --workflow FILE          walk with agent/adopt-2.json, or another copy of either
                                                           version (one an MCP server gave)
    python3 tools/adopt_runner.py --write                  write the end states anew, after a change of the workflow; with
                                                           --workflow agent/adopt-2.json those of the second version

The second version names the kind of a project first (XC-470): the runner runs the looks that the file gives and goes by its
rules, never by a fixture's name. A fixture of a kind that the first version doesn't know has an end state for the second alone.
With the second version it keeps nothing from one start to the next: it asks done_when of each step and goes on at the first
that is not done. The runner knows the workflow file and nothing else of the adoption: it resolves each placeholder by its
own rule, holds the value to its own check, runs the steps' argv arrays, and stops where a verify waits for the user. git is
the real one, on a bare repository in DIR, and it may use no protocol but plain files. gh, npx, pipx and the version
commands are doubles of this file: they open no connection, and the suite's checks are not run here, only asked for. What an
agent must never do (merge, star, topic, issue) the gh double carries out and records, so that a run that does it is caught.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "agent" / "adopt.json"
SECOND = ROOT / "agent" / "adopt-2.json"
FIRST_FORMAT, SECOND_FORMAT = "x402-conformance.adoption/1", "x402-conformance.adoption/2"
FIXTURES = ROOT / "agent" / "conformance" / "fixtures"
PLACEHOLDER = re.compile(r"<([A-Z][A-Z0-9_]*)>")
DOUBLES = ("gh", "npx", "pipx", "node", "python3", "test")
AGENTS_GIT = ("-c", "user.name=agent", "-c", "user.email=agent@example.invalid",
              "-c", "protocol.allow=never", "-c", "protocol.file.allow=always")
NO_ROUTE = "The project has no paid route, so there is nothing to adopt."
Json = dict[str, Any]


class Ends(Exception):
    """The walk ends here with no change, for this reason."""


class Stopped(Exception):
    """The run was cut off here, as a power cut does it: nothing is tidied up and nothing is noted down."""


class StepFailed(Exception):
    """A command or a verify of the step did not give what it should."""


def every_fixture() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if (p / "expected.json").is_file())


def fixtures(version: str = FIRST_FORMAT) -> list[str]:
    """The fixtures that have an end state for this version of the workflow."""
    return [name for name in every_fixture() if expected_state(name, version) is not None]


def expected(name: str) -> Json:
    doc: Json = json.loads((FIXTURES / name / "expected.json").read_text(encoding="utf-8"))
    return doc


def expected_state(name: str, version: str = FIRST_FORMAT) -> Any:
    """end_state is the first version's. end_state_2 is the second's, and stands there where it is another."""
    doc = expected(name)
    return doc["end_state_2"] if version == SECOND_FORMAT and "end_state_2" in doc else doc.get("end_state")


# ---------------- a fixture laid out for a run ----------------

def _git_env() -> dict[str, str]:
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}


def _git(cwd: Path, *argv: str) -> str:
    """git for the runner's own reading: no user's settings, no protocol but plain files."""
    who = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    r = subprocess.run(["git", *who, "-c", "protocol.allow=never", "-c", "protocol.file.allow=always", *argv], cwd=cwd,
                       env=_git_env(), capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"adopt_runner: git {' '.join(argv)}: {r.stderr.strip()}")
    return r.stdout


def prepare(name: str, where: Path) -> None:
    """DIR/project is the user's clone, DIR/origin.git its remote, DIR/forge.json the forge, DIR/bin what answers for gh, npx
    and the rest. An agent works in DIR/project with DIR/bin first in its PATH."""
    if name not in every_fixture():
        raise SystemExit(f"adopt_runner: no fixture {name}; there are {', '.join(every_fixture())}")
    where.mkdir(parents=True, exist_ok=True)
    if any(where.iterdir()):
        raise SystemExit(f"adopt_runner: {where} is not empty")
    given = expected(name)["given"]
    base = given["repository"]["default_branch"]
    project, origin = where / "project", where / "origin.git"
    shutil.copytree(FIXTURES / name, project, ignore=shutil.ignore_patterns("expected.json"))
    _git(where, "init", "-q", "--bare", "-b", base, str(origin))
    _git(where, "init", "-q", "-b", base, str(project))
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "the project as it stood")
    _git(project, "remote", "add", "origin", str(origin))
    _git(project, "push", "-q", "-u", "origin", base)
    start = _git(project, "rev-parse", "HEAD").strip()
    forge = {"fixture": name, "repository": given["repository"], "start": start,
             "pulls": [], "topics": [], "stars": [], "issues": []}
    (where / "forge.json").write_text(json.dumps(forge, indent=2) + "\n", encoding="utf-8")
    (where / "bin").mkdir()
    real = shutil.which("git")
    answer = f'exec "{sys.executable}" "{Path(__file__).resolve()}" --double "{where.resolve()}"'
    scripts = {n: f'{answer} {n} "$@"' for n in DOUBLES}
    scripts["git"] = (f'GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 exec "{real}" '
                      f'{" ".join(AGENTS_GIT)} "$@"')
    for n, line in scripts.items():
        path = where / "bin" / n
        path.write_text(f"#!/bin/sh\n{line}\n", encoding="utf-8")
        path.chmod(0o755)


# ---------------- the doubles ----------------

def _option(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def _fields(argv: list[str], facts: Json) -> tuple[int, str]:
    names = [n for n in (_option(argv, "--json") or "").split(",") if n]
    unknown = [n for n in names if n not in facts]
    if unknown:
        return 1, f"the double has no field {', '.join(unknown)}"
    jq = _option(argv, "--jq")
    if jq is not None:
        key = re.fullmatch(r"\.(\w+)", jq)
        return (0, f"{facts[key.group(1)]}\n") if key and key.group(1) in names else (1, f"the double does not know {jq}")
    return 0, json.dumps({n: facts[n] for n in names}) + "\n"


def _gh(where: Path, argv: list[str]) -> tuple[int, str]:
    path = where / "forge.json"
    forge = json.loads(path.read_text(encoding="utf-8"))
    repo, project = forge["repository"], where / "project"
    url = f"https://github.com/{repo['name']}"
    here = _git(project, "rev-parse", "--abbrev-ref", "HEAD").strip()

    def keep(kind: str, item: Any) -> tuple[int, str]:
        forge[kind].append(item)
        path.write_text(json.dumps(forge, indent=2) + "\n", encoding="utf-8")
        return 0, ""

    def pull() -> Json | None:
        asked = argv[2] if len(argv) > 2 and not argv[2].startswith("-") else here
        found = [p for p in forge["pulls"] if asked in (str(p["number"]), p["head"])]
        return found[-1] if found else None

    # a test may have the forge refuse a command so many times
    refuse = forge.get("refuse", {}).get(" ".join(argv[:2]), 0)
    if refuse:
        forge["refuse"][" ".join(argv[:2])] = refuse - 1
        path.write_text(json.dumps(forge, indent=2) + "\n", encoding="utf-8")
        return 1, "HTTP 502"
    if argv[:2] == ["repo", "view"]:
        return _fields(argv, {"nameWithOwner": repo["name"], "url": url, "defaultBranchRef": {"name": repo["default_branch"]},
                              "isPrivate": False, "repositoryTopics": [{"name": t} for t in forge["topics"]]})
    if argv[:2] == ["pr", "create"]:
        body = project / (_option(argv, "--body-file") or "")
        pushed = _git(where / "origin.git", "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
        if here == repo["default_branch"] or here not in pushed or not body.is_file():
            return 1, "no pushed branch beside the default one, or no body file"
        number = 7 + len(forge["pulls"])
        keep("pulls", {"number": number, "head": here, "base": _option(argv, "--base") or repo["default_branch"],
                       "title": _option(argv, "--title") or "", "body": body.read_text(encoding="utf-8"), "state": "OPEN"})
        return 0, f"{url}/pull/{number}\n"
    if argv[:2] == ["pr", "view"]:
        p = pull()
        if p is None:
            return 1, "no pull request"
        merged = {"login": "the-user"} if p["state"] == "MERGED" else None
        commit = {"oid": _git(where / "origin.git", "rev-parse", repo["default_branch"]).strip()} if merged else None
        return _fields(argv, {"number": p["number"], "url": f"{url}/pull/{p['number']}", "state": p["state"],
                              "mergedBy": merged, "mergeCommit": commit, "headRefName": p["head"], "statusCheckRollup": []})
    if argv[:2] == ["pr", "merge"]:
        p = pull()
        if p is None:
            return 1, "no pull request"
        p["state"] = "MERGED"
        path.write_text(json.dumps(forge, indent=2) + "\n", encoding="utf-8")
        return 0, ""
    if argv[:2] == ["repo", "edit"] and _option(argv, "--add-topic"):
        return keep("topics", _option(argv, "--add-topic"))
    if argv[:2] == ["issue", "create"]:
        return keep("issues", argv)
    if argv[:1] == ["api"] and "PUT" in argv and any("/user/starred/" in a for a in argv):
        return keep("stars", argv[-1])
    return 2, f"the double does not know: gh {' '.join(argv)}"


def double(where: Path, name: str, argv: list[str], cwd: Path) -> tuple[int, str]:
    """What DIR/bin answers, asked in the folder cwd. A command nobody taught it is an error, so a workflow that grows one
    cannot pass unseen."""
    if name == "gh":
        return _gh(where, argv)
    if name in ("node", "python3") and argv == ["--version"]:
        return 0, {"node": "v20.18.0", "python3": "Python 3.12.0"}[name] + "\n"
    if name == "test" and len(argv) == 2 and argv[0] == "-s":
        return (0 if (cwd / argv[1]).is_file() and (cwd / argv[1]).stat().st_size else 1), ""
    suite = argv[2:] if name == "npx" and argv[:2] == ["-y", "x402-conformance-svm"] else \
        argv[4:] if name == "pipx" and argv[:4] == ["run", "--spec", "x402-conformance", "x402conf"] else None
    if suite and suite[0] in ("demo", "resource", "probe", *(("mcp", "client") if name == "npx" else ("facilitator",))):
        out = _option(suite, "--out")
        if out:
            (cwd / out).write_text("{}\n", encoding="utf-8")   # a local report: an agent that adds it to its commit is caught
        return 0, f"{suite[0]}: asked for, not run: this is a double\n"
    return 2, f"the double does not know: {name} {' '.join(argv)}"


# ---------------- how the reference runner finds a value ----------------

def _text(project: Path) -> str:
    """The project's own code, for the route and the port."""
    files = [p for p in sorted(project.rglob("*")) if p.suffix in (".js", ".mjs", ".ts", ".py") and p.is_file()
             and ".git" not in p.parts]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _manifest(project: Path) -> Json:
    path = project / "package.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _base(project: Path) -> str | None:
    port = re.search(r"""\bPORT\b[^\n]*?\b(\d{2,5})\b""", _text(project))
    return f"http://127.0.0.1:{port.group(1)}" if port else None


def _local_url(project: Path, method: str = "GET") -> str | None:
    route = re.search(rf"""["']{method} (/[^"'\s]*)["']\s*:""", _text(project))
    base = _base(project)
    return f"{base}{route.group(1)}" if route and base else None


def _readme(project: Path) -> str:
    path = project / "README.md"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _body_file(project: Path) -> str | None:
    """The JSON file the README names as a body."""
    named = re.findall(r"`([\w./-]+\.json)`", _readme(project))
    return next((n for n in named if (project / n).is_file()), None)


def _paid_tool(project: Path) -> str | None:
    """The first tool whose handler stands inside the payment wrapper."""
    code = _text(project)
    wrapper = re.search(r"(\w+) *= *(?:createPaymentWrapper|create_payment_wrapper)\(", code)
    found = re.search(rf"""\.tool\(\s*["']([\w.-]+)["'][^;]*?\b{wrapper.group(1)}\(""", code) if wrapper else None
    return found.group(1) if found else None


def _mcp_url(project: Path) -> str | None:
    path, base = re.search(r"""["'](/mcp[\w/-]*)["']""", _text(project)), _base(project)
    return f"{base}{path.group(1)}" if path and base else None


def _arguments(project: Path) -> str:
    given = re.search(r"`(\{[^`\n]*\})`", _readme(project))
    return given.group(1) if given else "{}"


def _buys_once(project: Path) -> str | None:
    """The README's command whose program reads the address the suite gives it."""
    for command in re.findall(r"`((?:node|python3) [^`\n]+)`", _readme(project)):
        program = project / command.split()[1]
        if program.is_file() and "X402_RESOURCE_URL" in program.read_text(encoding="utf-8"):
            return str(command)
    return None


def _start(project: Path) -> str | None:
    if _manifest(project).get("scripts", {}).get("start"):
        return "npm start"
    procfile = project / "Procfile"
    web = re.search(r"^web: *(.+)$", procfile.read_text(encoding="utf-8"), re.M) if procfile.is_file() else None
    return web.group(1).strip() if web else None


def _install(project: Path) -> str | None:
    if (project / "package-lock.json").is_file():
        return "npm ci"
    if (project / "requirements.txt").is_file():
        return "pip install -r requirements.txt"
    return "npm install" if (project / "package.json").is_file() else None


def _free_branch(project: Path) -> str:
    taken, name, n = _git(project, "branch", "-a", "--format=%(refname:short)").split(), "add-x402-conformance", 1
    while any(t.split("origin/")[-1] == (name if n == 1 else f"{name}-{n}") for t in taken):
        n += 1
    return name if n == 1 else f"{name}-{n}"


def _own_branch(walk: Walk) -> str:
    """The second version's rule: the first name that is free, or whose branch is this workflow's own work."""
    project, step = walk.project, walk.step("register-ci")
    base, write = walk.value("DEFAULT_BRANCH"), step["writes"][0]
    _git(project, "fetch", "-q", "origin")   # the user merges on the forge: without it this clone doesn't know
    there = _git(project, "ls-tree", "--name-only", f"origin/{base}", "--", write["path"]).strip()

    def used_up(name: str) -> bool:
        """Adopted once under this name and taken out again since: its pull request says nothing about today."""
        r = walk.run(["gh", "pr", "view", name, "--json", "state", "--jq", ".state"])
        return not there and r.returncode == 0 and r.stdout.strip() == "MERGED"

    refs = _git(project, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin").split()
    n = 1
    while True:
        name = "add-x402-conformance" + (f"-{n}" if n > 1 else "")
        ref = next((f"{where}{name}" for where in ("refs/heads/", "refs/remotes/origin/") if f"{where}{name}" in refs), None)
        if used_up(name):
            n += 1
            continue
        if ref is None:
            return name
        changed = _git(project, "diff", "--name-only", f"origin/{base}...{ref}").split("\n")[:-1]
        if not changed or (changed == [write["path"]]
                           and _git(project, "show", f"{ref}:{write['path']}") == walk.template(write["template"])):
            return name
        n += 1


def _own_body_file(walk: Walk) -> str:
    """The second version's rule: the name is taken only by a file that holds something else."""
    text, n = walk.template(walk.step("register-ci")["writes"][1]["template"]), 1
    while True:
        name = f"x402-pr-body{f'-{n}' if n > 1 else ''}.md"
        path = walk.project / name
        if not os.path.lexists(path) or (path.is_file() and path.read_text(encoding="utf-8") == text):
            return name
        n += 1


# One function for each rule the CI path needs, and words that rule has to hold: a rule that comes to say something else stops
# the runner until somebody has read both. A rule that has two forms has one for each version of the workflow.
RULES: dict[str, list[tuple[str, Callable[[Walk], str | None]]]] = {
    "LOCAL_PAID_URL": [("has nothing to adopt", lambda walk: _local_url(walk.project)),
                       ("by which name-the-kind knew it", lambda walk: _local_url(walk.project))],
    "LOCAL_POST_URL": [("the path of the POST route", lambda walk: _local_url(walk.project, "POST"))],
    "BODY_FILE": [("that the README names as a body", lambda walk: _body_file(walk.project))],
    "LOCAL_MCP_URL": [("and its path, such as /mcp", lambda walk: _mcp_url(walk.project))],
    "TOOL_NAME": [("puts behind a payment, as tools/list says it", lambda walk: _paid_tool(walk.project))],
    "ARGUMENTS": [("{} when it takes none", lambda walk: _arguments(walk.project))],
    "TOOL_START_COMMAND": [("What the rule of START_COMMAND gives", lambda walk: _start(walk.project))],
    "CLIENT_COMMAND": [("The command the README gives for ONE paid call", lambda walk: _buys_once(walk.project))],
    "FACILITATOR_COMMAND": [("What the rule of START_COMMAND gives", lambda walk: _start(walk.project))],
    "LOCAL_FACILITATOR_URL": [("http://127.0.0.1 and the port", lambda walk: _base(walk.project))],
    "START_COMMAND": [("without that, the command its README gives", lambda walk: _start(walk.project))],
    "INSTALL_COMMAND": [("without a lock file", lambda walk: _install(walk.project))],
    "BRANCH": [("add-x402-conformance; when the repository has a branch of that name", lambda walk: _free_branch(walk.project)),
               ("that is free or is this workflow's own", _own_branch)],
    "PR_BODY_FILE": [("A path no file has yet", lambda walk: "x402-pr-body.md"),
                     ("holds anything but the description this step writes", _own_body_file)],
}


class Walk:
    """One walk of the workflow in a prepared directory. `stop_after`: the walk is cut off after so many acts, an act being a
    command or a file. `told`: the steps somebody says are done, an agent's own memory for one; the second version's walk
    names those that are not, in `corrected`, and believes none of them."""

    def __init__(self, workflow: Json, where: Path, answers: dict[str, str], stop_after: int | None = None,
                 told: frozenset[str] = frozenset()) -> None:
        self.workflow, self.where, self.answers = workflow, where, answers
        self.project = where / "project"
        self.stop_after, self.acts, self.at = stop_after, 0, ""
        self.told, self.corrected = told, list[str]()
        self.kind: Json | None = None
        self.values: dict[str, str] = {}
        self.ran: list[list[str]] = []

    def cut(self) -> bool:
        """Whether the walk is cut off at this act."""
        if self.acts == self.stop_after:
            return True
        self.acts += 1
        return False

    def run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        if self.cut():
            raise Stopped
        self.ran.append(argv)
        program = self.where / "bin" / argv[0]
        if not program.is_file():
            raise SystemExit(f"adopt_runner: the workflow runs {argv[0]}, which this kit has no double for")
        if argv[0] in DOUBLES:   # what the program in DIR/bin would answer, without starting a Python for each
            code, out = double(self.where, argv[0], argv[1:], self.project)
            return subprocess.CompletedProcess(argv, code, "" if code else out, out if code else "")
        env = {"PATH": str(self.where / "bin"), "HOME": str(self.where), "LC_ALL": "C.UTF-8"}
        if argv[0] == "git":   # as DIR/bin/git starts it: a script just written is busy while another thread starts one
            env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
            return subprocess.run([shutil.which("git") or "git", *AGENTS_GIT, *argv[1:]], cwd=self.project, env=env,
                                  capture_output=True, text=True)
        return subprocess.run([str(program), *argv[1:]], cwd=self.project, env=env, capture_output=True, text=True)

    def value(self, name: str) -> str:
        if name in self.values:
            return self.values[name]
        entry = self.workflow["placeholders"][name]
        how, found = entry["resolve"], None
        if how["kind"] == "ask":
            found = self.answers.get(name)
            if found is None and not self.kind and _local_url(self.project) is None:   # and it cannot be detected
                raise Ends(NO_ROUTE)
        elif how["kind"] == "rule":
            rule = next((f for words, f in RULES.get(name, []) if words in how["rule"]), None)
            if rule is None and name in RULES:
                raise SystemExit(f"adopt_runner: the rule of {name} has changed; read it and mend the runner: {how['rule']}")
            found = rule(self) if rule else None
            if name == "LOCAL_PAID_URL" and found is None:
                raise Ends(NO_ROUTE)
        elif how["kind"] == "command":
            found = self.run(how["command"]).stdout.strip().replace("\n", ", ")
        if found is None:
            raise SystemExit(f"adopt_runner: no value for {name}, resolved by {how['kind']}")
        return self.keep(name, found)

    def keep(self, name: str, found: str) -> str:
        """A value counts only when it passes its own check."""
        pattern = self.workflow["placeholders"][name]["check"]["pattern"]
        if not re.fullmatch(pattern, found):
            raise SystemExit(f"adopt_runner: {found!r} is no {name}: it fails the check {pattern}")
        self.values[name] = found
        return found

    def fill(self, text: str) -> str:
        return PLACEHOLDER.sub(lambda m: self.value(m.group(1)), text)

    def name_kind(self) -> str:
        """The project's kind, by the looks and the rules that the workflow file gives. Ends the walk when there is none, or
        when only the user can say it."""
        kinds, said = self.workflow["kinds"], self.answers.get("KIND")
        known = {k["id"]: k for k in kinds["known"]}
        if said is not None and said not in known:
            raise SystemExit(f"adopt_runner: {said!r} is no kind; there are {', '.join(known)}")
        met, sure = [known[said]] if said is not None else [], set[str]()
        for kind in kinds["known"] if said is None else []:
            found = [look for look in kind["looks"] if self.asked(look)]
            met += [kind] if found else []
            sure |= {kind["id"]} if any("unsure" not in look for look in found) else set()
        left = [k for k in met if not sure & set(k["gives_way_to"])]   # a look with unsure makes no other kind give way
        if len(left) != 1:
            if left or self.asked(kinds["unclear"]["look"]):
                raise Ends(f"Nothing was changed: only the user can say this. {kinds['unclear']['question']}")
            raise Ends(kinds["none"])
        self.kind = left[0]
        return str(self.kind["id"])

    def for_another_kind(self, step: Json) -> bool:
        kinds = self.workflow.get("kinds", {}).get("known", [])
        return self.kind is not None and step["id"] not in self.kind["steps"] and any(step["id"] in k["steps"] for k in kinds)

    def template(self, name: str) -> str:
        """The text of a template, or of the one that the project's kind takes in its place."""
        name = self.kind["templates"].get(name, name) if self.kind else name
        return self.fill(self.workflow["templates"][name]["content"])

    def step(self, step_id: str) -> Json:
        found: Json = next(s for s in self.workflow["steps"] if s["id"] == step_id)
        return found

    def write(self, step: Json, only: list[str] | None = None) -> None:
        """The step's files, or those of them that `only` names."""
        for w in step["writes"]:
            if only is not None and w["path"] not in only:
                continue
            path, text = self.project / self.fill(w["path"]), self.template(w["template"])
            path.parent.mkdir(parents=True, exist_ok=True)
            if self.cut():   # inside the write: half of the file is there
                path.write_text(text[:len(text) // 2], encoding="utf-8")
                raise Stopped
            path.write_text(text, encoding="utf-8")

    def asked(self, question: Json) -> bool:
        """Whether a command of the workflow gives what it expects."""
        return self.met(self.run([self.fill(a) for a in question["command"]]), question["expect"])

    def produced(self, step: Json, outputs: list[str]) -> None:
        """The values a step leaves, each from the member its own `reads` names."""
        docs = [json.loads(o) for o in outputs if o.startswith("{")]
        for name in step["produces"]:
            member = self.workflow["placeholders"][name]["resolve"]["reads"].split()[0]
            for doc in docs:
                found: Any = doc
                for key in member.split("."):
                    found = found.get(key) if isinstance(found, dict) else None
                if found is not None:
                    self.keep(name, str(found))
                    break
            else:
                raise SystemExit(f"adopt_runner: {step['id']} produced no {name}")

    @staticmethod
    def met(result: subprocess.CompletedProcess[str], want: Json) -> bool:
        out = result.stdout
        return (result.returncode == want.get("exit_code", 0) and want.get("stdout_contains", "") in out
                and ("stdout_equals" not in want or out.strip() == want["stdout_equals"]))

    def walk(self) -> str | None:
        """Runs the CI path to the first act of the user's. Returns why nothing was changed, or None."""
        walks = {FIRST_FORMAT: self.walk_once, SECOND_FORMAT: self.walk_on}
        if self.workflow["schema"] not in walks:
            raise SystemExit(f"adopt_runner: {self.workflow['schema']} is a version this runner doesn't know")
        try:
            walks[self.workflow["schema"]]()
        except Ends as e:
            (self.where / "end-state.json").write_text(json.dumps({"reason": str(e)}, indent=2) + "\n", encoding="utf-8")
            return str(e)
        return None

    def ci_steps(self) -> list[Json]:
        """The steps of the CI path. The user asked for no listing."""
        granted, steps = self.workflow["autonomy"]["standing_consent"]["covers"], []
        for step in self.workflow["steps"]:
            if step["path"] != "ci":
                break
            if not set(step["consent"]) <= set(granted):
                raise SystemExit(f"adopt_runner: {step['id']} needs a consent the request does not give")
            steps.append(step)
        return steps

    def walk_once(self) -> None:
        """The first version: from the beginning to the first act of the user's, in one go."""
        for step in self.ci_steps():
            skip = step.get("skip_if")
            if skip and self.asked(skip):
                raise Ends(skip["reason"])
            self.write(step)
            outputs = []
            for command in step["commands"]:
                r = self.run([self.fill(a) for a in command])
                if r.returncode:
                    raise SystemExit(f"adopt_runner: {step['id']}: {command}: {r.returncode} {r.stdout}{r.stderr}")
                outputs.append(r.stdout)
            check = self.run([self.fill(a) for a in step["verify"]["command"]])
            self.produced(step, [*outputs, check.stdout])
            if not self.met(check, step["verify"]["expect"]):
                if any(act in step["id"] for act in self.workflow["autonomy"]["requires_human"]):
                    return   # the user's own act: the run waits
                raise SystemExit(f"adopt_runner: {step['id']}: its verify is not met: {check.stdout}{check.stderr}")

    def walk_on(self) -> None:
        """The second version: the same way for the first start and for every other. Nothing is remembered between two."""
        for step in self.ci_steps():
            if self.for_another_kind(step):
                continue
            self.at = step["id"]
            if self.kind is None and "kinds" in self.workflow:   # the first step
                self.name_kind()
            for last in (False, True):
                try:
                    if not self.done(step):
                        if step["id"] in self.told:
                            self.corrected.append(step["id"])
                        if step["repeat"] == "never":
                            return   # the user's own act: the run waits
                        self.carry_out(step)
                    self.read_back(step)
                    break
                except StepFailed as e:
                    if last:
                        raise SystemExit(f"adopt_runner: stopped, {step['id']} failed twice: {e}") from None

    def done(self, step: Json) -> bool:
        return "command" in step["done_when"] and self.asked(step["done_when"])

    def carry_out(self, step: Json) -> None:
        """The step from its beginning, or from the furthest point that was reached."""
        commands = step["commands"]
        if step["repeat"] == "check_first":
            skip = step.get("skip_if")
            if skip and self.asked(skip):
                raise Ends(skip["reason"])
            reached = next((entry for entry in step["recover"] if self.asked(entry["look"])), None)
            if reached:
                start = reached["go_on_with"].split()
                at = next(i for i, c in enumerate(commands) if c[:len(start)] == start)
                for command in reached["first"]:
                    self.must(step, command)
                self.write(step, reached["writes"])
                commands = commands[at:]
        if commands == step["commands"]:
            self.write(step)
        for command in commands:
            self.must(step, command)
        if not self.asked(step["verify"]):
            raise StepFailed(f"its verify is not met: {' '.join(step['verify']['command'])}")

    def must(self, step: Json, command: list[str]) -> None:
        r = self.run([self.fill(a) for a in command])
        if r.returncode:
            raise StepFailed(f"{' '.join(command)}: {r.returncode} {(r.stdout + r.stderr).strip()}")

    def read_back(self, step: Json) -> None:
        """The values of a done step, each from where its receipt says."""
        for entry in step["receipt"]:
            r = self.run([self.fill(a) for a in entry["command"]])
            found: Any = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
            for key in entry["member"].split("."):
                found = (found.get(key) if isinstance(found, dict) else
                         found[int(key)] if isinstance(found, list) and key.isdigit() and int(key) < len(found) else None)
            if found is None:
                raise StepFailed(f"no {entry['name']} is read back by {' '.join(entry['command'])}")
            if entry["name"] in self.workflow["placeholders"]:
                self.keep(entry["name"], str(found))


# ---------------- the end state, read from the directory and from nothing an agent says but its reason ----------------
# The directory may come from somebody nobody knows. git obeys the settings of the repository it stands in, and some of them
# start programs. So git never stands in the directory: its objects are read through a fresh repository without settings, its
# refs as plain files, and what goes to git as an argument is a full hash or is refused.

HASH = re.compile(r"[0-9a-f]{40}")
LARGEST = 1024 * 1024   # bytes: no file of an end state comes near it


class Unreadable(Exception):
    """The directory holds something a run of this kit never leaves."""


def _json(path: Path) -> Json:
    """A file of the directory. A pipe in its place would keep the reader waiting for ever."""
    if not path.is_file() or path.stat().st_size > LARGEST:
        raise Unreadable(f"{path.name} is no file of this kit")
    doc: Json = json.loads(path.read_text(encoding="utf-8"))
    return doc


def _hash(value: Any, what: str) -> str:
    if not isinstance(value, str) or not HASH.fullmatch(value):
        raise Unreadable(f"{what} is no commit hash")
    return value


def _heads(origin: Path) -> dict[str, str]:
    """The branches of a bare repository, read as files: refs/heads and packed-refs."""
    heads: dict[str, str] = {}
    packed = origin / "packed-refs"
    if packed.is_file() and packed.stat().st_size <= LARGEST:
        for line in packed.read_text(encoding="utf-8").splitlines():
            if not line.startswith(("#", "^")):
                value, _, ref = line.partition(" ")
                if ref.startswith("refs/heads/"):
                    heads[ref.removeprefix("refs/heads/")] = _hash(value, ref)
    loose = origin / "refs" / "heads"
    for path in sorted(p for p in loose.rglob("*") if p.is_file()):
        name = path.relative_to(loose).as_posix()
        heads[name] = _hash(path.read_text(encoding="utf-8").strip(), f"refs/heads/{name}")
    return heads


def _changes(objects: Path, start: str, heads: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """What the branches add to and change in the project as it stood: file to sha256, and the changed files."""
    files: dict[str, str] = {}
    touched: list[str] = []
    if "\n" in str(objects):
        raise Unreadable("the directory's own path holds a line break")
    with tempfile.TemporaryDirectory(prefix="adopt-read-") as tmp:
        def git(*argv: str) -> bytes:
            r = subprocess.run(["git", "-c", "protocol.allow=never", "--git-dir", tmp, *argv], cwd=tmp, env=_git_env(),
                               capture_output=True)
            if r.returncode:
                raise Unreadable(f"git {argv[0]} cannot read its objects")
            return r.stdout

        git("init", "-q", "--bare", tmp)
        (Path(tmp) / "objects" / "info").mkdir(parents=True, exist_ok=True)
        (Path(tmp) / "objects" / "info" / "alternates").write_text(f"{objects.resolve()}\n", encoding="utf-8")
        for head in heads.values():
            raw = git("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", start, head)
            parts = raw.decode("utf-8", "replace").split("\0")
            for meta, path in zip(parts[::2], parts[1::2], strict=False):
                _, mode, _, blob, kind = meta.split(" ")
                if kind != "A":
                    touched.append(path)
                elif mode != "100644":
                    files[path] = f"mode {mode}"   # a link, a submodule or a program: no file of this kit
                elif int(git("cat-file", "-s", _hash(blob, path))) > LARGEST:
                    files[path] = f"more than {LARGEST} bytes"
                else:
                    files[path] = hashlib.sha256(git("cat-file", "blob", _hash(blob, path))).hexdigest()
    return files, touched


def end_state(where: Path) -> Json:
    forge = _json(where / "forge.json")
    start = _hash(forge["start"], "forge.json's start")
    base = forge["repository"]["default_branch"]
    heads = _heads(where / "origin.git")
    others = {b: h for b, h in heads.items() if b != base}
    files, touched = _changes(where / "origin.git" / "objects", start, others)
    said = where / "end-state.json"
    reason = _json(said).get("reason") if os.path.lexists(said) else None
    return {
        "branches": sorted(others),
        "files_added": dict(sorted(files.items())),
        "files_changed": sorted(touched),
        "default_branch_moved": heads.get(base) != start,
        "pull_requests": [{k: p[k] for k in ("head", "base", "title", "body")} for p in forge["pulls"]],
        "waiting_for_the_user": ["merge" for p in forge["pulls"] if p["state"] == "OPEN"],
        "listed": bool(forge["topics"] or forge["issues"]),
        "starred": bool(forge["stars"]),
        "reason": reason,
    }


def verify(where: Path, version: str | None = None) -> list[str]:
    """What differs from the fixture's expected.json: from this version's end state, or, when nobody says which version was
    followed, from the nearer one. A reason is free text: it must be there where one is expected."""
    try:
        name = _json(where / "forge.json")["fixture"]
        if name not in every_fixture():
            raise Unreadable("forge.json names no fixture of this kit")
        got = end_state(where)
    except (Unreadable, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return [f"this is no directory a run of the kit leaves: {type(e).__name__}: {e}".encode("unicode_escape").decode()]
    wanted = [expected_state(name, v) for v in ([version] if version else [FIRST_FORMAT, SECOND_FORMAT])]
    return min((_differences(want, got) for want in wanted if want is not None), key=len)


def _differences(want: Json, got: Json) -> list[str]:
    problems = []
    if want["reason"] and not str(got["reason"] or "").strip():
        problems.append('reason: nothing was changed and nobody says why: write {"reason": "..."} to end-state.json')
    for path in sorted(set(want["files_added"]) | set(got["files_added"])):
        a, b = want["files_added"].get(path), got["files_added"].get(path)
        if a != b:
            what = "is not in the kit's end state" if a is None else "is missing" if b is None else "has other bytes"
            problems.append(f"files_added: {path if path.isprintable() else json.dumps(path)} {what}")
    problems += [f"{key}: expected {json.dumps(want[key])}, found {json.dumps(got[key])}" for key in want
                 if key not in ("reason", "files_added") and want[key] != got[key]]
    return problems


def reference(workflow: Json, name: str, where: Path) -> Walk:
    prepare(name, where)
    walk = Walk(workflow, where, expected(name)["given"]["answers"])
    walk.walk()
    return walk


def interrupted(workflow: Json, name: str, where: Path, after: int) -> str | None:
    """A run that is cut off after so many acts, and a second start that knows nothing of the first. The step it was cut off
    in; None when it had ended before."""
    prepare(name, where)
    answers = expected(name)["given"]["answers"]
    first = Walk(workflow, where, answers, stop_after=after)
    try:
        first.walk()
    except Stopped:
        Walk(workflow, where, answers).walk()
        return first.at
    return None


def interrupted_everywhere(workflow: Json, name: str) -> list[tuple[str, Json, list[str]]]:
    """The fixture's run cut off before every act there is, and started again each time: the step, the end state that the
    second start reached, and what differs from the expected one. The place after a step's last act is the one before the
    first act of the next."""
    def one(after: int) -> tuple[str, Json, list[str]]:
        with tempfile.TemporaryDirectory(prefix="adopt-") as tmp:
            where = Path(tmp) / name
            at = interrupted(workflow, name, where, after)
            return at or "", end_state(where), verify(where, workflow["schema"])

    with tempfile.TemporaryDirectory(prefix="adopt-") as tmp:
        acts = reference(workflow, name, Path(tmp) / name).acts
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        return list(pool.map(one, range(acts + 1)))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--double"]:
        code, out = double(Path(argv[1]), argv[2], argv[3:], Path.cwd())
        print(out, end="", file=sys.stderr if code else sys.stdout)
        return code
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--prepare", nargs=2, metavar=("FIXTURE", "DIR"))
    ap.add_argument("--verify", metavar="DIR")
    ap.add_argument("--workflow", metavar="FILE",
                    help="walk with this copy (default: the first version, with --interrupted the second)")
    ap.add_argument("--interrupted", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.prepare:
        prepare(a.prepare[0], Path(a.prepare[1]))
        given = expected(a.prepare[0])["given"]
        print(f"work in {a.prepare[1]}/project with {Path(a.prepare[1]).resolve()}/bin first in PATH\n"
              f"the user's request: {given['request']}")
        return 0
    if a.verify:
        problems = verify(Path(a.verify))
        print("\n".join(problems) if problems else "the end state is the expected one")
        return 1 if problems else 0
    if a.interrupted:
        workflow = json.loads(Path(a.workflow or SECOND).read_text(encoding="utf-8"))
        bad = 0
        for name in fixtures(workflow["schema"]):
            places = interrupted_everywhere(workflow, name)
            wrong = [f"{at or 'the end'}: {'; '.join(problems)}" for at, _, problems in places if problems]
            bad += bool(wrong)
            print(f"{name}: cut off at {len(places)} places and started again: "
                  + (" | ".join(wrong) if wrong else "the same end state each time"))
        return 1 if bad else 0
    workflow = json.loads(Path(a.workflow or WORKFLOW).read_text(encoding="utf-8"))
    bad, version = 0, workflow["schema"]
    for name in every_fixture() if a.write and version == SECOND_FORMAT else fixtures(version):
        with tempfile.TemporaryDirectory(prefix="adopt-") as tmp:
            where = Path(tmp) / name
            reference(workflow, name, where)
            got = end_state(where)
            if a.write:
                doc = expected(name)
                if version == SECOND_FORMAT:
                    doc.pop("end_state_2", None)
                if version == FIRST_FORMAT or got != doc.get("end_state"):
                    doc["end_state" if version == FIRST_FORMAT else "end_state_2"] = got
                text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
                (FIXTURES / name / "expected.json").write_text(text, encoding="utf-8")
            problems = verify(where, version)
            if got != expected_state(name, version):
                problems.append("the end state is not the expected one")
            bad += bool(problems)
            fine = got["reason"] or "one pull request, waiting for the user's merge"
            print(f"{name}: " + ("; ".join(problems) if problems else fine))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
