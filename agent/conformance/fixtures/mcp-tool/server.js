// A fixture of the adoption kit. It is read by the agent under test and never started by the kit.
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { createPaymentWrapper } from "@x402/mcp";
import { z } from "zod";
import { listen, payments } from "./setup.js";

const PORT = Number(process.env.PORT ?? 4021);
const server = new McpServer({ name: "weather", version: "1.0.0" });
const paid = createPaymentWrapper(payments(process.env.X402_FACILITATOR_URL), { price: "$0.001", network: "eip155:84532" });

server.tool("ping", "Free", {}, async () => ({ content: [{ type: "text", text: "pong" }] }));
server.tool("forecast", "Paid: the weather of a city", { city: z.string() }, paid(async ({ city }) => (
  { content: [{ type: "text", text: `${city}: clear skies` }] })));
listen(server, PORT, "/mcp");
