#!/usr/bin/env python3
"""The public surface of the suite at a git ref (XC-227).

Usage:
  python3 tools/surface.py --at v1.7.0 > docs/compat/surface-1.7.0.json
  python3 tools/surface.py --at v1.7.0 --check docs/compat/surface-1.7.0.json
  python3 tools/surface.py                 # current working tree
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(ref: str | None, rel: str) -> str:
    if ref:
        return subprocess.check_output(["git", "-C", ROOT, "show", f"{ref}:{rel}"], text=True,
                                       stderr=subprocess.DEVNULL)
    path = os.path.join(ROOT, rel)
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


def _python_cli(text: str) -> dict:
    subcommands, options = set(), set()
    if not text:
        return {"subcommands": [], "options": []}
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if name in ("add_parser", "add_subparsers"):
                for a in node.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        subcommands.add(a.value)
            if name == "add_argument":
                for a in node.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("--"):
                        options.add(a.value)
                for kw in node.keywords:
                    if kw.arg in ("help", "default") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        for m in re.findall(r"--[a-z0-9][a-z0-9-]*", kw.value.value):
                            options.add(m)
    return {"subcommands": sorted(subcommands), "options": sorted(options)}


def _ts_cli(text: str) -> dict:
    subcommands = set(re.findall(r'cmd\s*===\s*"([a-z0-9-]+)"', text))
    subcommands |= set(re.findall(r'case\s+"([a-z0-9-]+)"\s*:', text))
    # commands named in the usage block
    for m in re.finditer(r"x402conf-svm\s+([a-z][a-z0-9-]+)", text):
        if m.group(1) not in ("--help", "--version"):
            subcommands.add(m.group(1))
    options = set(re.findall(r'"(--?[a-z0-9][a-z0-9-]*)"', text))
    options |= set(re.findall(r"--[a-z0-9][a-z0-9-]*", text))
    return {"subcommands": sorted(subcommands), "options": sorted(options)}


def _yaml_block(text: str, top_key: str) -> list[str]:
    out, inside = [], False
    for line in text.splitlines():
        if re.match(rf"^{re.escape(top_key)}:\s*$", line):
            inside = True
            continue
        if inside:
            if line and not line.startswith((" ", "\t")):
                break
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if m:
                out.append(m.group(1))
    return sorted(set(out))


def _workflow_call_inputs(text: str) -> list[str]:
    out, in_call, in_inputs = [], False, False
    for line in text.splitlines():
        if re.match(r"^  workflow_call:\s*$", line):
            in_call = True
            continue
        if in_call:
            if line and not line.startswith("    "):
                in_call = False
                continue
            if re.match(r"^    inputs:\s*$", line):
                in_inputs = True
                continue
            if in_inputs:
                if line and not line.startswith("      "):
                    in_inputs = False
                    continue
                m = re.match(r"^      ([A-Za-z0-9_-]+):\s*$", line)
                if m:
                    out.append(m.group(1))
    return sorted(set(out))


def _ts_exports(text: str) -> list[str]:
    names = set()
    for m in re.finditer(r"export\s+(?:async\s+)?(?:function|const|let|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)", text):
        names.add(m.group(1))
    for m in re.finditer(r"export\s*\{([^}]*)\}", text):
        for part in m.group(1).split(","):
            part = part.strip()
            part = re.sub(r"^type\s+", "", part)
            if not part:
                continue
            part = part.split(" as ")[-1].strip()
            if re.match(r"^[A-Za-z_$][\w$]*$", part):
                names.add(part)
    return sorted(names)


def collect(ref: str | None = None) -> dict:
    cli = _python_cli(_read(ref, "src/x402conf/cli.py"))
    devnet = _python_cli(_read(ref, "src/x402conf/devnet/runner.py"))
    ts = _ts_cli(_read(ref, "ts/src/cli.ts"))
    action = _read(ref, "action.yml")
    conformance = _read(ref, ".github/workflows/conformance.yml")
    pytest_plugin = _read(ref, "src/x402conf/pytest_plugin.py")
    tools_ts = _read(ref, "ts/mcp/src/tools.ts")
    out = {
        "schema": "x402-conformance.surface/1",
        "ref": ref or "working-tree",
        "python_cli": cli,
        "devnet_cli": devnet,
        "ts_cli": ts,
        "action": {"inputs": _yaml_block(action, "inputs"), "outputs": _yaml_block(action, "outputs")},
        "conformance_workflow": {"inputs": _workflow_call_inputs(conformance)},
        "ts_exports": {
            "index": _ts_exports(_read(ref, "ts/src/index.ts")),
            "testing": _ts_exports(_read(ref, "ts/src/testing.ts")),
        },
        "pytest_options": sorted(set(re.findall(r'addoption\(\s*"( --?[^\s"]+)"'.replace(" ", ""), pytest_plugin))),
        "mcp_tools": sorted(set(re.findall(r'name:\s*"([^"]+)"', tools_ts))),
    }
    return out


def missing_entries(snapshot: dict, current: dict) -> list[str]:
    """Entries present in the snapshot surface but absent from the current surface."""
    out = []
    for a, b in (
        ("python_cli", None), ("devnet_cli", None), ("ts_cli", None),
        ("action", None), ("conformance_workflow", None), ("ts_exports", None),
    ):
        old, new = snapshot.get(a, {}), current.get(a, {})
        if isinstance(old, dict) and isinstance(new, dict):
            for k, vals in old.items():
                if isinstance(vals, list):
                    absent = sorted(set(vals) - set(new.get(k, [])))
                    out += [f"{a}.{k}.{x}" for x in absent]
    for k in ("pytest_options", "mcp_tools"):
        out += [f"{k}.{x}" for x in sorted(set(snapshot.get(k, [])) - set(current.get(k, [])))]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--at", default=None)
    ap.add_argument("--check", default=None)
    a = ap.parse_args(argv)
    if a.at == "HEAD" and a.check is None:
        pass
    try:
        cur = collect(a.at if a.at not in (None, "working-tree") else None)
    except subprocess.CalledProcessError as e:
        print(f"surface: cannot read ref {a.at}: {e}", file=sys.stderr)
        return 2
    text = json.dumps(cur, indent=1, sort_keys=True) + "\n"
    if a.check:
        try:
            want = json.load(open(a.check, encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"surface: cannot read {a.check}: {e}", file=sys.stderr)
            return 2
        if want == cur:
            print(f"surface: {a.check} is current at {cur['ref']} ({len(cur['mcp_tools'])} MCP tools)")
            return 0
        miss = missing_entries(want, cur) if a.at is None or a.at == "HEAD" else []
        print(f"surface: {a.check} differs from {cur['ref']}" + (f"; missing: {miss}" if miss else ""))
        return 1
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
