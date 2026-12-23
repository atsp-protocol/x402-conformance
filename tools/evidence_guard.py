#!/usr/bin/env python3
"""Shared guard for coverage slices (XC-54): testnet ids only, loopback facilitators only, no /settle unless allowed."""
from __future__ import annotations

import urllib.parse

# Testnet ids from the upstream x402 mechanisms catalog and the network support page.
TESTNET_IDS = frozenset({
    "eip155:84532", "eip155:11155111", "eip155:80002", "eip155:421614",
    "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "tvm:-3", "algorand:SGO1GKSzyE7IEPItTxCByw9x8FmnrCDe",
    "stellar:testnet", "aptos:2", "hedera:testnet", "keeta:testnet", "near:testnet",
    "canton:testnet", "ccd:testnet", "xrpl:1", "cardano:preprod", "sui:testnet", "atto:dev",
    "casper:casper-test",
})
MAINNET_HINTS = ("eip155:1", "eip155:8453", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "tvm:-239",
                 "hedera:mainnet", "near:mainnet", "canton:mainnet", "sui:mainnet", "cardano:mainnet")
REASONS = ("hosted-only", "mainnet-only", "needs-credentials", "needs-proprietary-runtime",
           "spec-only-no-implementation")


class GuardError(ValueError):
    """A coverage slice tried to reach mainnet, a non-loopback host or a /settle it was not allowed."""


def check_networks(networks: object, *, allowed_extra: frozenset[str] = frozenset()) -> None:
    """Refuse any CAIP-2 id that is not a known testnet id (mainnet ids included)."""
    if isinstance(networks, str):
        networks = [networks]
    if not isinstance(networks, list | tuple | set | frozenset):
        raise GuardError("networks must be a list of CAIP-2 ids")
    for net in networks:
        if not isinstance(net, str) or (net not in TESTNET_IDS and net not in allowed_extra):
            raise GuardError(f"network not on the testnet allow-list: {net!r}")


def check_facilitator_url(url: object) -> None:
    """Refuse any facilitator URL that is not loopback (127.0.0.1, ::1 or localhost)."""
    if not isinstance(url, str) or not url:
        raise GuardError("facilitator URL is missing")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "localhost" or host in ("127.0.0.1", "::1"):
        return
    raise GuardError(f"facilitator URL is not on loopback: {url!r}")


def check_settle(path_or_method: object, *, task_allows_settle: bool = False) -> None:
    """Refuse a /settle call unless the task explicitly allows settlement."""
    text = str(path_or_method or "")
    if "settle" in text.lower() and not task_allows_settle:
        raise GuardError("/settle call refused: this coverage slice is verify-only")
