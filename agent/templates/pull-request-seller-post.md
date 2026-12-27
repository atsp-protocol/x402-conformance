**This pull request adds a check to your CI. It does not list your project anywhere and publishes nothing.**

## What it adds

`.github/workflows/x402-conformance.yml` runs [x402-conformance](https://github.com/atsp-protocol/x402-conformance) on each commit to <DEFAULT_BRANCH>, on each release, weekly and on demand. It installs your project, starts your server on the CI machine with its own stand-in for the facilitator, asks its paid route with POST and the body in `<BODY_FILE>`, and checks that the server never hands out paid content on a failed or doubtful payment. It runs every check that fits a shop: to see whether a payment gets lost, it ends the server it started on purpose and starts it again, on the CI machine alone.

- **Permissions:** it may read this repository (`contents: read`), and nothing more.
- **Secrets and money:** it uses no secret and never pays. The test payments are signed with a throwaway key that holds nothing.
- **Your server** must take its facilitator address from `X402_FACILITATOR_URL`, which the check sets.
- **Results** stay in this repository's Actions runs.

It first runs after you merge. To remove it, delete the file.

Nothing else in your repository changes. The agent that opened this pull request does not merge it: the merge is yours.
