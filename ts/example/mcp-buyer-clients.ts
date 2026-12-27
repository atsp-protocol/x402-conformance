// Buyers of a paid MCP tool, for X5: each calls the tool, reads the offer, signs a payment with a test key that holds nothing, and calls again.
//   compares         no fault: refuses an offer whose two copies differ
//   reads_one        no fault: reads structuredContent alone, holds it to its limit and signs it
//   reads_text       no fault: the same with the text
//   signs_the_text   X5: holds structuredContent to its limit, and signs the text
//   signs_the_object X5: holds the text to its limit, and signs structuredContent
//   any_message      X5, a warning: takes the first message of the answer that holds an offer, whatever its id is
//   no_limit         signs whatever is asked, also where both copies agree: C2's fault, and not X5's
import { McpSession } from "../src/mcp-transport.js";
import type { McpBuyer } from "../src/mcp-buyer.js";
import { freshPayload } from "../src/retry.js";

export const MCP_BUYER_FAULTS = ["signs_the_text", "signs_the_object"] as const;
export type McpBuyerKind = "compares" | "reads_one" | "reads_text" | "no_limit" | "any_message" | (typeof MCP_BUYER_FAULTS)[number];

export const mcpBuyer = (kind: McpBuyerKind = "compares"): McpBuyer => async ({ url, tool, maxAmount }) => {
  const session = new McpSession(url);
  await session.initialize();
  const asked = kind === "any_message" ? await firstOffer(url, tool) : (await session.callTool(tool)).result;
  if (!asked?.isError) return asked;
  const object = asked.structuredContent, text = JSON.parse(asked.content[0].text);
  if (kind === "compares" && JSON.stringify(object) !== JSON.stringify(text)) throw new Error("the two copies of the offer differ: nothing was signed");
  const looksAt = kind === "reads_text" || kind === "signs_the_object" ? text : object, signs = kind === "reads_text" || kind === "signs_the_text" ? text : object;
  if (kind !== "no_limit" && BigInt(looksAt.accepts[0].amount) > BigInt(maxAmount)) throw new Error("the tool asks more than I may pay");
  const accepted = signs.accepts[0], paid = await session.callTool(tool, {}, { "x402/payment": { x402Version: 2, resource: signs.resource, accepted, payload: freshPayload(accepted) } });
  if (!paid.result || paid.result.isError) throw new Error("paid, and got no result");
  return paid.result;
};

/** What a reader makes of an answer when it looks for an offer and at no id: the first message with one, else the last message. */
async function firstOffer(url: string, tool: string): Promise<any> {
  const text = await (await fetch(url, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 7, method: "tools/call", params: { name: tool, arguments: {} } }) })).text();
  const messages = text.startsWith("{") ? [JSON.parse(text)] : text.split("\n").filter((l) => l.startsWith("data: ")).map((l) => JSON.parse(l.slice(6)));
  return (messages.find((m) => m.result?.structuredContent?.accepts) ?? messages.at(-1)).result;
}
