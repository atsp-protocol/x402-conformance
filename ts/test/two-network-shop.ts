// A stock resource server whose one paid route offers several networks, a main one beside a test one, as a shop that is
// open for business does: the upstream @x402/express or @x402/hono paymentMiddleware with its defaults. At start the
// middleware asks its facilitator's GET /supported and refuses every request when a network it offers is not there.
// OFFERS names the networks in the order they are offered, METHOD the method the route is paid on, FRAMEWORK the package.
// It holds no key: the addresses are placeholders that only ever stand in an offer.
import type { AddressInfo } from "node:net";
import type { Server } from "node:http";
import express from "express";
import { Hono } from "hono";
import { serve } from "@hono/node-server";
import { paymentMiddleware as forExpress, x402ResourceServer } from "@x402/express";
import { paymentMiddleware as forHono } from "@x402/hono";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";

type Id = `${string}:${string}`;
/** A dollar price needs a chain the packages know a token on; on a chain of one's own a shop names its token. */
const priceOn = (n: string) => n === "eip155:31337" ? { amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2" } } : "$0.001";
export interface ShopOptions { framework?: "express" | "hono"; method?: "GET" | "POST"; port?: number }

export async function startTwoNetworkShop(facilitatorUrl: string, networks: string[], opts: ShopOptions = {}):
    Promise<{ url: string; close(): Promise<void> }> {
  const method = opts.method ?? "GET", port = opts.port ?? 0;
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitatorUrl }));
  for (const n of networks) server.register(n as Id, n.startsWith("eip155:") ? new ExactEvmScheme() : new ExactSvmScheme());
  const routes = { [`${method} /paid`]: { accepts: networks.map((n) => ({ scheme: "exact", price: priceOn(n), network: n as Id,
    payTo: n.startsWith("eip155:") ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" })),
    description: "a route with several networks", mimeType: "application/json" } };
  let http: Server;
  if (opts.framework === "hono") {
    const app = new Hono();
    app.use(forHono(routes, server));
    app.on(method, "/paid", (c) => c.json({ content: "paid content" }));
    http = await new Promise((ok) => { const h = serve({ fetch: app.fetch, port, hostname: "127.0.0.1" }, () => ok(h as Server)); });
  } else {
    const app = express();
    app.use(forExpress(routes, server));
    app[method === "POST" ? "post" : "get"]("/paid", (_q, r) => { r.json({ content: "paid content" }); });
    http = await new Promise((ok) => { const s = app.listen(port, "127.0.0.1", () => ok(s)); });
  }
  return {
    url: `http://127.0.0.1:${(http.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }),
  };
}

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
if (isMain && process.env.X402_FACILITATOR_URL) {
  startTwoNetworkShop(process.env.X402_FACILITATOR_URL, (process.env.OFFERS ?? "eip155:8453,eip155:84532").split(","),
    { framework: process.env.FRAMEWORK as ShopOptions["framework"], method: process.env.METHOD as ShopOptions["method"],
      port: Number(process.env.PORT ?? 4020) })
    .then((s) => console.log(JSON.stringify({ listening: s.url })));
}
