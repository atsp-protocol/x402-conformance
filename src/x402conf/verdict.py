"""XC-447: what a report says in one word, so that a program needn't work it out. ts/src/verdict.ts is its twin, word for word.

Every text here is the suite's own: nothing of a server's answer gets into `id`, `fix`, `verdict`, `not_tested` or
`exit_code_note`."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from . import spec as S
from .fix_page import fix_url
from .fix_texts import FIX_TEXTS

MONEY: Final = "Whether real money moves: no check pays on a main network."
NOT_TESTED: Final[Mapping[str, tuple[str, ...]]] = {
    "resource-402": ("Whether a payment is taken, settled once and answered with what was bought: nothing was paid.",
                     "Whether what is sold is worth its price, or is what its description says.", MONEY),
    "resource-server": ("How your own payment service behaves: the suite's stand-in took its place, "
                        "and it knows a fixed list of faults.",
                        "Your shop when its disk is full, or when its record of payments can't be written or read.",
                        "Several open payments at one restart, two copies of your shop, or a long and heavy load.",
                        "Whether what is sold is worth its price, or is what its description says.", MONEY),
    "facilitator-supported": ("Whether /verify and /settle refuse a bad payment: only /supported was asked.", MONEY),
    "facilitator": ("A payment by ERC-7710: F23 is for a later form of this command.",
                    "Your payment service on a real chain: a stand-in took the chain's place, and it knows one token on "
                    "Base Sepolia and one on Solana devnet.",
                    "Several payments at one moment, a long and heavy load, or a restart in the middle of a "
                    "settlement.", MONEY),
    "client": ("What your program does with the thing it bought.", "Sellers other than the suite's own.",
               "Whether a payment service would take what your program signed: the suite's stand-in reads no signature.",
               MONEY),
}
PASS_IS_NOT_THE_END: Final = ("A pass ends this list of checks and not your search: read your own payment code as well. "
                              "No check here tried:")
EXIT_CODE_NOTE: Final = ("x402conf resource, live and report end with 0 on a failed check unless --fail-on-error is given; "
                         "a warning fails no run, unless --fail-on-warning is given; read `verdict`, not the exit code alone")


def check_id(check: str) -> str:
    return check.split(" ")[0].rstrip(":")


def said(check: str, status: str) -> dict[str, str]:
    """`id` for every result, and `fix` for one that failed."""
    i = check_id(check)
    if i not in S.CATALOG:
        return {}
    return {"id": i, **({"fix": f"{FIX_TEXTS[i]} {fix_url(i)}"} if status == "fail" and i in FIX_TEXTS else {})}


FAMILY: Final = {"resource-server": "R", "resource-402": "P", "client": "C", "facilitator-supported": "S", "facilitator": "SF"}


def ungraded(kind: str, results: Sequence[Mapping[str, Any]]) -> list[str]:
    """The checks of this kind of run that this very run did not grade, by id: left out, or with nothing to grade them on."""
    family = FAMILY.get(kind)
    seen = {check_id(str(r.get("check"))) for r in results if r.get("status") in ("pass", "fail", "not_applicable")}
    left = [i for i, e in S.CATALOG.items() if family and i[:1] in family and "deprecated" not in e and i not in seen]
    left.sort(key=lambda i: (int("".join(c for c in i if c.isdigit()) or 0), i))
    return [f"{len(left)} checks of this kind, which this run did not grade: {', '.join(left)}."] if left else []


def members(kind: str, results: Sequence[Mapping[str, Any]], error: str | None, note: str = EXIT_CODE_NOTE) -> dict[str, Any]:
    states = [str(r.get("status")) for r in results]
    failed = any(r.get("status") == "fail" and r.get("severity") != "warning" for r in results)
    verdict = "fail" if failed else "not_graded" if error or "pass" not in states else "pass"
    return {"verdict": verdict,
            "complete": not error and bool(states) and all(s in ("pass", "fail", "not_applicable") for s in states),
            "not_tested": [*ungraded(kind, results), *NOT_TESTED.get(kind, (MONEY,))], "exit_code_note": note}
