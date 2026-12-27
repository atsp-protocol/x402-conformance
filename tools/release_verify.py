#!/usr/bin/env python3
"""A release is complete only when what the registries serve is what the tag holds (XC-325).

    python3 tools/release_verify.py v2.2.0 --sums RELEASE-SUMS-v2.2.0.json

Run it after the cut has published, from a clone that has the tag. The manifest is the signed list of hashes that the release
carries; check its signature first. For the version of the tag it asks each registry what it serves NOW, and fails on:

  pypi    a file missing, one too many, or bytes whose SHA-256 is not the manifest's; `x402conf --version` of the package,
          installed from PyPI into a new environment, that says another version; a demo that does not pass
  npm     the same for both packages, installed into empty folders; and the MCP package, asked by its own protocol, serves a
          catalogue with other checks than docs/check-ids.json of the tag
  image   the registry's digest for the version's tag that is not the manifest's (nothing is pulled and no container starts)

It publishes nothing and sends nothing but GET and HEAD. Exit 0: complete. 1: something differs, each named in a line. 2: it
could not be run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY, SVM, MCP = "x402-conformance", "x402-conformance-svm", "x402-conformance-mcp"
ANSWER_S = 60   # how long the MCP package may take to say its catalogue
MOST = 200 * 1024 * 1024
Json = dict[str, Any]


class NotRun(Exception):
    """The run could not be made: that is no verdict about the release."""


def get(url: str, headers: dict[str, str] | None = None, method: str = "GET") -> tuple[bytes, dict[str, str]]:
    asked = urllib.request.Request(url, method=method,
                                   headers={"user-agent": "x402-conformance-release-verify", **(headers or {})})
    for left in (2, 1, 0):
        try:
            with urllib.request.urlopen(asked, timeout=60) as r:
                return r.read(MOST), {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            with e:
                if e.code == 404:
                    raise LookupError(f"{url} answered 404") from None
                if not left:
                    raise NotRun(f"{url} answered {e.code}") from None
        except OSError as e:
            if not left:
                raise NotRun(f"{url} gave no answer: {type(e).__name__}") from None
        time.sleep(2)
    raise AssertionError("not reached")


def clean() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "NODE_PATH", "NODE_OPTIONS")}


def run(argv: list[str], cwd: str, env: dict[str, str] | None = None, timeout: int = 600) -> tuple[int, str]:
    try:
        # what is started is the installed package: a PYTHONPATH of the caller's would put another tree before it
        p = subprocess.run(argv, cwd=cwd, env={**clean(), **(env or {})}, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise NotRun(f"{argv[0]} is not there") from None
    except subprocess.TimeoutExpired:
        return 124, "it did not end in time"
    return p.returncode, (p.stdout + p.stderr).strip()


def catalogue_of(command: list[str], cwd: str) -> set[str]:
    """The ids of the checks that the MCP server serves, read as a client reads them: over stdio."""
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                 "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "verify", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "x402://agent/catalog"}}]
    p = subprocess.Popen(command, cwd=cwd, env=clean(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL,
                         text=True)
    assert p.stdin and p.stdout
    late = threading.Timer(ANSWER_S, p.kill)   # a server that never answers would hold the run for good
    late.start()
    try:
        p.stdin.write("".join(json.dumps(x) + "\n" for x in lines))
        p.stdin.flush()
        for line in p.stdout:
            said = json.loads(line)
            if said.get("id") == 2:
                served = json.loads(said["result"]["contents"][0]["text"])
                return {c["id"] for c in served["checks"]}
        return set()
    except (ValueError, KeyError, IndexError, TypeError, OSError):
        return set()
    finally:
        late.cancel()
        p.kill()
        p.wait()
        p.stdin.close()
        p.stdout.close()


class Release:
    def __init__(self, tag: str, sums: Json, ids: set[str], pypi: str, npm: str, image: str) -> None:
        self.version, self.sums, self.ids = tag.removeprefix("v"), sums, ids
        self.pypi, self.npm, self.image = pypi.rstrip("/"), npm.rstrip("/"), image.rstrip("/")
        self.wrong: list[str] = []

    def said(self, ok: bool, what: str) -> bool:
        print(f"{'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.wrong.append(what)
        return ok

    def listed(self, where: str) -> dict[str, str]:
        return {f["name"]: f["sha256"] for f in self.sums["files"] if f["where"] == where}

    def same_bytes(self, name: str, url: str, want: str | None) -> bool:
        have = hashlib.sha256(get(url)[0]).hexdigest()
        return self.said(have == want, f"{name}: the bytes that are served are the manifest's" if have == want
                         else f"{name}: its SHA-256 is {have[:16]}..., the manifest says {(want or 'nothing of it')[:16]}")

    def python(self, folder: str) -> None:
        want = self.listed("pypi")
        try:
            served = {u["filename"]: u["url"] for u in json.loads(get(f"{self.pypi}/pypi/{PY}/{self.version}/json")[0])["urls"]}
        except LookupError as e:
            self.said(False, f"PyPI does not serve {PY} {self.version}: {e}")
            return
        self.said(set(served) == set(want), "PyPI serves the manifest's files and no other" if set(served) == set(want)
                  else f"PyPI serves {sorted(served)}, the manifest lists {sorted(want)}")
        if not all([self.same_bytes(n, u, want.get(n)) for n, u in served.items()]):
            return   # nothing that differs from the manifest is installed or started
        rc, out = run([sys.executable, "-m", "venv", folder], ROOT)
        if rc:
            raise NotRun(f"no new environment: {out[-300:]}")
        py = os.path.join(folder, "bin", "python")
        rc, out = run([py, "-m", "pip", "install", "-q", "--no-cache-dir", "--disable-pip-version-check", "--index-url",
                       f"{self.pypi}/simple/", f"{PY}=={self.version}"], folder)
        if self.said(rc == 0, f"pip installs {PY}=={self.version}" + ("" if rc == 0 else f": {out[-300:]}")):
            self.command([os.path.join(folder, "bin", "x402conf")], "x402conf", folder)

    def command(self, argv: list[str], name: str, folder: str, demo: bool = True) -> None:
        rc, out = run([*argv, "--version"], folder)
        version = (re.findall(r"\d+\.\d+\.\d+\S*", out) or [""])[-1]
        self.said(rc == 0 and version == self.version,
                  f"{name} --version says {version or out[-80:]!r}, the tag {self.version}")
        if demo:
            rc, out = run([*argv, "demo"], folder)
            self.said(rc == 0, f"{name} demo ends with {rc}" + ("" if rc == 0 else f": {out[-300:]}"))

    def node(self, package: str, folder: str) -> None:
        name, want = f"{package}-{self.version}.tgz", self.listed("npm")
        try:
            served = json.loads(get(f"{self.npm}/{package}/{self.version}")[0])
        except LookupError as e:
            self.said(False, f"npm does not serve {package} {self.version}: {e}")
            return
        self.said(served.get("version") == self.version, f"npm says {package} {served.get('version')}, the tag {self.version}")
        if not self.same_bytes(name, served["dist"]["tarball"], want.get(name)):
            return
        rc, out = run(["npm", "install", "--no-audit", "--no-fund", "--prefix", folder,
                       "--cache", os.path.join(folder, ".cache"), "--registry", self.npm, f"{package}@{self.version}"], folder)
        if not self.said(rc == 0, f"npm installs {package}@{self.version}" + ("" if rc == 0 else f": {out[-300:]}")):
            return
        command = os.path.join(folder, "node_modules", ".bin", "x402conf-svm" if package == SVM else package)
        self.command([command], os.path.basename(command), folder, demo=package == SVM)
        if package == MCP:
            ids = catalogue_of([command], folder)
            less, more = sorted(self.ids - ids), sorted(ids - self.ids)
            self.said(ids == self.ids,
                      f"the catalogue that {MCP} serves has the tag's {len(self.ids)} checks" if ids == self.ids
                      else f"the catalogue that {MCP} serves lacks {less[:8]} and has {more[:8]} beside the tag's checks")

    def digest(self) -> None:
        if not self.sums.get("images"):
            self.said(False, "the manifest lists no image")
        for i in self.sums.get("images") or []:
            host, _, path = i["ref"].partition("/")
            at = self.image or f"https://{host}"
            token = json.loads(get(f"{at}/token?scope=repository:{path}:pull&service={host}")[0]).get("token", "")
            kinds = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"
            try:
                have = get(f"{at}/v2/{path}/manifests/{self.version}", {"authorization": f"Bearer {token}", "accept": kinds},
                           "HEAD")[1].get("docker-content-digest", "no digest")
            except LookupError as e:
                have = str(e)
            self.said(have == i["digest"], f"{i['ref']}:{self.version} is {have[:23]}, the manifest says {i['digest'][:23]}")

    def verify(self) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="x402-release-") as d:
            for name, step in ((PY, self.python), *((p, lambda f, p=p: self.node(p, f)) for p in (SVM, MCP))):
                folder = os.path.join(d, name)
                os.mkdir(folder)
                step(folder)
        self.digest()
        return self.wrong


def ids_of(tag: str) -> set[str]:
    p = subprocess.run(["git", "-C", ROOT, "show", f"{tag}:docs/check-ids.json"], capture_output=True, text=True)
    if p.returncode:
        raise NotRun(f"this clone has no {tag}: git fetch --tags, or name the file with --ids")
    return ids_in(p.stdout)


def ids_in(text: str) -> set[str]:
    return {i["id"] for i in json.loads(text)["ids"]}


def main(argv: list[str], verify: Callable[[Release], list[str]] = Release.verify) -> int:
    ap = argparse.ArgumentParser(prog="release_verify", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("tag", help="the release's tag, as v2.2.0")
    ap.add_argument("--sums", required=True, metavar="FILE", help="RELEASE-SUMS-<tag>.json of the release")
    ap.add_argument("--ids", metavar="FILE", help="docs/check-ids.json of the tag; read from the clone's tag without it")
    ap.add_argument("--pypi", default="https://pypi.org")
    ap.add_argument("--npm", default="https://registry.npmjs.org")
    ap.add_argument("--image", default="", help="the image registry's address; the manifest's host without it")
    a = ap.parse_args(argv)
    try:
        with open(a.sums, encoding="utf-8") as f:
            sums = json.load(f)
        if sums.get("release") != a.tag or not re.fullmatch(r"v\d+\.\d+\.\d+", a.tag):
            raise NotRun(f"the manifest is of {sums.get('release')}, not of {a.tag}")
        if a.ids:
            with open(a.ids, encoding="utf-8") as f:
                ids = ids_in(f.read())
        else:
            ids = ids_of(a.tag)
        wrong = verify(Release(a.tag, sums, ids, a.pypi, a.npm, a.image))
    except (NotRun, OSError, ValueError, LookupError) as e:
        print(f"release_verify: NOT RUN, so nothing is said about {a.tag}: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"release_verify: the manifest's own signature was not looked at here: {a.sums}")
    print(f"release_verify: {a.tag} is " + ("complete" if not wrong else f"NOT complete: {len(wrong)} thing(s) differ"))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
