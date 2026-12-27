#!/usr/bin/env python3
"""XC-330: walk every check of agent/catalog.json on the route the catalogue names, on loopback.

    python3 tools/catalog_walk.py [--out FILE]     needs the built suite (cd ts && npm ci && npm run build)

For each check the record says one of two things:
  ran      every command, function or test file its 'where_it_runs' names does run it, and on that route the check passed a
           conforming build and failed a faulty one
  not_run  with a reason, allowed only for a route that needs a testnet payment or a third party's live service

How each kind of route is walked:
  a command of either CLI            is run with the flags its label gives, on a passing and on a faulty build
                                     (run_all); only a result for that check in the JSON it prints counts, never its
                                     --list-checks, which says what a command may grade and not what it graded
  a function of x402-conformance-svm must be exported, and be called in the test file that holds the check's tests; where
                                     one file calls two functions, this cannot tell them apart
  a test file or class               must hold the check's tests
  the check's controls and faulty builds, as the catalogue names them, must have run and passed
A label may name a second route: a command that needs a testnet, or a function no test of that check calls. It is recorded
as not walked, with the reason, and never stands for the first.

A walk with any other outcome exits 1 and names the check. Nothing leaves loopback, and nothing is paid."""

from __future__ import annotations

import argparse
import base64
import http.server
import json
import os
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import mutation_matrix  # noqa: E402

SCHEMA = "x402-conformance.catalog-walk/1"
TESTNET = {"x402conf devnet": "needs a testnet payment"}
# These grade a build of the suite's own, a conforming one unless it is told otherwise: a result is enough.
DEMOS = ("x402conf demo", "x402conf-svm demo")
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
        if command in TESTNET:
            continue
        ok, failed = facts["commands"].get(command, ((), ()))
        if command in DEMOS:
            if cid in ok or cid in failed:
                seen.append(command)
            else:
                bad.append(f"{cid}: `{command}` gave no result for it")
        elif cid not in ok:
            bad.append(f"{cid}: `{command}` gave no passing result for it on a conforming build")
        elif cid not in failed:
            bad.append(f"{cid}: `{command}` gave no failing result for it on a faulty build")
        else:
            seen.append(command)
    if not seen and not any(parts[k] for k in ("functions", "files", "unittest")) and not bad:
        bad.append(f"{cid}: its label names only a route that needs a testnet")
    titles = [r[3:] for r in refs if r.startswith("ts:")]
    more = {c: TESTNET[c] for c in parts["commands"] if c in TESTNET}
    for fn in parts["functions"]:
        called = bool(titles) and all(any(t in body and re.search(rf"\b{fn}\b", body) for body in facts["ts_tests"].values())
                                      for t in titles)
        if fn not in facts["exported"]:
            bad.append(f"{cid}: {fn} is not exported by x402-conformance-svm")
        elif called:
            seen.append(fn)
        elif any(c not in TESTNET for c in parts["commands"]):
            more[fn] = "no test of this check calls it"   # the label's command was walked; this other door was not
        else:
            bad.append(f"{cid}: its own tests do not call {fn}")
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
    return bad, {"walked": seen, **({"not_walked": more} if more else {}),
                 "controls": len(check["controls"]), "faulty_builds": len(check["faulty_builds"])}


def list_problems(catalog: dict[str, Any], commands: dict[str, dict[str, list[str]]],
                  listed: dict[str, list[str]]) -> list[str]:
    """XC-335: --list-checks, a command's own JSON and the catalogue say the same. `commands` is what each command graded in
    the walk, by its label with the flag it was given; `listed` is what each subcommand prints for --list-checks."""
    named: dict[str, set[str]] = {}
    for c in catalog["checks"]:
        for command in label_parts(c["where_it_runs"])["commands"]:
            named.setdefault(command, set()).add(c["id"])
    graded = {c: set(v["passed"]) | set(v["failed"]) for c, v in commands.items()}
    out = []
    for sub, ids in sorted(listed.items()):
        # a testnet command is not walked: the catalogue alone says what it grades
        real = (named.get(sub, set()) if sub in TESTNET
                else set().union(*(g for c, g in graded.items() if c.split(" --")[0] == sub)))
        out += [f"{i}: `{sub}` lists it and never grades it" for i in sorted(set(ids) - real)]
        out += [f"{i}: `{sub}` grades it and does not list it" for i in sorted(real - set(ids))]
    for command, ids in sorted(graded.items()):
        sub = command.split(" --")[0]
        # with a flag: what the flag adds to the command without it, and with two flags what the second adds to the first
        less = [g for c, g in graded.items() if c != command and command.startswith(c + " ")]
        own = ids - set().union(*less)
        out += [f"{i}: `{command}` grades it and the catalogue does not name that route"
                for i in sorted(own - named.get(command, set()))]
    for command in sorted(set(named) - set(graded) - set(TESTNET)):
        out.append(f"{', '.join(sorted(named[command]))}: the catalogue names `{command}`, which was not walked")
    return out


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
    # what each command said, so the record can be read and the rules tried again without a run
    said = {c: {"passed": sorted(ok), "failed": sorted(bad)} for c, (ok, bad) in sorted(facts["commands"].items())}
    record = {"schema": SCHEMA, "suite_version": catalog["suite_version"], "commands": said, "checks": results}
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
    least one such test passed and none of them did anything else. Only the files that hold a named title are run."""
    dist = ROOT / "ts" / "dist" / "test"
    files = [dist / (n[:-3] + ".js") for n in sorted(tests) if n.endswith(".test.ts") and any(t in tests[n] for t in titles)]
    if not files or not all(f.is_file() for f in files):
        raise SystemExit("catalog_walk: build the suite first (cd ts && npm ci && npm run build)")
    # only the named tests: node reports every other one as skipped, which can never count for a title. R14's tests each
    # start a server and give it 10 s; run together they miss that on a busy machine, so each title has a run of its own.
    slow = sorted(t for t in titles if t.startswith("R14"))
    out = {}
    for group in [sorted(titles - set(slow)), *([t] for t in slow)]:
        escaped = (re.sub(r"[^0-9A-Za-z ,:_-]", lambda m: "\\" + m.group(0), t) for t in group)
        where = [str(f) for f in files if len(group) > 1 or group[0] in tests[f.name.replace(".js", ".ts")]]
        r = subprocess.run(["node", "--test", "--test-reporter=tap", *(f"--test-name-pattern=^{t}" for t in escaped), *where],
                           cwd=ROOT / "ts", capture_output=True, text=True, timeout=480)
        # judged by its own run only: every other run reports the title as skipped
        ok, bad = tap_names(r.stdout)
        out.update({t: any(n.startswith(t) for n in ok) and not any(n.startswith(t) for n in bad) for t in group})
        if not all(out[t] for t in group):
            print("\n".join(x for x in r.stdout.splitlines() if re.match(r"\s*(not ok|error:)", x))[-2000:], file=sys.stderr)
    return out


def py_proved(refs: set[str]) -> dict[str, bool]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    out = {}
    ran = mutation_matrix.ahead(refs)   # the ones that wait for programs of their own, side by side
    for ref in sorted(refs):
        res = ran[ref] if ref in ran else mutation_matrix.run_test(ref)
        out[ref] = res.testsRun == 1 and res.wasSuccessful() and not res.skipped
    return out


# ---------------- the commands: each on a conforming and on a faulty build, on loopback ----------------
CLI = ROOT / "ts" / "dist" / "src" / "cli.js"
EXAMPLE = ROOT / "ts" / "dist" / "example"
# What the examples are paid at in a walk (ts/test/test-pay-to.ts): without an address each start would make a key and keep it.
PAY_TO = {"PAY_TO_EVM": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
          "PAY_TO_SOLANA": "2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N"}
SEPOLIA = "eip155:84532"
Said = tuple[set[str], set[str]]   # the checks a command passed, and those it failed


def said(doc: Any) -> Said:
    """Every graded result in a command's JSON, whatever its nesting. A result that graded nothing is neither."""
    ok: set[str] = set()
    bad: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            if isinstance(v.get("check"), str) and isinstance(v.get("pass"), bool):
                detail = v.get("detail")
                if isinstance(detail, dict) and detail.get("deprecated"):   # shown and counted nowhere; it ran all the same
                    if detail.get("found") in ("pass", "fail"):
                        (ok if detail["found"] == "pass" else bad).add(v["check"].split()[0])
                elif v.get("status") not in ("unsupported", "not_applicable", "not_run"):
                    (ok if v["pass"] else bad).add(v["check"].split()[0])
            else:
                for x in v.values():
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return ok, bad


