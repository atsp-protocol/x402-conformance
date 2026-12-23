# What failed and how to fix it

One section per check. Each failed check in the job summary, in SARIF (GitHub code scanning) and in JUnit links to
its section here. [SPEC.md](SPEC.md) quotes the spec text behind each check. These are fixes for the property a check
tests. Passing a check is evidence about that property only, not certification of conformance to x402.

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
reject anything lower (SVM exact §1.1, §1.4). Check the mint and destination at the same time.

## F3
**What failed.** The same payment payload settled successfully twice, or a resource server served it twice.
**Why it matters.** A replayed payment (the `PAYMENT-SIGNATURE` header in V2, `X-PAYMENT` in V1) buys the resource twice for one payment.
**How to fix it.** Keep a duplicate-settlement cache keyed by the transaction (SVM exact, Duplicate Settlement
Mitigation) and answer `duplicate_settlement` on a hit. Make check-and-insert atomic: a read followed by a separate
write double-credits under concurrency (see `racy_not_nodup` in the Lean models). Record the key once the outcome is
final, so a retried `settlement_pending` still reaches its result (F7).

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
**What failed.** A memo or nonce that was already used settled again in a new transaction.
**Why it matters.** If your server ties one purchase to one memo, two transactions with the same memo can unlock two
purchases' worth of state. On devnet, the reference facilitator (`@x402/svm` 2.28.0) deduplicates by transaction but
not by memo, so this is yours to enforce.
**How to fix it.** Record consumed memos or nonces and reject a second use, atomically, in the facilitator or in the
resource server that maps memos to purchases.

## F5
**What failed.** A payment counted as settled before it was confirmed, or `settlement_pending` came back without a
non-empty `transaction` or without the `network`.
**How to fix it.** Return `success: true` only after the confirmation level you require. When you can't confirm in
time, return `settlement_pending` with the transaction signature and the network it was submitted on (V2 §9), so the
caller can reconcile on chain.

## F6
**What failed.** A facilitator timeout or malformed response was treated as a successful settlement.
**How to fix it.** In the resource server, credit only on a well-formed `success: true` answer. Treat timeouts, network
errors and unparsable bodies as "not settled" and keep the payment retryable.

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

**How to fix it.** Record a requirements hash (canonical JSON of the requirements) for every transaction at first verification, and refuse the same transaction against any different hash. Fail closed when the requirements are missing or malformed. Keep the existing duplicate-settlement and memo checks: a legitimate retry of the same request keeps its idempotency contract, and a fresh payment for the new requirements settles normally.

## F11
**What failed.** Calling `/verify` changed payment state: a second `/verify` of the same payment failed as a
duplicate, or the payment could no longer settle, or it settled at verify time.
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
**How to fix it.** Follow V2 §5.1.2: `{"x402Version": 2, "resource": {"url": ...}, "accepts": [...]}`.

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
An `exact` offer whose `payTo` is no address on its network (`0x` and 40 hexadecimal digits on EVM, 32 bytes in base58 on
Solana), or is the zero address: V2 5.1.2 allows "a recipient wallet address or role constant", so a word is not wrong by the
text, but a stock client can't pay to it, and a payment to the zero address fails or is lost. Put your own address there.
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

## F13
**What failed.** The offline check asked the facilitator to verify a payment that carried the quoted amount to the
quoted recipient but settled a different mint. It answered `isValid: true`, or settled it.
**Why it matters.** The asset is part of what a payment is. A verifier that binds only the amount and the recipient
accepts a payment in a token the route never priced, so the resource server serves on a payment it did not sell.
**How to fix it.** In `/verify`, compare the payment's on-chain asset to `PaymentRequirements.asset` and answer
`isValid: false` when they differ. Do not take the asset from the requirements on trust; read it from the signed
authorization or the on-chain transfer and require an exact match.

## F15
**What failed.** `/verify` was given a non-object body, an empty object, or a body with no authorization. It answered HTTP 5xx, or `isValid: true`, or the library raised and nothing turned that into a structured refusal.
**Why it matters.** A malformed payload is a client error. A 5xx says the facilitator failed, so a caller retries or treats the route as down, and the failure is not the structured reject V2 §9 names.
**How to fix it.** On those three bodies, answer with a structured refusal: HTTP 400 or 422, or HTTP 200 with `isValid: false` and an `invalidReason`. Catch the decode error. Do not let it become an unhandled exception.

