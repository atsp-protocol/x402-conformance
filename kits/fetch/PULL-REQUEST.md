Adds a client-mode check of the x402 fetch client: `.github/workflows/x402-conformance.yml` and a small package in `examples/typescript/clients/x402-conformance/` (`run.mjs`, `package.json`).

## What it does

The suite's reusable workflow (`conformance.yml@v2`, type client) installs the package and runs it with no network at all, against the suite's own seller and facilitator doubles inside its container, with a throwaway key made there. `run.mjs` uses @x402/fetch exactly as `examples/typescript/clients/fetch` does, mapped to the suite's client run contract: the URL is the last argument, the key comes from X402_CLIENT_KEY, and the answer is one JSON line. It never pays and reads no secret. The workflow file grants `id-token: write` and `attestations: write` because the called workflow signs its own result; it can read this repository and not change it.

## What it does not do

It lists nothing: no row in the x402-conformance matrix, no public result. The results stay in this repository's CI. To be listed later, see https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GET-LISTED.md.

Nothing else in your repository changes.
