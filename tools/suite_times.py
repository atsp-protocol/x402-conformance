#!/usr/bin/env python3
"""Seconds per test module from GitHub job logs of a `python -m unittest ... -v` run (task XC-174).

    python3 tools/suite_times.py LOG [LOG ...] [--run-id ID] [--out FILE]

GitHub stamps each log line when the line ends. With -v, unittest ends a test's line with its status ("... ok",
"... FAIL", "... skipped 'why'"), so a test's seconds run from the previous test's status line to its own. A test
with a docstring prints its status on the docstring's line, and a test that prints a warning first prints its
status on a later line of its own ("ok"); both end at that later status line. The first test starts where unittest
started timing: the 'Ran N tests in S s' line's stamp minus S, so the modules add up to the reported time. Only the
first 'Ran' line counts (later CI steps run tests again). A log with no 'Ran' line, or whose status lines are not N,
is refused (exit 1). A test's module is the first part of its id, e.g. test_parity in
'test_x (test_parity.Class.test_x)'.

Prints one JSON object: {"run_id": ..., "jobs": [{"log": NAME, "ran": N, "reported_s": S, "total_s": T,
"modules": {MODULE: SECONDS}}]}, with seconds rounded to 0.1 and keys sorted. --out also writes it to FILE."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)Z ?(.*)$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
HEADER = re.compile(r"^(test\w*) \(([A-Za-z_][\w.]*)\)")
STATUS = r"(ok|FAIL|ERROR|skipped(?: .*)?|expected failure|unexpected success)"
STATUS_TAIL = re.compile(r"\.\.\. " + STATUS + r"$")
STATUS_ALONE = re.compile(r"^" + STATUS + r"$")
RAN = re.compile(r"^Ran (\d+) tests? in ([0-9.]+)s$")


class Refused(Exception):
    pass


def _ts(s: str) -> float:
    head, _, frac = s.partition(".")
    t = dt.datetime.strptime(head, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
    return t + (float("0." + frac[:6]) if frac else 0.0)


def parse(text: str) -> dict:
    """Module seconds of the first unittest run in one job log."""
    events: list[tuple[float, str]] = []  # (status stamp, module)
    current: str | None = None  # module of the test whose status has not been seen yet
    for raw in text.splitlines():
        m = STAMP.match(raw)
        if not m:
            continue
        ts, line = _ts(m.group(1)), ANSI.sub("", m.group(2)).rstrip()
        r = RAN.match(line)
        if r:
            n, reported = int(r.group(1)), float(r.group(2))
            if len(events) != n:
                raise Refused(f"{len(events)} test status lines, but the log says Ran {n}")
            start = ts - reported
            modules: dict[str, float] = {}
            prev = start
            for stamp, mod in events:
                modules[mod] = modules.get(mod, 0.0) + max(0.0, stamp - prev)
                prev = stamp
            return {"ran": n, "reported_s": round(reported, 1),
                    "total_s": round(sum(modules.values()), 1),
                    "modules": {k: round(v, 1) for k, v in sorted(modules.items())}}
        h = HEADER.match(line)
        if h:
            current = h.group(2).split(".")[0]
            if STATUS_TAIL.search(line):
                events.append((ts, current))
                current = None
            continue
        if current is not None and (STATUS_TAIL.search(line) or STATUS_ALONE.match(line)):
            events.append((ts, current))
            current = None
    raise Refused("no 'Ran N tests in S s' line")


def main(argv: list[str]) -> int:
    args = argv[1:]
    run_id = out = None
    logs: list[str] = []
    i = 0
    while i < len(args):
        if args[i] in ("--run-id", "--out") and i + 1 < len(args):
            if args[i] == "--run-id":
                run_id = args[i + 1]
            else:
                out = args[i + 1]
            i += 2
            continue
        if args[i].startswith("-"):
            print(__doc__)
            return 2
        logs.append(args[i])
        i += 1
    if not logs:
        print(__doc__)
        return 2
    jobs = []
    for path in logs:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                res = parse(f.read())
        except Refused as e:
            print(f"suite_times: {path}: refused: {e}", file=sys.stderr)
            return 1
        jobs.append({"log": os.path.basename(path), **res})
    doc = json.dumps({"run_id": run_id, "jobs": jobs}, sort_keys=True, indent=1)
    print(doc)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(doc + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
