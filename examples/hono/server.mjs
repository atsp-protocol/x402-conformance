// A quickstart to try the suite. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// The smallest paid route on @x402/hono: the stock paymentMiddleware and one guard (open-payments.mjs), one GET /paid at $0.001,
// served with @hono/node-server. X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port,
// EXAMPLE_NETWORK the network (Solana devnet by default, or eip155:84532 for Base Sepolia), PAY_TO_SOLANA or PAY_TO_EVM the address you are paid at.
import { Hono } from "hono";
import { serve } from "@hono/node-server";
import { paymentMiddleware, x402ResourceServer } from "@x402/hono";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { keepOpen } from "./open-payments.mjs";
import { payToFor } from "./pay-to.mjs";

const network = process.env.EXAMPLE_NETWORK ?? "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const evm = network.startsWith("eip155:");
const payTo = payToFor(network);
process.env.X402_OPEN_PAYMENTS ??= "open-payments.jsonl";   // the guard's file; empty: in memory, and a restart forgets them
const port = Number(process.env.PORT ?? 4020);

let client;
try { client = keepOpen(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL })); } catch (e) {
  console.error(`X402_OPEN_PAYMENTS: the open payments can't be kept: ${e.message}`);
  process.exit(1);
}
const server = new x402ResourceServer(client)
  .register(network, evm ? new ExactEvmScheme() : new ExactSvmScheme());
const app = new Hono();
app.use(paymentMiddleware({
  "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network, payTo }],
    description: "quickstart", mimeType: "application/json" },
}, server));
app.get("/paid", (c) => c.json({ content: "paid content" }));
serve({ fetch: app.fetch, port, hostname: "127.0.0.1" }, () => {
  console.log(JSON.stringify({ listening: `http://127.0.0.1:${port}/paid` }));
});
