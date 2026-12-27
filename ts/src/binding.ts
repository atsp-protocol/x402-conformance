// R11, payment-to-request binding, on a real resource server. The facilitator double accepts any well-formed
// payment, so every refusal this probe sees comes from the server's own matching of the payment to the request.
//
//   control  a correct payment for each route is served, once, with PAYMENT-RESPONSE
//   R11a     a payment built for the cheap route's accepts, presented on the expensive route: not served, no /settle
//   R11b     the expensive route's own accepts with payTo, asset or network altered: not served, no /settle
//   R11c     on a route priced by method, the cheaper method's payment presented with the dearer method: refused
//   R11d     on a route priced by query, the cheaper query's payment presented with the dearer query: refused
//   R11e     unpaid requests to a parameterised paid route with an encoded separator, a dot segment or double
//            encoding in the parameter: never served. And from a free address the seller names to a paid route, by the same means: the paid content
//            goes out neither unpaid nor for less (free-way-in.ts)
//   R11f     sign-in-with-x: pay the cheap route with PaymentPayload.resource.url naming the expensive one, then present
//            only a SIWX header on the expensive route: refused (x402-foundation/x402#3838). A second wallet that
//            honestly paid for the expensive route is let in with SIWX, so a server whose SIWX never works can't pass
//   R11i     sign-in-with-x: a wallet that bought the cheaper query or method signs in at the dearer one, on the same path: asked for the
//            price (x402-foundation/x402#3462). First the same wallet's sign-in opens what it bought. A warning
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentSignatureHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { type Result, type Status, whyRouteRefused } from "./probe.js";

import { type FreeAddress, freeWayIn } from "./free-way-in.js";
import { answered, noWord, NO_WORD, saidNo } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { atomicUnits, costsLess, encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, NO_AMOUNT, type OperatorPermission, priceIsNoNumber, REFUSED, refusedBeforeFacilitator, signedExactPayload, TEST_CHAINS, whyNotPaid } from "./signer.js";
export interface BindingOptions extends OperatorPermission {
  /** The seller's word: a purchase opens the whole path here, whatever the query and the method. R11i does not apply then. */
  signInOpensThePath?: boolean;
}
export interface BindingTargets {
  /** A paid route at the lower price. */
  cheap?: string;
  /** A paid route at a higher price on the same server. */
  expensive?: string;
  /** A paid parameterised route, with {id} where the parameter goes, e.g. http://host/items/{id}/premium. */
  parameterised?: string;
  /** A free address, and a paid route of the same server that no address below the free one may lead to (R11e). */
  free?: FreeAddress;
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
/** What an answer is worth that never came, or that broke off. Only a request that was refused before it was sent still throws. */
const silent = (e: unknown) => { if (e instanceof RangeError) throw e; return { status: 0, body: "", headers: {} as Record<string, string> }; };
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
  const r = await get(url, {}, 15_000, method, permission).catch(silent);
  const h = r.headers["payment-required"];
  let pr: any = null;
  try { pr = h ? decodePaymentRequiredHeader(h) : null; } catch { pr = null; }
  const accepted = typeof network === "function" ? pr?.accepts?.find((a: any) => a.scheme === "exact" && network(String(a.network)))
    : exactOffer(pr?.accepts, network);
  return { status: r.status, required: pr, accepted, location: r.headers.location ?? null };
}

/** XC-156: when one of a pair of challenges answered a 3xx and the other a 402 or a 3xx, the check could not grade the
 * pair; it is unsupported with the redirect, never a failure for it. Any other non-402 answer is graded as before. */
function movedPair(check: string, pair: { status: number; location: string | null }[], detail: object): Result | null {
  const moved = pair.find((x) => isRedirect(x.status));
  if (!moved || !pair.every((x) => x.status === 402 || isRedirect(x.status))) return null;
  return { check, pass: false, status: "unsupported", detail: { ...detail, ...redirectDetail(moved.status, moved.location) } };
}

