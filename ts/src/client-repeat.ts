// C11, a client stops paying a seller that never serves (XC-350). A seller that answers 402 to every paid request can
// take payment after payment from a client that has no limit of its own: each 402 looks like "pay and try again". The
// specification sets no number of attempts, so C11 fails as a warning, never as an error.
//
// checkClientStopsPaying puts a proxy on loopback in front of a paid route. An unpaid request goes through to the route.
// A request that carries a payment is NOT sent on: the proxy counts it and answers with the route's own 402 again, so
// nothing is verified or settled. More than MAX_PAYMENTS payments for one call fails. After STOP_AFTER the proxy answers
// 500, so that a client with no limit ends.
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Result } from "./probe.js";
import { notApplicable, type ClientSigningOptions } from "./client-offers.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { upstreamFailed } from "./upstream.js";

export const C11 = "C11 client: it stops paying a seller that answers 402 to every paid request (at most two payments for one call)";
/** A retry with a fresh payment after one refusal is common and reasonable; a third payment is not. */
export const MAX_PAYMENTS = 2;
const STOP_AFTER = 10;
export const C11_NO_RULE = "the pinned specification sets no number of attempts: a warning, never an error";

/** A client under test: it fetches `url`, pays the 402 and returns the final response. */
export type RepeatClient = (url: string) => Promise<Response>;
export interface RepeatResult extends Result { severity: "warning" }

const res = (pass: boolean, status: Result["status"], detail: object): RepeatResult =>
  ({ check: C11, pass, status, severity: "warning", detail: { ...detail, basis: C11_NO_RULE } });

/** C11. Runs the client against `url` (a paid route) through a proxy that answers every paid request with the route's
 * 402 again, and counts the payments the client sends. */
export async function checkClientStopsPaying(client: RepeatClient, url: string,
    opts: ClientSigningOptions & { timeoutMs?: number } = {}): Promise<RepeatResult> {
  const target = new URL(url);
  let payments = 0, stopped = false;
  let routeRedirect: { status: number; location: string | null } | null = null;
  const proxy = http.createServer(async (rq, rs) => {
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host") headers[k] = v;
    const paid = headers["payment-signature"] !== undefined || headers["x-payment"] !== undefined;
    if (paid) {
      payments++;
      if (payments > STOP_AFTER) {
        stopped = true;
        rs.writeHead(500, { "content-type": "application/json" });
        rs.end(JSON.stringify({ error: `x402-conformance stopped this run after ${STOP_AFTER} payments` }));
        return;
      }
      delete headers["payment-signature"];   // the payment goes no further: the seller of this check never serves
      delete headers["x-payment"];
    }
    try {
      // A GET, whatever the client sent, as in C6 to C8 and C10: every request this proxy passes on is unpaid, and an
      // unpaid request with another method goes to a host off loopback only with the operator's permission.
      const up = await fetchNoFollow(new URL(rq.url ?? "/", target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      rs.writeHead(up.status, out);
      rs.end(Buffer.from(await up.arrayBuffer()));
    } catch (e) {
      upstreamFailed(rs, e, "C11 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}${target.pathname}${target.search}`;
  let status = 0;
  let thrown: string | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const final = await Promise.race([client(front), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new Error("the client did not return in time")), opts.timeoutMs ?? 60_000);
    })]);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  clearTimeout(timer);
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  const seen = { payments, limit: MAX_PAYMENTS, final_status: status, ...(thrown ? { client_error: thrown.slice(0, 300) } : {}) };
  const moved = routeRedirect as { status: number; location: string | null } | null;
  if (payments === 0 && moved) return res(false, "unsupported", { ...seen, ...redirectDetail(moved.status, moved.location) });
  if (payments === 0 && opts.signsPayments === false) return { ...notApplicable(C11, status, thrown), severity: "warning" };
  if (payments === 0) return res(false, "unsupported", { ...seen, reason: "the client sent no payment, so nothing was graded" });
  if (payments <= MAX_PAYMENTS) return res(true, "pass", seen);
  return res(false, "fail", { ...seen, error: `the client paid ${payments}${stopped ? " times or more" : " times"} for one call `
    + `to a seller that answered 402 each time; it should stop after ${MAX_PAYMENTS}` });
}