def command(args: list[str], env: dict[str, str] | None = None) -> Said:
    """Run one CLI command and read the JSON it writes. Exit 0 and 1 are results, and so is 2 where the run graded NOTHING
    and says so in the report it still wrote; anything else ends the walk. A usage error has the code 2 as well: it
    writes no report, or none with that verdict, and ends the walk as before."""
    svm = args[0] == "x402conf-svm"
    out = Path(tempfile.mkdtemp()) / "out.json"
    run = ["node", str(CLI), *args[1:], "--out", str(out)] if svm else [sys.executable, "-m", "x402conf", *args[1:]]
    try:
        r = subprocess.run(run, cwd=ROOT, capture_output=True, text=True, timeout=150,
                           env={**os.environ, **PAY_TO, **(env or {})})
    except subprocess.TimeoutExpired as e:   # its own words begin with the whole command, and a log that is cut loses why
        raise SystemExit(f"catalog_walk: took longer than {e.timeout:.0f} s: {' '.join(args)}") from None
    try:
        doc = json.loads(out.read_text("utf-8")) if svm else json.loads(r.stdout[r.stdout.index("{"):])
    except (OSError, ValueError):
        doc = None
    graded_nothing = r.returncode == 2 and isinstance(doc, dict) and doc.get("verdict") == "not_graded"
    if doc is None or (r.returncode not in (0, 1) and not graded_nothing):
        raise SystemExit(f"catalog_walk: {' '.join(args)} exited {r.returncode}: {(r.stderr or r.stdout)[-400:]}")
    return said(doc)


# The test files run beside the commands, and ts/test/ports.ts hands them 20000 to 29999: none of those here. Each side looks
# whether a port is free some time before its server takes it, so two that share a port would meet now and then.
PORT_RANGE = range(30000, 32768)
# four windows, and a walk takes 277 ports: a process claims one by a socket on its first port, kept as long as it lives
PORT_WINDOW = 692
PORTS_LOCK = threading.Lock()
PORTS: list[int] = []       # what is left of this process's window
CLAIM: list[socket.socket] = []


def _claim() -> None:
    """Two walks at once on one computer counted up from the same number, and took each other's ports."""
    starts = PORT_RANGE[::PORT_WINDOW]
    for i in range(len(starts)):
        first, s = starts[(os.getpid() + i) % len(starts)], socket.socket()
        try:
            s.bind(("127.0.0.1", first))
            s.listen(1)
        except OSError:
            s.close()
            continue
        CLAIM.append(s)
        PORTS.extend(range(first + 1, first + PORT_WINDOW))
        return
    raise SystemExit(f"catalog_walk: {len(starts)} of these run on this computer already: no ports are left for one more")


def free_port() -> int:
    """A port for a server started later, never the same one twice in a run. It lies below the range the system hands out for
    port 0 (32768 and up on Linux, 49152 on macOS): a port taken from that range and let go could go to the probe's own
    facilitator double, which starts before the server and would then answer in its place, a false failure of R0."""
    with PORTS_LOCK:
        if not CLAIM:
            _claim()
        while PORTS:
            port = PORTS.pop(0)
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", port))
                except OSError:
                    continue
            return port
    raise SystemExit(f"catalog_walk: this run has used its {PORT_WINDOW - 1} ports")


# ---------------- x402conf-svm probe: it starts the server itself ----------------
def probe(server: str, env: str, args: Callable[[str], list[str]]) -> Said:
    port = free_port()
    start = f"PORT={port} {env} node {EXAMPLE / (server + '.js')}"
    return command(["x402conf-svm", "probe", "--port", "0", *args(f"http://127.0.0.1:{port}"), "--start", start])


