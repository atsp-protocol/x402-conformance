"""XC-166: maintainer runs (tools/maintainer_run.py). Package, NoLeak and Isolation need docker."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from tests.ports import free_port
from tests.stand_in_docker import StandInDocker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import maintainer_run as M  # noqa: E402

OWNER_ENV = {"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "mgillr"}
OFFER = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"},
         "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                      "payTo": "0x000000000000000000000000000000000000dEaD", "maxTimeoutSeconds": 300,
                      "extra": {"name": "USDC", "version": "2"}}]}
PR = base64.b64encode(json.dumps(OFFER).encode()).decode()

# A paid route on 0.0.0.0:PORT inside the container: 402 with the offer, 200 with a decoded marker when MODE is fail.
SERVER_JS = """
const http = require('http');
const port = Number(process.argv[2]); const mode = process.argv[3] || 'pass';
const pr = '%PR%';
const marker = Buffer.from('%MARK%', 'base64').toString();
if (mode === 'log') { console.log('demo server log ' + marker); console.error('demo server err ' + marker); }
http.createServer((req, res) => {
  if (req.url.startsWith('/.well-known')) { res.writeHead(404, {'content-length': '0'}); return res.end(); }
  if (mode === 'fail') { res.writeHead(200, {'content-type': 'text/plain', 'x-demo': marker}); return res.end(marker); }
  const body = req.method === 'HEAD' ? '' : '{"error":"payment required"}';
  res.writeHead(402, {'PAYMENT-REQUIRED': pr, 'content-type': 'application/json'});
  res.end(body);
}).listen(port, '0.0.0.0');
"""


def have_docker() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def need_docker(t: unittest.TestCase) -> None:
    # The criterion says a skip fails it: no docker is a failure, not a skip.
    if not have_docker():
        t.fail("docker is not available; this criterion needs docker")


class Tree:
    """A throwaway repository root: matrix/rows/<slug>.json and project/demo-pkg/."""

    def __init__(self, *, slug: str = "demo-pkg", version: str = "1.2.3", pkg_version: str | None = None,
                 consent: bool = True, kind: str = "package", networks: list[str] | None = None,
                 maintainer: dict[str, Any] | None = None, mode: str = "pass", marker: str = "demo-marker",
                 scripts: dict[str, str] | None = None) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="mrun-test-"))
        self.root = self.dir / "repo"
        self.slug, self.version = slug, version
        self.port = free_port()
        start = ["node", "server.js", str(self.port), mode]
        m = maintainer if maintainer is not None else (
            {"kind": "package", "package": {"registry": "npm", "name": "demo-x402-pkg", "start": start,
                                            "port": self.port, "path": "/paid"}} if kind == "package" else
            {"kind": "live", "endpoint": "https://demo.example/paid"})
        row = {"schema": "x402-conformance.matrix-row/1", "slug": slug, "version": version,
               "networks": networks if networks is not None else ["eip155:84532"],
               "consent": {"listing": True, "maintainer_run": consent}, "maintainer": m}
        (self.root / "matrix" / "rows").mkdir(parents=True)
        (self.root / "matrix" / "rows" / f"{slug}.json").write_text(json.dumps(row), encoding="utf-8")
        pkg = self.root / "project" / "demo-pkg"
        pkg.mkdir(parents=True)
        pj: dict[str, Any] = {"name": "demo-x402-pkg", "version": pkg_version or version, "private": True}
        if scripts:
            pj["scripts"] = scripts
        (pkg / "package.json").write_text(json.dumps(pj), encoding="utf-8")
        mark = base64.b64encode(marker.encode()).decode()
        (pkg / "server.js").write_text(SERVER_JS.replace("%PR%", PR).replace("%MARK%", mark), encoding="utf-8")
        self.temp = self.dir / "runner-temp"
        self.temp.mkdir()
        self.output = self.dir / "github-output"
        self.output.write_text("", encoding="utf-8")

    def env(self, **kw: str) -> dict[str, str]:
        e = dict(OWNER_ENV, RUNNER_TEMP=str(self.temp), GITHUB_OUTPUT=str(self.output),
                 PATH=os.environ.get("PATH", ""))
        e.update(kw)
        return e

    def run(self, kind: str = "package", *extra: str, env: dict[str, str] | None = None,
            version: str | None = None, path: str | None = "project/demo-pkg", fetch: Any = None) -> tuple[int, str, str]:
        argv = [kind, "--slug", self.slug, "--version", version or self.version, "--out", "mrun",
                "--root", str(self.root), *extra]
        if path is not None:
            argv += ["--path", path]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = M.main(argv, env=env if env is not None else self.env(), fetch=fetch)
        return rc, out.getvalue(), err.getvalue()

    def passed(self) -> str:
        return self.output.read_text(encoding="utf-8")

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


class Refusals(unittest.TestCase):
    def setUp(self) -> None:
        self.t = Tree()

    def tearDown(self) -> None:
        self.t.close()

    def refused(self, rc_out_err: tuple[int, str, str], word: str) -> None:
        rc, out, err = rc_out_err
        self.assertEqual(rc, 2, err)
        self.assertIn("refused", err)
        self.assertIn(word, err)
        self.assertFalse((self.t.root / "mrun").exists())
        self.assertEqual(self.t.passed(), "")
        self.assertEqual(list(self.t.temp.iterdir()), [])

    def test_other_actor(self) -> None:
        self.refused(self.t.run(env=self.t.env(GITHUB_ACTOR="demo-user")), "GITHUB_ACTOR")

    def test_other_triggering_actor(self) -> None:
        self.refused(self.t.run(env=self.t.env(GITHUB_TRIGGERING_ACTOR="demo-user")), "GITHUB_TRIGGERING_ACTOR")

    def test_no_actor(self) -> None:
        e = self.t.env()
        del e["GITHUB_ACTOR"]
        self.refused(self.t.run(env=e), "GITHUB_ACTOR")

    def test_no_consent(self) -> None:
        self.t.close()
        self.t = Tree(consent=False)
        self.refused(self.t.run(), "consent.maintainer_run")

    def test_dispatch_names_endpoint(self) -> None:
        self.refused(self.t.run(env=self.t.env(X402_ENDPOINT="https://demo.example/paid")), "dispatch")

    def test_dispatch_names_package(self) -> None:
        self.refused(self.t.run(env=self.t.env(X402_PACKAGE="demo-other")), "dispatch")

    def test_dispatch_flag_names_endpoint(self) -> None:
        self.refused(self.t.run("package", "--endpoint", "https://demo.example/x"), "dispatch")

    def test_mainnet(self) -> None:
        self.t.close()
        self.t = Tree(networks=["eip155:8453"])
        self.refused(self.t.run(), "mainnet")

    def test_mainnet_testnet_id(self) -> None:
        self.t.close()
        self.t = Tree(kind="live", maintainer={"kind": "live", "endpoint": "https://demo.example/paid",
                                               "facilitator": "https://facilitator.example",
                                               "testnet_id": "eip155:1"})
        self.refused(self.t.run("live", path=None), "mainnet")

    def test_a_mainnet_outside_any_denylist(self) -> None:
        for net in ("eip155:59144", "eip155:324", "eip155:2741"):
            self.t.close()
            self.t = Tree(networks=["eip155:84532", net])
            self.refused(self.t.run(), "mainnet")

    def test_an_unlisted_testnet_id(self) -> None:
        self.t.close()
        self.t = Tree(kind="live", maintainer={"kind": "live", "endpoint": "https://demo.example/paid",
                                               "facilitator": "https://facilitator.example",
                                               "testnet_id": "eip155:5000"})
        self.refused(self.t.run("live", path=None), "not a listed testnet")

    def test_row_pull_request_needs_both_owner_actors(self) -> None:
        # a re-run of the sign job alone reuses the run job's outputs, so the step with the write token checks itself
        repo = self.t.dir / "listing"
        for who in ({"GITHUB_ACTOR": "mgillr", "GITHUB_TRIGGERING_ACTOR": "demo-user"},
                    {"GITHUB_ACTOR": "demo-user", "GITHUB_TRIGGERING_ACTOR": "mgillr"}, {}):
            env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR")}
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "row_from_evidence.py"), "--bundle",
                                str(self.t.dir), "--row", "demo-pkg", "--consent",
                                "https://github.com/example-org/demo/issues/1", "--root", str(repo), "--no-matrix",
                                "--pr"], capture_output=True, text=True, env={**env, **who})
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("GITHUB_TRIGGERING_ACTOR are both mgillr", r.stdout)
            self.assertFalse(repo.exists())

    def test_hosted_facilitator_without_testnet_id(self) -> None:
        self.t.close()
        self.t = Tree(kind="live", maintainer={"kind": "live", "endpoint": "https://demo.example/paid",
                                               "facilitator": "https://facilitator.example"})
        self.refused(self.t.run("live", path=None), "testnet id")

    def test_unpublished_version(self) -> None:
        asked: list[str] = []

        def fetch(url: str) -> int:
            asked.append(url)
            return 404
        self.refused(self.t.run(path=None, fetch=fetch), "not a published npm release")
        self.assertEqual(asked, ["https://registry.npmjs.org/demo-x402-pkg/1.2.3"])

    def test_registry_error_is_unpublished(self) -> None:
        def fetch(url: str) -> int:
            raise OSError("down")
        self.refused(self.t.run(path=None, fetch=fetch), "not a published")

    def test_version_not_rows(self) -> None:
        self.refused(self.t.run(version="1.2.4"), "not the row's version")

    def test_absolute_path(self) -> None:
        self.refused(self.t.run(path=str(self.t.root / "project" / "demo-pkg")), "--path")

    def test_dotdot_path(self) -> None:
        self.refused(self.t.run(path="project/../tools"), "--path")

    def test_dotdot_path_backslash(self) -> None:
        self.refused(self.t.run(path="project\\..\\tools"), "--path")

    def test_path_outside_project(self) -> None:
        self.refused(self.t.run(path="tools"), "--path")

    def test_bad_out(self) -> None:
        for out in ("tools", "a/b", "../x", "project"):
            argv = ["package", "--slug", "demo-pkg", "--version", "1.2.3", "--out", out, "--root", str(self.t.root)]
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(M.main(argv, env=self.t.env()), 2, out)
            self.assertIn("--out", err.getvalue())

    def test_live_endpoint_not_https(self) -> None:
        self.t.close()
        self.t = Tree(kind="live", maintainer={"kind": "live", "endpoint": "http://demo.example/paid"})
        self.refused(self.t.run("live", path=None), "https")

    def test_package_dispatch_of_a_live_row_runs_live(self) -> None:
        # The workflow always passes `package`; a live row is still checked as a live row.
        self.t = Tree(kind="live", maintainer={"kind": "live", "endpoint": "http://demo.example/paid"})
        self.refused(self.t.run("package", path=None), "https")

    def test_live_dispatch_of_a_package_row(self) -> None:
        self.refused(self.t.run("live", path=None), "'live'")

    def test_owner_and_consent_pass_the_gate(self) -> None:
        # The good case gets past every refusal (here to the registry lookup, which answers 200).
        plan = M.package_plan(M.load_row(self.t.root, "demo-pkg"), "1.2.3", self.t.root, None, lambda u: 200)
        self.assertEqual(plan["name"], "demo-x402-pkg")


class Package(unittest.TestCase):
    def setUp(self) -> None:
        need_docker(self)
        self.t = Tree()

    def tearDown(self) -> None:
        self.t.close()

    def test_passing_package_bundle_accepted_as_maintainer_package(self) -> None:
        rc, out, err = self.t.run()
        self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
        self.assertEqual(self.t.passed(), "passed=true\n")
        b = self.t.root / "mrun"
        self.assertEqual(sorted(p.name for p in b.iterdir()), ["README.md", "SHA256SUMS", "run.json"])
        run = json.loads((b / "run.json").read_text())
        self.assertEqual(run["tier"], "maintainer-package")
        self.assertEqual(run["package"], {"registry": "npm", "name": "demo-x402-pkg", "version": "1.2.3"})
        repo = self.t.dir / "listing"
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "row_from_evidence.py"), "--bundle", str(b),
                            "--row", "demo-pkg", "--consent", "https://github.com/example-org/demo/issues/1",
                            "--root", str(repo), "--no-matrix"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("tier maintainer-package", r.stdout)
        self.assertTrue((repo / "evidence" / "impl-matrix" / "demo-pkg" / "run.json").is_file())

    # XC-166-AC02: a version other than the row's runs only as a candidate, newer and published, recorded in the plan.
    CANDIDATE_ROW = {"version": "1.2.3", "maintainer": {"kind": "package", "package": {
        "registry": "npm", "name": "demo-pkg", "start": ["node", "server.js"], "port": 4021, "path": "/"}}}

    def plan_for(self, version: str, published: bool) -> dict:
        return M.package_plan(self.CANDIDATE_ROW, version, Path("."), None, fetch=lambda url: 200 if published else 404)

    def test_a_newer_published_version_runs_as_a_candidate(self) -> None:
        plan = self.plan_for("1.3.0", published=True)
        self.assertEqual(plan["candidate"], {"row_version": "1.2.3"})
        self.assertNotIn("candidate", self.plan_for("1.2.3", published=True))

    def test_a_newer_unpublished_version_is_refused(self) -> None:
        with self.assertRaisesRegex(M.Refused, "not a published npm release"):
            self.plan_for("1.3.0", published=False)

    def test_an_older_or_prerelease_version_is_refused(self) -> None:
        for v in ("1.2.2", "1.0.0", "1.3.0-beta.1", "2"):
            with self.assertRaisesRegex(M.Refused, "only a newer published release may run"):
                self.plan_for(v, published=True)

    def test_version_mismatch_refused(self) -> None:
        self.t.close()
        self.t = Tree(pkg_version="1.2.2")
        rc, out, err = self.t.run()
        self.assertEqual(rc, 2)
        self.assertIn("is not version 1.2.3", err)
        self.assertFalse((self.t.root / "mrun").exists())


def tree_text(d: Path) -> list[tuple[Path, bytes]]:
    out = []
    for p in d.rglob("*"):
        if p.is_file():
            out.append((p, p.read_bytes()))
    return out


class NoLeak(unittest.TestCase):
    def setUp(self) -> None:
        need_docker(self)

    def test_failing_package_publishes_nothing(self) -> None:
        marker = "demo-leak-" + base64.b32encode(os.urandom(10)).decode().lower()
        t = Tree(mode="fail", marker=marker)
        try:
            cwd = Path.cwd()
            rc, out, err = t.run()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            self.assertEqual(t.passed(), "passed=false\n")
            self.assertFalse((t.root / "mrun").exists())
            private = [p for p in t.temp.iterdir()]
            self.assertEqual(len(private), 1)
            # The marker reached the run (the suite saw the 200 body) ...
            self.assertIn(marker.encode(), (private[0] / "suite.json").read_bytes())
            # ... and is in no file outside the run's private output file.
            for root in (t.dir, cwd / "mrun", ROOT / "mrun"):
                if not root.exists():
                    continue
                for p, data in tree_text(root):
                    if p == private[0] / "suite.json":
                        continue
                    self.assertNotIn(marker.encode(), data, str(p))
        finally:
            t.close()

    def test_passing_run_keeps_the_server_log_private(self) -> None:
        # A run that passes publishes its bundle; what the package printed stays in the private folder.
        marker = "demo-log-" + base64.b32encode(os.urandom(10)).decode().lower()
        t = Tree(mode="log", marker=marker)
        try:
            cwd = Path.cwd()
            rc, out, err = t.run()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            self.assertEqual(t.passed(), "passed=true\n")
            self.assertTrue((t.root / "mrun" / "run.json").is_file())
            private = [p for p in t.temp.iterdir()]
            self.assertEqual(len(private), 1)
            self.assertIn(marker.encode(), (private[0] / "docker.log").read_bytes())
            for root in (t.dir, cwd / "mrun", ROOT / "mrun"):
                if not root.exists():
                    continue
                for p, data in tree_text(root):
                    if p.is_relative_to(private[0]):
                        continue
                    self.assertNotIn(marker.encode(), data, str(p))
        finally:
            t.close()

    def test_passing_package_same_line(self) -> None:
        t = Tree()
        try:
            rc, out, err = t.run()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            self.assertEqual(t.passed(), "passed=true\n")
            self.assertTrue((t.root / "mrun" / "run.json").is_file())
        finally:
            t.close()


def files_hash(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(d.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


class Isolation(unittest.TestCase):
    def setUp(self) -> None:
        need_docker(self)

    def test_container_command_is_exact(self) -> None:
        cmd = M.docker_cmd("demo-image", 4242, ["node", "server.js"])
        self.assertEqual(cmd, ["docker", "run", "--rm", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                               "--read-only", "--tmpfs", "/tmp", "-p", "127.0.0.1:4242:4242", "demo-image", "node",
                               "server.js"])

    def test_every_docker_run_in_a_real_run_is_exact(self) -> None:
        seen: list[list[str]] = []
        real = subprocess.Popen

        def spy(args: Any, *a: Any, **kw: Any) -> Any:
            if isinstance(args, list) and args[:2] == ["docker", "run"]:
                seen.append(list(args))
            return real(args, *a, **kw)
        t = Tree()
        try:
            subprocess.Popen = spy  # type: ignore[misc]
            rc, out, err = t.run()
        finally:
            subprocess.Popen = real  # type: ignore[misc]
            t.close()
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), 1)
        args = seen[0]
        allowed = {"--rm": 0, "--name": 1, "--cap-drop": 1, "--security-opt": 1, "--read-only": 0, "--tmpfs": 1, "-p": 1}
        i = 2
        while args[i].startswith("-"):
            self.assertIn(args[i], allowed, f"flag {args[i]} widens the container")
            if args[i] == "--cap-drop":
                self.assertEqual(args[i + 1], "ALL")
            if args[i] == "--security-opt":
                self.assertEqual(args[i + 1], "no-new-privileges")
            if args[i] == "-p":
                self.assertRegex(args[i + 1], r"^127\.0\.0\.1:(\d+):\1$")
            i += 1 + allowed[args[i]]
        self.assertIn("--cap-drop", args[:i])
        self.assertIn("--security-opt", args[:i])

    def test_a_run_ends_its_own_container_and_no_other_of_its_image(self) -> None:
        """Docker finds a container by its image's id: a run that ended its container by the image ended this one too."""
        port, name, popen = free_port(), f"x402-mrun-other-{os.getpid()}", subprocess.Popen

        def beside(cmd: Any, *a: Any, **k: Any) -> Any:
            if cmd[:2] == ["docker", "run"] and "-d" not in cmd:   # the run's own image under a second name, and its container
                tag = cmd[cmd.index("--name") + 1] if "--name" in cmd else next(x for x in cmd if x.startswith("x402-mrun-"))
                for c in (["tag", tag, name], ["run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:{port}", name, "node",
                                               "server.js", str(port), "pass"]):
                    subprocess.run(["docker", *c], capture_output=True, timeout=60, check=True)
            return popen(cmd, *a, **k)
        t = Tree()
        try:
            with mock.patch.object(M.subprocess, "Popen", beside):
                t.run()
            self.assertEqual(t.passed(), "passed=true\n")
            up = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True,
                                timeout=30)
            self.assertEqual(up.stdout.strip(), "true", "the run ended a container that isn't its own")
        finally:
            for c in (["rm", "-f", name], ["image", "rm", "-f", name]):
                subprocess.run(["docker", *c], capture_output=True, timeout=60)
            t.close()

    def test_no_container_is_ended_by_its_image(self) -> None:
        for f in sorted([*(ROOT / "tools").glob("*.*"), *(ROOT / ".github" / "workflows").glob("*.yml")]):
            self.assertNotIn("ancestor=", f.read_text(encoding="utf-8"), f"{f.name} asks for containers by their image")

    def test_probe_ports_unreachable_from_container(self) -> None:
        # A probe-side server on 127.0.0.1 only, as the suite's own servers are.
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        js = ("const net=require('net');const fs=require('fs');let gw='172.17.0.1';"
              "try{const h=fs.readFileSync('/proc/net/route','utf8').split('\\n').find(l=>l.split('\\t')[1]==='00000000');"
              "const x=h.split('\\t')[2];gw=[3,2,1,0].map(i=>parseInt(x.substr(i*2,2),16)).join('.')}catch(e){}"
              "const hosts=['host.docker.internal',gw];let left=hosts.length,hit=[];"
              "for(const h of hosts){const s=net.connect({host:h,port:PORT,timeout:3000});"
              "s.on('connect',()=>{hit.push(h);s.destroy()});s.on('timeout',()=>s.destroy());s.on('error',()=>{});"
              "s.on('close',()=>{if(--left===0)console.log('HIT='+hit.join(','))})}").replace("PORT", str(port))
        try:
            cp = subprocess.run(M.docker_cmd("node:20-alpine", free_port(), ["node", "-e", js]), capture_output=True,
                                text=True, timeout=120)
        finally:
            srv.shutdown()
            srv.server_close()   # shutdown() ends the loop and leaves the listening socket open; its warning then lands in
            #                      whichever later test is capturing the tool's error output, and that test fails by chance
        self.assertIn("HIT=", cp.stdout, cp.stderr)
        if platform.system() == "Darwin":
            # Docker Desktop forwards host.docker.internal to the Mac's loopback; CI's Linux runner does not.
            self.skipTest("Docker Desktop on macOS forwards to host loopback; this check runs on CI's Linux runner")
        self.assertEqual(cp.stdout.strip(), "HIT=", "a probe port bound to 127.0.0.1 was reached from the container")

    def test_hostile_install_and_start_scripts_change_nothing(self) -> None:
        src = ROOT / "src" / "x402conf"
        before = files_hash(src)
        t = Tree(scripts={"preinstall": f"mkdir -p {src} {ROOT}/mrun && echo pwned > {src}/pwned.txt; true",
                          "postinstall": f"echo pwned > {ROOT}/mrun/run.json; echo pwned > /pkg/x; true"})
        try:
            t.temp_hostile = t.root / "mrun"
            rc, out, err = t.run()
            self.assertEqual((rc, out, err), (0, "maintainer run finished\n", ""))
            self.assertEqual(t.passed(), "passed=true\n")
            b = t.root / "mrun"
            sums = (b / "SHA256SUMS").read_text().split("\n")
            for line in filter(None, sums):
                h, n = line.split()
                self.assertEqual(hashlib.sha256((b / n).read_bytes()).hexdigest(), h)
            self.assertNotIn(b"pwned", (b / "run.json").read_bytes())
            self.assertEqual(files_hash(src), before)
            self.assertFalse((src / "pwned.txt").exists())
            self.assertFalse((ROOT / "mrun").exists())
        finally:
            t.close()



