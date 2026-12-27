// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A resource server for R15 and R33, no settlement when the paid handler fails or refuses, on @x402/core's x402HTTPResourceServer with
// the exact scheme on Solana devnet or Base Sepolia. Six paid routes ($0.01 each), on GET
// or on the method the caller names:
//   /ok      the handler answers 200 (the control)
//   /fail    the handler answers 500
//   /moved   the handler answers 302 with a Location
//   /throws  the handler throws
//   /refuses the handler answers 400: something is wrong with the order
//   /cannot  the handler answers 422: it can't read the order
// The control runs the handler first and settles only when it answered 2xx, so a failed, redirected or thrown request
// is never charged (V2 6.1: in the authorization flow funds move only after the resource completes successfully).
// DELIVERY_FAULT shows what R15 catches:
//   settle_first      settles once /verify passes, then runs the handler (serve-after-settle)
//   settle_below_400  runs the handler first but settles anything below 400, so a redirect is charged
// and, of the same shape, what R33 catches; both say nothing of the settlement in their answer:
//   settle_unnamed    settles once /verify passes, then runs the handler
//   settle_below_500  runs the handler first but settles anything that is not a 5xx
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
export const DELIVERY_FAULTS = ["settle_first", "settle_below_400", "settle_unnamed", "settle_below_500"] as const;
export type DeliveryFault = "" | (typeof DELIVERY_FAULTS)[number];

interface Out { status: number; headers: Record<string, string>; body: unknown }

const HANDLERS: Record<string, () => Out> = {
  "/ok": () => ({ status: 200, headers: {}, body: { content: "paid content" } }),
  "/fail": () => ({ status: 500, headers: {}, body: { error: "the handler failed" } }),
  "/moved": () => ({ status: 302, headers: { location: "/ok" }, body: { moved: "/ok" } }),
  "/refuses": () => ({ status: 400, headers: {}, body: { error: "the order names no such item" } }),
  "/cannot": () => ({ status: 422, headers: {}, body: { error: "the order can't be read" } }),
  "/throws": () => { throw new Error("the handler threw"); },
};

/** What a request brought: the method, its content type, its body, and whether a payment came with it. */
export interface Asked { method: string; path: string; type?: string; body: string; paid: boolean }
export interface DeliveryServer { base: string; close(): Promise<void>; handled: Record<string, number>; asked: Asked[] }

export async function startDeliveryServer(facilitatorUrl: string, fault: DeliveryFault = "", network = DEVNET,
    port = 0, method = "GET"): Promise<DeliveryServer> {
  const rs = new x402ResourceServer(keepOpen(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 })));
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const routes: Record<string, unknown> = {};
  for (const p of Object.keys(HANDLERS)) routes[`${method} ${p}`] = { accepts, description: "delivery example" };
  const app = new x402HTTPResourceServer(rs, routes as any);
  await app.initialize();
  const handled: Record<string, number> = {}, asked: Asked[] = [];
  const run = (path: string): Out => {
    handled[path] = (handled[path] ?? 0) + 1;
    try { return HANDLERS[path](); } catch (e) { return { status: 500, headers: {}, body: { error: String(e).slice(0, 100) } }; }
  };
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => rq.method ?? "GET",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    const send = (o: Out) => {
      res.writeHead(o.status, { "content-type": "application/json", ...o.headers });
      res.end(JSON.stringify(o.body ?? {}));
    };
    try {
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      let body = "";
      try { for await (const c of rq) body += c; } catch { return; }   // its sender is gone, and there is nobody to answer
      asked.push({ method: adapter.getMethod(), path: url.pathname, type: adapter.getHeader("content-type"), body, paid: paymentHeader !== undefined });
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send({ status: 404, headers: {}, body: { error: "not found" } });
      if (r.type === "payment-error") return send({ status: r.response.status, headers: r.response.headers, body: r.response.body });
      const settle = async () => {
        try { return await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions); } catch { return null; }
      };
      if (fault === "settle_first" || fault === "settle_unnamed") {
        const s = await settle();
        if (!s?.success) return send({ status: 402, headers: s?.headers ?? {}, body: { error: "settlement failed" } });
        const o = run(url.pathname);
        return send(fault === "settle_unnamed" ? o : { ...o, headers: { ...o.headers, ...s.headers } });
      }
      const o = run(url.pathname);
      const below = ({ settle_below_400: 400, settle_below_500: 500 } as Record<string, number>)[fault];
      const charge = below ? o.status < below : o.status >= 200 && o.status < 300;
      if (!charge) return send(o);
      const s = await settle();
      if (!s?.success) return send({ status: 402, headers: s?.headers ?? {}, body: { error: "settlement failed" } });
      return send(fault === "settle_below_500" ? o : { ...o, headers: { ...o.headers, ...s.headers } });
    } catch (e) {
      send({ status: 500, headers: {}, body: { error: String(e).slice(0, 200) } });
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, handled, asked, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
