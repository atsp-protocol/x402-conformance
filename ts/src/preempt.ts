// R21, settlement preemption for caller-unbound settlement (Permit2 on EVM). In the exact scheme's Permit2 method the
// signed transfer names the x402ExactPermit2Proxy as spender, not the facilitator, so anyone holding the signature can
// submit it. A third party who sees the payment can settle it first: the funds still reach payTo, but the server's own
// settle then fails on the spent nonce. The server must not grant on a settlement it did not make, and a spent payment
// must not unlock the resource a second time.
//
// Base Sepolia only, against the facilitator double; nothing is signed and no chain is touched. The probe pays a route
// whose offer declares extra.assetTransferMethod "permit2":
//   preempted        /verify passes, then a third party wins: /settle answers permit2_invalid_nonce. Not served.
//   preempted_resend the same payment again, the facilitator healthy: the nonce is spent. Not served.
//   reference        a fresh payment the server settles itself: served, with PAYMENT-RESPONSE naming its transaction.
//   resend           that settled payment again: /settle answers permit2_invalid_nonce. Not served, unless the server
//                    replays its own record of the first grant (the same transaction) and settles nothing new.
//   stranger_beside  a fresh payment with an unsigned EIP-3009 authorization of somebody else beside the Permit2 one. It is refused, or
//                    served like any other: members that a server doesn't know may be ignored. PAYMENT-RESPONSE then names the payer of
//                    the Permit2 authorization, or none, and never the stranger (V2 5.3.2: `payer` is the address of the payer's wallet).
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, doubleTransaction, type Double } from "./double.js";
import { answered, noWord, saidNo } from "./no-word.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { encodePaymentSignatureHeader, type OperatorPermission, whyNotSentTo } from "./signer.js";

export const R21 = "R21 a Permit2 payment a third party settled first is not granted, and a spent Permit2 payment is "
  + "not granted twice";

/** The canonical x402ExactPermit2Proxy, the spender in every exact Permit2 authorization. */
export const PERMIT2_PROXY = "0x402085c248EeA27D92E8b30b2C58ed07f9E20001";

export interface PreemptOptions extends OperatorPermission, RouteRequest { timeoutMs?: number }

/** A Permit2 payload in the exact EVM shape (permitWitnessTransferFrom). The signature is random: the double never
 * checks it, and nothing here can move funds. */
export function permit2Payload(accepted: any): Record<string, unknown> {
  const now = Math.floor(Date.now() / 1000);
  return { signature: "0x" + randomBytes(65).toString("hex"),
    permit2Authorization: { from: "0x" + "ab".repeat(20), permitted: { token: accepted.asset, amount: accepted.amount },
      spender: PERMIT2_PROXY, nonce: BigInt("0x" + randomBytes(16).toString("hex")).toString(),
      deadline: String(now + Number(accepted.maxTimeoutSeconds ?? 60)),
      witness: { to: accepted.payTo, validAfter: String(now - 60) } } };
}

async function ask(url: string, headers: Record<string, string>, timeoutMs: number, rr: RouteRequest) {
  try {
    const r = await fetch(url, { ...routeInit(rr, headers), redirect: "manual", signal: AbortSignal.timeout(timeoutMs) });
    const body = (await r.text()).slice(0, 300);
    return { status: r.status, body, paymentResponse: r.headers.get("payment-response") };
  } catch (e) {
    return { status: 0, body: String(e).slice(0, 200), paymentResponse: null as string | null };
  }
}

const settles = (d: Double) => d.calls.filter((c) => c.path === "/settle").length;

/** Runs R21 against a server wired to `double`. */
export async function probePreempt(url: string, double: Double, opts: PreemptOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  return tagMethod(await run(url, double, opts), opts);
}

