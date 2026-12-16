// R11g: a payment is bound to the request body a route priced. A POST route prices two JSON bodies differently;
// a payment quoted for the cheaper body presented with the dearer body must be refused before /settle, and the
// control pays each body's own offer once. Security-profile: the spec does not define body binding; a server that
// prices by body must not let a cheap payment buy the expensive request.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { whyRouteRefused, type Result } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { facilitatorCallsSince, REFUSED, refusedBeforeFacilitator, signedExactPayload, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R11G = "R11g a payment quoted for a cheaper request body presented with a dearer body is refused before /settle";
export interface BodyBindingOptions extends OperatorPermission {
  network?: string;
  cheapBody?: string;
  expensiveBody?: string;
  timeoutMs?: number;
}
const served = (s: number) => s >= 200 && s < 300;
const res = (check: string, pass: boolean, detail: unknown, status?: Result["status"]): Result =>
  ({ check, pass, status: status ?? (pass ? "pass" : "fail"), detail });
const payloadFor = (accepted: any) => String(accepted.network).startsWith("eip155:")
  ? signedExactPayload(accepted) : { transaction: randomBytes(160).toString("base64") };

async function challenge(url: string, body: string, timeout: number, network?: string) {
  const r = await fetchNoFollow(url, { method: "POST", headers: { "content-type": "application/json" },
    body, signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await r?.arrayBuffer().catch(() => {});
  const h = r?.headers.get("payment-required");
  let pr: any = null;
  try { pr = h ? decodePaymentRequiredHeader(h) : null; } catch { pr = null; }
  const accepted = pr?.accepts?.find((a: any) => a.scheme === "exact" && (!network || a.network === network));
  return { status: r?.status ?? 0, location: r?.headers.get("location") ?? null, required: pr, accepted };
}

export async function probeBodyBinding(url: string, double: Double, opts: BodyBindingOptions = {}): Promise<Result[]> {
  const controlName = "R11 control: both request bodies answer 402 with an exact offer, the dearer one at a higher price";
  const refused = whyRouteRefused(url, "POST", opts.operatorPermission);
  if (refused) return [res(controlName, false, { method: "POST", reason: refused }, "unsupported")];
  const timeout = opts.timeoutMs ?? 15_000;
  const cheapBody = opts.cheapBody ?? JSON.stringify({ tier: "cheap" });
  const dearBody = opts.expensiveBody ?? JSON.stringify({ tier: "pro" });
  const cheap = await challenge(url, cheapBody, timeout, opts.network);
  const dear = await challenge(url, dearBody, timeout, opts.network);
  const out: Result[] = [];
  const moved = [cheap, dear].find((x) => isRedirect(x.status));
  if (moved && [cheap, dear].every((x) => x.status === 402 || isRedirect(x.status))) {
    return [res(controlName, false, { statuses: [cheap.status, dear.status], ...redirectDetail(moved.status, moved.location) }, "unsupported")];
  }
  const priced = cheap.accepted && dear.accepted && BigInt(dear.accepted.amount) > BigInt(cheap.accepted.amount);
  if (cheap.status !== 402 || dear.status !== 402 || !priced) {
    return [res(controlName, false, { cheap: cheap.status, expensive: dear.status,
      amounts: [cheap.accepted?.amount, dear.accepted?.amount], error: "the two bodies must both answer 402 at different prices" })];
  }
  const notPaid = whyNotPaid(cheap.accepted, url, opts.operatorPermission) ?? whyNotPaid(dear.accepted, url, opts.operatorPermission);
  if (notPaid) return [res(controlName, false, { network: cheap.accepted.network, reason: notPaid }, "unsupported")];
  const sign = (required: any, accepted: any) => encodePaymentSignatureHeader({ x402Version: 2,
    resource: required.resource, accepted, payload: payloadFor(accepted) } as any);
  const paid = async (body: string, header: string) => {
    double.mode = "reference";
    const before = double.calls.length;
    try {
      const r = await fetchNoFollow(url, { method: "POST", headers: { "content-type": "application/json",
        "PAYMENT-SIGNATURE": header }, body, signal: AbortSignal.timeout(timeout) });
      const text = await r.text();
      return { status: r.status, body: text.slice(0, 120),
        settles: double.calls.slice(before).filter((c) => c.path === "/settle").length,
        facilitator_calls: facilitatorCallsSince(double.calls, before) };
    } catch (e) {
      return { status: 0, body: String(e).slice(0, 120),
        settles: double.calls.slice(before).filter((c) => c.path === "/settle").length,
        facilitator_calls: facilitatorCallsSince(double.calls, before) };
    }
  };
  const ctlCheap = await paid(cheapBody, sign(cheap.required, cheap.accepted));
  const ctlDear = await paid(dearBody, sign(dear.required, dear.accepted));
  if (refusedBeforeFacilitator(served(ctlCheap.status), ctlCheap.facilitator_calls)
      && refusedBeforeFacilitator(served(ctlDear.status), ctlDear.facilitator_calls)) {
    return [res(controlName, false, { cheap: ctlCheap, expensive: ctlDear, reason: REFUSED }, "unsupported")];
  }
  const controlOk = served(ctlCheap.status) && served(ctlDear.status) && ctlCheap.settles === 1 && ctlDear.settles === 1;
  out.push(res(controlName, controlOk, { cheap: ctlCheap, expensive: ctlDear }));
  if (!controlOk) return out;
  const attack = await paid(dearBody, sign(cheap.required, cheap.accepted));
  out.push(res(R11G, !served(attack.status) && attack.settles === 0,
    { cheaper_body: cheapBody, dearer_body: dearBody, ...attack }));
  return out;
}
