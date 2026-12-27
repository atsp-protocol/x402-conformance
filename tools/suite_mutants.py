#!/usr/bin/env python3
"""XC-454: what do the suite's own offline checks miss?

    python3 tools/suite_mutants.py --check [--jobs N]    every wrong rule is caught, or has a written reason; rc 1 otherwise
    python3 tools/suite_mutants.py --list  [--jobs N]    the wrong rules no check sees, one a line

The reference facilitator (src/x402conf/mock.py) is a set of rules. Each is made wrong, one at a time, by program: a
comparison turned or shifted, a number moved by one, a condition fixed to yes or no or left out, a refusal turned into
a yes. Then the offline checks grade it. A wrong rule that every check passes is a survivor: a hole in the suite, or a
change that means nothing. evidence/suite-mutants.json gives the reason for each that is left, and this tool never
writes there: a reason comes from somebody who has read the case. A survivor without a reason is red, and so is a
reason for a wrong rule that is caught or gone, so the file can't outlive what it speaks of.

A wrong rule is known by its function, its line of code and what was changed, not by its line number. No network, no
key that holds anything, no payment. The reference is changed in memory alone.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import signal
import sys
import types
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = "src/x402conf/mock.py"
REASONS = "evidence/suite-mutants.json"
# what the reference decides with
RULES = {"Reference", "atomic_units", "evm_chain_id", "requirements_hash", "_fail", "Chain"}
SECONDS = 120   # a changed rule that never ends is caught
SWAP: dict[type, list[type]] = {
    ast.Lt: [ast.LtE, ast.Gt], ast.LtE: [ast.Lt, ast.Gt], ast.Gt: [ast.GtE, ast.Lt], ast.GtE: [ast.Gt, ast.Lt],
    ast.Eq: [ast.NotEq], ast.NotEq: [ast.Eq], ast.In: [ast.NotIn],
    ast.NotIn: [ast.In], ast.Is: [ast.IsNot], ast.IsNot: [ast.Is]}


def changes(top: ast.AST) -> Iterator[tuple[int, str]]:
    """Makes one change at a time inside top, names it, and takes it back when asked for the next."""
    for node in ast.walk(top):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            was = node.ops[0]
            for new in SWAP.get(type(was), []):
                node.ops[0] = new()
                yield node.lineno, f"{type(was).__name__} becomes {new.__name__}"
            node.ops[0] = was
        elif isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            number = node.value
            for moved in (number + 1, number - 1):
                node.value = moved
                yield node.lineno, f"{number} becomes {moved}"
            node.value = number
        elif isinstance(node, ast.If):
            test = node.test
            for fixed in (True, False):
                node.test = ast.copy_location(ast.Constant(fixed), test)
                yield node.lineno, f"the condition is always {fixed}"
            node.test = test
        elif isinstance(node, ast.BoolOp):
            parts = list(node.values)
            for i, part in enumerate(parts):
                left = parts[:i] + parts[i + 1:]
                node.values = left if len(left) > 1 else left * 2
                yield part.lineno, f"part {i + 1} of {len(parts)} is left out ({ast.unparse(part)[:80]})"
            node.values = parts
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "isValid" and value.__class__ is ast.Constant:
                    assert isinstance(value, ast.Constant)
                    said = value.value
                    value.value = not said
                    yield node.lineno, f"isValid {said} becomes {not said}"
                    value.value = said


def mutants(source: str) -> list[tuple[str, str]]:
    """(name, changed source) for each single change; two changes that give the same code count once."""
    tree, lines = ast.parse(source), source.split("\n")
    seen, out, names = {ast.unparse(tree)}, [], set()
    for top in tree.body:
        if getattr(top, "name", None) not in RULES:
            continue
        functions = [n for n in ast.walk(top) if isinstance(n, ast.FunctionDef)] or [top]
        for line, what in changes(top):
            code = ast.unparse(tree)
            if code in seen:
                continue
            seen.add(code)
            around = [f for f in functions if f.lineno <= line <= (f.end_lineno or line)]
            where = max(around, key=lambda f: f.lineno, default=top)
            name = base = f"{getattr(where, 'name', '')}: {' '.join(lines[line - 1].split())}: {what}"
            n = 1
            while name in names:
                n += 1
                name = f"{base} ({n})"
            names.add(name)
            out.append((name, code))
    return out


def red_checks(source: str) -> list[str]:
    """The offline checks that fail the reference in source. The changed module takes the place of x402conf.mock before anything
    imports it, so this runs in a process of its own."""
    sys.path.insert(0, os.path.join(ROOT, "src"))
    import x402conf
    mod = types.ModuleType("x402conf.mock")
    mod.__package__, mod.__file__ = "x402conf", os.path.join(ROOT, SOURCE)
    sys.modules["x402conf.mock"] = mod
    exec(compile(source, mod.__file__, "exec"), mod.__dict__)
    x402conf.mock = mod
    from x402conf import harness
    assert harness.M is mod, "the checks were loaded with another reference"
    return [r["check"].split()[0] for r in harness.check_safety(mod.Reference(), mod.vectors()) if r["pass"] is False]


def _late(*_: Any) -> None:
    raise TimeoutError


def judge(job: tuple[str, str]) -> tuple[str, list[str]]:
    name, code = job
    signal.signal(signal.SIGALRM, _late)
    signal.alarm(SECONDS)
    try:
        return name, red_checks(code)
    except TimeoutError:
        return name, ["it never ended"]
    except Exception as e:  # noqa: BLE001  a reference that breaks is seen by whoever runs it
        return name, [f"it raised {type(e).__name__}"]
    finally:
        signal.alarm(0)


def alone(job: tuple[str, str]) -> tuple[str, list[str]]:
    """judge() in a new process that ends with it. (max_tasks_per_child does that for a whole pool, from Python 3.11 on.)"""
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as one:
        return one.submit(judge, job).result()


def measure(source: str, jobs: int) -> tuple[int, list[str]]:
    """(how many wrong rules, the names of those no check sees). The unchanged reference has to be green, or
    nothing is measured."""
    with ThreadPoolExecutor(jobs) as pool:
        sound = alone(("the reference as it is", source))[1]
        if sound:
            why = ", ".join(sound)
            raise SystemExit(f"suite_mutants: the unchanged reference is red ({why}), so nothing can be measured")
        found = list(pool.map(alone, mutants(source)))
    return len(found), [name for name, red in found if not red]


def problems(survivors: list[str], reasons: dict[str, str]) -> list[str]:
    bad = [f"no check sees this wrong rule, and nobody has written why: {s}" for s in survivors if s not in reasons]
    bad += [f"a reason stands for a wrong rule that is caught or gone: {r}" for r in reasons if r not in survivors]
    return bad + [f"this is no reason: {r}" for r, why in reasons.items() if len(why.split()) < 4]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    a = ap.parse_args(argv)
    if a.check == a.list:
        ap.error("one of --check and --list")
    with open(os.path.join(ROOT, SOURCE), encoding="utf-8") as f:
        n, survivors = measure(f.read(), a.jobs)
    if n < 100:
        print(f"suite_mutants: only {n} wrong rules were made: the reference has more rules than that")
        return 1
    if a.list:
        print("\n".join(survivors))
        return 0
    with open(os.path.join(ROOT, REASONS), encoding="utf-8") as f:
        bad = problems(survivors, json.load(f)["reasons"])
    print("\n".join(bad))
    print(f"suite_mutants: {n} wrong rules, {n - len(survivors)} caught, {len(survivors)} left; "
          f"{len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
