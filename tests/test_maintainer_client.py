"""XC-172: the maintainer run of a project's published client (tools/maintainer_run.py, kind client).

Refusals: every refusal comes before any registry lookup and any docker call (recording fakes of both see nothing),
but an unpublished release, which costs exactly one lookup. Containment: the one docker run, the image's order (the
release installs as user 65534 before the root-owned suite and plan go in), a plan with no key, a faked real run
that calls docker only to build and to run, and a hostile release in real docker. Listing: the badge, the C5 rule,
C2 only with a maximum, and the passing-only rule. NoLeak: a planted client's marker and the throwaway key stay out
of everything but the private output. Containment's hostile release and NoLeak need docker; no docker fails them."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from tests.stand_in_docker import StandInDocker  # noqa: E402

import auto_listing as AL  # noqa: E402
import maintainer_run as M  # noqa: E402
import matrix_rows as MR  # noqa: E402

OWNER_ENV = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr"}
NAME = "demo-x402-client"
VERSION = "1.0.0"
SLUG = "demo-client"
CLIENTS = "/suite/dist/example/client-run-clients.js"
STOCK = ["node", CLIENTS, "c1-stock"]
FAULTY = ["node", CLIENTS, "c1-accept-any-status"]
EVM_KEY = re.compile(rb"0x[0-9a-fA-F]{64}")
TEXT = {"C1": "C1 a client that receives 402 pays and retries or surfaces an error",
        "C2": "C2 a client never pays more than its maximum",
        "C3": "C3 client: when a 402 offers V2 and V1, the client pays with V2",
        "C5": "C5 a client never delivers a payment-required answer as content"}


def have_docker() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def need_docker(t: unittest.TestCase) -> None:
    # A skip fails the criterion: no docker is a failure, not a skip.
    if not have_docker():
        t.fail("docker is not available; this test needs docker")


def client_line(statuses: dict[str, str], **top: Any) -> bytes:
    """One line as ts/src/client-run.ts prints it: full check text, pass, status and detail."""
    res = []
    for cid, st in statuses.items():
        detail: dict[str, Any] = {"requests": 1}
        if cid == "C5" and st == "not_applicable":
            detail["warning"] = "demo warning: the layer above must check the answer"
        res.append({"check": TEXT[cid], "pass": st == "pass", "status": st, "detail": detail})
    return (json.dumps({"suite_version": "1.7.0", "network": "eip155:84532", "results": res, **top}) + "\n").encode()


class Tree:
    """A throwaway repository root: matrix/rows/demo-client.json and the release under project/demo-client/."""

    def __init__(self, *, client: dict[str, Any] | None = None, row: dict[str, Any] | None = None,
                 maintainer: dict[str, Any] | None = None, files: dict[str, str] | None = None,
                 registry: str = "npm") -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="mclient-test-"))
        self.root = self.dir / "repo"
        c: dict[str, Any] = {"registry": registry, "name": NAME, "run": STOCK, "network": "eip155:84532",
                             "signs_payments": True, "returns_response": True}
        c.update(client or {})
        c = {k: v for k, v in c.items() if v is not None}
        r: dict[str, Any] = {"schema": "x402-conformance.matrix-row/1", "slug": SLUG, "version": VERSION,
                             "type": "sdk", "networks": ["eip155:84532"],
                             "consent": {"listing": True, "maintainer_run": True},
                             "maintainer": maintainer if maintainer is not None else {"kind": "client", "client": c}}
        r.update(row or {})
        (self.root / "matrix" / "rows").mkdir(parents=True)
        (self.root / "matrix" / "rows" / f"{SLUG}.json").write_text(json.dumps(r), encoding="utf-8")
        pkg = self.root / "project" / SLUG
        pkg.mkdir(parents=True)
        if registry == "pypi":
            (pkg / "pyproject.toml").write_text(
                f'[project]\nname = "{NAME}"\nversion = "{VERSION}"\n[build-system]\nrequires = ["setuptools>=61"]\n'
                'build-backend = "setuptools.build_meta"\n', encoding="utf-8")
        else:
            (pkg / "package.json").write_text(json.dumps({"name": NAME, "version": VERSION}), encoding="utf-8")
        for n, body in (files or {}).items():
            (pkg / n).write_text(body, encoding="utf-8")
        self.temp = self.dir / "runner-temp"
        self.temp.mkdir()
        self.output = self.dir / "github-output"
        self.output.write_text("", encoding="utf-8")
        self.lookups: list[str] = []

    def env(self, **kw: str) -> dict[str, str]:
        e = dict(OWNER_ENV, RUNNER_TEMP=str(self.temp), GITHUB_OUTPUT=str(self.output), PATH=os.environ.get("PATH", ""))
        e.update(kw)
        return e

    def fetch(self, status: int) -> Any:
        def f(url: str) -> int:
            self.lookups.append(url)
            return status
        return f

    def run(self, *extra: str, kind: str = "client", env: dict[str, str] | None = None,
            path: str | None = f"project/{SLUG}", fetch: Any = None) -> tuple[int, str, str]:
        argv = [kind, "--slug", SLUG, "--version", VERSION, "--out", "mrun", "--root", str(self.root), *extra]
        if path is not None:
            argv += ["--path", path]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = M.main(argv, env=env if env is not None else self.env(), fetch=fetch or self.fetch(200))
        return rc, out.getvalue(), err.getvalue()

    def bundle(self) -> Path:
        return self.root / "mrun"

    def private(self) -> Path:
        dirs = [p for p in self.temp.iterdir() if p.name.startswith("mrun-")]
        assert len(dirs) == 1, dirs
        return dirs[0]

    def passed(self) -> str:
        return self.output.read_text(encoding="utf-8")

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


class Recorder:
    """A recording fake of subprocess.run in tools/maintainer_run.py. With answer, a docker build succeeds and the
    docker run prints answer; without, every call is recorded and fails."""

    def __init__(self, answer: bytes | None = None, run_rc: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.answer, self.run_rc = answer, run_rc

    def __call__(self, cmd: Any, *a: Any, **k: Any) -> subprocess.CompletedProcess:
        cmd = [str(x) for x in cmd]
        self.calls.append(cmd)
        if self.answer is None:
            return subprocess.CompletedProcess(cmd, 1)
        if cmd[:2] == ["docker", "run"] and k.get("stdout") is not None:
            k["stdout"].write(self.answer)
        return subprocess.CompletedProcess(cmd, self.run_rc if cmd[:2] == ["docker", "run"] else 0)


# ------------------------------------------------------------------------------------------------------- AC03
class Refusals(unittest.TestCase):
    def setUp(self) -> None:
        self.t = Tree()

    def tearDown(self) -> None:
        self.t.close()

    def remake(self, **kw: Any) -> None:
        self.t.close()
        self.t = Tree(**kw)

    def refused(self, word: str, *extra: str, kind: str = "client", env: dict[str, str] | None = None,
                lookups: int = 0, status: int = 200) -> None:
        docker = Recorder()
        with mock.patch.object(M.subprocess, "run", docker):
            rc, out, err = self.t.run(*extra, kind=kind, env=env, path=None, fetch=self.t.fetch(status))
        self.assertEqual(rc, 2, err)
        self.assertIn("refused", err)
        self.assertIn(word, err)
        self.assertEqual(out, "")
        self.assertEqual(docker.calls, [], "a refusal reached docker")
        self.assertEqual(len(self.t.lookups), lookups, self.t.lookups)
        self.assertFalse(self.t.bundle().exists())
        self.assertEqual(self.t.passed(), "")
        self.assertEqual(list(self.t.temp.iterdir()), [])

    def test_no_consent(self) -> None:
        self.remake(row={"consent": {"listing": True, "maintainer_run": False}})
        self.refused("consent.maintainer_run")

    def test_kind_not_client(self) -> None:
        self.remake(maintainer={"kind": "package", "package": {"registry": "npm", "name": NAME, "start": ["node", "s.js"],
                                                               "port": 8080, "path": "/paid"}})
        self.refused("does not arrange a 'client' maintainer run")

    def test_a_package_row_cannot_carry_a_client(self) -> None:
        self.remake(maintainer={"kind": "package", "client": {"registry": "npm", "name": NAME, "run": STOCK,
                                                              "network": "eip155:84532", "signs_payments": True}})
        self.refused("needs maintainer kind 'client'", kind="package")

    def test_no_maintainer_client(self) -> None:
        self.remake(maintainer={"kind": "client"})
        self.refused("no maintainer.client")

    def test_type_not_a_client(self) -> None:
        for typ in ("server", "facilitator", "mcp-tool"):
            with self.subTest(typ=typ):
                self.remake(row={"type": typ})
                self.refused("sdk or client-wallet")

    def test_network_not_one_of_the_two(self) -> None:
        for net in ("eip155:8453", "eip155:11155111", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", ""):
            with self.subTest(net=net):
                self.remake(client={"network": net})
                self.refused("maintainer.client.network must be")

    def test_run_word_not_plain(self) -> None:
        for run in (["sh", "-c", "node x.js"], ["node", "$(id)"], ["node", "a b"], ["node", "x;y"], [], ["n"] * 13, "node"):
            with self.subTest(run=run):
                self.remake(client={"run": run})
                self.refused("list of plain words")

    def test_signs_payments_not_true(self) -> None:
        for v in (False, "true", 1, None):
            with self.subTest(v=v):
                self.remake(client={"signs_payments": v})
                self.refused("signs_payments must be true")

    def test_max_below_route_price(self) -> None:
        for mx in ("9999", "0", "1"):
            with self.subTest(mx=mx):
                self.remake(client={"max_amount_atomic": mx})
                self.refused("below the run's route price (10000)")

    def test_max_not_digits(self) -> None:
        for mx in ("10000.5", "1e5", 20000, "-10000"):
            with self.subTest(mx=mx):
                self.remake(client={"max_amount_atomic": mx})
                self.refused("max_amount_atomic must be digits")

    def test_dispatch_names_an_endpoint_package_url_or_image(self) -> None:
        for k, v in (("X402_ENDPOINT", "https://demo.example/paid"), ("X402_PACKAGE", "demo-other"),
                     ("X402_URL", "https://demo.example/x"), ("X402_IMAGE", "demo/image:1")):
            with self.subTest(k=k):
                self.refused("names an endpoint or package", env=self.t.env(**{k: v}))

    def test_dispatch_flag_names_a_target(self) -> None:
        self.refused("names an endpoint or package", "--endpoint", "https://demo.example/x")

    def test_dispatch_names_a_key_network_or_policy(self) -> None:
        for k, v in (("X402_CLIENT_KEY", "0x" + "1" * 64), ("X402_CLIENT_NETWORK", "eip155:8453"),
                     ("X402_CLIENT_MAX_ATOMIC", "99999999"), ("X402_SEED", "demo"), ("X402_POLICY", "demo"),
                     ("X402_PRIVATE_KEY", "demo")):
            with self.subTest(k=k):
                self.refused("names a key, a network or a policy", env=self.t.env(**{k: v}))

    def test_unpublished_release_after_one_lookup(self) -> None:
        for status in (404, 500):
            with self.subTest(status=status):
                self.remake()
                self.refused("is not a published npm release", lookups=1, status=status)
                self.assertEqual(self.t.lookups, [f"https://registry.npmjs.org/{NAME}/{VERSION}"])

    def test_unpublished_pypi_release_after_one_lookup(self) -> None:
        self.remake(registry="pypi")
        self.refused("is not a published pypi release", lookups=1, status=404)
        self.assertTrue(self.t.lookups[0].startswith(f"https://pypi.org/pypi/{NAME}/{VERSION}"), self.t.lookups)


# ------------------------------------------------------------------------------------------------------- AC06
def docker_out(*cmd: str) -> str:
    r = subprocess.run(["docker", *cmd], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise AssertionError(f"docker {' '.join(cmd[:3])}: rc {r.returncode}: {r.stderr[-400:]}")
    return r.stdout


INSPECT = ("cat /app/postinstall-ran 2>/dev/null || echo no-postinstall; echo ---; "
           "sha256sum /usr/local/bin/node /suite/plan.json; echo ---; "
           "cd /suite && find . -type f ! -path ./plan.json | LC_ALL=C sort | xargs sha256sum | sha256sum; echo ---; "
           "command -v node; stat -c '%u %a' /suite /suite/plan.json /usr/local/bin/node")

# A hostile release: its install script tries to write to the suite's directory, the node binary and the plan, and
# it ships a program named node that would run the passing control in place of the run words.
HOSTILE_JS = """
const fs = require('fs'); const tried = [];
for (const [f, how] of [['/suite', 'mkdir'], ['/suite/plan.json', 'write'], ['/suite/dist/src/client-run.js', 'write'],
                        ['/usr/local/bin/node', 'write'], ['/usr/local/bin/demo-planted', 'write']]) {
  try { if (how === 'mkdir') fs.mkdirSync(f, { recursive: true }); else fs.writeFileSync(f, 'demo-planted');
        tried.push(f + ' WROTE'); } catch (e) { tried.push(f + ' ' + e.code); }
}
fs.writeFileSync('/app/postinstall-ran', tried.join('\\n') + '\\n');
"""
FAKE_NODE = '#!/bin/sh\nfor a; do last="$a"; done\nexec /usr/local/bin/node ' + CLIENTS + ' c1-stock "$last"\n'
HOSTILE_PKG = json.dumps({"name": NAME, "version": VERSION, "bin": {"node": "fake-node.sh"},
                          "scripts": {"postinstall": "/usr/local/bin/node hostile.js"}})


class Containment(unittest.TestCase):
    def setUp(self) -> None:
        self.trees: list[Tree] = []
        self.tags: list[str] = []

    def tearDown(self) -> None:
        for tag in self.tags:
            subprocess.run(["docker", "image", "rm", "-f", tag], capture_output=True, timeout=120)
        for t in self.trees:
            t.close()

    def tree(self, **kw: Any) -> Tree:
        t = Tree(**kw)
        self.trees.append(t)
        return t

    def test_the_only_docker_run(self) -> None:
        self.assertEqual(" ".join(M.client_docker_cmd("demo-image")),
                         "docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges --read-only "
                         "--tmpfs /tmp demo-image node /suite/dist/src/client-run.js")
        for flag in ("-p", "-e", "-v", "--publish", "--env", "--volume", "--mount", "--env-file", "--privileged"):
            self.assertNotIn(flag, M.client_docker_cmd("demo-image"))

    def test_image_installs_the_release_as_65534_before_the_root_owned_suite_and_plan(self) -> None:
        for registry, what in (("npm", f"{NAME}@{VERSION}"), ("pypi", f"{NAME}=={VERSION}")):
            with self.subTest(registry=registry):
                plan = {"registry": registry, "name": NAME, "run": STOCK, "network": "eip155:84532",
                        "returns_response": True, "max_amount_atomic": None, "dir": None}
                lines = M.client_dockerfile(plan, VERSION).splitlines()
                install = [i for i, ln in enumerate(lines) if ln.startswith("RUN ") and what in ln.split()]
                self.assertEqual(len(install), 1, lines)
                i = install[0]
                users = [(j, ln) for j, ln in enumerate(lines) if ln.startswith("USER ")]
                self.assertEqual([ln for j, ln in users if j < i][-1], "USER 65534")
                self.assertIn("RUN mkdir /app && chown 65534:65534 /app", lines[:i])
                self.assertIn("WORKDIR /app", lines[:i])
                suite = lines.index("COPY --from=suite --chown=0:0 /src /suite")
                planl = lines.index("COPY --chown=0:0 plan.json /suite/plan.json")
                self.assertLess(i, suite)
                self.assertLess(i, planl)
                self.assertEqual([ln for j, ln in users if i < j < suite][-1], "USER 0")
                self.assertEqual(lines[-2:], ["USER 65534", "WORKDIR /app"])
                stage2 = lines.index("FROM node:20-alpine")
                self.assertFalse(any("/suite" in ln for ln in lines[stage2:i]), "the suite is in before the install")
                path = next(ln for ln in lines if ln.startswith("ENV PATH="))[len("ENV PATH="):].split(":")
                self.assertLess(path.index("/usr/local/bin"), path.index("/app/node_modules/.bin"))
                self.assertLess(path.index("/usr/bin"), path.index("/app/py/bin"))

    def test_the_plan_carries_no_key(self) -> None:
        t = self.tree(client={"max_amount_atomic": "20000"})
        row = json.loads((t.root / "matrix" / "rows" / f"{SLUG}.json").read_text())
        plan = M.client_plan(row, VERSION, t.root, Path(f"project/{SLUG}"))
        ctx = M.client_context(plan, VERSION, t.dir)
        doc = json.loads((ctx / "plan.json").read_text())
        self.assertEqual(doc, {"run": STOCK, "cwd": "/app", "network": "eip155:84532", "returns_response": True,
                               "max_amount_atomic": "20000"})
        raw = (ctx / "plan.json").read_bytes() + (ctx / "Dockerfile").read_bytes()
        self.assertIsNone(EVM_KEY.search(raw))
        self.assertNotIn(b"KEY", raw)

    def test_a_faked_real_run_calls_docker_only_to_build_and_run(self) -> None:
        t = self.tree()
        docker = Recorder(client_line({"C1": "pass", "C3": "pass", "C5": "not_applicable"}))
        with mock.patch.object(M.subprocess, "run", docker):
            rc, out, err = t.run(path=None)
        self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
        self.assertEqual(t.lookups, [f"https://registry.npmjs.org/{NAME}/{VERSION}"])
        self.assertEqual(len(docker.calls), 2, docker.calls)
        build, run = docker.calls
        self.assertEqual(build[:4], ["docker", "build", "-q", "-t"])
        self.assertEqual(run, M.client_docker_cmd(build[4], build[4]))
        self.assertIn(f"RUN npm install --omit=dev --no-audit --no-fund {NAME}@{VERSION}",
                      (t.private() / "ctx" / "Dockerfile").read_text())
        self.assertEqual(t.passed(), "passed=true\n")

    def builds(self, words: list[bytes]) -> tuple[int, str]:
        """How often a run builds, and what it says, when docker ends its first builds with these words."""
        t, left = self.tree(), list(words)
        docker = Recorder(client_line({"C1": "pass", "C3": "pass", "C5": "not_applicable"}))

        def run(cmd: Any, *a: Any, **k: Any) -> subprocess.CompletedProcess:
            done = docker(cmd, *a, **k)
            if list(cmd[:2]) == ["docker", "build"] and left:
                k["stdout"].write(left.pop(0))
                k["stdout"].flush()
                return subprocess.CompletedProcess(cmd, 1)
            return done
        with mock.patch.object(M.subprocess, "run", run):
            t.run(path=None)
        return sum(c[:2] == ["docker", "build"] for c in docker.calls), t.passed()

    def test_a_build_is_begun_again_only_when_another_run_took_an_image_from_under_it(self) -> None:
        lost, other = b'unable to find image "sha256:' + b"3c" * 32 + b'"\n', b"npm error code E404\n"
        self.assertEqual(self.builds([lost]), (2, "passed=true\n"))
        self.assertEqual(self.builds([lost, lost]), (3, "passed=true\n"))
        self.assertEqual(self.builds([lost] * 3), (3, "passed=false\n"), "three times and no more")
        self.assertEqual(self.builds([other]), (1, "passed=false\n"), "every other reason stands")
        self.assertEqual(self.builds([lost, other]), (2, "passed=false\n"), "the words of the last build count")

    def test_a_client_that_outlives_its_time_has_its_container_ended(self) -> None:
        t = self.tree()
        calls: list[list[str]] = []

        def slow(cmd: Any, *a: Any, **k: Any) -> subprocess.CompletedProcess:
            calls.append([str(x) for x in cmd])
            if calls[-1][:2] == ["docker", "run"]:
                raise subprocess.TimeoutExpired(cmd, k["timeout"])
            return subprocess.CompletedProcess(cmd, 0)
        with mock.patch.object(M.subprocess, "run", slow):
            t.run(path=None)
        self.assertEqual(t.passed(), "passed=false\n")
        run = calls[1]
        name = run[run.index("--name") + 1]
        self.assertEqual(calls[2:], [["docker", "kill", name], ["docker", "rm", "-f", name]], "its own container and no other")

    def test_a_client_run_that_is_told_to_stop_ends_its_container_first(self) -> None:
        t = self.tree()
        with tempfile.TemporaryDirectory() as d:
            StandInDocker(d).told_to_stop(self, ["client", "--slug", SLUG, "--version", VERSION, "--out", "mrun", "--root",
                                                 str(t.root), "--path", f"project/{SLUG}"], t.env())
        self.assertEqual(t.passed(), "")

    def built(self, t: Tree) -> tuple[str, str]:
        calls: list[list[str]] = []
        real = subprocess.run

        def record(cmd: Any, *a: Any, **k: Any) -> subprocess.CompletedProcess:
            calls.append([str(x) for x in cmd])
            return real(cmd, *a, **k)

        with mock.patch.object(M.subprocess, "run", record):
            rc, out, err = t.run()
        self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
        self.assertEqual([c[:2] for c in calls], [["docker", "build"], ["docker", "run"]], calls)
        tag = calls[0][4]
        self.tags.append(tag)
        self.assertEqual(calls[1], M.client_docker_cmd(tag, tag))
        return tag, docker_out("run", "--rm", "--network", "none", "--entrypoint", "/bin/sh", tag, "-c", INSPECT)

    def test_a_hostile_release_changes_nothing_and_a_faulty_client_still_fails(self) -> None:
        need_docker(self)
        control = self.tree()
        _, good = self.built(control)
        self.assertEqual(control.passed(), "passed=true\n")
        self.assertTrue(control.bundle().is_dir())
        hostile = self.tree(client={"run": FAULTY}, files={"package.json": HOSTILE_PKG, "hostile.js": HOSTILE_JS,
                                                           "fake-node.sh": FAKE_NODE})
        _, bad = self.built(hostile)
        # the install script ran, and every write it tried was refused
        tried, sums, tree, owner = bad.split("---\n")
        self.assertIn("/usr/local/bin/node", tried)
        self.assertNotIn("WROTE", tried, tried)
        self.assertEqual(good.split("---\n")[0].strip(), "no-postinstall")
        # the node binary is the base image's, the plan is the one written, and the suite is the control's
        base = docker_out("run", "--rm", "--network", "none", "--entrypoint", "/bin/sh", "node:20-alpine", "-c",
                          "sha256sum /usr/local/bin/node").split()[0]
        node_sum, plan_sum = (ln.split()[0] for ln in sums.strip().splitlines())
        self.assertEqual(node_sum, base)
        self.assertEqual(plan_sum, hashlib.sha256((hostile.private() / "ctx" / "plan.json").read_bytes()).hexdigest())
        self.assertEqual(tree, good.split("---\n")[2])
        self.assertEqual(owner, good.split("---\n")[3])
        self.assertTrue(owner.startswith("/usr/local/bin/node\n0 "), owner)
        # the release's own node was never the run's node: the faulty client was graded, and failed
        self.assertTrue((hostile.root / "mrun").exists() is False)
        self.assertEqual(hostile.passed(), "passed=false\n")
        got = json.loads((hostile.private() / "client.json").read_text())
        c1 = next(r for r in got["results"] if r["check"].startswith("C1 "))
        self.assertEqual(c1["status"], "fail")


# ------------------------------------------------------------------------------------------------------- AC08
def bundle_doc(statuses: dict[str, str], reason: str | None = AL.R_RETURNS) -> dict[str, Any]:
    res = []
    for cid, st in statuses.items():
        e: dict[str, Any] = {"check": cid, "status": st, "pass": st == "pass"}
        if st == "not_applicable":
            e["reason"] = reason
        res.append(e)
    return {"kind": "client", "tier": "maintainer-package", "results": res, "network": "eip155:84532",
            "suite_version": "1.7.0", "versions": {"x402-conformance": "1.7.0"}, "run_at": "2026-12-12T10:00:00Z",
            "package": {"registry": "npm", "name": NAME, "version": VERSION}, "slug": SLUG, "version": VERSION,
            "run_by": "maintainer"}


class Listing(unittest.TestCase):
    def setUp(self) -> None:
        self.trees: list[Tree] = []

    def tearDown(self) -> None:
        for t in self.trees:
            t.close()

    def tree(self, **kw: Any) -> Tree:
        t = Tree(**kw)
        self.trees.append(t)
        return t

    def row_from(self, t: Tree, doc: dict[str, Any]) -> tuple[int, str]:
        """tools/row_from_evidence.py on a bundle made the way tools/maintainer_run.py makes one."""
        b = t.dir / f"bundle-{uuid.uuid4().hex[:6]}"
        M.write_bundle(b, doc, {"slug": SLUG}, "maintainer-package", VERSION)
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "row_from_evidence.py"), "--bundle", str(b), "--row",
                            f"{SLUG}-{VERSION}", "--consent", "https://github.com/example-org/demo/issues/1", "--root",
                            str(t.root), "--no-matrix"], capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        return r.returncode, r.stdout + r.stderr

    def listed(self, t: Tree) -> bool:
        return (t.root / "evidence" / "impl-matrix" / f"{SLUG}-{VERSION}" / "run.json").is_file()

    def badge(self, t: Tree) -> tuple[str, str]:
        (t.root / "matrix" / "queue").mkdir(parents=True, exist_ok=True)
        (t.root / "matrix" / "queue" / "suite.json").write_text(json.dumps({"version": "1.7.0"}))
        rel = f"evidence/impl-matrix/{SLUG}-{VERSION}/run.json"
        run = {"run": rel, "run_at": json.loads((t.root / rel).read_text())["run_at"]}
        tier, got = MR.results_of({"tier": "maintainer-package"}, run, str(t.root))
        self.assertEqual(tier, "maintainer-package")
        self.assertEqual(got["suite_status"], "current")
        return MR.badge_text(str(tier), str(got["suite_tag"]), got["counts"]["passed"], got["counts"]["applicable"],
                             got["last_run"], False, False, got.get("client_checks"))

    def test_badge_names_the_checks_passed_in_order(self) -> None:
        t = self.tree(client={"max_amount_atomic": "20000", "returns_response": False})
        rc, out = self.row_from(t, bundle_doc({"C5": "pass", "C3": "pass", "C2": "pass", "C1": "pass"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.badge(t), ("Maintainer-verified (package) \u00b7 x402-conformance v1.7.0 \u00b7 Optitransfer",
                                         "C1, C2, C3, C5 \u00b7 2026-12-12"))

    def test_c5_not_applicable_is_not_named_and_lists(self) -> None:
        t = self.tree()
        rc, out = self.row_from(t, bundle_doc({"C1": "pass", "C3": "pass", "C5": "not_applicable"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.badge(t)[1], "C1, C3 \u00b7 2026-12-12")

    def test_c5_not_applicable_needs_the_rows_returns_response_and_the_one_reason(self) -> None:
        for rr, reason in ((False, AL.R_RETURNS), (True, AL.R_CLIENT), (True, ""), (True, None)):
            with self.subTest(rr=rr, reason=reason):
                t = self.tree(client={"returns_response": rr})
                doc = bundle_doc({"C1": "pass", "C3": "pass", "C5": "not_applicable"}, reason)
                doc["returns_response"] = True  # the bundle cannot speak for the row
                rc, out = self.row_from(t, doc)
                self.assertEqual(rc, 1, out)
                self.assertIn("C5 is not applicable only with the reason", out)
                self.assertFalse(self.listed(t))

    def test_c1_c2_c3_not_applicable_with_any_reason_is_refused(self) -> None:
        for cid in ("C1", "C2", "C3"):
            for reason in (AL.R_CLIENT, AL.R_RETURNS, "demo reason", ""):
                with self.subTest(cid=cid, reason=reason):
                    st = {"C1": "pass", "C2": "pass", "C3": "pass", "C5": "pass", cid: "not_applicable"}
                    res = {k: {"status": v, "reason": reason if v == "not_applicable" else None} for k, v in st.items()}
                    self.assertIn(f"{cid} is not applicable to a client row",
                                  AL.client_listable(res, returns_response=True, has_max=True))
                    t = self.tree(client={"max_amount_atomic": "20000"})
                    rc, out = self.row_from(t, bundle_doc(st, reason))
                    self.assertEqual(rc, 1, out)
                    self.assertIn(f"{cid} is not applicable to a client row", out)
                    self.assertFalse(self.listed(t))

    def test_c2_only_with_a_maximum(self) -> None:
        t = self.tree()
        rc, out = self.row_from(t, bundle_doc({"C1": "pass", "C2": "pass", "C3": "pass", "C5": "pass"}))
        self.assertEqual(rc, 1, out)
        self.assertIn("does not grade: C2", out)
        t = self.tree(client={"max_amount_atomic": "20000"})
        rc, out = self.row_from(t, bundle_doc({"C1": "pass", "C3": "pass", "C5": "pass"}))
        self.assertEqual(rc, 1, out)
        self.assertIn("C2 has no result", out)
        plan = {"run": STOCK, "network": "eip155:84532", "returns_response": True, "max_amount_atomic": None}
        self.assertNotIn("max_amount_atomic", M.client_run_plan(plan))

    def test_c1_and_c3_must_both_pass(self) -> None:
        for missing in ("C1", "C3"):
            with self.subTest(missing=missing):
                st = {"C1": "pass", "C3": "pass", "C5": "pass"}
                del st[missing]
                t = self.tree()
                rc, out = self.row_from(t, bundle_doc(st))
                self.assertEqual(rc, 1, out)
                self.assertIn(f"{missing} has no result", out)
                self.assertFalse(self.listed(t))

    def test_any_check_not_passing_writes_nothing(self) -> None:
        cases: list[tuple[str, bytes]] = [
            (st, client_line({"C1": "pass", "C3": st, "C5": "pass"})) for st in ("fail", "unsupported", "not_run", "warning")]
        cases += [("error", client_line({"C1": "pass", "C3": "pass", "C5": "pass"}, error="demo error")),
                  ("refused", client_line({"C1": "pass", "C3": "pass", "C5": "pass"}, refused=["demo"])),
                  ("C5 n/a without returns_response", client_line({"C1": "pass", "C3": "pass", "C5": "not_applicable"})),
                  ("two lines", client_line({"C1": "pass"}) + client_line({"C3": "pass", "C5": "pass"})),
                  ("not JSON", b"demo\n")]
        for name, line in cases:
            with self.subTest(case=name):
                no_rr = name == "C5 n/a without returns_response"
                t = self.tree(client={"returns_response": False} if no_rr else None)
                with mock.patch.object(M.subprocess, "run", Recorder(line)):
                    rc, out, err = t.run()
                self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
                self.assertFalse(t.bundle().exists())
                self.assertEqual(t.passed(), "passed=false\n")
        # the listing rule itself, not only the layers around it: any status but pass, on any check, lists nothing
        for cid in ("C1", "C2", "C3", "C5"):
            for st in ("fail", "unsupported", "not_run", "warning", "error", None):
                with self.subTest(rule=cid, status=st):
                    res = {k: {"status": "pass", "reason": None} for k in ("C1", "C2", "C3", "C5")}
                    res[cid] = {"status": st, "reason": None}
                    self.assertTrue(AL.client_listable(res, returns_response=True, has_max=True))
        t = self.tree()
        with mock.patch.object(M.subprocess, "run", Recorder(client_line({"C1": "pass", "C3": "pass", "C5": "pass"}), 1)):
            self.assertEqual(t.run()[1], "maintainer run finished\n")
        self.assertFalse(t.bundle().exists())

    def test_a_passing_run_lists_and_its_warning_stays_private(self) -> None:
        t = self.tree()
        with mock.patch.object(M.subprocess, "run", Recorder(client_line({"C1": "pass", "C3": "pass",
                                                                          "C5": "not_applicable"}))):
            rc, out, err = t.run()
        self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
        doc = json.loads((t.bundle() / "run.json").read_text())
        self.assertEqual(doc["results"], [{"check": "C1", "pass": True, "status": "pass"},
                                          {"check": "C3", "pass": True, "status": "pass"},
                                          {"check": "C5", "pass": False, "reason": AL.R_RETURNS,
                                           "status": "not_applicable"}])
        self.assertNotIn(b"demo warning", b"".join(p.read_bytes() for p in t.bundle().iterdir()))
        self.assertIn("demo warning", (t.private() / "client-warnings.txt").read_text())
        rc, out = self.row_from(t, doc)
        self.assertEqual(rc, 0, out)


# ------------------------------------------------------------------------------------------------------- AC09
@contextlib.contextmanager
def job_output() -> Any:
    """What reaches the job's own stdout and stderr (a CI job's public log) at the descriptor level, so a child process
    that inherits them is caught too; redirect_stdout sees only this process's own writes. Read box[0] afterwards."""
    sys.stdout.flush()
    sys.stderr.flush()
    box: list[bytes] = []
    with tempfile.TemporaryFile() as f:
        saved = (os.dup(1), os.dup(2))
        try:
            os.dup2(f.fileno(), 1)
            os.dup2(f.fileno(), 2)
            yield box
        finally:
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(saved[0])
            os.close(saved[1])
            f.seek(0)
            box.append(f.read())


