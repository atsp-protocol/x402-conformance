#!/usr/bin/env python3
"""XC-373: does every CI system and stack our docs name go green the first time, from our own template?

    python3 tools/first_time.py --check                          the table is whole and equal to the docs (nothing is run)
    python3 tools/first_time.py [--row ID]... [--suite tree|tag] [--out FILE] [--issue]       run the rows (Docker is needed)

docs/ci/first-time.json has a row for each. A row is run twice, in containers: on its project, where it must go green, and on
the same project with a planted fault, where the check the row names must fail. How a row is run:
  template        the template's own steps, in order and as written, with only the placeholders filled. A `uses:` of a
                  checkout or a language setup is met by the container (its version is read); the suite's Action is run from
                  action.yml, step by step. Any key, `uses:` or expression this file doesn't know is an error, never skipped.
  container line  the one `docker run ... ci` line of docs/USING.md, as written.
What GitHub or GitLab do around the steps (triggers, permissions, the artifact upload) isn't shown by this.
The network is there for installing and for the Action's download of Node, and is cut for every other step; where the line or
the script installs by itself (`npm ci && ...`), the container keeps it. The fault never changes the app: see fixtures/fault.

A run has three results. green: every step ended well and every graded check passed. red: the run failed, the named check is
what failed, and the front saw the app ask for money first. error: anything else, such as a container that didn't start, a
missing image or a time-out; an error is never counted as a caught fault.
--suite tree runs this checkout's Action and image, --suite tag the released ones the template names; the report says which.
A release in flight pins a version PyPI doesn't have yet: with --suite tree, and only until then, that one install takes this
checkout's package, and the report says so.
--issue (the workflow) keeps one GitHub issue, labelled 'first-time': a failure opens it or comments on it, a recovery
comments and closes it. No row holds a key, pays anything or names a live service."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TABLE, FAULTS = "docs/ci/first-time.json", "docs/ci/fixtures/fault"
SUITE_ACTION = "atsp-protocol/x402-conformance"
REPO = f"https://github.com/{SUITE_ACTION}"
FRONT_PORT = 4099
PLANTED = "planted: the app behind answered 402"
LIMIT_S, WORKERS = 540, 4
OUTSIDE = """import socket
try:
    socket.create_connection(("1.1.1.1", 443), 3)
    print("open")
