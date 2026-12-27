# Security policy

This project is maintained, and security reports are triaged, by Ryan Gillespie ([@mgillr](https://github.com/mgillr)), Optitransfer.

## Reporting a vulnerability
Please use GitHub private vulnerability reporting: **Security → Report a vulnerability**
(https://github.com/atsp-protocol/x402-conformance/security/advisories/new). Do not open a public issue for a
vulnerability, and please do not report one by email.

I acknowledge reports within 7 days. Supported version: the latest `main` and the latest tag.

## Findings about third-party facilitators
When this suite finds a failing safety check in someone else's facilitator, I report it to that operator privately
first. For a security finding, I publish only after a fix or 90 days after the report, whichever comes first. The
conformance matrix never publishes a failing check. A matrix row shows only a run that passed every check it ran
([docs/MATRIX.md](docs/MATRIX.md)). Without that operator's permission, the live and resource modes send a third party
only GET requests, and that is tested: `GET /supported` (S0 to S4); one unpaid GET of each paid URL (P1 to P7); with
`--well-known`, one GET of each origin's `/.well-known/x402` (P10); and with `--malformed-header`, twelve more unpaid
GETs of the paid URL (R24). The resource-server probe sends paid requests, and with `--by-method` a `POST`, to the URL
you give it, and nothing checks who runs that server, so point it only at a server you run, with its facilitator URL
set to the double. The devnet runner refuses a facilitator that is not on loopback unless `--operator-permission`
names the operator's written permission.

## Your own code, given to me under an agreement
If you gave me your code under a written agreement, I publish nothing about faults in it without your written yes, whether you mend them or not. If you don't mend them, I don't list you and never say that you passed. A fault in software that others use goes to its makers first, by the rule above. The kind of fault may become a public check after 90 days, with nothing that points to you. This holds unless the law obliges me to say more.

## What the suite will not do
It holds no keys of yours and never pays on mainnet. Live mode is GET-only; resource mode and the server probes send GET by default, and send an unpaid POST to a host off loopback only with `--operator-permission`, the operator's written permission (the library's `operatorPermission` or `operator_permission`), and never a payment or a signature with it. Both are tested, in the CLIs and the library. The devnet runner signs devnet payments in a throwaway test token with throwaway keypairs from a directory outside the repository (`X402C_KEYS`), and the paid probes sign their test payments with throwaway keys made in memory for the run, which hold nothing, and only on test networks.
