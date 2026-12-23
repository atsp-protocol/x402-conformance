---
name: x402-conformance
description: Use before paying an unfamiliar x402 endpoint, when a 402 answer looks wrong, when a paid route must never serve content before settlement, or when a check id needs explaining. Validates a paid URL's 402 answer, fault-injects a resource server, and never pays or touches mainnet.
license: Apache-2.0
metadata:
  version: "2.0.0"
---

# x402 Conformance

The x402 payment-safety suite as tools. Use it to check an x402 offer before money
moves, and to prove a resource server never serves content before a final settlement.

## When to use it

- Before paying an unfamiliar x402 endpoint: check that its 402 answer is a valid offer.
- A 402 answer is missing a field, has a malformed `PAYMENT-REQUIRED` header, or a
  network or amount that does not parse.
- You own the paid route and need to prove it never serves on a `/settle` timeout, a
  broken answer, `settlement_pending`, a failed transaction or a duplicate payment.
- A check id (for example `R3` or `P5`) failed and you need the reason and the fix.
- A failing report should become an anonymised case for the public corpus.

## Tools

Over MCP (install with `{ "mcpServers": { "x402-conformance": { "command": "npx", "args": ["-y", "x402-conformance-mcp"] } } }`):

| tool | use it for |
|---|---|
| `x402_check_payment_required` | one unpaid GET to a paid URL; grades its 402 answer (P1-P7) |
| `x402_demo` | see a full run with no setup, or a deliberately failing server |
| `x402_start_facilitator_double` | start the loopback facilitator double before probing |
| `x402_probe_resource_server` | grade your loopback server under fault injection (R0-R10) |
| `x402_stop_facilitator_double` | stop the double |
| `x402_explain_check` | what a check tests and how to fix it |
| `x402_share_case` | prepare an anonymised corpus case and the issue link |
| `x402_adoption_plan` | read the adoption plan for one path; it returns the plan and does nothing else |
| `x402_adopt` | the adoption plan for this repository: it asks the user before any step, and an answer is never consent to a listing, which only the user's own merge of a second pull request grants |

With nothing to install, a client that takes a remote server can use <!-- hosted:mcp -->`https://mcp.x402conformance.dev/mcp`<!-- /hosted:mcp -->
(Streamable HTTP). It serves `x402_check_payment_required`, `x402_explain_check` and `x402_share_case`. The
Range, <!-- hosted:range -->`https://range.x402conformance.dev/range`<!-- /hosted:range -->, holds public cases that each trip one named check.

Without MCP: `npx -y x402-conformance-svm resource --url <url>`, `npx -y x402-conformance-svm demo`,
or `pipx run --spec x402-conformance x402conf --help`.

## Safety rules

- Never pay, sign a real payment, or ask for a key. The probes sign test payments with a
  throwaway key that holds nothing.
- A live service, mainnet included, gets unpaid `GET` requests only. A `POST` or `HEAD`
  off loopback needs the operator's written permission.
- The probe runs only on loopback and only against the facilitator double.
- `x402_share_case` sends nothing: show the case and the link to the user, who decides.

## Machine-readable

- Index: https://atsp-protocol.github.io/x402-conformance/agent/index.json
- Adoption workflow: https://atsp-protocol.github.io/x402-conformance/agent/adopt.json
- Every check: https://atsp-protocol.github.io/x402-conformance/agent/catalog.json
- Docs for LLMs: https://atsp-protocol.github.io/x402-conformance/llms.txt

A pass is evidence about one property, not a certification.
