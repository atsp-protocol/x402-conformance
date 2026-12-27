"""What a buyer's program acts on, in one block of a report (XC-407): the offers of the 402 that was read, what a payment sent
twice does, and what a failed call costs. It is made from results the report has already: no check, no request, no verdict is
added. Three words and no true or false: 'passed' only when every named check ran and passed, 'failed' when one failed, and
'not_tested' for everything else. The twin of ts/src/buyer-facts.ts; tests/test_buyer_facts.py holds both to the same answers.

What stands in a 402 is a stranger's text: a value that doesn't have the form of its field is null and is not repeated. A report
made here is the word of whoever ran it: reported_by is 'self_reported', and nothing in this package says otherwise."""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

from . import spec as S
from .untrusted import is_version

REPEATED: Final = ("R2", "R20b", "R35")
FAILED_CALL: Final = ("R36", "R33")
# Named still, for a program built for an older version (XC-385): until 2.2.0 failed_call named R15, and R36 took its place
# (XC-451). A deprecated check decides nothing: here it says not_tested whatever it found, and no state is made from it.
_NAMED_STILL: Final = ("R15",)
NOT_TESTED: Final = "not_tested"
_SCHEME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_EVM = re.compile(r"0x[0-9a-fA-F]{40}")
_AMOUNT = re.compile(r"[0-9]{1,78}")


def _text(v: Any, form: re.Pattern[str]) -> str | None:
    return v if isinstance(v, str) and form.fullmatch(v) else None


def _family(network: Any) -> str | None:
    if not isinstance(network, str):
        return None
    if network.startswith("eip155:") or network in S.EVM_V1_NAMES:
        return "evm"
    return "solana" if network.startswith("solana:") or network in S.SOLANA_V1_NAMES else None


def _address(v: Any, kind: str | None) -> str | None:
    if kind == "evm":
        return _text(v, _EVM)
    return v if kind == "solana" and isinstance(v, str) and S.is_solana_pubkey(v) else None


def _offer(offer: Any, version: Any) -> dict[str, str | None]:
    o: Mapping[str, Any] = offer if isinstance(offer, dict) else {}
    kind, network = _family(o.get("network")), o.get("network")
    caip2 = network if isinstance(network, str) and S.CAIP2.match(network) else None
    v1 = is_version(version, 1)
    return {"scheme": _text(o.get("scheme"), _SCHEME), "network": caip2, "asset": _address(o.get("asset"), kind),
            "amount": _text(o.get("maxAmountRequired" if v1 else "amount"), _AMOUNT),
            "payTo": _address(o.get("payTo"), kind)}


def _state(ids: Iterable[str], results: list[dict[str, Any]], still: Iterable[str] = ()) -> dict[str, Any]:
    by_check: dict[str, str] = {}
    for cid in ids:
        said = [NOT_TESTED if r.get("status") in ("unsupported", "not_applicable", "not_run")
                else "passed" if r["pass"] else "failed" for r in results if str(r["check"]).split(" ")[0].rstrip(":") == cid]
        by_check[cid] = "failed" if "failed" in said else "passed" if said and set(said) == {"passed"} else NOT_TESTED
    every = set(by_check.values())
    return {"state": "failed" if "failed" in every else "passed" if every == {"passed"} else NOT_TESTED,
            "by_check": {**by_check, **{cid: NOT_TESTED for cid in still}}}


def buyer_facts(results: list[dict[str, Any]], required: Any = None, manifest_sha256: str | None = None) -> dict[str, Any]:
    """`required` is the decoded PaymentRequired of the 402 that was read, or None when none was."""
    pr = required if isinstance(required, dict) else {}
    accepts = pr.get("accepts")
    return {"reported_by": "self_reported",
            "offers": [_offer(a, pr.get("x402Version")) for a in accepts] if isinstance(accepts, list) else NOT_TESTED,
            **({"manifest_sha256": manifest_sha256} if manifest_sha256 else {}),
            "repeated_payment": _state(REPEATED, results), "failed_call": _state(FAILED_CALL, results, _NAMED_STILL)}
