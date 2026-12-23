# The hosted server's adoption plan, read once

`tools/hosted_plan_probe.py --live --go` writes one record here after the deploy that brings `x402_adoption_plan` to the hosted
server: the tools it lists, the version it gives, and the sha256 of the steps it handed out for the path `ci`.
`--verify-record FILE` holds a record against `agent/adopt.json` at that version. There is no record yet.
