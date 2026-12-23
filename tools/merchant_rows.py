#!/usr/bin/env python3
"""Merchant and paid-API rows on opt-in (XC-92): one passive, unpaid check of a 402 challenge, only for a row that
accepted.

    python3 tools/merchant_rows.py --run SLUG [--out DIR] [--root DIR]
    python3 tools/merchant_rows.py --check BUNDLE_DIR

--run reads matrix/rows/SLUG.json and sends nothing unless that row exists, is of type merchant-paid-api, has every
required consent ticked, names the issue or pull request where the project agreed, and gives a public https testnet
endpoint. A row that offers mainnet only is live-not-run: the tool prints 'mainnet only, not run' and fetches nothing.

A run is two requests, both GET, at least 5 s apart, through one pacer capped at 3 requests:

  1. the origin's /robots.txt. If it disallows the endpoint's path for this tool the run stops with
     'not run: robots'. It also stops there when robots.txt cannot be read (a redirect, 401, 403, 429, a 5xx or no
     answer) or is longer than 500 KiB, so that some of its rules were not read: only a 404 or a 410 counts as "no
     robots.txt". Two readings are applied and either one stops the run:
     RFC 9309 (the group for this tool's product token, else the * group; the longest matching rule wins and Allow
     wins a tie) and the older reading in which the first matching rule in file order decides.
  2. the endpoint, once, unpaid: what `x402conf resource --min-interval 5 --max-requests 3` sends. The 402 challenge
     is graded against the spec (P1-P7, and P9 when the bazaar extension is present).

It never sends a payment header, never signs, never sends anything but a GET, never asks a /verify, /settle or
/supported path on any host, never follows a redirect and never pays. Each of these is refused before the request
leaves the machine, and checked again afterwards on the pacing log (passive_problems, which --check runs on a saved
bundle). A run whose log breaks a rule is not listed.

The 402 must offer testnet or devnet network ids only (the allowlist of tools/maintainer_run.py and the V1 testnet
names). If it offers anything else the answer is not graded: 'not run: the endpoint offers a network that is not a
testnet or devnet id'.

The bundle (run.json, README.md, SHA256SUMS) is written to --out, a new directory outside the repository (a
temporary one by default), and goes through tools/row_from_evidence.py with the row's own consent issue. That tool
lists passing runs only (XC-165): a run that does not pass every check it ran changes nothing in the repository, this
tool prints one neutral line and the full results stay in the bundle, for the project, privately. A passing run
becomes evidence/impl-matrix/SLUG, the row points at it, and docs/MATRIX.md and the badges are regenerated.

Exit codes: 0 the row's evidence was written; 1 refused, or the run was not passive; 3 the run did not pass every
check, nothing listed; 4 not run (robots, mainnet only, networks, request budget).

No list of merchants is committed, and CI never runs --run: the tests replace the network with a fake opener.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any, TextIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import matrix_rows as MR  # noqa: E402
import row_from_evidence as RFE  # noqa: E402
from maintainer_run import TESTNETS  # noqa: E402
from x402conf import __version__  # noqa: E402
from x402conf import cli as C  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import pacing as P  # noqa: E402
from x402conf import tiers as T  # noqa: E402

ROWS = "matrix/rows"
TYPE = "merchant-paid-api"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
CONSENTS = ("listing", "data_license", "testnet_only", "badge")
MIN_INTERVAL = 5.0   # seconds between two requests to one host; fixed, there is no flag for it
MAX_REQUESTS = 3     # the pacer's cap for a whole run; a run needs two
ROBOTS_AGENT = "x402-conformance"   # the product token of harness.user_agent()
ROBOTS_MAX = 500 * 1024             # RFC 9309 2.5: a crawler reads at least 500 KiB; a longer file stops the run
FACILITATOR_PATHS = frozenset({"verify", "settle", "supported"})
PAYMENT_HEADERS = frozenset({"payment-signature", "x-payment"})
V1_TESTNETS = frozenset({"base-sepolia", "avalanche-fuji", "polygon-amoy", "sepolia", "sei-testnet", "solana-devnet",
                         "solana-testnet"})
MAINNET_ONLY = "mainnet only, not run"
NOT_RUN_ROBOTS = "not run: robots"
NOT_RUN_NETWORK = "not run: the endpoint offers a network that is not a testnet or devnet id"
OK, REFUSED, NOT_LISTED, NOT_RUN = 0, 1, RFE.REFUSED_NOT_PASSING, 4

Opener = Callable[..., Any]


class Refused(Exception):
    """The row does not allow a run. Raised before any request."""


class LiveNotRun(Exception):
    """The row accepted and offers mainnet only: nothing is fetched."""


# ----------------------------------------------------------------------------------------------------- the opt-in
def facilitator_path(url: str) -> bool:
    """True when the URL's last path segment is verify, settle or supported (a facilitator's endpoints)."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path).rstrip("/")
    return path.rsplit("/", 1)[-1].lower() in FACILITATOR_PATHS


