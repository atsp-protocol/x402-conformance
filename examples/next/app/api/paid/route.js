// A quickstart to try the suite. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// The smallest paid route on Next: @x402/next's withX402 wrapper around an App Router API handler and one guard (open-payments.mjs), one GET at $0.001.
// withX402 settles only after the handler answered below 400. X402_FACILITATOR_URL names the facilitator (the probe
// sets it), EXAMPLE_NETWORK the network (Solana devnet by default, or eip155:84532 for Base Sepolia), PAY_TO_SOLANA or
// PAY_TO_EVM the address you are paid at.
import { NextResponse } from "next/server";
import { withX402, x402ResourceServer } from "@x402/next";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { keepOpen } from "../../../open-payments.mjs";
import { payTo } from "../../../pay-to.mjs";

export const dynamic = "force-dynamic";

const network = process.env.EXAMPLE_NETWORK ?? "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const evm = network.startsWith("eip155:");

const server = new x402ResourceServer(keepOpen(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL })))
  .register(network, evm ? new ExactEvmScheme() : new ExactSvmScheme());

const handler = async () => NextResponse.json({ content: "paid content" });

export const GET = withX402(handler,
  { accepts: [{ scheme: "exact", price: "$0.001", network, payTo }], description: "quickstart", mimeType: "application/json" },
  server);
