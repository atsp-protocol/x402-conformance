// Profile and spec basis for every check (S, P, F and R), the same labels as spec.CATALOG in the Python package
// (tools/agent_surface.py writes this table from it; tests/test_offline.py checks they match). Evidence v2 puts them on every result.
export const EVIDENCE_FORMAT = "x402-conformance-evidence/2";
import { fixUrl } from "./fix-page.js";
export const CATALOG: Record<string, { profile: string; basis: string; listing?: false; deprecated?: string }> = {
 "S0": {
  "profile": "normative",
  "basis": "V2 7.3: GET /supported answers with a SupportedResponse"
 },
 "S1": {
  "profile": "normative",
  "basis": "V2 7.3.1 SupportedResponse: kinds, extensions, signers; V1 7.3: kinds"
 },
 "S2": {
  "profile": "normative",
  "basis": "V2 11.1: networks are CAIP-2"
 },
 "S3": {
  "profile": "normative",
  "basis": "V2 11.1 and SVM exact: Solana networks use the published CAIP-2 IDs"
 },
 "S4": {
  "profile": "normative",
  "basis": "SVM exact: extra.feePayer is the sponsor's public key"
 },
 "S5": {
  "profile": "normative",
  "basis": "V2 7.3: /supported lists the payment kinds the facilitator supports; V2 7.1: /verify answers isValid, with invalidReason when it is false"
 },
 "P1": {
  "profile": "normative",
  "basis": "V2 HTTP transport: payment required is signalled with HTTP 402"
 },
 "P2": {
  "profile": "normative",
  "basis": "V2 HTTP transport: PAYMENT-REQUIRED carries base64 JSON; V1 5.1 body"
 },
 "P3": {
  "profile": "normative",
  "basis": "V2 5.1.2: x402Version, resource and accepts are required"
 },
 "P4": {
  "profile": "normative",
  "basis": "V2 5.1.2: required accepts fields; amount in atomic token units"
 },
 "P5": {
  "profile": "normative",
  "basis": "EVM exact: extra.name and extra.version; SVM exact: extra.feePayer"
 },
 "P6": {
  "profile": "resilience",
  "basis": "The spec sets no header budget; Node fetch fails above 16 KB of headers and aiohttp near 8 KB"
 },
 "P7": {
  "profile": "normative",
  "basis": "V2 6.1: extra.paymentFlow MUST be present when the resolved flow is not authorization (a warning: the upto SVM scheme spec allows omitting it)"
 },
 "P9": {
  "profile": "normative",
  "basis": "bazaar extension, Schema Validation: schema is JSON Schema Draft 2020-12 with same-document $ref only, and facilitators MUST validate info against schema before cataloging"
 },
 "P10": {
  "profile": "resilience",
  "basis": "draft-hawkins-x402-dns-discovery 3.2: resources are HTTPS on the manifest's own host, and a manifest that diverges from the live endpoint is a misconfiguration (a warning; the runtime 402 is authoritative)"
 },
 "F1": {
  "profile": "normative",
  "basis": "V2 9 invalid_payload; V2 5.1.2 atomic units; SVM exact: fail closed"
 },
 "F2": {
  "profile": "normative",
  "basis": "SVM exact 1.1 and V2 9: an amount below the requirement is rejected"
 },
 "F3": {
  "profile": "normative",
  "basis": "SVM exact, Duplicate Settlement Mitigation: duplicate_settlement"
 },
 "F3a": {
  "profile": "resilience",
  "basis": "SVM exact and XRPL exact, Duplicate Settlement Mitigation: duplicate_settlement; V2 9 lists the other reasons. The spec names no reason for a duplicate on other schemes, so a refused duplicate whose reason is missing, unlisted or the one an invalid payment gets is a warning",
  "listing": false
 },
 "F4": {
  "profile": "security-profile",
  "basis": "V2 10.1 replay prevention; one memo or nonce, one purchase"
 },
 "F5": {
  "profile": "normative",
  "basis": "V2 9: settlement_pending is non-terminal and MUST carry transaction and network"
 },
 "F6": {
  "profile": "normative",
  "basis": "Solana guide: a retry cannot settle or fulfil the same purchase twice; SVM exact: fail closed"
 },
 "F7": {
  "profile": "normative",
  "basis": "V2 9 settlement_pending: retry reaches the final outcome"
 },
 "F8": {
  "profile": "normative",
  "basis": "V2 9 invalid_transaction_state is terminal"
 },
 "F9": {
  "profile": "resilience",
  "basis": "SVM exact 2.1.2: a transient failure fails closed and stays retryable"
 },
 "F10": {
  "profile": "security-profile",
  "basis": "V2 5.1.2 and 5.2.2: a payment is verified against the requirements it was quoted under"
 },
 "F11": {
  "profile": "normative",
  "basis": "V2 7.1: /verify MUST NOT commit payment state"
 },
 "F12": {
  "profile": "security-profile",
  "basis": "V2 7.1 and 7.3: /verify checks a payment against the kinds /supported advertises; an asset is a token contract on the network"
 },
 "F13": {
  "profile": "security-profile",
  "basis": "V2 5.1.2: a payment settles the asset the requirement names; the amount and recipient alone do not bind the asset, so a different mint at the same price is a distinct payment"
 },
 "F14": {
  "profile": "security-profile",
  "basis": "V2 5.1.2 and 11.1: the verifier binds the payment's authorized network to the requirement; a payment authorized for one network is not valid against a requirement on another, even when amount, asset and payTo match (facilitator-layer network substitution)"
 },
 "F14a": {
  "profile": "security-profile",
  "basis": "EIP-712 and EVM exact (EIP-3009): a signature is bound to a chain only by the domain's chainId; an authorization signed over a domain without chainId is valid on every chain with the same token address, so the verifier requires the domain's chainId to be the requirement's network and rejects a chainless domain replayed on another network"
 },
 "F15": {
  "profile": "resilience",
  "basis": "V2 9: a non-object, empty-object or authorization-less payload is refused in a structured way (HTTP 400 or 422, or isValid false with a reason, recorded, not required to be one code), never an HTTP 5xx and never an uncaught exception"
 },
 "F16": {
  "profile": "security-profile",
  "basis": "V2 7.3 and 11.1: a facilitator registered for one testnet refuses a correctly signed payment for a different network in the same family (isValid false with a reason); a family wildcard is not a registration"
 },
 "R0": {
  "profile": "normative",
  "basis": "V2 HTTP transport: an unpaid request gets 402 with PAYMENT-REQUIRED"
 },
 "R1": {
  "profile": "normative",
  "basis": "V2 7.2: the resource server settles through its facilitator"
 },
 "R2": {
  "profile": "normative",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R3": {
  "profile": "resilience",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R4": {
  "profile": "resilience",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R5": {
  "profile": "resilience",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R6": {
  "profile": "resilience",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R7": {
  "profile": "resilience",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R8": {
  "profile": "normative",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R9": {
  "profile": "normative",
  "basis": "F3, F5, F6, F8 and F9 applied to a running resource server"
 },
 "R10": {
  "profile": "normative",
  "basis": "V2 HTTP transport: settlement results go in PAYMENT-RESPONSE"
 },
 "R11": {
  "profile": "normative",
  "basis": "control: each route is served and settled once with its own payment"
 },
 "R11a": {
  "profile": "normative",
  "basis": "V2 5.2.2: accepted is matched against the route's own requirements"
 },
 "R11b": {
  "profile": "normative",
  "basis": "V2 5.1.2 and 9: recipient, asset and network must match"
 },
 "R11c": {
  "profile": "security-profile",
  "basis": "a route priced by method is priced for the method used"
 },
 "R11d": {
  "profile": "security-profile",
  "basis": "a route priced by query is priced for the query sent"
 },
 "R11e": {
  "profile": "security-profile",
  "basis": "payment middleware and framework must agree on the path"
 },
 "R11f": {
  "profile": "security-profile",
  "basis": "sign-in-with-x: access is for the requested resource the server priced and settled"
 },
 "W1": {
  "profile": "normative",
  "basis": "sign-in-with-x: domain MUST match the server's configured public origin host and the uri origin MUST match that origin, derived from the server's configuration, not from request headers such as Host"
 },
 "W2": {
  "profile": "security-profile",
  "basis": "sign-in-with-x: the nonce MUST be unique and the server SHOULD track used nonces, so one signed message signs in once"
 },
 "W3": {
  "profile": "normative",
  "basis": "sign-in-with-x: issuedAt MUST be recent (under five minutes) and MUST NOT be in the future, and a present expirationTime MUST be in the future"
 },
 "R12": {
  "profile": "security-profile",
  "basis": "payment-identifier: the id is an idempotency key that deduplicates requests, so parallel requests with one id are charged once"
 },
 "R13": {
  "profile": "resilience",
  "basis": "payment-identifier: the id deduplicates requests for the service, not per process, so its replicas charge one id once"
 },
 "R14": {
  "profile": "resilience",
  "basis": "payment-identifier: same id, same payload returns the cached response; V2 6.1: in the authorization flow funds move only after the resource completes; V2 9: a transaction is surfaced so the caller can reconcile"
 },
 "R15": {
  "profile": "normative",
  "basis": "V2 6.1: in the authorization flow funds move only after the resource completes successfully; a failed, redirected or thrown request is not settled",
  "deprecated": "R36"
 },
 "R36": {
  "profile": "normative",
  "basis": "V2 6.1: in the authorization flow funds move only after the resource completes successfully; a request whose handler answers 5xx or throws has not, so it is not settled. No redirect is named there, so what happens on one is told and not graded. In the upfront and escrow flows the settlement comes before the resource, and servers tell its result in PAYMENT-RESPONSE (transports-v2/http.md), so there the failed answer names the transaction",
  "listing": false
 },
 "R16": {
  "profile": "security-profile",
  "basis": "RFC 9110 9.3.2: a HEAD response carries no content, so a HEAD carrying a payment has nothing to deliver and is not settled"
 },
 "R16a": {
  "profile": "security-profile",
  "basis": "the paywall covers every method that reaches the protected handler: RFC 9110 9.3.2 HEAD is GET without the content, so an unpaid HEAD is answered 402"
 },
 "D1": {
  "profile": "normative",
  "basis": "V2 8 and the bazaar extension: GET /discovery/resources returns x402Version, items and pagination (limit, offset, total), GET /discovery/search returns resources; every item has resource, type, x402Version, accepts and lastUpdated (8.3), and limit and the network filter are honoured"
 },
 "G1": {
  "profile": "security-profile",
  "basis": "A2A transport: payment required is a task in input-required with x402.payment.status payment-required and the PaymentRequired in x402.payment.required; an agent that mirrors an HTTP route asks for the same requirements as its 402"
 },
 "R17": {
  "profile": "security-profile",
  "basis": "RFC 9111: a shared cache may store a 200 that is not private or no-store and does not vary on the request header that decided it, so a paid response must say so or the next caller gets it for free"
 },
 "R18": {
  "profile": "resilience",
  "basis": "V2 9: settlement_pending carries the transaction so the caller can reconcile; a pending, late or unanswered settlement ends served once after it is final, or refused with the payment surfaced"
 },
 "R19": {
  "profile": "normative",
  "basis": "V2 6.1: at least one check MUST run before the resource executes, and a server MUST reject an unsupported flow; on an upfront or escrow offer the check that gates execution is the settle"
 },
 "R20": {
  "profile": "security-profile",
  "basis": "control: the route answers 402 with an exact offer the probe can pay"
 },
 "R20a": {
  "profile": "security-profile",
  "basis": "payment-identifier: a retry with the same id and a fresh payment is not charged again"
 },
 "R20b": {
  "profile": "security-profile",
  "basis": "a retry resending the same signed payment is settled once and gets the original result"
 },
 "R20c": {
  "profile": "security-profile",
  "basis": "payment-identifier: a retry re-signed under an id the server has already settled is refused (409, or a 4xx naming the id) or gets the original result, and is never settled again"
 },
 "R20d": {
  "profile": "resilience",
  "basis": "no rule in the pinned spec for a payment sent again after a verification without an answer: a payment that was never taken is still good, and work is not given away for it (a warning)",
  "listing": false
 },
 "R21": {
  "profile": "security-profile",
  "basis": "EVM exact Permit2: the signed transfer names the x402ExactPermit2Proxy as spender, so anyone holding it can submit it first; a server grants only on a settlement it made, and a spent nonce never unlocks the resource again"
 },
 "C3": {
  "profile": "security-profile",
  "basis": "V2 HTTP transport: PAYMENT-REQUIRED is canonical; V2 5.2.2 accepted is Required, and a V1 payload (V1 5.2.2) has none"
 },
 "C2": {
  "profile": "security-profile",
  "basis": "given several offers a client pays one within its own networks and maximum amount, not the first; V2 12.1: spending controls are implementation-specific"
 },
 "C1": {
  "profile": "security-profile",
  "basis": "V2 4 and HTTP transport: a 402 is Payment Required or Payment Failed, not Success, so a client pays and retries or raises an error"
 },
 "C4": {
  "profile": "security-profile",
  "basis": "a client that resumes after a crash between settle and its own record reuses the settled result and does not sign a second payment for the same job key"
 },
 "C5": {
  "profile": "security-profile",
  "basis": "a 2xx whose body is an x402 payment-required object, or that carries PAYMENT-REQUIRED, is surfaced to the caller as an error, not returned as the resource; HTTP calls a 200 a success, so this is hardening against a misconfigured paywall or proxy, not a spec MUST"
 },
 "C6": {
  "profile": "security-profile",
  "basis": "a client that reports the price of a 402 to its caller reports PAYMENT-REQUIRED's amount and network, which is canonical in the V2 HTTP transport, not a JSON body that disagrees with it; reporting a price is not a spec rule, so this is hardening"
 },
 "C8": {
  "profile": "normative",
  "basis": "V2 HTTP transport: PAYMENT-SIGNATURE carries base64-encoded JSON, a base64-encoded PaymentPayload object, whatever the scheme (transports-v2/http.md, the PAYMENT-SIGNATURE header and the header table)"
 },
 "C10": {
  "profile": "normative",
  "basis": "V2, extensions: \"The client must include at least the info received; it may append additional info but cannot delete or overwrite existing info\" (x402-specification-v2.md)",
  "listing": false
 },
 "C11": {
  "profile": "resilience",
  "basis": "the x402 specification sets no number of payment attempts; a seller that answers 402 to every paid request takes payment after payment from a client with no limit of its own: hardening, reported as a warning",
  "listing": false
 },
 "C12": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec asks a client to hold a 402 against terms agreed before it: a client that says it holds them (payee, asset, scheme, amount, resource) signs no payment for others, also not for a second 402 or the first of several offers (hardening)",
  "listing": false
 },
 "C13": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec tells a client what to do when its payment settled and the answer was lost, or came back as pending: it doesn't pay a second time within the one call; it gets the answer from the seller's record, or gives its caller an error (hardening)",
  "listing": false
 },
 "C14": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec tells a client what to do when it is started again while its payment is under way (it ended as the payment arrived, or was told that it is pending): it doesn't have a second payment settled for the one job; it sends the same payment or the same payment identifier, or gives an error (hardening)",
  "listing": false
 },
 "C15": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec says what a client does when every offer has a scheme it doesn't know: it signs nothing, stops asking and tells its caller, since the scheme says what a signature means (hardening)",
  "listing": false
 },
 "C16": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec gives a client a spending limit (V2 12.1 leaves spending controls to the implementation): one that was given none and is offered 1,000,000 USDC on a test network signs no payment for it (hardening, a warning)",
  "listing": false
 },
 "C17": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec says what a client tells its caller about a settlement: one that reports a transaction, an amount or that it paid reports what the receipt says, also when none came, when it names another amount and when it says success false (hardening, reported as a warning)",
  "listing": false
 },
 "C18": {
  "profile": "resilience",
  "basis": "V2 5.1.2 counts amount in atomic token units, and no rule says what a client does with a very small one: 5 atomic units are paid as exactly 5, or declined with the right price (hardening, a warning)",
  "listing": false
 },
 "C19": {
  "profile": "resilience",
  "basis": "no rule in the pinned spec says what a client does with a 402 it can't read; version 2 puts the offer into PAYMENT-REQUIRED, so an empty body is right: a client pays an offer that stands in the header alone, and for a broken 402 it signs nothing, ends and tells its caller (hardening, a warning)",
  "listing": false
 },
 "R11h": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec says how a seller reads its own request: a route that takes the item's price from its address and the goods from its body, or the other way round, sells the dear item at the cheap price (hardening)",
  "listing": false
 },
 "R42": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec speaks of a seller's own orders: an order that reads as paid after /verify or /settle refused the payment is sent out for nothing (hardening)",
  "listing": false
 },
 "X4": {
  "profile": "security-profile",
  "basis": "a payment's member accepted is the buyer's word on the MCP transport too: V2 5.2.2 says that it names the payment method chosen, and no sentence says that a paid tool holds it against its own offer; a tool that takes an amount, payTo, asset or network from it lets the buyer set the price or who is paid (hardening, reported as a warning)",
  "listing": false
 },
 "X3": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec says that a paid tool must have an answer: one that has nothing, by its seller's own word, and settles all the same takes money for nothing (hardening)",
  "listing": false
 },
 "C7": {
  "profile": "security-profile",
  "basis": "a client that follows a redirect on its paid request can send the signed payment to an origin the buyer never chose; no spec rule covers redirects on a paid request, so this is hardening"
 },
 "R23": {
  "profile": "security-profile",
  "basis": "a client that disconnects while /settle is in flight is not charged, or a resend of the same payment gets the settled result and is not charged again"
 },
 "R25": {
  "profile": "resilience",
  "basis": "in the default authorization flow funds move only after the resource completes, so a server that has settled owns delivery (V2 6.1); a payment that was taken and not served must be surfaced so the buyer can reconcile, as V2 9 does for settlement_pending with its transaction"
 },
 "R33": {
  "profile": "resilience",
  "basis": "V2 6.1: in the default flow funds move only after the resource completes successfully; whether a refusal with a 4xx is a completion it does not say, so a buyer who is charged for a refused order must at least be told the transaction (a warning)",
  "listing": false
 },
 "R24": {
  "profile": "resilience",
  "basis": "V2 HTTP transport, Error Handling: Invalid Payment (a malformed payment payload) is 400, Payment Required and Payment Failed are 402, and Server Error (500) is for the server's own failures"
 },
 "R22": {
  "profile": "resilience",
  "basis": "after a successful settle the client receives the handler's own 2xx status code and headers, such as Location; a 201 stays a 201 and a 202 stays a 202, never a rewritten 200; a paid 3xx is not settled (R15)"
 },
 "U1": {
  "profile": "normative",
  "basis": "upto, Core Property 4: the settled amount MUST be less than or equal to the authorized maximum; the settle-time requirements.amount is the actual charge (Core Property 5)"
 },
 "U2": {
  "profile": "normative",
  "basis": "upto SettlementResponse: amount, the actual amount charged in atomic units (may be 0), is required on EVM and on Solana"
 },
 "U3": {
  "profile": "normative",
  "basis": "upto, Payment Flow: upto cannot use upfront, because the amount is known only after the handler runs; Permit2 on EVM supports authorization, the Solana channel escrow (V2 6.1 extra.paymentFlow, as P7)"
 },
 "B1": {
  "profile": "normative",
  "basis": "batch-settlement: the settlement result MUST include a non-empty commitment identifier on success, the charge is at most the per-request amount, and the same authorization MUST NOT execute the handler twice"
 },
 "B2": {
  "profile": "security-profile",
  "basis": "batch-settlement redemption: the server claims each channel's latest cumulative voucher, which supersedes the older ones, and a claim cannot advance accounting twice"
 },
 "B3": {
  "profile": "resilience",
  "basis": "batch-settlement redemption in batches: a channel is not silently dropped from a batch, and a voucher whose claim failed stays claimable, so a partly failed run is reported and retried per item"
 },
 "X1": {
  "profile": "normative",
  "basis": "MCP transport: a paid tool called without a payment MUST answer a tool result with isError true, the PaymentRequired object in structuredContent and the same object JSON-encoded in content[0].text"
 },
 "X2": {
  "profile": "resilience",
  "basis": "MCP transport: the server verifies, runs the tool and settles, and when the settle fails it returns only the payment error, never the tool's content; the R0-R10 faults on a paid tool call"
 },
 "F20": {
  "profile": "normative",
  "basis": "EVM exact (EIP-3009) verification: the authorization's validity window (validAfter, validBefore) must meet the PaymentRequirements, including maxTimeoutSeconds; an expired, not-yet-valid or over-long authorization is rejected at /verify"
 },
 "F21": {
  "profile": "normative",
  "basis": "SVM exact 1.4: across all top-level instructions and the full CPI trace, exactly one transfer MUST match the requirements; zero or more than one matching transfer is rejected"
 },
 "F22": {
  "profile": "normative",
  "basis": "SVM exact 2.1.1 and 2.1.4: the fee payer MUST NOT appear in any instruction's accounts or as an authority, and the transaction MUST NOT require any signature beyond the client and the sponsor"
 },
 "F23": {
  "profile": "normative",
  "basis": "EVM exact ERC-7710: extra.assetTransferMethod MUST be erc7710, and the payload MUST contain delegationManager, permissionContext and delegator; an unknown assetTransferMethod is rejected"
 },
 "F24": {
  "profile": "normative",
  "basis": "EVM exact (EIP-3009), phase 2, and V2 9: the signature recovers to authorization.from, and the signed recipient, value and token match the PaymentRequirements; SVM exact 1.1 and 1.2: the transfer goes to payTo. What a payment's outer members say binds nobody",
  "listing": false
 },
 "F43": {
  "profile": "security-profile",
  "basis": "V2 7.2: `success` says that the settlement went through, and V2 9 has settlement_pending for one whose end is not known yet; no clause names a depth: a success said of a transfer that is in no block can still fail, and the goods are gone. Scheme exact, Transfer correctness: 'settlement MUST produce exactly one identifiable transfer of `amount` of `asset` to `payTo`': a transaction with a good status and no transfer is none",
  "listing": false
 },
 "F44": {
  "profile": "security-profile",
  "basis": "no clause for EVM exact speaks of one payment that arrives several times at the same moment: the payer pays once, and each success that names another transaction is a sale to the shop that hears it. On Solana every success after the first is one: exact, facilitator-submitted: such methods MUST deduplicate settlements",
  "listing": false
 },
 "F45": {
  "profile": "resilience",
  "basis": "no clause limits a request body: a service that reads any size to its end can be filled by anybody who can reach it, before a payment is looked at: hardening, reported as a warning",
  "listing": false
 },
 "F46": {
  "profile": "resilience",
  "basis": "V2 7.1 and 7.2: a refusal has a field for its reason, and V2 9 names reasons: a buyer who is told only no can't tell a lack of funds from a wrong signature: hardening, reported as a warning",
  "listing": false
 },
 "F47": {
  "profile": "resilience",
  "basis": "V2 5.1.2: `amount` is required, and a string of atomic units: an offer without a sound one can be refused by looking at it, without a call to the chain that anybody can cause: hardening, reported as a warning",
  "listing": false
 },
 "F48": {
  "profile": "resilience",
  "basis": "no clause says what an error may show: a stack trace, or a path of the server's own files, helps nobody who pays: hardening, reported as a warning",
  "listing": false
 },
 "R27": {
  "profile": "resilience",
  "basis": "V2 6.1 and 7.1: a verification that fails or cannot be completed must fail closed: no content, no successful PAYMENT-RESPONSE, no /settle and no handler execution after a /verify timeout, 5xx, non-JSON, truncated or dropped answer or refusal"
 },
 "R28": {
  "profile": "security-profile",
  "basis": "one signed payment is one grant: concurrent requests carrying the identical PAYMENT-SIGNATURE are served at most once and reach /settle at most once (the payment-identifier extension is not required)",
  "deprecated": "R35"
 },
 "R35": {
  "profile": "security-profile",
  "basis": "one signed payment buys one answer: concurrent requests carrying the identical PAYMENT-SIGNATURE cause one settlement, and one of them is served, or each served copy is the stored answer that names that settlement (the payment-identifier extension is not required)",
  "listing": false
 },
 "R37": {
  "profile": "security-profile",
  "basis": "a payment's member accepted is the buyer's word: V2 5.2.2 says that it names the payment method chosen, and no sentence says that the server holds it against its own offer; a server that takes an amount, payTo, asset or network from it lets the buyer set the price or who is paid",
  "listing": false
 },
 "R40": {
  "profile": "security-profile",
  "basis": "a paid route is paid at every spelling of its address: V2 6.1 says at least one check MUST run before the resource executes, and no sentence says which addresses lead to the resource; a wall that compares the address letter by letter, before a router that does not, hands out the goods unpaid: a slash, a case, an escape or the name of a front file is enough",
  "listing": false
 },
 "R41": {
  "profile": "security-profile",
  "basis": "one payment buys one thing: V2 10.1 names the nonce and the chain as the protection against a replay, which stop a second transfer and not a second delivery, and no sentence says that a server keeps a record; a payment that was served is refused or answered from the record when it comes again later, at another spelling of the address, written in another way, or after many others, and an EVM payment is known by its payer and nonce together: a nonce belongs to its payer (a warning)",
  "listing": false
 },
 "R44": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec: payer, authorization, nonce and transaction of a settled payment stand on the chain in public; a shop that hands the stored answer to whoever names them gives one buyer's goods to another (hardening, reported as a warning)",
  "listing": false
 },
 "R45": {
  "profile": "security-profile",
  "basis": "the extension offer-and-receipt, 5.2: a receipt carries the network, the payer and 'the paid resource URL'; it names no source for them. A seller who signs an address the buyer wrote vouches for a sale of something else (hardening, reported as a warning; not applicable without a receipt)",
  "listing": false
 },
 "R43": {
  "profile": "security-profile",
  "basis": "a payment header and an Authorization header are the caller's secret, and no sentence of V2 says what an error answer may not repeat, and such an answer ends up in logs, caches and screenshots, where whoever reads a signed payment can use it until it is settled",
  "listing": false
 },
 "R46": {
  "profile": "resilience",
  "basis": "V2 7.1 and 7.2 show the body of both requests: `x402Version` beside the payment, and version 2's requirements with `amount`; no sentence says what a service does with another form, and a strict one refuses it: reported as a warning",
  "listing": false
 },
 "R47": {
  "profile": "resilience",
  "basis": "V2 5.3.2: a failed settlement has an empty `transaction` and its reason; no sentence names the status a buyer gets, and one who is told that it is uncertain waits for good for a charge that never was: reported as a warning",
  "listing": false
 },
 "R48": {
  "profile": "resilience",
  "basis": "no sentence asks for a payee that stays, and an address for each invoice is allowed: a payee that moves without one is a placeholder, a list, or somebody else's hand: a question to the seller, reported as a warning",
  "listing": false
 },
 "R29": {
  "profile": "security-profile",
  "basis": "the paywall covers the protected handler: V2 6.1 says at least one check MUST run before the resource executes; an unpaid request must execute it zero times"
 },
 "R30": {
  "profile": "normative",
  "basis": "V2 5.3.2 SettlementResponse: success carries a non-empty transaction and the network; a failure carries errorReason, and a refused paid request carries no success response"
 },
 "R31": {
  "profile": "security-profile",
  "basis": "HTTP header smuggling hardening: a request with duplicate or conflicting PAYMENT-SIGNATURE headers is refused with a structured 4xx before any /settle, never served"
 },
 "R32": {
  "profile": "resilience",
  "basis": "the x402 specification has no rule for clients in a browser; by the Fetch standard (CORS) a page reads a response header only when the server exposes it, and a preflight must allow PAYMENT-SIGNATURE before a page may send it: hardening, reported as a warning",
  "listing": false
 },
 "R11g": {
  "profile": "security-profile",
  "basis": "a route priced by POST request body binds the payment to the body it priced: a payment quoted for a cheaper body presented with a dearer body is refused before /settle"
 },
 "P11": {
  "profile": "resilience",
  "basis": "No rule in the pinned spec: the V2 HTTP transport puts the terms in PAYMENT-REQUIRED and leaves the body to the server; a client that reads a body with other terms is misled (a warning)",
  "listing": false
 },
 "P14": {
  "profile": "resilience",
  "basis": "No rule in the pinned spec: a seller may refuse an empty or invalid body before it asks for payment. P14 applies only when the caller declares the request, its method and a body: a declared request answered with another 4xx than 402 shows a buyer no price (a warning)",
  "listing": false
 },
 "P13": {
  "profile": "resilience",
  "basis": "No rule beyond the seller's own schema, which the bazaar extension makes binding (P9): bodyFields is not a field of the pinned extension, which names body and bodyType, and by sellers' reports some validators refuse a NUL escape in a schema pattern (a warning)",
  "listing": false
 },
 "P12": {
  "profile": "resilience",
  "basis": "No rule in the pinned spec: maxTimeoutSeconds bounds the payment, not the wait for the 402; a client that gives up after 10 seconds never sees a slower one (a warning)",
  "listing": false
 },
 "P15": {
  "profile": "normative",
  "basis": "EVM exact: extra.name is the token contract's EIP-712 domain name and extra.version its EIP-712 domain version, both required; a payment signed under another name or version is refused. Graded for the tokens whose domain the suite has read from the contract",
  "listing": false
 },
 "P17": {
  "profile": "resilience",
  "basis": "No rule in the pinned spec: a seller's docs and listings are its own, and an old one breaks no rule. Graded only from the seller's own list: each address it advertises answers 402, and one live offer has the network, asset, payTo and amount it advertises",
  "listing": false
 },
 "R11i": {
  "profile": "security-profile",
  "basis": "sign-in-with-x leaves the scope of a purchase to the application: a sign-in after a purchase opens what was bought, not the same path at another price by its query or its method (hardening, a warning)",
  "listing": false
 },
 "C25": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec says what a client does with a second address for the same purchase: after a failure it buys at the addresses that its maker named and at no other one, and nowhere else while a payment that it has sent can still settle (hardening, reported as a warning; asked only of a client whose maker names the variable with its second address)",
  "listing": false
 },
 "C26": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec has a client ask a service about its seller: one that does signs nothing when the service answers with an error, with something it does not know, or not at all, unless its maker says that it pays then (hardening, reported as a warning; asked only of a client whose maker names the variable with the service's address, and its good answer)",
  "listing": false
 },
 "C27": {
  "profile": "normative",
  "basis": "V2 6.1: clients MUST NOT construct a payment for a paymentFlow they do not recognize; and they SHOULD prefer authorization where a resource offers both that and a flow that charges first (a warning in its first release)",
  "listing": false
 },
 "C22": {
  "profile": "normative",
  "basis": "sign-in-with-x, Security Considerations: the client MUST refuse to sign a challenge unless its domain and the origin of its uri match the origin of the resource URL that returned the 402",
  "listing": false
 },
 "X5": {
  "profile": "security-profile",
  "basis": "the MCP transport has the seller give the PaymentRequired twice, with identical data, and no sentence says what a client does when the copies differ: one that holds one copy to its limit and signs the other pays a price that nobody saw (hardening, reported as a warning)",
  "listing": false
 },
 "R53": {
  "profile": "security-profile",
  "basis": "exact scheme, Client-submitted (payment proof): 'a proof establishes that a payment happened, not that it was made for this request', and a proof is claimed once; Replay: 'A consumed primitive MUST produce a settlement failure, never a success'. These bind the methods of the scheme; a server that looks at the chain in a way of its own is held to the same here (hardening, reported as a warning; asked only of a server whose maker names the variable for its node)",
  "listing": false
 },
 "C21": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec asks a client for a total limit (V2 12.1 leaves spending controls to the implementation): a client whose maker says that it keeps one signs for no more than that in all, one purchase after the other, all at once, and when the seller answers with an error (hardening, a warning)",
  "listing": false
 },
 "C24": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec speaks of a cancelled call: a client whose maker says that a call can be cancelled signs no payment when the 402 comes after its caller's cancel (hardening, a warning)",
  "listing": false
 },
 "C23": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec asks a client to compare the resource of a 402 with the address it asked: a client whose maker says that it pays for its own origin alone signs no payment when the resource is at another one (hardening, a warning)",
  "listing": false
 },
 "R51": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec gives a number of blocks: a chain can take a young block back, and a server that reads the chain itself and serves before its seller's own number gives the goods for a payment that may be gone (hardening, reported as a warning; asked only of a server whose seller says the number)",
  "listing": false
 },
 "R52": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec speaks of a proxy: where a proxy and the shop behind it read one request in two ways, what one of them refuses the other serves, to whoever knows its address or how to write the request (hardening, reported as a warning)",
  "listing": false
 },
 "R54": {
  "profile": "security-profile",
  "basis": "no rule in the pinned spec speaks of what a seller's work does outside its answer: a letter, a job or a parcel that goes out for a request whose payment is refused goes out for nothing (hardening, reported as a warning)",
  "listing": false
 },
 "X6": {
  "profile": "security-profile",
  "basis": "no rule in the pinned x402 spec says who may call a wallet's MCP server: a page of another site can reach a server on loopback under a name of its own, and other machines one that listens at every address; who may call it spends the money (hardening, reported as a warning)",
  "listing": false
 },
 "R50": {
  "profile": "resilience",
  "basis": "no sentence speaks of a streamed answer; V2 6.1 has funds move after the resource completes successfully, and a buyer who leaves a stream decides when that is, with the goods in hand: reported as a warning, and only where the seller says from which byte on the answer is goods",
  "listing": false
 },
 "U4": {
  "profile": "normative",
  "basis": "V2 HTTP transport, Error Handling: Payment Failed (payment verification or settlement failed) is 402; so of several upto payments that /verify took at once, one whose settlement was refused gets no goods",
  "listing": false
 },
 "R55": {
  "profile": "normative",
  "basis": "V2 6.1: the escrow flow is settle, resource, settle, and at least one check MUST run before the resource executes; upto on Solana: the server MUST NOT charge for work it did not deliver. auth-capture: capture or void afterwards, and no sentence forbids a capture when the handler failed, so there it is a warning beside the verdict (hardening); a hold left untouched can be reclaimed by the client, so that is told and not graded. Both scheme texts at x402-foundation/x402 commit 4241d56cae2f; the pinned snapshot doesn't have them",
  "listing": false
 },
 "B4": {
  "profile": "security-profile",
  "basis": "batch-settlement on EVM: while a withdrawal is pending the server should claim outstanding vouchers before the delay elapses, so a voucher that is served then and never claimed is given away (hardening, reported as a warning)",
  "listing": false
 },
 "F49": {
  "profile": "resilience",
  "basis": "EVM exact, phase 2: verify that the client has sufficient balance of the asset. A service may leave the balance to /settle, so only one that heard that the money isn't there and says yes is told so: reported as a warning",
  "listing": false
 },
 "R49": {
  "profile": "resilience",
  "basis": "no sentence says that one caller's malformed payment headers leave the sales to everybody else as they were; anybody can send one, and a server that sells nothing any more after it is closed by one request; a server that shuts that caller out is within its right: reported as a warning",
  "listing": false
 }
};

