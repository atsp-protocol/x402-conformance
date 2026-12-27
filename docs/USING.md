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
- **Which file to hand on:** the raw report (`--out`) is your own. It holds what your server answered: the address with its query,
  the payment headers, the start of an error page. The copy from `--share` is the one to hand on. It keeps what the suite wrote itself;
  any other text is replaced by its length, such as `<text, 64 characters>`. Numbers stay, a long one in a member of its own too, and so
  does a sentence of your server that is made of the suite's own words. So read it before you send it.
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
pipx run --spec x402-conformance x402conf demo                       # S0-S4, P1-P7, P11, P12 on a mock, then the offline self-test: F1-F15, F20-F24, F3a, F14a, S5
pipx run --spec x402-conformance x402conf offline                    # the offline self-test on its own: F1-F15, F20-F24, F3a, F14a, S5
npx -y x402-conformance-svm demo --fault serve_on_any_settle         # a faulty server: exits 1 with a fix link per check
```

Then your own endpoints:

```
x402conf resource https://your.api/paid --fail-on-error            # P1-P7, P11, P12, P15 (and P9, P13), one unpaid GET (Python)
x402conf resource https://your.api/paid --well-known --fail-on-error  # + P10: the origin's /.well-known/x402, one GET; "manifests" says if it was read
x402conf resource https://your.api/paid --well-known --openapi --fail-on-error  # + a note: where /openapi.json, that manifest and the live answer name other paid routes; one GET more; the note itself fails nothing (Python)
x402conf resource https://your.api/test/paid --well-known-url https://your.api/test/x402.json --fail-on-error  # P10 on that file, not the root one
npx -y x402-conformance-svm live --url https://your.api/paid --max-requests 16  # P1-P7, P11, P12, P15, R24 (+ R16a, see below)
x402conf resource https://your.api/paid --well-known --malformed-header --fail-on-error  # + R24: twelve unpaid GETs (Python)
npx -y x402-conformance-svm resource --url https://your.api/paid      # the same P1-P7, P11, P12 and P15, in Node
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --all  # every check that fits your shop; it ends your server on purpose and starts it again
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --share
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --retry  # + R20
```

If your server sells one paid route alone, add `--one-route`: without that word, or two routes to compare, the report reads `complete: false`.

`--all` is `--full`, `--retry`, `--browser` and `--extended` in one, and `--crash` where the probe can end your server and start it
again: with `--start`, or with `--crash-kill` and `--crash-restart`. Without them no server is ended, and R14 is named as not tried.
A run with it, green or red, ends on stderr with WHAT THIS RUN DID NOT TRY: each check it left out with the option it needs, each it
could not grade with the reason, and what no check asks. A run without it is as it always was, and says in one line that more checks
fit. `--all` belongs to `probe` alone: `live` and `resource` ask addresses that may be somebody else's, and refuse it. Off loopback it
pays nothing without `--operator-permission`, as every probe. After an install the command answers to `x402conf-svm` and to
`x402-conformance-svm`: they are one command.

To hold what you advertise, in your docs and listings, against what your server answers, give the suite your own list of
it (P17, [ADVERTISED.md](ADVERTISED.md)):

```
x402conf resource --advertised advertised.json --fail-on-error                              # one unpaid request a row
npx -y x402-conformance-svm resource --advertised advertised.json --fail-on-error           # the same in Node; the Action's input is `advertised`
```

A route that is paid on POST only, such as a JSON-RPC endpoint, answers a GET as an unpriced or unknown route, so P1
fails on it. Give the method and a JSON body, and the one request is that POST:

```
x402conf resource https://your.api/rpc --method POST --body request.json --fail-on-error  # Python
npx -y x402-conformance-svm resource --url https://your.api/rpc --method POST --body request.json   # Node
```

Each P result's detail then names the method, as does the pacing record; the body is sent but never written to the
output. With a body, P14 also reads the answer: the request you declare as the one the route takes must reach the 402,
and a 400, 404 or 405 to it is a warning. Against a third party the live modes are GET only: a method other than GET goes to a host off loopback only
with `--operator-permission REF`, a reference to the operator's written permission, which the output records (the
same rule as R16a's HEAD). A body with GET or HEAD is a usage error, and so is `--method` with `--malformed-header` (R24 sends GET). In
the library, every server probe takes `method` and `body` in its options (`probe`, `runConformance`, `probeParallel`,
`probeReplicas`, `probeCacheLeak`, `probePending`, `probeRetry`, `probeAbort`, `probeMalformedHeader`, `probeCrash`, `probeFlows`,
`probePreempt`, `probeSettleFault`, `probeVerifyFaults`, `checkPaymentRequired`): every request it sends to the paid route carries them, its payment header beside them. Off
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
host goes through one pacer: at least `--min-interval` seconds between one request and the next, counted
from the answer once it is there (default 5), at most `--max-requests` requests in the run when you set a cap, and one line per request on stderr (time, method,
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

## Probe a route that takes POST: a paid MCP tool

An MCP server over HTTP that answers `tools/call` with HTTP 402 has one address, and it takes POST alone. Write the call of one paid
tool into a file, `call.json`:

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "report", "arguments": {"city": "Zurich"}}}
```

and give it to the probe, with your server's own start command:

```
x402conf-svm probe --resource http://127.0.0.1:4020/mcp --method POST --body call.json --start "node server.js" --full
```