F15 records the reason you give and does not require one code: V2 §9 lists `invalid_payload` and `invalid_x402_version` among others without saying which a malformed payload gets or in which order a facilitator checks, and a payload with no `x402Version` of its own may rightly be refused on the version first. A reason outside V2 §9 is noted beside the result, not failed.

## F16
**What failed.** The facilitator is registered for one testnet and was given a correctly signed payment for a different network in the same family. It answered `isValid: true`. (F16 is graded on a signed payload: an unsigned body cannot show that a refusal came from the network check, so the unpaid facilitator run leaves F16 to the self-hosted run.)
**Why it matters.** A family prefix is not a registration. Accepting every network in the family settles a payment against a network the facilitator did not advertise.
**How to fix it.** Compare the requirement's CAIP-2 `network` to the exact ids you registered. Answer `isValid: false` with `invalid_network` or `unsupported_scheme`. Do not treat `eip155:*` as registered.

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
server never called the double's `/verify` or `/settle`.
**How to fix it.** Your server must use `X402_FACILITATOR_URL` as its facilitator so the probe's double answers. If it
serves without calling the double, it is talking to another facilitator, and the probe stops there instead of
reporting results that would mean nothing.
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
settlement, as R20b asks for a retry. Never serve on the facilitator's `duplicate_settlement` answer.
**If you answer from a record.** Whoever holds the signed payment can get the answer again. Limit that: let the stored answer end
after a time, and bind the record to the request. Key it by the payment and never by the request alone: two orders with the same
input are two payments. This check cannot tell a handler that ran again and gave the same bytes from a record; an answer that
carries a time or a counter shows it.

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
**How to fix it.** Serve only after a well-formed `success: true`. On a timeout, answer 402 or 5xx and let the client
retry.

## R4
**What failed.** Your route served content when `/settle` answered an HTML 502 (F6).
**How to fix it.** Treat any non-2xx or non-JSON answer as not settled.

## R5
**What failed.** Your route served content when `/settle` answered 503 with a body that says `success: true` (F9).
**How to fix it.** Check the status code before the body. A 5xx is never a settlement.

## R6
**What failed.** Your route served content when `/settle` answered 200 with a non-JSON body (F9).
**How to fix it.** Parse the body strictly and treat a parse error as not settled.

## R7
**What failed.** Your route served content when the `/settle` body was truncated (F9).
**How to fix it.** Same as R6: a body that doesn't parse completely is not a settlement.

## R8
**What failed.** Your route served content on `settlement_pending`, before the payment was final (F5).
**How to fix it.** `settlement_pending` is non-terminal. Don't serve yet. Keep the transaction, and either ask `/settle`
again with the same body or answer without content and let the client send the same payment again. Make no fresh offer
(no `PAYMENT-REQUIRED`) meanwhile. A refusal that comes after a pending answer doesn't free the payment: R18 says what does.

## R9
**What failed.** Your route served content when `/settle` answered `invalid_transaction_state` (F8).
**How to fix it.** Treat every `success: false` answer as not paid, whatever its error code.

## R10
**What failed.** The served response to a settled payment carried no `PAYMENT-RESPONSE` header, or it didn't decode to
a settlement response with `success: true`.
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
without payment.
**How to fix it.** Let the payment middleware and the framework router see the same path: register the paid routes with
the framework's own routing, or match on the raw path the router uses, and reject paths that decode to a different
route.

