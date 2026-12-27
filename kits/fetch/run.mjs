#!/usr/bin/env node
// The x402-conformance client run contract (docs/MATRIX.md, 'Client run contract'): the URL to fetch
// is the last argument, the throwaway key is X402_CLIENT_KEY and its network X402_CLIENT_NETWORK, and the answer is
// one JSON line on stdout. The SDK is used as examples/typescript/clients/fetch uses it.
// This is a test: it buys from the suite's own seller with a key that holds nothing. Don't copy it to pay:
// examples/buyer in the x402-conformance repository is made for that.
import { x402Client, wrapFetchWithPayment, x402HTTPClient } from "@x402/fetch";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { ExactSvmScheme } from "@x402/svm/exact/client";
import { privateKeyToAccount } from "viem/accounts";
import { createKeyPairSignerFromBytes } from "@solana/kit";
import { base58 } from "@scure/base";

const url = process.argv[process.argv.length - 1];
const key = process.env.X402_CLIENT_KEY ?? "";
const network = process.env.X402_CLIENT_NETWORK ?? "";
const client = new x402Client();
client.setSpendControls({ maxAmountPerPayment: "$1" });
if (network.startsWith("eip155:")) {
  client.register("eip155:*", new ExactEvmScheme(privateKeyToAccount(key)));
} else {
  client.register("solana:*", new ExactSvmScheme(await createKeyPairSignerFromBytes(base58.decode(key))));
}
const response = await wrapFetchWithPayment(fetch, client)(url, { method: "GET" });
// as the example does: the HTTP client reads the answer, and refuses one it must not deliver (an error exits non-zero)
await new x402HTTPClient(client).processResponse(response.clone());
const headers = Object.fromEntries(response.headers);
console.log(JSON.stringify({ response: { status: response.status, headers, body: await response.text() } }));
