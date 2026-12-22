# Architecture

<!-- docs-aligned:status -->
Status: experimental. The latest release is 2.0.0; this page describes `main`. Expect changes.
<!-- /docs-aligned:status -->

```mermaid
flowchart LR
  subgraph suite[x402-conformance]
    CLI[x402conf CLI] --> LIVE[Live checks S0-S4<br/>GET /supported only]
    CLI --> RES[402 checks P1-P7, P9, P10<br/>unpaid GETs; R16a, R24 with flags]
    PROBE[x402conf-svm probe<br/>R0-R11, R14, R20] --> DBL[Facilitator double<br/>loopback, fault modes]
    LIB[x402-conformance-svm library<br/>R12, R13, R15-R19, R16a, R21-R24, C1-C3, C5,<br/>W1-W3, U1-U3, B1-B3, D1, G1, X1, X2] --> DBL
    DBL -->|X402_FACILITATOR_URL| RS[(Your resource server<br/>Solana devnet or Base Sepolia)]
    CLI --> OFF[Safety checks F1-F23, F3a, F14a, S5]
    OFF --> DOUBLES[Facilitator doubles<br/>Reference + Faulty]
    CLI --> DEVNET[Devnet runner F1-F6<br/>self-hosted or permitted facilitator]
    GUARD[ResourceServerGuard<br/>credit rule] --- OFF
    LEAN[lean/ proofs<br/>Settlement, Nonce, Pending, Replicas] -. models .- GUARD
    VV[tools/vv.py<br/>Proofline V&V] --> RCPT[receipts]
  end
  LIVE -->|GET| PUB[(Public facilitators)]
  RES -->|GET| PAID[(Paid URLs, any network)]
  DEVNET -->|/verify /settle| OWN[(Facilitator under test<br/>on Solana devnet)]
  LIVE --> EVID[evidence/DATE<br/>raw bodies + SHA256SUMS]
```