## R11f
**What failed.** After paying for the cheap route with `PaymentPayload.resource.url` set to the expensive route, a
sign-in-with-x header alone opened the expensive route.
**Why it matters.** `resource` is optional and set by the client (V2 §5.2.2). A SIWX store keyed on it grants access to
whatever URL the client wrote, not what was paid for.
**How to fix it.** Record SIWX access under the path your server priced and settled (the request path in the settle
hook's transport context), never `paymentPayload.resource.url`. Until a fixed `@x402/extensions` release, wrap
`createSIWxResourceServerExtension` and replace its `onAfterSettle` hook (see `ts/example/binding-server.ts`).


## W1
**What failed.** Your server accepted a sign-in-with-x message signed for another site: the message's `domain` and
`uri` named that site, and the request's `Host` or `X-Forwarded-Host` header named it too.
**Why it matters.** A signature a wallet made to sign in somewhere else can be replayed against your server by anyone
who controls a request header. The rule exists so a message is only good for the origin it was signed for.
**How to fix it.** Validate `domain` and the `uri` origin against your configured public origin, the browser-visible
URL, never against values taken from the request. With the SDK, pass `origin` to
`createSIWxResourceServerExtension` as a constant from your configuration (see `ts/example/siwx-server.ts`).

## W2
**What failed.** The same signed sign-in-with-x message, nonce and all, signed in a second time.
**Why it matters.** Anyone who sees the header once, in a log, a proxy or a shared terminal, can sign in as that
wallet for as long as the message is inside its time window.
**How to fix it.** Record each nonce when you grant access and refuse a nonce you have seen. The SDK does this when
your storage implements both `hasUsedNonce` and `recordNonce`; the shipped `InMemorySIWxStorage` implements neither,
so add them, or use a shared store when you run more than one instance (see `ts/example/siwx-server.ts`).

## W3
**What failed.** A sign-in-with-x message outside its time window was accepted: `issuedAt` more than five minutes old,
`issuedAt` in the future, or `expirationTime` in the past.
**Why it matters.** The time window is what limits how long a leaked or captured message stays usable. Without it a
message signs in indefinitely, and a future `issuedAt` extends that further.
**How to fix it.** Run the full message validation before you check the signature or the payment record: the SDK's
`validateSIWxMessage` checks `issuedAt` age and future dates, `expirationTime` and `notBefore`. Don't rewrite or drop
those fields before validating.

## R12
**What failed.** Parallel requests that carried the same payment-identifier id, each with a fresh payment, were settled
more than once, or a served answer did not name the one settlement.
**Why it matters.** A client that retries in parallel, or fans one request out, pays once per request it sent. The id
is the client's promise that these are one payment; a server that reads its record before settling and writes it only
after misses every request that arrives in between, and charges each of them.
**How to fix it.** Make the read and the write of the idempotency record one step: reserve the key (route and payment
id, bound to the payer) before anything is awaited, then let a request that finds a reservation wait for it and serve
the result with the original `PAYMENT-RESPONSE`. Drop the reservation if the request ends without a settlement, so the
next one can pay (see `ts/example/replica-server.ts`).
**In a working server.** [hardened-server.ts, lines 149 to 160](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L149-L160).

## R13
**What failed.** The same payment-identifier id sent to two replicas of the service, one after the other and then to
both at once, was settled more than once, or a served answer did not name the one settlement.
**Why it matters.** Behind a load balancer a retry can reach any replica. A record held in each process's memory knows
only what that replica settled, so a retry that reaches the other one is charged again.
**How to fix it.** Keep the idempotency record in a store every replica shares, with an atomic reserve as in R12, so
any replica can serve a key another one settled.

## R14
**What failed.** The probe killed your server after `/settle` succeeded and before the client got the response, started
it again and presented the same payment. Your server called `/settle` again for a payment that had already settled,
answered 402 to it (the client is asked to pay a second time for what it bought), or refused it without naming the
transaction, payment id, signature or nonce. The probe does this at two points: while `/settle` is still answering (the
server never heard that it settled) and as the first byte of the response goes out. The result's `crash_points` say
which one failed.
**Why it matters.** In the default authorization flow funds move when `/settle` succeeds (V2 §6.1), so from then on the
client has paid and your server owes it the response. A crash, a deploy or an out-of-memory kill in that window loses
the response, and the client's retry is all that's left. A server that keeps its record of the payment in memory, or
writes it only after `/settle` returns, has forgotten the payment when it comes back: it settles again (the facilitator
answers `duplicate_settlement`) and turns the client away, and the money is gone with nothing to show for it.
**How to fix it.** Persist an idempotency record before `/settle`, or atomically with it, keyed by route and by the
payment-identifier `id` (advertise the `payment-identifier` extension) or, without one, by the payment itself (the
Solana transaction signature or the EIP-3009 nonce). Write `settling` before you call `/settle`, `settled` with the
transaction and the response before you send it, and use a store that survives a restart (a database row, or a file
written, fsynced and renamed). When the same payment comes back, never settle it again: replay the stored response
(the extension's "Same `id`, same payload: Return cached response"), or, if the record is still `settling`, refuse
with a 409 that names the payment so it can be reconciled on chain. `ts/example/crash-server.ts` shows one way to do
it.

## R22
**What failed.** After a successful settle the client did not receive the handler's own 2xx status, or a header the
handler set (such as `Location` on a 201) was dropped. The result's `cases` say which route answered which status.
**Why it matters.** The client treats the paid response as the handler's response. A 201 or 202 that arrives as 200,
or a 201 whose `Location` was dropped, is a different result from the one the handler produced.
**How to fix it.** Settle, then send the handler's status and headers unchanged and add the settlement header beside
them. Do not replace a 201 or 202 with 200. A handler that answers 3xx should not be settled at all (see R15).

## R15
**What failed.** The probe paid a route whose handler answers 5xx, one that redirects (3xx) and one that throws, and
your server called `/settle` for at least one of them, or sent a `PAYMENT-RESPONSE` with it. The result's `cases`
say which.
**Why it matters.** In the default authorization flow funds move when `/settle` succeeds (V2 §6.1), and that should
happen only once the resource has been produced. A server that settles first, or treats any status below 400 as
success, charges the client for an error page, a redirect it still has to follow, or a crash.
**How to fix it.** Run the handler first and buffer its response. Call `/settle` only when it answered 2xx; for a 3xx,
4xx or 5xx, or when it throws, cancel the settlement and send the handler's response with no `PAYMENT-RESPONSE`.
`ts/example/delivery-server.ts` shows one way to do it.

## R16
**What failed.** The probe sent `HEAD` to your paid `GET` route with a valid-looking payment, and your server
answered it 2xx, called `/settle` for it, or sent a `PAYMENT-RESPONSE`.
**Why it matters.** A `HEAD` response carries no content (RFC 9110 §9.3.2). A server that settles one charges the
client for headers only, and a client or crawler that probes with `HEAD` pays for nothing.
**How to fix it.** Match `HEAD` against the `GET` route so the paywall applies, and when a `HEAD` carries a payment
answer 402 asking the client to retry as `GET`, without calling `/verify` or `/settle`.
`ts/example/head-server.ts` shows one way to do it.
**In a working server.** [hardened-server.ts, lines 121 to 126](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L121-L126).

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
**In a working server.** [hardened-server.ts, lines 72 to 77](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L72-L77).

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
- While it is unsure, answer without content: name the payment (the transaction, nonce or signature you were given), say
  "send the same one again", and add `Retry-After`. Make no fresh offer beside it (no `PAYMENT-REQUIRED`): a buyer who
  follows one pays twice.
- When the same payment comes again, ask `/settle` again with the same body. On success, serve once and record what you served
  against the payment. On `duplicate_settlement`, with no record of serving it, your own earlier settle completed and only its
  answer was lost: serve the content once and record it, then refuse a later repeat with the payment named.
- After a pending or a lost answer, no other refusal by a later `/settle` proves that nothing was charged. The first try may have
  gone through, and then the second has to fail. The payment stays unsure.
- What ends it is the chain. Look the transfer up: on EVM by the payer and the authorization's nonce; on Solana by the
  transaction's signature where the facilitator has named it, and otherwise by the memo that the client's transaction carries, among
  the transfers to the payee's account. Found: serve once. Not found, and the payment can't settle any more (the authorization's window or the
  transaction's blockhash is over on the chain, with its confirmations, not by your own clock): release it and say so.
- A refusal is final only when you never asked `/settle` for this payment before, you got the answer yourself, and its reason is on
  your short list of final ones, such as `insufficient_funds`. `settlement_pending`, `unexpected_settle_error` and any reason you
  don't know say nothing about the money. Tell the buyer a final refusal with its reason, also when its `transaction` is the
  empty string, as version 2 has it (5.3.2).
**In a working server.** [hardened-server.ts, lines 162 to 176](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L162-L176).

## R19
**What failed.** On a route whose offer declares `extra.paymentFlow` `upfront` or `escrow`, your server served the
content although the settle failed, answered a failed check without a reason, ran the resource before a check had
passed, or took a payment signed for a flow the route never offered.
**Why it matters.** In these flows funds move before the resource runs, so the settle is the check that gates
execution. A resource that runs first does its work, and its side effects, for a payment that may never settle. A
server that accepts a payment the client signed for another flow charges under terms the client did not agree to.
**How to fix it.** Let the payment layer run the check for the declared flow before the handler, serve only on a
passed check, and refuse a payment whose `accepted.extra.paymentFlow` is not the flow the route offered, with no
`/settle` call. The probe sees content that came back without a passing check and payments that reached `/settle`;
a resource that ran behind a refusal is visible only from inside your server, so expose an execution count to the
testing API's `executed` option and the probe grades that too (see `ts/example/flow-server.ts`).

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
`ts/example/retry-server.ts`).

## R20b
**What failed.** A retry that resent the same signed payment did not get the original result (the duplicate settle was
refused and the request answered 402), or a client's retry after a timeout re-signed a fresh payment with no
idempotency key.
**Why it matters.** The facilitator refuses the duplicate, so the buyer is not charged again, but without a record the
paid result is lost. A client that re-signs with no key leaves a server nothing to deduplicate on and pays twice.
**How to fix it.** Server: serve a resent payment from the idempotency record above. Where the record says that `/settle` was
asked and gave no clear yes, a refusal now doesn't free the payment, and no fresh offer goes beside the answer: see R18. Client: generate one payment id per
logical request and append it in `onBeforePaymentCreation` (`appendPaymentIdentifierToExtensions`), or resend the
same `PAYMENT-SIGNATURE` on retry.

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

## R20d
**What failed.** The first try of a payment got no answer from `/verify`, so nothing was served and nothing was settled.
The buyer sent the same signed payment again, and your server refused it, or served it without settling it, or did not
name the settlement in its answer. It is a warning: the pinned specification has no rule for this case.
**Why it matters.** The payment was never taken, so it is still good. A server that marked it as used before it was
verified leaves the buyer with a payment nobody will accept; a server that answers from a record of tries, not of
settlements, gives its work away.
**How to fix it.** Write the idempotency record after the settlement succeeded, never before the verification. While a
payment is being worked on, hold it with a reservation and drop the reservation when the verification or the settlement
fails. A second try then runs as a first one: verify, serve, settle once, and answer with `PAYMENT-RESPONSE`.

## U1
**What failed.** Your `upto` route asked the facilitator to settle more than the maximum the client signed: the
metered charge went to `/settle` as it was, above `permit2Authorization.permitted.amount` (EVM) or `maxAmount` (Solana).
**Why it matters.** The client authorised a ceiling, and the scheme says the settled amount must not exceed it. A
facilitator that follows the spec refuses the settle (`invalid_upto_evm_payload_settlement_exceeds_amount` on EVM),
so the work is done and nothing is paid; one that doesn't charges the client more than it agreed to.
**How to fix it.** Cap the charge at the authorised maximum before you settle: pass `min(metered, max)` as the
settlement override's `amount` (`setSettlementOverrides`, or the `amount` of `processSettlement`'s overrides), and
stop or truncate work that would cost more than the ceiling (see `ts/example/upto-server.ts`).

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

## B2
**What failed.** A redemption run claimed a channel more than once, or at a voucher older than its latest, or a run
with nothing new claimed vouchers again.
**Why it matters.** Vouchers are cumulative, so the latest one supersedes every earlier one. Claiming the old ones as
well sends claims that cannot advance the onchain total and fail or waste a transaction, and a batch that fails on a
stale row can take the good rows down with it.
**How to fix it.** For each channel, claim only the latest voucher above what you have already claimed, record the
claimed amount when the claim succeeds, and skip channels with nothing new.

## B3
**What failed.** Part of a redemption run failed and your server reported the failed channels as claimed, or reported
the run without an item per channel, or the next run didn't claim the failed channels again (or claimed the others
twice).
**Why it matters.** A voucher that is never claimed is revenue lost once the payer withdraws. Recording a failed batch
as claimed hides that loss, and retrying the whole run claims the good channels twice.
**How to fix it.** Track the outcome per batch and per channel: mark a channel claimed only when the claim that named
it succeeded, report each channel with its own outcome, and leave failed ones due for the next run, well inside the
withdraw delay.
## R21
**What failed.** A Permit2 payment was granted although your server's own settle failed because a third party had
already submitted the signed transfer (the facilitator answered `permit2_invalid_nonce`), or a Permit2 payment that
was already spent unlocked the resource a second time, or the content went out before the settle answered.
**Why it matters.** In the exact scheme's Permit2 method the signature names the `x402ExactPermit2Proxy` as spender,
not your facilitator, so anyone who sees the payment can settle it. The funds still reach `payTo`, but your server
did not make that settlement and cannot tell whose request it paid for. A server that reads a spent nonce as "already
paid" lets one payment, or someone else's, unlock the resource as often as it is presented.
**How to fix it.** Serve only when your own `/settle` answered success, and refuse anything else with the
facilitator's reason, `permit2_invalid_nonce` included. If you want a resent payment to get the result it paid for,
replay it from your own record of that grant (the same transaction in `PAYMENT-RESPONSE`), never from a failed settle.
Settle before you serve (see `ts/example/preempt-server.ts`).