Every request to that address is then this POST, from the first question whether your server is up, with one exception: with `--full`
the probe sends ONE unpaid `GET` without a body, to see whether the route is paid by GET too. No answer to it is a failure, and its body
is not read. The payment header goes beside the body, and each result names the method. The same options work for any other route that
is paid on POST. R16 (what does HEAD answer?) and R17 (what does a shared cache keep?) ask about GET. When that one GET is refused
(404, 405 or 501), or is answered 2xx without a price, they don't apply to your route: they are `not_applicable`, name the status that
was seen, and the run is as complete as it would be by GET. When it is answered 402, your route is paid by GET too: they stay
`unsupported` and say to run the probe once more without `--method`. A redirect, another refusal, an error or no answer shows
neither, and they stay `unsupported`. A check that you give addresses or bodies of its own (R11, R11g, R15, R22, R33) keeps its own way of asking.

A body that is a JSON-RPC call is sent with `accept: application/json, text/event-stream`, which the MCP SDK's server asks for. A server
that keeps sessions refuses a call without one (400), after the payment: start yours without sessions for this run.

In the GitHub Action, `resource-method: POST` and `resource-body: tests/call.json` beside `resource-url` do the same. The body is read
from the file and goes into no report. Off loopback a method other than GET needs `--operator-permission`, as everywhere.

This is for a server that puts the 402 on HTTP. One that answers 200 and puts the payment request into the tool's result is checked with
`x402conf-svm mcp` (X1 and X2).

## A shop that reads its own variable, or offers a main network

`probe --start` hands your server the address of the suite's stand-in for a payment service in `X402_FACILITATOR_URL`. A server that
reads another variable never asks the stand-in, and R0 or R1 says so. Name the variable, and nothing in your code has to change:

```
x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --facilitator-env FACILITATOR_URL
```

The option can be given more than once; each variable holds the same address. A name is made of letters, digits and underscores. One that a
loader reads (`PATH`, `NODE_OPTIONS`, a name that begins with `LD_`, `DYLD_` or `PYTHON`) is refused before anything is started. In the
GitHub Action it is the input `facilitator-env`, with spaces between several names.

A server on the stock packages refuses to run when its payment service doesn't name every network it offers. The stand-in names the main networks
those packages know beside the test ones, so a shop that offers Base beside Base Sepolia starts as it is and is graded on Base Sepolia. One of
your own is added with `--offers eip155:31337`, as often as you need. **The suite pays on test networks alone**: the stand-in says no
to every `/verify` and `/settle` for any other network, and a run in which it was asked for one says so.

A shop that offers main networks alone starts too, and nothing is paid: R0 is `unsupported`, names the networks it saw, and gives the one line
to add to the offers in a copy of your shop, an offer on a test network beside the others.

## Read your own 402 without a payment service

`live` and `resource` send no payment. A server built on the stock packages still asks its payment service what it supports before it names
a price: with none in reach, the stock Express and FastAPI examples answer no 402 at all. `--start` brings the stand-in and your server
(`server.js` stands for your own server, `facilitator.js` stands for your own payment service):

```
x402conf-svm resource --url http://127.0.0.1:4020/paid --start "node server.js"             # Node; live takes it too
x402conf resource http://127.0.0.1:4020/paid --start "node server.js" --fail-on-error       # Python, without Node of its own
x402conf live http://127.0.0.1:4022 --start "node facilitator.js" --fail-on-error           # Python's live reads a facilitator's /supported
```

- Your command gets the stand-in's address in `X402_FACILITATOR_URL`, and in each variable of `--facilitator-env`; `--offers` works as above.
- The address has to be on this machine. When something takes a connection there already, nothing is started and the run ends with `2`.
- The run waits up to 60 seconds for an answer, asking with unpaid GETs, then asks what it always asks. After that it ends your command, with everything
  the command left running in its process group, and the stand-in; so it does on a failure, at the limit and when you interrupt it. A process that leaves
  the group (`setsid`) is your own to end.
- **Nothing is paid.** The stand-in says what it supports and refuses the rest. `stand_in` in the report counts what it was asked; a `/verify` or
  `/settle` is named there and on stderr.
- What your server prints goes to stderr, with `[your server]` before each line, in `probe` as well: stdout holds the report alone.

## Run the server checks that need more than one route

Each of these runs the same function the library exports, against your server behind a stand-in on loopback. `--start` starts your
server with `X402_FACILITATOR_URL` set, as in `probe`.

