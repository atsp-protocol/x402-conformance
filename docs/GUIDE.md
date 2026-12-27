# x402 Conformance: the full guide

Everything the [README](https://github.com/atsp-protocol/x402-conformance#readme) used to hold, unchanged, one section per heading. The README is the short front page; this page has the detail.

# x402 Conformance

## 60-second quickstart

See it work first, with nothing to set up: no project, no wallet, no chain, a few seconds each.
The demo prints a table and writes no file. `--json` prints its report instead; for a file, `x402conf-svm demo` takes `--out FILE` and `x402conf demo` takes `--dir DIR`.

```
npx -y x402-conformance-svm demo                       # R0-R10 against a bundled mock server behind a facilitator double
pipx run --spec x402-conformance x402conf demo         # S0-S4, P1-P7, P11, P12 on a mock, then the offline self-test: F1-F15, F20-F24, F3a, F14a, S5
npx -y x402-conformance-svm demo --fault serve_on_any_settle   # what a failure looks like, with a fix link per check
```

Then point it at your own code:

```
pipx run --spec x402-conformance x402conf live https://x402.org/facilitator --fail-on-error  # a facilitator's GET /supported
pipx run --spec x402-conformance x402conf resource https://your.api/paid-route --fail-on-error  # your 402 answer, one unpaid GET
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --all   # every check that fits your shop; it ends your server on purpose and starts it again
```

If your server sells one paid route alone, add `--one-route`: without that word, or two routes to compare, the report reads `complete: false`.

In CI, save this as `.github/workflows/x402-conformance.yml`:

```yaml
name: x402 conformance
on: [push, pull_request]
jobs:
  x402:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: atsp-protocol/x402-conformance@v2
        with:
          resource-url: http://127.0.0.1:4020/paid   # your paid route
          start: node server.js                      # must use X402_FACILITATOR_URL as its facilitator
```

**From your test suite, agent or CI system:** [docs/USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md) covers vitest, jest, node:test, Hono,
Express, pytest (FastAPI, Flask), MCP clients, the Vercel AI SDK, LangChain, Docker and GitLab CI, with the same checks and
report everywhere. Failures you choose to share build the public
[corpus](https://github.com/atsp-protocol/x402-conformance/tree/main/corpus) of recorded x402 failures.

## Security research and confidential assessments

**Find out whether an x402 issue affects you before it is public.**

Behind the public checks is a security research pipeline run through coordinated disclosure. Findings across the core
SDKs (TypeScript, Python, Go), third-party SDKs and open-source facilitators go to their maintainers privately first,
through GitHub's private vulnerability reporting where the project has it. Each one becomes a public check here once it is
published and its fix has shipped. Nothing unpublished is described in this repository or shipped in the suite.

**Full External Assessment.** The hosted MCP surface can sell one paid run on testnets, `x402_full_run` or
`GET /full-run`. It runs the read-only checks a hosted process can run on one URL: P1-P7, P11-P13 and P15
from one unpaid GET, and, when the origin serves a
[permission record](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/mcp/README.md#hosted-permission-record),
R16a and R24, plus D1 for a facilitator that serves one. It is not a run of all the catalogue's checks: the rest need a
local run or your own CI, which stay free.

**Confidential assessments.** With your written permission, I run the relevant private checks against your server,
client, facilitator or integration:

- only checks validated against real vulnerable code and a working fix;
- on your own code, locally, or against the endpoints and limits you set;
- findings sent to you privately, with reproduction steps, a suggested fix and a rerun once you have fixed them;
- under an agreed confidentiality and disclosure embargo.

**Custom private runs and advisory work.** Runs built around your stack (your scheme, chains, facilitator and
deployment), and advisory work on x402 integration and hardening, as capacity allows.

The basic conformance run stays free. **To ask:** open an issue titled "Assessment request" with no technical detail,
and I'll reply privately. Please keep vulnerability details out of public issues; see
[SECURITY.md](https://github.com/atsp-protocol/x402-conformance/blob/main/SECURITY.md).

*Whether a finding applies to your implementation is established during the assessment.*

Project page with the checks and the latest results: https://atsp-protocol.github.io/x402-conformance/
Release map: [RELEASES.md](https://github.com/atsp-protocol/x402-conformance/blob/main/RELEASES.md). What the suite covers, check by check: [docs/COVERAGE.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/COVERAGE.md).
How the project is run: [GOVERNANCE.md](https://github.com/atsp-protocol/x402-conformance/blob/main/GOVERNANCE.md).

The current check and task counts are on the [front page](https://github.com/atsp-protocol/x402-conformance#readme).

**For agents:** [AGENTS.md](https://github.com/atsp-protocol/x402-conformance/blob/main/AGENTS.md) and the machine-readable [`agent/`](https://github.com/atsp-protocol/x402-conformance/tree/main/agent) surface give an agent the whole adoption workflow in one file, [`agent/adopt.json`](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/adopt.json): run the checks, register the CI workflow, get on the matrix and [ADOPTION.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ADOPTION.md). Start at [`agent/index.json`](https://github.com/atsp-protocol/x402-conformance/blob/main/agent/index.json); [`llms.txt`](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/site/llms.txt) indexes the docs for LLMs.

## Who should use this

- **Resource-server builders** selling an API over x402. The probe puts a misbehaving facilitator in front of your paid
  route and fails your build if you would serve content on a `/settle` timeout, a broken answer, `settlement_pending`,
  an on-chain failure or a duplicate payment. `resource` checks that your 402 answer is well formed on any network.
- **Facilitator operators.** `live` checks your public `GET /supported` (shape, CAIP-2 IDs, Solana fee payers) with one
  GET, and `devnet` runs the safety suite over real `/verify` and `/settle` against a facilitator you run.
- **SDK and middleware maintainers.** Run the probe against your framework's example server in CI. The repo's own CI
  runs it against the stock `@x402/express` middleware on Solana devnet and Base Sepolia.

## What it catches

**One word, two addresses.** `x402conf live` (Python) asks a payment service for its `/supported`: S0-S4. `x402conf-svm live` (TypeScript) asks a paid route: P1-P7, P11-P13, P15, R16a, R24.
In Python a paid route is asked by `x402conf resource`. Give either `live` an address of the other kind and its report says which command is meant, in the detail of P1 or S0 (`other_command`), and on stderr.
**What an unpaid pass leaves open.** A pass here (S0-S4 on `/supported`, the P checks on a 402) says nothing of whether payments are judged and settled rightly. For your payment service that is `x402conf facilitator`, for your shop
`x402conf-svm probe`: both on your own machine, with no funds and no chain. Devnet with test money (`x402conf devnet`) is one step further.

**Facilitators, live, read-only (`x402conf live`, one `GET /supported` each):**
- **S0** the endpoint doesn't answer HTTP 200 with a JSON object (an error page, or credentials needed). An address that gives no answer is not graded
- **S1** the response is missing `kinds`, `extensions` or `signers` (a V1-only facilitator is graded against V1, which defines `kinds` only)
- **S2** a V2 network isn't written as a CAIP-2 ID
- **S3** a Solana kind uses an old V1 name such as `solana-devnet` instead of the published ID
- **S4** a Solana `exact` kind has no valid fee payer (error), or its fee payer isn't listed under `signers` (warning:
  the spec doesn't say it must be, I infer it from what `signers` is for)

**Any paid URL, read-only (`x402conf resource`, one unpaid `GET` each, or one `POST` with `--method POST --body FILE`
for a route paid on POST only), any network, V1 or V2:**
- **P1** an unpaid request isn't answered with HTTP 402
- **P2** there's no `PAYMENT-REQUIRED` header (V2) or V1 JSON body, or it doesn't decode
- **P3** `x402Version`, `resource` or a non-empty `accepts` is missing
- **P4** an `accepts` entry lacks a required field or has the wrong type (amount in atomic units, CAIP-2 network, timeout)
- **P5** a scheme-specific field is missing: `extra.name` and `extra.version` for EVM `exact` (EIP-3009),
  `extra.feePayer` for Solana `exact`
- **P6** the `PAYMENT-REQUIRED` header is over 8 KB (warning) or 16 KB (error): common proxies and servers reject
  headers that large
- **P7** an offer whose scheme defaults to a non-authorization flow (`upto` on Solana) doesn't declare
  `extra.paymentFlow` (warning; V2 §6.1 says it must, the upto SVM scheme text says it may be omitted)
- **P9** the bazaar discovery `info` in the 402 (the `info.input` example) doesn't validate against the `schema` that
  ships with it, so a catalog that validates it may skip the listing (only when the 402 carries the extension)
- **P10** with `--well-known`: the host's `/.well-known/x402` doesn't list the paid URL, lists URLs off its own host,
  or declares terms no live offer matches (warning; one extra `GET` per origin). Only that one address is asked. A 404
  there is no fault, since no manifest is owed, and P10 grades nothing; the run says so in a line and in its `manifests`
  list. Some sellers serve `/.well-known/x402.json`: name a manifest at another address of the same origin with
  `--well-known-url URL`
- **P11** a JSON body beside `PAYMENT-REQUIRED` states another network, asset, recipient or amount than the header
  (warning; the spec leaves the body to the server, and a client that reads it is misled)
- **P12** the 402 took more than 10 seconds (warning; the spec sets no time, and many clients stop waiting by then)
- **P13** the bazaar declaration names a field `bodyFields`, or a pattern in its schema holds a NUL escape (warning;
  your own schema allows it, so P9 passes, and a catalogue may still drop the route; only when the 402 carries the
  extension)
- **P14** the request you declared, with `--method POST --body FILE`, was answered 400, 404 or 405 where a 402 is due
  (warning; refusing an empty or invalid body before payment is right and is never graded)
- **P15** an EVM exact offer states another EIP-712 name or version than its token contract signs under, so every
  payment for it is refused (graded for the tokens whose domain the suite has read from the contract)
- **P17** with `--advertised FILE`, alone, in both commands and in the Action: an address in your own list of what you
  advertise doesn't answer 402 with the terms the list gives ([ADVERTISED.md](ADVERTISED.md))

Which of them `x402conf resource` grades, by what the address answers and by what you add (`--list-checks` names every one it can run):

| what the address answers, or what you add | checks |
|---|---|
| a 402 with `PAYMENT-REQUIRED` | P1, P2, P3, P4, P5, P6, P7, P11, P12 |
| a 402 of version 1, in its body alone | P1, P2, P3, P4, P5, P12 |
| another status, or no answer | P1 alone |
| the 402 carries the extension `bazaar` | also P9, P13 |
| the 402 has an EVM offer of the scheme `exact` in a token whose domain the suite has read, such as USDC on Base | also P15 |
| `--method POST --body FILE` | also P14 |
| `--well-known` or `--well-known-url URL`, and the manifest is there | also P10 |
| `--unpaid-head`; off loopback only with `--operator-permission REF` | also R16a |
| `--malformed-header`; not with `--method` | also R24 |
| `--advertised FILE` | P17 alone |

No other option adds a check: `--openapi` notes where your own lists differ and grades nothing.

Live targets are paced: at least 5 s between requests to a non-loopback host (`--min-interval`), an optional cap on the
whole run (`--max-requests`), and one line per request on stderr. `x402conf-svm live --url <paid-url>` adds R16a and
R24 to P1-P7 against a server you may test, unpaid, in 16 requests (28 when the route advertises both V1 and V2);
`x402conf resource --malformed-header --unpaid-head` does the same in Python, in 14 (one GET per value, with no control after them). HEAD is not a GET, so off loopback R16a runs only with `--operator-permission <ref>` (the
operator's written permission) and is skipped without it. `x402conf-svm mcp --url <mcp-endpoint> --tool <name>`
calls a paid MCP tool once, unpaid, and grades X1 and P3-P5 and P7 on the offer in its result (`--no-initialize` for a
server that needs no session: one request).

**Your resource server, under fault injection (`x402conf-svm probe`, R0-R11, R14 and R20):** the probe starts a facilitator double
on loopback, points your server at it through `X402_FACILITATOR_URL` and pays your route with test payloads on
**Solana devnet or Base Sepolia (`exact`; EVM via EIP-3009)**. Your server must:
- **R0** answer an unpaid request with a 402 offering one of those networks. If it offers neither, the result is
  **unsupported**, not failed: nothing was graded
- **R1** serve a settled payment, and use the double (if it serves without calling the double, the probe stops: the
  remaining checks would mean nothing)
- **R2** serve the same payment at most once
- **R9** also: when several payments of one payer come at once and the money is enough for one, serve the settled one alone
- **R3-R9** not serve when `/settle` never answers, answers an HTML 502, a 503 with a success body, a non-JSON page, a
  truncated body, `settlement_pending` or `invalid_transaction_state`
- **R10** send a `PAYMENT-RESPONSE` header that decodes to `success: true` with the content
- **R11** bind each payment to the request it pays for (give the routes with the binding options): a payment for a
  cheap route is refused on a dearer one (R11a), an altered `payTo`, asset or network is refused before `/settle`
  (R11b), a payment for the cheaper method (R11c) or query (R11d) is refused on the dearer one, an encoded separator
  or dot segment in a parameter never reaches a paid handler unpaid, nor does one below a free address of yours that you name with `--free` (R11e), and sign-in-with-x access is recorded for
  the route that was priced and settled, not the client's `resource.url` (R11f)
- **R11i** let a sign-in after a purchase open what was bought, not the same path at another price by its query or its method. Asked with
  `--by-query` or `--by-method`, where both answers declare sign-in-with-x (`probeBinding`; a warning)
- **R14** survive a crash between a successful `/settle` and the response (add `--crash`): the probe kills your server
  while `/settle` is answering and again as the response starts, restarts it and presents the same payment. It must
  not settle again or ask for payment again, and must either deliver once (from an idempotency record) or refuse and
  name the transaction or payment id so it can be reconciled. With `--start` the probe restarts that command; for a
  server it didn't start, give `--crash-kill` and `--crash-restart`
- **R20** with `--retry`, never charge one request twice when the client times out before `/settle` answers and
  retries: a retry with a fresh payment under the same payment-identifier id is not settled again (R20a), and a retry
  resending the same signed payment is refused as a duplicate by `/settle`; both get the earlier result (R20b). R20c
  grades the fresh-payment retry for safety only: a refusal with 409 (or a 4xx naming the id) passes it, as long as the
  retry is never settled. R20d sends a payment again whose first try died in the verification: nothing was taken, so
  the second try must be served, settled once and named (a warning). The same check grades a client's own retry (`checkClientRetry`): it must resend the payment
  or keep the payment id

**Your resource server and client, from code (new in 1.5.0, R17 to R19 in 1.6.0, C6 to C8 and R25 in 1.7.1, the rest below in 1.7.0):** these
checks are functions that `x402-conformance-svm` exports. The CLIs, the Action, `runConformance`, the pytest plugin
and the MCP server don't run them, except R16a and R24, which `x402conf-svm live` and `x402conf resource
--unpaid-head --malformed-header` also run, and X1, which `x402conf-svm mcp` runs on a live tool (above). Start the facilitator double with `startDouble()`, point your server or client at
its `url` and pass the double to each check ([docs/USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md#checks-you-call-from-code) has an example).
Your server must:
- **R12** settle one payment-identifier id once when eight requests carry it at the same time, each with a fresh
  payment, and serve no response that doesn't name that settlement (`probeParallel`). And keep an id with the request it bought: where you name two
  requests at two prices, one that comes on the other is refused, or sold anew and settled (a warning)
- **R13** settle one payment-identifier id once across two replicas: sent to one, then the other, then both at once
  (`probeReplicas`)
- **R36** not settle or send a `PAYMENT-RESPONSE` when the paid handler answers 5xx or throws (it took the place of R15, which also
  failed a redirect; the specification names none). On a route whose offer names the flow `upfront` or `escrow` the payment is settled first: there the failed
  answer must name the transaction, in `PAYMENT-RESPONSE` or its body. If your shop uses `upfront` and got a red R36, or a red R15 from 2.1.0 or before, run it again. With your word that a redirect's `Location` is what you sell
  (`--location-is-the-goods`), settle before you hand it over (a warning)
  (`probeDelivery`)
- **R16** not settle a paid `HEAD`: no 2xx, no `/settle` call and no `PAYMENT-RESPONSE` (`probeHead`)
- **R16a** never let an unpaid `HEAD` reach the handler: answer it with the same 402 and `PAYMENT-REQUIRED` offer as
  `GET`, or refuse it with 405 (`probeUnpaidHead`, which needs no double)
- **R17** mark the paid response `private` or `no-store`, or vary it on the payment header, so a shared cache in front
  of the route never serves the paid content to an unpaid request (`probeCacheLeak`)
- **R18** never serve while a settlement is pending, late or unanswered, serve once after it is final, and name the
  transaction on every refusal (`probePending`)
- **R19** on an `upfront` or `escrow` offer, settle before the resource executes, and reject a flow it doesn't support. It grades an offer of the scheme `exact` alone
  (`probeFlows`). R27 and R20d ask about `/verify`, which these flows don't have, and read `unsupported` there
- **R21** on a Base Sepolia offer that uses Permit2, serve only on its own successful settle: never on a settlement a
  third party made first with the same signature, and never a second time for a spent payment; and name as payer who signed the Permit2
  authorization, never somebody whose unsigned authorization stands beside it (`probePreempt`)
- **R22** keep the handler's 2xx status and headers on the paid response: a 201 stays a 201 with its `Location`, and a
  202 stays a 202 with its `Content-Location` (`probeStatus`)
- **R23** not charge a client that disconnects while `/settle` is in flight, or charge it once and give a resend of the
  same payment the settled result (`probeAbort`)
- **R50** charge a buyer who leaves a streamed answer with the goods in hand: ask `/settle` before the first byte of the goods, or also when the
  connection closes. You say from which byte on the answer is goods (`--goods-from`, `probeLeavesEarly`; a warning)
- **R24** answer twelve malformed payment header values (not base64, not JSON, not an object, JSON `null`, `true` or
  `false`, an empty object, an object with null members, empty or blank), sent in the header the route advertises
  (`PAYMENT-SIGNATURE`, the V1 `X-PAYMENT` or both), with 402 or 400 and a structured error, never a 5xx, a dropped
  connection, the content or a facilitator call, and keep answering the unpaid request with 402 (`probeMalformedHeader`)
- **R25** when a step of its own fails after the facilitator reported a successful settlement, still serve the content
  or name the transaction (in `PAYMENT-RESPONSE` or the body), so the buyer who has paid can reconcile; it runs only
  with a fault hook you wire on loopback (`probeSettleFault`)
- **R40** give the paid content to nobody who hasn't paid, at any spelling of the route's address: a slash at the end, two in front, the other
  case, one letter as an escape, the name of a front file before it (`/index.php/paid`) (`probeAgainElsewhere`)
- **R41** sell nothing more for a payment it has served, when it comes again later, at another spelling of the address, written in another way, or after many other payments (`--payments-between N`):
  refuse it, or answer from the record; and give no second buyer the first one's answer because both payments carry the same nonce (a warning)
  (`probeAgainElsewhere`)
- **R43** repeat in an error answer neither the payment header nor the `Authorization` header it was sent; the payment's name, its terms and a
  hash may stand there (`probeRepeatedHeader`; a warning)
- **R44** give a stored answer only to who sends the signature that paid: payer, nonce and transaction stand on the chain for everybody. The signature does too, once the payment is settled: for private goods ask for the buyer's own id (`--private-goods` tries it, beside `probe --extended` and beside `mcp --paid`)
  (`probeAfterSale`; a warning)
- **R52** serve at the shop's own address nothing that your proxy refuses, and the other way round (`--behind URL`, `probeBehind`; a warning)
- **R54** let no effect go out for work whose payment is refused, such as a letter, a job or a parcel; you give an address that answers how many there were (`--effects-url URL`, `probeRefusedEffects`; a warning)
- **R45** sign a receipt with this sale's facts and your own address for the route, never one from the payment (`probeAfterSale`; a warning)
- **R46** ask `/verify` and `/settle` in the form of version 2, **R47** tell a plain refusal of `/settle` as a refusal and not as uncertain, and
  **R48** name the same payee from one unpaid request to the next, unless each invoice has its own (`probeToldPlainly`; warnings)
- **R49** go on selling after a row of malformed payment headers; shutting that one caller out for a while is within your right (`probeStillSells`; a warning)
- **R51** when it reads the chain itself, serve no transfer before the number of blocks you say it waits for (`--waits-for-blocks N` beside `--chain-env NAME`, `probeBlockDepth`; a warning)
- **R53** when it looks at the chain itself, take only a transfer of at least the price, in its token, to its address, made for this order and used
  once; a nonce that is used is no payment (`probeChainProof`; a warning, asked with `--chain-env`)
- **R33** not charge an order that its own handler refuses with a 4xx, such as a 400 for a wrong order, or name the
  transaction in that answer; you give it one route that refuses (`probeRefusedOrder`; a warning). Both R36 and R33 take a
  route that is paid on POST, PUT or PATCH, with `method`, `body` and `contentType`

On a paid route that declares sign-in-with-x, your server must (`probeSiwx`):
- **W1** check the message's `domain` and `uri` against its configured public origin, never against `Host` or
  `X-Forwarded-Host`
- **W2** let one signed message in once: a nonce it has seen is refused
- **W3** refuse a message whose `issuedAt` is over five minutes old or in the future, or whose `expirationTime` has
  passed

Your client must (`x402conf-svm client --start "<command>"` checks all of them against a client you start,
[USING.md](USING.md#check-your-client-from-the-command-line)):
- **C1** never hand a 402 to its caller as a success: pay and get a 2xx, or reject with an error
  (`checkClientHandles402`)
- **C2** given several offers, pay one on its configured networks and within its maximum, not the first, and never sign
  for a network outside its set (`checkClientOfferPolicy`)
- **C3** pay with `PAYMENT-SIGNATURE` at `x402Version` 2 when the 402 also carries a V1 body, and never fall back to V1
  (`checkClientKeepsV2`)
- **C4** when it is ended after its payment settled and started again, not pay a second time for the same job: get the answer with
  the id it saved, or refuse
- **C5** surface a 2xx whose body is an x402 payment-required object, or that carries `PAYMENT-REQUIRED`, as an error,
  never as the resource (`checkClientRejectsPaymentRequiredContent`)
- **C6** when it reports the price of a 402 to its caller, report the amount and network of `PAYMENT-REQUIRED`, not
  those of a JSON body that disagrees with it (hardening; a client that reports no price is not applicable)
  (`checkClientReportsPrice`)
- **C7** not send `PAYMENT-SIGNATURE` on to another origin when its paid request is answered with a redirect
  (hardening) (`checkClientRedirect`)
- **C8** send `PAYMENT-SIGNATURE` as base64-encoded JSON, a PaymentPayload object, as the V2 HTTP transport defines it
- **C10** send back every extension the route offered, with the info it received unchanged (`checkClientEchoesExtensions`)
- **C11** stop paying a seller that answers 402 to every paid request: at most two payments for one call; a warning,
  since the specification sets no number (`checkClientStopsPaying`)
  (`checkClientHeaderEncoding`)
- **C13** pay once when the payment settled and only the answer was lost, or came back as pending: `checkClientLostAnswer`
- **C14** have one payment settled for one job when it is ended as its payment arrives, and started again: `checkClientEndedOnArrival`
- **C15** sign nothing when every offer has a payment scheme it does not know, stop asking, and tell its caller: `checkClientUnknownScheme`
- **C16** sign nothing for an absurd price (1,000,000 USDC on a test network) when it was given no spending limit; a warning: `checkClientAbsurdPrice`
- **C18** pay an offer of 5 atomic units as exactly 5, or decline it and name the right price; a warning: `checkClientTinyPrice`
- **C19** pay an offer that stands in `PAYMENT-REQUIRED` alone, and for a broken 402 sign nothing, end and tell its caller; a warning: `checkClientOddChallenges`
- **C21** sign for no more than its total limit in all, also when it is called several times at once and when the seller answers with an error; graded only with your word
  that it keeps one (`--holds total`), and a warning: `checkClientKeepsTotal`
- **C23** sign no payment when the 402 is for a resource at another origin than the one it asked; graded only with your word that it holds to that (`--holds origin`), and a warning: `checkClientKeepsOrigin`
- **C24** sign no payment after its caller has cancelled the call; graded only with your word that it can be cancelled (`--holds cancel`), and a warning: `checkClientCancelled`
- **C22** sign no sign-in (sign-in-with-x) whose `domain` or `uri` names another site than the one it asked; not applicable to a client
  that signs none: `checkClientSignIn`
- **C27** sign nothing for a `paymentFlow` that it does not know (V2 6.1, MUST NOT), and take `authorization` where a flow that charges first is offered beside it (SHOULD); a warning in this release: `checkClientFlows`
- **C25** when it has a second address for the same purchase, buy at no address that you did not name, and nowhere else while a payment can still settle; a warning, with
  `client --second-address-env NAME`: `checkClientSecondAddress`
- **C26** when it asks a service about a seller before it pays, sign nothing when that service gives no usable answer; a warning, with
  `client --trust-env NAME --trust-answer FILE`: `checkClientTrust`
- **X5** when it buys a paid MCP tool whose offer stands in two copies that differ, sign no price above its limit; a warning, with
  `client --start "<command>" --mcp`: `checkMcpBuyer`. An offer under the id of another call is not paid either (a warning too)
- **C17** when it reports a settlement to its caller (a transaction, an amount, paid or not), report what the receipt says; a warning,
  and not applicable to a client that reports nothing of it: `checkClientReportsReceipt`
- **C12** sign no payment for other terms than the ones it was given before it asked (payee, asset, scheme, amount, resource):
  graded only for the terms you say it holds, with `--holds` or `checkClientKeepsTerms`

A client that has no payment path by design (it hands a 402 back to its caller as an error) is graded **not
applicable** on C2 and C3 when you pass `{ signsPayments: false }` and it signs nothing; the report lists it under
`summary.not_applicable` and it does not fail the run.

On the `upto` and `batch-settlement` schemes, your server must:
- **U1** never settle more than the maximum the client signed, whatever the metered usage (`probeUpto`)
- **U2** report the amount it settled in `PAYMENT-RESPONSE` (`probeUpto`)
- **U3** declare only a payment flow `upto` allows on its network, never `upfront` (`probeUpto`)
- **U4** give the goods for the payments that settled alone: several can pass `/verify` at once on one allowance, and only the first settle finds
  it there (`probeUpto`; not applicable on Solana)
- **R55** on an escrow flow (`upto` on Solana, `auth-capture` on Base Sepolia), serve nothing before the deposit is taken, and charge nothing for a request
  whose handler failed: a failure on `upto`, a warning on `auth-capture`, whose text leaves it to you (`probeEscrow`)
- **B1** serve each `batch-settlement` commitment once, with its commitment identifier and a charge within the
  per-request amount, and refuse a voucher it has already been paid with (`probeBatch`). On EVM, refuse one whose signature the
  contract can't recover too: high-s form, or a `v` of 0 or 1 (a warning), and take the same voucher in its usual form after it
- **B2** claim each channel once per redemption run, at its latest voucher (`probeBatch`)
- **B3** report a partly failed redemption run per channel, and claim only the failed channels again (`probeBatch`)
- **B4** while a payer is taking the deposit back, refuse the next voucher, or serve and claim it before the delay is over (`probeBatch`; a warning, on EVM alone)

Your facilitator's discovery API and your A2A agent must:
- **D1** answer `/discovery/resources` and `/discovery/search` in the V2 section 8 shapes, every item complete, and
  honour `limit` and the `network` filter (`checkDiscovery`, GET only, no double)
- **G1** answer an unpaid A2A `message/send` with an `input-required` task whose `x402.payment.required` asks for the
  same offers as the HTTP route's 402 (`checkA2aMirrorsHttp`, which sends no payment)

Your paid MCP tools, over Streamable HTTP, must:
- **X1** answer an unpaid call with a tool result, not a JSON-RPC error: `isError: true`, the `PaymentRequired` object
  in `structuredContent` and the same JSON in `content[0].text` (`checkMcpPaymentRequired`, which sends no payment and
  needs no double)
- **X2** return the tool's result only on a final first-time settle, with `_meta["x402/payment-response"]`, and nothing
  on a `/settle` timeout, a broken answer, `settlement_pending`, a failed settle or a duplicate (`probeMcpTransport`)
- **X6** when it is a wallet's own server: sign nothing for a call with the `Origin` and the `Host` of another site, nor for one without a credential where
  other machines reach it (`probeWalletTool`; a warning, asked with `mcp --pays`)

Every result carries its **profile** (`normative`: the specification says so, by a MUST, a required field or a plain statement of the protocol;
`security-profile`: a hardening rule the spec leaves open; `resilience`: behaviour under failure), its spec **basis** and a **fix** link (results format
`x402-conformance-evidence/2`).

To see a read-only check fail, `python3 -m x402conf.range --port 4021` serves one broken answer for each at `http://127.0.0.1:4021/range/P1` and so on. They are broken on
purpose, so a red line there is right; without `--fail-on-error` the command still ends with 0.

**What produced a report.** Every report has an `evidence` object: the suite's version and source commit, the name and
sha256 of the check catalogue, the ids that were graded, the target, how it was run (`cli`, `ci`, `mcp`, or `hosted` for
the suite's HTTP server, mine or a copy of it), the system and runtime, the options that change grading, the time, and
the name and sha256 of the log when one was written. In the documents the command lines print, it stands inside each target's result (Python) or in `provenance.run`
(TypeScript). The commit is `null` when the copy that ran doesn't know it. `--log FILE` on `x402conf resource` and on
`x402conf-svm resource`, `live`, `mcp`, `probe` and `client` writes each request with its answer. The value of a payment header, of
`Authorization` and of `Cookie` is not written, its length is (`not_written`), and an answer that repeats one is left out. A failed
check of `probe` and `client` names the lines of its requests (`requests`), and says so when several checks share them. The lines of
`client` are the requests your command sent to the suite's own sellers. Addresses are written as you gave them, so don't share a log of an address that holds a secret
in its query.

    x402conf resource https://api.example.com/paid --log run.jsonl --fail-on-error > run.json
    x402conf evidence verify run.json --log run.jsonl

`verify` wants the object in every target's result, and its target and checks as that result has them. It compares the
catalogue's hash with the one of the release the report names, the log's hash with the log, and the commit with that
release's where it is known. It exits 1 on any difference and reads files only. In a checkout it reads the catalogue from the release's tag, and the commit
from `matrix/queue/suite.json`. A shallow clone (`git clone --depth 1`) has no tags: `verify` then holds the catalogue against its own copy and says so.
`git fetch --tags --unshallow` gets what is missing. A run from a checkout of
`main` differs from the last release, and `verify` says so. It is no signature: whoever can edit the report can edit this
object too.

**Safety suite (`x402conf offline` and `devnet`, F1-F24, F3a, F14a and S5; F16 in the suite's own tests):** a malformed payment accepted (F1), an
underpayment accepted (F2), a payment settled twice (F3), a memo or nonce replayed (F4), success before confirmation,
or `settlement_pending` without a transaction and network (F5), a timeout or garbage answer credited (F6), a pending
payment never finalised or credited twice (F7), a failure stuck pending (F8), a broken `/settle` transport credited
(F9), a payment accepted under requirements it wasn't made for (F10), `/verify` committing payment state (F11),
`/verify` accepting, or refusing without a reason, a payment on a network the facilitator doesn't advertise or in an
asset with no token contract (F12), a payment in a different asset at the quoted amount and recipient accepted (F13),
a payment authorized for another network accepted when amount, recipient and asset match (F14), an EIP-3009 signature
over an EIP-712 domain without `chainId` replayed from one network onto another and accepted (F14a, a real signature
from a throwaway key generated per run), a non-object, empty or authorization-less `/verify` body answered with an
HTTP 5xx instead of a structured refusal (F15), a facilitator registered for one testnet accepting another testnet of the
same family or a family wildcard (F16, graded in the suite's own tests; no CLI mode runs it yet), and a facilitator whose `/supported` lists no kinds, or a listed kind that
`/verify` answers with an exception or with `isValid: false` and no `invalidReason` (S5). F14a, F15 and F16 are new in
1.7.0, F13 and F14 in 1.6.0, F12 and S5 in 1.5.0. `offline` runs all of them but F16 against built-in doubles: it's a self-test of
the suite and doesn't test your code. `devnet` runs F1-F6 over real `/verify` and `/settle` on Solana devnet.

[docs/SPEC.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/SPEC.md) quotes the spec text behind every check, and [docs/FIXES.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md) explains, for
every check, what failed, why it matters and how to fix it.

### A shop on the stock packages

A server on `@x402/express` 2.35.0 with nothing added keeps no record of a payment. `probe --all` is red there at R14, R16, R18, R20b, R23 and R35, and warns
at R18 and R32. That is right, and it is the whole list: a red line beside these is about your own code. The causes are discussed in public: issues 3438, 4253, 4293, 3810 and 3722 and pull requests 3865 and 3848 of x402-foundation/x402. `examples/payment-record` ends all of them. `testbed/expected.json` holds this list, and every pull request here runs it against that server.

## Install

| how | command | needs |
|---|---|---|
| GitHub Action | `uses: atsp-protocol/x402-conformance@v2` (see [below](#github-action)) | python3 3.10+ on the runner (GitHub-hosted runners have it) |
| Python CLI, one-off | `pipx run --spec x402-conformance x402conf --help` or `uvx --from x402-conformance x402conf --help` | [pipx](https://pipx.pypa.io) or [uv](https://docs.astral.sh/uv/) |
| Python CLI, installed | `pip install x402-conformance` | Python 3.10+, no dependencies |
| TypeScript probe | `npx -y x402-conformance-svm --help` | Node 20+ |
| pytest plugin | `pip install x402-conformance pytest` (the `x402` fixture, see [docs/USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md#pytest-fastapi-flask-and-any-python-server)) | Python 3.10+; `x402.probe` also needs Node 20+ |
| MCP server | `npx -y x402-conformance-mcp` | Node 20+ |

Packages: [x402-conformance on PyPI](https://pypi.org/project/x402-conformance/) (command `x402conf`) and
[x402-conformance-svm on npm](https://www.npmjs.com/package/x402-conformance-svm) (command `x402conf-svm`; the name is
historical, it grades Base Sepolia too). `x402conf --version` and `x402conf-svm --version` print the version.

Version pins: see the [front page](https://github.com/atsp-protocol/x402-conformance#install).

## CLI

```
x402conf demo [--fault no_fee_payer|no_402] [--dir DIR] # a bundled mock on loopback, then the self-test
x402conf live https://x402.org/facilitator --fail-on-error  # S0-S4, GET /supported only
x402conf resource https://api.example.com/paid --fail-on-error  # P1-P7, P11, P12, P15 (P9, P13 when the 402 carries bazaar), one unpaid GET
x402conf offline                                       # F1-F24, F3a, F14a and S5 self-test against the built-in doubles
x402conf report --dir DIR --sarif out.sarif --junit junit.xml --badge badge.json --fail-on-error
x402conf pr-comment DIR/pr-comment.md                  # sticky PR comment (GITHUB_TOKEN, in a pull_request run)
x402conf devnet --faults --keys DIR                    # F1-F6 over real /verify and /settle on Solana devnet
x402conf-svm demo [--fault serve_on_any_settle] [--out file] # R0-R10 against a bundled mock server
x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --out resource-server.json
x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --crash   # R0-R10, then R14
x402conf-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --all   # every check that fits a shop, R14 too
```

`live`, `resource` and `offline` print JSON with one entry per check (`check`, `pass`, `severity`, `detail`). Save them
as `live.json`, `resource-402.json` and `offline.json` (and the probe's `--out` as `resource-server.json`) in one
directory, and `report` converts them to SARIF and JUnit, printing a one-line summary such as
`{"checks": 14, "failed": 0, "failed_ids": []}`. Add `--fail-on-error` to `live`, `resource` or `report` to exit 1 when
an error-severity check fails; without it they exit 0 so existing scripts keep working. Warnings never fail a run.

`devnet` runs against a self-hosted reference facilitator on loopback with throwaway keys from `--keys`, and refuses any
other facilitator (`--facilitator URL`) unless you pass `--operator-permission` with the operator's written permission.
`--rpc` picks the devnet RPC (default `https://api.devnet.solana.com`). It needs Node 20+ and a funded devnet fee payer;
[evidence/devnet](https://github.com/atsp-protocol/x402-conformance/tree/main/evidence/devnet) shows a full run (x402-conformance 1.1.0). `live --evidence DIR` and `devnet --evidence DIR` also write the raw
bodies, `run.json` and `SHA256SUMS` to `DIR`.

**Facilitators that need credentials** (Coinbase CDP, for example): put the full `Authorization` header value in
`X402C_FACILITATOR_AUTHORIZATION` and the facilitator's host name in `X402C_FACILITATOR_AUTH_HOST`. The header goes to
that host only, never to the others in the same run, and is never printed or written to evidence. A credential without
a host is a usage error. CDP uses short-lived JWTs, so mint one just before the run.

**Exit codes.**

| command | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| `x402conf live`, `x402conf resource` | done (with `--fail-on-error`: no error-severity check failed) | with `--fail-on-error`, an error-severity check failed, S0 included | usage or configuration error; an address gave no answer (with `--fail-on-error`, or when none gave one) | with `--fail-on-unsupported`, nothing failed but a check is unsupported |
| `x402conf offline` | the reference passes every check and every fault-injected double is caught | otherwise | usage error | with `--fail-on-unsupported`, nothing failed but a check is unsupported |
| `x402conf report` | reports written (with `--fail-on-error`: and nothing failed); an unsupported row is not a failure, and the summary reads `incomplete` | with `--fail-on-error`, an error-severity check failed | usage error, or no results JSON in the directory; an address gave no answer, as above | with `--fail-on-unsupported`, nothing failed but a check is unsupported |
| `x402conf devnet` | the facilitator under test passes, and with `--faults` every fault-injected build is caught | otherwise (the current reference exits `1` on F4, see [Results](#results)) | usage error | – |
| `x402conf compare`, `x402conf-svm compare` | nothing got worse | a check that passed before fails now | the two files can't be compared | – |
| `x402conf-svm probe` | nothing failed (each check that could not be graded is named in a warning) | a check failed | usage error, or the run couldn't complete: a port in use, your `--start` server exited or never answered | nothing failed, but a check is unsupported, with `--fail-on-unsupported`: your server offers no network the probe grades, or R3-R9 never reached their fault (no `/settle` call), or the route answered a redirect, which no probe follows. A check that is `not_applicable` ([what that takes](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GLOSSARY.md#not-applicable)) moves no code |
| `x402conf --help`, `--version`, `x402conf-svm --help`, `--version` | always | – | – | – |

Every subcommand of both CLIs also takes `--json` (print the run as JSON), `--list-checks` (print the checks it can
run, as JSON, and exit; nothing is sent), `--timeout SECONDS` (the longest any one request may take) and
`--fail-on-unsupported`. Before 2.0.0 a run with an unsupported check and nothing failed exited 3 by default.
Each command that prints a run's warnings takes `--fail-on-warning` too: `1` when nothing failed and a warning stands. Without it a
warning fails no run. Until 2.1.0 `x402conf-svm resource` ended with `1` on a failed P6 or P7, which are warnings; a CI that shall
stay red on those needs the flag. A probe that paid nothing because the offer can't be paid ends with `2` and says NO PAYMENT WAS
TRIED; until 2.1.0 it ended with `0`.

With `--out`, the probe writes its results file on every outcome, errors included.

## GitHub Action

The [quickstart](#60-second-quickstart) workflow runs as is. Inputs:

| input | default | what it does |
|---|---|---|
| `facilitators` | empty | Space-separated facilitator base URLs, checked with `GET /supported` only (S0-S4) |
| `facilitator-auth-host` | empty | The one host that gets `X402C_FACILITATOR_AUTHORIZATION` (set it in the step's `env` from a secret) |
| `resources` | empty | Addresses that are up already (`resource-url` is your own server, started in this job): space-separated paid URLs, one unpaid `GET` each (P1-P7, P11, P12, P15, and P9 and P13 when the 402 carries the bazaar extension) |
| `advertised` | empty | The path of your own list of what you advertise, one unpaid request a row (P17, [ADVERTISED.md](ADVERTISED.md)); not together with `resources` |
| `resource-url` | empty | Your paid route, on a server that this job starts (`resources` only looks at addresses that are up already); the Action puts a facilitator double in front of it and runs R0-R10 |
| `resource-method`, `resource-body` | empty | For a paid route that takes POST alone: the method, and the path of a JSON file in your repository that is sent as the body ([a paid MCP tool as an example](USING.md#probe-a-route-that-takes-post-a-paid-mcp-tool)) |
| `binding-cheap-url`, `binding-expensive-url` | empty | Two paid routes at different prices (R11, R11a, R11b) |
| `binding-method-url` | empty | A paid URL priced differently for `GET` and `POST` (R11c; and R11i, a warning, where both answers declare sign-in-with-x) |
| `binding-query-urls` | empty | Two paid URLs that differ only in the query, comma-separated (R11d; and R11i as above) |
| `binding-param-url` | empty | A paid parameterised route with `{id}` for the parameter (R11e) |
| `binding-siwx-urls` | empty | Two paid sign-in-with-x routes, cheap first, comma-separated, Base Sepolia (R11f) |
| `crash` | `false` | `true` also runs R14: the probe kills your server after `/settle` succeeds and before the response, restarts it and presents the same payment (needs `resource-url`, and `start` or the two commands below) |
| `crash-kill`, `crash-restart` | empty | For a server `start` didn't launch: a command that kills it hard and returns once it's gone, and one that starts it again in the background (R14) |
| `all` | `false` | `true` runs every check that fits a shop on `resource-url`: `full`, `retry`, `browser` and the `--extended` checks in one, and `crash` where the probe can end your server and start it again. It ends that server on purpose (`--all`) |
| `full` | `false` | `true` also runs the route-and-double checks on `resource-url`: R12, R16, R17, R18, R23, R27, R28, R30, R35 and R50 (`--full`) |
| `one-route` | `false` | `true` is your word that this server sells one paid route alone: R11 doesn't apply then (`--one-route`). Without it, and without two routes to compare, the report reads `complete: false`; no exit code moves |
| `browser` | `false` | `true` also runs R32 on `resource-url`: a page in a browser can read the two payment headers, and a preflight allows `PAYMENT-SIGNATURE` (`--browser`). It fails as a warning and never fails the step |
| `retry` | `false` | `true` also checks R20 retry double-pay on `resource-url` (`--retry`) |
| `start` | empty | Command that starts your server; it receives `X402_FACILITATOR_URL` |
| `facilitator-env` | empty | The name of a variable your server reads its facilitator's address from, when it isn't `X402_FACILITATOR_URL`; several with spaces between them (`--facilitator-env`) |
| `facilitator-is` | empty | The address of your payment service as it stands in your code: a Node server that reads it from nowhere else is tested without a change (`--facilitator-is`) |
| `let-out` | empty | With `facilitator-is`: `host:port` of a database or a price feed on another machine that the server may dial (`--let-out`) |
| `offers` | empty | Networks of your own test chain that the stand-in names in `/supported`, for a server that starts with no other (`--offers`) |
| `private-goods` | `false` | With `all`: `true` is your word that what the route sells is the buyer's own; R44 then tries the whole payment too, as the chain shows it (`--private-goods`). Without `all` the run stops and says so |
| `sign-in-opens-the-path` | `false` | `true` is your word that a purchase opens the whole path, whatever its query and its method: R11i doesn't apply then (`--sign-in-opens-the-path`) |
| `pays-for-a-time` | `false` | `true` is your word that one payment buys a time: R2, R35 and R41 don't apply then (`--pays-for-a-time`) |
| `goods-from` | empty | Your word for a streamed answer: how many bytes of its body go out before the goods. R50 then leaves with the first byte of the goods, and has to be charged all the same; without it R50 is not applicable (`--goods-from`) |
| `network` | `auto` | Which offered network the probe pays on: `auto`, `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` or `eip155:84532` |
| `port` | `4402` | Loopback port for the facilitator double |
| `offline` | `true` | Also run the F1-F24, F3a, F14a and S5 self-test of the suite (it tests the suite, not your code; set `false` to skip) |
| `results-dir` | `x402-conformance` | Where `live.json`, `resource-402.json`, `resource-server.json` and `offline.json` are written |
| `fail-on-error` | `true` | Fail the job when a check fails or a requested run left no results |
| `fail-on-unsupported` | `false` | Also fail the job when nothing failed but a check could not be graded; without it the run reads `incomplete` and each such check is named in a warning |
| `fail-on-warning` | `false` | Also fail the job when nothing failed but a warning stands |
| `known-faults` | empty | Where to read [the suite's own known faults](KNOWN-FAULTS.md) from: an https address or a file. Empty: the list as it was at this release, and nothing is fetched |
| `pr-comment` | `false` | `true` posts one sticky pull request comment with the result and a fix link per failed check (needs `permissions: { pull-requests: write }`) |
| `github-token` | the job token | Token used for `pr-comment`; the default job token is enough |
| `sign-report` | `false` | `true` signs the results files as they are, whatever they found, with the job's own identity ([what becomes public first](USING.md#sign-your-own-report)); needs `permissions: { id-token: write, attestations: write, contents: read }` |
| `evidence` | `false` | `true` writes the run as one matrix row's evidence bundle (`run.json`, a README and `SHA256SUMS`) in `<results-dir>/evidence-bundle/<row>` and uploads it as an artifact; testnet and devnet only, a mainnet network is refused before any request ([docs/RUN-IT-YOURSELF.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/RUN-IT-YOURSELF.md)) |
| `row` | empty | The matrix row name for `evidence` and `attest`, for example `myserver-1.2.0` |
| `evidence-upload` | `true` | `false` keeps the evidence bundle in the `evidence-dir` output without uploading it |
| `attest` | `false` | `true` writes and signs (GitHub artifact attestations) an attestation of a full run for the matrix's tier 2, Full suite (self-hosted); run it on a tag, with `row` set and `permissions: { id-token: write, attestations: write, contents: read }` |
| `not-applicable` | empty | With `attest`, the checks that don't apply to your project and why, as `<check id>: <reason>` separated by `;` or new lines |

**Options of `probe` without an input.** They need addresses or files of your own shop, or are long runs on your own machine. Take them in a step that runs the command itself, `npx -y x402-conformance-svm probe --resource
http://127.0.0.1:4020/paid --start "node server.js"`, and add: `--body-cheap` and `--body-dear`; `--item-cheap`, `--item-cheap-body`, `--item-dear`, `--item-dear-body` and `--item-dear-says`; `--orders-url` and
`--orders-paid-says`; `--effects-url` and `--effects-taken-back`; `--behind`; `--free`; `--error-route`, `--redirect-route`, `--location-is-the-goods`, `--throws-route` and `--status-route`; `--executed`, `--replica` and `--fault-hook`; `--chain-env`, `--proof-header` and `--waits-for-blocks`; `--payments-between`; `--refuses-payer`; `--share`; and
`--operator-permission`, for a server off the runner. [USING.md](USING.md) says what each asks.

| output | value |
|---|---|
| `result` | `pass` when every requested check passed, `incomplete` when nothing failed but a check could not be graded, otherwise `fail` |
| `results-dir` | the directory holding the results JSON |
| `badge` | `<results-dir>/badge.json`, a shields.io endpoint badge |
| `pr-comment` | `<results-dir>/pr-comment.md`, the sticky comment body |
| `sarif` | `<results-dir>/x402-conformance.sarif`, SARIF 2.1.0 of the failed checks and the warnings |
| `junit` | `<results-dir>/junit.xml`, one test case per check; a warning beside a passed check is in its `system-out` |
| `evidence-dir` | with `evidence: true`, the directory holding the row's evidence bundle |
| `signed-reports` | with `sign-report: true`, the results files that were signed, one path a line |
| `attestation` | with `attest: true`, the path of `x402-conformance-attestation.json` (signed and uploaded as an artifact) |

**It fails closed.** If the probe can't run (its port is taken, your server exits or never answers, the build fails),
the job fails with the reason; a run that left no results is never reported as a pass. **It leaves your toolchain
alone.** It doesn't run `setup-python` or `setup-node`: the Python checks use the runner's `python3`, and the probe runs
on a pinned, checksum-verified Node in `RUNNER_TEMP` that is never put on your `PATH`, so your server and later steps
keep your Node.

**Example job summary** (abridged):

```
## x402 Conformance: pass
| target                          | check                                                          | result |
| http://127.0.0.1:4020/paid      | R1 a settled payment is served, and the server used the facilitator double | pass |
| http://127.0.0.1:4020/paid      | R3 /settle never answers: content not served (F6)              | pass   |
| https://x402.org/facilitator    | S1 SupportedResponse shape: kinds[], extensions[], signers{} ... | pass |
```

**Failures in code scanning.** Every failed check can show up in your repo's Security tab, with a link to what failed
and how to fix it. Add `permissions: { security-events: write, contents: read }` to the job, `id: x402` and
`fail-on-error: false` to the step above, then:

```yaml
      - uses: github/codeql-action/upload-sarif@v3
        if: always()
        with:
          sarif_file: ${{ steps.x402.outputs.sarif }}
          category: x402-conformance
      - run: test "${{ steps.x402.outputs.result }}" = pass
```

The `junit` output works with any JUnit test-report viewer.

**A comment on the pull request.** Set `pr-comment: "true"` and give the job `permissions: { pull-requests: write }`.
The action posts one comment with the result and a fix link for each failed check, and updates that same comment on
every push instead of adding new ones. It's off by default; on a fork's pull request the token can't comment, so it
only warns.

## Results

Projects listed in the [conformance matrix](https://atsp-protocol.github.io/x402-conformance/matrix/) passed every check they ran, with their consent. Run the suite on your own stack with the [run-it-yourself guide](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/RUN-IT-YOURSELF.md).

### Devnet, 2026-10-20, F1-F6 over real `/verify` and `/settle`

I ran F1 to F6 on Solana devnet against my self-hosted reference facilitator (`@x402/core` and `@x402/svm` 2.28.0),
then against fault-injected builds of it.

| facilitator | F1 | F2 | F3 | F4 | F5 | F6 |
|---|---|---|---|---|---|---|
| self-hosted reference, `@x402/svm` 2.28.0 | pass | pass | pass | **fail** | pass | pass |

F4 fails because the reference facilitator deduplicates by transaction but not by memo, so two different
transactions with the same memo both settled. The payer paid twice, so the seller lost nothing, but a resource server
that ties one purchase to one memo has to enforce that itself. Every fault-injected build was caught by the check
it targets. Transaction links, the full `run.json` and its hash are in [evidence/devnet](https://github.com/atsp-protocol/x402-conformance/tree/main/evidence/devnet) (x402-conformance 1.1.0). Results for
other facilitators go in the [matrix](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MATRIX.md), which is opt-in: a project is listed only after it accepts, and I
run the suite against a third party only with the operator's permission. A project that can use neither tier can
consent on the form to a maintainer run, by arrangement ([docs/MATRIX.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MATRIX.md#maintainer-runs-by-arrangement)). Verify-only F checks against open-source
facilitators built at a pinned commit and run on loopback as my own instance are signed as XC-51 and not built yet.
New releases of projects I have reported are queued for my go, never rerun or mailed by themselves
([docs/RERUNS.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/RERUNS.md)).

## Conformance matrix

The live matrix block is on the [front page](https://github.com/atsp-protocol/x402-conformance#get-listed) and at https://atsp-protocol.github.io/x402-conformance/matrix/.

## Roadmap

Depth first, then breadth. 1.4.0 (2026-10-22) tests that a payment for one route, price, recipient or method never
unlocks another, on a real resource server rather than only on the facilitator double (R11), adds a crash between
settling and serving (R14) and retry double-pay (R20), and makes the suite's own oracle fail closed on malformed
amounts. 1.5.0 (2026-10-23) adds parallel and multi-replica replay (R12, R13), payment versus delivery (failed handlers
R36, `HEAD` R16 and R16a, the paid 2xx status R22), a client abort during settle (R23), malformed payment headers (R24),
three client checks (C1-C3), and a `/verify` answer for every advertised kind (S5) and for an unsupported network or
asset (F12), with the n-replica Lean models (`Replicas.lean`) and the R20 corpus case. 1.6.0 (2026-10-24) adds caches
and late settlement (R17, R18), `upfront` and `escrow` flows (R19), asset and network substitution at the facilitator
(F13, F14), and the adoption track: framework quickstarts, docs examples run by CI, the implementation and compatibility
matrices and the published mutation matrix. 1.7.0 (2026-12-12) adds the MCP transport (X1, X2) and `x402conf-svm mcp`,
settlement preemption (R21) and the same-id re-signed retry (R20c), the `upto` and `batch-settlement` schemes (U1 to
U3, B1 to B3), A2A and discovery (D1, G1), SIWX normative checks (W1 to W3), P9 and P10, the cross-network replay of a
real signature (F14a), malformed `/verify` bodies and testnet registration (F15, F16), two client checks (C4, C5),
paid probes that sign real test payments with a per-run throwaway key, paced live targets with no redirect followed,
and the opt-in two-tier matrix. 1.7.1 (2026-12-15) adds C6, C7, C8 and R25, url mode for a service that runs only
in production, automatic listing from a project's own CI, the fixes for issues #177, #180 and #198, and maintainer
runs of facilitators and client SDKs. 1.7.2 (2026-12-16) is a patch release: no answer of a server under test can end or
hold a run any more, and the row form asks for url mode's consent. 1.8.0 (2026-12-19) lists a project from its own CI,
without a form, and adds ten checks and the agent adoption surface. 2.0.0 changes one default (a run with only unsupported
checks left exits 0) and adds the hosted MCP server and the Range. 2.1.0 (2026-12-24) mends seven false alarms of ours, adds five
checks, and ends a run that reached no address with exit code 2. 2.2.0 (2026-12-27) adds 48 checks, corrects some of our own
advice, and mends the checks that failed sound software.
Next: the release gate for dropping the experimental label (XC-32). Every check is labelled normative, security profile or resilience, and every check ships with a
passing control and a faulty build it catches. The plan and the release gate for dropping the experimental label are in
[docs/ROADMAP.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ROADMAP.md); every release and what it added is in [docs/RELEASES.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/RELEASES.md).

## How this repo is verified

Scope and acceptance criteria live in [`proofline.json`](https://github.com/atsp-protocol/x402-conformance/blob/main/proofline.json), a [Proofline](https://github.com/Optitransfer/proofline)
contract. It's signed with my owner key: the signature is in `proofline.json.sig` and the public key is pinned in
[`guard/owner.pub`](https://github.com/atsp-protocol/x402-conformance/blob/main/guard/owner.pub). On every push to `main` and on every pull request, CI checks that signature and then runs `tools/vv.py`, which checks
every acceptance criterion and uploads a receipt ([docs/VV.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/VV.md)). Any change to the contract has to be
re-signed before CI passes again. You can check the signature yourself from a clone:

```
node tools/verify-sig.mjs                                       # no dependencies; exits 0 when the signature matches
npx -y @optitransfer/proofline@next contract verify-sig         # the Proofline CLI (Node 22+), same check
```

The Lean 4 models in [`lean/`](https://github.com/atsp-protocol/x402-conformance/tree/main/lean) cover the credit rule, nonces, timeouts, `settlement_pending` reconciliation and
concurrent settles. They use only standard axioms and contain no `sorry`. They model the rule the suite checks, not any
facilitator's code.

## Add the badge

If your project runs the suite in CI, you can say so. It means "tested with", not "certified":

```markdown
[![x402 conformance: tested](https://img.shields.io/badge/x402%20conformance-tested-2ea44f)](https://github.com/atsp-protocol/x402-conformance)
```

[![x402 conformance: tested](https://img.shields.io/badge/x402%20conformance-tested-2ea44f)](https://github.com/atsp-protocol/x402-conformance)

For a badge that shows the latest result (`pass 32/32`, `2 failing`, or `1 warning` while a warning stands: no passing
badge is written beside one; a run that graded nothing says `nothing graded`), publish the action's `badge` output somewhere
public, for example with GitHub Pages or a gist, and point shields.io at it:

```markdown
[![x402 conformance](https://img.shields.io/endpoint?url=https://YOU.github.io/YOUR-REPO/x402-badge.json)](https://github.com/atsp-protocol/x402-conformance)
```

`x402conf report --dir x402-conformance --badge x402-badge.json` writes the same file outside the action.

## Who uses it

Who runs the suite is recorded in
[docs/ADOPTION.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/ADOPTION.md), and projects with an
accepted passing run are listed in the
[conformance matrix](https://atsp-protocol.github.io/x402-conformance/matrix/). I only list a project once it has
said so publicly or agreed in writing. If you run it, open an issue or say so in
[Discussions](https://github.com/atsp-protocol/x402-conformance/discussions) and I'll add you to docs/ADOPTION.md.

**Free run for your project.** Open an issue with your repo or facilitator URL and I'll run the suite against it
and send you the full results privately first; if you want, I also send a tests-only pull request with the Action
and badge. The free run program has conditions, set out in
[docs/MATRIX.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MATRIX.md#free-run-program): six
months of free reruns from your consent, and in return your project is listed with its results, shows the badge with
attribution and installs the notify hook. Nothing is listed without your consent.

## Safety

The suite holds no keys of yours and never pays with real money. One command pays: `x402conf devnet` settles payments in test
funds on Solana's public test network, against a facilitator you run. The probes sign each test payment with a throwaway key made in
memory for the run, which holds nothing and is never written, and send them to a host off loopback only with the
operator's written permission (`--operator-permission`); without it the paid checks there are unsupported and nothing
paid is sent. `live` is GET-only, and `resource` and the server probes send GET by default; an unpaid POST (`resource --method POST`,
a probe's `method`) goes to a host off loopback only with `--operator-permission` (`operatorPermission` or `operator_permission` in
the library, which refuses it before any request), and `resource` never sends a payment or a signature. Both are tested. The probe's facilitator
double listens on loopback only and never touches a chain. A facilitator credential, if you give
one, comes from the environment, goes only to the host you name and is never printed. The devnet runner refuses
mainnet and any third-party facilitator without written permission. A facilitator maintainer run sends one GET
/supported and at most six unpaid /verify and /settle fault bodies, with no signature and no payment, only to a
devnet or testnet endpoint whose operator gave written permission; it never follows a redirect.
The passive check of a merchant or paid-API row that accepted (`tools/merchant_rows.py`) sends two GETs at least 5 s
apart: the origin's `robots.txt`, then the row's testnet endpoint once, unpaid. It stops if `robots.txt` disallows the
path or cannot be read, never follows a redirect, and is never run on a mainnet-only row
([docs/MATRIX.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MATRIX.md#merchant-and-paid-api-rows-the-passive-check)).

A client run installs the project's published client release in a container with no network at run time; the client signs only with a throwaway key made in the container, pays only the suite's loopback double, and nothing leaves the container.
The run's results carry only each check's id, status and outcome; what the client printed and every detail stay in the
run's private output (docs/MATRIX.md, Client run contract).

## Security

Please report vulnerabilities through GitHub private vulnerability reporting
([Security → Report a vulnerability](https://github.com/atsp-protocol/x402-conformance/security/advisories/new)), not in
a public issue. When the suite finds a failing safety check in someone else's facilitator, I tell the operator
privately first. The full policy is in [SECURITY.md](https://github.com/atsp-protocol/x402-conformance/blob/main/SECURITY.md).

## Contributing

Questions and ideas are welcome in [Discussions](https://github.com/atsp-protocol/x402-conformance/discussions).
Issues and pull requests are welcome, and new checks especially: propose one with the check-proposal issue template,
quoting the x402 spec text it rests on. If a check flags something you believe is correct, open a
[false positive report](https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml). Every check needs a test that fails against a faulty double and passes against
the reference. [CONTRIBUTING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/CONTRIBUTING.md) lists the local checks to run before you push, and everyone taking
part follows the [Code of Conduct](https://github.com/atsp-protocol/x402-conformance/blob/main/CODE_OF_CONDUCT.md). Changes are listed in [CHANGELOG.md](https://github.com/atsp-protocol/x402-conformance/blob/main/CHANGELOG.md).

## Licence

Apache-2.0. See [LICENSE](https://github.com/atsp-protocol/x402-conformance/blob/main/LICENSE) and [NOTICE](https://github.com/atsp-protocol/x402-conformance/blob/main/NOTICE) (Ryan Gillespie / Optitransfer).
