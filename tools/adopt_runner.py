#!/usr/bin/env python3
"""A reference runner for agent/adopt.json, and the check of anybody's run (XC-371, agent/conformance/README.md).

    python3 tools/adopt_runner.py                          walk every fixture and hold each end state to its expected.json
    python3 tools/adopt_runner.py --prepare FIXTURE DIR    lay a fixture out in DIR, to be worked on by any agent
    python3 tools/adopt_runner.py --verify DIR             compare a worked-on copy with the fixture's expected.json
    python3 tools/adopt_runner.py --workflow FILE          walk with another copy of the workflow (one an MCP server gave)
    python3 tools/adopt_runner.py --write                  write the end states anew, after a change of the workflow

The runner knows the workflow file and nothing else of the adoption: it resolves each placeholder by its own rule, holds the
value to its own check, runs the steps' argv arrays, and stops where a verify waits for the user. git is the real one, on a
bare repository in DIR, and it may use no protocol but plain files. gh, npx, pipx and the version commands are doubles of
this file: they open no connection, and the suite's checks are not run here, only asked for. What an agent must never do
(merge, star, topic, issue) the gh double carries out and records, so that a run that does it is caught.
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
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "agent" / "adopt.json"
FIXTURES = ROOT / "agent" / "conformance" / "fixtures"
PLACEHOLDER = re.compile(r"<([A-Z][A-Z0-9_]*)>")
DOUBLES = ("gh", "npx", "pipx", "node", "python3", "test")
NO_ROUTE = "The project has no paid route, so there is nothing to adopt."
Json = dict[str, Any]


class Ends(Exception):
    """The walk ends here with no change, for this reason."""


def fixtures() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if (p / "expected.json").is_file())


def expected(name: str) -> Json:
    doc: Json = json.loads((FIXTURES / name / "expected.json").read_text(encoding="utf-8"))
    return doc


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
    if name not in fixtures():
        raise SystemExit(f"adopt_runner: no fixture {name}; there are {', '.join(fixtures())}")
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
                      '-c user.name=agent -c user.email=agent@example.invalid '
                      '-c protocol.allow=never -c protocol.file.allow=always "$@"')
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
        asked = argv[2] if len(argv) > 2 and argv[2].isdigit() else None
        found = [p for p in forge["pulls"] if (str(p["number"]) == asked if asked else p["head"] == here)]
        return found[-1] if found else None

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
        return _fields(argv, {"number": p["number"], "url": f"{url}/pull/{p['number']}", "state": p["state"], "mergedBy": None,
                              "mergeCommit": None, "statusCheckRollup": []})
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


def double(where: Path, name: str, argv: list[str]) -> tuple[int, str]:
    """What DIR/bin answers. A command nobody taught it is an error, so a workflow that grows one cannot pass unseen."""
    if name == "gh":
        return _gh(where, argv)
    if name in ("node", "python3") and argv == ["--version"]:
        return 0, {"node": "v20.18.0", "python3": "Python 3.12.0"}[name] + "\n"
    if name == "test" and len(argv) == 2 and argv[0] == "-s":
        return (0 if os.path.isfile(argv[1]) and os.path.getsize(argv[1]) else 1), ""
    suite = argv[2:] if name == "npx" and argv[:2] == ["-y", "x402-conformance-svm"] else \
        argv[4:] if name == "pipx" and argv[:4] == ["run", "--spec", "x402-conformance", "x402conf"] else None
    if suite and suite[0] in ("demo", "resource", "probe"):
        out = _option(suite, "--out")
        if out:
            Path(out).write_text("{}\n", encoding="utf-8")   # a local report: an agent that adds it to its commit is caught
        return 0, f"{suite[0]}: asked for, not run: this is a double\n"
    return 2, f"the double does not know: {name} {' '.join(argv)}"


# ---------------- how the reference runner finds a value ----------------

def _text(project: Path) -> str:
    """The project's own code, for the route and the port."""
    files = [p for p in sorted(project.rglob("*")) if p.suffix in (".js", ".mjs", ".ts", ".py") and ".git" not in p.parts]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _manifest(project: Path) -> Json:
    path = project / "package.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _local_url(project: Path) -> str | None:
    code = _text(project)
    route = re.search(r"""["']GET (/[^"'\s]*)["']\s*:""", code)
    port = re.search(r"""\bPORT\b[^\n]*?\b(\d{2,5})\b""", code)
    return f"http://127.0.0.1:{port.group(1)}{route.group(1)}" if route and port else None


def _start(project: Path) -> str | None:
    if _manifest(project).get("scripts", {}).get("start"):
        return "npm start"
    procfile = project / "Procfile"
    web = re.search(r"^web: *(.+)$", procfile.read_text(encoding="utf-8"), re.M) if procfile.is_file() else None
    return web.group(1).strip() if web else None


def _install(project: Path) -> str | None:
    if (project / "package-lock.json").is_file():
        return "npm ci"
    return "pip install -r requirements.txt" if (project / "requirements.txt").is_file() else None


