#!/usr/bin/env python3
"""Maintainer runs of the suite, by arrangement with the project (XC-166).

    python3 tools/maintainer_run.py live    --slug S --version V --out DIR [--root R]
    python3 tools/maintainer_run.py package --slug S --version V --out DIR [--path project/DIR] [--root R]
    python3 tools/maintainer_run.py facilitator --slug S --version V --out DIR [--root R]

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

facilitator (XC-171): the row's own devnet or testnet facilitator (row.maintainer.facilitator, a plain https URL), only
when the row also carries consent.facilitator_operator (the facilitator's operator gave written permission) and a
testnet id from TESTNETS (row.maintainer.testnet_id). One GET /supported and at most seven unpaid /verify and /settle
fault bodies (F15, F16), at least 5 s apart, with no signature and no payment (src/x402conf/unpaid_facilitator.py). A
row of this kind is run as this kind whichever kind the dispatch names; --path is refused.

    python3 tools/maintainer_run.py package --row SLUG --base project --path DIR --type server|facilitator
                                            --runtime python|node --start CMD --port P [--route /PATH] --out DIR

The --row form is the self-run of .github/workflows/conformance.yml (XC-168), in the project's own CI: no row file,
no actor check. The server in project/DIR is built into an image from a recipe written here (COPY, an install only
when it ships pyproject.toml or package.json) and started with the same docker run as above. The suite grades it from
outside: a server with x402conf resource (P1-P7, P9, P10, R16a, R24), a facilitator with x402conf live (S0-S4). The
offer is read from the server's own 402 (one loopback GET of the route and of /.well-known/x402). DIR/run.json holds
the row as given by --row, the consent as given in X402_CONSENT (listing, data_license, testnet_only and badge, each
present only when named; nothing is filled in or taken from a row file), the type, the offer, one result per catalogue
check (the not-applicable reasons are tools/auto_listing.py's derived ones; a check the package run does not grade
is not_run, 'needs the self-hosted run') and the suite's repository, commit and version. It is written whether the
checks passed or not; tools/auto_listing.py decides eligibility. Exit 0 when the run completed, 1 when the server
could not be built or started, 2 on a refusal.

Every run prints one line, 'maintainer run finished', and exits 0 whether it passed or not. The suite's output goes to a
private file under $RUNNER_TEMP. Only when every check it ran passed does it write DIR/run.json, README.md and
SHA256SUMS. It writes passed=true or passed=false to $GITHUB_OUTPUT. A refusal (exit 2) writes nothing.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shlex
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
TIER_FACILITATOR = "maintainer-facilitator"
LABEL = {TIER_LIVE: "Maintainer-verified (live)", TIER_PACKAGE: "Maintainer-verified (package)",
         TIER_FACILITATOR: "Maintainer-verified (facilitator)"}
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
    "sui:testnet",  # Sui testnet, https://github.com/ChainAgnostic/namespaces/blob/main/sui/caip2.md
    "eip155:5042002",  # Arc testnet, https://docs.arc.io/arc/references/connect-to-arc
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


def facilitator_target(row: dict[str, Any]) -> tuple[str, str]:
    """The facilitator kind's target and testnet id, both from the row only."""
    if (row.get("consent") or {}).get("facilitator_operator") is not True:
        raise Refused("the row has no consent.facilitator_operator: the facilitator's operator has not given written "
                      "permission")
    m = maintainer(row, "facilitator")
    url = str(m.get("facilitator") or "")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query \
            or parts.fragment or re.search(r"[\s\\]", url):
        raise Refused("the row's facilitator is not a plain https URL")
    tid = str(m.get("testnet_id") or "")
    if not tid:
        raise Refused("the row names no testnet id for its facilitator")
    if tid not in TESTNETS:
        raise Refused(NOT_TESTNET)
    return url, tid