except OSError:
    print("cut")"""
LEAST_CHECKS = 11                                     # R0 to R10: a run that graded less is no green
LABEL, TITLE = "first-time", "A CI system or stack our docs name doesn't go green from our template"
HOW = ("template", "container line")
SETUPS = {"actions/setup-node": ("node-version", ["node", "--version"]),
          "actions/setup-python": ("python-version", ["python3", "--version"]),
          "actions/setup-go": ("go-version", ["go", "version"])}
STEP_KEYS = {"id", "name", "uses", "with", "run", "env", "if", "shell"}
GITLAB_KEYS = {"image", "variables", "script", "artifacts", "extends", "stage"}
Json = dict[str, Any]


class RowError(Exception):
    """The row could not be run as written: neither green nor red."""


def table(root: Path = ROOT) -> Json:
    return dict(json.loads((root / TABLE).read_text(encoding="utf-8")))


# ---------------- the table against the docs ----------------
def named_in(names: dict[str, str], text: str) -> set[str]:
    return {n for n, pattern in names.items() if re.search(pattern, text)}


def name_problems(doc: Json, text: str) -> list[str]:
    names = doc["looked_for"]["names"]
    rows, found = {r["name"] for r in doc["rows"].values()}, named_in(names, text)
    return ([f"{n}: the docs name it and it has no row" for n in sorted(found - rows)]
            + [f"{n}: it has a row and the docs don't name it" for n in sorted(rows - found)])


def pages(root: Path, doc: Json) -> str:
    return "\n".join((root / p).read_text(encoding="utf-8") for p in doc["pages"])


def problems(root: Path = ROOT) -> list[str]:
    doc = table(root)
    out = name_problems(doc, pages(root, doc))
    for key, r in doc["rows"].items():
        if r.get("how") not in HOW:
            out.append(f"{key}: how it is run is not one of {', '.join(HOW)}")
        for what in ("template", "project"):
            if not (root / str(r.get(what))).exists():
                out.append(f"{key}: its {what} {r.get(what)} is not there")
        if r.get("image") not in doc["images"]:
            out.append(f"{key}: no image")
        if not {"plant", "check"} <= set(r.get("fault") or {}):
            out.append(f"{key}: no planted fault, or no check it must fail")
        if r.get("how") == "template" and "gitlab" not in key:
            try:
                filled(root, r)
            except RowError as e:
                out.append(f"{key}: {e}")
    return out


# ---------------- the template with its placeholders filled ----------------
HOLE = re.compile(r"<([A-Z][A-Z_]+)>")


def values_of(template: str, done: str) -> dict[str, str]:
    """The placeholders' values, read from a file that was filled from the template (a kit's ci.yml)."""
    out: dict[str, str] = {}
    seen: set[str] = set()

    def hole(m: re.Match[str]) -> str:
        back = m[1] in seen
        seen.add(m[1])
        return f"(?P={m[1]})" if back else f"(?P<{m[1]}>.+)"
    pattern, at = "", 0
    for m in HOLE.finditer(template):
        pattern += re.escape(template[at:m.start()]) + hole(m)
        at = m.end()
    hit = re.fullmatch(pattern + re.escape(template[at:]), done)
    if not hit:
        raise RowError("the kit's file is not the template with its placeholders filled")
    out.update(hit.groupdict())
    return out


def filled(root: Path, row: Json) -> str:
    text = (root / row["template"]).read_text(encoding="utf-8")
    values = row["placeholders"]
    if isinstance(values, str):
        values = values_of(text, (root / values).read_text(encoding="utf-8"))
    wanted = set(HOLE.findall(text))
    if wanted != set(values):
        raise RowError(f"the template's placeholders and the row's are not the same: {sorted(wanted ^ set(values))}")
    return HOLE.sub(lambda m: str(values[m[1]]), text)


# ---------------- the few expressions our own files use ----------------
TOKEN = re.compile(r"\s*(?:(?P<str>'[^']*')|(?P<op>==|!=|&&|\|\||!|\(|\))|(?P<name>[A-Za-z_][\w.-]*))")


def expression(text: str, ctx: dict[str, dict[str, str]], failed: bool = False) -> Any:
    toks: list[tuple[str, str]] = []
    at = 0
    while text[at:].strip():
        m = TOKEN.match(text, at)
        if not m:
            raise RowError(f"an expression this runner doesn't know: {text}")
        toks.append((str(m.lastgroup), m[0].strip()))
        at = m.end()
    toks.append(("end", ""))
    pos = 0

    def take(want: str | None = None) -> tuple[str, str]:
        nonlocal pos
        t = toks[pos]
        if want is not None and t[1] != want:
            raise RowError(f"an expression this runner doesn't know: {text}")
        pos += 1
        return t

    def atom() -> Any:
        kind, tok = take()
        if tok == "!":
            return not atom()
        if tok == "(":
            v = either()
            take(")")
            return v
        if kind == "str":
            return tok[1:-1]
        if kind == "name" and toks[pos][1] == "(":
            take("(")
            take(")")
            if tok in ("always", "success"):
                return tok == "always" or not failed
        elif kind == "name":
            head, _, rest = tok.partition(".")
            if head == "steps":                       # an output nobody wrote is empty, as on GitHub
                return ctx["steps"].get(rest, "")
            if head in ctx and rest in ctx[head]:
                return ctx[head][rest]
        raise RowError(f"an expression this runner doesn't know: {tok} in {text}")

    def equal() -> Any:
        v = atom()
        while toks[pos][1] in ("==", "!="):
            op = take()[1]
            v = (v == atom()) == (op == "==")
        return v

    def both() -> Any:
        v = equal()
        while toks[pos][1] == "&&":
            take()
            w = equal()
            v = w if v else v
        return v

    def either() -> Any:
        v = both()
        while toks[pos][1] == "||":
            take()
            w = both()
            v = v if v else w
        return v

    got = either()
    take("")
    return got


def interpolate(value: Any, ctx: dict[str, dict[str, str]]) -> str:
    text = str(value).lower() if isinstance(value, bool) else str(value)

    def one(m: re.Match[str]) -> str:
        v = expression(m[1], ctx)
        return str(v).lower() if isinstance(v, bool) else str(v)
    return re.sub(r"\$\{\{(.*?)\}\}", one, text)


# ---------------- a release in flight ----------------
# copied first: /suite is read-only, and a build writes beside its source
STAND_IN = ("rm -rf /tmp/tree && mkdir /tmp/tree && cp -r /suite/pyproject.toml /suite/README.md /suite/LICENSE"
            " /suite/src /tmp/tree && python -m pip install /tmp/tree")


def pypi_has(version: str) -> bool:
    """True when PyPI serves x402-conformance at version."""
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/x402-conformance/{version}/json", timeout=20) as r:  # noqa: S310
            return bool(r.status == 200)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def in_flight(script: str, on_pypi: Callable[[str], bool], root: Path = ROOT) -> str:
    """The rule of prepublish_install in tests/test_ci_template.py (XC-83). The request that makes a release pins a version
    that PyPI has only afterwards. So the line that pins exactly this checkout's version, and only while PyPI doesn't serve
    it, installs the checkout's own package; every other line and every other version runs as written."""
    m = re.search(r'(?m)^version = "([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"))
    version = m[1] if m else ""
    own = f"python -m pip install x402-conformance=={version}"
    lines = script.split("\n")
    if own not in lines or on_pypi(version):
        return script
    return "\n".join(STAND_IN if line == own else line for line in lines)


# ---------------- containers ----------------
def docker(*args: str, timeout: float = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        raise RowError("docker is not there") from e
    except subprocess.TimeoutExpired as e:
        raise RowError(f"docker {args[0]} took longer than {timeout:.0f} s") from e
    if check and r.returncode:
        raise RowError(f"docker {args[0]}: {r.stderr.strip()[-300:]}")
    return r


class Run:
    """One row, once: a container for the steps, one beside it for a kit's app, and one for the planted front."""

    def __init__(self, root: Path, doc: Json, key: str, planted: bool, suite: Json) -> None:
        self.root, self.doc, self.key, self.planted, self.suite = root, doc, key, planted, suite
        self.row: Json = doc["rows"][key]
        self.id = f"x402-first-time-{key}-{'fault' if planted else 'good'}-{uuid.uuid4().hex[:6]}"
        self.main, self.app, self.front = f"{self.id}-ci", f"{self.id}-app", f"{self.id}-front"
        self.dir = Path(tempfile.mkdtemp(prefix="x402-first-time-"))
        self.work = self.dir / "work"
        self.until = time.monotonic() + LIMIT_S
        self.log: list[str] = []
        self.over = threading.Event()
        self.beside_error = ""
        self.before = ""                              # what a kit's own steps do before the Action, for the kit's image
        self.note = ""

    @property
    def fronted(self) -> bool:
        return self.planted and self.row["fault"]["plant"] == "front"

    def left(self) -> float:
        s = self.until - time.monotonic()
        if s <= 0:
            raise RowError(f"it took longer than {LIMIT_S} s")
        return s

    def text(self, s: str) -> str:
        """With the fault planted, the route's address is the front's; nothing else in the text changes."""
        if not self.fronted:
            return s
        url = self.row["url"]
        there = re.sub(r":\d+/", f":{FRONT_PORT}/", url, count=1)
        if url not in s:
            raise RowError(f"the template never names the route {url}, so no front can be put before it")
        return s.replace(url, there)

    def go(self) -> Json:
        started = time.monotonic()
        try:
            if self.row["project"].startswith("kits/"):
                self.work.mkdir()                     # the project lives in the kit's image
            else:
                shutil.copytree(self.root / self.row["project"], self.work)
            if self.row["how"] == "container line":
                rc, step = self.container_line()
            elif "gitlab" in self.key:
                rc, step = self.gitlab()
            else:
                rc, step = self.github()
            result, why = verdict(self.row, self.planted, rc, step, self.results(), self.front_log())
        except RowError as e:
            result, why = "error", str(e)
        except Exception as e:                        # one broken row must not hide the others
            result, why = "error", f"{type(e).__name__}: {e}"
        finally:
            self.over.set()
            self.clear()
        out = {"row": self.key, "planted": self.planted, "result": result, "why": why + self.note,
               "seconds": round(time.monotonic() - started)}
        return out if good(out) else {**out, "log": "\n".join(self.log)[-3000:]}

    def clear(self) -> None:
        for name in (self.front, self.app, self.main):
            docker("rm", "-f", "-v", name, check=False)
        if self.work.exists() and hasattr(os, "getuid"):    # the containers write as root
            docker("run", "--rm", "--network", "none", "-v", f"{self.work}:/work", self.doc["images"]["python"]["image"],
                   "chown", "-R", f"{os.getuid()}:{os.getgid()}", "/work", check=False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def results(self) -> Json | None:
        path = self.work / self.row.get("results", "x402-conformance/resource-server.json")
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    def front_log(self) -> str:
        return docker("logs", self.front, check=False).stdout if self.fronted else ""

    def start_front(self) -> None:
        if self.fronted:
            docker("run", "-d", "--name", self.front, "--network", f"container:{self.main}",
                   "-v", f"{self.root / FAULTS}:/fault:ro", self.doc["images"]["python"]["image"],
                   "python3", "/fault/front.py", str(FRONT_PORT), self.row["url"])

    # -------- GitHub Actions --------
    def github(self) -> tuple[int, str]:
        import yaml
        doc = yaml.safe_load(self.text(filled(self.root, self.row)))
        jobs = doc["jobs"]
        if "job" not in self.row and len(jobs) != 1:
            raise RowError(f"the template has {len(jobs)} jobs and the row doesn't say which is run")
        job = jobs[self.row.get("job") or next(iter(jobs))]
        if set(job) - {"runs-on", "timeout-minutes", "steps"} or job["runs-on"] != "ubuntu-latest":
            raise RowError(f"a job this runner doesn't know: {sorted(job)}")
        fault = ["-e", "PYTHONPATH=/fault/double"] if self.planted and self.row["fault"]["plant"] == "double" else []
        docker("run", "-d", "--name", self.main, "-w", "/work", "-v", f"{self.work}:/work", "-v",
               f"{self.root / FAULTS}:/fault:ro", "-v", f"{self.suite['action']}:/suite:ro", *fault,
               self.doc["images"][self.row["image"]]["image"], "sleep", str(LIMIT_S + 60))
        docker("exec", self.main, "mkdir", "-p", "/tmp/runner")
        self.online = True
        self.start_front()
        for step in job["steps"]:
            self.known(step)
            if "run" in step:
                if self.row["project"].startswith("kits/"):
                    if not str(step.get("name", "")).startswith("Install"):   # that one was run when the image was built
                        self.before += f"bash -e -c {shlex.quote(step['run'])} || exit 1\n"
                    continue                          # it needs what the install step installed: run in the kit's image
                script = in_flight(step["run"], pypi_has) if self.suite["tree"] else step["run"]
                if script != step["run"]:
                    self.note = "; the package is this checkout's own: PyPI doesn't have that version yet"
                rc = self.shell(script, step.get("env") or {}, "bash -e", str(step.get("name", "")).startswith("Install"))
                if rc:
                    return rc, str(step.get("name", "run"))
                continue
            used, _, ref = step["uses"].partition("@")
            if used == "actions/checkout":
                continue
            if used in SETUPS:
                self.setup(used, step.get("with") or {})
            elif used == SUITE_ACTION:
                rc, where = self.action(step.get("with") or {})
                if rc:
                    return rc, where
            else:
                raise RowError(f"uses: {step['uses']} is not something this runner can run")
        return 0, ""

    @staticmethod
    def known(step: Json) -> None:
        if set(step) - STEP_KEYS or ("run" in step) == ("uses" in step):
            raise RowError(f"a step this runner doesn't know: {sorted(step)}")

    def setup(self, used: str, given: Json) -> None:
        key, ask = SETUPS[used]
        if set(given) != {key}:
            raise RowError(f"{used} with {sorted(given)}, not {key}")
        says = docker("exec", self.main, *ask, timeout=self.left()).stdout.strip()
        if not re.search(rf"(?<![\d.])(v|go)?{re.escape(str(given[key]))}(?![\d])", says):
            raise RowError(f"the template asks for {key} {given[key]} and the container has {says}")

    def net(self, wanted: bool) -> None:
        if wanted == self.online:
            return
        docker("network", "connect" if wanted else "disconnect", "bridge", self.main)
        self.online = wanted
        if not wanted:
            said = docker("exec", self.main, "python3", "-c", OUTSIDE, check=False).stdout.strip()
            if said != "cut":                         # said in a word: a probe that didn't run shows nothing
                raise RowError(f"the network should be cut, and the probe of an outside address says {said or 'nothing'}")

    def shell(self, script: str, env: Json, how: str, online: bool, extra: Json | None = None) -> int:
        self.net(online)
        have = {"CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_WORKSPACE": "/work", "RUNNER_TEMP": "/tmp/runner",
                "GITHUB_OUTPUT": "/tmp/runner/output", "GITHUB_ENV": "/tmp/runner/env",
                "GITHUB_STEP_SUMMARY": "/tmp/runner/summary.md", **(extra or {}), **env}
        r = docker("exec", "-w", "/work", *[x for k, v in have.items() for x in ("-e", f"{k}={v}")], self.main,
                   *shlex.split(how), "-c", script, timeout=self.left(), check=False)
        self.log.append(f"$ {script.strip()[:200]}\n{r.stdout[-1500:]}{r.stderr[-1500:]}\nrc {r.returncode}")
        return r.returncode

    def action(self, given: Json) -> tuple[int, str]:
        """The suite's own Action, step by step from its action.yml, with the inputs as the template gives them."""
        import yaml
        doc = yaml.safe_load((Path(self.suite["action"]) / "action.yml").read_text(encoding="utf-8"))
        inputs = {k: str(v.get("default", "")) for k, v in doc["inputs"].items()}
        unknown = set(given) - set(inputs)
        if unknown:
            raise RowError(f"the Action has no input {sorted(unknown)}")
        inputs |= {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in given.items()}
        kit = self.row["project"].startswith("kits/")
        if kit:                                       # the start line runs in the kit's pinned image, beside the Action
            line, inputs["start"] = inputs["start"], ""
            threading.Thread(target=self.beside, args=(line, inputs["port"]), daemon=True).start()
        ctx: dict[str, dict[str, str]] = {
            "inputs": inputs, "steps": {},
            "github": {"action_path": "/suite", "event_name": "push", "token": "", "action_repository": SUITE_ACTION,
                       "action_ref": "v2"}}
        inputs["github-token"] = ""
        failed: tuple[int, str] = (0, "")
        for step in doc["runs"]["steps"]:
            self.known(step)
            cond = str(step.get("if", "success()"))
            if "always()" not in cond and failed[0]:
                continue
            if not expression(cond, ctx, bool(failed[0])):
                continue
            if "uses" in step:
                raise RowError(f"the Action's step {step['name']} would run {step['uses']}, and no row may")
            if step.get("shell") != "bash":
                raise RowError(f"the Action's step {step['name']} has no bash")
            env = {k: interpolate(v, ctx) for k, v in (step.get("env") or {}).items()}
            script = interpolate(step["run"], ctx)
            rc = self.shell(script, env, "bash --noprofile --norc -eo pipefail", "curl " in script,
                            {"GITHUB_ACTION_PATH": "/suite", "PYTHONDONTWRITEBYTECODE": "1"})
            if self.beside_error:
                raise RowError(self.beside_error)
            if rc and not failed[0]:
                failed = (rc, str(step["name"]))
        return failed

    def beside(self, line: str, port: str) -> None:
        """The kit's own image runs the kit's steps and then the template's start line, which reads what the steps passed on,
        once the double listens, in the same network."""
        script = ("export RUNNER_TEMP=/tmp/runner GITHUB_ENV=/tmp/env\nmkdir /tmp/runner && : > /tmp/env\n"
                  f"{self.before}set -a; . /tmp/env; set +a\nexec sh -c {shlex.quote(line)}")
        try:
            kit = json.loads((self.root / "kits/images.json").read_text(encoding="utf-8"))[self.row["project"].split("/")[1]]
            ask = f"import socket;socket.create_connection(('127.0.0.1',{int(port)}),1)"
            while docker("exec", self.main, "python3", "-c", ask, check=False).returncode:
                if self.over.wait(0.5):
                    return
            docker("run", "-d", "--name", self.app, "--network", f"container:{self.main}", "--platform", kit["platform"],
                   "-w", "/src", "-e", f"X402_FACILITATOR_URL=http://127.0.0.1:{int(port)}", f"{kit['image']}@{kit['digest']}",
                   "bash", "-c", script, timeout=LIMIT_S)
        except RowError as e:
            self.beside_error = f"the kit's app didn't start: {e}"

    # -------- GitLab, and the container line --------
    def gitlab(self) -> tuple[int, str]:
        import yaml
        doc = yaml.safe_load((self.root / self.row["template"]).read_text(encoding="utf-8"))
        name = "x402-conformance"
        job, base = doc[name], doc[doc[name]["extends"]]
        if (set(job) | set(base)) - GITLAB_KEYS or set(doc) != {"variables", name, job["extends"]}:
            raise RowError("a GitLab key this runner doesn't know")
        mine = json.loads(self.text(json.dumps(self.row["placeholders"])))
        env = {**doc["variables"], **(base.get("variables") or {}), **(job.get("variables") or {}), **mine}
        image = re.sub(r"\$(\w+)", lambda m: str(env[m[1]]), base["image"]["name"])
        return self.suite_container([*[x for k, v in env.items() for x in ("-e", f"{k}={v}")], "-v", f"{self.work}:/work",
                                     "--entrypoint", "sh"], image, ["-e", "-c", "\n".join(base["script"])])

    def container_line(self) -> tuple[int, str]:
        words = shlex.split(self.text(line_of((self.root / self.row["template"]).read_text(encoding="utf-8"))))
        image = self.doc["images"]["suite"]["image"]
        at = words.index(image)
        if words[:3] != ["docker", "run", "--rm"]:
            raise RowError("the line doesn't start with docker run --rm")
        return self.suite_container([w.replace("$PWD", str(self.work)) for w in words[3:at]], image, words[at + 1:])

    def suite_container(self, options: list[str], image: str, command: list[str]) -> tuple[int, str]:
        if image != self.doc["images"]["suite"]["image"]:
            raise RowError(f"the image {image} is not the one the table names")
        docker("run", "-d", "--name", self.main, *options, self.suite["image"], *command)
        self.start_front()
        rc = int(docker("wait", self.main, timeout=self.left()).stdout.strip())
        r = docker("logs", self.main, check=False)
        self.log.append(f"{r.stdout[-1500:]}{r.stderr[-1500:]}\nrc {rc}")
        return rc, "x402-conformance ci"


def line_of(text: str) -> str:
    """The one docker run line that ends in the image's `ci`."""
    found = [ln for ln in text.splitlines() if re.match(r"docker run .*/x402-conformance:\d+ ci$", ln)]
    if len(found) != 1:
        raise RowError(f"docs/USING.md gives {len(found)} container lines, not one")
    return found[0]


# ---------------- what a run showed ----------------
def graded(doc: Json) -> list[Json]:
    results = doc.get("results")
    if isinstance(results, dict):                     # the offline run: the reference double's checks
        results = results.get("reference")
    return [r for r in results or [] if r.get("status") != "unsupported"]


def verdict(row: Json, planted: bool, rc: int, step: str, doc: Json | None, front: str) -> tuple[str, str]:
    if doc is None:
        return "error", f"it left no results (rc {rc}{', at ' + step if step else ''})"
    ran = graded(doc)
    failed = [str(r["check"]) for r in ran if not r["pass"] and r.get("severity", "error") == "error"
              and r.get("status") != "not_applicable"]   # what doesn't apply to the project fails nothing, as in the Action
    if any(f.split(" ")[0] == "RX" for f in failed) or doc.get("error"):
        return "error", "the probe did not complete"
    if not planted:
        if rc == 0 and not failed and len(ran) >= LEAST_CHECKS:
            return "green", f"{len(ran)} checks passed"
        what = "; ".join(failed) if failed else f"{len(ran)} checks graded"
        return "red" if failed else "error", f"rc {rc}{', at ' + step if step else ''}: {what}"
    want = row["fault"]["check"]
    named = [f for f in failed if f.split(" ")[0] == want]
    if rc == 0:
        return "green", "the fault is planted and the run ended well"
    if not named:
        return "error", f"it failed, but not for the planted fault: {want} is not among {failed or 'no failed check'}"
    if row["fault"]["plant"] == "front":
        r0 = next(r for r in ran if r["check"].split(" ")[0] == want)
        if PLANTED not in front or (r0.get("detail") or {}).get("status") != 200:
            return "error", f"{want} failed, but not because the front served the route: {r0.get('detail')}"
    return "red", f"{named[0]}: as planted"


# ---------------- all rows ----------------
def suite_of(root: Path, doc: Json, which: str, into: Path, image_too: bool) -> Json:
    """Whose Action and image are run: this checkout's, or the released ones the templates name."""
    if which == "tree":
        image = f"x402-conformance:first-time-{os.getpid()}"
        out = {"tree": True, "says": "this checkout", "action": str(root), "image": image}
        if image_too:
            built_from = str(root / doc["images"]["suite"]["built_from"])
            docker("build", "-q", "-f", built_from, "-t", out["image"], str(root), timeout=900)
        return out
    ref = "v2"
    r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", ref, REPO, str(into)], capture_output=True, text=True)
    if r.returncode:
        raise RowError(f"the tag {ref} could not be read: {r.stderr[-200:]}")
    if image_too:
        docker("pull", "-q", doc["images"]["suite"]["image"], timeout=900)
    return {"tree": False, "says": f"the released {ref}", "action": str(into), "image": doc["images"]["suite"]["image"]}


def once(rows: Json) -> dict[str, list[str]]:
    """Rows that say the same but for their name share one run: the systems on the one container line."""
    out: dict[str, list[str]] = {}
    for key, r in rows.items():
        out.setdefault(json.dumps({k: v for k, v in r.items() if k != "name"}, sort_keys=True), []).append(key)
    return {keys[0]: keys for keys in out.values()}


def run(root: Path = ROOT, which: str = "tree", only: list[str] | None = None,
        planted: tuple[bool, ...] = (False, True)) -> Json:
    doc = table(root)
    rows = {k: r for k, r in doc["rows"].items() if not only or k in only}
    if only and set(only) - set(rows):
        raise SystemExit(f"first_time: no row {sorted(set(only) - set(rows))}")
    shared = once(rows)
    tmp = Path(tempfile.mkdtemp(prefix="x402-first-time-suite-"))
    try:
        suite = suite_of(root, doc, which, tmp / "suite", any(rows[k]["image"] == "suite" for k in shared))
        need = {doc["images"][n]["image"] for n in {rows[k]["image"] for k in shared} | {"python"} if n != "suite"}
        kits = json.loads((root / "kits/images.json").read_text(encoding="utf-8"))
        need |= {f"{kits[s]['image']}@{kits[s]['digest']}" for s in (r["project"][5:] for r in rows.values()
                                                                 if r["project"].startswith("kits/"))}
        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(lambda i: docker("pull", "-q", "--platform", "linux/amd64", i, timeout=900), sorted(need)))
            done = list(pool.map(lambda j: Run(root, doc, j[0], j[1], suite).go(), [(k, p) for k in shared for p in planted]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        # What this run built goes with it. Docker's build cache is shared by the whole machine, so it is left to its owner.
        if which == "tree" and any(rows[k]["image"] == "suite" for k in shared):
            docker("image", "rm", "-f", f"x402-conformance:first-time-{os.getpid()}", check=False)
    found = [{**d, "row": key} for d in done for key in shared[d["row"]]]
    return {"suite": suite["says"], "ok": bool(found) and all(map(good, found)), "runs": found}


def good(d: Json) -> bool:
    return bool(d["result"] == ("red" if d["planted"] else "green"))


def report(res: Json) -> str:
    lines = [f"The suite that was run: {res['suite']}.", ""]
    for d in res["runs"]:
        how = "with the planted fault" if d["planted"] else "as written"
        lines.append(f"- {'ok' if good(d) else 'NOT OK'}: {d['row']}, {how}: {d['result']}: {d['why']} ({d['seconds']} s)")
    return "\n".join(lines)


class Issues:
    """The one issue with the label, through GitHub's REST API. The workflow's token writes issues and nothing else."""

    def __init__(self, repo: str, token: str, api: str = "https://api.github.com") -> None:
        self.base, self.token = f"{api}/repos/{repo}", token

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "Content-Type": "application/json", "User-Agent": "x402-conformance-first-time"}
        req = urllib.request.Request(self.base + path, method=method, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as r:   # noqa: S310 - the GitHub API's own address
            return json.loads(r.read() or b"null")

    def record(self, res: Json) -> str:
        found = self.call("GET", f"/issues?state=open&labels={LABEL}&per_page=10") or []
        now = next((i for i in found if "pull_request" not in i), None)
        if not res["ok"]:
            if now:
                self.call("POST", f"/issues/{now['number']}/comments", {"body": report(res)})
                return "commented"
            self.call("POST", "/issues", {"title": TITLE, "labels": [LABEL], "body": report(res)})
            return "opened"
        if now:
            self.call("POST", f"/issues/{now['number']}/comments", {"body": "Every row goes green again.\n\n" + report(res)})
            self.call("PATCH", f"/issues/{now['number']}", {"state": "closed"})
            return "closed"
        return "nothing to do"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="every CI system and stack the docs name, from our template on a small project")
    ap.add_argument("--check", action="store_true", help="the table is whole and equal to the docs; nothing is run")
    ap.add_argument("--row", action="append", help="this row only (may be given again)")
    ap.add_argument("--suite", choices=("tree", "tag"), default="tree")
    ap.add_argument("--out")
    ap.add_argument("--issue", action="store_true", help="open, comment on or close the one issue")
    a = ap.parse_args(argv)
    bad = problems()
    if bad:
        print("first_time: " + "; ".join(bad), file=sys.stderr)
        return 1
    if a.check:
        print(f"first_time: {len(table()['rows'])} rows, and the docs name each")
        return 0
    try:
        res = run(which=a.suite, only=a.row)
    except RowError as e:                             # nothing ran at all: that is a failure to report too
        nothing = {"row": "all rows", "planted": False, "result": "error", "why": str(e), "seconds": 0}
        res = {"suite": a.suite, "ok": False, "runs": [nothing]}
    print(report(res))
    for d in res["runs"]:
        if d.get("log"):
            print(f"\n--- {d['row']}{', planted' if d['planted'] else ''}\n{d['log']}")
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    if a.issue:
        repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
        if not repo or not token:
            print("first_time: --issue needs GITHUB_REPOSITORY and GITHUB_TOKEN", file=sys.stderr)
            return 2
        print(f"issue: {Issues(repo, token, os.environ.get('GITHUB_API_URL', 'https://api.github.com')).record(res)}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
