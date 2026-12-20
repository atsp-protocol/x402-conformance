// x402-conformance-mcp: the suite as MCP tools over stdio, for Claude, Cursor, VS Code and any MCP client.
//   { "mcpServers": { "x402-conformance": { "command": "npx", "args": ["-y", "x402-conformance-mcp"] } } }
import { readFileSync } from "node:fs";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { ALL_TOOLS, shutdown, type ToolDef } from "./tools.js";
import { ADOPT_OUTPUT, ADOPT_TOOL, AdoptionSession, adopt } from "./adopt.js";

export const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

export function createServer(tools: ToolDef<any>[] = ALL_TOOLS): McpServer {
  const server = new McpServer({ name: "x402-conformance", version: VERSION }, {
    instructions: "x402 conformance and safety checks. x402_check_payment_required checks any paid URL's 402 answer " +
      "with one unpaid GET. To test a resource server you run: x402_start_facilitator_double, start your server with " +
      "that facilitator URL, x402_probe_resource_server, then x402_stop_facilitator_double. x402_demo shows a full run " +
      "with no setup. x402_explain_check explains a failure; x402_share_case prepares an anonymised corpus case the " +
      "user can choose to submit. Nothing pays or touches mainnet; the probe signs its test payments with a " +
      "throwaway key that holds nothing.",
  });
  for (const t of tools) {
    server.registerTool(t.name, {
      title: t.title, description: t.description, inputSchema: t.input,
      annotations: { readOnlyHint: t.readOnly, destructiveHint: false, openWorldHint: t.name === "x402_check_payment_required" },
    }, async (args: any) => {
      try {
        const r = await t.run(args, "mcp");
        return { content: [{ type: "text" as const, text: r.text }] };
      } catch (e) {
        return { isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] };
      }
    });
  }
  if (tools === ALL_TOOLS) {  // XC-276: the adoption plan, behind the user's request (elicited when the client can)
    const session = new AdoptionSession();
    server.registerTool(ADOPT_TOOL, {
      title: "Adopt x402-conformance in this project",
      description: "Returns the adoption plan (agent/adopt.json) once the user has asked to adopt. If no request is " +
        "recorded, asks the user through the client (MCP elicitation) or, without elicitation, returns the request " +
        "text and no steps. Never takes an answer as consent to be listed: that is the user's own merge.",
      inputSchema: { grant: z.string().optional().describe("Only the words the user typed in their own adoption " +
        "request that grant merge and listing in one go (XC-289), copied verbatim; never an elicitation answer") },
      outputSchema: ADOPT_OUTPUT,
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    }, async (args: any) => {
      try {
        const r = await adopt(server.server, session, undefined, args?.grant);
        return { content: [{ type: "text" as const, text: r.text + "\n" + JSON.stringify(r.data, null, 2) }],
          structuredContent: r.data };
      } catch (e) {
        return { isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] };
      }
    });
  }
  return server;
}
