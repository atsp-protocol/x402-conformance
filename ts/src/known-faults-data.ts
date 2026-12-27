// written by tools/known_faults.py from docs/known-faults.json: the list as it was at release (XC-479)
export const DATA: unknown = {
 "schema": "x402-conformance.known-faults/1",
 "version": 1,
 "date": "2026-12-27",
 "none_known": [
  "2.2.0"
 ],
 "entries": [
  {
   "id": "K1",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "S1"
   ],
   "wrong": "S1 passed a /supported answer whose `kinds` held an entry that is no kind: no object, no whole number as `x402Version`, no scheme or no network.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that every entry of `kinds` is a kind: an empty one passed too.",
   "mended_in": "2.1.0",
   "task": "XC-258",
   "tests": [
    {
     "file": "tests/test_supported_kinds.py",
     "name": "test_an_empty_kind_and_one_without_a_version_fail_s1_and_are_named"
    }
   ]
  },
  {
   "id": "K2",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "S3"
   ],
   "wrong": "S3 failed a facilitator that serves the Solana testnet id which the x402 SDK defines.",
   "beside": [
    "fail"
   ],
   "sentence": "If the id it names is the Solana testnet's, this red line can be left as it is: S3 did not know that id.",
   "mended_in": "2.1.0",
   "task": "XC-261",
   "tests": [
    {
     "file": "tests/test_supported_kinds.py",
     "name": "test_the_testnet_id_of_the_sdk_passes_and_an_unknown_id_and_a_v1_name_fail"
    }
   ]
  },
  {
   "id": "K3",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "F7",
    "F8",
    "F9"
   ],
   "wrong": "`check_safety` failed a facilitator that has no simulated chain, which these three checks need.",
   "beside": [
    "fail"
   ],
   "sentence": "If your facilitator was given no simulated chain, this red line can be left as it is: the check needs one and does not apply.",
   "mended_in": "2.1.0",
   "task": "XC-263",
   "tests": [
    {
     "file": "tests/test_offline.py",
     "name": "test_f7_to_f9_are_not_applicable_without_a_simulated_chain_and_graded_with_one"
    }
   ]
  },
  {
   "id": "K4",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P4"
   ],
   "wrong": "P4 passed an amount with a leading zero, such as \"010000\".",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the amount is written without a leading zero: \"010000\" passed too.",
   "mended_in": "2.1.0",
   "task": "XC-264",
   "tests": [
    {
     "file": "tests/test_resource_amount.py",
     "name": "test_a_leading_zero_is_a_problem_in_both_versions_and_on_every_network"
    }
   ]
  },
  {
   "id": "K5",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P2",
    "P3"
   ],
   "only_in": "x402conf",
   "wrong": "The Python command read the bare words Infinity, -Infinity and NaN as JSON, and `x402Version: true` as a version.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that a buyer in JavaScript can read the offer: the bare words Infinity and NaN, and a version of true, passed too.",
   "mended_in": "2.1.0",
   "task": "XC-425",
   "tests": [
    {
     "file": "tests/test_json_numbers.py",
     "name": "test_infinity_and_nan_in_a_header_fail_p2"
    },
    {
     "file": "tests/test_json_numbers.py",
     "name": "test_a_version_of_true_fails_p3_and_a_version_of_2_0_passes"
    }
   ]
  },
  {
   "id": "K6",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R2",
    "R28"
   ],
   "wrong": "A server that answered a resent payment from the record of its one settlement was failed, although nothing was settled or given away a second time.",
   "beside": [
    "fail"
   ],
   "sentence": "If your server gave the stored answer of its one settlement again and settled nothing more, this red line can be left as it is.",
   "mended_in": "2.1.0",
   "task": "XC-398",
   "tests": [
    {
     "file": "ts/test/stored-answer.test.ts",
     "name": "R2 and R35 pass a server that answers a resent payment from its record"
    }
   ]
  },
  {
   "id": "K7",
   "releases": [
    "1.8.0",
    "2.0.0"
   ],
   "kind": "false alarm",
   "where": [
    "R27"
   ],
   "wrong": "R27 used one payment for its six faults, so a server that rightly holds a payment while its /verify hangs was failed on the five after the first.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says on every fault but the first that the server never called /verify, this red line can be left as it is: your server held the payment, as it should.",
   "mended_in": "2.1.0",
   "task": "XC-424",
   "tests": [
    {
     "file": "ts/test/verify-faults.test.ts",
     "name": "R27 control: a server that holds a payment and its payer while its /verify hangs passes"
    }
   ]
  },
  {
   "id": "K8",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "P12"
   ],
   "wrong": "The time of an answer had the suite's own pause between two requests in it, from the second address of a run on.",
   "beside": [
    "fail"
   ],
   "sentence": "If this address was not the first of the run, this red line can be left as it is until you have asked it alone: our own pause was counted.",
   "mended_in": "2.1.0",
   "task": "XC-426",
   "tests": [
    {
     "file": "tests/test_answer_time.py",
     "name": "test_a_quick_server_passes_p12_on_every_address_whatever_the_pause"
    }
   ]
  },
  {
   "id": "K9",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "earlier releases have it too, since each check came",
   "kind": "false alarm",
   "where": [
    "C1",
    "C2",
    "C3",
    "C6",
    "C7",
    "C8",
    "C10",
    "C11",
    "R20b"
   ],
   "wrong": "The relay in front of the seller handed on the seller's address, so a client that compares the address in a 402 with the one it asked for refused to pay and was failed. C1 passed it with nothing paid.",
   "beside": [
    "fail"
   ],
   "sentence": "If your client's error names two addresses on 127.0.0.1 with different ports, this red line can be left as it is: your client was right to refuse.",
   "mended_in": "2.1.0",
   "task": "XC-429",
   "tests": [
    {
     "file": "ts/test/relay-names-itself.test.ts",
     "name": "a client that compares the address of the 402 with the one it asked for passes every client check that has a relay"
    }
   ]
  },
  {
   "id": "K10",
   "releases": [
    "1.8.0",
    "2.0.0"
   ],
   "kind": "false alarm",
   "where": [
    "R30"
   ],
   "wrong": "R30 sent a settled payment again for the settlement that fails, so it failed a server that answers a repeated payment from its record, as R2 asks.",
   "beside": [
    "fail"
   ],
   "sentence": "If your server answers a repeated payment from its record, and the failed settlement is the only thing the line names, this red line can be left as it is.",
   "mended_in": "2.1.0",
   "task": "XC-437",
   "tests": [
    {
     "file": "ts/test/settlement-response.test.ts",
     "name": "R30 passes a server that answers a repeated payment from its record"
    }
   ]
  },
  {
   "id": "K11",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "P1",
    "S0"
   ],
   "wrong": "An address that gave no answer (a time-out, a refused connection, a name that doesn't resolve) was a failed check, and the run ended with 0 or 1 where it had graded nothing.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says that no answer came, this red line can be left as it is until the address answers: nothing was graded there.",
   "mended_in": "2.1.0",
   "task": "XC-431",
   "tests": [
    {
     "file": "tests/test_no_answer.py",
     "name": "test_three_servers_three_words_silent_late_but_in_time_and_wrong"
    }
   ]
  },
  {
   "id": "K12",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P5",
    "S2"
   ],
   "wrong": "A check that had nothing to look at was counted as passed, without a word.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that there was something to look at: the check passes too where no offer or kind has a rule here.",
   "mended_in": "2.1.0",
   "task": "XC-433",
   "tests": [
    {
     "file": "tests/test_nothing_to_grade.py",
     "name": "test_p5_names_the_offers_it_had_a_rule_for"
    }
   ]
  },
  {
   "id": "K13",
   "releases": [
    "2.0.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "R8",
    "R18",
    "R20b",
    "R23",
    "docs/FIXES.md"
   ],
   "wrong": "The advice on a payment that may have settled was incomplete: a server built from it could charge a buyer twice.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line was incomplete: after a lost or pending answer no later refusal by /settle frees the payment, and no new offer goes out meanwhile. Read the text of today.",
   "mended_in": "2.1.0",
   "task": "XC-442",
   "tests": [
    {
     "file": "tests/test_unsure_payment_docs.py",
     "name": "test_a_refusal_after_settle_was_asked_frees_nothing"
    },
    {
     "file": "tests/test_unsure_payment_docs.py",
     "name": "test_no_new_offer_while_the_payment_is_unsure"
    }
   ]
  },
  {
   "id": "K14",
   "releases": [
    "1.8.0",
    "2.0.0"
   ],
   "kind": "other",
   "where": [
    "docs/templates/",
    "the get-listed page"
   ],
   "wrong": "Three workflows that we hand out could not be copied as they stood: GitHub refuses the file for its first line.",
   "mended_in": "2.1.0",
   "task": "XC-215",
   "tests": [
    {
     "file": "tests/test_get_listed.py",
     "name": "test_both_older_templates_start_with_the_line"
    }
   ]
  },
  {
   "id": "K15",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "C11"
   ],
   "wrong": "No check asked whether a client whose payment settled, and which loses only the answer, pays a second time within the one call. C13 asks it now.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that your client pays once when its payment settled and only the answer got lost.",
   "mended_in": "2.2.0",
   "task": "XC-438",
   "tests": [
    {
     "file": "ts/test/client-lost-answer.test.ts",
     "name": "C13 catches a loop that signs a new payment when the answer is lost"
    }
   ]
  },
  {
   "id": "K16",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P10"
   ],
   "wrong": "P10 said nothing of an entry in a manifest that states a price and no address.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that each price in the manifest stands beside an address.",
   "mended_in": "2.2.0",
   "task": "XC-439",
   "tests": [
    {
     "file": "tests/test_named_prices.py",
     "name": "test_a_priced_entry_without_an_address_is_a_warning_with_count_and_places"
    }
   ]
  },
  {
   "id": "K17",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P4"
   ],
   "wrong": "P4 said nothing of an offer that carries `amount` and version 1's `maxAmountRequired` with different values.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the offer names one price alone.",
   "mended_in": "2.2.0",
   "task": "XC-439",
   "tests": [
    {
     "file": "tests/test_named_prices.py",
     "name": "test_two_prices_give_one_warning_in_both_versions"
    }
   ]
  },
  {
   "id": "K18",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "C2",
    "F2",
    "F20"
   ],
   "wrong": "The checks tried only values far beyond a limit: a hundred times a buyer's maximum, a payment of 1, a window far too long. A rule that is a little off passed.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the limit holds to the unit: only values far beyond it were tried.",
   "mended_in": "2.2.0",
   "task": "XC-448",
   "tests": [
    {
     "file": "ts/test/client-offers.test.ts",
     "name": "C2 just_over: a limit that is one unit too high is caught"
    },
    {
     "file": "tests/test_just_beyond.py",
     "name": "test_a_price_paid_short_is_caught"
    },
    {
     "file": "tests/test_just_beyond.py",
     "name": "test_twice_the_window_is_caught"
    }
   ]
  },
  {
   "id": "K19",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "F20",
    "docs/FIXES.md"
   ],
   "wrong": "The fix text for F20 counted a payment's window from its `validAfter`. The stock client sets that long back, so the rule refuses its payments.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line was wrong: count the payment's window from now, not from its `validAfter`.",
   "mended_in": "2.2.0",
   "task": "XC-448",
   "tests": [
    {
     "file": "tests/test_just_beyond.py",
     "name": "test_the_advice_counts_from_now"
    },
    {
     "file": "tests/test_just_beyond.py",
     "name": "test_the_stock_clients_window_and_a_margin_pass"
    }
   ]
  },
  {
   "id": "K20",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R1"
   ],
   "wrong": "With one priced route nothing asked whether the route's own amount, payee, token and network hold whatever the buyer writes. R37 asks it now.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that your own price holds when a buyer writes another one into the payment.",
   "mended_in": "2.2.0",
   "task": "XC-453",
   "tests": [
    {
     "file": "ts/test/own-terms.test.ts",
     "name": "R37 catches a server that serves for the price the buyer wrote"
    }
   ]
  },
  {
   "id": "K21",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "F2",
    "F13",
    "F21"
   ],
   "wrong": "No check looked at what the payer had signed. A facilitator that took a payment signed by somebody else, for another recipient, amount or token passed. F24 asks it now.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the facilitator holds what the payer signed against the offer.",
   "mended_in": "2.2.0",
   "task": "XC-454",
   "tests": [
    {
     "file": "tests/test_signed_terms.py",
     "name": "test_each_rule_left_out_is_caught_by_f24_alone"
    }
   ]
  },
  {
   "id": "K22",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "C6"
   ],
   "wrong": "C6 took a number anywhere in a client's text for the price it reports.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that your client reports the right price: the right number anywhere in its text was enough.",
   "mended_in": "2.2.0",
   "task": "XC-455",
   "tests": [
    {
     "file": "ts/test/client-price-whole.test.ts",
     "name": "C6 a longer number that holds the price fails"
    }
   ]
  },
  {
   "id": "K23",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "exit code",
   "where": [
    "exit code"
   ],
   "wrong": "A run that graded nothing, at an address that answers 404 say, ended with 0. Its report said `not_graded`.",
   "mended_in": "2.2.0",
   "task": "XC-461",
   "tests": [
    {
     "file": "tests/test_nothing_graded.py",
     "name": "test_each_command_that_graded_nothing_ends_with_2_says_why_and_has_written_its_report"
    }
   ]
  },
  {
   "id": "K24",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R12",
    "R13",
    "R35"
   ],
   "wrong": "The copies of a payment met inside a shop only by chance, so a shop that settles one payment twice passed some runs.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that your shop is free of the race: a racy shop passed some runs. Run it again with a newer release.",
   "mended_in": "2.2.0",
   "task": "XC-467",
   "tests": [
    {
     "file": "ts/test/same-payment-hold.test.ts",
     "name": "the racy shop fails fifty times of fifty and the sound one never"
    }
   ]
  },
  {
   "id": "K25",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "F15"
   ],
   "wrong": "F15 sent three broken bodies and did not look whether the service was still up. A service that a fourth body ends passed.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the service stays up on a body without a payment, on an empty authorization or on a request that breaks off.",
   "mended_in": "2.2.0",
   "task": "XC-476",
   "tests": [
    {
     "file": "tests/test_f15_bodies.py",
     "name": "test_a_service_that_ends_on_one_of_the_four_bodies_fails_f15"
    }
   ]
  },
  {
   "id": "K26",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R1"
   ],
   "wrong": "R1 passed a shop that verifies a payment, serves, and never settles that payment.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the payment was settled: a shop that only asks /verify passed too.",
   "mended_in": "2.2.0",
   "task": "XC-484",
   "tests": [
    {
     "file": "ts/test/settles-this-payment.test.ts",
     "name": "R1 fails a shop that never settles the payment it was sent"
    }
   ]
  },
  {
   "id": "K27",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "X2"
   ],
   "wrong": "X2 passed a paid tool whose call ran into the wait in a fault case: silence looked like a refusal.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the tool answers when a settlement goes wrong: no answer at all passed too.",
   "mended_in": "2.2.0",
   "task": "XC-499",
   "tests": [
    {
     "file": "ts/test/mcp-transport.test.ts",
     "name": "X2: a paid tool that never answers a call is no pass: the case is unsupported, with the reason"
    }
   ]
  },
  {
   "id": "K28",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R10"
   ],
   "wrong": "R10 passed any receipt that said success, one that the shop had written itself too.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the receipt names the settlement of this payment.",
   "mended_in": "2.2.0",
   "task": "XC-505",
   "tests": [
    {
     "file": "ts/test/header-names-the-settlement.test.ts",
     "name": "R10 fails a header that names another settlement or none, and passes the one that names this payment's"
    }
   ]
  },
  {
   "id": "K29",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P3",
    "P4"
   ],
   "wrong": "P4 said nothing of the burn address, nor of a dead address in `upto` and `batch-settlement` offers, and P3 nothing of a resource on a name that is reserved for examples.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that somebody can be paid at `payTo`, or that the resource is on a real name: look at both yourself.",
   "mended_in": "2.2.0",
   "task": "XC-506",
   "tests": [
    {
     "file": "ts/test/dead-pay-to.test.ts",
     "name": "every scheme that pays to the pay-to is warned of, and one we do not know is not"
    },
    {
     "file": "tests/test_dead_pay_to.py",
     "name": "test_each_known_dead_address_is_warned_of_with_its_reason"
    }
   ]
  },
  {
   "id": "K30",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "P1"
   ],
   "only_in": "x402conf",
   "wrong": "The Python command passed P1 on an answer that broke off inside its head or its body.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the whole answer came: one that broke off passed too.",
   "mended_in": "2.2.0",
   "task": "XC-504",
   "tests": [
    {
     "file": "tests/test_broken_first_answer.py",
     "name": "test_an_answer_that_breaks_off_is_no_pass_of_p1"
    }
   ]
  },
  {
   "id": "K31",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R15"
   ],
   "wrong": "R15 failed a server that settles when the paid handler answers with a redirect. The specification names no redirect, and the stock packages settle there.",
   "beside": [
    "fail"
   ],
   "sentence": "If only the redirect was charged, and no 5xx and no throw, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-451",
   "tests": [
    {
     "file": "ts/test/delivery-r36.test.ts",
     "name": "R36 control: the stock server passes, and one that settles a redirect passes"
    }
   ]
  },
  {
   "id": "K32",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R18"
   ],
   "wrong": "R18 failed a server that gives the stored answer of its one settlement again.",
   "beside": [
    "fail"
   ],
   "sentence": "If your server gave the stored answer of its one settlement again and settled nothing more, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-451",
   "tests": [
    {
     "file": "ts/test/pending.test.ts",
     "name": "R18 control: the stored answer of one settlement given each time passes"
    }
   ]
  },
  {
   "id": "K33",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R14"
   ],
   "wrong": "R14 failed a server that asks /settle again after a crash, hears `duplicate_settlement` and delivers. Asking again is no fault by itself.",
   "beside": [
    "fail"
   ],
   "sentence": "If your server asked /settle a second time after the crash and nothing was charged twice, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-451",
   "tests": [
    {
     "file": "ts/test/delivery.test.ts",
     "name": "R14 control: a server that asks again after a crash, hears duplicate and delivers passes"
    }
   ]
  },
  {
   "id": "K34",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "F14a",
    "F16"
   ],
   "wrong": "The good example in these checks was valid until 2100, so a facilitator that refuses an overlong window, as F20 asks, failed both.",
   "beside": [
    "fail"
   ],
   "sentence": "If your facilitator refused the check's own good example for its long window, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-451",
   "tests": [
    {
     "file": "tests/test_controls_agree.py",
     "name": "test_a_facilitator_that_refuses_a_long_window_passes_f14a_and_f16"
    }
   ]
  },
  {
   "id": "K35",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R18"
   ],
   "wrong": "R18 failed a shop that asks again, hears \"duplicate\", answers 409 and names the payment. That answer is right for a shop that can't look the transfer up.",
   "beside": [
    "fail"
   ],
   "sentence": "If your shop answered 409 and named the payment, nothing was charged twice, and the line names no other case, this red line can be left as it is: do not serve to make it green.",
   "mended_in": "2.2.0",
   "task": "XC-458",
   "tests": [
    {
     "file": "ts/test/duplicate-word.test.ts",
     "name": "R18 passes a shop that names the payment on duplicate and says that the buyer has nothing yet"
    }
   ]
  },
  {
   "id": "K36",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "R14",
    "R18",
    "docs/FIXES.md",
    "ts/example/hardened-server.ts"
   ],
   "wrong": "The fix text told a shop to serve when /settle answers `duplicate_settlement`. The word says that a payment was seen before, not that it was paid.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line was wrong: \"duplicate\" is not \"paid\". Look for the transfer to your own address before you serve, and until then answer 409 and name the payment.",
   "mended_in": "2.2.0",
   "task": "XC-458",
   "tests": [
    {
     "file": "ts/test/duplicate-word.test.ts",
     "name": "a duplicate without a transfer to us is never served, and the payment is named"
    }
   ]
  },
  {
   "id": "K37",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "R3",
    "R9",
    "R12",
    "R20d",
    "R27",
    "X2",
    "docs/FIXES.md"
   ],
   "wrong": "Six fix texts left out that a buyer may have paid when /settle gave no answer. Whoever followed them to the letter made a new offer there.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line was incomplete: once /settle was asked and gave no answer, name the payment, keep it open and make no new offer.",
   "mended_in": "2.2.0",
   "task": "XC-458",
   "tests": [
    {
     "file": "ts/test/lost-answer-texts.test.ts",
     "name": "XC-458: after a lost answer the old words made an honest buyer pay twice, and the words of today don't"
    }
   ]
  },
  {
   "id": "K38",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "C11"
   ],
   "wrong": "C11 counted requests that carry a payment and called them payments: a buyer that sent one signed payment three times was told that it had paid three times.",
   "beside": [
    "fail"
   ],
   "sentence": "If your client sent the same signed payment again and signed no new one, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-495",
   "tests": [
    {
     "file": "ts/test/client-repeat.test.ts",
     "name": "C11: a buyer that sends one signed payment again is not counted as paying again"
    }
   ]
  },
  {
   "id": "K39",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/hardened-server.ts"
   ],
   "wrong": "The example took an answer of /settle as final that said success and named no transaction. If you copied it, take the new file.",
   "mended_in": "2.2.0",
   "task": "XC-496",
   "tests": [
    {
     "file": "ts/test/duplicate-word.test.ts",
     "name": "the model server takes a settlement as final only when the answer names a transaction and the offer's network"
    }
   ]
  },
  {
   "id": "K40",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R12",
    "R13",
    "R19",
    "R20a",
    "R20c",
    "R21",
    "D1"
   ],
   "wrong": "The check said `unsupported` for something optional that the shop's own answer shows it does not offer, and the run read `complete: false`.",
   "beside": [
    "unsupported"
   ],
   "sentence": "If you don't offer what it names (the payment-identifier extension, an upfront or escrow flow, Permit2, a discovery endpoint), this line can be left as it is: each is optional.",
   "mended_in": "2.2.0",
   "task": "XC-497",
   "tests": [
    {
     "file": "ts/test/not-offered.test.ts",
     "name": "the sound example with every flag ends complete: what it does not offer is not applicable"
    }
   ]
  },
  {
   "id": "K41",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "X1",
    "X2"
   ],
   "wrong": "X1 failed a sound paid tool that answers on an event stream and leaves it open, and X2 could not grade one.",
   "beside": [
    "fail",
    "unsupported"
   ],
   "sentence": "If your tool answers on an event stream that stays open, this line can be left as it is until you have run it again with a newer release.",
   "mended_in": "2.2.0",
   "task": "XC-503",
   "tests": [
    {
     "file": "ts/test/mcp-transport.test.ts",
     "name": "an answer on an event stream that stays open is the answer: a sound tool passes, one that serves without a settlement fails"
    }
   ]
  },
  {
   "id": "K42",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R20b"
   ],
   "wrong": "The client check failed a buyer that sent the same payment again and was charged once, whenever the shop refused the second try with 409.",
   "beside": [
    "fail"
   ],
   "sentence": "If this run graded a buyer's client that sent the same payment again and was charged once, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "ts/test/retry.test.ts",
     "name": "R20b client: a buyer that sends the same payment again passes also where the shop refuses the second try"
    }
   ]
  },
  {
   "id": "K43",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R14"
   ],
   "wrong": "The probe ended a server, waited for its shell alone, and started it again while the old process was still leaving. A sound shop that holds a lock or a port failed.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says that the restarted server did not answer, this red line can be left as it is until you have run it again with a newer release.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "ts/test/delivery.test.ts",
     "name": "the probe's kill is over when every process of the server is gone, not when its shell is"
    }
   ]
  },
  {
   "id": "K44",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R31"
   ],
   "wrong": "R31 judged only the first 400 characters of an error, and it could not reach a shop at an IPv6 address: a sound shop with a long error text, or at such an address, failed.",
   "beside": [
    "fail"
   ],
   "sentence": "If your error text is longer than 400 characters, or your address is an IPv6 one, this red line can be left as it is until you have run it again with a newer release.",
   "mended_in": "2.2.0",
   "task": "XC-525",
   "tests": [
    {
     "file": "ts/test/duplicate-headers.test.ts",
     "name": "R31 passes a refusal whose error stands behind a long text, and fails a server that breaks its answer off"
    }
   ]
  },
  {
   "id": "K45",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "R23",
    "R31",
    "W1",
    "W2",
    "W3"
   ],
   "wrong": "These checks spoke plain http to an https address: a test payment or a signed sign-in went out in the clear.",
   "beside": [
    "pass",
    "fail"
   ],
   "sentence": "If your address is an https one, what this check sent went out unencrypted, a payment signed with a throwaway key or a signed sign-in, and this line says little of your server. Run it again with a newer release.",
   "mended_in": "2.2.0",
   "task": "XC-525",
   "tests": [
    {
     "file": "ts/test/https-senders.test.ts",
     "name": "an https address is asked by TLS, and nothing goes out in the clear"
    }
   ]
  },
  {
   "id": "K46",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "P4",
    "the badge line"
   ],
   "wrong": "'All checks passed. Add the badge' stood under a warning that only the report's detail held, such as a pay-to address at which every payment is lost.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that no warning stands: look for one in the detail of this line.",
   "mended_in": "2.2.0",
   "task": "XC-483",
   "tests": [
    {
     "file": "tests/test_warnings_seen.py",
     "name": "test_no_badge_is_offered_while_a_warning_stands"
    }
   ]
  },
  {
   "id": "K47",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "exit code",
   "where": [
    "P6",
    "P7"
   ],
   "only_in": "x402conf-svm",
   "wrong": "`x402conf-svm resource` ended with 1 on a failed P6 or P7, which are warnings, while its report said pass.",
   "beside": [
    "fail"
   ],
   "sentence": "This line is a warning and fails no run: the exit code 1 it gave can be left as it is, and the warning is still worth a look.",
   "mended_in": "2.2.0",
   "task": "XC-507",
   "tests": [
    {
     "file": "tests/test_fail_on_warning.py",
     "name": "test_a_failed_warning_ends_with_0_and_is_called_a_warning_in_both_languages"
    }
   ]
  },
  {
   "id": "K48",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "F10",
    "F11",
    "R18",
    "docs/FIXES.md",
    "docs/USING.md"
   ],
   "wrong": "The page told a facilitator to record a payment at the first /verify and, one entry later, to record nothing there; it named a Solana payment by its memo, which is no name; and a command on another page starts a file that no release holds.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line contradicted itself or named a Solana payment by its memo: a facilitator records nothing at /verify, and a memo is no name. Read the text of today.",
   "mended_in": "2.2.0",
   "task": "XC-500",
   "tests": [
    {
     "file": "tests/test_fix_page_rules.py",
     "name": "test_f10_and_f11_say_one_thing_and_our_reference_does_it"
    },
    {
     "file": "tests/test_fix_page_rules.py",
     "name": "test_r18_does_not_tell_a_seller_to_find_a_solana_payment_by_its_memo"
    }
   ]
  },
  {
   "id": "K49",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/crash-server.ts",
    "ts/example/record-server.ts",
    "ts/example/replica-server.ts",
    "ts/example/retry-server.ts",
    "ts/example/mcp-server.ts"
   ],
   "wrong": "Five examples made a new offer to a buyer whose payment may have moved, one of them charged two requests with one payment identifier twice, and one ended on a payment header that can't be read. If you copied one, take the new file.",
   "mended_in": "2.2.0",
   "task": "XC-501",
   "tests": [
    {
     "file": "ts/test/lost-answer-texts.test.ts",
     "name": "no example says NO MODEL FOR A LOST ANSWER, and the five keep a payment open"
    },
    {
     "file": "ts/test/example-strangers.test.ts",
     "name": "a payment header that can't be read gets a 402, and the record example goes on selling"
    }
   ]
  },
  {
   "id": "K50",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/",
    "examples/express",
    "examples/hono",
    "examples/next",
    "examples/fastapi",
    "examples/flask",
    "examples/go"
   ],
   "wrong": "Sixteen small shops and the six folders to copy made a new offer to a buyer whose payment may have gone through when the answer of /settle was lost. If you copied one, take the new file.",
   "mended_in": "2.2.0",
   "task": "XC-502",
   "tests": [
    {
     "file": "ts/test/examples-open-payment.test.ts",
     "name": "after a lost answer of /settle no new offer comes for that payment, whatever /verify says of it"
    }
   ]
  },
  {
   "id": "K51",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "examples/fastapi",
    "examples/flask",
    "examples/go"
   ],
   "wrong": "These shops served a request that carries the same payment header twice, which our own R31 fails. If you copied one, take the new file.",
   "mended_in": "2.2.0",
   "task": "XC-526",
   "tests": [
    {
     "file": "tests/test_examples_open_payment.py",
     "name": "test_every_folder_under_examples_is_started_here_or_named_with_its_reason"
    }
   ]
  },
  {
   "id": "K52",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/retry-server.ts",
    "ts/example/replica-server.ts"
   ],
   "wrong": "Both charged twice when the answer of /settle was lost and the buyer signed a new payment under the same payment identifier. If you copied one, take the new file.",
   "mended_in": "2.2.0",
   "task": "XC-460",
   "tests": [
    {
     "file": "ts/test/money-stories.test.ts",
     "name": "every shop is right in every story, or fails the rows it declares and no other"
    }
   ]
  },
  {
   "id": "K53",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/",
    "examples/"
   ],
   "wrong": "The examples were paid at addresses that belong to somebody else or to nobody. If you copied one, put your own address there.",
   "mended_in": "2.2.0",
   "task": "XC-523",
   "tests": [
    {
     "file": "tests/test_example_pay_to.py",
     "name": "test_no_example_is_paid_at_an_address_that_is_not_the_readers"
    }
   ]
  },
  {
   "id": "K54",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "--share"
   ],
   "wrong": "A case shared with this release can hold more than the suite's own words, a path or a token of your server among them. If you shared one, look at it again.",
   "mended_in": "2.2.0",
   "task": "XC-445",
   "tests": [
    {
     "file": "tests/test_shared_case.py",
     "name": "test_no_planted_word_is_in_the_case"
    }
   ]
  },
  {
   "id": "K55",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "the Action's comment"
   ],
   "wrong": "On a pull request the Action updated the first comment that carried its marker, whoever had written it.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "tests/test_comment_is_ours.py",
     "name": "test_a_marker_in_somebody_elses_comment_is_left_alone"
    }
   ]
  },
  {
   "id": "K56",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "x402conf parity"
   ],
   "wrong": "A Python environment whose installation broke off once was kept as good for ever, and each later run ended without its packages.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "tests/test_parity.py",
     "name": "test_a_venv_whose_install_failed_is_made_again"
    }
   ]
  },
  {
   "id": "K57",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "--min-interval"
   ],
   "wrong": "The pause between two requests to somebody else's host was counted from the moment the first was sent, so two could arrive closer together than the pause we promise; one gap of 4.99 seconds was seen.",
   "mended_in": "2.2.0",
   "task": "XC-528",
   "tests": [
    {
     "file": "ts/test/pace.test.ts",
     "name": "pace: a slow connection and a fast one still arrive the whole interval apart"
    }
   ]
  },
  {
   "id": "K58",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "ts/example/hardened-server.ts"
   ],
   "wrong": "The example kept its record of payments in memory: after a restart it made a new offer to a buyer who had paid. If you copied it, take the new file and the one beside it, which keeps the record on the disk.",
   "mended_in": "2.2.0",
   "task": "XC-487",
   "tests": [
    {
     "file": "ts/test/duplicate-word.test.ts",
     "name": "after a restart the model server with its file makes no new offer in any words of the service, and without one only its end note's"
    }
   ]
  },
  {
   "id": "K59",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "wrong advice",
   "where": [
    "R2",
    "R18",
    "R20a",
    "R20c",
    "R20d",
    "R35",
    "docs/FIXES.md"
   ],
   "wrong": "The texts on a repeated or an unsure payment left out two things: that the payment is written down before /settle is asked, and that a payment without a clear yes is not free. A shop that did the words and nothing more could sell one payment twice or offer again to a buyer who had paid.",
   "beside": [
    "fail"
   ],
   "sentence": "The advice for this line was incomplete: write the payment down before you ask /settle, and name a payment without a clear yes instead of offering again. Read the text of today.",
   "mended_in": "2.2.0",
   "task": "XC-473",
   "tests": [
    {
     "file": "ts/test/fix-texts-run.test.ts",
     "name": "each seller entry has a shop that does its words and is right in every story"
    }
   ]
  },
  {
   "id": "K60",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "probe --log"
   ],
   "wrong": "The file that `probe --log` writes held the signed test payments and a sign-in in full, though the text beside the option spoke of hidden values. The probe signs with a throwaway key that holds nothing. If a key of your own was used in such a run, treat the file as one with a secret in it.",
   "mended_in": "2.2.0",
   "task": "XC-474",
   "tests": [
    {
     "file": "ts/test/request-log.test.ts",
     "name": "probe and client write one line for each request and no payment header's value"
    },
    {
     "file": "ts/test/request-log.test.ts",
     "name": "a sign-in, and a payment in the body of a tool's call, are not written, and no answer that repeats them"
    }
   ]
  },
  {
   "id": "K61",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "F11"
   ],
   "wrong": "F11 passed a payment service that keeps, at /verify, a hash of the request it was first asked about, and then refuses the payment for the request it was made for.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that a payment first asked about for another request can still be settled for its own.",
   "mended_in": "2.2.0",
   "task": "XC-473",
   "tests": [
    {
     "file": "tests/test_offline.py",
     "name": "test_the_fix_text_of_f10_passes_f11"
    }
   ]
  },
  {
   "id": "K62",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "C11"
   ],
   "wrong": "A buyer that sent one Permit2 payment again, with its nonce written as a decimal and then as a hex number, was told that it had paid twice.",
   "beside": [
    "fail"
   ],
   "sentence": "If your client sent one Permit2 payment again with its nonce written in another way, this red line can be left as it is: it is one payment.",
   "mended_in": "2.2.0",
   "task": "XC-490",
   "tests": [
    {
     "file": "ts/test/client-repeat.test.ts",
     "name": "one payment in two spellings is one, and two nonces are two"
    }
   ]
  },
  {
   "id": "K63",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "C6"
   ],
   "wrong": "A client that bought the content and handed its caller a receipt with a network and no amount was failed for the price it reports. It reports none.",
   "beside": [
    "fail"
   ],
   "sentence": "If your client hands on a receipt that names no amount, this red line can be left as it is: it reports no price.",
   "mended_in": "2.2.0",
   "task": "XC-490",
   "tests": [
    {
     "file": "ts/test/client-price.test.ts",
     "name": "C6 a client that bought and hands back a receipt without an amount reports no price; one that names the body's network still fails"
    }
   ]
  },
  {
   "id": "K64",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R12",
    "R13",
    "R23"
   ],
   "wrong": "R12, R13 and R23 failed a shop that offers no payment on a network the probe can pay on, though their own words said that nothing was graded there: a sound shop on a main network alone was told that it had failed.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says that the route or a replica did not answer 402 with an exact offer, this red line can be left as it is: nothing was graded there.",
   "mended_in": "2.2.0",
   "task": "XC-489",
   "tests": [
    {
     "file": "ts/test/ungraded-routes.test.ts",
     "name": "R12, R13 and R23 grade nothing, and fail nothing, where a route has no offer that the probe can pay"
    }
   ]
  },
  {
   "id": "K65",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "X2"
   ],
   "wrong": "X2 failed a paid tool that gives the answer again which a payment has bought, out of its record, without a second settlement. R18 and R35 ask a shop for just that.",
   "beside": [
    "fail"
   ],
   "sentence": "If the only case it names is `duplicate`, and your tool gave the stored answer of that very payment and settled nothing more, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-489",
   "tests": [
    {
     "file": "ts/test/mcp-transport.test.ts",
     "name": "X2: the same payment again may get the answer it bought, with its own receipt and without a second settle; anything else for it fails"
    }
   ]
  },
  {
   "id": "K66",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "other",
   "where": [
    "probe --cheap and --expensive",
    "probe --by-method",
    "probe --by-query",
    "probe --body-cheap and --body-dear",
    "x402conf-svm upto",
    "x402conf-svm batch"
   ],
   "wrong": "Where a shop asks a price that is no whole number, such as 1.5, the run broke off with the words 'the probe crashed' and the exit code 2. What was asked before that stands in the report; what comes after it was not asked.",
   "mended_in": "2.2.0",
   "task": "XC-532",
   "tests": [
    {
     "file": "ts/test/nonsense-price.test.ts",
     "name": "a price that is no whole number ends no run where two prices are compared: R11, R11c, R11d, R11g and R11h"
    },
    {
     "file": "ts/test/nonsense-price.test.ts",
     "name": "two sound prices that are the same stay a failure where two different ones were promised"
    },
    {
     "file": "ts/test/nonsense-price.test.ts",
     "name": "a price that is no whole number ends no run of upto and batch-settlement, and nothing is paid for it"
    }
   ]
  },
  {
   "id": "K67",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R9"
   ],
   "wrong": "R9 sent one payment whose settlement is refused, and never several of one payer at the same moment. A server that serves a refused payment because another one of the same payer was settled just then passed.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with several payments of one payer that come together: serve each on the success of its own /settle.",
   "mended_in": "2.2.0",
   "task": "XC-537",
   "tests": [
    {
     "file": "ts/test/one-balance.test.ts",
     "name": "R9 catches a server that serves a refused payment because another one of the same payer was settled"
    }
   ]
  },
  {
   "id": "K68",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R21"
   ],
   "wrong": "R21 never looked at whom the receipt names. A server that takes the payer from an authorization that nobody signed, beside the signed one, passed.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show whom your receipt names as the payer: take it from the answer of /settle.",
   "mended_in": "2.2.0",
   "task": "XC-540",
   "tests": [
    {
     "file": "ts/test/preempt.test.ts",
     "name": "R21 catches a server that names a stranger as the payer, Base Sepolia"
    }
   ]
  },
  {
   "id": "K69",
   "releases": [
    "1.3.1",
    "1.4.0",
    "1.5.0",
    "1.6.0",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "releases_note": "the releases between the ones named were not looked at, nor were those before them",
   "kind": "let pass",
   "where": [
    "R2"
   ],
   "wrong": "R2 passed a shop that had sold once and then answered the request that decides with an error, a limit, a 404 or nothing. Nobody had seen what the shop does with it.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with the request that decides if the report has a 5xx, 404, 408, 425, 429 or 0 for it: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R2, both of them: the sound shop passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R2, the second one: the sound shop passes, and one that says nothing at the request that decides is not graded"
    }
   ]
  },
  {
   "id": "K70",
   "releases": [
    "1.5.0",
    "1.6.0",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "releases_note": "the releases between the ones named were not looked at, nor were those before them",
   "kind": "let pass",
   "where": [
    "R12",
    "R13",
    "R16"
   ],
   "wrong": "R12, R13 and R16 (but for no answer at all, which R16 failed) passed a shop that had sold once and then answered the request that decides with an error, a limit, a 404 or nothing. Nobody had seen what the shop does with it.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with the request that decides if the report has a 5xx, 404, 408, 425, 429 or 0 for it: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R12: the sound shop passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R13: the sound shop passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R16: the sound shop passes, and one that says nothing at the request that decides is not graded"
    }
   ]
  },
  {
   "id": "K71",
   "releases": [
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "releases_note": "the releases between the ones named were not looked at, nor were those before them",
   "kind": "let pass",
   "where": [
    "R28",
    "R30"
   ],
   "wrong": "R28 passed a shop that had sold once and then answered the request that decides with an error, a limit, a 404 or nothing. Nobody had seen what the shop does with it. R30 passed for the receipt that it had read, and did not say that the failed settlement had got no word.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with the request that decides if the report has a 5xx, 404, 408, 425, 429 or 0 for it: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R35: the sound shop passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R16: 501, 404 and 405 are words for HEAD, and R30 passes for the receipt it read and names the half it did not see"
    }
   ]
  },
  {
   "id": "K72",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "R35 is new in 2.1.0; of the others the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R35",
    "R15",
    "R11g",
    "W1",
    "W2",
    "W3",
    "B1",
    "X2"
   ],
   "wrong": "R35, R15, R11g, W1, W2, W3, B1 and X2 passed a shop that had sold once and then answered the request that decides with an error, a limit, a 404 or nothing. Nobody had seen what the shop does with it.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with the request that decides if the report has a 5xx, 404, 408, 425, 429 or 0 for it: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R35: the sound shop passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R15: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R11g: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "W1: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "W2: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "W3: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "B1: its sound server passes, and one that says nothing at the request that decides is not graded"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "X2: its sound server passes, and one that says nothing at the request that decides is not graded"
    }
   ]
  },
  {
   "id": "K73",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R14",
    "R23",
    "R20a",
    "R20b",
    "R20c"
   ],
   "wrong": "R14, R20a, R20b, R20c and R23 took a 2xx with nothing in it, and without the name of the settlement, for the earlier result.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the buyer gets what was bought if your server answers the payment that comes again with an empty 2xx.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R14: an empty 200 after the restart is not 'delivered'"
    },
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R23: an empty 200 to the payment sent again is neither the settled result nor a refusal; a 204 that names the settlement is the result"
    },
    {
     "file": "ts/test/retry.test.ts",
     "name": "R20a, R20b and R20c: an empty 2xx that names no settlement is no earlier result, and no refusal either"
    }
   ]
  },
  {
   "id": "K74",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "every release since 1.7.0 has it, the first with B1",
   "kind": "false alarm",
   "where": [
    "B1"
   ],
   "wrong": "B1 failed a shop on EVM that checks a voucher's signature or its channel's id itself, as the scheme allows. The suite's vouchers carried random signatures, and a channel's id did not belong to its configuration.",
   "beside": [
    "fail"
   ],
   "sentence": "If the only thing it says is that a valid deposit or a valid voucher was not served, and your server checks vouchers itself, this red line can be left as it is: the voucher was not signed.",
   "mended_in": "2.2.0",
   "task": "XC-542",
   "tests": [
    {
     "file": "ts/test/schemes.test.ts",
     "name": "B1 control: a shop on the stock scheme server serves each usual voucher once and refuses both other forms"
    }
   ]
  },
  {
   "id": "K75",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "every release since 1.7.0 has it, the first with U1 and U2",
   "kind": "false alarm",
   "where": [
    "U1",
    "U2"
   ],
   "wrong": "U1 and U2 failed a shop on EVM that checks the signature of an upto payment itself. The suite's payments carried random signatures, so such a shop refused them.",
   "beside": [
    "fail"
   ],
   "sentence": "If U1 says that the paid request was not served, and your server checks the signature itself, this red line can be left as it is: the payment was not signed.",
   "mended_in": "2.2.0",
   "task": "XC-538",
   "tests": [
    {
     "file": "ts/test/signer.test.ts",
     "name": "signer: an upto payment's signature is the payer's over what the scheme signs, by viem"
    }
   ]
  },
  {
   "id": "K76",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "every release since 1.7.0 has it, the first with B2 and B3",
   "kind": "false alarm",
   "where": [
    "B2",
    "B3"
   ],
   "wrong": "B2 and B3 failed a shop on EVM that claims as the scheme writes it, with the channel's configuration in each claim. The suite's stand-in looked for the channel's id there and took such a claim for one of no channel.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says that a channel was claimed 0 times or that no claim named the channel, and your claims hold the channel's configuration, this red line can be left as it is until you have run it again with 2.2.0: the claims were not read, so it says nothing of them.",
   "mended_in": "2.2.0",
   "task": "XC-543",
   "tests": [
    {
     "file": "ts/test/schemes.test.ts",
     "name": "B4 control: a shop on the stock scheme server passes, whether it refuses the voucher or serves and claims it"
    }
   ]
  },
  {
   "id": "K77",
   "releases": [
    "1.5.0",
    "1.6.0",
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "kind": "false alarm",
   "where": [
    "R15"
   ],
   "wrong": "R15 failed every server on the `upfront` flow: it called a /settle before a failed answer wrong. In that flow the payment is settled before the handler runs (V2 6.1).",
   "beside": [
    "fail"
   ],
   "sentence": "If your offer names the flow `upfront` or `escrow`, and the failed answer names the transaction in PAYMENT-RESPONSE or its body, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-581",
   "tests": [
    {
     "file": "ts/test/upfront.test.ts",
     "name": "R36 control: a stock upfront shop that settles before its handler and names the transaction in the failed answer passes"
    }
   ]
  },
  {
   "id": "K78",
   "releases": [
    "1.6.0",
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "kind": "false alarm",
   "where": [
    "R19"
   ],
   "wrong": "On an `upfront` route R19 failed a server for the status of its refusal: 409 after a settlement that failed, or 403 or 409 for a payment signed for a flow that the route doesn't offer. Nothing ran and nothing was handed out, which is what R19 asks.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says only that a failed check was answered with another status than 402, or that a payment for a foreign flow got another than 402 or 400, and nothing was served, this red line can be left as it is.",
   "mended_in": "2.2.0",
   "task": "XC-589",
   "tests": [
    {
     "file": "ts/test/flow-status.test.ts",
     "name": "R19 fails no sound shop for the status of a refusal: 409, 403 and 422 pass in each refusal case, and the status is told"
    }
   ]
  },
  {
   "id": "K79",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R11a",
    "R11b",
    "R11c",
    "R11d",
    "R11e"
   ],
   "wrong": "R11a, R11b, R11c and R11d passed a shop that answered the payment for other terms with an error, a limit or a 404, and R11e one that answered an odd spelling of the address with an error or a limit. Nobody had seen a refusal. When no answer came at all, the run broke off.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does with such a request if the report has a 5xx, 408, 425 or 429 for it, or a 404 in R11a to R11d: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/binding-no-word.test.ts",
     "name": "R11a and R11b give no pass where the payment that decides got an error, a limit or silence"
    },
    {
     "file": "ts/test/binding-no-word.test.ts",
     "name": "R11c and R11d give no pass where the payment that decides got an error, a limit or silence"
    },
    {
     "file": "ts/test/binding-no-word.test.ts",
     "name": "R11e gives no pass where a spelling got an error, a limit or silence, and names it"
    }
   ]
  },
  {
   "id": "K80",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "U1",
    "U2"
   ],
   "wrong": "U1 and U2 failed a shop that refused the paid request and settled nothing for it, such as one whose meter gave a number that is no charge. Nobody was charged, so there was nothing to hold against the maximum.",
   "beside": [
    "fail"
   ],
   "sentence": "If U1 says that the paid request was not served and nothing was settled, this red line can be left as it is: no charge was seen. Run it again with a request that your server serves.",
   "mended_in": "2.2.0",
   "task": "XC-538",
   "tests": [
    {
     "file": "ts/test/schemes.test.ts",
     "name": "U1 and U2 fail no shop that refused the paid request and settled nothing: nobody was charged, and nothing is graded"
    }
   ]
  },
  {
   "id": "K81",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R20a",
    "R20b",
    "R20c"
   ],
   "wrong": "R20a, R20b and R20c failed a shop when the retry got an error, a limit, a redirect or no answer, although the buyer was charged once. None of these says that the buyer's result is lost, and none that it is there.",
   "beside": [
    "fail"
   ],
   "sentence": "If the report shows a 5xx, 408, 425, 429, a 3xx or 0 for the retry and successful_settles is 1, this red line can be left as it is until the run was made again. If successful_settles is more than 1, the buyer was charged twice: that is real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/retry.test.ts",
     "name": "R20a, R20b and R20c: an error, a limit or a redirect at the retry is no word, and no failure"
    }
   ]
  },
  {
   "id": "K82",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R14"
   ],
   "wrong": "R14 failed a server whose answer after the restart was a limit, a wait or silence, although the payment had settled once. That is no refusal, and nobody had seen how the server tells a buyer who has paid.",
   "beside": [
    "fail"
   ],
   "sentence": "If each crash point with problems shows 408, 425, 429 or 0 after the restart and settlements is 1, this red line can be left as it is until the run was made again. If settlements is more than 1, the payment settled twice: that is real, and so is a 402 or a bare 5xx.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R14: a limit or silence after the restart is no refusal, and a bare 500 that names nothing is this check's fault as before"
    }
   ]
  },
  {
   "id": "K83",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R17"
   ],
   "wrong": "R17 failed a server when the unpaid request after the sale got an error, a limit or no answer, or when the paid request was not served at all. No goods had gone to anybody without a payment.",
   "beside": [
    "fail"
   ],
   "sentence": "If it says that the unpaid request after the paid one got a 5xx, 404, 408, 425, 429 or 0 and not 402, or that the paid request was not served, this red line can be left as it is until the run was made again: no leak was seen. If it says that the paid response leaked or is not marked, that is real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R17: an unpaid look that got an error, a limit or silence saw nothing, and a sale that was not served left nothing to leak"
    }
   ]
  },
  {
   "id": "K84",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R23"
   ],
   "wrong": "R23 failed a server when the payment that came again got an error, a limit or no answer, although the buyer was charged once. None of these says that the result is lost, and none that it is there.",
   "beside": [
    "fail"
   ],
   "sentence": "If the report shows a 5xx, 404, 408, 425, 429 or 0 for the payment sent again and successful_settles is 1, this red line can be left as it is until the run was made again. If successful_settles is more than 1, the buyer was charged twice: that is real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-checks.test.ts",
     "name": "R23: an error, a limit or silence to the payment sent again is neither the settled result nor a refusal, and a plain refusal loses the result"
    }
   ]
  },
  {
   "id": "K85",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "B1"
   ],
   "wrong": "B1 failed a shop when a sound deposit or voucher got an error, a limit or no answer. That refuses nothing.",
   "beside": [
    "fail"
   ],
   "sentence": "If the only thing it says is that a valid deposit or a valid voucher was not served, and each one that it names got 503, 429 or 0, or was refused after such a one on the same channel, this red line can be left as it is until the run was made again. A spent voucher that was served, a wrong charge, and a plain refusal with nothing of that kind before it are real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/schemes.test.ts",
     "name": "B1, B2 and B3 fail no sound shop for a voucher that got an error, a limit or silence, and name it"
    }
   ]
  },
  {
   "id": "K86",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "B2",
    "B3"
   ],
   "wrong": "B2 and B3 looked for a claim on every channel, also on one where no voucher had been served because the request had got an error, a limit or no answer. Nothing was owed there.",
   "beside": [
    "fail"
   ],
   "sentence": "If the only thing it says is that run 1 claimed a channel 0 times, and B1's list of requests shows no served voucher of that channel, or that run 3 has no claim or no item for a channel whose last voucher in that list got 503, 429 or 0, or that run 1 claimed a channel at the amount of a voucher that got 503, 429 or 0 in that list, this red line can be left as it is until the run was made again. A channel with a served voucher that was claimed 0 times, one that was claimed twice, any other amount than that of such a voucher or of the last served one, and a claim in run 2 are real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/schemes.test.ts",
     "name": "B1, B2 and B3 fail no sound shop for a voucher that got an error, a limit or silence, and name it"
    }
   ]
  },
  {
   "id": "K87",
   "releases": [
    "1.5.0",
    "1.6.0",
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "kind": "other",
   "where": [
    "R22"
   ],
   "wrong": "R22 was called normative. No rule of x402 names the status of a paid answer. Its verdict was right as a good practice of HTTP.",
   "beside": [
    "fail"
   ],
   "sentence": "This line is a good practice of HTTP and no rule of x402: your server doesn't break the specification by it.",
   "mended_in": "2.2.0",
   "task": "XC-566",
   "tests": [
    {
     "file": "tests/test_traceability.py",
     "name": "test_r22_rests_on_no_rule_of_x402"
    }
   ]
  },
  {
   "id": "K88",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R0",
    "R11",
    "R11c",
    "R11d",
    "R11f",
    "R12",
    "R13",
    "R16a",
    "R20",
    "R25",
    "G1",
    "R22",
    "R24",
    "R29",
    "R32",
    "X1"
   ],
   "wrong": "These checks failed a shop when a request without a payment, which they send first, got an error, a limit or no answer. That says nothing of what the shop asks for.",
   "beside": [
    "fail"
   ],
   "sentence": "If the report shows a 5xx, 408, 425, 429, 0 or no status for a request without a payment (R16a: the HEAD, R32: the preflight, G1: the message to the agent, X1: `initialize` or the unpaid call), or R11, R11c, R11d and R11f say that a route did not answer 402 while your server's log has such an answer, and no handler ran for it, this red line can be left as it is until the run was made again. If the second run says the same, it is real: your route names no price. A 404, a 405 and a 2xx there are real at once.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "an error, a limit or silence to the unpaid request fails no shop: R0, R11, R11c, R11d, R11f, R12, R13, R16a, R20 and R25"
    },
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "an error, a limit or silence fails no shop where the one good purchase lost its answer, or R24 got no 402 to begin with: R10, R24 and R35"
    },
    {
     "file": "ts/test/handler-status.test.ts",
     "name": "R22 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the route, the step and the status"
    },
    {
     "file": "ts/test/unpaid-execution.test.ts",
     "name": "R29 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the status"
    },
    {
     "file": "ts/test/browser-client.test.ts",
     "name": "R32 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the step and the status"
    },
    {
     "file": "ts/test/discovery.test.ts",
     "name": "G1 fails no sound agent for an error, a limit or silence: it is not graded, and the reason names the status"
    },
    {
     "file": "ts/test/mcp-transport.test.ts",
     "name": "X1 fails no sound tool for an error, a limit or silence: it is not graded, and the reason names the step and the status"
    }
   ]
  },
  {
   "id": "K89",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R11",
    "R11f",
    "R19",
    "R20d",
    "R21",
    "R30",
    "U2",
    "W1",
    "W2",
    "W3",
    "R10",
    "R22",
    "R35",
    "X2"
   ],
   "wrong": "These checks buy once, or sign in once, before they ask their own question. When that purchase or that sign-in got an error, a limit or no answer, they failed the shop.",
   "beside": [
    "fail"
   ],
   "sentence": "If the report shows a 5xx, 408, 425, 429 or 0 for the purchase or sign-in that had to succeed (R10: in R1's line; R35: with nobody served), the line says nothing else, and that payment was settled at most once, this red line can be left as it is until the run was made again. So can R21's where `preempted` shows such a status with settle_calls 0 and `preempted_resend` was served and settled once. If the second run says the same, it is real: your server answers a sound payment with an error. Goods without a settlement, a second one, and a plain refusal of a sound payment are real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "an error, a limit or silence to the purchase or the sign-in that had to succeed fails no shop: R11, R11f, R19, R20d, R21, R30, U2, W1, W2 and W3"
    },
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "an error, a limit or silence fails no shop where the one good purchase lost its answer, or R24 got no 402 to begin with: R10, R24 and R35"
    },
    {
     "file": "ts/test/handler-status.test.ts",
     "name": "R22 fails no sound server for an error, a limit or silence: it is not graded, and the reason names the route, the step and the status"
    },
    {
     "file": "ts/test/mcp-transport.test.ts",
     "name": "X2 fails no sound tool whose good call got an error, a limit or silence: it is not graded, and the reason names the call and the status"
    }
   ]
  },
  {
   "id": "K90",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "false alarm",
   "where": [
    "R18",
    "R24",
    "R27",
    "R31"
   ],
   "wrong": "R18 failed a server when a payment that it had named, or had served, came again and got a limit or no answer, and R24, R27 and R31 when one of their requests got a limit. That is no refusal, and nobody had seen how the server tells the buyer.",
   "beside": [
    "fail"
   ],
   "sentence": "If each answer that this line holds against you shows 408, 425 or 429 (R18: also 0), nothing was served for it, `/settle` was not called for it (R18: no payment was settled twice), and the line doesn't say 'settled, never served', this red line can be left as it is until the run was made again with your limit lifted. A bare 5xx, a payment that was settled and never served, and in R24, R27 and R31 also silence, are real.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/pending-limit.test.ts",
     "name": "R18 fails no shop for a limit or silence to a payment it has served, and gives no pass; a bare 500 there stays its fault"
    },
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "a limit in the place of a refusal is no word for R24, R27 and R31, and a payment that went to /settle fails behind it"
    }
   ]
  },
  {
   "id": "K91",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "R21",
    "R23"
   ],
   "wrong": "R23 passed a server that cut the connection itself before it had asked for the settlement: nothing had been tried. R21 passed a server whose answer to a spent payment was an error, a limit or silence.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show what your server does if the report has settled_on_abort 0 (R23), or a 5xx, 404, 408, 425, 429 or 0 for `preempted_resend` or `resend` (R21): run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-588",
   "tests": [
    {
     "file": "ts/test/no-word-released.test.ts",
     "name": "R23 gives no pass where the server cut the connection before /settle, and R21 none where a payment that has to be refused got no word"
    }
   ]
  },
  {
   "id": "K92",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "F21"
   ],
   "wrong": "F21 did not try a Solana payment in which an approval stands in the place of the transfer. A service that said yes to one passed, and no money moves by an approval.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the service refuses an approval in the place of the transfer: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-533",
   "tests": [
    {
     "file": "tests/test_offline.py",
     "name": "test_an_approval_taken_for_a_transfer_is_caught"
    }
   ]
  },
  {
   "id": "K93",
   "releases": [
    "2.1.0"
   ],
   "releases_note": "the releases before it were not looked at",
   "kind": "let pass",
   "where": [
    "F2"
   ],
   "wrong": "F2 did not try a small payment that carries terms of its own with a small price. A service that held the payment against the payer's own terms, and not against the shop's, passed.",
   "beside": [
    "pass"
   ],
   "sentence": "This pass does not show that the service judges a payment by the shop's terms and not by the payer's: run it again with 2.2.0.",
   "mended_in": "2.2.0",
   "task": "XC-577",
   "tests": [
    {
     "file": "tests/test_facilitator_command.py",
     "name": "test_a_price_that_the_payer_wrote_into_his_payment_is_red"
    }
   ]
  },
  {
   "id": "K94",
   "releases": [
    "1.0.0",
    "1.1.0",
    "1.2.0",
    "1.2.1",
    "1.3.0",
    "1.3.1",
    "1.4.0",
    "1.5.0",
    "1.6.0",
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "releases_note": "our stand-in of the payment service since 1.0.0, 1.0.1 included; the examples mcp-server and post-server since 1.7.0, gap-server since 1.8.0",
   "kind": "other",
   "where": [
    "ts/example/mcp-server.ts",
    "ts/example/post-server.ts",
    "ts/example/gap-server.ts",
    "ts/src/double.ts"
   ],
   "wrong": "A caller that hung up in the middle of its request ended the whole program. A shop copied from one of these three examples can be ended by any caller: take the new file, or put the loop that reads the request into a try. Our own stand-in of the payment service had it too: where your server died while it asked, the run could end without a report. No verdict was wrong by it.",
   "mended_in": "2.2.0",
   "task": "XC-590",
   "tests": [
    {
     "file": "ts/test/cut-off.test.ts",
     "name": "a client of the user's own that hangs up in the middle leaves the checks of clients standing"
    },
    {
     "file": "ts/mcp/test/cut-off.test.ts",
     "name": "a caller that hangs up in the middle leaves the hosted server with a paid tier standing"
    },
    {
     "file": "ts/test/cut-off.test.ts",
     "name": "no program of ours reads a request without a thought for a caller that hangs up"
    }
   ]
  },
  {
   "id": "K95",
   "releases": [
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "kind": "other",
   "where": [
    "x402conf parity"
   ],
   "wrong": "The Python environment that the command makes had a copy of the interpreter. A copy of an interpreter that finds its library by its own place never starts: the one that uv installs on macOS, and its 3.10 on Linux when it is started from a virtual environment. The run ended there without a parity result. No verdict was wrong by it.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "tests/test_parity.py",
     "name": "test_the_interpreter_of_a_kept_venv_is_linked_and_not_copied"
    }
   ]
  },
  {
   "id": "K96",
   "releases": [
    "1.4.0",
    "1.5.0",
    "1.6.0",
    "1.7.0",
    "1.7.1",
    "1.7.2",
    "1.8.0",
    "2.0.0",
    "2.1.0"
   ],
   "kind": "other",
   "where": [
    "x402conf-svm client",
    "x402conf-svm probe --retry",
    "x402conf-svm probe --full"
   ],
   "wrong": "The suite stands between a buyer's program and a shop on your own machine, and takes each request on to the shop. While a run lasted, a program on your own machine, or a web page open in its browser that had found the port, could have such a request sent to another host, with what it carried: the test payment, or cookies that another site on your machine had set. Such cookies could reach the shop itself as well. The other host's answer came back under the suite's own address. No verdict was wrong by it.",
   "mended_in": "2.2.0",
   "task": "XC-520",
   "tests": [
    {
     "file": "ts/test/upstream.test.ts",
     "name": "a relay asks the shop it stands before, and no other host that the request line names"
    }
   ]
  }
 ]
};
