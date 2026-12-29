# The monitor: how your own payments end

A check looks at one moment, and an unpaid check never sees a settlement. Your server sees all of them. The monitor counts how
they end, inside your server: settled, refused or unknown.

It is off until you register it, and it costs nothing. The counts stay in your server and go only to the output you write. If
you have several processes, or no metrics of your own, you can have them sent to [a receiver I host](#several-processes-the-hosted-receiver):
that is off as well, until you set its address and a key. A count is no check and changes no result, listing or badge.

## What it does not see

- A payment that was refused at verification, or stopped before the facilitator was asked to settle.
- Whether the buyer got what it paid for.
- Settlements before the last restart, and those of your other processes: each process counts its own, in memory.
- A settlement whose hooks end before the monitor's turn: a hook registered earlier that throws the SDK's
  `AfterSettleAbortError` or returns `recovered`. Register the monitor first.
- A second settlement of the same payment object in the same phase. The first one is counted.

It is for sellers on the TypeScript SDK, and it is tested with the SDK's express middleware, `@x402/express` 2.35.0.

## Switch it on

`server` is your `x402ResourceServer`, the object you give to the payment middleware.

```js
import { paymentMonitor } from "x402-conformance-svm/monitor";

const monitor = paymentMonitor({ output: (counts) => console.log(JSON.stringify(counts)) });
server.onAfterSettle(monitor.afterSettle).onSettleFailure(monitor.settleFailure);
```

`output` is optional and yours: write the counts to a log or to your own metrics. It is called every five minutes, or every
`intervalMs` milliseconds, with the counts that are new since the last call, which may be an empty list. Only one call is open
at a time. A call that fails is not repeated, and its counts stay in `totals()`. Your sales never wait for it. Like any code in
your process, it must not block: a loop that never ends stops the whole server.

`monitor.totals()` gives every count in memory at any time.

`await monitor.flush()` calls the output at once. Use it before your server stops. It answers `true` when the output took the
counts and `false` when it failed or needed more than five seconds. A server that runs only for the length of a request has
no timer it can rely on and must call `flush` itself.

## What a row holds

| Field | What it says |
|---|---|
| `hour` | The hour the settlement ended in, UTC, such as `2026-12-23T01:00Z` |
| `network` | The network of your offer |
| `scheme` | The scheme of your offer |
| `phase` | The SDK's own word for when it settled: `before-handler`, `after-handler` or `cancel` |
| `outcome` | `settled`, `refused` or `unknown` |
| `reason` | One word from the list below, `none` when no reason was given, `other` for any other text |
| `count` | How many |

The outcomes:

- `settled`: the result says success. That is the facilitator's word, or that of a hook of yours that answers in its place.
  The monitor doesn't look at the chain.
- `refused`: the answer said no. With the reason `unexpected_settle_error` the facilitator says that something failed and not
  what, so look at the chain there too.
- `unknown`: no readable answer came, the settlement was still pending, or an HTTP error came with no reason. The money may have
  moved. Look at the chain before you ask the buyer to pay again.

It never takes the payer, the recipient, the amount, the transaction, the signed payment, the address of the page, a header, a
body or an error's text. The transaction is left out on purpose: on a public chain it leads to the payer.

It keeps the newest 48 hours and 64 rows for each hour. What is beyond that is added to one row in which every field is `other`.

A payment that settles in two phases is two settlements and shows as two.

## The reasons

These are named by the error codes of the x402 v2 specification or by the SDK's packages at 2.34.0. A facilitator may write
anything into this field, an address included, so any other text is counted as `other` and not kept.

- `insufficient_funds`
- `invalid_exact_evm_payload_authorization_valid_after`
- `invalid_exact_evm_payload_authorization_valid_before`
- `invalid_exact_evm_payload_authorization_value_mismatch`
- `invalid_exact_evm_payload_signature`
- `invalid_exact_evm_payload_recipient_mismatch`
- `invalid_exact_evm_facilitator_insufficient_balance`
- `invalid_network`
- `invalid_payload`
- `invalid_payment_requirements`
- `invalid_scheme`
- `unsupported_scheme`
- `invalid_x402_version`
- `invalid_transaction_state`
- `unexpected_verify_error`
- `unexpected_settle_error`
- `settlement_pending`
- `invalid_exact_evm_signature`
- `invalid_exact_evm_insufficient_balance`
- `invalid_exact_evm_network_mismatch`
- `invalid_exact_evm_nonce_already_used`
- `invalid_exact_evm_transaction_failed`
- `invalid_exact_evm_transaction_simulation_failed`
- `invalid_exact_evm_transfer_event_mismatch`
- `permit2_allowance_required`
- `permit2_amount_mismatch`
- `permit2_deadline_expired`
- `permit2_insufficient_balance`
- `permit2_invalid_nonce`
- `permit2_simulation_failed`
- `invalid_exact_svm_network_mismatch`
- `invalid_exact_svm_payload_amount_mismatch`
- `invalid_exact_svm_payload_mint_mismatch`
- `invalid_exact_svm_payload_recipient_mismatch`
- `invalid_exact_svm_recipient_ata_missing`
- `invalid_exact_svm_transaction_failed`
- `invalid_exact_svm_transaction_simulation_failed`
- `invalid_exact_svm_verification_failed`
- `duplicate_settlement`
- `transaction_failed`

`invalid_exact_evm_facilitator_insufficient_balance` is counted by its name from the next release on, and as `other` before.

## Several processes: the hosted receiver

Everything above works without me. If your server runs as several processes, or you have no metrics of your own, the counts of all
of them can be read in one place that I host. It costs nothing, and nothing is sent until you set two things: the address and a key.
The package holds no address.

Make one key and keep it like a password. Give the same one to each of your processes:

```sh
openssl rand -hex 32
```

```js
import { paymentMonitor } from "x402-conformance-svm/monitor";
import { hostedOutput } from "x402-conformance-svm/monitor-hosted";

const monitor = paymentMonitor({ output: hostedOutput({ url: process.env.MONITOR_URL, key: process.env.MONITOR_KEY }) });
server.onAfterSettle(monitor.afterSettle).onSettleFailure(monitor.settleFailure);
```

The address is `https://mcp.x402conformance.dev/monitor`. While I have the receiver switched off it answers `404` and keeps nothing.
When neither value is set, nothing is sent. One without the other, a key of another form or an address that is not `https` is an error
when your server starts; `http` is taken on loopback only.

What a report holds: the format's version, an id, the new counts by network, scheme, phase, outcome and reason, and how many earlier
counts were not confirmed. The id is the SHA-256 of the key. The key itself is never in a report. What the monitor never takes, no report
has.

- A report goes out every `intervalMs`, one at a time, over `https`. It follows no redirect and is given up after three seconds. When
  there is nothing new, none is sent. Your sales never wait for it.
- It is never sent again, so no count arrives twice. The counts of a report that was not confirmed are named in the next one, as
  `not_confirmed`: they may have arrived or not. When that next report is lost too they are named once more, so the number can be too
  high and never too low.
- The hour is the receiver's own: it says when the report came in, not when the settlement ended.
- A report holds at most 8 KB. Rows that don't fit are added to one row in which every field is `other`. The receiver does the same past
  256 rows an hour.

Read and delete with the key:

```sh
curl -H "Authorization: Bearer $MONITOR_KEY" "$MONITOR_URL"
curl -X DELETE -H "Authorization: Bearer $MONITOR_KEY" "$MONITOR_URL"
```

An hour is kept for 35 days. An id that has sent nothing for 35 days is deleted whole. The counts are in no public total, listing, badge
or report, and I show them to nobody but the holder of the key. [The privacy page](legal/privacy.md) says what I keep.

What it can't do:

- Whoever learns your id can add false counts to it. They can read nothing and delete nothing with it. If that happens, make a new key.
- Whoever has your key can read and delete your counts. If you lose it, nobody can give them back to you.
- An id may send 60 reports a minute. 500 new ids are taken a day, for everybody together, so one caller can use them up for that day.
  Over either limit the answer is `429`, and ids that are known go on.
- One key may read and delete 30 times a minute, both together; over that the answer is `429` and says when to come back. I don't look
  at a caller's address, so somebody who makes a new key for every request isn't held by this: they find nothing, and it costs me a little.
- It gives no warning when payments start to fail, and there is no sender for other languages.