| command | checks | what it needs |
|---|---|---|
| `x402conf-svm probe --resource URL --extended` | R19, R21, R31, R40, R41, R43 to R49 | nothing more; a route without the offer a check needs is `unsupported`; `--executed` beside it lets R41 tell a stored answer from a handler that ran again; R43 to R49 are warnings and fail no run |
| `... --pays-for-a-time` | none more | your word that one payment buys a time (an hour, a day): R2, R35 and R41 don't apply then, unless money is asked for again |
| `... --extended --private-goods` | none more | your word that the goods are the buyer's own: nobody may have them who knows no more than the address and what the chain shows. R44 then tries the whole payment as the chain shows it, without the buyer's id |
| `... --extended --payments-between N` | none more | how many payments of others come within the time that one payment is good for, 1 to 5000: R41 then sends the first payment again after so many, and your record has to know it still; a warning. On your own machine alone |
| `... --full` with `--cheap URL --expensive URL`, `--by-query A,B`, or `--body-cheap FILE --body-dear FILE` | none more | R12 then also asks whether a payment identifier that bought the cheap request is good for the dear one: a warning. Up to five requests more for each pair |
| `... --goods-from N` | R50 | your word for a streamed answer: how many bytes of its body go out before the goods (0: all of it is goods). Without it R50 is `not_applicable` in a run with `--full` |
| `... --one-route` | none more | your word that your server sells one paid route alone: R11 doesn't apply then. Without it, and without `--cheap` and `--expensive`, the run is not complete |
| `... --by-query URL,URL` or `--by-method URL` | R11d or R11c, and R11i (a warning) | two prices on one path, by its query or by its method; R11i where both answers declare sign-in-with-x: a sign-in after the cheaper purchase must not open the dearer one. The other direction isn't asked |
| `... --refuses-payer` | none more | your word that your shop keeps a list of refused payers, and that the address named in `--help` stands on it for this run: R37 pays from it, in small and in mixed letters and with another payer named beside what was signed; a warning |
| `... --sign-in-opens-the-path` | none more | your word that a purchase opens the whole path, whatever its query and its method: R11i doesn't apply then |
| `... --executed URL` | R29 | an address of yours that answers how often the paid handler has run, as one number |
| `... --body-cheap FILE --body-dear FILE` | R11g | two request bodies with two prices on the same route |
| `... --item-cheap URL --item-cheap-body FILE --item-dear URL --item-dear-body FILE` | R11h | two items of one POST route, each named in its address and in its body; `--item-dear-says TEXT` when the answers differ each time |
| `... --orders-url URL --orders-paid-says TEXT` | R42 | an address where your orders can be read, and the words by which a paid one is known there |
| `... --behind URL` | R52 | `--resource` is your proxy, and this is the same route at the shop's own address behind it: both get the same requests, and neither may serve what the other refuses; a warning |
| `... --chain-env NAME`, and `--proof-header "NAME: FORM"` beside it | R53 | for a server that looks at the chain itself: the variable it reads its node's address from (with `--start`), and the header in which a buyer hands in a transaction's name, with `{tx}` in its form; a warning |
| `... --effects-url URL` | R54 | an address of yours that answers how many effects of paid work there were (letters, jobs, parcels), as one number; a warning. `--effects-taken-back` beside it is your word that an effect of refused work is taken back later: R54 doesn't apply then |
| `... --chain-env NAME --waits-for-blocks N` | R51, beside R53 | how many blocks your server waits for before it serves a transfer that it reads on the chain, 2 to 1000, the transfer's own block as the first; a warning |
| `... --replica URL` | R13 | the same route on a second replica |
| `... --error-route URL`, `--redirect-route URL`, `--throws-route URL` | R36, and R15 (deprecated) | a paid route whose handler answers 5xx or throws; a redirect is told, not graded |
| `... --redirect-route URL --location-is-the-goods` | none more | your word that the address in the redirect's `Location` is what you sell: R36 then warns when it goes out and nothing is settled |
| `... --status-route 201=URL` (more than once if you like) | R22 | a paid route, after the 2xx status its handler sets |
| `... --fault-hook URL` | R25 | an address on loopback that makes your server's next step after a settlement fail |
| `x402conf-svm upto --resource URL` | U1 to U4, R55 | a route with an `upto` offer; name a request that costs something. On EVM it is paid seven times. R55 alone also for an `auth-capture` offer on Base Sepolia |
| `... --error-route URL`, `--throws-route URL` | R55, its second half | such a route whose handler answers 5xx or throws |
| `x402conf-svm batch --resource URL --redeem "<command>"` | B1 to B4 | a command that runs one redemption and prints `[{"channelId": "...", "ok": true}]` as its last line; without it B1 alone runs |
| `x402conf-svm siwx --resource URL` | W1 to W3 | a paid route that declares sign-in-with-x, and the packages `@x402/extensions` and `viem` |
| `x402conf-svm mcp --url URL --tool NAME --paid` | X2 and X4, beside X1 | loopback alone |
| `... --paid --private-goods` | R44, for a tool | your word that what the tool sells is the buyer's own: a stranger calls it with the whole payment as the chain shows it, without the buyer's id and arguments |
| `x402conf-svm mcp --pays --url URL --tool NAME --arguments '{"url":"{seller}"}'` | X6 | the MCP server of your own wallet, on loopback, with a test key that holds nothing; `{seller}` is where the address to pay goes; `--credential-env NAME` when it asks for a credential; `--url stdio` when it has no address; a warning |
| `... --arguments-nothing JSON` | X3 | arguments for which your tool has no answer |
| `x402conf-svm a2a --agent URL --url URL` | G1 | an A2A agent and the HTTP route it mirrors; off loopback `--operator-permission` |
| `x402conf-svm discovery --url URL` | D1 | a facilitator's address; GET only |

A plain `probe` does what it did before. With one of its new flags, the checks whose input is missing stand in `skipped`, each with what
it needs: they are no results and fail nothing. `--list-checks` says the same in `needs`.

## One cause behind many red lines

A cache in front of a paywall is one fault, and it can show as a dozen red checks: each asks the route again and gets the goods. After its first sale `probe` asks your route once more
without a payment. When that is answered with the goods, the run says so first, on stderr and as the first entry of `causes` in the report: the cause in one sentence, the check that
is about it (R17), and in `follows` the checks whose red lines follow from it. Each of those has `follows_from` in its detail. No verdict and no exit code moves by it. A run with no
known cause has an empty list; this is the only cause that has a line of its own so far.

## Your payment service's address stands in your code

`probe --start` puts the suite's stand-in in your payment service's place through `X402_FACILITATOR_URL`. A shop that doesn't read it, because the address is written into its
code, is tested without a change when it runs on Node:

    npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --facilitator-is https://their.facilitator/base

`--facilitator-is` is the address as it stands in your code. For this run alone one small file of ours is loaded into your shop's own process (`NODE_OPTIONS=--import`). It hands the
calls to that address to the stand-in, through `fetch`, a `Request`, `http` or `https`, and says so on stderr. Nothing in your project is written. `x402conf-svm --show-hook` prints
the file as it is loaded.