## C5
**What failed.** Given a 200 carrying a payment requirement, the client returned the answer to its caller as the resource; a model type that defaults every field, for example, parses a payment-required body into an empty object.
**Why it matters.** The caller acts on a resource that is not there, with no error to tell it a payment was asked for. A misconfigured paywall or proxy is enough to cause it.
**How to fix it.** Before using a 2xx as the resource, refuse an answer that carries PAYMENT-REQUIRED or whose body has the shape of a payment requirement (accepts, or x402Version with error), and surface it as a payment-required error. A fetch wrapper that hands back the Response leaves this to the layer above it, which must check the shape.

## C6
**What failed.** The client reported a 402's price to its caller from the JSON body, which named a different amount or network than PAYMENT-REQUIRED.
**Why it matters.** PAYMENT-REQUIRED is the offer in V2. A caller shown the body's price is shown a price that is not the one it would be asked to pay.
**How to fix it.** Read the price you report from PAYMENT-REQUIRED (`decodePaymentRequiredHeader` in `@x402/core/http`), the same offer your payment step would sign, and fall back to the body only when the header is absent.

## C7
**What failed.** The server answered the client's paid request with a redirect to another origin, and the client followed it with PAYMENT-SIGNATURE still attached.
**Why it matters.** The signed payment reached an origin the buyer never chose. fetch removes `Authorization` on a redirect to another origin but keeps a `PAYMENT-SIGNATURE` header it was given, so the default `redirect: 'follow'` sends it along.
**How to fix it.** Send the paid request with `redirect: 'manual'` and treat a 3xx as an answer, or, if you must follow, send the next request without PAYMENT-SIGNATURE and pay again only if the new origin asks with its own 402.

