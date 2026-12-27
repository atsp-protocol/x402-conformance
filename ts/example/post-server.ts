// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A resource server whose paid route accepts only POST with a JSON body, like a JSON-RPC endpoint (XC-145). It is the
// example server's x402 set-up (@x402/core's x402HTTPResourceServer, exact on Solana devnet or Base Sepolia) on
// "POST /paid". A POST without a JSON object body is refused with 400 before any payment handling, so a probe that
// drops the body never reaches the payment path. A GET of the same path answers 200 with an info body by default (as
// many JSON-RPC endpoints do), or 405 with getAnswer 405. Every request is recorded (method, path, whether it carried
// a JSON body and a payment header), so a test can see what each probe sent.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { BASE_SEPOLIA, DEVNET } from "./server.js";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export interface SeenRequest { method: string; path: string; jsonBody: boolean; paid: boolean }

export async function startPostServer(facilitatorUrl: string, network = DEVNET, getAnswer: 200 | 405 = 200, port = 0):
    Promise<{ url: string; seen: SeenRequest[]; close(): Promise<void> }> {
  const rs = new x402ResourceServer(keepOpen(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 })));
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network),
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, { "POST /paid": { accepts: accepts as any, description: "a POST-only paid route" } });
  await app.initialize();
  const seen: SeenRequest[] = [];
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", `http://${rq.headers.host ?? "127.0.0.1"}`);
    const chunks: Buffer[] = [];
    try { for await (const c of rq) chunks.push(c as Buffer); } catch { return; }   // its sender is gone, and there is nobody to answer
    let parsed: unknown = undefined;
    try { parsed = chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : undefined; } catch { parsed = undefined; }
    const jsonBody = parsed !== null && typeof parsed === "object" && !Array.isArray(parsed);
    const paymentHeader = (rq.headers["payment-signature"] ?? rq.headers["x-payment"]) as string | undefined;
    seen.push({ method: rq.method ?? "", path: url.pathname, jsonBody, paid: !!paymentHeader });
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(typeof body === "string" ? body : JSON.stringify(body ?? {}));
    };
    if (url.pathname !== "/paid") return send(404, {}, { error: "not found" });
    if (rq.method === "GET" || rq.method === "HEAD") {
      if (getAnswer === 405) return send(405, { allow: "POST" }, { error: "use POST" });
      return send(200, {}, { jsonrpc: "2.0", info: "POST a JSON-RPC request to this endpoint" });
    }
    if (rq.method !== "POST") return send(405, { allow: "POST" }, { error: "use POST" });
    if (!jsonBody) return send(400, {}, { error: "a JSON object body is required" });
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => "POST",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    try {
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: "POST", paymentHeader });
      if (r.type === "no-payment-required") return send(200, {}, { result: "free" });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      let s;
      try {
        s = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions);
      } catch {
        return send(402, {}, { error: "settlement failed" });
      }
      if (s.success) return send(200, s.headers, { jsonrpc: "2.0", result: "paid content" });
      return send(s.response.status, s.response.headers, s.response.body);
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, seen,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}
