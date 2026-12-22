"""R16a and R24 from outside the project's stack: the external modes the tier-1 queue runs against a public testnet
endpoint (XC-110). Python ports of ts/src/head-unpaid.ts and ts/src/header.ts, graded the same way.

Both reuse the unpaid GET that P1-P7 already sent, so neither sends its own. Nothing is paid or signed, no facilitator
is called, and every request goes through the run's pacer (at least 5 s apart off loopback, and --max-requests).

  R16a  one unpaid HEAD. It passes when the HEAD is answered 402 with a PAYMENT-REQUIRED offer, like GET, or refused
        with 405 and no PAYMENT-RESPONSE. HEAD is not a GET, so off loopback it is sent only with the operator's
        permission (--operator-permission REF, the convention of the devnet runner); without it R16a is skipped.
        When the GET and the HEAD are both answered 402 and both carry extensions.bazaar.info.input, R16a's detail
        also compares the two (XC-146): a different method or input shape (queryParams or body) is reported on its own
        line in the detail, at warning severity, naming both values. It does not fail R16a and sends nothing more.
  R24   one unpaid GET per malformed PAYMENT-SIGNATURE value. The values are ts/src/header.ts MALFORMED_HEADERS,
        in the same order, including the XC-90 additions. Each must get 402 or 400 with a structured error, never a
        5xx, a dropped connection or the content. The tier-1 queue still budgets the original five inside eight
        requests."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, cast

from . import pacing
from .pacing import RequestBudgetExceeded, is_loopback
from .types import CheckResult, Json
from .untrusted import loads

R16A = ("R16a an unpaid HEAD on a paid route never reaches the handler: 402 with PAYMENT-REQUIRED like GET, "
        "or refused with 405")
# XC-348: a note in R16a's detail, never a verdict
NO_ALLOW = ("the 405 carries no Allow header, so a client cannot learn which methods the route takes (RFC 9110 15.5.6 "
            "asks for one)")
R24 = ("R24 a malformed, non-base64 or non-object payment header gets 402 or 400 with a structured error, "
       "never a 5xx or an unhandled exception")
MAX_BYTES = 1 << 16


def _b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


# ts/src/header.ts MALFORMED_HEADERS, same names, values and order. The first five are the original R24 values.
MALFORMED_HEADERS: dict[str, str] = {
    "not_base64": "%%%not-base64%%%",
    "base64_not_json": _b64("this is not json"),
    "json_array": _b64("[1,2,3]"),
    "json_string": _b64('"payment"'),
    "json_number": _b64("42"),
    "json_null": _b64("null"),
    "json_true": _b64("true"),
    "json_false": _b64("false"),
    "json_empty_object": _b64("{}"),
    "json_null_members": _b64(json.dumps(
        {"x402Version": 2, "accepted": None, "payload": None}, separators=(",", ":"))),
    "empty": "",
    "whitespace": " ",
}
# The tier-1 run budgets the original five R24 GETs plus one HEAD, inside eight requests. An uncapped probe sends
# every MALFORMED_HEADERS value.
REQUESTS: dict[str, int] = {"R16a": 1, "R24": 5}

Opener = Callable[..., Any]


def _cap_left(opener: Opener | None) -> int | None:
    """Requests left under the pacer's cap, when the opener is a paced wrapper; None for an uncapped run."""
    for cell in getattr(opener, "__closure__", None) or ():
        try:
            v = cell.cell_contents
        except ValueError:
            continue
        if hasattr(v, "max_requests") and hasattr(v, "requests"):
            if v.max_requests is None:
                return None
            return max(0, int(v.max_requests) - len(v.requests))
    return None


def _cap_result(check: str, e: object) -> CheckResult:
    """A check entry whose request the cap refused: status not_run, reason request cap."""
    from .harness import result
    r = result(check, False, {"reason": "request cap", "error": str(e)})
    return cast(CheckResult, {**r, "status": "not_run"})


def head_needs_permission(url: str, permission: str | None) -> bool:
    """True when the HEAD may not be sent: the target is off loopback and no operator permission was given."""
    return not is_loopback(url) and not (permission or "").strip()


