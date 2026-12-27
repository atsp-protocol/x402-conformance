# Quickstart: Go gin (x402 Go SDK, pinned in go.mod)

The smallest paid route on this stack: one `GET` at $0.001 on Solana devnet (set `EXAMPLE_NETWORK=eip155:84532` for Base Sepolia). It reads its facilitator from `X402_FACILITATOR_URL` and its port from `PORT`.

It is paid at the address you give it, in `PAY_TO_SOLANA` or, on Base Sepolia, `PAY_TO_EVM`. Without one it makes a new address at each start, keeps its key in a file in the temporary folder and names both on stderr.

Payments that are not final yet are kept in `open-payments.jsonl` in the working directory, so that a restart doesn't ask their buyers to pay again: one server for each file. `X402_OPEN_PAYMENTS` names another file; set it empty and they are kept in memory alone.

From the repository root, one command goes from a clean checkout to a first conformance result:

```
sh tools/quickstart.sh go
```

To run it by hand, from this directory, with a facilitator at `X402_FACILITATOR_URL`:

```
X402_FACILITATOR_URL=http://127.0.0.1:4402 PORT=4020 go run .
```
