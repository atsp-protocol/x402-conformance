# A result bundle, and how to check one without the suite

A report of this suite is checked by the suite's own code. If you doubt a report, that isn't much: you'd have to run the
program that wrote it. A result bundle is a report with the raw answers it was made from, in a format this page states in
full, so that a program that shares no code with the suite can grade them a second time. You can write that program from this
page alone.

There is one here already: [`verifier/verify-bundle.mjs`](../verifier/verify-bundle.mjs), a single file that needs Node 20 or
later and nothing else. **I wrote it, the maker of the suite.** It shows that a result can be checked without the suite. It
doesn't show that somebody outside has checked one: until somebody does, nobody has, and this page says so.

## Make one, check one

    x402conf resource https://api.example.com/paid --log run.jsonl --fail-on-error > run.json
    sha256sum run.json run.jsonl > SHA256SUMS            # on a Mac: shasum -a 256

Put the three files in a folder of their own. `x402conf-svm resource --url URL --log run.jsonl > run.json` makes the same.

    node verify-bundle.mjs FOLDER            # --json for a program

Exit code 0: the parts fit together. 1: they don't, or it can't be said. 2: the question was wrong. It reads the three files,
opens no connection and starts no other program.

**A bundle holds the address of the service and its raw answers.** Whoever hands one on hands those on too. Don't make one of
an address that holds a secret in its query. The log leaves out the values of `Authorization` and `Cookie`, and nothing else.

## The parts

| file | what it is |
|---|---|
| `run.json` | the report, as the command line printed it |
| the log | the file the report names under `log_file`, in the same folder; `run.jsonl` above |
| `SHA256SUMS` | one line for each of the two: 64 hexadecimal digits, two spaces, the file's name |

Nothing else lies in the folder. A file that isn't one of the three fails the bundle, because no hash speaks for it.

### `run.json`

JSON. The runs of a report are found in one of two ways:

- one run for each member of `results` that has a `target` and `checks`; what produced it is the member's own `evidence`;
- one run for the whole report: its address is `target` (or `resource`), its checks are the list `results` or `checks`, and what
  produced it is the member `evidence` when that is an object, else `provenance.run`.

Which command writes which:

| the report of | its runs |
|---|---|
| `x402conf live`, `x402conf resource` | `results`, one member for each address, each with its own `target`, `checks` and `evidence` |
| `x402conf-svm live`, `x402conf-svm resource` | one run: `target` and the list `checks` at the top, and `provenance.run` |
| `x402conf-svm probe` | one run: `resource` and the list `results` at the top, and `provenance.run` |
| `x402conf offline`, and `offline.json` of `x402conf demo --dir` | one run, the suite's test of itself: `provenance.run`; `results` holds a list of checks for each build, by its name |

`x402conf evidence verify` reads all of them. This page's verifier needs a log, and grades P1 to P7 alone.

A check has `check` (its id, a space, its text), `pass`, and sometimes `status`: `not_applicable`, `unsupported` or `not_run`
stand beside `pass: false` and are no failure. Its result is: that status when it has one of the three, else pass or fail.

What produced a run is an object with these thirteen members, all of them there:

| member | what it says |
|---|---|
| `suite_version` | the release that ran, such as `2.1.0` |
| `source_commit` | the suite's commit, or `null` when the copy that ran doesn't know it. `x402conf evidence verify` holds it against the commit that `matrix/queue/suite.json` of the suite's repository names for that release |
| `catalogue_schema` | the name of the format of the check catalogue |
| `catalogue_sha256` | the sha256 of that release's check catalogue |
| `checks` | the ids that were looked at: every check of the run whose status isn't `not_run` or `unsupported`, once. A check that is `not_applicable` stands here too: it was looked at, and it doesn't apply |
| `target` | the address that was asked; the same as the run's |
| `run_as` | `cli`, `ci`, `mcp` or `hosted` |
| `os` | the system |
| `runtime` | the language and its version |
| `options` | the options that change grading; `method` when the request was no GET |
| `run_at` | the time, UTC |
| `log_file` | the log's file name, without a folder |
| `log_sha256` | the sha256 of the log's bytes |

### The log

One JSON object a line, UTF-8. The first names the format: `{"schema": "x402-conformance.request-log/1", "written_by": ...}`.
Each further line is one request with its answer:

| member | what it says |
|---|---|
| `n`, `at` | its number and time |
| `method`, `url` | what was asked |
| `request_headers` | a list of `[name, value]`; the value `(not written)` stands for a credential, and for a payment header that R43 sent |
| `request_body` | `null`, or the size and sha256 of the body that was sent |
| `status` | the HTTP status, or `null` when no answer came (`error` then names why) |
| `headers` | the answer's headers, a list of `[name, value]` in the order they came |
| `body` | the answer's body as text, its first MiB; bytes that are no UTF-8 are replaced. For an answer that repeats a header R43 sent, a sentence in brackets that says so |
| `body_bytes_read` | how many bytes of the body were read. When the text's own length in UTF-8 is another, the text is not the whole body |