def endpoint_problem(url: object) -> str:
    """'' for a public https URL this tool may ask, else what is wrong with it."""
    if not isinstance(url, str) or not url.strip():
        return "the row has no testnet endpoint"
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return "the row's testnet endpoint has a port that is not a number"
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment
            or re.search(r"[\s\\]", url)):
        return "the row's testnet endpoint is not a plain https URL"
    host = parts.hostname.lower()
    if P.is_loopback(url) or host.endswith((".localhost", ".local", ".internal")):
        return "the row's testnet endpoint is not a public host"
    try:
        if not ipaddress.ip_address(host).is_global:
            return "the row's testnet endpoint is not a public host"
    except ValueError:
        pass  # a name, not an address literal
    if port not in (None, 443):
        return "the row's testnet endpoint is not on the https port"
    if facilitator_path(url):
        return "the row's testnet endpoint is a /verify, /settle or /supported path, which this tool never asks"
    if url == robots_url(url):
        return "the row's testnet endpoint is the robots.txt itself"
    return ""


def opted_in(slug: str, root: str) -> tuple[dict[str, Any], str]:
    """The accepted row and its testnet endpoint. Raises Refused, or LiveNotRun for a mainnet-only row; either way
    nothing has been requested."""
    if not SLUG.match(slug):
        raise Refused(f"{slug!r} is not a row slug (lower case letters, digits and '-')")
    rel = f"{ROWS}/{slug}.json"
    path = os.path.join(root, ROWS, f"{slug}.json")
    if not os.path.isfile(path):
        raise Refused(f"no {rel}: a run needs the row of a project that accepted")
    try:
        with open(path, encoding="utf-8") as f:
            row = json.load(f)
    except ValueError:
        raise Refused(f"{rel} is not JSON") from None
    if not isinstance(row, dict) or row.get("slug") != slug:
        raise Refused(f"{rel} is not the row of {slug}")
    consent = row.get("consent") if isinstance(row.get("consent"), dict) else {}
    missing = [c for c in CONSENTS if consent.get(c) is not True]
    if missing:
        raise Refused(f"{rel}: consent is not ticked ({', '.join(missing)})")
    if row.get("type") != TYPE:
        raise Refused(f"{rel} is of type {row.get('type')!r}, not {TYPE}")
    if not RFE.CONSENT.match(str(row.get("source_issue") or "")):
        raise Refused(f"{rel}: source_issue is not the github.com issue or pull request where the project agreed")
    envs = row.get("environments")
    if envs == ["mainnet-only"]:
        raise LiveNotRun(MAINNET_ONLY)
    if not isinstance(envs, list) or not {"testnet", "devnet"} & set(envs) or "mainnet-only" in envs:
        raise Refused(f"{rel}: the row offers no testnet or devnet environment")
    bad = endpoint_problem(row.get("testnet_endpoint"))
    if bad:
        raise Refused(f"{rel}: {bad}")
    invalid = MR.problems(row, root)
    if invalid:
        raise Refused(f"{rel} is not a valid row: {invalid[0]}")
    return row, str(row["testnet_endpoint"])


# ------------------------------------------------------------------------------------------------------ robots.txt
def robots_url(endpoint: str) -> str:
    parts = urllib.parse.urlsplit(endpoint)
    return f"{parts.scheme}://{parts.netloc}/robots.txt"


_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def _norm(s: str) -> str:
    """One spelling for a path and a rule (RFC 9309 2.2.2): other octets percent-encoded, escapes in upper case,
    and the escape of an unreserved character decoded."""
    s = urllib.parse.quote(s, safe="/%?=&*$:@!'(),;+~-._[]")

    def one(m: re.Match[str]) -> str:
        ch = chr(int(m.group(1), 16))
        return ch if ch in _UNRESERVED else "%" + m.group(1).upper()
    return re.sub(r"%([0-9A-Fa-f]{2})", one, s)