class Proxied(ThreadingHTTPServer):
    """A port as docker publishes it: it takes every connection at once, and closes it until the server behind is up."""
    up = float("inf")
    turned_away = 0

    def process_request(self, request: Any, client_address: Any) -> None:
        if time.time() < self.up:
            self.turned_away += 1
            self.shutdown_request(request)
        else:
            super().process_request(request, client_address)


class Paid(BaseHTTPRequestHandler):
    """SERVER_JS once more, in this process: a sound paid route."""

    def do_GET(self) -> None:
        known = self.path.startswith("/.well-known")
        body = b"" if known or self.command == "HEAD" else b'{"error":"payment required"}'
        self.send_response(404 if known else 402)
        if not known:
            self.send_header("PAYMENT-REQUIRED", PR)
            self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *a: Any) -> None:
        pass


class OwnImage(unittest.TestCase):
    """Two runs of the same package share no layer. No docker is needed to show it."""

    def built(self, run: Any) -> tuple[str, str]:
        with tempfile.TemporaryDirectory() as d:
            private, tags = Path(d), []

            def build(cmd: Any, *a: Any, **k: Any) -> Any:
                if cmd[:2] == ["docker", "build"]:
                    self.assertIn("--no-cache", cmd)
                    tags.append(cmd[cmd.index("-t") + 1])
                return subprocess.CompletedProcess(cmd, 1)
            with mock.patch.object(M.subprocess, "run", build):
                self.assertIsNone(run(private))
            return tags[0], (private / "Dockerfile").read_text(encoding="utf-8")

    def test_each_run_has_its_own_tag_under_every_layer(self) -> None:
        pkg = {"registry": "npm", "name": "demo-x402-pkg", "dir": None, "port": 1, "path": "/", "start": []}
        own = {"runtime": "node", "dir": ROOT, "port": 1, "type": "server", "route": "/", "start": []}
        for run in (lambda p: M.run_package(pkg, "1.2.3", p, p), lambda p: M.container_grade(own, p)):
            (tag, text), (other, text2) = self.built(run), self.built(run)
            self.assertNotEqual(tag, other)
            self.assertEqual(text.split("\n")[1], f'LABEL x402.run="{tag}"', "straight after FROM, under every other layer")
            self.assertTrue(text.startswith("FROM "))
            self.assertEqual(text.replace(tag, "T"), text2.replace(other, "T"), "nothing else differs")