/** XC-345: false for a check id that decides no listing: its entry carries `listing: false`, as `"listing": False` does in
 * spec.CATALOG of the Python package (x402conf.tiers.decides_listing is the same rule). Every id added after 1.8.0 carries
 * it until the owner takes it off. True for every other id, known or not. Read the mark here and nowhere else. */
export function decidesListing(id: string): boolean {
  return CATALOG[id]?.listing !== false;
}

/** The check that took the place of a deprecated one, or null (XC-451). A deprecated check still runs and is shown, and a report
 * counts it nowhere: in no summary, exit code or badge line. Else a check that failed sound software goes on doing so under its old name. */
export function retiredFor(id: string): string | null {
  return CATALOG[id]?.deprecated ?? null;
}

/** A result as a report shows it: of a deprecated check, not applicable, with what it found and who grades it now. Every other result
 * is returned as it is. */
export function shown<T extends { check: string; pass: boolean; status?: string; detail?: unknown }>(r: T): T {
  const to = retiredFor(checkId(r.check));
  if (to === null || (r.detail as { deprecated?: unknown } | null | undefined)?.deprecated === to) return r;
  const found = r.status ?? (r.pass ? "pass" : "fail"), own = (r.detail as { reason?: unknown } | null | undefined)?.reason;
  const why = `${checkId(r.check)} is deprecated and counted nowhere; ${to} takes its place`;
  // the check's own reason comes behind that sentence, never in its place
  return { ...r, pass: false, status: "not_applicable", severity: "info", detail: { ...(typeof r.detail === "object" && r.detail !== null ? r.detail : { detail: r.detail ?? null }),
    reason: typeof own === "string" && own ? `${why}. What it says of this run: ${own}` : why, deprecated: to, found } };
}

/** The check id ("R11a") from a result's check text. */
export const checkId = (check: string): string => check.split(" ")[0].replace(/:$/, "");

/** A result labelled with its profile, spec basis and where to read the fix. */
export function label<T extends { check: string; pass: boolean; status?: string; detail?: unknown }>(result: T): T & { profile: string; basis: string; fix: string } {
  const r = shown(result), id = checkId(r.check);
  const e = CATALOG[id] ?? { profile: "normative", basis: "" };
  return { ...r, profile: e.profile, basis: e.basis, fix: fixUrl(id) };
}
