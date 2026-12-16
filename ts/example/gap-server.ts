// Hand-rolled paid resource server for the gap-closure checks (R11g, R27, R28, R29, R30, R31). It is deliberately
// small and uses the suite's facilitator double through HTTPFacilitatorClient; each fault reproduces one mistake.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
const ASSET_EVM = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const ASSET_SVM = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
const PAYTO_EVM = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const PAYTO_SVM = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin";

export type GapFault = "" | "serve_after_verify_fail" | "settle_after_verify_fail" | "handler_before_paywall"
  | "empty_tx" | "wrong_network" | "success_on_failed_settle" | "no_record" | "accept_conflicting"
  | "trust_body_client" | "empty_error_reason" | "same_atomic";

export interface GapServer {
  base: string; url: string; executed: () => number; close(): Promise<void>;
}

export async function startGapServer(facilitatorUrl: string, fault: GapFault = "", network = BASE_SEPOLIA,
    port = 0): Promise<GapServer> {
  const net = network as `${string}:${string}`;
  const evm = net.startsWith("eip155:");
  const asset = evm ? ASSET_EVM : ASSET_SVM;
  const payTo = evm ? PAYTO_EVM : PAYTO_SVM;
  const extra = evm ? { name: "USDC", version: "2" } : { feePayer: "11111111111111111111111111111111" };
  const facilitator = new HTTPFacilitatorClient({ url: facilitatorUrl });
  let executions = 0;
  let serial = 0;
  const sameStore = new Map<string, any>();
  const reqFor = (amount: string, base: string) => ({
    scheme: "exact", network: net, amount, asset, payTo, maxTimeoutSeconds: 60, extra,
  });
  const requiredFor = (amount: string, base: string, error?: string) => ({
    x402Version: 2, ...(error ? { error } : {}), resource: { url: `${base}/paid`, description: "gap example", mimeType: "application/json" },
    accepts: [reqFor(amount, base)],
  });
  const server = http.createServer(async (rq, rs) => {
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    const json = (code: number, obj: unknown, headers: Record<string, string> = {}) => {
      rs.writeHead(code, { "content-type": "application/json", ...headers });
      rs.end(JSON.stringify(obj));
    };
    let raw = "";
    for await (const c of rq) raw += c;
    if ((rq.url ?? "").split("?")[0] !== "/paid") return json(404, { error: "not found" });
    if (fault === "handler_before_paywall") executions++;
    const rawSigs: string[] = [];
    for (let i = 0; i < rq.rawHeaders.length; i += 2) {
      if (rq.rawHeaders[i].toLowerCase() === "payment-signature") rawSigs.push(rq.rawHeaders[i + 1]);
    }
    // R31: a server that reads only one duplicate value is the fault; the control refuses duplicates.
    if (rawSigs.length > 1 && fault !== "accept_conflicting") {
      return json(400, { error: "duplicate_payment_signature" });
    }
    const sig = rawSigs.length ? rawSigs[0] : undefined;
    let bodyTier = "cheap";
    if (rq.method === "POST" && raw) {
      try { const b = JSON.parse(raw); bodyTier = b?.tier === "pro" ? "pro" : "cheap"; } catch { bodyTier = "cheap"; }
    }
    const amountForTier = (tier: string) => tier === "pro" ? "1000000" : "10000";
    const ownAmount = amountForTier(bodyTier);
    if (!sig) {
      const pr = requiredFor(ownAmount, base, "PAYMENT-SIGNATURE header is required");
      return json(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr as any) });
    }
    let payload: any;
    try { payload = decodePaymentSignatureHeader(sig); } catch {
      return json(400, { error: "invalid_payment_signature" });
    }
    const serveEntry = (entry: any) => json(200, entry.body, { "PAYMENT-RESPONSE": entry.header });
    if (fault === "same_atomic") {
      const slot = sameStore.get(sig);
      if (slot?.entry) return serveEntry(slot.entry);
      if (slot?.pending) {
        const hit = await slot.pending;
        if (hit) return json(409, { error: "duplicate_payment", transaction: hit.header ? "settled" : "" });
        return json(402, { error: "earlier request with this payment did not settle" });
      }
      let release!: (e: any) => void;
      const pending = new Promise<any>((ok) => { release = ok; });
      sameStore.set(sig, { pending, release });
    }
    const requirements = fault === "trust_body_client" && payload?.accepted ? payload.accepted : reqFor(ownAmount, base);
    // A correct server binds the payment to the requirements it priced for this request; trust_body_client is the fault.
    const acc = payload?.accepted ?? {};
    const same = (x: unknown, y: unknown) => String(x ?? "").toLowerCase() === String(y ?? "").toLowerCase();
    if (fault !== "trust_body_client" && !(same(acc.scheme, requirements.scheme) && same(acc.network, requirements.network)
        && same(acc.amount, requirements.amount) && same(acc.asset, requirements.asset) && same(acc.payTo, requirements.payTo))) {
      const pr = requiredFor(ownAmount, base, "invalid_payment_requirements");
      return json(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr as any) });
    }
    let verify: any = null;
    try { verify = await facilitator.verify(payload, requirements); } catch (e) { verify = null; }
    if (!verify?.isValid) {
      if (fault === "serve_after_verify_fail") {
        executions++;
        return json(200, { content: "served after refused verify" }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: "0xfake", network: net } as any) });
      }
      if (fault === "settle_after_verify_fail") {
        try { await facilitator.settle(payload, requirements); } catch { /* ignore */ }
      }
      const pr = requiredFor(ownAmount, base, String(verify?.invalidReason ?? "invalid_payment"));
      return json(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr as any) });
    }
    // A no_record build calls /settle on every identical request; the double answers duplicate after the first.
    let settled: any = null;
    try { settled = await facilitator.settle(payload, requirements); } catch (e) { settled = null; }
    if (!settled?.success) {
      if (fault === "success_on_failed_settle") {
        return json(200, { content: "served despite failed settle" }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: "", network: net } as any) });
      }
      const pr = requiredFor(ownAmount, base, String(settled?.errorReason ?? "settlement failed"));
      return json(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr as any) });
    }
    if (fault === "empty_tx") return json(200, { content: "paid", serial: ++serial },
      { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ ...settled, transaction: "", network: net } as any) });
    if (fault === "wrong_network") return json(200, { content: "paid", serial: ++serial },
      { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ ...settled, network: net === BASE_SEPOLIA ? DEVNET : BASE_SEPOLIA } as any) });
    if (fault === "empty_error_reason") return json(200, { content: "paid", serial: ++serial },
      { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ ...settled, errorReason: "" } as any) });
    if (fault !== "handler_before_paywall" && fault !== "no_record") executions++;
    const bodyOut = { content: "paid", serial: ++serial };
    const headerOut = encodePaymentResponseHeader(settled as any);
    if (fault === "same_atomic") {
      const entry = { body: bodyOut, header: headerOut };
      const slot = sameStore.get(sig); sameStore.set(sig, { entry }); slot?.release?.(entry);
    }
    return json(200, bodyOut, { "PAYMENT-RESPONSE": headerOut });
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/paid`, executed: () => executions,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