def robots_groups(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    """The groups of a robots.txt: the user-agent values that open each one, and its (allow, pattern) rules in order.
    A line that is neither a user-agent, an allow nor a disallow is skipped and ends nothing."""
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    naming = False  # True while the lines read are the user-agent lines that open a group
    for raw in text.splitlines():
        key, sep, value = raw.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if not naming:  # the first user-agent line after a rule, or the first of the file, opens a group
                groups.append(([], []))
                naming = True
            groups[-1][0].append(value.lower())
        elif key in ("allow", "disallow") and groups:
            groups[-1][1].append((key == "allow", value))
            naming = False
    return groups


def names_token(value: str, token: str) -> bool:
    """A user-agent value names this tool when it is the product token, the token with a suffix (a version, '-bot'),
    or a leading part of the token that ends where one of its words ends ('x402' for 'x402-conformance')."""
    return bool(value) and value != "*" and (value.startswith(token) or token == value or token.startswith(value + "-"))


def robots_rules(text: str, agent: str = ROBOTS_AGENT) -> list[tuple[bool, str]]:
    """The (allow, pattern) rules that apply to this tool, in file order: those of every group that names its product
    token, else those of every * group (RFC 9309 2.2.1; names_token says when a group names the token). An empty
    pattern is left out: an empty Disallow allows everything and an empty Allow says nothing."""
    token = agent.lower()
    groups = robots_groups(text)
    named = [rs for a, rs in groups if any(names_token(v, token) for v in a)]
    return [(allow, _norm(p)) for rs in (named or [rs for a, rs in groups if "*" in a]) for allow, p in rs if p]


def robots_path(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return _norm((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))


def rule_matches(pattern: str, path: str) -> bool:
    """A rule matches from the start of the path; '*' stands for any run of characters and a final '$' for the end."""
    anchored = pattern.endswith("$")
    rx = "".join(".*" if c == "*" else re.escape(c) for c in (pattern[:-1] if anchored else pattern))
    return re.match(rx + ("$" if anchored else ""), path, re.S) is not None


def rfc9309_allows(text: str, url: str, agent: str = ROBOTS_AGENT) -> bool:
    """RFC 9309 2.2.2: the longest matching pattern decides and Allow wins a tie; with no match the path is allowed."""
    path = robots_path(url)
    matched = [(len(p), allow) for allow, p in robots_rules(text, agent) if rule_matches(p, path)]
    return max(matched)[1] if matched else True


def first_match_allows(text: str, url: str, agent: str = ROBOTS_AGENT) -> bool:
    """The older reading: the first rule in file order that matches decides; with no match the path is allowed."""
    path = robots_path(url)
    return next((allow for allow, p in robots_rules(text, agent) if rule_matches(p, path)), True)


def robots_allows(text: str, url: str) -> bool:
    """Both readings must allow the URL. A site that wrote its rules for either kind of reader is then respected:
    'Disallow: /' followed by a longer Allow is allowed by RFC 9309 and stopped by the first-match reading, and the
    run stops."""
    return rfc9309_allows(text, url) and first_match_allows(text, url)


def read_robots(endpoint: str, opener: Opener, timeout: float = 15) -> dict[str, Any]:
    """One GET of the origin's robots.txt through the run's opener. 'allowed' is True only for a 404 or 410 (no
    robots.txt) or a 2xx of at most ROBOTS_MAX bytes whose rules allow the endpoint; every other answer, a longer
    file and no answer stop the run."""
    url = robots_url(endpoint)
    out: dict[str, Any] = {"url": url, "agent": ROBOTS_AGENT, "allowed": False}
    req = urllib.request.Request(url, method="GET", headers={"accept": "text/plain", "user-agent": H.user_agent()})
    try:
        with opener(req, timeout=timeout) as r:
            status, body = int(r.status), r.read(ROBOTS_MAX + 1)
    except urllib.error.HTTPError as e:
        status, body = int(e.code), b""
        e.close()
    except Exception as e:  # noqa: BLE001
        return {**out, "reason": f"robots.txt was not read ({P.no_answer(e)})"}
    out["http"] = status
    if status in (404, 410):
        return {**out, "allowed": True, "reason": "no robots.txt"}
    if not 200 <= status < 300:
        return {**out, "reason": f"robots.txt answered HTTP {status}, so its rules are not known"}
    if len(body) > ROBOTS_MAX:
        return {**out, "reason": f"robots.txt is longer than {ROBOTS_MAX // 1024} KiB, so not all of its rules were read"}
    if robots_allows(body.decode("utf-8", "replace"), endpoint):
        return {**out, "allowed": True, "reason": "robots.txt allows the path"}
    return {**out, "reason": "robots.txt disallows the path"}


# ----------------------------------------------------------------------------------------------- the passive run
class Passive:
    """The opener of one run. Every request is checked before it is sent (GET only, no body, no payment header, no
    facilitator path, only the endpoint and its robots.txt), paced by one Pacer (5 s apart, at most 3), and recorded
    with its header names and the time it left. A refused request is not sent and is kept in `refused`."""

    def __init__(self, endpoint: str, opener: Opener | None = None, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, wall: Callable[[], float] = time.time,
                 log: TextIO | None = None) -> None:
        self.endpoint = endpoint
        self.allowed = (robots_url(endpoint), endpoint)
        self.refused: list[str] = []
        self._clock = clock
        self._sent: list[dict[str, Any]] = []
        self.pacer = P.Pacer(MIN_INTERVAL, MAX_REQUESTS, log=log, clock=clock, sleep=sleep, wall=wall)
        self._paced = self.pacer.wrap(self._record(opener or P.urlopen_no_redirect))

    def _record(self, base: Opener) -> Opener:
        def send(req: Any, *a: Any, **kw: Any) -> Any:
            self._sent.append({"headers": sorted({k.lower() for k, _ in req.header_items()}), "t": self._clock()})
            return base(req, *a, **kw)
        return send

    def __call__(self, req: Any, *a: Any, **kw: Any) -> Any:
        why = request_problem(req, self.allowed)
        if why:
            self.refused.append(why)
            raise Refused(why)
        return self._paced(req, *a, **kw)

    def log(self) -> dict[str, Any]:
        """The pacing log of the run: the pacer's entries, each with the header names sent and elapsed_s, the seconds
        since the run's first request on the monotonic clock."""
        out = self.pacer.summary()
        t0 = self._sent[0]["t"] if self._sent else 0.0
        reqs = []
        for i, e in enumerate(out["requests"]):
            extra = self._sent[i] if i < len(self._sent) else None
            reqs.append({**e, **({"headers": extra["headers"], "elapsed_s": extra["t"] - t0} if extra else {})})
        return {**out, "requests": reqs}


def request_problem(req: Any, allowed: tuple[str, ...]) -> str:
    """'' for a request a passive run may send, else why it is refused."""
    if not isinstance(req, urllib.request.Request):
        return "not a request object, so its method and headers cannot be checked; not sent"
    method, url = req.get_method(), req.full_url
    if method != "GET" or req.data is not None:
        return f"a passive run sends GET with no body; {method} {url} was not sent"
    names = {k.lower() for k, _ in req.header_items()}
    if names & PAYMENT_HEADERS:
        return f"a passive run never sends a payment header; GET {url} was not sent"
    if facilitator_path(url):
        return f"a passive run never asks a /verify, /settle or /supported path; GET {url} was not sent"
    if url not in allowed:
        return f"a passive run asks only the row's endpoint and its robots.txt; GET {url} was not sent"
    return ""


def passive_problems(log: object, endpoint: str) -> list[str]:
    """What breaks the passive rule in a run's pacing log; [] for a passive run. Fail-closed: an entry without its
    method, URL, header names or time is a problem, and so is a log with no request."""
    reqs = log.get("requests") if isinstance(log, dict) else None
    if not isinstance(reqs, list) or not reqs:
        return ["the pacing log records no request"]
    bad: list[str] = []
    if isinstance(log, dict) and log.get("sent") != len(reqs):
        bad.append(f"the log says {log.get('sent')!r} sent and lists {len(reqs)} request(s)")
    robots = robots_url(endpoint)
    last: dict[str, float] = {}
    count: dict[str, int] = {}
    seen: dict[str, int] = {}
    for i, e in enumerate(reqs, 1):
        if not isinstance(e, dict) or not isinstance(e.get("method"), str) or not isinstance(e.get("url"), str):
            bad.append(f"request {i}: no method or URL recorded")
            continue
        method, url = e["method"], e["url"]
        if method != "GET":
            bad.append(f"request {i}: {method}, and a passive run sends only GET")
        if facilitator_path(url):
            bad.append(f"request {i}: a /verify, /settle or /supported path")
        if url not in (robots, endpoint):
            bad.append(f"request {i}: neither the row's endpoint nor its robots.txt")
        if i == 1 and url != robots:
            bad.append("request 1: robots.txt is read first")
        seen[url] = seen.get(url, 0) + 1
        if seen[url] == 2:
            bad.append(f"request {i}: the same URL asked twice")
        names = e.get("headers")
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            bad.append(f"request {i}: no header names recorded")
        elif {n.lower() for n in names} & PAYMENT_HEADERS:
            bad.append(f"request {i}: a payment header")
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        count[host] = count.get(host, 0) + 1
        if count[host] == MAX_REQUESTS + 1:
            bad.append(f"more than {MAX_REQUESTS} requests to one host")
        t = e.get("elapsed_s")
        if isinstance(t, bool) or not isinstance(t, int | float):
            bad.append(f"request {i}: no time recorded")
            continue
        if host in last and t - last[host] < MIN_INTERVAL:
            bad.append(f"request {i}: {t - last[host]:.3f} s after the one before to the same host, under "
                       f"{MIN_INTERVAL:g} s")
        last[host] = float(t)
    return bad


def offered(answer: dict[str, Any]) -> list[dict[str, str]]:
    """The scheme and network of each accepts[] entry of the 402 answer."""
    return [{"scheme": str(a.get("scheme")), "network": str(a.get("network"))}
            for a in H.offers_of(answer) if isinstance(a, dict)]


def outside_testnet(offers: list[dict[str, str]]) -> list[str]:
    return sorted({o["network"] for o in offers if o["network"] not in TESTNETS and o["network"] not in V1_TESTNETS})


def passive_run(slug: str, endpoint: str, opener: Opener | None = None, *,
                clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                wall: Callable[[], float] = time.time, log: TextIO | None = None) -> dict[str, Any]:
    """robots.txt, then one unpaid GET of the endpoint, graded as `x402conf resource` grades it: fetch_402 and
    check_402, the two calls harness.run_resource makes for a GET with no other mode (the answer is kept here to read
    the networks it offers). Returns the run document; 'not_run' in it says why nothing was graded."""
    via = Passive(endpoint, opener, clock=clock, sleep=sleep, wall=wall, log=log)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall()))
    doc: dict[str, Any] = {"tool": f"x402-conformance {__version__}", **C._evidence(), "run_at": stamp,
                           "mode": "resource-GET-only", "via": H.via(), "links": C.LINKS, "row": slug,
                           "target": endpoint, "results": []}
    robots = read_robots(endpoint, via)
    doc["robots"] = robots
    if not robots["allowed"]:
        doc["not_run"] = NOT_RUN_ROBOTS
    else:
        answer: dict[str, Any] | None = None
        try:
            answer = H.fetch_402(endpoint, opener=via)
        except P.RequestBudgetExceeded as e:
            doc["not_run"] = f"not run: {e}"
        except Exception as e:  # noqa: BLE001
            doc["results"] = [{"target": endpoint, "mode": "resource-GET-only", "error": repr(e)[:200],
                               "checks": [H.not_answered(H.P1, e, 15, {"error": repr(e)[:200]})]}]
        if answer is not None:
            offers = offered(answer)
            doc["offers"] = offers
            if outside_testnet(offers):
                doc["not_run"] = NOT_RUN_NETWORK
            else:
                doc["results"] = [{"target": endpoint, "mode": "resource-GET-only", "http": answer["status"],
                                   "ms": answer["ms"], "checks": H.check_402(answer)}]
    doc["pacing"] = via.log()
    if via.refused:
        doc["refused"] = list(via.refused)
    return doc


