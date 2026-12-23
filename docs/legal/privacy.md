# Privacy

Last updated: 23 December 2026

x402 Conformance is run by Optitransfer (Ryan Gillespie). This page covers the project site, the hosted checks at
mcp.x402conformance.dev and range.x402conformance.dev, and the private assessments we run by arrangement.

The open-source suite you run on your own machine or in your own CI sends us nothing, unless you switch on the hosted
payment monitor in your own server.

## The hosted checks

**What you send.** The URL you ask us to check or, if you ask for an anonymised case, the report you give us. We make
the request the tool describes to that URL and return the result to you.

**What we keep.** We do not store the URL or the result. When the target answers with a payment request, the result may
be held in our edge cache for up to 60 seconds, so a repeat of the same check is answered without a second request to
the target. Errors and refusals are never cached.

**Your address.** Your IP address is used in memory to keep any one caller inside the rate limit. It is not written to
a log or a file by our code, and it is gone from memory at the latest when the service restarts. Cloudflare, which
hosts the service, processes requests on our behalf and keeps its own short-lived operational logs.

**The site you check.** While checks of a site run or wait their turn, we hold its host name in memory, so that it never gets too many
requests at once. It is not written to a log, and it is gone when the last of those checks is done.

**Usage counts.** We count checks run, MCP sessions, tool calls by tool name, Range hits and cache hits. A count holds
no URL, no address and no identity.

**The payment monitor.** If you switch it on, your server sends us counts: for each network and scheme, how many
settlements succeeded, were refused or had no clear answer, with a reason from a fixed list. No payer, recipient,
amount, transaction or URL is in them. We keep them by the hour for 35 days under an id made from your key, and show
them only to whoever has the key. You can delete them at any time with the same key.

**Stamps.** When you ask for a stamp we keep its id, the address it is for, your repository and the dates.

**Sign-in.** The hosted checks work without an account. If sign-in is switched on and you choose to use it, you sign in
with GitHub and we read your GitHub login and numeric id, and the scope of the token (read only). We keep nothing: the
GitHub token is used once and dropped, and the access we hand back expires after one hour. No token outlives the
session, and no token, code or secret is written to a log.

**Payments.** The paid assessment runs on test networks only (Base Sepolia and Solana devnet), with test funds. A
payment is settled by the payment facilitator, and the paying address is public on that test network.
While a paid run waits or runs, and for ten minutes after we last asked for its payment to be settled, we hold in
memory a keyed hash of the payment, the id of its run (the request id that our answers carry) and whether it is
running, settled or of unknown outcome. If you send the same payment again because the answer did not reach you, we
also hold a code for one free run. We do not hold the payment, your paying address, the URL or the result with it. None
of this is written to a log or a file, and it is gone after those ten minutes, or earlier when the service restarts.

## Private assessments

When you ask us by e-mail to run the suite against your service, we keep the request log and the responses from the
run for 90 days after we send your report, then delete them. You can ask us to delete them, and our copy of the
report, at any time before that. Nothing is shared or published. A public listing is added only if you say yes in
writing, and it contains your project name, the routes checked and the date, never the results.

## The project site

The site is hosted on GitHub Pages. It sets no cookies and loads nothing from third-party sites. Its stats page reads
live totals from our own hosted service at mcp.x402conformance.dev. GitHub keeps its own server logs.

## Your choices

Ask us what we hold about you, ask for a copy, or ask us to delete it. Write to the address on the support page.

## Changes

When this page changes, the date at the top changes with it.