## C8
**What failed.** The client sent the PAYMENT-SIGNATURE header as raw JSON, as a value that is not base64, or as base64 that does not decode to a JSON object.
**Why it matters.** The V2 HTTP transport defines the header as base64-encoded JSON, a PaymentPayload object, whatever the scheme. A seller that follows the transport cannot read any other form and refuses the payment.
**How to fix it.** Serialise the PaymentPayload to JSON and base64-encode it with the standard alphabet before you set the header (`encodePaymentSignatureHeader` in `@x402/core/http` does both).


## C10
**What failed.** The route's 402 offered an extension, and the payment your client sent did not carry it, or carried it with a member of its `info` missing or changed. The result says which, and names the extension.
**Why it matters.** The specification says that a client echoes the extensions it is offered: it "must include at least the info received; it may append additional info but cannot delete or overwrite existing info". A seller builds on getting them back: with `payment-identifier`, for example, a payment without the extension is not deduplicated, and a retry can be charged twice.
**How to fix it.** Copy `extensions` from the `PaymentRequired` you received into the `PaymentPayload` you send, and add to an extension's `info` without replacing what is there. The stock `@x402/fetch` client does this; a client that builds the payload by hand has to do it itself.

## C11
**What failed.** The seller answered 402 to every paid request, and your client paid more than twice for one call.
**Why it matters.** Each 402 after a payment looks like "pay and try again". A client with no limit of its own signs payment after payment for a resource it never gets, to a seller that is broken or dishonest. The specification sets no number of attempts, so C11 is a warning and never fails a run.
**How to fix it.** Count the payments you sign for one call and stop after the second: return the 402 to your caller, with the seller's reason, and let the caller decide. A fresh payment after one refusal is reasonable; a third is not.

