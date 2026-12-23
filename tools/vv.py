#!/usr/bin/env python3
"""Proofline V&V: verify every acceptance criterion in proofline.json against this repository and emit receipts.

    python3 tools/vv.py verify [TASK ...] [--receipts DIR] [--json] [--pre-merge]
    python3 tools/vv.py verify --shard I/N [--receipts DIR] [--json] [--pre-merge]
    python3 tools/vv.py merge DIR [--receipts DIR] [--json]
    python3 tools/vv.py costs DIR [--run ID ...] [--out FILE]
    python3 tools/vv.py costs --predict
    python3 tools/vv.py hygiene        secret and attribution scan of the tracked tree

Implements the proofline/1 verifier types this contract uses: command (expect_exit, min_tests, max_skipped),
metric (JSON key, op, value), grep (file, pattern, must present|absent), file_exists, scope and pushed.

Exit status. 1 if a task listed as done in vv/claims.json fails any mandatory criterion, if any tracked file lies
outside every task's scope, or if a proofline.json.sig is present but does not verify. Otherwise 0. A task that is
not claimed is reported as open and does not fail the run. Unsigned contracts are reported as
"unsigned: awaiting owner signature".

Pre-merge mode. A pull request is checked on a merge commit that cannot be on origin/main yet, so in pre-merge mode
(--pre-merge, or GITHUB_EVENT_NAME=pull_request) a "pushed" criterion that is not met yet is reported as
"pending (pre-merge)" and does not fail the run. Every other criterion still does. The run on main after the merge is
strict, and the receipt records which mode produced it.

Shards (XC-125). --shard I/N verifies only the tasks whose position in proofline.json is I modulo N, and the receipt
records the shard, the task ids it was assigned and each task's seconds. CI runs N shards in parallel jobs, each with
its own checkout, and `vv.py merge DIR` combines their receipts into one receipt in the same schema, with the tasks
in contract order and the shard receipts it merged. The merge fails closed: it exits 1, with ok false, when a shard
is missing or duplicated, when the shards disagree on head, contract hash, mode, signature state, out-of-scope files
or unknown claims, when a shard's tasks are not exactly its partition, when a receipt's hash does not match its
content, or when any shard failed. Every criterion still runs, in exactly one shard.

Cost split (XC-126). When vv/costs.json is present, --shard I/N does not split by position: it takes the tasks
longest first (by measured seconds, then contract position) and gives each to the shard with the smallest total so
far, ties to the lowest index; a task with no cost counts as the median known cost, and each shard runs its tasks in
contract order. Without the file the split is the position rule above. Each shard receipt records the split it used
and the sha256 of vv/costs.json, and the merge recomputes every shard's tasks from the checkout's file and fails
closed when the shards disagree on either, or when a shard's hash is not the checkout's file. `vv.py costs DIR`
writes vv/costs.json from the shard or merged receipts under DIR: the median seconds per task, rounded to 0.1, and
the CI run ids given with --run, with no timestamp, so the same receipts give the same bytes. `vv.py costs --predict`
prints the largest shard's predicted minutes for the vv-shard matrix size in ci.yml. The cost file only decides which
shard runs a task; every task is still verified on every run.

Pieces (XC-411). A task that vv/costs.json names under `pieces` is cut into runs of consecutive criteria, each criterion
in exactly one piece and in the task's order; the cost split places each piece as it places a task, and `seconds` holds
a piece's cost under its name, such as XC-02/1. Every other task stays whole. A shard receipt names each criterion it
ran with its result and its seconds. The merge puts the pieces of a task together, and the task is done only when all
its mandatory criteria passed, wherever they ran; it fails closed when a criterion of the contract ran in no shard or in
two, when a shard ran something else than its part, or when the shards hold different pieces. A file whose pieces leave
out, repeat, reorder or invent a criterion, or name an unknown task, is refused before anything runs. The merge also
prints one line for a shard that took more than one and a half times what vv/costs.json predicts: old costs are seen, and
the verdict does not change."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import operator
import os
import re
import signal
import subprocess
import sys
import time
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT: dict[str, Any] = json.load(open(os.path.join(ROOT, "proofline.json")))
COSTS_FILE = os.path.join(ROOT, "vv", "costs.json")
PRE_MERGE = False  # set by main() from --pre-merge or GITHUB_EVENT_NAME=pull_request
PENDING = "pending (pre-merge)"
OPS = {">=": operator.ge, "<=": operator.le, "==": operator.eq, ">": operator.gt, "<": operator.lt}


def canon(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sh(cmd: str, timeout: int) -> tuple[int, str]:
    """Run a criterion's command in its own process group (XC-174). Past its timeout the whole group is killed, so no
    process the command started keeps running or keeps the output pipes open, and the call returns 124."""
    p = subprocess.Popen(cmd, shell=True, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out + err
    except subprocess.TimeoutExpired:
        _kill_group(p)
        return 124, "timeout"


def _kill_group(p: subprocess.Popen[str]) -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        p.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if f]


def glob_match(path: str, pat: str) -> bool:
    if pat.endswith("/**"):
        return path.startswith(pat[:-3] + "/")
    return fnmatch.fnmatchcase(path, pat)


def in_scope(path: str, allow: list[str]) -> bool:
    return any(glob_match(path, p) for p in allow)


def check(v: dict[str, Any], task: dict[str, Any]) -> tuple[bool, str]:
    t = v["type"]
    if t == "command":
        rc, out = sh(v["cmd"], int(v.get("timeout_s", 600)))
        ok = rc == int(v.get("expect_exit", 0))
        m = re.search(r"Ran (\d+) tests?", out)
        n = int(m.group(1)) if m else None
        sk = int(re.search(r"skipped=(\d+)", out).group(1)) if re.search(r"skipped=(\d+)", out) else 0
        if "min_tests" in v:
            ok = ok and n is not None and n >= int(v["min_tests"])
        if "max_skipped" in v:
            ok = ok and sk <= int(v["max_skipped"])
        return ok, f"exit {rc}" + (f", {n} tests, {sk} skipped" if n is not None else "") + ("" if ok else f": {out[-300:]}")
    if t == "metric":
        rc, out = sh(v["cmd"], int(v.get("timeout_s", 600)))
        try:
            val = json.loads(out.strip().splitlines()[-1])[v["key"]]
        except Exception:  # noqa: BLE001
            return False, f"no JSON key {v['key']} (exit {rc}): {out[-200:]}"
        ok = OPS[v["op"]](val, v["value"])
        return ok, f"{v['key']}={val} {v['op']} {v['value']}"
    if t == "grep":
        p = os.path.join(ROOT, v["file"])
        if not os.path.isfile(p):
            return False, f"{v['file']} missing"
        hit = re.search(v["pattern"], open(p, encoding="utf-8", errors="replace").read(), re.M) is not None
        ok = hit if v.get("must", "present") == "present" else not hit
        return ok, f"pattern {'found' if hit else 'not found'} in {v['file']}"
    if t == "file_exists":
        return os.path.exists(os.path.join(ROOT, v["path"])), v["path"]
    if t == "scope":
        # Every tracked file must be owned by some task's scope; a file no task owns is out of scope for all of them.
        allow_all = [p for x in CONTRACT["tasks"] for p in x.get("scope", {}).get("allow", [])]
        stray = [f for f in tracked() if not in_scope(f, allow_all)]
        mine = [f for f in tracked() if in_scope(f, task.get("scope", {}).get("allow", []))]
        return not stray, f"{len(mine)} files in this task's scope; out of scope: {stray[:5] or 'none'}"
    if t == "pushed":
        rc, out = sh("git branch -r --contains HEAD", 60)
        ok = rc == 0 and "origin/main" in out
        if not ok and PRE_MERGE:
            return True, f"{PENDING}: HEAD is not on origin/main yet; the strict run on main after the merge decides"
        return ok, "HEAD is on origin/main" if ok else "HEAD is not on origin/main yet"
    return False, f"unknown verifier type {t}"


def signature() -> tuple[int, dict[str, Any]]:
    try:
        p = subprocess.run(["node", "tools/verify-sig.mjs"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        return p.returncode, json.loads(p.stdout.strip() or "{}")
    except Exception as e:  # noqa: BLE001
        return 1, {"status": f"invalid: verifier did not run ({e!r})"}


HYGIENE = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}", "GitHub token"),
    (r"\bxprv[1-9A-HJ-NP-Za-km-z]{50,}", "extended private key"),
    (r"\b(sk|xai)-[A-Za-z0-9]{24,}", "API key"),
    (r"AKIA[0-9A-Z]{16}", "AWS key"),
    (r"(?i)\b(mnemonic|seed phrase)\s*[:=]", "mnemonic"),
    (r"(?i)co-authored-by|generated (by|with) (an? )?(ai|llm|assistant)", "attribution"),
    (r"(?:/home/|/Users/)[A-Za-z0-9._-]+/", "absolute home path"),
]
HYGIENE_SKIP = {"tools/vv.py", "CODE_OF_CONDUCT.md", "LICENSE"}
# The owner's ruling of 18 Dec 2026: ONE commit is exempt from the author rule, by its full sha AND its author together.
# 77c63488 is the squash merge of #330 (Matrix row: epochrail), which the operator merged without setting the author, so
# GitHub took the author of the bot-opened pull request. Main cannot be rewritten (no force push), and the owner list is
# NOT widened: any other commit by github-actions[bot], or this sha with any other author, still fails.
HYGIENE_ONE_COMMIT = ("77c63488f76bb142bc400a175fc5987581efc491", "github-actions[bot]")


def _synthetic_pr_merge() -> bool:
    """HEAD is GitHub's own pull-request test merge: two parents, 'Merge <head> into <base>', committer name GitHub."""
    out = subprocess.run(["git", "log", "-1", "--format=%P%n%cn%n%B", "HEAD"], cwd=ROOT, capture_output=True,
                         text=True).stdout.split("\n")
    if len(out) < 3:
        return False
    parents = out[0].split()
    return (len(parents) == 2 and out[1] == "GitHub"
            and out[2].strip() == f"Merge {parents[1]} into {parents[0]}"
            and not "\n".join(out[3:]).strip())