# ------------------------------------------------------------------------------------------------- bundle and row
def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def inside(path: str, root: str) -> bool:
    a, b = os.path.realpath(path), os.path.realpath(root)
    return a == b or a.startswith(b + os.sep)


def write_bundle(out: str, doc: dict[str, Any], row: dict[str, Any]) -> None:
    os.makedirs(out, exist_ok=False)
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    with open(os.path.join(out, "README.md"), "w", encoding="utf-8") as f:
        f.write(f"# {row['slug']} {row['version']}\n\n{T.TIER_LABEL[T.TIER1]}: one passive, unpaid run of "
                f"x402-conformance against the project's own testnet endpoint, after its robots.txt, on the project's "
                f"opt-in ({ROWS}/{row['slug']}.json). Two GET requests, no payment header, nothing signed, nothing "
                "paid.\n")
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8") as f:
        f.write("".join(f"{sha256(os.path.join(out, n))}  {n}\n" for n in ("README.md", "run.json")))


def to_row(bundle: str, row: dict[str, Any], root: str) -> int:
    """The bundle becomes the row's committed evidence through tools/row_from_evidence.py, with the row's own consent
    issue. A run that does not pass every check changes nothing (XC-165): its exit code 3 comes back, and none of its
    output is forwarded."""
    slug = str(row["slug"])
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "row_from_evidence.py"), bundle, "--row", slug,
                        "--consent", str(row["source_issue"]), "--root", root, "--update"],
                       capture_output=True, text=True)
    if p.returncode == NOT_LISTED:
        return NOT_LISTED
    print(p.stdout.strip())
    if p.returncode:
        return REFUSED
    row["evidence"] = f"{RFE.ROWS}/{slug}"
    row["tier"] = T.TIER1
    path = os.path.join(root, ROWS, f"{slug}.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, indent=1, ensure_ascii=False) + "\n")
    m = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--write", "--root", root],
                       capture_output=True, text=True)
    if m.stdout.strip():
        print(m.stdout.strip())
    return REFUSED if m.returncode else OK


