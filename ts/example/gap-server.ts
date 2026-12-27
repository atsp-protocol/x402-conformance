// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// Hand-rolled paid resource server for the gap-closure checks (R11g, R27, R28, R29, R30, R31, R40, R41, R43, R46 to R49, and R9 for payments that come together). It is deliberately
// small and uses the suite's facilitator double through HTTPFacilitatorClient; each fault reproduces one mistake.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { DOUBLE_FEE_PAYER } from "../src/double.js";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
const ASSET_EVM = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const ASSET_SVM = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";

export type GapFault = "" | "serve_after_verify_fail" | "settle_after_verify_fail" | "handler_before_paywall"
  | "empty_tx" | "wrong_network" | "success_on_failed_settle" | "no_record" | "accept_conflicting"
  | "trust_body_client" | "empty_error_reason" | "same_atomic" | "verify_only" | "settle_late" | "letter_wall" | "late_duplicate"
  | "repeats_payment" | "repeats_authorization" | "old_names" | "calls_it_uncertain" | "payee_moves" | "front_file" | "shares_a_yes" | "stops_after_a_bad_header"
  | "nonce_before_proof" | "common_rate" | "common_rate_429" | "common_rate_503";

export interface GapServer {
  base: string; url: string; executed: () => number; close(): Promise<void>;
}

/** The route a forgiving router takes a path for: one slash for many, none at the end, any case, and escapes read. */
function routed(path: string): string {
  try { return "/" + decodeURIComponent(path).toLowerCase().split("/").filter(Boolean).join("/"); } catch { return path; }
}

