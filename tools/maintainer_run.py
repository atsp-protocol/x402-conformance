#!/usr/bin/env python3
"""Maintainer runs of the suite, by arrangement with the project (XC-166).

    python3 tools/maintainer_run.py live    --slug S --version V --out DIR [--root R]
    python3 tools/maintainer_run.py package --slug S --version V --out DIR [--path project/DIR] [--root R]
    python3 tools/maintainer_run.py facilitator --slug S --version V --out DIR [--root R]
    python3 tools/maintainer_run.py client  --slug S --version V --out DIR [--path project/DIR] [--root R]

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
testnet id from FACILITATOR_TESTNETS (row.maintainer.testnet_id). One GET /supported and at most six unpaid /verify and /settle
fault bodies (F15; F16 needs a signed payload, XC-255), at least 5 s apart, with no signature and no payment
(src/x402conf/unpaid_facilitator.py). A
row of this kind is run as this kind whichever kind the dispatch names; --path is refused.

client (XC-172): a client or wallet library (row type sdk or client-wallet, row.maintainer.client) at the row's version
is installed as user 65534 into /app of an image, and only then are the suite, built from this tree, and its plan copied
in, owned by root. The plan names the row's run words, network, returns_response and max_amount_atomic, and no key. The
only run is client_docker_cmd(): docker run with no network at all, every capability dropped, no new privileges, a
read-only root and a /tmp tmpfs, of node /suite/dist/src/client-run.js: the suite's stock seller and facilitator double,
on loopback inside the container, grade the client's own run command (ts/src/client-run.ts) with a throwaway key made in
memory. C1 and C3 must pass, C2 runs and must pass only when the row gives max_amount_atomic, and C5 passes or is not
applicable for a row that declares returns_response; anything else lists nothing. The bundle names the checks graded
pass and no detail.
A workflow dispatch of package runs a client row as a client run.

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
import functools
import hashlib
import http.client
import json
import os
import re
import secrets
import shlex
import shutil
import signal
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from x402conf import spec as S  # noqa: E402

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
    S.SOLANA_TESTNET,  # Solana testnet, the constant S3 reads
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
# XC-414: the test networks a facilitator row may name beside those. A package or a live run has nothing that settles on them,
# so every other row keeps TESTNETS. No mainnet, and no id without a published source, which stands on its own line.
FACILITATOR_TESTNETS = TESTNETS | frozenset({
    "stellar:testnet",  # Stellar testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/stellar/src/constants.ts
    "casper:casper-test",  # Casper testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/casper/src/constants.ts
    "xrpl:1",  # XRPL testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/xrpl/src/constants.ts
    "hedera:testnet",  # Hedera testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/hedera/src/constants.ts
    "near:testnet",  # NEAR testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/near/src/constants.ts
    "aptos:2",  # Aptos testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/aptos/src/constants.ts
    "algorand:SGO1GKSzyE7IEPItTxCByw9x8FmnrCDe",  # Algorand testnet, https://github.com/x402-foundation/x402/blob/main/typescript/packages/mechanisms/avm/src/constants.ts
    "eip155:46630",  # Robinhood Chain Testnet, https://github.com/ethereum-lists/chains/blob/master/_data/chains/eip155-46630.json
    "eip155:11142220",  # Celo Sepolia, https://github.com/ethereum-lists/chains/blob/master/_data/chains/eip155-11142220.json
    "eip155:181228",  # HPP Sepolia, https://github.com/ethereum-lists/chains/blob/master/_data/chains/eip155-181228.json
    "eip155:72344",  # Radius Test Network, https://github.com/ethereum-lists/chains/blob/master/_data/chains/eip155-72344.json
    "eip155:42431",  # Tempo Testnet Moderato, https://github.com/ethereum-lists/chains/blob/master/_data/chains/eip155-42431.json
    "mvx:T",  # MultiversX Testnet, https://github.com/ChainAgnostic/namespaces/blob/main/mvx/caip2.md
})
NOT_TESTNET = "the row names a network that is not a listed testnet (a mainnet id, or one this suite does not know)"
# A dispatch never says what to run: these inputs are refused outright.
DISPATCH_TARGETS = ("X402_ENDPOINT", "X402_PACKAGE", "X402_URL", "X402_IMAGE")
DISPATCH_CLIENT = re.compile(r"KEY|SECRET|MNEMONIC|SEED|NETWORK|CHAIN|POLICY|MAX|AMOUNT")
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
    # XC-172: nor a key, a network or a policy (a maximum): the client run makes its own throwaway key and takes the
    # network and the maximum from the row.
    if any(k.startswith("X402_") and DISPATCH_CLIENT.search(k) and v for k, v in env.items()):
        raise Refused("the dispatch names a key, a network or a policy; it comes from the row only")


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


def testnets_of(kind: object) -> frozenset[str]:
    """The test networks a row of this maintainer kind may name: the longer list is a facilitator's alone (XC-414)."""
    return FACILITATOR_TESTNETS if kind == "facilitator" else TESTNETS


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
    why = row_refusal(row, slug)
    if why:
        raise Refused(why)
    return dict(row)


