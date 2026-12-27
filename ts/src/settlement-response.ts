// R30: the PAYMENT-RESPONSE a paid response carries is a well-formed SettlementResponse, not merely a header that
// decodes. A success needs a non-empty transaction and the network the offer named; a refused paid request must not
// carry a success response; a failed settlement that is reported needs a non-empty errorReason.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { NETWORKS, type Double } from "./double.js";
import { refuseRoute, routeInit, type Result, type RouteRequest } from "./probe.js";
import { answered, noWord, saidNo } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, signedExactPayload, whyNotPaid, type OperatorPermission } from "./signer.js";

export const R30 = "R30 the PAYMENT-RESPONSE is a well-formed SettlementResponse: success names a non-empty transaction and the offer's network, and a failed request reports no success";
export interface SettlementResponseOptions extends OperatorPermission, RouteRequest {
  network?: string;
  timeoutMs?: number;
}
const served = (s: number) => s >= 200 && s < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R30, pass, status, detail });
const payloadFor = (accepted: any) => String(accepted.network).startsWith("eip155:")
  ? signedExactPayload(accepted) : { transaction: randomBytes(160).toString("base64") };

function problemsOf(pr: any, network: string): string[] {
  const out: string[] = [];
  if (!pr || typeof pr !== "object" || Array.isArray(pr)) return ["PAYMENT-RESPONSE does not decode to an object"];
  if (pr.success !== true) out.push("success is not true");
  if (typeof pr.transaction !== "string" || pr.transaction.length === 0) out.push("transaction is missing or empty");
  if (typeof pr.network !== "string" || pr.network !== network) out.push(`network is ${JSON.stringify(pr.network)}, not the offer's ${network}`);
  if (pr.errorReason !== undefined && pr.errorReason !== null && pr.errorReason !== "") out.push("a successful settlement carries an errorReason");
  return out;
}

export async function probeSettlementResponse(url: string, double: Double, opts: SettlementResponseOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const rr: RouteRequest = { method: opts.method, body: opts.body };
  const init = (headers: Record<string, string> = {}) => routeInit(rr, headers);
  const first = await fetchNoFollow(url, { ...init(), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await first?.arrayBuffer().catch(() => {});
  if (first && isRedirect(first.status)) return [res(false, "unsupported", { status: first.status, ...redirectDetail(first.status, first.headers.get("location")) })];
  const ph = first?.headers.get("payment-required");
  let required: any = null;
  try { required = ph ? decodePaymentRequiredHeader(ph) : null; } catch { required = null; }
  const want = opts.network ? [opts.network] : [...NETWORKS];
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && want.includes(a.network));
  if (first?.status !== 402 || !accepted) return [res(false, "unsupported", { status: first?.status ?? null,
    error: "the route did not answer 402 with an exact offer on a gradable network" })];
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  // Each request carries a payment of its own: a server that keeps a payment's answer may give the settled one again (R2).
  let refused = false;   // whether the double said no to the payment sent last
  const paid = async (mode: "reference" | "settle_failed") => {
    const payload = payloadFor(accepted), noes = double.noes.length;
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
    double.mode = mode;
    try {
      const r = await fetchNoFollow(url, { ...init({ "PAYMENT-SIGNATURE": header }), signal: AbortSignal.timeout(timeout) });
      const hv = r.headers.get("payment-response");
      let decoded: any = null;
      try { decoded = hv ? decodePaymentResponseHeader(hv) : null; } catch { decoded = null; }
      return { status: r.status, payment_response: hv, decoded };
    } catch (e) { return { status: 0, payment_response: null, decoded: null, error: String(e).slice(0, 160) }; }
    finally { double.mode = "reference"; refused = saidNo(double, payload, noes); }
  };
  const ok = await paid("reference");
  // The purchase itself got an error, a limit or silence, and the payment service had said no to nothing: there is no receipt to look at.
  if (noWord(ok.status, { paidAddress: true, refusedByService: refused })) {
    return [res(false, "unsupported", { network: accepted.network, settled: ok, reason: `a sound payment got no more than this: ${answered(ok.status)}. So there is no receipt to look at (R1 asks whether a paid request is served)` })];
  }
  const problems: string[] = [];
  if (!served(ok.status)) problems.push(`the settled paid request was not served (HTTP ${ok.status})`);
  else problems.push(...problemsOf(ok.decoded, accepted.network));
  const failed = await paid("settle_failed");
  if (served(failed.status)) {
    if (failed.decoded?.success !== true) problems.push("a failed settlement served content without reporting success");
    else problems.push("a failed settlement served content with a success PAYMENT-RESPONSE");
  }
  if (failed.decoded && typeof failed.decoded === "object" && failed.decoded.success === false
      && (typeof failed.decoded.errorReason !== "string" || failed.decoded.errorReason.length === 0)) {
    problems.push("a failed settlement reported success=false with no errorReason");
  }
  const unseen = noWord(failed.status, { paidAddress: served(ok.status), refusedByService: refused });
  return [res(problems.length === 0, problems.length ? "fail" : "pass", { network: accepted.network,
    settled: ok, failed_settlement: failed, ...(problems.length ? { problems } : {}),
    ...(unseen && !problems.length ? { not_seen: `the failed settlement got no more than this: ${answered(failed.status)}. That is no word on it, so the pass is for the receipt of the settled one alone` } : {}) })];
}
