# Releases

Every release of x402-conformance, with what it added and where it is published. [CHANGELOG.md](../CHANGELOG.md) has
the full entry for each change. A release is tagged only from a commit whose pin rehearsal is green
(`python3 tools/pin_suite.py --rehearse X.Y.Z`). [RELEASES.md](../RELEASES.md) at the repository root is the same history as one table,
and [COVERAGE.md](COVERAGE.md) is what the suite covers today; this page is the narrative per release. Each GitHub release carries
`RELEASE-SUMS-<tag>.json`, the SHA-256 of every published artefact, and `RELEASE-SUMS-<tag>.dsse.json`, that manifest
signed with my owner key (`guard/owner.pub`). A release is complete when `python3 tools/release_verify.py <tag> --sums FILE`, run on
what the registries serve, ends with 0. Release tags from v1.4.0 on are signed with my SSH release key, and the
`v1` tag always points at the latest 1.x release.

Each package names the commit it was built from (XC-387). npm writes it by itself when it packs. The Python package needs
one command first, from a clean checkout of the release tag:

    python3 tools/source_commit.py      # writes the commit, refuses a tree with uncommitted changes
    python3 -m build

The project site shows the latest release tag, and the branch main below `/main/` (XC-480). A row of the matrix goes out with its
merge. A fix text that was wrong for the latest release goes out with its merge too: correct it in [FIXES.md](FIXES.md), then

    python3 tools/pages_match_release.py --correct R18 --day 2026-12-24      # the check and the day of the correction

which writes that text into `docs/corrections.json`. A new command, option, Action input or check carries the words "from the next
release" where a page names it, and the pull request that sets the next version takes them away; `--check` finds both in CI.

From 2.3.0 on a release says against which x402 specification it was read. The snapshot under `docs/spec-snapshots/` has to be the head of
upstream's main at most 14 days before the release's day; when it isn't, it is moved and the difference is read first. Then, right after the look:

    gh api repos/x402-foundation/x402/commits/main > main.json
    python3 tools/spec_read.py --record X.Y.Z --answer main.json --seen 2026-12-29T10:00:00Z      # when you asked, in UTC

It writes `evidence/spec-read/X.Y.Z.json`: the commit with GitHub's answer, the checks whose quoted text changed since the release before, and how
many binding lines got which word. The release's section on this page links that file and names the commit.
`python3 tools/spec_read.py --releases --from 2.3.0 --max-age 14` asks for all of it, and the tests run it. A rule that upstream states without
MUST, SHALL, REQUIRED or SHOULD isn't caught.

When a release's package can send the monitor a reason that the last release didn't know, the hosted receiver is deployed first, before the
package is published: a receiver that doesn't know a reason refuses the whole report that holds it, and those counts are not taken.
`python3 -m unittest tests.test_monitor_reasons` holds the two lists against each other and against section 9 of the specification.

The npm MCP package is published with `npm run release` in `ts/mcp`, after `x402-conformance-svm`. In this repository it
depends on the core package by path (`file:..`), which no registry can serve, so the release command publishes a packed
copy that names the released range and then installs it from the registry in an empty folder. `npm publish` in that
folder is refused. 1.6.0 was published without that step and cannot be installed. `x402-conformance-mcp` 1.6.1
(2026-11-11) replaces it on npm, and 1.6.0 is deprecated there. 1.6.1 is a release of that package alone, from the
signed tag `mcp-v1.6.1` (the `v1.6.0` commit plus the publish scripts), with its own GitHub release. The Python package,
`x402-conformance-svm`, the image and the Action stayed at 1.6.0 and `v1.6.0` the latest release of the suite until
1.7.0, the next release of the suite after 1.6.1.

