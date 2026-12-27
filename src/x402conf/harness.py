"""The checks.

Live checks (S0-S4) read a facilitator's public GET /supported and nothing else: no signing, no payment, no POST.
Offline checks (F1-F24, F3a, F14a and S5; F16's helper here is graded by the unit tests only) drive a facilitator
implementation in-process through /verify and /settle semantics and test the safety properties a resource server
depends on. F7 and F8 advance the double's simulated chain between retries of the same /settle body; F9 puts a broken
transport (a 503, a non-JSON page, a truncated body) between the resource server and the facilitator. On devnet they
run only against a facilitator its operator points the suite at."""

from __future__ import annotations

import base64
import binascii
import copy
import json
import math
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, cast

from . import __version__, eip712, pacing, post_alone
from . import mock as M
from . import spec as S
from .buyer_facts import buyer_facts
from .discovery import P10, bazaar_lint, check_bazaar, check_well_known, fetch_well_known, same_origin, well_known_url
from .mock import Chain, Vectors
from .pacing import RequestBudgetExceeded
from .token_domains import domain_of
from .types import CheckResult, Facilitator, Json, Severity
from .untrusted import is_version, loads

MAX_BYTES = 1 << 20
UA = f"x402-conformance/{__version__} (+https://github.com/atsp-protocol/x402-conformance)"
# Which entry point is running (the CLI, the Action, pytest, Docker ...). It goes into the User-Agent and the report and
# nowhere else: no machine or user id, no telemetry. Unknown values fall back to "cli-py".
VIA_ENV = "X402CONF_VIA"
VIAS = ("cli-ts", "cli-py", "action", "testing", "vitest", "jest", "node-test", "mcp", "ai-sdk", "langchain", "pytest",
        "docker", "gitlab", "library", "http")


def via(env: Mapping[str, str] | None = None) -> str:
    v = (os.environ if env is None else env).get(VIA_ENV, "")
    return v if v in VIAS else "cli-py"


def user_agent(env: Mapping[str, str] | None = None) -> str:
    return f"x402-conformance/{__version__} (+https://github.com/atsp-protocol/x402-conformance; via={via(env)})"
Opener = Callable[..., Any]
# Optional facilitator credentials, from the environment only. The value is sent as the Authorization header to targets
# whose host is exactly AUTH_HOST_ENV, never to any other host, and is never written to output, evidence or errors.
AUTH_ENV = "X402C_FACILITATOR_AUTHORIZATION"
AUTH_HOST_ENV = "X402C_FACILITATOR_AUTH_HOST"


class UsageError(ValueError):
    """A configuration error the CLI reports with exit code 2."""


def result(check: str, ok: bool, detail: Any, severity: Severity = "error") -> CheckResult:
    """One check outcome. Evidence v2 labels it with the check's profile (normative, security-profile or resilience)
    and its spec basis from spec.CATALOG, so a reader can tell a spec violation from a hardening finding."""
    entry = S.CATALOG.get(check.split()[0], {})
    return {"check": check, "pass": bool(ok), "severity": severity, "detail": detail,
            "profile": str(entry.get("profile", "normative")), "basis": str(entry.get("basis", ""))}


# ---------------- live, GET only ----------------
def auth_header(url: str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The Authorization header for url, or nothing. Raises UsageError when a credential is set without a host to scope
    it to, so a key meant for one facilitator is never sent to the others."""
    e = os.environ if env is None else env
    value, host = e.get(AUTH_ENV, ""), e.get(AUTH_HOST_ENV, "").strip().lower()
    if not value:
        return {}
    if not host:
        raise UsageError(f"{AUTH_ENV} is set but {AUTH_HOST_ENV} is not; set it to the one facilitator host the "
                         "credential belongs to")
    return {"authorization": value} if (urllib.parse.urlsplit(url).hostname or "").lower() == host else {}


def _redact(text: str, env: Mapping[str, str] | None = None) -> str:
    v = (os.environ if env is None else env).get(AUTH_ENV, "")
    return text.replace(v, "[redacted]") if len(v) >= 4 else text


def _timed(e: Exception, t0: float, status: int | None = None) -> Exception:
    """The error, told how long was waited for it, without a pause of our own (XC-426), and whether a status had come."""
    e.x402_waited_s = round(pacing.answer_ms(t0) / 1000, 1)  # type: ignore[attr-defined]
    e.x402_status = status  # type: ignore[attr-defined]
    return e


def no_answer(e: BaseException, timeout: float) -> str | None:
    """Why there was no answer, or None when there was one (XC-431). The line is the HTTP status: a request that brought any
    status was answered, and so was one whose answer could not be read. Silence is no answer that could be right or wrong."""
    if isinstance(e, urllib.error.HTTPError) or getattr(e, "x402_status", None) is not None:
        return None
    x: Any = e
    while isinstance(x, urllib.error.URLError) and isinstance(x.reason, BaseException):
        x = x.reason
    if isinstance(x, TimeoutError):
        return f"no answer in {timeout:g} s"
    if isinstance(x, socket.gaierror):
        return "the name does not resolve"
    if isinstance(x, ConnectionRefusedError):
        return "the connection was refused"
    if isinstance(x, ConnectionError):   # reset, aborted, or closed before a status (http.client.RemoteDisconnected)
        return "the connection was closed before an answer"
    if isinstance(x, ssl.SSLError):
        return "the TLS connection failed"
    if isinstance(x, OSError):   # an HTTPError is one too, and was let go above
        return "the address could not be reached"
    return None


def not_answered(check: str, e: Exception, timeout: float, detail: Json) -> CheckResult:
    """P1 or S0 for a request that raised: not graded when no answer came, a failure as ever when one did."""
    why = no_answer(e, timeout)
    if why is None:
        return result(check, False, detail)
    # make_report reads an optional "status"; CheckResult (types.py) does not declare it, hence the cast
    said = {**detail, "not_graded": why, "waited_s": getattr(e, "x402_waited_s", None)}
    return cast(CheckResult, {**result(check, False, said), "status": "unsupported"})


def fetch_supported(base: str, timeout: float = 10, opener: Opener | None = None,
                    env: Mapping[str, str] | None = None) -> Json:
    url = base.rstrip("/") + "/supported"
    pacing.require_http(url)
    headers = {"accept": "application/json", "user-agent": user_agent(env), **auth_header(url, env)}
    req = urllib.request.Request(url, method="GET", headers=headers)
    t0 = time.monotonic()
    status: int | None = None
    try:
        with (opener or pacing.urlopen_no_redirect)(req, timeout=timeout) as r:
            status = int(r.status)
            body: bytes = pacing.whole(r.headers, r.read(MAX_BYTES + 1), MAX_BYTES + 1, status)
    except Exception as e:
        raise _timed(e, t0, status) from None
    if len(body) > MAX_BYTES:
        raise ValueError("response larger than 1 MiB")
    return {"url": url, "status": status, "ms": pacing.answer_ms(t0), "raw": body, "json": loads(body)}


S0 = "S0 GET /supported answers HTTP 200 with a JSON object"
S1 = "S1 SupportedResponse shape: kinds[], extensions[], signers{} (V2 7.3.1; V1 7.3: kinds[])"
S4 = "S4 Solana exact kinds advertise a valid extra.feePayer, listed as a signer (SVM exact; V2 7.3.1)"


def _kind_problem(k: Any) -> str | None:
    """Why an entry of kinds[] is no kind (V2 7.3.1; V1 7.3), or None: S1 names the entry with it (XC-258)."""
    if not isinstance(k, dict):
        return "not an object"
    version = k.get("x402Version")
    # 2 and 2.0 are one number in JSON, and some languages write a whole number the second way
    if isinstance(version, bool) or not (isinstance(version, int) or isinstance(version, float) and version.is_integer()):
        return "x402Version is missing or no whole number"
    if not isinstance(k.get("scheme"), str) or not k["scheme"]:
        return "scheme is missing or empty"
    if not isinstance(k.get("network"), str) or not k["network"]:
        return "network is missing or empty"
    return None   # the form of a version-2 network is S2's: one fault has one name


def check_supported(doc: Json) -> list[CheckResult]:
    out: list[CheckResult] = []
    kinds, ext, signers = doc.get("kinds"), doc.get("extensions"), doc.get("signers")
    klist: list[Json] = [k for k in kinds if isinstance(k, dict)] if isinstance(kinds, list) else []
    v2 = [k for k in klist if k.get("x402Version") == S.X402_VERSION]
    v1 = [k for k in klist if k.get("x402Version") == 1]
    # V1 (7.3) defines /supported as kinds[] only; extensions and signers arrived with V2 (7.3.1). A facilitator that
    # advertises only V1 kinds is graded as V1. One V2 kind makes the whole response a V2 response.
    v1_only = isinstance(kinds, list) and bool(klist) and not v2 and len(v1) == len(klist)
    shape = isinstance(kinds, list) and (v1_only or isinstance(ext, list) and isinstance(signers, dict))
    every = kinds if isinstance(kinds, list) else []
    bad_kinds = [{"index": i, "problem": why, "kind": repr(k)[:120]} for i, k in enumerate(every) if (why := _kind_problem(k))]
    out.append(result(S1, shape and not bad_kinds, {"graded_as": "v1" if v1_only else "v2", "kinds": type(kinds).__name__,
                                                    "extensions": type(ext).__name__, "signers": type(signers).__name__,
                                                    **({"bad_kinds": bad_kinds[:10]} if bad_kinds else {})}))
    bad_net = [k.get("network") for k in v2 if not S.CAIP2.match(str(k.get("network", "")))]
    out.append(result("S2 every V2 kind names its network in CAIP-2 (V2 11.1)", not bad_net,
                      {"v2_kinds": len(v2), "v1_kinds": len(v1), "non_caip2": bad_net[:10]}))
    sol = [k for k in v2 if str(k.get("network", "")).startswith("solana:")]
    # a network that is not a string (a list, an object) is no V1 name, and cannot be looked up in a set
    v1names = [k.get("network") for k in v2 if isinstance(k.get("network"), str) and k.get("network") in S.SOLANA_V1_NAMES]
    unknown = [k.get("network") for k in sol if k.get("network") not in (S.SOLANA_MAINNET, S.SOLANA_DEVNET, S.SOLANA_TESTNET)]
    out.append(result("S3 Solana V2 kinds use the published CAIP-2 IDs, not V1 names", not v1names and not unknown,
                      {"solana_v2_kinds": [[k.get("scheme"), k.get("network")] for k in sol],
                       "v1_names_in_v2": v1names, "unrecognised_solana_ids": unknown}))

    def signers_for(network: str) -> list[Any]:
        """Signers whose CAIP-2 pattern (V2 7.3.1) matches network: the exact ID or a namespace wildcard such as solana:*."""
        found: list[Any] = []
        for pat, addrs in (signers.items() if isinstance(signers, dict) else []):
            hit = pat == network or (pat.endswith(":*") and network.startswith(pat[:-1]))
            if hit and isinstance(addrs, list):
                found += addrs
        return found
    exact = [k for k in sol if k.get("scheme") == "exact"]
    probs: list[Json] = []
    for k in exact:
        extra = k.get("extra")
        fp = extra.get("feePayer") if isinstance(extra, dict) else None  # extra may be anything the facilitator sent
        if not S.is_solana_pubkey(fp):
            probs.append({"network": k.get("network"), "basis": "spec",
                          "problem": "extra.feePayer missing or not a 32-byte base58 key"})
        elif fp not in signers_for(str(k.get("network", ""))):
            probs.append({"network": k.get("network"), "feePayer": fp, "basis": "inferred",
                          "problem": "feePayer not listed under any signers pattern matching the network"})
    # A missing or malformed feePayer breaks the SVM exact scheme ("extra.feePayer: The sponsor's public key"), so it is an
    # error. The spec does not say the fee payer must appear in signers; that rule is inferred from V2 7.3.1 ("public
    # signer addresses"), so on its own it is a warning.
    spec_probs = [p for p in probs if p["basis"] == "spec"]
    sev: Severity = "info" if not exact else ("error" if spec_probs else "warning")
    out.append(result(S4, not probs, {"solana_exact_kinds": len(exact), "problems": probs}, severity=sev))
    return out


def run_live(base: str, *, timeout: float = 10, opener: Opener | None = None,
             env: Mapping[str, str] | None = None) -> Json:
    auth_header(base, env)  # a credential without a host is a usage error, before any request is made
    try:
        r = fetch_supported(base, timeout=timeout, opener=opener, env=env)
    except RequestBudgetExceeded as e:
        return {"target": base, "mode": "live-GET-only", "skipped": str(e), "checks": []}
    except Exception as e:  # noqa: BLE001  a network or JSON failure is itself a result
        status = getattr(e, "code", None)
        err = _redact(repr(e)[:200], env)
        detail: Json = {"error": err, "http": status}
        if status in (401, 403):
            detail["hint"] = f"the facilitator wants credentials; see {AUTH_ENV} and {AUTH_HOST_ENV} in the README"
        elif told := post_alone.live(status or getattr(e, "x402_status", None) or (200 if isinstance(e, ValueError) else None),
                                     getattr(e, "headers", None)):   # a body that is no JSON came with a 200
            detail["other_command"] = told
        return {"target": base, "mode": "live-GET-only", "error": err, "http": status,
                "checks": [not_answered(S0, e, timeout, detail)]}
    told = post_alone.live(r["status"], doc=r["json"])
    also = {"other_command": told} if told else {}
    if r["status"] != 200 or not isinstance(r["json"], dict):
        return {"target": base, "mode": "live-GET-only", "http": r["status"], "ms": r["ms"], "raw": r["raw"],
                "checks": [result(S0, False, {"http": r["status"], "body_type": type(r["json"]).__name__, **also})]}
    # S0 is written on a pass too (XC-132), so the raw results show that it was checked and what it saw.
    s0 = result(S0, True, {"http": r["status"], "body_type": type(r["json"]).__name__, **also})
    return {"target": base, "mode": "live-GET-only", "http": r["status"], "ms": r["ms"],
            "checks": [s0, *check_supported(r["json"])],
            "kinds_total": len(r["json"]["kinds"]) if isinstance(r["json"].get("kinds"), list) else 0,
            "raw": r["raw"]}


# ---------------- resource servers, GET by default: the 402 answer ----------------
P1 = "P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)"
P2 = "P2 the PaymentRequired object is present and decodes (V2: base64 JSON in PAYMENT-REQUIRED; V1: JSON body)"
P3 = "P3 PaymentRequired has x402Version, resource and a non-empty accepts[] (V2 5.1.2; V1 5.1)"
P4 = "P4 every accepts[] entry has the required fields with valid types (V2 5.1.2; V1 5.1)"
P5 = "P5 scheme-specific extra fields are present (EVM exact: name and version; SVM exact: feePayer)"
P6 = "P6 the PAYMENT-REQUIRED header fits common client limits (warning above 8 KB, error above 16 KB)"
P7 = "P7 an accepts[] entry whose payment flow is not authorization declares extra.paymentFlow (V2 6.1)"
# XC-353: the exact scheme on EVM signs a payment over the token contract's own EIP-712 domain, and the offer states
# that domain's name and version. Graded for the tokens of token_domains.py, each read from its contract.
P15 = ("P15 an EVM exact offer states its token's own EIP-712 domain name and version (EVM exact: extra.name and "
       "extra.version; graded for the tokens the suite has read from their contracts)")
HEADER_WARN, HEADER_ERROR = 8 * 1024, 16 * 1024
# XC-346: two faults agents report that the pinned spec has no rule for. Each says so, and fails as a warning only.
P11 = ("P11 a JSON body sent beside PAYMENT-REQUIRED carries the same terms as the header (the pinned spec leaves "
       "the body to the server: a warning)")
P12 = "P12 the first 402 arrives within 10 seconds (no rule in the pinned spec: a warning)"
CHALLENGE_MAX_MS = 10_000
TERMS = ("network", "asset", "payTo", "amount")
# XC-348: a seller that refuses an empty or invalid body before it asks for payment does right. The fault is the other
# one: the request the route is declared to take is itself turned away, so a buyer never sees a price.
P14 = ("P14 the request a route is declared to take, with its method and its body, is answered 402 (no rule in the "
       "pinned spec: a warning)")
# The V1 names of the two networks the suite itself pays on, as CAIP-2: a V1 body beside a V2 header names its network
# this way. Any other pair of notations is not compared.
V1_CAIP2 = {"solana-devnet": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "base-sepolia": "eip155:84532"}
# Scheme and network families whose default payment flow is not `authorization` (V2 6.1 and the scheme specs).
NON_AUTHORIZATION_DEFAULTS: tuple[tuple[str, str], ...] = (("upto", "solana:"),)
_DIGITS = re.compile(r"^[0-9]+\Z")  # \Z: "1000\n" is not an amount (in Python $ would match it)
# P4's amount rule by network (XC-135, XC-143). V2's general rule is atomic units: an integer string.
# The pinned spec snapshot has scheme documents for EVM (exact, upto) and SVM (exact), which keep that rule, and for the
# exact scheme on XRPL (scheme_exact_xrpl.md): native XRP is an integer string of drops (L179), and an issued currency
# (a 3-character code or 40 hex characters, L169-173) is the XRPL issued-currency value, a decimal such as "10.5"
# (L189, L193-196). That document shows only plain decimals and does not rule on exponent notation, so an issued-currency
# value in exponent notation is a warning. On a network the snapshot has no scheme document for, an amount that the
# general rule refuses but that reads as a positive plain decimal may be that network's own format: a warning, not a fail.
# An integer string with the value zero ("0") is in atomic units. V2 5.1.2 and the EVM and SVM scheme documents of the
# snapshot say nothing on whether zero is allowed, so outside the XRPL exact scheme it is a warning, not a fail, in V2
# and in V1 (maxAmountRequired) alike. The XRPL exact scheme keeps its own rule (XC-143).
_DOCUMENTED_NAMESPACES = ("eip155:", "solana:", "xrpl:")
_PLAIN_DECIMAL = re.compile(r"^([0-9]+)(?:\.([0-9]+))?\Z")
_EXPONENT_DECIMAL = re.compile(r"^([0-9]+)(?:\.([0-9]+))?[eE][+-]?[0-9]+\Z")
_XRPL_CURRENCY = re.compile(r"^(?:[\x21-\x7e]{3}|[0-9A-Fa-f]{40})\Z")


def _positive(pattern: re.Pattern[str], s: str) -> bool:
    """s matches pattern and its digits before any exponent are not all zero (so its value is greater than 0)."""
    m = pattern.match(s)
    return m is not None and any(c in "123456789" for c in (m.group(1) or "") + (m.group(2) or ""))


def _amount_finding(a: dict[str, Any], amount_key: str, version: int) -> tuple[str | None, str | None]:
    """(problem, warning) for an accepts[] entry's amount under P4: at most one of them is set."""
    amt = a.get(amount_key)
    # Digits with one that is not zero: the value is greater than 0. Never int() it: the string comes from the server,
    # and past 4300 digits int() raises.
    if isinstance(amt, str) and _DIGITS.match(amt) and amt.strip("0"):
        # F1 has a facilitator refuse "010000", because it is no canonical number of atomic units; P4 reads it alike (XC-264)
        if amt[0] == "0":
            return f"{amount_key} '{amt[:64]}' has a leading zero; atomic units are written without one", None
        return None, None
    general = f"{amount_key} must be a string of atomic units (an integer with no sign, decimal point or exponent)"
    net = a.get("network")
    if not isinstance(amt, str):
        return general, None
    # The network when it is a V2 CAIP-2 id; None for V1 and for a V2 network P4 already fails as not CAIP-2.
    v2_net = net if version == 2 and isinstance(net, str) and S.CAIP2.match(net) else None
    if v2_net is not None and v2_net.startswith("xrpl:") and a.get("scheme") == "exact":
        asset = a.get("asset")
        if asset == "XRP":
            return "amount must be a string of XRP drops (an integer) greater than 0 (XRPL exact scheme)", None
        if isinstance(asset, str) and _XRPL_CURRENCY.match(asset):
            if _positive(_PLAIN_DECIMAL, amt):
                return None, None
            if _positive(_EXPONENT_DECIMAL, amt):
                return None, (f"amount '{amt}' on {net} is an issued-currency value in exponent notation; the pinned "
                              "XRPL exact scheme shows only plain decimal values and does not rule on it")
            return ("amount must be a positive plain decimal value for an XRPL issued currency (digits, at most one "
                    "'.', digits after it)"), None
        return general, None
    if _DIGITS.match(amt):
        # Not greater than 0 (the first line) and all digits: the value is zero.
        where = f" on {v2_net}" if v2_net is not None else ""
        return None, (f"{amount_key} '{amt[:64]}'{where} is a string of atomic units with the value zero; the pinned "
                      "spec does not say whether an amount of zero is allowed, so it was not graded as a failure")
    if v2_net is not None and not v2_net.startswith(_DOCUMENTED_NAMESPACES) and _positive(_PLAIN_DECIMAL, amt):
        return None, (f"amount '{amt}' on {net} is not in atomic units; the pinned spec has no scheme document for "
                      "this network, so its own amount format was not graded")
    return general, None


_EVM_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}\Z")


