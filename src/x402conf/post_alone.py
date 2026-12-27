"""XC-462: what a GET's answer says of a route that may be paid on POST alone. Read from the answer in hand: nothing is
sent, since a POST can change something on a server that isn't ours. The words are the suite's own; ts/src/post-alone.ts
says the same."""

from __future__ import annotations

import json
from typing import Any

from . import pacing


def _json(body: Any) -> bool:
    try:
        json.loads(body if isinstance(body, bytes | str) else b"")
        return True
    except (ValueError, UnicodeDecodeError, RecursionError):
        return False


# The same word means two things: `live` here asks a payment service, `live` in TypeScript asks a paid route. Whoever
# gives one the other's address is told which command is meant, from the answer in hand.
A_PAYMENT_SERVICE = (
    "This is a payment service's list of what it supports (kinds), not a paid route: `x402conf live FACILITATOR_URL` "
    "(the Python package) asks that service, S0 to S4; give it the address without /supported.")
A_PAID_ROUTE = (
    "This address asks for a payment, so it is a paid route and no payment service: `x402conf resource URL` asks it, "
    "unpaid, as `x402conf-svm live --url URL` does.")
LIVE_ASKS_A_SERVICE = (
    "`x402conf live` asks a payment service for its /supported. If this address is a paid route, the command is "
    "`x402conf resource URL`.")


def payment_service(resp: dict[str, Any]) -> str | None:
    if resp["status"] != 200:
        return None
    try:
        doc = json.loads(resp.get("body") or b"")
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    kinds = doc.get("kinds") if isinstance(doc, dict) else None
    named = isinstance(kinds, list) and any(isinstance(k, dict) and isinstance(k.get("scheme"), str)
                                            and isinstance(k.get("network"), str) for k in kinds)
    return A_PAYMENT_SERVICE if named else None


def live(status: int | None, headers: Any = None, doc: Any = None) -> str | None:
    """What x402conf live says of an answer that is no list of kinds; an error or a limit says nothing of the address."""
    if isinstance(doc, dict) and isinstance(doc.get("kinds"), list):
        return None
    offer = (headers or {}).get("payment-required") or isinstance(doc, dict) and isinstance(doc.get("accepts"), list)
    if status == 402 or offer:
        return A_PAID_ROUTE
    if status is None or not 200 <= status < 500 or status in (401, 403, 408, 425, 429):
        return None
    return LIVE_ASKS_A_SERVICE


def hint(resp: dict[str, Any], method: str = "GET") -> str | None:
    if method.upper() != "GET":
        return None
    status, headers = resp["status"], resp.get("headers") or {}
    names = any(m.strip().upper() == "POST" for m in str(headers.get("allow") or "").split(","))
    if status == 404:
        seen = "This route answered 404 to a GET: the path may be wrong, or the route takes POST alone."
    elif status == 405 and names:
        seen = "This route answered 405 to a GET and names POST among the methods it takes: it may take POST alone."
    elif status == 200 and "payment-required" not in headers and not _json(resp.get("body")):
        seen = "This route answered 200 to a GET with something that is neither JSON nor an offer: it may take POST alone."
    else:
        return None
    url = resp.get("url")
    away = isinstance(url, str) and not pacing.is_loopback(url)
    return (f"{seen} If it does, ask it that way: resource --method POST --body FILE, with the JSON it reads in the file; "
            "probe takes the same two options."
            + (" Off loopback both need --operator-permission REF, the operator's written permission." if away else "")
            + " This run sent no POST.")
