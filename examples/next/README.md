# Quickstart: Next (@x402/next 2.35.0, App Router API route)

The smallest paid route on this stack: one `GET` at $0.001 on Solana devnet (set `EXAMPLE_NETWORK=eip155:84532` for Base Sepolia). It reads its facilitator from `X402_FACILITATOR_URL`; its port is the one `next dev -p` names (4020 below).

It is paid at the address you give it, in `PAY_TO_SOLANA` or, on Base Sepolia, `PAY_TO_EVM`. Without one it stops at the start and says so.

Set `X402_OPEN_PAYMENTS` to a file, and a payment that `/settle` was asked for and that got no clear yes is kept there, so that its buyer isn't asked to pay again after a restart. Without it, it is kept in memory alone. One process for each file.

From the repository root, one command goes from a clean checkout to a first conformance result:

```
sh tools/quickstart.sh next
```

To run it by hand, from this directory, with a facilitator at `X402_FACILITATOR_URL`:

```
npm ci && PAY_TO_SOLANA=<your address> X402_FACILITATOR_URL=http://127.0.0.1:4402 npx next dev -p 4020 -H 127.0.0.1   # the route is /api/paid
```
