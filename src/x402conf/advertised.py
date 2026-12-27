"""P17 (XC-406): what a seller advertises, held against what its server answers.

The seller writes the list (docs/ADVERTISED.md); this module reads it, refuses a list it may not run before anything is
sent, and then sends one unpaid request for each row: a GET, or the POST, PUT or PATCH the row names with a body of its own
(XC-421), which off loopback needs the operator's permission. No redirect is followed, nothing is paid or signed, and nothing
is fetched but the addresses in the list, once each and only on the origins it names.

ts/src/advertised.ts is its twin, sentence for sentence: a text here never repeats what Python itself says of an error, because
another language says it otherwise. tests/test_advertised_both.py runs both on the same lists and the same server."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import harness as H
from . import pacing as PG
from .pacing import RequestBudgetExceeded
from .untrusted import loads

SCHEMA = "x402-conformance.advertised/1"
MAX_ROWS = 50
WITH_BODY = ("POST", "PUT", "PATCH")
BODY_MAX = 64 * 1024
JSON_TYPE = "application/json"
_TYPE = re.compile(r"[A-Za-z0-9!#$&^_.+-]{1,100}/[A-Za-z0-9!#$&^_.+-]{1,100}(;[ -~]{0,200})?\Z")
# An address both languages read alike: plain ASCII, and a host that is written as it is asked for.
_URL = re.compile(r"(https?)://(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::([0-9]*))?((?:[/?#][!-~]*)?)\Z", re.I | re.A)
TERMS = ("network", "asset", "payTo", "amount")
SOURCES = ("generated", "hand-written")
P17 = ("P17 each address a seller advertises answers 402 with the terms it advertises (no rule in the pinned spec: graded "
       "only from the seller's own list)")


class ListRefused(ValueError):
    """The list may not be run: nothing was sent."""


def _parts(url: Any) -> tuple[str, str, int, str, str] | None:
    """(scheme, host, port or 0, path, query) of an address, or None for one that readers of an address don't read alike: a
    backslash, a user part, a letter outside ASCII, an escape in the host, or a part of the path that is . or .."""
    m = _URL.match(url) if isinstance(url, str) and "\\" not in url else None
    if m is None:
        return None
    scheme, host, digits = m[1].lower(), m[2].lower(), (m[3] or "").lstrip("0")
    port = int(digits or 0) if len(digits) <= 5 else 65536
    path, _, query = m[4].split("#", 1)[0].partition("?")
    if any(x.lower().replace("%2e", ".") in (".", "..") for x in path.split("/")) or port > 65535 or not host.rstrip("."):
        return None
    if host[0] == "[":
        try:
            ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            return None
    return scheme, host, port, path, query


def origin(url: Any) -> str | None:
    """The origin of an http(s) URL in one form, or None when there is none: no user part, no other scheme."""
    p = _parts(url)
    if p is None:
        return None
    scheme, host, port, _path, _query = p
    return f"{scheme}://{host.rstrip('.')}" + (f":{port}" if port and port != {"http": 80, "https": 443}[scheme] else "")


def listed(path: str) -> bytes:
    """The bytes of the list, or ListRefused, which says why there are none."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        raise ListRefused("the file is not there") from None
    except IsADirectoryError:
        raise ListRefused("it is a folder and no file") from None
    except OSError:
        raise ListRefused("the file can't be read") from None


def _method(row: dict[str, Any]) -> str:
    return str(row.get("method") or "GET").upper()


def read(text: str | bytes) -> tuple[list[str], list[dict[str, Any]]]:
    """(origins, rows) of a list that may be run; ListRefused, with the row's number, for any other."""
    try:
        doc = loads(text.decode("utf-8-sig") if isinstance(text, bytes) else text)
    except ValueError:   # nested too deep to read is no list either
        raise ListRefused("the list is not JSON that can be read") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ListRefused(f"the list must say \"schema\": \"{SCHEMA}\"")
    named, rows = doc.get("origins"), doc.get("rows")
    if not isinstance(named, list) or not named:
        raise ListRefused("the list names no origins")
    origins = []
    for n, o in enumerate(named, 1):
        if not isinstance(o, str):
            raise ListRefused(f"origin {n} is not a string")
        one, parts = origin(o), _parts(o)
        if one is None or parts is None or parts[3] not in ("", "/") or parts[4]:
            raise ListRefused(f"{json.dumps(o)} is not an origin (scheme and host, no path)")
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
        for k in ("body_file", "content_type"):
            if k in r and not (isinstance(r[k], str) and r[k]):
                raise ListRefused(f"row {n}: {k} is a string")
        if "body_file" in r and _method(r) not in WITH_BODY:
            raise ListRefused(f"row {n}: body_file goes with method {', '.join(WITH_BODY)}, and the row says {_method(r)}")
        if "content_type" in r and "body_file" not in r:
            raise ListRefused(f"row {n}: content_type says what body_file holds, and the row names none")
        if "content_type" in r and not _TYPE.match(r["content_type"]):
            raise ListRefused(f"row {n}: content_type is a media type, such as {JSON_TYPE}")
        at = origin(r["url"])
        if at is None:
            raise ListRefused(f"row {n}: its url is no http or https address without a user part "
                              "(in ASCII, no backslash, no part . or .. in its path)")
        if not at.startswith("https:") and not PG.is_loopback(r["url"]):
            raise ListRefused(f"row {n}: {at} is not https")
        if at not in origins:
            raise ListRefused(f"row {n}: {at} is not one of the origins the list names")
    return origins, rows


