// R33: an order that the seller's own handler refuses is not charged, or the answer names the transaction (XC-403).
// The probe pays one route, on the seller's own server behind the facilitator double, whose handler refuses the request
// with a 4xx other than 402 after the payment was verified. It passes when nothing was settled, and when something was
// settled and the answer names the transaction, in PAYMENT-RESPONSE or its body: a scheme may settle before the handler
// runs (V2 6.1, upfront and escrow), and a buyer who was charged must be able to see it.
//
// A warning: V2 6.1 lets funds move only after the resource completes successfully, and does not say whether a refusal
// with a 4xx is a completion. A 402 after a payment is the protocol's own answer and is not graded; a refusal before the
// payment was verified is P14's; a handler that fails, redirects or throws is R15's.
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { refuseDelivery, type DeliveryOptions } from "./delivery.js";
import type { Double } from "./double.js";
import { fetchNoFollow } from "./nofollow.js";
import { methodDetail, routeInit, type Result } from "./probe.js";
import { freshPayload } from "./retry.js";
import { whyNotPaid } from "./signer.js";

export const R33 = "R33 a paid request that the seller's handler refuses with a 4xx other than 402 is not charged, or the "
  + "answer names the transaction (warning)";
const NO_RULE = "V2 6.1: funds move only after the resource completes successfully; whether a refusal with a 4xx is a "
  + "completion it does not say, so this is a warning";

export interface RefusedOrder extends Result { severity: "warning" }

/** Runs R33 on `url`: a paid route of a server wired to `double`, whose handler refuses the request with a 4xx. A GET, or the
 * method, body and content type of `opts` (XC-420). */
export async function probeRefusedOrder(url: string, double: Double, opts: DeliveryOptions = {}): Promise<RefusedOrder[]> {
  refuseDelivery([url], opts);
  const answer = (status: Result["status"], detail: Record<string, unknown>): RefusedOrder[] =>
    [{ check: R33, pass: status === "pass", status, severity: "warning", detail: { ...detail, ...methodDetail(opts), basis: NO_RULE } }];
  const ms = opts.timeoutMs ?? 15_000;
  const ask = async (headers: Record<string, string> = {}) => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, headers), signal: AbortSignal.timeout(ms) });
      return { status: r.status, headers: r.headers, body: (await r.text()).slice(0, 65536) };
    } catch { return { status: 0, headers: new Headers(), body: "" }; }
  };
  double.mode = "reference";
  const unpaid = await ask();
  let required: any = null;
  try { required = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? ""); } catch { required = null; }
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && (!opts.network || a.network === opts.network));
  if (unpaid.status !== 402 || !accepted) {
    return answer("unsupported", { unpaid_status: unpaid.status, reason: "the route did not answer 402 with an exact offer the probe can pay" });
  }
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return answer("unsupported", { unpaid_status: 402, reason: notPaid });
  const calls = double.calls.length, successes = double.successes.length;
  const paid = await ask({ "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted) } as any) });
  await new Promise((ok) => setTimeout(ok, 250));   // a server that settles after it answered has done so by now
  const asked = double.calls.slice(calls).map((c) => c.path);
  const settled = double.successes.slice(successes);
  const seen = { network: accepted.network, status: paid.status, settle_calls: asked.filter((p) => p === "/settle").length, settlements: settled.length };
  const no = (reason: string) => answer("unsupported", { ...seen, reason });
  if (paid.status === 0) return no("the paid request had no answer, so the handler's refusal was not seen");
  if (paid.status === 402) return no("the paid request was answered 402, which is the protocol's own answer and no refusal by the handler");
  if (paid.status < 400 || paid.status > 499) {
    return no(`the handler did not refuse the request: it answered ${paid.status}; give a route that answers a paid request with a 4xx other than 402`);
  }
  if (!asked.includes("/verify") && !asked.includes("/settle")) return no("refused before any facilitator call, so no payment was verified (P14 grades that)");
  let response = "";
  try { response = JSON.stringify(decodePaymentResponseHeader(paid.headers.get("payment-response") ?? "")); } catch { response = ""; }
  const missing = settled.filter((tx) => !response.includes(tx) && !paid.body.includes(tx));
  return answer(missing.length ? "fail" : "pass", { ...seen, transactions: settled, ...(missing.length ? { error: "the order was refused "
    + `with ${paid.status}, the payment was settled, and the answer does not name the transaction` } : {}) });
}
