#!/usr/bin/env python3
"""XC-353: read one row of the token-domain table (src/x402conf/token_domains.py) from the token contract itself.

    python3 tools/token_domains.py NETWORK RPC-URL TOKEN     e.g. eip155:84532 https://<a Base Sepolia RPC> 0x036C...
    python3 tools/token_domains.py --check                   every row of the table recomputes, offline

A row is never copied from a list. The first form asks the RPC endpoint you name, at one block: the chain id (it must be
the network's), name(), version() and DOMAIN_SEPARATOR() of the token contract. It then hashes the name, the version,
the chain id and the contract address as EIP-712 says and compares the result with the separator the contract returned.
Equal: the two strings are the domain the contract signs under, and the row is printed for both suites. Not equal: the
contract signs under other values than name() and version() return (some tokens do), nothing is printed for the table
and the exit code is 1.

This is the only place that asks a chain: four read-only calls, when a maintainer adds or refreshes a row. The suite,
its checks and its tests read the table and ask nothing."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from x402conf import eip712  # noqa: E402
from x402conf.token_domains import TOKEN_DOMAINS  # noqa: E402

NAME, VERSION, SEPARATOR = "0x06fdde03", "0x54fd4d50", "0x3644e515"   # name(), version(), DOMAIN_SEPARATOR()
MAX_BYTES = 1 << 16
# Some public endpoints refuse the library's default name; this one says what is asking.
USER_AGENT = "x402-conformance token_domains.py (+https://github.com/atsp-protocol/x402-conformance)"


def recomputed(name: str, version: str, network: str, asset: str) -> str:
    """The EIP-712 domain separator of these four values, as the contract computes its own."""
    domain = {"name": name, "version": version, "chainId": int(network.split(":")[1]), "verifyingContract": asset}
    return "0x" + eip712.domain_separator(domain).hex()


def abi_string(data: str) -> str:
    """One ABI-encoded string, the whole return value of name() or version()."""
    raw = bytes.fromhex(data[2:])
    offset = int.from_bytes(raw[:32], "big")
    length = int.from_bytes(raw[offset:offset + 32], "big")
    if offset + 32 + length > len(raw):
        raise ValueError("the answer is not one ABI-encoded string")
    return raw[offset + 32:offset + 32 + length].decode("utf-8")


def call(url: str, method: str, params: list[Any]) -> Any:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, body, {"content-type": "application/json", "user-agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310  (the maintainer names the endpoint)
        doc = json.loads(r.read(MAX_BYTES + 1)[:MAX_BYTES])
    if not isinstance(doc, dict) or "result" not in doc:
        raise ValueError(f"{method}: {str(doc.get('error') if isinstance(doc, dict) else doc)[:200]}")
    return doc["result"]


def read(network: str, url: str, asset: str) -> dict[str, Any]:
    chain = int(call(url, "eth_chainId", []), 16)
    if f"eip155:{chain}" != network:
        raise ValueError(f"the endpoint is chain {chain}, not {network}")
    block = call(url, "eth_blockNumber", [])
    name, version, separator = (call(url, "eth_call", [{"to": asset, "data": sel}, block])
                                for sel in (NAME, VERSION, SEPARATOR))
    return {"network": network, "asset": asset, "name": abi_string(name), "version": abi_string(version),
            "block": int(block, 16), "read": time.strftime("%Y-%m-%d", time.gmtime()), "separator": str(separator).lower()}


def check() -> list[str]:
    return [f"{r['network']} {r['asset']}: name and version do not hash to the recorded separator"
            for r in TOKEN_DOMAINS if recomputed(r["name"], r["version"], r["network"], r["asset"]) != r["separator"]]


def main(argv: list[str]) -> int:
    if argv == ["--check"]:
        problems = check()
        print("\n".join(problems) if problems else f"token domains: {len(TOKEN_DOMAINS)} rows, each recomputes")
        return 1 if problems else 0
    if len(argv) != 3 or not re.fullmatch(r"eip155:[0-9]+", argv[0]) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", argv[2]):
        print(__doc__)
        return 2
    try:
        row = read(*argv)
    except (OSError, ValueError) as e:   # the endpoint did not answer, or not with what was asked
        print(f"NOT READ: {type(e).__name__}: {str(e)[:300]}")
        return 1
    mine = recomputed(row["name"], row["version"], row["network"], row["asset"])
    if mine != row["separator"]:
        print(f"NOT A ROW: name() {row['name']!r} and version() {row['version']!r} hash to {mine}, and the contract's "
              f"DOMAIN_SEPARATOR() at block {row['block']} is {row['separator']}: it signs under other values")
        return 1
    print("the separator recomputes; the row, for src/x402conf/token_domains.py and ts/src/token-domains.ts:")
    print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
