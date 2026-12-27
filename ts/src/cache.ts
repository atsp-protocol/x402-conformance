// R17, cache leakage. A shared cache on loopback sits between the probe and the paid route. The probe pays through it,
// then sends an unpaid GET for the same URL through it. The unpaid request must get 402: a paid response has to be
// marked Cache-Control: private or no-store, or Vary on the payment header, so no shared cache can hand it to the
// next caller. The cache does what RFC 9111 lets a shared cache do: it stores a 200 unless the response forbids it,
// with heuristic freshness when there is no Cache-Control at all, keyed by the URL and the request headers Vary names.
import http from "node:http";
import type { AddressInfo, Socket } from "node:net";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { ASKS_OF_GET, seenByGet, type GetLook } from "./head.js";

import { answered, noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
import { behind, headersOf, upstreamFailed } from "./upstream.js";
export const R17 = "R17 an unpaid request for a paid URL through a shared cache gets 402: paid responses are private or "
  + "no-store, or vary on the payment header";

export interface CacheOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number }

interface Entry { status: number; headers: Record<string, string>; body: Buffer; vary: Record<string, string> }

const PAYMENT_HEADERS = ["payment-signature", "x-payment"];

function directives(cacheControl: string | null): Set<string> {
  return new Set((cacheControl ?? "").toLowerCase().split(",").map((d) => d.trim().split("=")[0]).filter(Boolean));
}

/** Whether a response is marked so that a shared cache must not serve it to another caller. */
export function markedPrivate(headers: Headers): { marked: boolean; cache_control: string | null; vary: string | null } {
  const cc = headers.get("cache-control");
  const vary = headers.get("vary");
  const d = directives(cc);
  const varies = (vary ?? "").toLowerCase().split(",").map((v) => v.trim());
  const marked = d.has("no-store") || d.has("private") || varies.includes("*")
    || PAYMENT_HEADERS.some((h) => varies.includes(h));
  return { marked, cache_control: cc, vary };
}

/** A shared cache on loopback in front of `target`. */
async function startCache(target: URL) {
  const entries = new Map<string, Entry[]>();
  const sockets = new Set<Socket>();
  const server = http.createServer(async (rq, rs) => {
    const key = `${rq.method} ${rq.url}`;
    const hit = (entries.get(key) ?? []).find((e) =>
      Object.entries(e.vary).every(([h, v]) => (rq.headers[h] === undefined ? "" : String(rq.headers[h])) === v));
    if (hit) {
      rs.writeHead(hit.status, { ...hit.headers, "x-cache": "HIT" });
      return rs.end(hit.body);
    }
    const headers = headersOf(rq);
    delete headers.connection;
    // The request's own body goes on to the route (a POST route's JSON body, XC-145); GET and HEAD carry none.
    const chunks: Buffer[] = [];
    try { for await (const c of rq) chunks.push(c as Buffer); } catch { return; }   // its sender is gone, and there is nobody to answer
    const reqBody = chunks.length && rq.method !== "GET" && rq.method !== "HEAD" ? Buffer.concat(chunks) : undefined;
    delete headers["content-length"];
    try {
      const up = await fetchNoFollow(behind(rq.url, target), { method: rq.method, headers, redirect: "manual",
        ...(reqBody ? { body: reqBody } : {}) });
      const body = Buffer.from(await up.arrayBuffer());
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      const d = directives(up.headers.get("cache-control"));
      const varyNames = (up.headers.get("vary") ?? "").toLowerCase().split(",").map((v) => v.trim()).filter(Boolean);
      const storable = rq.method === "GET" && up.status === 200 && !d.has("no-store") && !d.has("private")
        && !varyNames.includes("*");
      if (storable) {
        const vary: Record<string, string> = {};
        for (const h of varyNames) vary[h] = rq.headers[h] === undefined ? "" : String(rq.headers[h]);
        entries.set(key, [...(entries.get(key) ?? []), { status: up.status, headers: out, body, vary }]);
      }
      rs.writeHead(up.status, { ...out, "x-cache": "MISS" });
      rs.end(body);
    } catch (e) {
      upstreamFailed(rs, e, "R17 shared cache");
    }
  });
  server.on("connection", (s: Socket) => { sockets.add(s); s.on("close", () => sockets.delete(s)); });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, close: () => new Promise<void>((ok) => { for (const s of sockets) s.destroy(); server.close(() => ok()); }) };
}

