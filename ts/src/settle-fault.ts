// R25: a server that fails after the facilitator settled names the payment or serves (XC-148). After the facilitator
// reports a settlement as successful, the server can still fail before it serves: its own record write fails, a
// downstream call fails. If it then answers a generic error with no PAYMENT-RESPONSE and no transaction, the buyer has
// paid, is not served, and holds nothing to claim with.
//
// The probe cannot reach into a real server, so R25 runs only where the operator wires a fault hook: a URL on
// loopback that, when it receives a POST, makes the server's next step after a settlement fail (as R14 runs only with
// the operator's crash control). The facilitator double, in its settle_fault mode, POSTs to that hook before it
// answers /settle with success. R25 passes when the server's answer after the successful settlement is served (a
// 2xx), or names the transaction (in PAYMENT-RESPONSE or the body), and fails when it does neither. Without a hook,
// R25 is unsupported. It sends nothing beyond loopback and the URL it is given.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET, NETWORKS, type Double, type Network } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { answered, noWord } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { isLoopback } from "./pace.js";
import { userAgent, type Via } from "./report.js";
import { encodePaymentSignatureHeader, type OperatorPermission, signedExactPayload, whyNotPaid } from "./signer.js";

export const R25 = "R25 a server that fails after a successful settlement serves the content or names the transaction";

export interface SettleFaultOptions extends OperatorPermission, RouteRequest {
  /** The server's fault hook: a loopback URL that, on a POST, makes its next step after a settlement fail. */
  hook?: string;
  /** Which entry point runs the probe; it goes into the User-Agent only. */
  via?: Via;
  network?: Network | "auto";
  /** How long one request may take (default 30 s). */
  deadlineMs?: number;
}

const unsupported = (detail: Record<string, unknown>): Result[] =>
  [{ check: R25, pass: false, status: "unsupported", detail }];

async function send(url: string, ms: number, init: RequestInit) {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), ms);
  try {
    const r = await fetchNoFollow(url, { ...init, signal: ac.signal });
    const h: Record<string, string> = {};
    r.headers.forEach((v, k) => { h[k] = v; });
    return { status: r.status, headers: h, body: (await r.text()).slice(0, 65536), error: "" };
  } catch (e) {
    return { status: 0, headers: {} as Record<string, string>, body: "", error: String(e instanceof Error ? e.message : e) };
  } finally { clearTimeout(timer); }
}

function payloadFor(network: string, accepted: any): Record<string, unknown> {
  // EIP-3009 TransferWithAuthorization signed by the run's throwaway key (XC-157); on Solana, a wire transaction
  // shaped like one (signature count 1, then random bytes the double never checks), as R14 sends.
  if (network.startsWith("eip155:")) return signedExactPayload(accepted);
  const tx = randomBytes(200);
  tx[0] = 1;
  return { transaction: tx.toString("base64") };
}

/** Runs R25 against url (a paid route pointed at double), arming the server's fault hook through the double. */
export async function probeSettleFault(url: string, double: Double, opts: SettleFaultOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  return tagMethod(await run(url, double, opts), opts);
}

async function run(url: string, double: Double, opts: SettleFaultOptions): Promise<Result[]> {
  const ua = { "user-agent": userAgent(opts.via ?? "library") };
  const ms = opts.deadlineMs ?? 30_000;
  if (!opts.hook) {
    return unsupported({ reason: "R25 needs your server's fault hook (a loopback URL that makes the next step after a "
      + "settlement fail when it receives a POST: --fault-hook URL); none was given, so nothing was tested" });
  }
  if (!isLoopback(opts.hook)) {
    return unsupported({ reason: `the fault hook ${opts.hook} is not on loopback; R25 sends it nothing`, hook: opts.hook });
  }
  double.mode = "reference";
  const unpaid = await send(url, ms, routeInit(opts, ua));
  if (isRedirect(unpaid.status)) return unsupported(redirectDetail(unpaid.status, unpaid.headers.location));
  let required: any = null;
  try { required = unpaid.headers["payment-required"] ? decodePaymentRequiredHeader(unpaid.headers["payment-required"]) : null; }
  catch { required = null; }
  const want: readonly string[] = (opts.network ?? "auto") === "auto" ? NETWORKS : [opts.network as string];
  let accepted: any;
  for (const n of want) {
    accepted = required?.accepts?.find((a: any) => a.network === n && a.scheme === "exact");
    if (accepted) break;
  }
  if (noWord(unpaid.status)) return unsupported({ status: unpaid.status, reason: `the unpaid request got no more than this: ${answered(unpaid.status)}. That is no word on the price, so nothing was paid` });
  if (unpaid.status !== 402 || !required || !accepted) {
    return [{ check: R25, pass: false, status: required && !accepted ? "unsupported" : "fail",
      detail: { status: unpaid.status, note: required && !accepted
        ? `no exact payment on ${DEVNET} or ${BASE_SEPOLIA} is offered; nothing was tested`
        : "the unpaid request did not get a decodable 402; R0 shows why" } }];
  }
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return unsupported({ network: accepted.network, reason: notPaid });

  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: payloadFor(accepted.network, accepted) } as any);
  let armed: { status: number; error: string } | null = null;
  const before = double.successes.length;
  double.mode = "settle_fault";
  double.faultHook = async () => {
    const a = await send(opts.hook!, ms, { method: "POST", headers: ua });
    armed = { status: a.status, error: a.error };
  };
  let paid;
  try { paid = await send(url, ms, routeInit(opts, { ...ua, "PAYMENT-SIGNATURE": header })); }
  finally { double.faultHook = undefined; double.mode = "reference"; }
  const settled = double.successes.slice(before);
  const hookAnswer = armed as { status: number; error: string } | null;
  const detail: Record<string, unknown> = { graded_on: accepted.network, settlements: settled.length,
    hook: hookAnswer ? { status: hookAnswer.status, ...(hookAnswer.error ? { error: hookAnswer.error } : {}) } : "not called" };
  if (settled.length === 0) {
    return unsupported({ ...detail, status: paid.status,
      reason: "the server answered without a successful settlement, so there was no settled payment to fail after" });
  }
  if (!hookAnswer || hookAnswer.status < 200 || hookAnswer.status >= 300) {
    return unsupported({ ...detail, reason: "the fault hook did not answer a POST with 2xx, so no fault was armed" });
  }
  if (isRedirect(paid.status)) return unsupported({ ...detail, ...redirectDetail(paid.status, paid.headers.location) });
  const tx = settled[0];
  let decoded = "";
  const pr = paid.headers["payment-response"];
  if (pr) { try { decoded = JSON.stringify(decodePaymentResponseHeader(pr)); } catch { decoded = ""; } }
  const served = paid.status >= 200 && paid.status < 300;
  const named = { payment_response: decoded.includes(tx), body: paid.body.includes(tx) };
  Object.assign(detail, { status: paid.status, outcome: served ? "served" : named.payment_response || named.body
    ? "failed, transaction named" : "failed, nothing named", transaction_named_in: named,
    ...(served ? {} : { body: paid.body.slice(0, 300) }), ...(paid.error ? { error: paid.error } : {}) });
  const pass = served || named.payment_response || named.body;
  if (!pass) {
    detail.error = `after a successful settlement the server answered ${paid.status || "nothing"} with no `
      + "PAYMENT-RESPONSE and no transaction: the buyer paid, is not served, and holds nothing to claim with";
  }
  return [{ check: R25, pass, status: pass ? "pass" : "fail", detail }];
}
