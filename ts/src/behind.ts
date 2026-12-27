// R52: a seller's proxy and the shop behind it are asked alike. Two programs read each request then, and where they read it in two ways, what one of them refuses
// the other lets through: a payment header that stands there twice, or a request without any. Only the seller knows the shop's own address, so he names it
// (--behind URL).
//
// The same few requests go to both: one without a payment, one with a sound payment, and the payment header twice, in the five ways of R31 and in no other.
// Each of the two gets payments of its own: one payment sent to both would be a copy at the second. One serves and the other refuses (a 4xx) the same
// request: the fault. Two refusals in other words, or with another status, are told and are no fault. What says nothing of the
// request, such as an error or a limit, is no refusal (no-word.ts). A shop that takes no direct request at all can't be compared, and is not graded.
//
// No sentence of the specification speaks of a proxy: a warning. The check says nothing of which form a program takes: only that two of them differ.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { rawRequest, twicePaid } from "./duplicate-headers.js";
import { noWord } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, type Result, type RouteRequest, tagMethod } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R52 = "R52 a proxy and the shop behind it answer alike: neither serves what the other refuses";
export interface BehindOptions extends OperatorPermission, RouteRequest {
  /** The shop's own address behind the proxy: the same route (--behind). */
  behind?: string;
  network?: string;
  timeoutMs?: number;
}
export interface BehindResult extends Result { severity: "warning" }

interface Side { url: string; accepted: any; required: any; status: number; location: string | null }
const served = (s: number) => s >= 200 && s < 300;
/** Asked after both have sold at this very address: a 404 there is no refusal either. */
const refused = (s: number) => !served(s) && !noWord(s, { paidAddress: true });
const PROXY = "the proxy", SHOP = "the shop behind it";

export async function probeBehind(url: string, double: Double, opts: BehindOptions = {}): Promise<BehindResult[]> {
  const behind = opts.behind;
  refuseRoute([url, behind], opts);
  const ms = opts.timeoutMs ?? 15_000, method = (opts.method ?? "GET").toUpperCase();
  const say = (status: Result["status"], detail: Record<string, unknown>): BehindResult[] =>
    tagMethod([{ check: R52, pass: status === "pass", status, detail }], opts).map((r) => ({ ...r, severity: "warning" }));
  if (!behind) return say("unsupported", { reason: "nobody named the shop's own address behind the proxy (--behind URL), so there is nothing to compare" });
  const look = async (at: string): Promise<Side> => {
    try {
      const r = await fetchNoFollow(at, { ...routeInit({ method: opts.method, body: opts.body }), signal: AbortSignal.timeout(ms) });
      await r.arrayBuffer();
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { required = null; }
      return { url: at, status: r.status, location: r.headers.get("location"), required, accepted: exactOffer(required?.accepts, opts.network) };
    } catch { return { url: at, status: 0, location: null, required: null, accepted: undefined }; }
  };
  double.mode = "reference";
  const p = await look(url), s = await look(behind), asked: { request: string; proxy: number; shop: number }[] = [];
  const byProxy: string[] = [], byShop: string[] = [], unlike: string[] = [], open: string[] = [];
  const compare = (request: string, proxy: number, shop: number) => {
    asked.push({ request, proxy, shop });
    if (served(proxy) && refused(shop)) byProxy.push(request);
    else if (served(shop) && refused(proxy)) byShop.push(request);
    else if (!(served(proxy) || refused(proxy)) || !(served(shop) || refused(shop))) open.push(`${request} (${proxy || "no answer"} and ${shop || "no answer"})`);
    else if (proxy !== shop) unlike.push(request);
  };
  const end = (more: Record<string, unknown> = {}): BehindResult[] => {
    const detail = { ...(p.accepted ?? s.accepted ? { network: (p.accepted ?? s.accepted).network } : {}), asked, ...more,
      ...(unlike.length ? { another_status_for: unlike, note: "both refused, or both served, with another status: told, and no fault" } : {}) };
    const wrong = [...(byProxy.length ? [`${PROXY} served what ${SHOP} refuses: ${byProxy.join(", ")}`] : []), ...(byShop.length ? [`${SHOP} served what ${PROXY} refuses: ${byShop.join(", ")}`] : [])];
    if (byShop.includes("no payment")) {
      return say("fail", { ...detail, error: `${wrong.join("; ")}. Does your proxy take the payment, and can nobody but it reach this address? Then it is built as it should be, and this warning is not for you. `
        + "If anybody else can reach it, they get the goods for nothing: close the address to them, or ask for the payment there" });
    }
    if (wrong.length) {
      return say("fail", { ...detail, error: `${wrong.join("; ")}. Let the proxy hand every request on as it came, or refuse there what the shop refuses, and let nobody but the proxy reach the shop` });
    }
    if (open.length) return say("unsupported", { ...detail, reason: `no answer that serves or refuses, so nothing is known of: ${open.join("; ")}. A 429 is a limit and no refusal: lift it for the run` });
    return say("pass", detail);
  };
  const moved = [p, s].find((x) => isRedirect(x.status));
  if (moved) return say("unsupported", { status: moved.status, ...redirectDetail(moved.status, moved.location) });
  // One of them asks for money and the other gives the goods away. The other way round is said below: a shop that answers nobody but its proxy.
  if (served(p.status) !== served(s.status) && [p, s].some((x) => x.status === 402)) { compare("no payment", p.status, s.status); return end(); }
  if (p.status !== 402 || !p.accepted) return say("unsupported", { status: p.status || null, reason: "the route did not answer 402 with an exact offer the probe can pay" });
  if (s.status !== 402 || !s.accepted) {
    return say("unsupported", { proxy: p.status, shop: s.status || null, reason: `the shop behind the proxy answered an unpaid request with ${s.status || "nothing"}, and not with 402 and an offer the probe can pay. `
      + `A shop that answers nobody but its proxy can't be compared, and needs no comparing` });
  }
  const notPaid = [p, s].map((x) => whyNotPaid(x.accepted, [url, behind], opts.operatorPermission)).find((w) => w);
  if (notPaid) return say("unsupported", { network: p.accepted.network, reason: notPaid });
  const terms = ["scheme", "network", "amount", "asset", "payTo"].filter((k) => String(p.accepted[k]).toLowerCase() !== String(s.accepted[k]).toLowerCase());
  const offers = terms.length ? { offers_differ_in: terms } : {};
  compare("no payment", p.status, s.status);
  const sign = (x: Side) => () => encodePaymentSignatureHeader({ x402Version: 2, resource: x.required.resource, accepted: x.accepted, payload: freshPayload(x.accepted),
    ...(x.required.extensions ? { extensions: x.required.extensions } : {}) } as any);
  const send = async (x: Side, values: string[]) => (await rawRequest(x.url, values, method, opts.body, ms)).status;
  const one = [await send(p, [sign(p)()]), await send(s, [sign(s)()])];
  if (!one.every(served)) {
    return say("unsupported", { network: p.accepted.network, asked, sound_payment: { proxy: one[0] || null, shop: one[1] || null }, ...offers,
      reason: "a sound payment was not served by both, the proxy (R1's question) and the shop when it is asked directly, so a refusal of the others proves nothing" });
  }
  compare("one sound payment", one[0], one[1]);
  const forms = twicePaid("", "").length;
  for (let i = 0; i < forms; i++) {   // new payments for each: one that was served by the form before would be refused as a copy
    const [[name, first], [, second]] = [p, s].map((x) => twicePaid(sign(x)(), sign(x)())[i]);
    compare(`the payment header twice, ${name}`, await send(p, first), await send(s, second));
  }
  return end(offers);
}
