# Release map

One row per release: what it added, which contract tasks it closed and where it was published. The narrative for each
release is in [docs/RELEASES.md](docs/RELEASES.md), every change in [CHANGELOG.md](CHANGELOG.md), and what the suite
covers today, check by check, in [docs/COVERAGE.md](docs/COVERAGE.md). Each GitHub release carries a signed
`RELEASE-SUMS` manifest with the SHA-256 of every artefact.

## Releases

| release | date | checks added | other functionality added | contract tasks | published to |
|---|---|---|---|---|---|
| [2.2.0](docs/RELEASES.md#220) | 2026-12-27 | R36, R37, R40 to R55, R11h, R11i, F24, F43 to F49, C13 to C19, C21 to C27, U4, B4, X3 to X6 (R15 is deprecated) | checks that failed sound software are mended (C11, F14a, F16, R14, R15, R18, R20b for a buyer's client, R31, X1); wrong advice of our own corrected (F20; R14 and R18: "duplicate" is not "paid"; R3, R9, R12, R20d, R27 and X2: a lost answer of `/settle` frees no payment); C2, C6, F2, F15, F20, F21, R1, R10, R12, R13 and R35 are stricter; P10 and P4 warn of two more things; a shared case holds the suite's own words alone; `x402conf facilitator`; `probe --method POST`; a payment record and a buyer's program to copy; the examples guard an open payment; `docs/LESSONS.md`; `v2` moves to 2.2.0, `v1` stays on 1.8.0 | XC-459 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v2` |
| [2.1.0](docs/RELEASES.md#210) | 2026-12-24 | C12, P17, R20d, R33, R35 (R28 is deprecated) | seven false alarms of ours mended; three faults that 2.0.0 let pass now fail (S1, P4, and JSON that is none); a run that reached no address ends with exit code 2; C4 grades a client; honest counts for a check that had nothing to look at; `x402conf watch`, `ci-file` and `evidence`; the stamp and the seller's payment monitor as package exports; `v2` moves to 2.1.0, `v1` stays on 1.8.0 | XC-440 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v2` |
| [2.0.0](docs/RELEASES.md#200) | 2026-12-22 | | nine checks (P11 to P15, F3a, C10, C11, R32), of which C10 and P15 fail as errors; a major release: unsupported checks no longer fail a run by default (exit 0, result `incomplete`; `--fail-on-unsupported` keeps exit 3); a new major tag `v2` while `v1` stays on 1.8.0; one flag convention for every subcommand; the Action runs a prebuilt probe; the hosted Range and MCP surface with their discovery files; the paid Full External Assessment on testnets; F16 grades only network-class refusals |
| [1.8.0](docs/RELEASES.md#180) | 2026-12-19 | | ten checks (F20 to F23, R11g, R27 to R31); listing without a form from the project's own CI; the matrix page; Get listed in three steps; the agent adoption surface; the url-mode IPv4 fix |
| [1.7.2](docs/RELEASES.md#172) | 2026-12-16 | | no new check: no answer of a server under test can end or hold a run any more (amounts read as digits, a nesting cap, a server's patterns matched in a child process with a time limit, a step limit for its schemas; a limit never buys a pass); url mode through the row form; a run signed through `@v1` before `v1` moves stays accepted for 30 days (the keeping tag) | XC-240 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v1` |
| [1.7.1](docs/RELEASES.md#171) | 2026-12-15 | | four new checks (C6, C7, C8, R25); url mode and the listing loop (automatic listing at `@v1` or a release tag, the 30-day pin window, neutral labels, the owner's manual add); P4 passes an amount of zero written as `"0"` with a warning (#198); `tools/merchant_rows.py`, the passive merchant-row check (#177); `interdeps --docs` compares every `docs/VV.md` row with the signed contract (#180); maintainer runs of a facilitator and of a client SDK or wallet; C2 on V1 routes and for a client with no per-payment maximum; R16a's GET-versus-HEAD discovery warning; the missing-HSTS warning on P1; the suite pin at v1.7.0 | XC-208 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v1` |
| [1.7.0](docs/RELEASES.md#170) | 2026-12-12 | P9, P10, F14a, F15, F16, C4, C5, R20c, R21, W1, W2, W3, D1, G1, U1, U2, U3, B1, B2, B3, X1, X2 | the MCP transport and `x402conf-svm mcp`; the `upto` and `batch-settlement` schemes; paid probes that sign real test payments with a per-run throwaway key, and the operator's written permission for every paid or non-GET request off loopback; paced live targets and no redirect followed; the opt-in two-tier matrix, the Action's evidence mode and the row form; the badge and CC BY 4.0 results; stable check ids, spec anchors and traceability; the cross-SDK parity oracle; the offline CI template; the sharded vv job | XC-164 done, closing XC-33 to XC-38, XC-47, XC-53, XC-55, XC-56, XC-58, XC-75, XC-82, XC-83, XC-85 to XC-90, XC-93 to XC-96, XC-98, XC-110, XC-123 to XC-125, XC-128 to XC-131, XC-135 to XC-137, XC-140 to XC-143, XC-150, XC-151, XC-155 to XC-159 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v1` |
| [1.6.0](docs/RELEASES.md#160) | 2026-10-24 | R17, R18, R19, F13, F14 | framework quickstarts for six stacks (`tools/quickstart.sh`); docs examples run by CI (`tools/doc_examples.py`); the implementation matrix (`evidence/impl-matrix/`) and the generated compatibility matrix (`tools/compat_matrix.py`); the published mutation matrix and the false-positive register; every Dependabot alert cleared | XC-48 done, closing XC-18, XC-19, XC-26 to XC-29 and XC-49, XC-50 (signed with this release); XC-22 and XC-24 shipped in 1.5.0 | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v1` |
| [1.5.0](docs/RELEASES.md#150) | 2026-10-23 | S5, F12, R12, R13, R15, R16, R16a, R22, R23, R24, C1, C2, C3 | the interdependency map and the docs-versus-code gate (`tools/interdeps.py`); the n-replica Lean models; the R20 corpus case; this release map, docs/RELEASES.md and docs/COVERAGE.md | XC-39 to XC-46 signed and done; XC-23, XC-30 done; XC-31 amended; XC-48 (1.6.0) added | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release, Marketplace `v1` |
| [1.4.0](docs/RELEASES.md#140) | 2026-10-23 | F11, P6, P7, R11 (R11a to R11f), R14, R20 (R20a, R20b); F5 extended | fail-closed oracle; credibility gate; evidence v2 and one report format; `demo` one-liners; `pr-comment` and `badge`; the corpus and `--share`; `docs/USING.md`; test helpers and matchers; MCP server package; Docker image and GitLab template; pytest plugin; Hono example | v1.5 addendum XC-22 to XC-37 signed; XC-09 to XC-16, XC-17, XC-20, XC-21, XC-25 done | PyPI, npm (svm and mcp), GHCR, MCP Registry, GitHub release |
| [1.3.1](docs/RELEASES.md#131) | 2026-10-21 | F10 | the verifier records the requirements hash per transaction | XC-08 | PyPI (superseded), npm (deprecated), GitHub release |
| [1.3.0](docs/RELEASES.md#130) | 2026-10-21 | R10, P1 to P5; S0 made real, S1 version-aware, S4 split into error and warning | Base Sepolia; `x402conf resource`; facilitator credentials from the environment; `--version`, `--fail-on-error`; Action fails closed on a pinned Node | | PyPI (superseded), npm (deprecated), GitHub release |
| [1.2.1](docs/RELEASES.md#121) | 2026-10-20 | | first release on PyPI and npm; public README | | PyPI, npm, GitHub release |
| [1.2.0](docs/RELEASES.md#120) | 2026-10-20 | | `x402conf report` (SARIF, JUnit); `docs/FIXES.md` for every check | | GitHub release |
| [1.1.0](docs/RELEASES.md#110) | 2026-10-20 | | devnet evidence for F1 to F6 (M1); RPC retries | XC-M1 run | GitHub release |
| [1.0.1](docs/RELEASES.md#101) | 2026-10-20 | | docs only: Marketplace badge, adoption page, roadmap | | GitHub release |
| [1.0.0](docs/RELEASES.md#100) | 2026-10-20 | F7, F8, F9, R0 to R9 | the GitHub Action; the TypeScript runner and facilitator double; `x402conf devnet`; `Pending.lean`; the signed contract | XC-00 to XC-07, XC-M3, XC-M4 | GitHub release |
| [0.1.0](docs/RELEASES.md#010) | 2026-10-20 | S1 to S4, F1 to F6 | the first prototype; six Lean theorems; the first evidence run; the unsigned contract and `tools/vv.py` | | GitHub release |

## Planned

| release | contract task | carries |
|---|---|---|
| later | XC-32 | dropping the experimental label (the release gate in [docs/ROADMAP.md](docs/ROADMAP.md)) |

## Checks by release

| check | what it catches | since |
|---|---|---|
| S1 to S4 | a malformed `GET /supported` (shape, CAIP-2 IDs, Solana names, fee payers) | 0.1.0 (S0 and warnings since 1.3.0) |
| S5 | a kind `/supported` advertises that `/verify` cannot answer | 1.5.0 |
| P1 to P5 | a malformed 402 answer on any paid URL | 1.3.0 |
| P6, P7 | an oversized `PAYMENT-REQUIRED` header; a missing `extra.paymentFlow` | 1.4.0 |
| F1 to F6 | a facilitator that credits a malformed, under-, double-, replayed, early or broken payment | 0.1.0 (devnet since 1.1.0) |
| F7 to F9 | pending payments never finalised, failures stuck pending, broken transports credited | 1.0.0 |
| F10 | cross-request payment replay at the facilitator | 1.3.1 |
| F11 | `/verify` committing payment state | 1.4.0 |
| F12 | `/verify` accepting an unsupported network or a non-contract asset | 1.5.0 |
| F13, F14 | a payment in a different asset, or authorized for another network, accepted at the quoted amount and recipient | 1.6.0 |
| F14a | an EIP-3009 signature over a domain without `chainId` replayed onto another network | 1.7.0 |
| F15, F16 | an HTTP 5xx on a malformed `/verify` body; another testnet of the family or a family wildcard accepted | 1.7.0 |
| R0 to R9 | a resource server serving on a bad `/settle` answer, a timeout, `settlement_pending`, a failure or a duplicate | 1.0.0 |
| P9, P10 | discovery metadata that breaks its own schema; a `/.well-known/x402` manifest that disagrees with the live 402 | 1.7.0 |
| R10 | a missing `PAYMENT-RESPONSE` | 1.3.0 |
| R11, R11a to R11f | a payment for one route, price, recipient, method, query or SIWX session unlocking another | 1.4.0 |
| R12, R13 | one payment identifier granting more than once, in parallel or across replicas | 1.5.0 |
| R14 | a crash between `/settle` and the response settling again | 1.4.0 |
| R15, R16, R16a | settling a failed handler; settling a paid `HEAD`; an unpaid `HEAD` not answered 402 | 1.5.0 |
| R17, R18, R19 | a shared cache serving paid content unpaid; serving before a pending settlement is final; an `upfront` or `escrow` route executing before the check | 1.6.0 |
| R20, R20a, R20b | a client retry paying twice | 1.4.0 |
| R22, R23, R24 | a rewritten 2xx status; a charged abort; a 5xx on a malformed payment header | 1.5.0 |
| R20c | a same-id re-signed retry settled again | 1.7.0 |
| R21 | a payment a third party settled first served anyway (settlement preemption) | 1.7.0 |
| C1, C2, C3 | a client treating 402 as success, overpaying or paying outside its policy, falling back to V1 | 1.5.0 |
| C4, C5 | a resumed settled job signed again; a payment-required answer delivered as content | 1.7.0 |
| W1, W2, W3 | a sign-in-with-x message accepted for another site, twice, or outside its time window | 1.7.0 |
| D1, G1 | discovery endpoints off the V2 shapes; an A2A agent asking for other terms than its HTTP route | 1.7.0 |
| U1 to U3, B1 to B3 | an `upto` settle above the authorised maximum, a misreported settled amount or an `upfront` flow; a `batch-settlement` commitment served twice, a channel claimed more than once or a partly failed run not retried | 1.7.0 |
| X1, X2 | a paid MCP tool's malformed payment-required result; a tool result served without a final, first-time settle | 1.7.0 |
