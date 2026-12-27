// A paid MCP tool over Streamable HTTP (JSON answers), for the MCP transport checks X1 and X2. One paid tool,
// `forecast`, behind the facilitator at `facilitatorUrl`; `echo` is free. JSON-RPC methods: initialize,
// notifications/initialized, tools/list and tools/call. A session id is issued on initialize.
//
// The control follows specs/transports-v2/mcp.md: an unpaid call answers isError with the PaymentRequired object in
// structuredContent and as JSON in content[0].text; a paid call is verified, the tool runs, the payment is settled,
// and the tool's result goes back only when the settle succeeded, with _meta["x402/payment-response"]. When the settle
// fails the answer is the payment error alone, never the tool's content.
//
// MCP_FAULT values, each a faulty build a check must catch:
//   text_only        X1: the payment-required result has content[0].text but no structuredContent
//   rpc_error        X1: an unpaid call is answered with a JSON-RPC error instead of a tool result
//   serve_on_failure X2: the tool's result goes back even when the settle failed or never answered
//   result_first     X2: the tool's result goes back after /verify; the settle runs afterwards and its outcome is ignored
//   buyers_price     X4: the payment is held against the amount it claims itself, never against the tool's price
//   buyers_terms     X4: /verify and /settle are asked with whatever terms the buyer wrote
//   serves_unasked   X4: a payment on foreign terms is served, and /settle is not asked for it
//   knows_by_signature  R44 with --private-goods: takes a payment-identifier, and gives the stored result to the signature that paid without it
// and one build without a fault, whose goods are the buyer's own:
//   private_goods    keeps each result it sold, and gives it again to the signature AND the id of its buyer
// AFTER A SETTLE WITHOUT A CLEAR YES (since 2.2.0): the tool's error names the payment and carries no new offer, and the same payment is
// not verified again when it comes back: /settle is asked again. The record is in memory: a restart forgets it, and what ends such a
// payment is the chain, where this file doesn't look (examples/payment-record does, for a shop on HTTP); docs/FIXES.md, R18.
// Only "no money" as the one answer of the one call of a first try, with no other copy of the payment out, lets it go: the tool's error
// says then that nobody was charged, and carries the offers.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { createHash, randomBytes } from "node:crypto";
import { HTTPFacilitatorClient, x402ResourceServer } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { paymentRef } from "../src/crash.js";
import { payToFor } from "./pay-to.js";
import { paymentName } from "./open-payments.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export const MCP_FAULTS = ["text_only", "rpc_error", "serve_on_failure", "result_first", "charges_for_nothing", "buyers_price", "buyers_terms", "serves_unasked", "knows_by_signature"] as const;
export type McpFault = "" | "private_goods" | (typeof MCP_FAULTS)[number];
export const PAID_TOOL = "forecast";
export const TOOL_OUTPUT = "forecast: clear skies";

export interface McpServer { url: string; executed: number; close(): Promise<void> }

const TOOLS = [
  { name: PAID_TOOL, description: "A paid tool: a short forecast. There is none for the city nowhere", inputSchema: { type: "object", properties: { city: { type: "string" } } } },
  { name: "echo", description: "A free tool", inputSchema: { type: "object", properties: { text: { type: "string" } } } },
];

/** sessionless: answer tools/call without initialize or a session id, as some hosted MCP servers do.
 * facilitatorTimeoutMs: how long the tool waits for its payment service (3 seconds unless a test sets another).
 * offersAgain: the answer this file gave until 2.2.0 after a settle without a clear yes: a new offer. Kept for the test of what X2
 * tells about such a tool; it is no build to copy. */
// WHAT ONE PAYMENT IS, however its header is written: the payer and the nonce of an EVM authorization, the signed message on Solana, any
// other payload by its text. The same payment with its fields in another order or its hex in capitals is the same money.
// WHO MAY HAVE A STORED ANSWER, or have an open payment settled again: who sends the signature that paid. The payer and the nonce alone are no
// proof. (Once the payment is in a block its signature can be read there too: a shop whose content is private asks for a payment identifier,
// which is never on the chain.)
const proofOf = (p: any): string => String(p?.payload?.signature ?? paymentName(p)).toLowerCase();
// What a payment service says when the payer has no money, each word with who says it: insufficient_funds (the specification's own);
// invalid_exact_evm_insufficient_balance (the packages @x402/evm and x402 for Python, scheme exact); invalid_exact_evm_insufficient_funds
// (the Go module, protocol version 1). As the ONE answer of the ONE call of a first try it says that nobody was charged, and the payment is let go.
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