def _send(url: str, method: str, headers: dict[str, str], timeout: float, opener: Opener | None) -> Json:
    from .harness import user_agent
    pacing.require_http(url)
    req = urllib.request.Request(url, method=method, headers={"accept": "application/json",
                                                              "user-agent": user_agent(), **headers})
    try:
        with (opener or pacing.urlopen_no_redirect)(req, timeout=timeout) as r:
            status, hdrs, body = int(r.status), dict(r.headers.items()), (r.read(MAX_BYTES) if method != "HEAD" else b"")
    except urllib.error.HTTPError as e:
        status, hdrs = int(e.code), dict(e.headers.items()) if e.headers else {}
        body = e.read(MAX_BYTES) if method != "HEAD" else b""
    return {"status": status, "headers": {k.lower(): v for k, v in hdrs.items()}, "body": body}


def _decoded(header: str | None) -> Any:
    if not header:
        return None
    from .harness import _decode_header
    try:
        return _decode_header(header.strip())
    except Exception:  # noqa: BLE001
        return None


def _offers(header: str | None) -> int:
    pr = _decoded(header)
    acc = pr.get("accepts") if isinstance(pr, dict) else None
    return len(acc) if isinstance(acc, list) else 0


def bazaar_call(pr: Any) -> dict[str, Any] | None:
    """The paid call a PaymentRequired's bazaar discovery info describes: info.input's method and its input shape
    (which of queryParams and body it carries), or None when there is no info.input object."""
    ext = pr.get("extensions") if isinstance(pr, dict) else None
    bz = ext.get("bazaar") if isinstance(ext, dict) else None
    info = bz.get("info") if isinstance(bz, dict) else None
    inp = info.get("input") if isinstance(info, dict) else None
    if not isinstance(inp, dict):
        return None
    shape = "+".join(k for k in ("queryParams", "body") if k in inp) or "none"
    return {"method": inp.get("method"), "shape": shape}


def bazaar_mismatch(get_pr: Any, head_pr: Any) -> dict[str, Any] | None:
    """XC-146: the warning line for a GET and a HEAD 402 whose bazaar info describes different paid calls, or None
    when they agree or either answer has no info.input."""
    g, h = bazaar_call(get_pr), bazaar_call(head_pr)
    if g is None or h is None:
        return None
    same = str(g["method"] or "").upper() == str(h["method"] or "").upper() and g["shape"] == h["shape"]
    if same:
        return None
    return {"severity": "warning", "get": g, "head": h,
            "warning": (f"the GET and the HEAD 402 describe different paid calls in extensions.bazaar.info.input: "
                        f"GET says {g['method']} with {g['shape']}, HEAD says {h['method']} with {h['shape']}; a "
                        "client that builds its paid call from one answer sends the wrong call for the other")}


def _structured(status: int, header: str | None, body: bytes) -> bool:
    if header:
        from .harness import _decode_header
        try:
            if isinstance(_decode_header(header.strip()), dict):
                return True
        except Exception:  # noqa: BLE001
            pass
    if status in (400, 402):
        try:
            j = loads(body or b"null")
        except ValueError:
            return False
        return isinstance(j, dict) and "error" in j
    return False


def unpaid_head(url: str, get_status: int, *, timeout: float = 15, opener: Opener | None = None,
                get_pr: Any = None) -> CheckResult:
    """R16a on a route whose unpaid GET was answered get_status. The caller checks the operator's permission. With
    get_pr, the GET's decoded PaymentRequired, a HEAD 402 whose bazaar info differs from it gets a warning line
    (XC-146)."""
    from .harness import result
    if get_status != 402:
        return result(R16A, False, {"get_status": get_status, "error": "the route did not answer an unpaid GET with 402"})
    try:
        h = _send(url, "HEAD", {}, timeout, opener)
    except RequestBudgetExceeded as e:
        return _cap_result(R16A, e)
    except Exception as e:  # noqa: BLE001
        return result(R16A, False, {"get_status": get_status, "head_status": None,
                                    "error": f"no answer to the unpaid HEAD: {repr(e)[:160]}"})
    status, pr = h["status"], h["headers"].get("payment-required")
    offers = _offers(pr)
    payment_response = bool(h["headers"].get("payment-response"))
    refused = status == 405 and not payment_response
    ok = (status == 402 and offers > 0) or refused
    detail: dict[str, Any] = {"get_status": get_status, "head_status": status, "head_payment_required": bool(pr),
                              "head_offers": offers}
    if status == 405:
        detail.update({"allow": h["headers"].get("allow"), "head_payment_response": payment_response})
        if not str(h["headers"].get("allow") or "").strip():
            detail["warnings"] = [{"severity": "warning", "warning": NO_ALLOW}]
    if refused:
        detail["note"] = "HEAD is refused with 405 before any handler runs, so it is never served for free"
    elif 200 <= status < 300:
        detail["error"] = "an unpaid HEAD reached the protected handler"
    elif not ok:
        detail["error"] = "the unpaid HEAD was neither answered 402 with a PAYMENT-REQUIRED offer nor refused with 405"
    mismatch = bazaar_mismatch(get_pr, _decoded(pr)) if status == 402 else None
    if mismatch:
        detail["warnings"] = [mismatch]
    return result(R16A, ok, detail)


