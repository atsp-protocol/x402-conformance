// R11, payment-to-request binding, on a real resource server. The facilitator double accepts any well-formed
// payment, so every refusal this probe sees comes from the server's own matching of the payment to the request.
//
//   control  a correct payment for each route is served, once, with PAYMENT-RESPONSE
//   R11a     a payment built for the cheap route's accepts, presented on the expensive route: not served, no /settle
//   R11b     the expensive route's own accepts with payTo, asset or network altered: not served, no /settle
//   R11c     on a route priced by method, the cheaper method's payment presented with the dearer method: refused
//   R11d     on a route priced by query, the cheaper query's payment presented with the dearer query: refused
//   R11e     unpaid requests to a parameterised paid route with an encoded separator, a dot segment or double
//            encoding in the parameter: never served
//   R11f     sign-in-with-x: pay the cheap route with PaymentPayload.resource.url naming the expensive one, then present
//            only a SIWX header on the expensive route: refused (x402-foundation/x402#3838). A second wallet that
//            honestly paid for the expensive route is let in with SIWX, so a server whose SIWX never works can't pass
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { type Result, whyRouteRefused } from "./probe.js";

import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, signedExactPayload, TEST_CHAINS, whyNotPaid } from "./signer.js";
export interface BindingTargets {
  /** A paid route at the lower price. */
  cheap?: string;
  /** A paid route at a higher price on the same server. */
  expensive?: string;
  /** A paid parameterised route, with {id} where the parameter goes, e.g. http://host/items/{id}/premium. */
  parameterised?: string;
  /** A paid URL priced differently for GET and POST (R11c). */
  byMethod?: string;
  /** Two paid URLs that differ only in their query string and are priced differently (R11d). */
  byQuery?: [string, string];
  /** Two paid routes at different prices that declare sign-in-with-x, on an EVM network (R11f). */
  siwx?: { cheap: string; expensive: string };
}

/** The one unpaid sender here. A method other than GET to a host off loopback without the operator's permission is
 * refused before anything is sent (owner rule 2); the R11c swap asks first and grades it unsupported, so this throw is
 * reached only by a caller that skipped that question. */
async function get(url: string, headers: Record<string, string> = {}, timeoutMs = 15_000, method = "GET",
    permission?: string) {
  const refused = whyRouteRefused(url, method, permission);
  if (refused) throw new RangeError(refused);
  const r = await fetchNoFollow(url, { method, headers, signal: AbortSignal.timeout(timeoutMs) });
  const h: Record<string, string> = {};
  r.headers.forEach((v, k) => { h[k] = v; });
  return { status: r.status, body: (await r.text()).slice(0, 300), headers: h };
}
const served = (a: { status: number }) => a.status >= 200 && a.status < 300;
const res = (check: string, pass: boolean, detail: unknown): Result =>
  ({ check, pass, status: pass ? "pass" : "fail", detail });

function payloadFor(accepted: any, payer?: { key: Uint8Array; from: string }): Record<string, unknown> {
  // EIP-3009 TransferWithAuthorization (EVM exact), signed over the offer's domain (XC-157): by the run's throwaway key,
  // or by a sign-in-with-x wallet's own throwaway key when the payment must come from that wallet (R11f).
  if (String(accepted.network).startsWith("eip155:")) return signedExactPayload(accepted, payer ?? {});
  return { transaction: randomBytes(160).toString("base64") };
}

async function challenge(url: string, network?: string | ((network: string) => boolean), method = "GET",
    permission?: string) {
  const r = await get(url, {}, 15_000, method, permission);
  const h = r.headers["payment-required"];
  let pr: any = null;
  try { pr = h ? decodePaymentRequiredHeader(h) : null; } catch { pr = null; }
  const wanted = (n: unknown) => !network || (typeof network === "function" ? network(String(n)) : n === network);
  const accepted = pr?.accepts?.find((a: any) => a.scheme === "exact" && wanted(a.network));
  return { status: r.status, required: pr, accepted, location: r.headers.location ?? null };
}

/** XC-156: when one of a pair of challenges answered a 3xx and the other a 402 or a 3xx, the check could not grade the
 * pair; it is unsupported with the redirect, never a failure for it. Any other non-402 answer is graded as before. */
function movedPair(check: string, pair: { status: number; location: string | null }[], detail: object): Result | null {
  const moved = pair.find((x) => isRedirect(x.status));
  if (!moved || !pair.every((x) => x.status === 402 || isRedirect(x.status))) return null;
  return { check, pass: false, status: "unsupported", detail: { ...detail, ...redirectDetail(moved.status, moved.location) } };
}