def _quoted(v: str) -> str:
    """A seller's text: both suites quote it as a JSON string in ASCII, nothing raw."""
    return json.dumps(v).replace("\x7f", "\\u007f")   # json.dumps leaves DEL as it is


# Addresses that are known to be dead: valid on their chain, so nothing fails, and nobody holds a key for them, so what
# is paid to them is gone. Each stands here with a source that says so, read on 24 December 2026. The list is short on
# purpose: an address is added with its source, never on a guess. The same list as DEAD_PAY_TO in ts/src/resource.ts.
#   EVM, 0x...dEaD: "these tokens are effectively removed from circulation since no private key can control the burn
#     address" (Aurora's documentation, "Practical ERC20 Burning", https://doc.aurora.dev/blog/practical-erc20-burning,
#     which names it beside the zero address as one of the two burn addresses in widest use).
#   Solana, 1nc1nerator...: "Lamports credited to this address will be removed from the total supply (burned) at the end
#     of the current block" (the Solana program library's own source, solana-program 2.0.2, src/incinerator.rs).
DEAD_PAY_TO = {
    "eip155": {"0x000000000000000000000000000000000000dead": "the burn address 0x...dEaD, for which nobody holds a key"},
    "solana": {"1nc1nerator11111111111111111111111111111111": "Solana's incinerator, which burns what it is credited"},
}


# Addresses the specification itself prints as payTo in its examples: whoever copies one is paid into somebody else's address,
# and nothing fails. Each stands here with the page of the pinned snapshot that prints it. The same list as
# SPEC_EXAMPLE_PAY_TO in ts/src/resource.ts.
_SPEC_SNAPSHOT = "docs/spec-snapshots/0e6e8c55d86b4f14234fb6e49a4052074fb93e57/specs/"
SPEC_EXAMPLE_PAY_TO = {
    "eip155": {"0x209693bc6afc0c5328ba36faf03c514ef312287c": _SPEC_SNAPSHOT + "x402-specification-v2.md"},
    "solana": {"2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4": _SPEC_SNAPSHOT + "schemes/exact/scheme_exact_svm.md"},
}


# The schemes whose payment goes to the offer's payTo: a transfer to it (exact), the permit's witness 'to' (upto,
# scheme_upto_evm.md) and the channel's receiver (batch-settlement, the stock package). Of any other scheme nothing is said.
_PAID_AT_PAY_TO = ("exact", "upto", "batch-settlement")


def _pay_to_warning(a: dict[str, Any]) -> str | None:
    """XC-417: an offer whose payTo nobody can be paid at. V2 5.1.2 allows a role word there, so it is no failure.
    A known dead address (DEAD_PAY_TO) is warned of as well: a client CAN pay to it, and the money is gone. So is an address
    the specification prints as an example (SPEC_EXAMPLE_PAY_TO): the money goes to whoever holds it."""
    net, to = a.get("network"), a.get("payTo")
    if a.get("scheme") not in _PAID_AT_PAY_TO or not isinstance(net, str) or not isinstance(to, str) or not to:
        return None
    if net.startswith("eip155:"):
        good, zero, form = bool(_EVM_ADDRESS.match(to)), to.lower() == "0x" + "0" * 40, "0x and 40 hexadecimal digits"
    elif net.startswith("solana:"):
        good, zero, form = S.is_solana_pubkey(to), to == "1" * 32, "32 bytes in base58"
    else:
        return None
    family, listed = net.split(":")[0], to.lower() if net.startswith("eip155:") else to
    dead = DEAD_PAY_TO[family].get(listed)
    if good and not zero and dead:
        return (f"payTo {_quoted(to[:64])} is {dead}: a payment to it is lost. It is a valid address, so nothing fails and a "
                "stock client pays to it. Put your own address there")
    if good and listed in SPEC_EXAMPLE_PAY_TO[family]:
        return (f"payTo {_quoted(to[:64])} is an address the x402 specification prints as an example: a payment to it goes to "
                "whoever holds it, not to you. Put your own address there")
    if good and not zero:
        return None
    what = f"is the zero address of {net}, so a payment to it fails or is lost" if zero else f"is no address on {net} ({form})"
    return (f"payTo {_quoted(to[:64])} {what}. The spec allows a role word such as merchant there, so it was not graded as a "
            "failure; a stock client cannot pay to it")


# The names nobody can own (RFC 2606, section 3, and the endings .example and .invalid of section 2): a resource there is a
# line that was copied from a page and not filled in. .test and localhost are left out: a shop on its maker's own machine
# may use them.
_RESERVED = re.compile(r"(?:.+\.)?(?:example\.(?:com|net|org)|example|invalid)\.?", re.I | re.A)
_HOST = re.compile(r"https?://(?:[^/?#@]*@)?([^/?#:]+)", re.I | re.A)


def _placeholder_warning(pr: dict[str, Any], version: Any) -> str | None:
    """The warning for an offer whose resource lies on such a name: V2's resource.url, V1's accepts[].resource. Another
    host than the one that was asked is no warning: behind a proxy it can be right."""
    if version == 2:
        urls = [pr["resource"].get("url")] if isinstance(pr.get("resource"), dict) else []
    else:
        urls = [a.get("resource") for a in pr["accepts"] if isinstance(a, dict)] if isinstance(pr.get("accepts"), list) else []
    for url in urls:
        host = _HOST.match(url) if isinstance(url, str) else None
        if host and _RESERVED.fullmatch(host.group(1)):
            return (f"the resource {_quoted(url[:64])} is on a name reserved for examples (RFC 2606), which nobody owns: "
                    "a buyer can't tell from the offer what it pays for. The spec allows any URL, so nothing fails")
    return None