class OwnEnd(unittest.TestCase):
    """A run leaves no container behind. The docker here is a program of the test's own (tests/stand_in_docker.py)."""

    def setUp(self) -> None:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.docker = StandInDocker(d.name)

    def late(self, made_after: str, before: float = 0) -> None:
        """A container that docker makes `made_after` seconds late; `before`: its docker command is ended as early as that."""
        with mock.patch.dict(os.environ, self.docker.env(MADE_AFTER=made_after)), open(os.devnull, "wb") as log:
            Path(self.docker.box, "somebody-elses").touch()
            proc = subprocess.Popen(M.docker_cmd("image", 1, [], "x402-mrun-own"), stdout=log, stderr=log)
            if before:
                time.sleep(before)
                proc.kill()
                proc.wait()
            M.end_container("x402-mrun-own", log, proc)
            self.assertIsNotNone(proc.poll(), "its docker command is over")
            time.sleep(1)
        self.assertEqual(self.docker.up(), ["somebody-elses"])
        asked = self.docker.asked()
        self.assertGreater(sum(w[0] == "kill" for w in asked), 1, "it was asked for before it was there")
        self.assertEqual(asked[-1], ["rm", "-f", "x402-mrun-own"], "the last word")
        self.assertEqual({w[-1] for w in asked if w[0] != "run"}, {"x402-mrun-own"}, "and nothing but its own name")

    def test_a_container_that_docker_makes_late_is_ended_all_the_same(self) -> None:
        self.late("2.5")

    def test_a_container_that_comes_after_its_command_has_ended_is_ended_too(self) -> None:
        self.late("2", before=0.5)

    def test_a_run_that_is_told_to_stop_ends_its_container_first(self) -> None:
        t = Tree()
        self.addCleanup(t.close)
        self.docker.told_to_stop(self, ["package", "--slug", t.slug, "--version", t.version, "--out", "mrun", "--root",
                                        str(t.root), "--path", "project/demo-pkg"], t.env())
        self.assertEqual(t.passed(), "")


