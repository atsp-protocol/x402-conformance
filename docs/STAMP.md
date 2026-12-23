# The stamp: one tested run, carried in the 402

A stamp is a small signed statement about one run of this suite. A seller carries it in its own 402, and a buyer's program
checks it by itself before it pays, without asking me or anybody else.

No stamp has been issued yet. From release 2.1.0 on the package holds one public key, mine: `owner-1`, for stamps issued from
23 December 2026 to 31 December 2027. Releases before that hold none and call every stamp `unknown key`.

## What a stamp does not prove

- It is one run of one release of the suite on one day. It is no certificate.
- It is a check the seller ran on itself, from its own CI. The suite's workflow did the grading and GitHub signed the result,
  but the seller chose the address and the day.
- No payment was made in that run. It says nothing about settlement, about delivery, or about the quality of what is sold.
- It speaks for one paid address and one method. It says nothing about the seller's other addresses, or about what a query
  changes.
- The seller may have changed its server since the run.
- A missing stamp says nothing against a seller.

The wire form is mine. It is not part of the x402 specification, and no client has to know it.

A stamp costs nothing, lists nobody, and is made only when the project asks for it.

## For a buyer

Give the address you asked, never the one the 402 names. The SDK gives its hook no address, so one hook serves one address.
If your client followed a redirect, give the address that answered, and hold it against the one you meant to pay.

```js
import { stampHook } from "x402-conformance-svm/stamp";

client.onBeforePaymentCreation(stampHook({
  url: "https://api.shop.example/v1/report",
  onAnswer: (check) => console.log(check.answer, check.says),
  // requireValid: true,   // stop the payment for every answer but "valid"
}));
```

By default the hook reports and stops nothing. If you pay more than one address, or don't use the SDK, call
`checkStamp(paymentRequired, { url, method, requirements })` for each request. `requirements` is the offer you are about to
pay; without it every offer of the 402 has to be one the stamp names. Checking reads memory and one file of the package. It
opens no connection.

| answer | what it means |
|---|---|
| `valid` | signed by a key of the suite, for this address, method and recipient, and in its time |
| `none` | the 402 carries no stamp |
| `expired` | its time is over |
| `not yet valid` | dated in the future, or before its key may sign |
| `altered` | the signature does not fit |
| `unknown key` | your copy of the package does not hold the key for that day; an update may |
| `withdrawn` | I took this stamp back |
| `other site` | made for another site |
| `other address` | made for another path or method of this site |
| `other recipient` | the money would go to somebody the stamp does not name |
| `site not compared` | you gave no address, so it was held against none |
| `unreadable` | no stamp of this form; any algorithm but Ed25519 is unreadable |

Only `valid` is a pass. Every answer carries `not_proven`, the list above in short.

**Update the package.** The keys and the withdrawn stamps are in it. A withdrawal reaches you with your next update and not
before, and that is why no stamp lives longer than 90 days after its run.

## For a seller

1. Run the suite against your own paid address from your own CI with the reusable workflow in url mode
   ([MATRIX.md](MATRIX.md)). It reads that your `/.well-known/x402` names your repository, sends unpaid requests only, and
   GitHub signs its `run.json`.
2. Ask for a stamp. It is made from that file alone, and only when every check that ran passed.
3. Put it into your route **and register the extension**:

```js
import { stampExtension } from "x402-conformance-svm/stamp";

const stamp = stampExtension(process.env.X402_STAMP);
server.registerExtension(stamp.extension);
// and in the route: extensions: stamp.declaration
```

Without the registration your server refuses a payment that a buyer began under the old stamp when you renew it, and you lose
that sale.

Without the TypeScript SDK, put this into `extensions` of your PaymentRequired object:

```json
{
  "x402-conformance-stamp": {
    "info": {
      "stamp": "HEADER.PAYLOAD.SIGNATURE"
    },
    "schema": {
      "type": "object",
      "required": [
        "stamp"
      ]
    }
  }
}
```

**Size.** A client sends the extension back in its payment, so the whole of it stays under 2,048 bytes in the header. An
ordinary stamp takes about 1,550. One with three recipients just fits; a paid address with more offers than that may get none.

## What a stamp says

A compact JWS, signed with Ed25519, header `alg` and `kid`. The payload has these members and no others:

| member | |
|---|---|
| `schema` | `x402-conformance.stamp/1` |
| `id` | the stamp's own id, by which it can be withdrawn |
| `target_origin` | scheme, host and port of the paid address |
| `endpoint` | its path, without a query |
| `method` | the method it was graded on |
| `recipients` | whom the live offers paid: a list of `network` and `payTo` |
| `suite_version`, `source_commit`, `catalogue_sha256` | the release of the suite, its commit, and the hash of its check catalogue |
| `passed` | the check ids that passed ([COVERAGE.md](COVERAGE.md)) |
| `not_applicable` | the ids that did not apply |
| `settlement_status` | always `not_run`: the paid path was not run |
| `run_at` | when the 402 was read |
| `repository` | the project |
| `run_sha256` | the hash of the signed `run.json` |
| `issued_at`, `expires_at` | from when to when; the end is at most 90 days after the run |

## How one is made

`node tools/stamp.mjs prepare` checks the signed run as the matrix does and writes the bytes to be signed. I sign them with a
key that I made and keep myself. `node tools/stamp.mjs seal` checks the signature against the public key and writes the stamp.
Neither command is given the key or its path.
