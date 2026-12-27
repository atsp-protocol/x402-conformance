// What the suite's tests and its test codebase hold themselves against, not a shop to copy: that is examples/payment-record.
// A stock shop on the flow "upfront": the upstream @x402/express paymentMiddleware with its defaults, and extra.paymentFlow in the offer, as the
// packages' own example of that flow has it. The payment is settled before the handler runs (V2 6.1). Paid GET routes ($0.001 each):
//   /paid     the handler answers 200
//   /fail     the handler answers 500        /throws   the handler throws       /moved   it answers 302
//   /refuses  the handler answers 400
// The middleware puts PAYMENT-RESPONSE on the answer of a handler that failed. UPFRONT_FAULT shows what R36 and R33 catch:
//   says_nothing   an answer from 400 on leaves without that header, so the buyer has paid and is not told
import type { AddressInfo } from "node:net";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export type UpfrontFault = "" | "says_nothing";

export async function startUpfrontServer(facilitatorUrl: string, fault: UpfrontFault = "", network = DEVNET, port = 0,
    flow: "upfront" | "authorization" = "upfront"):
    Promise<{ base: string; close(): Promise<void> }> {
  const evm = network === BASE_SEPOLIA, net = network as `${string}:${string}`;
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitatorUrl })).register(net, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  const route = { accepts: [{ scheme: "exact", price: "$0.001", network: net, payTo: payToFor(network), extra: { paymentFlow: flow } }],
    description: "stock example, settled upfront", mimeType: "application/json" };
  const app = express();
  if (fault === "says_nothing") {
    app.use((_q, r, next) => {
      const head = r.writeHead.bind(r) as (...a: unknown[]) => express.Response;
      r.writeHead = ((...a: unknown[]) => { if (r.statusCode >= 400) r.removeHeader("PAYMENT-RESPONSE"); return head(...a); }) as typeof r.writeHead;
      next();
    });
  }
  app.use(paymentMiddleware(Object.fromEntries(["paid", "fail", "throws", "moved", "refuses"].map((p) => [`GET /${p}`, route])), server));
  app.get("/paid", (_q, r) => { r.json({ content: "paid content" }); });
  app.get("/fail", (_q, r) => { r.status(500).json({ error: "the handler failed" }); });
  app.get("/throws", () => { throw new Error("the handler threw"); });
  app.get("/moved", (_q, r) => { r.redirect(302, "/elsewhere"); });
  app.get("/refuses", (_q, r) => { r.status(400).json({ error: "the order names no such item" }); });
  app.use((_e: unknown, _q: express.Request, r: express.Response, _n: express.NextFunction) => { r.status(500).json({ error: "the handler threw" }); });
  const http = await new Promise<import("node:http").Server>((ok) => { const s = app.listen(port, "127.0.0.1", () => ok(s)); });
  return { base: `http://127.0.0.1:${(http.address() as AddressInfo).port}`,
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }) };
}
