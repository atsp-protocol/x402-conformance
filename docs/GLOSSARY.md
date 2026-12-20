# Glossary

The words the [README](https://github.com/atsp-protocol/x402-conformance#readme) uses, in one line each.

## x402
An HTTP payment protocol: a server answers 402 Payment Required with an offer, the client pays, and the server serves.

## 402 answer
A server's reply to an unpaid request for a paid URL: HTTP 402 with a PAYMENT-REQUIRED offer. P1-P7 grade it.

## Paid route
A URL that serves only after a payment, behind x402 middleware.

## Resource server
The server that sells the paid route. The probe tests it behind a facilitator double.

## Facilitator
The service that verifies a payment and settles it on chain (`/verify`, `/settle`, `/supported`).

## Facilitator double
A stand-in facilitator the probe runs on loopback, which can answer wrongly on purpose (a timeout, a broken body,
`settlement_pending`) to see whether your server still serves.

## Settlement
The facilitator's on-chain transfer of a payment. A seller should serve only after a final, successful settlement.

## Fault injection
Running your server against deliberately broken facilitator answers, one fault per check.

## Probe
The TypeScript runner (`x402conf-svm probe`) that injects the faults against your resource server.

## Check
One graded property, with an id such as R3 or P5, its spec text and its fix. Every check has a control that passes
and a faulty build it catches.

## Check family
A group of checks by what they test: S facilitator `/supported`, P a 402 answer, F facilitator safety, R a resource
server, C a client, D discovery, G an A2A skill, W sign-in-with-x, U upto, B batch settlement, X paid MCP tools.

## Unsupported
A check that could not be graded, for example because the server offers no network the probe grades. It is not a
pass and not a failure. By default the run exits 0 and a warning names it; `--fail-on-unsupported` makes it exit 3.

## Incomplete
The result of a run in which nothing failed but a check was unsupported. It never reads pass and earns no badge.

## Devnet and testnet
Public test networks (Solana devnet, Base Sepolia) where tokens have no value. The suite never uses mainnet money.

## Operator permission
The written permission of a server's operator, which the suite needs before it sends anything but an unpaid GET
to a host off your own machine (`--operator-permission`).

## Matrix
The public list of projects tested with the suite, each listed only with its consent.

## Badge
The "tested with x402-conformance" README badge a listed project may show; it means tested with, not certified.

## MCP
The Model Context Protocol. The suite ships an MCP server so an agent can run the checks.
