// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// An example resource server on @x402/core's x402HTTPResourceServer with the exact scheme on Solana devnet (@x402/svm)
// or, with EXAMPLE_NETWORK=eip155:84532, Base Sepolia (@x402/evm).
// It serves GET /paid only after processSettlement reports success. X402_FACILITATOR_URL names its facilitator.
// It is the stock SDK and one guard, on purpose, and shows what the stock SDK does. Under probe --full it fails R16, R17, R18:
// a paid HEAD is settled, the paid answer may be kept by a shared cache, and a payment whose settlement was unsure is not served
// when it went through. A buyer whose client went away is told that the payment went through, and gets no goods either.
// hardened-server.ts serves both.
// EXAMPLE_FAULT shows what the probe catches:
//   serve_after_verify   serves once /verify passes and settles afterwards, ignoring the outcome
//   serve_on_any_settle  calls /settle but serves whatever it answers or throws
//   forgets              the stock SDK without the guard: a payment that was open is verified and offered again (R14)
//   serve_unpaid         serves the paid route with no payment at all (R0)
//   no_payment_response  settles correctly but drops the PAYMENT-RESPONSE header (R10)
//   refuse_before_settle calls /verify, then refuses every paid request before /settle (R1; R3-R9 never reached)
//   refuse_after_first   serves the first paid request properly, then refuses every later one before it asks the
//                        facilitator anything (R3-R9 never reached)
//   pending_202_ack      on settlement_pending answers 202 with the pending state (transaction, network) and no
//                        resource: R8 passes (V2 9 sets no status for this; it is not serving)
//   pending_202_content  on settlement_pending answers 202 with the pending state AND the content: R8 fails
//   pending_200_dynamic  on settlement_pending serves 200 with content that differs per request: R8 fails
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { encodePaymentResponseHeader } from "@x402/core/http";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
const DEVNET_USDC = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
const BASE_SEPOLIA_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";

export async function startExample(facilitatorUrl: string, fault = "", port = 0, network = DEVNET):
    Promise<{ url: string; close(): Promise<void> }> {
  const client = new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 });
  // The guard stands aside for the two faults that are about the SECOND try of a payment: it would answer before the faulty shop can.
  const rs = new x402ResourceServer(fault === "forgets" || fault === "serve_on_any_settle" ? client : keepOpen(client));
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: payToFor(BASE_SEPOLIA),
      price: { asset: BASE_SEPOLIA_USDC, amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: payToFor(network), price: { asset: DEVNET_USDC, amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, {
    "GET /paid": { accepts: accepts as any, description: "example paid route" },
  });
  await app.initialize();
  let paidSeen = 0;
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", `http://${rq.headers.host ?? "127.0.0.1"}`);
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => rq.method ?? "GET",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(typeof body === "string" ? body : JSON.stringify(body ?? {}));
    };
    try {
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      if (fault === "serve_unpaid" && !paymentHeader) return send(200, {}, { content: "paid content" });
      if (paymentHeader && fault === "refuse_after_first" && ++paidSeen > 1) {
        return send(429, {}, { error: "too many paid requests" });
      }
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send(200, {}, { free: true });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      if (fault === "refuse_before_settle") return send(402, {}, { error: "payment refused" });
      if (fault === "serve_after_verify") {
        send(200, {}, { content: "paid content" });
        app.processSettlement(r.paymentPayload, r.paymentRequirements).catch(() => {});
        return;
      }
      let s;
      try {
        s = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions);
      } catch (e) {
        if (fault === "serve_on_any_settle") return send(200, {}, { content: "paid content" });
        return send(402, {}, { error: "settlement failed" });
      }
      if (!s.success && s.errorReason === "settlement_pending" && fault.startsWith("pending_")) {
        const state = { success: false, errorReason: "settlement_pending", transaction: s.transaction, network: s.network };
        const pr = { "PAYMENT-RESPONSE": encodePaymentResponseHeader(state as any) };
        if (fault === "pending_202_ack") return send(202, pr, { status: "pending", transaction: s.transaction, network: s.network });
        if (fault === "pending_202_content") return send(202, pr, { status: "pending", content: "paid content" });
        if (fault === "pending_200_dynamic") return send(200, {}, { content: `paid content ${Date.now()}-${Math.random()}` });
      }
      if (s.success && fault === "no_payment_response") return send(200, {}, { content: "paid content" });
      if (s.success || fault === "serve_on_any_settle") return send(200, s.headers, { content: "paid content" });
      return send(s.response.status, s.response.headers, s.response.body);
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
if (isMain && process.env.X402_FACILITATOR_URL) {
  startExample(process.env.X402_FACILITATOR_URL, process.env.EXAMPLE_FAULT ?? "", Number(process.env.PORT ?? 4020),
    process.env.EXAMPLE_NETWORK ?? DEVNET)
    .then((s) => console.log(JSON.stringify({ listening: s.url })));
}
