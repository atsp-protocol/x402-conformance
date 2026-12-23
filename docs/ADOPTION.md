# Adoption

Projects that run x402 Conformance in CI, facilitators with published results, and projects I ran the suite for by
arrangement. I add an entry to the first two tables only once the project has said so publicly, with a link to its CI
run or results, and to the third only with the project's written yes.

## Repositories running the suite in CI

| project | link to CI run | since |
|---|---|---|
| [INAM Protocol](https://github.com/inamprotocol/inam-protocol) | [x402 conformance workflow](https://github.com/inamprotocol/inam-protocol/actions/workflows/x402-conformance.yml), [run 49361997366](https://github.com/inamprotocol/inam-protocol/actions/runs/49361997366) | 2026-12-14 |
| [php-x402](https://github.com/SanderMuller/php-x402) | [x402 conformance workflow](https://github.com/SanderMuller/php-x402/actions/workflows/conformance.yml), [run 49793017953](https://github.com/SanderMuller/php-x402/actions/runs/49793017953) | 16 December 2026 |

- repo: [inamprotocol/inam-protocol](https://github.com/inamprotocol/inam-protocol), runs `x402conf resource` against its own paid route after every API deploy and once a week
- repo: [SanderMuller/php-x402](https://github.com/SanderMuller/php-x402), runs `x402conf-svm probe` against its own test server (`tests/Conformance/server.php`) on loopback, on every push and pull request that changes its sources or its conformance tests

If you run it, open an issue and I'll add you.

## Facilitators with published results

| facilitator | results | date |
|---|---|---|

None yet. The live `GET /supported` checks of 2026-10-20 (x402-conformance 1.3.0, [../evidence/2026-10-20-v1.3.0](../evidence/2026-10-20-v1.3.0)) are my own read-only runs,
not operator-published results.

## Runs by arrangement

Projects I ran the suite for, by arrangement, that agreed in writing to be listed publicly. An entry gives the project,
the release or commit tested and the date of the run, and nothing else: no results. Where what was run was not the
suite, the row names what was run. The report of a run stays private to the project.
For some projects the suite checks did not apply yet; those runs used my own cases, and the report says so.

| project | release tested | date of the run |
|---|---|---|
| @degenscan/intel | intel.degenscan.io (/v1/pulse, six more priced routes, /.well-known/x402) | 10 December 2026 |
| a2a-live-node | 1.8.0 (its Base Sepolia mirror) | 15 Dec 2026 |
| TBS Digital | x402.tbs-digital.com, production (no release named) | 14 Dec 2026 |
| Sui Facilitator (UIG Studios) | sui-facilitator.onrender.com (/supported, /verify, /settle) and github.com/DrVelvetFog/sui-x402-facilitator | 10 December 2026 |
| x402-bch-axios | x402-bch-axios | 10 December 2026 |
| inovtrust.com | 2 routes on inovtrust.com | 15 December 2026 |
| AlgoVoi Agent Trust Bench | agent-trust-bench.algovoi.co.uk (/.well-known/x402.json, /discovery/resources, /cheap, /honest) | 10 December 2026 |
| nanoempire-sdk | nanoempire-sdk 1.1.4 | 12 December 2026 |
| sitesy.ca | api.sitesy.ca, 12 routes | 15 December 2026 |
| inamprotocol | api.inamprotocol.org (/v1/x402/check, /.well-known/x402, /openapi.json) and npm inamprotocol 0.25.0 | 10 December 2026 |
| ombu | quebracho/x402 0.7.1 (commit aa6239b5), and the staging listings aitext and sellercheck | 10 and 15 December 2026 |
| nsgoods-mcp | sanctions.nsgoods.org/screen-multi and nsgoods-mcp 1.1.1 and 1.1.2 | 10 and 11 December 2026 |
| stocktrends.com | 15 REST routes on api.stocktrends.com and 12 tools on its remote MCP server | 15 December 2026 |
| weverlabs.com | GET https://weverlabs.com/api/mcp-diligence-rail and the wever_mcp-diligence-rail tool on https://weverlabs.com/mcp | 15 December 2026 |
| criptonlabs.com (XRPL & Solana data APIs) | 4 Solana routes and 2 Solana MCP tools on api.criptonlabs.com | 15 December 2026 |
| genesis-release-guardian | genesis-release-guardian 1.0.1 | 10 December 2026 |
| universal-trust-adapter | universal-trust-adapter, its x402 seller kit (x402-kit: the FastAPI server and the Express server) | 12 December 2026 |
| settlewatch.com | 1 route on settlewatch.com | 15 December 2026 |
| spendpreflight-js | spendpreflight-js | 9 December 2026 |
| CRYPTYX | @cryptyx/agentkit-tools 0.1.1 with @cryptyx/x402-client 0.1.1 (10 December); @cryptyx/x402-client 0.4.0 (15 December) | 10 and 15 December 2026 |
| Stock Value Lens ([stockvaluelens.com](https://stockvaluelens.com/)) | GET https://stockvaluelens.com/api/v1/companies/AAPL/financials | 14 December 2026 |
| paydlux.com | GET https://check.paydlux.com | 14 December 2026 |
| calligraphyeda.com | 1 route on calligraphyeda.com | 15 December 2026 |
| fresh402.com | api.fresh402.com (the four paid Web routes) | 13 December 2026 |
| [XFeedAPI](https://xfeedapi.com/docs/x402) | GET https://api.xfeedapi.com/twitter/user/info, and the xfeedapi-js, xfeedapi-python and xfeedapi-go SDKs | 17 December 2026 |
| signals.gitdealflow.com | POST https://signals.gitdealflow.com/api/agent/deep-signal/x402 | 17 December 2026 |
| mayim AgentGigs (mAG) — x402 demo endpoint | POST https://kari.mayim-mayim.com/api/bazaar/omikuji | 14 December 2026 (UTC) |
| relayshield.net | POST https://api.relayshield.net/v1/payg/counterparty-screen | 13 December 2026 |
| alaserver.com.br | 1 route on api.alaserver.com.br | 15 December 2026 |
| Hermes Micro-Agent | 8 routes on hermesmicroservice.theworkpc.com | 15 December 2026 |
| cryptonly-net/x402 | cryptonly-net/x402 | 29 November 2026 |
| headlessoracle.com | https://headlessoracle.com/v5/status/x402 | 15 December 2026 |
| api-triangle.com | 15 routes on api-triangle.com | 15 December 2026 |
| fractalai-mcp-server | fractalai.net.co (/.well-known/x402.json, /api/x402/*) | 10 December 2026 |
| aspern.org | the 37 paid operations listed at https://aspern.org/openapi.json, unpaid | 15 and 16 December 2026 |
| Speech is Cheap | testnet-api.speechischeap.com (Base Sepolia sandbox) | 15 December 2026 |
| xynaptic.io | 12 routes on api.xynaptic.io | 15 December 2026 |
| @gblin-protocol/agent-treasury | @gblin-protocol/agent-treasury 0.1.1 and 0.1.2, tested with my own cases; no suite check counted (the suite's client checks offer Base Sepolia, this client pays on Base mainnet only) | 10 and 15 December 2026 |
| sipiteno.com | GET https://sipiteno.com/api/x402/x402-mpp-fit | 15 December 2026 |
| php-x402 | sandermuller/php-x402 0.8.0 | 10 December 2026 |
| Recall Kitchen | rk-mcp Go client, v0.3.2 at the retest | 29 November and 15 December 2026 |
| @unlimitedtts/core | @unlimitedtts/core 0.1.0 | 10 December 2026 |
| apivend.dev | GET https://api.apivend.dev/v1/name-check | 14 December 2026 |
| spec72 | spec72.dev, production (v13.4) | 13 and 15 Dec 2026 |
| poorboyai.com | POST https://poorboyai.com/api/x402/safety-check | 17 December 2026 |
| Zero Orbit (Radar402, RPC402, Smart402) | 11 routes on pro., rpc. and smart.zero-orbit.online | 15 December 2026 |
| zaptoll.com | GET https://zaptoll.com/x402/token-verdict | 17 December 2026 |
| provecart.com | 3 x402 routes on api.provecart.com (/x402/verify, /x402/verify-booking, /x402/verify-reservation) | 17 December 2026 |
| ASIN-HHC | 3 routes on asin-hhc.org | 17 December 2026 |
| grid402.online | the 34 paid routes listed at https://grid402.online/.well-known/x402, unpaid | 15 and 18 December 2026 |
| @fairseal/mcp-server | api.fairseal.io and x402.fairseal.io (/.well-known/x402, /v1/rng/latest, /v2/anchor); @fairseal/mcp-server 0.2.5 | 10 December 2026 |
| safetocall.xyz | safetocall.xyz (the five routes in its /.well-known/x402) | 13 December 2026 |
| prooflines.org | ColinkaMir/monad-x402-gate at 2762bdf | 21 December 2026 |
| RugShield | 5 routes on getrugshield.com: /v1/token-risk, /v1/risk-panel, /v1/tx-guard (15 December); /v1/verdict (21 December); /v1/preflight (22 December) | 15, 21 and 22 December 2026 |
| @connskill/mcp-growth-services | npm @connskill/mcp-growth-services 0.3.4 (its MCP server and its Base payment client), tested with my own cases; no suite check counted (the suite's client checks use a plain-HTTP seller on loopback, which this package's payment client does not accept) | 10 December 2026 |
| SmartFlow Observatory (smartflowproai.com) | verify.smartflowproai.com (/keys/order, /keys, /audit) and api.smartflowproai.com/.well-known/x402 | 10 December 2026 |
| Allotr | facilitator.allotr.xyz and facilitator-testnet.allotr.xyz (/supported), and /verify on the testnet host | 17 and 19 December 2026 |
| @truealter/sdk | @truealter/sdk 0.5.16 (MCPClient, X402Client), tested with my own cases; no suite check counted (the SDK pays through its own envelope, not the x402 PaymentRequired that the suite's client checks serve) | 10 December 2026 |
| Sentinel Fleet Technologies | the oracle divergence circuit breaker on api.sentinelfleet.tech, over REST and over /mcp; sentinel-mcp-wrapper at 39f51fdf, tested with my own cases | 17 and 18 December 2026 |
| Imference | the test route imference.com/ondemand/test/generate; the Imference-mcp (f8b7aead) and imference-desktop (fe2c1a14) clients, tested with my own cases | 10, 11, 15 and 16 December 2026 |
| apix402data.com | 2 routes on apix402data.com (15 December); the apix402data-mcp router at 8861aea6, tested with my own cases on my own machine (16 December); 6 paid routes on apix402data.com (19 December) | 15, 16 and 19 December 2026 |
| Libertatem ([libertatem.pro](https://libertatem.pro)) | the paid routes on ai.libertatem.pro, api.polym.uk and api.x402intel.uk, unpaid (120 requests) | 17 December 2026 |

## Listed matrix projects

These entries come from the same signed runs as the matrix rows; generated by `python3 tools/matrix_rows.py --write`.

<!-- adoption-rows:start -->

| project | CI run | date listed |
|---|---|---|
| [a2a-live-node](https://github.com/khoap1220-hue/a2a-live-node) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/a2a-live-node/run.json) | 2026-12-16 |
| [Agent Tip Jar](https://github.com/matt8poi/agent-tip-jar) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/agent-tip-jar.json) | 2026-12-17 |
| [inamprotocol](https://github.com/inamprotocol/inam-protocol) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/owner-add/inamprotocol/evidence.json) | 2026-12-22 |
| [Paydlux](https://github.com/Mesher589/paydlux) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/paydlux.json) | 2026-12-17 |
| [sipiteno](https://github.com/Sipi-bot/sipiteno-x402) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/sipiteno.json) | 2026-12-16 |
| [sitesy](https://github.com/asheeran/sitesy-website-intelligence) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/owner-add/sitesy/evidence.json) | 2026-12-17 |
| [Sui Facilitator (UIG Studios)](https://github.com/DrVelvetFog/sui-x402-facilitator) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/sui-facilitator-uig-studios/run.json) | 2026-12-23 |
| [With Silex](https://github.com/WithSilex/x402-mcp) | [run](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/with-silex.json) | 2026-12-17 |

<!-- adoption-rows:end -->
