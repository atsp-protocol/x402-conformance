#!/usr/bin/env python3
"""XC-388: the rule every case of the corpus meets, old and new.

    python3 tools/corpus_admit.py --check            every case under corpus/cases/; exit 1 names each reason
    python3 tools/corpus_admit.py FILE ...           the same for files that are not in the corpus yet

A case
  - validates against corpus/case.schema.json;
  - names at least one check id, and only ids that the catalogue has, and what shows that the suite catches it;
  - says its source: 'own faulty build', 'public issue' with its link, or 'shared by its owner' with the day of the owner's
    written yes. The yes itself stays private;
  - holds no host name, address or key but our own doubles', the Range's and the names reserved for examples.
"""
from __future__ import annotations

import argparse
import datetime
import ipaddress
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from x402conf import cli  # noqa: E402
from x402conf.discovery import Validator  # noqa: E402
from x402conf.spec import SOLANA_TESTNET  # noqa: E402

CASES = "corpus/cases"
REPO = "https://github.com/atsp-protocol/x402-conformance/"
RESERVED = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|(?:^|\.)example\.(?:com|net|org)$")
# what our doubles use: the constants the anonymiser keeps, the TypeScript double's signer and its fee payer (its own address
# since 2.2.0, ts/src/double.ts; the System Program's until then, which older cases hold)
# and the name of a public test network, solana:<genesis hash>: it looks like an address and is no account (R37 asks for it)
OURS = {*cli._KEEP, "0x000000000000000000000000000000000000dEaD", "11111111111111111111111111111111",
        "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS", SOLANA_TESTNET.split(":")[1]}
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>`]+", re.I)
EVM = re.compile(r"\b0x[0-9a-fA-F]{16,}\b")
B58 = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,88}\b")
HOST = re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|xyz|ai|app|dev|co|cloud|sh|gg|so|me|tech)\b", re.I)
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
KEYS = (re.compile(r"-----BEGIN [A-Z ]+-----"), re.compile(r"\b(?:0x)?[0-9a-fA-F]{64}\b"),
        re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{80,90}\b"), re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"),
        re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}\b"))


def ours(host: str) -> bool:
    """A loopback address, a name reserved for examples, or the Range."""
    host = host.strip("[]").rstrip(".").lower()
    hosts = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))
    if host == "localhost" or RESERVED.search(host) or host == urlsplit(hosts["range_base"]).hostname:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    documentation = map(ipaddress.ip_network, ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32"))
    return ip.is_loopback or any(ip in n for n in documentation if ip.version == n.version)


def strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (str(k), *strings(v))]
    return [s for v in value for s in strings(v)] if isinstance(value, list) else [value] if isinstance(value, str) else []


def foreign(case: dict[str, Any]) -> list[str]:
    """The hosts, addresses and keys in a case that are not ours."""
    found = []
    seen = {k: v for k, v in case.items() if k not in ("source_url", "regression", "fix")}   # what a run said, and its texts
    for text in strings(seen):
        if any(k.search(text) for k in KEYS):
            found.append("it holds a key or a signature")
        hosts = [urlsplit(u).hostname or "" for u in URL.findall(text)]
        bare = URL.sub(" ", text)
        hosts += [m.group(0) for m in HOST.finditer(bare)] + [m.group(0).split(":")[0] for m in IP.finditer(bare)]
        found += [f"it names the host {h}, which is not ours" for h in hosts if not ours(h)]
        # the anonymiser cuts a long text, and one of ours at its very end may be cut with it
        found += [f"it holds the address {a}, which is not one of our doubles'" for pattern in (EVM, B58)
                  for a in pattern.findall(text) if a not in OURS and not any(k.search(a) for k in KEYS)
                  and not (len(text) == 300 and text.endswith(a) and any(o.startswith(a) for o in OURS))]
    for text in strings(case.get("regression")):
        found += [f"its regression block links {u}, which is not this repository" for u in URL.findall(text)
                  if not u.startswith(REPO)]
    return list(dict.fromkeys(found))


def problems(case: Any, today: datetime.date | None = None) -> list[str]:
    """Why a case is not admitted, each reason by itself."""
    schema = json.loads((ROOT / "corpus/case.schema.json").read_text(encoding="utf-8"))
    wrong = Validator(schema).validate(case)
    if wrong or not isinstance(case, dict):
        return [f"the schema refuses it: {w}" for w in wrong] or ["the schema refuses it: it is no object"]
    known = {c["id"] for c in json.loads((ROOT / "agent/catalog.json").read_text(encoding="utf-8"))["checks"]}
    out = [f"there is no check {i}" for i in case["failed_ids"] if i not in known]
    regression = case.get("regression")
    if regression is None:
        out.append("nothing in it shows that the suite catches it: a regression block (corpus/TEMPLATE.md)")
    elif not set(regression["expect_failed"]) <= set(case["failed_ids"]):
        out.append("its regression block expects a check to fail that the case doesn't name")
    source = case.get("source")
    if source is None:
        out.append("it names no source")
    if source == "public issue" and not case.get("source_url"):
        out.append("its source is a public issue and it has no link to it")
    if source == "shared by its owner":
        try:
            day = datetime.date.fromisoformat(case.get("owner_yes", ""))
        except ValueError:
            out.append("it was shared by its owner and has no day of the owner's yes")
        else:
            if day > (today or datetime.datetime.now(datetime.timezone.utc).date()):
                out.append("the day of the owner's yes has not come yet")
    if source != "public issue" and case.get("source_url") or source != "shared by its owner" and case.get("owner_yes"):
        out.append("it carries the link or the day of another source than its own")
    return out + foreign(case)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="every case under corpus/cases/")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args(argv)
    paths = [Path(f) for f in a.files] if a.files else sorted((ROOT / CASES).rglob("*.json"))
    bad = 0
    for path in paths:
        try:
            found = problems(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, RecursionError):
            found = ["it is no JSON"]
        bad += bool(found)
        for f in found:
            print(f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: {f}")
    if not paths:
        print("corpus_admit: there is no case")
        return 1
    print(f"corpus_admit: {len(paths) - bad} of {len(paths)} cases meet the rule")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
