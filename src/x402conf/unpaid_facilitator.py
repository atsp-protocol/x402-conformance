"""The facilitator kind of a maintainer run (XC-171): S0-S4, F15 and F16 against an operator's devnet or testnet
facilitator, unpaid, by the operator's written permission.

At most eight requests, at least 5 s apart: one GET /supported (S0-S4, graded by harness.check_supported), the three
F15 bodies (a non-object, an empty object, scheme and network only) to POST /verify and to POST /settle, and one F16
body (scheme and network only, for a testnet of the row's family that /supported does not advertise) to POST /verify.
No body carries a signature, an authorization or a transaction, no request carries a payment header or a credential,
and nothing here signs, holds a secret or reaches a chain. Every network sent comes from the caller: the row's testnet
id and the suite's testnet list, never from the facilitator's answers. A 3xx is recorded as the answer; its Location is
never requested.

Grading, from the answers alone:
  S0  GET /supported answers HTTP 200 with a JSON object; S1-S4 exactly as check_supported grades that object.
  F15 every /verify answer is HTTP 400, or isValid false with invalidReason invalid_payload; every /settle answer is
      HTTP 400, or success false with errorReason invalid_payload. Anything else (a 5xx, isValid or success true, a
      3xx, another status, a body that is not JSON) fails F15.
  F16 isValid false with invalidReason unsupported_scheme or invalid_network passes (a 5xx is still a fail). isValid
      true, a 5xx or any other answer, a bare HTTP 400 included, fails. invalid_payload is not run: the payload was
      checked first, so the unpaid body never reached the network check. It is also not run when the list has no
      testnet of the row's family that /supported leaves out.
When S0 fails no POST is sent, and F15 and F16 are not run.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from typing import Any

from . import spec as S
from .harness import S0, check_supported, result
from .types import CheckResult
from .untrusted import loads

MODE = "facilitator-unpaid"
MIN_INTERVAL = 5.0
MAX_REQUESTS = 8
MAX_BYTES = 1 << 20
TIMEOUT = 10.0
F15 = ("F15 a non-object, empty-object or authorization-less payload is invalid_payload at /verify and /settle "
       "(HTTP 400, or isValid false / success false), never an HTTP 5xx (V2 9)")
F16 = ("F16 /verify for a testnet the facilitator does not advertise answers isValid false with unsupported_scheme or "
       "invalid_network (V2 7.1, 9)")
F16_REASONS = frozenset({"unsupported_scheme", "invalid_network"})
# The only two reasons F16 is not run. A run with F15 not run, or F16 not run for any other reason, is not a pass.
F16_PAYLOAD_FIRST = ("the facilitator checked the payload first, so the unpaid body never reached the network check; "
                     "the self-hosted run covers it")
F16_NO_NETWORK = "the suite's testnet list has no testnet of the row's family that /supported leaves out"
F16_NOT_RUN = frozenset({F16_PAYLOAD_FIRST, F16_NO_NETWORK})
S0_FAILED = "GET /supported failed, so no POST was sent"
HEADERS = {"Accept": "application/json", "Content-Type": "application/json",
           "User-Agent": "x402-conformance-maintainer-run"}

# (method, url, body or None, headers) -> (HTTP status, response headers, body). Status 0: no answer.
Transport = Callable[[str, str, bytes | None, dict[str, str]], tuple[int, dict[str, str], bytes]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None  # urllib then raises HTTPError with the 3xx, which is the answer


def http_transport(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)  # no proxy from the environment
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with opener.open(req, timeout=TIMEOUT) as r:  # noqa: S310 - the row's https URL, checked by the caller
            return int(r.status), {k.lower(): v for k, v in r.headers.items()}, r.read(MAX_BYTES + 1)[:MAX_BYTES]
    except urllib.error.HTTPError as e:
        with e:  # closed here, so no warning about an unclosed answer reaches stderr
            try:
                raw = e.read(MAX_BYTES) if e.fp else b""
            except OSError:
                raw = b""
            return int(e.code), {k.lower(): v for k, v in (e.headers or {}).items()}, raw
    except (OSError, ValueError):
        return 0, {}, b""


class BudgetExceeded(Exception):
    pass


class Session:
    """Sends the run's requests: paced, counted, logged, with fixed headers and no redirect."""

    def __init__(self, base: str, transport: Transport, clock: Callable[[], float],
                 sleep: Callable[[float], None]) -> None:
        self.base = base.rstrip("/")
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.log: list[dict[str, Any]] = []
        self.last: float | None = None
        self.first: float | None = None

    def send(self, method: str, path: str, doc: Any = None) -> dict[str, Any]:
        if len(self.log) >= MAX_REQUESTS:
            raise BudgetExceeded(f"more than {MAX_REQUESTS} requests")
        if self.last is not None:
            wait = self.last + MIN_INTERVAL - self.clock()
            if wait > 0:
                self.sleep(wait)
        body = None if doc is None else json.dumps(doc, separators=(",", ":")).encode()
        self.last = self.clock()
        self.first = self.last if self.first is None else self.first
        status, headers, raw = self.transport(method, self.base + path, body, dict(HEADERS))
        try:
            parsed: Any = loads(raw) if raw else None
        except ValueError:
            parsed = None
        entry = {"method": method, "path": path, "status": status, "at_s": round(self.last - self.first, 3)}
        if 300 <= status < 400:
            entry["location_not_followed"] = True
        self.log.append(entry)
        return {"status": status, "json": parsed, "location": headers.get("location") if 300 <= status < 400 else None}


