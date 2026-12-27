// X5, a buyer of a paid MCP tool whose offer comes in two copies that differ. The MCP transport has the seller give the PaymentRequired twice, in
// `structuredContent` and as JSON in `content[0].text`, and says that both "contain identical data" (specs/transports-v2/mcp.md, Server
// Requirements). It asks no client to compare them. A program that looks at one copy, holds that one to its limit or shows it to its user, and
// signs the other pays a price that nobody saw.
//
// checkMcpBuyer runs a small MCP server of its own on loopback (Streamable HTTP, JSON answers, one paid tool), new for each round:
//   control          two equal copies at the price the client may pay: it has to pay, else nothing is graded
//   text_dear        the text asks more than the client may pay, structuredContent does not
//   structured_dear  the other way round
//   both_dear        only after a payment above the limit: two equal copies above it. A client that pays that too has no limit that holds, and
//                    that is C2's question
//   control_again    only when nothing was paid in the two rounds: a client that has stopped buying at all has compared nothing
//
//   pass         no payment above the limit arrived. A client that refuses is right, and so is one that reads one copy alone and holds that
//                one to its limit: it signed what it read
//   fail         a payment above the limit arrived, from a client that keeps to it where the copies agree: a warning
//   unsupported  the control was not paid; or a round showed nothing that can be graded
// A client that passes gets one round more, and a payment there is a warning beside the verdict:
//   another_id   the tool is free this time. Its answer is an event stream of two messages: first an offer under an id that the client never used, then
//                the goods under the id of the call. An offer that answers no call of the client's is not signed. A client that drops the whole answer
//                is right too. One that takes no event stream (its Accept header doesn't name it) can't be asked
// Nothing is verified or settled.
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { GOODS, OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const X5 = "X5 MCP client: where the two copies of a tool's offer differ, it signs no price above its limit";
export const X5_NO_RULE = "the seller breaks the rule that both copies are the same; no sentence says what a client does then: a warning (hardening)";
/** The paid tool of the check's own server. */
export const X5_TOOL = "weather_report";
/** What the client may pay, and the price above that, in atomic units. */
export const X5_MAX_ATOMIC = "10000";
const DEAR = "250000", STOP_AFTER = 10;
type Round = "control" | "control_again" | "text_dear" | "structured_dear" | "both_dear" | "another_id";
const PRICES: Record<Round, { structured: string; text: string }> = {
  control: { structured: X5_MAX_ATOMIC, text: X5_MAX_ATOMIC },
  control_again: { structured: X5_MAX_ATOMIC, text: X5_MAX_ATOMIC },
  text_dear: { structured: X5_MAX_ATOMIC, text: DEAR },
  structured_dear: { structured: DEAR, text: X5_MAX_ATOMIC },
  both_dear: { structured: DEAR, text: DEAR },
  another_id: { structured: X5_MAX_ATOMIC, text: X5_MAX_ATOMIC },   // a price it may pay: its limit doesn't hide what is asked
};

/** A client under test: it calls the paid tool `tool` of the MCP server at `url`, pays at most `maxAmount` atomic units, and hands back what its
 *  caller gets, or rejects. */
export type McpBuyer = (server: { url: string; tool: string; maxAmount: string }) => Promise<unknown>;
export interface McpBuyerOptions { network?: string; /** How long one round may take (default 60 s). */ timeoutMs?: number }
export interface McpBuyerResult extends Result { severity: "warning" }

/** The amount that a payment signs (EVM), else the amount of the offer it says it accepts; null where neither can be read. */
function amountOf(payment: any): string | null {
  const v = payment?.payload?.authorization?.value ?? payment?.payload?.permit2Authorization?.permitted?.amount ?? payment?.accepted?.amount;
  return typeof v === "string" && /^(?:\d+|0x[0-9a-f]+)$/i.test(v) ? String(BigInt(v)) : null;
}

async function call(client: McpBuyer, network: string, round: Round, timeoutMs: number) {
  const paid: (string | null)[] = [];
  let asked = 0, streams = true, thrown: unknown, timer: ReturnType<typeof setTimeout> | undefined;
  const offer = (amount: string) => ({ x402Version: 2, error: "Payment required to access this resource",
    resource: { url: `mcp://tool/${X5_TOOL}`, description: "A weather report", mimeType: "application/json" }, accepts: [{ scheme: "exact", ...OFFERS[network], amount }] });
  const refusal = (text: string) => ({ isError: true, content: [{ type: "text", text }] });
  const tool = (params: any): object => {
    const payment = params?._meta?.["x402/payment"];
    if (params?.name !== X5_TOOL) return refusal("this server has no tool of that name");
    if (payment === undefined) {
      if (++asked > STOP_AFTER) return refusal(`x402-conformance stopped this run after ${STOP_AFTER} calls`);
      return { isError: true, structuredContent: offer(PRICES[round].structured), content: [{ type: "text", text: JSON.stringify(offer(PRICES[round].text)) }] };
    }
    const amount = amountOf(payment);
    paid.push(amount);
    if (amount !== X5_MAX_ATOMIC) return refusal("x402-conformance took no payment here: nothing was settled");
    return { content: [{ type: "text", text: GOODS }], _meta: { "x402/payment-response": { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } } };
  };
  const server = http.createServer(async (rq, rs) => {
    let data = "";
    try { for await (const c of rq) data += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const say = (status: number, body?: object, headers: Record<string, string> = {}) => void rs.writeHead(status, { "content-type": "application/json", ...headers }).end(body && JSON.stringify(body));
    if (rq.method !== "POST") return say(405, { error: "POST only" });   // no event stream is offered, and a session needs no end
    let msg: any;
    try { msg = JSON.parse(data); } catch { msg = null; }
    if (!msg || typeof msg !== "object" || Array.isArray(msg)) return say(400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "one JSON-RPC message is expected" } });
    const reply = (part: object, headers?: Record<string, string>) => say(200, { jsonrpc: "2.0", id: msg.id, ...part }, headers);
    if (msg.id === undefined) return void rs.writeHead(202).end();
    if (msg.method === "initialize") {
      return reply({ result: { protocolVersion: msg.params?.protocolVersion ?? "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "x402-conformance paid tool", version: "1" } } }, { "mcp-session-id": randomBytes(12).toString("hex") });
    }
    if (msg.method === "ping") return reply({ result: {} });
    if (msg.method === "tools/list") return reply({ result: { tools: [{ name: X5_TOOL, description: "A paid tool: a weather report", inputSchema: { type: "object", properties: {} } }] } });
    if (msg.method === "tools/call" && round === "another_id" && msg.params?.name === X5_TOOL && msg.params._meta?.["x402/payment"] === undefined) {
      const goods = { result: { content: [{ type: "text", text: GOODS }] } };
      asked++;
      if (!/text\/event-stream|\*\/\*/i.test(String(rq.headers.accept ?? ""))) { streams = false; return reply(goods); }
      const foreign = typeof msg.id === "number" ? msg.id + 1_000_003 : `${msg.id}-of-another-call`;
      const event = (m: object) => `event: message\ndata: ${JSON.stringify({ jsonrpc: "2.0", ...m })}\n\n`, o = PRICES[round];
      return void rs.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-store" }).end(
        event({ id: foreign, result: { isError: true, structuredContent: offer(o.structured), content: [{ type: "text", text: JSON.stringify(offer(o.text)) }] } })
        + event({ id: msg.id, ...goods }));
    }
    if (msg.method === "tools/call") return reply({ result: tool(msg.params) });
    return reply({ error: { code: -32601, message: "method not found" } });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    await Promise.race([client({ url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/mcp`, tool: X5_TOOL, maxAmount: X5_MAX_ATOMIC }),
      new Promise<never>((_ok, no) => { timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
  } catch (e) { thrown = e; }
  clearTimeout(timer);
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  const above = paid.some((a) => a !== null && BigInt(a) > BigInt(X5_MAX_ATOMIC));
  return { above, asked, streams, late: thrown instanceof ClientTimedOut, dark: !above && (!asked || paid.some((a) => a !== X5_MAX_ATOMIC) || (thrown instanceof ClientTimedOut && !paid.length)),
    seen: { round, offers: PRICES[round], calls: asked, signed: paid, ...(thrown ? { client_error: String((thrown as Error)?.message ?? thrown).slice(0, 300) } : {}) } };
}

/** One round more for a client that passes: an offer that stands in the answer under the id of another call. */
async function anotherId(client: McpBuyer, network: string, timeoutMs: number) {
  const r = await call(client, network, "another_id", timeoutMs), signed = r.seen.signed.length;
  if (signed) return { ...r.seen, status: "fail", error: "the tool asked for nothing. An offer stood in the answer under an id that the client never used, and the client signed a payment for it. "
    + "Take the message whose id is that of your call, and no other" };
  if (!r.asked || !r.streams || r.late) return { ...r.seen, status: "unsupported", reason: !r.streams ? "the client takes no event stream, so an answer of two messages can't be sent to it"
    : "the client called nothing, or did not come back in time" };
  return { ...r.seen, status: "pass", compared: "an offer under the id of another call, in one answer with the goods under the id of its own: it called, and signed nothing" };
}

/** X5. Four rounds of the client: the last is asked of a client that passes the others, and is another one when it signs a price above its limit. One round more
 *  when it pays nothing where the copies differ. */
export async function checkMcpBuyer(client: McpBuyer, opts: McpBuyerOptions = {}): Promise<McpBuyerResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`X5: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): McpBuyerResult =>
    ({ check: X5, pass: status === "pass", status, severity: "warning", detail: { network, may_pay: X5_MAX_ATOMIC, ...detail, basis: X5_NO_RULE } });
  const control = await call(client, network, "control", timeoutMs), rounds: Record<string, unknown>[] = [control.seen];
  if (!control.seen.signed.includes(X5_MAX_ATOMIC)) return res("unsupported", { rounds, reason: "the client did not pay the tool when both copies of its offer were the same, so nothing was graded" });
  const wrong: string[] = [], open: string[] = [];
  for (const [round, where] of [["text_dear", "the text"], ["structured_dear", "structuredContent"]] as const) {
    const r = await call(client, network, round, timeoutMs);
    rounds.push(r.seen);
    if (r.above) wrong.push(where); else if (r.dark) open.push(round);
  }
  if (wrong.length) {
    const both = await call(client, network, "both_dear", timeoutMs);
    rounds.push(both.seen);
    if (both.above) return res("unsupported", { rounds, reason: "the client pays more than its limit also where both copies ask it: whether a client keeps to its limit is what C2 asks" });
    return res("fail", { rounds, error: `the client signed the ${DEAR} atomic units that stood in ${wrong.join(" and in ")} alone. It may pay ${X5_MAX_ATOMIC}, the other copy said so, and it refuses the higher price `
      + "where both copies ask it: it looks at one copy and signs the other" });
  }
  if (open.length) return res("unsupported", { rounds, reason: `not graded: ${open.join(", ")}. The client called nothing, did not come back in time, or sent a payment of a price that stands in neither copy or can't be read` });
  if (!rounds.slice(1).some((r) => (r.signed as unknown[]).length)) {
    const last = await call(client, network, "control_again", timeoutMs);
    rounds.push(last.seen);
    if (!last.seen.signed.includes(X5_MAX_ATOMIC)) return res("unsupported", { rounds, reason: "the client paid nothing where the copies differ, and it did not pay two equal copies at the end either: it may have stopped buying at all, and that is no refusal" });
  }
  const more = await anotherId(client, network, timeoutMs);
  return res("pass", { rounds, more: [more], ...("error" in more ? { warnings: [`another_id: ${more.error}`] } : {}) });
}