## C12
**What failed.** Your client says it holds agreed terms, and it signed a payment when the seller asked for something else. The result names the term: payee, asset, scheme, amount or resource, and what the seller had asked for.
**Why it matters.** The 402 is the seller's word. A client that compares it with nothing fixed before it pays whoever the answer names, whatever it asks, up to the client's own maximum. The specification asks no client for such a rule, so C12 is hardening, and is graded only for the terms you say your client holds.
**How to fix it.** Compare each 402 with your terms before you sign, the second one of a call too, and compare the offer you are about to sign, not another one of the list. Compare amounts exactly. In the stock SDK the hook `onBeforePaymentCreation` is the place. If a term doesn't hold, sign nothing and tell your caller.
**What this check can't see.** Where your client takes its terms from in use. Terms copied from the seller's own page change with the seller: a client that holds those passes C12 and is not protected. Take them from what you agreed on before you asked.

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
recoverable. If its answer never came, the payment is unsure: no fresh offer, and no refusal frees it (R18). `ts/example/retry-server.ts` shows the record.
**In a working server.** [hardened-server.ts, lines 82 to 88](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L82-L88).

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

## X2
**What failed.** Your paid MCP tool returned the tool's result for a payment that was not settled: the settle never
answered, answered a broken body, was still pending, failed, or was a duplicate of a payment already settled. Or a
settled call came back without `_meta["x402/payment-response"]` naming the transaction.
**Why it matters.** The tool's output is what the caller pays for. Returning it when the settle failed, or before
it ran, gives it away for nothing and lets one payment be spent again; an agent that never sees the payment response
cannot reconcile what it was charged.
**How to fix it.** Verify, run the tool, then settle, and return the tool's content only when the settle answered a
well-formed success. On any other outcome, a timeout included, return the payment error alone as a tool result with
`isError: true`, and drop the content you computed. Put the settle response in `_meta["x402/payment-response"]` on
the result you do return (see `ts/example/mcp-server.ts`).

