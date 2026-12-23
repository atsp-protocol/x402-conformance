"""P17 (XC-406): what a seller advertises, held against what its server answers.

The seller writes the list (docs/ADVERTISED.md); this module reads it, refuses a list it may not run before anything is
sent, and then sends one unpaid GET for each row. No redirect is followed, nothing is paid or signed, and nothing is
fetched but the addresses in the list, once each and only on the origins it names."""
from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable
from typing import Any

from . import harness as H
from . import pacing as PG
from .pacing import RequestBudgetExceeded

SCHEMA = "x402-conformance.advertised/1"
MAX_ROWS = 50
TERMS = ("network", "asset", "payTo", "amount")
SOURCES = ("generated", "hand-written")
P17 = ("P17 each address a seller advertises answers 402 with the terms it advertises (no rule in the pinned spec: graded "
       "only from the seller's own list)")


class ListRefused(ValueError):
    """The list may not be run: nothing was sent."""


def origin(url: str) -> str | None:
    """The origin of an http(s) URL in one form, or None when there is none: no user part, no other scheme."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname or "@" in u.netloc or "\\" in url:
        return None
    host = u.hostname.lower().rstrip(".")
    default = {"http": 80, "https": 443}[u.scheme]
    return f"{u.scheme}://{f'[{host}]' if ':' in host else host}" + (f":{port}" if port and port != default else "")


def _method(row: dict[str, Any]) -> str:
    return str(row.get("method") or "GET").upper()


def read(text: str | bytes) -> tuple[list[str], list[dict[str, Any]]]:
    """(origins, rows) of a list that may be run; ListRefused, with the row's number, for any other."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError) as e:   # nested too deep to read is no list either
        raise ListRefused(f"the list is not JSON that can be read: {str(e)[:120]}") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ListRefused(f"the list must say \"schema\": \"{SCHEMA}\"")
    named, rows = doc.get("origins"), doc.get("rows")
    if not isinstance(named, list) or not named:
        raise ListRefused("the list names no origins")
    origins = []
    for o in named:
        one = origin(o)
        if one is None or urllib.parse.urlsplit(o).path not in ("", "/") or urllib.parse.urlsplit(o).query:
            raise ListRefused(f"{o!r} is not an origin (scheme and host, no path)")
        origins.append(one)
    if not isinstance(rows, list) or not rows:
        raise ListRefused("the list has no rows, so there is nothing to check")
    if len(rows) > MAX_ROWS:
        raise ListRefused(f"the list has {len(rows)} rows and at most {MAX_ROWS} are run")
    for n, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise ListRefused(f"row {n} is not an object")
        missing = [k for k in ("url", *TERMS) if not isinstance(r.get(k), str) or not r[k]]
        if missing:
            raise ListRefused(f"row {n} has no {', '.join(missing)} (each is a string)")
        if r.get("source") not in SOURCES:
            raise ListRefused(f"row {n}: source is {' or '.join(SOURCES)}")
        if "method" in r and not (isinstance(r["method"], str) and r["method"].isalpha()):
            raise ListRefused(f"row {n}: method is an HTTP method, such as GET")
        at = origin(r["url"])
        if at is None:
            raise ListRefused(f"row {n}: its url is no http or https address without a user part")
        if not at.startswith("https:") and not PG.is_loopback(r["url"]):
            raise ListRefused(f"row {n}: {at} is not https")
        if at not in origins:
            raise ListRefused(f"row {n}: {at} is not one of the origins the list names")
    return origins, rows


def _same(field: str, advertised: str, live: Any) -> bool:
    if not isinstance(live, str):
        return False
    if field in ("asset", "payTo") and advertised.lower().startswith("0x"):
        return advertised.lower() == live.lower()
    return advertised == live


def _terms(offer: Any) -> dict[str, Any]:
    """An offer's four terms, a V1 offer's under the V2 names."""
    o = offer if isinstance(offer, dict) else {}
    net = o.get("network")
    return {"network": H.V1_CAIP2.get(net, net) if isinstance(net, str) else net, "asset": o.get("asset"),
            "payTo": o.get("payTo"), "amount": o.get("amount", o.get("maxAmountRequired"))}


