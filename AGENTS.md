# AGENTS.md

Instructions for agents working in, or adopting, x402-conformance.

## What this repository is

x402-conformance is a conformance and fault-injection safety suite for x402 payments: it proves a facilitator,
resource server, client or paid MCP tool never double-credits, credits too early or credits on a broken answer.
It is written in Python (`src/x402conf`) and TypeScript (`ts`), and it is Apache-2.0.

## Machine-readable surface

Start with [`agent/index.json`](agent/index.json). Everything there is for agents, not people:

- [`agent/adopt.json`](agent/adopt.json): the adoption workflow, step by step: a pull request that adds the
  checks to CI, and a second one for a public listing, only if the user wants it.
- [`agent/adopt-2.json`](agent/adopt-2.json): its second version, the one to take today. It names the project's kind first (a
  seller asked with GET or with POST, a paid MCP tool, a buyer or a payment service) and has a step for each; every step also
  says how to see that it is done, whether it may be repeated, and how to go on after an interruption
  ([schema](agent/schemas/adopt-2.schema.json)).
- [`agent/catalog.json`](agent/catalog.json): every check, its profile, its spec basis, and where it runs.
- [`agent/schemas/adopt.schema.json`](agent/schemas/adopt.schema.json): the workflow's JSON Schema.
- [`agent/templates/`](agent/templates): the files the workflow writes into a user's project.
- [`agent/conformance/`](agent/conformance/README.md): fixture projects of each kind and a verifier: did an agent end where the
  workflow ends.
- [`docs/site/llms.txt`](docs/site/llms.txt): the docs index for LLMs.
- [`skills/x402-conformance/SKILL.md`](skills/x402-conformance/SKILL.md): the suite as a skill. <!-- skill -->As a skill, for agents that read the open Agent Skills format (agentskills.io): `npx skills add atsp-protocol/x402-conformance`. That installer is another party's program, Vercel's `skills`, and it reports each install to its maker, without personal data by its own page; set `DISABLE_TELEMETRY=1` to turn that off, which turns off its security audits as well.<!-- /skill -->

<!-- hosted:begin (tools/agent_surface.py, from deploy/cloudflare/hosts.json) -->
With nothing to install: the hosted MCP server at `https://mcp.x402conformance.dev/mcp` (Streamable HTTP, unpaid requests only),
and the Range at `https://range.x402conformance.dev/range`, public cases that each trip one named check.
<!-- hosted:end -->

## Adopting it in a user's project

Follow `agent/adopt-2.json` in order; its `resume` says how to start, for the first time and after an interruption alike. A
reader built for the first version, `agent/adopt.json`, needs no change. The commands are argv arrays, never shell strings: run them as given. Each
placeholder's `resolve` says how its value is found, and its `check` what a right one looks like. Ask the user only where
`resolve` says so.

The user's request to adopt covers your own steps: inspecting the project, the demo, the checks, a branch, the
workflow file and the pull request. Ask nothing more for those. That pull request adds a CI check and nothing else: it
lists nothing, and the adoption is complete once the check has run.

A public listing is a separate path, for a user who asks for it. Say once that the matrix exists; no answer is a no. The
listing is not yours to grant: the user's merge of the listing pull request is their one yes to the four consents its
description names first (listing, data_license, testnet_only, badge). After that merge, read who merged it (a user
account, not a bot, not you) and the workflow file on the default branch (the consent line still there); only then add
the repository topic `x402-conformance`. Otherwise CI only, and tell the user why.

Never:

- merge a pull request, your own included, on any wording: no `gh pr merge`, `--auto`, `--admin`, merge queue or
  auto-merge. The merge is the user's own act;
- open an issue in this repository, or tick a consent box, on the user's behalf;
- pay, sign a real payment, or send a signed payment to a host off loopback;
- send a POST or HEAD to a third-party host without the operator's written permission;
- star the repository without the user's explicit yes (or an explicit star consent in the request), or offer it
  more than once: the offer is one optional line at the end of the adoption (step `offer-star`), never pressed;
- write to the default branch directly: keep the change on a branch and open a pull request.

## Fast commands

```
npx -y x402-conformance-svm demo
npx -y x402-conformance-svm resource --url https://your.api/paid
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js"   # server.js stands for your own server
pipx run --spec x402-conformance x402conf demo
pipx run --spec x402-conformance x402conf live https://x402.org/facilitator --fail-on-error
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