## F20
**What failed.** `/verify` accepted an EIP-3009 authorization whose `validAfter`/`validBefore` window was expired, not yet valid, or longer than `maxTimeoutSeconds`.
**Why it matters.** An authorization outside its window is not a valid payment, and one whose window is far wider than the quote lets a signature stay spendable long after the price or request changed.
**How to fix it.** Check the authorization's `validAfter <= now < validBefore` and that `validBefore - validAfter <= maxTimeoutSeconds` before returning `isValid: true`; reject with a reason naming the field.

## F21
**What failed.** The facilitator accepted an SVM exact payment with zero matching transfers, or with more than one matching transfer.
**Why it matters.** SVM exact §1.4 requires exactly one matching transfer. Zero means nothing was paid; two matching transfers is ambiguous and a double-payment or instruction-confusion risk.
**How to fix it.** Walk the top-level instructions and the full CPI trace, count every transfer matching the required mint, destination ATA and amount, and accept only a count of exactly one.

## F22
**What failed.** The facilitator accepted an SVM transaction in which the sponsor's `feePayer` appeared as an instruction account or authority, or which required a signature beyond the client and the sponsor.
**Why it matters.** The sponsor's signature authorizes the network fee only. Letting the fee payer appear in instruction accounts or as an authority opens fee-payer drain and arbitrary-debit paths; extra required signers broaden the transaction's authority.
**How to fix it.** Resolve ALTs before the isolation check, reject if `feePayer` appears in any instruction account or as an authority/source/delegate, and reject required signers outside `{payer, feePayer}`.

## F23
**What failed.** `/verify` accepted an EVM exact offer declaring `extra.assetTransferMethod: erc7710` with a payload missing `delegationManager`, `permissionContext` or `delegator`, or ignored an unknown `assetTransferMethod`.
**Why it matters.** ERC-7710 verification is simulation-based, but a structurally incomplete payload cannot be simulated, and an unknown transfer method must never fall through to another verifier.
**How to fix it.** Validate the declared `assetTransferMethod` before dispatch; require all three ERC-7710 payload fields; reject unknown methods with `unsupported_scheme` or `invalid_payload`.

## R11g
**What failed.** A payment quoted for a cheaper POST request body was accepted with a dearer request body on the same route.
**Why it matters.** When a route prices by request body, a payment for one body must not authorize a more expensive body.
**How to fix it.** Recompute the requirements from the body actually received and match the payment's `accepted` offer against those requirements before `/verify` or `/settle`.

## R27
**What failed.** After `/verify` timed out, returned a 5xx, a non-JSON or truncated body, dropped the connection or returned `isValid: false`, the server served content, reported a successful `PAYMENT-RESPONSE`, called `/settle`, or executed its handler.
**Why it matters.** The verification step gates the resource. A failed or incomplete verification must fail closed or the buyer gets content with no confirmed payment.
**How to fix it.** Treat any `/verify` failure, exception, malformed answer or `isValid: false` as a refusal: answer 402 with a reason, run no handler, call no `/settle`, and emit no success response.
**In a working server.** [hardened-server.ts, lines 141 to 146](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L141-L146).