def malformed_header(url: str, get_status: int, *, timeout: float = 15, opener: Opener | None = None) -> CheckResult:
    """R24 on a route whose unpaid GET was answered get_status: one GET per malformed PAYMENT-SIGNATURE value."""
    from .harness import result
    if get_status != 402:
        return result(R24, False, {"status": get_status,
                                   "error": "the route did not answer an unpaid request with 402, so nothing was graded"})
    cases: list[dict[str, Any]] = []
    not_sent = 0
    budget = ""
    values = list(MALFORMED_HEADERS.items())
    # The tier-1 run has room for the original five values and not twelve: grade those five, complete, inside the cap.
    # An uncapped run, or one with room for all twelve, still sends every value as in 1.7.0.
    left = _cap_left(opener)
    if left is not None and REQUESTS["R24"] <= left < len(values):
        values = values[:REQUESTS["R24"]]
    for i, (name, value) in enumerate(values):
        t0 = time.time()
        try:
            r = _send(url, "GET", {"PAYMENT-SIGNATURE": value}, timeout, opener)
        except RequestBudgetExceeded as e:
            # XC-133: --max-requests ran out part-way. Keep every case already sent, with its status; the values not
            # sent were not checked, so the result is incomplete and never a pass.
            not_sent = len(values) - i
            budget = str(e)
            break
        except Exception as e:  # noqa: BLE001
            cases.append({"header": name, "status": 0, "structured_error": False, "pass": False,
                          "error": f"no answer: {repr(e)[:160]}"})
            continue
        st = r["status"]
        structured = _structured(st, r["headers"].get("payment-required"), r["body"])
        ok = st in (400, 402) and structured
        case: dict[str, Any] = {"header": name, "status": st, "structured_error": structured, "pass": ok,
                                "ms": int((time.time() - t0) * 1000)}
        if not ok:
            case["body"] = r["body"][:200].decode("utf-8", "replace")
        cases.append(case)
    failed = [c for c in cases if not c["pass"]]
    worst = next((c for c in failed if c["status"] >= 500), None) or next(
        (c for c in failed if c["status"] == 0), None) or (failed[0] if failed else None)
    detail: dict[str, Any] = {"cases": cases, "facilitator_calls": None}
    if worst:
        detail["error"] = (f"a malformed header ({worst['header']}) got {worst['status']}" if worst["status"] >= 500
                           else f"a malformed header ({worst['header']}) got no answer: the connection was dropped"
                           if worst["status"] == 0 else
                           f"a malformed header ({worst['header']}) got {worst['status']} without a structured error")
    if not_sent:
        detail["incomplete"] = True
        detail["not_sent"] = not_sent
        detail["budget"] = budget
        detail.setdefault("error", f"incomplete: --max-requests was reached after {len(cases)} of "
                                   f"{len(values)} malformed values; {not_sent} were not sent")
        if not cases:
            detail["reason"] = "request cap"
            entry = result(R24, False, detail)
            return cast(CheckResult, {**entry, "status": "not_run"})
    # An incomplete R24 with no failed case is a warning, not an error: it is never a pass, but a run that hits
    # --max-requests inside R24 keeps the exit code it had in 1.7.0 (--fail-on-error counts errors only).
    return result(R24, not failed and not not_sent, detail, severity="warning" if not_sent and not failed else "error")
