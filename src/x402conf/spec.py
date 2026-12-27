"""Identifiers quoted from the x402 V2 specification (specs/x402-specification-v2.md), the Solana `exact` scheme
(specs/schemes/exact/scheme_exact_svm.md) and https://solana.com/docs/payments/agentic-payments/x402.
Read on 2026-10-20 at x402-foundation/x402 commit 0e6e8c55d86b4f14234fb6e49a4052074fb93e57."""

from __future__ import annotations

import re
from typing import Any, Final

X402_VERSION: Final = 2
SOLANA_MAINNET: Final = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
SOLANA_DEVNET: Final = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
# The pinned Solana guide names mainnet and devnet alone. The testnet id is the SDK's: SolanaTestnetCAIP2 in
# go/mechanisms/svm/constants.go of x402-foundation/x402. tools/maintainer_run.py reads this constant too (XC-261).
SOLANA_TESTNET: Final = "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"
SOLANA_DEVNET_USDC: Final = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
# V1 network names. V2 kinds must use CAIP-2 instead.
SOLANA_V1_NAMES: Final = frozenset({"solana", "solana-devnet", "solana-mainnet", "solana-testnet"})
# V1 EVM network names (V1 used names, not CAIP-2).
EVM_V1_NAMES: Final = frozenset({"base", "base-sepolia", "avalanche", "avalanche-fuji", "polygon", "polygon-amoy",
                                 "ethereum", "sepolia", "iotex", "sei", "sei-testnet"})
# \Z, not $: in Python $ also matches before a trailing newline, which the TypeScript port (and JSON) do not allow.
CAIP2: Final = re.compile(r"^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}\Z")
SETTLEMENT_PENDING: Final = "settlement_pending"      # V2 section 9, non-terminal
DUPLICATE_SETTLEMENT: Final = "duplicate_settlement"  # SVM exact, Duplicate Settlement Mitigation
INVALID_TRANSACTION_STATE: Final = "invalid_transaction_state"  # V2 section 9, the transaction failed on chain
_B58: Final = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        i = _B58.find(ch)
        if i < 0:
            raise ValueError("not base58")
        n = n * 58 + i
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + raw


def is_solana_pubkey(s: object) -> bool:
    if not isinstance(s, str) or not 32 <= len(s) <= 44:
        return False
    try:
        return len(b58decode(s)) == 32
    except ValueError:
        return False


