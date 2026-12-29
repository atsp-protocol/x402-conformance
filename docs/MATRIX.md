# x402-conformance matrix

[Matrix](https://atsp-protocol.github.io/x402-conformance/matrix/) · [Get listed](GET-LISTED.md) · [Add or update your row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml)

**[Add or update your row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml)**: one issue form, checked against `matrix/schema/row.schema.json`, opens a pull request with your row for review. See [Rerun or get listed](#rerun-or-get-listed).

The matrix is opt-in only. A project is listed, with its results and a badge for its own README, only after it
accepts: through the form above or a pull request, with the consent recorded in the issue or the PR. Nothing is
committed about a project that has not accepted. To be listed, join the free program below, or run the full suite
yourself in your CI and submit its attestation ([RUN-IT-YOURSELF.md](RUN-IT-YOURSELF.md)).

Every row has an environment: **testnet** (run against a public testnet or devnet endpoint), **devnet** (run locally,
from source or fixtures, on loopback with testnet ids), **live-not-run** (mainnet only, not exercised) or
**out-of-reach** (nothing public to run against, or a hosted facilitator whose operator has not given both a testnet
address and permission for the run). Results are checks passed out of applicable checks. Rows are listed by name, never by result, and carry no composite number.

Passing only: a row shows the latest version whose run passed every check it ran. A run with a failing check is never
listed, and no failing check, check id or failed count of it is published here, on the Pages matrix or on a badge; the
full results go to the project privately. A later run that does not pass withdraws the row within 14 days, once the
project has its private result, and its badge turns grey and reads "not listed". A later run that passes lists the
project again. A listing means the checks its run exercised passed. Checks are mappings to spec text, and a listing is
not a certification of x402 conformance.

Under each row the Pages matrix lists every check of the catalogue as that row's run recorded it: `pass`,
`not_applicable`, or `not_run` for a check the run did not grade. A line that reads `private` is a result the page
does not show. A check that decides no listing reads so whenever the run graded it, whether it passed or not, so the
word says nothing about what the run found.

A listing, a matrix row, a badge, a stamp and a pass cost nothing, now and later, and nobody can pay for one. The whole
rule is in [GOVERNANCE.md](../GOVERNANCE.md#neutrality).

## Tiers

| tier | what runs | where | who runs it | badge |
|---|---|---|---|---|
| **External-verified** | the checks that work from outside the project's stack, 11 of the catalogue: P1 to P7, P9 and P10 (unpaid GETs of the paid URL and its `/.well-known/x402`), R24 (five unpaid GETs with a malformed `PAYMENT-SIGNATURE`) and R16a (one unpaid `HEAD`, only if the project allows it on the form) | the project's public testnet endpoint | the run queue, on each new release (the notify hook, or the weekly release check) | "External-verified · x402-conformance <tag> · Optitransfer" |
| **Full suite (self-hosted)** | every check in the catalogue, including the facilitator, fault-injection, crash, retry and binding checks that only work inside the stack | the project's own CI, on each release | the project, with the Action and `attest: true`; the queue verifies the signed attestation and never reruns it | "Full suite (self-hosted) · x402-conformance <tag> · Optitransfer" |
| **Maintainer-verified (live)** | the external checks of tier 1, unpaid GETs only, paced as tier 1, no signing | the row's own testnet endpoint, as the project wrote it in its row; a hosted facilitator named in the row is never contacted unless its operator is the project | Optitransfer, the suite's maintainer, by arrangement (below) | "Maintainer-verified (live) · x402-conformance <tag> · Optitransfer" |
| **Maintainer-verified (package)** | the suite against the project's published npm or PyPI release at the row's version, served on 127.0.0.1 from a container (testnet ids, no chain call, no funded key) | GitHub's runner | Optitransfer, the suite's maintainer, by arrangement (below) | "Maintainer-verified (package) · x402-conformance <tag> · Optitransfer" |
| **Maintainer-verified (live unpaid)** | the owner's manual add (XC-217): the suite's url mode against the project's own deployed paid URL, unpaid requests only (at most 8, at least 5 s apart, never a payment or signature header; one POST only with the project's written agreement), the URL's `/.well-known/x402` naming the project's repository | the owner's own machine, never CI; a mainnet network is allowed | the owner, for a project that agreed in writing and whose reported findings are fixed in its newest release; the row's evidence is signed with the contract key | "Maintainer-verified (live unpaid) · x402-conformance <tag> · Optitransfer" |
| **Maintainer-verified (facilitator)** | S0-S4 and F15 only: one GET /supported and at most six unpaid /verify and /settle fault bodies, at least 5 s apart, with no signature and no payment; F16 needs the self-hosted run with a signed payload, as every other facilitator check does | the row's own devnet or testnet facilitator, only with its operator's written permission (the form's Facilitator operator box) | Optitransfer, the suite's maintainer, by arrangement (below) | "Maintainer-verified (facilitator) · S0-S4, F15 · x402-conformance <tag> · Optitransfer" |

A check is graded when the thing its own sentence speaks of was there to look at. A check that passed and had nothing to
look at is counted as not applicable, and the reason stands beside the count: P5 has rules for the extra fields of an
'exact' offer on EVM and Solana networks alone, S2 reads kinds of x402 version 2, S3 and S4 the Solana ones among them. The run records
it as it always did; for a run from before that record P5 is read from the networks and schemes the run names. A failed check
is never counted this way.

A package row the owner adds the same way as a live unpaid one (`tools/owner_add.py --mode package`) carries the package
label and runs the same container on the owner's machine instead of GitHub's runner.

An owner-added row's evidence is bound to the row by a hash, and the owner signs that evidence. The hash leaves out the
row's `release` block: it holds only the public release facts the weekly check records (the latest release, the default
branch commit, whether the README links the badge), so recording them leaves the row's tier, counts and badge as they
are. Any other change to the row unbinds the evidence, and the row then shows no tier until the owner adds it again.

### Maintainer runs, by arrangement

For a project that cannot use tier 1 or tier 2 (a facilitator, an SDK or an MCP tool with no paid URL, or no CI step),
the exception path, "by arrangement, with written permission", is a maintainer run. It needs:

- the project's written consent: the form's "Optitransfer may run the suite against the endpoint or package named
  here, by arrangement" box, ticked (`consent.maintainer_run` in its row);
- the row naming what to run (`maintainer`: a live endpoint and the testnet id, a package's registry, name, start
  command and port, a facilitator's https URL and testnet id, or a client's registry, name, run command and
  network). The run always takes these from the row, never from the dispatch.
- for the facilitator kind, also the written permission of the facilitator's operator: the form's Facilitator operator
  box, ticked (`consent.facilitator_operator` in its row). Without it, or without a testnet id on the suite's list, the
  run is refused before any request. The run sends one GET /supported and at most six unpaid /verify and /settle
  fault bodies, with no signature and no payment, at least 5 s apart, and never follows a redirect
  (`src/x402conf/unpaid_facilitator.py`). It grades S0-S4 and F15. S3 and S4 look at Solana kinds of x402 version 2 alone: where the
  run's own record shows none, the row counts them as not applicable, with the reason, and its badge says "S0-S2, F15".
  F15 grades a structured refusal (HTTP 400 or 422,
  or isValid false with a reason, which is recorded); a 401 or 403 before the body, or a 404 or 405, leaves that answer
  not graded, and F15 with no answer graded is not run and not a pass. F16 needs the self-hosted run with a signed
  payload: an unsigned body cannot show that a refusal came from the network check. Every other facilitator check needs
  the self-hosted run. The one offer the bodies name holds the row's test network and an all-zero asset and recipient:
  placeholders, on most networks no address at all, and nothing that could be paid. A facilitator is to refuse the body
  either way, and F15 grades only that the refusal is structured, never its reason.

It runs only from `.github/workflows/maintainer-run.yml`, started and re-run only by the owner's account; the step that
opens the row pull request checks both actors itself, since re-running that job alone reuses the run's outputs. Every
network in the row must be on the suite's testnet list (`TESTNETS` in the tool); any other id is refused. A row of the
facilitator kind, and no other, may also name one of thirteen more test networks (`FACILITATOR_TESTNETS`, each with its
source): `stellar:testnet`, `casper:casper-test`, `xrpl:1`, `hedera:testnet`, `near:testnet`, `aptos:2`,
`algorand:SGO1GKSzyE7IEPItTxCByw9x8FmnrCDe`, `eip155:46630` (Robinhood Chain), `eip155:11142220` (Celo Sepolia),
`eip155:181228` (HPP Sepolia), `eip155:72344` (Radius), `eip155:42431` (Tempo Moderato) and `mvx:T` (MultiversX). A mainnet
is on neither list. The package
kind starts the package with exactly `docker run --rm --cap-drop ALL --security-opt no-new-privileges --read-only
--tmpfs /tmp -p 127.0.0.1:P:P`, and the suite runs outside the container (`tools/maintainer_run.py`).

The client kind is for a row of type sdk or client-wallet: the client run (below) grades the project's published
client release, listed in the Maintainer-verified (package) tier. Its badge keeps the package tier's left half and
names the checks that passed, here all four:

- a client run's badge: Maintainer-verified (package) · x402-conformance <tag> · Optitransfer | C1, C2, C3, C5 · 2026-12-12

A run that does not pass publishes nothing: the job prints one line and exits 0 either way, and it uploads and signs
the evidence only when every check it ran passed. The sign job then opens a pull request with the row
(`tools/row_from_evidence.py --pr`), which the owner reviews and merges by hand.

A rerun of a listed row (`tools/row_from_evidence.py --update`) replaces the row's evidence and moves the row's version
in `matrix/rows/<slug>.json` to the version the run recorded, in the same pull request, so a row never shows one version
beside another version's run; `tools/matrix_rows.py --check` refuses a row whose version differs from its evidence. A
rerun that does not pass changes nothing on the row.

In a public repository a skipped sign job still shows that a run did not pass. So maintainer-run.yml is started only
after a run of the same version passed outside this repository, and a public run that did not pass is deleted. A
maintainer run is proposed only after the project consented in writing or through the form.

### Client run contract

What a client run grades is the project's own run command: the `run` words of `maintainer.client` in its row, which
its published release ships, so the client is graded as the project wires it. The run installs exactly
`<name>@<version>` (npm) or `<name>==<version>` (PyPI) in an image as an unprivileged user, adds the suite and the run
plan after it, owned by root, and runs the image once with `docker run --rm --network none --cap-drop ALL
--security-opt no-new-privileges --read-only --tmpfs /tmp`. Inside, the suite starts its stock seller and facilitator
double on 127.0.0.1 on the row's network and calls the command once per request, with no shell.

The command gets the request URL as its last argument and, only in its environment, `X402_CLIENT_KEY` (a throwaway
key made in the container for the run, never funded and never written), `X402_CLIENT_NETWORK` (the row's network,
`eip155:84532` or `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`) and `X402_CLIENT_MAX_ATOMIC` (only when the row gives
`max_amount_atomic`). It makes the request with the client, pays with that key if it pays, and prints one JSON line on
stdout and nothing else:

    {"response": {"status": 200, "headers": {"content-type": "application/json"}, "body": "..."}}
    {"value": ...}

The first is the HTTP response the client hands its caller, the second any other value it hands back. A non-zero
exit, anything else on stdout (not exactly one such line, or more than 1 MiB) or a call past its timeout is the client
surfacing an error to its caller.

C1 and C3 always run and must pass. C2 runs only when the row gives `max_amount_atomic`, which must be at least the
run's route price (10000 atomic units); otherwise C2 is not run and not listed. C5 passes, or, for a client the row
declares `returns_response` (a fetch wrapper that hands the response back by design), is not applicable with the one
reason "the client returns the response to its caller" and is not named on the badge; its warning goes to the private
output. C4 and R20b are not run by a client run: R20b needs the client's wallet against a live chain, and C4 needs a
client that can be ended and started again as a program. A check that fails, any error, or a not-applicable C1, C2 or C3 lists nothing.

Each row shows its tier, checks passed out of applicable checks, and the denominator: how many catalogue checks were
exercised, how many don't apply (each with its reason on the Pages matrix), and how many need the self-hosted run.
A tier-1 row says plainly that most of the catalogue needs the self-hosted run; it is not a full-suite result. The
row also shows the suite tag and the date. The badge carries the tier, the tag, the count and the date.

Tier 2 is verified, not trusted on sight. The Action writes one entry per catalogue check (pass, fail, warn or not
applicable with a reason), the suite's ref and version, the project's repository, tag and commit, and the time, and
signs it with GitHub artifact attestations (Sigstore, the job's OIDC identity). `tools/attestation.py` accepts it only
when `gh attestation verify` shows it was signed by a workflow in the row's own repository at the attested commit,
tag and run, over that exact file, and every check of the pinned suite (`matrix/queue/suite.json`) is present. A
check that neither ran nor was declared not applicable counts as missing, and the attestation is refused. An
attestation from an older suite release is listed with the suite version it was tested with and its date. The
attestation says what the project's CI ran and reported; the signature proves where and on which commit it ran,
not that the results were not altered on the way. Read a tier-2 row as the project's own signed report.

A hosted-staging full run is the exception path, for a project that can't add a CI step: it exposes a testnet
staging stack with its facilitator reachable and fault injection allowed, and the full suite runs against it
by arrangement, with written permission. It is not part of the queue.

A hosted facilitator is run only with its operator's written **permission**, and only on devnet or testnet; the
add-row issue or the PR is the permission record. A failing check goes to the project privately and is not published
in the matrix. A security finding follows SECURITY.md's own process.

Withdrawal: when a listed row's new run does not pass, the run queue and the weekly check leave the row as it is and
open no pull request; the results go to the project privately. Once it has them, I withdraw the row with
`python3 tools/matrix_withdraw.py --slug <slug> --report <private reference>`, which deletes the row, greys its badge
to "not listed" and opens a pull request whose commit message and body say only "withdrawn: latest run did not pass
every check". `python3 tools/matrix_withdraw.py --due --results <private folder>` lists the rows whose latest private
run did not pass, with the days since that run, and exits non-zero at 14 days or more; it reads a folder outside the
repository and writes nothing.

### Merchant and paid-API rows: the passive check

A merchant or paid API that accepted (a row of type merchant-paid-api with the four consents, the issue or pull
request where it agreed, and a public https testnet endpoint) can be checked from outside with one command, run by
hand:

    python3 tools/merchant_rows.py --run <slug>

It reads everything from `matrix/rows/<slug>.json` and refuses any slug without such a row before a request is sent.
A run is two GET requests at least 5 s apart, through a pacer that allows three:

1. the origin's `/robots.txt`. If it disallows the endpoint's path for the suite's user agent (`x402-conformance`),
   the run stops with "not run: robots". It also stops when `robots.txt` cannot be read (a redirect, 401, 403, 429, a
   5xx or no answer) or is longer than 500 KiB: only a 404 or a 410 counts as no `robots.txt`. A rule is honoured
   under both readings in use, RFC 9309 (the longest match wins) and the older first-match order; either one stops
   the run.
2. the endpoint, once and unpaid. The 402 challenge is graded as `x402conf resource` grades it: P1 to P7, and P9 when
   the bazaar extension is present.

The tool never sends a payment header, never signs, never sends anything but a GET, never asks a `/verify`, `/settle`
or `/supported` path on any host, and never follows a redirect. Each of these is refused before the request leaves the
machine and checked again afterwards on the run's pacing log; `python3 tools/merchant_rows.py --check <bundle>` runs
the same check on a saved bundle. A row that offers mainnet only is not run ("mainnet only, not run") and nothing is
fetched. A 402 that offers a network outside the suite's testnet list is not graded.

A run that passes every check it ran goes through `tools/row_from_evidence.py` with the row's own consent issue and
becomes the row's evidence. A run that does not pass changes nothing here: the tool prints one line, and the full
results stay in the bundle, outside the repository, for the project. No list of merchants is committed, and CI never
runs `--run`.

## Listed projects

<!-- matrix-rows:start -->

Opt-in only: a project appears here after it accepts, through the [Add or update my row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) form or a pull request. Generated by `python3 tools/matrix_rows.py --write` from `matrix/rows/*.json`; CI fails when it is out of date. The full searchable table of accepted projects is on the [Pages matrix](https://atsp-protocol.github.io/x402-conformance/matrix/).

Two tiers. **External-verified**: the run queue runs the checks that work from outside a project's stack against its public testnet endpoint, with no spend, on each new release. **Full suite (self-hosted)**: the project runs the whole suite in its own CI with the Action on each release, and the queue verifies the signed attestation; it never runs it. Each row shows its tier, checks passed out of applicable checks, the denominator (exercised / not applicable / needs the self-hosted run, out of 161 in the catalogue), the suite tag and the date.

Listed projects display the badge in their README with the line "Conformance tested by Optitransfer/x402-conformance", both linking to their row. The badge reads "External-verified · x402-conformance <tag> · Optitransfer" or "Full suite (self-hosted) · x402-conformance <tag> · Optitransfer", with checks passed out of applicable and the date of the run. It is not a certification and not an endorsement, and carries no x402 logo. The weekly check reads each project's public README and flags a row whose README no longer links it. The example row's badge reads "External-verified · x402-conformance v1.7.0 · Optitransfer" | "9/9 checks · 2026-10-20". Copy-paste README snippet, per row (each row below has its own):

- Markdown: `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>)`
- HTML: `<a href="https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>"><img src="https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg" alt="Tested with x402-conformance · Optitransfer"></a> Conformance tested by <a href="https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>">Optitransfer/x402-conformance</a>`

**Coverage of accepted projects**

| by | accepted projects |
|---|---|
| total | 11 accepted, 10 with results |
| tier | Live unpaid (project CI) 4, Maintainer-verified (facilitator) 3, Maintainer-verified (live unpaid) 2, Maintainer-verified (live) 1 |
| type | facilitator-hosted 3, merchant-paid-api 8 |
| chain | Base 2, EVM 4, Nano 1, SVM 1, Stellar 1, Sui 1, none 2 |
| language | JavaScript 4, Python 2, TypeScript 6, none 2 |
| environment | live-not-run 6, testnet 5 |

**Accepted projects with evidence**

Each row shows the suite version it was tested with and the date of that run. tools/matrix_freshness.py checks each project's latest release every week and queues a rerun for it.

A row shows the latest version whose run passed every check it ran; only such a run is listed, and the results of any other run go to the project privately.

| project | type | tier | environment | version | tested with | passed/applicable | denominator | suite | last run | badge in README | README snippet | add or update |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| <a id="project-example"></a>**Example (illustrative, not a real result):** example-org/example-x402-server | merchant-paid-api | External-verified | testnet | 1.4.0 | tested with v1.7.0 | 9/9 | 9 exercised / 2 NA / 88 needs self-hosted | v1.7.0 | 2026-10-20: `evidence/impl-matrix/<slug>/run.json` | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/example.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#example) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#example)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-a2a-live-node"></a>[a2a-live-node](https://github.com/khoap1220-hue/a2a-live-node) | merchant-paid-api | Maintainer-verified (live) | testnet | 1.8.0 | tested with v1.7.2 | 10/10 | 10 exercised / 0 NA / 89 needs self-hosted | v1.7.2 | [2026-12-16](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/a2a-live-node/run.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/a2a-live-node.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#a2a-live-node) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#a2a-live-node)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-agent-tip-jar"></a>[Agent Tip Jar](https://github.com/matt8poi/agent-tip-jar) | merchant-paid-api | Live unpaid (project CI) (Unpaid checks (live, mainnet): paid steps not exercised) | live-not-run | 1.7.0 (as the project gives it) | tested with v1.7.2 | 10/10 | 10 exercised / 50 NA / 29 needs self-hosted | v1.7.2 | [2026-12-17](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/agent-tip-jar.json) | none due yet | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/agent-tip-jar.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#agent-tip-jar) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#agent-tip-jar)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-allotr"></a>[Allotr](https://github.com/0xAlpErTunga/allotr) | facilitator-hosted | Maintainer-verified (facilitator) | testnet | 27f2c1b | tested with v2.2.1 | 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade) | 4 exercised / 74 NA / 21 needs self-hosted | v2.2.1 | [2026-12-28](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/allotr/run.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/allotr.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#allotr) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#allotr)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-boternity-facilitator"></a>[BOTERNITY facilitator](https://github.com/botcraftmarket/boternity-mcp) | facilitator-hosted | Maintainer-verified (facilitator) | testnet | beta-2026-12-26 | tested with v2.2.1 | 6/6 | 6 exercised / 72 NA / 21 needs self-hosted | v2.2.1 | [2026-12-29](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/boternity-facilitator/run.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/boternity-facilitator.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#boternity-facilitator) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#boternity-facilitator)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-inamprotocol"></a>[inamprotocol](https://github.com/inamprotocol/inam-protocol) | merchant-paid-api | Maintainer-verified (live unpaid) | live-not-run | 0.47.0 (as the project gives it) | tested with v2.0.0 | 9/9 | 9 exercised / 0 NA / 0 needs self-hosted | v2.0.0 | [2026-12-22](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/owner-add/inamprotocol/evidence.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/inamprotocol.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#inamprotocol) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#inamprotocol)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-paydlux"></a>[Paydlux](https://github.com/Mesher589/paydlux) | merchant-paid-api | Live unpaid (project CI) (Unpaid checks (live, mainnet): paid steps not exercised) | live-not-run | 928d34982e3b59f420610cbf6beef6f2bf393e86 (as the project gives it) | tested with v1.7.2 | 7/7 (P5 not applicable: no 'exact' offer on an EVM or Solana network, so there was nothing to grade) | 7 exercised / 53 NA / 29 needs self-hosted | v1.7.2 | [2026-12-17](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/paydlux.json) | none due yet | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/paydlux.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#paydlux) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#paydlux)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-sipiteno"></a>[sipiteno](https://github.com/Sipi-bot/sipiteno-x402) | merchant-paid-api | Live unpaid (project CI) (Unpaid checks (live, mainnet): paid steps not exercised) | live-not-run | 1.0.0 (as the project gives it) | tested with v1.7.2 | 10/10 | 10 exercised / 50 NA / 29 needs self-hosted | v1.7.2 | [2026-12-16](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/sipiteno.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sipiteno.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sipiteno) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#sipiteno)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-sitesy"></a>[sitesy](https://github.com/asheeran/sitesy-website-intelligence) | merchant-paid-api | Maintainer-verified (live unpaid) | live-not-run | 1.0.1 (as the project gives it) | tested with v1.7.2 | 9/9 | 9 exercised / 0 NA / 0 needs self-hosted | v1.7.2 | [2026-12-17](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/owner-add/sitesy/evidence.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sitesy.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sitesy) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#sitesy)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-sui-facilitator-uig-studios"></a>[Sui Facilitator (UIG Studios)](https://github.com/DrVelvetFog/sui-x402-facilitator) | facilitator-hosted | Maintainer-verified (facilitator) | testnet | 0.1.0+f382028 | tested with v2.1.0 | 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade) | 4 exercised / 74 NA / 21 needs self-hosted | v2.1.0 | [2026-12-23](https://github.com/atsp-protocol/x402-conformance/blob/main/evidence/impl-matrix/sui-facilitator-uig-studios/run.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/sui-facilitator-uig-studios.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#sui-facilitator-uig-studios) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#sui-facilitator-uig-studios)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |
| <a id="project-with-silex"></a>[With Silex](https://github.com/WithSilex/x402-mcp) | merchant-paid-api | Live unpaid (project CI) (Unpaid checks (live, mainnet): paid steps not exercised) | live-not-run | 1.8.24 (as the project gives it) | tested with v1.7.2 | 8/8 (P5 not applicable: no 'exact' offer on an EVM or Solana network, so there was nothing to grade) | 8 exercised / 51 NA / 30 needs self-hosted | v1.7.2 | [2026-12-17](https://github.com/atsp-protocol/x402-conformance/blob/main/matrix/attestations/with-silex.json) | shown | `[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/with-silex.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#with-silex) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#with-silex)` | [add or update](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml) |

<!-- matrix-rows:end -->

## Reference baseline

The suite's own runs against the protocol's reference code, to keep the checks honest. These are not listings and
carry no badge. The reference facilitator (@x402/core + @x402/svm 2.28.0, my own devnet instance) passed 5 of 6 F
checks with 1 failed on 2026-10-20 (x402-conformance 1.1.0, [evidence/devnet](../evidence/devnet)).

<!-- compat-matrix:start -->

The suite's own reference baseline, not listings: stock example servers at pinned SDK versions, probed on loopback behind the facilitator double (R0 to R10), so the environment is devnet: local, from source, with testnet ids. Generated by `python3 tools/compat_matrix.py --write` from `evidence/impl-matrix/*/run.json`; CI fails when this table or `docs/compat-matrix.json` is stale, a row has no hashes, or a hash does not match its file. Each row links the run it was built from and the `SHA256SUMS` that pins it. Passed/run counts the checks that ran; failed is a count only. A row marked listed is a project's own evidence, with its consent in its README.

| row | environment | stack | version tested | network | passed/run | failed | last run | hashes | listing | rerun / get listed | missing check? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| <a id="row-a2a-live-node"></a>a2a-live-node | testnet | a2a-live-node | 1.8.0 | `None` | 10/10 | 0 | [2026-12-16](../evidence/impl-matrix/a2a-live-node/run.json) | [`83dc1f1cb614`](../evidence/impl-matrix/a2a-live-node/SHA256SUMS) | [listed](https://atsp-protocol.github.io/x402-conformance/matrix/#a2a-live-node) | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-allotr"></a>allotr | testnet | allotr | 27f2c1b | `eip155:84532` | 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade) | 0 | [2026-12-28](../evidence/impl-matrix/allotr/run.json) | [`fcb7634c8a9b`](../evidence/impl-matrix/allotr/SHA256SUMS) | [listed](https://atsp-protocol.github.io/x402-conformance/matrix/#allotr) | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-boternity-facilitator"></a>boternity-facilitator | testnet | boternity-facilitator | beta-2026-12-26 | `eip155:84532` | 6/6 | 0 | [2026-12-29](../evidence/impl-matrix/boternity-facilitator/run.json) | [`924c0cc69216`](../evidence/impl-matrix/boternity-facilitator/SHA256SUMS) | [listed](https://atsp-protocol.github.io/x402-conformance/matrix/#boternity-facilitator) | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-express-2.27.0"></a>express-2.27.0 | devnet | express | 2.27.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-10-24](../evidence/impl-matrix/express-2.27.0/run.json) | [`4cb84a761d1f`](../evidence/impl-matrix/express-2.27.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-express-2.28.0"></a>express-2.28.0 | devnet | express | 2.28.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-10-24](../evidence/impl-matrix/express-2.28.0/run.json) | [`dc7730d56b44`](../evidence/impl-matrix/express-2.28.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-express-2.34.0"></a>express-2.34.0 | devnet | express | 2.34.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-12-22](../evidence/impl-matrix/express-2.34.0/run.json) | [`1c4397289df8`](../evidence/impl-matrix/express-2.34.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-express-2.35.0"></a>express-2.35.0 | devnet | express | 2.35.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 12/12 | 0 | [2026-12-26](../evidence/impl-matrix/express-2.35.0/run.json) | [`ecbc84f338c5`](../evidence/impl-matrix/express-2.35.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-fastapi-2.25.0"></a>fastapi-2.25.0 | devnet | fastapi | 2.25.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-10-23](../evidence/impl-matrix/fastapi-2.25.0/run.json) | [`de0969cd88e4`](../evidence/impl-matrix/fastapi-2.25.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-flask-2.25.0"></a>flask-2.25.0 | devnet | flask | 2.25.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-10-23](../evidence/impl-matrix/flask-2.25.0/run.json) | [`eae4e6e5f705`](../evidence/impl-matrix/flask-2.25.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-hono-2.28.0"></a>hono-2.28.0 | devnet | hono | 2.28.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-10-24](../evidence/impl-matrix/hono-2.28.0/run.json) | [`892b9a4a29d0`](../evidence/impl-matrix/hono-2.28.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-hono-2.34.0"></a>hono-2.34.0 | devnet | hono | 2.34.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 11/11 | 0 | [2026-12-22](../evidence/impl-matrix/hono-2.34.0/run.json) | [`226baa1d5cfe`](../evidence/impl-matrix/hono-2.34.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-hono-2.35.0"></a>hono-2.35.0 | devnet | hono | 2.35.0 | `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 12/12 | 0 | [2026-12-26](../evidence/impl-matrix/hono-2.35.0/run.json) | [`49ef120bab9f`](../evidence/impl-matrix/hono-2.35.0/SHA256SUMS) | baseline | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |
| <a id="row-sui-facilitator-uig-studios"></a>sui-facilitator-uig-studios | testnet | sui-facilitator-uig-studios | 0.1.0+f382028 | `sui:testnet` | 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade) | 0 | [2026-12-23](../evidence/impl-matrix/sui-facilitator-uig-studios/run.json) | [`4c576bfa6a77`](../evidence/impl-matrix/sui-facilitator-uig-studios/SHA256SUMS) | [listed](https://atsp-protocol.github.io/x402-conformance/matrix/#sui-facilitator-uig-studios) | [rerun](#rerun-or-get-listed) | [propose a check](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml) |

<!-- compat-matrix:end -->

## Rerun or get listed

Every row can be added or refreshed by the project itself, without waiting for me. You need no permission to test
your own code or your own testnet endpoint.

1. Run the suite on your own testnet or devnet endpoint, or on a local build: the CLI, the GitHub Action or the MCP
   server, as in [RUN-IT-YOURSELF.md](RUN-IT-YOURSELF.md). Never point it at mainnet or at someone else's facilitator.
2. Open the [Add or update my row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml)
   issue form with your details and the four consents. You can also file it through the API: the workflow knows the form by
   its title and its headings and adds the label itself. For tier 1, give your public testnet endpoint and tick the
   notify hook. A testnet route on the server that also takes mainnet payments is fine: no separate deployment is needed, as
   long as that route has an address of its own and its 402 offers test networks alone. For tier 2, link a release run of the Action with `attest: true` in your own repository. The
   `matrix-row` workflow checks the issue against `matrix/schema/row.schema.json` and the public-safe rules, verifies
   a linked attestation with `tools/attestation.py`, labels the issue (`matrix-row: valid` or
   `matrix-row: needs changes`, with a comment saying what to fix) and opens a pull request that adds or updates
   `matrix/rows/<slug>.json` and the table above. I review and merge it by hand, unless the row is listed
   automatically (below).
3. Tier-1 results come only from the run queue (`tools/row_from_evidence.py` checks each run's bundle and writes
   `evidence/impl-matrix/<slug>/` with its `run.json`, a README and `SHA256SUMS`); tier-2 results come only from a
   verified attestation in `matrix/attestations/<slug>.json`. CI rebuilds every row from those files and fails if
   anything was edited by hand.

### Listed automatically

A row skips the hand review only when the project's own CI ran the suite's reusable workflow and every check that
workflow grades passed. Call it from a job in your repository, at `@v2` or at the pinned release tag:

```yaml
jobs:
  x402-conformance:
    permissions:
      contents: read
      id-token: write
      attestations: write
    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2   # or @<release tag>
    with:
      row: <your row slug>
      consent: listing,data_license,testnet_only,badge
      path: <your server's folder>
      type: server            # or facilitator
      runtime: python         # or node
      start: python3 server.py
      port: "4020"
```

`id-token: write` lets the workflow sign `run.json` in its own job, so the certificate names
`atsp-protocol/x402-conformance/.github/workflows/conformance.yml@refs/tags/<tag>` as the signer, not a workflow of
yours. The release tags are annotated, so the certificate's signer digest is the tag object, not the release commit;
`matrix/queue/suite.json` records each accepted release's commit, its tag object and the tag object of its major tag
(`v2` for a 2.x release, `v1` for 1.8.0), and a run signed at any of them is accepted. After a new release is pinned,
runs at the previous one stay accepted for 30 days: that holds for a run that called the previous release by its own
tag, and for a run made through its major tag. 2.0.0 leaves `v1` on 1.8.0. A release that moves a major tag first puts
the tag name `kept-<major tag>-at-<previous version>` on the tag object it had, and
`tools/pin_suite.py` records that object for the previous release. Where that tag is missing, such a run is listed from
the project's next run, and `--check` says which tag is missing. The `consent` line is written into the
signed run as given; without all four words the row is never listed automatically. The run builds your folder into a
container (no mount, no secret, `--cap-drop ALL`, published on 127.0.0.1 only, testnet ids, no chain call, no key)
and runs the suite from outside it: a server gets the tier-1 external checks (P1 to P7, P9, P10, R16a, R24), a
facilitator S0 to S4 (`GET /supported`). Every other applicable check is shown as "needs the self-hosted run", and
the row is listed at tier 1, never tier 2.

#### Url mode: your own deployed URL, unpaid

A service that runs only in production, mainnet included, can be listed from its own CI without a container and
without a payment. Call the same workflow with `mode: url`:

```yaml
    permissions:
      contents: read
      id-token: write
      attestations: write
    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2   # or @<release tag>
    with:
      row: <your row slug>
      mode: url
      url: https://<your host>/<your paid route>
      consent: listing,data_license,testnet_only,badge,unpaid_live
```

Your origin's `/.well-known/x402` must carry `"repository": "github.com/<owner>/<repo>"`, the repository whose CI
calls the workflow; the run's first request reads it, and without that match nothing more is sent and nothing is
listed. Then `tools/url_run.py` sends one unpaid GET of the URL, a HEAD only with `unpaid_head` in `consent`, and one
POST only with `unpaid_post`, carrying the JSON object your manifest gives as that URL's `post_body` (at most 4096
bytes). No request carries a payment, a signature or a credential, none goes to another host (a facilitator named in
your offer is never contacted), no redirect is followed, and there are at most 8 requests, 5 seconds apart. The URL
must be https on a public name; an IP literal, a local name or a name resolving to a private address is refused, and
each connection goes to the address that was checked. A 2xx to an unpaid request stops the run. It grades P1 to P7,
P9 and P10, and R16a when you consented to the HEAD; R24 and every other check are "needs the self-hosted run". A row
from url mode shows "Live unpaid (project CI)", and on a mainnet network the note "Unpaid checks (live, mainnet):
paid steps not exercised". Url mode is the only way a row can name a mainnet network.

Then link that run on the row form, and tick the form's url-mode boxes: `unpaid_live` (needed for a url-mode row), and
`unpaid_post` when your run sends the POST. The form writes a ticked box into your row's `consent` and never an
unticked one; a tick alone lists nothing, because the run your CI signs must carry the same words. Without the
`unpaid_live` tick the pull request is not labelled for the automatic path and waits for a maintainer. The
`matrix-row` workflow opens the row's pull request as before;
`tools/auto_listing.py label` verifies the signed run (signer `suite-workflow` at an accepted release, a GitHub-hosted
runner, your repository, the row and all four consents in the signed `run.json`, and the workflow run the
`run.json` names, its run id and attempt, equal to the run the attestation was made in) and labels the pull request
`matrix-row: auto`. A `run.json` written by 1.7.2 or earlier names no run and is judged without it; one written by a
later release must name it. Listed automatically means the hourly `matrix-auto-merge` workflow merges it only when:

- it was opened by `github-actions[bot]` from a branch of this repository;
- it changes only that row's files (`matrix/rows/<slug>.json`, `matrix/attestations/<slug>.json` and the generated
  table, README matrix block, badge and Pages files, which `tools/matrix_rows.py --check` proves are generated; a
  change to README.md or this page outside its generated block is refused);
- it has carried the label for 24 hours, with no `matrix-row: hold` label, and since then nothing happened to it but main being
  merged into it: the row and its signed run are the same bytes;
- merged with today's main, every generated file is right and no word outside the generated blocks is changed;
- the eligibility, recomputed from the files at that head, still passes.

I veto any of them with `matrix-row: hold` or by closing the pull request. Anything else stays on the hand path.
A proposal of the hourly discovery that I close is not opened again for that project until the label is taken off it. A
removal goes the same way: 24 hours, and the reason (the topic is gone, or 14 days without a passing run) is read again
before it is merged.

A check added after 1.8.0 decides no listing until I say otherwise, after a notice to the listed projects. It is run and
its result is shown to the project like any other; it is no reason for or against a row, a tier or a count
(`"listing": false` in its entry of `docs/check-ids.json`). A run signed at the release before the pinned one is held to
the checks that release had.

A row is listed only with consent recorded in the issue or the PR, and only from a run that passed every check it ran.
A failing check goes to the project privately; the matrix never shows it.

Missing a check? Propose one with the [check proposal](https://github.com/atsp-protocol/x402-conformance/issues/new?template=check-proposal.yml)
form (see [GOVERNANCE.md](../GOVERNANCE.md) and CONTRIBUTING.md). Proposals follow the project's governance: spec text first, a failing faulty build and a
passing control.

## Free run program

For six months from your consent (`program_start` to `program_end` in your row) I do this work unasked, free:

- **tier 1**: one initial external run of your public testnet endpoint, then a rerun for each new release (not every
  commit), with the pinned suite release.

Your own signed runs have no end date. The full-suite run your own CI makes and signs on each release (tier 2) is verified
and listed after those months as inside them, free.

In return your project:

1. is listed in this matrix with its results (counts only, from committed evidence);
2. displays the badge in its README with attribution to Optitransfer/x402-conformance. The copy-paste snippet is on
   your row. The weekly check reads your public README and flags the row if the badge link is missing;
3. installs the notify hook, [templates/x402-conformance-notify.yml](templates/x402-conformance-notify.yml), saved as
   `.github/workflows/x402-conformance-notify.yml`. It runs on each published release and nothing else: it asks for
   the tier-1 rerun and, when its full-suite job is on, runs the suite in your CI and submits the attestation.

Tick the matching boxes in the [Add or update my row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml)
form and give your public testnet endpoint.

`program_start` is the opt-in date (or the first emailed report's date, whichever is earlier) and `program_end` is six
months later. Rows we run (owner-added, maintainer and outside-tier rows) may carry the optional `reruns` consent; with
it a new release of the project or of the suite queues one rerun automatically inside the free period, within the
row's recorded limits (same target, unpaid, paced, capped). Without it a queued rerun waits for my go. A rerun that does
not pass changes nothing public.

Requests go into the run queue (`matrix/queue/`, the `run-queue` workflow). It drops duplicates, takes release tags
only, and runs within its caps (`matrix/queue/caps.json`):

- unpaid requests only, at least 5 s apart, at most eight per run: seven GETs, and one HEAD (R16a) only if you
  allowed it on the form. Without that, R16a is left to the self-hosted run;
- testnet ids only; no hosted facilitator, no mainnet, zero spend;
- the queue never checks out or runs your code, and refuses to run at all if the caps allow spend or no suite
  release is pinned.
- nothing is queued or sent to your endpoint while the maintainer's sealing key is not set (the results could
  reach no one); a run request on your row's issue is answered there that it is held.

The full tier-1 results go to you privately first: they're sealed to my key, and your row is updated by a pull
request for review only after you've had them, and only when the run passed every check it ran. Tier 2 is never rerun on our
side: the queue downloads your signed attestation and verifies it. At five months I open a renewal heads-up issue.
After six months your row stays listed with the version and date it was last tested with, and its badge is
unchanged; nothing is deleted. What ends is the reruns from my queue. If you want them again, say so on your row's issue:
they stay free. Running the suite yourself with the Action ([RUN-IT-YOURSELF.md](RUN-IT-YOURSELF.md))
stays free and unlimited.

A full run on the hosted service is free too for a project inside its six months. That is a price that looks at the
listing, not a listing that looks at a price: paying for a run changes no listing, no stamp and no result.

## Badge and data licence

A listed project with results gets a badge for its tier, "External-verified · x402-conformance <tag> ·
Optitransfer" or "Full suite (self-hosted) · x402-conformance <tag> · Optitransfer", with checks passed out of
applicable checks and the date, at `https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg`, linking to
its row on the
[Pages matrix](https://atsp-protocol.github.io/x402-conformance/matrix/). Next to it goes the line
"Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>)".
The terms are in [BADGE.md](BADGE.md). The badge says a run exists. It doesn't certify anything and it isn't an
endorsement.

The public matrix data and committed evidence are licensed CC BY 4.0 ([DATA-LICENSE](../DATA-LICENSE)). Attribution:
"Optitransfer/x402-conformance", https://github.com/atsp-protocol/x402-conformance. The code is Apache-2.0
([LICENSE](../LICENSE), [NOTICE](../NOTICE)).
