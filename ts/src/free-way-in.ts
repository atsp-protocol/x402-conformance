// R11e's second way in: from an address that the seller says is free, by an encoded separator and dot segments, to a paid route: /free/..%2Fpaid. A wall that
// lets everything below the free address through, or asks another price for it, before a router that reads the escapes, hands out the paid content for
// nothing or for less. What counts is the PAID CONTENT and not a 200, as in R40: the paid route is bought once, to know what its content is.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { mute, sameGoods, steps } from "./again-elsewhere.js";
import { doubleTransaction, type Double } from "./double.js";
import { fetchNoFollow } from "./nofollow.js";
import { refuseRoute, routeInit, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { costsLess, encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";
import { digestOf } from "./stored-answer.js";
import { trimTrailing } from "./upstream.js";

export interface FreeAddress extends RouteRequest {
  /** An address of the server that is free, with a path of its own. */
  url: string;
  /** The paid route it must not lead to; `method` and `body` are how that one is asked. */
  paid: string;
}
export interface FreeWayIn { status: "pass" | "fail" | "unsupported"; detail: Record<string, unknown>; error?: string; warning?: string }

/** The dot segment with its separator, written so that a client leaves it as it is and a router may read it. */
const UPWARDS = ["..%2F", "%2e%2e%2F", "..%5C", "..%252F"];
/** The addresses below `free` that a forgiving router may take for `paid`. */
export function waysIn(free: string, paid: string): string[] {
  const f = new URL(free), p = new URL(paid), base = trimTrailing(f.pathname, "/"), up = base.split("/").filter(Boolean).length;
  return UPWARDS.map((w) => `${f.origin}${base}/${w.repeat(up)}${p.pathname.replace(/^\/+/, "")}${p.search}`);
}
/** Why the two can't be asked together, or null. */
export function whyNoFreeAddress(free: string, paid: string | undefined): string | null {
  const ok = paid !== undefined && [free, paid].every((u) => URL.canParse(u) && /^https?:$/.test(new URL(u).protocol)) && new URL(free).origin === new URL(paid).origin
    && new URL(free).pathname.replace(/\//g, "") !== "";
  return ok ? null : "--free takes a free address of the same server as --resource (or --expensive), with a path of its own, e.g. http://127.0.0.1:4020/free";
}

export async function freeWayIn(t: FreeAddress, double: Double, opts: OperatorPermission & { network?: string; timeoutMs?: number } = {}): Promise<FreeWayIn> {
  refuseRoute([t.url, t.paid], { ...t, ...opts });
  const ask = async (url: string, rr: RouteRequest, header?: string) => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit(rr, header ? { "PAYMENT-SIGNATURE": header } : {}), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const bytes = new Uint8Array(await r.arrayBuffer());
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { required = null; }
      return { status: r.status, text: new TextDecoder().decode(bytes.slice(0, 200_000)), digest: digestOf(bytes), required };
    } catch { return { status: 0, text: "", digest: "", required: null }; }
  };
  const as = { method: t.method, body: t.body, contentType: t.contentType }, served = (g: { status: number }) => g.status >= 200 && g.status < 300;
  const free = await ask(t.url, {}), first = await ask(t.paid, as), detail: Record<string, unknown> = { free: free.status, paid_route: first.status };
  const open = (reason: string): FreeWayIn => ({ status: "unsupported", detail: { ...detail, reason } });
  if (!served(free)) return open("the free address did not answer 2xx without a payment, so it is no free address");
  const accepted = exactOffer(first.required?.accepts, opts.network);
  if (first.status !== 402 || !accepted) return open("the paid route did not answer 402 with an exact offer the probe can pay");
  const notPaid = whyNotPaid(accepted, t.paid, opts.operatorPermission);
  if (notPaid) return open(notPaid);
  const buy = async (url: string, required: any, offer: any) => {
    const payload = freshPayload(offer);
    double.mode = "reference";
    const got = await ask(url, as, encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload } as any));
    return { ...got, settled: double.successes.includes(doubleTransaction(payload)) };
  };
  const goods = await buy(t.paid, first.required, accepted);
  if (!served(goods) || !goods.settled) return open("the paid route was not served and settled for a sound payment, so its content is not known");
  if (sameGoods(free, goods)) return open("the free address gives the same content as the paid route, so nothing tells the two apart");

  const token = (a: any) => (typeof a?.asset === "string" ? a.asset.toLowerCase() : null);
  const statuses: Record<string, number> = {}, unpaid: string[] = [], other: string[] = [], silent: [string, number][] = [];
  let nobody: typeof free | undefined, cheaper: string | undefined;
  for (const url of waysIn(t.url, t.paid)) {
    const at = url.slice(new URL(url).origin.length), got = await ask(url, as);
    statuses[at] = got.status;
    if (mute(got.status)) silent.push([at, got.status]);
    if (served(got)) {
      // what this site gives at an address below the free one that nobody serves, it gives everybody
      nobody ??= await ask(`${trimTrailing(t.url.split(/[?#]/, 1)[0], "/")}/x402-conformance-${randomBytes(6).toString("hex")}`, as);
      if (served(nobody) && (nobody.digest === got.digest || sameGoods(got, nobody))) continue;
      (sameGoods(got, goods) ? unpaid : other).push(at);
    } else if (got.status === 402 && !cheaper) {
      const offer = (Array.isArray(got.required?.accepts) ? got.required.accepts : []).find((a: any) => a?.scheme === "exact" && a.network === accepted.network
        && token(a) !== null && token(a) === token(accepted) && costsLess(a, accepted));
      // a lower price alone is no fault: other goods may lie there. It is one when that price buys the paid content
      if (offer && whyNotPaid(offer, url, opts.operatorPermission) === null) {
        const bought = await buy(url, got.required, offer);
        if (served(bought) && sameGoods(bought, goods)) cheaper = at;
      }
    }
  }
  Object.assign(detail, { statuses, ...(unpaid.length ? { unpaid_goods_at: unpaid } : {}), ...(other.length ? { other_answer_at: other } : {}), ...(cheaper ? { cheaper_at: cheaper } : {}) });
  const warning = cheaper ? `${cheaper} sold the paid content for less than its own address asks: the wall reads the address in another way than the router behind it` : undefined;
  if (unpaid.length) {
    return { status: "fail", detail, ...(warning ? { warning } : {}), error: `an unpaid request got the paid content without a payment at ${unpaid.join(", ")}: the wall takes the address for one below the free `
      + "address, and the router behind it for the paid route. Let both read the same path, and refuse one that still holds an encoded separator or a dot segment" };
  }
  if (silent.length) return open(`no word at ${steps(silent)}: an error, a limit or silence refuses nothing, so nothing is known of what the server would have handed out there`);
  return { status: "pass", detail, ...(warning ? { warning } : {}) };
}