def hygiene() -> list[dict[str, Any]]:
    hits = []
    for f in tracked():
        if f in HYGIENE_SKIP or f.startswith("evidence/"):
            continue
        try:
            with open(os.path.join(ROOT, f), encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
        except OSError:
            continue
        for pat, what in HYGIENE:
            for m in re.finditer(pat, txt):
                hits.append({"file": f, "line": txt.count("\n", 0, m.start()) + 1, "kind": what})
    log = subprocess.run(["git", "log", "--format=%an <%ae>%n%B"], cwd=ROOT, capture_output=True, text=True).stdout
    for pat, what in HYGIENE[6:7]:
        if re.search(pat, log):
            hits.append({"file": "(git log)", "line": 0, "kind": what})
    # The owner commits as mgillr; signing commits made on the owner's machine carry the owner's legal name.
    owner = {"mgillr", "Ryan Gillespie"}
    # GitHub tests a pull request on a merge commit it makes itself (refs/pull/N/merge), authored by whoever opened the
    # pull request, so a workflow-opened one is authored by the bot. Exactly that commit is left out: HEAD only, with two
    # parents (base and head), the message 'Merge <head> into <base>' and GitHub as committer. Nothing else is skipped,
    # and the owner list is not widened.
    log_args = ["git", "log", "--format=%H %an"]
    if _synthetic_pr_merge():
        log_args += ["HEAD^1", "HEAD^2"]
    names = subprocess.run(log_args, cwd=ROOT, capture_output=True, text=True).stdout
    authors = set()
    for line in names.splitlines():
        sha, _, name = line.strip().partition(" ")
        if (sha, name.strip()) == HYGIENE_ONE_COMMIT:
            continue
        if name.strip():
            authors.add(name.strip())
    if authors - owner:
        hits.append({"file": "(git log)", "line": 0, "kind": f"authors other than the owner: {sorted(authors - owner)}"})
    return hits


def load_claims() -> list[str]:
    with open(os.path.join(ROOT, "vv", "claims.json"), encoding="utf-8") as f:
        done: list[str] = json.load(f).get("done", [])
    return done


def parse_shard(text: str) -> tuple[int, int]:
    """'I/N' with 0 <= I < N; anything else is refused."""
    m = re.fullmatch(r"(\d+)/(\d+)", text or "")
    if not m:
        raise ValueError(f"--shard takes I/N, such as 0/4, not {text!r}")
    i, n = int(m.group(1)), int(m.group(2))
    if n < 1 or i >= n:
        raise ValueError(f"--shard {text}: I must be 0 to N-1 and N at least 1")
    return i, n


def load_costs(path: str | None = None) -> tuple[dict[str, float] | None, str | None]:
    """The per-task seconds in vv/costs.json and the sha256 of its bytes, or (None, None) without the file."""
    path = path or COSTS_FILE
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return None, None
    seconds = json.loads(raw).get("seconds") or {}
    return {str(k): float(v) for k, v in seconds.items()}, hashlib.sha256(raw).hexdigest()


Pieces = dict[str, list[list[str]]]


def load_pieces(path: str | None = None) -> Pieces:
    """The tasks that vv/costs.json cuts, each with the criteria of its pieces; empty without the file or the member."""
    try:
        with open(path or COSTS_FILE, encoding="utf-8") as f:
            pieces: Pieces = json.load(f).get("pieces") or {}
    except FileNotFoundError:
        return {}
    return pieces


def pieces_problems(tasks: list[dict[str, Any]], pieces: Any) -> list[str]:
    """Why `pieces` cannot be used: a task that does not exist, or one whose pieces do not hold its criteria once, in order."""
    if not isinstance(pieces, dict):
        return ["vv/costs.json: pieces is not an object"]
    ids = {t["id"]: [c["id"] for c in t["criteria"]] for t in tasks}
    bad = []
    for task, parts in pieces.items():
        if task not in ids:
            bad.append(f"vv/costs.json: pieces names {task}, which is no task of the contract")
        elif (not isinstance(parts, list) or not all(isinstance(p, list) and p for p in parts)
              or [c for p in parts for c in p] != ids[task]):
            bad.append(f"vv/costs.json: the pieces of {task} do not hold each of its criteria exactly once and in order")
    return bad


def units(tasks: list[dict[str, Any]], pieces: Pieces) -> list[dict[str, Any]]:
    """What a shard is given: a whole task as it is, or a piece, which is the task with a part of its criteria and a name."""
    out = []
    for t in tasks:
        parts = pieces.get(t["id"])
        if not parts:
            out.append(t)
            continue
        by = {c["id"]: c for c in t["criteria"]}
        out += [{**t, "criteria": [by[c] for c in part], "piece": f"{t['id']}/{k}"} for k, part in enumerate(parts, 1)]
    return out


def uid(unit: dict[str, Any]) -> str:
    return str(unit.get("piece") or unit["id"])


def middle(values: list[float]) -> float:
    v = sorted(values)
    return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2


def partition(tasks: list[dict[str, Any]], i: int, n: int, costs: dict[str, float] | None | bool = True,
              pieces: Pieces | None = None) -> list[dict[str, Any]]:
    """What shard I of N verifies. With costs (the default reads vv/costs.json, its pieces too): longest first to the
    lightest shard, ties to the lowest index, a task with no cost at the median known cost. Without: position I modulo N."""
    if costs is True:
        costs = load_costs()[0]
        pieces = load_pieces() if pieces is None else pieces
    if not costs:
        return [t for k, t in enumerate(tasks) if k % n == i]
    tasks = units(tasks, pieces or {})
    median = middle(list(costs.values()))
    cost = [costs.get(uid(t), median) for t in tasks]
    order = sorted(range(len(tasks)), key=lambda k: (-cost[k], k))
    totals = [0.0] * n
    shard_of = [0] * len(tasks)
    for k in order:
        j = min(range(n), key=lambda x: (totals[x], x))
        totals[j] += cost[k]
        shard_of[k] = j
    return [t for k, t in enumerate(tasks) if shard_of[k] == i]


def costs_from_receipts(paths: list[str], runs: list[str], pieces: Pieces | None = None) -> dict[str, Any]:
    """vv/costs.json from receipts: the median seconds per task over the receipts that list it. The cost of a piece is the
    sum of its criteria's medians, so it can be told from any run that has the seconds of each criterion."""
    pieces = pieces or {}
    seen: dict[str, list[float]] = {}
    each: dict[str, list[float]] = {}
    for p in paths:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        tasks = (doc.get("receipt") or doc).get("tasks")
        if not isinstance(tasks, list) or not tasks or any(not isinstance(t.get("seconds"), int | float) for t in tasks):
            raise ValueError(f"{os.path.basename(p)}: no per-task seconds in the receipt")
        for t in tasks:
            for c in t.get("criteria") or []:
                each.setdefault(str(c["id"]), []).append(float(c["seconds"]))
            if t["task"] not in pieces:
                if t.get("piece"):
                    raise ValueError(f"{os.path.basename(p)}: {t['piece']} is a piece, and {t['task']} is not cut here")
                seen.setdefault(str(t["task"]), []).append(float(t["seconds"]))
    if not seen:
        raise ValueError("no receipts")
    med = {task: round(middle(v), 1) for task, v in seen.items()}
    for task, parts in pieces.items():
        for k, part in enumerate(parts, 1):
            lost = [c for c in part if c not in each]
            if lost:
                raise ValueError(f"no receipt has the seconds of {', '.join(lost)}")
            med[f"{task}/{k}"] = round(sum(middle(each[c]) for c in part), 1)
    return {"v": "x402conf.vv-costs/1", "source_runs": sorted(set(runs)), **({"pieces": pieces} if pieces else {}),
            "seconds": dict(sorted(med.items()))}


def ci_shard_count() -> int:
    """N from the vv-shard job's --shard ${{ matrix.shard }}/N in ci.yml."""
    with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
        m = re.search(r"--shard \$\{\{ matrix\.shard \}\}/(\d+)", f.read())
    if not m:
        raise ValueError("ci.yml has no --shard ${{ matrix.shard }}/N")
    return int(m.group(1))


def predicted(tasks: list[dict[str, Any]], costs: dict[str, float], pieces: Pieces, n: int) -> list[float]:
    """The seconds vv/costs.json expects of each of N shards."""
    median = middle(list(costs.values()))
    return [sum(costs.get(uid(t), median) for t in partition(tasks, i, n, costs, pieces)) for i in range(n)]


def predict(costs: dict[str, float], n: int) -> dict[str, Any]:
    per = [x / 60 for x in predicted(CONTRACT["tasks"], costs, load_pieces(), n)]
    return {"shards": n, "shard_minutes": [round(x, 1) for x in per], "max_shard_minutes": round(max(per), 1)}


def seal(receipt: dict[str, Any]) -> dict[str, Any]:
    receipt.pop("sha256", None)
    receipt["sha256"] = hashlib.sha256(canon(receipt).encode()).hexdigest()
    return receipt


def write_receipt(rdir: str | None, receipt: dict[str, Any], report: list[dict[str, Any]], tag: str = "") -> None:
    if rdir:
        os.makedirs(rdir, exist_ok=True)
        name = f"vv-{receipt['t'].replace(':', '')}-{receipt['head'][:12]}{tag}.json"
        with open(os.path.join(rdir, name), "w") as f:
            json.dump({"receipt": receipt, "report": report}, f, indent=1)


def print_summary(receipt: dict[str, Any], report: list[dict[str, Any]], extra: list[str] | None = None) -> None:
    head = f"contract {receipt['contract_sha256'][:16]}  {receipt.get('signature')}  mode={receipt['mode']}"
    print(head + (f"  shard={receipt['shard']}" if receipt.get("shard") else ""))
    for r in report:
        n = sum(c["pass"] for c in r["criteria"])
        print(f"{r.get('piece') or r['task']:7} {r['state']:16} {n}/{len(r['criteria'])}  {r['title']}")
        claimed = r["state"] in ("done", "FAILED")
        for c in r["criteria"]:
            if c["pending"]:
                print(f"         pending {c['id']}: {c['detail'][:160]}")
            if not c["pass"]:
                tag = "FAIL" if claimed and c["mandatory"] else "todo"
                print(f"         {tag} {c['id']}: {c['detail'][:160]}")
    if receipt["out_of_scope"]:
        print("OUT OF SCOPE (no task owns these files):", ", ".join(receipt["out_of_scope"]))
    if receipt["unknown_claims"]:
        print("UNKNOWN CLAIMS:", ", ".join(receipt["unknown_claims"]))
    for x in extra or []:
        print("MERGE:", x)
    print(f"receipt {receipt['sha256'][:16]}  {'PASS' if receipt['ok'] else 'FAIL'}")


def told(r: dict[str, Any]) -> dict[str, Any]:
    """A report's task, or piece, as the receipt names it: each criterion with its result and its seconds."""
    return {"task": r["task"], **({"piece": r["piece"]} if r.get("piece") else {}), "state": r["state"],
            "pass": sum(c["pass"] for c in r["criteria"]), "of": len(r["criteria"]), "seconds": r["seconds"],
            "criteria": [{"id": c["id"], "pass": c["pass"], "seconds": c.get("seconds", 0.0)} for c in r["criteria"]]}


def together(rows: list[dict[str, Any]], contract: dict[str, Any], claims: list[str]) -> list[dict[str, Any]]:
    """The report of N shards with one entry for each task again: its criteria in the contract's order, and done only when
    every mandatory one passed, wherever it ran. What is mandatory is the contract's word and not the shard's."""
    place = {c["id"]: (k, c.get("mandatory", True)) for t in contract["tasks"] for k, c in enumerate(t["criteria"])}
    out: list[dict[str, Any]] = []
    for task in dict.fromkeys(r["task"] for r in rows):
        parts = [r for r in rows if r["task"] == task]
        crit = sorted(({**c, "mandatory": place.get(c["id"], (0, True))[1]} for r in parts for c in r["criteria"]),
                      key=lambda c: place.get(c["id"], (1 << 30, True))[0])
        passed = all(c["pass"] for c in crit if c["mandatory"])
        state = ("done" if passed else "FAILED") if task in claims else ("met (unclaimed)" if passed else "open")
        out.append({"task": task, "title": parts[0]["title"], "state": state, "criteria": crit,
                    "seconds": round(sum(r["seconds"] for r in parts), 1)})
    return out


def verify_run(want: list[str], shard: tuple[int, int] | None, rdir: str | None,
               as_json: bool) -> int:
    contract = CONTRACT
    wrong = pieces_problems(contract["tasks"], load_pieces()) if shard else []
    if wrong:
        print("\n".join(f"vv: {w}" for w in wrong), file=sys.stderr)
        return 2
    chash = hashlib.sha256(canon(contract).encode()).hexdigest()
    claims = load_claims()
    sig_rc, sig = signature()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    tasks = partition(contract["tasks"], *shard) if shard else [t for t in contract["tasks"] if not want or t["id"] in want]
    report, failed = [], []
    for t in tasks:
        rows = []
        start = time.monotonic()
        for c in t["criteria"]:
            # XC-174: one flushed line on stderr as each criterion starts, so a shard that runs into its job limit
            # names the criterion it was on (the summary on stdout prints only at the end).
            print(f"vv: start {c['id']} at {time.strftime('%H:%M:%SZ', time.gmtime())}", file=sys.stderr, flush=True)
            began = time.monotonic()
            ok, detail = check(c["verifier"], t)
            rows.append({"id": c["id"], "mandatory": c.get("mandatory", True), "pass": ok, "detail": detail,
                         "statement": c["statement"], "pending": detail.startswith(PENDING),
                         "seconds": round(time.monotonic() - began, 1)})
        passed = all(r["pass"] for r in rows if r["mandatory"])
        state = ("done" if passed else "FAILED") if t["id"] in claims else ("met (unclaimed)" if passed else "open")
        if t["id"] in claims and not passed and t["id"] not in failed:
            failed.append(t["id"])
        report.append({"task": t["id"], **({"piece": t["piece"]} if "piece" in t else {}), "title": t["title"],
                       "state": state, "criteria": rows, "seconds": round(time.monotonic() - start, 1)})
    allow_all = [p for t in contract["tasks"] for p in t.get("scope", {}).get("allow", [])]
    out_of_scope = [f for f in tracked() if not in_scope(f, allow_all)]
    unknown_claims = [c for c in claims if c not in {t["id"] for t in contract["tasks"]}]
    ok = not failed and not out_of_scope and not unknown_claims and sig_rc in (0, 3)
    pending = [c["id"] for r in report for c in r["criteria"] if c["pending"]]
    receipt: dict[str, Any] = {
        "v": "x402conf.vv-receipt/1", "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "head": head,
        "mode": "pre-merge" if PRE_MERGE else "strict", "pending": pending, "contract_sha256": chash,
        "signature": sig.get("status"), "ok": ok, "claimed_failed": failed, "out_of_scope": out_of_scope,
        "unknown_claims": unknown_claims,
        "tasks": [told(r) for r in report]}
    if shard:
        receipt["shard"] = f"{shard[0]}/{shard[1]}"
        receipt["assigned"] = [uid(t) for t in tasks]
        costs, costs_sha = load_costs()
        receipt["partition"] = "cost" if costs else "position"
        receipt["costs_sha256"] = costs_sha
        receipt["pieces"] = load_pieces() if costs else {}
    seal(receipt)
    write_receipt(rdir, receipt, report, f"-shard{shard[0]}of{shard[1]}" if shard else "")
    if as_json:
        print(json.dumps({"receipt": receipt, "report": report}, indent=1))
    else:
        print_summary(receipt, report)
    return 0 if ok else 1


def merge_receipts(paths: list[str], contract: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """One receipt from N shard receipts, and every reason it cannot stand."""
    problems: list[str] = []
    shards: dict[int, dict[str, Any]] = {}
    n_seen: set[int] = set()
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
            rc, rep = doc["receipt"], doc["report"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            problems.append(f"{os.path.basename(p)}: not a shard receipt ({e})")
            continue
        body = {k: v for k, v in rc.items() if k != "sha256"}
        if hashlib.sha256(canon(body).encode()).hexdigest() != rc.get("sha256"):
            problems.append(f"{os.path.basename(p)}: the receipt's sha256 does not match its content")
        try:
            i, n = parse_shard(str(rc.get("shard") or ""))
        except ValueError:
            problems.append(f"{os.path.basename(p)}: no shard I/N in the receipt")
            continue
        n_seen.add(n)
        if i in shards:
            problems.append(f"shard {i}/{n} appears more than once")
            continue
        shards[i] = {"receipt": rc, "report": rep}
    if len(n_seen) > 1:
        problems.append(f"the shards disagree on N: {sorted(n_seen)}")
    n = max(n_seen) if n_seen else 0
    if not n:
        problems.append("no shard receipts")
    for i in range(n):
        if i not in shards:
            problems.append(f"shard {i}/{n} is missing")
    receipts = [shards[i]["receipt"] for i in sorted(shards)]
    for field in ("head", "contract_sha256", "mode", "signature", "out_of_scope", "unknown_claims", "partition",
                  "costs_sha256", "pieces"):
        values = {json.dumps(r.get(field), sort_keys=True) for r in receipts}
        if len(values) > 1:
            problems.append(f"the shards disagree on {field}")
    chash = hashlib.sha256(canon(contract).encode()).hexdigest()
    if receipts and receipts[0].get("contract_sha256") != chash:
        problems.append("the shards verified a different contract from the one checked out here")
    costs, costs_sha = load_costs()
    if receipts and (receipts[0].get("costs_sha256") != costs_sha
                     or receipts[0].get("partition") != ("cost" if costs else "position")):
        problems.append("the shards split by a different vv/costs.json from the one checked out here")
    pieces = load_pieces() if costs else {}
    here = {k: v for k, v in pieces.items() if k in {t["id"] for t in contract["tasks"]}}
    problems += pieces_problems(contract["tasks"], here)
    if receipts and receipts[0].get("pieces") != pieces:
        problems.append("the shards cut other pieces than the vv/costs.json checked out here")
    ran: dict[str, int] = {}
    expected = predicted(contract["tasks"], costs, here, n) if costs and n else []
    slow = []
    for i, sh in sorted(shards.items()):
        part = partition(contract["tasks"], i, n, costs, here) if n else []
        want = [(uid(t), [c["id"] for c in t["criteria"]]) for t in part]
        rows = sh["receipt"].get("tasks", [])
        got = [(t.get("piece") or t["task"], [c["id"] for c in t.get("criteria") or []]) for t in rows]
        said = [(r.get("piece") or r["task"], [(c["id"], c["pass"]) for c in r["criteria"]]) for r in sh["report"]]
        for _, crit in got:
            for c in crit:
                ran[c] = ran.get(c, 0) + 1
        if sh["receipt"].get("assigned") != [u for u, _ in want] or got != want:
            problems.append(f"shard {i}/{n} did not verify exactly its partition")
        if said != [(t.get("piece") or t["task"], [(c["id"], c["pass"]) for c in t.get("criteria") or []]) for t in rows]:
            problems.append(f"shard {i}/{n}: its report is not what its receipt says")
        if not sh["receipt"].get("ok"):
            problems.append(f"shard {i}/{n} failed")
        took = sum(float(t.get("seconds") or 0) for t in rows)
        if expected and took > 1.5 * expected[i]:
            slow.append(f"shard {i}/{n} took {took:.0f} s and vv/costs.json predicts {expected[i]:.0f} s: measure the costs "
                        "again")
    every = [c["id"] for t in contract["tasks"] for c in t["criteria"]]
    none, twice = [c for c in every if not ran.get(c)], sorted(c for c, k in ran.items() if k > 1)
    if n and none:
        problems.append(f"{len(none)} criteria ran in no shard: {', '.join(none[:5])}")
    if twice:
        problems.append(f"{len(twice)} criteria ran in more than one shard: {', '.join(twice[:5])}")
    order = {t["id"]: k for k, t in enumerate(contract["tasks"])}
    report = sorted(together([r for _, sh in sorted(shards.items()) for r in sh["report"]], contract, load_claims()),
                    key=lambda r: order.get(r["task"], 1 << 30))
    tasks = [told(r) for r in report]
    lost = [t["task"] for t in tasks if t["state"] == "FAILED"]
    if lost and all(r.get("ok") for r in receipts):
        problems.append(f"every shard says ok, and a claimed task failed: {', '.join(lost)}")
    first = receipts[0] if receipts else {}
    merged: dict[str, Any] = {
        "v": "x402conf.vv-receipt/1", "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "head": first.get("head", ""), "mode": first.get("mode", ""),
        "pending": [c["id"] for r in report for c in r["criteria"] if c.get("pending")],
        "contract_sha256": first.get("contract_sha256", chash), "signature": first.get("signature"),
        "ok": not problems,
        "claimed_failed": lost,
        "out_of_scope": first.get("out_of_scope", []), "unknown_claims": first.get("unknown_claims", []),
        "tasks": tasks, "shards": [{"shard": r["shard"], "sha256": r["sha256"]} for r in receipts],
        "merge_problems": problems, "over_prediction": slow}
    return seal(merged), report, problems


def costs_main(args: list[str]) -> int:
    if args == ["--predict"]:
        costs = load_costs()[0]
        if not costs:
            print("vv costs --predict: no vv/costs.json", file=sys.stderr)
            return 2
        try:
            n = ci_shard_count()
        except (OSError, ValueError) as e:
            print(f"vv costs --predict: {e}", file=sys.stderr)
            return 2
        print(json.dumps(predict(costs, n)))
        return 0
    runs: list[str] = []
    out = COSTS_FILE
    dirs: list[str] = []
    k = 0
    while k < len(args):
        if args[k] in ("--run", "--out"):
            if k + 1 >= len(args):
                print(f"vv costs: {args[k]} needs a value", file=sys.stderr)
                return 2
            if args[k] == "--run":
                runs.append(args[k + 1])
            else:
                out = args[k + 1]
            k += 2
            continue
        dirs.append(args[k])
        k += 1
    if len(dirs) != 1:
        print("vv costs: give one directory of receipts", file=sys.stderr)
        return 2
    paths = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(dirs[0]) for f in fs
                   if f.startswith("vv-") and f.endswith(".json"))
    try:
        doc = costs_from_receipts(paths, runs, load_pieces())
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"vv costs: {e}", file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=1) + "\n")
    print(f"wrote {len(doc['seconds'])} task costs from {len(paths)} receipts to {out}")
    return 0