def run(slug: str, root: str = ROOT, out: str | None = None, opener: Opener | None = None, *,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
        wall: Callable[[], float] = time.time, log: TextIO | None = None) -> int:
    say = f"merchant_rows: {slug}:"
    try:
        row, endpoint = opted_in(slug, root)
    except LiveNotRun as e:
        print(f"{say} {e}")
        return NOT_RUN
    except Refused as e:
        print(f"{say} refused, nothing was requested: {e}")
        return REFUSED
    if out is not None and (os.path.exists(out) or inside(out, root)):
        print(f"{say} refused, nothing was requested: --out must be a new directory outside the repository "
              "(the bundle holds the full results)")
        return REFUSED
    doc = passive_run(slug, endpoint, opener, clock=clock, sleep=sleep, wall=wall, log=log)
    broken = list(doc.get("refused") or []) + passive_problems(doc["pacing"], endpoint)
    if broken:
        for b in broken:
            print(f"{say} {b}")
        print(f"{say} the run was not passive: nothing written")
        return REFUSED
    if doc.get("not_run"):
        print(f"{say} {doc['not_run']}" + (f" ({doc['robots']['reason']})" if doc["not_run"] == NOT_RUN_ROBOTS else ""))
        return NOT_RUN
    bundle = out if out is not None else os.path.join(tempfile.mkdtemp(prefix="merchant-run-"), slug)
    write_bundle(bundle, doc, row)
    rc = to_row(bundle, row, root)
    if rc == NOT_LISTED:
        print(f"{say} no change to the row; the full results are in {bundle}, for the project, privately")
    elif rc == OK:
        print(f"{say} listed from {RFE.ROWS}/{slug}; the bundle is in {bundle}")
    return rc