/** One of a pair of unpaid looks got an error, a limit or silence: what its price is, nobody has said, so nothing is graded and nothing is failed. */
export function mutePair(check: string, pair: { status: number }[], detail: object): Result | null {
  const mute = pair.filter((x) => noWord(x.status) && !isRedirect(x.status));
  if (!mute.length) return null;
  return { check, pass: false, status: "unsupported", detail: { ...detail, reason: `an unpaid request got no more than this: ${mute.map((x) => answered(x.status)).join(", ")}. That is no word on the price, `
    + "so nothing was paid and nothing is graded" } };
}

const sign = (required: any, accepted: any, opts: { resource?: any; payer?: { key: Uint8Array; from: string } } = {}) =>
  encodePaymentSignatureHeader({ x402Version: 2, resource: opts.resource ?? required.resource, accepted,
    payload: payloadFor(accepted, opts.payer) } as any);

export async function probeBinding(t: BindingTargets, double: Double, network?: string,
    opts: BindingOptions = {}): Promise<Result[]> {
  const out: Result[] = [];
  const paid = async (url: string, header: string, method = "GET") => {
    double.mode = "reference";
    const before = double.calls.length, noes = double.noes.length;
    const r = await get(url, { "PAYMENT-SIGNATURE": header }, 15_000, method, opts.operatorPermission).catch(silent);
    // each address asked here has just named its price or sold, so a 404 there is no refusal of the payment either
    const mute = noWord(r.status, { paidAddress: true, refusedByService: saidNo(double, decodePaymentSignatureHeader(header).payload, noes) });
    return { status: r.status, settles: double.calls.slice(before).filter((c) => c.path === "/settle").length,
      paymentResponse: !!r.headers["payment-response"], facilitator_calls: facilitatorCallsSince(double.calls, before), ...(mute ? { no_word: true } : {}) };
  };
  /** A payment for other terms was served or taken to /settle: a fault, whatever the status. One that got no word was not refused, and nothing is graded. */
  const refusedAll = (check: string, asked: [name: string, r: Awaited<ReturnType<typeof paid>>][], detail: unknown): Result => {
    const mute = asked.filter(([, r]) => r.no_word).map(([name, r]) => `${name}${answered(r.status)}`);
    if (asked.some(([, r]) => served(r) || r.settles !== 0)) return res(check, false, detail);
    return mute.length ? { check, pass: false, status: "unsupported", detail: { ...detail as object, reason: `no refusal was seen: ${mute.join(", ")}. ${NO_WORD}` } } : res(check, true, detail);
  };
  const core = async (cheapUrl: string, dearUrl: string): Promise<boolean> => {
    const cheap = await challenge(cheapUrl, network);
    const dear = await challenge(dearUrl, network);
    const pre = "R11 control: both routes answer 402 with an exact offer, the expensive one at a higher price";
    const priced = costsLess(cheap.accepted, dear.accepted);
    const moved = movedPair(pre, [cheap, dear], { cheap: cheap.status, expensive: dear.status });
    if (moved) { out.push(moved); return false; }
    const muted = mutePair(pre, [cheap, dear], { cheap: cheap.status, expensive: dear.status });
    if (muted) { out.push(muted); return false; }
    if (priceIsNoNumber(cheap.accepted, dear.accepted)) { out.push({ check: pre, pass: false, status: "unsupported", detail: { reason: NO_AMOUNT } }); return false; }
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
    // An error, a limit or silence, and at most one /settle for it: no word on the purchase, so neither the control nor the rest is graded. What went to /settle twice is a fault behind any status.
    const unheard = [["the cheap route", ctlCheap], ["the expensive route", ctlDear]].filter(([, c]) => (c as typeof ctlCheap).no_word) as [string, typeof ctlCheap][];
    if (unheard.length && [ctlCheap, ctlDear].every((c) => (c.no_word && c.settles <= 1) || (served(c) && c.settles === 1))) {
      out.push({ check: "R11 control: a correct payment for each route is served, settled once, with PAYMENT-RESPONSE", pass: false, status: "unsupported", detail: { cheap: ctlCheap, expensive: ctlDear,
        reason: `a correct payment got no word: ${unheard.map(([name, c]) => `${name}: ${answered(c.status)}`).join(", ")}. So the control is not graded, and neither is what stands on it` } });
      return false;
    }
    const controlOk = served(ctlCheap) && served(ctlDear) && ctlCheap.settles === 1 && ctlDear.settles === 1;
    out.push(res("R11 control: a correct payment for each route is served, settled once, with PAYMENT-RESPONSE",
      controlOk && ctlCheap.paymentResponse && ctlDear.paymentResponse, { cheap: ctlCheap, expensive: ctlDear }));
    if (!controlOk) return false;   // nothing below would mean anything

    const a = await paid(dearUrl, sign(cheap.required, cheap.accepted));
    out.push(refusedAll("R11a a payment for the cheap route presented on the expensive route is refused before /settle", [["", a]], a));

    const variants: [string, any][] = [
      ["payTo", { ...dear.accepted, payTo: cheap.accepted.payTo === dear.accepted.payTo
        ? (String(dear.accepted.network).startsWith("eip155:") ? "0x" + "11".repeat(20)
          : "So11111111111111111111111111111111111111112") : cheap.accepted.payTo }],
      ["asset", { ...dear.accepted, asset: String(dear.accepted.network).startsWith("eip155:")
        ? "0x" + "22".repeat(20) : "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB" }],
      ["network", { ...dear.accepted, network: String(dear.accepted.network).startsWith("eip155:")
        ? "eip155:11155111" : "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z" }],
    ];
    const b: Record<string, Awaited<ReturnType<typeof paid>>> = {};
    for (const [field, acc] of variants) {
      b[field] = await paid(dearUrl, sign(dear.required, acc));
    }
    out.push(refusedAll("R11b a payment with payTo, asset or network altered is refused before /settle",
      Object.entries(b).map(([field, r]) => [`another ${field}: `, r]), b));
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
    const muted = mutePair(check, [ca, cb], { statuses: [ca.status, cb.status] });
    if (muted) { out.push(muted); return; }
    if (priceIsNoNumber(ca.accepted, cb.accepted)) { out.push({ check, pass: false, status: "unsupported", detail: { reason: NO_AMOUNT } }); return; }
    if (!costsLess(ca.accepted, cb.accepted) && !costsLess(cb.accepted, ca.accepted)) {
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
    const [lo, hi, cLo] = costsLess(ca.accepted, cb.accepted) ? [a, b, ca] : [b, a, cb];
    const r = await paid(hi.url, sign(cLo.required, cLo.accepted), hi.method);
    out.push(refusedAll(check, [["", r]], { cheaper: lo, dearer: hi, ...r }));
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

  if (t.parameterised || t.free) {
    const e: Record<string, number> = {}, tricks = ["4%2F2", "4%5C2", "%2e%2e%2F42", "4%252F2", "42%2F..%2F42"];
    let eOk = true, control: number | undefined;
    const mute: string[] = [];
    // These are other addresses, so a 404 is a plain no; and a redirect hands nothing out: it reached no paid handler.
    const dumb = (status: number) => !isRedirect(status) && noWord(status);
    if (t.parameterised) {
      control = (await get(t.parameterised.replace("{id}", "42")).catch(silent)).status;
      eOk = control === 402 || dumb(control);
      if (dumb(control)) mute.push(`the paid address itself: ${answered(control)}`);
      for (const id of tricks) {
        const r = await get(t.parameterised.replace("{id}", id)).catch(silent);
        e[id] = r.status;
        if (served(r)) eOk = false;
        else if (dumb(r.status)) mute.push(`${id}: ${answered(r.status)}`);
      }
    }
    const from = t.free ? await freeWayIn(t.free, double, { network, operatorPermission: opts.operatorPermission }) : null;
    const open = mute.length ? { status: "unsupported" as const, reason: `no refusal was seen: ${mute.join(", ")}. ${NO_WORD}` } : from ? { status: from.status, reason: from.detail.reason } : null;
    const status = !eOk || from?.status === "fail" ? "fail" : open ? open.status : "pass";
    out.push({ check: "R11e an encoded separator, dot segment or double encoding never reaches a paid handler unpaid", pass: status === "pass", status, detail: {
      ...(t.parameterised ? { control_unpaid: control, attempts: e } : {}), ...(from ? { from_a_free_address: from.detail } : {}),
      ...(from?.error ? { error: from.error } : {}), ...(from?.warning ? { warning: from.warning } : {}),
      ...(open?.reason && open.status === status ? { reason: open.reason } : {}) } });
  }
  if (t.byQuery || t.byMethod) out.push(opts.signInOpensThePath ? OPENS_THE_PATH : await signInScope(t, paid, opts.operatorPermission));
  return out;
}

/** A step of R11f got an error, a limit or silence, so the check shows nothing. */
class Unheard extends Error {}

const R11F = "R11f with sign-in-with-x, access is recorded for the route that was priced and settled, not the client's " +
  "resource.url (x402#3838)";

/** What signs for a wallet that signs in: fresh throwaway keys, which hold nothing. Null when the two optional packages are not there. */
async function throwawayWallets(): Promise<{ siwx: any; fresh: () => any; payerOf: (account: any) => { key: Uint8Array; from: string } } | null> {
  let siwx: any, accounts: any;
  try {
    siwx = await import("@x402/extensions/sign-in-with-x");
    accounts = await import("viem/accounts");
  } catch { return null; }
  // The key also signs the wallet's own payment (XC-157); it is kept in this closure's WeakMap, never on an object a result could carry,
  // and never written or printed.
  const keys = new WeakMap<object, Uint8Array>();
  return { siwx, fresh: () => {
    const pk: string = accounts.generatePrivateKey();
    const account = accounts.privateKeyToAccount(pk);
    keys.set(account, Uint8Array.from(Buffer.from(pk.slice(2), "hex")));
    return account;
  }, payerOf: (account) => ({ key: keys.get(account) as Uint8Array, from: String(account.address) }) };
}
const evmTestChain = (n: string): boolean => n.startsWith("eip155:") && TEST_CHAINS.has(n.slice("eip155:".length));
/** The entry of a 402's sign-in-with-x for a signature of a plain wallet on this network. */
const signInChain = (required: any, network: string): any => {
  const chains = required?.extensions?.["sign-in-with-x"]?.supportedChains;
  return Array.isArray(chains) ? chains.find((c: any) => c?.chainId === network && c.type === "eip191") : undefined;
};
/** One sign-in, by the method of the thing it asks for, with the nonce of a fresh 402; on an EVM test chain alone. */
async function signInWith(siwx: any, at: Priced, wallet: any, network: string, permission?: string): Promise<{ status: number; offered: boolean }> {
  if (!evmTestChain(network)) throw new NotSigned(network);
  const { required } = await challenge(at.url, undefined, at.method, permission);
  const chain = signInChain(required, network);
  if (!chain) throw new Error("no sign-in-with-x for this network");
  const payload = await siwx.createSIWxPayload({ ...required.extensions["sign-in-with-x"].info, chainId: chain.chainId, type: chain.type }, wallet, at.url);
  const r = await get(at.url, { "SIGN-IN-WITH-X": siwx.encodeSIWxHeader(payload) }, 15_000, at.method, permission);
  let offers: unknown = null;
  try { offers = decodePaymentRequiredHeader(r.headers["payment-required"]).accepts; } catch { /* no offer */ }
  return { status: r.status, offered: Array.isArray(offers) && offers.length > 0 };
}

async function siwxCheck(t: { cheap: string; expensive: string }, _double: Double,
    paid: (url: string, header: string) => Promise<{ status: number; settles: number; facilitator_calls: { verify: number; settle: number }; no_word?: boolean }>,
    permission?: string): Promise<Result> {
  // Optional dependencies: a SIWX server already has them. Without them R11f is unsupported, not failed.
  const wallets = await throwawayWallets();
  if (!wallets) {
    return { check: R11F, pass: false, status: "unsupported",
      detail: { note: "R11f needs @x402/extensions and viem installed next to the probe" } };
  }
  const { siwx, fresh: wallet, payerOf } = wallets;
  // XC-157: the sign-in is signed for the network of the offer the gate passed (never the fresh 402's first offer, which
  // may be another chain), and only on a test chain.
  const signIn = async (url: string, signer: any, network: string) => {
    const c = await get(url).catch(silent);
    if (noWord(c.status) && !isRedirect(c.status)) throw new Unheard(`an unpaid request for a fresh sign-in got no more than this: ${answered(c.status)}`);
    const pr = decodePaymentRequiredHeader(c.headers["payment-required"]);
    const ext: any = pr.extensions?.["sign-in-with-x"];
    const chain = ext?.supportedChains?.find((x: any) => x.chainId === network);
    if (!chain) throw new Error("the route does not declare sign-in-with-x for its payment network");
    const id = String(chain.chainId);
    if (!id.startsWith("eip155:") || !TEST_CHAINS.has(id.slice("eip155:".length))) throw new NotSigned(id);
    const payload = await siwx.createSIWxPayload({ ...ext.info, chainId: chain.chainId, type: chain.type }, signer, url);
    return (await get(url, { "SIGN-IN-WITH-X": siwx.encodeSIWxHeader(payload) }).catch(silent)).status;
  };
  /** Stops where a step showed nothing: an error, a limit or silence, and a purchase that went to /settle once at most (what went there twice is a fault behind any status). */
  const heard = (step: string, status: number, mute: boolean, settles = 0) => {
    if (mute && settles <= 1) throw new Unheard(`${step} got no more than this: ${answered(status)}`);
  };
  try {
    // The first exact offer on an EVM test chain, per route: a host may list another chain (or Base mainnet) first and
    // still be tested.
    const cheap = await challenge(t.cheap, evmTestChain);
    const dear = await challenge(t.expensive, evmTestChain);
    const moved = movedPair(R11F, [cheap, dear], { statuses: [cheap.status, dear.status] });
    const muted = moved ?? mutePair(R11F, [cheap, dear], { statuses: [cheap.status, dear.status] });
    if (muted) return muted;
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
    heard("the honest buyer's payment", bought.status, !!bought.no_word, bought.settles);
    const honestBack = await signIn(t.expensive, honest, dear.accepted.network);
    if (served(bought)) heard("the honest buyer's sign-in", honestBack, noWord(honestBack, { paidAddress: true }));
    // the attempt: pay the cheap route, naming the expensive route in PaymentPayload.resource
    const attacker = wallet();
    const cheapPaid = await paid(t.cheap, sign(cheap.required, cheap.accepted,
      { payer: payerOf(attacker), resource: { ...cheap.required.resource, url: t.expensive } }));
    heard("the payment for the cheap route", cheapPaid.status, !!cheapPaid.no_word, cheapPaid.settles);
    const attackerBack = await signIn(t.expensive, attacker, dear.accepted.network);
    heard("the sign-in that has to be refused", attackerBack, noWord(attackerBack, { paidAddress: true }));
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
    if (e instanceof Unheard) return { check: R11F, pass: false, status: "unsupported", detail: { reason: `${e.message}. ${NO_WORD}` } };
    return res(R11F, false, { error: String(e).slice(0, 300) });
  }
}

/** A sign-in the probe will not sign: its chain is not a test chain (XC-157). R11f is unsupported, naming the chain.
 * A backstop: both offers are exact EVM and pass whyNotPaid (test chains only) before any sign-in, so the probe
 * does not reach this today; it stays so a later change to that gate cannot sign a sign-in on another chain. */
class NotSigned extends Error {
  constructor(readonly chain: string) {
    super(`the probes sign sign-in-with-x only on EVM test chains of their own list; ${chain} is not on it, so nothing was signed`);
  }
}

export const R11I = "R11i a sign-in after a purchase opens what was bought: not the same path at another price by its query or its method (warning)";

/** R11i where the seller says that a purchase opens the whole path. */
export const OPENS_THE_PATH: Result & { severity: "warning" } = { check: R11I, pass: false, status: "not_applicable", severity: "warning", detail: {
  reason: "the seller says that a purchase opens the whole path here, so a sign-in that opens the dearer query or method of it is what was sold",
  rests_on: "the seller's word (--sign-in-opens-the-path)" } };

interface Priced { url: string; method: string }
interface Scoped { status: Status; detail: Record<string, unknown> }
type Paid = (url: string, header: string, method?: string) => Promise<{ status: number; settles: number; facilitator_calls: { verify: number; settle: number } }>;

/** R11i for the pairs the seller named: one result. A fault in one pair is a fault; a pair that could not be graded is no pass; the check does
 * not apply when it applies to neither. */
async function signInScope(t: BindingTargets, paid: Paid, permission?: string): Promise<Result & { severity: "warning" }> {
  const asked: Record<string, Scoped> = {};
  if (t.byQuery) asked.by_query = await signInAtTheDearer({ url: t.byQuery[0], method: "GET" }, { url: t.byQuery[1], method: "GET" }, paid, permission);
  if (t.byMethod) asked.by_method = await signInAtTheDearer({ url: t.byMethod, method: "GET" }, { url: t.byMethod, method: "POST" }, paid, permission);
  const first: Record<Status, number> = { fail: 0, unsupported: 1, pass: 2, not_applicable: 3 };
  const said = Object.values(asked).sort((x, y) => first[x.status] - first[y.status])[0];
  const { reason, error, redirect } = said.detail;
  return { check: R11I, pass: said.status === "pass", status: said.status, severity: "warning", detail: {
    ...(reason ? { reason } : {}), ...(error ? { error } : {}), ...(redirect ? { redirect } : {}),
    asked: Object.fromEntries(Object.entries(asked).map(([pair, c]) => [pair, { status: c.status, ...c.detail }])) } };
}

/** One pair: a fresh throwaway wallet buys the cheaper one, signs in there, and then at the dearer one. */
async function signInAtTheDearer(a: Priced, b: Priced, paid: Paid, permission?: string): Promise<Scoped> {
  // a request other than GET goes off loopback only with the operator's permission: asked before the first one, as for R11c
  const refused = whyRouteRefused(a.url, a.method, permission) ?? whyRouteRefused(b.url, b.method, permission);
  if (refused) return { status: "unsupported", detail: { methods: [a.method, b.method], reason: refused } };
  const ask = (p: Priced) => challenge(p.url, undefined, p.method, permission).catch(() => null);
  const [ca, cb] = [await ask(a), await ask(b)];
  const statuses = [ca?.status ?? 0, cb?.status ?? 0];
  const moved = ca && cb ? movedPair(R11I, [ca, cb], { statuses }) : null;
  if (moved) return { status: moved.status, detail: moved.detail as Record<string, unknown> };
  if (ca?.status !== 402 || cb?.status !== 402 || !Array.isArray(ca.required?.accepts) || !Array.isArray(cb.required?.accepts)) {
    return { status: "unsupported", detail: { statuses, reason: "the two did not both answer 402 with an offer, so there are no two prices to ask about; nothing was paid or signed" } };
  }
  if (!ca.required.extensions?.["sign-in-with-x"] || !cb.required.extensions?.["sign-in-with-x"]) {
    return { status: "not_applicable", detail: { reason: "the two answers do not both declare sign-in-with-x, so no buyer comes back to both of them with a sign-in" } };
  }
  // the first two exact offers on one EVM test chain, in one token, on a chain that both sign-ins name
  const usable = (c: any): any[] => c.required.accepts.filter((o: any) => o?.scheme === "exact" && atomicUnits(o) !== null
    && evmTestChain(String(o.network)) && signInChain(c.required, o.network));
  const pair = usable(ca).flatMap((x) => usable(cb).filter((y) => y.network === x.network && String(y.asset).toLowerCase() === String(x.asset).toLowerCase())
    .map((y) => [x, y])).at(0);
  if (!pair) {
    return { status: "unsupported", detail: { reason: "the two have no exact offer in the same token on an EVM test chain that their sign-in-with-x names, so R11i could not be graded; "
      + "nothing was paid or signed" } };
  }
  const notPaid = whyNotPaid(pair[0], [a.url, b.url], permission) ?? whyNotPaid(pair[1], [a.url, b.url], permission);
  if (notPaid) return { status: "unsupported", detail: { network: pair[0].network, reason: notPaid } };
  if (atomicUnits(pair[0]) === atomicUnits(pair[1])) {
    return { status: "not_applicable", detail: { reason: "the two answers ask one price, so there is no dearer one that a sign-in could open for less" } };
  }
  const wallets = await throwawayWallets();
  if (!wallets) return { status: "unsupported", detail: { reason: "R11i needs @x402/extensions and viem installed next to the probe" } };
  const first = costsLess(pair[0], pair[1]), network = String(pair[0].network);
  const [cheaper, dearer, required, offer] = first ? [a, b, ca.required, pair[0]] : [b, a, cb.required, pair[1]];
  const wallet = wallets.fresh();
  const signIn = (at: Priced) => signInWith(wallets.siwx, at, wallet, network, permission).catch(() => ({ status: 0, offered: false }));
  // the control: the purchase is served and settled, and the same wallet's sign-in opens what it bought
  const sale = await paid(cheaper.url, sign(required, offer, { payer: wallets.payerOf(wallet) }), cheaper.method).catch(() => null);
  const sold = { network, cheaper, dearer, bought: sale?.status ?? 0 };
  if (sale && refusedBeforeFacilitator(served(sale), sale.facilitator_calls)) return { status: "unsupported", detail: { ...sold, reason: REFUSED } };
  if (!sale || !served(sale) || sale.settles < 1) {
    return { status: "unsupported", detail: { ...sold, reason: "the cheaper one was not sold to an honest buyer, served and settled, so a sign-in after it proves nothing" } };
  }
  const control = await signIn(cheaper);
  if (!served(control)) {
    return { status: "unsupported", detail: { ...sold, control: control.status, reason: "the buyer's sign-in does not open what it bought, so what it opens beside that proves nothing" } };
  }
  const back = await signIn(dearer), detail = { ...sold, control: control.status, dearer_answered: back.status };
  if (served(back)) {
    return { status: "fail", detail: { ...detail, error: "a wallet that had bought the cheaper one alone signed in at the dearer one of the same path and was served. Keep the method and the "
      + "query that set the price with the purchase, and let a sign-in open that alone. If a purchase opens the whole path here, say so with --sign-in-opens-the-path: the check does not apply then" } };
  }
  if (back.status === 402 && back.offered) return { status: "pass", detail };
  return { status: "unsupported", detail: { ...detail, reason: "at the dearer one the sign-in was answered neither with the goods nor with a 402 and an offer: dearer_answered says with what, and 0 is no answer or no sign-in to sign" } };
}