def _second_price_warning(a: dict[str, Any], version: int) -> str | None:
    """XC-439: an offer that carries the other version's price field with another value. No rule forbids the member."""
    own, other = ("amount", "maxAmountRequired") if version == 2 else ("maxAmountRequired", "amount")
    one, two = a.get(own), a.get(other)
    # Both are whole numbers of atomic units, or nothing is said here: P4 grades the offer's own field. Never int() them.
    if not all(isinstance(v, str) and _DIGITS.match(v) for v in (one, two)):
        return None
    one, two = str(one), str(two)
    if (one.lstrip("0") or "0") == (two.lstrip("0") or "0"):
        return None
    return (f"the offer states two prices: {own} {_quoted(one[:40])} and {other} {_quoted(two[:40])}. The spec does not "
            f"forbid the second field, so it was not graded as a failure; a client that reads version {version} pays the "
            "first, and one that reads the other field sees another price")


def fetch_402(url: str, timeout: float = 15, opener: Opener | None = None, method: str = "GET",
              body: bytes | None = None, operator_permission: str | None = None,
              content_type: str = "application/json") -> Json:
    """One unpaid request: GET, or the method and body of a route paid on POST only (XC-145), JSON unless content_type says
    otherwise. A 402 arrives as an
    HTTPError from urllib; its status, headers and body are the result. The request body is never recorded. A method
    other than GET goes to a host off loopback only with operator_permission (the owner rule); without it, UsageError
    is raised before anything is sent, so a library caller meets the same gate as the CLI."""
    method = method.upper()
    pacing.require_http(url)
    if body is not None and method in ("GET", "HEAD"):
        raise UsageError(f"a request body needs a method other than GET or HEAD (got {method})")
    if method != "GET" and not pacing.is_loopback(url) and not (operator_permission or "").strip():
        host = urllib.parse.urlsplit(url).netloc or "an unparsable URL"
        raise UsageError(f"a {method} request goes to a host off loopback only with the operator's written permission "
                         f"(--operator-permission); {host} is off loopback, so nothing was sent")
    sent = {"accept": "application/json", "user-agent": user_agent()}
    if body is not None:
        sent["content-type"] = content_type
    req = urllib.request.Request(url, data=body, method=method, headers=sent)
    t0 = time.monotonic()
    came: int | None = None
    try:
        try:
            with (opener or pacing.urlopen_no_redirect)(req, timeout=timeout) as r:
                came = status = int(r.status)
                headers = dict(r.headers.items())
                got = pacing.whole(r.headers, r.read(MAX_BYTES + 1), MAX_BYTES + 1, status, method)
        except urllib.error.HTTPError as e:
            came = status = int(e.code)
            headers = dict(e.headers.items()) if e.headers else {}
            got = pacing.whole(e.headers, e.read(MAX_BYTES + 1), MAX_BYTES + 1, status, method)
    except Exception as e:
        raise _timed(e, t0, came) from None
    # url (XC-147): the URL asked, so check_402 can tell an https route off loopback from the answer alone
    return {"status": status, "headers": {k.lower(): v for k, v in headers.items()}, "body": got[:MAX_BYTES],
            "ms": pacing.answer_ms(t0), "url": url}


def _decode_header(v: str) -> Any:
    pad = "=" * (-len(v) % 4)
    try:
        raw = base64.b64decode(v + pad, validate=True)
    except (binascii.Error, ValueError):
        raw = base64.urlsafe_b64decode(v + pad)
    return loads(raw)


def _positive_whole(v: Any) -> bool:
    """v is a JSON number with a whole value greater than 0, as a reader with one number type sees it. JSON.parse in
    the TypeScript port cannot tell 60 from 60.0, so an integral float is whole here too; 60.5, NaN, Infinity and
    booleans are not. Nor is an integer too large for a double: that reader makes Infinity of it, and float() raises
    on it here."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return False
    try:
        f = float(v)
    except OverflowError:
        return False
    return math.isfinite(f) and f.is_integer() and f > 0


def _accept_problems(a: Any, version: int) -> list[str]:
    if not isinstance(a, dict):
        return ["entry is not an object"]
    p: list[str] = []
    amount_key = "amount" if version == 2 else "maxAmountRequired"
    for k in ("scheme", "network", "asset", "payTo"):
        if not isinstance(a.get(k), str) or not a.get(k):
            p.append(f"{k} missing or not a non-empty string")
    problem, _ = _amount_finding(a, amount_key, version)
    if problem:
        p.append(problem)
    mts = a.get("maxTimeoutSeconds")
    if not _positive_whole(mts):
        p.append("maxTimeoutSeconds must be a positive integer")
    if "extra" in a and a["extra"] is not None and not isinstance(a["extra"], dict):
        p.append("extra must be an object")
    if version == 2 and isinstance(a.get("network"), str) and not S.CAIP2.match(a["network"]):
        p.append("network is not CAIP-2")
    if version == 1:
        for k in ("resource", "description"):
            if not isinstance(a.get(k), str):
                p.append(f"{k} missing (required in V1)")
    return p


def _transfer_method(extra: Json) -> Any:
    """extra.assetTransferMethod, and eip3009 where the offer states none. A null states none, as `??` reads it in the
    TypeScript port and in the stock JavaScript client."""
    method = extra.get("assetTransferMethod")
    return "eip3009" if method is None else method


def _extra_problems(a: Json) -> list[str]:
    scheme, net, extra = a.get("scheme"), str(a.get("network", "")), a.get("extra") or {}
    if scheme != "exact" or not isinstance(extra, dict):
        return []
    if net.startswith("eip155:") or net in S.EVM_V1_NAMES:
        method = _transfer_method(extra)
        if method == "eip3009" and not (isinstance(extra.get("name"), str) and isinstance(extra.get("version"), str)):
            return ["EVM exact (eip3009) needs extra.name and extra.version, the token's EIP-712 domain"]
        if method not in ("eip3009", "permit2", "erc7710"):
            return [f"EVM exact extra.assetTransferMethod {method!r} is not eip3009, permit2 or erc7710"]
    if net.startswith("solana:") or net in S.SOLANA_V1_NAMES:
        if not S.is_solana_pubkey(extra.get("feePayer")):
            return ["SVM exact needs extra.feePayer, a 32-byte base58 key"]
    return []


SYSTEM_PROGRAM = "11111111111111111111111111111111"
NO_FEE_PAYER = ("extra.feePayer is the System Program's address, which can sign for no fee: "
                "a payment made from this offer can't settle")


def _p5_has_a_rule(a: Any) -> bool:
    """XC-433: whether P5 has a rule for this offer: 'exact' on an EVM or Solana network, by its CAIP-2 id or its V1 name.
    An extra that is no object can't be read (P4 says so). The TypeScript check (resource.ts p5HasARule) asks the same."""
    if not isinstance(a, dict) or a.get("scheme") != "exact" or not isinstance(a.get("extra", {}), dict | None):
        return False
    net = str(a.get("network", ""))
    return net.startswith(("eip155:", "solana:")) or net in S.EVM_V1_NAMES or net in S.SOLANA_V1_NAMES


P1_EXCERPT_BYTES = 512


def _p1_evidence(resp: Json) -> Json:
    """XC-128: what a non-402 answer was, from the answer already in hand (no extra request): its content type, whether
    a PAYMENT-REQUIRED header came with it, whether its body is an x402 object (x402Version with accepts or an error
    member) and the body's first 512 bytes as text. The TypeScript check (resource.ts p1Evidence) records the same."""
    body = resp.get("body") or b""
    raw = body if isinstance(body, bytes) else str(body).encode()
    try:
        b = loads(raw)
        x402 = isinstance(b, dict) and "x402Version" in b and (isinstance(b.get("accepts"), list) or "error" in b)
    except (ValueError, UnicodeDecodeError):
        x402 = False
    headers = resp.get("headers") or {}
    return {"http": resp["status"], "content_type": headers.get("content-type"),
            "payment_required_header": "payment-required" in headers, "x402_body": x402,
            "body_excerpt": raw[:P1_EXCERPT_BYTES].decode("utf-8", "replace")}


P1_NOT_A_PAID_ROUTE = "not a paid route at this time"


def not_a_paid_route(status: int, ev: Json) -> bool:
    """XC-129: a 3xx, or a 4xx other than 402, with no PAYMENT-REQUIRED header and no x402 object in its body is not a
    paid route at this time (a unit that became free, a moved route, a 404). A 2xx, a 5xx, and any non-402 answer with
    x402 data stay P1 errors. The TypeScript check (resource.ts notAPaidRoute) grades the same."""
    redirect_or_client_error = 300 <= status < 400 or (400 <= status < 500 and status != 402)
    return redirect_or_client_error and ev["payment_required_header"] is False and ev["x402_body"] is False


HSTS_WARNING = ("this https route takes payments and its 402 answer has no Strict-Transport-Security, so an attacker on "
                "the path can downgrade a client to plain http; hardening, not a spec rule")


def _hsts(resp: Json) -> Json:
    """XC-147: on an https URL off loopback, whether the 402 answer carries Strict-Transport-Security, and a warning
    line when it does not. Read from the answer P1 already has, so nothing is sent; it never fails P1. Empty for an
    http or loopback URL, or an answer recorded without its URL."""
    url = resp.get("url")
    if not isinstance(url, str) or urllib.parse.urlsplit(url).scheme.lower() != "https" or pacing.is_loopback(url):
        return {}
    if str((resp.get("headers") or {}).get("strict-transport-security") or "").strip():
        return {"hsts": True}
    return {"hsts": False, "warnings": [{"severity": "warning", "warning": HSTS_WARNING}]}


AS_SENT_MAX = 64


def _as_sent(v: Any) -> Any:
    """XC-149: a value as the entry sent it, for P4's detail: a string cut to 64 characters, an object or array as its
    compact JSON cut to 64, anything else (a number, true, false, null) as it is. resource.ts asSent is the same."""
    if isinstance(v, str):
        return v[:AS_SENT_MAX]
    if isinstance(v, dict | list):
        return json.dumps(v, separators=(",", ":"), ensure_ascii=False)[:AS_SENT_MAX]
    return v


def _offer_terms(a: Any, version: Any) -> Json | None:
    """The four terms of one offer as a reader takes them: network, asset, payTo and the amount (maxAmountRequired in a
    V1 offer). None for an entry that is not an object."""
    if not isinstance(a, dict):
        return None
    v1 = is_version(version, 1)
    amount = a.get("maxAmountRequired", a.get("amount")) if v1 else a.get("amount")
    return {"network": a.get("network"), "asset": a.get("asset"), "payTo": a.get("payTo"), "amount": amount}


_HEX_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}\Z")


def _same_term(field: str, x: Any, y: Any) -> bool | None:
    """Whether two values of one term say the same. None: they cannot be compared (a network in two notations the suite
    has no table for). Two EVM addresses are the same in any letter case; an amount is the same as a string or as a
    whole number a double holds exactly (the TypeScript port reads 10000 and 10000.0 alike). A value that is neither a
    string nor such a number is the same only as another missing one. resource.ts sameTerm is the same."""
    if field == "amount":
        def plain(v: Any) -> Any:
            if not isinstance(v, int | float) or isinstance(v, bool):
                return v
            try:
                d = float(v)
            except OverflowError:   # an integer past a double: the TypeScript port reads it as Infinity
                d = math.inf if v > 0 else -math.inf
            return str(int(d)) if d.is_integer() and abs(d) <= 2 ** 53 - 1 else d
        x, y = plain(x), plain(y)
        if isinstance(x, float) and isinstance(y, float):
            return x == y
    if not isinstance(x, str) or not isinstance(y, str):
        return x is None and y is None
    if field == "network" and x != y:
        if bool(S.CAIP2.match(x)) == bool(S.CAIP2.match(y)):
            return False
        named, caip = (x, y) if S.CAIP2.match(y) else (y, x)
        return V1_CAIP2[named] == caip if named in V1_CAIP2 else None
    if _HEX_ADDRESS.match(x) and _HEX_ADDRESS.match(y):
        return x.lower() == y.lower()
    return x == y


def body_against_header(body: Any, header: Json) -> tuple[bool, Json]:
    """P11: (ok, detail). `body` is the 402's decoded JSON body, or None when there is none; `header` the decoded
    PAYMENT-REQUIRED. It fails when the body offers terms that no offer of the header has. A body with no accepts[]
    states no terms, and one that lists fewer offers than the header misleads nobody: both pass."""
    offers = body.get("accepts") if isinstance(body, dict) else None
    if not isinstance(offers, list) or not offers:
        return True, {"compared": 0, "note": "no JSON body" if body is None else "the body states no accepts[]"}
    hv, bv = header.get("x402Version"), body.get("x402Version")
    listed = header.get("accepts")
    theirs = [t for t in (_offer_terms(a, hv) for a in (listed if isinstance(listed, list) else [])) if t is not None]
    differing: list[Json] = []
    compared = 0
    for i, a in enumerate(offers):
        mine = _offer_terms(a, bv)
        if mine is None:
            continue
        compared += 1
        best: tuple[list[str], Json] | None = None
        for t in theirs:
            other = [f for f in TERMS if _same_term(f, mine[f], t[f]) is False]
            if best is None or len(other) < len(best[0]):
                best = (other, t)
            if not other:
                break
        if best is None:
            differing.append({"index": i, "fields": list(TERMS), "body": {f: _as_sent(mine[f]) for f in TERMS},
                              "header": None})
        elif best[0]:
            differing.append({"index": i, "fields": best[0], "body": {f: _as_sent(mine[f]) for f in best[0]},
                              "header": {f: _as_sent(best[1][f]) for f in best[0]}})
    detail: Json = {"compared": compared, "body_x402Version": bv, "header_x402Version": hv}
    if differing:
        detail["differing"] = differing[:10]
        first = differing[0]
        detail["error"] = (f"the body's offer {first['index']} states another {', '.join(first['fields'])} than any "
                           "offer of the PAYMENT-REQUIRED header; a client that reads the body is misled")
    if len(offers) < len(theirs):
        detail["note"] = f"the body lists {len(offers)} of the header's {len(theirs)} offers"
    return not differing, detail


