"""The address this shop is paid at. Yours, when you give it: PAY_TO_EVM for Base Sepolia, PAY_TO_SOLANA for Solana devnet.
Without it a key is made at each start and kept in a file of the system's temporary folder that only you can read, and one
line on stderr says so. The key itself is never printed. Set your own before you sell: a payment names the address, and a
new start has another. EACH WORKER of one shop makes its own too: with more than one, set your own from the first day."""

from __future__ import annotations

import functools
import os
import sys
import tempfile


@functools.cache
def pay_to_for(network: str) -> str:
    evm = network.startswith("eip155:")
    name = "PAY_TO_EVM" if evm else "PAY_TO_SOLANA"
    if os.environ.get(name):
        return os.environ[name]
    if evm:
        from eth_account import Account

        account = Account.create()
        key, address = "0x" + bytes(account.key).hex(), str(account.address)
    else:
        from solders.keypair import Keypair

        pair = Keypair()
        key, address = str(list(bytes(pair))), str(pair.pubkey())  # the 64 numbers a Solana wallet reads
    handle, path = tempfile.mkstemp(prefix="x402-pay-to-", suffix=".key" if evm else ".json")  # mode 600
    with os.fdopen(handle, "w") as f:
        f.write(key)
    print(f"pay-to: {address}, a new address made for this run. Its key is in {path}. To be paid at your own address, "
          f"set {name}=<your address>.", file=sys.stderr, flush=True)
    return address