def paid(*more: str, path: str = "/paid") -> Callable[[str], list[str]]:
    return lambda b: ["--resource", f"{b}{path}", *more]


def binding(b: str) -> list[str]:
    return ["--cheap", f"{b}/cheap", "--expensive", f"{b}/expensive", "--by-method", f"{b}/item",
            "--by-query", f"{b}/report?tier=basic,{b}/report?tier=pro", "--param", f"{b}/items/{{id}}/premium"]


def unpriced(b: str) -> list[str]:
    """R11's own control on a wrong build: the route sold as the dearer one costs less."""
    return ["--cheap", f"{b}/expensive", "--expensive", f"{b}/cheap"]


def siwx(b: str) -> list[str]:
    return ["--siwx-cheap", f"{b}/siwx/cheap", "--siwx-expensive", f"{b}/siwx/expensive", "--network", SEPOLIA]


def priced(b: str) -> list[str]:
    """R11i: one path at two prices, by its query and by its method, with sign-in-with-x."""
    return ["--by-query", f"{b}/generate?tier=basic,{b}/generate?tier=premium", "--by-method", f"{b}/item",
            "--network", SEPOLIA]


# XC-393: the checks that a library call alone reached: the command and its arguments, the example server that passes, and
# the faulty build of each check. BASE is the server, CTL what it offers beside it (ts/test/start-example.ts), DIR a folder
# with two request bodies.
START_EXAMPLE = EXAMPLE.parent / "test" / "start-example.js"
UPTO = "x402conf-svm upto"
ROUTE_CASES: tuple[tuple[str, str, list[str], dict[str, str]], ...] = (
    ("x402conf-svm probe --extended", "flow", ["--resource", "BASE/upfront", "--extended"], {"R19": "accept_any_flow"}),
    ("x402conf-svm probe --extended", "preempt", ["--resource", "BASE/paid", "--extended"], {"R21": "nonce_used_is_paid"}),
    ("x402conf-svm probe --extended", "gap", ["--resource", "BASE/paid", "--extended"],
     {"R31": "accept_conflicting", "R40": "letter_wall", "R41": "late_duplicate", "R43": "repeats_payment",
      "R46": "old_names", "R47": "calls_it_uncertain", "R48": "payee_moves", "R49": "stops_after_a_bad_header"}),
    ("x402conf-svm probe --extended", "after-sale", ["--resource", "BASE/report", "--extended"],
     {"R44": "knows_by_nonce", "R45": "buyers_address"}),
    ("x402conf-svm probe --goods-from", "stream", ["--resource", "BASE/report", "--goods-from", "39"],
     {"R50": "settles_at_the_end"}),
    ("x402conf-svm probe --executed", "gap", ["--resource", "BASE/paid", "--executed", "CTL/executed"],
     {"R29": "handler_before_paywall"}),
    ("x402conf-svm probe --body-cheap", "gap", ["--resource", "BASE/paid", "--body-cheap", "DIR/cheap.json", "--body-dear",
                                                "DIR/pro.json"], {"R11g": "trust_body_client"}),
    ("x402conf-svm probe --replica", "replicas", ["--resource", "BASE/report", "--replica", "SECOND/report"],
     {"R13": "own_memory"}),
    ("x402conf-svm probe --error-route", "delivery", ["--resource", "BASE/ok", "--error-route", "BASE/fail", "--redirect-route",
                                                      "BASE/moved", "--throws-route", "BASE/throws"],
     {"R15": "settle_first", "R36": "settle_first"}),
    ("x402conf-svm probe --status-route", "status", ["--resource", "BASE/created", "--status-route", "201=BASE/created",
                                                     "--status-route", "202=BASE/accepted"], {"R22": "rewrite_200"}),
    ("x402conf-svm probe --fault-hook", "settle-fault", ["--resource", "BASE/paid", "--fault-hook", "BASE/fault"],
     {"R25": "drops_settled"}),
    ("x402conf-svm probe --item-cheap", "order", ["--resource", "BASE/order?id=mug", "--method", "POST",
      "--body", "DIR/empty.json",
      "--item-cheap", "BASE/order?id=mug", "--item-cheap-body", "DIR/mug.json", "--item-dear", "BASE/order?id=car",
      "--item-dear-body", "DIR/car.json"], {"R11h": "goods_from_body"}),
    ("x402conf-svm probe --orders-url", "order", ["--resource", "BASE/order?id=mug", "--method", "POST",
      "--body", "DIR/empty.json",
      "--orders-url", "BASE/orders", "--orders-paid-says", '"status":"paid"'], {"R42": "writes_before_settle"}),
    ("x402conf-svm probe --behind", "behind", ["--resource", "BASE/paid", "--behind", "SECOND/paid"],
     {"R52": "first_line_alone"}),
    ("x402conf-svm probe --chain-env --waits-for-blocks", "chain-six", ["--resource", "BASE/paid", "--chain-env", "RPC_URL",
      "--proof-header", "X-PAYMENT-TX: {tx}", "--waits-for-blocks", "6"], {"R51": "waits_five"}),
    ("x402conf-svm probe --chain-env", "chain", ["--resource", "BASE/paid", "--chain-env", "RPC_URL", "--proof-header",
      "X-PAYMENT-TX: {tx}"], {"R53": "any_recipient"}),
    ("x402conf-svm probe --effects-url", "order", ["--resource", "BASE/order?id=mug", "--method", "POST",
      "--body", "DIR/empty.json", "--effects-url", "BASE/letters"], {"R54": "letter_before_settle"}),
    ("x402conf-svm mcp --paid --arguments-nothing", "mcp", ["--url", "BASE/mcp", "--tool", "forecast", "--paid",
      "--arguments-nothing", '{"city":"nowhere"}'], {"X3": "charges_for_nothing"}),
    (UPTO, "upto", ["--resource", "BASE/metered?units=2000"], {"U1": "no_cap", "U3": "upfront_flow"}),
    # below the maximum: only there U2 differs
    (UPTO, "upto", ["--resource", "BASE/metered?units=500"], {"U2": "report_max", "U4": "serve_refused"}),
    (UPTO, "escrow", ["--resource", "BASE/paid", "--error-route", "BASE/fail", "--throws-route", "BASE/throws"],
     {"R55": "serves_refused"}),   # on Base Sepolia a charge for a failed handler is a warning alone
    ("x402conf-svm batch", "batch", ["--resource", "BASE/api"], {"B1": "accept_replay"}),
    ("x402conf-svm batch --redeem", "batch", ["--resource", "BASE/api", "--redeem", "REDEEM"],
     {"B2": "claim_every_voucher", "B3": "drop_failed", "B4": "skips_withdrawing"}),
    ("x402conf-svm siwx", "siwx", ["--resource", "BASE/report"],
     {"W1": "origin_from_host", "W2": "no_nonce_store", "W3": "no_time_window"}),
    ("x402conf-svm mcp --paid", "mcp", ["--url", "BASE/mcp", "--tool", "forecast", "--paid"],
     {"X2": "serve_on_failure", "X4": "buyers_price"}),
    ("x402conf-svm mcp --paid --private-goods", "mcp", ["--url", "BASE/mcp", "--tool", "forecast", "--paid", "--private-goods"],
     {"R44": "knows_by_signature"}),
    ("x402conf-svm mcp --pays", "wallet", ["--url", "BASE/mcp", "--tool", "pay_for", "--pays", "--arguments",
      '{"url":"{seller}"}'], {"X6": "any_site"}),
    ("x402conf-svm a2a", "a2a", ["--agent", "BASE/a2a", "--url", "BASE/generate"], {"G1": "stale_price"}),
    ("x402conf-svm discovery", "discovery", ["--url", "BASE"], {"D1": "v1_items"}),
)