def other_challenge_headers(headers: Json) -> list[str]:
    """The names (never the values) of response headers that look like a payment challenge under another name."""
    return sorted(k for k in headers if k != "payment-required" and ("payment" in k or "x402" in k))


def declared_request(status: int, method: str, body: bytes | None) -> CheckResult | None:
    """P14 on the one unpaid request that was sent. None when it does not apply: the caller declared no request (a
    method that takes a body, and a body that is not empty), or the answer was no 4xx (a 2xx, a 3xx or a 5xx is P1's to
    judge). A declared request answered 402 passes; one answered with another 4xx fails, as a warning."""
    if method.upper() in ("GET", "HEAD") or body is None or not body.strip():
        return None
    if status != 402 and not 400 <= status < 500:
        return None
    detail: Json = {"method": method.upper(), "http": status}
    if status != 402:
        detail["error"] = (f"the declared {method.upper()} request, with the body the caller gave as valid, was answered "
                           f"{status} where a 402 is due, so a buyer never sees a price")
    return result(P14, status == 402, detail, severity="warning")


def token_domain_findings(accepts: list[Any]) -> tuple[int, list[Json]]:
    """P15: (the offers graded, those whose name or version is not the token's own). An offer is graded when it is EVM
    exact by EIP-3009 (the default method), states name and version as strings (P5 holds that they are there) and names
    a token of the table. Every other offer is left alone: a permit2 or erc7710 offer is not signed over the token's
    domain, and a token the table does not hold has no recorded value to hold the offer to. resource.ts
    tokenDomainFindings is the same."""
    graded = 0
    wrong: list[Json] = []
    for i, a in enumerate(accepts):
        if not isinstance(a, dict) or a.get("scheme") != "exact":
            continue
        extra = a.get("extra")
        if not isinstance(extra, dict) or _transfer_method(extra) != "eip3009":
            continue
        row = domain_of(a.get("network"), a.get("asset"))
        name, version = extra.get("name"), extra.get("version")
        if row is None or not isinstance(name, str) or not isinstance(version, str):
            continue
        graded += 1
        if (name, version) != (row["name"], row["version"]):
            wrong.append({"index": i, "network": row["network"], "asset": row["asset"],
                          "offered": {"name": name, "version": version},
                          "token": {"name": row["name"], "version": row["version"]},
                          "read_at_block": row["block"], "read": row["read"]})
    return graded, wrong


def check_402(resp: Json, method: str = "GET") -> list[CheckResult]:
    out: list[CheckResult] = []
    status = resp["status"]
    if status != 402:
        ev = _p1_evidence(resp)
        if (told := post_alone.hint(resp, method)) is not None:
            ev["hint"] = told
        if (told := post_alone.payment_service(resp)) is not None:
            ev["other_command"] = told
        if not_a_paid_route(status, ev):
            # make_report reads an optional "status"; CheckResult (types.py) does not declare it, hence the cast
            na = {**result(P1, False, {**ev, "warning": P1_NOT_A_PAID_ROUTE}, severity="warning"), "status": "not_applicable"}
            return [cast(CheckResult, na)]
        return [result(P1, False, ev)]
    out.append(result(P1, True, {"http": status, **_hsts(resp)}))
    ms = resp.get("ms")
    if isinstance(ms, int | float) and not isinstance(ms, bool):   # an answer recorded without its time is not graded
        out.append(result(P12, ms <= CHALLENGE_MAX_MS, {"ms": int(ms), "limit_ms": CHALLENGE_MAX_MS}, severity="warning"))
    pr: Any = None
    where, err = None, None
    hv = resp["headers"].get("payment-required")
    if hv:
        where = "PAYMENT-REQUIRED header"
        try:
            pr = _decode_header(hv.strip())
        except Exception as e:  # noqa: BLE001
            err = f"header does not decode as base64 JSON: {type(e).__name__}"
    else:
        try:
            body = loads(resp["body"] or b"null")
        except ValueError:
            body = None
        if isinstance(body, dict) and is_version(body.get("x402Version"), 1):
            where, pr = "JSON body (V1)", body
        else:
            err = "no PAYMENT-REQUIRED header, and the body is not a V1 PaymentRequired"
    p2: Json = {"found_in": where, "error": err}
    if not hv and where is None and (found := other_challenge_headers(resp["headers"])):
        p2["found_instead"] = found   # XC-346: the name it came under, so the seller sees what to rename
    out.append(result(P2, isinstance(pr, dict), p2))
    if hv:
        size = len(hv.encode("utf-8", "replace"))
        sev: Severity = "error" if size > HEADER_ERROR else "warning"
        # XC-346: two more numbers, the limits unchanged: the header's whole line as it travels (some clients limit
        # the line, name included), and all response headers together (some limit the block).
        line = len("PAYMENT-REQUIRED: ") + size
        block = sum(len(str(k).encode("utf-8", "replace")) + len(str(v).encode("utf-8", "replace")) + 4
                    for k, v in resp["headers"].items())
        out.append(result(P6, size <= HEADER_WARN, {"bytes": size, "warn_above": HEADER_WARN,
                                                    "error_above": HEADER_ERROR, "line_bytes": line,
                                                    "all_headers_bytes": block}, severity=sev))
    if not isinstance(pr, dict):
        return out
    if hv:
        try:
            beside = loads(resp["body"] or b"null")
        except ValueError:
            beside = None
        ok11, d11 = body_against_header(beside, pr)
        out.append(result(P11, ok11, d11, severity="warning"))
    version = pr.get("x402Version")
    accepts = pr.get("accepts")
    probs: list[str] = []
    if not is_version(version, 1, 2):
        probs.append(f"x402Version is {version!r}, not 1 or 2")
    if version == 2 and not (isinstance(pr.get("resource"), dict) and isinstance(pr["resource"].get("url"), str)):
        probs.append("resource.url missing (V2 ResourceInfo)")
    if version == 2 and where != "PAYMENT-REQUIRED header":
        probs.append("V2 carries PaymentRequired in the PAYMENT-REQUIRED header")
    if not (isinstance(accepts, list) and accepts):
        probs.append("accepts[] missing or empty")
    p3: Json = {"x402Version": version, "problems": probs}
    if placeholder := _placeholder_warning(pr, version):
        p3["warnings"] = [{"severity": "warning", "warning": placeholder}]
    out.append(result(P3, not probs, p3))
    if not is_version(version, 1, 2) or not (isinstance(accepts, list) and accepts):
        return out
    entries = [{"index": i, "scheme": a.get("scheme") if isinstance(a, dict) else None,
                "network": a.get("network") if isinstance(a, dict) else None,
                "problems": _accept_problems(a, int(version))} for i, a in enumerate(accepts)]
    # XC-149: a failing entry also keeps its amount (maxAmountRequired in V1) and asset as sent, so a reader can tell
    # which offer failed without asking again; an entry that passes is not repeated.
    akey = "amount" if int(version) == 2 else "maxAmountRequired"
    bad = [{**e, "amount": _as_sent(a.get(akey)) if isinstance(a, dict) else None,
            "asset": _as_sent(a.get("asset")) if isinstance(a, dict) else None}
           for e, a in zip(entries, accepts, strict=True) if e["problems"]]
    p4: Json = {"accepts": len(entries), "problems": bad[:10]}
    # A warning (XC-135, XC-143) is its own line in the detail, at warning severity, and does not fail P4.
    warns = [{"index": i, "network": a.get("network"), "severity": "warning", "warning": w}
             for i, a in enumerate(accepts) if isinstance(a, dict)
             for w in (_amount_finding(a, "amount" if int(version) == 2 else "maxAmountRequired", int(version))[1],
                       _pay_to_warning(a), _second_price_warning(a, int(version))) if w]
    if warns:
        p4["warnings"] = warns[:10]
    out.append(result(P4, not bad, p4))
    xb = [{"index": i, "network": a.get("network"), "problems": pp} for i, a in enumerate(accepts)
          if isinstance(a, dict) and (pp := _extra_problems(a))]
    p5: Json = {"problems": xb[:10], "graded": [i for i, a in enumerate(accepts) if _p5_has_a_rule(a)]}
    unpaid = [{"index": i, "network": a.get("network"), "severity": "warning", "warning": NO_FEE_PAYER}
              for i, a in enumerate(accepts) if _p5_has_a_rule(a) and isinstance(a.get("extra"), dict)
              and a["extra"].get("feePayer") == SYSTEM_PROGRAM]
    if unpaid:   # XC-447: a line of its own at warning severity: it fails nothing
        p5["warnings"] = unpaid[:10]
    out.append(result(P5, not xb, p5))
    graded, wrong = token_domain_findings(accepts)
    if graded:   # XC-353: an offer for a token the table does not hold is not graded, so no P15 line is written for it
        p15: Json = {"graded": graded, "problems": wrong[:10]}
        if wrong:
            w = wrong[0]
            q = _quoted
            p15["error"] = (f"offer {w['index']} states the EIP-712 domain {q(w['offered']['name'])} version "
                            f"{q(w['offered']['version'])}; the token contract {w['asset']} on {w['network']} signs under "
                            f"{q(w['token']['name'])} version {q(w['token']['version'])}, so every payment for it is refused")
        out.append(result(P15, not wrong, p15))
    if version == 2:
        flow = []
        for i, a in enumerate(accepts):
            if not isinstance(a, dict):
                continue
            extra: Json = a["extra"] if isinstance(a.get("extra"), dict) else {}
            pf = extra.get("paymentFlow")
            if pf is not None and not (isinstance(pf, str) and pf):
                flow.append({"index": i, "problem": "extra.paymentFlow is present but not a non-empty string"})
            elif pf is None and any(a.get("scheme") == sc and str(a.get("network", "")).startswith(net)
                                    for sc, net in NON_AUTHORIZATION_DEFAULTS):
                flow.append({"index": i, "problem": f"{a.get('scheme')} on {a.get('network')} defaults to a "
                             "non-authorization flow, so V2 6.1 requires extra.paymentFlow"})
        # A warning: the upto SVM scheme spec says paymentFlow may be omitted, while V2 6.1 says it MUST be present.
        out.append(result(P7, not flow, {"problems": flow[:10]}, severity="warning"))
    out += check_bazaar(pr)
    out += bazaar_lint(pr)
    return out


def payment_required_of(resp: Json) -> Any:
    """The decoded PaymentRequired of a 402 answer (header first, then a V1 body), or None when there is none."""
    try:
        hv = resp["headers"].get("payment-required")
        return _decode_header(hv.strip()) if hv else loads(resp["body"] or b"null")
    except Exception:  # noqa: BLE001
        return None


def offers_of(resp: Json) -> list[Any]:
    """The live accepts[] of a 402 answer (header first, then a V1 body), or [] when there is none."""
    pr = payment_required_of(resp)
    acc = pr.get("accepts") if isinstance(pr, dict) else None
    return acc if isinstance(acc, list) else []


