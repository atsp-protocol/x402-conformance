**This pull request adds a check to your CI. It does not list your project anywhere and publishes nothing.**

## What it adds

`.github/workflows/x402-conformance.yml` runs [x402-conformance](https://github.com/atsp-protocol/x402-conformance) on each commit to <DEFAULT_BRANCH>, on each release, weekly and on demand. It installs your project, runs `<CLIENT_COMMAND>` against sellers of its own on the CI machine, good and faulty ones, and checks what your client signs, repeats and tells its caller.

- **Permissions:** it may read this repository (`contents: read`), and nothing more.
- **Secrets and money:** it uses no secret, and no payment reaches a chain. Give the command no key that holds money: some checks offer a payment that a good client refuses.
- **Your command** makes one paid call to the address in `X402_RESOURCE_URL`, which the check sets.
- **Results** stay in this repository's Actions runs.

It first runs after you merge. To remove it, delete the file.

Nothing else in your repository changes. The agent that opened this pull request does not merge it: the merge is yours.
