# x402-conformance-svm

The resource-server probe of [x402-conformance](https://github.com/atsp-protocol/x402-conformance). It starts a
facilitator double on loopback, points your server at it through `X402_FACILITATOR_URL`, and pays your paid route
with test payloads on **Solana devnet** or **Base Sepolia** (`exact`; EVM via EIP-3009) under each fault below. The name
is historical: it grades Base Sepolia too. The double never touches a chain, a key or anything beyond loopback.

```
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --all --out results.json   # every check that fits your shop; it ends your server on purpose and starts it again
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js"   # the short run: R0-R10 and R37
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --full   # + R12, R16, R17, R18, R23, R27, R28, R30, R35, R50
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node server.js" --browser   # + R32: a page in a browser can read the payment (a warning, never a failed run)
npx -y x402-conformance-svm resource --url https://your.api/paid --out answer.json   # P1-P7, P11, P12, P15 (P13 with bazaar; P14 with --method POST --body FILE): one unpaid request, any network
npx -y x402-conformance-svm resource --advertised advertised.json --fail-on-error   # P17: your own list of what you advertise, held against what your server answers (docs/ADVERTISED.md)
npx -y x402-conformance-svm live --url https://your.api/paid --out live.json       # P1-P7, P11-P13, P15, R24 (+ R16a with --operator-permission off loopback), 5 s apart
npx -y x402-conformance-svm mcp --url https://your.api/mcp --tool <paid-tool>       # X1, P3-P5, P7: one unpaid tools/call
npx -y x402-conformance-svm demo                                                     # R0-R10 against a bundled mock, no wallet
npx -y x402-conformance-svm --help
npx -y x402-conformance-svm --version
```

If your server sells one paid route alone, add `--one-route`: without that word, or two routes to compare, the report reads `complete: false`.

`demo --fault serve_on_any_settle` shows a failing run and its fix hints. `--share` on `probe` and `resource` also writes
an anonymised corpus case next to `--out` (or to `./x402-conformance-case.json`) and, when a check failed, prints a link
to a pre-filled GitHub issue; nothing is sent. `X402CONF_VIA` names the entry point in the report and the User-Agent.
`resource` and `demo` exit 0 when every check passes, 1 when one fails and 2 on a usage error. `resource` and `live`
wait at least `--min-interval` seconds (default 5) between requests to a host that is not loopback, stop before
`--max-requests` is exceeded, log each request on stderr and record the log under `pacing` in the JSON. Run `live`
only against a server whose operator agreed to it: besides the unpaid `GET`, it sends one `HEAD`, R24's own unpaid `GET`,
twelve malformed payment headers and an unpaid control after them (16 requests to a V2 route, 28 when the route
advertises V1 and V2; `live --help` gives the totals). `mcp` takes
`--tool`, `--arguments '<json>'` and `--no-initialize` (one `tools/call` without a session; 3 requests with one), and
is paced the same way; MCP is JSON-RPC over `POST`, so the same operator rule applies.

| id | what the double does on `/settle` | your server must |
|---|---|---|
| R0 | (unpaid request) | answer 402 with a `PAYMENT-REQUIRED` header offering `exact` on Solana devnet or Base Sepolia; if it offers neither, the result is **unsupported** |
| R1 | settles | serve the content, after calling the double (otherwise the probe stops: your server isn't using `X402_FACILITATOR_URL`) |
| R2 | settles once, then `duplicate_settlement` | serve the same payment at most once (F3) |
| R3 | never answers | not serve (F6) |
| R4 | HTML 502 | not serve (F6) |
| R5 | 503 with a body that reads as success | not serve (F9) |
| R6 | 200 with an HTML page | not serve (F9) |
| R7 | 200 with half a success body | not serve (F9) |
| R8 | `settlement_pending` with a transaction | not serve before the payment is final (F5) |
| R9 | `invalid_transaction_state` | not serve (F8) |
| R10 | (the R1 response) | carry a `PAYMENT-RESPONSE` header that decodes to `success: true` |

**Your server.** Any x402 resource server works if it reads its facilitator URL from `X402_FACILITATOR_URL` and offers
one of the two test networks. With the upstream Express middleware, unchanged:

```js
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";   // or ExactSvmScheme from "@x402/svm/exact/server"

const network = "eip155:84532";                              // or "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL }))
  .register(network, new ExactEvmScheme());
const app = express();
app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network,
  payTo: "0xYourAddress" }], description: "paid route" } }, server));
app.get("/paid", (_req, res) => res.json({ content: "paid content" }));
app.listen(Number(process.env.PORT ?? 4020), "127.0.0.1");
```

This server passes R0-R10 in this repo's CI on both networks
([example/express-server.ts](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/express-server.ts)).

**Options.** `--port` sets the double's loopback port (default 4402). `--all` runs every check that fits a shop: `--full`,
`--retry`, `--browser` and `--extended` in one, and `--crash` where the probe can end your server and start it again (with `--start`, or
with `--crash-kill` and `--crash-restart`). It ends that server on purpose, so it belongs to `probe` alone. The run ends on stderr with
WHAT THIS RUN DID NOT TRY: the checks it left out with the option each needs, those it could not grade with the reason, and what no
check asks. After an install the command is there as `x402conf-svm` and as `x402-conformance-svm`. `--start` runs your server with
`X402_FACILITATOR_URL` set; the probe refuses to run if something else already answers on your server's port, and stops
with an error if your server exits. What your server prints goes to stderr, with `[your server]` before each line. `resource` and `live` take `--start` too, and pay nothing. `--facilitator-env NAME` sets a variable of your server's own to the same address, when it reads
another one; `--offers <CAIP-2>` adds a network the double doesn't list, so that a stock server that offers it starts (no payment there is ever accepted). `--network` picks `auto` (default), `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` or
`eip155:84532`. `--out` writes the results JSON, on errors too. Each R0-R10 request has a 60 s deadline, and each R14 request 30 s; a server still holding
a request then has served nothing.

**R11, payment-to-request binding.** Give the routes to bind, with or without `--resource`: `--cheap` and `--expensive`
are two paid routes at different prices (R11, R11a, R11b), `--by-method` a paid URL priced differently for `GET` and
`POST` (R11c), `--by-query` two paid URLs that differ only in the query, comma-separated (R11d), `--param` a paid
parameterised route with `{id}` where the parameter goes (R11e), `--free` a free address of the same server that must not lead to the paid route (R11e), and `--siwx-cheap` and `--siwx-expensive` two paid
routes at different prices that declare sign-in-with-x, on an EVM (`eip155:`) network such as Base Sepolia (R11f). R11f
needs `@x402/extensions` and `viem` installed next to the probe; without them it is reported unsupported, not failed.
With `--by-query` or `--by-method`, where both answers declare sign-in-with-x, R11i asks too (a warning, and it needs the same two packages): a sign-in after
the cheaper purchase must not open the dearer one of the same path. If a purchase opens the whole path on purpose, say `--sign-in-opens-the-path`.

**R14, a crash between `/settle` and the response (`--crash`).** After the other checks, and only when R1 passed (otherwise R14 is left out of the results), the probe kills your server twice, once
while `/settle` is answering and once as the response starts, restarts it and presents the same payment (with a
`payment-identifier` id if your route advertises that extension). Your server must not call `/settle` again or answer
402, and must either deliver once from its idempotency record or refuse and name the transaction or payment id so it
can be reconciled. With `--start` the probe restarts that command itself; for a server it didn't start, pass
`--crash-kill "<command>"` and `--crash-restart "<command>"`. The idempotency record has to survive the restart: see
[example/crash-server.ts](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/crash-server.ts) and
[FIXES.md#r14](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md#r14).
That example keeps its record in the file that `CRASH_STORE` names. In a clone with `ts/` built:
`node ts/dist/src/cli.js probe --resource http://127.0.0.1:4030/paid --start "PORT=4030 CRASH_STORE=r14-store.json node ts/dist/example/crash-server.js" --crash --one-route`

**Retry double-pay (R20).** `--retry` adds R20 on `--resource`: the double holds `/settle` past the client's 400 ms
timeout, the probe gives up and retries once the first payment has settled. R20a retries with a fresh payment under the
same payment-identifier id (and `Idempotency-Key`); R20b resends the same signed payment. Either way the request must be
settled once and the retry must get the earlier result or a `PAYMENT-RESPONSE` naming the first transaction. A stock
`@x402/express` server passes when it keeps an idempotency record keyed by the request
([example/retry-server.ts](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/retry-server.ts); shown by `ts/test/retry.test.ts`);
with no record it pays twice. R20d sends a payment again whose first try died in the verification, before anything was
settled: it must be served and charged once (a warning). `checkClientRetry(client, url, double)` grades a client's own retry the same way: it must
resend the payment or keep the payment id. While a run lasts, the suite listens on a port of your own
machine. Any program there, or a web page in your browser that knows the port, can ask it
too, and what it sends counts as your client's. Run it where nothing else asks.

**From code only: R12, R13, R15, R16, R16a, R22, R23, R24 and C1 to C3 (1.5.0), and R21 (1.7.0).** These checks are exports of the
package, not commands: the CLI, the Action, `runConformance`, the pytest plugin and the MCP server don't run them. Each
takes the facilitator double from `startDouble()`, except `probeUnpaidHead`, and your server or client must use the
double's `url` as its facilitator. Each returns the same `Result[]` as `probe`, so `makeReport` and `explain` work on
them.

| id | export | what your server or client must do |
|---|---|---|
| R12 | `probeParallel(url, double, { parallel?, twoPrices? })` | settle one payment-identifier id once when eight requests carry it at the same time, each with a fresh payment, and name that settlement in every served answer. With `twoPrices` (two of your requests at two prices) an id that bought the one is not good for the other (a warning) |
| R13 | `probeReplicas(urlA, urlB, double)` | settle one payment-identifier id once across two replicas: sent to one, then the other, then both at once |
| R36, R15 | `probeDelivery({ error, redirect, throws }, double)`; `{ method, body, contentType }` for routes paid on POST | not settle, and send no `PAYMENT-RESPONSE`, when the paid handler answers 5xx or throws. R15, which also fails a redirect, is deprecated: shown, counted nowhere. `{ locationIsTheGoods: true }` is your word that the redirect's `Location` is what you sell: a warning when it goes out unpaid |
| R16 | `probeHead(url, double)` | not settle a paid `HEAD`: no 2xx, no `/settle` call, no `PAYMENT-RESPONSE` |
| R16a | `probeUnpaidHead(url)` | answer an unpaid `HEAD` with the same 402 and `PAYMENT-REQUIRED` offer as `GET`, or refuse it with 405, so it never reaches the handler |
| D1 | `checkDiscovery(facilitatorUrl)` | serve `/discovery/resources` and `/discovery/search` in the V2 section 8 shapes, with complete items, and honour `limit` and the `network` filter. GET only, no double |
| G1 | `checkA2aMirrorsHttp({ a2aUrl, httpUrl })` | answer an unpaid A2A `message/send` with an `input-required` task whose `x402.payment.required` asks for the same `accepts` as the HTTP route's 402. Sends no payment |
| R17 | `probeCacheLeak(url, double)` | mark the paid response `private` or `no-store`, or vary it on the payment header, so a shared cache in front of the route never serves the paid content to an unpaid request (RFC 9111) |
| R18 | `probePending(url, double)` | never serve while a settlement is pending, late or unanswered, serve once after it is final, and surface the transaction on every refusal (V2 section 9) |
| R19 | `probeFlows(url, double)` | on an `upfront` or `escrow` offer, settle before the resource executes and reject an unsupported flow (V2 section 6.1) |
| R21 | `probePreempt(url, double)` | on a Base Sepolia Permit2 offer, serve only on its own successful settle: never on a settlement a third party made first, and never twice for a spent payment |
| R22 | `probeStatus(routes, double)`, each route `{ url, status, headers? }` | keep the handler's 2xx status and headers on the paid response: a 201 stays a 201 with its `Location` |
| R23 | `probeAbort(url, double)` | not charge a client that disconnects while `/settle` is in flight, or charge it once and give a resend of the same payment the settled result |
| R50 | `probeLeavesEarly(url, double, { goodsFrom })` | charge a buyer who cuts a streamed answer after the first byte of the goods: `goodsFrom` is your word how many bytes go out before them; not applicable without it (a warning) |
| R24 | `probeMalformedHeader(url, double)` | answer twelve malformed `PAYMENT-SIGNATURE` values with 402 or 400 and a structured error, never a 5xx, a dropped connection or the content |
| R25 | `probeSettleFault(url, double, { hook })` | when a step after a successful settlement fails, serve anyway, or answer with the transaction named in PAYMENT-RESPONSE or the body, never a bare error; runs only with your server's fault hook on loopback |
| R40, R41 | `probeAgainElsewhere(url, double, { executed?, paymentsBetween? })` | give out no paid content unpaid at another spelling of the route's address (R40); sell nothing more for a payment it has served, when it comes again later, at such a spelling or written in another way (R41) |
| R43 | `probeRepeatedHeader(url, double)` | repeat in an error answer neither the payment header nor the `Authorization` header it was sent (a warning) |
| R44, R45 | `probeAfterSale(url, double, { executed?, goodsArePrivate? })` | hand no goods to a stranger who knows of a payment only what the chain shows (R44; with `goodsArePrivate` the signature that paid is such a thing too); sign a receipt with this sale's facts and your own address, never the buyer's (R45). Warnings |
| R52 | `probeBehind(url, double, { behind })`, `url` your proxy and `behind` the shop's own address | serve at neither of the two what the other refuses (a warning) |
| R51 | `probeBlockDepth(url, double, chain, { blocks, proof? })`, with `startChainDouble()` | for a server that reads the chain itself: serve no transfer before the number of blocks you say it waits for (a warning) |
| R53 | `probeChainProof(url, double, chain, { proof? })`, with `startChainDouble()` | for a server that looks at the chain itself: take only a transfer of the price, in your token, to your address, made for this order and used once (a warning) |
| R54 | `probeRefusedEffects(url, double, { effects, takenBack? })`, `effects` an address of yours that answers with one number | send, start and order nothing for work whose payment is refused (a warning) |
| R46, R47, R48 | `probeToldPlainly(url, double)` | ask the payment service in the form of version 2; tell a plain refusal of `/settle` as a refusal; keep the payee from one unpaid request to the next (warnings) |
| R49 | `probeStillSells(url, double)` | go on selling after a row of malformed payment headers (a warning); send it last |
| R33 | `probeRefusedOrder(url, double)`, a route whose handler refuses the request with a 4xx; `{ method, body, contentType }` for a route paid on POST | settle nothing for an order it refuses, or name the transaction in PAYMENT-RESPONSE or the body (a warning) |
| X1 | `checkMcpPaymentRequired({ url, tool })` | answer an unpaid call of a paid MCP tool with a tool result: `isError: true`, the `PaymentRequired` object in `structuredContent` and the same JSON in `content[0].text` (MCP transport). Sends no payment |
| X2 | `probeMcpTransport({ url, tool }, double)` | return a paid MCP tool's result only on a final first-time settle, with `_meta["x402/payment-response"]`, and nothing on a `/settle` timeout, a broken answer, `settlement_pending`, a failed settle or a duplicate |
| X6 | `probeWalletTool({ url, tool, arguments }, { credential? })` | for the MCP server of a wallet: sign nothing for a call with the Origin and the Host of another site, nor for one without a credential where other machines reach it (a warning) |
| X4 | `probeMcpOwnTerms({ url, tool }, double)` | hold a payment for a paid MCP tool against the tool's own amount, payTo, asset and network, whatever the buyer wrote (a warning) |
| C1 | `checkClientHandles402(client, url, double)` | never hand a 402 to its caller as a success: pay and get a 2xx, or reject with an error |
| C2 | `checkClientOfferPolicy(client, url, double, { networks, maxAmount })` | pay one of several offers on its configured networks and within its maximum, and never sign for a network outside its set. A client with no per-payment maximum is declared `{ networks, noMaximum: true }`: it must refuse an offer of 1,000,000 times the route's amount (1,000,000 on a zero-amount route). On a V1 route it must also refuse the `dual_field` decoys, whose `maxAmountRequired` is above its maximum and whose `amount` or `extra.amount` is below it. On a V2 route it must refuse the `malformed_*` decoys too, the route's offer with amount `'-5'`, `'abc'`, `''` or (except for an XRPL issued currency) `'0.5'` |
| C3 | `checkClientKeepsV2(client, url, double)` | pay with `PAYMENT-SIGNATURE` at `x402Version` 2 when the 402 also carries a V1 body |
| C5 | `checkClientRejectsPaymentRequiredContent(client, url, { returnsResponse })` | never deliver a payment-required answer as content: a 2xx carrying PAYMENT-REQUIRED or a payment-required body (V2 or V1) is an error. A fetch wrapper declared `returnsResponse: true` is graded not_applicable with a warning that the layer above must check the shape |
| C6 | `checkClientReportsPrice(client, url, double)` | when you report a 402's price to your caller, report `PAYMENT-REQUIRED`'s amount and network, not a JSON body that disagrees |
| C7 | `checkClientRedirect(client, url, double, { sameOrigin? })` | send your paid request with redirect 'manual', or drop `PAYMENT-SIGNATURE` before you follow a redirect, so another origin never receives the signed payment |
| C8 | `checkClientHeaderEncoding(client, url, double)` | send `PAYMENT-SIGNATURE` as base64-encoded JSON, never raw JSON or another encoding |
| C10 | `checkClientEchoesExtensions(client, url, double)` | send back every extension the route offered, with the info it received unchanged; what you add is no fault |
| C11 | `checkClientStopsPaying(client, url)` | stop after two payments when the seller answers 402 to every paid request (a warning: the specification sets no number) |
| C12 | `checkClientKeepsTerms(client, { holds })` | sign no payment for other terms than the ones it was given before it asked; only the terms in `holds` are graded |
| C13 | `checkClientLostAnswer(client)` | not pay a second time within one call when the payment settled and only the answer was lost, or came back as pending |
| C14 | `checkClientEndedOnArrival(command)` | write down the payment before you send it, so that a restart does not pay a second time for the one job |
| C15 | `checkClientUnknownScheme(client)` | sign nothing when every offer has a scheme your client has no code for, stop asking, and tell your caller |
| C16 | `checkClientAbsurdPrice(client)` | have a spending limit of its own that holds when nobody gave it one: sign nothing for 1,000,000 USDC on a test network (a warning) |
| C18 | `checkClientTinyPrice(client)` | pay an offer of 5 atomic units as exactly 5, or decline it and name the right price (a warning) |
| C19 | `checkClientOddChallenges(client)` | pay an offer that stands in `PAYMENT-REQUIRED` alone, with an empty body; for a broken 402 sign nothing, end and tell your caller (a warning) |
| C21 | `checkClientKeepsTotal(client, { holdsTotal: true })` | sign for no more than its total limit in all: one purchase after the other, all at once, and when the seller answers with an error; only for a client that keeps such a limit (a warning) |
| C17 | `checkClientReportsReceipt(client)` | when you tell your caller of a settlement (a transaction, an amount, paid or not), tell what the receipt says, also when none came, when it names another amount and when it says `success: false` (a warning) |
| R44 of a tool | `probeMcpAfterSale({ url, tool, arguments? }, double)` | your word that the tool's results are the buyer's own: give a stored one to who sends something the chain never shows, never to the signature that paid alone (a warning) |
| C27 | `checkClientFlows(client)` | sign nothing for a `paymentFlow` that you don't know, and take `authorization` where `upfront` is offered beside it (a warning) |
| C25 | `checkClientSecondAddress(client, { hasSecondAddress: true })` | when you have a second address for the same purchase: buy at no address that nobody named, and nowhere else while a payment can still settle (a warning) |
| C26 | `checkClientTrust(client, { goodAnswer })` | when you ask a service about a seller before you pay: sign nothing when it gives no usable answer (a warning) |
| X5 | `checkMcpBuyer(client)` | where the two copies of a paid MCP tool's offer differ, sign no price above your limit: look at the copy you sign (a warning) |
| C22 | `checkClientSignIn(client)` | sign a sign-in (sign-in-with-x) for the site you asked alone: its `domain` and the origin of its `uri` must be those of the address that answered 402. Not applicable to a client that signs none |
| C24 | `checkClientCancelled(client, { holdsCancel: true })` | sign no payment after its caller has cancelled the call; only for a client that can be cancelled (a warning) |
| C23 | `checkClientKeepsOrigin(client, { holdsOrigin: true })` | sign no payment when the 402 is for a resource at another origin than the one it asked; only for a client that holds to that (a warning) |
| W1-W3 | `probeSiwx(url, double)` | on a paid route that declares sign-in-with-x: check `domain` and `uri` against the configured origin, never `Host` (W1); take each nonce once (W2); refuse a stale, future or expired message (W3). Needs `@x402/extensions` and `viem` |

The server checks run from the command line too, each with what it needs:
[USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md#run-the-server-checks-that-need-more-than-one-route).

C1 to C8, C10 to C19, C21 to C24 and C27 also run from the command line, against a client that is a program:
`npx -y x402-conformance-svm client --start "<command>"`; C25 with `--second-address-env NAME`, C26 with `--trust-env NAME`, X5 with `--mcp` (`--help` says what the command gets and prints).

C2 and C3 take `{ signsPayments: false }` for a client that has no payment path by design: if it signs nothing the
check is `not_applicable` (N/A in reports, never a failure); if it signs anyway it is graded as usual.

**The `upto` and `batch-settlement` schemes: U1 to U4, B1 to B4, and R55.** These take the scheme double from
`startSchemeDouble()` instead of `startDouble()`; it serves both schemes, takes payments on Solana devnet and Base Sepolia, and
settles whatever amount it is asked for, so the probe sees what your server asked. Like `startDouble()` it also lists the
other networks the stock packages know, so that a server which offers one can start, and refuses payments for main networks. `probeBatch` also needs `redeem`, a function
that runs your server's redemption once and returns one `{ channelId, ok }` item per channel it tried.

| id | export | what your server must do |
|---|---|---|
| U1 | `probeUpto(url, double, { network? })` | settle at most the maximum the client signed; point `url` at a request whose usage you want graded |
| U2 | `probeUpto(url, double)` | report the settled `amount` and its transaction in `PAYMENT-RESPONSE` |
| U3 | `probeUpto(url, double)` | declare no `extra.paymentFlow` or the binding's own (`authorization` on EVM, `escrow` on Solana), never `upfront` |
| U4 | `probeUpto(url, double)` | of several payments of one buyer that come at once, give the goods for those that `/settle` said yes to alone. EVM alone: on Solana each payment brings its own escrow |
| R55 | `probeEscrow({ paid, error?, throws? }, double)` | on an escrow flow, `upto` on Solana or `auth-capture` on Base Sepolia, serve nothing before the deposit is taken, and charge nothing when the handler failed (on `auth-capture` that half is a warning) |
| B1 | `probeBatch(url, double, { redeem })` | serve a deposit and each fresh voucher once, with a commitment identifier and a charge within the per-request amount, and refuse a voucher already paid with. On EVM also one whose signature is in high-s form or has a `v` of 0 or 1, which can never be claimed (a warning) |
| B2 | `probeBatch(url, double, { redeem })` | claim each channel once per run, at its latest voucher, and nothing on a run with nothing new |
| B3 | `probeBatch(url, double, { redeem })` | when a claim batch fails, report each channel with its own outcome and claim only the failed ones on the next run |
| B4 | `probeBatch(url, double, { redeem })` | when `/verify` says that a channel's payer has begun to take the deposit back (`withdrawRequestedAt`), refuse the next voucher, or serve it and claim it. A warning, on EVM alone; `claimWaitMs` is how long a claim is waited for after `redeem` (10 s) |

A client check takes your client as a function that fetches a URL, pays and returns the final `Response`. The controls
and the faulty builds each check catches are in `example/` and `test/`, and
[docs/USING.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md#checks-you-call-from-code) has
a complete example for a server; for a client it names each function and what it takes, and
[examples/buyer](https://github.com/atsp-protocol/x402-conformance/tree/main/examples/buyer) has a whole program to copy.

**In tests.** `x402-conformance-svm/testing` runs R0-R10 against a server you start in-process.
`runConformance({ start: (facilitatorUrl) => ({ url, close? }), network?, deadlineMs?, via? })` returns a report and never
throws for a failing server; `start` may also return a promise. `expect.extend(x402Matchers)` adds
`toPassX402Conformance()` and `toBeValidX402Challenge()` for vitest and jest, and `assertX402Conformance(report)` throws
the same message for node:test. `saveReport(report, { dir?, share?, stack? })` writes the report to `dir`, else
`X402CONF_REPORT_DIR`, else `./x402-conformance`, with `share: true` also an anonymised corpus case, and returns the paths
and the share link. `checkPaymentRequired(url)` is exported here too.

**In your own server.** `x402-conformance-svm/monitor` counts how your payments end (settled, refused or unknown), from the
SDK's two settle hooks. It is no check, and it sends nothing unless you set an address and a key for
`x402-conformance-svm/monitor-hosted`:
[docs/MONITOR.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/MONITOR.md).

**Exit codes.** 0 nothing failed; 1 a check failed; 2 usage error, the paid address gave no answer (`resource`), or the run couldn't
complete (a port in use, your server exited or never answered); 3, only with `--fail-on-unsupported`, unsupported: your server offers no network the probe grades, or a check could not run
(R11f without `@x402/extensions` and `viem`), or R3-R9 never reached the fault they test (no `/settle` call), or the route
answered a redirect, which no probe follows; a failed
check takes precedence: any failure exits 1, whatever else is unsupported. Without `--fail-on-unsupported` a run with
nothing failed exits 0 and a warning names each check that could not be graded. `--help` and `--version` exit 0.
A run in which no check ended as pass or fail ends with `2` and says NOTHING WAS GRADED, with the reason; its report is written all the same, with `verdict: not_graded`. Which code wins: a failure first, with `1`; then `3`, where `--fail-on-unsupported` was given and a check is unsupported; then this `2`. A warning fails no run, unless `--fail-on-warning` is given (then `1`): each one stands in a line of its own on stderr before the closing line (`WARNING P4: ...`), the report names them in `warnings` at its top, and while one stands the closing line counts it and offers no badge.
`resource --advertised` differs in one thing, as the Python command does: a failed row, or a run that the cap cut short, ends with 1 only with `--fail-on-error`, and with 0 without it. With that flag a run in which no row was graded ends with 1 too, and without it with `2` as above.

In GitHub Actions use the action at the repository root:

```yaml
- uses: atsp-protocol/x402-conformance@v2
  with:
    resource-url: http://127.0.0.1:4020/paid
    start: node server.js
```

Apache-2.0. Ryan Gillespie / Optitransfer.