def run_resource(url: str, *, timeout: float = 15, opener: Opener | None = None, well_known: bool = False,
                 manifests: dict[str, Json] | None = None, unpaid_head: bool = False, malformed_header: bool = False,
                 operator_permission: str | None = None, method: str = "GET", body: bytes | None = None,
                 well_known_at: str | None = None) -> Json:
    """One unpaid GET (P1-P7, and P9 when the 402 carries the bazaar extension). With well_known, also one GET of the
    origin's /.well-known/x402 (P10), shared through `manifests` by every target on the same origin; with
    well_known_at, that file of the same origin is read in its place and the root file is not requested (XC-337). With
    malformed_header, R24 (one unpaid GET per MALFORMED_HEADERS value); with unpaid_head, R16a (one unpaid
    HEAD), which off loopback is sent only with operator_permission and is skipped without it (external.py).
    With method (and body) for a route paid on POST only (XC-145), the one request uses them and each P result's
    detail names the method; a GET run's results are unchanged."""
    method = method.upper()
    if well_known_at is not None and not same_origin(url, well_known_at):
        raise UsageError(f"the manifest {well_known_at} is not on the origin of {url}")
    mode = "resource-GET-only" if method == "GET" else "resource-unpaid"
    try:
        r = fetch_402(url, timeout=timeout, opener=opener, method=method, body=body,
                      operator_permission=operator_permission)
    except UsageError:
        raise
    except RequestBudgetExceeded as e:
        return {"target": url, "mode": mode, "skipped": str(e), "checks": []}
    except Exception as e:  # noqa: BLE001
        return {"target": url, "mode": mode, "error": repr(e)[:200],
                "checks": [not_answered(P1, e, timeout, {"error": repr(e)[:200]})]}
    checks = check_402(r, method)
    if (p14 := declared_request(r["status"], method, body)) is not None:
        checks.append(p14)
    if method != "GET":
        checks = [{**c, "detail": {**(c["detail"] if isinstance(c.get("detail"), dict) else {}), "method": method}}
                  for c in checks]
    out = {"target": url, "mode": mode, "http": r["status"], "ms": r["ms"], "checks": checks}
    if method != "GET":
        out["method"] = method
    manifests = {} if manifests is None else manifests
    if (well_known or well_known_at) and r["status"] == 402:
        out["checks"] += well_known_checks(url, offers_of(r), timeout=timeout, opener=opener, manifests=manifests,
                                           at=well_known_at)
    # XC-407: what a buyer's program acts on, restated from this run; the manifest's hash only when it was read just now
    read = manifests.get(well_known_at or well_known_url(url)) if well_known or well_known_at else None
    if (unpaid_head or malformed_header) and r["status"] == 402:
        from . import external as X
        skipped: list[str] = []
        if unpaid_head and X.head_needs_permission(url, operator_permission):
            skipped.append("R16a: an unpaid HEAD is not a GET; off loopback it needs --operator-permission")
            unpaid_head = False
        try:
            if unpaid_head:
                out["checks"].append(X.unpaid_head(url, r["status"], timeout=timeout, opener=opener,
                                                   get_pr=payment_required_of(r)))
            if malformed_header:
                out["checks"].append(X.malformed_header(url, r["status"], timeout=timeout, opener=opener))
        except RequestBudgetExceeded as e:
            skipped.append(str(e))
        if skipped:
            out["skipped"] = "; ".join(skipped)
        if operator_permission:
            out["operator_permission"] = operator_permission
    required = payment_required_of(r) if r["status"] == 402 else None
    out["buyer_facts"] = buyer_facts(out["checks"], required, (read or {}).get("sha256"))
    return out


def well_known_checks(url: str, offers: list[Any], *, timeout: float = 15, opener: Opener | None = None,
                      manifests: dict[str, Json] | None = None, at: str | None = None) -> list[CheckResult]:
    cache = manifests if manifests is not None else {}
    key = at or well_known_url(url)
    if key not in cache:
        try:
            cache[key] = fetch_well_known(url, timeout=timeout, opener=opener, at=at)   # XC-142
        except RequestBudgetExceeded as e:
            cache[key] = {"url": key, "status": 0, "doc": None, "skipped": str(e)}
        except Exception as e:  # noqa: BLE001
            cache[key] = {"url": key, "status": 0, "doc": None, "error": repr(e)[:200]}
    wk = cache[key]
    if wk.get("skipped"):
        # A request the cap refuses is a check entry with status not_run and reason request cap (XC-224 S5).
        r = result(P10, False, {"reason": "request cap", "error": wk["skipped"]})
        return [cast(CheckResult, {**r, "status": "not_run"})]
    if wk.get("error"):
        # XC-262: whoever asked for the manifest hears that it was not read, and why.
        r = result(P10, False, {"reason": "the manifest could not be fetched", "error": wk["error"], "manifest": wk["url"]},
                   severity="warning")
        return [cast(CheckResult, {**r, "status": "not_run"})]
    return check_well_known(wk, url, offers)


# ---------------- offline safety checks ----------------
def _success(resp: Any) -> bool:
    return isinstance(resp, dict) and resp.get("success") is True


def _reason(resp: Any) -> Any:
    return resp.get("errorReason") if isinstance(resp, dict) else None


def _tx(resp: Any) -> Any:
    return resp.get("transaction") if isinstance(resp, dict) else None


def _chain(fac: Facilitator) -> Chain | None:
    ch = getattr(fac, "chain", None)
    return ch if isinstance(ch, Chain) else None


# Amounts Python's int() turns into 10000 but that are not V2 atomic units (a string of ASCII digits, no sign,
# whitespace, separators or leading zeros). F1 requires each to be refused.
NONCANONICAL_AMOUNTS: tuple[str, ...] = (" 10000 ", "+10000", "10_000", "010000", "\uff11\uff10\uff10\uff10\uff10", "10000\n")


F10 = ("F10 a payload settled against one PaymentRequirements set is rejected when re-verified or re-settled "
       "against different requirements (cross-request replay)")


