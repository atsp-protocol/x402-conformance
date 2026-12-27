**This pull request adds a check to your CI. It does not list your project anywhere and publishes nothing.**

## What it adds

`.github/workflows/x402-conformance.yml` runs [x402-conformance](https://github.com/atsp-protocol/x402-conformance) on each commit to <DEFAULT_BRANCH>, on each release, weekly and on demand. It installs your project, starts your payment service on the CI machine with its own stand-in for the chain, and checks what `/verify` and `/settle` answer to good and forged payments.

- **Permissions:** it may read this repository (`contents: read`), and nothing more.
- **Secrets and money:** it uses no secret and never pays. The payments are signed with a throwaway key on a test network, and none reaches a chain.
- **Your service** must take its chain's address from `X402_RPC_URL`, which the check sets.
- **Results** stay in this repository's Actions runs.

It first runs after you merge. To remove it, delete the file.

Nothing else in your repository changes. The agent that opened this pull request does not merge it: the merge is yours.
