#!/usr/bin/env python3
"""XC-330: walk every check of agent/catalog.json on the route the catalogue names, on loopback.

    python3 tools/catalog_walk.py [--out FILE]     needs the built suite (cd ts && npm ci && npm run build)

For each check the record says one of two things:
  ran      every command, function or test file its 'where_it_runs' names does run it, and on that route the check passed a
           conforming build and failed a faulty one
  not_run  with a reason, allowed only for a route that needs a testnet payment or a third party's live service

How each kind of route is walked:
  x402conf offline, live, resource   one `x402conf demo` run (its conforming side) and its own faulty doubles; for live and
                                     resource also the suite's Range on loopback, one broken answer per check
  a command of either CLI            must list the check (--list-checks)
  a function of x402-conformance-svm must be exported, and be the one the check's own tests call
  a test file or class               must hold the check's tests
  the check's controls and faulty builds, as the catalogue names them, must have run and passed

A walk with any other outcome exits 1 and names the check. Nothing leaves loopback, and nothing is paid."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "x402-conformance.catalog-walk/1"
CLI_JS = "ts/dist/src/cli.js"
# The only reasons a check may be left unrun.
ALLOWED = ("needs a testnet payment", "needs a third party's live service")
FUNCTION = re.compile(r"(?:probe|check|run)[A-Z]\w+")


def label_parts(label: str) -> dict[str, list[str]]:
    """What a 'where_it_runs' label names: commands, library functions, test files and unittest targets. Names of Action
    inputs, pytest helpers and MCP tools are other doors to the same commands and are left out."""
    out: dict[str, list[str]] = {"commands": [], "functions": [], "files": [], "unittest": []}
    for t in re.findall(r"`([^`]+)`", label):
        if t.startswith(("x402conf ", "x402conf-svm ")):
            out["commands"].append(t)
        elif t.startswith("python3 -m unittest "):
            out["unittest"].append(t.rsplit(" ", 1)[1])
        elif t.startswith("ts/test/"):
            out["files"].append(t)
        elif FUNCTION.fullmatch(t):
            out["functions"].append(t)
    return out


def problems_of(check: dict[str, Any], facts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Why this check was not walked on the route it names (empty when it was), and what was seen."""
    cid, parts = check["id"], label_parts(check["where_it_runs"])
    bad, seen = [], []
    if not any(parts.values()):
        return [f"{cid}: its label names no command, function or test: {check['where_it_runs']}"], {}
    refs = check["controls"] + check["faulty_builds"]
    if not check["controls"] or not check["faulty_builds"]:
        bad.append(f"{cid}: no control or no faulty build is named")
    for ref in refs:
        kind, _, name = ref.partition(":")
        if kind in ("fault", "guard"):   # a double of the demo run: it must fail this very check
            if cid not in facts["doubles"].get(name, ()):
                bad.append(f"{cid}: {ref} did not run, or this check passed it")
        elif not facts["proved"].get(ref):
            bad.append(f"{cid}: {ref} did not run and pass")
    for command in parts["commands"]:
        program, mode = command.split()[:2]
        listed = facts["listed"].get(f"{program} {mode}")
        if listed is None or cid not in listed:
            bad.append(f"{cid}: `{program} {mode}` does not run it")
        else:
            seen.append(f"{program} {mode}")
    titles = [r[3:] for r in refs if r.startswith("ts:")]
    for fn in parts["functions"]:
        if fn not in facts["exported"]:
            bad.append(f"{cid}: {fn} is not exported by x402-conformance-svm")
        elif not parts["commands"] and not all(any(t in body and re.search(rf"\b{fn}\b", body)
                                                   for body in facts["ts_tests"].values()) for t in titles):
            bad.append(f"{cid}: its own tests do not call {fn}")
        else:
            seen.append(fn)
    for f in parts["files"]:
        if not titles or not all(t in facts["ts_tests"].get(os.path.basename(f), "") for t in titles):
            bad.append(f"{cid}: {f} does not hold its tests")
        else:
            seen.append(f)
    for target in parts["unittest"]:
        # the class may not hold every proof, but it must show both sides: a passing build and a faulty one
        if not all(any(r.startswith(f"py:{target}.") for r in side) for side in (check["controls"], check["faulty_builds"])):
            bad.append(f"{cid}: {target} does not hold a control and a faulty build of it")
        else:
            seen.append(target)
    # a check the Python CLI grades must give its own result there: a pass on the demo's build, a failure on a faulty one
    offline = "x402conf offline" in seen
    if offline or any(s in ("x402conf live", "x402conf resource") and cid in facts["python_graded"] for s in seen):
        passed, failed = facts["results"].get(cid, (False, False))
        if not passed:
            bad.append(f"{cid}: the command gave no passing result for it on a conforming build")
        if not failed:
            bad.append(f"{cid}: the command gave no failing result for it on a faulty build")
    return bad, {"seen": seen, "controls": len(check["controls"]), "faulty_builds": len(check["faulty_builds"])}