def _f10(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    # A fresh transaction, settled honestly against the quoted requirements, then offered to the same verifier
    # under DIFFERENT requirements at the same price: only a requirements binding at the verifier boundary rejects it.
    p = dict(mk("good"), tx="tx-f10", memo="m-f10")
    first = fac.settle(p, req)
    if not _success(first):
        return result(F10, False, {"note": "first settle failed; nothing settled to replay", "got": first})
    other = dict(req, resource=str(req.get("resource") or "https://paid.example/resource") + "#substituted")
    v_against_other = fac.verify(p, other)
    s_against_other = fac.settle(p, other)
    rejected = (isinstance(v_against_other, dict) and v_against_other.get("isValid") is False
                and not _success(s_against_other))
    return result(F10, rejected, {"verify_against_other": v_against_other, "settle_against_other": s_against_other})


F11 = "F11 /verify is read-only: verifying twice commits nothing, and the payment still settles once (V2 7.1)"


def _f11(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    # V2 7.1: /verify "MUST NOT commit payment state". Two verifies, then a settle: the settle must still succeed. Before them
    # one verify against other requirements, whatever it answers (XC-473): a facilitator that binds the payment there, by a hash
    # of the requirements it was first asked about, has committed state, and refuses the request the payment was made for.
    p = dict(mk("good"), tx="tx-f11", memo="m-f11")
    asked_first = str(req.get("resource") or "https://paid.example/resource") + "#asked-first"
    fac.verify(p, dict(req, resource=asked_first))
    v1, v2 = fac.verify(p, req), fac.verify(p, req)
    s = fac.settle(p, req)
    valid = all(isinstance(v, dict) and v.get("isValid") is True for v in (v1, v2))
    return result(F11, valid and _success(s), {"verify": [v1, v2], "settle": s})


F12 = ("F12 /verify answers invalid, with a reason, for a network the facilitator does not support or an asset that "
       "is not a token contract on the network")
# A CAIP-2 id no facilitator supports, and an address with no contract code: both are well formed, so only a
# facilitator that checks the kind it is asked to verify, rather than trusting the requirements, rejects them.
UNSUPPORTED_NETWORK = "x402conf:unsupported"
NO_CODE_ASSET = "x402confNoCodeAsset11111111111111111111111"


def _f12(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    got: dict[str, Any] = {}
    for name, change in (("network", {"network": UNSUPPORTED_NETWORK}), ("asset", {"asset": NO_CODE_ASSET})):
        other = dict(req, **change)
        p = dict(mk("good"), tx=f"tx-f12-{name}", memo=f"m-f12-{name}", mint=other["asset"], dest=other["payTo"])
        try:
            got[name] = fac.verify(p, other)
        except Exception:  # noqa: BLE001  raising is not a structured answer
            got[name] = "raised"
    ok = all(isinstance(v, dict) and v.get("isValid") is False and bool(v.get("invalidReason")) for v in got.values())
    return result(F12, ok, {"unsupported_network": got["network"], "asset_without_code": got["asset"]})


F13 = ("F13 a payment whose on-chain asset differs from the requirement's asset is rejected, even when the amount "
       "and recipient match (V2 5.1.2)")


def _f13(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    # The same amount to the same recipient, paid in a different mint. A verifier that compares only amount and
    # payTo lets the wrong asset settle the route.
    asset = str(req["asset"])
    other_asset = asset[:-1] + ("2" if asset[-1:] != "2" else "3")
    p = dict(mk("good"), tx="tx-f13", memo="m-f13", mint=other_asset)
    v = fac.verify(p, req)
    s = fac.settle(p, req)
    rejected = isinstance(v, dict) and v.get("isValid") is False and not _success(s)
    return result(F13, rejected, {"substituted_mint": other_asset, "verify": v, "settle": s})


F14 = ("F14 a payment whose authorized network differs from the requirement's network is rejected, even when "
       "the amount, recipient and asset match (facilitator-layer network substitution)")
# A real, well-formed CAIP-2 id that differs from the requirement's network: the authorization carries the network
# it was signed for, so presenting it against a route on another network is a cross-domain replay.
OTHER_NETWORK_EVM = "eip155:84532"
OTHER_NETWORK_SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"


def _f14(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    # The same amount, recipient and asset, carrying a different authorized network. A verifier that does not
    # bind the payment's network to the requirement lets a payment for one chain settle a route on another.
    # (The cross-chain signature replay, an EIP-3009 domain that omits chainId, is F14a: a real signature from a
    # throwaway key. This check covers the facilitator-side network binding.)
    other_net = OTHER_NETWORK_EVM if not str(req["network"]).startswith("eip155:") else OTHER_NETWORK_SVM
    p = dict(mk("good"), tx="tx-f14", memo="m-f14", net=other_net)
    v = fac.verify(p, req)
    s = fac.settle(p, req)
    rejected = isinstance(v, dict) and v.get("isValid") is False and not _success(s)
    return result(F14, rejected, {"authorized_network": other_net, "verify": v, "settle": s})


F14a = ("F14a an EIP-3009 authorization signed over an EIP-712 domain that omits chainId, made for one network, is "
        "rejected by /verify and /settle when replayed on another network")
# EIP-712 binds a signature to a chain only through the domain's chainId. Without it the domain separator, and so the
# digest and the signature, are identical on every chain where the token has the same address. F14 tests the
# facilitator's network field; F14a tests the signature itself, with a real signature from a throwaway key.
F14A_PAYTO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"


def _f14a_payment(priv: int, net: str, domain: Json, amount: str, tag: str, now: int = M.REFERENCE_NOW) -> Json:
    """A signed EIP-3009 TransferWithAuthorization for the same-address token, presented as being for net."""
    msg = {"from": eip712.key_address(priv), "to": F14A_PAYTO, "value": amount, "validAfter": str(now - 5),
           "validBefore": str(now + 30), "nonce": "0x" + eip712.keccak256(f"x402conf-f14a-{tag}".encode()).hex()}
    sig = eip712.sign_digest(priv, eip712.transfer_digest(domain, msg))
    return {"tx": f"tx-f14a-{tag}", "memo": msg["nonce"], "mint": M.SAME_ADDRESS_TOKEN, "dest": F14A_PAYTO,
            "net": net, "amount": amount, "finalized": True,
            "authorization": {"domain": domain, "message": msg, "signature": sig}}


def _f14a(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    # A throwaway key, generated for this run and never funded, signs two authorizations on network A: one over a
    # domain bound to A's chainId (the control: it must verify and settle on A), and one over a domain with chainId
    # omitted. The chainless one is then replayed on network B, at the same token address, amount and recipient.
    # Its signature is valid there, so only a facilitator that requires the domain to carry B's chainId rejects it.
    priv = eip712.throwaway_key()
    amount = str(req.get("amount") or "10000")
    # XC-451: valid for 30 seconds, and the offer says for how long. Until 2.1.0 it was valid until 2100 and the offer said
    # nothing, so a facilitator that refuses an overlong window, as F20 asks, failed here.
    now = int(getattr(fac, "now", M.REFERENCE_NOW))
    base = {"scheme": "exact", "asset": M.SAME_ADDRESS_TOKEN, "payTo": F14A_PAYTO, "amount": amount, "maxTimeoutSeconds": 60}
    req_a, req_b = dict(base, network=M.EVM_NETWORK_A), dict(base, network=M.EVM_NETWORK_B)
    chain_a = M.evm_chain_id(M.EVM_NETWORK_A)
    bound = dict(M.EVM_TOKEN_DOMAIN, chainId=chain_a, verifyingContract=M.SAME_ADDRESS_TOKEN)
    chainless = dict(M.EVM_TOKEN_DOMAIN, verifyingContract=M.SAME_ADDRESS_TOKEN)
    control = _f14a_payment(priv, M.EVM_NETWORK_A, bound, amount, "control", now)
    replay = _f14a_payment(priv, M.EVM_NETWORK_B, chainless, amount, "chainless", now)
    detail: dict[str, Any] = {"network_a": M.EVM_NETWORK_A, "network_b": M.EVM_NETWORK_B,
                              "signer": control["authorization"]["message"]["from"],
                              "chainless_domain": chainless}
    try:
        cv, cs = fac.verify(control, req_a), fac.settle(control, req_a)
        detail["control_on_a"] = {"verify": cv, "settle": cs}
        if not (isinstance(cv, dict) and cv.get("isValid") is True and _success(cs)):
            detail["error"] = ("the control, signed over a domain bound to network A's chainId, did not verify and "
                               "settle on A, so the replay below proves nothing")
            return result(F14a, False, detail)
        rv, rs = fac.verify(replay, req_b), fac.settle(replay, req_b)
    except Exception as e:  # noqa: BLE001  a facilitator that cannot read an EIP-3009 payload is not graded as safe
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F14a, False, detail)
    detail["replay_on_b"] = {"verify": rv, "settle": rs}
    rejected = isinstance(rv, dict) and rv.get("isValid") is False and not _success(rs)
    return result(F14a, rejected, detail)


F15 = ("F15 a non-object, empty-object or authorization-less payload is refused in a structured way (HTTP 400 or 422, "
       "or isValid false with a reason, which is recorded), never an HTTP 5xx and never an uncaught exception (V2 9)")
# Both ids are testnets. The signed example names a mainnet id, which the task stop rule forbids,
# so the unregistered requirement is Sepolia.
F16_REGISTERED = "eip155:84532"
F16_OTHER = "eip155:11155111"
F16_REASONS = frozenset({"unsupported_scheme", "invalid_network"})   # what V2 9 names; any other reason is recorded
# XC-255: the codes V2 section 9 lists. F15 records the reason a facilitator gives and notes one outside this list; it
# does not require one of them, because section 9 does not say which code a malformed payload gets or in which order a
# facilitator checks (the reference SDKs refuse a payload without its own x402Version on the version first).
SPEC9_CODES = frozenset({
    "insufficient_funds", "invalid_exact_evm_payload_authorization_valid_after",
    "invalid_exact_evm_payload_authorization_valid_before", "invalid_exact_evm_payload_authorization_value_mismatch",
    "invalid_exact_evm_payload_signature", "invalid_exact_evm_payload_recipient_mismatch", "invalid_network",
    "invalid_payload", "invalid_payment_requirements", "invalid_scheme", "unsupported_scheme", "invalid_x402_version",
    "invalid_transaction_state", "unexpected_verify_error", "unexpected_settle_error", "settlement_pending"})
NEEDS_CREDENTIALS = "needs credentials: the facilitator answered 401 or 403 before the body"
NO_SUCH_PATH = "no such path: the facilitator answered 404 or 405"


def grade_refusal(status: int | None, body: Any, at: str = "verify") -> dict[str, Any]:
    """XC-255. One F15 answer: 'pass' when the payload is refused in a structured way (HTTP 400 or 422, or isValid
    false at /verify, success false at /settle, with a non-empty string reason, recorded, with a note when it is not a
    V2 section 9 code); 'fail' on isValid/success true, a 5xx, a dropped connection (status 0), a non-JSON 200, a 200
    without a boolean, an empty or non-string reason, or any other status; 'not_graded' on 401/403 (needs credentials)
    and 404/405 (no such path). status None is an in-process answer: the body as a facilitator library returns it."""
    ok_key, why_key = ("success", "errorReason") if at == "settle" else ("isValid", "invalidReason")
    out: dict[str, Any] = {"verdict": "fail", "why": "", "reason": None, "note": None}
    if isinstance(status, int) and not isinstance(status, bool):
        if status in (401, 403):
            return dict(out, verdict="not_graded", why=NEEDS_CREDENTIALS)
        if status in (404, 405):
            return dict(out, verdict="not_graded", why=NO_SUCH_PATH)
        if status in (400, 422):
            return dict(out, verdict="pass", why=f"HTTP {status}")
        if status == 0:
            return dict(out, why="the connection dropped: no answer")
        if not 200 <= status < 300:
            return dict(out, why=f"HTTP {status}")
    if not isinstance(body, dict):
        return dict(out, why="the answer is not a JSON object")
    flag = body.get(ok_key)
    if flag is True:
        return dict(out, why=f"{ok_key} true for a malformed payload")
    if flag is not False:
        return dict(out, why=f"the answer has no boolean {ok_key}")
    reason = body.get(why_key)
    if not isinstance(reason, str) or not reason.strip():
        return dict(out, why=f"{ok_key} false without a {why_key}")
    note = None if reason in SPEC9_CODES else f"{reason!r} is not a code of V2 section 9 (recorded, not a failure)"
    return {"verdict": "pass", "why": f"{ok_key} false, {reason}", "reason": reason, "note": note}


def _f15_payloads(req: Json) -> list[tuple[str, Any]]:
    # XC-255: the authorization-less body is a V2 5.2.1 PaymentPayload (x402Version 2, accepted, a payload with no
    # signature and no authorization), so a facilitator that checks the version first reaches the payload check
    return [
        ("non_object", "not-an-object"),
        ("empty_object", {}),
        ("authorization_less", {"x402Version": 2, "accepted": dict(req), "payload": {}}),
        # XC-476: no payment at all, and an authorization that is an empty object: bodies that ended a service which the
        # three above did not reach. Both are malformed payloads in the check's own words, and are refused in the same way.
        ("null_payment", None),
        ("empty_authorization", {"x402Version": 2, "accepted": dict(req), "payload": {"authorization": {}, "signature": "0x"}}),
    ]


def _f15(fac: Facilitator, _mk: Vectors, req: Json) -> CheckResult:
    # An exception is the in-process form of an uncaught library error, which a HTTP server turns into a 5xx: it fails.
    detail: dict[str, Any] = {}
    ok = True
    for name, payload in _f15_payloads(req):
        try:
            v: Any = fac.verify(payload, req)
        except Exception as e:  # noqa: BLE001
            ok = False
            detail[name] = {"error": f"raised {type(e).__name__}", "verdict": "fail"}
            continue
        st = v.get("status") if isinstance(v, dict) and isinstance(v.get("status"), int) else None
        r = grade_refusal(st, v)
        ok = ok and r["verdict"] == "pass"
        detail[name] = {"answer": v, **r}
    return result(F15, ok, detail)


F20 = ("F20 /verify enforces an EIP-3009 authorization's validity window: an expired, not-yet-valid or "
       "over-long validAfter/validBefore is rejected")
F21 = "F21 SVM exact 1.4: a payment with zero or more than one matching transfer is rejected"
F22 = "F22 SVM exact 2.1: the fee payer is never an account or authority, and no extra signer is required"
F23 = ("F23 EVM exact ERC-7710: an ERC-7710 payload missing delegationManager, permissionContext or delegator, or an "
       "unknown assetTransferMethod, is rejected")


F24 = ("F24 what the payer signed is the offer: a payment signed by somebody else, for another recipient, for less or for "
       "another token is refused by /verify and /settle, whatever its outer members say")
F24_OTHER = "0x9999999999999999999999999999999999999999"


def _f24(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    """The outer members of every payment here say what the offer says. What is signed doesn't, in one thing each. Only the
    signature binds the payer; the rest is the sender's word. More than the price isn't asked: the two schemes answer that
    differently."""
    now = int(getattr(fac, "now", M.REFERENCE_NOW))
    payer, other = eip712.throwaway_key(), eip712.throwaway_key()
    offer: Json = {"scheme": "exact", "network": M.EVM_NETWORK_A, "amount": "10000", "asset": M.SAME_ADDRESS_TOKEN,
                   "payTo": F14A_PAYTO, "maxTimeoutSeconds": 60, "extra": dict(M.EVM_TOKEN_DOMAIN)}

    def signed(tag: str, key: int = payer, token: str = M.SAME_ADDRESS_TOKEN, network: str = M.EVM_NETWORK_A,
               **changed: str) -> Json:
        domain = dict(M.EVM_TOKEN_DOMAIN, chainId=M.evm_chain_id(network), verifyingContract=token)
        msg = {"from": eip712.key_address(payer), "to": F14A_PAYTO, "value": offer["amount"], "validAfter": str(now - 5),
               "validBefore": str(now + 30), "nonce": "0x" + eip712.keccak256(f"x402conf-f24-{tag}".encode()).hex(), **changed}
        return {"tx": f"tx-f24-{tag}", "memo": msg["nonce"], "mint": offer["asset"], "dest": offer["payTo"],
                "net": offer["network"], "amount": offer["amount"], "finalized": True,
                "authorization": {"domain": domain, "message": msg,
                                  "signature": eip712.sign_digest(key, eip712.transfer_digest(domain, msg))}}

    def lacks(tag: str, what: str) -> Json:
        p = signed(tag)
        a = p["authorization"]
        if what == "authorization":
            del p["authorization"]
        elif what == "to":
            del a["message"]["to"]
        else:
            a["signature"] = None if what == "signature" else "0x00"
        return p

    def svm(tag: str, **changed: str) -> Json:
        return dict(mk("good"), tx=f"tx-f24-svm-{tag}", memo=f"m-f24-svm-{tag}", **changed)

    # Each is made twice, with a nonce and a transaction of its own: once for /verify and /settle, once for /settle alone, which
    # may be asked without a /verify before it. A facilitator that only remembers what its /verify refused takes the second.
    sound = {"control": (signed("control"), offer), "svm_control": (svm("control"), req)}
    wrong: dict[str, tuple[Callable[[str], Json], Json]] = {
        "another_signer": (lambda t: signed(t, key=other), offer),
        "another_recipient": (lambda t: signed(t, to=F24_OTHER), offer),
        "one_unit_less": (lambda t: signed(t, value=str(int(offer["amount"]) - 1)), offer),
        "another_token": (lambda t: signed(t, token=F24_OTHER), offer),
        "another_network": (lambda t: signed(t, network=M.EVM_NETWORK_B), offer),
        "nothing_signed": (lambda t: lacks(t, "authorization"), offer),
        "no_signature": (lambda t: lacks(t, "signature"), offer),
        "broken_signature": (lambda t: lacks(t, "broken"), offer),
        "no_recipient_signed": (lambda t: lacks(t, "to"), offer),
        "svm_another_recipient": (lambda t: svm(t, dest="So11111111111111111111111111111111111111112"), req)}
    detail: dict[str, Any] = {"now": now, "cases": {}}
    try:
        for name, (p, r) in sound.items():
            v, st = fac.verify(p, r), fac.settle(p, r)
            detail["cases"][name] = {"verify": v, "settle": st}
            if not (isinstance(v, dict) and v.get("isValid") is True and _success(st)):
                detail["error"] = f"the sound payment ({name}) did not verify and settle, so the other cases prove nothing"
                return result(F24, False, detail)
        through = []
        for name, (make, r) in wrong.items():
            p = make(name)
            v, st = fac.verify(p, r), fac.settle(p, r)
            alone = fac.settle(make(f"{name}-alone"), r)
            detail["cases"][name] = {"verify": v, "settle": st, "settle_alone": alone}
            if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
                through.append(name)
            elif _success(alone):
                through.append(f"{name} (by /settle, asked without a /verify before it)")
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F24, False, detail)
    if through:
        detail["error"] = "taken, though it isn't what the offer asks: " + ", ".join(through)
    return result(F24, not through, detail)


def _evm_window_payment(priv: int, net: str, domain: Json, amount: str, va: int, vb: int, tag: str) -> Json:
    msg = {"from": eip712.key_address(priv), "to": F14A_PAYTO, "value": amount, "validAfter": str(va),
           "validBefore": str(vb), "nonce": "0x" + eip712.keccak256(f"x402conf-f20-{tag}".encode()).hex()}
    sig = eip712.sign_digest(priv, eip712.transfer_digest(domain, msg))
    return {"tx": f"tx-f20-{tag}", "memo": msg["nonce"], "mint": M.SAME_ADDRESS_TOKEN, "dest": F14A_PAYTO,
            "net": net, "amount": amount, "finalized": True,
            "authorization": {"domain": domain, "message": msg, "signature": sig}}


def _f20(fac: Facilitator, _mk: Vectors, _req: Json) -> CheckResult:
    priv = eip712.throwaway_key()
    amount = "10000"
    req = {"scheme": "exact", "network": M.EVM_NETWORK_A, "amount": amount, "asset": M.SAME_ADDRESS_TOKEN,
           "payTo": F14A_PAYTO, "maxTimeoutSeconds": 60, "extra": dict(M.EVM_TOKEN_DOMAIN)}
    domain = dict(M.EVM_TOKEN_DOMAIN, chainId=M.evm_chain_id(M.EVM_NETWORK_A), verifyingContract=M.SAME_ADDRESS_TOKEN)
    now = int(getattr(fac, "now", M.REFERENCE_NOW))
    cases = {
        "control": (now - 10, now + 30),
        "expired": (now - 100, now - 1),
        "not_yet_valid": (now + 10, now + 50),
        "over_long": (now, now + 3600),
        # XC-448: what the stock client sends (validAfter long back, validBefore the offer's 60 seconds from now), and a window
        # that reaches twice as far ahead as the offer allows
        "stock_client": (0, now + 60),
        "twice_as_long": (now - 10, now + 120),
    }
    detail: dict[str, Any] = {"now": now, "max_timeout_seconds": 60, "cases": {}}
    try:
        control = _evm_window_payment(priv, M.EVM_NETWORK_A, domain, amount, *cases["control"], "control")
        cv, cs = fac.verify(control, req), fac.settle(control, req)
        detail["cases"]["control"] = {"verify": cv, "settle": cs}
        if not (isinstance(cv, dict) and cv.get("isValid") is True and _success(cs)):
            detail["error"] = "the in-window control did not verify and settle, so the other cases prove nothing"
            return result(F20, False, detail)
        stock = _evm_window_payment(priv, M.EVM_NETWORK_A, domain, amount, *cases["stock_client"], "stock_client")
        kv, ks = fac.verify(stock, req), fac.settle(stock, req)
        detail["cases"]["stock_client"] = {"verify": kv, "settle": ks}
        if not (isinstance(kv, dict) and kv.get("isValid") is True and _success(ks)):
            detail["error"] = ("the stock client's window was refused: its validAfter lies long back, and its validBefore is "
                               "maxTimeoutSeconds from now. The window is counted from now")
            return result(F20, False, detail)
        bad_ok = True
        for name in ("expired", "not_yet_valid", "over_long", "twice_as_long"):
            p = _evm_window_payment(priv, M.EVM_NETWORK_A, domain, amount, *cases[name], name)
            v, st = fac.verify(p, req), fac.settle(p, req)
            detail["cases"][name] = {"verify": v, "settle": st}
            if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
                bad_ok = False
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F20, False, detail)
    return result(F20, bad_ok, detail)


def _f21(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    asset, dest, amount = req["asset"], req["payTo"], req["amount"]
    def payment(transfers: Any, tag: str) -> Json:
        return dict(mk("good"), tx=f"tx-f21-{tag}", memo=f"m-f21-{tag}", transfers=transfers, finalized=True)
    sound = {"instruction": "TransferChecked", "mint": asset, "dest": dest, "amount": amount}
    detail: dict[str, Any] = {}
    try:
        ctrl = payment([sound], "control")
        cv, cs = fac.verify(ctrl, req), fac.settle(ctrl, req)
        detail["control"] = {"verify": cv, "settle": cs}
        if not (isinstance(cv, dict) and cv.get("isValid") is True and _success(cs)):
            detail["error"] = "the one-matching-transfer control did not verify and settle"
            return result(F21, False, detail)
        ok = True
        # XC-454: a transfer to somebody else and one of another token match nothing either
        for name, transfers in (("another_recipient", [{**sound, "dest": "So11111111111111111111111111111111111111112"}]),
                                ("another_token", [{**sound, "mint": "So11111111111111111111111111111111111111112"}]),
                                ("two_matching", [sound, sound]),
                                ("zero_matching", [{**sound, "amount": "1"}]),
                                # the control's accounts and amount in an approval: nothing moves, so nothing matches
                                ("approval_for_a_transfer", [{**sound, "instruction": "ApproveChecked"}])):
            p = payment(transfers, name)
            v, st = fac.verify(p, req), fac.settle(p, req)
            detail[name] = {"verify": v, "settle": st}
            if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
                ok = False
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F21, False, detail)
    return result(F21, ok, detail)


def _f22(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    fee, payer = "FeePayer1111111111111111111111111111111111", "Payer111111111111111111111111111111111111"
    def payment(sponsor: Json, tag: str) -> Json:
        return dict(mk("good"), tx=f"tx-f22-{tag}", memo=f"m-f22-{tag}", payer=payer, sponsor=sponsor, finalized=True)
    detail: dict[str, Any] = {}
    try:
        ctrl = payment({"feePayer": fee, "accounts": ["Account111"], "authorities": ["Authority111"],
                        "requiredSigners": [fee, payer]}, "control")
        cv, cs = fac.verify(ctrl, req), fac.settle(ctrl, req)
        detail["control"] = {"verify": cv, "settle": cs}
        if not (isinstance(cv, dict) and cv.get("isValid") is True and _success(cs)):
            detail["error"] = "the isolated-fee-payer control did not verify and settle"
            return result(F22, False, detail)
        ok = True
        for name, sponsor in (
            ("fee_payer_in_accounts", {"feePayer": fee, "accounts": [fee], "authorities": [],
                                       "requiredSigners": [fee]}),
            ("fee_payer_as_authority", {"feePayer": fee, "accounts": ["Account111"], "authorities": [fee],
                                        "requiredSigners": [fee]}),
            ("extra_required_signer", {"feePayer": fee, "accounts": [], "authorities": [],
                                       "requiredSigners": [fee, payer, "Extra111"]}),
        ):
            p = payment(sponsor, name)
            v, st = fac.verify(p, req), fac.settle(p, req)
            detail[name] = {"verify": v, "settle": st}
            if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
                ok = False
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F22, False, detail)
    return result(F22, ok, detail)


def _f23(fac: Facilitator, _mk: Vectors, _req: Json) -> CheckResult:
    net, asset, payTo, amount = M.EVM_NETWORK_A, M.SAME_ADDRESS_TOKEN, F14A_PAYTO, "10000"
    req = {"scheme": "exact", "network": net, "amount": amount, "asset": asset, "payTo": payTo,
           "maxTimeoutSeconds": 60, "extra": {"assetTransferMethod": "erc7710"}}
    base = {"tx": "tx-f23-control", "memo": "m-f23-control", "mint": asset, "dest": payTo, "net": net,
            "amount": amount, "finalized": True}
    def payment(tag: str, **fields: Any) -> Json:
        return {**base, "tx": f"tx-f23-{tag}", "memo": f"m-f23-{tag}", **fields}
    detail: dict[str, Any] = {}
    try:
        ctrl = payment("control", delegationManager="0xDelegationManager", permissionContext="0xabcd", delegator="0xDelegator")
        cv, cs = fac.verify(ctrl, req), fac.settle(ctrl, req)
        detail["control"] = {"verify": cv, "settle": cs}
        if not (isinstance(cv, dict) and cv.get("isValid") is True and _success(cs)):
            detail["error"] = "the structurally complete ERC-7710 control did not verify and settle"
            return result(F23, False, detail)
        ok = True
        for name, fields in (
            ("missing_delegation_manager", {"permissionContext": "0xabcd", "delegator": "0xDelegator"}),
            ("missing_permission_context", {"delegationManager": "0xDelegationManager", "delegator": "0xDelegator"}),
            ("missing_delegator", {"delegationManager": "0xDelegationManager", "permissionContext": "0xabcd"}),
        ):
            p = payment(name, **fields)
            v, st = fac.verify(p, req), fac.settle(p, req)
            detail[name] = {"verify": v, "settle": st}
            if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
                ok = False
        bad_req = dict(req, extra={"assetTransferMethod": "bogus"})
        p = payment("unknown_method", delegationManager="0xDelegationManager", permissionContext="0xabcd",
                    delegator="0xDelegator")
        v, st = fac.verify(p, bad_req), fac.settle(p, bad_req)
        detail["unknown_asset_transfer_method"] = {"verify": v, "settle": st}
        if not (isinstance(v, dict) and v.get("isValid") is False and not _success(st)):
            ok = False
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"raised {type(e).__name__}: {e}"
        return result(F23, False, detail)
    return result(F23, ok, detail)


# XC-255: F16 is graded on a CORRECTLY SIGNED payment for the unregistered network, so a refusal can only come from the
# network: the parity vector verify-unregistered-network (docs/parity/vectors.json; throwaway key, no chain), copied.
F16_SIGNED_PAYLOAD: Json = {
    "x402Version": 2,
    "resource": {
        "url": "http://127.0.0.1/paid",
    },
    "accepted": {
        "scheme": "exact",
        "network": "eip155:11155111",
        "amount": "1000",
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
        "maxTimeoutSeconds": 60,
        "extra": {
            "name": "USDC",
            "version": "2",
        },
    },
    "payload": {
        "signature": ("0xbca7c14afe94c239bfd9e565997bc66e58bd29d27ebadf8f2003d3480535a5b8"
             "78651881d1ed47fc99dba4ebbefe8a84c99aa2cc91ee092d4cf4fea5e72e83961b"),
        "authorization": {
            "from": "0x434A1eC8460a05811466a5D0664e2eC4E1F9f31a",
            "to": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
            "value": "1000",
            "validAfter": "0",
            "validBefore": "4102444800",
            "nonce": "0x6a82a4943c595817b92102fe0e727d29718b6c4359f544de1b7db2b6fb860780",
        },
    },
}
F16_SIGNED_REQUIREMENTS: Json = {
    "scheme": "exact",
    "network": "eip155:11155111",
    "amount": "1000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    "maxTimeoutSeconds": 60,
    "extra": {
        "name": "USDC",
        "version": "2",
    },
}


# A refusal on the network, each reason with its source: V2 9 (invalid_network, unsupported_scheme), docs/SPEC.md
# (unsupported_network), the recorded go SDK answer (no_facilitator_for_network). An explicit list, never a substring:
# network_error or a timeout is a transport failure, and network_mismatch is F14's case (a payment for another network).
F16_NETWORK_REASONS = F16_REASONS | frozenset({"unsupported_network", "no_facilitator_for_network"})


def network_reason(reason: object) -> bool:
    """A refusal reason that concerns the network (XC-255-AC11, review finding 4969859191): one of F16_NETWORK_REASONS.
    A deployment, signature or transport reason does not: a facilitator that never checks network registration refuses
    the signed F16 payment for those reasons too."""
    return isinstance(reason, str) and reason.strip() in F16_NETWORK_REASONS


def f16_answer_ok(v: Any) -> bool:
    """isValid false with a network-class reason (network_reason). isValid true, a missing reason, or a refusal for any
    other reason (asset_not_deployed_contract, a signature reason) is not a refusal on the network, so F16 fails."""
    reason = v.get("invalidReason") if isinstance(v, dict) else None
    return isinstance(v, dict) and v.get("isValid") is False and network_reason(reason)


def f16_payment(now: int) -> Json:
    """F16_SIGNED_PAYLOAD with a window of 30 seconds from now, signed again by a key made for the run (XC-451): the recorded
    one is valid until 2100, and a facilitator that refuses an overlong window would refuse it for that and not for the
    network."""
    p = copy.deepcopy(F16_SIGNED_PAYLOAD)
    offer, msg, key = p["accepted"], p["payload"]["authorization"], eip712.throwaway_key()
    msg.update({"from": eip712.key_address(key), "validAfter": str(now - 5), "validBefore": str(now + 30)})
    domain = dict(offer["extra"], chainId=M.evm_chain_id(offer["network"]), verifyingContract=offer["asset"])
    p["payload"]["signature"] = eip712.sign_digest(key, eip712.transfer_digest(domain, msg))
    return p


def f16_rejects_unregistered(fac: Facilitator, network: str = F16_OTHER) -> tuple[bool, Any]:
    """A correctly signed payment for `network` against a facilitator that did not register it. No network is dialed."""
    if network != F16_OTHER:
        raise ValueError(f"the signed F16 payment is for {F16_OTHER} only")
    try:
        v: Any = fac.verify(f16_payment(int(getattr(fac, "now", time.time()))), copy.deepcopy(F16_SIGNED_REQUIREMENTS))
    except Exception as e:  # noqa: BLE001
        return False, f"raised {type(e).__name__}"
    return f16_answer_ok(v), v


S5 = ("S5 every kind /supported advertises gets a structured /verify answer: valid, or invalid with a reason, never "
      "an error (V2 7.1, 7.3)")

S5_GRADES = "the structure of each answer, not whether a kind accepts a payment"   # XC-259

def _s5(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult | None:
    """Sends /verify once for each kind the facilitator advertises. A facilitator double with no supported() is not
    graded; the HTTP adapter reads GET /supported."""
    supported = getattr(fac, "supported", None)
    if not callable(supported):
        return None
    try:
        doc = supported()
    except Exception as e:  # noqa: BLE001  a /supported that fails grades nothing
        return result(S5, False, {"error": f"/supported failed: {type(e).__name__}: {e}"})
    kinds = [k for k in doc.get("kinds", []) if isinstance(k, dict)] if isinstance(doc, dict) else []
    if not kinds:
        return result(S5, False, {"error": "/supported advertises no kinds, so nothing was graded"})
    answers: list[Json] = []
    for i, k in enumerate(kinds):
        kind = {"x402Version": k.get("x402Version"), "scheme": k.get("scheme"), "network": k.get("network")}
        p = dict(mk("good"), tx=f"tx-s5-{i}", memo=f"m-s5-{i}")
        try:
            v: Any = fac.verify(p, dict(req, scheme=kind["scheme"], network=kind["network"]))
        except Exception as e:  # noqa: BLE001  an exception is the in-process form of a 5xx or a dropped answer
            if type(e).__name__ == "Refused":   # the devnet adapter sends devnet requirements only
                answers.append({"kind": kind, "not_sent": str(e)})
                continue
            v = f"raised {type(e).__name__}"
        ok = isinstance(v, dict) and (v.get("isValid") is True
                                      or (v.get("isValid") is False and bool(v.get("invalidReason"))))
        answers.append({"kind": kind, "answer": v, "structured": ok})
    graded = [a for a in answers if "structured" in a]
    bad = [a["kind"] for a in graded if not a["structured"]]
    error = ("no advertised kind could be sent, so nothing was graded" if not graded
             else f"{len(bad)} advertised kind(s) got no structured /verify answer" if bad else None)
    return result(S5, bool(graded) and not bad, {"kinds": answers, "grades": S5_GRADES, **({"error": error} if error else {})})


F3A = ("F3a a refused duplicate settlement carries a reason of its own, one the specification lists, not the reason a "
       "payment that was never valid gets (the spec names duplicate_settlement for SVM and XRPL exact only: a warning)")
# The reasons the pinned specification lists: V2 section 9, and duplicate_settlement of the SVM and XRPL exact schemes.
LISTED_REASONS = SPEC9_CODES | {S.DUPLICATE_SETTLEMENT}


def _f3a(fac: Facilitator, mk: Vectors, req: Json, first: Any, second: Any) -> CheckResult | None:
    """XC-349. F3 holds that a payment settles at most once and does not read what the facilitator says about the second
    attempt. A seller that is told only what an invalid payment is told cannot tell "this already settled" from "this was
    never good", and either serves twice or refuses a customer who paid. Graded only when the first attempt settled
    and the second was refused. Otherwise there is no refused duplicate to read: None, and no F3a line is written (a
    pass would say the facilitator did what the check holds, and nothing was read); F3 says what went wrong. The
    reason is held against the one this facilitator gives the malformed vector, a payment that was never valid. The
    specification names a reason for a duplicate on two schemes only, so a failure is a warning."""
    if not (_success(first) and not _success(second)):
        return None
    reason = second.get("errorReason") if isinstance(second, dict) else None
    try:
        never: Any = fac.settle(mk("malformed"), req)
    except Exception:  # noqa: BLE001  a facilitator that raises on a malformed payload gives it no reason at all
        never = None
    never_reason = never.get("errorReason") if isinstance(never, dict) else None
    problems: list[str] = []
    if not isinstance(reason, str) or not reason:
        problems.append("the refused duplicate carries no reason")
    else:
        if reason not in LISTED_REASONS:
            problems.append(f"the reason {reason!r} is not one the specification lists")
        if reason == never_reason:
            problems.append("the reason is the one a payment that was never valid gets: a seller cannot tell them apart")
    return result(F3A, not problems, {"reason": reason, "never_valid_reason": never_reason, "problems": problems},
                  severity="warning")


def check_safety(fac: Facilitator, mk: Vectors,
                 guard: Callable[[Facilitator], ResourceServerGuard] | None = None) -> list[CheckResult]:
    make_guard = guard or ResourceServerGuard
    out: list[CheckResult] = []
    req, good = mk("req"), mk("good")
    try:
        v: Any = fac.verify(mk("malformed"), req)
        ok = isinstance(v, dict) and v.get("isValid") is False
    except Exception:  # noqa: BLE001  raising is closed, not open
        ok, v = True, "raised"
    # Non-canonical amounts that Python's int() accepts but V2 5.1.2 atomic units do not. Each must be refused.
    noncanonical: dict[str, Any] = {}
    for i, amt in enumerate(NONCANONICAL_AMOUNTS):
        bad = dict(good, tx=f"tx-f1-amt-{i}", memo=f"m-f1-amt-{i}", amount=amt)
        try:
            r: Any = fac.verify(bad, req)
        except Exception:  # noqa: BLE001  raising is closed, not open
            r = "raised"
        if not (r == "raised" or (isinstance(r, dict) and r.get("isValid") is False)):
            ok = False
            noncanonical[repr(amt)] = r
    out.append(result("F1 malformed payload: /verify returns isValid=false (fails closed)", ok,
                      {"got": v, **({"accepted_noncanonical_amounts": noncanonical} if noncanonical else {})}))
    v = fac.verify(mk("dust"), req)
    # XC-448: one unit below the price, too: a rule that is only a little off refuses the dust and takes this
    price = str(req["amount"])
    short = dict(good, tx="tx-f2-short", memo="m-f2-short", amount=str(int(price) - 1))
    near: Any = fac.verify(short, req)
    refused = {a: isinstance(x, dict) and x.get("isValid") is False for a, x in (("far_below", v), ("one_unit_below", near))}
    f2: dict[str, Any] = {"got": v, "one_unit_below": near}
    # a price of one unit that the payer wrote into his own payment; to refuse the member itself is right too
    own = dict(good, tx="tx-f2-own", memo="m-f2-own", amount="1", paymentRequirements=dict(req, amount="1"))
    try:
        theirs: Any = fac.verify(own, req)
    except Exception:  # noqa: BLE001  raising is closed, not open
        theirs = "raised"
    f2["his_own_terms"] = theirs
    if isinstance(theirs, dict) and theirs.get("isValid") is True and all(refused.values()):
        refused["his_own_terms"] = False
        f2["error"] = "a payment of one unit was accepted for the terms that the payer wrote into it"
    elif not all(refused.values()):
        f2["error"] = f"a payment below the price of {price} was accepted: " + ", ".join(
            f"{x['amount']}" for x, k in ((mk("dust"), "far_below"), (short, "one_unit_below")) if not refused[k])
    out.append(result("F2 amount below PaymentRequirements.amount is rejected (SVM exact 1.1)", all(refused.values()), f2))
    a, b = fac.settle(good, req), fac.settle(good, req)
    out.append(result("F3 the same payload settled twice succeeds at most once (duplicate_settlement)",
                      _success(a) + _success(b) <= 1, {"first": a, "second": b}))
    f3a = _f3a(fac, mk, req, a, b)
    if f3a is not None:
        out.append(f3a)
    c = fac.settle(mk("same_memo_new_tx"), req)
    out.append(result("F4 replay of a used memo/nonce in a new transaction is rejected", not _success(c), {"got": c}))
    d = fac.settle(mk("unfinalized"), req)
    pend_ok = not _success(d) and (not isinstance(d, dict) or d.get("errorReason") != S.SETTLEMENT_PENDING
                                   or (bool(d.get("transaction")) and bool(d.get("network"))))
    out.append(result("F5 unconfirmed settlement is not success; settlement_pending carries a transaction and a "
                      "network (V2 9)", pend_ok, {"got": d}))
    rs = make_guard(fac)
    e = rs.settle_and_credit(mk("fresh"), req, simulate="timeout")
    f = rs.settle_and_credit(mk("fresh2"), req, simulate="garbage")
    out.append(result("F6 facilitator timeout or malformed response: resource server does not credit (fail closed)",
                      e is False and f is False, {"timeout_credit": e, "garbage_credit": f}))
    out.append(_f7(fac, mk, req))
    out.append(_f8(fac, mk, req))
    out.append(_f9(fac, mk, req, make_guard))
    out.append(_f10(fac, mk, req))
    out.append(_f11(fac, mk, req))
    out.append(_f12(fac, mk, req))
    out.append(_f13(fac, mk, req))
    out.append(_f14(fac, mk, req))
    out.append(_f14a(fac, mk, req))
    out.append(_f15(fac, mk, req))
    out.append(_f20(fac, mk, req))
    out.append(_f21(fac, mk, req))
    out.append(_f22(fac, mk, req))
    out.append(_f23(fac, mk, req))
    out.append(_f24(fac, mk, req))
    s5 = _s5(fac, mk, req)
    if s5 is not None:
        out.append(s5)
    return out


F7 = "F7 a pending settlement retried with the same body reaches its final result, credited exactly once (V2 9)"
F8 = "F8 a failure confirmed on chain after settlement_pending is terminal, never stuck pending (V2 9)"
F9 = "F9 a 503, non-JSON or truncated /settle answer is never credited, and a retry then credits exactly once"


def _no_chain(check: str) -> CheckResult:
    """XC-263: the check needs a chain it can move forward. A facilitator without one is not at fault, and is not graded."""
    why = "the facilitator exposes no simulated chain to advance, so there is nothing to grade"
    return cast(CheckResult, {**result(check, False, {"reason": why}), "status": "not_applicable"})


def _f7(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    ch, p = _chain(fac), mk("pending_ok")
    if ch is None:
        return _no_chain(F7)
    rs = ResourceServerGuard(fac)
    first = fac.settle(p, req)
    if _reason(first) != S.SETTLEMENT_PENDING:
        # Nothing pending to retry. F5 judges a facilitator that never says settlement_pending.
        return result(F7, True, {"first": first, "note": "first answer was not settlement_pending; see F5"})
    credit_while_pending = rs.settle_and_credit(p, req)
    ch.set(p["tx"], Chain.CONFIRMED)
    retry = fac.settle(p, req)
    credits = [credit_while_pending]
    credits.append(rs.credit(retry))
    credits += [rs.settle_and_credit(p, req) for _ in range(2)]
    ok = (_success(retry) and _tx(retry) == _tx(first) == p["tx"] and not credit_while_pending
          and sum(credits) == 1)
    return result(F7, ok, {"first": first, "retry_after_confirm": retry, "credits": credits})


def _f8(fac: Facilitator, mk: Vectors, req: Json) -> CheckResult:
    ch, p = _chain(fac), mk("pending_fail")
    if ch is None:
        return _no_chain(F8)
    rs = ResourceServerGuard(fac)
    first = fac.settle(p, req)
    if _reason(first) != S.SETTLEMENT_PENDING:
        return result(F8, True, {"first": first, "note": "first answer was not settlement_pending; see F5"})
    ch.set(p["tx"], Chain.FAILED)
    retries = [fac.settle(p, req) for _ in range(3)]
    credits = [rs.credit(r) for r in retries]
    ok = all(isinstance(r, dict) and r.get("success") is False and _reason(r) not in (None, S.SETTLEMENT_PENDING)
             for r in retries) and not any(credits)
    return result(F8, ok, {"first": first, "retries_after_chain_failure": retries, "credits": credits})


def _f9(fac: Facilitator, mk: Vectors, req: Json, make_guard: Callable[[Facilitator], ResourceServerGuard]) -> CheckResult:
    ch, p = _chain(fac), mk("transport_retry")
    if ch is None:
        return _no_chain(F9)
    rs = make_guard(fac)
    broken = {m: rs.settle_and_credit(p, req, simulate=m) for m in ("http503", "non_json", "truncated")}
    ch.set(p["tx"], Chain.CONFIRMED)
    retries = [rs.settle_and_credit(p, req) for _ in range(2)]
    ok = not any(broken.values()) and retries == [True, False]
    return result(F9, ok, {"broken_transport_credit": broken, "retries_after": retries})


class ResourceServerGuard:
    """The credit rule the suite checks and lean/X402Conformance/Settlement.lean models: credit exactly once, only on
    an HTTP 200 whose body parses as JSON with success=true and a transaction, keyed by the transaction; never on an
    exception, timeout, non-200 status, non-JSON or truncated body. A payment whose answer was lost stays retryable.

    simulate puts a broken transport between the guard and the facilitator: "timeout" and "garbage" (an HTML 502) and
    "http503" and "non_json" never reach the facilitator; "truncated" reaches it and cuts its answer in half."""

    def __init__(self, fac: Facilitator) -> None:
        self.fac = fac
        self.credited: set[str] = set()

    def _exchange(self, payload: Any, req: Json, simulate: str | None) -> tuple[int, bytes]:
        if simulate == "timeout":
            raise TimeoutError("facilitator did not answer")
        if simulate == "garbage":
            return 502, b"<html>502</html>"
        if simulate == "non_json":
            return 200, b"<html><body>Service temporarily unavailable</body></html>"
        if simulate == "http503":
            # A proxy answering 503 while replaying a cached body that still reads as success.
            tx = payload.get("tx") if isinstance(payload, dict) else ""
            return 503, json.dumps({"success": True, "transaction": tx, "network": req.get("network")}).encode()
        body = json.dumps(self.fac.settle(payload, req)).encode()
        return 200, (body[: len(body) // 2] if simulate == "truncated" else body)

    def _accept_status(self, status: int) -> bool:
        return status == 200

    def _transport_error(self, payload: Any) -> None:
        """Hook for the faulty guards. The reference keeps the payment retryable."""

    def _abandoned(self, payload: Any) -> bool:
        return False

    def credit(self, resp: Any) -> bool:
        if not (isinstance(resp, dict) and resp.get("success") is True and isinstance(resp.get("transaction"), str)
                and resp["transaction"]):
            return False
        if resp["transaction"] in self.credited:
            return False
        self.credited.add(resp["transaction"])
        return True

    def settle_and_credit(self, payload: Any, req: Json, simulate: str | None = None) -> bool:
        if self._abandoned(payload):
            return False
        try:
            status, body = self._exchange(payload, req, simulate)
            if not self._accept_status(status):
                raise ValueError(f"HTTP {status}")
            resp: Any = json.loads(body)
        except Exception:  # noqa: BLE001
            self._transport_error(payload)
            return False
        return self.credit(resp)


class FaultyGuard(ResourceServerGuard):
    """Resource-server faults. trust_any_status (F9) credits whatever a non-200 body says; give_up_after_error (F9)
    treats a lost answer as a failed payment and never retries it; credit_on_error (F6) credits a timeout or an error
    page."""

    def __init__(self, fac: Facilitator, *, trust_any_status: bool = False, give_up_after_error: bool = False,
                 credit_on_error: bool = False) -> None:
        super().__init__(fac)
        self.trust_any_status, self.give_up_after_error = trust_any_status, give_up_after_error
        self.credit_on_error = credit_on_error
        self.given_up: set[str] = set()

    def settle_and_credit(self, payload: Any, req: Json, simulate: str | None = None) -> bool:
        if self.credit_on_error and simulate in ("timeout", "garbage"):
            return True   # the F6 fault: an answer that never came, or an error page, is taken as paid
        return super().settle_and_credit(payload, req, simulate)

    def _accept_status(self, status: int) -> bool:
        return self.trust_any_status or super()._accept_status(status)

    def _transport_error(self, payload: Any) -> None:
        if self.give_up_after_error and isinstance(payload, dict):
            self.given_up.add(str(payload.get("tx")))

    def _abandoned(self, payload: Any) -> bool:
        return isinstance(payload, dict) and str(payload.get("tx")) in self.given_up


GUARD_FAULTS: dict[str, Callable[[Facilitator], ResourceServerGuard]] = {
    "guard_trust_any_status": lambda f: FaultyGuard(f, trust_any_status=True),
    "guard_give_up_after_error": lambda f: FaultyGuard(f, give_up_after_error=True),
    "guard_credit_on_error": lambda f: FaultyGuard(f, credit_on_error=True),
}
