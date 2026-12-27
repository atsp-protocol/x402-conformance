# The x402 failure corpus

Recorded failures, each run again by CI. Every check of the catalogue has one, made from a faulty build of my own, in
[cases/own](cases/own). Beside them stand the failures that somebody shared from a stack of theirs. Each case is an anonymised
`x402-conformance.case/1` file: the check IDs, the status of every check, the shape of the failing answer, the tool
version, the entry point it came through (`via`) and the stack its submitter named. No URLs, hosts, IPs, addresses or
transaction data.

## Where a case comes from

Each case names its source, and [tools/corpus_admit.py](../tools/corpus_admit.py) refuses one that doesn't:

| source | what it means | what goes with it |
|---|---|---|
| `own faulty build` | I built the fault to prove that the check catches it. It says nothing about anybody's product | the faulty build and its control |
| `public issue` | somebody reported it in public | the link |
| `shared by its owner` | the owner of the stack agreed in writing | the day of that yes; the message stays private |

A number of cases is always given in two parts: my own builds, and other people's stacks. So far all of them are my own.
`python3 tools/corpus_build.py --write` records them and `--replay` runs every case again: the check must still fail on the
faulty build and pass on its control.

## How a shared case gets here

1. A run fails, in any entry point: the CLIs, the Action, the vitest or jest matchers, node:test, pytest, the MCP server,
   the agent tools or the Docker image. They report the same check IDs under `schema: x402-conformance.report/1`
   ([report.schema.json](report.schema.json)). Since 2.2.0 the JSON of every
   command has all that the schema requires. Two members keep the meaning they had before: `evidence` at the top is a text
   there, the name of the results format, and the schema's object stands in `provenance.run` (`x402conf-svm`) or in each of
   `reports` (`x402conf`); and `results` of `x402conf` has one row for each address, and `reports` a whole report for each. The case that `--share` writes is built from the full report.
2. Its owner opts in: `--share` on `x402conf resource`, `x402conf-svm probe` and `x402conf-svm resource`, `--x402-share`
   with pytest, `X402_SHARE=true` for the Docker image's `ci` run, `saveReport(report, { share: true })` in tests, or
   the `x402_share_case` tool (MCP, the AI SDK and LangChain). The CLIs, pytest and the image write the anonymised case
   ([case.schema.json](case.schema.json)) and print a link to the pre-filled
   [corpus case form](https://github.com/atsp-protocol/x402-conformance/issues/new?template=corpus-case.yml);
   `saveReport` returns the case path and the link, and `x402_share_case` returns both in its answer. The Action has no
   share input. Nothing is ever sent automatically.
3. I reproduce it. A case is accepted once it reproduces against a deliberately faulty double or a pinned version of the
   named stack, and it's committed in `cases/` as `<date>-<check ids>-<stack>.json` with a regression block that
   proves the suite catches it. The format is in [TEMPLATE.md](TEMPLATE.md).

## Why it matters

A check is only as good as the failures it has caught. The corpus records those failures, and every accepted case becomes a
test that every later run of the suite carries.

## The cases outside cases/own

Both come from servers I built with the fault in them, on stock SDK packages.

- [2026-10-22-R14-x402-core.json](cases/2026-10-22-R14-x402-core.json): R14, recorded with `x402conf-svm` 1.3.1. A
  `node:http` server on `@x402/core` 2.28.0 (Solana devnet) whose idempotency record is a Map in memory settles the same
  payment again after a crash and a restart. I added it with the R14 check in pull request #17. It reproduces on
  [ts/example/crash-server.ts](../ts/example/crash-server.ts) with `CRASH_FAULT=memory_record`, on `@x402/core` and
  `@x402/svm` 2.28.0, and the control and the faulty run are tests in [ts/test/delivery.test.ts](../ts/test/delivery.test.ts).
- [2026-10-23-R20-express.json](cases/2026-10-23-R20-express.json): R20a and R20b, recorded with `x402conf-svm` 1.4.0
  from `probe --retry --share` against a stock `@x402/express` 2.28.0 server (Solana devnet) with no idempotency
  record, which settles a fresh-payment retry a second time. It reproduces on
  [ts/example/retry-server.ts](../ts/example/retry-server.ts) with `RETRY_FAULT=settle_both`; the control is the same
  server with an idempotency record (pull request #19).