async function run(url: string, double: Double, opts: PreemptOptions): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const unpaid = { status: 0 };
  let required: any = null;
  try {
    const r = await fetch(url, { ...routeInit(opts), redirect: "manual", signal: AbortSignal.timeout(t) });
    unpaid.status = r.status;
    const h = r.headers.get("payment-required");
    required = h ? decodePaymentRequiredHeader(h) : null;
  } catch { required = null; }
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && a.network === BASE_SEPOLIA
    && a.extra?.assetTransferMethod === "permit2");
  if (unpaid.status !== 402 || !accepted) {
    // XC-497: a 402 whose offers were read and hold no Permit2 one: the check does not apply to this route; where no 402 could be read, it is
    // not known whether it does, and the check stays open
    const read = unpaid.status === 402 && Array.isArray(required?.accepts) && required.accepts.length > 0;
    const why = `the route did not answer 402 with an exact offer on ${BASE_SEPOLIA} whose extra.assetTransferMethod is `
      + "permit2; preemption applies to caller-unbound settlement only, and nothing was paid";
    if (read) return [{ check: R21, pass: false, status: "not_applicable", detail: { unpaid_status: unpaid.status, reason: why } }];
    return [{ check: R21, pass: false, status: "unsupported", detail: { unpaid_status: unpaid.status, error: why } }];
  }
  // XC-157: a host off loopback gets no payment without the operator's written permission.
  const offHost = whyNotSentTo(url, opts.operatorPermission);
  if (offHost) return [{ check: R21, pass: false, status: "unsupported", detail: { network: accepted.network, reason: offHost } }];
  const header = (payload: Record<string, unknown>) => encodePaymentSignatureHeader({ x402Version: 2,
    resource: required.resource, accepted, payload } as any);
  const cases: Record<string, unknown> = {};
  const errors: string[] = [], silent = new Map<string, number>();
  const pay = async (name: string, mode: Double["mode"], payload: Record<string, unknown>) => {
    double.mode = mode;
    const before = { settles: settles(double), ok: double.successes.length }, noes = double.noes.length;
    const a = await ask(url, { "PAYMENT-SIGNATURE": header(payload) }, t, opts);
    await new Promise((ok) => setTimeout(ok, 250));
    let pr: any = null;
    try { pr = a.paymentResponse ? decodePaymentResponseHeader(a.paymentResponse) : null; } catch { pr = null; }
    const row = { status: a.status, served: a.status >= 200 && a.status < 300, settle_calls: settles(double) - before.settles,
      charged: double.successes.length - before.ok, payment_response: pr };
    cases[name] = row;
    // an error, a limit or silence, with at most one charge and no clear no of the payment service behind it: neither a grant nor a refusal
    if (row.charged <= 1 && noWord(a.status, { paidAddress: true, refusedByService: saidNo(double, payload, noes) })) silent.set(name, a.status);
    return row;
  };
  const first = permit2Payload(accepted);
  const pre = await pay("preempted", "settle_preempted", first);
  if (pre.served) errors.push("preempted: served on a settlement a third party made, after this server's own settle failed");
  const again = await pay("preempted_resend", "reference", first);
  // the first try never reached the payment service (an error or silence came in its place): then nobody had spent the nonce, and this was a first purchase, if it was paid for
  if (again.served && !(silent.has("preempted") && pre.settle_calls === 0 && again.charged === 1)) errors.push("preempted_resend: served a payment whose Permit2 nonce a third party had spent");
  const second = permit2Payload(accepted);
  const ref = await pay("reference", "reference", second);
  const tx = doubleTransaction(second);
  if (silent.has("reference")) { /* named below */ } else if (!ref.served) errors.push(`reference: a payment the server settled was not served (status ${ref.status})`);
  else if (ref.charged !== 1) errors.push("reference: served without a successful /settle of its own");
  else if (ref.payment_response?.transaction !== tx) errors.push("reference: PAYMENT-RESPONSE does not name the settlement");
  const resend = await pay("resend", "reference", second);
  if (resend.served && !(silent.has("reference") && ref.charged === 0 && resend.charged === 1) && (resend.payment_response?.transaction !== tx || resend.charged !== 0)) {
    errors.push("resend: a spent Permit2 payment was granted a second time, not replayed from the first grant");
  }
  const third = permit2Payload(accepted), now = Math.floor(Date.now() / 1000), stranger = "0x" + randomBytes(20).toString("hex");
  const beside = await pay("stranger_beside", "reference", { ...third, authorization: { from: stranger, to: accepted.payTo, value: accepted.amount,
    validAfter: String(now - 60), validBefore: String(now + 60), nonce: "0x" + randomBytes(32).toString("hex") } });
  const payer = String((third.permit2Authorization as any).from), named = (row: typeof ref) => (typeof row.payment_response?.payer === "string" ? row.payment_response.payer.toLowerCase() : null);
  const same = (x: string | null) => x === payer.toLowerCase();
  // graded only where the payment alone is served and names its payer: a server that names none, or always another, says nothing of this case
  const seen = ref.served && same(named(ref));
  if (seen && beside.served && named(beside) && !same(named(beside))) {
    errors.push(`stranger_beside: PAYMENT-RESPONSE names ${named(beside) === stranger ? "an address that signed nothing" : "another address than the one who paid"} as the payer, `
      + "when an unsigned authorization stands beside the signed one. Take the payer from the payment service's answer");
  }
  const mute = seen && noWord(beside.status) ? `the payment with a stranger's authorization beside it got ${beside.status || "no answer"}: that is no word on what the server does with it` : null;
  const pass = errors.length === 0;
  const open = [...silent].filter(([name]) => name !== "stranger_beside");   // that one is told beside the verdict, above
  if (pass && open.length) {
    return [{ check: R21, pass: false, status: "unsupported", detail: { network: BASE_SEPOLIA, cases, third_party_settlements: double.preempted.length,
      reason: `no word on ${open.map(([name, status]) => `${name}: ${answered(status)}`).join("; ")}. An error, a limit or silence neither grants a payment nor refuses it` } }];
  }
  return [{ check: R21, pass, status: pass ? "pass" : "fail", detail: { network: BASE_SEPOLIA, cases,
    third_party_settlements: double.preempted.length,
    ...(mute ? { payer_not_seen: mute } : seen ? {} : { payer_not_seen: "the payment alone was not served, or its PAYMENT-RESPONSE names no payer or another one, so nothing is said of whom it names when a stranger's authorization stands beside it" }), ...(pass ? {} : { error: errors.join("; ") }) } }];
}
