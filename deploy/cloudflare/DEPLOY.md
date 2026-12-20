# Deploying the hosted Range and MCP surface on Cloudflare (owner only)

No seat logs in, deploys or holds a Cloudflare token. The owner runs every command below in his own shell. Commands
marked NOT RUN have not been run by anyone yet.

## Preconditions
1. The Range (XC-275) and the hosted MCP surface (XC-274) are merged, each with its second read and CI green.
2. deploy/cloudflare/hosts.json holds the public addresses on the account's workers.dev subdomain
   (ledgerguard-global), and deploy/cloudflare/range-worker/answers.json was generated for them
   (`python3 tools/range_worker.py --check` exits 0).
3. The MCP container needs a Workers Paid plan and Docker running locally at deploy time.

## 0. Once: log in, in your own shell (NOT RUN)
    npx wrangler login

## 1. The Range (a plain Worker, static answers) (NOT RUN)
    cd deploy/cloudflare/range-worker && npx wrangler deploy
    ../verify.sh "$(python3 -c "import json;print(json.load(open('../hosts.json'))['range_base'])")"

Expect `verify: 11/11 cases trip their named check`. P6 sends a header of about 27 KB: if the edge refuses it,
verify.sh shows P6 not tripped; then P6 is marked local-only before the Range is announced.

## 2. The hosted MCP surface (Containers) (NOT RUN)
The paid tier (XC-281) is off unless you set its settings on the Worker; they reach the container at start. Your own
testnet addresses and price, never committed:

    cd deploy/cloudflare/mcp-container
    npx wrangler secret put X402_PAID_FACILITATOR    # https://x402.org/facilitator
    npx wrangler secret put X402_PAID_PAY_TO_EVM     # your Base Sepolia address
    npx wrangler secret put X402_PAID_PAY_TO_SVM     # your Solana devnet address
    npx wrangler secret put X402_PAID_AMOUNT         # price of one full run, USDC atomic units (6 decimals)

Then:

    npx wrangler deploy
    npx wrangler containers list
    curl -fsS "$(python3 -c "import json;print(json.load(open('../hosts.json'))['mcp_base'])")/healthz"

`/healthz` is answered by the front Worker itself, without waiting for the container, so it stays a
`200 ok` even while the container is cold or failed; `/mcp` is the one that needs the container, and answers
`503` with `Retry-After` when it cannot start in time.

Cloudflare says to wait several minutes after the first deploy before container requests succeed.

## Undo
    npx wrangler delete --name x402conf-range
    npx wrangler delete --name x402conf-mcp
