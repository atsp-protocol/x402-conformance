"""The facilitator kind of a maintainer run (XC-171, XC-255): S0-S4 and F15 against an operator's devnet or testnet
facilitator, unpaid, by the operator's written permission.

At most seven requests, at least 5 s apart: one GET /supported (S0-S4, graded by harness.check_supported) and the three
F15 bodies (a non-object, an empty object, and an authorization-less V2 5.2.1 PaymentPayload: x402Version 2, accepted,
a payload with no signature and no authorization) to POST /verify and to POST /settle. No body carries a signature, an
authorization or a transaction, no request carries a payment header or a credential, and nothing here signs, holds a
secret or reaches a chain. Every network sent comes from the caller: the row's testnet id, never from the facilitator's
answers. A 3xx is recorded as the answer; its Location is never requested.

Grading, from the answers alone:
  S0  GET /supported answers HTTP 200 with a JSON object; S1-S4 exactly as check_supported grades that object.
  F15 each answer by harness.grade_refusal: a structured refusal passes (HTTP 400 or 422, or isValid / success false
      with a non-empty string reason, recorded, with a note when it is not a V2 section 9 code); isValid or success
      true, a 5xx, a dropped connection, a non-JSON 200 and any other answer fail. A 401 or 403 (credentials before the
      body) and a 404 or 405 leave that answer not graded. F15 is graded on the answers that remain, and is not run,
      with the reason, when none remains: never a pass.
  F16 is not run here (XC-255): an unsigned body cannot show that a refusal came from the network check, so F16 needs
      the self-hosted run with a signed payload (harness.f16_rejects_unregistered).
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
from .harness import S0, check_supported, grade_refusal, result
from .types import CheckResult
from .untrusted import loads

MODE = "facilitator-unpaid"
MIN_INTERVAL = 5.0
MAX_REQUESTS = 7
MAX_BYTES = 1 << 20
TIMEOUT = 10.0
F15 = ("F15 a non-object, empty-object or authorization-less payload is refused in a structured way at /verify and "
       "/settle (HTTP 400 or 422, or isValid / success false with a reason, which is recorded), never an HTTP 5xx (V2 9)")
F16 = ("F16 /verify for a testnet the facilitator does not advertise answers isValid false with a reason (V2 7.1, 9); "
       "graded only on a signed payload")
F16_REASONS = frozenset({"unsupported_scheme", "invalid_network"})   # what V2 9 names; another reason is recorded
F16_UNSIGNED = ("an unsigned body cannot show that a refusal came from the network check: F16 needs the self-hosted run "
                "with a signed payload")
# Kept for runs of an earlier release, which stay accepted for 30 days after a new pin (XC-210).
F16_PAYLOAD_FIRST = ("the facilitator checked the payload first, so the unpaid body never reached the network check; "
                     "the self-hosted run covers it")
F16_NO_NETWORK = "the suite's testnet list has no testnet of the row's family that /supported leaves out"
F16_NOT_RUN = frozenset({F16_UNSIGNED, F16_PAYLOAD_FIRST, F16_NO_NETWORK})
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
        entry_at = self.last
        status, headers, raw = self.transport(method, self.base + path, body, dict(HEADERS))
        # the next one counts from the answer: a slow connection here and a fast one there arrive no closer
        self.last = self.clock()
        try:
            parsed: Any = loads(raw) if raw else None
        except ValueError:
            parsed = None
        entry = {"method": method, "path": path, "status": status, "at_s": round(entry_at - self.first, 3)}
        if 300 <= status < 400:
            entry["location_not_followed"] = True
        self.log.append(entry)
        return {"status": status, "json": parsed, "location": headers.get("location") if 300 <= status < 400 else None}


def requirement(network: str) -> dict[str, Any]:
    """The offer a fault body names. Asset and recipient are all-zero placeholders on every network (XC-414): on most they are
    no address at all. The body is one to refuse either way, and F15 grades that the refusal is structured, never its reason."""
    return {"scheme": "exact", "network": network, "amount": "1",
            "asset": "0x0000000000000000000000000000000000000000",
            "payTo": "0x0000000000000000000000000000000000000001", "maxTimeoutSeconds": 60}


def f15_payloads(network: str) -> list[tuple[str, Any]]:
    return [("non_object", "not-an-object"), ("empty_object", {}),
            ("authorization_less", {"x402Version": S.X402_VERSION, "accepted": requirement(network), "payload": {}})]


def body(payload: Any, network: str) -> dict[str, Any]:
    return {"x402Version": S.X402_VERSION, "paymentPayload": payload, "paymentRequirements": requirement(network)}


def grade_f16(a: dict[str, Any]) -> tuple[str, str]:
    """The F16 answer rule (XC-255), for a run that holds a SIGNED payload; this unpaid kind sends no F16 body.
    ('pass' | 'fail', why): isValid false with a non-empty string reason passes (the reason recorded); a 5xx, a dropped
    connection, isValid true, a reason that is not a non-empty string or any other answer fails."""
    st, j = a["status"], a["json"]
    if st >= 500 or st == 0:
        return "fail", f"HTTP {st}"
    if isinstance(j, dict) and j.get("isValid") is True:
        return "fail", "isValid true for a network the facilitator does not advertise"
    reason = j.get("invalidReason") if isinstance(j, dict) else None
    if isinstance(j, dict) and j.get("isValid") is False and isinstance(reason, str) and reason.strip():
        return "pass", reason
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
        graded: list[bool] = []
        why_not: set[str] = set()
        for path in ("/verify", "/settle"):
            for name, payload in f15_payloads(testnet_id):
                a = s.send("POST", path, body(payload, testnet_id))
                r = grade_refusal(a["status"], a["json"], at=path[1:])
                if r["verdict"] == "not_graded":
                    why_not.add(r["why"])
                else:
                    graded.append(r["verdict"] == "pass")
                detail[f"{path[1:]}:{name}"] = {"http": a["status"], "answer": a["json"],
                                                "graded": r["verdict"] != "not_graded", "verdict": r["verdict"],
                                                "why": r["why"], "reason": r["reason"], "note": r["note"]}
        if graded:
            checks.append(result(F15, all(graded), detail))
        else:
            not_run["F15"] = "; ".join(sorted(why_not)) + " (no answer was graded)"
        not_run["F16"] = F16_UNSIGNED
    return {"mode": MODE, "target": base, "testnet_id": testnet_id,
            "results": [{"target": base, "http": sup["status"], "checks": checks}],
            "not_run": not_run, "requests": s.log}