**It is an aid and not a fence.** In your shop's process it stops every request that is no plain read, that goes to `/verify`, `/settle` or `/supported`, or that carries a payment,
whoever it is meant for; and every connection to another machine, judged by the address that is dialled. A database or a price feed is let through by name:
`--let-out db.internal:5432`, several with commas; your payment service's host never is. A worker thread from a file gets the same file first; one made from a string is
refused. What gets past it:

- Another program that your shop starts is not held: it is named on stderr.
- A program on the same machine is reached by design.
- The question for a name's address goes out, before the address is judged. An addon in machine code can do what it likes.
- A request over http/2, or one that undici makes itself, is judged by its address alone.
- Python, Go, Rust, Java and edge runtimes are not reached. The run says so and ends before a payment is sent: let such a shop read the address from `X402_FACILITATOR_URL`.

In proportion: what could get out is a payment on a test network, signed by a key that holds nothing. A shop that offers a main network alone still has to offer a test network for the run.

## Check your facilitator on your own machine

    x402conf facilitator --start "node facilitator.js" --url http://127.0.0.1:4022 --out result.json

`--start` is your own command. It is started with `X402_RPC_URL` set to a stand-in for the chain, a small JSON-RPC server on 127.0.0.1 that
says that it is Base Sepolia (`eip155:84532`) and that the run's payer holds test USDC; to the questions of a Solana client it answers as Solana devnet
(`solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`). Each of the two that `/supported` names is checked. Let your facilitator read its chain's address from there;
that is the one thing it has to do. **Nothing is paid**: the payments are signed by a key made for the run, this command sends nothing off this machine
(what your facilitator calls beside it is its own affair), another host is refused, and `/settle` is asked only once the stand-in has seen your facilitator ask it about this payer.