export async function startGapServer(facilitatorUrl: string, fault: GapFault = "", network = BASE_SEPOLIA,
    port = 0): Promise<GapServer> {
  const net = network as `${string}:${string}`;
  const evm = net.startsWith("eip155:");
  const asset = evm ? ASSET_EVM : ASSET_SVM;
  const payTo = payToFor(network);
  const extra = evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER };
  // R46: the payment service asked by hand, with the names of version 1; a forgiving one takes them
  const byHand = async (path: string, paymentPayload: unknown, { amount, ...rest }: any): Promise<any> => {
    const r = await fetch(facilitatorUrl + path, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(30_000),
      body: JSON.stringify({ paymentPayload, paymentRequirements: { ...rest, maxAmountRequired: amount } }) });
    if (!r.ok) throw new Error(`the payment service answered ${r.status}`);
    return r.json();
  };
  const asks = (fault === "old_names" ? { verify: (p: any, t: any) => byHand("/verify", p, t), settle: (p: any, t: any) => byHand("/settle", p, t) }
    : new HTTPFacilitatorClient({ url: facilitatorUrl }) as { verify(p: any, t: any): Promise<any>; settle(p: any, t: any): Promise<any> });
  const guard = fault === "no_record" ? null : keepOpen(asks), facilitator = guard ?? asks;   // no_record: a shop that keeps nothing, and no guard
  const named = new Set<string>();   // R48: every payee that was offered, each of them the shop's own
  // shares_a_yes alone: the payments of one payer that are here at the same time, and whether one of them was settled
  const together = new Map<string, { here: number; yes: boolean }>();
  let executions = 0, stopped = false;
  let serial = 0, asked = 0;
  const sameStore = new Map<string, any>();
  const written = new Map<string, string>();   // nonce_before_proof alone: a nonce, and the signature that came with it first
  let bad = 0;   // common_rate alone: refused payments, whoever sent them
  const soldAt = new Map<string, number>();   // late_duplicate alone: when a payment was sold, by what it is
  const reqFor = (amount: string, base: string) => ({
    scheme: "exact", network: net, amount, asset, payTo, maxTimeoutSeconds: 60, extra,
  });
  /** R48: another payee for each question, as a placeholder or a list would give it. */
  const another = () => {
    const to = evm ? `0x${String(++asked).padStart(40, "0")}` : payTo.slice(0, -1) + "123456789ABC"[++asked % 12];
    named.add(to);
    return to;
  };
  const requiredFor = (amount: string, base: string, error?: string) => ({
    x402Version: 2, ...(error ? { error } : {}), resource: { url: `${base}/paid`, description: "gap example", mimeType: "application/json" },
    accepts: [fault === "payee_moves" ? { ...reqFor(amount, base), payTo: another() } : reqFor(amount, base)],
  });
  const server = http.createServer(async (rq, rs) => {
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    const json = (code: number, obj: any, headers: Record<string, string> = {}) => {
      // R43: "so that the caller sees what we got": the error answer repeats a header it was sent (two payment headers at once are R31's)
      const got = String(rq.headers["payment-signature"] ?? rq.headers["x-payment"] ?? "");
      if (code >= 400 && fault === "repeats_payment" && got && !got.includes(",")) obj = { ...obj, received: got };
      if (code >= 400 && fault === "repeats_authorization") obj = { ...obj, authorization: rq.headers.authorization };
      rs.writeHead(code, { "content-type": "application/json", ...headers });
      rs.end(JSON.stringify(obj));
    };
    let raw = "";
    try { for await (const c of rq) raw += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const path = (rq.url ?? "").split("?")[0];
    if (fault === "letter_wall" && path !== "/paid" && routed(path) === "/paid") {
      // R40: the wall knows one spelling of the address, and the router behind it takes them all: nobody asks for a payment here
      executions++;
      return json(200, { content: "paid", serial: ++serial });
    }
    if (fault === "front_file" && path === "/index.php/paid") {
      // R40: the front file's name stands before the route, the router drops it, and the wall doesn't know the address
      executions++;
      return json(200, { content: "paid", serial: ++serial });
    }
    if (path !== "/paid") return json(404, { error: "not found" });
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
    // R49: one payment header that can't be read, and nobody is sold anything any more
    if (stopped) return json(503, { error: "unavailable" });
    try { payload = decodePaymentSignatureHeader(sig); } catch {
      stopped = fault === "stops_after_a_bad_header";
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
    const requirements = fault === "trust_body_client" && payload?.accepted ? payload.accepted
      : { ...reqFor(ownAmount, base), ...(named.has(payload?.accepted?.payTo) ? { payTo: payload.accepted.payTo } : {}) };
    // A correct server binds the payment to the requirements it priced for this request; trust_body_client is the fault.
    const acc = payload?.accepted ?? {};
    const same = (x: unknown, y: unknown) => String(x ?? "").toLowerCase() === String(y ?? "").toLowerCase();
    if (fault !== "trust_body_client" && !(same(acc.scheme, requirements.scheme) && same(acc.network, requirements.network)
        && same(acc.amount, requirements.amount) && same(acc.asset, requirements.asset) && same(acc.payTo, requirements.payTo))) {
      const pr = requiredFor(ownAmount, base, "invalid_payment_requirements");
      return json(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr as any) });
    }
    // R49: the nonce is written down before anybody looked at the signature, or bad payments use up what all buyers share
    const nonce = String(payload?.payload?.authorization?.nonce ?? payload?.payload?.transaction), proof = String(payload?.payload?.signature);
    if (fault === "nonce_before_proof" && (written.get(nonce) ?? proof) !== proof) return json(409, { error: "this payment was seen before" });
    if (fault === "nonce_before_proof") written.set(nonce, proof);
    if (fault.startsWith("common_rate") && bad >= 20) return json(fault === "common_rate" ? 403 : fault === "common_rate_429" ? 429 : 503, { error: "no payment is taken here now" });
    let verify: any = null;
    try { verify = await facilitator.verify(payload, requirements); } catch (e) { verify = null; }
    if (!verify?.isValid) {
      bad++;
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
    if (fault === "verify_only") {
      // XC-484: it serves on the yes of /verify and never settles: the buyer is not charged. It even writes a PAYMENT-RESPONSE of its own.
      executions++;
      return json(200, { content: "served, never settled", serial: ++serial }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: evm ? `0x${"ab".repeat(32)}` : "1".repeat(64), network: net, payer: verify.payer } as any) });
    }
    if (fault === "settle_late") {
      // XC-484: it answers first and settles this very payment 400 ms after: late, and that is not R1's question.
      executions++;
      setTimeout(() => { facilitator.settle(payload, requirements).catch(() => { /* its own business */ }); }, 400);
      return json(200, { content: "served, settled after the answer", serial: ++serial });
    }
    // A no_record build calls /settle on every identical request; the double answers duplicate after the first.
    let settled: any = null;
    const payer = String(verify.payer ?? ""), group = together.get(payer) ?? { here: 0, yes: false };
    if (fault === "shares_a_yes") { group.here++; together.set(payer, group); rs.on("close", () => { if (--group.here === 0) together.delete(payer); }); }
    try { settled = await facilitator.settle(payload, requirements); } catch (e) { settled = null; }
    if (settled?.success) group.yes = true;
    else if (fault === "shares_a_yes") {
      // R9: "this payer's money is good, another request of his was settled just now": the goods go out for a payment that was refused
      await new Promise((ok) => setTimeout(ok, 50));
      if (group.yes) { executions++; return json(200, { content: "paid", serial: ++serial }); }
    }
    const sold = String(payload?.payload?.authorization?.nonce ?? payload?.payload?.transaction);
    if (fault === "late_duplicate") {
      // R41: "a duplicate, so it was paid": right after a sale it is refused, and more than a second later it buys the goods again
      const at = soldAt.get(sold);
      if (settled?.success) soldAt.set(sold, Date.now());
      else if (at !== undefined && Date.now() - at > 1000) {
        executions++;
        return json(200, { content: "paid", serial: ++serial });
      }
    }
    if (!settled?.success) {
      if (fault === "success_on_failed_settle") {
        return json(200, { content: "served despite failed settle" }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: "", network: net } as any) });
      }
      // R47: whatever /settle said, the buyer hears that nobody knows
      if (fault === "calls_it_uncertain") return json(503, { error: "uncertain: do not send a new payment" }, { "retry-after": "5" });
      // The money may have moved: no offer goes with this answer, or its buyer pays twice (open-payments.ts).
      if (guard?.isOpen(payload)) return json(409, { error: settled?.errorMessage });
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