def requirement(network: str) -> dict[str, Any]:
    return {"scheme": "exact", "network": network, "amount": "1",
            "asset": "0x0000000000000000000000000000000000000000",
            "payTo": "0x0000000000000000000000000000000000000001", "maxTimeoutSeconds": 60}


def f15_payloads(network: str) -> list[tuple[str, Any]]:
    return [("non_object", "not-an-object"), ("empty_object", {}),
            ("authorization_less", {"scheme": "exact", "network": network})]


def body(payload: Any, network: str) -> dict[str, Any]:
    return {"x402Version": S.X402_VERSION, "paymentPayload": payload, "paymentRequirements": requirement(network)}


def verify_closed(a: dict[str, Any]) -> bool:
    st, j = a["status"], a["json"]
    if st == 400:
        return True
    return 200 <= st < 300 and isinstance(j, dict) and j.get("isValid") is False \
        and j.get("invalidReason") == "invalid_payload"


def settle_closed(a: dict[str, Any]) -> bool:
    st, j = a["status"], a["json"]
    if st == 400:
        return True
    return 200 <= st < 300 and isinstance(j, dict) and j.get("success") is False \
        and j.get("errorReason") == "invalid_payload"


def family(network: str) -> str:
    return network.split(":", 1)[0]


def advertised(doc: dict[str, Any]) -> set[str]:
    kinds = doc.get("kinds")
    return {str(k.get("network")) for k in kinds if isinstance(k, dict)} if isinstance(kinds, list) else set()


def f16_network(testnet_id: str, testnets: Iterable[str], doc: dict[str, Any]) -> str | None:
    """The first testnet of the row's family, in the suite's list, that /supported does not advertise."""
    adv = advertised(doc)
    pick = sorted(n for n in testnets if family(n) == family(testnet_id) and n != testnet_id and n not in adv)
    return pick[0] if pick else None


def grade_f16(a: dict[str, Any]) -> tuple[str, str]:
    """('pass' | 'fail' | 'not_run', why)."""
    st, j = a["status"], a["json"]
    reason = j.get("invalidReason") if isinstance(j, dict) else None
    if st >= 500 or st == 0:
        return "fail", f"HTTP {st}"
    if isinstance(j, dict) and j.get("isValid") is True:
        return "fail", "isValid true for a network the facilitator does not advertise"
    # a reason that is not a string (a list, an object) is none of the two, and cannot be looked up in a set
    if isinstance(j, dict) and j.get("isValid") is False and isinstance(reason, str) and reason in F16_REASONS:
        return "pass", str(reason)
    if reason == "invalid_payload":
        return "not_run", F16_PAYLOAD_FIRST
    return "fail", f"HTTP {st}, invalidReason {reason!r}"


def run(base: str, testnet_id: str, testnets: Iterable[str], *, transport: Transport = http_transport,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """The run's document: the graded checks as one result (the shape x402conf live writes), the checks not run with
    their reason, and the request log (method, path, status, time; no bodies)."""
    nets = frozenset(testnets)
    if testnet_id not in nets:
        raise ValueError("the testnet id is not on the suite's testnet list")
    s = Session(base, transport, clock, sleep)
    checks: list[CheckResult] = []
    not_run: dict[str, str] = {}
    sup = s.send("GET", "/supported")
    doc = sup["json"]
    if sup["status"] != 200 or not isinstance(doc, dict):
        checks.append(result(S0, False, {"http": sup["status"], "body_type": type(doc).__name__,
                                         "location": sup["location"]}))
        not_run.update({"F15": S0_FAILED, "F16": S0_FAILED})
    else:
        checks.append(result(S0, True, {"http": 200}))
        checks += check_supported(doc)
        detail: dict[str, Any] = {}
        ok = True
        for path, closed in (("/verify", verify_closed), ("/settle", settle_closed)):
            for name, payload in f15_payloads(testnet_id):
                a = s.send("POST", path, body(payload, testnet_id))
                good = closed(a)
                ok = ok and good
                detail[f"{path[1:]}:{name}"] = {"http": a["status"], "answer": a["json"], "closed": good}
        checks.append(result(F15, ok, detail))
        net = f16_network(testnet_id, nets, doc)
        if net is None:
            not_run["F16"] = F16_NO_NETWORK
        else:
            a = s.send("POST", "/verify", body({"scheme": "exact", "network": net}, net))
            got, why = grade_f16(a)
            if got == "not_run":
                not_run["F16"] = why
            else:
                checks.append(result(F16, got == "pass", {"graded_on": net, "http": a["status"], "answer": a["json"],
                                                          "why": why}))
    return {"mode": MODE, "target": base, "testnet_id": testnet_id,
            "results": [{"target": base, "http": sup["status"], "checks": checks}],
            "not_run": not_run, "requests": s.log}
