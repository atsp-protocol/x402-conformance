"""Typed shapes used by the harness."""

from __future__ import annotations

from typing import Any, Literal, Protocol, TypedDict

Json = dict[str, Any]
Severity = Literal["error", "warning", "info"]


# "pass" is a Python keyword, so the functional TypedDict form is used.
_CheckResultRequired = TypedDict("_CheckResultRequired", {"check": str, "pass": bool, "severity": Severity, "detail": Any,
                                                          "profile": str, "basis": str})
# A result that was not graded carries a status ("not_run", "unsupported", "not_applicable"); a graded one does not.
# total=False makes it optional on Python 3.10 too, without typing.NotRequired (3.11+) or a dependency (deep-analysis P10).
class _CheckResultOptional(TypedDict, total=False):
    status: str


class CheckResult(_CheckResultRequired, _CheckResultOptional):
    """One check's result: the required fields, plus an optional status for a result that was not graded."""


class Facilitator(Protocol):
    """The two state-related facilitator calls (x402 V2 sections 7.1 and 7.2), as a facilitator double or adapter."""

    def verify(self, payload: Any, requirements: Json) -> Any: ...

    def settle(self, payload: Any, requirements: Json) -> Any: ...
