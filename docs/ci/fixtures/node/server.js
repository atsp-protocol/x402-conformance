// A fresh project with one paid route, GET /paid, for docs/ci/first-time.json: the file somebody has on the day they add
// the check. It stops when it has no facilitator, so that nothing here can ever ask one that is not the suite's own double.
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";

const url = process.env.X402_FACILITATOR_URL;
if (!url) throw new Error("X402_FACILITATOR_URL is not set");
const network = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";

const app = express();
app.use(paymentMiddleware({
  "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network, payTo: "11111111111111111111111111111112" }],
    description: "one paid route", mimeType: "application/json" },
}, new x402ResourceServer(new HTTPFacilitatorClient({ url })).register(network, new ExactSvmScheme())));
app.get("/paid", (_req, res) => { res.json({ content: "paid content" }); });
app.listen(4020, "127.0.0.1");