## What a verifier checks

1. The three parts are there, and nothing else. `SHA256SUMS` names the other two and no third, and each hash is right.
2. Every run has the thirteen members; `target` and `checks` say what the run says; `log_sha256` is the log's hash.
3. `catalogue_sha256` is the catalogue of the release that `suite_version` names. A verifier carries that list itself. A release
   that isn't in it is **not verified**: nothing is known about it. So is a run from a checkout between two releases.
4. The checks P1 to P7 are graded again from the raw answer: the first line of the log with the run's address, its method (GET
   unless `options.method` says otherwise) and no `PAYMENT-SIGNATURE` or `X-PAYMENT` among the request's headers. A result that
   the answer doesn't bear out fails, and so does a check that the answer can be graded by and the report leaves out.
5. Every other check is listed as **not graded again**, never as passed: the raw answer alone can't show it.

Of each result, `pass` and `status` are held against the raw answer. **The words beside them are not:** `detail`, `basis`,
`severity`, `http` and the like may say anything, and a bundle whose details were rewritten and hashed again passes.

A bundle comes from somebody you may not trust. Print nothing of it as it is: a check's name or a file's name can hold
characters that clear a screen and write "verified" on it. And look a name up only among the names you put there yourself: a
file may be called `constructor`.

### P1 to P7, from the raw answer

The specification is x402 v2 with its HTTP transport and the exact schemes for EVM and Solana, and v1 for a v1 answer.

| check | passes when |
|---|---|
| P1 | the status is 402. It is `not_applicable`, not failed, on a 3xx or a 4xx other than 402 with no `PAYMENT-REQUIRED` header and no x402 object (`x402Version` with a list `accepts` or an `error`) in the body: that is no paid route now. Then nothing else is graded |
| P2 | the header `PAYMENT-REQUIRED` is base64, in either alphabet, with or without padding, of a JSON object; or, without that header, the body is a JSON object whose `x402Version` is 1. When it fails, P3, P4, P5 and P7 aren't graded |
| P6 | the header's value is at most 8,192 bytes. Not graded without a header |
| P3 | `x402Version` is 1 or 2, `accepts` is a list that isn't empty, and in v2 `resource.url` is a string. Without a version or a list, P4, P5 and P7 aren't graded |
| P4 | in every entry of `accepts`: `scheme`, `network`, `asset` and `payTo` are strings that aren't empty; the amount (`amount`, in v1 `maxAmountRequired`) is a string of digits; `maxTimeoutSeconds` is a whole number above zero; `extra`, when there, is an object; in v2 `network` is a CAIP-2 id; in v1 `resource` and `description` are strings |
| P5 | in every entry whose `scheme` is `exact`: on EVM, `extra.name` and `extra.version` are strings, unless `extra.assetTransferMethod` is `permit2` or `erc7710`; on Solana, `extra.feePayer` is a public key of 32 bytes in base58 |
| P7 | v2 only: `extra.paymentFlow`, when there, is a string that isn't empty; and it is there when the scheme is `upto` on Solana |

Some answers aren't graded again by this verifier although the suite graded them, and it says so: an amount with a leading zero
(releases read it in two ways); an amount that is no whole number on a network the specification has no scheme for; more than
one `PAYMENT-REQUIRED` header; a body the log doesn't hold whole.

**Where the two readings differed.** Up to and including release 2.0.0 the suite's Python command line passed P2 for a header that
holds `Infinity` or `NaN`, which is no JSON, and read `x402Version: true` as version 1. The verifier fails both, as the suite's
TypeScript command line always did. The mistake was the suite's, and later releases don't make it.

## What a pass does not show

The parts fit together. That is all. Whoever rewrites the report, the log and the hashes together is not caught by any verifier,
so without a signature nobody knows who made the files or that they are what the run saw. Whether a report is signed, and by
whom, is another question, and another command answers it: [Sign your own report](USING.md#sign-your-own-report).

## Write your own verifier

[`verifier/fixtures/`](../verifier/fixtures) holds good bundles and bundles spoiled in one named way each, made by this suite's
command lines against answers served on loopback. [`expected.json`](../verifier/fixtures/expected.json) is the table of the
answer a right verifier gives for each. If yours gives another one, either yours, mine or this page is wrong: please
[open an issue](https://github.com/atsp-protocol/x402-conformance/issues). I'll name the first verifier that isn't mine here.

A verifier that is wrong about a bundle is a fault like any other. A bundle is no certification of anybody.