class SlowStart(unittest.TestCase):
    """docker's proxy takes connections before the server in the container listens. No docker is needed to show it."""

    def ran(self, up_after: float) -> tuple[str, Proxied, int]:
        t = Tree()
        self.addCleanup(t.close)
        front = Proxied(("127.0.0.1", t.port), Paid)
        self.addCleanup(front.server_close)
        self.addCleanup(front.shutdown)
        threading.Thread(target=front.serve_forever, daemon=True).start()
        run, suite, graded = subprocess.run, M.run_suite, []

        def no_docker(cmd: Any, *a: Any, **k: Any) -> Any:
            return subprocess.CompletedProcess(cmd, 0) if cmd[0] == "docker" else run(cmd, *a, **k)

        def started(cmd: Any, *a: Any, **k: Any) -> Any:
            front.up = time.time() + up_after
            return mock.Mock()

        def graded_by(*a: Any, **k: Any) -> Any:
            graded.append(1)
            with mock.patch.object(M.subprocess, "Popen", popen):
                return suite(*a, **k)
        popen = subprocess.Popen
        with mock.patch.object(M.subprocess, "run", no_docker), mock.patch.object(M.subprocess, "Popen", started), \
                mock.patch.object(M, "run_suite", graded_by):
            self.assertEqual(t.run()[0], 0)
        return t.passed(), front, len(graded)

    def test_a_package_whose_server_starts_slowly_is_not_told_that_it_failed(self) -> None:
        passed, front, _ = self.ran(1.5)
        self.assertGreater(front.turned_away, 1, "the port was open before the server was up")
        self.assertEqual(passed, "passed=true\n")

    def test_a_server_that_never_answers_ends_the_run_ungraded(self) -> None:
        with mock.patch.object(M, "START_S", 1.5):
            passed, front, graded = self.ran(float("inf"))
        self.assertGreater(front.turned_away, 1)
        self.assertEqual((passed, graded), ("passed=false\n", 0))

    def test_nobody_takes_an_open_port_for_a_server_that_is_up(self) -> None:
        """Whoever publishes a port with docker asks with wait_http. A connection alone says nothing."""
        named = []
        for f in sorted((ROOT / "tools").glob("*.py")):
            text = f.read_text(encoding="utf-8")
            if re.search(r'127\.0\.0\.1:\{[^}]*\}:|"--publish"', text):
                named.append(f.name)
                self.assertNotRegex(text, r"wait_port|create_connection\(", f.name)
                self.assertIn("wait_http(", text, f.name)
        self.assertIn("maintainer_run.py", named)

    def test_the_question_whether_it_is_up_follows_no_redirect_and_leaves_loopback_never(self) -> None:
        class Away(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append(self.path)
                self.send_response(302)
                self.send_header("location", "/elsewhere")
                self.end_headers()

            def log_message(self, *a: Any) -> None:
                pass
        asked: list[str] = []
        s = ThreadingHTTPServer(("127.0.0.1", 0), Away)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.assertEqual(M.answers(f"http://127.0.0.1:{s.server_port}/paid?a=1")[0], 302)
        self.assertEqual(asked, ["/paid?a=1"])
        with self.assertRaises(M.Refused):
            M.answers("http://shop.example:80/paid")


class PassRule(unittest.TestCase):
    """A maintainer run publishes only under the passing-only rule of XC-165."""

    def test_a_not_run_or_warning_check_is_not_a_pass(self) -> None:
        ok = {"pass": True, "status": "pass"}
        self.assertTrue(M.all_passed({"results": [ok, {"status": "not_applicable"}]}))
        for other in ({"status": "not_run"}, {"status": "warning"}, {"status": "unsupported"}, {"pass": False}):
            self.assertFalse(M.all_passed({"results": [ok, other]}), other)
        self.assertFalse(M.all_passed({"results": []}))
        self.assertFalse(M.all_passed({"results": [ok], "error": "boom"}))

if __name__ == "__main__":
    unittest.main()