| release | published | tag commit | PyPI `x402-conformance` | npm `x402-conformance-svm` | npm `x402-conformance-mcp` | GHCR image |
|---|---|---|---|---|---|---|
| [2.2.1](#221) | 2026-12-28 | the `v2.2.1` tag | 2.2.1 | 2.2.1 | 2.2.1 | `2.2.1`, `2`, `latest` |
| [2.2.0](#220) | 2026-12-27 | the `v2.2.0` tag | 2.2.0 | 2.2.0 | 2.2.0 | `2.2.0` |
| [2.1.0](#210) | 2026-12-24 | the `v2.1.0` tag | 2.1.0 | 2.1.0 | 2.1.0 | `2.1.0` |
| [2.0.0](#200) | 2026-12-22 | the `v2.0.0` tag | 2.0.0 | 2.0.0 | 2.0.0 | `2.0.0` |
| [1.8.0](#180) | 2026-12-19 | the `v1.8.0` tag | 1.8.0 | 1.8.0 | 1.8.0 | `1.8.0`, `1` |
| [1.7.2](#172) | 2026-12-16 | the `v1.7.2` tag | 1.7.2 | 1.7.2 | 1.7.2 | `1.7.2` |
| [1.7.1](#171) | 2026-12-15 | the `v1.7.1` tag | 1.7.1 | 1.7.1 | 1.7.1 | `1.7.1` |
| [1.7.0](#170) | 2026-12-12 | the `v1.7.0` tag | 1.7.0 | 1.7.0 | 1.7.0 | `1.7.0` |
| [1.6.0](#160) | 2026-10-24 | the `v1.6.0` tag | 1.6.0 | 1.6.0 | 1.6.1 (1.6.0 deprecated) | `1.6.0` |
| [1.5.0](#150) | 2026-10-23 | the `v1.5.0` tag | 1.5.0 | 1.5.0 | 1.5.0 | `1.5.0` |
| [1.4.0](#140) | 2026-10-23 | `aee0f84a` | 1.4.0 | 1.4.0 | 1.4.0 | `1.4.0` |
| [1.3.1](#131) | 2026-10-21 | `a2da1a19` | 1.3.1 (superseded) | 1.3.1 (deprecated) | | |
| [1.3.0](#130) | 2026-10-21 | `74b7d7cd` | 1.3.0 (superseded) | 1.3.0 (deprecated) | | |
| [1.2.1](#121) | 2026-10-20 | `98731e3e` | 1.2.1 | 1.2.1 | | |
| [1.2.0](#120) | 2026-10-20 | `375333e2` | | | | |
| [1.1.0](#110) | 2026-10-20 | `eb315ee2` | | | | |
| [1.0.1](#101) | 2026-10-20 | `4e1186d0` | | | | |
| [1.0.0](#100) | 2026-10-20 | `884c73e4` | | | | |
| [0.1.0](#010) | 2026-10-20 | `78c3cf72` | | | | |

Releases before 1.2.1 were GitHub releases only; 1.2.1 was the first on PyPI and npm, 1.4.0 the first with the MCP
package and the container image. The GitHub Action is listed on the Marketplace as
[x402 Conformance](https://github.com/marketplace/actions/x402-conformance); the floating `v1` tag of that action
runs the latest 1.x release.

## 2.2.1

Published 2026-12-28. A patch release of the 2 line with no new check (the 161 check ids of 2.2.0). `v2` moves to it; the old `v2` tag keeps a name of its own,
`kept-v2-at-2.2.0`; `v1` stays on 1.8.0. It closes the release task XC-591.

- **C2 failed a sound client.** With one broken price in a seller's list, the stock x402 client ends the whole call and signs nothing, unless its spend controls name the token. C2 puts such offers
  beside the route's own on purpose, and called that an offer ignored. A client that signs nothing is asked once more without them now, and that call decides; the result says so in `note` (XC-154). If
  1.7.1 to 2.2.0 gave your client a red C2 with "a payable offer within policy was ignored" and an invalid amount in `client_error`, run it again.
- It still fails a client that signs a broken price, another network or a price over its maximum, and one that signs nothing in either call.
- [KNOWN-FAULTS.md](KNOWN-FAULTS.md) has this fault, and no longer names `probe --retry` as a place of K96.

CHANGELOG.md's 2.2.1 section lists every change.
[Lessons](LESSONS.md): L60 to L60: a control has to be the thing as people get it.

## 2.2.0

Published 2026-12-27. A minor release of the 2 line: no option is removed, and `v2` moves to it. The old `v2` tag keeps a name of its
own, `kept-v2-at-2.1.0`; `v1` stays on 1.8.0. It closes the release task XC-459.

- **New checks that widely used software does not pass, said first.** C14, for a buyer's program that is ended as its payment arrives and started again: the stock x402 client keeps nothing over a restart and
  fails it, as it fails C4. No clause asks it to: C14 is hardening. R18 warns, and fails nothing, when a payment that went through comes again and gets a new offer: a shop on the stock middleware gets that warning. The
  behaviour is discussed in public (x402-foundation/x402 issues 3438, 4253 and 4293).
- **If you copied an example of ours, take the new file.** Most made a new offer to a buyer whose payment may have gone through, some charged twice for one purchase, and they were paid at an address that was not yours. A shop that
  sells takes `examples/payment-record`; a program that buys, `examples/buyer`. What we had wrong, how it was found and what holds it now stands in [LESSONS.md](LESSONS.md).
- **48 new checks in all.** For shops: R36, R37, R40 to R55, R11h and R11i, and U4 and B4 for `upto` and `batch-settlement`. For buyers' programs: C13 to C19 and C21 to C27. For payment services: F24 and F43 to F49. For paid tools
  and wallets: X3 to X6. Most of them only warn, and none decides a listing until the pin moves. Many ask for a fault that somebody has published, and each page names the record. The [changelog](../CHANGELOG.md) says what each asks.
- **An error is no word.** Many checks took a 5xx, a limit or silence for a refusal, and passed a shop on it, or failed a sound shop for one lost answer. They say `unsupported` now and name the step (XC-588). Where the first request without a
  payment gets such an answer, the run ends with 2. What was charged is judged first: a second charge, or goods for nothing, fails behind any status.
- **Versions.** The suite and the examples to copy stand on `@x402/*` 2.35.0, x402 2.32.0 for Python and the Go module v2 2.35.0.

- **Some of our advice was wrong; if you followed it, please change it.** For F20: count the payment's window from now, not from
  `validAfter`, or you refuse the stock client (XC-448). For R14 and R18: "duplicate", or a nonce that is already used, is not "paid". It says that the payment was seen
  before, not that anybody was paid, so don't serve on it; look for the transfer to your address (XC-458). If you copied
  `ts/example/hardened-server.ts`, take the new one, with `ts/example/find-transfer.ts`, `ts/example/payment-file.ts` and `ts/example/pay-to.ts` beside it. That file also took a settlement as final
  when the answer said success and named no transaction, or another network than the offer's (XC-496); and it forgot every payment at a restart. It keeps its
  record in a file now, and a shop that restarts knows what it asked `/settle` for (XC-487). If you copied `find-transfer.ts`: its look-up can answer `"never"`, which is no transaction.
  R3, R9, R12, R20d, R27 and X2 could have a buyer pay twice when the money had moved and only the answer of `/settle` was lost: once `/settle` was
  asked and gave no answer or said "pending", name the payment, keep it open and make no new offer (XC-458). The hardened example does so
  over a restart too, by the file it keeps.
- **False alarms of ours are gone**: R14, R15, R18, F14a and F16 could fail sound software (XC-451), and R18 failed a shop that answers 409 and names
  the payment (XC-458). C11 told a buyer that sent ONE signed payment three times that it had paid three times; it counts the payments signed
  now, and names the requests beside them (XC-495). A check said `unsupported`, and the run `complete: false`, for what a shop's own answer
  shows it does not offer: the payment-identifier extension, an upfront or escrow flow, Permit2, GET on a route that is paid by POST. Each is
  `not_applicable` now, and the run is no less complete for it (XC-497). If one of them failed you, run it again. R15 is deprecated, and R36 takes its place; a program that reads
  `failed_call.by_check` finds R36 beside R15; R15 stays in it and is always `not_tested`.
- **One exit code changes** (XC-461). A run in which no check ended as pass or fail ends with 2 and says NOTHING WAS GRADED; before it was 0
  at an address that answers 404, and at a shop that offers a main network alone. A failure goes first (1), then 3 where
  `--fail-on-unsupported` was given, then this 2.
- **A warning is seen** (XC-483). Each warning of a run stands in a line of its own on stderr before the closing line (`WARNING P4: ...`),
  the report names them in `warnings` at its top, and while one stands the closing line counts it and offers no badge. Until now the
  last lines said "All checks passed. Add the badge" beside a warning. No verdict and no exit code changes by it.
- **More is graded strictly**, so a run that passed can fail or warn, rightly: C2, F2 and F20 (XC-448), F21 (XC-454), C6 (XC-455), and warnings of
  P10 and P4 (XC-439). R35, R12 and R13 no longer pass a racy shop by chance: until now the copies met in a shop's gap only when they
  happened to, and a pass of R35 by an older version is no proof (XC-467). R1 holds the settlement against the payment it sent: a shop that
  asks `/verify`, serves and never settles was green (XC-484). F15 sends what ended a service: no payment at all, an empty authorization
  and a request that is cut off in the middle, and after each it asks the service a sound question; a sound service that paces
  `/supported` reads "not run", with what to do, where 2.1.0 said pass (XC-476). X2 no longer passes a paid tool whose call ran into the wait without any answer
  in a fault case, and tells when a tool offers to be paid again after a settlement without a clear yes (XC-499).
- Four of the new checks by name. R36: a call that ends in a server error is not charged (XC-451). R37: a route's own terms hold, whatever the buyer writes into the
  payment (XC-453). F24: what the payer signed is the offer (XC-454). C13: a client that loses only the answer doesn't pay twice (XC-438).
- **A case that you shared with an older version can hold more than the suite's own words.** Please look at it again (XC-445).
- `x402conf facilitator` checks a payment service on its owner's own machine, with a stand-in for the chain and no payment (XC-457).
- `x402conf-svm probe --method POST --body FILE` for a paid route that takes POST alone (XC-434), and a payment record to copy, for Express and for
  FastAPI (XC-449).
- A row of the matrix belongs to a repository by its number as well as by its name (XC-446).

CHANGELOG.md's 2.2.0 section lists every change.
[Lessons](LESSONS.md): L1 to L59: what this suite got wrong, who could lose by it, and the test that holds it now.
[The known faults of each release](KNOWN-FAULTS.md): what an earlier release says that isn't so, by its lines.

## 2.1.0

Published 2026-12-24. A minor release of the 2 line: no option is removed, and `v2` moves to it. The old `v2` tag keeps a name of its
own, `kept-v2-at-2.0.0`; `v1` stays on 1.8.0. It closes the release task XC-440.

- **One exit code changes** (XC-431). A run in which no address gave an answer ends with 2, "could not be graded". Before it was 0, or 1
  with `--fail-on-error`; with that option one silent address among several is enough for the 2. Any HTTP status is an answer
  and is graded as before.
- **Three things are graded more strictly**, each a fault that 2.0.0 let pass: an entry of a facilitator's `kinds` that is no kind (S1,
  XC-258), an amount with a leading zero (P4, XC-264), and a header, a V1 body or a manifest with a bare `Infinity` or `NaN`, or
  `x402Version: true`, in the Python command (XC-425).
- **Seven false alarms of ours are gone**: S3 (XC-261), F7 to F9 (XC-263), R2 and R28 (XC-398), R27 (XC-424), P12 (XC-426), the client checks
  behind our own relay (XC-429) and R30 (XC-437). If one of them failed or warned you, run it again.
- Five new checks. C12: a client that holds the terms it was given pays no others (XC-422). P17: what a seller advertises, held against what
  its server answers (XC-406). R20d: a payment whose first try never reached the settlement is still good (XC-408). R33: an order that
  the seller refuses is not charged in silence (XC-403). R35 takes the place of R28 and accepts a copy that gets the stored answer
  (XC-398). C12 and P17 run only when you give them your terms or your list, R20d and R33 are warnings, and none decides a listing.
- C4 grades a client: `x402conf-svm client --start "<command>"` ends it after it has paid and starts it again (XC-416, XC-392).
- A check that had nothing to look at is not counted as passed (XC-433, XC-171).
- New commands: `x402conf watch` for a project's own paid URL (XC-379), `x402conf ci-file` from a report to a workflow (XC-375),
  `x402conf evidence verify` for a report somebody was given (XC-387, XC-396), and one file on Node alone that checks a result without the suite
  (XC-397).
- Two package exports for sellers: `x402-conformance-svm/stamp`, a small signed statement about one passing run (XC-399), and
  `x402-conformance-svm/monitor`, which counts how a seller's own payments end (XC-400, XC-401). No stamp has been issued.
- Our own advice on a payment that may have settled was incomplete: R8, R18, R20b and R23 in [FIXES.md](FIXES.md) say now when it is over,
  and that no new offer goes out before (XC-442).
- A row of the matrix that waits its 24 hours no longer has to start again because another row landed first (XC-435).
- Nobody can pay for a listing, a badge or a pass, and the pages say so (XC-409). A paid run that gets no answer costs nothing (XC-432).

CHANGELOG.md's 2.1.0 section lists every change.

## 2.0.0

Published 2026-12-22. A major release, because one default changes: a run in which nothing failed but a check could not
be graded (unsupported) now exits 0, names each such check in a warning, and the Action's `result` reads `incomplete`;
`--fail-on-unsupported` (the Action input `fail-on-unsupported`) keeps the old exit 3 (XC-294). So the release makes a
new major tag, `v2`, and leaves `v1` on 1.8.0: a project calling `@v1` keeps 1.8's behaviour until it moves to `@v2`, and
every snippet an adopter copies now names `@v2` (XC-297). It closes the release task XC-296.

- One convention for every subcommand of both CLIs: `--json`, `--list-checks` and `--timeout` (XC-294); the Action
  runs a prebuilt, pinned probe, so nothing is installed or compiled on the user's runner.
- The hosted Range and MCP surface on Cloudflare (XC-275, XC-279), their discovery files (XC-277), edge caching of
  answers that are the same for every caller (XC-290), the paid Full External
  Assessment on testnets (XC-281, XC-320) with a queue (XC-291).
- `GET /check?url=` on the hosted surface: the free P1-P7 check for callers that do not speak MCP, and `/openapi.json`,
  which describes every hosted HTTP route (XC-312).
- Usage counters for both hosted surfaces, as numbers only, with a public usage page (XC-315). Nothing you run on your
  own machine or in your own CI reports anything.
- The agent adoption path is tested end to end, from llms.txt to an open pull request that waits for the user (XC-329).
- The hosted service sends a target only unpaid GETs unless the target's own origin serves a permission record (XC-318),
  and reads at most 1 MiB of an answer (XC-317).
- An agent takes an adoption up to the opened pull request. The merge and the listing are the user's own acts, on any
  wording (XC-289); the agent index, llms.txt, AGENTS.md, the README and the skill name the hosted addresses (XC-305).
- Off unless the owner configures it: sign-in on the hosted MCP server for stores that require it (XC-309). An uptime
  check of both hosted surfaces is set to every 5 minutes and runs about every 30 (XC-314).
- Changelog entries are one file per change, assembled at release (XC-299); a square mark and its icon set (XC-307).
- F16 now passes only a refusal for a network reason (XC-255): a grading change for facilitators that refused the
  signed payment for another reason.
- The lean README with the earlier sections in docs/GUIDE.md (XC-292), the launch page (XC-295), client mode in the
  reusable workflow (XC-298) and the agent workflow's start command (XC-300). CHANGELOG.md's 2.0.0 section lists
  every change.
- Privacy, terms and support pages on the project site (XC-306).
- `agent/catalog.json` holds everything public about each check: the spec text, the fix, how it runs, what it needs and
  the results it can give (XC-324).
- Packages for three remote app stores, generated from one source (XC-310). None is submitted yet.
- A recorded walk, on loopback, of all 108 checks on the route each names, against a passing and a faulty build (XC-330).
  Two second routes were not walked: the devnet runner (F1 to F6) and the library function `runConformance` (R0 to R10).
- The weekly release check no longer takes away a listed project's verified tier (XC-331).
- Many agents behind one address are no longer turned away: the hosted server refuses a client only past 600 requests
  a minute, and tells it when to try again (XC-313). It runs at most two checks against one site at a time, and more of
  them wait their turn (XC-341). A cached MCP answer can be read by a browser, like a fresh one (XC-343).
- The suite's TypeScript packages are on `@x402/*` 2.34.0. In the implementation matrix the 2.28.0 rows stay on 2.28.0,
  and 2.34.0 has rows of its own (XC-316).
- Adoption begins with CI only: the plain Action with `contents: read`; a public listing is a second pull request, only if
  you want one (XC-332). The listing examples carry the permissions the called workflow needs, which were missing since
  1.8.0, and `docs/MATRIX.md` names `@v2` (XC-342). The hourly discovery of listing runs works; before, it proposed no
  row (XC-344).
- `--list-checks` names exactly the checks a command grades, and the catalogue names `probe --full` for its eight checks
  (XC-335). `x402conf resource --well-known-url` reads a manifest that is not at the root of the host (XC-337).
  `x402conf-svm probe --port 0` never puts its facilitator double on the resource's own port (XC-334).
- A hardened example server, `ts/example/hardened-server.ts`, passes every check of `probe --full` on both testnets; the
  stock example names the five it fails (XC-340).
- `.mcp.json` and `gemini-extension.json` at the root of the repository, generated like the store packages (XC-339).
  `openapi.json` describes the sign-in routes too, and three texts say exactly what holds (XC-338).
- The weekly matrix run keeps the tier of a row the owner added, and goes on at a row without a contact (XC-336). CI runs
  the Python suite in shards, each with its own build (XC-333).
- Nine new checks: P11 and P12 on the body and the time of a 402 (XC-346), P13 on a bazaar declaration (XC-347), P14
  on the request a route is declared to take (XC-348), P15 on the signing name and version an EVM offer states for its
  token (XC-353), F3a on the reason a refused second settlement carries (XC-349), C10 and C11 for clients (XC-350), and
  R32 for a page in a browser (XC-351). A check added after 1.8.0 decides no listing by itself (XC-345). Two of the nine
  fail as errors, so a run that was green can turn red: C10, for a client that drops or changes an extension it was
  offered, and P15, for an offer that states another signing name or version than its token contract holds. The other
  seven fail as warnings.
- `x402conf-svm live` reports a 402 whose headers are larger than Node reads under P6, where it ended with a stack
  trace (XC-352).
- The matrix page's list of checks under a listed project says what the project's run recorded, and no line of it reads
  fail or warn (XC-354).
- Every page of the release names the new major in each form it is written in: the Action, the workflow, the Docker
  image, the tag alone and a file read at a tag (XC-342).
- One live run of 100 simulated agents on the hosted surface: every agent completed, with no 5xx and no busy answer
  (XC-304).

## 1.8.0

Published 2026-12-19. A minor release: ten new checks (F20 to F23, R11g, R27 to R31), so the catalogue holds 99 ids, and a
project can be listed from its own CI without a form. It closes the release task XC-218.

- Listing without a form (XC-211): a project adds the repository topic `x402-conformance` and runs the reusable
  workflow with every consent. The discovery bot finds it hourly, verifies its newest completed run on the default
  branch, and proposes the row by a pull request under the 24-hour hold. Freshness reads the same runs.
  [GET-LISTED.md](GET-LISTED.md) shows the three steps (XC-215); the matrix page has tabs, counts, drawers, search and
  filters (XC-214); a listed row's [ADOPTION.md](ADOPTION.md) entry is generated from the same signed run (XC-221).
- Never shamed: the README and the site home show no graded result for a project that is not listed (XC-220). A
  failing run's job summary names each failed check with its fix link, in the project's own repository only (XC-222).
- The agent adoption surface: [AGENTS.md](../AGENTS.md) and `agent/` describe, for an agent, how to run the checks and
  open a pull request that adds the CI workflow. The user's merge of that pull request is the one yes to a listing,
  and the agent never merges.
- Fixes:
  - url mode tries IPv4 before IPv6 and records a failed connect on the first request;
  - the badge line needs at least one check that passed;
  - the probe's results are never taken from an earlier run's `resource-server.json`;
  - a broken results file is named instead of ending in a traceback.
- Also: the system map (XC-223), the audit's code fixes (XC-224), refreshed lock files (XC-226), a compatibility test
  that keeps the 1.7.0 surface (XC-227), and reruns on each new release during the six free months (XC-228). The
  changes of note are in [CHANGELOG.md](../CHANGELOG.md#180-2026-12-19).

## 1.7.2

Published 2026-12-16. A patch release with no new check (the 89 check ids of 1.7.1): it carries the fix that lets no
answer of a server under test end or hold a run of the Python package or of url mode, and what landed on main since
1.7.1; it closes the release task XC-240.

- The fix: one 402 could end a run with a traceback and no verdicts (a `maxTimeoutSeconds` of 401 digits, an amount
  of 5000 digits, a body of 100000 open brackets), and an endpoint's own bazaar schema could keep P9 running for
  days. What a server sends is now graded and never raises: an amount is read as digits, JSON nested more than 200
  levels deep is an answer that does not decode, a regular expression from a server's schema is matched in a child
  process with a time limit, and the validator counts its steps. A limit never buys a pass: when a schema runs into
  one and nothing was established, P9 fails with a problem that says the suite could not check to the end.
  `tests/test_hostile_input.py` puts more than 17,000 hostile answers through `resource`, `live`, url mode, the
  unpaid facilitator run and the schema validator; every one of the 56 stored real schemas keeps its verdict.
- Listing: the row form asks for url mode's consent, so a service that runs only in production can ask for a
  url-mode row from the form (XC-229); a run signed through `@v1` before `v1` moves stays accepted for the 30 days
  after the next release is pinned, because the release keeps the old `v1` tag object under the name
  `kept-v1-at-<version>` and `tools/pin_suite.py` records it (XC-243).
- Also: the local test servers close their listening sockets, the Pages workflow builds and deploys in two jobs,
  documentation fixes, and more projects under Runs by arrangement in [ADOPTION.md](ADOPTION.md). The changes of
  note are in [CHANGELOG.md](../CHANGELOG.md#172-2026-12-16).

## 1.7.1

Published 2026-12-15. It adds four checks, C6, C7, C8 and R25 (89 check ids; 1.7.0 had 85), url mode and the listing
loop, fixes the three reported issues and ships what landed on main since 1.7.0; it closes the release task XC-208.

- New checks: C6, a client that reports a 402's price reports the offer's amount and network (XC-138); C7, after a
  paid request a redirect to another origin does not receive `PAYMENT-SIGNATURE` (XC-152); C8, the
  `PAYMENT-SIGNATURE` a client sends is base64-encoded JSON (XC-153); R25, a server that fails after the facilitator
  settled names the payment or serves (XC-148).
- Listing: a project that calls the reusable workflow at `@v1` or a release tag can be listed automatically, and a
  run at the previous release stays accepted for 30 days (XC-168, XC-210); `mode: url` lets a service that runs only
  in production, mainnet included, check its own deployed URL from its own CI with unpaid requests only (XC-212); a
  listed row shows the version and the date it was tested with (XC-213); the owner's manual add lists a project
  that agreed in writing, from a passing run on the owner's machine (XC-217).
- Fixes: P4 no longer fails an amount of zero written as the integer string `"0"`, in V2 or V1; it passes with a
  warning line, and the failure text for a malformed amount says what is expected (#198). `tools/merchant_rows.py`
  and `tests/test_merchant_rows.py`, which XC-92 named and which did not exist, are added: the passive, unpaid check of
  a merchant row that accepted, two paced GETs, `robots.txt` first (#177, XC-92). `tools/interdeps.py --docs` compares
  the criterion and artefact cells of every `docs/VV.md` row with the signed contract, and `--docs --fix` rewrites
  them (#180).
- Existing checks: C2 grades V1 routes with two dual-field decoys (XC-144) and a client declared to have no
  per-payment maximum (XC-139); R16a warns when a route's GET and HEAD 402 answers describe different paid calls
  (XC-146); P1 warns when a paid https route sends no Strict-Transport-Security (XC-147); P4's detail keeps the amount
  and asset of each failing offer (XC-149); `x402conf live` writes S0 on a pass too (XC-132); each paced request
  records what came back (XC-134).
- Matrix: a facilitator kind of maintainer run, unpaid, with the operator's written permission (XC-171), and a client
  kind for client SDKs and wallets (XC-172); the suite pin is set to v1.7.0 and the acceptance-listing workflow calls
  that tag (XC-169). Every change is in [CHANGELOG.md](../CHANGELOG.md#171-2026-12-15).

## 1.7.0

Published 2026-12-12. Twenty-two checks added since 1.6.0 (P9, P10, F14a, F15, F16, C4, C5, R20c, R21, W1, W2, W3, D1,
G1, U1, U2, U3, B1, B2, B3, X1, X2), paid probes that sign real test payments with a throwaway key, no redirect
followed anywhere, the opt-in two-tier matrix, spec traceability and cross-SDK parity; it closes the release task
XC-164.

- Facilitator, offline: **F14a** an EIP-3009 signature over a domain without `chainId`, replayed from one network onto
  another, is rejected (XC-123); **F15** a non-object, empty or authorization-less `/verify` body is
  `invalid_payload`, never an HTTP 5xx, and **F16** a facilitator registered for one testnet rejects another testnet
  of the same family and catches a family wildcard (XC-58).
- Resource server, from code: **P9** a 402's bazaar discovery `info` validates against the schema shipped beside it
  and **P10** a host's `/.well-known/x402` manifest lists the paid URL, only HTTPS URLs on its own host and terms a
  live offer matches (XC-85); **R20c** a same-id re-signed retry is refused or answered with the original result
  (XC-38); **R21** a payment a third party settled first is not served (settlement preemption, XC-34); **W1**, **W2**
  and **W3** the sign-in-with-x server rules: another site's message, a replayed message and a stale or future one are
  refused (XC-37); **D1** a facilitator's discovery endpoints have the V2 shapes and **G1** an unpaid A2A
  `message/send` asks for the same `accepts` as the HTTP route's 402 (XC-36); **U1**, **U2** and **U3** for the `upto`
  scheme and **B1**, **B2** and **B3** for `batch-settlement` (XC-35).
- MCP: **X1** a paid tool's payment-required result and **X2** the R0 to R10 faults on a paid tool call, whose result
  comes back only on a final, first-time settle (XC-33), and `x402conf-svm mcp`, one paced unpaid `tools/call` of a
  live paid tool graded X1 and the offer checks (XC-89).
- Client: **C4** a client that resumes a settled job reuses that result and does not sign again (XC-58; in this release a
  model in the suite's own tests, and no check of a client); **C5** a
  payment-required answer is never delivered as content (XC-131); C2 and C3 are not applicable, shown as N/A in every
  report, for a client declared not to sign (XC-87).
- Changes to existing checks: R16a passes an unpaid HEAD refused with 405 (XC-86); R24 sends twelve malformed header
  values (XC-90) and the help text counts them from the list it sends (XC-130); R16a and R24 run in the tier-1 queue
  (XC-110); P1 keeps the evidence of a non-402 answer (XC-128) and does not fail a route that is not a paid route at
  this time (XC-129); P4 warns on a decimal amount on a network the pinned spec has no scheme document for (XC-135)
  and grades XRPL amounts by the XRPL scheme (XC-143); P6's basis names aiohttp's 8190-byte header field limit
  (XC-155); payment-identifier checks are not graded on a route that does not declare the extension (XC-136) and the
  paid probes echo a declared extension with its schema (XC-150); R18 counts a transaction carried in
  `PAYMENT-RESPONSE` (XC-137) and fails a settled payment that is never served (XC-141); R2 to R9 record the
  facilitator calls of each case and grade a fault the server never reached as unsupported (XC-140); S5, shipped in
  1.5.0, is signed as XC-47.
- Live targets: requests to a host off loopback are paced, with `--min-interval` and `--max-requests` and one log line
  per request (XC-88); no request follows a redirect, in the pacers (XC-142) or in any probe, client check or the
  devnet runner (XC-156); the paid probes sign a real EIP-3009 authorization with a per-run throwaway key that holds
  nothing, and off loopback they need the operator's written permission (XC-157); the facilitator double answers an
  eip155 settlement with a 32-byte transaction hash (XC-158). The server probes and `x402conf resource` can send a
  POST for a route paid on POST only, and any unpaid request other than GET to a host off loopback needs the
  operator's permission; that work (XC-145) ships here and its task stays open.
- Matrix and adoption: matrix rows carry an environment, passed out of run, the version and the run's evidence
  (XC-93); the Action's evidence mode and the 'Add or update my row' form (XC-94); the 'Tested with x402-conformance'
  badge, CC BY 4.0 for public results and `CITATION.cff` (XC-95); the opt-in matrix, where only projects that accept
  are listed (XC-96); two tiers, External-verified from the run queue and Full suite from a signed attestation
  (XC-98); an offline CI job another repository can paste in (XC-83). The free run program (XC-97) ships here and its
  task stays open.
- Specification and governance: stable check ids and `GOVERNANCE.md` (XC-53); normative ids anchored to pinned
  upstream spec lines with a drift report (XC-55); the cross-SDK parity oracle, one vector set against the official
  TypeScript, Python and Go libraries offline (XC-56); every check classified as normative or hardening (XC-82);
  extension checks for gas sponsoring, offer-and-receipt, builder-code, HTTP message signatures and auth hints
  (XC-75).
- Verification: the vv job runs in shards whose receipts merge into one strict verdict (XC-125); the live pacing test
  derives its request count (XC-124); verifiers that run named TypeScript tests pass only when each named test ran and
  passed (XC-151); a run on main is never cancelled by the next merge (XC-159). Shards balanced by measured cost
  (XC-126) ship here and that task stays open.
- `x402conf-svm probe` exits 1 when a check failed, even when others are unsupported (it exited 3).
  `x402-conformance-svm` now depends on `@noble/curves` and `@noble/hashes` to sign the probes' payments. Every change
  is in [CHANGELOG.md](../CHANGELOG.md#170-2026-12-12).

## 1.6.0

Published 2026-10-24. Five checks added since 1.5.0 (R17, R18, R19, F13, F14), the adoption track (framework
quickstarts, docs examples run by CI, the implementation and compatibility matrices) and the published mutation matrix;
it closes the release task XC-48.

- Resource server, from code: **R17** a shared cache in front of the paid route never serves the paid content to an
  unpaid request (`probeCacheLeak`), **R18** a pending, late or unanswered settlement never serves before the payment is
  final and serves once after it (`probePending`), **R19** an `upfront` or `escrow` offer settles before the resource
  executes and an unsupported flow is rejected (`probeFlows`). Contract task XC-18.
- Facilitator, offline: **F13** a payment in a different asset at the quoted amount and recipient is rejected (asset
  substitution), **F14** a payment authorized for another network is rejected even when amount, recipient and asset
  match (facilitator-layer network substitution). F14 does not test a cross-chain replay of the signature itself; that
  needs a live devnet run. Contract tasks XC-49 and XC-50, signed with this release.
- Every new check has a control that passes and a faulty build it catches, and a fix section in [FIXES.md](FIXES.md).
- The implementation matrix (XC-19): `evidence/impl-matrix/` holds five probe runs of R0 to R10 against stock example
  servers at pinned SDK versions (Express 2.28.0 and 2.27.0, Hono 2.28.0, FastAPI and Flask on the Python SDK 2.25.0),
  each with its `run.json` and `SHA256SUMS`, rebuilt by `.github/workflows/impl-matrix.yml`.
- The compatibility matrix (XC-28): `tools/compat_matrix.py` generates [compat-matrix.json](compat-matrix.json) and the
  table in [MATRIX.md](MATRIX.md) from those runs; `--check` fails CI when either is stale or hand-edited, and a
  scheduled workflow rebuilds it.
- Framework quickstarts (XC-26): one minimal paid route each for Express, Hono, Next, FastAPI, Flask and Go gin under
  `examples/`, and `sh tools/quickstart.sh <framework>` from a clean checkout to a first R0 to R10 result in under 300
  s; CI runs all six.
- Docs examples run by CI (XC-27): `tools/doc_examples.py --run` runs or checks every example marked runnable in the
  README and the docs, so a broken example fails the build.
- The mutation matrix and the false-positive register (XC-29): `tools/mutation_matrix.py` publishes
  `docs/site/mutation-matrix.json`, every check against every faulty build, and fails CI when a check catches nothing;
  [FALSE-POSITIVES.md](FALSE-POSITIVES.md) records every reported false positive.
- XC-22 (the R20 corpus case) and XC-24 (the n-replica Lean models) are on XC-48's list and shipped in 1.5.0.
- Dependencies: every open Dependabot alert on the default branch is cleared, all in the example apps and the probe's
  lockfiles; the SDK pins do not change. `zod` is 4.6.6 in every Node lockfile.

## 1.5.0

Published 2026-10-23. Thirteen checks added since 1.4.0, the signed contract tasks for eight of them (XC-39 to XC-46),
and the docs-versus-code gate.

- Facilitator: **S5**, every kind `/supported` advertises gets a verdict from `/verify`, with the `advertise_unhandled`
  and `reasonless_invalid` faulty doubles. **F12**, `/verify` rejects an unsupported network or an asset that is not a
  token contract.
- Resource server, payment versus delivery: **R15** no settlement when the paid handler fails (`probeDelivery`),
  **R16** a paid `HEAD` is never settled (`probeHead`), **R16a** an unpaid `HEAD` gets the same 402 as `GET`
  (`probeUnpaidHead`), **R22** the paid response keeps the handler's 2xx status and headers (`probeStatus`), **R23** a
  client abort during settle is recoverable (`probeAbort`), **R24** a malformed payment header is a 4xx, never a 5xx
  (`probeMalformedHeader`).
- Resource server, concurrency: **R12** the same payment identifier in eight parallel requests settles once
  (`probeParallel`); **R13** the same identifier across two replicas settles once (`probeReplicas`).
- Clients: **C1** a client never hands a 402 to its caller as a success (`checkClientHandles402`), **C2** a client pays
  an offer within its own policy (`checkClientOfferPolicy`), **C3** a client offered V2 never falls back to V1
  (`checkClientKeepsV2`).
- Every new check has a control that passes and a faulty build it catches, on Solana devnet and Base Sepolia, and a
  fix section in [FIXES.md](FIXES.md).
- `tools/interdeps.py` generates [INTERDEPENDENCY.md](INTERDEPENDENCY.md): every contract task, check, component and
  edge; `--check` fails CI on a stale map, `--drift` on a doc that disagrees with the code, `--versions` on a version
  string that disagrees, and `--gate` fails a pull request that changes a component without updating or acknowledging
  its downstream docs, contracts and tests.
- Lean: `Replicas.lean` models n replicas and proves that a shared atomic check-and-set admits at most one grant while
  partitioned caches admit a double grant (XC-24).
- The R20 corpus case from a stock `@x402/express` server with no idempotency record, and `retry-server.ts` runs
  standalone (XC-22).
- Contract: XC-39 to XC-46 signed and claimed, XC-23 and XC-30 claimed, XC-31 amended so 1.5.0 ships the checks that are
  built, and XC-48 added for the 1.6.0 list; XC-22 and XC-24 from that list landed before the tag. XC-47 (S5) is
  proposed, unsigned.
- `RELEASES.md` (the release map) and `docs/COVERAGE.md`.
- Dev dependencies: vitest 4.1.12.

## 1.4.0

Published 2026-10-23 (the changelog entry is dated 2026-10-22, when the release commit landed). The binding release:
a trustworthy oracle, R11, R14, R20, the adoption track, the MCP package, the Docker image and the pytest plugin.

- **R11a to R11f**, payment-to-request binding on a real resource server (`probeBinding`): route, recipient, asset,
  network, method, query and encoded-path substitution, and SIWX access recorded for the route that was priced
  (upstream x402#3838). Probe flags `--cheap`, `--expensive`, `--by-method`, `--by-query`, `--param`, `--siwx-cheap`,
  `--siwx-expensive`; matching `binding-*` Action inputs.
- **R14**, a crash between a successful `/settle` and the response (`--crash`, Action `crash`), and **R20**, a client
  retry never pays twice (`--retry`, Action `retry`, `checkClientRetry`).
- **F5 extended** (`settlement_pending` carries the network), **F11** (`/verify` is read-only), **P6** (header size),
  **P7** (`extra.paymentFlow`), and F10 and F11 in the README and the Action.
- The oracle fails closed: strict atomic-unit amounts, `invalid_payload` and `invalid_payment_requirements` instead of
  exceptions, a `lenient_amounts` double caught by F1.
- Credibility gate: `spec.CATALOG` names each check's profile, spec basis, control and faulty build, and a test runs
  every fault. Results format `x402-conformance-evidence/2` with `profile`, `basis` and a `fix` link; one report format
  `x402-conformance.report/1` across the CLIs and test helpers, with a `via` field and no telemetry.
- Adoption: `npx -y x402-conformance-svm demo` and `x402conf demo` with `--fault`; the Action's sticky `pr-comment`;
  `badge.json` and the `badge` output; the shareable corpus (`--share`, `corpus/`); `docs/USING.md`;
  `x402-conformance-svm/testing` (`runConformance`, vitest and jest matchers, `assertX402Conformance`, `saveReport`);
  `x402conf-svm resource --url` for P1 to P7 in Node; a stock `@x402/hono` example.
- New packages: `x402-conformance-mcp` (seven MCP tools over stdio, plus Vercel AI SDK and LangChain tools), the
  `ghcr.io/atsp-protocol/x402-conformance` image with a GitLab CI template, and the pytest plugin (`x402` fixture,
  `--x402-report-dir`, `--x402-share`) with the FastAPI example.
- Contract: the v1.5 addendum XC-22 to XC-37 signed; the interdependency map proposed (XC-23).

## 1.3.1

Published 2026-10-21. XC-08, cross-request payment replay: the reference verifier records the requirements hash each
transaction was verified under and refuses the same transaction against a different set (amount escalation, recipient
and resource substitution), failing closed on malformed requirements. Check **F10** with the `cross_request_replay`
fault and nine tests; SPEC.md separates settlement validity, requirement validity, authorisation and replay prevention.
Superseded by 1.4.0 on PyPI and deprecated on npm.

## 1.3.0

Published 2026-10-21. Fixes from an end-to-end review of 1.2.1, plus the EVM probe and 402 validation.

- Fixed: R3 no longer fails correct servers (the double never answers; 60 s deadline); the Action fails closed; S1 is
  version-aware; S4 splits errors from warnings; S0 is a real check; the Action runs on a pinned Node 24.
- Added: **Base Sepolia** (`eip155:84532`) next to Solana devnet, with `unsupported` as exit code 3; **R10**, the served
  response carries `PAYMENT-RESPONSE`; `x402conf resource URL...` and the Action's `resources` input (**P1 to P5** on any
  paid URL); facilitator credentials from the environment; `--version`; `--fail-on-error`; a stock `@x402/express`
  example; the README quickstart, badge and results; issue forms.
- Changed: documented exit codes match the code; spec links point to x402-foundation/x402; `tools/vv.py` reports the
  pushed criterion as pending on a pull request.
Superseded by 1.4.0 on PyPI and deprecated on npm.

## 1.2.1

Published 2026-10-20. The first release on PyPI (`x402-conformance`) and npm (`x402-conformance-svm`); the README for
public use (install table, exit codes, Action outputs, verifying the signed contract, security and contributing), and
Proofline links to github.com/Optitransfer/proofline.

## 1.2.0

Published 2026-10-20. `x402conf report` writes SARIF 2.1.0 and JUnit XML from the result files, with a fix link per
failed check; the Action's `sarif` and `junit` outputs; [FIXES.md](FIXES.md) for every check (S0 to S4, F1 to F9, R0 to
R9 and FX); `pipx run` and `uvx` one-command runs; packaging ready to publish.

## 1.1.0

Published 2026-10-20. M1 devnet evidence: F1 to F6 over real `/verify` and `/settle` on Solana devnet against my
self-hosted reference facilitator and its fault-injected builds (F4 fails on the reference, which deduplicates by
transaction but not by memo); the devnet runner retries RPC rate limits; the README gains a complete workflow file, the
inputs and outputs table, an example job summary and the devnet results.

## 1.0.1

Published 2026-10-20. Docs only: the Marketplace badge, a free-run offer, linked doc references, `docs/ADOPTION.md` and
an updated roadmap. The checks and the Action are unchanged; `@v1` stayed at 1.0.0.

## 1.0.0

Published 2026-10-20. The GitHub Action `x402 Conformance` (live **S1 to S4**, resource-server **R0 to R9**, offline
**F1 to F9**, a job summary and a `result` output); the TypeScript runner (`ts/`) with the facilitator double's fault
modes and the paid-route probe; the devnet runner `x402conf devnet`; `Pending.lean` for timeouts, `settlement_pending`
reconciliation and concurrent settles; the Proofline contract signed by the owner key; `docs/MATRIX.md` and
`docs/MANAGED.md`. F7 to F9 (pending retried once, a confirmed failure is terminal, a 503 or truncated body is never
credited) and the fixed reference double landed first in this release.

## 0.1.0

Published 2026-10-20. The first prototype: live checks S1 to S4 over `GET /supported`; safety checks F1 to F6 against
in-process facilitator doubles with devnet fixtures; Lean models `credit_sound`, `step_idem`, `step_nodup`,
`run_nodup`, `consume_once` and `only_open_consumes`, each depending only on `propext`; the first evidence run (Dexter,
PayAI and the x402.org facilitator pass S1 to S4); the Proofline contract and `tools/vv.py`, unsigned until 1.0.0.
