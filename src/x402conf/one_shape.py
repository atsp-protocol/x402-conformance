"""XC-465: the members that make a command's whole document one report, as corpus/report.schema.json has it. A run over one
address or over several is a report of its kind at the top: `targets` names the addresses and `reports` holds the report of
each.

What a document of 2.1.0 had stays where it was for every 2.x. Two of those members have a name that the schema means otherwise:
`evidence` is the name of the results format there, and `results` has one row for each address (or, of `offline`, for each
build). The schema's own `evidence` and `results` stand in each report of `reports`."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

Json = dict[str, Any]


def _once(ids: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def summary(reports: Sequence[Mapping[str, Any]]) -> Json:
    """The counts of every address together. An id that failed at two of them counts twice in `failed` and is named once."""
    each = [r["summary"] for r in reports]
    out: Json = {"checks": sum(s["checks"] for s in each), "failed": sum(s["failed"] for s in each),
                 "failed_ids": _once(i for s in each for i in s["failed_ids"]),
                 "unsupported": any(s["unsupported"] for s in each)}
    for k in ("not_applicable", "deprecated"):
        if ids := _once(i for s in each for i in s.get(k, [])):
            out[k] = ids
    return out


def members(reports: Sequence[Json]) -> Json:
    """What stands at the top beside the members of today. With several addresses `target` names them all, one after the
    other: a reader that knows `target` alone must not take the first for the whole run."""
    if not reports:
        return {}
    target = ", ".join(str(r["target"]) for r in reports)
    alone = reports[0] if len(reports) == 1 else {}
    return {"schema": reports[0]["schema"], "kind": reports[0]["kind"], "via": reports[0]["via"], "links": reports[0]["links"],
            "target": target, "targets": [r["target"] for r in reports], "summary": summary(reports), "reports": list(reports),
            **({"error": alone["error"]} if "error" in alone else {})}