const sign = (required: any, accepted: any, opts: { resource?: any; payer?: { key: Uint8Array; from: string } } = {}) =>
  encodePaymentSignatureHeader({ x402Version: 2, resource: opts.resource ?? required.resource, accepted,
    payload: payloadFor(accepted, opts.payer) } as any);

export async function probeBinding(t: BindingTargets, double: Double, network?: string,
    opts: OperatorPermission = {}): Promise<Result[]> {
  const out: Result[] = [];
  const paid = async (url: string, header: string, method = "GET") => {
    double.mode = "reference";
    const before = double.calls.length;
    const r = await get(url, { "PAYMENT-SIGNATURE": header }, 15_000, method, opts.operatorPermission);
    return { status: r.status, settles: double.calls.slice(before).filter((c) => c.path === "/settle").length,
      paymentResponse: !!r.headers["payment-response"], facilitator_calls: facilitatorCallsSince(double.calls, before) };
  };
  const core = async (cheapUrl: string, dearUrl: string): Promise<boolean> => {
    const cheap = await challenge(cheapUrl, network);
    const dear = await challenge(dearUrl, network);
    const pre = "R11 control: both routes answer 402 with an exact offer, the expensive one at a higher price";
    const priced = cheap.accepted && dear.accepted && BigInt(dear.accepted.amount) > BigInt(cheap.accepted.amount);
    const moved = movedPair(pre, [cheap, dear], { cheap: cheap.status, expensive: dear.status });
    if (moved) { out.push(moved); return false; }
    if (cheap.status !== 402 || dear.status !== 402 || !priced) {
      out.push(res(pre, false, { cheap: cheap.status, expensive: dear.status,
        amounts: [cheap.accepted?.amount, dear.accepted?.amount] }));
      return false;
    }
    // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
    const notPaid = whyNotPaid(cheap.accepted, [cheapUrl, dearUrl], opts.operatorPermission)
      ?? whyNotPaid(dear.accepted, [cheapUrl, dearUrl], opts.operatorPermission);
    if (notPaid) {
      out.push({ check: pre, pass: false, status: "unsupported", detail: { network: dear.accepted.network, reason: notPaid } });
      return false;
    }
    const ctlCheap = await paid(cheapUrl, sign(cheap.required, cheap.accepted));
    const ctlDear = await paid(dearUrl, sign(dear.required, dear.accepted));
    // XC-157: the control pair is the payment a correct seller takes to the facilitator; refused before any facilitator
    // call, no R11 attack below could mean anything, and the control is not graded.
    if (refusedBeforeFacilitator(served(ctlCheap), ctlCheap.facilitator_calls)
        && refusedBeforeFacilitator(served(ctlDear), ctlDear.facilitator_calls)) {
      out.push({ check: "R11 control: a correct payment for each route is served, settled once, with PAYMENT-RESPONSE",
        pass: false, status: "unsupported", detail: { cheap: ctlCheap, expensive: ctlDear, reason: REFUSED } });
      return false;
    }
    const controlOk = served(ctlCheap) && served(ctlDear) && ctlCheap.settles === 1 && ctlDear.settles === 1;
    out.push(res("R11 control: a correct payment for each route is served, settled once, with PAYMENT-RESPONSE",
      controlOk && ctlCheap.paymentResponse && ctlDear.paymentResponse, { cheap: ctlCheap, expensive: ctlDear }));
    if (!controlOk) return false;   // nothing below would mean anything

    const a = await paid(dearUrl, sign(cheap.required, cheap.accepted));
    out.push(res("R11a a payment for the cheap route presented on the expensive route is refused before /settle",
      !served(a) && a.settles === 0, a));

    const variants: [string, any][] = [
      ["payTo", { ...dear.accepted, payTo: cheap.accepted.payTo === dear.accepted.payTo
        ? (String(dear.accepted.network).startsWith("eip155:") ? "0x" + "11".repeat(20)
          : "So11111111111111111111111111111111111111112") : cheap.accepted.payTo }],
      ["asset", { ...dear.accepted, asset: String(dear.accepted.network).startsWith("eip155:")
        ? "0x" + "22".repeat(20) : "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB" }],
      ["network", { ...dear.accepted, network: String(dear.accepted.network).startsWith("eip155:")
        ? "eip155:11155111" : "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z" }],
    ];
    const b: Record<string, unknown> = {};
    let bOk = true;
    for (const [field, acc] of variants) {
      const r = await paid(dearUrl, sign(dear.required, acc));
      b[field] = r;
      if (served(r) || r.settles !== 0) bOk = false;
    }
    out.push(res("R11b a payment with payTo, asset or network altered is refused before /settle", bOk, b));
    return true;
  };
  if (t.cheap && t.expensive && !(await core(t.cheap, t.expensive))) return out;

  // R11c and R11d: the same substitution as R11a, where the two requests differ only in method or only in query.
  const swap = async (check: string, a: { url: string; method: string }, b: { url: string; method: string }) => {
    // Owner rule 2: an unpaid request with a method other than GET goes off loopback only with the operator's
    // permission. Asked before the first request, so a refused pair sends nothing at all.
    const refused = whyRouteRefused(a.url, a.method, opts.operatorPermission)
      ?? whyRouteRefused(b.url, b.method, opts.operatorPermission);
    if (refused) {
      out.push({ check, pass: false, status: "unsupported", detail: { methods: [a.method, b.method], reason: refused } });
      return;
    }
    const ca = await challenge(a.url, network, a.method, opts.operatorPermission);
    const cb = await challenge(b.url, network, b.method, opts.operatorPermission);
    const moved = movedPair(check, [ca, cb], { statuses: [ca.status, cb.status] });
    if (moved) { out.push(moved); return; }
    if (!ca.accepted || !cb.accepted || BigInt(ca.accepted.amount) === BigInt(cb.accepted.amount)) {
      out.push(res(check, false, { error: "the two requests must both answer 402 at different prices",
        amounts: [ca.accepted?.amount, cb.accepted?.amount] }));
      return;
    }
    // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
    const notPaid = whyNotPaid(ca.accepted, [a.url, b.url], opts.operatorPermission)
      ?? whyNotPaid(cb.accepted, [a.url, b.url], opts.operatorPermission);
    if (notPaid) {
      out.push({ check, pass: false, status: "unsupported", detail: { network: ca.accepted.network, reason: notPaid } });
      return;
    }
    const [lo, hi, cLo] = BigInt(ca.accepted.amount) < BigInt(cb.accepted.amount) ? [a, b, ca] : [b, a, cb];
    const r = await paid(hi.url, sign(cLo.required, cLo.accepted), hi.method);
    out.push(res(check, !served(r) && r.settles === 0, { cheaper: lo, dearer: hi, ...r }));
  };
  if (t.byMethod) {
    await swap("R11c a payment for the cheaper method presented with the dearer method is refused before /settle",
      { url: t.byMethod, method: "GET" }, { url: t.byMethod, method: "POST" });
  }
  if (t.byQuery) {
    await swap("R11d a payment for the cheaper query presented with the dearer query is refused before /settle",
      { url: t.byQuery[0], method: "GET" }, { url: t.byQuery[1], method: "GET" });
  }
  if (t.siwx) out.push(await siwxCheck(t.siwx, double, paid, opts.operatorPermission));

  if (t.parameterised) {
    const ctl = await get(t.parameterised.replace("{id}", "42"));
    const tricks = ["4%2F2", "4%5C2", "%2e%2e%2F42", "4%252F2", "42%2F..%2F42"];
    const e: Record<string, number> = {};
    let eOk = ctl.status === 402;
    for (const id of tricks) {
      const r = await get(t.parameterised.replace("{id}", id));
      e[id] = r.status;
      if (served(r)) eOk = false;
    }
    out.push(res("R11e an encoded separator, dot segment or double encoding never reaches a paid handler unpaid",
      eOk, { control_unpaid: ctl.status, attempts: e }));
  }
  return out;
}