def walk(catalog: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    results, problems = [], []
    for check in catalog["checks"]:
        reason = facts.get("not_run", {}).get(check["id"])
        if reason:
            results.append({"id": check["id"], "result": "not_run", "route": check["where_it_runs"], "reason": reason})
            continue
        bad, seen = problems_of(check, facts)
        problems += bad
        if not bad:
            results.append({"id": check["id"], "result": "ran", "route": check["where_it_runs"], **seen})
    record = {"schema": SCHEMA, "suite_version": catalog["suite_version"], "checks": results}
    problems += record_problems(record, catalog)
    record["counts"] = {"catalogue": len(catalog["checks"]), "ran": sum(r["result"] == "ran" for r in results),
                        "not_run": sum(r["result"] == "not_run" for r in results)}
    return {"record": record, "problems": problems}


def record_problems(record: dict[str, Any], catalog: dict[str, Any]) -> list[str]:
    """A record accounts for exactly the catalogue's checks, once each, on the route it names, with allowed reasons only."""
    routes = {c["id"]: c["where_it_runs"] for c in catalog["checks"]}
    ids = [r["id"] for r in record["checks"]]
    out = [f"{i}: no result" for i in routes if i not in ids]
    out += [f"{i}: not in the catalogue" for i in ids if i not in routes]
    out += [f"{i}: more than one result" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for r in record["checks"]:
        if r["result"] == "not_run" and not str(r.get("reason", "")).startswith(ALLOWED):
            out.append(f"{r['id']}: not_run for a reason that is not allowed: {r.get('reason')!r}")
        elif r["result"] not in ("ran", "not_run"):
            out.append(f"{r['id']}: unknown result {r['result']!r}")
        if r["id"] in routes and r.get("route") != routes[r["id"]]:
            out.append(f"{r['id']}: walked on another route than the catalogue names")
    return out


# ---------------- what is run ----------------
def _json(args: list[str]) -> Any:
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise SystemExit(f"catalog_walk: {' '.join(args)} exited {r.returncode}: {r.stderr[-300:]}")
    return json.loads(r.stdout)


def listed_checks(catalog: dict[str, Any]) -> dict[str, set[str]]:
    out = {}
    for c in catalog["checks"]:
        for command in label_parts(c["where_it_runs"])["commands"]:
            program, mode = command.split()[:2]
            if f"{program} {mode}" not in out:
                run = [sys.executable, "-m", "x402conf"] if program == "x402conf" else ["node", CLI_JS]
                out[f"{program} {mode}"] = {x["id"] for x in _json([*run, mode, "--list-checks"])["checks"]}
    return out


def python_results() -> tuple[dict[str, tuple[bool, bool]], dict[str, set[str]]]:
    """Per check the Python CLI grades: did it pass a conforming build, and did it fail a faulty one. And per faulty
    double of the demo, the checks it failed."""
    from x402conf import harness as H
    from x402conf import range as R

    passed: set[str] = set()
    failed: set[str] = set()
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, "-m", "x402conf", "demo", "--dir", d], cwd=ROOT, capture_output=True, text=True,
                           timeout=180)
        if r.returncode:
            raise SystemExit(f"catalog_walk: x402conf demo exited {r.returncode}")
        doc = {n: json.loads(Path(d, n).read_text("utf-8"))["results"]
               for n in ("live.json", "resource-402.json", "offline.json")}
    for name in ("live.json", "resource-402.json"):
        for x in doc[name][0]["checks"]:
            (passed if x["pass"] else failed).add(x["check"].split()[0])
    doubles = {b: {x["check"].split()[0] for x in rows if not x["pass"]} for b, rows in doc["offline.json"].items()}
    passed |= {x["check"].split()[0] for x in doc["offline.json"]["reference"] if x["pass"]}
    failed |= set().union(*(ids for b, ids in doubles.items() if b != "reference"))
    srv = R.server(port=0)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    srv.RequestHandlerClass = R.handler_class(base)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for case in R.index(base)["cases"]:
            run = H.run_live if case["kind"] == "s" else H.run_resource
            if any(x["check"].split()[0] == case["id"] and not x["pass"] for x in run(case["url"])["checks"]):
                failed.add(case["id"])
        srv.shutdown()
        srv.server_close()
        # S0 is the one the Range cannot show: nothing answers here any more
        if any(x["check"].split()[0] == "S0" and not x["pass"] for x in H.run_live(base)["checks"]):
            failed.add("S0")
    finally:
        srv.server_close()
    return {i: (i in passed, i in failed) for i in passed | failed}, doubles


