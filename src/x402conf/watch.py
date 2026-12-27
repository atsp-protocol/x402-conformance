"""`x402conf watch --url URL --state FILE` (XC-379): a project looks at its own paid URL and hears what changed since last time.

It sends one unpaid GET, and a second one 30 seconds later only when the first had no answer. The answer is graded as `x402conf
resource` grades it and compared with the state file of the run before. Three things are an event, and nothing else is: a check
that passed and now fails, or failed and now passes; a change of the terms (network, asset, recipient and amount of each
offer); no answer to two requests in a row. The first run has nothing to compare with: it raises no event and names every
check that fails.

The state holds ids with their status, the terms and the time, and no body and no header. Whoever answers at the URL writes
the terms, and they may stand in a public issue: a value goes there only in the plain form such a value has, any other one as
a mark."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Any, Final

from . import harness as H
from .fix_page import fixes

SCHEMA: Final = "x402-conformance.watch-state/1"
RESULT: Final = "x402-conformance.watch/1"
AGAIN_S: Final = 30.0
FIELDS: Final = ("network", "asset", "payTo", "amount")
_PLAIN: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,127}\Z")
_ID: Final = re.compile(r"[A-Z]{1,2}[0-9]{1,3}[a-z]?\Z")
MAX_OFFERS: Final = 50


class StateRefused(ValueError):
    """The state file is there and is none of this command's: nothing was sent."""


def shown(v: Any) -> str | None:
    """A value of an offer as it may be kept and shown: itself in its plain form, else a mark that changes when it does."""
    if v is None:
        return None
    if isinstance(v, str) and _PLAIN.match(v):
        return v
    raw = json.dumps(v, sort_keys=True, ensure_ascii=True, default=str).encode()
    return "unreadable-" + hashlib.sha256(raw).hexdigest()[:12]


def terms_of(answer: dict[str, Any]) -> list[dict[str, str | None]]:
    """The four terms of each offer, sorted, so that another order of the same offers is no change."""
    out = []
    for o in H.offers_of(answer)[:MAX_OFFERS]:
        a = o if isinstance(o, dict) else {}
        amount = a.get("amount", a.get("maxAmountRequired"))
        out.append({k: shown(amount if k == "amount" else a.get(k)) for k in FIELDS})
    return sorted(out, key=lambda t: json.dumps(t, sort_keys=True))


def read_state(raw: bytes | None, url: str) -> dict[str, Any] | None:
    """The state of the run before, or None when there is none, or when it is of another URL. A file that is something else is
    refused: it is not written over."""
    if raw is None or not raw.strip():
        return None
    try:
        s = json.loads(raw)
    except (ValueError, RecursionError):
        raise StateRefused("the state file is no JSON") from None
    if not isinstance(s, dict) or s.get("schema") != SCHEMA or not isinstance(s.get("checks"), dict) or not isinstance(
            s.get("terms"), list) or not all(isinstance(k, str) and _ID.match(k) and v in ("pass", "fail")
                                             for k, v in s["checks"].items()):
        raise StateRefused(f"the state file is no {SCHEMA}")
    return s if s.get("url_sha256") == _of(url) else None


