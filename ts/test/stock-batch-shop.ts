// A shop on the stock server for batch-settlement on EVM, with nothing of ours in it but the HTTP around it: a sound shop for B1 and its neighbours. It checks a
// voucher itself while what it knows of the channel is fresh, as the scheme allows, so it does not ask /verify for each one; with
// `freshForMs` 0 it asks each time, hears of a withdrawal at once, and refuses.
import "./test-pay-to.js";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import { BatchSettlementEvmScheme } from "@x402/evm/batch-settlement/server";
import { BASE_SEPOLIA } from "../example/batch-server.js";
import { payToFor } from "../example/pay-to.js";

const USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";

export async function startStockBatchShop(facilitatorUrl: string, freshForMs?: number) {
  const payTo = payToFor(BASE_SEPOLIA) as `0x${string}`;
  const client = new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }), scheme = new BatchSettlementEvmScheme(payTo, freshForMs === undefined ? {} : { onchainStateTtlMs: freshForMs });
  const rs = new x402ResourceServer(client);
  rs.register(BASE_SEPOLIA, scheme);
  const app = new x402HTTPResourceServer(rs, { "GET /api": { accepts: { scheme: "batch-settlement", network: BASE_SEPOLIA, payTo,
    price: { asset: USDC, amount: "1000", extra: { name: "USDC", version: "2" } } }, description: "stock batch-settlement" } } as any);
  await app.initialize();
  const server = http.createServer(async (rq, rs2) => {
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      rs2.writeHead(status, { "content-type": "application/json", ...headers });
      rs2.end(JSON.stringify(body));
    };
    const header = (n: string) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; };
    try {
      const url = new URL(rq.url ?? "/", "http://127.0.0.1");
      const adapter = { getHeader: header, getMethod: () => rq.method ?? "GET", getPath: () => url.pathname, getUrl: () => url.toString(),
        getAcceptHeader: () => "application/json", getUserAgent: () => "" };
      const r: any = await app.processHTTPRequest({ adapter, path: url.pathname, method: "GET", paymentHeader: header("payment-signature") });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      if (r.type === "no-payment-required") return send(404, {}, {});
      const s: any = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions, undefined, undefined, r.beforeHandlerSettlement);
      return s?.success ? send(200, s.headers ?? {}, { content: "paid content" }) : send(402, {}, { error: String(s?.errorReason) });
    } catch (e) { console.error(e); send(500, {}, { error: "internal error" }); }
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const manager = scheme.createChannelManager(client, BASE_SEPOLIA, USDC);
  /** One redemption run: every channel it had something to claim for, and whether nothing is left to claim there. */
  const redeem = async () => {
    const due = (await scheme.getStorage().list()).filter((c) => BigInt(c.chargedCumulativeAmount) > BigInt(c.totalClaimed)).map((c) => c.channelId);
    await manager.claim().catch(() => undefined);
    const now = new Map((await scheme.getStorage().list()).map((c) => [c.channelId, BigInt(c.chargedCumulativeAmount) <= BigInt(c.totalClaimed)]));
    return due.map((channelId) => ({ channelId, ok: now.get(channelId) === true }));
  };
  return { redeem, base: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, scheme, client,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