def row_refusal(row: object, slug: str) -> str:
    """Why no maintainer run takes this row, or "" when one may. The ONE place that says it: load_row refuses by it, and
    the listing form's check (tools/matrix_rows.py --from-issue) asks it before it tells a project that its row is valid:
    a row that ticks the maintainer run and that this would refuse is not called valid there.

    This is what EVERY kind of run refuses, whatever is arranged later. What one kind alone refuses is not asked here,
    and the form can't know it: which kind a row gets is agreed with the project and written by a maintainer after the
    form. Those refusals stay where they are and are said when that kind is arranged or run: an endpoint that is not a
    plain https URL (live), a hosted facilitator without its operator's written permission or its testnet id
    (facilitator), a package or a client release that is not published or not arranged (package, client)."""
    if not isinstance(row, dict) or row.get("slug") != slug:
        return "the row does not match its slug"
    if (row.get("consent") or {}).get("maintainer_run") is not True:
        return "the row has no consent.maintainer_run: the project has not agreed to a maintainer run"
    nets = {str(n) for n in row.get("networks") or []}
    raw = row.get("maintainer")
    m: dict[str, Any] = raw if isinstance(raw, dict) else {}
    if m.get("testnet_id"):
        nets.add(str(m["testnet_id"]))
    if nets - testnets_of(m.get("kind")):
        return NOT_TESTNET
    return ""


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


SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def newer(version: str, than: str) -> bool:
    """version is a plain release (x.y.z) above `than`; a pre-release or any other form is never newer."""
    a, b = SEMVER.fullmatch(version), SEMVER.fullmatch(than)
    return bool(a and b) and tuple(map(int, a.groups())) > tuple(map(int, b.groups()))  # type: ignore[union-attr]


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
    row_version = str(row.get("version") or "")
    # XC-166-AC02: a version other than the row's runs only as a candidate: newer than the row's and published on the
    # registry (never from a local path); the bundle records it, and row_from_evidence --update moves the row to it.
    candidate = row_version != version
    if candidate and (rel is not None or not newer(version, row_version)):
        raise Refused(f"version {version} is not the row's version ({row_version}); only a newer published release "
                      "may run, as a candidate")
    if rel is not None:
        d = root / rel
        if not d.is_dir():
            raise Refused(f"{rel} is not a directory")
        if local_version(d) != version:
            raise Refused(f"the package under {rel} is not version {version}")
    elif not published(registry, name, version, fetch):
        raise Refused(f"{name} {version} is not a published {registry} release")
    return {"registry": registry, "name": name, "start": start, "port": port, "path": path, "dir": rel,
            **({"candidate": {"row_version": row_version}} if candidate else {})}


def docker_cmd(image: str, port: int, start: list[str], name: str | None = None) -> list[str]:
    """The only container command a maintainer run uses: nothing widens the container. `name` is what ends it again."""
    return ["docker", "run", "--rm", *(["--name", name] if name else []), "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--read-only", "--tmpfs", "/tmp", "-p",
            f"127.0.0.1:{port}:{port}", image, *start]


END_S = 20   # how long docker may take to end a container


def end_container(name: str, log: Any, proc: subprocess.Popen[bytes] | None = None) -> None:
    """Ends the one container that this run started, by its own name. Never by its image: two images of one content have
    one id, so the container of another run beside this one would be ended with it. docker may still be making the
    container, and nobody can end it before it is there: so this asks again, while `proc`, its `docker run`, lives, and for
    three seconds more when no container was met. The last word, on every way, takes away what was made and never started."""
    def met() -> bool:
        return subprocess.run(["docker", "kill", name], stdout=log, stderr=log, check=False).returncode == 0
    ended, until = met(), time.monotonic() + END_S
    while proc is not None and time.monotonic() < until:
        try:
            proc.wait(timeout=1)
            break
        except subprocess.TimeoutExpired:
            ended = met() or ended
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait()
    for _ in range(3):
        if ended:
            break
        time.sleep(1)
        ended = met()
    subprocess.run(["docker", "rm", "-f", name], stdout=log, stderr=log, check=False)


NO_CACHE = "--no-cache"


def of_one_run(text: str, tag: str) -> str:
    """The Dockerfile with this run's own tag under every layer. Docker keeps a layer once for all that build the same, and
    a run that takes its image away at the end took the layers from under another run that was still building on them.
    The build asks for no cache either (NO_CACHE): the builder of a docker without buildx looks for one through every
    image on the same base, and gives up when another run takes one of them away in that moment."""
    base, rest = text.split("\n", 1)
    return f'{base}\nLABEL x402.run="{tag}"\n{rest}'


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


