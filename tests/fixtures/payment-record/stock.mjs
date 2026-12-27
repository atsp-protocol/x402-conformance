// The shop of examples/payment-record/express with the record taken out: the same offer behind the stock middleware (tests/test_payment_record.py).
import express from "express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";

const network = "eip155:84532";
const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL })).register(network, new ExactEvmScheme());
const app = express();
app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network, payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" }],
  description: "an example", mimeType: "application/json" } }, server));
app.get("/paid", (_req, res) => res.json({ content: "paid content" }));
app.listen(Number(process.env.PORT), "127.0.0.1");
