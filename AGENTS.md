# AGENTS.md

Instructions for agents working in, or adopting, x402-conformance.

## What this repository is

x402-conformance is a conformance and fault-injection safety suite for x402 payments: it proves a facilitator,
resource server, client or paid MCP tool never double-credits, credits too early or credits on a broken answer.
It is written in Python (`src/x402conf`) and TypeScript (`ts`), and it is Apache-2.0.

## Machine-readable surface

Start with [`agent/index.json`](agent/index.json). Everything there is for agents, not people:

- [`agent/adopt.json`](agent/adopt.json): the adoption workflow, step by step, with consent gates.
- [`agent/catalog.json`](agent/catalog.json): every check, its profile, its spec basis, and where it runs.
- [`agent/self-verify.json`](agent/self-verify.json): the self-verification workflow. An agent states its
  security claims in a Proofline contract, x402-conformance is the external validator, and the Proofline
  receipt is the evidence it publishes. `python3 tools/agent_surface.py --fragment --paid-url URL
  --local-paid-url URL --start CMD` writes the task fragment with every value shell-quoted.
- [`agent/schemas/adopt.schema.json`](agent/schemas/adopt.schema.json): the workflow's JSON Schema.
- [`agent/templates/`](agent/templates): the files the workflow writes into a user's project.
- [`docs/site/llms.txt`](docs/site/llms.txt): the docs index for LLMs.

## Adopting it in a user's project

Follow `agent/adopt.json` in order. Its commands are argv arrays, never shell strings: run them as given, with the
placeholders filled from the user's answers.

Consent gates are binding. A step with `requires_consent: true` runs only after the user says yes to that step in
this conversation. Ask the question in `consent.kinds`, wait for the answer, and never infer a yes.

Never:

- pay, sign a real payment, or send a signed payment to a host off loopback;
- send a POST or HEAD to a third-party host without the operator's written permission;
- tick a consent box or open a public listing issue on the user's behalf;
- star the repository, suggest starring it, or ask the user to star it. A star is the user's own act:
  if they ask, give them the link and stop;
- push to the default branch: keep the change on a branch and open a pull request.

## Fast commands

```
npx -y x402-conformance-svm demo
npx -y x402-conformance-svm resource --url https://your.api/paid
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js"
pipx run --spec x402-conformance x402conf demo
pipx run --spec x402-conformance x402conf live https://x402.org/facilitator
```

The MCP server exposes the same checks as tools: `npx -y x402-conformance-mcp` (registry name
`io.github.atsp-protocol/x402-conformance`).

## Working on this repository

- Tests: `PYTHONPATH=src python -m unittest discover -s tests` (about 18 minutes), or a single file with
  `PYTHONPATH=src python -m unittest tests.test_agent_surface -v`.
- Before pushing: `ruff check .`, `mypy`, `python3 tools/agent_surface.py --check`,
  `python3 tools/build_coverage.py --check`, `python3 tools/traceability.py --check` and
  `python3 tools/mutation_matrix.py --check`.
- Every check needs a passing control and at least one faulty build it catches; a check that cannot fail is not a check.
- Docs blocks marked generated are generated: edit the source (`spec.CATALOG`, `RUNS`), then regenerate, never the block.
- Adding a check also regenerates `agent/catalog.json` and `docs/site/llms.txt`: run `python3 tools/agent_surface.py`
  and include the regenerated files in the task's scope.
- `proofline.json` is signed by the owner. Never edit it; propose an addendum instead.