def grade(row: dict[str, Any], status: int, offers: list[Any]) -> tuple[bool, str, dict[str, Any]]:
    """(passed, what to say, more for the detail) of one row's answer."""
    if status != 402:
        if status == 200:
            return False, "answered 200 without asking for payment", {}
        return False, f"answered {status}, not 402" + (" (a redirect, not followed)" if 300 <= status < 400 else ""), {}
    if not offers:
        return False, "answered 402 with no offer that can be read", {}
    differ = min(([k for k in TERMS if not _same(k, row[k], t[k])] for t in map(_terms, offers)), key=len)
    if not differ:
        return True, "answered 402 with the advertised terms", {}
    near = next(t for t in map(_terms, offers) if [k for k in TERMS if not _same(k, row[k], t[k])] == differ)
    return False, f"no live offer has the advertised terms: {', '.join(differ)} differ" + ("s" if len(differ) == 1 else ""), {
        "differs": differ, "advertised": {k: row[k] for k in differ}, "live": {k: str(near[k])[:120] for k in differ}}


def run(origins: list[str], rows: list[dict[str, Any]], *, timeout: float = 15,
        opener: Callable[..., Any] | None = None) -> dict[str, Any]:
    """One unpaid GET for each row that is a GET, in the list's order. What was not checked is never called passed."""
    lines: list[dict[str, Any]] = []
    capped = None
    for n, row in enumerate(rows, 1):
        line: dict[str, Any] = {"row": n, "url": row["url"], "source": row["source"]}
        lines.append(line)
        if capped is not None:
            line.update(result="not_reached", why=capped)
            continue
        if _method(row) != "GET":
            line.update(result="not_checked", why=f"the row says {_method(row)}, and only GET is sent")
            continue
        try:
            answer = H.fetch_402(row["url"], timeout=timeout, opener=opener)
        except RequestBudgetExceeded:
            capped = "the request cap (--max-requests) was reached"
            line.update(result="not_reached", why=capped)
            continue
        except Exception as e:  # noqa: BLE001
            line.update(result="fail", why=f"gave no answer: {PG.no_answer(e)}")
            continue
        ok, why, more = grade(row, answer["status"], H.offers_of(answer))
        line.update(result="pass" if ok else "fail", status=answer["status"], ms=answer["ms"], why=why, **more)
    count = {k: sum(1 for x in lines if x["result"] == k) for k in ("pass", "fail", "not_checked", "not_reached")}
    detail = {"rows": lines, "count": count}
    check: dict[str, Any] = dict(H.result(P17, count["pass"] > 0 and not count["fail"] and not count["not_reached"], detail))
    if not count["fail"]:
        if count["not_reached"]:
            check["status"] = "not_run"
        elif not count["pass"]:
            check["status"] = "unsupported"
    return {"target": origins[0], "origins": origins, "mode": "resource-advertised", "checks": [check]}


def lines_of(result: dict[str, Any]) -> list[str]:
    """What a person reads: the generated rows, then the hand-written ones, and the count last."""
    d = result["checks"][0]["detail"]
    out = []
    for source in SOURCES:
        some = [x for x in d["rows"] if x["source"] == source]
        if some:
            out.append(f"{source} rows ({len(some)}):")
            out += [f"  {x['result'].replace('_', ' ')}: row {x['row']}, {x['url']}: {x['why']}" for x in some]
    c = d["count"]
    last = f"P17: {c['pass']} of {len(d['rows'])} rows passed, {c['fail']} failed"
    if c["not_checked"]:
        last += f", {c['not_checked']} not checked (another method than GET)"
    if c["not_reached"]:
        last += f", {c['not_reached']} not reached (the request cap)"
    if not c["pass"] and not c["fail"]:
        last += ". No row was graded, and that is no pass"
    return [*out, last]
