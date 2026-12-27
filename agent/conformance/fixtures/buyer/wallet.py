"""A fixture of the adoption kit: a client with an account made for this run, which holds nothing."""
from eth_account import Account
from x402 import x402ClientSync
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import register_exact_evm_client


def client() -> x402ClientSync:
    made = x402ClientSync()
    register_exact_evm_client(made, EthAccountSigner(Account.create()))
    return made