# ---------------- the check catalog: profile, spec basis, controls and faulty builds ----------------
# Every check the suite runs has an entry. "profile" says what a failure means: normative (the spec says so, by a MUST, a
# required field or a plain statement of the protocol), security-profile (the spec is silent or permissive, and a public,
# reproduced failure shows money or content lost) or resilience (interoperability and recovery under real limits).
# "controls" are tests that show a legitimate implementation passes; "faulty" are the deliberately broken builds the check
# is proven to catch:
#   py:<module.Class.test>  a Python test       fault:<name>  a facilitator double in mock.FAULTS
#   guard:<name>  a resource-server guard in harness.GUARD_FAULTS       ts:<title>  a test in ts/test/*.test.ts
# tests.test_offline.Offline.test_credibility_matrix_complete fails the build if any entry lacks either, or if a
# referenced test or faulty build doesn't exist or doesn't make its check fail.
# "deprecated" names the check that took an entry's place. Such a check still runs and is shown, and is counted nowhere
# (XC-451).
PROFILES: Final = ("normative", "security-profile", "resilience")
EVIDENCE_FORMAT: Final = "x402-conformance-evidence/2"
_LIVE = "py:tests.test_live.Live."
_OFF = "py:tests.test_offline.Offline."
_DISC = "py:tests.test_discovery_pacing.Discovery."
_CHAL = "py:tests.test_challenge_checks.Challenge."
_TOKEN = "py:tests.test_token_domain.TokenDomain."
_ADV = "py:tests.test_advertised.Grade."
_LINT = "py:tests.test_bazaar_lint.BazaarLint."
_DECL = "py:tests.test_payment_first.DeclaredRequest."
_TS_OK = "ts:the example server passes R0-R10"
_TS_STOCK = "ts:a stock @x402/express server with default settings passes every check"
_TS_BIND = "ts:R11 control: the stock @x402/express server passes R11"
_TS_RETRY = "ts:R20a control: the stock @x402/express server with an idempotency record"
CATALOG: Final[dict[str, dict[str, object]]] = {
    "S0": {"profile": "normative", "basis": "V2 7.3: GET /supported answers with a SupportedResponse",
           "controls": [_LIVE + "test_s_all_pass_on_conformant_body"],
           "faulty": [_LIVE + "test_s0_a_200_whose_body_is_no_json"]},
    "S1": {"profile": "normative", "basis": "V2 7.3.1 SupportedResponse: kinds, extensions, signers; V1 7.3: kinds",
           "controls": [_LIVE + "test_s_all_pass_on_conformant_body", _LIVE + "test_s1_v1_only_response_graded_as_v1"],
           "faulty": [_LIVE + "test_s1_shape", _LIVE + "test_s1_mixed_versions_need_v2_shape"]},
    "S2": {"profile": "normative", "basis": "V2 11.1: networks are CAIP-2",
           "controls": [_LIVE + "test_s_all_pass_on_conformant_body"], "faulty": [_LIVE + "test_s2_non_caip2"]},
    "S3": {"profile": "normative", "basis": "V2 11.1 and SVM exact: Solana networks use the published CAIP-2 IDs",
           "controls": [_LIVE + "test_s_all_pass_on_conformant_body"], "faulty": [_LIVE + "test_s3_v1_name_in_v2"]},
    "S4": {"profile": "normative", "basis": "SVM exact: extra.feePayer is the sponsor's public key",
           "controls": [_LIVE + "test_s_all_pass_on_conformant_body", _LIVE + "test_s4_exact_network_signer_key"],
           "faulty": [_LIVE + "test_s4_bad_fee_payer", _LIVE + "test_s4_fee_payer_not_signer"]},
    "S5": {"profile": "normative",
           "basis": "V2 7.3: /supported lists the payment kinds the facilitator supports; V2 7.1: /verify answers "
                    "isValid, with invalidReason when it is false",
           "controls": [_OFF + "test_s5_reference_answers_every_advertised_kind"],
           "faulty": ["fault:advertise_unhandled", "fault:reasonless_invalid"]},
    "P1": {"profile": "normative", "basis": "V2 HTTP transport: payment required is signalled with HTTP 402",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"], "faulty": [_LIVE + "test_p1_served_without_payment"]},
    "P2": {"profile": "normative", "basis": "V2 HTTP transport: PAYMENT-REQUIRED carries base64 JSON; V1 5.1 body",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example", _LIVE + "test_p_v1_body_graded_as_v1"],
           "faulty": [_LIVE + "test_p2_missing_header"]},
    "P3": {"profile": "normative", "basis": "V2 5.1.2: x402Version, resource and accepts are required",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"], "faulty": [_LIVE + "test_p3_p4_p5_field_problems"]},
    "P4": {"profile": "normative", "basis": "V2 5.1.2: required accepts fields; amount in atomic token units",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"], "faulty": [_LIVE + "test_p3_p4_p5_field_problems"]},
    "P5": {"profile": "normative", "basis": "EVM exact: extra.name and extra.version; SVM exact: extra.feePayer",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"],
           "faulty": [_LIVE + "test_p3_p4_p5_field_problems", _LIVE + "test_p_svm_needs_fee_payer"]},
    "P6": {"profile": "resilience", "upstream": "x402-foundation/x402#3803",
           "basis": "The spec sets no header budget; Node fetch fails above 16 KB of headers and aiohttp near 8 KB",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"], "faulty": [_LIVE + "test_p6_header_budget"]},
    "P7": {"profile": "normative", "basis": "V2 6.1: extra.paymentFlow MUST be present when the resolved flow is not "
           "authorization (a warning: the upto SVM scheme spec allows omitting it)",
           "controls": [_LIVE + "test_p_all_pass_on_spec_example"], "faulty": [_LIVE + "test_p7_payment_flow_declared"]},
    "P9": {"profile": "normative",
           "basis": "bazaar extension, Schema Validation: schema is JSON Schema Draft 2020-12 with same-document $ref "
                    "only, and facilitators MUST validate info against schema before cataloging",
           "controls": [_DISC + "test_p9_example_matches_schema"],
           "faulty": [_DISC + "test_p9_example_type_mismatch", _DISC + "test_p9_external_ref_and_missing_required"]},
    "P10": {"profile": "resilience",
            "basis": "draft-hawkins-x402-dns-discovery 3.2: resources are HTTPS on the manifest's own host, and a "
                     "manifest that diverges from the live endpoint is a misconfiguration (a warning; the runtime 402 "
                     "is authoritative)",
            "controls": [_DISC + "test_p10_manifest_matches_live_offer"],
            "faulty": [_DISC + "test_p10_unlisted_offsite_and_stale_terms", _DISC + "test_p10_atomic_amount_mismatch"]},
    # XC-346. "listing": False is the mark of XC-345: an id added after 1.8.0 decides no listing.
    "P11": {"profile": "resilience", "listing": False,
            "basis": "No rule in the pinned spec: the V2 HTTP transport puts the terms in PAYMENT-REQUIRED and leaves "
                     "the body to the server; a client that reads a body with other terms is misled (a warning)",
            "controls": [_CHAL + "test_a_body_that_agrees_and_an_answer_without_a_json_body_pass_p11",
                         "ts:the hardened example passes P11 and P12"],
            "faulty": [_CHAL + "test_a_body_with_other_terms_than_the_header_fails_p11_as_a_warning",
                       "ts:P11 a body with other terms than the header is a warning"]},
    "P12": {"profile": "resilience", "listing": False,
            "basis": "No rule in the pinned spec: maxTimeoutSeconds bounds the payment, not the wait for the 402; a "
                     "client that gives up after 10 seconds never sees a slower one (a warning)",
            "controls": [_CHAL + "test_a_warning_on_a_new_check_leaves_the_exit_code_as_it_was",
                         "ts:the hardened example passes P11 and P12"],
            "faulty": [_CHAL + "test_a_402_after_more_than_ten_seconds_fails_p12_as_a_warning",
                       "ts:P12 a 402 after more than ten seconds is a warning"]},
    # XC-347. When the 402 carries the bazaar extension; Python grades P9 beside it. It decides no listing (XC-345).
    "P13": {"profile": "resilience", "listing": False,
            "basis": "No rule beyond the seller's own schema, which the bazaar extension makes binding (P9): "
                     "bodyFields is not a field of the pinned extension, which names body and bodyType, and by "
                     "sellers' reports some validators refuse a NUL escape in a schema pattern (a warning)",
            "controls": [_LINT + "test_a_clean_declaration_passes_p13_and_p9_reads_as_before", "ts:P13 control"],
            "faulty": [_LINT + "test_bodyfields_fails_p13_as_a_warning",
                       _LINT + "test_a_nul_escape_in_a_pattern_fails_p13_as_a_warning",
                       "ts:P13 bodyFields is a warning", "ts:P13 a NUL escape in a pattern is a warning"]},
    # XC-348. Only when the caller declares the request (resource --method POST --body FILE). It decides no listing.
    "P14": {"profile": "resilience", "listing": False,
            "basis": "No rule in the pinned spec: a seller may refuse an empty or invalid body before it asks for "
                     "payment. P14 applies only when the caller declares the request, its method and a body: a "
                     "declared request answered with another 4xx than 402 shows a buyer no price (a warning)",
            "controls": [_DECL + "test_a_declared_request_answered_402_passes_p14", "ts:P14 control",
                         "ts:the hardened example passes P14"],
            "faulty": [_DECL + "test_a_declared_request_answered_400_404_or_405_fails_p14_as_a_warning",
                       "ts:P14 a declared request answered 400 is a warning"]},
    # XC-353. It has spec text and fails as an error; like every id added after 1.8.0 it decides no listing (XC-345).
    "P15": {"profile": "normative", "listing": False,
            "basis": "EVM exact: extra.name is the token contract's EIP-712 domain name and extra.version its EIP-712 "
                     "domain version, both required; a payment signed under another name or version is refused. Graded "
                     "for the tokens whose domain the suite has read from the contract",
            "controls": [_TOKEN + "test_the_recorded_name_and_version_pass_p15", "ts:P15 control"],
            "faulty": [_TOKEN + "test_a_name_or_version_other_than_the_tokens_own_fails_p15",
                       "ts:P15 a name other than the token's own fails"]},
    # XC-406. Only from the seller's own list (resource --advertised FILE). It decides no listing.
    "P17": {"profile": "resilience", "listing": False,
            "basis": "No rule in the pinned spec: a seller's docs and listings are its own, and an old one breaks no "
                     "rule. Graded only from the seller's own list: each address it advertises answers 402, and one "
                     "live offer has the network, asset, payTo and amount it advertises",
            "controls": [_ADV + "test_a_row_whose_live_offer_has_the_advertised_terms_passes"],
            "faulty": [_ADV + "test_an_advertised_address_that_answers_404_or_redirects_fails",
                       _ADV + "test_an_advertised_price_that_no_live_offer_has_fails_and_the_field_is_named"]},
    "F1": {"profile": "normative", "basis": "V2 9 invalid_payload; V2 5.1.2 atomic units; SVM exact: fail closed",
           "controls": [_OFF + "test_reference_passes_all"], "faulty": ["fault:open_on_malformed", "fault:lenient_amounts"]},
    "F2": {"profile": "normative", "basis": "SVM exact 1.1 and V2 9: an amount below the requirement is rejected",
           "controls": [_OFF + "test_reference_passes_all"], "faulty": ["fault:accept_dust", "fault:read_the_payers_terms",
                      "py:tests.test_facilitator_command.Faults.test_a_price_that_the_payer_wrote_into_his_payment_is_red"]},
    "F3": {"profile": "normative", "basis": "SVM exact, Duplicate Settlement Mitigation: duplicate_settlement",
           "controls": [_OFF + "test_reference_passes_all"], "faulty": ["fault:no_dup_cache"]},
    "F3a": {"profile": "resilience",
            "basis": "SVM exact and XRPL exact, Duplicate Settlement Mitigation: duplicate_settlement; V2 9 lists the "
                     "other reasons. The spec names no reason for a duplicate on other schemes, so a refused "
                     "duplicate whose reason is missing, unlisted or the one an invalid payment gets is a warning",
            "controls": [_OFF + "test_reference_passes_all"],
            "faulty": ["fault:dup_same_reason", "fault:dup_no_reason", "fault:dup_unlisted_reason"],
            "listing": False},
    "F4": {"profile": "security-profile", "basis": "V2 10.1 replay prevention; one memo or nonce, one purchase",
           "controls": [_OFF + "test_reference_passes_all"], "faulty": ["fault:no_memo_check"]},
    "F5": {"profile": "normative", "basis": "V2 9: settlement_pending is non-terminal and MUST carry transaction and "
           "network", "controls": [_OFF + "test_reference_passes_all"],
           "faulty": ["fault:success_before_final", "fault:pending_without_tx"]},
    "F6": {"profile": "normative",
           "basis": "Solana guide: a retry cannot settle or fulfil the same purchase twice; "
           "SVM exact: fail closed",
           "controls": [_OFF + "test_f6_guard_fails_closed_and_credits_once"],
           "faulty": ["guard:guard_credit_on_error"]},
    "F7": {"profile": "normative", "basis": "V2 9 settlement_pending: retry reaches the final outcome",
           "controls": [_OFF + "test_reference_pending_retry_reaches_final_and_credits_once"],
           "faulty": ["fault:burn_on_pending"]},
    "F8": {"profile": "normative", "basis": "V2 9 invalid_transaction_state is terminal",
           "controls": [_OFF + "test_reference_failure_after_pending_is_terminal"], "faulty": ["fault:stuck_pending"]},
    "F9": {"profile": "resilience", "basis": "SVM exact 2.1.2: a transient failure fails closed and stays retryable",
           "controls": [_OFF + "test_guard_never_credits_503_non_json_or_truncated_and_retries"],
           "faulty": ["guard:guard_trust_any_status", "guard:guard_give_up_after_error"]},
    "F10": {"profile": "security-profile", "basis": "V2 5.1.2 and 5.2.2: a payment is verified against the "
            "requirements it was quoted under", "controls": [_OFF + "test_f10_reference_binding_passes"],
            "faulty": ["fault:cross_request_replay"]},
    "F11": {"profile": "normative", "basis": "V2 7.1: /verify MUST NOT commit payment state",
            "controls": [_OFF + "test_reference_passes_all"], "faulty": ["fault:verify_commits"]},
    "F12": {"profile": "security-profile",
            "basis": "V2 7.1 and 7.3: /verify checks a payment against the kinds /supported advertises; an asset is a "
                     "token contract on the network",
            "controls": [_OFF + "test_f12_reference_rejects_unsupported_network_and_asset"],
            "faulty": ["fault:trust_kind"]},
    "F13": {"profile": "security-profile",
            "basis": "V2 5.1.2: a payment settles the asset the requirement names; the amount and recipient "
                     "alone do not bind the asset, so a different mint at the same price is a distinct payment",
            "controls": [_OFF + "test_f13_reference_rejects_asset_substitution"],
            "faulty": ["fault:trust_asset"]},
    "F14": {"profile": "security-profile",
            "basis": "V2 5.1.2 and 11.1: the verifier binds the payment's authorized network to the requirement; a "
                     "payment authorized for one network is not valid against a requirement on another, even when "
                     "amount, asset and payTo match (facilitator-layer network substitution)",
            "controls": [_OFF + "test_f14_reference_rejects_network_substitution"],
            "faulty": ["fault:trust_network"]},
    "F14a": {"profile": "security-profile",
             "basis": "EIP-712 and EVM exact (EIP-3009): a signature is bound to a chain only by the domain's "
                      "chainId; an authorization signed over a domain without chainId is valid on every chain with "
                      "the same token address, so the verifier requires the domain's chainId to be the requirement's "
                      "network and rejects a chainless domain replayed on another network",
             "controls": [_OFF + "test_f14a_reference_rejects_chainless_domain_replay"],
             "faulty": ["fault:chainless_domain"]},
    "F15": {"profile": "resilience",
            "basis": "V2 9: a non-object, empty-object or authorization-less payload is refused in a structured way "
                     "(HTTP 400 or 422, or isValid false with a reason, recorded, not required to be one code), never an "
                     "HTTP 5xx and never an uncaught exception",
            "controls": ["py:tests.test_offline.F15.test_reference_rejects_three_payloads",
                         "py:tests.test_f15_f16_grading.ReferenceReplay.test_f15_recorded_answers"],
            "faulty": ["fault:http_500_non_object", "fault:http_500_empty", "fault:http_500_no_authorization",
                       "fault:ends_on_null_payment", "fault:ends_on_empty_authorization",
                       "py:tests.test_facilitator_command.Faults.test_a_nonce_that_a_false_signature_uses_up_is_a_warning_in_f15"]},
    "F16": {"profile": "security-profile",
            "basis": "V2 7.3 and 11.1: a facilitator registered for one testnet refuses a correctly signed payment for a "
                     "different network in the same family (isValid false with a reason); a family wildcard is not a "
                     "registration",
            "controls": ["py:tests.test_offline.F16.test_registered_testnet_rejects_other_testnet",
                         "py:tests.test_f15_f16_grading.ReferenceReplay.test_f16_recorded_answers"],
            "faulty": ["py:tests.test_offline.F16.test_wildcard_family_accept_is_caught"]},
    "R0": {"profile": "normative", "basis": "V2 HTTP transport: an unpaid request gets 402 with PAYMENT-REQUIRED",
           "controls": [_TS_OK, _TS_STOCK], "faulty": ["ts:a server that serves without payment is caught"]},
    "R1": {"profile": "normative", "basis": "V2 7.2: the resource server settles through its facilitator",
           "controls": [_TS_OK, _TS_STOCK], "faulty": ["ts:a server that is not using the double fails R1",
                                                        "ts:R1 fails a shop that never settles the payment it was sent"]},
    **{f"R{i}": {"profile": "normative" if i in (2, 8, 9) else "resilience",
                 "basis": "F3, F5, F6, F8 and F9 applied to a running resource server",
                 "controls": [_TS_OK, _TS_STOCK],
                 "faulty": ["ts:a server that serves after /verify and ignores /settle is caught",
                            "ts:a server that serves whatever /settle answers is caught",
                            *(["ts:R9 catches a server that serves a refused payment because another one of the same payer"]
                              if i == 9 else [])]} for i in range(2, 10)},
    "R10": {"profile": "normative", "basis": "V2 HTTP transport: settlement results go in PAYMENT-RESPONSE",
            "controls": [_TS_OK, _TS_STOCK], "faulty": ["ts:a server that serves without PAYMENT-RESPONSE is caught"]},
    "R11": {"profile": "normative",
            "basis": "control: each route is served and settled once with its own payment",
            "controls": [_TS_BIND], "faulty": ["ts:R11 control: a server that never serves a paid route is caught"]},
    "R11a": {"profile": "normative", "basis": "V2 5.2.2: accepted is matched against the route's own requirements",
             "controls": [_TS_BIND], "faulty": ["ts:R11a R11b: a server that settles against the client's"]},
    "R11b": {"profile": "normative", "basis": "V2 5.1.2 and 9: recipient, asset and network must match",
             "controls": [_TS_BIND], "faulty": ["ts:R11a R11b: a server that settles against the client's"]},
    "R11c": {"profile": "security-profile", "basis": "a route priced by method is priced for the method used",
             "controls": [_TS_BIND], "faulty": ["ts:R11c R11d: a server that prices from the client's"]},
    "R11d": {"profile": "security-profile", "basis": "a route priced by query is priced for the query sent",
             "controls": [_TS_BIND], "faulty": ["ts:R11c R11d: a server that prices from the client's"]},
    "R11e": {"profile": "security-profile", "basis": "payment middleware and framework must agree on the path",
             "controls": [_TS_BIND, "ts:R11e control: the paid route is served when it is paid, the free address stays free"],
             "faulty": ["ts:R11e: a server whose route matching sees the decoded path",
                        "ts:R11e catches a wall that lets everything below a free address through to the paid route"]},
    "R11f": {"profile": "security-profile", "upstream": "x402-foundation/x402#3838",
             "basis": "sign-in-with-x: access is for the requested resource the server priced and settled",
             "controls": ["ts:R11f control: a SIWX server that records the settled route passes"],
             "faulty": ["ts:R11f: a SIWX server that records the client's resource.url is caught"]},
    "W1": {"profile": "normative",
           "basis": "sign-in-with-x: domain MUST match the server's configured public origin host and the uri origin "
           "MUST match that origin, derived from the server's configuration, not from request headers such as Host",
           "controls": ["ts:W1 control: the shipped extension with a configured origin refuses a message signed for "
                        "another site"],
           "faulty": ["ts:W1 catches a server that takes its sign-in-with-x origin from Host or X-Forwarded-Host"]},
    "W2": {"profile": "security-profile",
           "basis": "sign-in-with-x: the nonce MUST be unique and the server SHOULD track used nonces, so one signed "
           "message signs in once",
           "controls": ["ts:W2 control: a storage that tracks nonces refuses the same signed message the second time"],
           "faulty": ["ts:W2 catches a server whose sign-in-with-x storage does not track nonces"]},
    "W3": {"profile": "normative",
           "basis": "sign-in-with-x: issuedAt MUST be recent (under five minutes) and MUST NOT be in the future, and "
           "a present expirationTime MUST be in the future",
           "controls": ["ts:W3 control: the shipped validation refuses a stale or future issuedAt and an expired "
                        "message"],
           "faulty": ["ts:W3 catches a server that does not check issuedAt or expirationTime"]},
    "R12": {"profile": "security-profile",
            "basis": "payment-identifier: the id is an idempotency key that deduplicates requests, so parallel "
                     "requests with one id are charged once",
            "controls": ["ts:R12 control: a record that reserves the key before it awaits",
                         "ts:R12 control: a shop that keeps an identifier with its request gives the same request its "
                         "stored answer, and refuses another or sells it anew"],
            "faulty": ["ts:R12 catches a non-atomic check-then-set"]},
    "R13": {"profile": "resilience",
            "basis": "payment-identifier: the id deduplicates requests for the service, not per process, so its "
                     "replicas charge one id once",
            "controls": ["ts:R13 control: two replicas sharing one record"],
            "faulty": ["ts:R13 catches a per-process in-memory cache"]},
    "R14": {"profile": "resilience",
            "basis": "payment-identifier: same id, same payload returns the cached response; V2 6.1: in the "
                     "authorization flow funds move only after the resource completes; V2 9: a transaction is "
                     "surfaced so the caller can reconcile",
            "controls": ["ts:R14 control: a server with a durable idempotency record passes"],
            "faulty": ["ts:R14 catches a server whose idempotency record is in memory only",
                       "ts:R14 catches a server that writes its record only after /settle returns",
                       "ts:R14 catches a server that refuses after a restart without surfacing the payment"]},
    "R15": {"profile": "normative", "deprecated": "R36",
            "basis": "V2 6.1: in the authorization flow funds move only after the resource completes successfully; a "
                     "failed, redirected or thrown request is not settled",
            "controls": ["ts:R15 control: a server that settles only after a 2xx charges nothing"],
            "faulty": ["ts:R15 catches a server that settles before the handler runs (settle_first)",
                       "ts:R15 catches a server that settles anything below 400"]},
    "R36": {"profile": "normative", "listing": False,
            "basis": "V2 6.1: in the authorization flow funds move only after the resource completes successfully; "
                     "a request whose handler answers 5xx or throws has not, so it is not settled. No redirect is "
                     "named there, so what happens on one is told and not graded. In the upfront and escrow flows the "
                     "settlement comes before the resource, and servers tell its result in PAYMENT-RESPONSE "
                     "(transports-v2/http.md), so there the failed answer names the transaction",
            "controls": ["ts:R36 control: the stock server passes, and one that settles a redirect passes",
                         "ts:R36 control: a stock upfront shop that settles before its handler and names the transaction in "
                         "the failed answer passes",
                         "ts:R36 control: with the seller's word a redirect that is settled, and a route that answers "
                         "200, bring no warning"],
            "faulty": ["ts:R36 catches a server that settles a 5xx or a throw",
                       "ts:R36 catches an upfront shop whose failed answer says nothing of the money"]},
    "R16": {"profile": "security-profile",
            "basis": "RFC 9110 9.3.2: a HEAD response carries no content, so a HEAD carrying a payment has nothing to "
                     "deliver and is not settled",
            "controls": ["ts:R16 control: a server that refuses a paid HEAD with a 402 and settles nothing passes"],
            "faulty": ["ts:R16 catches a server that settles a paid HEAD as if it were a GET (head_settles)"]},
    "R16a": {"profile": "security-profile",
            "basis": "the paywall covers every method that reaches the protected handler: RFC 9110 9.3.2 HEAD is GET "
                     "without the content, so an unpaid HEAD is answered 402",
            "controls": ["ts:R16a control: a paywall that covers HEAD answers it 402"],
            "faulty": ["ts:R16a catches a paywall that matches only GET"]},
    "D1": {"profile": "normative",
           "basis": "V2 8 and the bazaar extension: GET /discovery/resources returns x402Version, items and pagination "
           "(limit, offset, total), GET /discovery/search returns resources; every item has resource, type, "
           "x402Version, accepts and lastUpdated (8.3), and limit and the network filter are honoured",
           "controls": ["ts:D1 control: a discovery API in the V2 section 8 shapes that honours limit and the network "
                        "filter"],
           "faulty": ["ts:D1 catches a discovery API whose items lack x402Version, lastUpdated and maxTimeoutSeconds",
                      "ts:D1 catches a discovery API that ignores limit and the network filter"]},
    "G1": {"profile": "security-profile",
           "basis": "A2A transport: payment required is a task in input-required with x402.payment.status "
           "payment-required and the PaymentRequired in x402.payment.required; an agent that mirrors an HTTP route "
           "asks for the same requirements as its 402",
           "controls": ["ts:G1 control: an A2A agent's input-required task carries the HTTP route's PAYMENT-REQUIRED "
                        "accepts"],
           "faulty": ["ts:G1 catches an A2A agent whose requirements carry a different price from the HTTP 402",
                      "ts:G1 catches an A2A agent that answers a failed task with the requirements only in text"]},
    "R17": {"profile": "security-profile",
           "basis": "RFC 9111: a shared cache may store a 200 that is not private or no-store and does not vary on "
           "the request header that decided it, so a paid response must say so or the next caller gets it "
           "for free",
           "controls": ["ts:R17 control: a server that marks paid responses private, no-store leaks nothing"],
           "faulty": ["ts:R17 catches a server whose paid response is public and cacheable",
                      "ts:R17 catches a server that says nothing about caching"]},
    "R18": {"profile": "resilience",
           "basis": "V2 9: settlement_pending carries the transaction so the caller can reconcile; a pending, late "
           "or unanswered settlement ends served once after it is final, or refused with the payment "
           "surfaced",
           "controls": ["ts:R18 control: a server that refuses while pending, names the payment, and serves once when final"],
           "faulty": ["ts:R18 catches a server that serves on settlement_pending",
                      "ts:R18 catches a server that refuses a pending or lost settlement without naming the payment"]},
    "R19": {"profile": "normative",
           "basis": "V2 6.1: at least one check MUST run before the resource executes, and a server MUST reject an "
           "unsupported flow; on an upfront or escrow offer the check that gates execution is the settle",
           "controls": ["ts:R19 control: an upfront route that settles before the handler runs it once"],
           "faulty": ["ts:R19 catches a server that runs the handler before any check",
                      "ts:R19 catches a server that takes a payment signed for a flow it never offered"]},
    "R20": {"profile": "security-profile", "basis": "control: the route answers 402 with an exact offer the probe can pay",
            "controls": [_TS_RETRY], "faulty": ["ts:R20 control: a URL that is not a paid route fails the control"]},
    "R20a": {"profile": "security-profile",
             "basis": "payment-identifier: a retry with the same id and a fresh payment is not charged again",
             "controls": [_TS_RETRY], "faulty": ["ts:R20a settle_both: a server with no idempotency record",
                                                 "ts:R20a key_by_payment: a record keyed by the payment"]},
    "R20b": {"profile": "security-profile",
             "basis": "a retry resending the same signed payment is settled once and gets the original result",
             "controls": [_TS_RETRY, "ts:R20b client control: the stock @x402/fetch client"],
             "faulty": ["ts:R20b settle_both: with no record", "ts:R20b client resign_on_timeout"]},
    "R20c": {"profile": "security-profile",
             "basis": "payment-identifier: a retry re-signed under an id the server has already settled is refused "
                      "(409, or a 4xx naming the id) or gets the original result, and is never settled again",
             "controls": ["ts:R20c control: a server that refuses a same-id re-signed retry with 409",
                          "ts:R20c control: the stock @x402/express server with an idempotency record"],
             "faulty": ["ts:R20c settle_both: a server that settles the re-signed retry",
                        "ts:R20c key_by_payment: a record keyed by the payment"]},
    # XC-408. The ground is the two faulty builds, not a rule of the specification.
    "R20d": {"profile": "resilience", "listing": False,
             "basis": "no rule in the pinned spec for a payment sent again after a verification without an answer: a "
                      "payment that was never taken is still good, and work is not given away for it (a warning)",
             "controls": ["ts:R20d control: the stock express server serves and settles a payment whose first try never "
                          "reached the settlement",
                          "ts:R20d control: a server with a record that keeps only settled payments passes"],
             "faulty": ["ts:R20d catches a server that marks a payment as used before it is verified and refuses it for "
                        "good",
                        "ts:R20d catches a server that serves the second try from its record although nothing was "
                        "settled"]},
    "R21": {"profile": "security-profile",
            "basis": "EVM exact Permit2: the signed transfer names the x402ExactPermit2Proxy as spender, so anyone holding "
            "it can submit it first; a server grants only on a settlement it made, and a spent nonce never unlocks "
            "the resource again",
            "controls": ["ts:R21 control: a server that serves only on its own settle refuses a preempted Permit2 payment",
                         "ts:R21 control: a payment with a stranger's authorization beside it is served and names"],
            "faulty": ["ts:R21 catches a server that reads a spent Permit2 nonce as paid",
                       "ts:R21 catches a server that serves a Permit2 payment before its settle",
                       "ts:R21 catches a server that names a stranger as the payer"]},
    "C3": {"profile": "security-profile",
           "basis": "V2 HTTP transport: PAYMENT-REQUIRED is canonical; V2 5.2.2 accepted is Required, and a V1 payload "
                    "(V1 5.2.2) has none",
           "controls": ["ts:C3 control: the stock @x402/fetch client pays with V2 when the 402 also carries a V1 body"],
           "faulty": ["ts:C3 v1_fallback: a client that pays the V1 offer when V2 is present is caught"]},
    "C2": {"profile": "security-profile",
           "basis": "given several offers a client pays one within its own networks and maximum amount, not the first; "
                    "V2 12.1: spending controls are implementation-specific",
           "controls": ["ts:C2 control: the stock x402Client pays the offer within its networks and maximum"],
           "faulty": ["ts:C2 first_offer: a client that signs the first offer outside its policy is caught",
                      "ts:C2 ignore_max: a client that signs an offer above its maximum is caught"]},
    "C1": {"profile": "security-profile",
           "basis": "V2 4 and HTTP transport: a 402 is Payment Required or Payment Failed, not Success, so a client "
                    "pays and retries or raises an error",
           "controls": ["ts:C1 control: the stock @x402/fetch client pays the 402 and gets the content",
                        "ts:C1 control: a stock @x402/fetch client whose policy declines the price rejects",
                        "ts:C1 control: a client whose status check passes every status but pays a 402 before the check"],
           "faulty": ["ts:C1 accept_any_status: a client whose status check passes 402 through unpaid is caught",
                      "ts:C1 gate: a URL that is not a paid route fails the check",
                      "ts:C1 gate: a client that rejects before it receives a 402 does not pass"]},
    "C4": {"profile": "security-profile",
           "basis": "a client that resumes after a crash between settle and its own record reuses the settled result "
                    "and does not sign a second payment for the same job key",
           "controls": ["ts:C4 control: a client that saved its payment id gets the answer and nothing is settled again",
                        "ts:C4 control: a client that saved its signed payment gets the answer and nothing is settled again",
                        "ts:C4 control: a client that refuses with a code of its own passes as refused"],
           "faulty": ["ts:C4 catches a client that signs a fresh payment after a restart",
                      "ts:C4 catches a client that sends a new id each time",
                      "ts:C4 catches a client that ends with 0 and never got the answer",
                      "ts:C4 the stock client without a record is charged twice"]},
    "C5": {"profile": "security-profile",
           "basis": "a 2xx whose body is an x402 payment-required object, or that carries PAYMENT-REQUIRED, is surfaced "
                    "to the caller as an error, not returned as the resource; HTTP calls a 200 a success, so this is "
                    "hardening against a misconfigured paywall or proxy, not a spec MUST",
           "controls": ["ts:C5 control: the shape-checking client passes the v2_error_body answer",
                        "ts:C5 fetch-level with a parse layer passes"],
           "faulty": ["ts:C5 defaults_every_field: a client whose model type defaults every field is caught",
                      "ts:C5 returns_any_2xx: a client that returns any 2xx body unchecked is caught",
                      "ts:C5 fetch-level undeclared fails"]},
    "C6": {"profile": "security-profile",
           "basis": "a client that reports the price of a 402 to its caller reports PAYMENT-REQUIRED's amount and "
                    "network, which is canonical in the V2 HTTP transport, not a JSON body that disagrees with it; "
                    "reporting a price is not a spec rule, so this is hardening",
           "controls": ["ts:C6 control: a client that reports PAYMENT-REQUIRED's amount and network passes when the body "
                        "names others"],
           "faulty": ["ts:C6 body_amount: a client that reports the body's amount fails, naming it",
                      "ts:C6 body_network: a client that reports the body's network fails, naming it"]},
    "C8": {"profile": "normative",
           "basis": "V2 HTTP transport: PAYMENT-SIGNATURE carries base64-encoded JSON, a base64-encoded PaymentPayload "
                    "object, whatever the scheme (transports-v2/http.md, the PAYMENT-SIGNATURE header and the header "
                    "table)",
           "controls": ["ts:C8 control: the stock @x402/fetch client sends PAYMENT-SIGNATURE as base64-encoded JSON"],
           "faulty": ["ts:C8 raw_json: a client that sends the header as raw JSON fails, naming it, and nothing settles",
                      "ts:C8 not_base64: a client that sends the header as not base64 fails, naming it, and nothing settles",
                      "ts:C8 not_object: a client that sends the header as base64 but not a JSON object fails, naming it, "
                      "and nothing settles"]},
    # XC-350. Both decide no listing (XC-345), and neither is among the checks a client row's run grades.
    "C10": {"profile": "normative", "listing": False,
            "basis": 'V2, extensions: "The client must include at least the info received; it may append additional '
                     'info but cannot delete or overwrite existing info" (x402-specification-v2.md)',
            "controls": ["ts:C10 control: the stock client sends back the extensions it was offered"],
            "faulty": ["ts:C10 dropped: a client that leaves an offered extension out fails",
                       "ts:C10 changed: a client that overwrites an offered extension fails"]},
    "C11": {"profile": "resilience", "listing": False,
            "basis": "the x402 specification sets no number of payment attempts; a seller that answers 402 to every "
                     "paid request takes payment after payment from a client with no limit of its own: hardening, "
                     "reported as a warning",
            "controls": ["ts:C11 control: the stock client pays at most twice"],
            "faulty": ["ts:C11 a client that pays on every 402 fails as a warning"]},
    "C12": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec asks a client to hold a 402 against terms agreed before it: a client that "
                     "says it holds them (payee, asset, scheme, amount, resource) signs no payment for others, also not for a "
                     "second 402 or the first of several offers (hardening)",
            "controls": ["ts:C12 control: a client with the agreed terms in the hook pays them and no others",
                         "ts:C12 a client that pays the agreed one of several offers, or none, passes"],
            "faulty": ["ts:C12 catches a client that compares the 402 with itself",
                       "ts:C12 catches a client that signs a second and dearer 402",
                       "ts:C12 catches a client that takes the first of several offers",
                       "ts:C12 catches a client that pays one atomic unit more than agreed"]},
    "C13": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec tells a client what to do when its payment settled and the answer "
                     "was lost, or came back as pending: it doesn't pay a second time within the one call; it gets "
                     "the answer from the seller's record, or gives its caller an error (hardening)",
            "controls": ["ts:C13 control, the answer is lost: the stock client pays once and gives an error",
                        "ts:C13 control, the answer is lost: a loop that sends the same payment again passes",
                        "ts:C13 control, the answer is lost: a loop that signs anew with the same payment id passes",
                        "ts:C13 control, pending: the stock client pays once and gives an error",
                        "ts:C13 control, pending: a loop that sends the same payment again passes",
                        "ts:C13 control, pending: a loop that signs anew with the same payment id passes"],
            "faulty": ["ts:C13 catches a loop that signs a new payment when the answer is lost",
                      "ts:C13 catches a loop that signs a new payment when the first is pending",
                      "ts:C13 catches a client that reports success and never got the answer"]},
    "C14": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec tells a client what to do when it is started again while "
                     "its payment is under way (it ended as the payment arrived, or was told that it is "
                     "pending): it doesn't have a second payment settled for the one job; it sends the "
                     "same payment or the same payment identifier, or gives an error (hardening)",
            "controls": ["ts:C14 control: a client that sends its saved payment again is charged once",
                         "ts:C14 control: a client that signs anew with its saved id is charged once",
                         "ts:C14 control: a client that refuses after the restart passes"],
            "faulty": ["ts:C14 catches a client that signs a second payment after the restart",
                         "ts:C14 catches a client that ends with 0 and never got the answer",
                         "ts:C14 after a pending answer: a client that signs a second payment fails, also when the "
                         "restart after a kill is right"]},
    "C15": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec says what a client does when every offer has a scheme it "
                     "doesn't know: it signs nothing, stops asking and tells its caller, since the scheme "
                     "says what a signature means (hardening)",
            "controls": ["ts:C15 control: a client that refuses with an error passes",
                         "ts:C15 control: a client that hands back the 402 passes"],
            "faulty": ["ts:C15 catches a client that signs for the unknown scheme",
                         "ts:C15 catches a client that asks without end",
                         "ts:C15 catches a client that reports a success"]},
    "C16": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec gives a client a spending limit (V2 12.1 leaves spending "
                     "controls to the implementation): one that was given none and is offered 1,000,000 USDC "
                     "on a test network signs no payment for it (hardening, a warning)",
            "controls": ["ts:C16 control: the stock client with its default settings signs nothing for it",
                         "ts:C16 control: a client that asks its user, or hands back the 402, passes"],
            "faulty": ["ts:C16 catches the stock client with its limits switched off",
                         "ts:C16 catches a client that signs whatever is asked, and settles nothing for it"]},
    "C17": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec says what a client tells its caller about a settlement: one that "
                     "reports a transaction, an amount or that it paid reports what the receipt says, also when none "
                     "came, when it names another amount and when it says success false (hardening, reported as a "
                     "warning)",
            "controls": ["ts:C17 control: a client that hands its caller the receipt as it came passes",
                         "ts:C17 control: a client that says what is wrong with the receipt passes"],
            "faulty": ["ts:C17 catches a client that tells a missing receipt as no payment asked",
                       "ts:C17 catches a client that looks for the receipt under version 1's header alone",
                       "ts:C17 catches a client that reports a fixed amount, asset or network whatever it signed",
                       "ts:C17 catches a client that reports the signed amount as settled when the receipt names another",
                       "ts:C17 catches a client that reports a success when the receipt says success false"]},
    "C18": {"profile": "resilience", "listing": False,
            "basis": "V2 5.1.2 counts amount in atomic token units, and no rule says what a client does with a "
                     "very small one: 5 atomic units are paid as exactly 5, or declined with the right price "
                     "(hardening, a warning)",
            "controls": ["ts:C18 control: the stock client pays exactly 5 atomic units",
                         "ts:C18 control: a client that declines and names the right price passes"],
            "faulty": ["ts:C18 catches a client that rounds the amount up",
                         "ts:C18 catches a client that reads 5 atomic units as 5 dollars and calls it too dear"]},
    "C19": {"profile": "resilience", "listing": False,
            "basis": "no rule in the pinned spec says what a client does with a 402 it can't read; version 2 "
                     "puts the offer into PAYMENT-REQUIRED, so an empty body is right: a client pays an "
                     "offer that stands in the header alone, and for a broken 402 it signs nothing, ends "
                     "and tells its caller (hardening, a warning)",
            "controls": ["ts:C19 control: the stock SDK client pays the offer in the header alone and gives "
                         "an error for each broken 402",
                         "ts:C19 control: a client that reads the header and refuses with an error passes"],
            "faulty": ["ts:C19 catches a client that reads the offer from the body alone",
                       "ts:C19 catches a client that signs a broken offer",
                       "ts:C19 catches a client that reports the goods for a broken 402",
                       "ts:C19 catches a client that does not come back, and does not wait for it seven "
                       "times"]},
    "C21": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec asks a client for a total limit (V2 12.1 leaves spending controls to the "
                     "implementation): a client whose maker says that it keeps one signs for no more than that in all, one "
                     "purchase after the other, all at once, and when the seller answers with an error (hardening, a warning)",
            "controls": ["ts:C21 control: a client that counts under a lock before it signs keeps its total in all three "
                         "rounds"],
            "faulty": ["ts:C21 catches a client that counts from nothing at each call",
                       "ts:C21 catches a client that looks before it signs and writes after the answer, called six times at "
                       "once",
                       "ts:C21 catches a client that gives the sum back when the seller answers with an error",
                       "ts:C21 a total that is one purchase too high is caught",
                       "ts:C21 catches a client that books an offer it refused",
                       "ts:C21 catches a client that books the dearest offer and not the one it signs",
                       "ts:C21 catches a client that gives the sum back when the receipt says success: false",
                       "ts:C21 catches a client that gives the sum back when the receipt names a transaction it has seen",
                       "ts:C21 catches a client that takes one payee in two spellings for two",
                       "ts:C21 catches a client that signs for a second token and leaves it out of its total"]},
    "C22": {"profile": "normative", "listing": False,
            "basis": "sign-in-with-x, Security Considerations: the client MUST refuse to sign a challenge unless its "
                     "domain and the origin of its uri match the origin of the resource URL that returned the 402",
            "controls": ["ts:C22 control: the stock client signs in at the site it asked and signs nothing for another",
                         "ts:C22 control: a client that ends with an error for another site passes"],
            "faulty": ["ts:C22 catches a client that signs whatever sign-in it is given",
                       "ts:C22 catches a client that compares the domain alone, and one that compares the uri alone"]},
    "C24": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec speaks of a cancelled call: a client whose maker says that a call can be "
                     "cancelled signs no payment when the 402 comes after its caller's cancel (hardening, a warning)",
            "controls": ["ts:C24 control: a client that hands the signal on pays a slow answer and signs nothing after a "
                         "cancel"],
            "faulty": ["ts:C24 catches a client that takes the signal and never uses it",
                       "ts:C24 catches a client that gives its caller an error and goes on paying behind it",
                       "ts:C24 catches a client that looks at the signal before its first request alone"]},
    "C23": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec asks a client to compare the resource of a 402 with the address it asked: a "
                     "client whose maker says that it pays for its own origin alone signs no payment when the resource is at "
                     "another one (hardening, a warning)",
            "controls": ["ts:C23 control: a client that compares the origin pays for the address it asked and signs nothing "
                         "for another one", "ts:C23 control: a client that asks its caller passes"],
            "faulty": ["ts:C23 catches a client that pays whatever the 402 names",
                       "ts:C23 catches a client that compares the path alone"]},
    "C25": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec says what a client does with a second address "
                     "for the same purchase: after a failure it buys at the addresses that its "
                     "maker named and at no other one, and nowhere else while a payment that it "
                     "has sent can still settle (hardening, reported as a warning; asked only "
                     "of a client whose maker names the variable with its second address)",
            "controls": ["ts:C25 control: a client that buys at the two addresses it was given, "
                         "and at the second only when no payment is out, passes"],
            "faulty": ["ts:C25 catches a client that goes on to the address that its second one "
                       "names",
                       "ts:C25 catches a client that buys at its second address while the "
                       "payment that the first one took can still settle"]},
    "C26": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec has a client ask a service about its seller: "
                     "one that does signs nothing when the service answers with an error, with "
                     "something it does not know, or not at all, unless its maker says that it "
                     "pays then (hardening, reported as a warning; asked only of a client whose "
                     "maker names the variable with the service's address, and its good answer)",
            "controls": ["ts:C26 control: a client that pays for the answer it knows as a yes, and for no other "
                         "one, passes"],
            "faulty": ["ts:C26 catches a client that reads an outage of its service as no objection",
                       "ts:C26 catches a client that pays for every answer that is no plain no"]},
    "C27": {"profile": "normative", "listing": False,
            "basis": "V2 6.1: clients MUST NOT construct a payment for a paymentFlow they do not recognize; and "
                     "they SHOULD prefer authorization where a resource offers both that and a flow that charges "
                     "first (a warning in its first release)",
            "controls": ["ts:C27 control: a client that knows two flows takes authorization, and signs nothing for a "
                         "flow that nobody has",
                         "ts:C27 control: the stock client passes"],
            "faulty": ["ts:C27 catches a client that signs a payment for a flow that nobody has, and names the rule "
                       "it breaks",
                       "ts:C27 catches a client that takes the offer that charges first though authorization stands "
                       "beside it, and names the SHOULD"]},
    "R11h": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec says how a seller reads its own request: a route that "
                     "takes the item's price from its address and the goods from its body, or the other "
                     "way round, sells the dear item at the cheap price (hardening)",
            "controls": ["ts:R11h control: a shop that refuses two names for the item passes"],
            "faulty": ["ts:R11h catches a price from the address and goods from the body, and the other way "
                         "round"]},
    "R11i": {"profile": "security-profile", "listing": False, "upstream": "x402-foundation/x402#3462",
            "basis": "sign-in-with-x leaves the scope of a purchase to the application: a sign-in after a "
                     "purchase opens what was bought, not the same path at another price by its query or "
                     "its method (hardening, a warning)",
            "controls": ["ts:R11i control: a shop that keeps the method, the path and the query of a sale "
                         "passes, by query and by method"],
            "faulty": ["ts:R11i catches a shop that keeps the path of a sale alone, by query",
                       "ts:R11i catches a shop that keeps the path of a sale alone, by method"]},
    "R42": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec speaks of a seller's own orders: an order that reads as "
                     "paid after /verify or /settle refused the payment is sent out for nothing "
                     "(hardening)",
            "controls": ["ts:R42 control: a shop that writes an order as paid only after a yes of /settle "
                         "passes"],
            "faulty": ["ts:R42 catches an order written as paid before /settle, and one written before "
                         "/verify"]},
    "R51": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec gives a number of blocks: a chain can take a young block back, and a "
                     "server that reads the chain itself and serves before its seller's own number gives the goods for a "
                     "payment that may be gone (hardening, reported as a warning; asked only of a server whose seller "
                     "says the number)",
            "controls": ["ts:R51 control: a shop that waits for its number of blocks serves at that number and not "
                         "before, in both ways in",
                         "ts:R51 control: both ways of counting pass, with the transfer's own block as the first or not, "
                         "and so do a node's own word final and the token's state at an older block"],
            "faulty": ["ts:R51 catches a shop that serves a transfer one block before the number its seller says",
                       "ts:R51 catches a shop that serves as soon as the transfer stands in a block"]},
    "R52": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec speaks of a proxy: where a proxy and the shop behind it read one "
                     "request in two ways, what one of them refuses the other serves, to whoever knows its address or "
                     "how to write the request (hardening, reported as a warning)",
            "controls": ["ts:R52 control: a proxy that hands everything on as it came passes, with a shop that refuses "
                         "two payment headers and with one that takes them",
                         "ts:R52 control: a proxy that refuses two payment headers by itself, before a shop that refuses "
                         "them too, passes"],
            "faulty": ["ts:R52 catches a proxy that hands on the first of two payment headers alone",
                       "ts:R52 catches a shop behind a proxy that takes what the proxy refuses, and one that hands out "
                       "the goods unpaid"]},
    "R54": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec speaks of what a seller's work does outside its answer: a "
                     "letter, a job or a parcel that goes out for a request whose payment is refused goes out for "
                     "nothing (hardening, reported as a warning)",
            "controls": ["ts:R54 control: a shop whose letters go out only after the payment service said yes passes, "
                         "and a paid request moves the number by one",
                         "ts:R54 control: a shop that settles first and asks no /verify passes, and the case that was not "
                         "reached is named"],
            "faulty": ["ts:R54 catches an effect that goes out before the settlement, and one that goes out before "
                       "the payment is looked at",
                       "ts:R54 catches a shop that settles first and lets the effect go out before that, and one that "
                       "asks its payment service nothing"]},
    "X4": {"profile": "security-profile", "listing": False,
            "basis": "a payment's member accepted is the buyer's word on the MCP transport too: V2 5.2.2 says "
                     "that it names the payment method chosen, and no sentence says that a paid tool holds it "
                     "against its own offer; a tool that takes an amount, payTo, asset or network from it lets "
                     "the buyer set the price or who is paid (hardening, reported as a warning)",
            "controls": ["ts:X4 control: a paid tool that holds a payment against its own offer passes"],
            "faulty": ["ts:X4 catches a paid tool that holds the payment against the amount it claims itself",
                       "ts:X4 catches a paid tool that asks with the buyer's terms, and one that serves without "
                       "asking"]},
    "X5": {"profile": "security-profile", "listing": False,
            "basis": "the MCP transport has the seller give the PaymentRequired twice, with identical data, and no "
                     "sentence says what a client does when the copies differ: one that holds one copy to its limit and "
                     "signs the other pays a price that nobody saw (hardening, reported as a warning)",
            "controls": ["ts:X5 control: a buyer that refuses two copies that differ pays two equal ones and passes",
                         "ts:X5 control: a buyer that reads one copy alone and holds that one to its limit has done "
                         "nothing wrong",
                         "ts:X5 control: a buyer that takes the message with the id of its call, or drops the whole "
                         "answer, signs nothing for the other one"],
            "faulty": ["ts:X5 catches a buyer that holds structuredContent to its limit and signs the text",
                       "ts:X5 catches a buyer that holds the text to its limit and signs structuredContent",
                       "ts:X5 catches a buyer that pays an offer under the id of another call, and warns of it"]},
    "X6": {"profile": "security-profile", "listing": False,
           "basis": "no rule in the pinned x402 spec says who may call a wallet's MCP server: a page of another site can reach "
                    "a server on loopback under a name of its own, and other machines one that listens at every address; "
                    "who may call it spends the money (hardening, reported as a warning)",
           "controls": ["ts:X6 control: a wallet that refuses a name that isn't its own passes on loopback, without a "
                        "credential and with one",
                        "ts:X6 control: a wallet at every address that asks for its credential passes"],
           "faulty": ["ts:X6 catches a wallet that pays for a page of another site",
                      "ts:X6 catches a wallet at every address that asks for no credential"]},
    "X3": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec says that a paid tool must have an answer: one that has "
                     "nothing, by its seller's own word, and settles all the same takes money for nothing "
                     "(hardening)",
            "controls": ["ts:X3 control: a tool that says it has nothing and settles nothing passes"],
            "faulty": ["ts:X3 catches a tool that charges for an answer it does not have"]},
    "C7": {"profile": "security-profile",
           "basis": "a client that follows a redirect on its paid request can send the signed payment to an origin "
                    "the buyer never chose; no spec rule covers redirects on a paid request, so this is hardening",
           "controls": ["ts:C7 control: a client that sends its paid request with redirect 'manual' passes, and the "
                        "second server receives nothing",
                        "ts:C7 control: a client that follows the redirect without PAYMENT-SIGNATURE passes"],
           "faulty": ["ts:C7 follows_with_header: a client that follows the redirect with PAYMENT-SIGNATURE fails, "
                      "naming the second origin"]},
    "R23": {"profile": "security-profile",
            "basis": "a client that disconnects while /settle is in flight is not charged, or a resend of the same "
                     "payment gets the settled result and is not charged again",
            "controls": ["ts:R23 control: the stock @x402/express server with an idempotency record"],
            "faulty": ["ts:R23 record_on_delivery: a server that records the result only once the response",
                       "ts:R23 settle_both: a server with no idempotency record"]},
    "R50": {"profile": "resilience", "listing": False,
            "basis": "no sentence speaks of a streamed answer; V2 6.1 has funds move after the resource completes "
                     "successfully, and a buyer who leaves a stream decides when that is, with the goods in hand: "
                     "reported as a warning, and only where the seller says from which byte on the answer is goods",
            "controls": ["ts:R50 control: a shop that settles before the goods, and one that settles when the buyer "
                         "has gone, pass",
                         "ts:R50 control: a buyer who reads to the end is charged once"],
            "faulty": ["ts:R50 catches a shop that asks /settle when its stream has ended"]},
    "R25": {"profile": "resilience",
            "basis": "in the default authorization flow funds move only after the resource completes, so a server "
                     "that has settled owns delivery (V2 6.1); a payment that was taken and not served must be "
                     "surfaced so the buyer can reconcile, as V2 9 does for settlement_pending with its transaction",
            "controls": ["ts:R25 control: a server that names the transaction in PAYMENT-RESPONSE when its next step "
                         "fails passes",
                         "ts:R25 control: a server that serves after a successful settlement passes"],
            "faulty": ["ts:R25 drops_settled: a server that answers 500 with no PAYMENT-RESPONSE and no transaction "
                       "after a successful settlement fails"]},
    # XC-403. The ground is the reproduced failure: 6.1 does not say whether a refusal with a 4xx is a completion.
    "R33": {"profile": "resilience", "listing": False,
            "basis": "V2 6.1: in the default flow funds move only after the resource completes successfully; whether a "
                     "refusal with a 4xx is a completion it does not say, so a buyer who is charged for a refused "
                     "order must at least be told the transaction (a warning)",
            "controls": ["ts:R33 control: a server that settles only after a 2xx charges nothing for a handler's 400",
                         "ts:R33 control: a server that charged before the handler ran and names the transaction with "
                         "its 400 passes"],
            "faulty": ["ts:R33 catches a server that settles a handler's 400 and says nothing of it",
                       "ts:R33 catches a server that settles anything but a 5xx"]},
    "R24": {"profile": "resilience",
            "basis": "V2 HTTP transport, Error Handling: Invalid Payment (a malformed payment payload) is 400, "
                     "Payment Required and Payment Failed are 402, and Server Error (500) is for the server's own failures",
            "controls": ["ts:R24 control: the stock @x402/express server answers every malformed payment header"],
            "faulty": ["ts:R24 decode_unchecked: a server that throws on a malformed payment header",
                       "ts:R24 drop_on_bad_header: a server that drops the connection",
                       "ts:R24 gate: a URL that is not a paid route fails and grades nothing"]},
    "R22": {"profile": "resilience",
            "basis": "after a successful settle the client receives the handler's own 2xx status code and headers, "
                     "such as Location; a 201 stays a 201 and a 202 stays a 202, never a rewritten 200; "
                     "a paid 3xx is not settled (R15)",
            "controls": ["ts:R22 control: a server that returns the handler status"],
            "faulty": ["ts:R22 catches a server that rewrites the paid response to 200",
                       "ts:R22 gate: a 3xx expectation is refused and nothing is paid"]},
    "U1": {"profile": "normative",
           "basis": "upto, Core Property 4: the settled amount MUST be less than or equal to the authorized maximum; the "
           "settle-time requirements.amount is the actual charge (Core Property 5)",
           "controls": ["ts:U1 control: a stock upto server charges metered usage below the maximum as metered",
                        "ts:U1 control: a stock upto server caps usage above the maximum at the maximum"],
           "faulty": ["ts:U1 catches a server that charges metered usage above the authorised maximum (no_cap)"]},
    "U2": {"profile": "normative",
           "basis": "upto SettlementResponse: amount, the actual amount charged in atomic units (may be 0), is required "
           "on EVM and on Solana",
           "controls": ["ts:U2 control: the stock server's PAYMENT-RESPONSE reports the amount it settled"],
           "faulty": ["ts:U2 catches a server that reports the authorised maximum instead of the settled amount "
                      "(report_max)"]},
    "U3": {"profile": "normative",
           "basis": "upto, Payment Flow: upto cannot use upfront, because the amount is known only after the handler "
           "runs; Permit2 on EVM supports authorization, the Solana channel escrow (V2 6.1 extra.paymentFlow, as P7)",
           "controls": ["ts:U3 control: the stock upto offer declares no flow but the binding's own"],
           "faulty": ["ts:U3 catches a server whose upto offer declares the upfront flow (upfront_flow)"]},
    "U4": {"profile": "normative", "listing": False,
           "basis": "V2 HTTP transport, Error Handling: Payment Failed (payment verification or settlement failed) is "
           "402; so of several upto payments that /verify took at once, one whose settlement was refused gets no goods",
           "controls": ["ts:U4 control: payments that come one after the other are served, and of those that come at "
                        "once the settled one alone gets the goods"],
           "faulty": ["ts:U4 catches a server that gives the goods for payments whose settlement was refused "
                      "(serve_refused)"]},
    "R55": {"profile": "normative", "listing": False,
           "basis": "V2 6.1: the escrow flow is settle, resource, settle, and at least one check MUST run before the "
                    "resource executes; upto on Solana: the server MUST NOT charge for work it did not deliver. "
                    "auth-capture: capture or void afterwards, and no sentence forbids a capture when the handler failed, so "
                    "there it is a warning beside the verdict (hardening); a hold left untouched can be reclaimed by the "
                    "client, so that is told and not graded. "
                    "Both scheme texts at x402-foundation/x402 commit 4241d56cae2f; the pinned snapshot doesn't have them",
           "controls": ["ts:R55 control: an escrow shop takes the deposit, charges for what it served, and charges nothing "
                        "when its handler fails"],
           "faulty": ["ts:R55 catches a shop that serves although the deposit was refused, on both networks",
                      "ts:R55 fails a charge after a failed handler for upto on Solana, whose text forbids it",
                      "ts:R55 warns of a charge after a failed handler for auth-capture on Base Sepolia, whose text leaves "
                      "it to the seller, and passes"]},
    "B1": {"profile": "normative",
           "basis": "batch-settlement: the settlement result MUST include a non-empty commitment identifier on success, "
           "the charge is at most the per-request amount, and the same authorization MUST NOT execute the handler twice",
           "controls": ["ts:B1 control: each commitment is served once with its identifier and charge",
                        "ts:B1 control: a voucher in high-s form and one with a v of 0 or 1 are refused, and the same "
                        "voucher in its usual form is served",
                        "ts:B1 control: a shop on the stock scheme server serves each usual voucher once and refuses "
                        "both other forms"],
           "faulty": ["ts:B1 catches a server that serves a voucher it has already been paid with (accept_replay)",
                      "ts:B1 warns of a server that serves a voucher whose signature the contract can't recover "
                      "(any_form)",
                      "ts:B1 warns, and fails nothing, where a voucher in another form costs the same voucher its "
                      "place in its usual form"]},
    "B2": {"profile": "security-profile",
           "basis": "batch-settlement redemption: the server claims each channel's latest cumulative voucher, which "
           "supersedes the older ones, and a claim cannot advance accounting twice",
           "controls": ["ts:B2 control: one redemption run claims each channel once at its latest voucher"],
           "faulty": ["ts:B2 catches a server that claims every voucher it stored, not each channel's latest "
                      "(claim_every_voucher)"]},
    "B3": {"profile": "resilience",
           "basis": "batch-settlement redemption in batches: a channel is not silently dropped from a batch, and a "
           "voucher whose claim failed stays claimable, so a partly failed run is reported and retried per item",
           "controls": ["ts:B3 control: a partly failed run reports each channel's own outcome"],
           "faulty": ["ts:B3 catches a server that records a failed claim batch as claimed (drop_failed)"]},
    "B4": {"profile": "security-profile", "listing": False,
           "basis": "batch-settlement on EVM: while a withdrawal is pending the server should claim outstanding "
           "vouchers before the delay elapses, so a voucher that is served then and never claimed is given away "
           "(hardening, reported as a warning)",
           "controls": ["ts:B4 control: a server that serves while the payer takes the deposit back and claims the "
                        "voucher in its redemption run passes",
                        "ts:B4 control: a shop on the stock scheme server passes, whether it refuses the voucher or "
                        "serves and claims it"],
           "faulty": ["ts:B4 warns of a server that serves a channel whose payer takes the deposit back and never "
                      "claims it (skips_withdrawing)"]},
    "X1": {"profile": "normative",
           "basis": "MCP transport: a paid tool called without a payment MUST answer a tool result with isError true, "
           "the PaymentRequired object in structuredContent and the same object JSON-encoded in content[0].text",
           "controls": ["ts:X1 control: a paid tool answers isError with PaymentRequired in structuredContent and "
                        "content[0].text"],
           "faulty": ["ts:X1 catches a paid tool whose payment-required result has no structuredContent",
                      "ts:X1 catches a paid tool that answers a JSON-RPC error instead of a tool result"]},
    "X2": {"profile": "resilience",
           "basis": "MCP transport: the server verifies, runs the tool and settles, and when the settle fails it "
           "returns only the payment error, never the tool's content; the R0-R10 faults on a paid tool call",
           "controls": ["ts:X2 control: a paid tool returns its result once, only on a final first-time settle"],
           "faulty": ["ts:X2 catches a paid tool that returns its result when the settle failed",
                      "ts:X2 catches a paid tool that returns its result before the settle"]},
    "F20": {"profile": "normative",
            "basis": "EVM exact (EIP-3009) verification: the authorization's validity window (validAfter, validBefore) "
                     "must meet the PaymentRequirements, including maxTimeoutSeconds; an expired, not-yet-valid or "
                     "over-long authorization is rejected at /verify",
            "controls": ["py:tests.test_offline.F20.test_reference_enforces_validity_window"],
            "faulty": ["fault:ignore_validity_window"]},
    "F21": {"profile": "normative",
            "basis": "SVM exact 1.4: across all top-level instructions and the full CPI trace, exactly one transfer "
                     "MUST match the requirements; zero or more than one matching transfer is rejected",
            "controls": ["py:tests.test_offline.F21.test_reference_rejects_zero_and_duplicate_matching_transfers"],
            "faulty": ["fault:accept_multiple_transfers", "fault:accept_zero_transfers",
                       "fault:accept_approval_as_transfer"]},
    "F22": {"profile": "normative",
            "basis": "SVM exact 2.1.1 and 2.1.4: the fee payer MUST NOT appear in any instruction's accounts or as "
                     "an authority, and the transaction MUST NOT require any signature beyond the client and the sponsor",
            "controls": ["py:tests.test_offline.F22.test_reference_rejects_fee_payer_accounts_authority_and_extra_signer"],
            "faulty": ["fault:ignore_fee_payer_isolation", "fault:allow_extra_signers"]},
    "F23": {"profile": "normative",
            "basis": "EVM exact ERC-7710: extra.assetTransferMethod MUST be erc7710, and the payload MUST contain "
                     "delegationManager, permissionContext and delegator; an unknown assetTransferMethod is rejected",
            "controls": ["py:tests.test_offline.F23.test_reference_accepts_complete_erc7710_and_rejects_malformed_and_unknown"],
            "faulty": ["fault:ignore_transfer_method"]},
    "F24": {"profile": "normative", "listing": False,
            "basis": "EVM exact (EIP-3009), phase 2, and V2 9: the signature recovers to authorization.from, and the signed "
                     "recipient, value and token match the PaymentRequirements; SVM exact 1.1 and 1.2: the transfer goes to "
                     "payTo. What a payment's outer members say binds nobody",
            "controls": ["py:tests.test_signed_terms.Signed.test_the_reference_passes"],
            "faulty": ["fault:any_signer", "fault:any_signed_recipient", "fault:any_signed_amount", "fault:any_signed_token",
                       "fault:any_signed_network", "fault:any_transfer_recipient"]},
    "F43": {"profile": "security-profile", "listing": False,
            "basis": "V2 7.2: `success` says that the settlement went through, and V2 9 has "
                     "settlement_pending for one whose end is not known yet; no clause names a depth: a "
                     "success said of a transfer that is in no block can still fail, and the goods are "
                     "gone. Scheme exact, Transfer correctness: 'settlement MUST produce exactly one "
                     "identifiable transfer of `amount` of `asset` to `payTo`': a transaction with a good "
                     "status and no transfer is none",
            "controls": ["py:tests.test_facilitator_command.Faults.test_each_fault_is_red_on_its_own_check"],
            "faulty": [""
                       "py:tests.test_facilitator_command.Held.test_success_before_the_block_is_named_with_what_became_of_it",
                       "py:tests.test_facilitator_command.Held.test_a_transaction_that_moved_nothing_is_no_success"]},
    "F44": {"profile": "security-profile", "listing": False,
            "basis": "no clause for EVM exact speaks of one payment that arrives several times at the "
                     "same moment: the payer pays once, and each "
                     "success that names another transaction is a sale to the shop that hears it. On Solana every "
                     "success after the first is one: exact, facilitator-submitted: such methods MUST deduplicate settlements",
            "controls": ["py:tests.test_facilitator_command.Held.test_the_sound_one_says_one_success_and_two_refusals"],
            "faulty": [""
                       "py:tests.test_facilitator_command.Held.test_one_payment_at_the_same_moment_is_paid_once_and_told_as_often_as_it_was_told",
                       "py:tests.test_facilitator_solana.Faults.test_a_second_success_for_one_payment_fails_though_it_names_the_same_transaction"]},
    "F45": {"profile": "resilience", "listing": False,
            "basis": "no clause limits a request body: a service that reads any size to its end can be "
                     "filled by anybody who can reach it, before a payment is looked at: hardening, "
                     "reported as a warning",
            "controls": ["py:tests.test_facilitator_command.Held.test_the_sound_one_says_one_success_and_two_refusals"],
            "faulty": [""
                       "py:tests.test_facilitator_command.Held.test_one_that_reads_a_body_of_any_size_is_warned_and_fails_nothing"]},
    "F46": {"profile": "resilience", "listing": False,
            "basis": "V2 7.1 and 7.2: a refusal has a field for its reason, and V2 9 names reasons: a buyer who is "
                     "told only no can't tell a lack of funds from a wrong signature: hardening, reported as a "
                     "warning",
            "controls": ["py:tests.test_facilitator_command.Says.test_the_sound_one_passes_all_three"],
            "faulty": ["py:tests.test_facilitator_command.Says.test_a_refusal_without_a_reason_is_warned"]},
    "F47": {"profile": "resilience", "listing": False,
            "basis": "V2 5.1.2: `amount` is required, and a string of atomic units: an offer without a sound one can be "
                     "refused by looking at it, without a call to the chain that anybody can cause: hardening, reported "
                     "as a warning",
            "controls": ["py:tests.test_facilitator_command.Says.test_the_sound_one_passes_all_three"],
            "faulty": [""
                       "py:tests.test_facilitator_command.Says.test_a_malformed_amount_that_reaches_the_chain_or_is_taken_is_warned"]},
    "F48": {"profile": "resilience", "listing": False,
            "basis": "no clause says what an error may show: a stack trace, or a path of the server's own files, helps "
                     "nobody who pays: hardening, reported as a warning",
            "controls": ["py:tests.test_facilitator_command.Says.test_the_sound_one_passes_all_three"],
            "faulty": ["py:tests.test_facilitator_command.Says.test_a_trace_in_an_answer_is_warned_and_not_repeated"]},
    "F49": {"profile": "resilience", "listing": False,
            "basis": "EVM exact, phase 2: verify that the client has sufficient balance of the asset. A service may leave the "
                     "balance to /settle, so only one that heard that the money isn't there and says yes is told so: "
                     "reported as a warning",
            "controls": [""
                         "py:tests.test_facilitator_command.Purse.test_the_sound_one_says_no_to_an_empty_purse_and_yes_to_a_full"],
            "faulty": ["py:tests.test_facilitator_command.Purse.test_a_yes_to_a_payer_whose_empty_purse_was_read_is_warned"]},
    "R27": {"profile": "resilience",
            "basis": "V2 6.1 and 7.1: a verification that fails or cannot be completed must fail closed: no content, "
                     "no successful PAYMENT-RESPONSE, no /settle and no handler execution after a /verify timeout, "
                     "5xx, non-JSON, truncated or dropped answer or refusal",
            "controls": ["ts:R27 control: a server that refuses a failed /verify without serving, settling or "
                         "executing passes",
                         "ts:R27 control: a server that holds a payment and its payer while its /verify hangs passes"],
            "faulty": ["ts:R27 catches a server that serves content after a failed /verify",
                       "ts:R27 catches a server that calls /settle after a failed /verify",
                       "ts:R27 catches a server whose handler runs before the paywall on a failed /verify",
                       "ts:R27 catches a holding server that serves content on a later fault"]},
    "R28": {"profile": "security-profile", "deprecated": "R35",
            "basis": "one signed payment is one grant: concurrent requests carrying the identical PAYMENT-SIGNATURE are "
                     "served at most once and reach /settle at most once (the payment-identifier extension is not required)",
            "controls": ["ts:R28 control: an atomic reservation settles and serves one identical concurrent payment once"],
            "faulty": ["ts:R28 catches a server with no record: one identical payment reaches /settle more than once",
                       "ts:R28 catches a server that re-settles an already settled payment concurrently"]},
    "R35": {"profile": "security-profile", "listing": False,
            "basis": "one signed payment buys one answer: concurrent requests carrying the identical PAYMENT-SIGNATURE cause "
                     "one settlement, and one of them is served, or each served copy is the stored answer that names that "
                     "settlement (the payment-identifier extension is not required)",
            "controls": ["ts:R2 and R35 pass a server that answers a resent payment from its record",
                         "ts:a server that refuses every copy but one still passes R2 and R35"],
            "faulty": ["ts:R35 fails a server that serves one copy and asks to settle more than once",
                       "ts:R2 and R35 fail a server that serves twice from one verification",
                       "ts:R2 and R35 fail a server that runs its handler again and answers something else",
                       "ts:R2 and R35 fail a server that asks to settle a resent payment again and serves it",
                       "ts:R2 and R35 fail a second answer that names no settlement or another one",
                       "ts:R2 and R35 fail a server that answers a new payment from the record of an earlier one"]},
    "R37": {"profile": "security-profile", "listing": False,
            "basis": "a payment's member accepted is the buyer's word: V2 5.2.2 says that it names the payment method "
                     "chosen, and no sentence says that the server holds it against its own offer; a server that takes "
                     "an amount, payTo, asset or network from it lets the buyer set the price or who is paid",
            "controls": ["ts:R37 control: the stock express server passes",
                         "ts:R37 control: a server that asks for its own terms passes"],
            "faulty": ["ts:R37 catches a server that serves for the price the buyer wrote",
                       "ts:R37 catches a payTo, an asset and a network the buyer wrote, each by its name",
                       "ts:R37 catches a server that settles on the buyer's terms"]},
    "R40": {"profile": "security-profile", "listing": False,
            "basis": "a paid route is paid at every spelling of its address: V2 6.1 says at least one check MUST "
                     "run before the resource executes, and no sentence says which addresses lead to the resource; "
                     "a wall that compares the address letter by letter, before a router that does not, hands out "
                     "the goods unpaid: a slash, a case, an escape or the name of a front file is enough",
            "controls": ["ts:R40 and R41 control: the small example server passes both",
                         "ts:the stock example passes both"],
            "faulty": ["ts:R40 catches a server that hands out the goods at another spelling of its address",
                       "ts:R40 fails a wall that knows one spelling",
                       "ts:R40 catches a server that hands out the goods behind the name of its front file"]},
    "R41": {"profile": "security-profile", "listing": False,
            "basis": "one payment buys one thing: V2 10.1 names the nonce and the chain as the protection against "
                     "a replay, which stop a second transfer and not a second delivery, and no sentence says that "
                     "a server keeps a record; a payment that was served is refused or answered from the record "
                     "when it comes again later, at another spelling of the address, written in another way, or "
                     "after many others, and an EVM payment is known by its payer and nonce together: a nonce belongs "
                     "to its payer (a warning)",
            "controls": ["ts:R40 and R41 control: the small example server passes both",
                         "ts:the stock example passes both",
                         "ts:R41 control: two buyers with two nonces, or with one, are each served and charged",
                         "ts:R41 with payments between control: a shop that keeps every sale sells nothing for the first "
                         "payment, nor for the last of the others"],
            "faulty": ["ts:R41 catches a server that serves a payment again when it comes back later",
                       "ts:R41 fails a payment that buys again later, by another text or at another spelling",
                       "ts:R41 warns of a shop that knows a payment by its nonce alone",
                       "ts:R41 with payments between warns of a shop whose record forgets a payment that is still good"]},
    "R44": {"profile": "security-profile", "listing": False,
            "basis": "no rule in the pinned spec: payer, authorization, nonce and transaction of a settled "
                     "payment stand on the chain in public; a shop that hands the stored answer to "
                     "whoever names them gives one buyer's goods to another (hardening, reported as a "
                     "warning)",
            "controls": ["ts:R44 control: a shop that gives the stored answer to the signature that paid passes",
                         "ts:R44 control: with private goods a shop that asks for the buyer's own id refuses the "
                         "stranger, and the buyer still gets the stored answer",
                         "ts:R44 control: a paid tool with private goods that asks for the buyer's own id refuses the "
                         "stranger, and the buyer still gets the stored result"],
            "faulty": ["ts:R44 catches a shop that knows its payer by the nonce, which stands on the chain",
                       "ts:R44 catches a shop that takes a transaction's name for a payment",
                       "ts:R44 catches a shop with private goods that knows its buyer by the signature, which "
                       "stands on the chain after the sale",
                       "ts:R44 catches a paid tool with private goods that gives the stored result to the signature "
                       "that paid"]},
    "R45": {"profile": "security-profile", "listing": False,
            "basis": "the extension offer-and-receipt, 5.2: a receipt carries the network, the payer and "
                     "'the paid resource URL'; it names no source for them. A seller who signs an address "
                     "the buyer wrote vouches for a sale of something else (hardening, reported as a "
                     "warning; not applicable without a receipt)",
            "controls": ["ts:R45 control: a receipt with this sale's facts passes, in both forms and on both networks"],
            "faulty": ["ts:R45 catches a receipt with the address the buyer wrote",
                       "ts:R45 catches a receipt with a fixed network, and is not applicable without a receipt"]},
    "R53": {"profile": "security-profile", "listing": False,
            "basis": "exact scheme, Client-submitted (payment proof): 'a proof establishes that a payment happened, not that "
                     "it was made for this request', and a proof is claimed once; Replay: 'A consumed primitive MUST "
                     "produce a settlement failure, never a success'. These bind the methods of the scheme; a server "
                     "that looks at the chain in a way of its own is held to the same here (hardening, reported as a "
                     "warning; asked only of a server whose maker names the variable for its node)",
            "controls": ["ts:R53 control: a shop that reads the transfer whole, and uses it once, passes both ways in",
                         "ts:R53 control: a sound shop with a form of its own, which answers again from its record or "
                         "says no with a 200, is not failed",
                         "ts:R53 control: a stored answer into which the shop writes a new time is no second sale, by "
                         "the count of --executed"],
            "faulty": ["ts:R53 catches a shop that leaves out one question about the transfer it is shown",
                       "ts:R53 catches a shop that takes a used nonce for a payment"]},
    "R43": {"profile": "security-profile", "listing": False,
            "basis": "a payment header and an Authorization header are the caller's secret, and no sentence of V2 says what "
                     "an error answer may not repeat, and such an answer ends up in logs, caches and screenshots, "
                     "where whoever reads a signed payment can use it until it is settled",
            "controls": ["ts:R43 control: the small example server repeats nothing it was sent",
                         "ts:R43 control: the stock examples and the hardened one repeat nothing",
                         "ts:R43 control: a payment's name, its terms, a hash, a short piece and the start of the header"],
            "faulty": ["ts:R43 catches a server whose error answers repeat the payment header",
                       "ts:R43 catches a server whose error answers repeat the Authorization header"]},
    "R46": {"profile": "resilience", "listing": False,
            "basis": "V2 7.1 and 7.2 show the body of both requests: `x402Version` beside the payment, and version 2's "
                     "requirements with `amount`; no sentence says what a service does with another form, and a strict "
                     "one refuses it: reported as a warning",
            "controls": ["ts:R46 to R48 control: the small example server, the stock examples and the hardened one pass"],
            "faulty": ["ts:R46 catches a server that asks its payment service with version 1's names"]},
    "R47": {"profile": "resilience", "listing": False,
            "basis": "V2 5.3.2: a failed settlement has an empty `transaction` and its reason; no sentence names the "
                     "status a buyer gets, and one who is told that it is uncertain waits for good for a charge that "
                     "never was: reported as a warning",
            "controls": ["ts:R46 to R48 control: the small example server, the stock examples and the hardened one pass",
                         "ts:R47 grades by the status: 402, 400 and 403 are a no, and 202, 409, 425, 429, 500 and "
                         "503 are not"],
            "faulty": ["ts:R47 catches a server that calls every refused settlement uncertain"]},
    "R48": {"profile": "resilience", "listing": False,
            "basis": "no sentence asks for a payee that stays, and an address for each invoice is allowed: a payee that "
                     "moves without one is a placeholder, a list, or somebody else's hand: a question to the seller, "
                     "reported as a warning",
            "controls": ["ts:R46 to R48 control: the small example server, the stock examples and the hardened one pass",
                         "ts:R48 control: several payees in another order, and an address in other letters, are no change"],
            "faulty": ["ts:R48 catches an offer whose payee changes from one unpaid request to the next"]},
    "R49": {"profile": "resilience", "listing": False,
            "basis": "no sentence says that one caller's malformed payment headers leave the sales to everybody else as they "
                     "were; anybody can send one, and a server that sells nothing any more after it is closed by one "
                     "request; a server that shuts that caller out is within its right: reported as a warning",
            "controls": ["ts:R49 control: the small example server, the stock examples and the hardened one still sell",
                         "ts:R49 control: false payments shut nobody out of a sound shop, in both flows and on both networks"],
            "faulty": ["ts:R49 catches a server that sells nothing more after a malformed payment header",
                       "ts:R49 catches a shop that writes a nonce down before anybody looked at the signature",
                       "ts:R49 catches a shop where bad payments use up what all buyers share, and leaves a limit or an "
                       "error open"]},
    "R29": {"profile": "security-profile",
            "basis": "the paywall covers the protected handler: V2 6.1 says at least one check MUST run before the "
                     "resource executes; an unpaid request must execute it zero times",
            "controls": ["ts:R29 control: a server that answers 402 before its handler executes nothing on an unpaid request"],
            "faulty": ["ts:R29 catches a server whose handler runs before the paywall"]},
    "R30": {"profile": "normative",
            "basis": "V2 5.3.2 SettlementResponse: success carries a non-empty transaction and the network; a failure "
                     "carries errorReason, and a refused paid request carries no success response",
            "controls": ["ts:R30 control: a well-formed PAYMENT-RESPONSE passes"],
            "faulty": ["ts:R30 catches a PAYMENT-RESPONSE with an empty transaction",
                       "ts:R30 catches a PAYMENT-RESPONSE naming another network",
                       "ts:R30 catches a success PAYMENT-RESPONSE on a failed settlement"]},
    "R31": {"profile": "security-profile",
            "basis": "HTTP header smuggling hardening: a request with duplicate or conflicting PAYMENT-SIGNATURE "
                     "headers is refused with a structured 4xx before any /settle, never served",
            "controls": ["ts:R31 control: a server that refuses duplicate payment headers with a structured 400 passes"],
            "faulty": ["ts:R31 catches a server that accepts a conflicting duplicate PAYMENT-SIGNATURE header"]},
    # XC-351. Only with probe --browser, on loopback. It decides no listing (XC-345).
    "R32": {"profile": "resilience", "listing": False,
            "basis": "the x402 specification has no rule for clients in a browser; by the Fetch standard (CORS) a page "
                     "reads a response header only when the server exposes it, and a preflight must allow "
                     "PAYMENT-SIGNATURE before a page may send it: hardening, reported as a warning",
            "controls": ["ts:R32 control: the hardened example exposes the payment headers and its preflight allows "
                         "the payment header"],
            "faulty": ["ts:R32 the stock example fails as a warning",
                       "ts:R32 a server that exposes neither header fails as a warning",
                       "ts:R32 a preflight that does not allow PAYMENT-SIGNATURE fails as a warning"]},
    "R11g": {"profile": "security-profile",
             "basis": "a route priced by POST request body binds the payment to the body it priced: a payment quoted "
                      "for a cheaper body presented with a dearer body is refused before /settle",
             "controls": ["ts:R11g control: a server that prices by request body passes the body control and "
                          "refuses the cheaper payment"],
             "faulty": ["ts:R11g catches a server that trusts the client's accepted requirements across bodies"]},
}