def check(bundle: str) -> int:
    """The passive rule on a saved bundle: its pacing log against the endpoint its results name."""
    try:
        with open(os.path.join(bundle, "run.json"), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        print(f"merchant_rows: {bundle}: no readable run.json")
        return REFUSED
    endpoint = str(doc.get("target") or "") if isinstance(doc, dict) else ""
    bad = passive_problems(doc.get("pacing"), endpoint) if endpoint else ["run.json names no endpoint"]
    for b in bad:
        print(f"merchant_rows: {b}")
    print("merchant_rows: " + ("not passive" if bad else "passive: GET only, paced, no payment header, no facilitator path"))
    return REFUSED if bad else OK


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="merchant_rows.py", description=(__doc__ or "").split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--run", metavar="SLUG", help="one passive run for the accepted row matrix/rows/SLUG.json")
    what.add_argument("--check", metavar="BUNDLE_DIR", help="check the pacing log of a saved bundle against the passive rule")
    ap.add_argument("--out", metavar="DIR", help="where --run writes the bundle: a new directory outside the repository")
    ap.add_argument("--root", metavar="DIR", default=ROOT, help="the repository to read the row from and write to")
    a = ap.parse_args(argv)
    if a.check:
        return check(a.check)
    return run(a.run, os.path.abspath(a.root), a.out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