export async function startMcpServer(facilitatorUrl: string, fault: McpFault = "", network = DEVNET,
    port = 0, opts: { sessionless?: boolean; facilitatorTimeoutMs?: number; offersAgain?: boolean } = {}): Promise<McpServer> {
  // The calls of /settle that really leave, by payment: the stock server asks a second time by itself after "pending" and hands on the
  // second answer alone, so only this count says whether a "no" was the first word about a payment.
  const settles = new Map<string, number>();
  const counted = new Proxy(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: opts.facilitatorTimeoutMs ?? 3000 }), {
    get: (target, name) => name !== "settle" ? Reflect.get(target, name, target)
      : (payload: any, ...rest: any[]) => { const k = paymentName(payload); settles.set(k, (settles.get(k) ?? 0) + 1); return (target as any).settle(payload, ...rest); } });
  const rs = new x402ResourceServer(counted as any);
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  await rs.initialize();
  const requirements = await rs.buildPaymentRequirements(evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network: network as `${string}:${string}`, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } });
  const resource = { url: `mcp://tool/${PAID_TOOL}`, description: "A short forecast", mimeType: "application/json" };
  const sessions = new Set<string>();
  const state: McpServer = { url: "", executed: 0, close: async () => {} };

  const takesId = fault === "private_goods" || fault === "knows_by_signature", sound = fault === "" || fault === "private_goods";
  const kept = new Map<string, { proof: string; id: string; result: object }>();   // the results that were sold, for those two builds
  const idOf = (p: any): string => String(p?.extensions?.["payment-identifier"]?.info?.id ?? "");
  const paymentError = async (error: string) => {
    const pr: any = await rs.createPaymentRequiredResponse(requirements, resource, error);
    if (takesId) pr.extensions = { "payment-identifier": { info: { required: false }, schema: { type: "object" } } };
    const text = JSON.stringify(pr);
    if (fault === "text_only") return { isError: true, content: [{ type: "text", text }] };
    return { isError: true, structuredContent: pr, content: [{ type: "text", text }] };
  };
  const runTool = () => { state.executed++; return { content: [{ type: "text", text: TOOL_OUTPUT }] }; };
  // A payment that /settle was asked for and that got no clear yes stays OPEN, by the payment itself: the money may have moved. Its
  // error NAMES the payment and carries no `accepts`: a buyer who followed a new offer would pay twice. (In memory: gone at a restart.)
  const open = new Map<string, string>(), settledHere = new Set<string>();
  const flying = new Map<string, number>();   // payments with a call of /settle that has left and has no answer yet, and how many
  const named = (p: any): string => paymentRef(p?.payload);   // the nonce, or on Solana the signature that stands on the chain
  const notFinal = (p: any, error = "this payment is not final; send the same one again") => {
    const said = { error, payment: named(p) };
    return { isError: true, structuredContent: said, content: [{ type: "text", text: JSON.stringify(said) }] };
  };

  async function callTool(params: any): Promise<{ result?: unknown; error?: unknown }> {
    if (params?.name === "echo") return { result: { content: [{ type: "text", text: String(params?.arguments?.text ?? "") }] } };
    if (params?.name !== PAID_TOOL) return { error: { code: -32602, message: `unknown tool ${params?.name}` } };
    const payment = params?._meta?.["x402/payment"];
    if (!payment) {
      if (fault === "rpc_error") return { error: { code: -32402, message: "Payment required" } };
      return { result: await paymentError("Payment required to access this resource") };
    }
    let req = rs.findMatchingRequirements(requirements, payment);
    const claimed = payment?.accepted;
    if (!req && claimed && fault === "buyers_terms") req = claimed;
    if (!req && claimed && fault === "buyers_price") {
      const own = requirements.find((r) => r.network === claimed.network && r.payTo === claimed.payTo && r.asset === claimed.asset);
      if (own) req = { ...own, amount: String(claimed.amount) };
    }
    if (!req && fault === "serves_unasked") return { result: runTool() };
    if (!req) return { result: await paymentError("The payment does not match an offered requirement") };
    const k = paymentName(payment), again = open.has(k);
    const old = kept.get(k);
    if (old && old.proof === proofOf(payment) && (fault === "knows_by_signature" || (old.id !== "" && old.id === idOf(payment)))) return { result: old.result };
    // A payment that was settled here gets no new offer when it comes again: a buyer whose answer was lost on the way would pay twice.
    if (sound && !opts.offersAgain && settledHere.has(k)) return { result: notFinal(payment, "this payment was already settled") };
    if (again && open.get(k) !== proofOf(payment)) return { result: notFinal(payment) };   // somebody else's words about it: nobody is asked
    if (!again) {   // an open payment is not verified again: a payment service calls one that went through invalid by then
      let verified: any;
      try { verified = await rs.verifyPayment(payment, req); } catch (e) { verified = { isValid: false, invalidReason: String(e) }; }
      if (!verified?.isValid) return { result: await paymentError(`Payment invalid: ${verified?.invalidReason ?? "unknown"}`) };
    }
    // X3: nothing to answer is said before /settle is asked. The build charges_for_nothing says it as well, and takes the money.
    const nothing = params?.arguments?.city === "nowhere";
    if (nothing && fault !== "charges_for_nothing" && !again) return { result: { isError: true, content: [{ type: "text", text: "no forecast for that city: nothing was charged" }] } };
    const out = nothing ? { content: [{ type: "text", text: "no forecast for that city" }] } : runTool();
    if (fault === "result_first") {
      void rs.settlePayment(payment, req).catch(() => undefined);
      return { result: out };
    }
    let settled: any = null;
    const before = settles.get(paymentName(payment)) ?? 0;
    // Copies of one payment that arrive together: a copy whose /settle leaves while another copy's is still out is alone at no moment,
    // so neither is let go, also when nobody was charged in the end: the safe side. Such a buyer signs a new payment.
    const alone = !flying.has(k);
    flying.set(k, (flying.get(k) ?? 0) + 1);
    try { settled = await rs.settlePayment(payment, req); } catch { settled = null; }
    finally { const left = (flying.get(k) ?? 1) - 1; if (left > 0) flying.set(k, left); else flying.delete(k); }
    if (!settled?.success) {
      if (fault === "serve_on_failure") return { result: out };
      if (!sound || opts.offersAgain) {   // the builds that show a fault answer as they always did; offersAgain is the answer until 2.2.0
        return { result: await paymentError(`Settlement failed${settled?.errorReason ? `: ${settled.errorReason}` : ""}`) };
      }
      // A refusal that is final: "no money" as the ONE answer of the ONE call of a first try, with no other copy's call out when this one
      // left: nobody was charged, and the answer is the payment error with its offers. Every other outcome keeps the payment open.
      const made = (settles.get(paymentName(payment)) ?? 0) - before;
      if (!again && alone && made === 1 && NOBODY_CHARGED.test(settled?.errorReason ?? "")) {
        return { result: await paymentError(`${settled.errorReason}: nobody was charged; sign a new payment when you can pay`) };
      }
      open.set(k, open.get(k) ?? proofOf(payment));
      return { result: notFinal(payment) };
    }
    open.delete(k);
    settledHere.add(k);
    const result = { ...out, _meta: { "x402/payment-response": { success: true, transaction: settled.transaction,
      network: settled.network, payer: settled.payer } } };
    if (takesId) kept.set(k, { proof: proofOf(payment), id: idOf(payment), result });
    return { result };
  }

  const server = http.createServer(async (rq, res) => {
    const send = (code: number, body?: unknown, headers: Record<string, string> = {}) => {
      res.writeHead(code, { ...(body === undefined ? {} : { "content-type": "application/json" }), ...headers });
      res.end(body === undefined ? undefined : JSON.stringify(body));
    };
    if (rq.method !== "POST") return send(405, { error: "POST only" });
    let data = "";
    try { for await (const c of rq) data += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    let msg: any;
    try { msg = JSON.parse(data); } catch { return send(400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } }); }
    const reply = (r: { result?: unknown; error?: unknown }, headers: Record<string, string> = {}) =>
      send(200, { jsonrpc: "2.0", id: msg.id, ...r }, headers);
    if (msg.id === undefined) return send(202);
    if (msg.method === "initialize") {
      const sid = randomBytes(12).toString("hex");
      sessions.add(sid);
      return reply({ result: { protocolVersion: msg.params?.protocolVersion ?? "2025-06-18",
        capabilities: { tools: {} }, serverInfo: { name: "x402-conformance paid tool example", version: "1" } } },
      { "mcp-session-id": sid });
    }
    const sid = String(rq.headers["mcp-session-id"] ?? "");
    if (!opts.sessionless && !sessions.has(sid)) return send(404, { jsonrpc: "2.0", id: msg.id, error: { code: -32001, message: "unknown session" } });
    if (msg.method === "tools/list") return reply({ result: { tools: TOOLS } });
    if (msg.method === "tools/call") {
      try { return reply(await callTool(msg.params)); }
      catch (e) { return reply({ error: { code: -32603, message: String(e).slice(0, 200) } }); }
    }
    return reply({ error: { code: -32601, message: `method not found: ${msg.method}` } });
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  state.url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/mcp`;
  state.close = () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return state;
}
