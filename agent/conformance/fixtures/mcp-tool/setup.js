// A fixture of the adoption kit: how the tool's server is served, and who settles its payments.
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { HTTPFacilitatorClient, x402ResourceServer } from "@x402/core/server";
import express from "express";

export const payments = (url) => new x402ResourceServer(new HTTPFacilitatorClient({ url }));

export async function listen(server, port, path) {
  const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
  await server.connect(transport);
  const app = express().use(express.json());
  app.post(path, (q, r) => transport.handleRequest(q, r, q.body));
  app.listen(port, "127.0.0.1");
}
