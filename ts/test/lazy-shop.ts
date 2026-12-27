// A shop that comes up whatever its payment service lists, for listed-networks.test.ts: it sets the x402 server of the stock packages up at
// each request, and answers 500 when that fails, as it does for a network the service does not list. (The stock middleware for Express and
// Hono ends the process there instead.) OFFERS, PORT and X402_FACILITATOR_URL come from the command that starts it.
import http from "node:http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";

http.createServer(async (_q, rs) => {
  try {
    const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL! })), offers = process.env.OFFERS!.split(",") as `${string}:${string}`[];
    for (const n of offers) server.register(n, new ExactEvmScheme());
    await new x402HTTPResourceServer(server, { "GET /paid": { accepts: offers.map((network) => ({ scheme: "exact", network, price: "$0.001",
      payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" })), description: "a shop", mimeType: "application/json" } }).initialize();
    rs.writeHead(404).end();   // set up: this fixture sells nothing, the test is of the failure
  } catch { rs.writeHead(500).end(); }
}).listen(Number(process.env.PORT), "127.0.0.1");