START_S = 60   # how long the server in a container may take until it answers


def answers(url: str, timeout: float = 10) -> tuple[int, dict[str, str], bytes]:
    """One plain unpaid GET on loopback: the status, or 0 when nobody answers. A redirect is an answer and is not followed."""
    u = urllib.parse.urlsplit(url)
    if u.hostname != "127.0.0.1" or u.port is None:
        raise Refused("a server is asked on 127.0.0.1 only")
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    try:
        c.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""))
        return c.getresponse().status, {}, b""
    except (OSError, http.client.HTTPException):
        return 0, {}, b""
    finally:
        c.close()


def wait_http(url: str, seconds: float,
              get: Callable[[str], tuple[int, dict[str, str], bytes]] = answers) -> bool:
    """True once the server itself answers over HTTP (any status). An open port says nothing: docker's port proxy takes
    connections before the process in the container listens, and closes them. A run that began then told a sound package
    whose server starts slowly that it had not passed."""
    end = time.time() + seconds
    while time.time() < end:
        if get(url)[0] != 0:
            return True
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
    if tid not in FACILITATOR_TESTNETS:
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
    doc = U.run(target, tid, FACILITATOR_TESTNETS, **kw)
    doc.update({"tier": TIER_FACILITATOR, "tool": f"x402-conformance {__version__}",
                "versions": {"x402-conformance": __version__},
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    (private / "facilitator.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return doc


def facilitator_passed(doc: dict[str, Any]) -> bool:
    """Passing only, and narrower than all_passed: S0-S4 and F15 passed (F15 graded, never not run: XC-255), F16
    not run for one of the reasons the suite accepts, and nothing else was left out."""
    from row_from_evidence import facilitator_not_run_ok

    if not all_passed(doc) or not facilitator_not_run_ok(doc):  # all_passed puts this folder on sys.path
        return False
    nr = doc.get("not_run") or {}
    ids = {str(c.get("check", "")).split(" ")[0] for r in doc.get("results") or [] if isinstance(r, dict)
           for c in r.get("checks") or [] if isinstance(c, dict)}
    need = {"S0", "S1", "S2", "S3", "S4", "F15"} | ({"F16"} if "F16" not in nr else set())   # F15 must be graded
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


def run_suite(cmd: list[str], private: Path, suite_root: Path = ROOT) -> dict[str, Any] | None:
    """Run the suite command with suite_root's src on PYTHONPATH: this repository by default, or a pinned checkout of
    it that the caller names. Never the row's own code."""
    res = private / "suite.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_", "X402_"))}
    env["PYTHONPATH"] = str(suite_root / "src")
    with open(res, "wb") as f, open(private / "suite.err", "wb") as e:
        subprocess.run(cmd, stdout=f, stderr=e, cwd=str(private), env=env, timeout=900, check=False)
    try:
        doc = json.loads(res.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def run_package(plan: dict[str, Any], version: str, root: Path, private: Path,
                suite_root: Path = ROOT) -> dict[str, Any] | None:
    tag = f"x402-mrun-{secrets.token_hex(6)}"
    log = open(private / "docker.log", "wb")
    ctx = root / plan["dir"] if plan["dir"] is not None else private / "ctx"
    ctx.mkdir(exist_ok=True)
    df = private / "Dockerfile"
    df.write_text(of_one_run(dockerfile(plan, version), tag), encoding="utf-8")
    proc = None
    try:
        b = subprocess.run(["docker", "build", "-q", "-t", tag, NO_CACHE, "-f", str(df), str(ctx)], stdout=log,
                           stderr=log, timeout=900, check=False)
        if b.returncode != 0:
            return None
        port = plan["port"]
        proc = subprocess.Popen(docker_cmd(tag, port, plan["start"], tag), stdout=log, stderr=log)
        paid = f"http://127.0.0.1:{port}{plan['path']}"
        if not wait_http(paid, START_S):
            return None
        doc = run_suite(suite_cmd(paid, live=False), private, suite_root)
        if doc is not None:
            doc.update({"tier": TIER_PACKAGE, "package": {"registry": plan["registry"], "name": plan["name"],
                                                          "version": version}})
        return doc
    finally:
        if proc is not None:
            end_container(tag, log, proc)
        subprocess.run(["docker", "image", "rm", "-f", tag], stdout=log, stderr=log, check=False)
        log.close()


# ------------------------------------------------------------------------------------------- client kind (XC-172)
CLIENT_TYPES = ("sdk", "client-wallet")
# The networks the suite's stock seller and facilitator double run on (ts/src/client-run.ts CLIENT_NETWORKS).
CLIENT_NETWORKS = ("eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")
CLIENT_FIELDS = frozenset({"registry", "name", "run", "network", "signs_payments", "returns_response",
                           "max_amount_atomic"})
# The run's route price in atomic units: the stock seller (ts/example/retry-server.ts) asks "$0.01" of USDC, 6 decimals,
# on both networks. A client maximum below it could never pay, so the row is refused before anything runs.
ROUTE_PRICE_ATOMIC = 10000
ATOMIC = re.compile(r"^[0-9]{1,30}$")
CLIENT_ORDER = ("C1", "C2", "C3", "C5")
CLIENT_HOME = "/app"
CLIENT_RUN = ["node", "/suite/dist/src/client-run.js"]
SUITE_TS = ROOT / "ts"


def client_plan(row: dict[str, Any], version: str, root: Path, rel: Path | None,
                fetch: Callable[[str], int] | None = None) -> dict[str, Any]:
    """The client run's plan, from the row only. Every refusal but the last comes before any registry lookup."""
    m = maintainer(row, "client")
    c = m.get("client")
    if not isinstance(c, dict):
        raise Refused("the row has no maintainer.client")
    if row.get("type") not in CLIENT_TYPES:
        raise Refused("a client run is for a row of type sdk or client-wallet")
    if set(c) - CLIENT_FIELDS:
        raise Refused("maintainer.client has a field the row schema does not have")
    registry, name = str(c.get("registry") or ""), str(c.get("name") or "")
    if registry not in IMAGES or not PKG_NAME.fullmatch(name):
        raise Refused("maintainer.client needs registry npm or pypi and a package name")
    run = c.get("run")
    if not isinstance(run, list) or not run or len(run) > 12 or not all(
            isinstance(t, str) and TOKEN.fullmatch(t) for t in run):
        raise Refused("maintainer.client.run must be a list of plain words")
    if c.get("network") not in CLIENT_NETWORKS:
        raise Refused(f"maintainer.client.network must be {' or '.join(CLIENT_NETWORKS)}")
    if c.get("signs_payments") is not True:
        raise Refused("maintainer.client.signs_payments must be true: a client that signs nothing is not graded")
    rr = c.get("returns_response", False)
    if not isinstance(rr, bool):
        raise Refused("maintainer.client.returns_response must be true or false")
    mx = c.get("max_amount_atomic")
    if mx is not None:
        if not isinstance(mx, str) or not ATOMIC.fullmatch(mx):
            raise Refused("maintainer.client.max_amount_atomic must be digits, at most 30")
        if int(mx) < ROUTE_PRICE_ATOMIC:
            raise Refused(f"maintainer.client.max_amount_atomic is below the run's route price ({ROUTE_PRICE_ATOMIC})")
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
    return {"registry": registry, "name": name, "run": list(run), "network": c["network"], "returns_response": rr,
            "max_amount_atomic": mx, "dir": (root / rel) if rel is not None else None}


def client_run_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """plan.json as the harness reads it (ts/src/client-run.ts ClientPlan). It carries no key: the harness makes a
    throwaway key in memory in the container."""
    out: dict[str, Any] = {"run": plan["run"], "cwd": CLIENT_HOME, "network": plan["network"],
                           "returns_response": plan["returns_response"]}
    if plan["max_amount_atomic"] is not None:
        out["max_amount_atomic"] = plan["max_amount_atomic"]
    return out


def client_docker_cmd(image: str, name: str | None = None) -> list[str]:
    """The client run's only container command: no network at all, no port, no mount, no environment."""
    return ["docker", "run", "--rm", *(["--name", name] if name else []), "--network", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--read-only", "--tmpfs", "/tmp", image, *CLIENT_RUN]


def client_dockerfile(plan: dict[str, Any], version: str) -> str:
    """Stage one builds the suite from this tree. Stage two installs the release first, as user 65534 into /app,
    which that user owns, and only then copies in the suite and the plan, owned by root: the release's install
    scripts run before the suite is there and cannot write to it, to the node binary or to the plan. The system
    directories come first on PATH, so a release that ships a program named node (or python3) cannot stand in for the
    harness's node in the run command; the release's own programs are found after them. A PyPI release goes into
    /app/py, which a root-owned .pth file puts on the system python's path."""
    py = plan["registry"] == "pypi"
    if plan["dir"] is not None:  # a package directory under project/ (CI fixtures), installed as a copy
        src = "COPY --chown=65534:65534 pkg /pkg\n"
        pip_what, npm_what = "/pkg", "--install-links /pkg"
    else:
        src = ""
        pip_what, npm_what = f"{plan['name']}=={version}", f"{plan['name']}@{version}"
    root_setup = (("RUN apk add --no-cache python3 py3-pip && echo " + CLIENT_HOME + "/py > \"$(python3 -c "
                   "'import sysconfig; print(sysconfig.get_paths()[\"purelib\"])')/x402-client.pth\"\n") if py else "")
    install = (f"RUN pip install --no-cache-dir --target {CLIENT_HOME}/py {pip_what}\n" if py
               else f"RUN npm install --omit=dev --no-audit --no-fund {npm_what}\n")
    return ("FROM node:20-alpine AS suite\n"
            "COPY suite /src\n"
            "RUN cd /src && npm ci --no-audit --no-fund && npm run build\n"
            "FROM node:20-alpine\n"
            + root_setup
            + f"RUN mkdir {CLIENT_HOME} && chown 65534:65534 {CLIENT_HOME}\n"
            + src
            + f"USER 65534\nWORKDIR {CLIENT_HOME}\nENV HOME={CLIENT_HOME}\n"
            + install
            + "USER 0\n"
            "COPY --from=suite --chown=0:0 /src /suite\n"
            "COPY --chown=0:0 plan.json /suite/plan.json\n"
            f"ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:{CLIENT_HOME}/node_modules/.bin:"
            f"{CLIENT_HOME}/py/bin\n"
            f"USER 65534\nWORKDIR {CLIENT_HOME}\n")


def client_context(plan: dict[str, Any], version: str, private: Path) -> Path:
    """The build context: the suite's ts sources (no node_modules, no dist), plan.json and, for a fixture, the package."""
    ctx = private / "ctx"
    ctx.mkdir()
    skip = shutil.ignore_patterns("node_modules", "dist", ".git")
    shutil.copytree(SUITE_TS, ctx / "suite", ignore=skip)
    if plan["dir"] is not None:
        shutil.copytree(plan["dir"], ctx / "pkg", ignore=skip)
    (ctx / "plan.json").write_text(json.dumps(client_run_plan(plan), sort_keys=True) + "\n", encoding="utf-8")
    (ctx / "Dockerfile").write_text(client_dockerfile(plan, version), encoding="utf-8")
    return ctx


def client_results(out: Any, plan: dict[str, Any], private: Path,
                   require_listable: bool = True) -> list[dict[str, Any]] | None:
    """The public results of a client run, or None when nothing may be listed. Only what the check graded goes into
    them: the check id (never text from the container), pass, status and, for C5 not applicable, the one reason.
    Every detail, and C5's warning, stays in the private output."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from auto_listing import R_RETURNS, client_listable

    if not isinstance(out, dict) or out.get("error") or out.get("refused") or not isinstance(out.get("results"), list):
        return None
    got: dict[str, dict[str, Any]] = {}
    for r in out["results"]:
        if not isinstance(r, dict) or not isinstance(r.get("check"), str):
            return None
        cid = r["check"].split(" ")[0]
        st = r.get("status")
        if cid in got or cid not in CLIENT_ORDER or (st == "pass") != (r.get("pass") is True):
            return None
        e: dict[str, Any] = {"check": cid, "status": st, "pass": st == "pass"}
        if st == "not_applicable":
            e["reason"] = R_RETURNS if cid == "C5" and plan["returns_response"] else ""
            detail = r.get("detail") if isinstance(r.get("detail"), dict) else {}
            if detail.get("warning"):
                with open(private / "client-warnings.txt", "a", encoding="utf-8") as f:
                    f.write(f"{cid}: {detail['warning']}\n")
        got[cid] = e
    # A maintainer run lists only a passing client; a self-run in the project's own CI (XC-298) reports every graded
    # check, a failing one included, and lists nothing.
    if require_listable and client_listable({k: {"status": v["status"], "reason": v.get("reason")} for k, v in got.items()},
                                            returns_response=plan["returns_response"],
                                            has_max=plan["max_amount_atomic"] is not None):
        return None
    return [got[c] for c in CLIENT_ORDER if c in got]


def suite_version() -> str:
    return str(json.loads((SUITE_TS / "package.json").read_text(encoding="utf-8")).get("version") or "")


def lost_an_image(log: Path, began: int) -> bool:
    """docker's own words for a build that another run's clean-up ended (of_one_run says how). Every other reason stands."""
    return b'unable to find image "sha256:' in log.read_bytes()[began:]


def run_client(plan: dict[str, Any], version: str, private: Path,
               require_listable: bool = True) -> dict[str, Any] | None:
    """Builds the image and runs it once with no network: the only two docker calls (the runner is thrown away after
    the job, so nothing is cleaned up with a third), but for a client whose run is cut short: its container is ended.
    Everything the build and the run print goes to the private output; the run.json it returns holds no detail."""
    tag = f"x402-mrun-{secrets.token_hex(6)}"
    ctx = client_context(plan, version, private)
    with open(private / "docker.log", "wb") as log:
        for _ in range(3):   # this build takes minutes without its cache, so it keeps it
            began = (private / "docker.log").stat().st_size
            b = subprocess.run(["docker", "build", "-q", "-t", tag, "-f", str(ctx / "Dockerfile"), str(ctx)],
                               stdout=log, stderr=log, timeout=1800, check=False)
            if b.returncode == 0 or not lost_an_image(private / "docker.log", began):
                break
        if b.returncode != 0:
            return None
        r = None
        with open(private / "client.json", "wb") as f:
            try:
                r = subprocess.run(client_docker_cmd(tag, tag), stdout=f, stderr=log, timeout=900, check=False)
            except subprocess.TimeoutExpired:
                return None
            finally:   # its time is over, or the run is told to stop: that ends the docker command, not the container
                if r is None:
                    end_container(tag, log)
    raw = (private / "client.json").read_text(encoding="utf-8", errors="replace").strip().splitlines()
    if r.returncode != 0 or len(raw) != 1:
        return None
    try:
        out = json.loads(raw[0])
    except ValueError:
        return None
    results = client_results(out, plan, private, require_listable)
    if results is None:
        return None
    return {"tier": TIER_PACKAGE, "kind": "client", "results": results, "network": plan["network"],
            "suite_version": suite_version(), "versions": {"x402-conformance": suite_version()},
            "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "package": {"registry": plan["registry"], "name": plan["name"], "version": version}}


# ------------------------------------------------------------------------------------------- self-run (XC-168)
CONSENT_KEYS = ("listing", "data_license", "testnet_only", "badge")
RUNTIMES = {"python": IMAGES["pypi"], "node": IMAGES["npm"]}
KINDS = ("server", "facilitator")
RUN_SCHEMA = "x402-conformance.suite-run.run/1"


URL_CONSENT_KEYS = ("unpaid_live", "unpaid_head", "unpaid_post")  # XC-212: url mode only


def consent_from(value: str | None, url_mode: bool = False) -> dict[str, bool]:
    """Exactly the consents the caller named in X402_CONSENT; unknown words add nothing, nothing is defaulted. The
    unpaid_* consents of url mode count only in url mode."""
    words = {w.strip() for w in (value or "").split(",")}
    keys = CONSENT_KEYS + (URL_CONSENT_KEYS if url_mode else ())
    return {k: True for k in keys if k in words}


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


def results_map(kind: str, files: dict[str, Any], offer: dict[str, Any],
                graded: frozenset[str] | None = None) -> dict[str, dict[str, Any]]:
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
        elif st == "not_run" and cid not in (AL.GRADED[kind] if graded is None else graded):
            out[cid] = {"status": "not_run", "reason": AL.R_SELF_HOSTED}
        elif st == "not_run":
            out[cid] = {"status": "not_run", "reason": "the package run did not reach this check"}
        else:
            out[cid] = {k: v for k, v in e.items() if k in ("status", "reason")}
    return out


def run_ident(env: dict[str, str], started: float) -> dict[str, str] | None:
    """XC-230: the workflow run this run.json comes from: GitHub's run id and attempt, and the start time in UTC. None
    outside a workflow run (either value missing or not a number): no partial block is written."""
    rid, att = str(env.get("GITHUB_RUN_ID") or ""), str(env.get("GITHUB_RUN_ATTEMPT") or "")
    if not (re.fullmatch(r"[1-9][0-9]{0,19}", rid) and re.fullmatch(r"[1-9][0-9]{0,19}", att)):
        return None
    return {"id": rid, "attempt": att, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started))}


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
    df.write_text(of_one_run(self_dockerfile(plan["runtime"], plan["dir"]), tag), encoding="utf-8")
    proc = None
    try:
        b = subprocess.run(["docker", "build", "-q", "-t", tag, NO_CACHE, "-f", str(df), str(plan["dir"])],
                           stdout=log, stderr=log, timeout=900, check=False)
        if b.returncode != 0:
            return None
        port = plan["port"]
        proc = subprocess.Popen(docker_cmd(tag, port, plan["start"], tag), stdout=log, stderr=log)
        ready = f"http://127.0.0.1:{port}" + ("/supported" if plan["type"] == "facilitator" else plan["route"])
        if not wait_http(ready, START_S):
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
        if proc is not None:
            end_container(tag, log, proc)
        subprocess.run(["docker", "image", "rm", "-f", tag], stdout=log, stderr=log, check=False)
        log.close()


def url_mode_run(url: str, *, consent: set[str], repository: str) -> dict[str, Any]:
    """XC-212: hand over to tools/url_run.py; no container is built and no project code runs."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import url_run  # noqa: PLC0415
    return url_run.run(url, consent=consent, repository=repository)


def self_run(argv: list[str], env: dict[str, str],
             grade: Callable[[dict[str, Any], Path], tuple[dict[str, Any], dict[str, Any]] | None] | None = None,
             url_runner: Callable[..., dict[str, Any]] | None = None, clock: Callable[[], float] = time.time,
             client_runner: Callable[[dict[str, Any], str, Path], dict[str, Any] | None] | None = None) -> int:
    started = clock()
    ap = argparse.ArgumentParser(prog="maintainer_run.py package --row", allow_abbrev=False)
    ap.add_argument("kind", choices=("package",))
    for a in ("--row", "--base", "--path", "--type", "--runtime", "--start", "--port", "--out"):
        ap.add_argument(a, required=True)
    ap.add_argument("--route", default="/paid")
    ap.add_argument("--root", default=".")
    ap.add_argument("--mode", default="container")
    ap.add_argument("--url", default="")
    args, extra = ap.parse_known_args(argv)
    try:
        if extra:
            raise Refused("unknown arguments")
        if args.mode not in ("container", "url"):
            raise Refused("--mode is container or url")
        url_mode = args.mode == "url"
        # in url mode the project names its own URL (X402_URL) and url_run proves it owns it
        check_dispatch({k: v for k, v in env.items() if not (url_mode and k == "X402_URL")})
        if url_mode and not args.url:
            raise Refused("--mode url needs --url")
        if not url_mode and args.url:
            raise Refused("--url is for --mode url only")
        root = Path(args.root).resolve()
        if not SLUG.fullmatch(args.row):
            raise Refused("--row must be a row slug")
        if url_mode:
            out = root / check_out(args.out, root)
            if out.exists():
                raise Refused(f"--out {args.out} exists")
            return url_self_run(args.row, args.url, out, env, url_runner or url_mode_run, started)
        if not SEGMENT.fullmatch(args.base) or args.base in ("suite", "tools") or not (root / args.base).is_dir():
            raise Refused("--base must be the project checkout, one plain path segment")
        base = (root / args.base).resolve()
        if os.path.isabs(args.path) or any(s == ".." for s in re.split(r"[\\/]", args.path)):
            raise Refused("--path must be relative to --base, with no '..' segment")
        d = (base / args.path).resolve()
        if not d.is_dir() or (d != base and base not in d.parents):
            raise Refused("--path is not a directory under --base")
        if args.type not in (*KINDS, "client") or args.runtime not in RUNTIMES:
            raise Refused("--type is server, facilitator or client, --runtime python or node")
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
    if args.type == "client":
        return client_self_run(args.row, d, start, args.runtime, out, env,
                               client_runner or functools.partial(run_client, require_listable=False), started)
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
    ident = run_ident(env, started)
    if ident:
        doc["run"] = ident
    out.mkdir(parents=True)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    write_job_summary(env, doc["results"], _names_from_files(files))
    print(FINISHED)
    return 0


def client_self_run(row: str, d: Path, run: list[str], runtime: str, out: Path, env: dict[str, str],
                    runner: Callable[[dict[str, Any], str, Path], dict[str, Any] | None], started: float) -> int:
    """XC-298: type client in the reusable workflow. The project's own client package (the folder --path names) is
    graded by the client kind of XC-172, run_client: installed as user 65534, then run once with no network at all,
    the suite's seller and facilitator doubles on loopback inside the container and a throwaway key made there. The
    run words are --start; the network is the first client network; the caller passes no key, no network and no
    policy (check_dispatch refused any such setting already). A client run lists nothing: its run.json carries no
    consent and the graded checks only."""
    plan = {"registry": "npm" if runtime == "node" else "pypi", "name": "", "run": run,
            "network": CLIENT_NETWORKS[0], "returns_response": False, "max_amount_atomic": None, "dir": d}
    base_tmp = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
    private = Path(tempfile.mkdtemp(prefix="crun-", dir=str(base_tmp)))
    try:
        got = runner(plan, local_version(d), private)
    except Exception:  # noqa: BLE001 - a failure writes nothing and says nothing
        got = None
    if got is None:
        print("maintainer_run: the client could not be built, run or graded; nothing written", file=sys.stderr)
        return 1
    doc = {"schema": RUN_SCHEMA, "row": row, "consent": {}, "type": "client", "network": plan["network"],
           "results": {"client": got["results"]}, "suite": suite_ident()}
    ident = run_ident(env, started)
    if ident:
        doc["run"] = ident
    out.mkdir(parents=True)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(FINISHED)
    return 0


def url_self_run(row: str, url: str, out: Path, env: dict[str, str], runner: Callable[..., dict[str, Any]],
                 started: float | None = None) -> int:
    """XC-212: the url-mode run.json, in the shape the listing grades. A refused URL or an ownership not proven
    writes nothing."""
    sys.path.insert(0, str(ROOT / "tools"))
    import auto_listing as AL  # noqa: PLC0415
    consent = consent_from(env.get("X402_CONSENT"), url_mode=True)
    got = runner(url, consent=set(consent), repository=env.get("GITHUB_REPOSITORY", ""))
    if got.get("refused") or not (got.get("ownership") or {}).get("proven"):
        why = got.get("refused") or got.get("stopped") or "ownership not proven"
        print(f"maintainer_run: url mode: {why}; nothing written", file=sys.stderr)
        return 1
    files = {"resource-402.json": {"results": [{"target": url, "checks": got.get("checks") or []}]}}
    doc = {"schema": RUN_SCHEMA, "row": row, "consent": consent, "type": "server", "mode": "url", "url": url,
           "networks": got.get("networks") or [], "requests": got.get("requests") or [],
           "offer": got.get("offer") or {}, "recipients": got.get("recipients") or [],
           "results": results_map("server", files, got.get("offer") or {}, AL.graded_url(consent)),
           "suite": suite_ident()}
    ident = run_ident(env, time.time() if started is None else started)
    if ident:
        doc["run"] = ident
    out.mkdir(parents=True)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    write_job_summary(env, doc["results"], _check_names(got.get("checks")))
    print(FINISHED)
    return 0


FIXES = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md#"
FIX_PHRASE = "Not listed from this run; fix these and push again."
_DEFAULT_NAMES: dict[str, str] | None = None


def _default_names() -> dict[str, str]:
    global _DEFAULT_NAMES
    if _DEFAULT_NAMES is None:
        try:
            doc = json.loads((ROOT / "docs" / "check-ids.json").read_text(encoding="utf-8"))
            _DEFAULT_NAMES = {str(e["id"]): str(e.get("property") or "") for e in doc.get("checks", [])
                             if isinstance(e, dict) and e.get("id")}
        except (OSError, ValueError):
            _DEFAULT_NAMES = {}
    return _DEFAULT_NAMES


def _check_names(checks: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in checks or []:
        if not isinstance(c, dict):
            continue
        text = " ".join(str(c.get("check") or "").split())
        if not text:
            continue
        cid = text.split()[0]
        out[cid] = text[len(cid):].strip()
    return out


def _names_from_files(files: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for doc in files.values():
        if not isinstance(doc, dict):
            continue
        for r in doc.get("results") or []:
            if isinstance(r, dict):
                out.update(_check_names(r.get("checks")))
    return out


def write_job_summary(env: dict[str, str], results: dict[str, Any], names: dict[str, str] | None = None) -> None:
    """XC-222: the caller's job summary names each failed check with its FIXES.md link and the fix line."""
    path = env.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    names = names or {}
    default = _default_names()
    failed = sorted(cid for cid, e in results.items()
                    if isinstance(e, dict) and e.get("status") in ("fail", "warn"))
    lines: list[str] = []
    if failed:
        lines += ["## x402 Conformance: checks that did not pass", ""]
        for cid in failed:
            name = " ".join((names.get(cid) or default.get(cid) or "").split())
            if name.startswith(cid):
                name = name[len(cid):].strip()
            label = f"{cid} {name}" if name else cid
            lines.append(f"- {label}: {FIXES}{cid.lower()}")
        lines += ["", FIX_PHRASE]
    else:
        lines += ["## x402 Conformance: all checks passed", "",
                  "Passed every check it ran. With the topic x402-conformance on this repository, a row is proposed "
                  "within about two hours of GitHub's search showing the topic and listed 24 hours later unless the "
                  "maintainer holds it. Fallback: [Add my row](https://github.com/atsp-protocol/x402-conformance/"
                  "issues/new?template=matrix-row.yml)."]
    lines.append("")
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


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
    ap.add_argument("kind", choices=("live", "package", "facilitator", "client"))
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
        if args.kind in ("live", "facilitator", "client") and kind != args.kind:
            raise Refused(f"the row does not arrange a '{args.kind}' maintainer run")
        fac: tuple[str, str] | None = None
        plan: dict[str, Any] | None = None
        cplan: dict[str, Any] | None = None
        if kind == "facilitator":
            if rel is not None:
                raise Refused("--path is for the package kind")
            fac = facilitator_target(row)
        elif kind == "live":
            if rel is not None:
                raise Refused("--path is for the package kind")
            target, _tid = live_target(row)
        elif kind == "client":
            cplan = client_plan(row, args.version, root, rel, fetch)
        else:
            if isinstance(m, dict) and "client" in m:
                raise Refused("the row's maintainer.client needs maintainer kind 'client'")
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
        elif cplan is not None:
            doc = run_client(cplan, args.version, private)
        elif plan is None:
            doc = run_suite(suite_cmd(target, live=True), private)
            if doc is not None:
                doc["tier"] = TIER_LIVE
        else:
            doc = run_package(plan, args.version, root, private)
        passed = doc is not None and (facilitator_passed(doc) if fac is not None else all_passed(doc))
        if passed and doc is not None:
            doc.update({"slug": args.slug, "version": args.version, "run_by": "maintainer",
                        **({"candidate": plan["candidate"]} if plan and plan.get("candidate") else {})})
            write_bundle(out, doc, row, str(doc["tier"]), args.version)
    except Exception:  # noqa: BLE001 - a failure publishes nothing and says nothing
        passed = False
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)
    set_output(env, passed)
    print(FINISHED)
    return 0


def told_to_stop(*_: Any) -> None:
    """The way out leads through each `finally`, so the container is ended first; a second word does not cut that short."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    sys.exit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, told_to_stop)
    sys.exit(main())
