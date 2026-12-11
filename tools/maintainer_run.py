#!/usr/bin/env python3
"""Maintainer runs of the suite, by arrangement with the project (XC-166).

    python3 tools/maintainer_run.py live    --slug S --version V --out DIR [--root R]
    python3 tools/maintainer_run.py package --slug S --version V --out DIR [--path project/DIR] [--root R]

Only the owner's account starts one (GITHUB_ACTOR and GITHUB_TRIGGERING_ACTOR must both be mgillr), only from
.github/workflows/maintainer-run.yml, and only for a row in matrix/rows/<slug>.json whose consent.maintainer_run is
true. What is run always comes from the row: the dispatch names a slug and a version, never an endpoint or a package.

live: the external checks against the row's own testnet endpoint (row.maintainer.endpoint): unpaid GETs only, paced as
tier 1, no signing; a hosted facilitator named in the row is never contacted, and needs the testnet id the project wrote
in the row (row.maintainer.testnet_id).

package: the project's published npm or PyPI release at the row's version (row.maintainer.package), or with --path a
package directory under project/ (CI fixtures), is installed into a container image and started with exactly
docker run --rm --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp -p 127.0.0.1:P:P IMAGE CMD.
The suite runs outside the container against http://127.0.0.1:P, so the package's install and start scripts cannot
reach the suite's install or the evidence directory.

Every run prints one line, 'maintainer run finished', and exits 0 whether it passed or not. The suite's output goes to a
private file under $RUNNER_TEMP. Only when every check it ran passed does it write DIR/run.json, README.md and
SHA256SUMS. It writes passed=true or passed=false to $GITHUB_OUTPUT. A refusal (exit 2) writes nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OWNER = "mgillr"
FINISHED = "maintainer run finished"
TIER_LIVE = "maintainer-live"
TIER_PACKAGE = "maintainer-package"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
VERSION = re.compile(r"^v?[0-9]+(\.[0-9]+){0,3}([-+][0-9A-Za-z.-]{1,40})?$")
SEGMENT = re.compile(r"^[A-Za-z0-9_-]+$")
TOKEN = re.compile(r"^[A-Za-z0-9_./:=@-]{1,120}$")
PKG_NAME = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
# An allowlist (a denylist misses chains): only these testnet ids may appear in a row a maintainer run reads.
TESTNETS = frozenset({
    "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",  # Solana devnet
    "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z",  # Solana testnet
    "eip155:84532",  # Base Sepolia
    "eip155:11155111",  # Ethereum Sepolia
    "eip155:80002",  # Polygon Amoy
    "eip155:421614",  # Arbitrum Sepolia
    "eip155:11155420",  # OP Sepolia
    "eip155:43113",  # Avalanche Fuji
    "eip155:1328",  # Sei testnet
    "eip155:10143",  # Monad testnet
    "eip155:1952",  # X Layer testnet
    "eip155:4801",  # World Chain Sepolia
    "eip155:59141",  # Linea Sepolia
    "eip155:300",  # zkSync Sepolia
    "eip155:97",  # BNB Smart Chain testnet
})
NOT_TESTNET = "the row names a network that is not a listed testnet (a mainnet id, or one this suite does not know)"
# A dispatch never says what to run: these inputs are refused outright.
DISPATCH_TARGETS = ("X402_ENDPOINT", "X402_PACKAGE", "X402_URL", "X402_IMAGE")
IMAGES = {"npm": "node:20-alpine", "pypi": "python:3.12-alpine"}
REGISTRY = {"npm": "https://registry.npmjs.org/{name}/{version}",
            "pypi": "https://pypi.org/pypi/{name}/{version}/json"}


class Refused(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------- checks
def check_actor(env: dict[str, str]) -> None:
    if env.get("GITHUB_ACTOR") != OWNER:
        raise Refused(f"only {OWNER} starts a maintainer run (GITHUB_ACTOR)")
    if env.get("GITHUB_TRIGGERING_ACTOR") != OWNER:
        raise Refused(f"only {OWNER} re-runs a maintainer run (GITHUB_TRIGGERING_ACTOR)")


def check_dispatch(env: dict[str, str]) -> None:
    named = [k for k in DISPATCH_TARGETS if env.get(k)]
    if named:
        raise Refused("the dispatch names an endpoint or package; it comes from the row only")


def check_rel_path(p: str) -> Path:
    if not p or os.path.isabs(p) or p.startswith("~") or any(s == ".." for s in re.split(r"[\\/]", p)):
        raise Refused("--path must be relative, under project/, with no '..' segment")
    parts = Path(p).parts
    if not parts or parts[0] != "project":
        raise Refused("--path must be relative, under project/, with no '..' segment")
    return Path(p)


def check_out(out: str, root: Path) -> Path:
    if not SEGMENT.fullmatch(out) or out in ("suite", "project", "tools"):
        raise Refused("--out must be one plain path segment, not suite, project or tools")
    return Path(out)


def load_row(root: Path, slug: str) -> dict[str, Any]:
    if not SLUG.fullmatch(slug):
        raise Refused("bad slug")
    p = root / "matrix" / "rows" / f"{slug}.json"
    if not p.is_file():
        raise Refused(f"no row matrix/rows/{slug}.json")
    try:
        row = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        raise Refused("the row is not JSON") from None
    if not isinstance(row, dict) or row.get("slug") != slug:
        raise Refused("the row does not match its slug")
    if (row.get("consent") or {}).get("maintainer_run") is not True:
        raise Refused("the row has no consent.maintainer_run: the project has not agreed to a maintainer run")
    nets = {str(n) for n in row.get("networks") or []}
    raw = row.get("maintainer")
    m: dict[str, Any] = raw if isinstance(raw, dict) else {}
    if m.get("testnet_id"):
        nets.add(str(m["testnet_id"]))
    if nets - TESTNETS:
        raise Refused(NOT_TESTNET)
    return row


def maintainer(row: dict[str, Any], kind: str) -> dict[str, Any]:
    m = row.get("maintainer")
    if not isinstance(m, dict) or m.get("kind") != kind:
        raise Refused(f"the row does not arrange a '{kind}' maintainer run")
    return m


def live_target(row: dict[str, Any]) -> tuple[str, str]:
    m = maintainer(row, "live")
    url = str(m.get("endpoint") or "")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or re.search(r"[\s\\]", url):
        raise Refused("the row's endpoint is not a plain https URL")
    fac = m.get("facilitator")
    tid = str(m.get("testnet_id") or "")
    if fac and not tid:
        raise Refused("the row names a hosted facilitator but no testnet id written by the project")
    if tid and tid not in TESTNETS:
        raise Refused(NOT_TESTNET)
    return url, tid


def published(registry: str, name: str, version: str,
              fetch: Callable[[str], int] | None = None) -> bool:
    url = REGISTRY[registry].format(name=urllib.parse.quote(name, safe="@/"), version=urllib.parse.quote(version))
    try:
        return (fetch or http_status)(url) == 200
    except (OSError, ValueError):
        return False


def http_status(url: str) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "x402-conformance-maintainer-run"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (fixed https registry URL)
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)


def local_version(path: Path) -> str:
    pj, pp = path / "package.json", path / "pyproject.toml"
    if pj.is_file():
        return str(json.loads(pj.read_text(encoding="utf-8")).get("version") or "")
    if pp.is_file():
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pp.read_text(encoding="utf-8"))
        return m.group(1) if m else ""
    return ""


def package_plan(row: dict[str, Any], version: str, root: Path, rel: Path | None,
                 fetch: Callable[[str], int] | None = None) -> dict[str, Any]:
    m = maintainer(row, "package")
    rawp = m.get("package")
    p: dict[str, Any] = rawp if isinstance(rawp, dict) else {}
    registry, name = str(p.get("registry") or ""), str(p.get("name") or "")
    start = p.get("start")
    port = p.get("port")
    if registry not in IMAGES or not PKG_NAME.fullmatch(name):
        raise Refused("the row's package needs registry npm or pypi and a package name")
    if not isinstance(start, list) or not start or not all(isinstance(t, str) and TOKEN.fullmatch(t) for t in start):
        raise Refused("the row's package.start must be a list of plain words")
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise Refused("the row's package.port must be 1024-65535")
    path = str(p.get("path") or "/")
    if not path.startswith("/") or not TOKEN.fullmatch(path):
        raise Refused("the row's package.path must be a plain URL path")
    if str(row.get("version") or "") != version:
        raise Refused(f"version {version} is not the row's version")
    if rel is not None:
        d = root / rel
        if not d.is_dir():
            raise Refused(f"{rel} is not a directory")
        if local_version(d) != version:
            raise Refused(f"the package under {rel} is not version {version}")
    elif not published(registry, name, version, fetch):
        raise Refused(f"{name} {version} is not a published {registry} release")
    return {"registry": registry, "name": name, "start": start, "port": port, "path": path, "dir": rel}


def docker_cmd(image: str, port: int, start: list[str]) -> list[str]:
    """The only container command a maintainer run uses: nothing widens the container."""
    return ["docker", "run", "--rm", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp", "-p", f"127.0.0.1:{port}:{port}", image, *start]


def dockerfile(plan: dict[str, Any], version: str) -> str:
    base = IMAGES[plan["registry"]]
    if plan["dir"] is not None:
        install = ("COPY . /pkg\nRUN cd /pkg && npm install --omit=dev --no-audit --no-fund"
                   if plan["registry"] == "npm" else "COPY . /pkg\nRUN pip install --no-cache-dir /pkg")
        return f"FROM {base}\n{install}\nWORKDIR /pkg\nUSER 65534\n"
    if plan["registry"] == "npm":
        return (f"FROM {base}\nWORKDIR /app\nRUN npm install --omit=dev --no-audit --no-fund "
                f"{plan['name']}@{version}\nENV PATH=/app/node_modules/.bin:$PATH\nUSER 65534\n")
    return f"FROM {base}\nRUN pip install --no-cache-dir {plan['name']}=={version}\nUSER 65534\n"


def wait_port(port: int, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def suite_cmd(target: str, live: bool) -> list[str]:
    cmd = [sys.executable, "-m", "x402conf", "resource", target, "--well-known", "--malformed-header"]
    return cmd if live else cmd + ["--unpaid-head", "--min-interval", "0"]


def all_passed(doc: Any) -> bool:
    """At least one check ran and every check that ran passed (not_applicable and not_run do not count)."""
    seen = 0
    results = doc.get("results") if isinstance(doc, dict) else None
    for r in results if isinstance(results, list) else []:
        inner = r.get("checks") if isinstance(r, dict) else None
        checks: list[Any] = inner if isinstance(inner, list) else [r]
        for c in checks:
            if not isinstance(c, dict):
                return False
            st = c.get("status")
            if st is None and "pass" in c:
                st = "pass" if c["pass"] is True else ("not_applicable" if c["pass"] is None else "fail")
            if st in ("not_applicable", "not_run", "skipped", "skip"):
                continue
            if st != "pass":
                return False
            seen += 1
    return seen > 0


# ------------------------------------------------------------------------------------------------------------ run
def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_bundle(out: Path, doc: dict[str, Any], row: dict[str, Any], tier: str, version: str) -> None:
    out.mkdir(parents=True, exist_ok=False)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    label = "Maintainer-verified (live)" if tier == TIER_LIVE else "Maintainer-verified (package)"
    (out / "README.md").write_text(
        f"# {row['slug']} {version}\n\n{label}: a run of x402-conformance by its maintainer, Optitransfer, by "
        f"arrangement with the project (consent.maintainer_run in matrix/rows/{row['slug']}.json).\n", encoding="utf-8")
    (out / "SHA256SUMS").write_text("".join(f"{sha(out / n)}  {n}\n" for n in ("README.md", "run.json")),
                                    encoding="utf-8")


def run_suite(cmd: list[str], private: Path) -> dict[str, Any] | None:
    res = private / "suite.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_", "X402_"))}
    env["PYTHONPATH"] = str(ROOT / "src")  # the suite is this repository's, never the row's
    with open(res, "wb") as f, open(private / "suite.err", "wb") as e:
        subprocess.run(cmd, stdout=f, stderr=e, cwd=str(private), env=env, timeout=900, check=False)
    try:
        doc = json.loads(res.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def run_package(plan: dict[str, Any], version: str, root: Path, private: Path) -> dict[str, Any] | None:
    tag = f"x402-mrun-{secrets.token_hex(6)}"
    log = open(private / "docker.log", "wb")
    ctx = root / plan["dir"] if plan["dir"] is not None else private / "ctx"
    ctx.mkdir(exist_ok=True)
    df = private / "Dockerfile"
    df.write_text(dockerfile(plan, version), encoding="utf-8")
    proc = None
    try:
        b = subprocess.run(["docker", "build", "-q", "-t", tag, "-f", str(df), str(ctx)], stdout=log, stderr=log,
                           timeout=900, check=False)
        if b.returncode != 0:
            return None
        port = plan["port"]
        proc = subprocess.Popen(docker_cmd(tag, port, plan["start"]), stdout=log, stderr=log)
        if not wait_port(port, 60):
            return None
        time.sleep(0.5)
        doc = run_suite(suite_cmd(f"http://127.0.0.1:{port}{plan['path']}", live=False), private)
        if doc is not None:
            doc.update({"tier": TIER_PACKAGE, "package": {"registry": plan["registry"], "name": plan["name"],
                                                          "version": version}})
        return doc
    finally:
        ids = subprocess.run(["docker", "ps", "-q", "--filter", f"ancestor={tag}"], capture_output=True, text=True,
                             check=False).stdout.split()
        if ids:
            subprocess.run(["docker", "kill", *ids], stdout=log, stderr=log, check=False)
        if proc is not None:
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
        subprocess.run(["docker", "image", "rm", "-f", tag], stdout=log, stderr=log, check=False)
        log.close()


def set_output(env: dict[str, str], passed: bool) -> None:
    p = env.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"passed={'true' if passed else 'false'}\n")


def main(argv: list[str] | None = None, env: dict[str, str] | None = None,
         fetch: Callable[[str], int] | None = None) -> int:
    env = dict(os.environ) if env is None else env
    ap = argparse.ArgumentParser(prog="maintainer_run.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("kind", choices=("live", "package"))
    ap.add_argument("--slug", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--path")
    ap.add_argument("--root", default=str(ROOT))
    args, extra = ap.parse_known_args(argv)
    try:
        if extra:
            raise Refused("the dispatch names an endpoint or package; it comes from the row only")
        check_actor(env)
        check_dispatch(env)
        root = Path(args.root).resolve()
        rel = check_rel_path(args.path) if args.path is not None else None
        out = root / check_out(args.out, root)
        if out.exists():
            raise Refused(f"--out {args.out} exists")
        if not VERSION.fullmatch(args.version):
            raise Refused("bad version")
        row = load_row(root, args.slug)
        # The row decides the kind. The workflow always passes `package`, so a live row is dispatched the same way;
        # `live` is the narrower ask and never starts a container for a package row.
        m = row.get("maintainer")
        kind = m.get("kind") if isinstance(m, dict) else None
        if args.kind == "live" and kind != "live":
            raise Refused("the row does not arrange a 'live' maintainer run")
        if kind == "live":
            if rel is not None:
                raise Refused("--path is for the package kind")
            target, _tid = live_target(row)
            plan: dict[str, Any] | None = None
        else:
            plan = package_plan(row, args.version, root, rel, fetch)
    except Refused as e:
        print(f"maintainer_run: refused: {e}", file=sys.stderr)
        return 2
    base = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
    private = Path(tempfile.mkdtemp(prefix="mrun-", dir=str(base)))
    passed = False
    try:
        if plan is None:
            doc = run_suite(suite_cmd(target, live=True), private)
            if doc is not None:
                doc["tier"] = TIER_LIVE
        else:
            doc = run_package(plan, args.version, root, private)
        passed = doc is not None and all_passed(doc)
        if passed and doc is not None:
            doc.update({"slug": args.slug, "version": args.version, "run_by": "maintainer"})
            write_bundle(out, doc, row, str(doc["tier"]), args.version)
    except Exception:  # noqa: BLE001 - a failure publishes nothing and says nothing
        passed = False
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)
    set_output(env, passed)
    print(FINISHED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