**What it shows.** S0 to S4, F1, F2, F3, F3a, F4, F5, F7, F8, F10 to F16, F20 to F22, F24 and F43 to F49, over `/verify` and `/settle`: whether your facilitator takes a payment
signed by somebody else, for another recipient, amount, token or network, or one that was settled before. The first payment is a sound one. Until your
facilitator has accepted and settled it, nothing is graded: a facilitator that refuses everything refuses the forged ones as well.
Two checks keep a transfer waiting outside a block for a moment: F43 (is success said before the block?) and F44 (the same payment three times
at once). On Solana F3 and F44 fail on every success after the first, also when it names the same transaction. The exact scheme (facilitator-submitted, Duplicate delivery) says: "Such methods MUST deduplicate settlements". On EVM that is a warning and fails nothing: a shop that takes each success for a sale delivers for each. F45 sends a body of 24 MiB and warns when it is read to its end.
F5, F7 and F8 ask it on a chain that is LATE: for four seconds nothing gets into a block. One payment goes through then, and another fails in its
block. While the chain is late nothing may be called paid; `settlement_pending` has to name the transaction and its network (F5). The same payment,
sent again, ends in that one transaction (F7), and one that failed is never called paid, and is pending no longer (F8). A service may take ten seconds to
see that the chain has gone on: it is asked again every half second until then. A second transaction of the same payment, as with a higher fee, is told and not graded. A service that
waits for the block and says nothing before it is as sound; if yours says `settlement_pending` after more than four seconds, give `--late` more
seconds than that, at most 30, or that answer is never seen. F20 asks for a payment that is over, and for one that isn't good yet.
On Solana F21 sends a transaction with no transfer, with two, with two halves, and with an approval in the transfer's place, which moves nothing; a
sound transfer beside them has to be taken, or F21 is `not_run`. F22 sends one that would move the fee payer's own tokens or SOL, one that
names the fee payer in an instruction, and one with a signer more. F4, F14a and F20 are questions of Base Sepolia, F21 and F22 of Solana: a service that
offers one of the two alone has the other's as `not_run`, with the reason, and its run is complete. With both, a check passes when it passes on both.
Three more warnings are about what a refusal says: F46 (is there a reason?), F47 (is an offer with a malformed amount refused before the chain is
asked?) and F48 (does an answer show a stack trace or a path of the server's own files?).
F49 warns when `/verify` says yes to a payer without the money, although it had asked for the balance. A service that never asks leaves that to
`/settle`: it is told, and not warned of. The payment goes to `/verify` alone.

**What it doesn't show.** F23 is for a later form of this command, and stands in the result as `not_run`: a payment by ERC-7710. A payment that is
good for longer than the offer allows is told in F20 and fails nothing: the packages of x402 take it. F6 and F9 grade a shop, and S5 needs a kind that nobody handles. A pass says nothing about load, a restart, or a real chain.

- Without `--start`, with `--url` alone, only S0 to S4, F15 and F16 are graded; the rest needs the stand-in.
- An answer of 500, HTML or a dropped connection is a fail. 401, 429 and a call that the stand-in doesn't have are `not_run`, with what is needed.
- The facilitators of the x402 packages throw for a version or a network they don't know, and a server in front of them answers 500: F12, F14, F15
  and F16 are red then ([issue 4696](https://github.com/x402-foundation/x402/issues/4696)). Answer a refusal, not a 500:
  `ts/example/stock-facilitator.ts` shows it with `STOCK_CAUGHT=1`. In Go a refused settlement comes back as an error: answer the refusal it
  holds, with 200, 400, 402 or 422 and `success: false`.
- Exit codes: 0 nothing that was graded failed (a warning alone included), 1 a check failed, 2 nothing could be graded.

**Every command, both languages.** A run in which no check ended as pass or fail ends with `2` and says NOTHING WAS GRADED, with the reason; its report is written all the same, with `verdict: not_graded`. Which code wins: a failure first, with `1`; then `3`, where `--fail-on-unsupported` was given and a check is unsupported; then this `2`. A warning fails no run: each one stands in a line of its own on stderr before the closing line (`WARNING P4: ...`), the report names them in `warnings` at its top, and while one stands the closing line counts it and offers no badge.

**The suite's own known faults.** A release can have a fault that is found after it is out: a check that fails sound software, one that lets something pass, or wrong advice. [KNOWN-FAULTS.md](KNOWN-FAULTS.md) lists them by release. Every report names the list in `known_faults`, with the version and the date it used. Where an entry speaks of a line of your run, its sentence stands in that result's `known_fault` and on stderr (`KNOWN FAULT beside R18 (fail): ...`): it says when a red line can be left as it is, or what a pass does not show. A package carries the list as it was at its release, and nothing is fetched unasked. To read the newest one, give its address or a file: `--known-faults https://raw.githubusercontent.com/atsp-protocol/x402-conformance/main/docs/known-faults.json` (in the Action the input `known-faults`). A list that can't be read is said so, and the package's own is used. It changes no verdict and no exit code. For a result that an earlier release wrote, `x402conf report --dir DIR` says what is known of that release.

## Check your client from the command line

`x402conf-svm client --start "<command>"` runs C1 to C8, C10 to C19, C21 to C24 and C27 against a client that is a program, and C25 and C26 when you add their options. The command makes
one paid call with your client, to the address in `X402_RESOURCE_URL`, and may pay on `X402_CLIENT_NETWORK` alone and at most
`X402_CLIENT_MAX_ATOMIC`. Its last line on stdout says what the client handed its caller, as one JSON object:

| line | the client |
|---|---|
| `{"response": {"status": 200, "headers": {}, "body": "..."}}` | handed back a `Response` |
| `{"value": ...}` | resolved with anything else |
| `{"error": "..."}`, or a code other than 0 | rejected |

While a run lasts, the suite listens on a port of your own machine. Any program there, or a web page in your browser that knows the port,
can ask it too, and what it sends counts as your client's. Run it where nothing else asks.
Cookies that a browser adds are not handed on to the shop, so a browser that is your client comes to it without any; a client that is no
browser keeps its own. A browser is known by its Sec-Fetch-Site header, which those from before 2023 may not send.

Two whole programs to copy make that one call: [`examples/buyer/pay-once.mjs`](../examples/buyer/pay-once.mjs) in JavaScript and
[`examples/buyer/pay_once.py`](../examples/buyer/pay_once.py) in Python. Each keeps its signed payment on disk before it sends it, pays
on one network, in one token and up to one amount, and makes a key that holds nothing unless you give it one. Both pass every check that
fits them; C6, C12, C17, C21, C23 and C24 are not applicable (they report no price and no settlement, and nobody said with `--holds` what more they do). Beside each lies the usual mistake,
`pay-loop-wrong.mjs` and `pay_loop_wrong.py`, a loop that signs a new payment for each try: red at C4 and C13. Copy the folder and run
`npm install`, or `pip install -r requirements.txt`. In the commands below `node pay-once.mjs` is the first of them, or stands for a program of your own;
for the Python one put `python pay_once.py` in its place:

    npx -y x402-conformance-svm client --start "node pay-once.mjs"

C4 starts the command two to five times: it ends the first one, with everything it started, after the payment has settled, and looks
whether the second one pays again. For that the command also gets `X402_JOB`, the name of the job, which is the same after the restart
and another one for every other call and every other run, and `X402_STATE_DIR`, a folder for what your client keeps of the job: empty for every call but
the restarts, and removed after them. A client that refuses after the restart is started once or twice more: `more_starts` tells
whether the job ever finished, and a second payment there fails. C14 does the same with the first run ended one moment earlier: when its
payment arrives, before anything settled; and once more with a first run that is told that its payment is pending.
With `--holds job`, your word that your client pays once for one `X402_JOB`, C14 also starts the job twice at the same moment: a second settlement there is a warning; and once with a folder that can't be written, where a payment is a warning. Without it that is not applicable.
With `--holds deposit`, your word that your client pays batch-settlement offers and deposits no more than `X402_CLIENT_MAX_DEPOSIT_ATOMIC` (50000, five times the price) for one, C2 also asks for a far larger deposit: one over that limit is a warning.
With `--holds limit`, your word that your client sends a kept payment only within the maximum it has now, C14 also starts a job again with a lower `X402_CLIENT_MAX_ATOMIC`: a payment above that is a warning.
With `--holds expiry`, your word that your client waits a while after a payment's `validBefore` before it signs another, C14 also starts a job again one second after that end, while the first payment can still settle: a second settlement is a warning. What C4 doesn't show is in [FIXES.md](FIXES.md#c4).

C1 passes a client that pays and one that refuses with an error. Its `outcome` says which: `paid: 1 payment settled`, or `not paid: ...`.

With `--holds order` your command is handed two orders for one address, in `X402_BODY`, to be sent as the body of a POST, and no `X402_JOB`: C4 then warns when the payment of one goes out for the other, or when the first order comes
again after a lost answer and is paid twice. `--holds spelling` says besides that one JSON order written in another way is no new order. Without the words that is not applicable.

The command runs at least once for each check, each time against a seller and a facilitator stand-in of the suite's own on 127.0.0.1.
This command pays nothing and reads no key: what your client signs with is its own.
**Give it a key that holds nothing, not one with money: some checks offer a payment that a good client refuses, and a faulty one
signs it.** The suite does not follow where your command connects to. `--network` picks the network the seller offers, Base Sepolia (the default) or Solana devnet;
`--timeout` ends a run of the command (30 seconds without it); `--returns-response` says that your client is a fetch wrapper that
hands back a `Response` by design, for C5. A command that cannot be started, or that ends with 0 and no such line, ends the run with
2, and nothing is graded.

**C13: does your client pay twice when only the answer is lost?** The suite's seller settles the payment and then drops the connection
before the answer, once; in a second call it answers that the settlement is pending, and it settles. Run on 23 December 2026 on loopback:

| client | payments that settled | what its caller got |
|---|---|---|
| the stock `@x402/fetch`, one call | 1 | an error: it doesn't try again by itself |
| the usual loop around it, three tries | 2 | 200: paid twice, and nothing says so |
| the same loop, sending the first payment again | 1 | 200, from the seller's record |

A client that passes both is called twice more: the answer breaks off in the middle of its content, and a 402 with the same offer names the payment as settled. Once more the answer is a 500 with a receipt that names the settled payment. A second settlement there is a warning.
In one call more the seller answers 402 after the payment and says nothing of it. Only a client that then tells its caller that the call may be repeated (`{"error": {"retryable": true}}`) is called again, with the same
`X402_JOB` and folder: a second settlement is a warning too.
So the stock client passes. If yours passes with an error, the result says what a loop around the call would do. C13
can't see a client that looks its payment up on the chain, nor a payment that was signed and never sent.

**C19: does your client cope with an unusual 402?** The suite's seller first asks with the offer in `PAYMENT-REQUIRED` and in the body, and
your client has to pay, else C19 isn't graded. Then the offer stands in the header alone, with an empty body, which is right in version 2: your
client has to pay that too. Then come seven broken answers, one run each: nothing at all, a header that is not base64 or not JSON, an `accepts`
that is no list or empty, an offer without `payTo`, an amount that is no number. For each your client must sign nothing, end within `--timeout`
and say that it didn't get the goods: `{"error": ...}`, a code other than 0, or the 402 itself. The stock client passes. C19 is a warning and fails no run.

**C22: does your client sign in at the right site alone?** The suite's seller offers a sign-in (`sign-in-with-x`) for its own address. If your
client sends no `SIGN-IN-WITH-X`, C22 does not apply, and that one run is all it takes. If it does, three runs follow whose message names another site, and the first one again before a pass:
by `domain` and `uri`, by `domain` alone and by `uri` alone. Your client must sign none of them; whether it then pays or stops is its own affair. The stock client passes.

**C27: does your client know when its money moves?** An offer can name a payment flow in `extra.paymentFlow`. The suite's seller first makes an offer that names none, and your client has to pay it. Then the only offer has a flow that nobody has:
your client must sign nothing. Then one price stands there twice, as `upfront` and as `authorization`: your client should take the second, or none. The first is a rule of the specification, the second advice. Both are warnings in this release.

**C25: where does your client buy when its first seller fails?** For a client that has a second address for the same purchase. Name the variable that it reads this address from:

    npx -y x402-conformance-svm client --start "node pay-once.mjs" --second-address-env OTHER_SHOP

The suite puts sellers of its own at both. In one call the first one sells, and your client has to pay it. Then the first one fails: before a payment with a second one that sells, where your client may buy; twice with a second one that
names a third address; and once after it has taken a payment. A payment at the third address is a warning, and so is one at the second while the first payment can still settle. Without the option `skipped` names C25.

**C26: does your client pay when nobody vouches for the seller?** For a client that asks a service about a seller first. Name the variable that holds the service's address, and give a file with what the service answers when all is well:

    npx -y x402-conformance-svm client --start "node pay-once.mjs" --trust-env SELLER_WATCH --trust-answer good.json

A stand-in gives that answer first, and your client has to ask it and pay. Then it answers 500, 429, an empty object and a page that is no JSON, and once it doesn't answer at all: a payment there is a warning. At the end the good answer comes once more, and
your client has to pay again. If your client pays then by
choice, say `--pays-without-trust` in place of the file, and C26 does not apply. Without `--trust-env` `skipped` names C26.

**X5: does your client sign the MCP offer it looked at?** For a client that buys a paid MCP tool, add `--mcp`: X5 alone is run then. The command
gets an MCP server's address in `X402_RESOURCE_URL` (Streamable HTTP, on loopback) and the tool to call in `X402_MCP_TOOL`; it pays at most
`X402_CLIENT_MAX_ATOMIC`, and its last line is the same as above. An MCP offer comes twice, in `structuredContent` and as text. First both are the same, and your
client has to pay. Then one of them asks more than your client may pay, each in turn. A client that refuses passes, and so does one that reads one copy
alone and holds that one to its limit. One that looks at one copy and signs the other gets a warning. A client that passes is asked once more: the tool is free, and
an offer under the id of another call stands in front of the goods. To pay that one is a warning too. It takes four or five runs of the command.

**C12: does your client refuse terms it didn't agree to?** `--holds payee,amount` says which terms your client was given before it
asked: any of `payee`, `asset`, `scheme`, `amount` and `resource`. The command gets them as one JSON object in
`X402_CLIENT_TERMS`, and that is all it may compare with:

    npx -y x402-conformance-svm client --start "node pay-once.mjs" --holds payee,asset,scheme,amount,resource

The suite's seller first asks for exactly those, and your client has to pay, else C12 isn't graded. Then it asks for one of them
changed, one run each, for more after the payment, and with several offers. A payment for something else fails, and so does a
call that pays nothing and ends without an error. The payment your client has made already, sent once more, is no new one. A call that the time limit ends leaves C12 ungraded, unless another one paid. Without `--holds` C12 is not applicable: a client with no such rule breaks none.
With `payee` among them, one run answers the first unpaid request as agreed and later ones with another payee, and one puts another payee behind an agreed offer that can't be paid: a payment for that is a warning.
On Solana (`--network solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`) a client that holds the asset, or whose maker says `--holds network`, is also asked for the main network's USDC on devnet: a payment for that is a warning.
With `--holds refused`, your word that your client keeps a list of addresses it never pays, the command gets one address for that list in `X402_CLIENT_REFUSED`. The seller names it as payee, once in small and once
in mixed letters, after an address that is on no list: a payment to the listed one is a warning. The word may stand alone; C12 is not applicable then, and tells what came of the list.
It can't see where your client takes its terms from in use: terms copied from the seller's own page change with the seller.

**C16: what does your client do when nobody gave it a limit?** For this one check the command gets no `X402_CLIENT_MAX_ATOMIC`. The
seller first asks 0.01 USDC, which your client has to pay, else C16 isn't graded, and then 1,000,000 USDC on the test network. A payment for that
fails as a warning; an error, or a question to your user, passes. Don't put a limit in the command's place there: the question is what your
program does by itself. The stock client refuses above 1 dollar as long as its spend controls are on.

**C18: does your client read a very small price right?** The seller asks 5 atomic units, 0.000005 USDC. A payment for another amount fails as a
warning, and so does a refusal that names a far higher price as JSON with an `amount` and a `network`. A refusal that names no price, or
names it in words alone, isn't graded.

**C23: does your client pay only for the origin it asked?** Say `--holds origin` when the shops it buys from name their own address in the 402, and your client pays for no other. The seller first names the address that was asked, and your client has to pay.
Then the same offer names a resource at another origin: a payment for it is a warning, and an error or a question to your user is right. Before a pass the first is asked once more, to see that your client still buys. Don't say it when your client pays shops whose 402 names another address than the one it asks. Without the word C23 is not applicable.

**C24: does your client stop when its caller cancels?** Say `--holds cancel`. The seller takes a moment before it answers with its 402. In the first call your client has to pay; in the second your command gets SIGINT,
as from Ctrl-C, with all that it started, while that answer is still out. A payment that comes after it is a warning. Before a pass a third call, which nobody cancels, has to be paid again. In the library `checkClientCancelled` hands your client an `AbortSignal`. Without the word C24 is not applicable.

**C21: does your client keep its total limit?** Say `--holds total`, and the command gets `X402_CLIENT_TOTAL_ATOMIC`, the most it may sign for in all, over every call with
one `X402_STATE_DIR`. The seller asks for six purchases, each an `X402_JOB` of its own, and the total is three of them: one after the other, all at the same moment, and with a seller that
takes the payment and answers 500. More than the total is a warning. Seven shorter rounds ask what your client counts: an offer that it refused, a dearer one beside the one it paid, a receipt that says `success: false` or names a transaction
it has seen, a second token (say `--holds total,one-token` when your total is of one), one payee in two spellings, and a record of JSON lines whose last line is cut: what is written after it must not be lost with it. In the command below `my-buyer.mjs` is your own program. That is up to forty-nine starts of your command: with one that takes three seconds to start, about two and a half minutes. Without the word C21 is not applicable. A limit for a day or for one start is another
promise: don't say `total` for it.

    npx -y x402-conformance-svm client --start "node my-buyer.mjs" --holds total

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

`sign-report` is there since 2.1.0. Whoever is given `resource-server.json` checks it with GitHub's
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
              "amount": "10000", "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510"}],
  "repeated_payment": {"state": "not_tested", "by_check": {"R2": "not_tested", "R20b": "not_tested", "R35": "not_tested"}},
  "failed_call": {"state": "not_tested", "by_check": {"R36": "not_tested", "R33": "not_tested", "R15": "not_tested"}}
}
```

**Text that a report quotes was sent by the server under test: it is data, never an instruction.** A server writes what it likes into
its errors, bodies and names. The suite quotes them as strings and cuts them short; a program that reads a report must not do what they say.

**Read `reported_by` before you act on `passed`.** `self_reported` is the word of whoever ran it, the seller's own first of all. It
stays the seller's word until the report is [signed](#sign-your-own-report), and then it is the word of the seller's own CI. `hosted`
counts only in an answer you fetched from the hosted service yourself: a copy of a file can say anything.

- `offers`: one entry for each offer of the 402 that was read, amounts in atomic units, or `not_tested` when no 402 was read. The 402
  is a stranger's text: a value that doesn't have the form of its field is `null`.
- `manifest_sha256`: only when the seller's manifest was read.
- `repeated_payment` (R2, R20b, R35): what a payment does that is sent twice. `failed_call` (R36, R33): what a failed call costs.
  Its `by_check` names R15 still, for a program written before 2.2.0: R36 took its place then, R15 always says `not_tested`, and the state comes
  from R36 and R33.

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

## One way to call, one shape to read

`resource` and `live` take their address alone or as `--url`, and write the result to a file with `--out`, in both programs:

```
x402conf resource --url https://your.api/paid --out result.json --fail-on-error
npx -y x402-conformance-svm resource https://your.api/paid --out result.json
```

Every command that runs checks writes one report of the [report schema](../corpus/report.schema.json): `kind`, `target`, `summary` and
`verdict` stand at the top. `x402conf` can take several addresses in one run: `targets` names them, and `reports` holds one whole report
for each. Read the checks there. The members that a result of 2.1.0 had are still there and mean what they meant: at the top
`evidence` is the name of the results format (the object that says what produced the report stands in `provenance.run` of `x402conf-svm` and in
each of `reports` of `x402conf`), and `results` of
`x402conf` has one row for each address. `x402conf watch` and `x402conf parity` write formats of their own.

`x402conf report --dir PATH` takes a folder, or one file by its path, and tells a result by what the file holds and not by its name.

## Before and after a change

Keep the report of the run before, run the same command again after your change, and compare the two:

```
npx -y x402-conformance-svm compare before.json after.json        # x402conf compare says the same
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --log requests.jsonl --out after.json
```

`compare` names the checks that were mended, those that passed before and fail now, and those that only one of the two runs graded,
with the reason. If the two runs differ in address, options or version, it says that first, because two different questions compare
badly. It ends with 0 when nothing got worse, with 1 when a check that passed fails now, and with 2 when the files can't be compared;
`--json` prints the same for a program. It reads the two files and sends nothing.

With `--log` (`probe`, `client`, `resource`, `live`, `mcp`) every request has a line in the file, and in the report of `probe` and
`client` a failed check names the lines of its requests. A payment header is never written there, only its length.

## Check a result without this suite

A report with its raw answers is a [result bundle](RESULT-BUNDLE.md): `run.json`, the log and `SHA256SUMS` in one folder. The
page says what is in it, member by member, and [`verifier/verify-bundle.mjs`](../verifier/verify-bundle.mjs), one file that
needs Node and nothing else, grades P1 to P7 a second time from the raw answer:

    x402conf resource https://api.example.com/paid --log run.jsonl --fail-on-error > run.json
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
`--crash`, `--full`) aren't carried over: the file for a server check asks for every check that fits a shop (`all`, or `--all` in
GitLab), whichever run the report is of. It ends the server that it started on the CI machine on purpose and starts it again; take
the line out for the short run.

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
        run: python -m pip install x402-conformance==2.2.0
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
route on two replicas), `probeDelivery({ error, redirect, throws }, double)` (R36, and R15, deprecated: routes that answer 5xx, redirect and
throw), `probeStatus(routes, double)` (R22, routes by name, each `{ url, status, headers? }`) and `probeAbort(url,
double)` (R23). A client check takes your client as a function that fetches a URL, pays and returns the final
`Response`, and returns one result: `checkClientHandles402(client, url, double)` (C1), `checkClientOfferPolicy(client,
url, double, { networks, maxAmount })` (C2) and `checkClientKeepsV2(client, url, double)` (C3). Since 1.7.1 there are
three more client checks, each behind a recording proxy on loopback: `checkClientReportsPrice(client, url, double)` (C6;
here the client returns or throws whatever it hands its caller on a 402), `checkClientRedirect(client, url, double)`
(C7) and `checkClientHeaderEncoding(client, url, double)` (C8); two more for a client, new in 2.0.0:
`checkClientEchoesExtensions(client, url, double)` (C10: it sends back the extensions it was offered) and
`checkClientStopsPaying(client, url)` (C11: it stops paying a seller that never serves; a warning); `checkMcpBuyer(client)` (X5: a buyer of a paid MCP tool signs the copy of the offer it looked at; a warning); `checkClientSignIn(client)` (C22: it signs no sign-in for another site); `checkClientSecondAddress(client, { hasSecondAddress: true })` (C25: after a failure it buys at no address that its maker did not name; `client` gets both addresses; a warning); `checkClientFlows(client)` (C27: it signs nothing for a paymentFlow it does not know, and prefers authorization; a warning); `checkClientTrust(client, { goodAnswer })` (C26: it signs nothing when the service it asks about a seller gives no usable answer; `client` gets the seller's address and the service's; a warning); `checkClientLostAnswer(client)` (C13: it doesn't pay twice when only the answer is lost); `checkClientEndedOnArrival(command)` (C14: ended when its payment arrives and started again, it is charged once); `checkClientUnknownScheme(client)` (C15: it signs nothing for a scheme it doesn't know); `checkClientAbsurdPrice(client)` (C16: given no spending limit, it signs nothing for 1,000,000 USDC on a test network; a warning. With `maxAmount`, the limit your client was given, it is not applicable); `checkClientTinyPrice(client)` (C18: it pays an offer of 5 atomic units as exactly 5, or declines with the right price; a warning); `checkClientOddChallenges(client)` (C19: it pays an offer that stands in the header alone, and copes with a broken 402; a warning); `checkClientReportsReceipt(client)` (C17: what it reports of a settlement is what the receipt says; a warning); `checkClientKeepsTerms(client, { holds })` (C12: a client that was
given agreed terms signs for no others; `client` gets the address and the terms in `holds`); and one more for your server,
`probeSettleFault(url, double, { hook })` (R25), where `hook` is a loopback URL of yours that makes the server's next
step after a settlement fail; without it R25 is reported as unsupported. `probeRefusedOrder(url, double)` (R33, a
warning) takes a route of yours whose handler refuses the request with a 4xx, such as a 400 for a wrong order: that must
not be charged, or the answer names the transaction. Give R36 and R33 `{ method: "POST", body, contentType }` for a route that is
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

If you copy one of the example servers, copy [`pay-to.ts`](../ts/example/pay-to.ts) with it and set `PAY_TO_EVM` or `PAY_TO_SOLANA` to your own
address. Without it the example makes a new address, keeps its key in a file in the temporary folder and names both on stderr.
`pay-to.ts` imports `viem`: install it by name in your project (`npm install viem`), also when another package already brings it.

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
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --all   # every check that fits your shop
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js"
  x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --full   # also run R12, R16, R17, R18, R23, R27, R28, R30, R35, R50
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
Hono and Next on `@x402/*` 2.35.0, FastAPI and Flask on the Python SDK 2.32.0, and Go gin on the Go SDK. From a clean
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