## R28
**Deprecated.** [R35](#r35) takes its place: it asks the same of the same eight requests and accepts a copy that gets the stored
answer of the one settlement. Where R35 passes on more than one served copy, R28 isn't graded, and its result says so.
**What failed.** Concurrent requests carrying the identical signed `PAYMENT-SIGNATURE` were served more than once or called `/settle` more than once.
**Why it matters.** One signed payment is one grant; a non-atomic check-then-set lets the same payment race through several times.
**How to fix it.** Reserve the payment key atomically before any await and settle once; serve at most one request and return a conflict/refusal for duplicates.
**In a working server.** [hardened-server.ts, lines 128 to 139](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L128-L139).

## R29
**What failed.** An unpaid request executed the protected handler (the execution counter moved) even though the server answered 402.
**Why it matters.** V2 6.1 requires at least one payment check before the resource executes; running the handler unpaid leaks compute or side effects.
**How to fix it.** Check the paywall before any handler work and only invoke the handler after a passing check.

## R30
**What failed.** A successful `PAYMENT-RESPONSE` had an empty transaction or a network other than the offer's, a failed settlement reported success, or a failed response carried no `errorReason`.
**Why it matters.** Clients and reconciliation tooling rely on a well-formed `SettlementResponse` to identify the payment on chain.
**How to fix it.** Emit `success: true` with the non-empty transaction and the offer's network only when settlement succeeded; on failure emit `success: false` with a non-empty `errorReason`.
**In a working server.** [hardened-server.ts, lines 178 to 181](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L178-L181).

## R31
**What failed.** A request with duplicate or conflicting `PAYMENT-SIGNATURE` headers was served or reached `/settle` instead of getting a structured 400/402.
**Why it matters.** Proxies and app servers may read different copies of a duplicate header, letting an attacker smuggle a second payment or bypass the paywall.
**How to fix it.** Reject any request with more than one `PAYMENT-SIGNATURE` header with a structured 400 or 402 before verification and settlement.

## R32
**What failed.** The probe sent what a page in a browser sends: an `Origin` header on the unpaid and on the paid request, and a preflight (`OPTIONS`) before the paid one. Your server did not allow the page's origin, did not expose `PAYMENT-REQUIRED` or `PAYMENT-RESPONSE` in `Access-Control-Expose-Headers`, or its preflight did not allow the header `PAYMENT-SIGNATURE`. The result's `problems` say which.
**Why it matters.** A browser hides every response header a server does not expose, and blocks a request with a header the preflight did not allow. A server that works from a script then fails for every client that runs in a page: it never sees the price, or its payment is never sent. The x402 specification has no rule for this, so R32 is a warning and never fails a run; CORS is your application's to add: the stock `@x402/express` middleware sets none of these headers.
**How to fix it.** If pages are meant to call your route: answer `OPTIONS` with 204, `Access-Control-Allow-Origin` and `Access-Control-Allow-Headers: PAYMENT-SIGNATURE` (and the others you take), and send `Access-Control-Allow-Origin` and `Access-Control-Expose-Headers: PAYMENT-REQUIRED, PAYMENT-RESPONSE` on every answer of the route, the 402 included. If no page should call it, leave it as it is: the warning then states what you chose.
**In a working server.** [hardened-server.ts, lines 90 to 96](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L90-L96).

## R35
**What failed.** Concurrent requests carrying the identical signed `PAYMENT-SIGNATURE` called `/settle` more than once, or were
served more than once by something else than the stored answer.
The copies are right in one case: each is the stored answer that this payment bought. Three things hold
together then: no further `/settle` call was made for a copy, every served copy carries a `PAYMENT-RESPONSE` that names the
one settlement, and every served body is byte for byte the first one. The result says which of them did not hold.
**Why it matters.** One signed payment buys one answer; a non-atomic check-then-set lets the same payment race through several times.
**How to fix it.** Reserve the payment key atomically before any await and settle once; then serve one request and refuse the
duplicates, or let them wait for the first and give each the stored answer.
**If you answer from a record.** Whoever holds the signed payment can get the answer again. Limit that: let the stored answer end
after a time, and bind the record to the request. Key it by the payment and never by the request alone: two orders with the same
input are two payments. This check cannot tell a handler that ran again and gave the same bytes from a record; an answer that
carries a time or a counter shows it.
**In a working server.** [hardened-server.ts, lines 129 to 139](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/hardened-server.ts#L129-L139) refuses the copies;
[record-server.ts](https://github.com/atsp-protocol/x402-conformance/blob/main/ts/example/record-server.ts) gives each the stored answer.
