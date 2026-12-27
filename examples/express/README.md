# Quickstart: Express (@x402/express 2.35.0)

The smallest paid route on this stack: one `GET` at $0.001 on Solana devnet (set `EXAMPLE_NETWORK=eip155:84532` for Base Sepolia). It reads its facilitator from `X402_FACILITATOR_URL` and its port from `PORT`.

It is paid at the address you give it, in `PAY_TO_SOLANA` or, on Base Sepolia, `PAY_TO_EVM`. Without one it makes a new address at each start, keeps its key in a file in the temporary folder and names both on stderr.

A payment that `/settle` was asked for and that got no clear yes is kept in `open-payments.jsonl`, in the folder you start it from, so that its buyer isn't asked to pay again after a restart. `X402_OPEN_PAYMENTS` names another file; empty, it is kept in memory alone.

From the repository root, one command goes from a clean checkout to a first conformance result:

```
sh tools/quickstart.sh express
```

To run it by hand, from this directory, with a facilitator at `X402_FACILITATOR_URL`:

```
npm ci && X402_FACILITATOR_URL=http://127.0.0.1:4402 PORT=4020 node server.mjs
```

Without a payment service at that address it answers 500 to everybody, also to a request without a payment. To try the shop alone, let the probe start it and play the payment service:

```
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "PORT=4020 node server.mjs"
```
