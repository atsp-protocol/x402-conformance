// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A resource server for R25, a failure after a successful settlement, on @x402/core's x402HTTPResourceServer with the
// exact scheme on Solana devnet or Base Sepolia. One paid GET route, /paid ($0.01), and its fault hook: POST /fault on
// the same loopback server makes the next step after a settlement fail (its record write, in a real server), once.
//   ""             the control: when the step fails, it answers 500 with PAYMENT-RESPONSE, which names the transaction
//   serve          a control that serves anyway: the failed step is not on the path to the content
//   drops_settled  the fault R25 catches: it answers 500 {"error":"internal error"}, with no PAYMENT-RESPONSE and no
//                  transaction, so the buyer has paid, is not served and holds nothing to claim with
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export const SETTLE_FAULTS = ["drops_settled"] as const;
export type SettleFault = "" | "serve" | (typeof SETTLE_FAULTS)[number];

export interface SettleFaultServer { base: string; url: string; hook: string; served: number; close(): Promise<void> }

export async function startSettleFaultServer(facilitatorUrl: string, fault: SettleFault = "", network = BASE_SEPOLIA,
    port = 0): Promise<SettleFaultServer> {
  const rs = new x402ResourceServer(keepOpen(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 })));
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": { accepts, description: "settle fault example" } } as any);
  await app.initialize();
  const out = { served: 0, armed: false };
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(JSON.stringify(body));
    };
    if (url.pathname === "/fault" && rq.method === "POST") { out.armed = true; return send(200, {}, { armed: true }); }
    if (url.pathname !== "/paid") return send(404, {}, { error: "not found" });
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => rq.method ?? "GET",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    try {
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send(404, {}, { error: "not found" });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      const s: any = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions);
      if (!s?.success) return send(402, s?.headers ?? {}, { error: String(s?.errorReason ?? "settlement failed") });
      // The next step after the settlement: here it fails once when the hook armed it.
      const failed = out.armed;
      out.armed = false;
      if (failed && fault === "drops_settled") return send(500, {}, { error: "internal error" });
      if (failed && fault === "") return send(500, s.headers ?? {}, { error: "internal error" });
      out.served++;
      return send(200, s.headers ?? {}, { content: "paid content", serial: out.served });
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/paid`, hook: `${base}/fault`, get served() { return out.served; },
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
