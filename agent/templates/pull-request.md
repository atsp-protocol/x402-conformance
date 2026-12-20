**Merging this pull request is your yes to four things. To run the checks in CI without them, delete the consent line (`consent: listing,data_license,testnet_only,badge`) from `.github/workflows/x402-conformance.yml` before you merge.**

1. **listing:** a public row for <PROJECT_NAME> in the x402-conformance matrix, and a line in its docs/ADOPTION.md, once a run passes every check it ran.
2. **data_license:** the public results are published under CC BY 4.0 (DATA-LICENSE, attribution "Optitransfer/x402-conformance"), with the badge terms in docs/BADGE.md; the badge is not an endorsement.
3. **testnet_only:** the suite's probes of your endpoints are unpaid and testnet only (unpaid GETs at least 5 s apart), never mainnet.
4. **badge:** the badge may be shown in your README with attribution to Optitransfer/x402-conformance.

You can leave at any time: remove the repository topic `x402-conformance`, or open a withdraw issue. Removal is a pull request under the same 24-hour hold as listing.

**One grant:** <ONE_GRANT>
(If this line quotes your own words granting merge and listing, the agent merges this pull request itself once its required checks pass. If it says none, the merge is yours.)

## What this pull request adds

`.github/workflows/x402-conformance.yml` calls the suite's reusable workflow (`atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v1`) on each commit to <DEFAULT_BRANCH>, on each release, weekly and on demand. It runs your server in the suite's container on loopback with testnet ids; your server itself reaches the public testnet facilitator its start command names, as it does in development. It never pays, uses no key and reads no secret.

Nothing else in your repository changes. The agent that opened this pull request merges it only if the One grant line above quotes your own words; otherwise the merge is yours.
