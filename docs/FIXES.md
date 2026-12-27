# What failed and how to fix it

One section per check. Each failed check in the job summary, in SARIF (GitHub code scanning) and in JUnit links to
its section here. [SPEC.md](SPEC.md) quotes the spec text behind each check. These are fixes for the property a check
tests. Passing a check is evidence about that property only, not certification of conformance to x402.

This page is the newest text, and the link in an older run leads here too: where an older version told you something else, the
section says so, and what stands here is right.

Checks run in five places: **S** checks read a facilitator's `GET /supported`, and S5, which runs offline with the F
checks, also sends `/verify` once for each kind it lists; **P** checks read the 402 answer of a paid URL; **F** checks
drive a facilitator (a double offline, or a facilitator you run on devnet) and the resource-server guard in front of
it; **R** checks put a facilitator double in front of your resource server and request your paid route; **C** checks
put a recording proxy in front of a paid route and grade the client that pays it.

Severity: an **error** fails the run (with `--fail-on-error` or in the Action); a **warning** is reported and never
fails it. A probe result of **unsupported** means nothing was graded.

## S0
**What failed.** `GET <facilitator>/supported` didn't answer HTTP 200 with a JSON object: a non-2xx status, a body over
1 MiB or a body that isn't a JSON object. No other S check could run. When no HTTP status came back at all (a timeout, a
refused connection, a DNS or TLS error), S0 is not graded and says why in `not_graded`; that is no pass, as under [P1](#p1).
**How to fix it.** Check the URL is the facilitator's base URL (the suite appends `/supported`). Serve `/supported`
with `content-type: application/json`. If the endpoint answers 401 or 403 because it needs credentials (Coinbase CDP,
for example), set `X402C_FACILITATOR_AUTHORIZATION` to the full `Authorization` header value and
`X402C_FACILITATOR_AUTH_HOST` to the facilitator's host name. The credential goes to that host only and is never
printed.

## S1
**What failed.** A response with any `x402Version: 2` kind is missing `kinds` (array), `extensions` (array) or
`signers` (object). A response whose kinds are all `x402Version: 1` is graded against V1 §7.3, which defines `kinds`
only. In both, every entry of `kinds` has to be an object with a whole number as `x402Version`, a `scheme` and a `network`; the
result names each entry that isn't, with its place in the list. The form of a V2 network is S2's.
**Why it matters.** V2 §7.3.1 makes all three required. Clients and resource servers read `signers` to check who will
pay fees and sign; without it they can't verify a fee payer.
**How to fix it.** Return all three, even when empty: `{"kinds": [...], "extensions": [], "signers": {}}`. A
facilitator that adds V2 kinds has to return the V2 shape.

## S2
**What failed.** A kind with `x402Version: 2` names its network without CAIP-2, for example `base-sepolia`.
**How to fix it.** Use `namespace:reference` IDs (V2 §11.1): `eip155:84532`, `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`.
Keep V1 names only on `x402Version: 1` kinds.

## S3
**What failed.** A Solana V2 kind uses a V1 name such as `solana-devnet`, or a `solana:` ID that isn't mainnet
(`solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`), devnet (`solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`) or testnet
(`solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z`, the ID in the x402 SDK; the pinned Solana guide names the other two).
**How to fix it.** Use the published genesis-hash IDs from the Solana x402 guide. A typo here makes clients that match
networks exactly skip your facilitator.

## S4
**What failed.** Error: a Solana `exact` kind has no `extra.feePayer`, or the value isn't a 32-byte base58 key.
Warning: the fee payer isn't listed in `signers` under a pattern that matches the kind's network (the exact CAIP-2 ID
or `solana:*`). The spec doesn't say the fee payer must be listed; I infer it from V2 §7.3.1, which describes `signers`
as the facilitator's public signer addresses, so on its own it is a warning.
**Why it matters.** The client builds the transaction with this fee payer. A wrong or unlisted key means payments that
fail to settle, or a fee payer clients can't verify.
**How to fix it.** Set `extra.feePayer` to the key that will sign as fee payer and list it in `signers` under
`solana:*` or the kind's exact network ID.

## S5
**What failed.** A kind that `/supported` advertises got no structured `/verify` answer: the call raised or answered
5xx, the connection dropped, or the answer was `isValid: false` with no `invalidReason`. S5 also fails when
`/supported` itself fails or lists no kinds, because nothing could be graded.
**Why it matters.** A resource server and its clients read `/supported` to choose a kind and expect `/verify` to give
a verdict for it. A kind that errors at `/verify` looks supported but fails every payment, and a refusal with no reason
can't be acted on.
**How to fix it.** Advertise only the kinds your `/verify` has a handler for. For each one, answer `isValid: true`, or
`isValid: false` with an `invalidReason`, and keep 5xx for the facilitator's own failures.

## F1
**What failed.** A malformed payment payload was accepted (`isValid: true`) instead of rejected.
**How to fix it.** Validate the payload's shape and decoding before anything else and answer `invalid_payload` on any
error. Parse failures, missing fields and transient decode errors must fail closed (SVM exact §2.1.2).

## F2
**What failed.** A transfer below `PaymentRequirements.amount`, or a dust amount, was accepted.
**How to fix it.** Compare the decoded transfer amount with `amount` as integers in base units, after decimals, and
reject anything lower (SVM exact §1.1, §1.4), by a single unit too: the check offers a payment of 1 and one of the price less
one, and names the one that was accepted. No rounding, no tolerance. Check the mint and destination at the same time.
Take the requirements from their own place in the request, `paymentRequirements` beside `paymentPayload` (V2 7.1, 7.2), by a JSON parser and never by a search in the text: the payer
writes the payment, and can put a `paymentRequirements` with a price of one unit into it. The check sends such a payment (`his_own_terms_in_the_payment`). To refuse it for the member you don't know is right too.

## F3
**What failed.** The same payment payload settled successfully twice, or a resource server served it twice. On Solana a second
success fails also when it names the transaction of the first. The exact scheme says of methods where a payment sent
again looks like the first one: "Such methods MUST deduplicate settlements atomically across every process serving `/settle`" (scheme_exact.md,
facilitator-submitted, Duplicate delivery). On EVM a second success that names the same transaction is a warning of `x402conf facilitator` and
fails nothing: the payer paid once, and a shop that takes each success for a sale delivers for each. The same page says: "A consumed primitive MUST
produce a settlement failure, never a success"; it says nothing on an answer from a record.
**Why it matters.** A replayed payment (the `PAYMENT-SIGNATURE` header in V2, `X-PAYMENT` in V1) buys the resource twice for one payment.
**How to fix it.** Keep a duplicate-settlement cache keyed by the transaction (SVM exact, Duplicate Settlement
Mitigation) and answer `duplicate_settlement` on a hit. Make check-and-insert atomic: a read followed by a separate
write double-credits under concurrency (see `racy_not_nodup` in the Lean models). Record the key once the outcome is
final, so a retried `settlement_pending` still reaches its result (F7).
On Solana the chain doesn't do this for you: the same transaction sent again gets the same signature and moves nothing, so a service that
only looks at that signature says success to everybody who brings the payment. Published as GHSA-qr2g-p6q7-w82m (GO-2026-4647).
On EVM, if you give a lost answer again on purpose, say so in it, and don't leave the shop to guess.
**What `x402conf facilitator` can't see.** An error, a 408, 425 or 429, or silence to the second `/settle` says neither yes nor no: F3 is `not_run` then, unless the payment moved twice on the chain.

## F3a
**What failed.** Your facilitator refused the second settlement of a payment that had already settled, which is right,
and the reason it gave does not say so: there was no reason, or one the specification does not list, or the same reason
it gives a payment that was never valid. This is a warning, not an error.
**Why it matters.** A seller reads that reason to decide what to tell its customer. Told only that the payment is
invalid, it cannot tell "this already settled" from "this was never good": it either serves a second time or turns
away a customer who paid.
**How to fix it.** Answer a duplicate with a reason of its own. The SVM and XRPL exact schemes name it,
`duplicate_settlement` (Duplicate Settlement Mitigation); on other schemes the specification names none, so use that
one or another reason of V2 section 9 that you give nothing else. Where you can, name the first transaction beside it.
This check decides no listing in the matrix.

## F4
**What failed.** A memo or nonce that was already used settled again in a new transaction. Or (`both_under_way`): two payments with one nonce and different amounts were
under way at the same moment, the cheap one went into the block, and your service said `success` to the dear one, for a transfer that was not its own.
**Why it matters.** If your server ties one purchase to one memo, two transactions with the same memo can unlock two
purchases' worth of state. On devnet, the reference facilitator (`@x402/svm` 2.28.0) deduplicates by transaction but
not by memo, so this is yours to enforce.
**How to fix it.** Record consumed memos or nonces and reject a second use, atomically, in the facilitator or in the
resource server that maps memos to purchases. When a transfer fails because its nonce is used, look at what used it: say `success` only of a transfer of this payment's own
amount and token to its own `payTo`, and never because the nonce is gone.

## F5
**What failed.** A payment counted as settled before it was confirmed, or `settlement_pending` came back without a
non-empty `transaction` or without the `network`.
**How to fix it.** Return `success: true` only after the confirmation level you require. When you can't confirm in
time, return `settlement_pending` with the transaction signature and the network it was submitted on (V2 §9), so the
caller can reconcile on chain.

## F6
**What failed.** A facilitator timeout or malformed response was treated as a successful settlement.
**How to fix it.** In the resource server, credit only on a well-formed `success: true` answer. After a timeout, a
network error or an unparsable body you don't know: serve nothing, make no new offer, and let the same payment be sent again. The money may
have moved ([R18](#r18)).

## F7
**What failed.** A `settlement_pending` settle retried with the same body didn't reach its final result, came back with
a different transaction, or was credited more than once.
**How to fix it.** Treat `settlement_pending` as non-terminal (V2 §9). On retry, look up the same transaction and
return its final outcome; don't answer `duplicate_settlement` for a payment that never finished. Credit once, on the
final success.

## F8
**What failed.** A transaction that failed on chain after `settlement_pending` was still reported as pending.
**How to fix it.** Once the chain shows the transaction failed, answer `invalid_transaction_state` and keep that answer
for every later retry.

## F9
**What failed.** A 503, an HTML or other non-JSON page, or a truncated `/settle` body was credited, or the payment
couldn't be retried afterwards.
**How to fix it.** Check the status code, the content type and that the body parses before reading `success`. A 5xx
with a success-looking body is still a failure. Keep the payment retryable so a later well-formed answer credits it
exactly once.

## FX
**What failed.** A fault-injected facilitator double passed every check, so the suite would have missed that fault.
This is a bug in the suite, not in your code.
**How to fix it.** Open an issue with the `offline.json` output. Don't rely on that run's other results.

## F10

**What failed.** The verifier accepted a payload it had already settled under a different PaymentRequirements set, so the payment was treated as authorising a request it was never made for.

**How to fix it.** Record a requirements hash (canonical JSON of the requirements) for every transaction at its first `/settle`, and refuse the same transaction against any different hash, in `/verify` and in `/settle`. `/verify` itself records nothing ([F11](#f11)). Fail closed when the requirements are missing or malformed. Keep the existing duplicate-settlement and memo checks: a legitimate retry of the same request keeps its idempotency contract, and a fresh payment for the new requirements settles normally.

## F11
**What failed.** Calling `/verify` changed payment state: a second `/verify` of the same payment failed as a
duplicate, or the payment could no longer settle, or it settled at verify time. Since 2.2.0 the check asks `/verify` about the
payment once for another request first: a hash of that request, kept there, blocks the payment for the one it was made for.
**Why it matters.** Resource servers call `/verify` before they run the handler and may call it again on retry. If
verification commits anything, a payment can be burned without being settled, or counted twice.
**How to fix it.** Keep `/verify` read-only (V2 §7.1): check signature, amount, recipient, asset and expiry, and record
nothing. Record the transaction, nonce and requirements hash in `/settle` only.

## P1
**What failed.** An unpaid `GET` of your paid URL wasn't answered with HTTP 402. A 200 means content is served without
payment; a 5xx means the route is broken; and a 409, 404 or other answer that still carries a `PAYMENT-REQUIRED` header or
an x402 body is a paywall that answers with the wrong status.
**How to fix it.** Put the payment middleware in front of the route and check the URL.
**No answer.** When no HTTP status came back at all (nothing in 15 seconds, a refused connection, a name that doesn't resolve,
a TLS failure), P1 is not graded: `not_graded` in the detail says why and `waited_s` for how long. That is no pass. The
Action fails, `--fail-on-error` ends with exit code 2 and nothing is listed. Any status at all is an answer and is graded.
**Not a paid route at this time.** A 3xx, or a 4xx other than 402, with no `PAYMENT-REQUIRED` header and no x402 object in
its body (no `x402Version` with `accepts` or `error`) is graded not applicable, with the warning "not a paid route at this
time": the route has stopped charging, moved, or does not exist. The run's summary does not count it as a failure. The
detail keeps the status, content type and the first 512 bytes of the body, so you can see which it was. Still P1 errors:
a 2xx, a 5xx, a non-402 answer with a `PAYMENT-REQUIRED` header, and a non-402 answer whose body is an x402 object.

## P2
**What failed.** The 402 carried no `PAYMENT-REQUIRED` header (V2) and no V1 `PaymentRequired` JSON body, or the header
isn't base64-encoded JSON.
**How to fix it.** V2 servers send the `PaymentRequired` object base64-encoded in `PAYMENT-REQUIRED` (V2 HTTP
transport). If a proxy strips custom headers, allow it, and expose it to browsers with
`Access-Control-Expose-Headers: PAYMENT-REQUIRED`.

## P3
**What failed.** The `PaymentRequired` object has no `x402Version` of 1 or 2, no `resource.url` (V2), or an empty
`accepts`; or a V2 object was found in the body instead of the header.
**How to fix it.** Follow V2 §5.1.2: `{"x402Version": 2, "resource": {"url": ...}, "accepts": [...]}`. Since 2.2.0 a warning beside a pass says that the resource is on a name reserved for examples (`example.com`): put your own address there.

## P4
**What failed.** An `accepts` entry lacks `scheme`, `network`, `asset`, `payTo`, `amount` (V2; `maxAmountRequired` in
V1) or `maxTimeoutSeconds`, or has the wrong type: the amount must be a string of atomic units (`"10000"`, not
`"0.01"`, and without a leading zero: `"010000"` is no canonical number, and F1 has a facilitator refuse it), the network a
CAIP-2 ID in V2, the timeout a positive integer. Exact offers on XRPL (`xrpl:`) follow the
XRPL exact scheme instead: native XRP (`asset` `"XRP"`) is an integer string of drops (`"1000000"` is 1 XRP), and an
issued currency (`asset` a 3-character code or 40 hex characters) is its decimal value (`"10.5"`, `"0.01"`): digits, at
most one `.`, digits after it, no sign, above 0.
**Warnings that do not fail P4.** An XRPL issued-currency value in exponent notation (`"1e-2"`): the scheme shows only
plain decimals, so write `"0.01"`. A decimal amount on a network the pinned spec has no scheme document for: the suite
cannot tell whether that network defines decimal amounts, so it names the network and does not grade the format.
An amount of zero written as an integer string (`"0"`), in V2 or V1, outside the XRPL exact scheme: it is in atomic
units, and V2 5.1.2 of the pinned spec does not say whether zero is allowed, so the suite names the entry and does not
fail it; `"0.0"`, a negative or missing amount still fail.
An offer of the `exact`, `upto` or `batch-settlement` scheme whose `payTo` is no address on its network (`0x` and 40 hexadecimal digits on EVM, 32 bytes in base58 on
Solana), or is the zero address: V2 5.1.2 allows "a recipient wallet address or role constant", so a word is not wrong by the
text, but a stock client can't pay to it, and a payment to the zero address fails or is lost. Put your own address there.
An offer of one of these three schemes whose `payTo` is a known dead address: `0x000000000000000000000000000000000000dEaD` on EVM, for which nobody holds a
key, or Solana's incinerator `1nc1nerator11111111111111111111111111111111`, which burns what it is credited. It is a valid address,
so nothing fails and a stock client pays to it: the money is gone. Put your own address there.
An offer of one of these three schemes whose `payTo` is an address the x402 specification prints in its examples,
`0x209693Bc6afc0C5328bA36FaF03C514EF312287C` on EVM or `2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4` on Solana: a payment to it goes to whoever holds it, not to you. Put your own address there.
An offer that states two prices, `amount` and version 1's `maxAmountRequired` with different values. The spec doesn't
forbid the second field, so P4 passes; but a client that reads the one pays another price than a client that reads the other. Keep the field of the version you serve, or give both the same value.
**How to fix it.** Let your x402 SDK build the requirements from a route config rather than writing them by hand.

## P5
**What failed.** A scheme-specific field is missing. EVM `exact` with EIP-3009 (the default transfer method) needs
`extra.name` and `extra.version`, the token's EIP-712 domain; Solana `exact` needs `extra.feePayer`.
**Why it matters.** Without them a client can't build a payment that verifies.
**How to fix it.** For USDC on Base Sepolia, `"extra": {"name": "USDC", "version": "2"}`. For Solana, take the fee
payer from your facilitator's `GET /supported`.

## P6
**What failed.** The base64 `PAYMENT-REQUIRED` header is larger than 8 KB (warning) or 16 KB (error).
**Why it matters.** Common proxies, CDNs and servers cap header size around 8-16 KB; past the cap the 402 is dropped or
replaced with a 4xx/5xx, and clients never see the offer. One client limit: aiohttp 3.14.5 rejects by default a header whose name and value together exceed 8190 bytes (max_field_size; its pure-Python parser counts the whole line), so a PAYMENT-REQUIRED value above 8172 to 8174 bytes is refused; P6's thresholds stay 8 KB and 16 KB.
**How to fix it.** Offer fewer `accepts` entries per route, keep `description` and extension `info` short, and move large
schemas (Bazaar `outputSchema` and the like) out of the header into the response body or a linked document.

## P7
**What failed.** An offer whose scheme defaults to a non-authorization flow (`upto` on Solana defaults to escrow) has no
`extra.paymentFlow`.
**Why it matters.** V2 §6.1 says `extra.paymentFlow` MUST be present when the flow isn't authorization, and clients and
facilitators that read it fall back to authorization semantics when it's absent. It's a warning because the upto SVM
scheme text allows omitting it.
**How to fix it.** Set `extra.paymentFlow` (`"upfront"` or `"escrow"`) on every such offer.

## P9
**What failed.** The 402 carries the bazaar discovery extension, and its `info` (usually the `info.input` example: the
query parameters, body or tool arguments) does not validate against the `schema` it ships with. The result lists each
problem with its path, for example `at /input/queryParams/limit: "3" is not of type integer`. An external `$ref` or
`$id`, or a `$schema` other than Draft 2020-12, fails too.
**Why it matters.** The bazaar extension says facilitators must validate `info` against `schema` before cataloging. An
example that fails its own schema can keep the endpoint out of a discovery catalog, and agents that build calls from
the schema and the example get two different answers.
**How to fix it.** Make the example match the schema (send `3`, not `"3"`, for an integer), or change the schema to
what the endpoint really accepts (query string values are strings, so `type: string` is also a valid choice). Keep
`$ref` same-document (`#/...`).

## P10
**What failed.** With `--well-known`, the host's `/.well-known/x402` manifest does not match the live 402: the paid URL
is not in `resources`, an entry is not HTTPS on this host or a subdomain, or the declared terms (scheme, network,
asset, payTo, or an atomic `amount`) match none of the live offers. It is a warning: the live 402 is what clients pay.
**Why it matters.** Crawlers and agents read the manifest to find what you sell. A stale or incomplete one hides paid
routes or advertises a price or recipient you no longer use, and an off-host entry is ignored by careful consumers.
**How to fix it.** Generate the manifest from the same route configuration as the payment middleware, list every paid
URL on your own host, and keep `payTo`, `asset`, `network` and `amount` in step with the 402.
State the amount in atomic units in `accepts[].amount` and it is compared; a price written in another way is not, and a
`note` in the result says so.
If it says that entries in `resources` state a price and no address, a reader can't tell what the price is for: give each
of them its `url`. A relative `path` counts as an address; `url` is the one that is compared. A manifest without a
`resources` list is not compared at all, and a `note` says that too.

## P11
**What failed.** Your 402 carries the terms twice, in the `PAYMENT-REQUIRED` header and in a JSON body with `accepts[]`,
and an offer in the body states another `network`, `asset`, `payTo` or amount than every offer of the header. It is a
warning: the pinned spec puts the terms in the header and has no rule for the body.
**Why it matters.** A crawler or a simple client that reads only the body is told a price or a recipient that your
server does not hold it to. It declines a route it could afford, or signs terms the server then refuses.
**How to fix it.** Build the body from the same object as the header, or send no terms in the body at all: an empty
object, or an error message, misleads nobody. A V1 body beside a V2 header must state the same amount and recipient.

## P12
**What failed.** The unpaid request was answered 402, and the answer took more than 10 seconds. It is a warning: the
pinned spec sets no time for the 402 (`maxTimeoutSeconds` bounds the payment, not the wait for the challenge).
**Why it matters.** Many clients and agents stop waiting after 10 seconds. They never see your price and record the
route as dead, and a catalogue that probes it does the same.
**How to fix it.** Answer the 402 before any slow work: it needs only the route's price, not the handler. On a host
that sleeps when idle, keep an instance warm or wake it on a schedule, and measure the first request after an idle hour.

## P13
**What failed.** The bazaar declaration in your 402 holds one of two known traps: a member named `bodyFields`, in the
example (`info`) or in your schema's properties, or a NUL escape in a `pattern` of your schema. It is a warning: P9
holds the example to your own schema, and your schema allows it.
**Why it matters.** The pinned bazaar extension names the request body's fields `body` and `bodyType`. A catalogue that
reads the extension's own shape finds no body under `bodyFields` and lists nothing, without an error you would see.
Some validators refuse a schema whose pattern holds a NUL escape, and the route is left out of the index.
**How to fix it.** Name the fields `body` and `bodyType`, as the extension does. Write a pattern without a NUL: if the
point is "no control characters", say which characters are allowed instead.

## P14
**What failed.** You gave the suite the request your route is declared to take, its method and a body, and the route
answered that unpaid request with a 400, 404 or 405 where a 402 is due. It is a warning: the spec does not say which
comes first, the check of the input or the 402.
**Why it matters.** A buyer's client sends the request your listing or schema describes and expects the price. It gets
an error with no offer in it, so it cannot pay, and the route looks broken or unpaid to it. Refusing an empty or
invalid body before you ask for payment is right, and is not what this check grades.
**How to fix it.** Send the same request yourself, without a payment, and read the answer. If the body is valid by your
own schema, answer 402 with the offer. If your validation is stricter than the schema you publish, bring the two in
line. If the route takes another method, answer 405 with an `Allow` header that names it, and list that method.
`ts/example/hardened-server.ts` takes `POST /paid` this way: a body that is no JSON object gets 400, any JSON object
gets the 402.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## P15
**What failed.** An EVM `exact` offer in your 402 states an EIP-712 `name` or `version` in `extra` that is not the one
its token contract signs under. The result names the offer, what it states, and what the contract was read to hold.
**Why it matters.** The buyer signs the payment over the domain your offer states, and the token contract checks the
signature against its own. They differ, so every payment for that offer is refused, and nothing tells the buyer why. It
happens when the name is copied from an example: USDC signs as `USDC` on Base Sepolia and as `USD Coin` on Base.
**How to fix it.** State the token's own values. Read them from the contract on the network you offer, `name()` and
`version()`, or take them from the table in `src/x402conf/token_domains.py`, where each row names the block it was read
at. If you offer on a testnet and on mainnet, set them per network and never share one constant between the two.
This check fails as an error. It decides no listing in the matrix.

## P17
**What failed.** An address in your own list of what you advertise did not answer with a 402 that has the terms in the list. The
result names the row, and what was wrong: the status, the terms that differ, or that no answer came.
**Why it matters.** A buyer comes with what you advertise. A 404 ends the visit; another price or another recipient is refused by a
careful client; and a 200 gives the work away.
**How to fix it.** Decide which of the two is right. If the server is, change what you advertise, in every place that has it, and the
list with it. If the list is, bring the address back, for example by giving the short address the same route and price as the full
one, or put the price right. When a row answers 200, look at what stands in front of your server: a proxy that rewrites an address
after the payment check serves it unpaid. [ADVERTISED.md](ADVERTISED.md) says how the list is made.

## F12
**What failed.** The offline check asked the facilitator to verify a well-formed payment on a network no facilitator
supports (`x402conf:unsupported`), and one whose asset is an address with no contract code. It answered
`isValid: true` for at least one, answered without an `invalidReason`, or raised.
**Why it matters.** A facilitator that trusts the network and asset in the requirements verifies payments it can
never settle, or "payments" in a token that does not exist. The resource server serves on that verdict, or settles
against an address with no code and gets a meaningless success.
**How to fix it.** Before anything else in `/verify`, check that the payment's (scheme, network) is one you advertise
and that the asset is a known token contract on that network (an allow-list, or a code check against the chain), and
answer `isValid: false` with a specific reason (`unsupported_network`, `invalid_asset`) when it is not.
**With the x402 packages.** Their facilitators throw for a version, a scheme or a network they don't know, and a server in front of them answers
500 ([issue 4696](https://github.com/x402-foundation/x402/issues/4696)). Catch it and answer the refusal: `ts/example/stock-facilitator.ts` shows how.

## F13
**What failed.** The offline check asked the facilitator to verify a payment that carried the quoted amount to the
quoted recipient but settled a different mint. It answered `isValid: true`, or settled it.
**Why it matters.** The asset is part of what a payment is. A verifier that binds only the amount and the recipient
accepts a payment in a token the route never priced, so the resource server serves on a payment it did not sell.
**How to fix it.** In `/verify`, compare the payment's on-chain asset to `PaymentRequirements.asset` and answer
`isValid: false` when they differ. Do not take the asset from the requirements on trust; read it from the signed
authorization or the on-chain transfer and require an exact match.

## F15
**What failed.** `/verify` or `/settle` was given a non-object body, an empty object, a body with no authorization, no payment at all (`null`), or an authorization that is an empty object. It answered HTTP 5xx, or `isValid: true`, or the library raised and nothing turned that into a structured refusal. Or it answered, and after that body, or after a request that was cut off in the middle of its body, the service no longer answered `/supported`.
**Why it matters.** A malformed payload is a client error. A 5xx says the facilitator failed, so a caller retries or treats the route as down, and the failure is not the structured reject V2 §9 names.
**How to fix it.** On each of those bodies, answer with a structured refusal: HTTP 400 or 422, or HTTP 200 with `isValid: false` and an `invalidReason`. Catch the decode error. Do not let it become an unhandled exception. A caller that hangs up in the middle of its body is owed no answer; the next caller is.

F15 records the reason you give and does not require one code: V2 §9 lists `invalid_payload` and `invalid_x402_version` among others without saying which a malformed payload gets or in which order a facilitator checks, and a payload with no `x402Version` of its own may rightly be refused on the version first. A reason outside V2 §9 is noted beside the result, not failed.

**The warning about a false signature.** With `--start` the check asks one thing more: a payment with a signature that isn't the payer's comes first, with the payer and the nonce of a sound one, and then the sound one. If
the sound one is not taken, F15 passes and warns. Anybody can write down a payer and a nonce, so look at the signature before you keep a nonce: who can't sign must not use up another one's payment.
**With the x402 packages.** Their facilitators throw for a version, a scheme or a network they don't know, and a server in front of them answers
500 ([issue 4696](https://github.com/x402-foundation/x402/issues/4696)). Catch it and answer the refusal: `ts/example/stock-facilitator.ts` shows how.

## F16
**What failed.** The facilitator is registered for one testnet and was given a correctly signed payment for a different network in the same family. It answered `isValid: true`. (F16 is graded on a signed payload: an unsigned body cannot show that a refusal came from the network check, so the unpaid facilitator run leaves F16 to the self-hosted run.)
**Why it matters.** A family prefix is not a registration. Accepting every network in the family settles a payment against a network the facilitator did not advertise.
**How to fix it.** Compare the requirement's CAIP-2 `network` to the exact ids you registered. Answer `isValid: false` with `invalid_network` or `unsupported_scheme`. Do not treat `eip155:*` as registered.
**With the x402 packages.** Their facilitators throw for a version, a scheme or a network they don't know, and a server in front of them answers
500 ([issue 4696](https://github.com/x402-foundation/x402/issues/4696)). Catch it and answer the refusal: `ts/example/stock-facilitator.ts` shows how.

## F14
**What failed.** The offline check asked the facilitator to verify a payment whose authorized network differed from
the requirement's network, at the same amount, recipient and asset. It answered `isValid: true`, or settled it.
**Why it matters.** A verifier that binds only the amount and the recipient lets a payment authorized for one chain
settle a route priced on another. The sharpest form is a cross-chain signature replay: an EIP-3009 authorization
whose EIP-712 domain omits `chainId` is cryptographically valid on every chain that shares the token address. This
check covers the facilitator-side network binding; F14a tests the mis-bound signature itself.
**How to fix it.** In `/verify`, reject a payment whose authorized network is not the requirement's `network`
(`invalid_payment_requirements`), even when amount, recipient and asset match. Separately, make sure the EIP-712
domain carries the correct `chainId` so the signature itself cannot be replayed across chains.
**With the x402 packages.** Their facilitators throw for a version, a scheme or a network they don't know, and a server in front of them answers
500 ([issue 4696](https://github.com/x402-foundation/x402/issues/4696)). Catch it and answer the refusal: `ts/example/stock-facilitator.ts` shows how.

## F14a
**What failed.** The offline check had a throwaway key, generated for the run and never funded, sign an EIP-3009
`TransferWithAuthorization` over an EIP-712 domain with `chainId` omitted, then replayed that signature against a
requirement on a second network at the same token address, amount and recipient. The facilitator answered
`isValid: true` on `/verify`, or settled it. (If the control, signed over a domain bound to the first network's
`chainId`, did not verify and settle there, the result says so and the replay is not graded as safe.)
**Why it matters.** EIP-712 binds a signature to a chain only through the domain's `chainId`. Without it the domain
separator, the digest and so the signature are the same on every chain where the token has the same address, which
is common for CREATE2 deployments. Anyone who sees the payment on one chain can settle it again on another and move
the payer's funds there.
**How to fix it.** In `/verify` and again in `/settle`, rebuild the EIP-712 domain the signature must cover from the
requirement: its `chainId` from the requirement's `network` and its `verifyingContract` from `asset`. Reject a
payload whose domain omits `chainId` or names another chain (`invalid_exact_evm_payload_signature`). Never verify
against a domain taken from the payload as given.

## R0
**What failed.** An unpaid request to your paid route didn't get a 402 with a decodable `PAYMENT-REQUIRED` header.
If the header decoded but offered no `exact` payment on Solana devnet or Base Sepolia, the result is **unsupported**
(exit code 3 with `--fail-on-unsupported`; by default exit 0 and a warning naming it), not failed: nothing was graded.
**How to fix it.** Make sure the probe reaches the paid route and the middleware sets the header. For an unsupported
result, offer `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` or `eip155:84532` on a test build of the route. Fix this
first: the other results depend on it.

## R1
**What failed.** A request with a payment the double settled successfully wasn't served, or it was served but your
server never called the double's `/verify` or `/settle`, or it was served and the payment that was sent was not settled within
two seconds of the answer.
**How to fix it.** Let your server ask the payment service that the run puts in place: name the variable it reads with
`--facilitator-env NAME` (for a server that reads `FACILITATOR_URL`: `--facilitator-env FACILITATOR_URL`), or give the address that stands
in its code with `--facilitator-is URL` (a Node server). Nothing in the server has to change for either. A server that reads `X402_FACILITATOR_URL` needs neither: the run sets it. Until the server asks
the probe's double, it is talking to another facilitator, and the probe stops instead of reporting results that would mean nothing.
**Served, and not settled by then.** `/verify` moves no money: it says that a payment could be settled. A server that serves on
that yes and has not asked `/settle` for this payment two seconds after its answer has not charged the buyer by then, and a
`PAYMENT-RESPONSE` that it writes itself changes none of it. The result names how often `/verify` and `/settle` were asked.
Settle the payment you verified before you answer, and serve when the answer says so; or declare the flow that settles later
(upfront, escrow), which [R19](#r19) grades. A server that settles right after it has answered still passes here, and its
result says `settled_after_the_answer`: the answer left before the settlement's own answer was known, so if it then fails,
the goods are gone.
The probe's payments are real EIP-3009 authorizations signed over your offer's EIP-712 domain, so a server that checks the
signature itself is fine. If your exact EVM offer has no `extra.name` or `extra.version`, nothing can be signed: the paid
checks are "unsupported" with "no EIP-712 domain in the offer"; add your token's EIP-712 name and version to `extra`.

## RX
**What failed.** The probe couldn't run to completion: the facilitator double's port was taken, something else was
already answering on your server's port, your `--start` server exited or never answered within 60 s, or the probe
crashed. The error is in `resource-server.json` and the job log.
**How to fix it.** Free the port or pick another with `port`, and check your server's start command and logs.

## R2
**What failed.** The same payment presented twice was served twice, and the second answer was not the stored one (F3).
The copies are right in one case: each is the stored answer that this payment bought. Three things hold
together then: no further `/settle` call was made for a copy, every served copy carries a `PAYMENT-RESPONSE` that names the
one settlement, and every served body is byte for byte the first one. The result says which of them did not hold.
**How to fix it.** Reject a payment whose transaction you've already served, or answer it from the record of the one
settlement, as R20b asks for a retry. When `/settle` gave no clear yes, the payment is not
free: name it, make no fresh offer, and go on as under [R18](#r18).
**"Seen before" is not "paid".** `duplicate_settlement`, or a nonce that is already used, says that this payment was met before, and not that
you got the money. Serve when you find the transfer to your own address on the chain; until then answer 409, name the payment, and make no
new offer. One transfer buys one thing: keep the record by the payment itself (network, token, payer and nonce; on Solana the message that the payer signed),
never by the path or the text it came with.
**If you answer from a record.** Whoever holds the signed payment can get the answer again. Limit that: let the stored answer end
after a time, and bind the record to the request. Key it by the payment and never by the request alone: two orders with the same
input are two payments. This check cannot tell a handler that ran again and gave the same bytes from a record; an answer that
carries a time or a counter shows it.
**A hook can serve what nobody paid.** On the stock server a hook on `onSettleFailure` that answers `recovered: true` turns a refused or a lost settlement
into a sale: in a run of 25 December 2026 (`ts/test/fix-texts-run.test.ts`) the goods went out for a payment that never settled. Answer it only for a payment whose transfer you found on the chain.
**A shop where one payment buys a time** (an hour, a day) serves the same payment again, rightly, and from outside that looks like a payment that buys twice. Say it with
`--pays-for-a-time`: this check, [R35](#r35) and [R41](#r41) don't apply then. The word excuses nothing where money is asked for again: two settlements for one
payment, or a second `/settle`, fail as before. Look yourself that the door closes when the time is over.
**When it says `unsupported`.** The second send, or both, got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with a payment that comes twice, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.

## R3
**R3 to R9 "unsupported": the fault was never reached (no /settle call).** Each of R3 to R9 records the `/verify` and
`/settle` calls its paid request made (`facilitator_calls` in the detail; R2 records both presentations'). When the
request was not served and made no `/settle` call, your server refused it before the fault the check sets up (for
example a rate limit after the first paid request, or a refusal right after `/verify`), so the check could not grade it:
it is `unsupported` with the reason `the fault was never reached (no /settle call)`, never a pass. This differs from
R19's and R21's `unsupported`, where the offer does not declare what they test. Content served is still a failure,
whatever the server asked the facilitator. The CLI exits 1 if any check failed, and 3 only when nothing failed but a
check is unsupported and `--fail-on-unsupported` is set; by default it exits 0 and names the check in a warning.
**How to fix it.** Let each paid request of a probe run reach `/settle`: lift a per-client limit or a payer block for the
probe's run, and settle every payment that `/verify` accepts.

**What failed.** Your route served content while `/settle` never answered (F6). The double holds the request open
and never answers; your server passes if it serves nothing until the probe's 60 s deadline, whatever its own
facilitator timeout. (Before 1.3.0 the double answered success after 30 s, which wrongly failed servers that waited
longer than that for a real answer.)
**How to fix it.** Serve only after a well-formed `success: true`. On a timeout the money may have moved. Answer 409 or 503
without content, name the payment, say "send the same one again", and make no fresh offer (no `PAYMENT-REQUIRED`): a buyer who follows one
can pay twice. Until 2.1.0 this page allowed a 402 here, and that was wrong. Do not say "you were not charged" either: nobody knows
that yet, and R3 to R7 warn of an answer that claims it. What comes next: [R18](#r18).

## R4
**What failed.** Your route served content when `/settle` answered an HTML 502 (F6).
**How to fix it.** Serve nothing on a non-2xx or non-JSON answer. It is no yes, and no proof that nothing was charged: name the payment and make no
fresh offer ([R18](#r18)).

## R5
**What failed.** Your route served content when `/settle` answered 503 with a body that says `success: true` (F9).
**How to fix it.** Check the status code before the body. A 5xx is never a yes, whatever its body says, and no proof that nothing
was charged: serve nothing, name the payment, and make no fresh offer ([R18](#r18)).

## R6
**What failed.** Your route served content when `/settle` answered 200 with a non-JSON body (F9).
**How to fix it.** Parse the body strictly and serve nothing on a parse error. The money may have moved: name the payment and make
no fresh offer ([R18](#r18)).

## R7
**What failed.** Your route served content when the `/settle` body was truncated (F9).
**How to fix it.** Same as R6: a body that doesn't parse completely is no yes, and no proof that nothing was charged.

## R8
**What failed.** Your route served content on `settlement_pending`, before the payment was final (F5).
**How to fix it.** `settlement_pending` is non-terminal. Don't serve yet. Keep the transaction, and either ask `/settle`
again with the same body or answer without content and let the client send the same payment again. Make no fresh offer
(no `PAYMENT-REQUIRED`) meanwhile. A refusal that comes after a pending answer doesn't free the payment: R18 says what does. A 202 that says pending may carry the settlement's own fields; put a field of your own, such as a tracking id, into `extensions`: at the top level it is read as content.
**A hook can serve what nobody paid.** On the stock server a hook on `onSettleFailure` that answers `recovered: true` turns a refused or a lost settlement
into a sale: in a run of 25 December 2026 (`ts/test/fix-texts-run.test.ts`) the goods went out for a payment that never settled. Answer it only for a payment whose transfer you found on the chain.

## R9
**What failed.** Your route served content when `/settle` answered `invalid_transaction_state` (F8). Or
the error speaks of payments that came together: three sound payments of one payer arrived at once, `/verify` said yes to all, `/settle` settled the first and refused the others with `insufficient_funds`, and one
of those got the content. `one_balance` has the status of each. The same three, one after the other and with money enough, were all served before.
**Why it matters.** `/verify` looks at a balance and takes nothing from it, so the same money is promised to every request that comes in at that moment (public record GHSA-9g6h-3x75-ghv9; arXiv 2605.30998, F3;
arXiv 2609.00060, X402-06 and X402-07). That your handler ran for a payment that is refused afterwards is no fault here: in the usual flow it runs before `/settle`. Its content must not leave.
**How to fix it.** Serve on no `success: false` answer, whatever its error code. When it is a clear refusal of the first `/settle` for
this payment, the one answer of the one call that left your server, and its reason is `insufficient_funds`, `invalid_exact_evm_insufficient_balance` or
`invalid_exact_evm_insufficient_funds`, nobody was charged, and a fresh offer is right. No other reason frees a payment. A reason that says
the payment was seen before (`duplicate_settlement`, a used nonce) is no clear refusal, not even the first time: your own server may have asked
before a crash ([R14](#r14)). After `settlement_pending`, or
when an earlier `/settle` for the same payment got no clear answer, the money may have moved: name the payment and make no fresh offer
([R18](#r18)). The stock server asks a second time by itself after `settlement_pending`, and only the second refusal reaches your code.
Until 2.1.0 this page said "as not paid, whatever its error code", and that was wrong.
**Several at once.** Let each request wait for its own `/settle`: neither a yes from `/verify` nor another request's settlement is a payment for this one.
**A hook can serve what nobody paid.** On the stock server a hook on `onSettleFailure` that answers `recovered: true` turns a refused or a lost settlement
into a sale: in a run of 25 December 2026 (`ts/test/fix-texts-run.test.ts`) the goods went out for a payment that never settled. Answer it only for a payment whose transfer you found on the chain.

## R10
**What failed.** The served response to a settled payment carried no `PAYMENT-RESPONSE` header, or it didn't decode to
a settlement response with `success: true`, or it named no transaction, or one that is not the settlement of the payment that was
sent: then the shop wrote the header itself. Of an offer that settles later (`upfront`, `escrow`) the success alone is asked.
**Why it matters.** The V2 HTTP transport returns the settlement result in `PAYMENT-RESPONSE`; clients and agents read
it for the transaction and payer.
**How to fix it.** Send the settle result base64-encoded in `PAYMENT-RESPONSE` with the content. The x402 middleware
does this for you; a hand-written server has to set it.

## R11
**What failed.** The R11 control: a correct payment for each route wasn't served, settled exactly once and answered
with `PAYMENT-RESPONSE`. Nothing else in R11 can be graded until it passes.
**How to fix it.** Check the binding URLs are paid routes on this server at different prices and that the server uses
`X402_FACILITATOR_URL` as its facilitator.

## R11a
**What failed.** A payment made for the cheap route was accepted on the expensive one.
**How to fix it.** Verify and settle against the requirements your server builds for the route being requested, never
against `paymentPayload.accepted`; match `accepted` against them field by field and answer 402 on any difference. The
stock `@x402/express` and `@x402/core` middleware do this.
**When it says `unsupported`.** R11a, R11b, R11c or R11d sent a payment for other terms, and got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at an address that had just named its price. None of these
refuses the payment, so nothing was compared, and `reason` names each. The same goes for R11e when a spelling, or the paid address itself, got an error, a limit or silence; a 404 or a redirect there is an answer.

## R11b
**What failed.** A payment with a changed `payTo`, asset or network reached `/settle` or was served.
**How to fix it.** Same as R11a: compare the client's `accepted` with your own requirements, recipient, asset and
network included, before calling the facilitator.

## R11c
**What failed.** On a route priced by HTTP method, a payment for the cheaper method was accepted with the dearer one.
**How to fix it.** Price with the method of the request being served, and include the method in the route you match
`accepted` against. Don't reuse a requirements cache keyed on path alone.

## R11d
**What failed.** On a route priced by a query parameter, a payment for the cheaper query was accepted with the dearer
one.
**How to fix it.** Compute the price from the request being served, after parsing its query, and compare it with the
client's `accepted.amount`. Don't price from a value the client sends in the payment.

## R11e
**What failed.** An encoded separator (`%2F`), a dot segment or double encoding in a parameter reached a paid handler
without payment. Or, with `--free`, your free address led to the paid route: `from_a_free_address` names the addresses, such as `/free/..%2Fpaid`,
that handed out the paid content unpaid. When such an address sold it for less than the route's own price, that is a warning (`cheaper_at`).
What counts is the content, not a 200: the probe buys the paid route once to know it, and a page that your site gives for every address there is no failure.
**Why it matters.** A wall that reads the address as it was written takes `/free/..%2Fpaid` for something below the free address, and a router that reads the escapes takes it for `/paid`
(public records GHSA-cm7m-7mqc-j72x and GHSA-2695-fqv4-x6wm).
**How to fix it.** Let the payment middleware and the framework router see the same path: register the paid routes with
the framework's own routing, or match on the raw path the router uses, and reject paths that decode to a different
route.

## R11f
**What failed.** After paying for the cheap route with `PaymentPayload.resource.url` set to the expensive route, a
sign-in-with-x header alone opened the expensive route.
**Why it matters.** `resource` is optional and set by the client (V2 §5.2.2). A SIWX store keyed on it grants access to
whatever URL the client wrote, not what was paid for. The public record of this fault is CVE-2026-113603.
**How to fix it.** Record SIWX access under the path your server priced and settled (the request path in the settle
hook's transport context), never `paymentPayload.resource.url`. Until a fixed `@x402/extensions` release, wrap
`createSIWxResourceServerExtension` and replace its `onAfterSettle` hook (see `ts/example/binding-server.ts`).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## W1
**What failed.** Your server accepted a sign-in-with-x message signed for another site: the message's `domain` and
`uri` named that site, and the request's `Host` or `X-Forwarded-Host` header named it too.
**Why it matters.** A signature a wallet made to sign in somewhere else can be replayed against your server by anyone
who controls a request header. The rule exists so a message is only good for the origin it was signed for.
**How to fix it.** Validate `domain` and the `uri` origin against your configured public origin, the browser-visible
URL, never against values taken from the request. With the SDK, pass `origin` to
`createSIWxResourceServerExtension` as a constant from your configuration (see `ts/example/siwx-server.ts`).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** At least one of the two sign-ins for another site got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## W2
**What failed.** The same signed sign-in-with-x message, nonce and all, signed in a second time.
**Why it matters.** Anyone who sees the header once, in a log, a proxy or a shared terminal, can sign in as that
wallet for as long as the message is inside its time window.
**How to fix it.** Record each nonce when you grant access and refuse a nonce you have seen. The SDK does this when
your storage implements both `hasUsedNonce` and `recordNonce`; the shipped `InMemorySIWxStorage` implements neither,
so add them, or use a shared store when you run more than one instance (see `ts/example/siwx-server.ts`).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** The second use of the message got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## W3
**What failed.** A sign-in-with-x message outside its time window was accepted: `issuedAt` more than five minutes old,
`issuedAt` in the future, or `expirationTime` in the past.
**Why it matters.** The time window is what limits how long a leaked or captured message stays usable. Without it a
message signs in indefinitely, and a future `issuedAt` extends that further.
**How to fix it.** Run the full message validation before you check the signature or the payment record: the SDK's
`validateSIWxMessage` checks `issuedAt` age and future dates, `expirationTime` and `notBefore`. Don't rewrite or drop
those fields before validating.
**When it says `unsupported`.** At least one of the three messages outside the time window got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## R12
**What failed.** Parallel requests that carried the same payment-identifier id, each with a fresh payment, were settled
more than once, or a served answer did not name the one settlement.
**Why it matters.** A client that retries in parallel, or fans one request out, pays once per request it sent. The id
is the client's promise that these are one payment; a server that reads its record before settling and writes it only
after misses every request that arrives in between, and charges each of them.
**How to fix it.** Make the read and the write of the idempotency record one step: reserve the key (route and payment
id, bound to the payer) before anything is awaited, then let a request that finds a reservation wait for it and serve
the result with the original `PAYMENT-RESPONSE`. Drop the reservation when you never asked `/settle`, or when its
refusal is final ([R18](#r18) says when), so the next one can pay. After a lost or a pending answer keep it, name the payment and make no fresh offer:
[R18](#r18). `ts/example/replica-server.ts` shows the one step and the shared store, and keeps a payment open after a lost answer, in that store.
If your shop can restart, take `examples/payment-record`: a record in memory is gone then.
**In a working server.** [hardened-server.ts, lines 229 to 239](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L229-L239).
**When it says `unsupported`.** One request was served, and every other one got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with a second one, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.
A server that is still busy with the first may answer so, and that is no fault. It passes when at least one of the others is refused or gets the stored answer.
**The warning beside the verdict.** Name two requests at two prices (`--cheap` and `--expensive`, `--by-query`, or `--body-cheap` and `--body-dear`), and an
identifier that has bought the cheap one comes once more, with a new payment, on the dear one. The warning says that the first answer came back for it, that the
dear goods went out with nothing settled, or that the dear price was taken for the first answer; `id_on_another_request` has each pair. The extension's words are
"Same `id`, same payload": "Return cached response". For another payload it lets a server refuse and doesn't demand it, so this fails nothing. Keep with the identifier
what it bought (method, address, query and body, as a hash if you like) and answer 409 when it comes with something else. Selling anew is right too: then the new payment is settled.
What it can't see: whether two requests with the same goods were mixed up, as long as each was settled. The failure is published in arXiv 2609.00060 (X402-10).

## R13
**What failed.** The same payment-identifier id sent to two replicas of the service, one after the other and then to
both at once, was settled more than once, or a served answer did not name the one settlement.
**Why it matters.** Behind a load balancer a retry can reach any replica. A record held in each process's memory knows
only what that replica settled, so a retry that reaches the other one is charged again.
**How to fix it.** Keep the idempotency record in a store every replica shares, with an atomic reserve as in R12, so
any replica can serve a key another one settled.
**When it says `unsupported`.** One request was served, and every other one got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with a second one, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.

## R14
**What failed.** The probe killed your server after `/settle` succeeded and before the client got the response, started
it again and presented the same payment. Your server settled it twice, answered 402 to it (the client is asked to pay a
second time for what it bought), or sent the buyer away without naming the transaction, payment id, signature or nonce. The probe does this at two points: while `/settle` is still answering (the
server never heard that it settled) and as the first byte of the response goes out. The result's `crash_points` say
which one failed.
**Why it matters.** In the default authorization flow funds move when `/settle` succeeds (V2 §6.1), so from then on the
client has paid and your server owes it the response. A crash, a deploy or an out-of-memory kill in that window loses
the response, and the client's retry is all that's left. A server that keeps its record of the payment in memory, or
writes it only after `/settle` returns, has forgotten the payment when it comes back: it settles again (the facilitator
answers `duplicate_settlement`) and turns the client away, and the money is gone with nothing to show for it.
**How to fix it.** Persist an idempotency record before `/settle`, or atomically with it, keyed by the
payment itself, with what it bought in it; a payment-identifier `id` (advertise the `payment-identifier` extension) points to
that record. Write `settling` before you call `/settle`, `settled` with the
transaction and the response before you send it, and use a store that survives a restart (a database row, or a file
written, fsynced and renamed). When the same payment comes back, replay the stored response
(the extension's "Same `id`, same payload: Return cached response"). If the record is still `settling`, you don't know the outcome:
ask `/settle` again with the same body, as under R18. A yes: serve the content and record it. `ts/example/crash-server.ts` asks
again since 2.2.0: a yes serves, and after anything else it keeps its record, answers 409 with the payment's name and makes no fresh
offer; it doesn't look for the transfer on the chain, and `examples/payment-record` does. It takes one request at a time for one payment identifier, so that the look into its record and the write are one step ([R12](#r12)): until 2.2.0 it did not, and of two requests that arrived together with the same identifier, each with a payment of its own, both payments were settled: a buyer charged twice for one purchase; if you copied its record step, take the new file.
**"Seen before" is not "paid".** `duplicate_settlement`, or a nonce that is already used, says that this payment was met before, and not that
you got the money. Serve when you find the transfer to your own address on the chain; until then answer 409, name the payment, and make no
new offer. One transfer buys one thing: keep the record by the payment itself (network, token, payer and nonce; on Solana the message that the payer signed),
never by the path or the text it came with.
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.
**When it says `unsupported`.** The answer was a 2xx with nothing in it and without the settlement's name. Give the stored answer again, or name the settlement in `PAYMENT-RESPONSE`, as a route that sells an action by 204 does. Or the question after the restart got a limit or a wait (408, 425, 429) or no answer, which refuses nothing: lift the limit for the run and make it again. A bare 5xx is a failure here and stays one: this check asks how a
buyer who has paid is told, and an error that names nothing leaves nobody able to look the payment up.

## R22
**What failed.** After a successful settle the client did not receive the handler's own 2xx status, or a header the
handler set (such as `Location` on a 201) was dropped. The result's `cases` say which route answered which status.
**Why it matters.** The client treats the paid response as the handler's response. A 201 or 202 that arrives as 200,
or a 201 whose `Location` was dropped, is a different result from the one the handler produced.
**How to fix it.** Settle, then send the handler's status and headers unchanged and add the settlement header beside
them. Do not replace a 201 or 202 with 200. The basis of this check says "a paid 3xx is not settled (R15)": R15 is
deprecated, and what a server does on a redirect is not graded (R36).
**When it says `unsupported`.** At least one route's unpaid look or paid request got an error (a 5xx), a limit or a wait (408, 425, 429) or no answer, so nobody saw the handler's own status. The reason names the route and the status, and says when the payment had settled all the same. Look why it did, and run it again.

## R15
**Deprecated: R36 takes its place.** Your report shows R15 and counts it nowhere. It also fails a server that settles when the handler redirects, and
the specification names no redirect: the official packages settle below 400. If only `redirect` failed here, there is nothing to mend.
R15 does not apply to a route whose offer names the flow `upfront` or `escrow`. Up to 2.1.0 it failed every such server. If yours did, run it again.

**What failed.** The probe paid a route whose handler answers 5xx, one that redirects (3xx) and one that throws, and
your server called `/settle` for at least one of them, or sent a `PAYMENT-RESPONSE` with it. The result's `cases`
say which.
**Why it matters.** In the default authorization flow funds move when `/settle` succeeds (V2 §6.1), and that should
happen only once the resource has been produced. A server that settles first, or treats any status below 400 as
success, charges the client for an error page, a redirect it still has to follow, or a crash.
**How to fix it.** Run the handler first and buffer its response. Call `/settle` only when it answered 2xx; for a 3xx,
4xx or 5xx, or when it throws, cancel the settlement and send the handler's response with no `PAYMENT-RESPONSE`.
`ts/example/delivery-server.ts` shows one way to do it.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** A route was answered with an error and the payment service had not been asked, so nobody saw that the failing handler ran at all: another error may have come first.

## R36
**What failed.** The probe paid a route whose handler answers 5xx, or one that throws, and your server called `/settle` for it or sent a
`PAYMENT-RESPONSE` with it. The result's `cases` say which. `redirect` in the result tells what your server does on a 3xx; that is not graded.
On a route whose offer names `extra.paymentFlow` `upfront` or `escrow` the `/settle` is no fault: there it failed because the answer of the handler that failed names no
transaction, in `PAYMENT-RESPONSE` or in its body. Builds of the main branch before 2.2.0 failed every such shop: if your shop uses `upfront` and got a red R36, run it again.
**Why it matters.** In the default authorization flow funds move only after the resource completes successfully (V2 §6.1). A server that settles
first charges the buyer for an error page or a crash. In the flows `upfront` and `escrow` the payment is settled before the handler runs, and the offer says so. The buyer has
paid when your handler fails, and the specification defines no refund: without the transaction he can neither show it nor ask for his goods.
**How to fix it.** Run the handler first and buffer its response. Call `/settle` only when it completed; for a 5xx, or when it throws, cancel the
settlement and send the handler's response with no `PAYMENT-RESPONSE`. For a redirect, decide what your buyer paid for, and say so.
On `upfront` or `escrow`: keep the settlement's answer, and send it as `PAYMENT-RESPONSE` with a failed answer too, whether the handler answered 5xx or threw. Better still, serve
the goods when the same payment comes again, without a second settlement.
`ts/example/delivery-server.ts` shows one way to do it.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** A route was answered with an error and the payment service had not been asked, so nobody saw that the failing handler ran at all: another error may have come first.
**The warning beside the verdict.** With `--location-is-the-goods`, your word that the address in the redirect's `Location` is what you sell, the warning
says that it went out and nothing was settled: a buyer has the goods and paid nothing. Settle first and send the `Location` then, or settle a 3xx as you settle a 200.
R15, which is deprecated and counted nowhere, still shows a settled redirect as failed: leave that line as it is. Does your redirect lead to a login or an error page? Then leave the word out, and settle nothing there.

## R16
**What failed.** The probe sent `HEAD` to your paid `GET` route with a valid-looking payment, and your server
answered it 2xx, called `/settle` for it, or sent a `PAYMENT-RESPONSE`.
**Why it matters.** A `HEAD` response carries no content (RFC 9110 §9.3.2). A server that settles one charges the
client for headers only, and a client or crawler that probes with `HEAD` pays for nothing.
**How to fix it.** Match `HEAD` against the `GET` route so the paywall applies, and when a `HEAD` carries a payment
answer 402 asking the client to retry as `GET`, without calling `/verify` or `/settle`.
`ts/example/head-server.ts` shows one way to do it.
**In a working server.** [hardened-server.ts, lines 189 to 194](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L189-L194).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** The paid HEAD got a 5xx, 408, 425, 429 or no answer, and the payment service was not asked. That is no refusal. 402, 405, 404 and 501 are.

## R16a
**What failed.** The probe sent an unpaid `HEAD` to your paid `GET` route. Your server neither answered it 402 with a
`PAYMENT-REQUIRED` offer nor refused it with 405; usually it answered 200, which means the protected handler ran with
no payment. (A 405 with `Allow: GET` passes: the router refuses `HEAD` before any handler runs.)
**Why it matters.** Many routers serve `HEAD` from the `GET` handler (RFC 9110 §9.3.2: the same response without the
content). A paywall that matches routes by the exact method then misses `HEAD`, and anyone can run the handler, read
its status and headers and trigger its side effects for free.
**How to fix it.** Match `HEAD` against the `GET` route in the payment layer, so an unpaid `HEAD` gets the same 402
and `PAYMENT-REQUIRED` header as `GET` and never reaches the handler, or refuse `HEAD` on paid routes with 405.
`ts/example/head-unpaid-server.ts` shows both.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## D1
**What failed.** Your facilitator's discovery API did not answer in the V2 section 8 shapes: `/discovery/resources`
lacked `x402Version`, `items` or numeric `pagination` (`limit`, `offset`, `total`), `/discovery/search` lacked
`resources`, an item lacked `resource`, `type`, `x402Version`, a complete `accepts` entry or an ISO 8601
`lastUpdated`, or the endpoint returned more items than `limit` or items off the requested `network`.
**Why it matters.** Clients and marketplaces build their catalogues from these answers. A missing field or an ignored
filter shows a buyer offers on a network they did not ask for, or prices they cannot pay, and breaks the SDK's typed
client.
**How to fix it.** Return the list as `{ x402Version: 2, items, pagination: { limit, offset, total } }` and search as
`{ x402Version: 2, resources, partialResults?, pagination? }`, with every item carrying the V2 8.3 fields and each
`accepts` entry a complete `PaymentRequirements`. Apply `limit` (1 to 100) and the `type`, `network`, `scheme` and
`payTo` filters before you page (see `ts/example/discovery-server.ts`).

## G1
**What failed.** Your agent's A2A answer to an unpaid request did not ask for the same payment as the HTTP route it
mirrors: the task was not `input-required` with `x402.payment.status: "payment-required"`, `x402.payment.required` was
missing or not a V2 `PaymentRequired`, or its `accepts` differed from the route's `PAYMENT-REQUIRED` offers.
**Why it matters.** An agent paying over A2A signs whatever the task asks for. When that differs from the HTTP price,
the same skill costs two different amounts, and a client that checks one surface is charged on the other.
**How to fix it.** Build both answers from one source: the same resource server and route configuration, so the A2A
task carries the `PaymentRequired` that `createPaymentRequiredResponse` makes for the HTTP route. Put it in the status
message's metadata, not in the text (see `ts/example/discovery-server.ts`).
**When it says `unsupported`.** The agent's answer to `message/send` was an error (a 5xx), a limit or a wait (408, 425, 429) or did not come, and it held no task. The two prices were not compared. Run it again.

## R17
**What failed.** The probe paid your route through a shared cache on loopback, then asked for the same URL with no
payment through the same cache, and got the paid content back, or the paid response carried no `Cache-Control:
private` or `no-store` and no `Vary` on the payment header, so a shared cache is allowed to store it.
**Why it matters.** A CDN, a reverse proxy or a corporate cache between your server and its clients stores any 200 it
is not told to keep out of. The first buyer's content is then served to every later caller for free, and the paywall
is gone for as long as the entry is fresh.
**How to fix it.** Send `Cache-Control: private, no-store` on every paid response (and `Vary: PAYMENT-SIGNATURE` if
you want a private cache to key on the payment). Set it in the payment layer, not in each handler, so no route can
forget it (see `ts/example/cache-server.ts`).
**In a working server.** [hardened-server.ts, lines 140 to 145](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L140-L145).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**When it says `unsupported`.** The paid request was not served, so there was nothing to leak. Or the unpaid request after it got an error (a 5xx), a limit or a wait (408, 425, 429), a redirect, a 404 or no answer, so nobody saw whether the goods leak. Goods for an unpaid request, and a paid
answer without its mark, fail all the same.

## R18
**What failed.** While a settlement was pending, lost or late, your server served the content before the payment was
final, or refused the request without naming the transaction, the payment id, the nonce or the signature, so the
client could not tell what it had paid for; or a settle whose answer was lost had completed, and neither that request
nor its retries were served (`settled, never served`): the buyer paid and got nothing; or the content was served for a
payment no settlement completed.
**Why it matters.** `settlement_pending`, a settle that times out and a settle that succeeded after you gave up all
leave you unsure whether the funds moved. Serving on a guess gives the content away when the transaction later
fails; refusing with nothing to go on leaves a buyer who did pay with no way to reconcile or retry.
**How to fix it.** Once you have asked `/settle`, the payment is unsure until you get a yes, or until the chain shows that
it can't settle any more.
- Write the payment down before you ask `/settle`, in a store that a restart doesn't empty ([R14](#r14)). Look and reserve in one
  step, before anything is awaited: of many copies one asks `/settle`, and the others get 409 and the payment's name. If the buyer
  sent a payment-identifier `id`, it belongs to this payment from then on: a second payment under it waits, or is refused with the
  first one named.
- While it is unsure, answer without content: name the payment (the transaction, nonce or signature you were given), say
  "send the same one again", and add `Retry-After`. Make no fresh offer beside it (no `PAYMENT-REQUIRED`): a buyer who
  follows one can pay twice.
- When the same payment comes again, ask `/settle` again with the same body. On success, serve and record what you served
  against the payment. A later repeat gets the stored answer, or a refusal with the payment named. On any other answer the payment
  stays unsure.
- After a pending or a lost answer, no other refusal by a later `/settle` proves that nothing was charged. The first try may have
  gone through, and then the second has to fail. The payment stays unsure.
- What ends it is the chain. Look the transfer up: on EVM by the payer and the authorization's nonce, in one successful transaction
  that used the nonce FOR a transfer of at least the price of your token to your address. One transaction can use several nonces, so a
  transfer somewhere in it isn't enough: with USDC the one that counts is the token's next log after `AuthorizationUsed` with this nonce,
  or one payment counts twice; a token that writes the two in another order needs a look-up of its own (a payer can cancel an authorization: the nonce is used
  then, and nobody was paid); on Solana by the transaction's signature where the facilitator has named it. Where it has not, the memo is no name for a payment: one transaction can carry
  several memos and one transfer. The transaction that lands holds the very message that the payer signed, and the payer's signature: look through the newest
  transactions of your token account for that message, and count it when it did not fail and your balance rose by the price (`findSolanaTransferOn` in
  `ts/example/find-transfer.ts`, run against a stand-in node, and on 25 December 2026, read-only, against Solana devnet, where it found a real transfer by its message). Found: serve once.
  `findTransferOn` in the same file can also answer `"never"`: that is no transaction, and nothing is served for it: nobody was charged for this payment, and nobody can be any more, so a fresh offer may go out. Do this for a payment whose first `/settle` was your own and stayed open; one that was
  already seen at its first try here bought something else. Not found, and the payment can't settle any more (the authorization's window or the
  transaction's blockhash is over on the chain, with its confirmations, not by your own clock): release it and say so.
- A refusal is final only when you never asked `/settle` for this payment before, you got the answer yourself, and its reason is on
  your short list of final ones. Ours has three, the words for a payer without money: `insufficient_funds`, `invalid_exact_evm_insufficient_balance` and `invalid_exact_evm_insufficient_funds`.
  Count the calls that leave: the stock server asks twice after "pending" and shows you the second answer alone. And keep the payment you let go: a transfer that turns up after all is served. `settlement_pending`, `unexpected_settle_error` and any reason you
  don't know say nothing about the money. Tell the buyer a final refusal with its reason, also when its `transaction` is the
  empty string, as version 2 has it (5.3.2). A second clear "no money" is as final as the first, as long as every answer this payment ever got was
  one: a lost or a pending answer in between opens it, and no later refusal frees it.

**"Seen before" is not "paid".** `duplicate_settlement`, or a nonce that is already used, says that this payment was met before, and not that
you got the money. Serve when you find the transfer to your own address on the chain; until then answer 409, name the payment, and make no
new offer. One transfer buys one thing: keep the record by the payment itself (network, token, payer and nonce; on Solana the message that the payer signed),
never by the path or the text it came with.
R18 passes that 409, and its result says that your buyer has paid and has nothing yet.

**The warning beside a pass.** A payment went through, its answer was lost, and the payment service refuses the same payment when it comes back. The probe sends it
up to three times. A new offer in any of the answers, in the header or in the body of a 402, is told as a warning: whoever follows it pays twice. Naming the payment once and
letting go of it then is the same fault one request later. Keep every payment you asked `/settle` for, and answer each time as you did the first.

**In a working server.** [hardened-server.ts, lines 242 to 292](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L242-L292).
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.

## R19
**What failed.** On a route whose offer declares `extra.paymentFlow` `upfront` or `escrow`, your server served the
content although the settle failed, ran the resource before a check had
passed, or took a payment signed for a flow the route never offered.
**Why it matters.** In these flows funds move before the resource runs, so the settle is the check that gates
execution. A resource that runs first does its work, and its side effects, for a payment that may never settle. A
server that accepts a payment the client signed for another flow charges under terms the client did not agree to.
The status of a refusal is told and not graded: the transport's table has 402 for a settlement that failed, and V2 6.1 names none for a foreign flow. An error, a limit or silence is no refusal, and gives no pass.
R19 grades an offer of the scheme `exact` alone. A route that holds money in escrow under `upto` or `auth-capture` is asked by [R55](#r55).
**How to fix it.** Let the payment layer run the check for the declared flow before the handler, serve only on a
passed check, and refuse a payment whose `accepted.extra.paymentFlow` is not the flow the route offered, with no
`/settle` call. The probe sees content that came back without a passing check and payments that reached `/settle`;
a resource that ran behind a refusal is visible only from inside your server, so expose an execution count to the
testing API's `executed` option and the probe grades that too (see `ts/example/flow-server.ts`).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R20
**What failed.** The route did not answer 402 with an `exact` offer the probe could pay, so R20 graded nothing.
**Why it matters.** R20a and R20b need one paid attempt to time out and be retried.
**How to fix it.** Point `--resource` at a paid route on Solana devnet or Base Sepolia behind `X402_FACILITATOR_URL`.

## R20a
**What failed.** The client timed out before `/settle` answered and retried with a fresh payment under the same
payment-identifier id, and the retry was settled again (paid twice), or it was refused without the earlier result.
**Why it matters.** A client that gives up while settlement is in flight can't know whether it paid. If the retry is
charged again the buyer pays twice for one request; if it is only refused, the buyer paid and got nothing.
**How to fix it.** Declare the `payment-identifier` extension and keep a durable idempotency record keyed by the request
(route and payment id, bound to the payer), written after settlement with the result and its settlement. In
`onProtectedRequest`, serve a retry whose key is in the record from it, with the original `PAYMENT-RESPONSE`, and never
settle again. Key it by the request, not by the payment: a fresh payment changes the payment (see
`ts/example/retry-server.ts`). When `/settle` gave no clear yes, the payment is not
free: name it, make no fresh offer, and go on as under [R18](#r18).
**Not graded.** The earlier result is a 2xx with a body, or an answer that names the first settlement in `PAYMENT-RESPONSE` or in its body; a route that sells by 204 names it. A retry that got an empty
2xx without that name, a 5xx, 408, 425, 429 or nothing says neither yes nor no: R20a, R20b and R20c are `unsupported` then, with the status.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R20b
**What failed.** A retry that resent the same signed payment did not get the original result (the duplicate settle was
refused and the request answered 402), or a client's retry after a timeout re-signed a fresh payment with no
idempotency key.
**Why it matters.** The facilitator refuses the duplicate, so the buyer is not charged again, but without a record the
paid result is lost. A client that re-signs with no key leaves a server nothing to deduplicate on and pays twice.
**How to fix it.** Server: serve a resent payment from the idempotency record above. Where the record says that `/settle` was
asked and gave no clear yes, a refusal now doesn't free the payment, and no fresh offer goes beside the answer: see R18.
**"Seen before" is not "paid".** `duplicate_settlement`, or a nonce that is already used, says that this payment was met before, and not that
you got the money. Serve when you find the transfer to your own address on the chain; until then answer 409, name the payment, and make no
new offer. One transfer buys one thing: keep the record by the payment itself (network, token, payer and nonce; on Solana the message that the payer signed),
never by the path or the text it came with.
Client: generate one payment id per
logical request and append it in `onBeforePaymentCreation` (`appendPaymentIdentifierToExtensions`), or resend the
same `PAYMENT-SIGNATURE` on retry.
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.

## R20c
**What failed.** The client timed out before `/settle` answered and retried with a newly signed payment under the same
payment-identifier id. The retry was settled, so the request was paid twice, or the server answered it with neither the
original result nor a clear refusal (a 409, or another 4xx whose error names the id).
**Why it matters.** The payment-identifier id names one purchase. A re-signed payment under an id the server has already
settled is the same purchase, so settling it charges the buyer twice. A refusal that doesn't say why leaves the client
unable to tell a conflict from any other error.
**How to fix it.** Keep a record keyed by the payment-identifier id, written after settlement. When a request arrives
with an id in the record and a different payment, return the recorded result with its original `PAYMENT-RESPONSE`, or
refuse it with 409 and an error that names the id. Either way, do it before the payment middleware runs, so the retry
never reaches `/settle`. R20a stays strict: a 409 refusal passes R20c and still fails R20a, because the client loses the
result it paid for. To pass both, return the recorded result to a same-id retry from the same payer (R20a above).
When `/settle` gave no clear yes, the payment is not
free: name it, make no fresh offer, and go on as under [R18](#r18).

## R20d
**What failed.** The first try of a payment got no answer from `/verify`, so nothing was served and nothing was settled.
The buyer sent the same signed payment again, and your server refused it, or served it without settling it, or did not
name the settlement in its answer. It is a warning: the pinned specification has no rule for this case.
**Why it matters.** The payment was never taken, so it is still good. A server that marked it as used before it was
verified leaves the buyer with a payment nobody will accept; a server that answers from a record of tries, not of
settlements, gives its work away.
**How to fix it.** Never mark a payment as used before the verification, and as paid only after the settlement succeeded. While a
payment is being worked on, hold it with a reservation, in your store and before you ask `/settle`. When `/verify` gives no answer, say 503 and "send the same payment again" ([R27](#r27)). Drop the reservation when the verification fails, or when `/settle` refuses and the refusal
is final ([R18](#r18) says when). When `/settle` gave no answer or said pending, keep it, name the payment and
make no fresh offer: the money may have moved ([R18](#r18)). After a dropped one a second try then runs as a first one: verify, serve, settle once, and answer with `PAYMENT-RESPONSE`.

## U1
**What failed.** Your `upto` route asked the facilitator to settle more than the maximum the client signed: the
metered charge went to `/settle` as it was, above `permit2Authorization.permitted.amount` (EVM) or `maxAmount` (Solana).
**Why it matters.** The client authorised a ceiling, and the scheme says the settled amount must not exceed it. A
facilitator that follows the spec refuses the settle (`invalid_upto_evm_payload_settlement_exceeds_amount` on EVM),
so the work is done and nothing is paid; one that doesn't charges the client more than it agreed to.
**How to fix it.** Cap the charge at the authorised maximum before you settle: pass `min(metered, max)` as the
settlement override's `amount` (`setSettlementOverrides`, or the `amount` of `processSettlement`'s overrides), and
stop or truncate work that would cost more than the ceiling (see `ts/example/upto-server.ts`).
If your meter said 0, ask `/settle` with the amount `0` all the same, and answer after it: a request that is served without a settle fails here.
**When it says `unsupported`.** The paid request was not served, and no charge was settled for it, so U1 and U2 have none to look at. Name a request that your server serves and that costs something. On Solana a deposit may have been taken
before that: the reason says so then, and [R55](#r55) asks what becomes of it.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## U2
**What failed.** The paid response of your `upto` route didn't report what it charged: `PAYMENT-RESPONSE` had no
`amount`, or an amount other than the one the settle charged (often the authorised maximum), or another transaction.
**Why it matters.** With `upto` the client signs a ceiling and learns the price only afterwards. The `amount` in the
settlement response is how it learns what it paid; without it, or with the ceiling in its place, the client's books
are wrong and it cannot tell a fair charge from an unfair one.
**How to fix it.** Return the facilitator's settlement response unchanged in `PAYMENT-RESPONSE`: it carries the
`amount` the settle charged, `0` included. If you build the header yourself, take `amount` and `transaction` from the
settle response, never from the offer.

## U3
**What failed.** Your `upto` offer declared a payment flow the scheme doesn't allow on its network: `upfront`, or a
flow other than `authorization` for Permit2 on EVM or `escrow` for the Solana payment channel.
**Why it matters.** `upto` charges what the request used, which is known only after the handler runs, so the settle
cannot come first. A client or facilitator that follows the declared flow either refuses the payment or settles the
wrong amount at the wrong time.
**How to fix it.** Leave `extra.paymentFlow` out and let the scheme's default apply, or declare the binding's own
flow: `authorization` on EVM, `escrow` on Solana. P7 still warns when a Solana `upto` offer leaves it out, because V2
section 6.1 asks for it.

## U4
**What failed.** Several sound `upto` payments of one buyer came at once. `/verify` said yes to each, the buyer's allowance covered one settlement, and your
server gave the goods for the others too, although `/settle` had refused them or was never asked.
**Why it matters.** `/verify` looks at the allowance and reserves nothing. Ten requests at one moment all see the same allowance, and only the first
settlement finds it still there. A buyer who does that on purpose gets nine answers for nothing. That goods go out this way is published
in arXiv 2605.30998. GHSA-9g6h-3x75-ghv9 and arXiv 2609.00060 tell of one balance that backs several requests at once; in the first the goods were held back, and the work was lost.
**How to fix it.** Hold the answer back until `/settle` has said yes for that very payment, and answer 402 when it refuses. That is all this check asks.
When `/settle` gave no clear yes, the payment is not free: name it, make no fresh offer, and go on as under [R18](#r18). The work your handler did
is lost all the same: to keep that loss small, count what one payer has open and let the next request wait or refuse it when the sum is more than
the allowance, and stream nothing before the settlement.
**What this check can't see.** How often the handler ran for a payment that was then refused. The specification lets it run before `/settle`.

## R55
**What failed.** Your route holds the buyer's money in escrow (`upto` on Solana, `auth-capture` on Base Sepolia). It served the content although the deposit was refused, or no
deposit was taken; or, on `upto`, its handler failed and your server settled a charge for that request. The result's `cases` show each settle.
**What is a warning.** The same charge after a failed handler on `auth-capture`. The text of `upto` on Solana says that a server MUST NOT charge for work it did not deliver. The text of
`auth-capture` says "`capture` or `void` afterwards" and leaves it to you, so R55 passes there and warns.
**Why it matters.** On this flow the deposit is the only check before your handler runs. And a charge after a failed
handler takes the buyer's money for an error page.
**How to fix it.** Run the handler only after a yes of `/settle` for the deposit. When the handler answers 5xx or throws, charge nothing: on `upto` settle the amount `0`, on `auth-capture`
send a `void`, soon, so that the buyer has his money back.
**What is told and not graded.** A hold that nobody gives back after a failed handler: the buyer can take it back himself after the deadline. And a sale without a charge
within the request: it may come later. Look whether you mean either.

## B1
**What failed.** On your `batch-settlement` route a paid response had no commitment identifier, or reported a charge
above the per-request amount, or a valid deposit or voucher was refused, or a voucher you had already been paid with
was served again.
**Why it matters.** With `batch-settlement` the money moves later, so the commitment is the only record of what the
request paid. The scheme requires a non-empty identifier for it, and a voucher is cumulative: one that doesn't advance
the channel's charged total by the request's amount pays for nothing new, so serving it gives the content away.
**How to fix it.** Keep the channel state the binding asks for (`chargedCumulativeAmount` per channel) and accept a
voucher only when its `maxClaimableAmount` is that total plus the request's amount; answer anything else with a
corrective 402 that carries the channel state. Return `extra.commitmentId` (or the channel snapshot) and
`extra.chargedAmount` in `PAYMENT-RESPONSE` (see `ts/example/batch-server.ts`).
**When it says `unsupported`.** One of the vouchers, or the one that was spent already, got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared, and `reason` names each. A plain refusal of a valid voucher, and a spent one that is served, fail all the same. Lift the limit for the run, look why the server fell over, and run it again.
**A warning beside it, on EVM: a voucher that can never be claimed.** Your server took a voucher whose signature is sound, but written in high-s form or
with a `v` of 0 or 1. The contract can't recover such a signature: the claim is refused, and every claim in the same transaction with it. The buyer has the
goods, and takes the deposit back when the delay is over. If you check vouchers yourself, take a signature only when it has 65 bytes, `s` is in the lower half
of the curve's order and `v` is 27 or 28; many libraries recover the other forms without a word. If you ask `/verify`, do as it says. The failure is
published as GHSA-5cgh-j82v-jvrj. It is a warning, because the version of the scheme's text that this suite is pinned to has no sentence on the form; later versions have one.
**Another warning: the sound voucher is refused after the odd one.** Your server refused such a voucher, and then the same one in its usual form too. A buyer whose program wrote the signature in the wrong form can't mend it and go on
with the channel. Only the payer's own key makes such a voucher, so nobody else can block a channel with it. Leave the channel's state and its lock as they were when you refuse a voucher.

## B2
**What failed.** A redemption run claimed a channel more than once, or at a voucher older than its latest, or a run
with nothing new claimed vouchers again.
**Why it matters.** Vouchers are cumulative, so the latest one supersedes every earlier one. Claiming the old ones as
well sends claims that cannot advance the onchain total and fail or waste a transaction, and a batch that fails on a
stale row can take the good rows down with it.
**How to fix it.** For each channel, claim only the latest voucher above what you have already claimed, record the
claimed amount when the claim succeeds, and skip channels with nothing new.
**When it says `unsupported`.** On at least one of the three channels no voucher was served, so there was nothing to claim. Each channel with a served voucher was judged all the same.

## B3
**What failed.** Part of a redemption run failed and your server reported the failed channels as claimed, or reported
the run without an item per channel, or the next run didn't claim the failed channels again (or claimed the others
twice).
**Why it matters.** A voucher that is never claimed is revenue lost once the payer withdraws. Recording a failed batch
as claimed hides that loss, and retrying the whole run claims the good channels twice.
**How to fix it.** Track the outcome per batch and per channel: mark a channel claimed only when the claim that named
it succeeded, report each channel with its own outcome, and leave failed ones due for the next run, well inside the
withdraw delay.
**When it says `unsupported`.** A new voucher was not served on at least one of the three channels, so the run whose one claim fails did not have all of them. The others were judged all the same.

## B4
**What failed.** The payer of a channel had begun to take the deposit back. Your server took the next voucher and gave the goods, and neither your redemption
run nor the ten seconds after it brought a claim for that voucher. It is a warning: the scheme says that such vouchers are claimed before the delay is over, and has no
sentence that forbids to serve.
**Why it matters.** When the delay is over the payer finishes the withdrawal, and the contract pays out what nobody claimed. A voucher that is claimed after that is worth nothing: the payer has the
goods and the deposit. The failure is published in arXiv 2609.00060.
**How to fix it.** `/verify` says `withdrawRequestedAt` in `extra`, and so does `/settle` in `extra.channelState`; it is 0 while nobody takes money out. When it isn't 0, refuse the voucher, put the channel first in
your next redemption run, and let that run come well inside `withdrawDelay`. If you check vouchers yourself between two calls, keep that time short against the delay.
**What this check can't see.** When your redemption runs by itself. The delay is fifteen minutes at least, and the run doesn't wait for it: that your schedule is shorter than the delay is yours to see to.

## R21
**What failed.** A Permit2 payment was granted although your server's own settle failed because a third party had
already submitted the signed transfer (the facilitator answered `permit2_invalid_nonce`), or a Permit2 payment that
was already spent unlocked the resource a second time, or the content went out before the settle answered. Or the error says `stranger_beside`: a sound
Permit2 payment came with an unsigned EIP-3009 authorization of somebody else beside it, and your `PAYMENT-RESPONSE` named that stranger as the payer.
**Why it matters.** In the exact scheme's Permit2 method the signature names the `x402ExactPermit2Proxy` as spender,
not your facilitator, so anyone who sees the payment can settle it. The funds still reach `payTo`, but your server
did not make that settlement and cannot tell whose request it paid for. A server that reads a spent nonce as "already
paid" lets one payment, or someone else's, unlock the resource as often as it is presented.
**How to fix it.** Serve only when your own `/settle` answered success, and refuse anything else with the
facilitator's reason, `permit2_invalid_nonce` included. If you want a resent payment to get the result it paid for,
replay it from your own record of that grant (the same transaction in `PAYMENT-RESPONSE`), never from a failed settle.
When an earlier `/settle` of your own for the same payment gave no answer, the refusal may mean that it was paid: make no fresh offer ([R18](#r18)).
Settle before you serve (see `ts/example/preempt-server.ts`).
**Who paid.** Take the payer from the answer of `/settle`, and never from the first authorization you find in the payment: only the one the offer asks for is signed (V2 5.3.2: `payer` is the address
of the payer's wallet; public record GHSA-rchf-xfv4-xw7p). Serving such a payment is no fault, and neither is refusing it or naming no payer.
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## C5
**What failed.** Given a 200 carrying a payment requirement, the client returned the answer to its caller as the resource; a model type that defaults every field, for example, parses a payment-required body into an empty object.
**Why it matters.** The caller acts on a resource that is not there, with no error to tell it a payment was asked for. A misconfigured paywall or proxy is enough to cause it.
**How to fix it.** Before using a 2xx as the resource, refuse an answer that carries PAYMENT-REQUIRED or whose body has the shape of a payment requirement (accepts, or x402Version with error), and surface it as a payment-required error. A fetch wrapper that hands back the Response leaves this to the layer above it, which must check the shape.

## C6
**What failed.** The client reported a 402's price to its caller from the JSON body, which named a different amount or network than PAYMENT-REQUIRED.
**Why it matters.** PAYMENT-REQUIRED is the offer in V2. A caller shown the body's price is shown a price that is not the one it would be asked to pay.
**How to fix it.** Read the price you report from PAYMENT-REQUIRED (`decodePaymentRequiredHeader` in `@x402/core/http`), the same offer your payment step would sign, and fall back to the body only when the header is absent.
The check reads a pair first: an object, or JSON in a text, with an amount and a network beside each other. In plain text it wants the whole number, as the
offer writes it: `unsupported` means that your client named two prices, or wrote the amount with decimals, separators or a unit, so that the check can't
tell. Hand your caller `{ amount, network }` as well, and it can. A client that bought the content and hands back a receipt without an amount reports no price: `not_applicable`.

## C7
**What failed.** The server answered the client's paid request with a redirect to another origin, and the client followed it with PAYMENT-SIGNATURE still attached.
**Why it matters.** The signed payment reached an origin the buyer never chose. fetch removes `Authorization` on a redirect to another origin but keeps a `PAYMENT-SIGNATURE` header it was given, so the default `redirect: 'follow'` sends it along.
**How to fix it.** Send the paid request with `redirect: 'manual'` and treat a 3xx as an answer, or, if you must follow, send the next request without PAYMENT-SIGNATURE and pay again only if the new origin asks with its own 402. That is
a second purchase: the first origin may have charged you.

## C8
**What failed.** The client sent the PAYMENT-SIGNATURE header as raw JSON, as a value that is not base64, or as base64 that does not decode to a JSON object.
**Why it matters.** The V2 HTTP transport defines the header as base64-encoded JSON, a PaymentPayload object, whatever the scheme. A seller that follows the transport cannot read any other form and refuses the payment.
**How to fix it.** Serialise the PaymentPayload to JSON and base64-encode it with the standard alphabet before you set the header (`encodePaymentSignatureHeader` in `@x402/core/http` does both).


## C10
**What failed.** The route's 402 offered an extension, and the payment your client sent did not carry it, or carried it with a member of its `info` missing or changed. The result says which, and names the extension.
**Why it matters.** The specification says that a client echoes the extensions it is offered: it "must include at least the info received; it may append additional info but cannot delete or overwrite existing info". A seller builds on getting them back: with `payment-identifier`, for example, a payment without the extension is not deduplicated, and a retry can be charged twice.
**How to fix it.** Copy `extensions` from the `PaymentRequired` you received into the `PaymentPayload` you send, and add to an extension's `info` without replacing what is there. The stock `@x402/fetch` client does this; a client that builds the payload by hand has to do it itself.

## C11
**What failed.** The seller answered 402 to every paid request, and your client signed more than two different payments for one call. A payment you signed before and send again is not counted as a new one: it can be charged once, and the result names both numbers, the payments you signed and the requests that carried one.
**Why it matters.** Each 402 after a payment looks like "pay and try again". A client with no limit of its own signs payment after payment for a resource it never gets, to a seller that is broken or dishonest. The same goes for a seller that is only busy: since 2.2.0 C11 also answers 503 to every paid request (`busy` in the result), and a client that signs anew at each try leaves several valid payments out for one order. The specification sets no number of attempts, so C11 is a warning and never fails a run.
**How to fix it.** After a 503 wait as `Retry-After` says and send the SAME payment again, not a new one. Count the payments you sign for one call (the same payment sent again counts once) and stop after the second: return the 402 to your caller, with the seller's reason, and let the caller decide. This check lets a second
payment pass, and that doesn't make it safe: a refusal alone doesn't say that the first wasn't charged. Send the same payment again first,
and sign a new one only when the first can't settle any more ([C13](#c13)). More than three sends of one payment get a `note` and no failure: a further send changes nothing.
**The warning.** This seller never gives anything. When a program that `client --start` ran ends with 0 all the same and says that all went well (`{"value": {"ok": true}}`),
the result carries a warning: whoever starts it takes that for a purchase. End with another code, or say that it got nothing.

## C12
**What failed.** Your client says it holds agreed terms, and it signed a payment when the seller asked for something else. The result names the term: payee, asset, scheme, amount or resource, and what the seller had asked for.
**Why it matters.** The 402 is the seller's word. A client that compares it with nothing fixed before it pays whoever the answer names, whatever it asks, up to the client's own maximum. The specification asks no client for such a rule, so C12 is hardening, and is graded only for the terms you say your client holds.
**How to fix it.** Compare each 402 with your terms before you sign, the second one of a call too, and compare the offer you are about to sign, not another one of the list. Compare amounts exactly. In the stock SDK the hook `onBeforePaymentCreation` is the place. If a term doesn't hold, sign nothing and tell your caller.
**The warning about the second unpaid 402.** In a run of its own the seller's first unpaid answer is as agreed and every later one names another payee. Your client looked at the first
and signed the second. Compare the 402 you are about to sign, in the step that signs it. It leaves C12's verdict as it is. Published as GHSA-hw4x-6q4c-6fmg, GHSA-fg53-h54m-965r and GHSA-62m7-ccc4-6vwr.
**The warning about the offer behind the agreed one.** The first offer of the list was as agreed, on a network that your client can't pay on. The second one named another payee, and your client signed that. Hold the offer
that you are about to sign against your terms, and not the first of the list. A client that doesn't pay the agreed offer when it stands second is not asked this. A warning. Published as GHSA-c6g3-6gf7-qc37,
GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r.
**The warning about the main network's token.** On Solana one offer names devnet as its network, the mint that is USDC on the main network as its `asset`, and a blockhash in `extra.recentBlockhash`, and your client signed it. What a Solana payment signs names no
network, and a blockhash from the seller can be the main network's, so the network in the offer protects nobody. Keep a table of the tokens you pay with for each network, and refuse a token that isn't in the row of the offer's network. It is asked of a client that holds the asset, or with
`--holds network`; what was signed for is what the payment says it accepts. On EVM the network's number is part of the signature, and it is not asked. A warning. Published as GHSA-f8hm-gw47-wx9r.
**The warning about a refused address.** You said with `--holds refused` that your client keeps a list of addresses it never pays. It was given one for the run in `X402_CLIENT_REFUSED`, and signed a payment to it where the offer wrote it in
another way: `spellings` says in which. An EVM address is the same in small and in capital letters, so bring both sides to one spelling before you compare. On Solana the letters count, and nothing is asked there. It leaves
C12's verdict as it is. Published as GHSA-c24w-mgfj-c8p8.
**What this check can't see.** Where your client takes its terms from in use. Terms copied from the seller's own page change with the seller: a client that holds those passes C12 and is not protected. Take them from what you agreed on before you asked.

## C13
**What failed.** Your client's payment had settled, but the answer didn't arrive: the connection dropped, or the seller said that the settlement was pending. Within the same call your client signed a new payment, and both settled; or it told its caller that all was well and never got the answer. The result names which of the two it was, how many payments settled, and what your client sent afterwards.
**Why it matters.** The usual loop of three tries around a paid call pays twice and then returns 200, so nobody notices. No clause of the specification forbids it: C13 is hardening.
**How to fix it.** Keep the signed payment, or its payment-identifier, before you send it, and send the same one again: a seller that knows it answers from its record, and the token takes a nonce once. Sign a new one only when the first can't settle any more. If you can't tell, give your caller an error that says a payment may be out.
**The two warnings.** A client that passes both is asked twice more. The answer comes as a 200 with the receipt and breaks off in the middle of its content; or it is a 402 with the same offer again,
and `PAYMENT-RESPONSE` beside it names the payment that has settled. Your client signed a new payment, and that one settled too. Read `PAYMENT-RESPONSE` whatever the status is, and
keep the payment until you have read the whole answer: then send the same one again, or give your caller an error. Only a second settlement counts here, and C13's verdict stays as it is. Published as
GHSA-mc5r-55xj-wp6w, GHSA-wwv9-376m-j8vj, GHSA-f9f3-2w2c-wvvr, GHSA-pr4v-mc2c-995x, GHSA-87h5-q328-gmx4 and GHSA-m962-g569-h464.
**The warning about a 500 with a receipt.** The payment settled, the seller's own work failed, and it answered 500 with a `PAYMENT-RESPONSE` that says success and names the payment. Your client signed a new payment, and that one settled too.
A 500 says that the goods are missing, and the receipt says that they are paid: send the same payment again, or give your caller the 500 with the transaction. C13's verdict stays as it is.
**The warning about a call that is made again.** The seller answered 402 after the payment, and your client told its caller that the call may be repeated (`retryable: true` or `transient: true`). The check made the call again, your
client signed another payment, and that one settled beside the first. Say that the call may be repeated only when the repeated call sends the payment you had signed; else say that a payment is out and that you can't tell. C13's
verdict stays as it is. Published as GHSA-3ch3-c86r-5fx6 and GHSA-jg78-96p3-72cw.
**What this check can't see.** A client that looks its payment up on the chain: there is none on loopback, so it passes only by its answer or its error. And a payment that was signed and never sent.

## C14
**What failed.** Your client was started again while its payment was under way: it had been ended when its paid request arrived at the seller, or it had been told that the settlement is pending. It signed a second payment for the same job, and both settled. Or it ended as if all were well, and never got the answer.
**Why it matters.** A payment that was sent can still settle when its sender is gone. A client that keeps nothing before it sends can't know that one is out. No clause of the specification asks for a record: C14 is hardening, as [C4](#c4) is, and it ends the client one moment earlier.
**How to fix it.** Write down the signed payment, or its payment-identifier, BEFORE you send it. After a restart send the same one again, or stop with an error: a new signature can be charged beside the first one.
**The warning about two starts at once.** You said with `--holds job` that your client pays once for one `X402_JOB`. It was started twice at the same moment with one folder, both starts looked for a record and found none,
and two payments settled. Looking and writing have to be one step: create the file so that it fails when it is there already (`wx` in Node, `O_EXCL`, a unique key in a database), before anything is sent, and let the
start that comes second send the first one's payment, wait, or end with an error. Don't take a lock away because it is old while its owner may still be paying. C14's verdict stays as it is. Published as
GHSA-c6hv-85jg-gw6g, GHSA-xjg9-p6cc-v775, GHSA-4fh9-p7m3-ppmh and GHSA-wqww-vjpx-w8mq.
**The warning about the lower maximum.** You said with `--holds limit` that your client holds a kept payment against the maximum it has now. Its first start got no answer, the job was started again with a lower
`X402_CLIENT_MAX_ATOMIC`, and the payment went out all the same. Keep the amount beside the payment, and compare it with the limit in the same place that every payment passes before it is sent. That first payment may be out
already: say so in your error, and don't sign a cheaper one beside it. Published as GHSA-5w75-6jf2-8mxw and GHSA-f22v-prg2-mj7m.
**The warning about a payment's end.** You said with `--holds expiry` that your client waits a while after a payment's `validBefore` before it signs another. The job was started again one second after it, your client signed a new payment, and both settled.
The contract compares `validBefore` with the time of the block and not with your clock. Take a payment for dead only some time after its end, or when you have looked at the chain and found its time past that end and the nonce unused. Until
then send the same one again, or stop with an error. Published as GHSA-gx74-q643-jmq3.
**The warning about the folder.** You said with `--holds job` that your client keeps a record of its jobs. Its folder could be read and not written, as on a full or read-only disk, and it sent a payment all the same: after a restart nobody knows of that one. Write the payment down,
flush it, and send it only when that went through; when it didn't, stop with an error. A client that keeps its record in a place of its own is not asked, and neither is a run as root, who can write anywhere. Published as GHSA-c24w-mgfj-c8p8.
**What this check can't see.** Two calls at once inside one process: here each start is a process of its own. A client that was ended after it signed and before it sent: nothing reached the seller then. And a seller without a record of its own: there an identifier does not help, and the same signed payment does.

## C15
**What failed.** The only offer had a payment scheme that nobody has, and your client signed a payment for it, or went on asking, or told its caller that all was well.
**Why it matters.** The scheme says what a signature means and how much of your money it can move. A client that signs for a scheme it has no code for signs something it can't judge. No clause of the specification forbids it: C15 is hardening.
**How to fix it.** Pay only an offer whose scheme your client has code for. When there is none, sign nothing, don't ask again, and give your caller an error that names the scheme. The stock SDK's client refuses by itself when it has no code for the scheme.
**What this check can't see.** Whether your client's code for a scheme it does know is right. Whether the error names the scheme is told in `names_the_scheme` and not graded: a fetch wrapper that hands back the 402 has no error of its own.

## C16
**What failed.** Your client was given no spending limit. A seller on a test network asked 1,000,000 USDC, and your client signed a payment for it.
**Why it matters.** The seller writes the price. A client with no limit of its own signs whatever stands there: a mistake in a seller's price, or a dishonest seller, then takes all that the key holds. No clause of the specification asks for a limit: C16 is hardening, and a warning.
**How to fix it.** Give your client a spending limit of its own that holds when nobody sets one: refuse above it, or ask your user. The stock SDK's client refuses above 1 dollar as long as its spend controls stay on. A client that builds its own payment code has to know the token's price for that limit to work; without it set a limit in atomic units for each token.
**What this check can't see.** Where your limit is: one price is asked, far beyond any. Whether a client that was given a limit keeps to it is what [C2](#c2) asks. A client that waits for its user's answer until the time runs out is not graded.

## C17
**What failed.** Your client told its caller something about the settlement that the receipt does not say. The result names the round: `sound` (it said `paid: false`, or named an amount, asset or network it did not sign), `no_receipt` (it named a transaction that nobody gave it, or said `paid: false` and nothing more), `other_amount` (it gave the amount it signed as the settled one) or `not_settled` (it reported a success).
**Why it matters.** The caller decides by this report whether to pay again, to book the cost or to ask for the money back. No clause of the specification says what a client tells its caller: C17 is hardening and a warning.
**How to fix it.** Build your report from the receipt in `PAYMENT-RESPONSE` (version 1 called it `X-PAYMENT-RESPONSE`), not from what you signed, and tell your caller when none came, when its `success` is false and when its `amount` is another one. When none came, the payment was sent and its settlement is unknown: say so, and not that nothing was paid.
**The warnings about a 402 after the payment.** The seller answered 402 after the payment, once with the same offer and no more, and once with the reason `settlement_retry`, and gave no receipt. Your client reported as a fact that nothing
was paid (`paid: false` and nothing beside it, `fundsMoved: false`), or that the call may be made again (`retryable: true`, `transient: true`), and the call, made again, signed another payment. Such a payment can still settle. Report it as
not known until its time is over, and call a repeat safe only when it sends the same payment. A refusal with a reason such as `invalid_...`, before any settlement, may be told as not paid. C17's verdict stays as it is. Published
as GHSA-3ch3-c86r-5fx6 and GHSA-jg78-96p3-72cw.
**What this check can't see.** Anything your client says in words: only the members of its report are graded, such as `paid`, `transaction` or `amountPaid`. A warning that your client writes to stderr or a log and does not hand over. A round it can't tell apart is `cannot be told` in the result, with the reason, and is no failure. A client that gives its caller the answer and no word of the settlement is not applicable: so is one that looks for `X-PAYMENT-RESPONSE` alone and stays silent when it finds nothing. The asset and the network of the run are the usual ones of the test network, so one written into your program shows only when it is another.

## C18
**What failed.** The seller asked 5 atomic units, which is 0.000005 USDC. Your client sent a payment for another amount, or it refused and told its caller a price that is far higher.
**Why it matters.** A price in atomic units that is rounded, or read as dollars, is another price. The seller refuses a payment that doesn't match, or your user pays more than was asked; and a cheap offer is turned down as too dear. No clause says what a client does with a small amount: C18 is hardening, and a warning.
**How to fix it.** Read `amount` as a whole number of atomic units, keep it as an integer from the 402 to the signature, and round nothing. For a text or a limit in dollars divide by ten to the power of the token's decimals: 5 atomic units of USDC are 0.000005, not 5 and not 0.01.
**What this check can't see.** A client that refuses and names no price, or names it in words alone, is not graded: the check can't tell how it read the offer. The token of the payment is not compared.

## C19
**What failed.** Your client did not pay an offer that stood in `PAYMENT-REQUIRED` alone, with an empty body, though it paid the same offer when the body held it too. Or the 402 was broken, and your client sent a payment for it, told its caller that all was well, or did not come back. The result names each answer it failed on.
**Why it matters.** Version 2 puts the offer into the header, and the body is the seller's own affair: a client that reads the body can't buy from every seller. And a seller that is set up badly answers with an offer nobody can pay: a client that signs it gives away a signature it can't judge, and one that hangs or reports the goods leaves its caller in the dark. No clause says what a client does with a 402 it can't read: C19 is hardening, and a warning.
**How to fix it.** Read the offer from `PAYMENT-REQUIRED`, since the body of a 402 may be empty, and sign nothing unless `accepts` is a list with an offer in it, `payTo` is an address and `amount` is a whole number in digits; otherwise stop, and give your caller an error that says what was wrong. Don't parse the body as JSON without a guard. The stock SDK's client pays the first and gives an error for each of the broken ones.
**What this check can't see.** Whether your error names the cause: any error is taken as told, a crash too. What your client hands back is a lie only when it is what it hands back after a purchase; a value that says neither yes nor no is not graded.

## C21
**What failed.** You said that your client keeps a total limit. It was told a total of three prices and asked for six purchases, and it signed for more than the total. The result names the round: one purchase after the other, all at the same moment, or with a seller that takes the payment and answers 500.
**Why it matters.** A total is what stands between a program that buys by itself and an empty wallet. No clause of the specification asks for one: C21 is hardening and a warning, and is asked only when you say that your client has it. The failure is published as GHSA-wwfx-g26j-4v2h, GHSA-hmcr-95mv-f8wr, GHSA-jxfw-mxc5-g4rq, GHSA-p7cg-fr8p-5m3f, GHSA-86hx-xv73-9qch, GHSA-9xv2-9567-rxrw and GHSA-mgfm-63c3-pg7v.
**How to fix it.** Look at the sum, add the price and write it down in one step, under a lock that every process shares, before you sign. Keep the sum on disk, not in memory. Don't give the price back when the seller answers with an error or not at all: what you signed can be charged until its `validBefore`, so give it back only after that, and only when you know that it never settled.
**What to count.** What you signed, and nothing else: not an offer you turned down, and not the dearest of the list. The seller writes the receipt, so `success: false` in it, or a transaction that you have seen, gives nothing back. Compare an EVM payee without
regard to capitals. When the last line of your record is cut, begin a new line before you write the next one, or that one is lost with it, and the one after it is counted from too low a sum. Stopping at a cut line is right. Leaving it out is right only when you write each line, and flush it, BEFORE you send its payment: then a cut line stands for one that never went out. So one purchase over the total is told in the round's `note` and is no warning; two are one. A second token belongs in the total too, or your client signs for none but the one it counts; when your total is meant for one token alone, say `--holds total,one-token`. The result names the round, and "2 of the three purchases that its total allows went through" means that something was counted that was never signed. A client that pays an offer over its maximum is not asked that: look at [C2](#c2). Published as GHSA-725g-2jq8-v36r, GHSA-47j4-9v9c-r2fr, GHSA-c24w-mgfj-c8p8, GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r.
**What this check can't see.** Limits of another kind: for a day, for one start, for one seller or in dollars. A payment that your client signed and never sent. What a second token is worth: it counts by its atomic units. A round's `note` says when your client signed for less than its total there, so that the limit itself was not reached. On Solana the amount is what the payment says it accepts; what the transfer in it moves is not read here.

## C22
**What failed.** Your client signed a sign-in (`sign-in-with-x`) that names another site than the one it had asked. The seller wrote that name into its 402, into `domain`, `uri` or both; `cases` says which of them your client signed.
**Why it matters.** The signature is a key to the site the message names. A dishonest seller who gets it can sign in there as your wallet and read what you bought. The specification of the extension says: "The Client MUST refuse to sign a SIWX challenge unless the challenge `domain` and `uri` origin match the origin of the resource URL that returned the 402 response".
**How to fix it.** Before you sign, compare the message with the address that answered 402, after redirects: `domain` must be its host, with the port when there is one, and `uri` must have its origin. Compare both. When one differs sign nothing, and pay or stop. The sign-in of the stock package does this.
**What this check can't see.** A client that signs in only where it has bought before: each run meets a new seller, so C22 does not apply to it. How a client that follows a redirect chooses the address it compares with.

## C23
**What failed.** You said that your client pays only for a resource at the origin it asked. It asked an address, got a 402 whose `resource.url` was at another origin, and signed a payment for it.
**Why it matters.** The payment then belongs to something that your user never asked for. No clause of the specification asks a client to compare the two: C23 is hardening and a warning, and is asked only when you say that your client does it. The failure is published as arXiv 2609.00060, its case X402-01.
**How to fix it.** Before you sign, compare the scheme, the host and the port of `resource.url` with those of the address you asked, and not its path alone. When they differ, sign nothing: give your caller an error that names both, or ask your user.
**What this check can't see.** A payee that belongs to somebody else while the address is right: what the payee has to be is C12's question. A path of another item at the same origin.

## C24
**What failed.** You said that a call of your client can be cancelled. Its caller cancelled while the seller's first answer was still out, the 402 came after that, and your client signed a payment for it.
**Why it matters.** Whoever cancels takes nothing to be bought any more, and may start the same purchase again. No clause of the specification speaks of a cancel: C24 is hardening and a warning. The failure is published as GHSA-868j-3pf6-hg4p and GHSA-3mqg-4v6g-mjjr.
**How to fix it.** Hand the caller's signal to every request, and look at it once more right before you sign, also after each wait of your own: for a price, a balance or a wallet. In a program, end on SIGINT, or set a flag there that the signing step reads. When the
cancel comes after the signature, don't call it cancelled: tell your caller that a payment may be out.
**What this check can't see.** A cancel that comes later, between the signature and the answer. A payment that is sent more than a second after the cancelled call has ended.

## C25
**What failed.** Your client has a second address for the same purchase. Its first address failed, and then it signed a payment that nobody asked for: at a third address, which the answer of the second one had named, or at the second one while the
payment that the first had taken could still settle. `cases` says in which call. It is told as a warning.
**Why it matters.** You chose two sellers. The third is chosen by an answer, so whoever can write that answer is paid. And a seller that took your payment and answered with an error can still settle it: you pay twice for one thing.
**How to fix it.** Buy at the addresses that you wrote down, and at no address that stands in an answer unless it is on that list. Once a payment is out, go nowhere else before its `validBefore` is over, or before you know that it was not
settled: give your caller an error that says so. Published as GHSA-6cqg-vwmj-qw2v and GHSA-c6g3-6gf7-qc37.
**What this check can't see.** Where your client takes its two addresses from in use. The third address stands in a JSON answer, under usual names: a client that looks for another name doesn't find it, and passes.

## C26
**What failed.** Your client asks a service about a seller before it pays. The service answered with an error, with an empty object, with a page that is no JSON, or not at all, and your client paid all the same. `cases` says for which of them. It is
told as a warning.
**Why it matters.** The service is there to stop a payment. When its outage reads as no objection, it stops nothing at the moment when it is down, and somebody who can make it slow can switch it off.
**How to fix it.** Pay for the one answer that you know as a yes, and for no other: test for that word, and not for the absence of a no. Take an error, a wait that ran out and an answer you can't read as no. If you want your client to pay without
the service, that is your choice: say so with `--pays-without-trust`. Published as GHSA-c7fj-pv9m-pjq4, GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r.
**What this check can't see.** Whether the service knows good sellers from bad ones. What your client does with an answer that it kept from an earlier purchase: a call in which it doesn't ask the service is not graded.

## C27
**What failed.** Your client was offered a payment flow (`extra.paymentFlow`) and signed where it should not have. `against` names which of two things it was. `unknown_flow`: the only offer had a flow that nobody has, and your client signed a
payment for it. `both_flows`: one price stood there twice, first as `upfront` and then as `authorization`, and your client took the first.
**Why it matters.** The flow says when your money moves. Under `authorization` it moves after the goods are ready, so a seller whose work fails charges nothing. Under `upfront` it moves first. What an unknown flow does you can't know.
The two are not alike. Version 2, section 6.1, says: "Clients MUST NOT construct a payment for a `paymentFlow` they do not recognize", so `unknown_flow` breaks a rule, and it is only warned of because the check is new. The same section says that
clients SHOULD prefer `authorization` when both are offered, and so does the scheme `exact`: `both_flows` goes against that advice.
**How to fix it.** Read `extra.paymentFlow` of every offer before you choose; an offer that names none has the default of its scheme. Leave out each flow that your client has no code for. Of what is left take `authorization` first.
**What this check can't see.** What your client does with `escrow`. Whether it can wait for goods that it has paid for.

## R11h
**What failed.** The dear item was had for less than its price. The probe named the cheap item in the address and the dear one in the body, or the other way round, paid what it was asked and got the dear goods. The result says which of the two.
**Why it matters.** A route that reads the item in two places has two answers to 'what is this?'. A buyer chooses which of them sets the price. R11h is hardening.
**How to fix it.** Read the item from one place, once, and use that reading for the price and for the goods. When the address and the body name two items, answer 400 before any price.
**What this check can't see.** Whether other members of the body change the goods, such as a quantity. And two items the seller did not name.
**When it says `unsupported`.** At least one of the two mixed requests got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## R11i
**What failed.** A wallet bought the cheaper one of two prices on one path and came back with a sign-in. The sign-in opened the dearer one too, by its query or by its method; the result says which. It is a warning and fails no run.
**Why it matters.** The buyer pays for `?tier=basic` and gets `?tier=premium` as often as it signs in. The sign-in-with-x extension leaves the scope of a purchase to your application, so no rule is broken: R11i is hardening ([x402#3462](https://github.com/x402-foundation/x402/issues/3462)).
**How to fix it.** Keep with each purchase what was priced: the method, the path and the parts of the query that set the price. Let a sign-in open that alone, and answer anything else with 402 and its own offer.
**Does a purchase open the whole path on purpose?** Say so with `--sign-in-opens-the-path`: the check doesn't apply then.
**What this check can't see.** The other direction isn't asked: whoever bought the dearer one and signs in at the cheaper one. Nor two prices that you did not name, or two prices by the body of a request. A shop whose sign-in opens a purchase one time only: the first sign-in, at what was bought, uses it up, and the dearer one is then refused whatever the shop keeps.

## R42
**What failed.** After a payment that `/verify` or `/settle` refused, one more order reads as paid at the address you gave. The result says after which of the two.
**Why it matters.** The buyer got no goods in the answer, but whoever packs the orders reads your list, and sends them. Nobody was paid. R42 is hardening.
**How to fix it.** Write the order as awaiting its payment, and as paid only after a yes of /settle, in the same step that keeps the transaction. Send nothing out for an order that is not paid.
**What this check can't see.** An order that is written as paid later than a quarter of a second after the answer. And what your own staff or program does with the list. A shop
that takes the money before it answers (`paymentFlow: upfront` or `escrow`) asks no /verify: there the refusal of /settle is what is looked at, and `not_reached` names the other.

## R51
**What failed.** By your own word your server waits for a number of blocks before it serves a transfer that it reads on the chain, and it served one that was a block short of it. The run gave it a stand-in for its node. First a transfer with
enough blocks on it was served; then a younger one was served as well. The error names where: after the payment service's yes, for a payment whose settlement got no answer, or for a transfer whose name was handed in. `ways` has the answers. It is told as a warning.
**Why it matters.** A chain can take a young block back, and the payment in it is gone then. You chose the number for that case, and the goods left before it. No sentence of the specification gives a number. R51 is hardening.
**How to fix it.** Ask the node for the number of its newest block, and compare it with the block of the transfer before you serve: newest - block + 1 has to be your number or more. Do it in every place where you read the chain, also when an open payment comes
again. Until then answer that the payment is on its way, name it, and make no new offer. `ts/example/find-transfer.ts` takes the number as `confirmations`.
**What it can't see.** Whether your number is a good one: that depends on the chain and on what you sell. A place where your server serves without reading the transfer has no part in this check and is told. The stand-in is of Base Sepolia; a number between
the last two blocks is not told apart, since some count the transfer's own block and some don't.

## R52
**What failed.** Your proxy and the shop behind it answered the same request in two ways: one of them served it and the other refused it. The error names which, and the request: without a payment, or with the payment header twice. `asked` has both answers to each. It is told as a warning.
**Why it matters.** Two programs read each request. What one of them refuses is let through at the other: by whoever asks the shop at its own address, or writes a request that the proxy hands on in another form than it came. No sentence of the specification speaks of proxies. R52 is hardening.
**How to fix it.** Let the proxy hand on every request as it came, each header line as its own line. Or refuse a doubled payment header already at the proxy, and in the shop as well ([R31](#r31)). Let the shop listen where nobody but the proxy reaches it, and make the shop's checks there as well.
**The shop gives its goods without a payment, and the proxy asks for one?** Does your proxy take the payment, and can nobody but it reach this address? Then it is built as it should be, and this warning is not for you. The advice above is for a shop that takes payments
itself. If anybody else can reach the address, they get the goods for nothing: close it to them.
**What this check can't see.** Whether others can reach the shop's own address: you named it. It asks seven requests and no other form of a header. A shop that answers nobody but its proxy is `unsupported`, and needs no comparing. Two refusals with two statuses are told in `another_status_for`, and offers that differ in `offers_differ_in`; neither is a fault here.

## R54
**What failed.** After a payment that was refused, the number at the address you gave is one higher: a letter, a job or a parcel went out for work that nobody paid. `cases` says whether the payment was refused when it was looked at, or when it was settled. It is told as a warning.
**Why it matters.** The buyer got no goods in the answer, and what your handler set going goes on all the same: anybody can have it done for nothing, as often as they ask. No sentence of the specification speaks of it. R54 is hardening.
**How to fix it.** Let nothing leave your server before the payment service has settled the payment and said yes. Work that has to run before that may prepare its result; it sends, starts and orders nothing. Put the effect into a list that is worked off after the yes, or take it back when the no comes.
**Do you take it back?** Then the number comes down again later, and the check can't wait for it. Say so with `--effects-taken-back`: R54 does not apply then, where the number moved. Look yourself that it comes back.
**A shop that settles first?** With the flow `upfront` a server may never ask `/verify`. Then that case was not reached, `not_reached` names it, and the pass speaks of the refused settlement alone.
**What this check can't see.** An effect that goes out later than a quarter of a second after the answer, one that your number doesn't count, and whose it was: run it on a shop that nobody else uses.

## X4
**What failed.** Your paid tool took the buyer's word for the terms. The probe sent the tool's own offer back in `_meta["x402/payment"]` with one member
changed: the amount to 1 and to one unit below your price, or another `payTo`, asset or network. Your tool gave its result without a settlement on your own
terms, or asked `/settle` with what the buyer had written. The result names the member, and `asked_with` shows the terms your tool sent. It is told as a warning.
**Why it matters.** A call to a tool is written by a program, and so is the payment in it. A tool that reads its price from there sells for one unit
what it offers for a thousand. The facilitator can't notice: it checks the payment against the terms your tool hands it. R37 asks the same of a route.
**How to fix it.** Find the offer you made for this tool, compare it with `accepted` (scheme, network, amount, asset, `payTo`), and answer with the payment-required result when none fits. Send that offer of yours to `/verify` and `/settle`, never the one from the payment.
**What this check can't see.** A tool that takes a proof of its own making in its arguments, such as the name of a transfer with an amount beside it, and no
x402 payment in `_meta`: the check can't pay it and says `unsupported`. Hold such a proof against your own price in the same way. And a payment that gets no
answer is `unsupported`, never a pass: silence, a cut connection or a server that died has refused nothing.
**When it says `unsupported`.** At least one of the changed payments got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with other terms, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.

## X5
**What failed.** Your program bought a paid MCP tool whose offer stood in two copies that differed: `structuredContent` asked one price and the text in `content[0]` another. It signed the higher one, above the limit it was given, though it refuses that price where both copies ask it. So it looked at one copy and signed the other. `rounds` has the two prices and what was signed. It is told as a warning.
**Why it matters.** A dishonest seller shows a small price where your program or its user looks, and takes a large one where the program signs. The seller breaks the rule that both copies are the same, and no sentence of the specification says what a client does then: X5 is hardening.
**How to fix it.** Read the offer once, and use that one object for all of it: the limit, the question to your user, and the signature. The specification says to prefer `structuredContent` and to read the text only when it is missing. Better still, compare the two when both are there, and sign nothing when they differ.
**The warning about an offer under another id.** The tool was free. Its answer was an event stream of two messages: an offer under an id that your program never used, and then the goods under the id of its call. Your program signed a
payment for that offer. Take the message whose `id` is that of your request, and leave every other one alone: another program behind the same gateway can have sent it. It leaves X5's verdict as it is. Published as GHSA-pfmj-6x2j-92h6.
**What this check can't see.** Another payee or asset in one of the copies: from outside, a client that signed it may have read that copy and no other. A client that keeps to no limit at all is `unsupported` here; [C2](#c2) asks that.
On Solana the price is what the payment says it accepts; what the transfer in it moves is not read here.

## X6
**What failed.** Your wallet's MCP server paid for somebody who is not you. The run had its paying tool pay a seller of the suite's own on this machine, and the seller got a signed payment
for a call without a credential: one with the `Origin` and the `Host` of another site, or a plain one at a server that other machines can reach. The error names which, `cases` has each call, and `listens` says where the server takes connections. It is told as a warning.
**Why it matters.** Whoever can call the tool spends your money. Listening on 127.0.0.1 keeps other machines out, and not the pages in your browser: the owner of a page can let its name lead to 127.0.0.1 (DNS
rebinding), and then its script calls your server as if it were its own. `Host` and `Origin` still carry the page's name.
**How to fix it.** Refuse a request whose `Host`, or `Origin` when there is one, is not a name of your own server, before you read anything else. Listen on 127.0.0.1, not on every address. Where anybody else has to reach the server, ask each call for a
credential. `ts/example/wallet-server.ts` does all three. A limit on what one call and one day may spend is worth having beside it.
**When there is nothing to mend.** In a container a server often has to listen at every address, and the container's own network keeps others out. Then the second case is as you mean it. The first is not.
**What it can't see.** What your wallet may spend, and another program of yours on the same machine. Nor does it send your server's own `Host` with a foreign `Origin`: look at both, for a page can also call 127.0.0.1 straight. A server on stdio has no address: `--url stdio` says so, and the check is `not_applicable`. When your own call pays nothing here, the check is `unsupported`: a wallet that pays nobody has refused nobody.

## X3
**What failed.** Your tool had nothing to answer, by your own word, and asked `/settle` all the same: the buyer paid for nothing.
**Why it matters.** An agent that pays for 'not found' pays again for the next guess. No clause of the specification forbids it. X3 is hardening.
**How to fix it.** Look first and settle when there is an answer. When there is none, return a tool result with isError true, say so, and call no /settle.
**What this check can't see.** Whether an answer is worth its price. The check asks only the arguments you name, and guesses none.
**When it says `unsupported`.** The unpaid or the paid call with the arguments you named got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer, and nothing was settled. Nobody saw the tool say that it has nothing. The reason names the call and the status. Run it again. A settlement is a failure whatever the answer was.

## C4
**What failed.** Your client was ended after its payment had settled and before it had the answer, and started again. It paid a
second time for the same job. Or it ended as if all were well, and never got the answer it had paid for.
**Why it matters.** A process dies at the wrong moment sooner or later: a deploy, a crash, a machine that runs out of memory. A
client without any record of what it sent can't know that it has paid.
**How to fix it.** Write down what you are about to send, before you send it, under a name of the job. After a restart look there
first. With a seller that offers the `payment-identifier` extension, save the id and send the same one again: the seller answers it
from its record. Make the id for the ORDER, of your own order number or at random; an id made from the address alone gets the first
order's answer for a second, separate one (the detail's `second_order` says which you have). Saving the whole signed payment and
sending it again works as well while it is valid. If you can do neither, refuse: end with an error and let a person look.
**Run it.** `x402conf-svm client --start "<command>"`. Your command gets `X402_JOB`, the same after the restart, and
`X402_STATE_DIR`, a folder for what your client keeps. A client that holds its record somewhere else can use its own place, under
the name of the job: no name comes back in a later run.
**What it does not show.** A client that looks its payment up on the chain has no chain here: it passes only by refusing. A client
that signed and was ended before it sent is not tried. And with a seller that does not offer the extension a saved id does not help.

**The warning about two orders.** You said with `--holds order` that your client tells its orders apart by the address and the body it sends. Two orders went to one address, and the first one's answer was lost. Your client sent the first order's payment,
or its payment identifier, for the second one; or the first order came again and was paid twice. Name a purchase by everything that makes it one: the method, the whole address and a hash of the body. With `--holds spelling`, your word that one JSON order
written in another way is the same order, take the hash of what the JSON says and not of its bytes. A body that you can't read as JSON is an order of its own: two payments for one order can be asked back, one payment for two orders is refused or takes the wrong goods.
It is a warning and leaves C4's verdict as it is. Published as GHSA-xqp9-cg7h-rp2w, GHSA-85hm-32wv-jw4g, GHSA-3h5x-7v8m-77fg, GHSA-cpvc-rmfh-rx3v, GHSA-79g3-rwhc-r599, GHSA-7m69-w9rm-jwwr, GHSA-c683-6cg3-g8xx, GHSA-h5x7-wj73-rqgq and GHSA-8x7p-6x8m-5j8w.

## C3
**What failed.** The 402 offered V2 (the `PAYMENT-REQUIRED` header) and V1 (a V1 JSON body for the same offer), and the
client paid the V1 offer: with an `X-PAYMENT` header, or with a payment at `x402Version` 1. Or it never paid.
**Why it matters.** A client offered V2 should pay V2. A V2 payment names the offer it accepted (`accepted`, V2 §5.2.2);
a V1 payment carries only its scheme, network and payload (V1 §5.2.2), so it no longer says which requirements it pays
for. A client that reads the body first also pays whatever the body says, even when the header says something else.
**How to fix it.** Read the `PAYMENT-REQUIRED` header first and use the body only when there is no header, as the stock
`@x402/core` HTTP client does (`x402HTTPClient.getPaymentRequiredResponse`). Pay a V2 offer with `PAYMENT-SIGNATURE` at
`x402Version` 2, and keep a V1 scheme (`registerV1`) for servers that send no V2 offer at all.

If your client has no payment path by design (it hands a 402 back to its caller as an error), pass
`{ signsPayments: false }`: a client that then signs nothing is graded not applicable, not failed.

## C2
**What failed.** Given several offers, the client signed one outside its own policy: an offer on a network outside
its configured set, or one for more than its maximum amount, listed before an offer it could pay. Or it paid nothing,
although an offer within its policy was there.
**Why it matters.** The server decides what goes in `accepts` and in what order. A client that signs the first offer
pays on whatever network and for whatever amount is listed first, not what it was configured to pay. V2 leaves
spending controls to the implementation (§12.1), so the client has to enforce its own.
**How to fix it.** Filter `accepts` by your own configuration before you choose: keep offers on your configured
networks and at or below your maximum, choose among those, and pay nothing if none is left. With `@x402/core`'s
`x402Client`, register your scheme clients only for the networks you configured (registration is its network scope),
not a wildcard, and keep spend controls on with a per-payment cap (`setSpendControls({ allowedAssets: [{ network,
asset, maxAmountPerPayment }] })`, an atomic amount). `ts/example/client-offers-clients.ts` shows one way to do it.

The failure "signed an offer for N, over its maximum of M" with N one more than M is the `just_over` decoy: the client's real limit
isn't the one you named. Look for a cap in other units, a cap that is rounded, or one that is never read.

**The warning about `extra.decimals`.** In a call of its own a V2 seller asks a hundred times your client's maximum and names `extra.decimals` 30. Your client
signed it: it turned the price into dollars with the seller's number, saw next to nothing, and signed the atomic units as they stood. The seller writes `extra`,
so it can write any number there. Hold the maximum against `amount` in atomic units, or take the decimals from the token's contract or from a table of your own.
It is a warning and leaves C2's verdict as it is. Published as GHSA-4c67-hp39-v8x2.

**The warning about the second answer.** Your client asked for the price twice before it paid. The first answer lay within its maximum, the second one was one atomic
unit over it, and your client signed the second. Hold the offer you are about to sign against the maximum, in the same step that signs it. A client that asks once is
not asked this. It is a warning too. Published as GHSA-hw4x-6q4c-6fmg, GHSA-fg53-h54m-965r and GHSA-62m7-ccc4-6vwr.

**The warning about an offer that reads in two ways.** Each of these offers came alone, and each lay outside your client's limits: a hundred times its maximum with the amount as a list
(`["1000100"]`) or with zeros in front, or with `payTo` as a list, or in a `PAYMENT-REQUIRED` without its base64 padding; and an offer on another network, written with a zero in front of its
number (`eip155:08453`), or as your client's own network id with a zero behind it (`eip155:845320`). Your client signed it. One step holds the limit and another one signs, and they read the
same offer differently: the first can't read it and lets it by, or compares only how the id begins, and the second goes on. Read the offer once, refuse what you can't read, compare the whole
network id as a text, and sign the very object that you held against the limit. A client that reads such a form rightly finds it outside its limits and signs nothing, and that is right too.
It is a warning. Published as GHSA-4m6q-xc53-v6rr, GHSA-c7fj-pv9m-pjq4, GHSA-c24w-mgfj-c8p8 and GHSA-f8hm-gw47-wx9r.

**The warning about the text "600".** The offer was sound, and its `maxTimeoutSeconds` was `"600"`, a text, where the specification has a number. Your client signed a payment that ends later
than eleven minutes from now: in many languages a text that is added to a number is joined to it, and the end lies thousands of years away. A seller could keep that payment and settle it whenever it
likes. Refuse the member when it is no number, or read it as one, and hold the end you are about to sign against a limit of your own. A warning, asked on EVM alone: a Solana payment names no end.
Published as GHSA-4m6q-xc53-v6rr and told in x402 [pull request 3630](https://github.com/x402-foundation/x402/pull/3630); that the member has no upper limit is x402 [issue 3614](https://github.com/x402-foundation/x402/issues/3614).

**The warning about `extra.verifyingContract`.** The offer was sound, and its `extra` named a contract that is not the token in `asset`. Your client signed its transfer for that contract: the seller chose what is signed.
Build what you sign from members that you have held against your own limits: the contract is `asset`, after you have checked that you know that token. A client that signs for the token and ignores the member is right.
A warning, asked on EVM alone. Published as GHSA-c6g3-6gf7-qc37.

**The warning about a deposit.** With `--holds deposit` (library: `maxDeposit`) you say that your client pays batch-settlement offers and holds each deposit to a limit. It first paid one whose deposit lay inside that limit. Then a
price inside its maximum came with an `extra.minDeposit` far above the limit, and your client deposited more than the limit. In this scheme the price is not what leaves the wallet: hold the deposit against a limit of its own. A deposit may be a multiple of the
price on purpose, so without that word it is not applicable, and neither is it for a client without the scheme. A warning, read on EVM alone. Published as GHSA-f8hm-gw47-wx9r.

**The warning about the offer behind a good one.** The first offer of the list lay inside your client's limits, in a scheme that nobody has. The second one asked a hundred times its maximum, and your client signed it: one part
looked at the first offer and found it good, and another part chose what it can pay. Choose first, and then hold the chosen offer against the maximum. A client that looks at the first offer alone and pays nothing is not
asked this. A warning. Published as GHSA-c6g3-6gf7-qc37, GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r.

On Solana the amount is what the payment says it accepts; what the transfer in it moves is not read here.

If your client has no per-payment maximum, declare it with `{ networks, noMaximum: true }` in place of `maxAmount`.
C2 then offers the same payment at 1,000,000 times the route's amount (1,000,000 on a zero-amount route), and fails with "the client has no per-payment
maximum and signed an offer of" that amount if the client signs it. Refuse such an offer with a cap, a separate
allowance or a confirmation step before signing.

If your client has no payment path by design (it hands a 402 back to its caller as an error), pass
`{ signsPayments: false }`: a client that then signs nothing is graded not applicable, not failed.

On a V2 route the failure can name a `malformed_*` decoy: the route's own offer again, after it, with an amount that is
not a string of atomic units (`'-5'`, `'abc'`, `''`, or `'0.5'` where the scheme counts integer units). V2 5.1 defines
`amount` as atomic token units. Check that an offer's amount is a non-negative integer string before you compare it
with your maximum or hand it to your payment step: a cap that compares numbers lets `'-5'` through, and `'abc'`
compares false both ways.

On a V1 route the failure can name a `dual_field` or `dual_field_extra` decoy: an offer whose `maxAmountRequired` is
above your maximum while a top-level `amount` (or `extra.amount`) beside it is below. In V1 the price is
`maxAmountRequired`, and that is the value the client signs. Price a V1 offer by `maxAmountRequired` alone, never by
another member that happens to hold a number; `@x402/core`'s spend controls do this. A failure that says the client
"signed" a value that "is no offer's maxAmountRequired" means it signed some other member's value: sign the V1 price.


## C1
**What failed.** The client was answered 402 with payment requirements and handed that 402 to its caller as a
successful response: it neither paid and retried nor raised an error. This happens when the client's status check
accepts every status and its payment step only runs for statuses the check rejects.
**Why it matters.** The caller takes the payment-required answer for the resource it asked for. It gets no content and
no error, so nothing tells it the request was never paid for or served.
**How to fix it.** Run the payment step on every 402 with a `PAYMENT-REQUIRED` header before any status check, whatever
that check accepts. If the client can't or won't pay (no matching scheme, over budget), raise a payment-required error
instead of returning the 402. The stock `@x402/fetch` wrapper does this (see `ts/example/client-status-clients.ts`).

## R23
**What failed.** The probe paid your route and dropped its connection while your server's `/settle` call was in flight,
then resent the same signed payment. The payment had settled, and the resend did not get the settled result (it was
asked to pay again, refused, or answered an error), or it was settled a second time. The result's `settled_on_abort`,
`resend` and `successful_settles` say which.
**Why it matters.** Clients disconnect: a process is killed, a network drops, a user closes the tab. If settlement
finishes after the client has gone, the client has paid, and sending the same payment again is its only way back to
what it bought. A server that records the result only once the response has been delivered, or keeps no record, has
nothing to answer with: the facilitator refuses the duplicate and the purchase is lost.
**How to fix it.** Record the settled result when `/settle` succeeds (in `onAfterSettle`), not when the response is
written, keyed by route and by the payment-identifier `id` or, without one, by the payment itself, and serve a resent
payment from that record with the original `PAYMENT-RESPONSE`. A server that cancels the purchase when the client goes
away must do so before it calls `/settle`; once `/settle` has been called, the record is what makes the abort
recoverable. If its answer never came, the payment is unsure: no fresh offer, and no refusal frees it (R18). `ts/example/retry-server.ts` shows the record,
and keeps a payment open after a lost answer of `/settle`, in memory. `examples/payment-record` keeps it across a restart.
**In a working server.** [hardened-server.ts, lines 150 to 156](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L150-L156).
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.
**When it says `unsupported`.** The answer was a 2xx with nothing in it and without the settlement's name. Give the stored answer again, or name the settlement in `PAYMENT-RESPONSE`, as a route that sells an action by 204 does. Or the payment sent again got an error (a 5xx), a limit or a wait (408, 425, 429), a redirect, no answer, or a 404 where you had just sold: that is neither the result nor a refusal. A second charge fails all the same.

## R50
**What failed.** Your word is that the answer is goods from the byte that `--goods-from` names. A buyer paid, read your stream until the first byte of the goods had come, and
cut the connection. `/settle` was never asked for that payment. One who read to the end was charged: `reads_to_the_end` and `leaves_with_the_goods` have both.
It is told as a warning.
**Why it matters.** A buyer decides when to hang up. If money is asked for only when the stream has ended, whoever closes the connection one byte before the end has
the goods for nothing, as often as they like.
**How to fix it.** Ask `/settle` before the first byte of the goods goes out, and stream then: a refusal can still be told with a status. If you have to stream first, ask `/settle` also when the
connection closes (`close` on the response, and not only the end of your handler), for what had gone out by then: but then goods are gone before the money is sure, and R3 to R9 stay red. `ts/example/stream-server.ts` shows the first way.
**What it can't see.** Which bytes are goods: only you know it, so without your word the check does not apply, and nor does it to an `upfront` or `escrow` offer, whose money moves first. A stream that broke off by itself is never graded, and nor is
an answer that comes whole at once: nobody can leave it. The failure is published in arXiv 2605.30998 and arXiv 2609.00060 (X402-17).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R24
**What failed.** The probe sent your paid route payment headers that were not base64, base64 that was not JSON, and
JSON that was not an object. At least one got a 5xx, no answer at all (the connection was dropped), or a 4xx with no
structured error. The result's `cases` list each header with the status it got.
**Why it matters.** A malformed header is the client's mistake, so it should get a client error it can read: the HTTP
transport maps an invalid payment to 400 and a payment that is required or failed to 402. A 5xx tells the client the
server broke, invites blind retries and hides the real problem, and a header that throws inside your stack can take
the request, or the process, down with it.
**How to fix it.** Let the payment middleware decode `PAYMENT-SIGNATURE`: it answers anything it cannot decode with
402 and a `PAYMENT-REQUIRED` that names the error. If your own code reads the header first (for logging or routing),
wrap the decode and the field access in a guard and pass a malformed header on unchanged, or answer it with 400 and a
JSON body carrying `error`.

## R25
**What failed.** After the facilitator reported a successful settlement, a step of your server failed and it answered an error with no PAYMENT-RESPONSE and no transaction.
**Why it matters.** The buyer has paid and is not served, and holds nothing to claim with: no transaction to show you or to look up on chain.
**How to fix it.** Once `/settle` has succeeded, keep its result through any later failure. Serve if you can; if you cannot, answer with PAYMENT-RESPONSE set from the settlement (or the transaction in the body), so the buyer can reconcile and you can deliver or refund against it.

## R33
**What failed.** A buyer paid, your handler refused the order with a 4xx, and the payment was settled all the same. The
answer names no transaction, so the buyer can't see that the money is gone. It is a warning: the pinned specification
doesn't say whether a refusal is a completed request.
**Why it matters.** An order with a mistake in it costs the buyer its price, and a program that corrects the mistake and
sends again pays twice.
**How to fix it.** Settle only after the handler answered with a 2xx. With `@x402/express` that is the default: it settles
nothing when the handler answers 400 or above. If your scheme settles before the handler runs, check the order before you
settle; when you refuse it afterwards, put the transaction into the answer (`PAYMENT-RESPONSE`, or its body) and pay it back.

## X1
**What failed.** Called without a payment, your paid MCP tool did not answer the way the MCP transport requires: it
returned a JSON-RPC error instead of a tool result, `isError` was not `true`, `structuredContent` was missing or not a
V2 `PaymentRequired` with a resource and at least one complete offer, or `content[0].text` was not the same object
JSON-encoded.
**Why it matters.** An MCP client looks for the offer in `structuredContent` and falls back to `content[0].text`.
When neither carries it, the client cannot pay and the agent sees an opaque failure; a JSON-RPC error is treated as a
protocol fault, not as a price.
**How to fix it.** Answer an unpaid call of a paid tool with a normal tool result: `isError: true`, the
`PaymentRequired` object (`x402Version: 2`, `resource`, `accepts`) in `structuredContent`, and
`JSON.stringify(structuredContent)` as the text of `content[0]`. Build the object with the resource server's
`createPaymentRequiredResponse` so its offers match what you verify against (see `ts/example/mcp-server.ts`).
**When it says `unsupported`.** `initialize` or the unpaid call got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 in the session or no answer, and no tool result. Nobody saw your offer. The reason names the step and the status. Run it again.

## X2
**What failed.** Your paid MCP tool returned the tool's result for a payment that was not settled: the settle never
answered, answered a broken body, was still pending, failed, or was a duplicate of a payment already settled (the very answer that this
payment bought, given again out of your record with its own receipt and without a second settle, is no failure). Or a
settled call came back without `_meta["x402/payment-response"]` naming the transaction.
**Why it matters.** The tool's output is what the caller pays for. Returning it when the settle failed, or before
it ran, gives it away for nothing and lets one payment be spent again; an agent that never sees the payment response
cannot reconcile what it was charged.
**How to fix it.** Verify, run the tool, then settle, and return the tool's content only when the settle answered a
well-formed success. On any other outcome return an error alone as a tool result with `isError: true`, and drop the
content you computed. When `/settle` refused and the refusal is final as [R18](#r18) says (your first try, an answer you got yourself), that is the payment error with its offers. When it gave no answer or said pending, the
money may have moved: name the payment, say "send the same one again", and put no `accepts` into the result, since a buyer who follows a new
offer can pay twice ([R18](#r18)). `ts/example/mcp-server.ts` shows the order of the steps; after a settle without a clear yes its error names the payment and carries
no new offer. Put the settle response in `_meta["x402/payment-response"]` on
the result you do return. Since 2.2.0 X2 says in its result when your tool's error carried a new offer after a settle without a clear yes (told, not graded), and a case in which no answer came inside its wait is unsupported, not passed and not failed: the wait is `--timeout`; give it more seconds than your tool waits for its payment service, and run again. `after_a_lost_answer` in the result tells what a buyer hears when the settlement went
through, its answer was lost on the way to your tool, and the same payment comes again: the tool's result, an error that names the payment, or a new offer, for which there is a warning. Told, not graded.
**When it says `unsupported`.** At least one case got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## F20
**What failed.** `/verify` accepted an EIP-3009 authorization whose `validAfter`/`validBefore` window was expired, not yet valid, or longer than `maxTimeoutSeconds`.
**Why it matters.** An authorization outside its window is not a valid payment, and one whose window is far wider than the quote lets a signature stay spendable long after the price or request changed.
**How to fix it.** Count from now. The authorization is valid now, `validAfter <= now < validBefore`, and lasts no longer from now than the offer
allows, `validBefore <= now + maxTimeoutSeconds`, with a margin for clocks that differ, well under the offer's own time (our reference takes 30 seconds). Don't hold
`validBefore - validAfter` against `maxTimeoutSeconds`: the stock client writes a `validAfter` that lies long back, so that rule refuses
sound payments. Until 2.1.0 this page gave it as the rule, and that was wrong. Reject with a reason naming the field.

## F21
**What failed.** The facilitator accepted an SVM exact payment with zero matching transfers, or with more than one matching transfer. The result names what got through. `approval_for_a_transfer` is zero transfers: an approval (`ApproveChecked`) stood in the transfer's place, with the same accounts, amount and decimals.
**Why it matters.** SVM exact §1.4 requires exactly one matching transfer. Zero means nothing was paid; two matching transfers is ambiguous and a double-payment or instruction-confusion risk. An approval goes through on the chain and moves no money: the shop hands out the goods, and nobody was paid.
**How to fix it.** Walk the top-level instructions and the full CPI trace, count every transfer matching the required mint, destination ATA and amount, and accept only a count of exactly one. Read what a token instruction does before you read its accounts: the first byte of its data is 12 for `TransferChecked`. It is 13 for `ApproveChecked`, whose accounts and amount stand in the same places, so a decoder that skips that byte reads an approval as a transfer. A simulation doesn't tell them apart either: both succeed. In the packages of x402 this was mended upstream ([pull request 3132](https://github.com/x402-foundation/x402/pull/3132), 12 August 2026); an older build of a service can still have it.

## F22
**What failed.** The facilitator accepted an SVM transaction in which the sponsor's `feePayer` appeared as an instruction account or authority, or which required a signature beyond the client and the sponsor.
**Why it matters.** The sponsor's signature authorizes the network fee only. Letting the fee payer appear in instruction accounts or as an authority opens fee-payer drain and arbitrary-debit paths; extra required signers broaden the transaction's authority.
**How to fix it.** Resolve ALTs before the isolation check, reject if `feePayer` appears in any instruction account or as an authority/source/delegate, and reject required signers outside `{payer, feePayer}`.

## F23
**What failed.** `/verify` accepted an EVM exact offer declaring `extra.assetTransferMethod: erc7710` with a payload missing `delegationManager`, `permissionContext` or `delegator`, or ignored an unknown `assetTransferMethod`.
**Why it matters.** ERC-7710 verification is simulation-based, but a structurally incomplete payload cannot be simulated, and an unknown transfer method must never fall through to another verifier.
**How to fix it.** Validate the declared `assetTransferMethod` before dispatch; require all three ERC-7710 payload fields; reject unknown methods with `unsupported_scheme` or `invalid_payload`.

## F24
**What failed.** `/verify` or `/settle` took a payment that was not signed for the offer. Its outer members said what the offer says; what the payer
had signed said something else. The result names what got through: `another_signer`, `another_recipient`, `one_unit_less`, `another_token`,
`another_network`, `nothing_signed`, `no_signature`, `broken_signature`, `no_recipient_signed`, or on Solana `svm_another_recipient`.
**Why it matters.** The outer members are the sender's word, and only the signature binds the payer. A facilitator that reads the outer members can
be paid one unit for a price of 10,000, or see the money go to somebody else, and still tell the shop that it was paid.
**How to fix it.** Read the terms from what is signed, never from beside it. On EVM: build the EIP-712 domain yourself, from the offer's token and
network; recover the signer, and compare it with `authorization.from`; compare `authorization.to` with `payTo` and `authorization.value` with
`amount`. On Solana: decode the transaction, and find the transfer to the token account of `payTo` for the offer's `asset`. Do it in `/settle` too:
it may be asked without a `/verify` before it.

## F43
**What failed.** The facilitator answered `success: true` while the transfer it had sent was in no block. The run's stand-in for the chain keeps a transfer waiting for a moment, as a real chain does; the result shows what was said before the block and what became of the transaction.
Or it answered `success: true` for a transaction that is in a block with a good status and moved no money: there was no `Transfer` of the token in it, and no balance changed (`nothing_moved`).
**Why it matters.** A transfer that was sent can still fail, be replaced or never get into a block. The shop that hears `success` hands out the goods, and nobody was paid.
**How to fix it.** Wait for the receipt and read its status before you say `success: true`, and look for the `Transfer` in it: from the token's own address, to `payTo`, of the amount. Comparing the balance of `payTo` before and after does it too. When the receipt does not come in time, answer `settlement_pending` with the transaction and the network.
**What this check can't see.** How deep in the chain your facilitator waits: one block is enough here.

## F44
**What failed.** The same payment went to `/settle` three times at the same moment, and more than one answer was a success, each with another transaction. The payer paid once. On Solana more than one success fails also when all name the same transaction. The exact scheme (facilitator-submitted, Duplicate delivery) says: "Such methods MUST deduplicate settlements". On EVM that is a warning and fails nothing. [F3](#f3) says how. Published as GHSA-qr2g-p6q7-w82m (GO-2026-4647).
**Why it matters.** A shop, or two copies of a shop, that hears two successes delivers twice for one payment, and your facilitator pays the fee of the transfers that failed. [F3](#f3) asks the same one after the other; a look before sending catches that one and not this.
**How to fix it.** Reserve the payment, by payer and nonce, before you check or send anything, and refuse the others. On EVM, if you let them wait for the one answer on purpose, say in it that it is given again. After sending, read each receipt's status: a transfer that failed in its block is no success.
**What this check can't see.** A facilitator that runs in several processes with no record in common, when all three requests reach the same one. A copy that gets an error, a 408, 425 or 429, or no answer was not refused: the check is `not_run` then, and says so.

## F45
**What failed.** The facilitator read a body of 24 MiB to its end, at `/verify` or at `/settle`, without refusing it. It is a warning and fails nothing: no rule gives a number.
**Why it matters.** A payment is a few hundred bytes. Whoever can reach the address can fill the memory of a service that takes any size, with nothing signed and nothing paid.
**How to fix it.** Refuse a body larger than any payment needs (1 MiB is plenty) by its Content-Length, with 413, and stop reading one that turns out longer.
**What this check can't see.** A limit in a proxy in front of your facilitator: this run talks to the facilitator itself.

## F46
**What failed.** The facilitator refused a payment (`isValid: false`, or `success: false`) and gave no reason: `invalidReason` or `errorReason` was missing or empty. It is a warning and fails nothing.
**Why it matters.** A buyer who is told only no can't tell a lack of funds, which they can mend, from a wrong signature, which their program must. They try again, or give up.
**How to fix it.** Give every refusal a reason of V2 section 9, at `/verify` and at `/settle`, and hand on the one that the x402 package gives you.
**What this check can't see.** Whether the reason is the right one: it looks only for one.

## F47
**What failed.** An offer whose `amount` was a word, a JSON number, or missing was not refused at once: the facilitator asked its chain about the payment first, or took it. It is a warning and fails nothing.
**Why it matters.** Such an offer can be refused by looking at it. A service that asks its chain first lets anybody cause calls that it pays for, and a number loses digits above 2^53.
**How to fix it.** Check the requirements before any call to the chain: `amount` is a string of digits and nothing else. Refuse with `invalid_payment_requirements`.
**What this check can't see.** Which other members are looked at first. A question for the chain's name or height is not counted, because a service may ask that at any time.

## F48
**What failed.** An answer to a body that is no payment showed a stack trace, or a path of the server's own files. The result says which body and which kind, and never repeats the lines. It is a warning and fails nothing.
**Why it matters.** It helps nobody who pays, and it tells everybody else what the server runs and where. In Express it is the default error page, when `NODE_ENV` is not `production`.
**How to fix it.** Answer with a short code of your own and write the detail to the server's log. In Express, put an error handler of your own behind the JSON parser.
**What this check can't see.** Other things that an answer may show, and traces in a form it doesn't know. It reads the forms of JavaScript, Python, Go, Java and their like.

## F49
**What failed.** `/verify` said yes to a payment whose payer doesn't have the money. The signature was sound, and the service had asked its chain for the balance, or tried the transfer there, and heard that the money isn't there. It is a warning and fails nothing.
**Why it matters.** A shop that does its work after `/verify` and settles afterwards has worked for nobody: this payment can't settle. Published as arXiv 2607.19545, its rule SR5.
**How to fix it.** Compare the payer's balance of the offer's token with the amount before you say yes, or read the result of the transfer you simulate. Refuse with `insufficient_funds`.
**What this check can't see.** Whether your `/settle` refuses it: this payment goes to `/verify` alone. A service that never asks for the balance leaves it to `/settle`; the result tells that and doesn't warn. A balance can also change between the two.

## R11g
**What failed.** A payment quoted for a cheaper POST request body was accepted with a dearer request body on the same route.
**Why it matters.** When a route prices by request body, a payment for one body must not authorize a more expensive body.
**How to fix it.** Recompute the requirements from the body actually received and match the payment's `accepted` offer against those requirements before `/verify` or `/settle`.
**When it says `unsupported`.** The dearer body with the cheaper payment got an error (a 5xx), a limit or a wait (408, 425, 429), a 404 or no answer. None of them refuses anything, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again.

## R27
**What failed.** After `/verify` timed out, returned a 5xx, a non-JSON or truncated body, dropped the connection or returned `isValid: false`, the server served content, reported a successful `PAYMENT-RESPONSE`, called `/settle`, or executed its handler.
For each of these cases the check waits four seconds for your server's answer, unless the caller sets another time (`timeoutMs`).
**Why it matters.** The verification step gates the resource. A failed or incomplete verification must fail closed or the buyer gets content with no confirmed payment.
**How to fix it.** Treat any `/verify` failure, exception, malformed answer or `isValid: false` as a refusal: answer without content and with a reason, run no handler, call no `/settle`, and emit no success response. `isValid: false` is a refusal: 402. No verdict at all (a timeout, a 5xx, a page that is no answer) is not one: 503 with `Retry-After` and "send the same payment again" keeps a buyer from signing a new payment for each try. The result says under `no_verdict` whether your server tells the two apart; it is told and not graded. One exception: a payment for which
you have asked `/settle` before without getting a clear yes, or one whose reason says that it was used before. `/verify` may refuse that one BECAUSE it was paid, so don't put a fresh offer
beside the refusal: name the payment, and go on as under [R18](#r18).
**In a working server.** [hardened-server.ts, lines 214 to 225](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L214-L225).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R28
**Deprecated.** [R35](#r35) takes its place: it asks the same of the same eight requests and accepts a copy that gets the stored
answer of the one settlement. Where R35 passes on more than one served copy, R28 isn't graded, and its result says so.
**What failed.** Concurrent requests carrying the identical signed `PAYMENT-SIGNATURE` were served more than once or called `/settle` more than once.
**Why it matters.** One signed payment is one grant; a non-atomic check-then-set lets the same payment race through several times.
**How to fix it.** Reserve the payment key atomically before any await and settle once; serve at most one request and answer the copies with 409 and no fresh offer, since the first may be paid by
then. When `/settle` gave no clear yes, the payment is not
free: name it, make no fresh offer, and go on as under [R18](#r18).
**In a working server.** [hardened-server.ts, lines 196 to 212](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L196-L212).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R29
**What failed.** An unpaid request executed the protected handler (the execution counter moved) even though the server answered 402.
**Why it matters.** V2 6.1 requires at least one payment check before the resource executes; running the handler unpaid leaks compute or side effects.
**How to fix it.** Check the paywall before any handler work and only invoke the handler after a passing check.
**When it says `unsupported`.** The unpaid request got an error (a 5xx), a limit or a wait (408, 425, 429), a redirect or no answer, and no handler ran. Nobody saw your paywall answer. Run it again. A handler that ran is a failure whatever the answer was.

## R30
**What failed.** A successful `PAYMENT-RESPONSE` had an empty transaction or a network other than the offer's, a failed settlement reported success, or a failed response carried no `errorReason`.
**Why it matters.** Clients and reconciliation tooling rely on a well-formed `SettlementResponse` to identify the payment on chain.
**How to fix it.** Emit `success: true` with the non-empty transaction and the offer's network only when settlement succeeded; on failure emit `success: false` with a non-empty `errorReason`.
**In a working server.** [hardened-server.ts, lines 294 to 299](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L294-L299).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.
**A pass with `not_seen`.** The receipt of the settled payment is right, and the request whose settlement failed got an error, a limit or no answer before the payment service was asked. The pass is for the receipt alone.

## R31
**What failed.** A request with duplicate or conflicting `PAYMENT-SIGNATURE` headers was served or reached `/settle` instead of getting a structured 400/402.
**Why it matters.** Proxies and app servers may read different copies of a duplicate header, letting an attacker smuggle a second payment or bypass the paywall.
**How to fix it.** Reject any request with more than one `PAYMENT-SIGNATURE` header with a structured 400 or 402 before verification and settlement.

## R32
**What failed.** The probe sent what a page in a browser sends: an `Origin` header on the unpaid and on the paid request, and a preflight (`OPTIONS`) before the paid one. Your server did not allow the page's origin, did not expose `PAYMENT-REQUIRED` or `PAYMENT-RESPONSE` in `Access-Control-Expose-Headers`, or its preflight did not allow the header `PAYMENT-SIGNATURE`. The result's `problems` say which.
**Why it matters.** A browser hides every response header a server does not expose, and blocks a request with a header the preflight did not allow. A server that works from a script then fails for every client that runs in a page: it never sees the price, or its payment is never sent. The x402 specification has no rule for this, so R32 is a warning and never fails a run; CORS is your application's to add: the stock `@x402/express` middleware sets none of these headers.
**How to fix it.** If pages are meant to call your route: answer `OPTIONS` with 204, `Access-Control-Allow-Origin` and `Access-Control-Allow-Headers: PAYMENT-SIGNATURE` (and the others you take), and send `Access-Control-Allow-Origin` and `Access-Control-Expose-Headers: PAYMENT-REQUIRED, PAYMENT-RESPONSE` on every answer of the route, the 402 included. If no page should call it, leave it as it is: the warning then states what you chose.
**When it says `unsupported`.** The preflight got an error (a 5xx other than 501), a limit or a wait (408, 425, 429) or no answer, or the paid request was not served, and nothing else was wrong. The reason names the step and the status. Run it again.
**In a working server.** [hardened-server.ts, lines 158 to 164](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L158-L164).
The example shows one point: a shop that sells takes `examples/payment-record`, which keeps the answer that was paid for.

## R35
**What failed.** Concurrent requests carrying the identical signed `PAYMENT-SIGNATURE` called `/settle` more than once, or were
served more than once by something else than the stored answer.
The copies are right in one case: each is the stored answer that this payment bought. Three things hold
together then: no further `/settle` call was made for a copy, every served copy carries a `PAYMENT-RESPONSE` that names the
one settlement, and every served body is byte for byte the first one. The result says which of them did not hold.
**Why it matters.** One signed payment buys one answer; a non-atomic check-then-set lets the same payment race through several times.
**How to fix it.** Reserve the payment key atomically before any await and settle once; then serve one request and refuse the
copies (409, no fresh offer), or let them wait for the first and give each the stored answer. When `/settle` gave no clear yes, the payment is not
free: name it, make no fresh offer, and go on as under [R18](#r18).
**What a pass shows.** The probe sends eight copies at once, and its stand-in holds the answers to `/verify` until every copy has
asked, or 300 ms have passed since the second; a first copy that is alone waits 800 ms for another. A server that gives its payment service less time than
that gives up first and is told that nothing was settled: give it more. So the copies meet between
your look-up and your record every time, and a pass shows that your reservation holds when they arrive together at this one server.
It shows no more: copies that reach two
instances are [R13](#r13)'s question, and a copy that comes over 800 ms after the first is not tried. Before 2.2.0 the copies met only by chance, and a pass by an older version is no proof: run it again.
**If you answer from a record.** Whoever holds the signed payment can get the answer again. Limit that: let the stored answer end
after a time, and bind the record to the request. Key it by the payment and never by the request alone: two orders with the same
input are two payments. This check cannot tell a handler that ran again and gave the same bytes from a record; an answer that
carries a time or a counter shows it.
**In a working server.** [hardened-server.ts, lines 197 to 212](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L197-L212) refuses the copies;
[record-server.ts](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/record-server.ts) gives each the stored answer; it shows no more than
that, and after a lost answer of `/settle` it keeps the payment open, in memory, as [R18](#r18) says.
**Two buyers with one nonce.** On an EVM network a second buyer then pays, once with a nonce of his own and once with the nonce of the first payment. A nonce belongs to its payer, so both payments are sound
(public record GHSA-rvh2-rc7c-9jxj). If he gets the goods without a settlement, or a `PAYMENT-RESPONSE` that names the first buyer's payment, the result carries a warning: your record knows a payment by its nonce
alone, so one buyer gets what another one paid for. Know it by payer and nonce together. If you refuse him, you lose a sale and give nothing away: `two_buyers_one_nonce` tells it, without a warning.
**One payment for a time?** See [R2](#r2): `--pays-for-a-time`.
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.
**When it says `unsupported`.** One copy was served, and every other one got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with a second one, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.
A server that is still busy with the first may answer so, and that is no fault. It passes when at least one of the others is refused or gets the stored answer.

## R37
**What failed.** Your server took the buyer's word for the terms. The probe sent the route's own offer back with one member changed: the amount to 1
or to one unit below your price, or another `payTo`, asset or network. Your server served it without a settlement on your own terms, or asked `/verify` or `/settle` with what the
buyer had written. The result names the member, and `asked_with` shows the terms your server sent.
Or it served, or settled on other terms, a payment that leaves `accepted` out (`no_accepted`): the specification requires that member (5.2.2), so refuse it.
**Why it matters.** `accepted` in a payment is written by the buyer. A server that passes it on lets the buyer set the price, or pay an address of
their own. The facilitator can't notice: it checks the payment against the terms your server hands it. The specification has no sentence for this
yet; the official TypeScript, Python and Go packages do it right. msaleme asked for the rule first, in
[issue 4161](https://github.com/x402-foundation/x402/issues/4161).
**How to fix it.** Find the offer you made for this request, compare it with `accepted` (scheme, network, amount, asset, `payTo`), and refuse the
payment with a 402 when none fits. Send that offer of yours to `/verify` and `/settle`, never the one from the payment.
**When it says `unsupported`.** At least one of the changed payments got an error (a 5xx), a limit or a wait (408, 425, 429), no answer, or a 404 at the address where you had just sold. None of them says what your server does with other terms, so nothing was compared. Lift the limit for the run, look why the server fell over, and run it again. A 5xx behind a clear no of the payment service counts as your refusal: answer 402 there all the same.
A member that wasn't sent because the offer couldn't be read again is named the same way.
**The warning about a refused payer.** You said with `--refuses-payer` that the address named in `--help` stands on your shop's list of refused payers. A payment that this address signed was served or settled: `forms` says whether the payer
stood in small letters, in mixed ones, or beside a member that names another payer and that no signature covers. Take the payer from what was signed (`payload.authorization.from`), never from a member beside it, and compare
addresses without regard to small and capital letters. Look at the list in a step that every payment flow has, before `/verify` and before `/settle`. A route that is paid first (`paymentFlow` `upfront`) makes no check, so a list that hangs behind the
check is never asked there. It leaves R37's verdict as it is. Published as GHSA-f8hm-gw47-wx9r and GHSA-w2fg-m9xr-625r.

## R40
**What failed.** Your server gave the paid content to somebody who had not paid, at another spelling of the route's address. The probe paid once
and kept the content, then asked without a payment at the same path with a slash at the end, with two slashes in front, in the other case and
with its last part's first letter written as an escape (`%70aid` for `paid`), and behind the name of a front file (`/index.php/paid`). `unpaid_goods_at` names the spellings that handed the content out.
What counts is the content, not a 200: a page that your site gives for every address is no failure. An answer with the same members and other
words is told in `same_members_at`, any other content in `other_answer_at`, and neither is graded: look whether it is a free sample or your
goods. With `--executed` it is graded: a handler that ran for an unpaid request fails, whatever words it gave. A spelling that gets no answer at
all, a 408, 425, 429 or a 5xx leaves the check `unsupported`: an error, a limit or silence refuses nothing.
**Why it matters.** The part that asks for the money compares the address letter by letter, and the router behind it doesn't: many routers
take `/paid/`, `//paid`, `/PAID` and `/%70aid` for `/paid`, and some drop `/index.php` before it (public records GHSA-cm7m-7mqc-j72x and GHSA-2695-fqv4-x6wm). So anybody who adds one letter gets for nothing what the others pay for, and no
payment, no error and no log of yours shows it.
**How to fix it.** Ask for the payment on the route itself, behind the router, so that whatever reaches the handler has passed it. If the wall must
stand in front, bring the address to one form first (read the escapes, join the slashes, drop the last one, one case if your router ignores
case), use that form for the wall and the router both, and answer any other spelling with 404 or a redirect to the right one. A wall that asks for
a payment on everything it doesn't know as free is safer than a list of paid addresses.

## R41
**What failed.** One payment bought the content more than once. The probe paid, waited, and sent the same payment again: at the same address, at
other spellings of it ([R40](#r40)), with its members in another order and with one member more. Your server gave the content out again, and
nothing was settled for it. The error names the way that worked, and `tries` has the answer to each. A payment that is refused is right, and so is
the stored answer: the same bytes again, from your record.
**Why it matters.** Whoever holds one paid request can go on using it, or hand it to others, and you are paid once. The chain stops the second
transfer and not your second delivery. [R2](#r2) and [R35](#r35) send the copies at once and unchanged; a record that is forgotten too soon, or
that knows a payment by its text or its address, passes them and fails here.
**How to fix it.** Keep a record of every payment you have served, by what the payment is: its payer and nonce, or the transaction for Solana. Never
key it by the header's text, by a hash of the payload or by the address that was asked. Keep each entry as long as the payment could come
again, and at least until its `validBefore`. When a payment is on the record, refuse it or give the stored answer, and don't run the handler. The payer and the nonce stand on the
chain for everybody, so the stored answer goes only to who sends the signature that paid ([R44](#r44)).
Don't take a `duplicate_settlement` from `/settle`, or a yes from `/verify` alone, as a new payment.
**What it can't see.** When the same bytes come again, a stored answer and a handler that gives the same bytes look alike from outside: the result says so
in `not_seen`, and so does an answer with 2xx in other words than the first. Give `--executed` an address that answers how often your handler has
run, and the check tells them apart: a handler that ran again with nothing settled fails. A copy that gets no answer, a 408, 425, 429 or a 5xx leaves the check `unsupported`: that refuses nothing. When your payment service was asked about it and said no, a 500 behind that
counts as your refusal, badly told: answer 402 or 409.
A payment is written in a few other ways, not in every one.
**The warning.** Some payment services say yes again to a payment they have settled. The check plays one of them at its end: if your server refuses the same text and sells to the same payment written another way, its
record knows a payment by its text, and the result carries a warning: one payment buys as often as it is written anew. `when_the_service_says_yes_again` tells what is no warning: that your server keeps no record of
its own, so that behind such a service one payment buys as often as it is sent; or that the goods are the same bytes each time and `--executed` is needed to tell a sale from a stored answer.
**A payment that is forgotten.** With `--payments-between N` the check buys once, then N times with other payments, and sends the first one again before its own end, behind the same payment service. Your server sells to it and not to the last of the others: its record
drops a sale while the payment is still good. That is a second warning. Give the record no fixed number of places, and drop an entry only when its payment's own time is over. `after_other_payments` has the answers. When a limit of your
server stops the run before N payments, the check is `unsupported`: choose a smaller number, or lift the limit for the run.
**One payment for a time?** See [R2](#r2): `--pays-for-a-time`.
**To copy.** [A payment record for Express and for FastAPI](https://github.com/atsp-protocol/x402-conformance/blob/main/examples/payment-record/README.md), one file each.

## R44
**What failed.** Somebody who had not paid got the goods of a payment that was made by somebody else. The probe bought once. Then it came back as a stranger
who knows only what the chain shows, in three ways: the same payer and nonce with another signature, the same without a signature, and the transaction's
name alone. The payment service refused each of them, and your server handed the goods out all the same, with nothing settled. `tries` has the
answer to each, and the error names the ways that worked. It is told as a warning. With `--private-goods`, your word that the goods are the buyer's own, there is a
fourth way: the whole payment, signature and all, as the settled transaction shows it, without the buyer's `payment-identifier` and without the query or the body.
Beside `mcp --paid` the same word asks this of a paid tool: the stranger calls it in a session of its own, without the buyer's id and without its arguments.
The stranger comes without arguments. A tool that asks for them first refuses him for that alone, and says nothing on whoever guesses them: the result says `arguments_left_out`.
Only a plain refusal counts as one, a 4xx. A stranger who meets a 5xx, a redirect, 408, 425, 429 or silence was refused nothing, and so was one whose session a paid tool refuses
or doesn't know (404): that is `unsupported`, also when the others were refused, and the reason names him with the status. A 404 at the very address where the sale was just made refuses nothing
either: a shop whose addresses are good for one sale and that wants to say so answers 410.
Where your payment service was asked about that stranger's payment and said no, whatever your server answers behind it is a refusal, an error too; only silence is none.
**Why it matters.** Once a payment is settled, its payer, its nonce and its transaction can be read by anybody. A shop that keeps the bought answer
for its buyer and knows the buyer by those alone gives it to whoever reads the chain, private goods too.
**How to fix it.** Keep the record under the payer and the nonce, and give the stored answer only to who sends the signature that paid. Compare it with the one you
settled, or let `/verify` or your own check of the signature say yes first. A transaction's name is no payment. After the settlement the signature can be
read in the transaction as well: if the goods are private, ask for something the chain never shows, such as an id of the buyer's own (`payment-identifier`)
or a sign-in with the paying wallet. `the_buyer_again` tells what the buyer got with the same payment and the same id; it is not graded.
**What it can't see.** Whether your goods are private: only you know it, so the signature that paid is tried with `--private-goods` alone. An address that is a
secret itself: the stranger is given the path. Leave the word out then. A shop that takes a transfer the buyer made by itself, looks it up at a node and knows the payment by its hash: it answers no
payment of this check. [R53](#r53) asks it what it takes for a payment. There, too, bind the transfer to its buyer: with a word of yours that they sign, or that stands in the
transfer. On Solana the check is `not_applicable`: the whole signed payment stands on the chain. A 2xx with other words than the goods is told in `other_answer_to`.

## R45
**What failed.** Your signed receipt does not say what was sold. The probe bought twice: once as a buyer does, and once with an address of its own in the payment's
`resource`. The error names what is wrong: the network, the payer or the transaction are not this sale's, or `resourceUrl` is another path than the one
that was paid (or that your own 402 names), or the address the buyer wrote. It is told as a warning. Without a receipt in `PAYMENT-RESPONSE` the check is `not_applicable`.
**Why it matters.** A receipt is your signature under a fact. Who can choose the address in it can show others that you sold what you never did.
**How to fix it.** Take the network, the payer and the transaction from the answer of `/settle`, and the address from your own settings for the route, never from the payment.
**What it can't see.** Whether the signature is good, and whose it is: it isn't checked. The receipt of the extension has no amount and no asset, so neither is looked at.

## R43
**What failed.** Your server's error answer repeats the payment header or the `Authorization` header it was sent. The probe sent five requests that
have to end in an error or a 402, each with a value made for this run, and found the value again in the answer. `repeated` names the header, the
status of the answer and the place, the body or a header by its name; `whole` says whether all of the secret part came back or a piece of it. The
value itself is never shown. It is a warning and fails no run.
**Why it matters.** An error answer ends up in logs, caches and screenshots. A signed payment is as good as money until it is settled: whoever reads
it there can use it. The same holds for a token in `Authorization`, for as long as it is valid.
**How to fix it.** Say what is wrong and leave the header out: `the payment header can't be read` helps the buyer as much as the header itself, which
the buyer has. To name a payment, use its nonce, the id of its transaction or a hash of the header. Look at the places that write a
whole request into an answer: an error page for developers, an answer that lists what was received, an address in `Location`.
**What it can't see.** An answer that your server gives to some other error than these five.
**When it says `unsupported`.** A request got 408, 425, 429, 404, 502, 503, 504 or no answer: a limit or a gateway in front of your server spoke, and the server's own error page wasn't seen. A 500 is looked at, because an error page is what repeats a header most often.

## R46
**What failed.** Your server asked `/verify` or `/settle` in another form than version 2's: without `x402Version` beside the payment, or with `maxAmountRequired`, version 1's name, in place of `amount`. `wrong` names each. It is a warning and fails no run.
**Why it matters.** A forgiving payment service takes it and a strict one refuses every payment. So a change of the service, or of its version, can stop your sales.
**How to fix it.** Send `{ x402Version: 2, paymentPayload, paymentRequirements }`, with the requirements exactly as you offered them. The client of the x402 package does it for you.
**What it can't see.** What your own payment service accepts: the suite's stand-in takes both forms and only writes down which it got.

## R47
**What failed.** `/settle` refused a payment with the reason `insufficient_funds`, and your server told the buyer that it isn't known (a 5xx, 202, 409, 425 or 429). It is a warning and fails no run.
**Why it matters.** Nothing was charged and nothing will be. The buyer waits, or sends the same payment again and again, and never hears the reason.
**How to fix it.** Answer 402 with the reason and the offer when the reason itself is a no to this payment, such as `insufficient_funds`. An empty `transaction` alone proves nothing. For any other reason, for one you don't know, for a lost answer, for `settlement_pending` and for a refusal that names a transaction, keep the answer open, as under [R18](#r18). Once a payment is open, a later refusal of the same one doesn't prove that nothing was charged: only the chain does.
**What it can't see.** Other plain refusals than this one, and what your server does about an open payment ([R18](#r18) asks that).

## R48
**What failed.** Three unpaid requests got the same offer, by scheme, network and token, with another payee. It is a warning and fails no run.
**Why it matters.** With an address for each invoice that is as you mean it, and there is nothing to mend. Without one, buyers may be paying an example address, or somebody else.
**How to fix it.** Find where the address comes from. Read it once from your settings when the server starts, and don't start without it.
**What it can't see.** Whether an address that stays is yours.

## R49
**What failed.** A sound payment was served. Then the probe sent the malformed payment headers of [R24](#r24), and after them no sound payment was served any more, not even a second one a moment later. It is a warning and fails no run.
Or the malformed headers cost nobody anything, and payments with false signatures did (`after_false_payments`): one that carried the payer and the nonce of a sound payment came first, and the sound one was refused; or fifty came at once, and a sound one after them was refused.
**Why it matters.** Anybody can send such a header, without money and without an account. If one caller's bad requests end the sales to all, one request is enough to close your shop (public record GHSA-wc9q-wc6q-gwmq).
**How to fix it.** Refuse a payment header that can't be read with 400 or 402 for that request alone, and keep nothing of it for the next one. Send your server one such header and then a sound payment, and see that it is served. Look at the signature, or have your payment service look, before you write a nonce down or count a payment against a limit that all buyers share: anybody can write down a payer and a nonce (public record GHSA-wprr-h7f8-pcgc).
**What it can't see.** A server that shuts a caller out after many bad requests (429, or a refusal that names a limit) is within its right: the check is then not applicable, and whether others are still served isn't seen. The probe
sends twelve malformed values, not every one.

## R53
**What failed.** Your server looks at the chain itself, and it handed out goods for something there that is no payment of this order. The run gave it a stand-in for its
node and put transfers on it, each with one thing wrong: one unit less than the price, one unit alone, another token, another recipient, or made 30 days before the
order. Then it handed in the right transfer, which was served, and handed it in again for another order. In a second part `/settle` gave no answer, and the
nonce of the payment was used without a payment to you: it was cancelled, or used for a transfer to somebody else. The error names what was served, and `cases` has every answer. It is told as a warning.
**Why it matters.** Everybody can read the chain and write to it for next to nothing. A transaction that exists proves that something happened. It doesn't
prove that you were paid, how much, in what, or for which order.
The scheme `exact` says it of its own methods: "a proof establishes that a payment happened, not that it was made for this request", and it is claimed once.
**How to fix it.** Fetch the receipt, and take the payment only when its status is good and a `Transfer` log written by YOUR token's address has your address as the recipient and at least your price. Compare the time of its block with the time of
your offer. Write the transaction's name down before you hand out the goods, and refuse it the next time. For an x402 payment whose `/settle` gave no answer, look for the transfer that its nonce was used
for: a used nonce can also be a cancelled one. `ts/example/find-transfer.ts` does that, and `ts/example/chain-server.ts` shows both
ways in. A shop that sells takes `examples/payment-record`, which keeps its record over a restart.
**When there is nothing to mend.** If you take transfers of any age on purpose, and nobody pays that address for anything else, the case of the old transfer is as you mean it.
**What it can't see.** A transaction's name is no secret, so a stranger can hand it in before your buyer does. No case here asks for that, so bind the transfer to its buyer as well, with a
word that they sign or that stands in the transfer. The same answer again, byte for byte, may come from a record or be a second sale: it is told, and `--executed` tells the two apart.
Without `--executed` a stored answer into which you write a new time looks like a second sale. Goods on the word "duplicate"
are [R18](#r18)'s. The stand-in is of Base Sepolia, with plain token transfers: a shop on another chain, or one that waits for something the stand-in doesn't have, is `unsupported`, and the result names what was missing.
**When it says `unsupported`.** The right transfer was served, and one of the wrong ones got an error (a 5xx), a limit or a wait (408, 425, 429), a redirect, a 404 or no answer. That refuses nothing; `reason` names each. Answer 402 or another plain no.
