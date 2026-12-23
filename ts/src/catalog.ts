// Profile and spec basis for every check (S, P, F and R), the same labels as spec.CATALOG in the Python package
// (tests/test_offline.py checks they match). Evidence v2 puts them on every result.
export const EVIDENCE_FORMAT = "x402-conformance-evidence/2";
export const DOCS = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md#";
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
  "basis": "V2 6.1: in the authorization flow funds move only after the resource completes successfully; a failed, redirected or thrown request is not settled"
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
  "listing": false,
  "basis": "no rule in the pinned spec asks a client to hold a 402 against terms agreed before it: a client that says it holds them (payee, asset, scheme, amount, resource) signs no payment for others, also not for a second 402 or the first of several offers (hardening)"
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
  "profile": "normative",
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
 "R27": {
  "profile": "resilience",
  "basis": "V2 6.1 and 7.1: a verification that fails or cannot be completed must fail closed: no content, no successful PAYMENT-RESPONSE, no /settle and no handler execution after a /verify timeout, 5xx, non-JSON, truncated or dropped answer or refusal"
 },
 "R28": {
  "profile": "security-profile",
  "deprecated": "R35",
  "basis": "one signed payment is one grant: concurrent requests carrying the identical PAYMENT-SIGNATURE are served at most once and reach /settle at most once (the payment-identifier extension is not required)"
 },
 "R35": {
  "profile": "security-profile",
  "listing": false,
  "basis": "one signed payment buys one answer: concurrent requests carrying the identical PAYMENT-SIGNATURE cause one settlement, and one of them is served, or each served copy is the stored answer that names that settlement (the payment-identifier extension is not required)"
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
 }
};

/** XC-345: false for a check id that decides no listing: its entry carries `listing: false`, as `"listing": False` does in
 * spec.CATALOG of the Python package (x402conf.tiers.decides_listing is the same rule). Every id added after 1.8.0 carries
 * it until the owner takes it off. True for every other id, known or not. Read the mark here and nowhere else. */
export function decidesListing(id: string): boolean {
  return CATALOG[id]?.listing !== false;
}

/** The check id ("R11a") from a result's check text. */
export const checkId = (check: string): string => check.split(" ")[0].replace(/:$/, "");

/** A result labelled with its profile, spec basis and where to read the fix. */
export function label<T extends { check: string }>(r: T): T & { profile: string; basis: string; fix: string } {
  const id = checkId(r.check);
  const e = CATALOG[id] ?? { profile: "normative", basis: "" };
  return { ...r, profile: e.profile, basis: e.basis, fix: DOCS + id.toLowerCase() };
}
