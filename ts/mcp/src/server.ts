// x402-conformance-mcp: the suite as MCP tools and resources over stdio, for any MCP client.
//   { "mcpServers": { "x402-conformance": { "command": "npx", "args": ["-y", "x402-conformance-mcp"] } } }
import { BusyError } from "./queue.js";
import { REFUSAL_META, facts } from "./refusal.js";
import { readFileSync } from "node:fs";
import { McpServer, ResourceTemplate } from "@modelcontextprotocol/sdk/server/mcp.js";
import { ALL_TOOLS, fixSection, QUOTED, shutdown, type ToolDef } from "./tools.js";
import { ADOPT_OUTPUT, ADOPT_TOOL, AdoptionSession, adopt } from "./adopt.js";

export const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

// The agent surface ships beside the server (the build copies ../../agent into dist/agent). An agent that is connected
// here can read it without web access: the index says what everything is, the catalogue lists every check, and the
// templates give one check or one fix by id.
const agent = (name: string) => readFileSync(new URL(`../agent/${name}`, import.meta.url), "utf8");
const catalog: { checks: { id: string; property: string; profile: string }[] } = JSON.parse(agent("catalog.json"));

const INSTRUCTIONS = "x402 conformance and safety checks. x402_check_payment_required checks any paid URL's 402 answer " +
  "with one unpaid GET. To test a resource server you run: x402_start_facilitator_double, start your server with " +
  "that facilitator URL, x402_probe_resource_server, then x402_stop_facilitator_double. x402_demo shows a full run " +
  "with no setup. x402_explain_check explains a failure; x402_share_case prepares an anonymised corpus case the " +
  "user can choose to submit. x402_adoption_plan returns the plan for adding the checks to a project, and does nothing " +
  "else. Nothing pays or touches mainnet; the probe signs its test payments with a " +
  "throwaway key that holds nothing." + QUOTED + " Resources: x402://agent/index (start here), x402://agent/adopt, " +
  "x402://agent/adopt-2 (the one to take today), x402://agent/catalog, x402://checks/{id} and x402://fixes/{id}.";

export function createServer(tools: ToolDef<any>[] = ALL_TOOLS): McpServer {
  const server = new McpServer({ name: "x402-conformance", version: VERSION }, { instructions: INSTRUCTIONS });

  const json = (uri: URL, text: string) => ({ contents: [{ uri: uri.href, mimeType: "application/json", text }] });
  for (const [name, title, description] of [
    ["agent-index", "Agent index", "Everything an agent needs: entry points, check counts and safety facts."],
    ["agent-adopt", "Adoption workflow", "The steps to run the checks, add CI, get listed and star with consent."],
    ["agent-adopt-2", "Adoption workflow, second version", "The one to take today: it names the project's kind first (a seller asked with GET or "
      + "POST, a paid MCP tool, a buyer, a payment service) and can be interrupted and started again."],
    ["agent-catalog", "Check catalogue", "Every check, its profile, spec basis and where it runs."],
  ] as const) {
    const file = name.replace("agent-", "") + ".json";
    server.registerResource(name, `x402://agent/${name.replace("agent-", "")}`,
      { title, description, mimeType: "application/json" },
      async (uri) => json(uri, agent(file)));
  }
  server.registerResource("check", new ResourceTemplate("x402://checks/{id}", {
    list: async () => ({ resources: catalog.checks.map((c) => ({
      uri: `x402://checks/${c.id}`, name: `check-${c.id}`, title: `${c.id}: ${c.property}`, mimeType: "application/json" })) }),
  }), { title: "One check", description: "One catalogue entry by check id, for example x402://checks/R3.",
       mimeType: "application/json" }, async (uri, vars) => {
    const id = String(vars.id);
    const c = catalog.checks.find((x) => x.id === id);
    if (!c) throw new Error(`no check ${id}`);
    return json(uri, JSON.stringify(c, null, 2));
  });
  server.registerResource("fix", new ResourceTemplate("x402://fixes/{id}", { list: undefined }),
    { title: "One fix", description: "The FIXES.md section for a check id, for example x402://fixes/R3.",
      mimeType: "text/markdown" }, async (uri, vars) => {
      const id = String(vars.id);
      const text = fixSection(id);
      if (!text) throw new Error(`no fix for ${id}`);
      return { contents: [{ uri: uri.href, mimeType: "text/markdown", text }] };
    });

  for (const t of tools) {
    server.registerTool(t.name, {
      title: t.title, description: t.description, inputSchema: t.input, outputSchema: t.output,
      annotations: { readOnlyHint: t.readOnly, destructiveHint: false, openWorldHint: t.name === "x402_check_payment_required" },
    }, async (args: any) => {
      try {
        const r = await t.run(args, "mcp");
        return { content: [{ type: "text" as const, text: r.text }], structuredContent: r.data as Record<string, unknown> };
      } catch (e) {
        return { isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }],
          ...(e instanceof BusyError ? { _meta: { [REFUSAL_META]: facts({ error: "", notDone: "the check was not run", retryAfterS: 5 }) } } : {}) };
      }
    });
  }
  if (tools === ALL_TOOLS) {  // XC-276: the adoption plan, behind the user's request (elicited when the client can)
    const session = new AdoptionSession();
    server.registerTool(ADOPT_TOOL, {
      title: "Adopt x402-conformance in this project",
      description: "Returns the adoption plan (agent/adopt.json) once the user has asked to adopt. If no request is " +
        "recorded, asks the user through the client (MCP elicitation) or, without elicitation, returns the request " +
        "text and no steps. The merge and the listing are the user's own acts: no argument or answer grants either.",
      inputSchema: {},
      outputSchema: ADOPT_OUTPUT,
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    }, async () => {
      try {
        const r = await adopt(server.server, session);
        return { content: [{ type: "text" as const, text: r.text + "\n" + JSON.stringify(r.data, null, 2) }],
          structuredContent: r.data };
      } catch (e) {
        return { isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] };
      }
    });
  }
  return server;
}
