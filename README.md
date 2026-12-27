<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="https://atsp-protocol.github.io/x402-conformance/readme/title-dark.svg"><img src="https://atsp-protocol.github.io/x402-conformance/readme/title-light.svg" width="560" alt="x402 Conformance"></picture></h1><p align="center"><strong>Find out what your paid API does when a payment goes wrong, before a buyer does.</strong></p>
<div align="center">

[![ci](https://github.com/atsp-protocol/x402-conformance/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/atsp-protocol/x402-conformance/actions/workflows/ci.yml) [![release](https://img.shields.io/github/v/release/atsp-protocol/x402-conformance?cacheSeconds=3600)](https://github.com/atsp-protocol/x402-conformance/releases/latest) [![PyPI](https://img.shields.io/pypi/v/x402-conformance?label=PyPI&cacheSeconds=3600)](https://pypi.org/project/x402-conformance/) [![npm](https://img.shields.io/npm/v/x402-conformance-svm?label=npm&cacheSeconds=3600)](https://www.npmjs.com/package/x402-conformance-svm) [![checks in 24 hours](https://img.shields.io/endpoint?url=https://mcp.x402conformance.dev/stats/badge/checks_run.json)](https://atsp-protocol.github.io/x402-conformance/stats.html) [![MCP sessions in 7 days](https://img.shields.io/endpoint?url=https://mcp.x402conformance.dev/stats/badge/mcp_sessions.json)](https://atsp-protocol.github.io/x402-conformance/stats.html) [![Range hits in 7 days](https://img.shields.io/endpoint?url=https://mcp.x402conformance.dev/stats/badge/range_hits.json)](https://atsp-protocol.github.io/x402-conformance/stats.html) [![projects on the matrix](https://img.shields.io/endpoint?url=https://atsp-protocol.github.io/x402-conformance/badge/matrix-count.json)](https://atsp-protocol.github.io/x402-conformance/matrix/) [![rows on the adoption page](https://img.shields.io/endpoint?url=https://atsp-protocol.github.io/x402-conformance/badge/adoption-count.json)](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ADOPTION.md) [![GitHub Marketplace](https://img.shields.io/badge/Marketplace-x402%20Conformance-blue?logo=github)](https://github.com/marketplace/actions/x402-conformance) [![x402 Conformance MCP on mcprush](https://mcprush.com/badge/x402-conformance-mcp/score.svg)](https://mcprush.com/to/x402-conformance-mcp?ref=badge) [![licence](https://img.shields.io/github/license/atsp-protocol/x402-conformance)](https://github.com/atsp-protocol/x402-conformance/blob/main/LICENSE)

**[Conformance matrix](https://atsp-protocol.github.io/x402-conformance/matrix/)** · **[Get listed](https://atsp-protocol.github.io/x402-conformance/get-listed/)** · **[Who uses it](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ADOPTION.md)**

</div>
<p align="center"><img src="https://atsp-protocol.github.io/x402-conformance/readme/402.svg" width="100%" alt="402. One payment. Two deliveries. The payment failed. The goods went out. Half an answer. A whole delivery. One buyer paid. The cache served everyone. Still pending. Already delivered. The server crashed. The payment was forgotten. Would you notice? The zero shows the first 11 checks: a shop with a bug passes 3, a sound shop all 11."></p>

**Machine-readable:** [index.json](https://atsp-protocol.github.io/x402-conformance/agent/index.json) · [catalog.json](https://atsp-protocol.github.io/x402-conformance/agent/catalog.json) · [adopt-2.json](https://atsp-protocol.github.io/x402-conformance/agent/adopt-2.json) · [fixes](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md) · [result bundle](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/RESULT-BUNDLE.md) · MCP server and GitHub Action below

Open conformance and safety checks for [x402](https://github.com/x402-foundation/x402) facilitators, resource servers,
clients and paid MCP tools, for the properties a seller's money depends on. It never spends real money. Experimental:
checks map to spec text; a pass means "tested with", not "certified", and a pass of an unpaid look (`live`, `resource`) says nothing of whether payments are judged and settled rightly: that is `x402conf facilitator` for your payment service, `probe` for your shop. [The full guide](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md) has every detail.

## 60-second quickstart

```
npx -y x402-conformance-svm demo                       # R0-R10 against a bundled mock, no setup
pipx run --spec x402-conformance x402conf demo         # S0-S4, P1-P7, P11, P12 on a mock, then the offline self-test
npx -y x402-conformance-svm probe --resource http://127.0.0.1:<PORT>/<PAID_ROUTE> --start "<COMMAND>" --all --out result.json   # you sell: fault injection, every check that fits; it ends your server on purpose and starts it again; e.g. --start "node server.js"; server.js stands for your own server
npx -y x402-conformance-svm probe --resource http://127.0.0.1:<PORT>/<PAID_ROUTE> --method POST --body <BODY_FILE> --start "<COMMAND>" --all --out result.json   # your paid route takes POST
npx -y x402-conformance-svm mcp --url http://127.0.0.1:<PORT>/<MCP_PATH> --tool <TOOL> --arguments '<ARGUMENTS>' --paid --start "<COMMAND>" --out result.json   # your own paid MCP tool
npx -y x402-conformance-svm client --start "<COMMAND>" --out result.json   # your program that pays
pipx run --spec x402-conformance x402conf live https://<YOUR_FACILITATOR> --fail-on-error   # your payment service: one GET of /supported (`x402conf-svm live` asks a paid route instead)
npx -y x402-conformance-svm resource --url https://<ADDRESS> --out result.json   # an address alone: one unpaid request
```

The demo prints a table and writes no file. `--json` prints its report instead; for a file, `x402conf-svm demo` takes `--out FILE` and `x402conf demo` takes `--dir DIR`. One paid route alone? Add `--one-route`, or the report reads `complete: false`. In CI: `uses: atsp-protocol/x402-conformance@v2` with `resource-url`, `start` and `all: "true"` ([the Action](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#github-action)).
Exit codes: `0` nothing failed; `1` a check failed (`x402conf live`, `resource` and `report`: only with `--fail-on-error`); `2` usage or run
error, or nothing was graded; `3` nothing failed, but a check that applies to your project is unsupported (only with `--fail-on-unsupported`; by default the run reads incomplete, exits 0 and a warning names it; a check that is `not_applicable` moves no code; [all of them](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#cli)).
A run in which no check ended as pass or fail ends with `2` and says NOTHING WAS GRADED, with the reason; its report is written all the same, with `verdict: not_graded`. Which code wins: a failure first, with `1`; then `3`, where `--fail-on-unsupported` was given and a check is unsupported; then this `2`. A warning fails no run, unless `--fail-on-warning` is given (then `1`): each one stands in a line of its own on stderr before the closing line (`WARNING P4: ...`), the report names them in `warnings` at its top, and while one stands the closing line counts it and offers no badge.

## Install

| how | command |
|---|---|
| GitHub Action | `uses: atsp-protocol/x402-conformance@v2` |
| Python CLI | `pip install x402-conformance` (command `x402conf`); without pipx, `uvx --from x402-conformance x402conf` runs it in the place of `pipx run --spec x402-conformance x402conf` |
| TypeScript CLI and server probe | `npx -y x402-conformance-svm --help` |
| MCP server | `npx -y x402-conformance-mcp` |
| Hosted, nothing to install | MCP server <!-- hosted:mcp -->`https://mcp.x402conformance.dev/mcp`<!-- /hosted:mcp -->; the Range, cases that each trip one check: <!-- hosted:range -->`https://range.x402conformance.dev/range`<!-- /hosted:range -->; [how it behaves under load](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/LOAD.md) |

<!-- docs-aligned:pins -->
Pin `x402-conformance==2.2.0`, `x402-conformance-svm@2.2.0` or the Action at `@v2.2.0` if you want a fixed version; `@v2` follows the latest 2.x release.
<!-- /docs-aligned:pins -->

## For agents
<p align="center"><img src="https://atsp-protocol.github.io/x402-conformance/readme/flow.svg" width="100%" alt="Your agent sets it up, you decide: you say one line, the agent looks, tests and opens a pull request, you merge, CI runs, the agent reports."><br><sub>Custom runs and advisory <a href="https://atsp-protocol.github.io/x402-conformance/legal/support/">by arrangement</a>.</sub></p>

**The adoption workflow is machine-readable: [`agent/adopt.json`](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/adopt.json).** Give your agent this line:

> Follow https://atsp-protocol.github.io/x402-conformance/agent/adopt.json to add x402-conformance to this project.

It runs the checks, then opens one pull request that adds them to your CI and lists nothing. You merge; the agent never does. Commands are
argv arrays, and consents and stop rules are in the file ([schema](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/schemas/adopt.schema.json)). A public listing is a second pull request, only if you ask.
[`agent/index.json`](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/index.json) names the rest, such as the check catalogue; see also [AGENTS.md](https://github.com/atsp-protocol/x402-conformance/blob/main/AGENTS.md) and [llms.txt](https://atsp-protocol.github.io/x402-conformance/llms.txt). Test suites, MCP clients, the Vercel AI SDK, LangChain, Docker and GitLab CI: [docs/USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md). <!-- skill -->As a skill, for agents that read the open Agent Skills format (agentskills.io): `npx skills add atsp-protocol/x402-conformance`. That installer is another party's program, Vercel's `skills`, and it reports each install to its maker, without personal data by its own page; set `DISABLE_TELEMETRY=1` to turn that off, which turns off its security audits as well.<!-- /skill -->

## What it checks
<p align="center"><img src="https://atsp-protocol.github.io/x402-conformance/readme/receipt.svg" width="100%" alt="Paid for the small one. Got the big one. The answer got lost. The buyer paid again. One order. Three payments. The payment was forged. The answer was yes. The agent had a limit. It paid more. Error 502. Delivered anyway. Would you notice? The receipt of a test shop: 3 of 11 checks passed with the bug, and 11 of 11 without it."><br><sub>Two recorded runs of version 2.2.0 on one receipt: our test shop with the bug, and without it.</sub></p>

| family | what it checks | checks |
|---|---|---|
| S | Facilitator, `GET /supported`; S5 compares it with `/verify` | S0, S1, S2, S3, S4, S5 |
| P | Any paid URL's 402 answer, one unpaid request; P10 also reads its `/.well-known/x402`, P17 your own list of what you advertise | P1, P2, P3, P4, P5, P6, P7, P9, P10, P11, P12, P13, P14, P15, P17 |
| F | Facilitator safety, against doubles; F1 to F6 also on devnet | F1, F2, F3, F3a, F4, F5, F6, F7, F8, F9, F10, F11, F12, F13, F14, F14a, F15, F16, F20, F21, F22, F23, F24, F43, F44, F45, F46, F47, F48, F49 |
| D | A facilitator's discovery API (Bazaar) | D1 |
| R | Resource server behind the facilitator double | R0, R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R11a, R11b, R11c, R11d, R11e, R11f, R11g, R11h, R11i, R12, R13, R14, R15, R16, R16a, R17, R18, R19, R20, R20a, R20b, R20c, R20d, R21, R22, R23, R24, R25, R27, R28, R29, R30, R31, R32, R33, R35, R36, R37, R40, R41, R42, R43, R44, R45, R46, R47, R48, R49, R50, R51, R52, R53, R54, R55 |
| G | An A2A agent's paid skill | G1 |
| C | Client, through a recording proxy; C4 and C14 end a client that runs as a program, and start it again | C1, C2, C3, C4, C5, C6, C7, C8, C10, C11, C12, C13, C14, C15, C16, C17, C18, C19, C21, C22, C23, C24, C25, C26, C27 |
| W | Sign-in-with-x on a paid route | W1, W2, W3 |
| U | The upto scheme | U1, U2, U3, U4 |
| B | The batch-settlement scheme | B1, B2, B3, B4 |
| X | Paid MCP tools over Streamable HTTP; X5 is for a program that buys one | X1, X2, X3, X4, X5, X6 |

A program that buys: [examples/buyer](https://github.com/atsp-protocol/x402-conformance/tree/main/examples/buyer) has a whole one to copy, in JavaScript and in Python.

<!-- docs-aligned:counts -->
The catalogue has 161 checks in 11 families: 54 normative, 67 security profile and 40 resilience ([docs/COVERAGE.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/COVERAGE.md)); 3 cells of the coverage are open ([the list](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/COVERAGE.md#open-cells)). The contract, `proofline.json`, has 523 tasks and 3057 acceptance criteria; 438 tasks are claimed done, and CI holds each of them to every criterion ([docs/VV.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/VV.md)).
<!-- /docs-aligned:counts -->

Every check, its spec text and its fix: [docs/COVERAGE.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/COVERAGE.md) and
[docs/FIXES.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md). What each one catches: [the guide](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#what-it-catches). <!-- corpus count, by tools/corpus_build.py -->The corpus holds 163 recorded failures, each run again by CI: 163 from faulty builds of my own, 0 from other people's stacks.<!-- /corpus count -->

## Get listed

<!-- matrix:start -->

Categories: Facilitators (2), Service providers (8), SDKs and libraries (0), Clients and wallets (0), MCP tools (0). 2 of them wait for their first run and are not in the table below. The category tabs on the Pages matrix and rows.json use the CATEGORIES table in tools/matrix_rows.py.

Projects listed with their consent. A listing means the checks its run exercised passed; checks are mappings to spec text, and a listing is not a certification of x402 conformance. A row shows the latest version whose run passed every check it ran. Generated by `python3 tools/matrix_rows.py --write`; the full table is on the [Pages matrix](https://atsp-protocol.github.io/x402-conformance/matrix/) and in [docs/MATRIX.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MATRIX.md).

| project | type | tier | version | checks passed/run | suite tag | date | badge |
|---|---|---|---|---|---|---|---|
| [a2a-live-node](https://github.com/khoap1220-hue/a2a-live-node) | merchant-paid-api | Maintainer-verified (live) | 1.8.0 | 10/10 | v1.7.2 | 2026-12-16 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/a2a-live-node.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#a2a-live-node) |
| [Agent Tip Jar](https://github.com/matt8poi/agent-tip-jar) | merchant-paid-api | Live unpaid (project CI) | 1.7.0 (as the project gives it) | 10/10 | v1.7.2 | 2026-12-17 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/agent-tip-jar.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#agent-tip-jar) |
| [inamprotocol](https://github.com/inamprotocol/inam-protocol) | merchant-paid-api | Maintainer-verified (live unpaid) | 0.47.0 (as the project gives it) | 9/9 | v2.0.0 | 2026-12-22 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/inamprotocol.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#inamprotocol) |
| [Paydlux](https://github.com/Mesher589/paydlux) | merchant-paid-api | Live unpaid (project CI) | 928d34982e3b59f420610cbf6beef6f2bf393e86 (as the project gives it) | 7/7 (P5 not applicable: no 'exact' offer on an EVM or Solana network, so there was nothing to grade) | v1.7.2 | 2026-12-17 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/paydlux.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#paydlux) |
| [sipiteno](https://github.com/Sipi-bot/sipiteno-x402) | merchant-paid-api | Live unpaid (project CI) | 1.0.0 (as the project gives it) | 10/10 | v1.7.2 | 2026-12-16 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sipiteno.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sipiteno) |
| [sitesy](https://github.com/asheeran/sitesy-website-intelligence) | merchant-paid-api | Maintainer-verified (live unpaid) | 1.0.1 (as the project gives it) | 9/9 | v1.7.2 | 2026-12-17 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sitesy.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sitesy) |
| [Sui Facilitator (UIG Studios)](https://github.com/DrVelvetFog/sui-x402-facilitator) | facilitator-hosted | Maintainer-verified (facilitator) | 0.1.0+f382028 | 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade) | v2.1.0 | 2026-12-23 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sui-facilitator-uig-studios.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sui-facilitator-uig-studios) |
| [With Silex](https://github.com/WithSilex/x402-mcp) | merchant-paid-api | Live unpaid (project CI) | 1.8.24 (as the project gives it) | 8/8 (P5 not applicable: no 'exact' offer on an EVM or Solana network, so there was nothing to grade) | v1.7.2 | 2026-12-17 | [![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/with-silex.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#with-silex) |

<!-- matrix:end -->

## Security research and confidential assessments

Findings across the x402 SDKs and facilitators go to their maintainers privately first, through coordinated disclosure, and become public checks once fixed. With your written permission, I run the relevant private checks against your server, client or facilitator, and take on custom private runs and advisory work. The basic run stays free. [How to ask](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#security-research-and-confidential-assessments).

## Safety

The suite holds no keys of yours and never pays with real money; the one command that pays, `x402conf devnet`, uses test funds on Solana's public
test network. Off loopback it sends a paid check only with the operator's written permission (`--operator-permission`). A facilitator maintainer run sends one GET /supported and at most six unpaid /verify and /settle fault bodies, with no signature and no payment, only to a devnet or testnet endpoint whose operator gave written permission; it never follows a redirect. A client run installs the project's published client release in a container with no network at run time; the client signs only with a throwaway key made in the container, pays only the suite's loopback double, and nothing leaves the container. [The full safety section](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#safety).

## More

[Results](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#results) · [What we got wrong](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/LESSONS.md) · [Roadmap](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ROADMAP.md) · [How this repo is verified](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#how-this-repo-is-verified) · [Add the badge](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#add-the-badge) · [Who uses it](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#who-uses-it) · [Who should use this](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GUIDE.md#who-should-use-this) · [Security](https://github.com/atsp-protocol/x402-conformance/blob/main/SECURITY.md) · [Contributing](https://github.com/atsp-protocol/x402-conformance/blob/main/CONTRIBUTING.md) · [Governance](https://github.com/atsp-protocol/x402-conformance/blob/main/GOVERNANCE.md) · [Changelog](https://github.com/atsp-protocol/x402-conformance/blob/main/CHANGELOG.md) · [Glossary](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GLOSSARY.md)

Apache-2.0. See [LICENSE](https://github.com/atsp-protocol/x402-conformance/blob/main/LICENSE) and [NOTICE](https://github.com/atsp-protocol/x402-conformance/blob/main/NOTICE).
