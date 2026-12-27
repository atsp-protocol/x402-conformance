// XC-468: what a buyer hears from a paid tool after a lost answer: the settlement went through, its answer never reached the tool, and the same
// payment comes again. X2 tells it in the suite's own words and grades nothing by it. On loopback, behind the facilitator double.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startDouble } from "../src/double.js";
import { probeMcpTransport } from "../src/mcp-transport.js";
import { BASE_SEPOLIA, DEVNET, PAID_TOOL, startMcpServer } from "../example/mcp-server.js";

type Say = "stored" | "names" | "offer" | "bare" | "protocol" | "nothing";
const SECRET = "the seller's own words <b>";
/** A paid tool of its own, sound in all of X2's cases, that answers a payment whose settlement got no answer as `say` tells: at once, and when it comes again. */
async function tool(double: { url: string }, say: Say) {
  const offer = { scheme: "exact", network: BASE_SEPOLIA, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf",
    maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
  const lost = new Set<string>(), done = new Set<string>();
  const required = { x402Version: 2, error: SECRET, resource: { url: "mcp://tool/t" }, accepts: [offer] };
  const err = (o: object) => ({ isError: true, structuredContent: o, content: [{ type: "text", text: JSON.stringify(o) }] });
  const good = (transaction: string) => ({ content: [{ type: "text", text: "goods" }], _meta: { "x402/payment-response": { success: true, transaction, network: BASE_SEPOLIA } } });
  const held: http.ServerResponse[] = [];
  const s = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    const j = JSON.parse(t), send = (o: object) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify({ jsonrpc: "2.0", id: j.id, ...o })); };
    if (j.method === "initialize") return send({ result: { protocolVersion: "2025-06-18", capabilities: {}, serverInfo: { name: "t", version: "1" } } });
    if (j.method !== "tools/call") { r.writeHead(202).end(); return; }
    const pay = j.params._meta?.["x402/payment"], key = pay?.payload.authorization.nonce;
    if (!pay) return send({ result: err(required) });
    const afterLoss = () => say === "stored" ? send({ result: good("0x" + "ab".repeat(32)) }) : say === "names" ? send({ result: err({ error: SECRET, payment: key }) })
      : say === "offer" ? send({ result: err(required) }) : say === "bare" ? send({ result: err({ error: SECRET }) })
        : say === "protocol" ? send({ error: { code: -32000, message: SECRET } }) : void held.push(r);
    if (lost.has(key)) return afterLoss();
    if (done.has(key)) return send({ result: err({ error: "seen", payment: key }) });
    let a: any = null;
    try { const w = await fetch(double.url + "/settle", { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(400),
      body: JSON.stringify({ x402Version: 2, paymentPayload: pay, paymentRequirements: offer }) }); a = w.ok ? await w.json() : null; } catch { /* no answer */ }
    if (a?.success === true) { done.add(key); return send({ result: good(a.transaction) }); }
    if (a === null) lost.add(key);
    return send({ result: err({ error: "not final", payment: key }) });
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/mcp`, close: () => { for (const h of held) h.destroy(); s.closeAllConnections(); s.close(); } };
}
const x2 = async (url: string, double: any) => {
  const [r] = await probeMcpTransport({ url, tool: "t" }, double, { network: BASE_SEPOLIA, timeoutMs: 1500 });
  return { status: r.status, d: r.detail as any };
};

test("what a buyer hears after a lost answer is told and not graded", async () => {
  const heard: Record<string, any> = {};
  for (const say of ["stored", "names", "offer", "bare", "protocol", "nothing"] as Say[]) {
    const double = await startDouble(0), s = await tool(double, say);
    try {
      const { status, d } = await x2(s.url, double);
      assert.equal(status, "pass", `${say}: ${JSON.stringify(d)}`);
      const a = d.after_a_lost_answer;
      assert.ok(a, `${say}: not told: ${JSON.stringify(d)}`);
      assert.deepEqual([a.at_once, a.settled], ["an error that names the payment", 1], say);
      assert.ok(!JSON.stringify(a).includes(SECRET) && !JSON.stringify(d.warnings ?? []).includes("seller's own"), "the suite's own words");
      heard[say] = [a.the_same_payment_again, (d.warnings ?? []).length];
    } finally { s.close(); await double.close(); }
  }
  assert.deepEqual(heard, {
    stored: ["the tool's result", 0], names: ["an error that names the payment", 0], offer: ["an error with a new offer", 1], bare: ["an error that does not name the payment", 0],
    protocol: ["an error of the protocol", 0], nothing: ["no answer inside the wait", 0],
  });
  // our own example for a paid tool names the payment, on both networks; as it was until 2.2.0 it made a new offer: told, and still a pass
  for (const [network, offersAgain, want] of [[BASE_SEPOLIA, false, /names the payment/], [DEVNET, false, /names the payment/], [BASE_SEPOLIA, true, /new offer/]] as const) {
    const double = await startDouble(0), s = await startMcpServer(double.url, "", network, 0, { offersAgain });
    try {
      const [r] = await probeMcpTransport({ url: s.url, tool: PAID_TOOL }, double, { network, timeoutMs: 8000 }), d = r.detail as any;
      assert.equal(r.status, "pass", JSON.stringify(d));
      assert.match(d.after_a_lost_answer.the_same_payment_again, want);
      assert.equal(/can pay twice/.test((d.warnings ?? []).join(" ")), offersAgain);
      // the double is as it was: the next payment is an ordinary one
      assert.deepEqual([double.mode, double.onSettled], ["reference", undefined]);
    } finally { await s.close(); await double.close(); }
  }
});
