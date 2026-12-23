# Get listed in the x402-conformance matrix

The matrix is opt-in only: a project is listed, with its results and badge, only after it consents and a run passes
every check it ran. The fastest route is your own CI calling the reusable workflow.

A listing, a matrix row, a badge, a stamp and a pass cost nothing, now and later, and nobody can pay for one. The
whole rule is in [GOVERNANCE.md](https://github.com/atsp-protocol/x402-conformance/blob/main/GOVERNANCE.md#neutrality).

**Only want the checks in your CI?** Then you need nothing on this page. Use the Action,
`uses: atsp-protocol/x402-conformance@v2`, with `resource-url` and `start`: it needs `contents: read` and lists nothing. A
ready workflow file is [agent/templates/github-actions.yml](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/templates/github-actions.yml).

## Step 1: add the workflow

Save one of these as `.github/workflows/x402-conformance.yml`. Each calls
`atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2` on pushes to your default branch, on each
release, weekly, and on demand.

Keep the `permissions` block. The called workflow signs its own result, which is how the matrix knows the run is real,
and GitHub does not start it from a job that leaves the block out. It gives the run no way to change your code.

Resource server in container mode:

```yaml
name: x402-conformance
on:
  push:
    branches: [main]
  release:
    types: [published]
  schedule:
    - cron: "41 4 * * 2"
  workflow_dispatch:
jobs:
  x402:
    permissions:
      contents: read
      id-token: write
      attestations: write
    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2
    with:
      row: example--example-pay
      consent: listing,data_license,testnet_only,badge
      path: .
      type: server
      runtime: python
      start: python3 server.py
      port: "4020"
      route: /paid
      mode: container
```

Facilitator in container mode:

```yaml
name: x402-conformance
on:
  push:
    branches: [main]
  release:
    types: [published]
  schedule:
    - cron: "41 4 * * 2"
  workflow_dispatch:
jobs:
  x402:
    permissions:
      contents: read
      id-token: write
      attestations: write
    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2
    with:
      row: example--example-pay
      consent: listing,data_license,testnet_only,badge
      path: .
      type: facilitator
      runtime: node
      start: node server.js
      port: "4020"
      mode: container
```

Deployed service in url mode (unpaid requests only, mainnet allowed):

```yaml
name: x402-conformance
on:
  push:
    branches: [main]
  release:
    types: [published]
  schedule:
    - cron: "41 4 * * 2"
  workflow_dispatch:
jobs:
  x402:
    permissions:
      contents: read
      id-token: write
      attestations: write
    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v2
    with:
      row: example--example-pay
      consent: listing,data_license,testnet_only,badge,unpaid_live
      mode: url
      url: https://your.service/paid
```

Replace `example--example-pay` with your own row name: `<owner>--<repo>` in lower case, the name the discovery looks for (a
project listed through the form keeps that row's name). Then edit the start command, port or URL for your project.

## Step 2: add the repository topic

Add the topic `x402-conformance` to your public GitHub repository. The discovery bot searches that topic hourly and
proposes a row when your newest completed run passes every check it ran.

## Step 3: push

Push the workflow file. The run signs `run.json`; the matrix lists you once it passes. If you prefer the fallback
route, open the [Add or update my row](https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml)
form. A project with the topic and no passing run is never listed.

## What is checked

- **Container mode** grades the graded suite for your server (`P1-P7`, `P9`, `P10`, `R16a`, `R24`) or facilitator
  (`S0-S4`), on loopback with testnet ids only.
- **url mode** grades `P1-P7`, `P9`, `P10` with unpaid requests only, at most eight requests at least 5 s apart, and
  `R16a` only when consented; `R24` is not run in url mode. Mainnet ids are allowed only in url mode.

## What is never done

- No payment is made, no key is used and no secret is read.
- url mode never contacts any host other than your own URL, and follows no redirect.
- Failures are never shown in the matrix or on badges; full results go to you privately and the bot writes nothing.

## How to leave

Remove the repository topic, or open a withdraw issue. Removal is a pull request under the same 24-hour hold.

## Older routes

The two older templates still work: `docs/templates/x402-conformance.yml` (the vendor workflow) and
`docs/templates/x402-conformance-notify.yml` (the notify hook). Both start with the comment
`# Older route, still supported: see GET-LISTED.md`. In 1.8.0 and 2.0.0 that line had no
`#`, and GitHub refused the file; the code blocks of the get-listed page began with the word `yaml`. If you copied one of them,
put a `#` before that line, or take the word out.

## FAQ

**Can a mainnet-only service be listed?** Yes: use url mode, which sends unpaid requests only and never pays or signs.

**What if my project lives in a monorepo?** Set the workflow's `path` input to the directory of your project.

**Can a private repository be listed?** No; listing needs a public repository and public run records.

**What if GitHub turns off my scheduled workflow after 60 days without activity?** Your row stays listed, tested with
its last version; the matrix never removes a row for inactivity.

**Who can see a passing run's artifact and job summaries?** Anyone who can see the repository's runs; for a public
repository, its run artifacts and job summaries are public.

The generated version of this page is at
[atsp-protocol.github.io/x402-conformance/get-listed/](https://atsp-protocol.github.io/x402-conformance/get-listed/).