def route_case(label: str, kind: str, args: list[str], fault: str, extra: tuple[str, ...] = ()) -> dict[str, Any]:
    """One run of a command against one build of an example server: the whole JSON, with the exit code as `rc`."""
    port, control, second = free_port(), free_port(), free_port()
    folder = Path(tempfile.mkdtemp())
    for tier in ("cheap", "pro"):
        (folder / f"{tier}.json").write_text(json.dumps({"tier": tier}), encoding="utf-8")
    for name, held in (("empty", {}), ("mug", {"id": "mug"}), ("car", {"id": "car"})):
        (folder / f"{name}.json").write_text(json.dumps(held), encoding="utf-8")
    redeem = f"node -e \"fetch('http://127.0.0.1:{control}/redeem').then(r=>r.text()).then(t=>console.log(t))\""
    said_as = {"BASE": f"http://127.0.0.1:{port}", "CTL": f"http://127.0.0.1:{control}", "SECOND": f"http://127.0.0.1:{second}",
               "DIR": str(folder), "REDEEM": redeem}
    filled = [re.sub("|".join(said_as), lambda m: said_as[m.group()], a) for a in args]
    env = {"PORT": str(port), "CONTROL_PORT": str(control), "SECOND_PORT": str(second)}
    argv = ["node", str(CLI), label.split()[1], *filled, "--timeout", "4", "--out", str(folder / "out.json"), *extra]
    started = None
    if kind in ("a2a", "discovery"):   # these two only read a server that runs already
        started = subprocess.Popen(["node", str(START_EXAMPLE), kind, *([fault] if fault else [])], env={**os.environ, **env},
                                   stdout=subprocess.PIPE, text=True)
        assert started.stdout
        started.stdout.readline()
    else:
        argv += ["--port", "0", "--start",
                 f"exec env {' '.join(f'{k}={v}' for k, v in env.items())} node {START_EXAMPLE} {kind} {fault}".strip()]
    try:
        r = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=150)
    finally:
        if started:
            started.kill()
            started.wait()
            if started.stdout:
                started.stdout.close()
    try:
        return {**json.loads((folder / "out.json").read_text("utf-8")), "rc": r.returncode, "stderr": r.stderr}
    except (OSError, ValueError):
        why = f"{label} on {kind} {fault or 'good'} exited {r.returncode}: {r.stderr[-400:]}"
        raise SystemExit(f"catalog_walk: {why}") from None


def route_said(label: str, kind: str, args: list[str], fault: str) -> Said:
    doc = route_case(label, kind, args, fault)
    if doc.get("error"):
        raise SystemExit(f"catalog_walk: {label} on {kind} {fault or 'good'}: {doc['error']}")
    return said(doc)


def crash(fault: str) -> Said:
    return probe("crash-server", f"CRASH_FAULT={fault} CRASH_STORE={Path(tempfile.mkdtemp()) / 'store.json'}", paid("--crash"))


def full_with(module: str, call: str, path: str = "/paid") -> Said:
    """probe --full on an example that has no command line of its own: `call` starts it, with f the facilitator, p the port."""
    port, script = free_port(), Path(tempfile.mkdtemp()) / "start.mjs"
    script.write_text(f"import * as m from {json.dumps((EXAMPLE / (module + '.js')).as_uri())};\n"
                      f"const f = process.env.X402_FACILITATOR_URL, p = {port};\nawait m.{call};\n", encoding="utf-8")
    return command(["x402conf-svm", "probe", "--port", "0", "--resource", f"http://127.0.0.1:{port}{path}", "--full",
                    "--timeout", "10", "--start", f"node {script}"])


# ---------------- servers a command only reads ----------------
STARTER = """
const [dist, module, start, fault] = process.argv.slice(1);
const { startDouble } = await import(`file://${dist}/src/index.js`);
const d = await startDouble(0);
const s = await (await import(`file://${dist}/example/${module}.js`))[start](d.url, fault);
console.log(s.url);
"""


@contextmanager
def example(module: str, start: str, fault: str) -> Iterator[str]:
    p = subprocess.Popen(["node", "--input-type=module", "-e", STARTER, str(ROOT / "ts" / "dist"), module, start, fault],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, **PAY_TO})
    try:
        assert p.stdout and p.stderr
        url = p.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            raise SystemExit(f"catalog_walk: {module} did not start: {p.stderr.read()[-400:]}")
        yield url
    finally:
        p.kill()
        p.wait()
        for f in (p.stdout, p.stderr):
            if f:
                f.close()


OFFER = {"scheme": "exact", "network": SEPOLIA, "amount": "25000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
         "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "maxTimeoutSeconds": 60,
         "extra": {"name": "USDC", "version": "2"}}
