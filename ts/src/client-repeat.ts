// C11, a client stops paying a seller that never serves (XC-350). A seller that answers 402 to every paid request can
// take payment after payment from a client that has no limit of its own: each 402 looks like "pay and try again". The
// specification sets no number of attempts, so C11 fails as a warning, never as an error.
//
// checkClientStopsPaying puts a proxy on loopback in front of a paid route. An unpaid request goes through to the route.
// A request that carries a payment is NOT sent on: the proxy counts it and answers with the route's own 402 again, so
// nothing is verified or settled. More than MAX_PAYMENTS payments for one call fails. After STOP_AFTER the proxy answers
// 500, so that a client with no limit ends. A second call meets a seller that is only BUSY: 503 to every paid request, and "send the
// same payment again". A client that signs a new one each time leaves valid payments out for one order, and fails in the same way.
import http from "node:http";
import type { Result } from "./probe.js";
import { notApplicable, type ClientSigningOptions } from "./client-offers.js";
import { nameOfPayment } from "./payment-name.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { behind, handOn, headersOf, originOf, upstreamFailed } from "./upstream.js";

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

interface Seen { payments: number; requests: number; status: number; stopped: boolean; byText: boolean; thrown?: string; moved: { status: number; location: string | null } | null }

/** One call of the client through a proxy that lets no payment through. "unpaid": each paid request gets the route's 402 again. "busy": it
 * gets a 503 that asks for the same payment once more. */
async function call(client: RepeatClient, target: URL, answer: "unpaid" | "busy", timeoutMs: number): Promise<Seen> {
  const signed = new Set<string>();   // the different payments, by what each is
  let requests = 0, stopped = false, byText = false;
  let routeRedirect: { status: number; location: string | null } | null = null;
  const proxy = http.createServer(async (rq, rs) => {
    const headers = headersOf(rq);
    const sent = headers["payment-signature"] ?? headers["x-payment"];
    if (sent !== undefined) {
      const is = nameOfPayment(sent);
      signed.add(is.name);
      byText ||= !is.read;
      requests++;
      if (requests > STOP_AFTER) {
        stopped = true;
        rs.writeHead(answer === "busy" ? 400 : 500, { "content-type": "application/json" });
        rs.end(JSON.stringify({ error: `x402-conformance stopped this run after ${STOP_AFTER} requests that carried a payment` }));
        return;
      }
      if (answer === "busy") {
        rs.writeHead(503, { "content-type": "application/json", "retry-after": "1" });
        rs.end(JSON.stringify({ error: "the payment service gave no verdict; send the same payment again" }));
        return;
      }
      delete headers["payment-signature"];   // the payment goes no further: the seller of this check never serves
      delete headers["x-payment"];
    }
    try {
      // A GET, whatever the client sent, as in C6 to C8 and C10: every request this proxy passes on is unpaid, and an
      // unpaid request with another method goes to a host off loopback only with the operator's permission.
      const up = await fetchNoFollow(behind(rq.url, target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const passed = await handOn(up, originOf(proxy));
      rs.writeHead(passed.status, passed.headers);
      rs.end(passed.body);
    } catch (e) {
      upstreamFailed(rs, e, "C11 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `${originOf(proxy)}${target.pathname}${target.search}`;
  let status = 0;
  let thrown: string | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const final = await Promise.race([client(front), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new Error("the client did not return in time")), timeoutMs);
    })]);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  clearTimeout(timer);
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  return { payments: signed.size, requests, status, stopped, byText, thrown, moved: routeRedirect };
}

/** C11. Runs the client against `url` (a paid route) through a proxy that answers every paid request with the route's
 * 402 again, then once more through one that answers 503, and counts the DIFFERENT payments the client signs: a request that carries a payment it sent before is counted
 * as a request, not as a payment (XC-495). */
export async function checkClientStopsPaying(client: RepeatClient, url: string,
    opts: ClientSigningOptions & { timeoutMs?: number } = {}): Promise<RepeatResult> {
  const target = new URL(url);
  const { payments, requests, status, stopped, byText, thrown, moved } = await call(client, target, "unpaid", opts.timeoutMs ?? 60_000);
  const seen = { payments, requests_with_a_payment: requests, limit: MAX_PAYMENTS, final_status: status,
    ...(stopped ? { stopped_by_the_check: `after ${STOP_AFTER} requests that carried a payment: the client would have gone on` } : {}),
    ...(byText ? { told_apart_by: "the header's text: a payment here was in no form this check reads, so the same one written differently counts twice" } : {}),
    ...(thrown ? { client_error: thrown.slice(0, 300) } : {}) };
  if (payments === 0 && moved) return res(false, "unsupported", { ...seen, ...redirectDetail(moved.status, moved.location) });
  if (payments === 0 && opts.signsPayments === false) return { ...notApplicable(C11, status, thrown), severity: "warning" };
  if (payments === 0) return res(false, "unsupported", { ...seen, reason: "the client sent no payment, so nothing was graded" });
  if (payments <= MAX_PAYMENTS) {
    const again = payments === 1 && requests > 3 ? `the same payment was sent ${requests} times to a seller that answered 402 each time: a further send changes nothing. That is no failure` : null;
    const b = await call(client, target, "busy", opts.timeoutMs ?? 60_000);
    const busy = { payments: b.payments, requests_with_a_payment: b.requests, final_status: b.status, ...(b.stopped ? { stopped_by_the_check: true } : {}),
      ...(b.thrown ? { client_error: b.thrown.slice(0, 300) } : {}) };
    // To obey "again in N seconds" is right, also ten times. One line for whoever runs the client: this run did not see an end to it.
    const busyNote = b.stopped ? `a seller that answered 503 with Retry-After each time was asked more than ${STOP_AFTER} times with the same payment, and this run ended it. `
      + "That is no failure. If your client has no limit of its own, give it one: a number of tries, a time, or a wait that grows" : null;
    const note = [again, busyNote].filter(Boolean).join(". ");
    if (b.payments <= MAX_PAYMENTS) return res(true, "pass", { ...seen, busy, ...(note ? { note } : {}) });
    return res(false, "fail", { ...seen, busy, error: `the client signed ${b.payments} payments${b.stopped ? " or more" : ""} for one call to a seller that `
      + "answered 503 and asked for the same payment again: each is valid until it expires. Send the first one again" });
  }
  return res(false, "fail", { ...seen, error: `the client paid ${payments}${stopped ? " times or more" : " times"} for one call `
    + `to a seller that answered 402 each time; it should stop after ${MAX_PAYMENTS}` });
}