def main(argv: list[str]) -> int:
    if argv[1:2] == ["hygiene"]:
        h = hygiene()
        print(json.dumps({"hits": len(h), "detail": h[:50]}))
        return 0 if not h else 1
    if argv[1:2] == ["costs"]:
        return costs_main(argv[2:])
    if argv[1:2] not in (["verify"], ["merge"]):
        print(__doc__)
        return 2
    args = argv[2:]
    rdir = shard_arg = None
    rest: list[str] = []
    k = 0
    while k < len(args):
        a = args[k]
        if a in ("--receipts", "--shard"):
            if k + 1 >= len(args):
                print(f"vv: {a} needs a value", file=sys.stderr)
                return 2
            if a == "--receipts":
                rdir = args[k + 1]
            else:
                shard_arg = args[k + 1]
            k += 2
            continue
        rest.append(a)
        k += 1
    as_json = "--json" in rest
    if argv[1] == "merge":
        dirs = [a for a in rest if not a.startswith("--")]
        if len(dirs) != 1:
            print("vv merge: give one directory of shard receipts", file=sys.stderr)
            return 2
        paths = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(dirs[0]) for f in fs
                       if f.startswith("vv-") and f.endswith(".json"))
        wrong = pieces_problems(CONTRACT["tasks"], load_pieces())
        if wrong:
            print("\n".join(f"vv merge: {w}" for w in wrong), file=sys.stderr)
            return 2
        receipt, report, problems = merge_receipts(paths, CONTRACT)
        write_receipt(rdir, receipt, report, "-merged")
        if as_json:
            print(json.dumps({"receipt": receipt, "report": report}, indent=1))
        else:
            print_summary(receipt, report, problems)
            print("".join(f"COSTS: {x}\n" for x in receipt["over_prediction"]), end="")
        return 0 if receipt["ok"] else 1
    global PRE_MERGE
    PRE_MERGE = "--pre-merge" in rest or os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
    want = [a for a in rest if not a.startswith("--")]
    shard = None
    if shard_arg is not None:
        if want:
            print("vv verify: --shard verifies a partition of the whole contract; it does not take task ids",
                  file=sys.stderr)
            return 2
        try:
            shard = parse_shard(shard_arg)
        except ValueError as e:
            print(f"vv verify: {e}", file=sys.stderr)
            return 2
    return verify_run(want, shard, rdir, as_json)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
