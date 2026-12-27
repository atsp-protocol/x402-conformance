// A shop on Express whose payments are remembered: payment-record.mjs is the file to copy, this one shows its use.
// X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port, PAYMENTS_FILE the record,
// PAY_TO_EVM the address you are paid at.
import express from "express";
import { HTTPFacilitatorClient, x402ResourceServer } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { countSettles, lookUpOnChain, openPayments, sell } from "./payment-record.mjs";

const network = "eip155:84532"; // Base Sepolia, a test network
const payTo = process.env.PAY_TO_EVM; // yours, and the same after a restart: a payment that was signed before it names this address
if (!payTo) { console.error("Set PAY_TO_EVM to your own address on Base Sepolia: this shop is paid there."); process.exit(1); }
const counted = countSettles(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL, timeoutMs: 10_000 }));
const server = new x402ResourceServer(counted.facilitator).register(network, new ExactEvmScheme());
const record = openPayments(process.env.PAYMENTS_FILE ?? "payments.jsonl");
const app = express();
sell(app, "/paid", { accepts: [{ scheme: "exact", price: "$0.001", network, payTo }],
  description: "an example", mimeType: "application/json" }, server, record, async (_req) => ({ content: "paid content" }),
  { lookUp: process.env.RPC_URL ? lookUpOnChain(process.env.RPC_URL) : undefined, settleCalls: counted.calls }); // a node of yours, for the same network
const port = Number(process.env.PORT ?? 4020);
app.listen(port, "127.0.0.1", () => { console.log(JSON.stringify({ listening: `http://127.0.0.1:${port}/paid` })); });
