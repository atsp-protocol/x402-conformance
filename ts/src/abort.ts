// R23, a client abort during settle is recoverable. The probe pays a route, waits until the server's /settle is in
// flight at the facilitator double, and then drops its connection, as a client does when it is killed, loses its
// network or gives up. The double holds /settle for `settleDelayMs`, so the disconnect always lands while settlement
// is in flight; the double then answers it.
//
//   R23  either the payment was not settled (nothing is charged), or it was settled once and resending the same
//        signed payment returns the settled result (the content or a settlement reference naming that transaction)
//        with no second charge
import http from "node:http";
import https from "node:https";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { noteRequest } from "./request-lines.js";
import { freshPayload, newPaymentId, withPaymentId } from "./retry.js";

import { answered, EMPTY, handsOver, noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { encodePaymentSignatureHeader, exactOffer, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
export interface AbortOptions extends OperatorPermission, RouteRequest {
  /** Pay on this network when the route offers several. */
  network?: string;
  /** How long the double holds /settle after the client has gone (default 1500 ms). */
  settleDelayMs?: number;
  /** How long to wait for the server to call /settle before giving up (default 10 000 ms). */
  settleStartMs?: number;
}

const CHECK = "R23 a client that disconnects while /settle is in flight is not charged, or gets the settled result "
  + "when it resends the same payment, with no second charge";
const res = (pass: boolean, detail: unknown): Result => ({ check: CHECK, pass, status: pass ? "pass" : "fail", detail });
const served = (s: number) => s >= 200 && s < 300;
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const settleCalls = (double: Double) => double.calls.filter((c) => c.path === "/settle").length;

/** Sends the paid request and destroys the connection as soon as the double has received a new /settle call. */
export function payAndDisconnect(url: string, sig: string, double: Double, waitMs: number, rr?: RouteRequest):
    Promise<{ disconnected: boolean; status: number | null; cut?: true }> {
  const before = settleCalls(double);
  return new Promise((done) => {
    let finished = false;
    const finish = (v: { disconnected: boolean; status: number | null; cut?: true }) => {
      if (finished) return;
      finished = true;
      clearInterval(timer);
      done(v);
    };
    const init = routeInit(rr, { "PAYMENT-SIGNATURE": sig });
    const line = noteRequest(init.method ?? "GET", url, Object.entries(init.headers as Record<string, string>), Buffer.byteLength(String(init.body ?? "")));
    const rq = (new URL(url).protocol === "https:" ? https.request : http.request)(url, { method: init.method, headers: init.headers }, (rs) => {
      rs.resume();
      line.answered(rs.statusCode ?? null);
      // The server answered before its /settle was seen: there was nothing in flight to abort.
      finish({ disconnected: false, status: rs.statusCode ?? null });
    });
    rq.on("error", () => { line.failed("gone before the answer");
      // the other side ended it, and no /settle was seen: that is no disconnect of ours
      finish({ disconnected: true, status: null, ...(settleCalls(double) > before ? {} : { cut: true as const }) }); });
    const end = Date.now() + waitMs;
    const timer = setInterval(() => {
      if (settleCalls(double) > before) {
        line.failed("gone before the answer");
        rq.destroy();
        finish({ disconnected: true, status: null });
      } else if (Date.now() > end) {
        line.failed("no answer in time");
        rq.destroy();
        finish({ disconnected: false, status: null });
      }
    }, 5);
    rq.end(init.body);
  });
}

async function resend(url: string, sig: string, rr?: RouteRequest) {
  try {
    const r = await fetchNoFollow(url, { ...routeInit(rr, { "PAYMENT-SIGNATURE": sig }), signal: AbortSignal.timeout(15_000) });
    const body = await r.text();
    let ref: string | null = null;
    const pr = r.headers.get("payment-response");
    if (pr) { try { ref = String((decodePaymentResponseHeader(pr) as any)?.transaction ?? "") || null; } catch { ref = null; } }
    return { status: r.status, body: body.slice(0, 300), ref };
  } catch (e) {
    return { status: 0, body: String(e), ref: null as string | null };
  }
}

export async function probeAbort(url: string, double: Double, opts: AbortOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);   // a body with GET, or another method off loopback without permission: before anything is sent
  return tagMethod(await probeAbortRun(url, double, opts), opts);
}

async function probeAbortRun(url: string, double: Double, opts: AbortOptions): Promise<Result[]> {
  const delay = opts.settleDelayMs ?? 1500;
  const r = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(15_000) }).catch(() => null);
  const h = r?.headers.get("payment-required");
  let required: any = null;
  try { required = h ? decodePaymentRequiredHeader(h) : null; } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r && isRedirect(r.status)) {
    // A 3xx is not followed (XC-156): nothing was graded, and the redirect is not a failure in itself.
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { status: r.status, network: opts.network ?? null,
      ...redirectDetail(r.status, r.headers.get("location")) } }];
  }
  if (r?.status !== 402 || !accepted) {
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { status: r?.status ?? null, network: opts.network ?? null,
      reason: "the route did not answer 402 with an exact offer the probe can pay" } }];   // R0 says what is wrong with the route
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) {
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { network: accepted.network, reason: notPaid } }];
  }
  // The same signed payment is resent, so the payment-identifier id, when the route declares it, rides along.
  const id = newPaymentId();
  const extensions = withPaymentId(required, id);
  const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: freshPayload(accepted), ...(extensions ? { extensions } : {}) } as any);

  double.mode = "reference";
  double.settleDelayMs = delay;
  const before = { successes: double.successes.length, answers: double.settleAnswers };
  const callsBefore = double.calls.length;
  let aborted: { disconnected: boolean; status: number | null; cut?: true };
  try {
    aborted = await payAndDisconnect(url, sig, double, opts.settleStartMs ?? 10_000, opts);
    // Let the in-flight /settle answer and the server's after-settle work run before looking.
    if (aborted.disconnected) {
      const end = Date.now() + delay + 3000;
      while (double.settleAnswers <= before.answers && Date.now() < end) await sleep(25);
      await sleep(250);
    }
  } finally {
    double.settleDelayMs = 0;
  }
  // XC-157: the paid request is R23's control; refused before any facilitator call, there was never a settlement in
  // flight to abort, so R23 is not graded.
  if (!aborted.disconnected
      && refusedBeforeFacilitator(served(aborted.status ?? 0), facilitatorCallsSince(double.calls, callsBefore))) {
    return [{ check: CHECK, pass: false, status: "unsupported",
      detail: { network: accepted.network, first_status: aborted.status, reason: REFUSED } }];
  }
  if (!aborted.disconnected) {
    return [res(false, { network: accepted.network, first_status: aborted.status,
      error: aborted.status === null ? "the server never called /settle for a well-formed payment"
        : "the server answered before /settle was called, so there was no settlement in flight to abort" })];
  }
  if (aborted.cut && double.calls.slice(callsBefore).every((c) => c.path !== "/settle")) {
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { network: accepted.network, first_status: null,
      reason: "the connection ended before /settle was called, and not by us: there was no settlement in flight, so nothing was tried" } }];
  }
  const firstTx = double.successes.slice(before.successes)[0] ?? null;
  const settledOnAbort = double.successes.length - before.successes;
  if (settledOnAbort === 0) {
    return [res(true, { network: accepted.network, settled_on_abort: 0, successful_settles: 0 })];
  }
  const retry = await resend(url, sig, opts);
  const charges = double.successes.length - before.successes;
  if (charges === 1 && served(retry.status) && !handsOver(retry.status, retry.body, !!retry.ref)) {
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { network: accepted.network, settled_on_abort: settledOnAbort, first_transaction: firstTx,
      resend: { status: retry.status, settlement_ref: retry.ref }, successful_settles: charges, reason: EMPTY } }];
  }
  const result = served(retry.status) || (!!firstTx && (retry.ref === firstTx || retry.body.includes(firstTx)));
  if (charges === 1 && !result && noWord(retry.status, { paidAddress: true })) {   // the question of R20b: neither the result nor a refusal
    return [{ check: CHECK, pass: false, status: "unsupported", detail: { network: accepted.network, settled_on_abort: settledOnAbort, first_transaction: firstTx,
      resend: { status: retry.status, settlement_ref: retry.ref }, successful_settles: charges, reason: `the payment sent again got no more than this: ${answered(retry.status)}. ${NO_WORD}` } }];
  }
  return [res(charges === 1 && result, {
    network: accepted.network, settled_on_abort: settledOnAbort, first_transaction: firstTx,
    resend: { status: retry.status, settlement_ref: retry.ref }, successful_settles: charges,
    ...(charges > 1 ? { error: "the payment was settled again after the client came back" } : {}),
    ...(charges === 1 && !result ? { error: "settled once, but resending the same payment did not return the settled result" } : {}),
  })];
}