BAZAAR_SCHEMA = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "required": ["input"],
          "properties": {"input": {"type": "object", "required": ["type", "method"], "properties": {
              "type": {"const": "http"}, "method": {"enum": ["GET"]},
              "queryParams": {"type": "object", "properties": {"limit": {"type": "integer"}}}}}}}


@contextmanager
def shop(good: bool) -> Iterator[tuple[str, dict[str, str]]]:
    """A paid URL over TLS on loopback whose 402 carries the bazaar extension and whose host serves /.well-known/x402:
    both right, or an example that breaks its own schema and a manifest that lists another host. The certificate is a
    throwaway, trusted only by the command that reads it."""
    d = Path(tempfile.mkdtemp())
    tool = shutil.which("openssl")
    if not tool:
        raise SystemExit("catalog_walk: openssl is needed")
    (d / "ext").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                           "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n"
                           "subjectKeyIdentifier=hash\n", encoding="utf-8")
    for a in (["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "1", "-subj",
               "/CN=x402-conformance walk CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext",
               "keyUsage=critical,keyCertSign,cRLSign"],
              ["req", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem", "-out", "csr", "-subj", "/CN=127.0.0.1"],
              ["x509", "-req", "-in", "csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", "cert.pem",
               "-days", "1", "-extfile", "ext"]):
        subprocess.run([tool, *a], cwd=d, check=True, capture_output=True, timeout=60)

    class Shop(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            base = f"https://127.0.0.1:{self.server.server_address[1]}"  # type: ignore[index]
            if self.path == "/.well-known/x402":
                listed = f"{base}/paid" if good else "https://other.example/paid"
                self.answer(200, {"x402Version": 2, "resources": [{"url": listed, "accepts": [OFFER]}]}, {})
                return
            info = {"input": {"type": "http", "method": "GET", "queryParams": {"limit": 3 if good else "3"}}}
            offer = {"x402Version": 2, "resource": {"url": f"{base}/paid"}, "accepts": [OFFER],
                     "extensions": {"bazaar": {"info": info, "schema": BAZAAR_SCHEMA}}}
            self.answer(402, {}, {"PAYMENT-REQUIRED": base64.b64encode(json.dumps(offer).encode()).decode()})

        def answer(self, status: int, body: Any, headers: dict[str, str]) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(d / "cert.pem", d / "key.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{srv.server_address[1]}/paid", {"SSL_CERT_FILE": str(d / "ca.pem")}
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(d)


@contextmanager
def wrong_tool() -> Iterator[str]:
    """An MCP server whose paid tool answers with an offer that breaks P3, P4, P5 and P7: no resource, an amount that is a
    number, no extra.name, and a payment flow that is not a string."""
    class Tool(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            offer = {"x402Version": 2, "accepts": [{**OFFER, "amount": 25000}, {**OFFER, "extra": {}},
                                                   {**OFFER, "extra": {**OFFER["extra"], "paymentFlow": 7}}]}
            raw = json.dumps({"jsonrpc": "2.0", "id": asked.get("id"), "result": {
                "isError": True, "structuredContent": offer,
                "content": [{"type": "text", "text": json.dumps(offer)}]}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tool)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/mcp"
    finally:
        srv.shutdown()
        srv.server_close()


@contextmanager
def fat_header() -> Iterator[str]:
    """A paid URL whose PAYMENT-REQUIRED header is about 11 KB: over P6's 8 KB, and still small enough for Node to read
    (it refuses more than 16 KB, and then nothing of the answer is graded)."""
    class Fat(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = f"http://127.0.0.1:{self.server.server_address[1]}/paid"  # type: ignore[index]
            offer = {"x402Version": 2, "resource": {"url": url, "description": "x" * 8200}, "accepts": [OFFER]}
            self.send_response(402)
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(offer).encode()).decode())
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fat)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/paid"
    finally:
        srv.shutdown()
        srv.server_close()


@contextmanager
def paid_402(body: Callable[[dict[str, Any]], bytes] = lambda offer: b"", first_wait: float = 0.0,
             extensions: dict[str, Any] | None = None, post: int = 402,
             accept: dict[str, Any] | None = None) -> Iterator[str]:
    """A paid URL that answers every GET and HEAD 402 with a sound offer in PAYMENT-REQUIRED, `body(offer)` beside it,
    and its FIRST answer only after `first_wait` seconds (XC-346: the faults of P11 and P12). With `extensions`, the
    offer carries them (XC-347: a bazaar declaration for P13). A POST is answered like a GET, or with the status
    `post` and no offer (XC-348: the fault of P14 is a 400 to the request the route is declared to take). `accept` is
    the one entry of accepts[] when it is not OFFER (XC-353: the fault of P15)."""
    served = []

    class Paid(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = f"http://127.0.0.1:{self.server.server_address[1]}/paid"  # type: ignore[index]
            offer = {"x402Version": 2, "resource": {"url": url}, "accepts": [accept or OFFER],
                     **({"extensions": extensions} if extensions else {})}
            raw = body(offer)
            if not served:
                time.sleep(first_wait)
            served.append(self.command)
            self.send_response(402)
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(offer).encode()).decode())
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        do_HEAD = do_GET

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if post == 402:
                return self.do_GET()
            raw = json.dumps({"error": "bad request"}).encode()
            self.send_response(post)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Paid)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/paid"
    finally:
        srv.shutdown()
        srv.server_close()


@contextmanager
def declared_body() -> Iterator[str]:
    """XC-348. A file with the body a route is declared to take, for --body."""
    d = Path(tempfile.mkdtemp())
    try:
        (d / "request.json").write_text(json.dumps({"city": "Zurich"}), encoding="utf-8")
        yield str(d / "request.json")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def advertised_list(folder: str, url: str, amount: str) -> str:
    """XC-406. A seller's list with one row: the address, and the terms of OFFER at this amount."""
    at = "/".join(url.split("/")[:3])
    doc = {"schema": "x402-conformance.advertised/1", "origins": [at], "rows": [
        {"url": url, "amount": amount, **{k: OFFER[k] for k in ("network", "asset", "payTo")}, "source": "generated"}]}
    path = Path(folder) / f"advertised-{amount}.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


# XC-347. A declaration that is right, and one with bodyFields, which its own schema allows: P9 passes both, P13 names it.
BAZAAR_CLEAN = {"bazaar": {"info": {"input": {"type": "http", "method": "GET", "queryParams": {"limit": 3}}},
                           "schema": BAZAAR_SCHEMA}}
BAZAAR_BODYFIELDS = {"bazaar": {"info": {"input": {"type": "http", "method": "GET", "bodyFields": {"limit": 3}}},
                                "schema": BAZAAR_SCHEMA}}


# XC-353, P15's fault: the offer states the name the same token signs under on another network (Base, not Base Sepolia).
WRONG_DOMAIN = {**OFFER, "extra": {**OFFER["extra"], "name": "USD Coin"}}


def other_terms(offer: dict[str, Any]) -> bytes:
    """P11's fault: the body repeats the offer at another amount than the header states."""
    return json.dumps({**offer, "accepts": [{**a, "amount": str(int(a["amount"]) * 2)} for a in offer["accepts"]]}).encode()


@contextmanager
def python_builds() -> Iterator[tuple[str, str, list[dict[str, Any]]]]:
    """The demo's conforming facilitator and paid route, the Range's broken answers, and a facilitator that is down behind its
    host: it answers everything with 500. (An address that gives no answer is not graded, and ends this walk: XC-431.)"""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from x402conf import cli
    from x402conf import range as R

    good, base = cli._demo_server(None)
    rng = R.server(port=0)
    rbase = f"http://127.0.0.1:{rng.server_address[1]}"
    rng.RequestHandlerClass = R.handler_class(rbase)

    class Down(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_error(500)

        def log_message(self, *a: Any) -> None:
            pass
    down = ThreadingHTTPServer(("127.0.0.1", 0), Down)
    for s in (rng, down):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield base, f"http://127.0.0.1:{down.server_address[1]}", R.index(rbase)["cases"]
    finally:
        for s in (good, rng, down):
            s.shutdown()
            s.server_close()


def offline() -> tuple[Said, dict[str, set[str]]]:
    """`x402conf offline`: what it said of the reference and of its faulty doubles, and which checks each double failed."""
    r = subprocess.run([sys.executable, "-m", "x402conf", "offline"], cwd=ROOT, capture_output=True, text=True, timeout=150)
    if r.returncode:
        raise SystemExit(f"catalog_walk: x402conf offline exited {r.returncode}")
    builds = {b: said(rows) for b, rows in json.loads(r.stdout[r.stdout.index("{"):])["results"].items()}
    failed: dict[str, set[str]] = {b: bad for b, (_, bad) in builds.items() if b != "reference"}
    return (builds["reference"][0], set().union(*failed.values())), failed


# How many commands run at the same time. Most wait for a server, a limit or a pause of their own; a client run computes all
# the time and takes the longest, and many of them at once run into the limit that each command has: with five and nine beside
# the tests a client run took 107 to 116 s of its 150 at a runner's pace, and on a runner once more than that. With these: 71.
CLIENTS, OTHERS = 3, 5


def commands_apart() -> dict[str, Said]:
    """run_all() in a process of its own, beside the tests: some of them change this process while they run."""
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "commands.json"
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--commands", str(file)], cwd=ROOT,
                           capture_output=True, text=True)
        if r.returncode or not file.is_file():
            raise SystemExit(f"catalog_walk: the commands ended with {r.returncode}: {(r.stderr or r.stdout)[-1200:]}")
        return {label: (set(ok), set(bad)) for label, (ok, bad) in json.loads(file.read_text("utf-8")).items()}


def run_all() -> dict[str, Said]:
    """Every command the catalogue's labels name, by its label's own words, with what its runs said together."""
    jobs: list[tuple[str, Callable[[], Said]]] = []

    def job(label: str, fn: Callable[..., Said], *args: Any) -> None:
        jobs.append((label, lambda: fn(*args)))

    for fault in ("", "serve_unpaid", "refuse_after_first", "refuse_before_settle", "serve_after_verify", "serve_on_any_settle",
                  "no_payment_response"):
        job("x402conf-svm probe", probe, "server", f"EXAMPLE_FAULT={fault}", paid())
    for fault in ("", "trust_client", "decoded_match", "refuse_paid"):
        job("x402conf-svm probe", probe, "binding-server", f"BINDING_FAULT={fault}", binding)
    job("x402conf-svm probe", probe, "binding-server", "BINDING_FAULT=", unpriced)
    job("x402conf-svm probe", probe, "own-terms-server", "OWN_TERMS=serves_unasked", paid())   # R37
    for mode in ("fixed", "stock"):
        job("x402conf-svm probe", probe, "binding-server", f"SIWX_MODE={mode} EXAMPLE_NETWORK={SEPOLIA}", siwx)
    for keeps in ("operation", "path"):   # R11i
        job("x402conf-svm probe", probe, "binding-server", f"SIWX_KEEPS={keeps}", priced)
    for fault in ("", "memory_record"):
        job("x402conf-svm probe --crash", crash, fault)
    for fault in ("", "settle_both", "key_by_payment", "used_before_verify"):
        job("x402conf-svm probe --retry", probe, "retry-server", f"RETRY_FAULT={fault}", paid("--retry", path="/report"))
    job("x402conf-svm probe --retry", probe, "server", "EXAMPLE_FAULT=serve_unpaid", paid("--retry"))   # R20: not a paywall
    # --full: one server passes all eight; the stock SDK fails five, and three faulty builds the other three
    job("x402conf-svm probe --full", probe, "hardened-server", "", paid("--full"))
    job("x402conf-svm probe --full", probe, "server", "EXAMPLE_FAULT=", paid("--full"))
    job("x402conf-svm probe --full", full_with, "replica-server", 'startReplicaServer(f, { fault: "check_then_set", port: p })',
        "/report")
    for fault in ("serve_after_verify_fail", "empty_tx"):
        job("x402conf-svm probe --full", full_with, "gap-server", f'startGapServer(f, "{fault}", m.BASE_SEPOLIA, p)')
    # --browser: the hardened example answers a page in a browser, the stock SDK sends no CORS header
    job("x402conf-svm probe --browser", probe, "hardened-server", "", paid("--browser"))
    job("x402conf-svm probe --browser", probe, "server", "EXAMPLE_FAULT=", paid("--browser"))
    for label, kind, args, faults in ROUTE_CASES:   # XC-393
        for fault in ("", *faults.values()):
            job(label, route_said, label, kind, args, fault)
    # client: a client that does the right thing, and one faulty client for each check (XC-392, XC-416, XC-422)
    for fault in ("", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C10", "C11", "C12", "C13", "C14", "C15",
                  "C16", "C17", "C18", "C19", "C21", "C22", "C23", "C24", "C27"):
        job("x402conf-svm client", command, ["x402conf-svm", "client", "--start",
                                             f"node {EXAMPLE.parent / 'test' / 'command-client.js'} {fault}".strip(),
                                             "--holds", "payee,asset,scheme,amount,resource,total,cancel,origin"])
    for build in ("own_two_alone", "follows_the_answer"):   # C25, of a client with a second address
        job("x402conf-svm client --second-address-env", command, ["x402conf-svm", "client", "--start",
                                             f"node {EXAMPLE.parent / 'test' / 'command-second-client.js'} {build}",
                                             "--second-address-env", "OTHER_SHOP"])
    for build in ("knows_its_yes", "anything_but_no"):   # C26, of a client that asks a service about its seller
        job("x402conf-svm client --trust-env", command, ["x402conf-svm", "client", "--start",
                                             f"node {EXAMPLE.parent / 'test' / 'command-trust-client.js'} {build}",
                                             "--trust-env", "SELLER_WATCH",
                                             "--trust-answer", str(ROOT / "ts" / "example" / "good-seller.json")])
    for buyer in ("compares", "signs_the_text"):   # X5, of a client that buys a paid MCP tool
        job("x402conf-svm client --mcp", command, ["x402conf-svm", "client", "--mcp", "--start",
                                                   f"node {EXAMPLE.parent / 'test' / 'command-mcp-client.js'} {buyer}"])
    job("x402conf-svm demo", command, ["x402conf-svm", "demo"])
    job("x402conf demo", command, ["x402conf", "demo", "--json"])
    # XC-457: a payment service on its owner's machine: a sound one, and one for each rule, so that each check is red once
    def service(double: str, fault: str) -> Said:
        port = free_port()   # taken when the run begins, and not minutes before, when this list is made
        start = f"FAULT={fault} PORT={port} exec {shlex.quote(sys.executable)} tests/{double}.py"
        return command(["x402conf", "facilitator", "--start", start, "--url", f"http://127.0.0.1:{port}"])

    services = {"facilitator_double": ("", "signer", "amount", "token", "network", "duplicate", "vague", "binding", "commits",
                                       "loose_number", "error", "supported_down", "bad_kinds", "early", "any_receipt",
                                       "any_size", "mute", "shows_trace", "window", "pending_for_ever", "empty_is_fine"),
                "facilitator_svm_double": ("", "two_transfers", "fee_payer")}   # Solana: F21 and F22 are asked there alone
    for double, faults in services.items():
        for fault in faults:
            job("x402conf facilitator", service, double, fault)

    def read(module: str, start: str, fault: str, args: list[str]) -> Said:
        with example(module, start, fault) as url:
            return command([a.replace("URL", url) for a in args])

    # a server that settles through another facilitator than the probe's double: R1
    job("x402conf-svm probe", read, "server", "startExample", "", ["x402conf-svm", "probe", "--port", "0", "--resource", "URL"])
    for module, start, bad, flag in (("head-unpaid-server", "startUnpaidHeadServer", "head_bypass", "--unpaid-head"),
                                     ("header-server", "startHeaderServer", "decode_unchecked", "--malformed-header")):
        for fault in ("", bad):
            job("x402conf-svm live", read, module, start, fault, ["x402conf-svm", "live", "--url", "URL"])
            job(f"x402conf resource {flag}", read, module, start, fault, ["x402conf", "resource", "URL", flag])
    for fault in ("", "text_only"):
        job("x402conf-svm mcp", read, "mcp-server", "startMcpServer", fault, ["x402conf-svm", "mcp", "--url", "URL", "--tool",
                                                                             "forecast"])

    def sold_watched(good: bool) -> Said:   # XC-379. P9: the bazaar declaration that its own schema allows, and one it doesn't
        with shop(good) as (url, env), tempfile.TemporaryDirectory() as state:
            return watched(url, str(Path(state) / "state.json"), env)

    def sold(good: bool, flags: list[str]) -> Said:
        with shop(good) as (url, env):
            named = url.replace("/paid", "/.well-known/x402")
            return command(["x402conf", "resource", url, *(named if f == "MANIFEST" else f for f in flags)], env)

    for good in (True, False):
        job("x402conf resource", sold, good, [])
        job("x402conf resource --well-known", sold, good, ["--well-known"])
        job("x402conf resource --well-known-url", sold, good, ["--well-known-url", "MANIFEST"])
        job("x402conf watch", sold_watched, good)

    def watched(url: str, state: str, env: dict[str, str] | None = None) -> Said:
        r = subprocess.run([sys.executable, "-m", "x402conf", "watch", "--url", url, "--state", state], cwd=ROOT,
                           capture_output=True, text=True, timeout=150, env={**os.environ, **(env or {})})
        if r.returncode not in (0, 1, 3):   # 3: nothing could be graded, which is an answer of its own
            raise SystemExit(f"catalog_walk: watch exited {r.returncode}: {r.stderr[-400:]}")
        return said(json.loads(r.stdout))

    results: dict[str, Said] = {}
    with python_builds() as (base, down, cases), fat_header() as fat, wrong_tool() as tool, \
            paid_402(other_terms) as other, ExitStack() as slow, \
            paid_402(extensions=BAZAAR_CLEAN) as bazaar, paid_402(extensions=BAZAAR_BODYFIELDS) as fields, \
            paid_402() as takes_post, paid_402(post=400) as refuses_post, declared_body() as request, \
            paid_402(accept=WRONG_DOMAIN) as wrong, tempfile.TemporaryDirectory() as lists:
        job("x402conf-svm mcp", command, ["x402conf-svm", "mcp", "--url", tool, "--tool", "forecast", "--no-initialize"])
        job("x402conf live", command, ["x402conf", "live", base])
        job("x402conf live", command, ["x402conf", "live", down])
        for name in ("x402conf resource", "x402conf-svm resource", "x402conf-svm live"):
            url = ["--url"] if name.startswith("x402conf-svm") else []
            job(name, command, [*name.split(), *url, f"{base}/paid"])
            job(name, command, [*name.split(), *url, fat])
            # XC-346. P11: a body with other terms than the header. P12: a 402 that takes more than ten seconds; each
            # command has a slow route of its own, whose first answer alone is late, so a command waits once.
            job(name, command, [*name.split(), *url, other])
            job(name, command, [*name.split(), *url, slow.enter_context(paid_402(first_wait=10.5))])
            # XC-347. P13: a clean bazaar declaration, and one with bodyFields
            job(name, command, [*name.split(), *url, bazaar])
            job(name, command, [*name.split(), *url, fields])
            job(name, command, [*name.split(), *url, wrong])   # XC-353. P15: a signing name that is not the token's own
            # XC-348. P14: the declared POST is answered 402, and it is answered 400. live sends GET only
            if not name.endswith(" live"):
                job(name, command, [*name.split(), *url, takes_post, "--method", "POST", "--body", request])
                job(name, command, [*name.split(), *url, refuses_post, "--method", "POST", "--body", request])
            # XC-406. P17: a seller's list whose row is right, and one with the price the route had before, in both languages
            if name.endswith(" resource"):
                for amount in (OFFER["amount"], "1"):
                    job(name, command, [*name.split(), "--advertised", advertised_list(lists, takes_post, amount)])
            if name == "x402conf resource":
                # XC-379. watch grades the same GET; each run gets a state file of its own, so each is a first run
                late = slow.enter_context(paid_402(first_wait=10.5))
                for n, at in enumerate((f"{base}/paid", fat, other, late, bazaar, fields, wrong,
                                        *(c["url"] for c in cases if c["kind"] == "p"))):
                    job("x402conf watch", watched, at, str(Path(lists) / f"watch-{n}.json"))
            for c in cases:
                # the Range's P6 header is 20 KB: Node reads no answer over 16 KB, and both TypeScript commands report
                # that under P6 (XC-352). The header of fat_header above is the P6 case whose size they can measure.
                if c["kind"] == "p":
                    job(name, command, [*name.split(), *url, c["url"]])
        for c in cases:
            if c["kind"] == "s":
                job("x402conf live", command, ["x402conf", "live", c["url"]])
        kinds = [[j for j in jobs if (j[0] == "x402conf-svm client") is client] for client in (True, False)]
        with ThreadPoolExecutor(max_workers=CLIENTS) as clients, ThreadPoolExecutor(max_workers=OTHERS) as others:
            running = [pool.map(lambda j: j[1](), some) for pool, some in zip((clients, others), kinds, strict=True)]
            for some, said_by in zip(kinds, running, strict=True):
                for (label, _), (ok, bad) in zip(some, said_by, strict=True):
                    had = results.setdefault(label, (set(), set()))
                    had[0].update(ok)
                    had[1].update(bad)
    return results


def listed() -> dict[str, list[str]]:
    """What each subcommand of both CLIs prints for --list-checks."""
    from x402conf import cli
    out = {}
    for name, subs in (("x402conf", list(cli.RUNS)), ("x402conf-svm", re.findall(r"^  (\w+): \"", ts_runs(), re.M))):
        for sub in subs:
            run = ["node", str(CLI)] if name == "x402conf-svm" else [sys.executable, "-m", "x402conf"]
            r = subprocess.run([*run, sub, "--list-checks"], cwd=ROOT, capture_output=True, text=True, timeout=60, check=True)
            out[f"{name} {sub}"] = sorted(c["id"] for c in json.loads(r.stdout)["checks"])
    return out


def ts_runs() -> str:
    """The table --list-checks reads in ts/src/cli.ts."""
    text = (ROOT / "ts" / "src" / "cli.ts").read_text("utf-8")
    return text[text.index("const RUNS: Record<string, string> = {"):].split("\n};", 1)[0]


def gather(catalog: dict[str, Any]) -> dict[str, Any]:
    refs = {r for c in catalog["checks"] for r in c["controls"] + c["faulty_builds"]}
    tests = {p.name: p.read_text("utf-8") for p in (ROOT / "ts" / "test").glob("*.ts")}
    # four things that ask nothing of each other: three are programs of their own, and the fourth runs here
    with ThreadPoolExecutor(max_workers=3) as pool:
        node = pool.submit(ts_proved, {r[3:] for r in refs if r.startswith("ts:")}, tests)
        python = pool.submit(offline)
        apart = pool.submit(commands_apart)
        proved = py_proved({r for r in refs if r.startswith("py:")})
        proved.update({f"ts:{t}": good for t, good in node.result().items()})
        said, doubles = python.result()
        commands = apart.result()
    exports = "".join((ROOT / "ts" / "src" / f).read_text("utf-8") for f in ("index.ts", "testing.ts"))
    return {"proved": proved, "commands": {**commands, "x402conf offline": said}, "doubles": doubles,
            "exported": {f for f in FUNCTION.findall(exports) if re.search(rf"export[^;]*\b{f}\b", exports)},
            "ts_tests": tests, "listed": listed()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--out", help="also write the record here")
    ap.add_argument("--commands", help=argparse.SUPPRESS)   # the walk's second process: the commands alone, into this file
    a = ap.parse_args(argv)
    if a.commands:
        made = {label: [sorted(ok), sorted(bad)] for label, (ok, bad) in run_all().items()}
        Path(a.commands).write_text(json.dumps(made), encoding="utf-8")
        return 0
    catalog = json.loads((ROOT / "agent" / "catalog.json").read_text("utf-8"))
    facts = gather(catalog)
    got = walk(catalog, facts)
    got["record"]["listed"] = facts["listed"]
    got["problems"] += list_problems(catalog, got["record"]["commands"], facts["listed"])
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
