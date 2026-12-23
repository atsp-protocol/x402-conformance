#!/usr/bin/env python3
"""XC-362: docs/LOAD.md, one row for each load run on record, every number from its record.

    python3 tools/load_page.py          write docs/LOAD.md
    python3 tools/load_page.py --check  exit 1 when a record has no row, a row has no record, or a number is not the record's

The records are the .json files of evidence/agent-load/ (tools/agent_load.py) and evidence/load/. This tool reads files and
sends nothing. What a record doesn't say is shown as "not recorded" and never worked out.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PAGE = Path("docs/LOAD.md")
FOLDERS = (Path("evidence/agent-load"), Path("evidence/load"))
NONE = "not recorded"
COLUMNS = ("day (UTC)", "clients", "cache", "target", "requests", "completed", "p50 ms", "p95 ms", "p99 ms", "busy", "5xx",
           "from the cache", "seconds", "what the hosts ran", "record")

HEAD = """# How the hosted service behaves under load

Written by `python3 tools/load_page.py` from the records it links; don't edit it by hand. Every number stands in its record.

**What was measured.** Simulated agents that start together and walk the path a real agent takes on the hosted service:
read `llms.txt`, open the MCP connection, list the tools, ask for one explanation and run one check. The targets of those
checks are our own Range cases, which answer at once. Many of the answers come from the edge cache, and the column says how
many.

**What was not measured.** No throughput: the clients keep to a pace below the limit for one caller. No target that is slow,
dead or hostile. Not how long a full run waits for its turn, how long a new container takes to start under load, what the
service costs, or how it recovers when a container dies. No paid run was made. All requests of a run came from one machine,
and so from one address.

**No promise.** These are runs on our own hosts against our own targets, on one day each. They say nothing about your traffic,
and they are no service level.

"""
FOOT = """
The times are from a client's request to the end of its answer. "busy" is the share of answers that asked the client to come
back later, "5xx" the share of server errors. "{none}" means that the record doesn't hold the value.
"""


def records(root: Path) -> list[Path]:
    return sorted((p.relative_to(root) for f in FOLDERS for p in (root / f).glob("*.json")), key=lambda p: p.name)


def _num(v: Any) -> str:
    return NONE if isinstance(v, bool) or not isinstance(v, int | float) else f"{v:,}"


def _share(v: Any) -> str:
    return NONE if isinstance(v, bool) or not isinstance(v, int | float) else f"{v * 100:.4g}%"


def _day(path: Path) -> str:
    m = re.search(r"(\d{4})(\d{2})(\d{2})T\d{6}Z", path.name)
    return "-".join(m.groups()) if m else NONE


def _ran(root: Path, path: Path, d: dict[str, Any]) -> str:
    """The build the hosts ran: from the record, else from the note beside it that names its commit."""
    said = d.get("build")
    if isinstance(said, str) and re.fullmatch(r"[0-9a-f]{7,40}", said):
        return f"`{said[:8]}`"
    note = (root / path).with_suffix(".md")
    text = " ".join(note.read_text(encoding="utf-8").split()) if note.is_file() else ""
    m = re.search(r"ran the build of commit ([0-9a-f]{7,40})", text)
    return f"`{m[1][:8]}`" if m else NONE


def row(root: Path, path: Path) -> list[str]:
    d = json.loads((root / path).read_text(encoding="utf-8"))
    ms = d.get("latency_ms") if isinstance(d.get("latency_ms"), dict) else {}
    agents = d.get("schema") == "x402-conformance.agent-load/1"   # its one way of running: the agent path, the Range
    clients = d.get("agents", d.get("clients"))
    return [_day(path), _num(clients), "allowed" if agents else str(d.get("mode") or NONE),
            "the Range" if agents else str(d.get("target") or NONE), _num(d.get("requests")),
            f"{_num(d.get('completed'))} of {_num(clients)}", *(_num(ms.get(p)) for p in ("p50", "p95", "p99")),
            _share(d.get("busy_share")), _share(d.get("five_xx_share")), _num(d.get("cache_hits")), _num(d.get("seconds")),
            _ran(root, path, d), f"[{path.name}](../{path.as_posix()})"]


def build(root: Path) -> str:
    line = lambda cells: "| " + " | ".join(cells) + " |"   # noqa: E731
    table = [line(list(COLUMNS)), "|" + "---|" * len(COLUMNS), *(line(row(root, p)) for p in records(root))]
    return HEAD + "\n".join(table) + "\n" + FOOT.format(none=NONE)


def problems(root: Path) -> list[str]:
    page = root / PAGE
    if not page.is_file():
        return [f"{PAGE} is missing"]
    text, want = page.read_text(encoding="utf-8"), build(root)
    if text == want:
        return []
    out: list[str] = []
    rows = {m[1]: line for line in text.splitlines() if (m := re.search(r"\]\(\.\./(evidence/[^)]+)\) \|$", line))}
    for p in records(root):
        have = rows.pop(p.as_posix(), None)
        if have is None:
            out.append(f"{p} has no row")
            continue
        for name, a, b in zip(COLUMNS, [c.strip() for c in have.strip("|").split("|")], row(root, p), strict=False):
            if a != b:
                out.append(f"{p}: {name} is {a} on the page and {b} in the record")
    out += [f"a row names {p}, which is no record here" for p in rows]
    return out or ["the text around the table is not what the tool writes"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 unless the page is what the records give")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not a.check:
        (root / PAGE).write_text(build(root), encoding="utf-8")
        print(f"wrote {PAGE}: {len(records(root))} run(s)")
        return 0
    bad = problems(root)
    for b in bad:
        print(f"load page: {b}")
    print("load page: " + (f"{len(bad)} problem(s); run python3 tools/load_page.py" if bad
                           else f"current, {len(records(root))} run(s)"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