def bodies(rows: list[dict[str, Any]], folder: str) -> dict[int, bytes]:
    """The body of each row that names a body_file, by the row's number, all read before anything is sent. A file outside the
    list's own folder (a link that leads out of it too), one that is not there and one over BODY_MAX is ListRefused."""
    home = os.path.realpath(folder)
    out: dict[int, bytes] = {}
    for n, r in enumerate(rows, 1):
        name = r.get("body_file")
        if name is None:
            continue
        shown = json.dumps(name)
        try:
            path = os.path.realpath(os.path.join(home, name))
            if os.path.isabs(name) or os.path.commonpath([home, path]) != home:
                raise ListRefused(f"row {n}: body_file {shown} is not in the folder of the list")
            if not os.path.isfile(path):
                raise ListRefused(f"row {n}: body_file {shown} is not there, or is no file")
            with open(path, "rb") as f:
                data = f.read(BODY_MAX + 1)
        except (OSError, UnicodeError):
            raise ListRefused(f"row {n}: body_file {shown} can't be read") from None
        except ListRefused:
            raise
        except ValueError:   # a name no file system takes, or a path on another drive
            raise ListRefused(f"row {n}: body_file {shown} is no file name") from None
        if len(data) > BODY_MAX:
            raise ListRefused(f"row {n}: body_file {shown} is larger than {BODY_MAX} bytes")
        out[n] = data
    return out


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
        "differs": differ, "advertised": {k: row[k] for k in differ}, "live": {k: H._as_sent(near[k]) for k in differ}}


def _not_asked(row: dict[str, Any], n: int, sent: Mapping[int, bytes], permission: str | None) -> str | None:
    """Why this row is not asked for, or None when it may be."""
    method = _method(row)
    if method == "GET":
        return None
    if method not in WITH_BODY:
        return f"the row says {method}, and only GET, {', '.join(WITH_BODY)} are sent"
    if "body_file" not in row:
        return f"the row says {method} and names no body_file, and nothing is sent without one"
    if n not in sent:
        return "its body_file was not read"
    if not PG.is_loopback(row["url"]) and not (permission or "").strip():
        return f"a {method} off loopback is sent only with --operator-permission"
    return None


def _no_answer(e: BaseException, timeout: float) -> str:
    why = H.no_answer(e, timeout)
    return "gave an answer that can't be read" if why is None else f"gave no answer: {why}"


def _utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run(origins: list[str], rows: list[dict[str, Any]], *, timeout: float = 15, opener: Callable[..., Any] | None = None,
        sent: Mapping[int, bytes] | None = None, operator_permission: str | None = None,
        requests: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """One unpaid request for each row that may be asked, in the list's order. What was not checked is never called passed.
    `sent` holds the rows' bodies (bodies()). `requests` is the pacer's own record: a row that waited for its turn was asked
    when its request left, not when its turn began."""
    lines: list[dict[str, Any]] = []
    capped = None
    for n, row in enumerate(rows, 1):
        method = _method(row)
        line: dict[str, Any] = {"row": n, "url": row["url"], "source": row["source"], "method": method}
        lines.append(line)
        if capped is not None:
            line.update(result="not_reached", why=capped)
            continue
        if (no := _not_asked(row, n, sent or {}, operator_permission)) is not None:
            line.update(result="not_checked", why=no)
            continue
        before, at = len(requests), _utc()
        try:
            answer = H.fetch_402(row["url"], timeout=timeout, opener=opener, method=method,
                                 body=None if method == "GET" else (sent or {})[n], operator_permission=operator_permission,
                                 content_type=row.get("content_type", JSON_TYPE))
        except RequestBudgetExceeded:
            capped = "the request cap (--max-requests) was reached"
            line.update(result="not_reached", why=capped)
            continue
        except Exception as e:  # noqa: BLE001
            line.update(result="fail", asked_at=requests[-1]["at"] if len(requests) > before else at, status=None,
                        why=_no_answer(e, timeout))
            continue
        ok, why, more = grade(row, answer["status"], H.offers_of(answer))
        line.update(result="pass" if ok else "fail", asked_at=requests[-1]["at"] if len(requests) > before else at,
                    status=answer["status"], ms=answer["ms"], why=why, **more)
    count = {k: sum(1 for x in lines if x["result"] == k) for k in ("pass", "fail", "not_checked", "not_reached")}
    detail: dict[str, Any] = {"rows": lines, "count": count}
    if not any(count[k] for k in ("pass", "fail", "not_reached")):   # what the run says for its reason when nothing was graded
        detail["reason"] = f"no row was asked; row 1: {lines[0]['why']}"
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
            out += [f"  {x['result'].replace('_', ' ')}: row {x['row']}, {x['method']} {x['url']}"
                    + (f" at {x['asked_at']}" if "asked_at" in x else "") + f": {x['why']}" for x in some]
    c = d["count"]
    last = f"P17: {c['pass']} of {len(d['rows'])} rows passed, {c['fail']} failed"
    if c["not_checked"]:
        last += f", {c['not_checked']} not checked (another method than GET)"
    if c["not_reached"]:
        last += f", {c['not_reached']} not reached (the request cap)"
    if not c["pass"] and not c["fail"]:
        last += ". No row was graded, and that is no pass"
    return [*out, last]
