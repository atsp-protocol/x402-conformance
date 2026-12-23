// A fresh Next project with one paid route, GET /api/paid, for docs/ci/first-time.json. It stops when it has no
// facilitator, so that nothing here can ever ask one that is not the suite's own double.
import { NextResponse } from "next/server";
import { withX402, x402ResourceServer } from "@x402/next";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";

export const dynamic = "force-dynamic";

const url = process.env.X402_FACILITATOR_URL;
if (!url) throw new Error("X402_FACILITATOR_URL is not set");
const network = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";

export const GET = withX402(async () => NextResponse.json({ content: "paid content" }), {
  accepts: [{ scheme: "exact", price: "$0.001", network, payTo: "11111111111111111111111111111112" }],
  description: "one paid route", mimeType: "application/json",
}, new x402ResourceServer(new HTTPFacilitatorClient({ url })).register(network, new ExactSvmScheme()));
