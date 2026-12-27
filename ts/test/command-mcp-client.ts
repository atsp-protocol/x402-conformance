// A buyer of a paid MCP tool as a program, for `client --start "..." --mcp`: one paid call of the tool X402_MCP_TOOL at X402_RESOURCE_URL. With no
// argument it does the right thing; with one it is that build of ts/example/mcp-buyer-clients.ts.
import { mcpBuyer, type McpBuyerKind } from "../example/mcp-buyer-clients.js";

const { X402_RESOURCE_URL: url = "", X402_MCP_TOOL: tool = "", X402_CLIENT_MAX_ATOMIC: maxAmount = "0" } = process.env;
const say = (o: unknown) => { process.stdout.write(JSON.stringify(o) + "\n"); };
mcpBuyer((process.argv[2] as McpBuyerKind | undefined) ?? "compares")({ url, tool, maxAmount }).then((value) => say({ value }), (e) => say({ error: String(e?.message ?? e) }));
