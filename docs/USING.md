# Using x402-conformance from your stack

One suite, one set of check IDs, one report format, one corpus. Every entry point below is a thin way into the same
checks: a result from the CLI, the Action, vitest, jest or node:test means the same thing and has the same shape
([report schema](../corpus/report.schema.json)). None of them spends real money (a live service, mainnet included,
gets unpaid requests only, and the probes sign their test payments with a throwaway key that holds nothing), and none
of them sends anything anywhere unless you ask it to.

- **What the checks are:** [the guide](GUIDE.md#what-it-catches), with the spec text behind each in [SPEC.md](SPEC.md).
- **What to do when one fails:** [FIXES.md](FIXES.md). Every failure message links to its section.
- **The corpus:** [corpus](../corpus). Recorded failures, each one run again by CI. Each case says where it comes from: a
  faulty build of my own, a public issue, or a stack whose owner shared it.
- **Contribute a case:** add `--share` (or `share: true`). You get an anonymised case file and a link to a pre-filled
  [issue form](https://github.com/atsp-protocol/x402-conformance/issues/new?template=corpus-case.yml). You review it and
  submit it yourself; nothing is sent for you.
- **Badge**, once you pass:
  `[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with-x402--conformance-2ea44f)](https://github.com/atsp-protocol/x402-conformance)`

Every entry point names itself in the report's `via` field and in the User-Agent of the requests it makes
(`x402-conformance/<version> (+https://github.com/atsp-protocol/x402-conformance; via=<entry point>)`). That's the only
identifier: no machine or user ID, and no telemetry. It lets shared cases and committed reports be counted per
ecosystem. `runConformance` without `via` reports `testing`.

| entry point | `via` | install |
|---|---|---|
| [Command line](#command-line) | `cli-py`, `cli-ts` | `pipx run --spec x402-conformance x402conf`, `npx -y x402-conformance-svm` |
| [GitHub Actions](#github-actions) | `action` | `uses: atsp-protocol/x402-conformance@v2` |
| [vitest](#vitest) | `vitest` | `npm i -D x402-conformance-svm` |
| [jest](#jest) | `jest` | `npm i -D x402-conformance-svm` |
| [node:test and other runners](#nodetest-and-other-runners) | `node-test` | `npm i -D x402-conformance-svm` |
| [Hono, Express and other servers](#hono-express-and-other-servers) | any of the above | |
| [MCP: Claude, Cursor and other MCP clients](#mcp-claude-cursor-and-other-mcp-clients) | `mcp` | `npx -y x402-conformance-mcp` |
| [Vercel AI SDK](#vercel-ai-sdk) | `ai-sdk` | `npm i x402-conformance-mcp` |
| [LangChain and LangGraph](#langchain-and-langgraph) | `langchain` | `npm i x402-conformance-mcp` |
| [pytest (FastAPI, Flask, any Python server)](#pytest-fastapi-flask-and-any-python-server) | `pytest` | `pip install x402-conformance pytest` |
| [Docker](#docker) | `docker` | `docker run ghcr.io/atsp-protocol/x402-conformance:2` |
| [GitLab CI and other CI systems](#gitlab-ci-and-other-ci-systems) | `gitlab` | `include: remote: .../ts/ci/gitlab/x402-conformance.gitlab-ci.yml` |

## Command line

Try it with nothing of your own: each of these runs against a bundled mock on loopback, never the network. CI runs
them from the docs (see [Examples that CI runs](#examples-that-ci-runs)).

<!-- runnable: cli subst="npx -y x402-conformance-svm=node ts/dist/src/cli.js;pipx run --spec x402-conformance x402conf=python3 -m x402conf" -->
```
npx -y x402-conformance-svm demo                                     # R0-R10 against a bundled mock server
pipx run --spec x402-conformance x402conf demo                       # S0-S4, P1-P7 against a bundled mock, then F1-F23, F3a, F14a and S5
pipx run --spec x402-conformance x402conf offline                    # the F1-F23, F3a, F14a and S5 self-test on its own
npx -y x402-conformance-svm demo --fault serve_on_any_settle         # a faulty server: exits 1 with a fix link per check
```

Then your own endpoints:

```
x402conf resource https://your.api/paid                              # P1-P7, P11, P12, P15 (and P9, P13), one unpaid GET (Python)
x402conf resource https://your.api/paid --well-known                 # + P10: the origin's /.well-known/x402, one GET; "manifests" says if it was read
x402conf resource https://your.api/test/paid --well-known-url https://your.api/test/x402.json   # P10 on that file, not the root one
npx -y x402-conformance-svm live --url https://your.api/paid --max-requests 16  # P1-P7, P11, P12, P15, R24 (+ R16a, see below)
x402conf resource https://your.api/paid --well-known --malformed-header      # + R24: twelve unpaid GETs (Python)
npx -y x402-conformance-svm resource --url https://your.api/paid      # the same P1-P7, P11, P12 and P15, in Node
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --share
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --retry  # + R20
```

To hold what you advertise, in your docs and listings, against what your server answers, give the suite your own list of
it (P17, [ADVERTISED.md](ADVERTISED.md)):

```
x402conf resource --advertised advertised.json --fail-on-error                              # one unpaid request a row
```

A route that is paid on POST only, such as a JSON-RPC endpoint, answers a GET as an unpriced or unknown route, so P1
fails on it. Give the method and a JSON body, and the one request is that POST:

```
x402conf resource https://your.api/rpc --method POST --body request.json                    # Python
npx -y x402-conformance-svm resource --url https://your.api/rpc --method POST --body request.json   # Node
```

Each P result's detail then names the method, as does the pacing record; the body is sent but never written to the
output. With a body, P14 also reads the answer: the request you declare as the one the route takes must reach the 402,
and a 400, 404 or 405 to it is a warning. Against a third party the live modes are GET only: a method other than GET goes to a host off loopback only
with `--operator-permission REF`, a reference to the operator's written permission, which the output records (the
same rule as R16a's HEAD). A body with GET or HEAD is a usage error, and so is `--method` with `--malformed-header` (R24 sends GET). In
the library, every server probe takes `method` and `body` in its options (`probe`, `runConformance`, `probeParallel`,
`probeReplicas`, `probeCacheLeak`, `probePending`, `probeRetry`, `probeAbort`, `probeMalformedHeader`,
`checkPaymentRequired`): every request it sends to the paid route carries them, its payment header beside them. Off
loopback the library refuses a method other than GET before anything is sent unless `operatorPermission` is given
(`operator_permission` in Python's `fetch_402` and `run_resource`). GET is
the default, and a GET run's results are unchanged. HEAD probes (R16, R16a) keep HEAD. The checks that send an unpaid
request other than GET of their own follow the same rule: R11c's POST (`probeBinding` with `byMethod`), G1's
`message/send` (`checkA2aMirrorsHttp`), every request of an MCP session (`checkMcpPaymentRequired`, `checkMcpSeller`,
`unpaidToolCall`, `probeMcpTransport`, `McpSession`) and R16a's HEAD (`probeUnpaidHead`). Off loopback without
`operatorPermission` each is graded unsupported before its first request, with a reason naming the host, and nothing
is sent.

`x402conf resource --share` does the same in Python: one anonymised case file per URL, and the link for each failing
one. Both CLIs produce identical cases from the same report; CI checks both against
[one fixture](../corpus/fixtures).

### Live targets: pacing

Every request `x402conf live`, `x402conf resource`, `x402conf-svm resource`, `x402conf-svm live` and `x402conf-svm mcp` send to a live
host goes through one pacer: at least `--min-interval` seconds between the start of one request and the next (default
5), at most `--max-requests` requests in the run when you set a cap, and one line per request on stderr (time, method,
URL, and how long it waited). A request over the cap is not sent and the check that needed it is reported as a check entry with status not_run and the reason request cap.
Loopback targets are counted and logged but not spaced, so local servers and CI runs are not slowed down. The JSON
output records the same log under `pacing`. The Python package fetches only `http` and `https` URLs: any other scheme
(`file:`, `ftp:`, `data:`) is refused before a request is made, with `pacing.SchemeRefused`, whichever opener you pass. No request follows a redirect: a 3xx is the answer the check grades (P1 grades a
3xx with no x402 data as not applicable, with a warning), its `Location` is kept in that request's `pacing` entry, and nothing
is sent to it, so a redirect cannot carry a request past `--max-requests` or to an origin you did not name. The same holds
for every other probe and client check (`probe`, the R11 to R24 probes, the C checks' forwarded requests, the devnet
runner), whether or not you pass a paced fetch: a paid request answered 3xx never carries its `PAYMENT-SIGNATURE` to the
`Location`. A probe that meets a 3xx grades its check `unsupported`, never failed, with the status, the `Location` and the
reason in the detail: point the probe at the URL the route redirects to. `x402conf-svm live` sends one unpaid `GET` (P1-P7), one unpaid `HEAD`
(R16a) and, for R24, its own unpaid `GET`, one `GET` per malformed `PAYMENT-SIGNATURE` (twelve values) and an unpaid control
after them: 16 requests on a V2 route, 28 when it advertises V1 and V2. It never pays or signs; run it only against
servers you are allowed to test. `x402conf resource --malformed-header --unpaid-head` is the same in Python, in 14 requests: it reuses
the GET that P1-P7 already sent and sends no control after the malformed values. A `HEAD` is not a `GET`: off loopback both CLIs send it only with
`--operator-permission <ref>`, a reference to the operator's written permission (the devnet runner's convention), which
the results record; without it R16a is skipped and the rest still runs.

`x402conf-svm mcp --url https://host/mcp --tool <name> [--arguments '<json>'] [--no-initialize] [--operator-permission REF]` is the same for a paid
MCP tool over Streamable HTTP: one unpaid `tools/call` (after `initialize` and `notifications/initialized` unless
`--no-initialize`, so 1 or 3 requests), graded X1 on the tool result and P3, P4, P5 and P7 on the `PaymentRequired`
in it. MCP is JSON-RPC over `POST`, so this is not a read-only `GET`: nothing is paid or signed, and off loopback it
runs only with `--operator-permission REF`, a reference to the operator's written permission, which the output records;
without it the command is a usage error (exit 2) and sends nothing.

The Node `resource` command is a port of the Python one with the same check IDs; CI runs both on every answer in
`ts/test/resource.test.ts` and fails if they ever disagree. `--share` writes the case next to `--out`, with `.json` replaced by `.case.json` (or `./x402-conformance-case.json`
without `--out`), and prints the issue link when a check failed.

## GitHub Actions

See [the guide](GUIDE.md#github-action). The Action writes the same reports, plus SARIF for code scanning and
JUnit for test summaries.

## Run the server checks that need more than one route

Each of these runs the same function the library exports, against your server behind a stand-in on loopback. `--start` starts your
server with `X402_FACILITATOR_URL` set, as in `probe`.

| command | checks | what it needs |
|---|---|---|
| `x402conf-svm probe --resource URL --extended` | R19, R21, R31 | nothing more; a route without the offer a check needs is `unsupported` |
| `... --executed URL` | R29 | an address of yours that answers how often the paid handler has run, as one number |
| `... --body-cheap FILE --body-dear FILE` | R11g | two request bodies with two prices on the same route |
| `... --replica URL` | R13 | the same route on a second replica |
| `... --error-route URL`, `--redirect-route URL`, `--throws-route URL` | R15 | a paid route whose handler answers 5xx, redirects or throws |
| `... --status-route 201=URL` (more than once if you like) | R22 | a paid route, after the 2xx status its handler sets |
| `... --fault-hook URL` | R25 | an address on loopback that makes your server's next step after a settlement fail |
| `x402conf-svm upto --resource URL` | U1 to U3 | a route with an `upto` offer |
| `x402conf-svm batch --resource URL --redeem "<command>"` | B1 to B3 | a command that runs one redemption and prints `[{"channelId": "...", "ok": true}]` as its last line; without it B1 alone runs |
| `x402conf-svm siwx --resource URL` | W1 to W3 | a paid route that declares sign-in-with-x, and the packages `@x402/extensions` and `viem` |
| `x402conf-svm mcp --url URL --tool NAME --paid` | X2, beside X1 | loopback alone |
| `x402conf-svm a2a --agent URL --url URL` | G1 | an A2A agent and the HTTP route it mirrors; off loopback `--operator-permission` |
| `x402conf-svm discovery --url URL` | D1 | a facilitator's address; GET only |

A plain `probe` does what it did before. With one of its new flags, the checks whose input is missing stand in `skipped`, each with what
it needs: they are no results and fail nothing. `--list-checks` says the same in `needs`.

## Check your client from the command line

`x402conf-svm client --start "<command>"` runs C1 to C8 and C10 to C12 against a client that is a program. The command makes
one paid call with your client, to the address in `X402_RESOURCE_URL`, and may pay on `X402_CLIENT_NETWORK` alone and at most
`X402_CLIENT_MAX_ATOMIC`. Its last line on stdout says what the client handed its caller, as one JSON object:

| line | the client |
|---|---|
| `{"response": {"status": 200, "headers": {}, "body": "..."}}` | handed back a `Response` |
| `{"value": ...}` | resolved with anything else |
| `{"error": "..."}`, or a code other than 0 | rejected |

    npx -y x402-conformance-svm client --start "node pay-once.mjs"

C4 starts the command two or three times: it ends the first one, with everything it started, after the payment has settled, and looks
whether the second one pays again. For that the command also gets `X402_JOB`, the name of the job, which is the same after the restart
and another one for every other call and every other run, and `X402_STATE_DIR`, a folder for what your client keeps of the job: empty for every call but
the restart, and removed after it. What C4 doesn't show is in [FIXES.md](FIXES.md#c4).

C1 passes a client that pays and one that refuses with an error. Its `outcome` says which: `paid: 1 payment settled`, or `not paid: ...`.

The command runs at least once for each check, each time against a seller and a facilitator stand-in of the suite's own on 127.0.0.1.
This command pays nothing and reads no key: what your client signs with is its own.
**Give it a key that holds nothing, not one with money: some checks offer a payment that a good client refuses, and a faulty one
signs it.** The suite does not follow where your command connects to. `--network` picks the network the seller offers, Base Sepolia (the default) or Solana devnet;
`--timeout` ends a run of the command (30 seconds without it); `--returns-response` says that your client is a fetch wrapper that
hands back a `Response` by design, for C5. A command that cannot be started, or that ends with 0 and no such line, ends the run with
2, and nothing is graded.

**C12: does your client refuse terms it didn't agree to?** `--holds payee,amount` says which terms your client was given before it
asked: any of `payee`, `asset`, `scheme`, `amount` and `resource`. The command gets them as one JSON object in
`X402_CLIENT_TERMS`, and that is all it may compare with:

    npx -y x402-conformance-svm client --start "node pay-once.mjs" --holds payee,asset,scheme,amount,resource

The suite's seller first asks for exactly those, and your client has to pay, else C12 isn't graded. Then it asks for one of them
changed, one run each, for more after the payment, and with several offers. A payment for something else fails, and so does a
call that pays nothing and ends without an error. The payment your client has made already, sent once more, is no new one. A call that the time limit ends leaves C12 ungraded, unless another one paid. Without `--holds` C12 is not applicable: a client with no such rule breaks none.
It can't see where your client takes its terms from in use: terms copied from the seller's own page change with the seller.

## Sign your own report

A report says what produced it, but whoever is handed one can't tell whether it is the file your run wrote. The Action can
sign it with your own CI's identity, and anybody can check that signature.

**First, what becomes public.** For a public repository the signature goes to a public log and can't be taken back. It holds
your repository's name, the workflow, the commit and the hash of each report. The report itself is not published. A private
repository's signature is kept by GitHub for those who may read the repository, where your plan has that.

Then the input. The report is signed as it is, a failed check included; one without the `evidence` object is refused, and
the step says so:

<!-- runnable: actions -->
```yaml
on: { release: { types: [published] } }
jobs:
  x402:
    runs-on: ubuntu-latest
    permissions: { contents: read, id-token: write, attestations: write }
    steps:
      - uses: actions/checkout@v4
      - uses: atsp-protocol/x402-conformance@v2
        with:
          resource-url: http://127.0.0.1:4020/paid
          start: PORT=4020 node server.js
          sign-report: true
      - uses: actions/upload-artifact@v4
        if: always()
        with: { name: x402-report, path: x402-conformance/resource-server.json }
```

`sign-report` comes with the release after 2.0.0. Whoever is given `resource-server.json` checks it with GitHub's
[`gh`](https://cli.github.com) tool installed and signed in:

    x402conf evidence verify-signature resource-server.json --repo owner/name
    x402conf evidence verify-signature resource-server.json --repo owner/name --commit <40 hex digits>

It passes when exactly this file was signed by a workflow of that repository on a runner that GitHub hosts, and names the
repository, the commit and the workflow. The commit is the signature's word, because the report names none of yours. One
changed byte, another repository, another commit than the one given, or no `gh`: "not verified", and it ends above zero.

**What a signature does not prove:** that the results were not altered inside your own CI before they were signed, or that
your service behaves the same today. It says who made the file, not that the run passed. It is no certification, and no
receipt of mine.

## For a buyer's program: read `buyer_facts`

A report about a paid route says in one block what a program needs before it pays, in the same words from every entry point:

```json
"buyer_facts": {
  "reported_by": "self_reported",
  "offers": [{"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
              "amount": "10000", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"}],
  "repeated_payment": {"state": "not_tested", "by_check": {"R2": "not_tested", "R20b": "not_tested", "R35": "not_tested"}},
  "failed_call": {"state": "not_tested", "by_check": {"R15": "not_tested", "R33": "not_tested"}}
}
```

**Read `reported_by` before you act on `passed`.** `self_reported` is the word of whoever ran it, the seller's own first of all. It
stays the seller's word until the report is [signed](#sign-your-own-report), and then it is the word of the seller's own CI. `hosted`
counts only in an answer you fetched from the hosted service yourself: a copy of a file can say anything.

- `offers`: one entry for each offer of the 402 that was read, amounts in atomic units, or `not_tested` when no 402 was read. The 402
  is a stranger's text: a value that doesn't have the form of its field is `null`.
- `manifest_sha256`: only when the seller's manifest was read.
- `repeated_payment` (R2, R20b, R35): what a payment does that is sent twice. `failed_call` (R15, R33): what a failed call costs.

Three words, and no true or false. `passed` stands only when every named check ran and passed. `failed`: one of them failed; go to
that result, because a check can fail for more than one reason. `not_tested`: everything else. The free check of a stranger's
address sends one unpaid request, so it fills `offers` and says `not_tested` for the rest: only a seller's run on its own server can
say more. A program reads it like this:

```js
const f = report.buyer_facts;                                            // an older report has none
const trusted = f?.reported_by === "hosted" && fetchedFromTheService;    // whose word it is, before "passed" counts for anything
const twice = f?.repeated_payment.state ?? "not_tested";
if (twice === "failed") stop();                                          // bad news needs no trust: whoever says it
else if (twice === "passed" && trusted) goOn();
else decideWithoutIt();                                                  // "not_tested", and a "passed" from somebody unknown
```

`evidence` says what produced the report, `buyer_facts` what was found; no member stands in both.

## Check a result without this suite

A report with its raw answers is a [result bundle](RESULT-BUNDLE.md): `run.json`, the log and `SHA256SUMS` in one folder. The
page says what is in it, member by member, and [`verifier/verify-bundle.mjs`](../verifier/verify-bundle.mjs), one file that
needs Node and nothing else, grades P1 to P7 a second time from the raw answer:

    x402conf resource https://api.example.com/paid --log run.jsonl > run.json
    sha256sum run.json run.jsonl > SHA256SUMS
    node verify-bundle.mjs .

It shares no code with the suite, but it is mine too: nobody outside this project has checked a result with a program of their
own yet. A pass says that the parts fit together, not who made them. A bundle holds the service's address and its raw answers.

## From a run to your own CI

You have a report, from a run of yours or one that somebody made for you. This writes the CI file that repeats the same kind of run:

```
x402conf ci-file --from REPORT.json > .github/workflows/x402-conformance.yml            # GitHub Actions
x402conf ci-file --from REPORT.json --gitlab                                            # the job for .gitlab-ci.yml
npx -y x402-conformance-svm ci-file --from REPORT.json                                  # the same file, from Node
```

What the report can't know stays a placeholder such as `<START_COMMAND>`: the branch, how your project is installed and how your
server starts. The head of the file lists each one with the way to find it, and the command names them again. The address is taken
from the report only when it is a plain https address (for a server check, one on your own machine). One with a query stays out, and
one with a piece of 20 or more mixed letters and digits, because either may be a key. The options of a run (`--retry`, `--browser`,
`--crash`, `--full`) aren't carried over: the Action has inputs for them.

Nothing of the report's results goes into the file: no finding, no count and no check id. The workflow reads your repository, uses
no secret, never pays and publishes nothing, and nothing is sent when it is written. Read it before you commit it, as you
would any file that runs in your CI, above all when the report isn't yours.

A run of a client, a discovery API, an agent or an MCP tool, one with another method than GET, one over a list of advertised
addresses and, for GitLab, a run against a facilitator have no such file: the CI step would check something else and show you a green tick
for it. The command says so and ends with 2.

## Watch your own paid URL

A check is a moment. Between two of them your 402 can break, or its price or recipient can change, and nobody tells you. This looks
at your own URL once a day, from your own CI, and opens an issue in your own repository when something changes.

**First, who can read it.** In a public repository everybody can read the issue, the branch `x402-watch` that holds the last state, and
the log of each run: the failing check ids and the changed terms among them, before you have repaired anything. If that isn't for
everybody, put the watch into a private repository. It needs none of your code there.

Copy [`github-actions-watch.yml`](../agent/templates/github-actions-watch.yml) to `.github/workflows/x402-watch.yml` and put your URL in
place of `<WATCH_URL>`. Three things are an event:

- a check that passed and now fails, or failed and now passes;
- a change of the terms: the network, the asset, the recipient or the amount of an offer;
- no answer, and none 30 seconds later either. One lost request wakes nobody.

There is one issue at a time. A second event is added to it, and it is closed when every check passes again. An issue about changed terms
stays open until a person closes it: only you know whether you meant the change. The first run has nothing to compare with, so it
raises no event, and its summary names every check that fails already. A run that can't grade your URL, because it answers 404 for
example, ends red and says so. It is never read as a pass.

A watch that is switched off says nothing. GitHub [switches off](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)
the scheduled workflows of a public repository after 60 days without activity there. I don't know whether the daily state on its branch counts as
activity, so look at the Actions page now and then when nobody commits to that repository.

It sends one unpaid GET, and a second only when the first had no answer. It never pays and uses no key, and no result, no URL and no count
reaches this project. The same look by hand, with the state in a file of yours:

```
x402conf watch --url https://your.api/paid --state x402-watch.json      # exit 0 no event, 1 an event, 3 nothing could be graded
```

`--out FILE` also writes the result as JSON, and `--text FILE` what a person reads, as Markdown.

This is a look from your side. It is no listing, no badge and no statement by anybody else about your project.

## Offline CI job: no wallet, no funds, no secrets

[`docs/ci/x402-conformance-offline.yml`](ci/x402-conformance-offline.yml) is a GitHub Actions workflow you can copy
into `.github/workflows/`. It installs the suite at the released version and runs `x402conf offline`, the offline
self-test against the bundled reference and faulty facilitator doubles. It needs no wallet, no funds, no secret and no
network beyond installing the package. It doesn't test your own code: it shows the suite runs in your CI and gives you
a job to grow, with `x402conf resource` for a paid URL or `x402conf-svm probe` for a server it can start. This
repository's CI runs the file as written (`tests/test_ci_template.py --run`), so it keeps working.

<!-- runnable: actions -->
```yaml
# x402-conformance, offline: copy this file into .github/workflows/ of your repository.
# It installs the pinned suite and runs its offline checks against the bundled doubles. It needs no wallet, no funds,
# no secret and no network beyond installing the package. The suite's own CI runs this file as written.
name: x402-conformance offline
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  x402-conformance-offline:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - name: Install the suite (pinned)
        run: python -m pip install x402-conformance==2.0.0
      # exits 1 unless the reference double passes every check and every faulty double is caught
      - name: Offline checks against the bundled doubles
        run: x402conf offline > x402-conformance-offline.json
```

## vitest

<!-- runnable: ts -->
```ts
// x402.spec.ts
import { expect, test } from "vitest";
import { checkPaymentRequired, runConformance, x402Matchers, type X402Matchers } from "x402-conformance-svm/testing";
import { startMyServer } from "./server.js"; // takes a facilitator URL, returns { url, close }

declare module "vitest" { interface Assertion<T = any> extends X402Matchers<T> {} }
expect.extend(x402Matchers);

test("my paid route never serves before settlement", async () => {
  const report = await runConformance({ via: "vitest", start: (facilitatorUrl) => startMyServer(facilitatorUrl) });
  expect(report).toPassX402Conformance();
}, 120_000);
```

`runConformance` starts the facilitator double on loopback, calls your factory with its URL, runs R0-R10 against the
route it returns and closes everything. Your factory must use that URL as the server's facilitator and offer Solana
devnet or Base Sepolia on the route. A failure prints each failed check, its detail, its fix link, and how to share
it. [ts/vitest/x402.spec.ts](../ts/vitest/x402.spec.ts) is this quickstart, run in CI against stock `@x402/hono`.

To check only the unpaid answer: `expect(await checkPaymentRequired(url)).toBeValidX402Challenge()`.

## jest

The matchers follow the `expect.extend` contract vitest and jest share, so the vitest code works unchanged with
`import { expect, test } from "@jest/globals"` and `via: "jest"`. CI runs them in vitest and node:test, not jest.

## node:test and other runners

<!-- runnable: ts -->
```ts
import { test } from "node:test";
import { assertX402Conformance, runConformance, saveReport } from "x402-conformance-svm/testing";

test("x402", async () => {
  const report = await runConformance({ via: "node-test", start: (f) => startMyServer(f) });
  saveReport(report);                 // ./x402-conformance/*.json, or X402CONF_REPORT_DIR
  assertX402Conformance(report);      // throws with the same message the matchers print
});
```

`saveReport(report, { share: true, stack: { framework: "hono", sdk: "@x402/hono", sdk_version: "2.28.0" } })` also
writes the anonymised case and returns the issue link.

## Checks you call from code

Since 1.5.0, `x402-conformance-svm` also exports R12, R13, R15, R16, R16a, R22, R23 and R24 for your server and C1, C2
and C3 for your client, as functions, since 1.6.0 R17, R18 and R19 (`probeCacheLeak`, `probePending`, `probeFlows`),
since 1.7.0 R21, W1 to W3, D1, G1, U1 to U3, B1 to B3, X1, X2 and C5, and since 1.7.1 C6, C7, C8 and R25. The CLIs, the Action, `runConformance`, the
pytest plugin and the MCP server don't run them, so call them from your own test. Each one takes the facilitator
double from `startDouble()`, except `probeUnpaidHead`, `checkDiscovery` and `checkMcpPaymentRequired`, and your server
or client must use the double's `url` as its facilitator:

```ts
import { explain, makeReport, probeHead, probeMalformedHeader, probeUnpaidHead, startDouble } from "x402-conformance-svm";

const double = await startDouble(0);
const server = await startMyServer(double.url); // takes a facilitator URL, returns { url, close }
const results = [
  ...(await probeUnpaidHead(server.url)),              // R16a
  ...(await probeHead(server.url, double)),            // R16
  ...(await probeMalformedHeader(server.url, double)), // R24
];
await server.close();
await double.close();
const report = makeReport("resource-server", server.url, results, "library");
if (report.summary.failed) throw new Error(explain(report));
```

The others take the same double: `probeParallel(url, double)` (R12), `probeReplicas(urlA, urlB, double)` (R13, one
route on two replicas), `probeDelivery({ error, redirect, throws }, double)` (R15, routes that answer 5xx, redirect and
throw), `probeStatus(routes, double)` (R22, routes by name, each `{ url, status, headers? }`) and `probeAbort(url,
double)` (R23). A client check takes your client as a function that fetches a URL, pays and returns the final
`Response`, and returns one result: `checkClientHandles402(client, url, double)` (C1), `checkClientOfferPolicy(client,
url, double, { networks, maxAmount })` (C2) and `checkClientKeepsV2(client, url, double)` (C3). Since 1.7.1 there are
three more client checks, each behind a recording proxy on loopback: `checkClientReportsPrice(client, url, double)` (C6;
here the client returns or throws whatever it hands its caller on a 402), `checkClientRedirect(client, url, double)`
(C7) and `checkClientHeaderEncoding(client, url, double)` (C8); two more for a client, new in 2.0.0:
`checkClientEchoesExtensions(client, url, double)` (C10: it sends back the extensions it was offered) and
`checkClientStopsPaying(client, url)` (C11: it stops paying a seller that never serves; a warning); `checkClientKeepsTerms(client, { holds })` (C12: a client that was
given agreed terms signs for no others; `client` gets the address and the terms in `holds`); and one more for your server,
`probeSettleFault(url, double, { hook })` (R25), where `hook` is a loopback URL of yours that makes the server's next
step after a settlement fail; without it R25 is reported as unsupported. `probeRefusedOrder(url, double)` (R33, a
warning) takes a route of yours whose handler refuses the request with a 4xx, such as a 400 for a wrong order: that must
not be charged, or the answer names the transaction. Give R15 and R33 `{ method: "POST", body, contentType }` for a route that is
paid on POST: many sellers ask for money before they have read the order, so a buyer pays and then hears 422. C2 and C3 take a last
argument `{ signsPayments: false }` for a client with no payment path by design: if it signs nothing, the result is
`not_applicable` (the report lists it in `summary.not_applicable` and `passed()` ignores it); if it signs anyway, it is
graded as usual. `probeUnpaidHead` and `probeMalformedHeader` take `{ fetch, unpaidGetStatus }`, so a paced fetch from
`createPacedFetch({ minIntervalMs, maxRequests })` and one shared unpaid `GET` can drive them against a live server. The
[the guide](GUIDE.md#what-it-catches) says what each one checks.

## Count how your own payments end

`x402-conformance-svm/monitor` counts your settlements inside your own server, from the SDK's two settle hooks. The
counts stay there unless you also switch on the hosted receiver, `x402-conformance-svm/monitor-hosted`. It is no check.
[MONITOR.md](MONITOR.md) says what it does not see, how to switch it on and what a report holds.

## Hono, Express and other servers

Any server works if its facilitator URL comes from configuration. CI runs the stock `@x402/hono`
([example](../ts/example/hono-server.ts)) and `@x402/express` ([example](../ts/example/express-server.ts)) middleware
through `runConformance` on Solana devnet and Base Sepolia, and both pass. For a server you can't start in-process,
use the CLI's `--start` or the Action.

## MCP: Claude, Cursor and other MCP clients

<!-- runnable: json -->
```json
{ "mcpServers": { "x402-conformance": { "command": "npx", "args": ["-y", "x402-conformance-mcp"] } } }
```

Nine tools: `x402_check_payment_required` (P1-P7), `x402_demo` (P1-P7 and R0-R10 on a built-in demo server, no wallet),
`x402_start_facilitator_double`, `x402_probe_resource_server` (R0-R10, loopback only) and
`x402_stop_facilitator_double`, `x402_explain_check` (the FIXES.md section), `x402_share_case` (an anonymised case
and the issue link; it sends nothing), `x402_adoption_plan` (the plan for adding the checks to a project; it returns the plan
and does nothing else) and `x402_adopt` (the same plan once the user has said yes through the client). Listed in the MCP registry as `io.github.atsp-protocol/x402-conformance`; `registry/live.json` says where else it stands, and a weekly job reads the live entries back. CI
drives the server over real stdio with the MCP SDK client. [ts/mcp/README.md](../ts/mcp/README.md) has the details.

<!-- skill -->As a skill, for agents that read the open Agent Skills format (agentskills.io): `npx skills add atsp-protocol/x402-conformance`. That installer is another party's program, Vercel's `skills`, and it reports each install to its maker, without personal data by its own page; set `DISABLE_TELEMETRY=1` to turn that off, which turns off its security audits as well.<!-- /skill -->

**For agents and registries that look by address.** The hosted server publishes what it offers at
`https://mcp.x402conformance.dev/.well-known/ai-catalog.json`: its agent card, its MCP server and the skill. The MCP server's
own card is at `https://mcp.x402conformance.dev/mcp/server-card`. Both are written by `tools/ai_catalog.py`, which names the
drafts they follow. The server card's format is experimental and may change. Neither document says anything about anybody else.

## Vercel AI SDK

<!-- runnable: ts -->
```ts
import { x402ConformanceTools } from "x402-conformance-mcp/ai-sdk";
await generateText({ model, tools: x402ConformanceTools(), prompt: "Is the 402 answer at https://api.example.com/paid valid?" });
```

An agent gets the four read-only tools: check, demo, explain and share. A pre-flight `x402_check_payment_required`
before paying an unfamiliar endpoint is the common use. CI runs a tool call through `generateText` with a mock model.

## LangChain and LangGraph

<!-- runnable: ts -->
```ts
import { x402ConformanceTools } from "x402-conformance-mcp/langchain";
const agent = createReactAgent({ llm, tools: x402ConformanceTools() });
```

The same four tools as LangChain `StructuredTool`s, which also work in LangGraph agents.

## Docker

One image with the Python CLI, the Node probe and the MCP server (Node 22, Python 3):

```
docker run --rm ghcr.io/atsp-protocol/x402-conformance:2 x402conf resource https://your.api/paid
docker run --rm -v "$PWD:/work" ghcr.io/atsp-protocol/x402-conformance:2 \
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js"
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --full   # also run R12, R16, R17, R18, R23, R27, R28, R30, R35
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --browser   # also run R32: can a page in a browser read the payment
docker run -i --rm ghcr.io/atsp-protocol/x402-conformance:2            # no arguments: the MCP server on stdio
docker run --rm ghcr.io/atsp-protocol/x402-conformance:2 help
```

The image sets `X402CONF_VIA=docker`. It's built from [ts/docker/Dockerfile](../ts/docker/Dockerfile), and CI builds
it and runs every one of these against the reference and a faulty server.

## GitLab CI and other CI systems

<!-- runnable: gitlab -->
```yaml
include:
  - remote: https://raw.githubusercontent.com/atsp-protocol/x402-conformance/v2/ts/ci/gitlab/x402-conformance.gitlab-ci.yml
x402-conformance:
  variables:
    X402_RESOURCE_URL: http://127.0.0.1:4020/paid   # your paid route
    X402_START: node server.js                      # must use X402_FACILITATOR_URL as its facilitator
```

The job runs `x402-conformance ci` in the image and publishes JUnit to the merge request. The same command works in
any CI system that runs containers (Jenkins, CircleCI, Buildkite, Bitbucket, Drone); it reads `X402_RESOURCE_URL`,
`X402_START`, `X402_RESOURCES`, `X402_NETWORK`, `X402_PORT`, `X402_RESULTS_DIR` and `X402_SHARE`, and
`docker run ... help` lists them. As one line, for a Node project:

```
docker run --rm -v "$PWD:/work" -e X402_RESOURCE_URL=http://127.0.0.1:4020/paid -e X402_START="npm ci && node server.js" ghcr.io/atsp-protocol/x402-conformance:2 ci
```

`X402_START` installs what your server needs when the job hasn't: the server has 60 s to answer, installing included.
Results land in `x402-conformance/` with `junit.xml` and SARIF. CI runs the template's script inside the image, as GitLab
would, against a passing and a faulty server. Every CI system and stack named on this page has a row in
[`docs/ci/first-time.json`](ci/first-time.json): once a week each one is run on a small project, where it must pass, and
again with a planted fault, where it must fail.

## pytest: FastAPI, Flask and any Python server

Installing `x402-conformance` registers a pytest plugin, so any suite gets the `x402` fixture:

<!-- runnable: python -->
```python
def test_my_402_answer(x402):
    x402.assert_passed(x402.check_payment_required("http://127.0.0.1:8000/paid"))      # P1-P7, in Python

def test_never_serves_before_settlement(x402):
    report = x402.probe("http://127.0.0.1:4020/paid", start="uvicorn app:app --port 4020")  # R0-R10
    x402.assert_passed(report)
```

`probe` runs the Node probe (the command in `X402CONF_SVM` if it is set, else `x402conf-svm` on PATH, else
`npx -y x402-conformance-svm` at the plugin's own version), which starts the facilitator double
and your server with `X402_FACILITATOR_URL`; your app must use it as its facilitator. A failed check fails the test
with its detail and fix link. `--x402-report-dir DIR` keeps every report, and `--x402-share` writes anonymised cases
and lists the links to submit them in the terminal summary. Nothing is sent. CI runs the plugin against the stock
x402 Python SDK's FastAPI middleware ([example](../examples/python/fastapi_server.py)), which passes R0-R10 on Solana
devnet, and against a faulty server, which fails.

## Quickstarts: clone to a first result

One minimal paid route per framework under [`examples/`](../examples), each on its SDK at a pinned version: Express,
Hono and Next on `@x402/*` 2.34.0, FastAPI and Flask on the Python SDK 2.25.0, and Go gin on the Go SDK. From a clean
checkout, one command installs that quickstart's dependencies, starts it on a free port behind the facilitator double,
runs R0-R10 against it and writes `examples/<framework>/quickstart-result.json`:

<!-- runnable: cli -->
```
sh tools/quickstart.sh express      # also: hono, next, fastapi, flask, go
```

It exits 0 only when the probe ran, every check passed and the run took under 300 s, and it prints the elapsed
seconds. Each `examples/<framework>/` is also the smallest working copy of that integration: copy it, change the
route and the `payTo`, and point `X402_FACILITATOR_URL` at your facilitator. CI runs all six quickstarts on every
push (the `quickstarts` job).

## Examples that CI runs

A fenced example whose previous line is `<!-- runnable: <kind> -->` is run or checked by `python3 tools/doc_examples.py
--run` in CI, so a broken example fails the build. The marker is an HTML comment, invisible on the page. `cli` runs
each command from the tree root against the bundled mock, with `subst="old=new"` mapping a published command to the
tree's own build; `actions` and `gitlab` parse the YAML and check the inputs and variables against `action.yml` and
the GitLab template; `python`, `ts` and `json` check that the block parses. `--list` prints the marked examples.