def run_facilitator(target: str, tid: str, private: Path, transport: Callable[..., Any] | None,
                    clock: Callable[[], float] | None, sleep: Callable[[float], None] | None) -> dict[str, Any]:
    """The facilitator kind's run, in this process. Its full document (answers included) goes only to a private file."""
    src = str(ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from x402conf import __version__
    from x402conf import unpaid_facilitator as U

    kw: dict[str, Any] = {k: v for k, v in (("transport", transport), ("clock", clock), ("sleep", sleep)) if v}
    doc = U.run(target, tid, TESTNETS, **kw)
    doc.update({"tier": TIER_FACILITATOR, "tool": f"x402-conformance {__version__}",
                "versions": {"x402-conformance": __version__},
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    (private / "facilitator.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return doc


def facilitator_passed(doc: dict[str, Any]) -> bool:
    """Passing only, and narrower than all_passed: S0-S4 and F15 passed, F16 passed or was not run for one of the two
    reasons the suite accepts, and nothing else was left out."""
    from row_from_evidence import facilitator_not_run_ok

    if not all_passed(doc) or not facilitator_not_run_ok(doc):  # all_passed puts this folder on sys.path
        return False
    nr = doc.get("not_run") or {}
    ids = {str(c.get("check", "")).split(" ")[0] for r in doc.get("results") or [] if isinstance(r, dict)
           for c in r.get("checks") or [] if isinstance(c, dict)}
    need = {"S0", "S1", "S2", "S3", "S4", "F15"} | ({"F16"} if "F16" not in nr else set())
    return need <= ids


def suite_cmd(target: str, live: bool) -> list[str]:
    cmd = [sys.executable, "-m", "x402conf", "resource", target, "--well-known", "--malformed-header"]
    return cmd if live else cmd + ["--unpaid-head", "--min-interval", "0"]


def all_passed(doc: Any) -> bool:
    """The passing-only rule of tools/row_from_evidence.py (XC-165): at least one check passed and every check is a
    pass or not applicable. A fail, a warning, unsupported, not_run or anything unknown is not a pass."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from row_from_evidence import outcomes

    got = outcomes(doc)
    return "pass" in got and "other" not in got


# ------------------------------------------------------------------------------------------------------------ run
def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_bundle(out: Path, doc: dict[str, Any], row: dict[str, Any], tier: str, version: str) -> None:
    out.mkdir(parents=True, exist_ok=False)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    label = LABEL[tier]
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


# ------------------------------------------------------------------------------------------- self-run (XC-168)
CONSENT_KEYS = ("listing", "data_license", "testnet_only", "badge")
RUNTIMES = {"python": IMAGES["pypi"], "node": IMAGES["npm"]}
KINDS = ("server", "facilitator")
RUN_SCHEMA = "x402-conformance.suite-run.run/1"


def consent_from(value: str | None) -> dict[str, bool]:
    """Exactly the consents the caller named in X402_CONSENT; unknown words add nothing, nothing is defaulted."""
    words = {w.strip() for w in (value or "").split(",")}
    return {k: True for k in CONSENT_KEYS if k in words}


def self_dockerfile(runtime: str, d: Path) -> str:
    install = ""
    if runtime == "python" and (d / "pyproject.toml").is_file():
        install = "RUN pip install --no-cache-dir /pkg\n"
    elif runtime == "node" and (d / "package.json").is_file():
        install = "RUN cd /pkg && npm install --omit=dev --no-audit --no-fund\n"
    return f"FROM {RUNTIMES[runtime]}\nCOPY . /pkg\n{install}WORKDIR /pkg\nUSER 65534\n"


def loopback_get(url: str, timeout: float = 10) -> tuple[int, dict[str, str], bytes]:
    if urllib.parse.urlsplit(url).hostname != "127.0.0.1":
        raise Refused("the offer is read on 127.0.0.1 only")
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:  # noqa: S310 - loopback only
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(1 << 20)
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read(1 << 20)
    except (OSError, ValueError):
        return 0, {}, b""


def wait_http(url: str, seconds: float,
              get: Callable[[str], tuple[int, dict[str, str], bytes]] = loopback_get) -> bool:
    """True once the server itself answers over HTTP (any status). An open port is not enough: Docker Desktop's port
    proxy accepts connections before the process in the container listens."""
    end = time.time() + seconds
    while time.time() < end:
        if get(url)[0] != 0:
            return True
        time.sleep(0.3)
    return False


S0_HELD = "GET /supported answered HTTP 200 with a JSON object (the live run graded S1-S4 on it)"


def s0_held(live: Any) -> bool:
    """The live run records an S0 result only when S0 fails; S1-S4 are graded only on an HTTP 200 JSON object. So S0
    held exactly when every result is http 200, carries no error and holds graded checks, none of them S0."""
    results = live.get("results") if isinstance(live, dict) else None
    if not isinstance(results, list) or not results:
        return False
    for r in results:
        checks = r.get("checks") if isinstance(r, dict) else None
        if (not isinstance(r, dict) or r.get("http") != 200 or r.get("error") or r.get("skipped")
                or not isinstance(checks, list) or not checks
                or any(not isinstance(c, dict) or str(c.get("check", "")).startswith("S0 ") for c in checks)):
            return False
    return True


def offer_from(kind: str, port: int, route: str,
               get: Callable[[str], tuple[int, dict[str, str], bytes]] = loopback_get) -> dict[str, Any]:
    """What the server offers, from its own answers: the 402's PAYMENT-REQUIRED (extensions, schemes, Permit2) and
    whether /.well-known/x402 is served. A facilitator's offer is its GET /supported."""
    base = f"http://127.0.0.1:{port}"
    if kind == "facilitator":
        st, _h, body = get(base + "/supported")
        try:
            sup = json.loads(body) if st == 200 else {}
        except ValueError:
            sup = {}
        kinds = sup.get("kinds") if isinstance(sup, dict) and isinstance(sup.get("kinds"), list) else []
        return {"schemes": sorted({str(k.get("scheme")) for k in kinds if isinstance(k, dict) and k.get("scheme")}),
                "extensions": sorted(str(e) for e in (sup.get("extensions") or []) if isinstance(e, str))
                if isinstance(sup, dict) else [], "transport": "http"}
    st, h, body = get(base + route)
    pr: Any = {}
    if st == 402:
        raw = h.get("payment-required", "")
        try:
            pr = json.loads(base64.b64decode(raw, validate=True)) if raw else json.loads(body)
        except ValueError:
            pr = {}
    pr = pr if isinstance(pr, dict) else {}
    ext = pr.get("extensions")
    names = sorted(ext) if isinstance(ext, dict) else sorted(str(e) for e in ext if isinstance(e, str)) \
        if isinstance(ext, list) else []
    acc = [a for a in pr.get("accepts") or [] if isinstance(a, dict)]
    wk, _h2, _b2 = get(base + "/.well-known/x402")
    return {"extensions": names, "schemes": sorted({str(a.get("scheme")) for a in acc if a.get("scheme")}),
            "permit2": any(str((a.get("extra") or {}).get("assetTransferMethod")) == "permit2"
                           for a in acc if isinstance(a.get("extra"), dict)),
            "well_known": wk == 200, "transport": "http"}


def results_map(kind: str, files: dict[str, Any], offer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """One result per catalogue check: what the suite graded, the derived not-applicable reasons for what it did not,
    and not_run for everything else (an applicable check that is missing)."""
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT / "tools"))
    import auto_listing as AL  # noqa: PLC0415
    from x402conf import tiers as T  # noqa: PLC0415
    d = tempfile.mkdtemp(prefix="mrun-res-")
    try:
        for name, doc in files.items():
            if name in ("resource-402.json", "live.json"):
                (Path(d) / name).write_text(json.dumps(doc), encoding="utf-8")
        res = T.results_from_dir(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    na = AL.derived_na(kind, offer, list(res))
    out: dict[str, dict[str, Any]] = {}
    if kind == "facilitator" and res.get("S0", {}).get("status") == "not_run" and s0_held(files.get("live.json")):
        res["S0"] = {"status": "pass", "reason": S0_HELD}
    for cid, e in res.items():
        st = e.get("status")
        if st == "not_run" and cid in na:
            out[cid] = {"status": "not_applicable", "reason": na[cid]}
        elif st == "not_run" and cid not in AL.GRADED[kind]:
            out[cid] = {"status": "not_run", "reason": AL.R_SELF_HOSTED}
        elif st == "not_run":
            out[cid] = {"status": "not_run", "reason": "the package run did not reach this check"}
        else:
            out[cid] = {k: v for k, v in e.items() if k in ("status", "reason")}
    return out


def suite_ident() -> dict[str, Any]:
    def git(*a: str) -> str:
        r = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=False)
        return r.stdout.strip() if r.returncode == 0 else ""
    url = git("remote", "get-url", "origin")
    m = re.search(r"github\.com[/:]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(\.git)?$", url)
    commit = git("rev-parse", "HEAD")
    pp = ROOT / "pyproject.toml"
    v = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pp.read_text(encoding="utf-8")) if pp.is_file() else None
    return {"repository": m.group(1) if m else None, "commit": commit if re.fullmatch(r"[0-9a-f]{40}", commit) else None,
            "version": v.group(1) if v else None}


def container_grade(plan: dict[str, Any], private: Path) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Build and start the server in the container, read its offer, run the suite from outside. None when it could not
    be built or started."""
    tag = f"x402-srun-{secrets.token_hex(6)}"
    log = open(private / "docker.log", "wb")
    df = private / "Dockerfile"
    df.write_text(self_dockerfile(plan["runtime"], plan["dir"]), encoding="utf-8")
    proc = None
    try:
        b = subprocess.run(["docker", "build", "-q", "-t", tag, "-f", str(df), str(plan["dir"])], stdout=log,
                           stderr=log, timeout=900, check=False)
        if b.returncode != 0:
            return None
        port = plan["port"]
        proc = subprocess.Popen(docker_cmd(tag, port, plan["start"]), stdout=log, stderr=log)
        ready = f"http://127.0.0.1:{port}" + ("/supported" if plan["type"] == "facilitator" else plan["route"])
        if not wait_port(port, 60) or not wait_http(ready, 60):
            return None
        offer = offer_from(plan["type"], port, plan["route"])
        target = f"http://127.0.0.1:{port}"
        if plan["type"] == "facilitator":
            doc = run_suite([sys.executable, "-m", "x402conf", "live", target, "--min-interval", "0"], private)
            files = {"live.json": doc} if doc is not None else {}
        else:
            doc = run_suite(suite_cmd(target + plan["route"], live=False), private)
            files = {"resource-402.json": doc} if doc is not None else {}
        return (files, offer) if files else None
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


def self_run(argv: list[str], env: dict[str, str],
             grade: Callable[[dict[str, Any], Path], tuple[dict[str, Any], dict[str, Any]] | None] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="maintainer_run.py package --row", allow_abbrev=False)
    ap.add_argument("kind", choices=("package",))
    for a in ("--row", "--base", "--path", "--type", "--runtime", "--start", "--port", "--out"):
        ap.add_argument(a, required=True)
    ap.add_argument("--route", default="/paid")
    ap.add_argument("--root", default=".")
    args, extra = ap.parse_known_args(argv)
    try:
        if extra:
            raise Refused("unknown arguments")
        check_dispatch(env)
        root = Path(args.root).resolve()
        if not SLUG.fullmatch(args.row):
            raise Refused("--row must be a row slug")
        if not SEGMENT.fullmatch(args.base) or args.base in ("suite", "tools") or not (root / args.base).is_dir():
            raise Refused("--base must be the project checkout, one plain path segment")
        base = (root / args.base).resolve()
        if os.path.isabs(args.path) or any(s == ".." for s in re.split(r"[\\/]", args.path)):
            raise Refused("--path must be relative to --base, with no '..' segment")
        d = (base / args.path).resolve()
        if not d.is_dir() or (d != base and base not in d.parents):
            raise Refused("--path is not a directory under --base")
        if args.type not in KINDS or args.runtime not in RUNTIMES:
            raise Refused("--type is server or facilitator, --runtime python or node")
        start = shlex.split(args.start)
        if not start or not all(TOKEN.fullmatch(t) for t in start):
            raise Refused("--start must be plain words")
        if not args.port.isdigit() or not 1024 <= int(args.port) <= 65535:
            raise Refused("--port must be 1024-65535")
        if not args.route.startswith("/") or not TOKEN.fullmatch(args.route):
            raise Refused("--route must be a plain URL path")
        out = root / check_out(args.out, root)
        if out.exists():
            raise Refused(f"--out {args.out} exists")
    except Refused as e:
        print(f"maintainer_run: refused: {e}", file=sys.stderr)
        return 2
    consent = consent_from(env.get("X402_CONSENT"))
    plan = {"dir": d, "type": args.type, "runtime": args.runtime, "start": start, "port": int(args.port),
            "route": args.route}
    base_tmp = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
    private = Path(tempfile.mkdtemp(prefix="srun-", dir=str(base_tmp)))
    try:
        got = (grade or container_grade)(plan, private)
    except Exception:  # noqa: BLE001 - a failure writes nothing and says nothing
        got = None
    if got is None:
        print("maintainer_run: the server could not be built, started or graded; nothing written", file=sys.stderr)
        return 1
    files, offer = got
    doc = {"schema": RUN_SCHEMA, "row": args.row, "consent": consent, "type": args.type, "offer": offer,
           "results": results_map(args.type, files, offer), "suite": suite_ident()}
    out.mkdir(parents=True)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(FINISHED)
    return 0


def set_output(env: dict[str, str], passed: bool) -> None:
    p = env.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"passed={'true' if passed else 'false'}\n")


def main(argv: list[str] | None = None, env: dict[str, str] | None = None,
         fetch: Callable[[str], int] | None = None, transport: Callable[..., Any] | None = None,
         clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None) -> int:
    env = dict(os.environ) if env is None else env
    raw = sys.argv[1:] if argv is None else argv
    if any(a == "--row" or a.startswith("--row=") for a in raw):
        return self_run(raw, env)
    ap = argparse.ArgumentParser(prog="maintainer_run.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("kind", choices=("live", "package", "facilitator"))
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
        if args.kind in ("live", "facilitator") and kind != args.kind:
            raise Refused(f"the row does not arrange a '{args.kind}' maintainer run")
        fac: tuple[str, str] | None = None
        plan: dict[str, Any] | None = None
        if kind == "facilitator":
            if rel is not None:
                raise Refused("--path is for the package kind")
            fac = facilitator_target(row)
        elif kind == "live":
            if rel is not None:
                raise Refused("--path is for the package kind")
            target, _tid = live_target(row)
        else:
            plan = package_plan(row, args.version, root, rel, fetch)
    except Refused as e:
        print(f"maintainer_run: refused: {e}", file=sys.stderr)
        return 2
    base = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
    private = Path(tempfile.mkdtemp(prefix="mrun-", dir=str(base)))
    passed = False
    try:
        if fac is not None:
            doc = run_facilitator(fac[0], fac[1], private, transport, clock, sleep)
        elif plan is None:
            doc = run_suite(suite_cmd(target, live=True), private)
            if doc is not None:
                doc["tier"] = TIER_LIVE
        else:
            doc = run_package(plan, args.version, root, private)
        passed = doc is not None and (facilitator_passed(doc) if fac is not None else all_passed(doc))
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