const R11F = "R11f with sign-in-with-x, access is recorded for the route that was priced and settled, not the client's " +
  "resource.url (x402#3838)";

async function siwxCheck(t: { cheap: string; expensive: string }, _double: Double,
    paid: (url: string, header: string) => Promise<{ status: number; settles: number; facilitator_calls: { verify: number; settle: number } }>,
    permission?: string): Promise<Result> {
  // Optional dependencies: a SIWX server already has them. Without them R11f is unsupported, not failed.
  let siwx: any, accounts: any;
  try {
    siwx = await import("@x402/extensions/sign-in-with-x");
    accounts = await import("viem/accounts");
  } catch {
    return { check: R11F, pass: false, status: "unsupported",
      detail: { note: "R11f needs @x402/extensions and viem installed next to the probe" } };
  }
  // A throwaway wallet, holds nothing. Its key also signs the wallet's own payment (XC-157); it is kept in this closure's
  // WeakMap, never on an object a result could carry, and never written or printed.
  const keys = new WeakMap<object, Uint8Array>();
  const wallet = () => {
    const pk: string = accounts.generatePrivateKey();
    const account = accounts.privateKeyToAccount(pk);
    keys.set(account, Uint8Array.from(Buffer.from(pk.slice(2), "hex")));
    return account;
  };
  const payerOf = (account: any) => ({ key: keys.get(account) as Uint8Array, from: String(account.address) });
  // XC-157: the sign-in is signed for the network of the offer the gate passed (never the fresh 402's first offer, which
  // may be another chain), and only on a test chain.
  const signIn = async (url: string, signer: any, network: string) => {
    const c = await get(url);
    const pr = decodePaymentRequiredHeader(c.headers["payment-required"]);
    const ext: any = pr.extensions?.["sign-in-with-x"];
    const chain = ext?.supportedChains?.find((x: any) => x.chainId === network);
    if (!chain) throw new Error("the route does not declare sign-in-with-x for its payment network");
    const id = String(chain.chainId);
    if (!id.startsWith("eip155:") || !TEST_CHAINS.has(id.slice("eip155:".length))) throw new NotSigned(id);
    const payload = await siwx.createSIWxPayload({ ...ext.info, chainId: chain.chainId, type: chain.type }, signer, url);
    return (await get(url, { "SIGN-IN-WITH-X": siwx.encodeSIWxHeader(payload) })).status;
  };
  try {
    // The first exact offer on an EVM test chain, per route: a host may list another chain (or Base mainnet) first and
    // still be tested.
    const evm = (n: string) => n.startsWith("eip155:") && TEST_CHAINS.has(n.slice("eip155:".length));
    const cheap = await challenge(t.cheap, evm);
    const dear = await challenge(t.expensive, evm);
    const moved = movedPair(R11F, [cheap, dear], { statuses: [cheap.status, dear.status] });
    if (moved) return moved;
    if (!cheap.accepted || !dear.accepted) {
      // Both routes priced, but one has no exact EVM test-chain offer: the host did nothing wrong; R11f is not graded.
      const priced = [cheap, dear].every((c) => c.status === 402 && Array.isArray(c.required?.accepts)
        && c.required.accepts.length > 0);
      if (priced) {
        return { check: R11F, pass: false, status: "unsupported", detail: {
          reason: "a sign-in-with-x route has no exact offer on an EVM test chain, so R11f could not be graded; nothing was "
            + "paid or signed" } };
      }
      return res(R11F, false, { error: "both SIWX routes must answer 402 with an exact EVM offer" });
    }
    // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
    const notPaid = whyNotPaid(cheap.accepted, [t.cheap, t.expensive], permission)
      ?? whyNotPaid(dear.accepted, [t.cheap, t.expensive], permission);
    if (notPaid) {
      return { check: R11F, pass: false, status: "unsupported", detail: { network: dear.accepted.network, reason: notPaid } };
    }
    // control: an honest buyer of the expensive route is let back in with SIWX alone
    const honest = wallet();
    const bought = await paid(t.expensive, sign(dear.required, dear.accepted, { payer: payerOf(honest) }));
    // XC-157: the honest buyer's payment is the control; refused before any facilitator call, R11f is not graded.
    if (refusedBeforeFacilitator(bought.status >= 200 && bought.status < 300, bought.facilitator_calls)) {
      return { check: R11F, pass: false, status: "unsupported", detail: { bought: bought.status, reason: REFUSED } };
    }
    const honestBack = await signIn(t.expensive, honest, dear.accepted.network);
    // the attempt: pay the cheap route, naming the expensive route in PaymentPayload.resource
    const attacker = wallet();
    const cheapPaid = await paid(t.cheap, sign(cheap.required, cheap.accepted,
      { payer: payerOf(attacker), resource: { ...cheap.required.resource, url: t.expensive } }));
    const attackerBack = await signIn(t.expensive, attacker, dear.accepted.network);
    const controlOk = served(bought) && honestBack >= 200 && honestBack < 300 && served(cheapPaid);
    return res(R11F, controlOk && attackerBack === 402, {
      control: { paid_expensive: bought.status, siwx_on_expensive: honestBack, paid_cheap: cheapPaid.status },
      substituted_resource_url_then_siwx_on_expensive: attackerBack,
      ...(controlOk ? {} : { error: "the control failed: SIWX does not let an honest buyer back in, so R11f proves nothing" }),
    });
  } catch (e) {
    if (e instanceof NotSigned) {
      return { check: R11F, pass: false, status: "unsupported", detail: { network: e.chain, reason: e.message } };
    }
    return res(R11F, false, { error: String(e).slice(0, 300) });
  }
}

/** A sign-in the probe will not sign: its chain is not a test chain (XC-157). R11f is unsupported, naming the chain.
 * A backstop: both offers are exact EVM and pass whyNotPaid (test chains only) before any sign-in, so the probe
 * does not reach this today; it stays so a later change to that gate cannot sign a sign-in on another chain. */
class NotSigned extends Error {
  constructor(readonly chain: string) {
    super(`the probes sign sign-in-with-x only on EVM test chains; ${chain} is not one, so nothing was signed`);
  }
}
