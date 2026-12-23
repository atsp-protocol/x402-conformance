# The x402-conformance badge (Optitransfer)

The matrix is opt-in, and so is the badge: a project gets one only after it accepts a listing, and adds it to its own
README. Every listed project with results has a badge:

    https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg

It names the row's tier (see [MATRIX.md, Tiers](MATRIX.md#tiers)), the suite tag and Optitransfer, then
checks passed out of applicable checks and the date:

| tier | left | right |
|---|---|---|
| tier 1, run from outside the project's stack against its public testnet endpoint | External-verified · x402-conformance <tag> · Optitransfer | 9/9 checks · 2026-10-20 |
| tier 2, the full suite in the project's own CI, attestation verified | Full suite (self-hosted) · x402-conformance <tag> · Optitransfer | 66/66 checks · 2026-10-22 |
| a maintainer run against the row's testnet endpoint, by arrangement | Maintainer-verified (live) · x402-conformance <tag> · Optitransfer | 9/9 checks · 2026-12-11 |
| a maintainer run of the published package in a container, by arrangement | Maintainer-verified (package) · x402-conformance <tag> · Optitransfer | 9/9 checks · 2026-12-11 |
| a maintainer client run of the published client release in a container, by arrangement; the right half names the checks that passed | Maintainer-verified (package) · x402-conformance <tag> · Optitransfer | C1, C2, C3, C5 · 2026-12-12 |
| a maintainer run of the row's devnet or testnet facilitator, by arrangement, with the operator's written permission | Maintainer-verified (facilitator) · x402-conformance <tag> · Optitransfer | S0-S4, F15 · 2026-12-14 (F16 needs the self-hosted run with a signed payload; a facilitator without a Solana kind of x402 version 2: S0-S2, F15) |

(The counts above are illustrative.) A tier-1 badge covers only the external checks; the row shows how many checks
need the self-hosted run. The badge links to the project's row on the
[Pages matrix](https://atsp-protocol.github.io/x402-conformance/matrix/), which links to the run or the attestation.
A listed badge always shows the suite version the row was tested with and the date of that run, whatever has been
released since; it is never grey (only conforming projects are listed, never shamed). The release
facts stay in the row file, for the maintainer. `python3 tools/matrix_rows.py --write` builds the badge from
`matrix/rows/<slug>.json` and the evidence, and CI fails if a badge is missing, out of date or has no listed row.

The badge never shows a failing check: a row shows only the latest version whose run passed every check it ran. When a
later run does not pass, the row is withdrawn once the project has its private result, and the badge at the same URL
turns grey and reads "not listed", so a README that still embeds it says so. A later passing run lists it again.

Listed projects display the badge in their README with attribution to Optitransfer/x402-conformance. Copy-paste
README snippet, with your slug (each row in MATRIX.md shows its own; the Pages matrix shows the rendered badge and
attribution without repeating the source). It stays the same when your row moves from tier 1 to tier 2; the image
shows the tier:

```
[![Tested with x402-conformance · Optitransfer](https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg)](https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>) Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>)
```

```
<a href="https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>"><img src="https://atsp-protocol.github.io/x402-conformance/badge/<slug>.svg" alt="Tested with x402-conformance · Optitransfer"></a> Conformance tested by <a href="https://atsp-protocol.github.io/x402-conformance/matrix/#<slug>">Optitransfer/x402-conformance</a>
```

The weekly freshness check reads your public README through the GitHub API, a plain read with no referrer and nothing
embedded. If the README no longer links your row or badge, your row is flagged "badge in README: missing (flagged)".

## Two counts on the front page

The README carries two more badges, and each shows a number only: no project is named and no result is shown.

    https://atsp-protocol.github.io/x402-conformance/badge/matrix-count.json      the rows of the matrix
    https://atsp-protocol.github.io/x402-conformance/badge/adoption-count.json    the table rows of docs/ADOPTION.md

Each file has the form the badge service's endpoint badge reads: `schemaVersion` 1, a label, the count as `message`
and one colour. The build of the site makes both from the tree it publishes, with
`python3 tools/matrix_rows.py --counts docs/site/badge`, and neither is in the repository. The first counts
the rows of `docs/site/matrix/rows.json`. The second counts every table row of the adoption page, header and rule
lines left out, so a project that stands in two of its tables counts twice: it is a count of rows, not of projects.
CI fails when a count file is committed. If a count can't be made, the build stops and the site before it stays up.

## Terms

- Only the official badge URL above counts. A copy, a redrawn badge or a badge for a row that does not exist does not
  count.
- The badge says that a run of the suite exists for that row, at which tier and suite tag, and links to it. It is not a
  certification and not an endorsement by Optitransfer, and it says nothing on behalf of the x402 Foundation, Coinbase
  or any project listed.
- The wording stays descriptive. Please don't present the badge or the matrix as a grade, a pass mark or a seal of
  approval, and don't use the x402 logo with it.
- A row, and so its badge, exists only with the project's consent, recorded in the "Add or update my row" issue or the
  PR.
- The badge and the matrix data are CC BY 4.0 ([DATA-LICENSE](../DATA-LICENSE)): "Optitransfer/x402-conformance".

## Privacy

Embeds are not counted. The badge is a plain SVG: no tracking pixel, no script, no cookie, and nothing loaded from
another host. The Pages site has no third-party analytics. One of its pages reads from another host: the stats page reads
the counters of our own hosted service, `mcp.x402conformance.dev/stats`.