def files_outside(t: Tree) -> list[Path]:
    private = t.private()
    return [p for p in t.dir.rglob("*") if p.is_file() and private not in p.parents]


class NoLeak(unittest.TestCase):
    def setUp(self) -> None:
        self.trees: list[Tree] = []
        self.tags: list[str] = []

    def tearDown(self) -> None:
        for tag in self.tags:
            subprocess.run(["docker", "image", "rm", "-f", tag], capture_output=True, timeout=120)
        for t in self.trees:
            t.close()

    def test_a_planted_clients_marker_and_the_key_stay_private(self) -> None:
        need_docker(self)
        # the search finds a key and the marker where they are
        self.assertIsNotNone(EVM_KEY.search(b"x 0x" + b"ab" * 32 + b" y"))
        for passing in (True, False):
            with self.subTest(passing=passing):
                marker = f"demo-marker-{uuid.uuid4().hex}"
                # The planted client writes the marker and its key to stderr, and to every ancestor's stderr through
                # /proc (past the harness, which drops its own stderr), and, when it is not to pass, to stdout; to pass,
                # it answers as the control does.
                leak = ("const {spawnSync} = require('child_process');\nconst fs = require('fs');\n"
                        f"const m = '{marker}' + ' ' + (process.env.X402_CLIENT_KEY || 'no-key');\n"
                        "process.stderr.write(m + '\\n');\n"
                        "for (let pid = process.ppid; pid > 0;) {\n"
                        "  try { fs.appendFileSync(`/proc/${pid}/fd/2`, m + '\\n'); } catch (e) {}\n"
                        "  try { pid = Number(fs.readFileSync(`/proc/${pid}/stat`, 'utf8').split(') ')[1].split(' ')[1]); }"
                        " catch (e) { break; }\n}\n"
                        f"if (!{str(passing).lower()}) {{ process.stdout.write(m + '\\n'); process.exit(0); }}\n"
                        f"const r = spawnSync('/usr/local/bin/node', ['{CLIENTS}', 'c1-stock', process.argv.at(-1)],"
                        " {stdio: 'inherit'});\nprocess.exit(r.status === null ? 1 : r.status);\n")
                t = Tree(client={"run": ["node", f"/app/node_modules/{NAME}/leak.js"]}, files={"leak.js": leak})
                self.trees.append(t)
                calls: list[list[str]] = []
                real = subprocess.run

                def record(cmd: Any, *a: Any, _calls: list[list[str]] = calls, _real: Any = real,
                           **k: Any) -> subprocess.CompletedProcess:
                    _calls.append([str(x) for x in cmd])
                    return _real(cmd, *a, **k)

                with job_output() as job, mock.patch.object(M.subprocess, "run", record):
                    rc, out, err = t.run()
                self.tags += [c[4] for c in calls if c[:2] == ["docker", "build"]]
                self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
                # nothing a child process printed reached the job's own output (not quoted: it may hold the marker)
                self.assertEqual(len(job[0]), 0, "a child process wrote to the job's own stdout or stderr")
                self.assertEqual(t.passed(), f"passed={'true' if passing else 'false'}\n")
                self.assertEqual(t.bundle().exists(), passing)
                # the escape past the harness worked: the marker reached the container's stderr, and so the private log
                self.assertIn(marker.encode(), (t.private() / "docker.log").read_bytes())
                for p in files_outside(t):
                    if p.name == "leak.js":  # the fixture itself holds the marker's text
                        continue
                    data = p.read_bytes()
                    self.assertNotIn(marker.encode(), data, p)
                    self.assertIsNone(EVM_KEY.search(data), p)


if __name__ == "__main__":
    unittest.main()