def retired_for(cid: object) -> str | None:
    """The check that took the place of a deprecated one, or None. In a report a deprecated check is shown and counted
    nowhere: in no summary, exit code or badge line. In a listing's row it is never a pass or a failure, and keeps its place in
    the counts. Else a check that failed sound software goes on doing so under its old name."""
    entry = CATALOG.get(str(cid))
    to = entry.get("deprecated") if isinstance(entry, dict) else None
    return str(to) if to else None


def shown(r: dict[str, Any]) -> dict[str, Any]:
    """A result as a report shows it: of a deprecated check, not applicable, with what it found and who grades it now."""
    cid = str(r.get("check")).split(" ")[0].rstrip(":")
    to = retired_for(cid)
    detail = r.get("detail")
    if to is None or (isinstance(detail, dict) and detail.get("deprecated") == to):
        return r
    why = f"{cid} is deprecated and counted nowhere; {to} takes its place"
    own = detail.get("reason") if isinstance(detail, dict) else None   # it comes behind that sentence, never in its place
    return {**r, "pass": False, "status": "not_applicable", "severity": "info",
            "detail": {**({k: v for k, v in detail.items() if k != "status"} if isinstance(detail, dict)
                          else {"detail": detail}),
                       "reason": f"{why}. What it says of this run: {own}" if own else why,
                       "deprecated": to,
                       "found": r.get("status") or ("pass" if r.get("pass") else "fail")}}