## Components
| path | role |
|---|---|
| `src/x402conf/spec.py` | Identifiers quoted from the x402 V2 spec and the Solana `exact` scheme (CAIP-2 IDs, error codes), and `CATALOG`: the profile, spec basis, controls and faulty builds of every check |
| `src/x402conf/harness.py` | The checks. `run_live` makes exactly one GET per target (S0-S4); `run_resource` makes one unpaid GET per paid URL (P1-P7, and P9 when the 402 carries the bazaar extension). `check_safety` runs F1 to F6, F10 to F14, F14a, F15 and F20 to F23 against anything that has `verify` and `settle`, F7 to F9 against a double whose simulated chain it can advance between retries, and S5 when the facilitator also has `supported()` |
| `src/x402conf/token_domains.py` | XC-353: the EIP-712 signing name and version of the token contracts P15 knows, each row read from its contract and recorded with its network, block, day and domain separator; `domain_of` finds a row by network and address |
| `src/x402conf/mock.py` | The `Reference` double, which behaves as the spec asks, and `Faulty` doubles, each reproducing one known failure. `Chain` is the simulated ledger F7 to F9 advance |
| `src/x402conf/range.py` | The Range (XC-275): one static, deliberately broken x402 answer per read-only check (P1-P7, S1-S4) at `/range/<id>`, every URL from a base fixed at start, bound to 127.0.0.1 unless told otherwise; no signing, payment or outbound call |
| `src/x402conf/eip712.py` | EIP-712 typed-data signing with no dependency (Keccak-256, secp256k1 with RFC 6979 nonces, public-key recovery), so F14a can sign a real EIP-3009 authorization with a throwaway key generated per run and the doubles can check it |
| `src/x402conf/extensions.py` | Offline checks for the six extension specs in task XC-75: EIP-2612 and ERC-20 gas sponsoring, offer-and-receipt, builder-code, HTTP message signatures and auth hints. Each one has a pinned spec line, a passing control and a faulty build. No network is dialed |
| `src/x402conf/fixtures/devnet.json` | Devnet requirements (`solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`, devnet USDC) and the test vectors |
| `lean/` | Lean 4 models of the credit rule (`Settlement.lean`), the nonce state machine (`Nonce.lean`), timeouts, `settlement_pending` reconciliation and concurrent settles (`Pending.lean`), and n replicas with a shared atomic check-and-set versus partitioned caches (`Replicas.lean`), built by `lake build`. `tools/lean_axioms.py` runs `lean/Axioms.lean`, and CI fails on an unexpected axiom |
| `tools/vv.py` | Verifies every Proofline criterion in `proofline.json` and writes receipts; `--shard I/N` verifies one partition of the tasks, split by the measured costs in `vv/costs.json`, `merge` combines the shard receipts into one verdict that fails closed, and `costs` rebuilds the cost file from CI receipts |
| `tools/suite_shards.py` | Splits the Python suite into the shards CI runs, computed from `tests/` each time so that no module is left out, and runs one of them; the job `test` waits for all (XC-333) |
| `tools/suite_times.py` | Gives each test module's seconds from a GitHub job log of the `unittest -v` run (a test runs from the previous status line to its own; only the first `Ran` line counts), so the test-time work of XC-174 is measured on CI |
| `src/x402conf/devnet/` | The devnet runner: F1 to F6 over real `/verify` and `/settle` on Solana devnet, with a self-hosted reference facilitator (`node/`) and its fault-injected builds |
| `ts/` | The `x402-conformance-svm` npm package: the facilitator double, the resource-server and client checks, the Node CLI and the test-framework entry points, with example servers and clients in `ts/example/` |
| `ts/src/double.ts` | The facilitator double: `GET /supported`, `POST /verify` and `POST /settle` on loopback with one switchable fault mode, on Solana devnet and Base Sepolia. It never touches a chain or a key |
| `ts/src/probe.ts` | R0-R10: the paid route under each fault mode of the double |
| `ts/src/cli.ts` | The `x402conf-svm` command: `probe` (R0-R11, R14 with `--crash`, R20 with `--retry`), `resource` (P1-P7), `live --url` (P1-P7, R16a and R24 on one paid URL, unpaid and paced), `mcp` (X1 and P3-P5, P7 on a paid MCP tool, unpaid) and `demo` |
| `ts/src/catalog.ts` | The profile and spec basis of every check, the same labels as `CATALOG` in `spec.py` |
| `ts/src/process-client.ts`, `ts/src/client-run.ts` | The client run (XC-172): the process client turns a project's run command into the client shape C1, C2, C3 and C5 take (one JSON line on stdout; the key, network and maximum only in its environment), with a node and python guard that records any call off loopback; the harness starts the stock seller and facilitator double on 127.0.0.1, makes a throwaway key and grades the command, inside the container of a maintainer client run |
| `ts/src/index.ts` | The library entry point. R12, R13, R15 to R19, R21 to R23, C1 to C3, W1 to W3, U1 to U3, B1 to B3, D1, G1 and X2 run only through its exports (`probeParallel`, `probeReplicas`, `probeDelivery`, `probeHead`, `probeCacheLeak`, `probePending`, `probeFlows`, `probePreempt`, `probeStatus`, `probeAbort`, `checkClientHandles402`, `checkClientOfferPolicy`, `checkClientKeepsV2`, `probeSiwx`, `probeUpto`, `probeBatch`, `checkDiscovery`, `checkA2aMirrorsHttp`, `probeMcpTransport`), not the Action; R16a, R24 and X1 also run from the CLIs (`probeUnpaidHead`, `probeMalformedHeader`, `checkMcpPaymentRequired`) |
| `ts/src/concurrency.ts` | R12 and R13: parallel requests (eight by default) with one payment-identifier id, and one id sent to two replicas |
| `ts/src/crash.ts` | R14: a crash between a successful `/settle` and the response |
| `ts/src/delivery.ts`, `ts/src/head.ts`, `ts/src/head-unpaid.ts`, `ts/src/status.ts` | R15 (no settlement when the handler fails), R16 (a paid `HEAD` is never settled), R16a (an unpaid `HEAD` gets the same 402 as `GET`) and R22 (the paid response keeps the handler's 2xx status and headers) |
| `ts/src/cache.ts`, `ts/src/pending.ts`, `ts/src/flow.ts` | R17 (a shared cache never serves paid content unpaid), R18 (a pending, late or unanswered settlement) and R19 (`upfront` and `escrow` flows) |
| `ts/src/preempt.ts` | R21: settlement preemption for caller-unbound settlement (Permit2 on Base Sepolia) |
| `ts/src/siwx.ts` | W1 to W3: the sign-in-with-x message rules on a paid route |
| `ts/src/schemes.ts` | U1 to U3 for the `upto` scheme and B1 to B3 for `batch-settlement`, with the scheme double (`startSchemeDouble`) |
| `ts/src/discovery.ts` | D1 (a facilitator's discovery API) and G1 (an A2A agent's paid skill against the HTTP route it mirrors) |
| `ts/src/mcp-transport.ts`, `ts/src/mcp-seller.ts` | X1 and X2 on paid MCP tools over Streamable HTTP, and `x402conf-svm mcp`: X1 and P3-P5, P7 on the offer in an unpaid tool result |
| `ts/src/pace.ts` | Pacing for live targets, the TypeScript twin of `src/x402conf/pacing.py` |
| `ts/src/nofollow.ts` | `fetchNoFollow`, the one fetch the probes and checks send with: a 3xx is the answer and nothing is sent to its `Location`; `isRedirect` and `redirectDetail` for a check that met one (XC-156) |
| `ts/src/upstream.ts` | `trimTrailing`, a linear trim of a trailing character (no backtracking regex), and `upstreamFailed`, the fixed `502 upstream error` a loopback proxy sends to the client under test when its upstream fetch fails, with the cause on the suite's own stderr |
| `ts/src/signer.ts` | The probes' EIP-3009 signer (XC-157): the EIP-712 TransferWithAuthorization hash, written once, signed with `@noble/curves` by a throwaway key made per run in memory; `domainOf` and `unsignable` (an exact EVM offer with no `extra.name` or `extra.version` is not paid), `refusedBeforeFacilitator` (a control payment refused before any facilitator call is not graded), and `whyNotPaid` / `whyNotSentTo`, the one gate every paid probe calls (an offer it may not sign, or a host off loopback without the operator's permission) |
| `ts/src/provenance.ts` | The `provenance` block (suite, version, publisher, repository) every results document carries |
| `ts/src/evidence.ts` | The `evidence` object of a report (what produced it: release, commit, catalogue, checks, options, runtime, log) and the `--log` writer; the twin of `src/x402conf/evidence.py` |
| `ts/src/source-commit.ts` | The commit this copy was built from, or null: git in a checkout of this repository, else the file `tools/source_commit.py` wrote before the build |
| `ts/src/catalogue-hash.ts` | The sha256 of `agent/catalog.json`, written by `tools/source_commit.py --catalogue` |
| `ts/src/abort.ts`, `ts/src/header.ts` | R23 (a client abort during settle is recoverable) and R24 (a malformed payment header gets a 4xx) |
| `ts/src/client-status.ts`, `ts/src/client-offers.ts`, `ts/src/client-version.ts` | C1, C2 and C3: a client's handling of a 402, its choice among several offers and its payment version, graded through a recording proxy in front of a paid route |
| `ts/src/client-content.ts` | C5: a client never delivers a payment-required answer as content: the route's own offer is served back to the client in a 2xx, once per shape (a V2 body, a V1 body, the PAYMENT-REQUIRED header), and the client must surface an error; a fetch wrapper declared `returnsResponse` is graded not_applicable with a warning |
| `ts/src/client-header.ts` | C8: the PAYMENT-SIGNATURE a client sends is base64-encoded JSON, read through a recording proxy in front of a paid route |
| `ts/src/client-echo.ts` | C10: the extensions a route offers are in the payment a client sends, with the info it received unchanged, read through a recording proxy |
| `ts/src/client-repeat.ts` | C11: a client stops paying a seller that answers 402 to every paid request; the proxy never lets a payment through; fails as a warning |
| `ts/src/client-price.ts` | C6: a client that reports a 402's price reports PAYMENT-REQUIRED's amount and network, read through a recording proxy that makes the body disagree |
| `ts/src/client-redirect.ts` | C7: after a paid request, a redirect to another origin does not receive PAYMENT-SIGNATURE, read through a recording proxy that answers the paid request with 302 to a second loopback origin |
| `ts/src/settle-fault.ts` | R25: a server that fails after the facilitator reported a successful settlement names the payment (PAYMENT-RESPONSE or the transaction) or serves the content |
| `ts/src/verify-faults.ts` | R27: /verify timeout, 5xx, non-JSON, truncated, dropped or refused answers must fail closed (no content, no success PAYMENT-RESPONSE, no /settle, no handler execution) |
| `ts/src/body-binding.ts` | R11g: a payment quoted for a cheaper POST request body presented with a dearer body is refused before /settle |
| `ts/src/same-payment.ts` | R28: concurrent requests carrying the identical signed payment are served at most once and call /settle once |
| `ts/src/unpaid-execution.ts` | R29: an unpaid request is answered 402 without executing the protected handler (execution counter) |
| `ts/src/settlement-response.ts` | R30: PAYMENT-RESPONSE is a well-formed SettlementResponse (transaction, network, failure errorReason) |
| `ts/src/browser-client.ts` | R32, only with `probe --browser` and on loopback: with an Origin header the two payment headers are exposed to a page and a preflight allows PAYMENT-SIGNATURE; fails as a warning |
| `ts/src/duplicate-headers.ts` | R31: duplicate or conflicting PAYMENT-SIGNATURE headers are refused with a structured 4xx before /settle |
| `ts/example/gap-server.ts` | hand-rolled loopback paid server behind the double with the faulty builds for R11g, R27 to R31 |
| `src/x402conf/cli.py` | The `x402conf` command: `live`, `resource` (with `--well-known` for P10, `--malformed-header` for R24 and `--unpaid-head` for R16a), `offline`, `report` (SARIF, JUnit and `--badge`), `demo`, `pr-comment`, `devnet` and `parity` |
| `src/x402conf/discovery.py` | P9 and P10: the bazaar discovery `info` in a 402 against the schema it ships with, and the host's `/.well-known/x402` manifest against the live 402 |
| `src/x402conf/external.py` | R16a and R24 from outside the project's stack, the Python ports of `ts/src/head-unpaid.ts` and `ts/src/header.ts`, for `x402conf resource` and the tier-1 queue |
| `src/x402conf/pacing.py` | Pacing for live targets: at least 5 s between requests off loopback (`--min-interval`), an optional cap (`--max-requests`) and one log line per request |
| `src/x402conf/evidence.py` | The `evidence` object of a report, the `--log` writer, and `x402conf evidence verify`, which reads files and nothing else |
| `src/x402conf/source_commit.py` | The commit this copy was built from, or None; never another repository's |
| `src/x402conf/catalogue_hash.py` | The sha256 of `agent/catalog.json`, written by `tools/source_commit.py --catalogue` |
| `src/x402conf/tiers.py` | The matrix's two tiers (External-verified and Full suite, self-hosted), the maintainer tiers (live, package and facilitator, with what the facilitator kind grades) and the attestation of a self-hosted full run |
| `src/x402conf/safety_index.py` | The Safety Index (XC-282): grades only the run the caller gives it, links every grade to its evidence, lists what did not run without grading it, writes nothing and publishes nothing |
| `src/x402conf/unpaid_facilitator.py` | The facilitator kind of a maintainer run (XC-171): one GET /supported and at most seven unpaid /verify and /settle fault bodies (S0-S4, F15, F16), at least 5 s apart, with no signature and no payment, no redirect followed, and every network sent taken from the row or the suite's testnet list |
| `src/x402conf/untrusted.py` | What a server under test sends is untrusted input: `loads` reports every way its bytes fail to parse as `ValueError`, nesting past the parser included, and `Matcher` runs a regular expression from a server's own schema in a child process with a time limit, so that an answer is graded and never raises in a check or holds one |
| `src/x402conf/pytest_plugin.py` | The pytest plugin the package registers: the `x402` fixture, `--x402-report-dir` and `--x402-share` |
| `src/x402conf/parity/__init__.py`, `src/x402conf/parity/runner.py` | `x402conf parity`: the shared vector set in `docs/parity/vectors.json` against one harness per official SDK (`ts/parity-harness/`, `examples/python/parity_harness.py`, `examples/go/parity/`) at the upstream release pinned in `docs/parity/pin`, with a recording facilitator double on loopback and no chain, key or network |
| `src/x402conf/types.py` | Typed shapes used by the harness |
| `tools/interdeps.py` | Generates `docs/INTERDEPENDENCY.md`. `--check` fails on a stale map, `--drift` on docs that disagree with the code, `--gate` on a pull request that leaves a downstream doc, contract or test component neither touched nor acknowledged, and `--docs` (the `docs-aligned` CI job) on any derived number, table or block in the docs that no longer matches the code and the contract; `--docs --fix` regenerates them |
| `tools/surface.py` | The public surface at a git ref (both CLIs' subcommands and options, Action and workflow inputs and outputs, TS exports, pytest options and MCP tools) and `--check` against the committed 1.7.0 compatibility snapshot in `docs/compat/surface-1.7.0.json` |
| `tools/system_map.py` | The system map gate: checks `docs/SYSTEM-MAP.md` has the twelve loop stages, each with existing code paths, unit tests and an end-to-end test that names the stage's main tool or workflow |
| `tools/check_admission.py` | XC-386: the admission rule for a new check (docs/CHECK-ADMISSION.md). `--check` fails when a check that the last release does not hold lacks its class, its ground, a faulty build, a control, a fix text or its public proposal |
| `tools/check_ids.py` | Writes `docs/check-ids.json` from the catalogue. `--check --since v1.6.0` fails when that registry is stale, when an id published at v1.6.0 is missing, or when that id's property changed without a deprecation entry in `CHANGELOG.md` |
| `tools/spec_anchors.py` | Checks the normative anchors in `docs/check-ids.json` against `docs/spec-snapshots/` with `--check --offline`, and checks `docs/crosswalk/usenix-2026.json` with `--crosswalk usenix-2026 --check` |
| `tools/token_domains.py` | XC-353: reads one row of the token-domain table from the token contract itself (chain id, `name()`, `version()` and `DOMAIN_SEPARATOR()` at one block, through an RPC endpoint the maintainer names) and prints it only when the separator recomputes from the four values. `--check` recomputes every row of the table, offline. The only place that asks a chain |
| `tools/parity_report.py` | Checks a parity run (`--validate`), the vector set (`--coverage`, `--anchors`) and the committed parity evidence (`--check`), and lists each SDK's divergences from the expected outcome and from the other SDKs |
| `tools/build_coverage.py` | Generates the check table in `docs/COVERAGE.md` from `CATALOG`; holds where each check runs, in words (`RUNS`) and as data (`ROUTES`) |
| `tools/catalog_walk.py` | XC-330: runs every check of `agent/catalog.json` on the route its `where_it_runs` names, on loopback: a passing build and a faulty one. A command counts for a check only by the result it printed for it on each build, never by its `--list-checks`. A wrong label, a check with no result or a check left unrun without an allowed reason fails it; the record is `evidence/catalog-walk/<version>.json` |
| `tools/build_action.py` | The GitHub Action's prebuilt probe (XC-294): builds `action-dist/` (the probe in one file, its version and the licence text of every bundled package) in a container image pinned by digest with a pinned esbuild; `--check` rebuilds it there and fails unless it is byte for byte the committed one |
| `tools/release_gate.py` | The release gate's evidence check (XC-285): every ticked item in `docs/ROADMAP.md` links evidence that exists, and an item still needed says so |
| `tools/registry_metadata.py` | One metadata source for every directory entry (XC-283): `registry/metadata.json` writes `smithery.yaml`, `registry/directories.json` and the shared fields of `ts/mcp/server.json`; `--check` fails when any differs. Nothing submits |
| `tools/openapi.py` | The OpenAPI 3.1 document of the hosted HTTP routes (XC-312), GET /check among them: written from `deploy/cloudflare/hosts.json`, the package version and `corpus/report.schema.json` to `docs/site/openapi.json` and to the module the front Worker serves; `--check` fails when either is stale |
| `tools/agent_e2e.py` | XC-288: a fresh agent walks the entry points (llms.txt, the agent index, the adoption workflow, the MCP registry, the npm record, the stdio package) on loopback doubles of each host that serve the repository files, runs the demo check and stops at each consent gate; writes its transcript to `evidence/agent-e2e/`. |
| `tools/uptime.py` | XC-314: the uptime monitor of the two hosted surfaces in `deploy/cloudflare/hosts.json`: `/healthz`, an MCP initialize and the Range's P1 case tripping P1. Run every 5 minutes by `.github/workflows/uptime.yml` (issues write, contents read): a failure opens one `uptime` issue, a recovery closes it. Nothing is committed; the site reads the latest run when viewed. |
| `tools/launch_page.py` | XC-295: writes `docs/LAUNCH.md` only from the published matrix rows that carry a listing consent record (`consent.listing`), and the Range; `--check` fails when the page is stale |
| `tools/agent_load.py` | XC-304: one live run of 100 simulated agents on the hosted MCP surface (llms.txt, initialize, tools/list, one explain, one check of a Range case each), held to half of the hosted limit for one client; stops on another host, more than 5% 5xx or 1000 requests; never a full run; its record in `evidence/agent-load/` |
| `tools/paid_front_image.py` | XC-405: the front Worker's own code before the real image of the hosted server and a fake facilitator, on a network that reaches nothing: the front gives up, the caller hangs up, the server is killed; exit 1 when somebody was charged for a run they did not get, 2 when nothing was shown |
| `tools/cold_start_probe.py` | XC-356: one MCP `tools/list` to the hosted MCP server right after a deploy, with no retry, then five more: whether the first caller was held for the container's start (`X-Container-Start-Ms`) and answered 200; stops on another host; its record in `evidence/cold-start/` |
| `tools/range_worker.py` | The Range as a Cloudflare Worker (XC-279): records `src/x402conf/range.py`'s exact answers for every `/range` path under the public base in `deploy/cloudflare/hosts.json`, into `deploy/cloudflare/range-worker/answers.json`, which the Worker serves unchanged; `--check` fails when the table is stale |
| `tools/walkthrough/record.py` | XC-311: writes the walkthrough captions and manifest from `tools/walkthrough/script.json`, each step on a host from `deploy/cloudflare/hosts.json`; the video is not built here (needs ffmpeg and a browser) |
| `tools/legal_pages.py` | XC-306: builds the site's privacy, terms and support pages from `docs/legal/`, only when `approval.json` records the owner's approval of each text's exact bytes, `legal.json` holds the retention period and the support address is passed in from a repository secret. The pages are built in the Pages workflow and never committed |
| `tools/store_packages.py` | XC-310: writes the packages the remote app stores ask for into `store/` (an OpenAI plugin, a Microsoft Teams app with schema 1.30, the listing of a hosted-connector directory) from `registry/metadata.json`, `deploy/cloudflare/hosts.json` and the approved icons; `--check` fails on a stale, missing or left-over file. It submits nothing |
| `tools/brand_icons.py` | XC-307: renders the 512, 192 and 48 pixel icons in `docs/site/brand/` from `mark.svg`, only when `approval.json` records the owner's approval of its exact bytes; `--check` fails on a stale or unapproved set. Plain Python, nothing to install |
| `tools/changelog.py` | XC-299: changelog fragments (`changes/<name>.md`, one per change, naming its task); `--release` assembles them under the version heading and empties `changes/`; `--gate` fails a pull request that changes source and adds no fragment, unless a commit says `Changelog: none - <reason>` |
| `tools/agent_surface.py` | Generates the machine-readable agent surface in `agent/` (the adoption workflow, the check catalogue and its templates) and `docs/site/llms.txt` from `CATALOG`, `docs/check-ids.json`, `docs/SPEC.md`, `docs/FIXES.md`, the spec snapshots and the route table in `tools/build_coverage.py` (the full public catalogue, XC-324, shaped by `agent/schemas/catalog.schema.json`); `--check` fails on a stale file, and CI runs it |
| `tools/schema_compat.py` | `--check` compares every schema file under `agent/schemas/` and `corpus/` with the same file at the last release tag (the one `matrix/queue/suite.json` names) and fails when a property is removed, newly required or changes its type, or a value leaves an enumeration, without a new major version; it also holds `agent/compat.json` to the schema files. `--docs` writes `docs/COMPATIBILITY.md` from `agent/compat.json` |
| `tools/source_commit.py` | Writes the checked-out commit into both packages before they are built and refuses a tree with uncommitted changes; `--catalogue` writes the catalogue's hash into both sources, `--catalogue --check` holds it |
| `tools/adoption_kits.py` | Generates one adoption kit per x402 SDK under `kits/` (the CI workflow for that repository, the README badge line and the pull request text) from `agent/templates`; `--check` fails on a stale kit; it opens nothing anywhere |
| `tools/coverage_ledger.py`, `tools/evidence_guard.py` | Checks `docs/coverage-ledger.json`: every facilitator, chain, language, scheme, transport and extension has evidence, a task or a stated reason; and the shared guard refuses mainnet ids, non-loopback facilitator URLs and `/settle` unless a task allows it |
| `tools/traceability.py` | Writes `docs/traceability.json` and `docs/TRACEABILITY.md`: every check classified as normative (with its spec anchor from `docs/check-ids.json`) or hardening (with the reason); `--check` fails on an incomplete, unsound or stale table |
| `tools/mutation_matrix.py` | Builds `docs/site/mutation-matrix.json`: which faulty build each check is proven to catch |
| `tools/compat_matrix.py`, `tools/row_from_evidence.py`, `tools/maintainer_run.py`, `tools/url_run.py` | The compatibility matrix and the reference baseline in `docs/MATRIX.md`, generated from `evidence/impl-matrix/`; and one matrix row from a run's evidence bundle; and a maintainer run by arrangement (XC-166; the facilitator kind, XC-171; the client kind, XC-172, runs a published client release in a container with no network), whose passing bundle becomes a row; and url mode (XC-212), a project's own CI checking its own deployed paid URL with unpaid requests only |
| `tools/matrix_rows.py`, `tools/matrix_freshness.py` | The listed-projects rows (`matrix/rows/`), checked against `matrix/schema/row.schema.json` and rendered into `docs/MATRIX.md` and the Pages table; the two count files of the README's count badges, numbers only (`docs/site/badge/matrix-count.json`, `adoption-count.json`; XC-355); and the weekly freshness check |
| `tools/merchant_rows.py` | The passive check of a merchant or paid-API row that accepted (XC-92): the origin's `robots.txt`, then one unpaid GET of the row's testnet endpoint, 5 s apart, graded as `x402conf resource` grades it (P1-P7, and P9 with the bazaar extension); a passing bundle becomes the row's evidence through `tools/row_from_evidence.py`. `--check` reads a saved bundle's pacing log and rejects a run that was not passive |
| `tools/discover_rows.py` | XC-211 discovery: searches the x402-conformance topic hourly, verifies the newest completed default-branch suite run's signed run.json and artifacts, opens or updates a bot row pull request only when the run id changes, and proposes removal after a lost topic or 14 days with no passing run |
| `tools/auto_listing.py`, `tools/pin_suite.py` | The automatic listing (XC-168): eligibility of a row whose run the suite's reusable workflow (`.github/workflows/conformance.yml`) signed, the `matrix-row: auto` label and the hourly merge after 24 hours; and the suite pin (`matrix/queue/suite.json`) |
| `tools/owner_add.py`, `tools/verify-owner-add.mjs` | The owner's manual add (XC-217): a project we reported to, which agreed in writing and whose findings are fixed and released, listed from a passing run on the owner's own machine; the row, its evidence and a DSSE payload the owner signs with the contract key, verified in CI against `guard/owner.pub`. The evidence binds the row without its `release` block (XC-331), so the release facts the weekly freshness check writes leave the tier, the counts and the badge as they are, and any other change to the row unbinds the evidence. It refuses to run under CI and writes nothing when a gate or the run does not pass |
| `tools/run_queue.py`, `tools/attestation.py` | The free-run queue (tier 1, external checks only) and the verification of a tier-2 attestation |
| `tools/matrix_withdraw.py` | Withdraws a matrix row whose latest run did not pass every check, once the project has its private report, and lists rows due within 14 days |
| `tools/release_watch.py` | The release watch: new releases of reported projects queued for the owner's go, never run or mailed by themselves ([RERUNS.md](RERUNS.md)) |
| `tools/doc_examples.py` | Runs every docs example marked runnable against the bundled mock (A8) |
| `tools/quickstart.sh` | From a clean checkout to a first result for one framework quickstart (A4) |
| `tools/verify-sig.mjs` | Checks the owner signature on `proofline.json` against the key pinned in `guard/owner.pub` |
| `tools/name_guard.mjs` | A `node --test` verifier passes only when each named test ran and passed: no file-level line, suite, skip or todo counts, and every alternative must match (XC-151) |
| `tools/no_follow_guard.py` | Every `fetch` in `ts/src` sends with redirect `manual` and the global `fetch` is never used as a value; `--plant` checks the guard rejects both (XC-156) |
| `vv/claims.json` | The contract tasks claimed as done; `tools/vv.py` fails CI if any of them misses a mandatory criterion |
| `vv/costs.json` | Each task's median seconds from CI shard receipts, which `tools/vv.py --shard` uses to balance the shards (XC-126) |
| `examples/python/` | A stock x402 Python SDK FastAPI server that the pytest plugin test runs |
| `action.yml` | The GitHub Action: live, 402, resource-server and offline checks, a job summary, SARIF and JUnit, a badge file and an opt-in sticky pull request comment (`pr-comment`). It fails closed when a requested run leaves no results, and runs the probe on a pinned Node that never goes on the caller's PATH |
| `ts/src/binding.ts` | R11: payment-to-request binding on a real resource server (two routes, method, query, encoded path, SIWX) |
| `ts/src/retry.ts` | R20: retry double-pay. The client times out before `/settle` answers and retries with a fresh payment under the same key (R20a) or the same signed payment (R20b); `checkClientRetry` grades a client's retry |
| `ts/src/resource.ts` | P1-P7 in Node, a port of `run_resource` that CI checks against the Python CLI |
| `ts/src/bazaar-lint.ts` | P13 (XC-347): two known traps in a bazaar declaration that a seller's own schema can allow, `bodyFields` and a NUL escape in a schema pattern; a warning, graded beside the 402's other checks when the 402 carries the extension. The port of `bazaar_lint` in `src/x402conf/discovery.py` |
| `ts/src/token-domains.ts` | XC-353: the same rows as `src/x402conf/token_domains.py`, for P15 in Node; the Python test holds the two files to each other |
| `ts/src/testing.ts`, `ts/src/report.ts` | `runConformance()`, the vitest and jest matchers, `assertX402Conformance()` and the shared `x402-conformance.report/1` format every entry point writes |
| `ts/src/mock-server.ts` | The bundled mock resource server behind `x402conf-svm demo` |
| `ts/src/corpus.ts` | Opt-in `--share`: an anonymised corpus case and a pre-filled issue link; nothing is sent |
| `ts/mcp/` | The MCP server and the Vercel AI SDK and LangChain tools, thin entry points into the same checks |
| `ts/mcp/src/oauth.ts` | XC-309: OAuth 2.1 sign-in beside anonymous access on the hosted surface: PKCE S256, dynamic registration (RFC 7591), metadata (RFC 8414, RFC 9728), GitHub as the identity provider, one read-only scope; client ids, codes and tokens are signed and expire, nothing is stored or logged. Off unless configured (deploy/cloudflare/DEPLOY.md) |
| `ts/docker/`, `ts/ci/gitlab/` | The Docker image (Python CLI, Node probe, MCP server) and the GitLab CI template |
| `corpus/` | The regression corpus: the case and report schemas, the case template, accepted cases in `corpus/cases/` and the shared anonymisation fixture in `corpus/fixtures/` |
| `evidence/` | Dated live results with raw bodies and hashes, and the devnet run in `evidence/devnet` |

## Boundaries
- Live mode is GET-only, and resource mode and the server probes send GET by default, enforced in code and tested (`test_live_mode_is_get_only`, `test_resource_mode_is_get_only`); a method other than GET (resource's `--method POST`, a probe's `method`) goes to a host off loopback only with `--operator-permission` (`operatorPermission`, `operator_permission` in the library, which refuses before any request: `refuseRoute` in `ts/src/probe.ts`, `fetch_402` in `src/x402conf/harness.py`), and resource's unpaid request carries no payment or signature (`tests.test_offline.ResourcePost`, `ts/test/post-route.test.ts`).
- A facilitator credential comes only from the environment, is sent only to the one host named with it, and is never printed (`test_auth_header_only_to_its_host_and_never_printed`).
- The suite holds no keys of yours. The devnet runner uses throwaway devnet keypairs from a directory outside the repository (`X402C_KEYS`); they are never committed, and the runner refuses a keys directory inside the repository.
- The devnet runner refuses any network but Solana devnet (checked by genesis hash) and any third-party facilitator without the operator's written permission.
- No mainnet payments, ever.
