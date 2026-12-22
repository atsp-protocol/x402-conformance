# express-2.34.0: a row of the implementation matrix

The probe ran R0 to R10 against this stock server on loopback, behind the facilitator double. Nothing left the
machine, nothing was paid, and no third party was contacted.

- Stack: Express 4.22.3 with the stock `@x402/express` 2.34.0 middleware (`@x402/core`, `@x402/svm`, `@x402/evm` 2.34.0), `ts/example/express-server.ts`
- Network: Solana devnet (`solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`), the example's default
- Probe: x402-conformance x402-conformance-svm 2.0.0 (`cli-ts`), run on 2026-12-22 in a `node:20.18` container
- Command: `node ts/dist/src/cli.js probe --resource http://127.0.0.1:47501/paid --port 0 --start "PORT=47501 node ts/dist/example/express-server.js" --out evidence/impl-matrix/express-2.34.0/run.json`
- Result: 11 checks, 0 failed

`run.json` is the document the probe wrote, unchanged. Check the files with `shasum -a 256 -c SHA256SUMS` from this
directory. `.github/workflows/impl-matrix.yml` rebuilds this row the same way.
