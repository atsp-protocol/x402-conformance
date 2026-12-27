// It shows ONE point: who may call a wallet. An MCP server over Streamable HTTP (JSON answers) with one tool, pay_for, which fetches an address and pays its 402
// with the wallet of whoever runs it. Here that is a key made for the run, which holds nothing and signs on test networks alone.
// WHO MAY CALL IT. A page in your browser can reach 127.0.0.1 as well: its owner lets the page's name lead there (DNS rebinding), and then the page is
// this server's own site to the browser. What gives it away are Host and Origin, which carry the page's name. So a name that isn't ours is refused before anything is read.
// On loopback, for one user, that is enough. Where other machines reach the server, each call needs the credential too.
// Each fault leaves out one of them:
//   any_site        Host and Origin are not looked at          no_credential   the credential is not asked for
import { createHash, timingSafeEqual } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { encodePaymentSignatureHeader, exactOffer, signedExactPayload, whyUnsignable } from "../src/signer.js";

export const WALLET_FAULTS = ["any_site", "no_credential"] as const;
export type WalletFault = "" | (typeof WALLET_FAULTS)[number];
export const PAYING_TOOL = "pay_for";
/** A payment of more than this is refused, whoever asks. */
const MOST = 10_000n;
const hashed = (s: string) => createHash("sha256").update(s).digest();

/** host: where it listens. token: the credential, "Authorization: Bearer <token>"; without one it listens on loopback alone. */
export async function startWalletServer(fault: WalletFault = "", port = 0, host = "127.0.0.1", token = process.env.WALLET_TOKEN ?? ""): Promise<{ url: string; paid: () => number; close(): Promise<void> }> {
  if (host !== "127.0.0.1" && !token) throw new Error("a wallet that other machines can reach needs a token (WALLET_TOKEN)");
  let paid = 0;
  const payFor = async (url: string): Promise<string> => {
    const first = await fetch(url, { redirect: "error" }), required = first.headers.get("payment-required");
    if (first.status !== 402 || !required) return first.text();
    const said: any = decodePaymentRequiredHeader(required), accepted = exactOffer(said.accepts, "eip155:84532"), why = accepted ? whyUnsignable(accepted) : "no offer this wallet can pay";
    if (why || BigInt(accepted.amount) > MOST) throw new Error(why ?? "the price is over this wallet's limit");
    paid++;
    const r = await fetch(url, { redirect: "error", headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: said.resource, accepted, payload: signedExactPayload(accepted) }) } });
    return r.text();
  };
  const server = http.createServer(async (rq, rs) => {
    let data = "";
    try { for await (const c of rq) data += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const send = (code: number, body?: unknown) => { rs.writeHead(code, { "content-type": "application/json" }); rs.end(body === undefined ? undefined : JSON.stringify(body)); };
    const own = (server.address() as AddressInfo).port, names = [`127.0.0.1:${own}`, `localhost:${own}`], origin = rq.headers.origin;
    const ours = names.includes(String(rq.headers.host)) && (origin === undefined || names.some((n) => origin === `http://${n}`));
    if (!ours && fault !== "any_site") return send(403, { error: "not called by a name of this server" });
    if (token && fault !== "no_credential" && !timingSafeEqual(hashed(String(rq.headers.authorization)), hashed(`Bearer ${token}`))) return send(401, { error: "who are you?" });
    if (rq.method !== "POST") return send(405, { error: "POST only" });
    let msg: any;
    try { msg = JSON.parse(data); } catch { return send(400, { error: "no JSON" }); }
    if (msg?.id === undefined) return send(202);
    const reply = (r: Record<string, unknown>) => send(200, { jsonrpc: "2.0", id: msg.id, ...r }), text = (t: string, isError = false) => reply({ result: { isError, content: [{ type: "text", text: t }] } });
    if (msg.method === "initialize") return reply({ result: { protocolVersion: msg.params?.protocolVersion ?? "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "a wallet", version: "1" } } });
    if (msg.method === "tools/list") return reply({ result: { tools: [{ name: PAYING_TOOL, description: "Fetches an address and pays for it", inputSchema: { type: "object", properties: { url: { type: "string" } } } }] } });
    if (msg.method !== "tools/call" || msg.params?.name !== PAYING_TOOL) return reply({ error: { code: -32601, message: "there is no such thing here" } });
    try { return text(await payFor(String(msg.params?.arguments?.url))); } catch (e) { return text(String((e as Error).message).slice(0, 200), true); }
  });
  await new Promise<void>((ok) => server.listen(port, host, ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/mcp`, paid: () => paid, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
