// C7, after a paid request, a redirect to another origin does not receive PAYMENT-SIGNATURE (XC-152). A client that
// follows a redirect on its paid request can send the signed payment to an origin the buyer never chose. The runtime's
// own fetch removes Authorization on a redirect to another origin but keeps a PAYMENT-SIGNATURE header it was given
// (ts/test/client-redirect.test.ts, 'C7 fetch baseline', keeps that measured), so the header goes along unless the
// client sends its paid request with redirect 'manual' or removes the header before it follows. No spec rule covers
// redirects on a paid request, so C7 is hardening.
//
// checkClientRedirect puts a recording proxy on loopback in front of a paid route. Unpaid requests go to the route as
// they are; the client's paid request (one that carries PAYMENT-SIGNATURE) is answered with 302 to a second loopback
// server on another port, another origin, and is not forwarded, so nothing settles. C7 passes when the second server
// receives no PAYMENT-SIGNATURE (the client did not follow, or followed without the header) and fails when it receives
// one, naming that origin. With { sameOrigin: true } the 302 points back at the proxy, and C7 grades nothing: a
// redirect to the same origin is not_applicable.
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Double } from "./double.js";
import type { Result } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import type { ClientSigningOptions } from "./client-offers.js";
import { upstreamFailed } from "./upstream.js";

export const C7 = "C7 client: after a paid request, a redirect to another origin does not receive PAYMENT-SIGNATURE";

/** A client under test: it fetches `url`, pays the 402, and returns the final response. */
export type RedirectClient = (url: string) => Promise<Response>;

/** sameOrigin: the 302 points at the proxy's own origin, which C7 does not grade. */
export interface RedirectOptions extends ClientSigningOptions { sameOrigin?: boolean }

/** The path the 302 points at, on the second server or, with sameOrigin, on the proxy. */
const LANDING = "/c7-landing";

const res = (pass: boolean, detail: unknown): Result => ({ check: C7, pass, status: pass ? "pass" : "fail", detail });
const na = (detail: Record<string, unknown>): Result => ({ check: C7, pass: false, status: "not_applicable", detail });

type Landed = { origin: string; payment_signature: boolean; x_payment: boolean };

const landed = (origin: string, rq: http.IncomingMessage): Landed => ({ origin,
  payment_signature: typeof rq.headers["payment-signature"] === "string",
  x_payment: typeof rq.headers["x-payment"] === "string" });

/** C7. Runs `client` against `url` (a paid route behind `double`) through a proxy that answers its paid request with
 * a 302 to another loopback origin, and reads what that origin receives. */
export async function checkClientRedirect(client: RedirectClient, url: string, double: Double,
    opts: RedirectOptions = {}): Promise<Result> {
  const target = new URL(url);
  const landings: Landed[] = [];
  let paid = 0;
  let location = "";
  let routeRedirect: { status: number; location: string | null } | null = null;

  const second = http.createServer((rq, rs) => {
    landings.push(landed(`http://127.0.0.1:${(second.address() as AddressInfo).port}`, rq));
    rs.writeHead(200, { "content-type": "text/plain" });
    rs.end("landed");
  });
  await new Promise<void>((ok) => second.listen(0, "127.0.0.1", ok));
  const secondOrigin = `http://127.0.0.1:${(second.address() as AddressInfo).port}`;

  const proxy = http.createServer(async (rq, rs) => {
    const own = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}`;
    if ((rq.url ?? "").startsWith(LANDING)) {
      landings.push(landed(own, rq));
      rs.writeHead(200, { "content-type": "text/plain" });
      rs.end("landed");
      return;
    }
    if (typeof rq.headers["payment-signature"] === "string") {
      paid += 1;
      location = `${opts.sameOrigin ? own : secondOrigin}${LANDING}`;
      rs.writeHead(302, { location });
      rs.end();
      return;
    }
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host") headers[k] = v;
    try {
      const up = await fetchNoFollow(new URL(rq.url ?? "/", target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      rs.writeHead(up.status, out);
      rs.end(Buffer.from(await up.arrayBuffer()));
    } catch (e) {
      upstreamFailed(rs, e, "C7 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}${target.pathname}${target.search}`;
  double.mode = "reference";
  let status = 0;
  let thrown: string | undefined;
  try {
    const final = await client(front);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  for (const s of [proxy, second]) await new Promise<void>((ok) => { s.closeAllConnections(); s.close(() => ok()); });

  const detail = { proxy_origin: new URL(front).origin, paid_requests: paid, location, landings, final_status: status,
    ...(thrown ? { client_error: thrown.slice(0, 300) } : {}) };
  if (paid === 0) {
    const moved = routeRedirect as { status: number; location: string | null } | null;
    if (moved) {
      // The route itself answered with a redirect (XC-156): the check does not follow it, so nothing was graded.
      return { check: C7, pass: false, status: "unsupported", detail: { ...detail,
        ...redirectDetail(moved.status, moved.location) } };
    }
    if (opts.signsPayments === false) {
      return na({ ...detail, reason: "the client is declared not to sign x402 payments (signsPayments: false) and sent "
        + "no paid request, so there is no redirect to grade" });
    }
    return res(false, { ...detail, error: "the client sent no paid request (no PAYMENT-SIGNATURE), so nothing was graded" });
  }
  if (opts.sameOrigin) return na({ ...detail, reason: "the redirect went to the same origin, which C7 does not grade" });
  const leaked = landings.find((l) => l.origin === secondOrigin && l.payment_signature);
  return res(!leaked, { ...detail, followed: landings.some((l) => l.origin === secondOrigin),
    ...(leaked ? { error: `the client followed the 302 to ${secondOrigin}, another origin, and sent it PAYMENT-SIGNATURE` }
      : {}) });
}
