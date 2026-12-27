# False-positive register

Every report that a check failed something the spec allows goes in this table, with the public issue, the outcome and
the test that keeps the outcome. A report is filed with the
[false positive issue form](https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml).
The outcome is one of two things: a fix, which changes the check and adds a regression test, or a documented
exception, which keeps the check and records why the reported behaviour is graded as it is. Either way the row stays.
[CHECK-ADMISSION.md](CHECK-ADMISSION.md) says what a new check needs before it is admitted.

The mutation matrix is the other half of credibility: `docs/site/mutation-matrix.json`, built by
`python3 tools/mutation_matrix.py --write` and checked in CI with `--check`, records for every check which faulty build
it is proven to catch. A check that catches no faulty build fails CI.

| issue | check | outcome | regression test |
|---|---|---|---|
| none filed yet | S4 | documented exception, set in 1.4.0 before any report: a fee payer that is not listed in `signers` is a warning, not an error, because V2 §7.3.1 does not require the listing | `tests.test_live.Live.test_s4_not_signer_is_a_warning_and_missing_fee_payer_an_error` |
| none filed yet | P6 | documented exception, set in 1.4.0: a `PAYMENT-REQUIRED` header over 8 KB is a warning and only over 16 KB an error, because the size limit is a proxy and CDN limit, not spec text | `tests.test_live.Live.test_p6_header_budget` |
| none filed yet | P7 | documented exception, set in 1.4.0: an `upto` Solana offer without `extra.paymentFlow` is a warning, because V2 §6.1 and the upto SVM scheme text disagree | `tests.test_live.Live.test_p7_payment_flow_declared` |
| none filed: from a public discussion, 22 Dec 2026 | R2 | fix, XC-398: a server that answered a resent payment from the record of its one settlement was failed, although nothing was settled or given away a second time. It passes now when no further `/settle` call was made, every served copy names the one settlement, and every body is the first one byte for byte | `ts/test/stored-answer.test.ts`: `R2 and R35 pass a server that answers a resent payment from its record` |
| none filed: from a public discussion, 22 Dec 2026 | R28 | fix, XC-398: the same for eight copies at once. R28 keeps its published words and is deprecated; R35 grades it now, on the same three conditions for every served copy, and R28 is not graded where R35 passes on more than one | `ts/test/stored-answer.test.ts`: `R2 and R35 pass a server that answers a resent payment from its record` |
| none filed: found by ourselves, 23 Dec 2026 | R27 | fix, XC-424: a server that holds a payment while its `/verify` hangs, as R28 and R35 ask, was failed on the five faults after it, although it served and settled nothing. 1.8.0 and 2.0.0 have the fault; you see it in the error text: `the server never called /verify` on every fault but the first. Each fault has a payment and a payer of its own now | `ts/test/verify-faults.test.ts`: `R27 control: a server that holds a payment and its payer while its /verify hangs passes` |
| none filed: found by ourselves, 23 Dec 2026 | C1, C2, C3, C6, C7, C8, C10, C11 and the client side of R20b | fix, XC-429: a client that compares the address a 402 names with the one it asked for refuses to pay when they differ, and is right to. The relay these checks put in front of the seller handed on the seller's address, so such a client was failed; C1 passed it, with nothing paid. In 2.0.0 for all nine, and in earlier releases since each check came (R20b in 1.4.0, C1 to C3 in 1.5.0, C6 to C8 in 1.7.1). You see it in the client's own error, which names two addresses, both on 127.0.0.1 with different ports. The relay names itself now, and C1 says whether anything was paid | `ts/test/relay-names-itself.test.ts`: `a client that compares the address of the 402 with the one it asked for passes every client check that has a relay` |
| none filed: found by ourselves, 24 Dec 2026 | C11 | fix, XC-495 and XC-490: a buyer that signed one payment and sent it three times was told that it had paid three times. The same payment sent again counts once now, however its header is written, also when a Permit2 nonce is a decimal once and a hex number once. The sound project is C13's: a buyer that resends its one payment after a lost answer | `ts/test/client-repeat.test.ts`: `a buyer that sends one signed payment again is not counted as paying again` |
| none filed: found by ourselves, 25 Dec 2026 | C6 | fix, XC-490: a client that bought the content and handed its caller a receipt with a network and no amount was failed for the price it reports. It reports none: `not_applicable` | `ts/test/client-price.test.ts`: `C6 a client that bought and hands back a receipt without an amount reports no price; one that names the body's network still fails` |

No external false-positive report has been filed so far. When one is, its row names the issue number.

## Disagreements from outside reviews

A reviewer from outside the project who disagrees with a check ([REVIEWS.md](REVIEWS.md)) has a row here until the outcome is known.

<!-- outside reviews, written by tools/reviews.py -->
No outside review has disagreed so far.
<!-- end outside reviews -->