def tap_names(tap: str) -> tuple[set[str], set[str]]:
    """The names of the tests of a TAP run that passed, and of those that did not (failed, skipped or left to do)."""
    ok: set[str] = set()
    bad: set[str] = set()
    for verdict, rest in re.findall(r"^\s*(ok|not ok) \d+ - (.*?)\s*$", tap, re.M):
        name = re.sub(r"\s# (SKIP|TODO)\b.*$", "", rest)
        (ok if verdict == "ok" and name == rest else bad).add(name.replace("\\#", "#").replace("\\\\", "\\"))
    return ok, bad


def ts_proved(titles: set[str], tests: dict[str, str]) -> dict[str, bool]:
    """A title of the catalogue is the start of a test's name; the test adds the network it ran on. It is proved when at
    least one such test passed and none of them did anything else. One run, of the files that hold a named title."""
    dist = ROOT / "ts" / "dist" / "test"
    files = [dist / (n[:-3] + ".js") for n in sorted(tests) if n.endswith(".test.ts") and any(t in tests[n] for t in titles)]
    if not files or not all(f.is_file() for f in files):
        raise SystemExit("catalog_walk: build the suite first (cd ts && npm ci && npm run build)")
    r = subprocess.run(["node", "--test", "--test-reporter=tap", *map(str, files)], cwd=ROOT / "ts", capture_output=True,
                       text=True, timeout=480)
    ok, bad = tap_names(r.stdout)
    return {t: any(n.startswith(t) for n in ok) and not any(n.startswith(t) for n in bad) for t in titles}


def py_proved(refs: set[str]) -> dict[str, bool]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    out = {}
    for ref in sorted(refs):
        res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(unittest.TestLoader().loadTestsFromName(ref[3:]))
        out[ref] = res.testsRun == 1 and res.wasSuccessful() and not res.skipped
    return out


def gather(catalog: dict[str, Any]) -> dict[str, Any]:
    refs = {r for c in catalog["checks"] for r in c["controls"] + c["faulty_builds"]}
    tests = {p.name: p.read_text("utf-8") for p in (ROOT / "ts" / "test").glob("*.ts")}
    proved = {f"ts:{t}": good for t, good in ts_proved({r[3:] for r in refs if r.startswith("ts:")}, tests).items()}
    proved.update(py_proved({r for r in refs if r.startswith("py:")}))
    results, doubles = python_results()
    exports = "".join((ROOT / "ts" / "src" / f).read_text("utf-8") for f in ("index.ts", "testing.ts"))
    return {"proved": proved, "listed": listed_checks(catalog), "results": results, "doubles": doubles,
            "python_graded": {i for i in (c["id"] for c in catalog["checks"]) if re.fullmatch(r"S[0-4]|P[1-7]", i)},
            "exported": {f for f in FUNCTION.findall(exports) if re.search(rf"export[^;]*\b{f}\b", exports)},
            "ts_tests": tests}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--out", help="also write the record here")
    a = ap.parse_args(argv)
    catalog = json.loads((ROOT / "agent" / "catalog.json").read_text("utf-8"))
    got = walk(catalog, gather(catalog))
    for p in got["problems"]:
        print(p, file=sys.stderr)
    print(json.dumps(got["record"]["counts"]) + (f"; {len(got['problems'])} problem(s)" if got["problems"] else "; ok"))
    if got["problems"]:
        return 1
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(got["record"], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