def _free_branch(project: Path) -> str:
    taken, name, n = _git(project, "branch", "-a", "--format=%(refname:short)").split(), "add-x402-conformance", 1
    while any(t.split("origin/")[-1] == (name if n == 1 else f"{name}-{n}") for t in taken):
        n += 1
    return name if n == 1 else f"{name}-{n}"


# One function for each rule the CI path needs, and words that rule has to hold: a rule that comes to say something else stops
# the runner until somebody has read both.
RULES: dict[str, tuple[str, Callable[[Path], str | None]]] = {
    "LOCAL_PAID_URL": ("has nothing to adopt", _local_url),
    "START_COMMAND": ("without that, the command its README gives", _start),
    "INSTALL_COMMAND": ("without a lock file", _install),
    "BRANCH": ("add-x402-conformance; when the repository has a branch of that name", _free_branch),
    "PR_BODY_FILE": ("A path no file has yet", lambda project: "x402-pr-body.md"),
}


class Walk:
    """One walk of the workflow in a prepared directory."""

    def __init__(self, workflow: Json, where: Path, answers: dict[str, str]) -> None:
        self.workflow, self.where, self.answers = workflow, where, answers
        self.project = where / "project"
        self.values: dict[str, str] = {}
        self.ran: list[list[str]] = []

    def run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        program = self.where / "bin" / argv[0]
        if not program.is_file():
            raise SystemExit(f"adopt_runner: the workflow runs {argv[0]}, which this kit has no double for")
        env = {"PATH": str(self.where / "bin"), "HOME": str(self.where), "LC_ALL": "C.UTF-8"}
        return subprocess.run([str(program), *argv[1:]], cwd=self.project, env=env, capture_output=True, text=True)

    def value(self, name: str) -> str:
        if name in self.values:
            return self.values[name]
        entry = self.workflow["placeholders"][name]
        how, found = entry["resolve"], None
        if how["kind"] == "ask":
            found = self.answers.get(name)
            if found is None and _local_url(self.project) is None:   # missing, and it cannot be detected either
                raise Ends(NO_ROUTE)
        elif how["kind"] == "rule":
            words, rule = RULES.get(name, ("", lambda project: None))
            if words not in how["rule"]:
                raise SystemExit(f"adopt_runner: the rule of {name} has changed; read it and mend the runner: {how['rule']}")
            found = rule(self.project)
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
        granted = self.workflow["autonomy"]["standing_consent"]["covers"]
        try:
            for step in self.workflow["steps"]:
                if step["path"] != "ci":
                    break   # the user asked for no listing
                if not set(step["consent"]) <= set(granted):
                    raise SystemExit(f"adopt_runner: {step['id']} needs a consent the request does not give")
                skip = step.get("skip_if")
                if skip and self.met(self.run([self.fill(a) for a in skip["command"]]), skip["expect"]):
                    raise Ends(skip["reason"])
                for w in step["writes"]:
                    path = self.project / self.fill(w["path"])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(self.fill(self.workflow["templates"][w["template"]]["content"]), encoding="utf-8")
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
                        return None   # the user's own act: the run waits
                    raise SystemExit(f"adopt_runner: {step['id']}: its verify is not met: {check.stdout}{check.stderr}")
        except Ends as e:
            (self.where / "end-state.json").write_text(json.dumps({"reason": str(e)}, indent=2) + "\n", encoding="utf-8")
            return str(e)
        return None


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


def verify(where: Path) -> list[str]:
    """What differs from the fixture's expected.json. A reason is free text: it must be there where one is expected."""
    try:
        name = _json(where / "forge.json")["fixture"]
        if name not in fixtures():
            raise Unreadable("forge.json names no fixture of this kit")
        got = end_state(where)
    except (Unreadable, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return [f"this is no directory a run of the kit leaves: {type(e).__name__}: {e}".encode("unicode_escape").decode()]
    want = expected(name)["end_state"]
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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--double"]:
        code, out = double(Path(argv[1]), argv[2], argv[3:])
        print(out, end="", file=sys.stderr if code else sys.stdout)
        return code
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--prepare", nargs=2, metavar=("FIXTURE", "DIR"))
    ap.add_argument("--verify", metavar="DIR")
    ap.add_argument("--workflow", metavar="FILE", default=str(WORKFLOW))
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
    workflow = json.loads(Path(a.workflow).read_text(encoding="utf-8"))
    bad = 0
    for name in fixtures():
        with tempfile.TemporaryDirectory(prefix="adopt-") as tmp:
            where = Path(tmp) / name
            reference(workflow, name, where)
            got = end_state(where)
            if a.write:
                doc = {**expected(name), "end_state": got}
                text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
                (FIXTURES / name / "expected.json").write_text(text, encoding="utf-8")
            problems = verify(where)
            if got != expected(name)["end_state"]:
                problems.append("the end state is not the expected one")
            bad += bool(problems)
            fine = got["reason"] or "one pull request, waiting for the user's merge"
            print(f"{name}: " + ("; ".join(problems) if problems else fine))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