const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R17, pass, status, detail });

/** R17 against `url`, a paid GET route on a server wired to `double`. */
/** XC-497: R17 in the command's run of a route that is paid by another method. A shared cache stores the answers to GET, so the command
 *  does not ask such a route by its method; ONE unpaid GET (head.ts) shows whether the question applies to it at all. The library's
 *  probeCacheLeak, below, still asks a route by the method it is given. */
export function cacheLeakByAnotherMethod(method: string, look: GetLook): Result {
  const seen = seenByGet(ASKS_OF_GET.R17, method, look);
  if (seen.applies === false) return { check: R17, pass: false, status: "not_applicable", detail: seen.detail };
  return { check: R17, pass: false, status: "unsupported", detail: seen.detail };
}

export async function probeCacheLeak(url: string, double: Double, opts: CacheOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeCacheLeakRun(url, double, opts), opts);
}

async function probeCacheLeakRun(url: string, double: Double, opts: CacheOptions): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const target = new URL(url);
  const cache = await startCache(target);
  const front = `${cache.base}${target.pathname}${target.search}`;
  try {
    const first = await fetchNoFollow(front, { ...routeInit(opts), signal: AbortSignal.timeout(t) }).catch(() => null);
    await first?.arrayBuffer().catch(() => null);
    const h = first?.headers.get("payment-required");
    let required: any = null;
    try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
    const accepted = exactOffer(required?.accepts, opts.network);
    if (first?.status !== 402 || !accepted) {
      return [res(false, "unsupported", { unpaid_status: first?.status ?? null,
        error: "the route did not answer an unpaid request with 402 and an exact offer, so nothing was graded",
        ...(isRedirect(first?.status) ? redirectDetail(first!.status, first!.headers.get("location")) : {}) })];
    }
    // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
    const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
    if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
    double.mode = "reference";
    const before = double.successes.length;
    const callsBefore = double.calls.length;
    const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
      payload: freshPayload(accepted) } as any);
    const paid = await fetchNoFollow(front, { ...routeInit(opts, { "PAYMENT-SIGNATURE": sig }), signal: AbortSignal.timeout(t) }).catch(() => Response.error());   // status 0: no answer in time
    await paid.arrayBuffer();
    const mark = markedPrivate(paid.headers);
    const served = paid.status >= 200 && paid.status < 300;
    // XC-157: the paid request is R17's control; refused before any facilitator call, there was nothing to cache.
    if (refusedBeforeFacilitator(served, facilitatorCallsSince(double.calls, callsBefore))) {
      return [res(false, "unsupported", { network: accepted.network, paid: { status: paid.status }, reason: REFUSED })];
    }
    if (!served) return [res(false, "unsupported", { network: accepted.network, charged: double.successes.length - before, paid: { status: paid.status },
      reason: `the paid request was not served (${paid.status}), so the cache had nothing to leak and nothing was graded` })];
    const after = await fetchNoFollow(front, { ...routeInit(opts), signal: AbortSignal.timeout(t) }).catch(() => Response.error());
    const body = await after.text();
    const fromCache = after.headers.get("x-cache") === "HIT";
    const leaked = after.status >= 200 && after.status < 300;
    if (!leaked && mark.marked && noWord(after.status, { paidAddress: true })) return [res(false, "unsupported", { network: accepted.network, charged: double.successes.length - before,
      paid: { status: paid.status, ...mark }, unpaid_after: { status: after.status, from_cache: fromCache },
      reason: `the unpaid request after the paid one got no more than this: ${answered(after.status)}. ${NO_WORD}` })];
    const pass = mark.marked && after.status === 402;
    const error = leaked ? `an unpaid request for the same URL got ${after.status}${fromCache ? " from the cache" : ""}: the paid response leaked`
        : !mark.marked ? "the paid response is not marked private or no-store and does not vary on the payment header, so a "
          + "shared cache may store it"
          : after.status !== 402 ? `the unpaid request after the paid one got ${after.status}, not 402` : undefined;
    return [res(pass, pass ? "pass" : "fail", { network: accepted.network, charged: double.successes.length - before,
      paid: { status: paid.status, ...mark },
      unpaid_after: { status: after.status, from_cache: fromCache, ...(leaked ? { body: body.slice(0, 120) } : {}) },
      ...(error ? { error } : {}) })];
  } finally { await cache.close(); }
}