def _of(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def _utc(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _terms(before: list[Any], after: list[Any], quote: str = "") -> str:
    """The sentence of a change. `quote` is a backtick for Markdown: GitHub makes a link of a bare www. word, of GH-1 and of a
    commit's hash, and a recipient of that form must not become one in the very notice that says the recipient changed."""
    def spell(offers: list[Any]) -> str:
        said = [", ".join(f"{k} {quote}{t[k]}{quote}" if t.get(k) else f"{k} none" for k in FIELDS) for t in offers]
        return "; ".join(said) or "none"
    return f"The terms changed. Before: {spell(before)}. Now: {spell(after)}."


def watch(url: str, before: dict[str, Any] | None, *, opener: Callable[..., Any] | None = None, timeout: float = 15,
          sleep: Callable[[float], None] = time.sleep,
          wall: Callable[[], float] = time.time) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the new state, the result) of one look at `url`."""
    answer, asked = None, 0
    why = ""
    for turn in (1, 2):
        if turn == 2:
            sleep(AGAIN_S)
        asked = turn
        try:
            answer = H.fetch_402(url, timeout=timeout, opener=opener)
            break
        except H.UsageError:
            raise
        except Exception as e:  # noqa: BLE001
            why = type(e).__name__   # the kind alone: its text may be what the server sent in place of an answer
    now = _utc(wall())
    old_checks: dict[str, str] = dict(before["checks"]) if before else {}
    old_terms: list[Any] = list(before["terms"]) if before else []
    state = {"schema": SCHEMA, "url_sha256": _of(url), "at": now, "answered": answer is not None, "graded": False,
             "checks": old_checks, "terms": old_terms}
    events: list[dict[str, Any]] = []
    result: dict[str, Any] = {"schema": RESULT, "at": now, "requests": asked, "first_run": before is None, "graded": False,
                              "events": events, "failing": [], "terms_changed": False, "all_pass": False, "results": []}
    if answer is None:
        result["note"] = f"no answer to two requests, 30 seconds apart: {why}"
        if before is None or before.get("answered") is not False:
            if before is not None:
                events.append({"kind": "no_answer", "text": "The URL gave no answer, and none 30 seconds later."})
        return state, result
    from .cli import public_warning, warnings_of  # noqa: PLC0415  cli.py imports this module
    found = H.check_402(answer)
    # XC-483: each warning, as `resource` says it; a value of the seller's that has no plain form stands there as a mark
    if warned := [{**w, "warning": public_warning(w["warning"])} for w in warnings_of(found)]:
        result["warnings"] = warned
    graded = [c for c in found if c.get("status") in (None, "pass", "fail")]
    checks = {c["check"].split(" ")[0]: "pass" if c["pass"] else "fail" for c in graded}
    if not checks:
        # what `resource` calls not applicable: the URL is no paid route now. It is no pass, and what was known stays
        result["note"] = f"could not be graded: the URL answered {answer['status']} and asked for no payment"
        return state, result
    terms = terms_of(answer)
    state |= {"graded": True, "checks": checks, "terms": terms}
    failing = sorted(k for k, v in checks.items() if v == "fail")
    # each check by its name and result, and no detail: a detail may hold what the server sent (its warnings stand above)
    result |= {"graded": True, "failing": failing, "all_pass": not failing,
               "results": [{"check": c["check"], "pass": c["pass"], "severity": c["severity"]} for c in graded]}
    if before is not None and old_checks:
        for k in sorted(set(checks) & set(old_checks)):
            if checks[k] != old_checks[k]:
                events.append({"kind": "check", "text": f"{k} passed before and fails now." if checks[k] == "fail"
                               else f"{k} failed before and passes now."})
        # P1 alone answers for a route whose 402 can't be read any more: the terms are then unknown and not changed
        if terms != old_terms and terms:
            result["terms_changed"] = True
            events.append({"kind": "terms", "text": _terms(old_terms, terms), "before": old_terms, "after": terms})
        if not terms:
            state["terms"] = old_terms
    return state, result


def lines_of(result: dict[str, Any], quote: str = "") -> list[str]:
    """What a person reads."""
    out = []
    if result["first_run"]:
        out.append("first run: the state is written, and there is nothing to compare with")
    if result.get("note"):
        out.append(result["note"] + ". This is no pass")
    out += ["event: " + (_terms(e["before"], e["after"], quote) if e["kind"] == "terms" else e["text"])
            for e in result["events"]]
    if result["graded"]:
        out.append("failing now: " + ", ".join(result["failing"]) if result["failing"] else "every graded check passes")
        if not result["events"] and not result["first_run"]:
            out.append("no change since the last run")
    return out


def markdown(result: dict[str, Any]) -> str:
    """The same for an issue. Each value of an offer went through shown(), and so did each one in a warning: nothing a server
    sent can be markup or a mention."""
    out = [f"x402 watch, {result['at']}", ""]
    out += [f"- {x}" for x in lines_of(result, "`")]
    out += [f"- `WARNING {w['check']}: {w['warning']}`" for w in result.get("warnings") or []]
    if result["failing"]:
        out += ["", f"How to fix a failing check: {fixes()}"]
    return "\n".join(out) + "\n"
