Adds `.github/workflows/x402-conformance.yml`, which checks x402 core example (a custom server on @x402/core) with x402-conformance in this repository's own CI: on each commit to main, on each release, weekly and on demand.

## What it does

It installs the example as this repository does, then runs the suite's Action (`atsp-protocol/x402-conformance@v2`) in probe mode: the Action starts the example against its own facilitator double on loopback and checks its paid route (R0-R10 and the 402 answer). The example's start line points it at that double, so nothing reaches an outside facilitator. It never pays: only the double is paid. The example is paid at the addresses of throwaway keys, which a step makes for each run and keeps in the job's temporary folder until the job ends. It reads no secret.

## What it does not do

It lists nothing: no row in the x402-conformance matrix, no public result. The results stay in this repository's CI. To be listed later, see https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GET-LISTED.md.

Nothing else in your repository changes.
