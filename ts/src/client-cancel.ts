// C24, a client whose caller has cancelled the call signs no payment any more. A seller of the suite's own, on loopback, takes a moment before it answers
// the first request with its 402. In the first call nobody cancels, and the client has to pay, else nothing is graded. In the second the caller cancels while
// that answer is still out, and only then does the 402 come: a payment that arrives now was signed after the cancel. Before a pass the first call is made
// again: a client that has stopped buying at all has refused nothing.
//
// A library's client gets an AbortSignal. A program gets SIGINT, as from Ctrl-C, with all that it started. A cancel that comes after the signature can't
// take it back, so that is not asked. No sentence of the specification speaks of a cancel: it is hardening, a warning, and is asked only of a client whose
// maker says that it can be cancelled. Nothing is verified or settled.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C24 = "C24 client: it signs no payment after its caller has cancelled the call";
export const C24_NO_RULE = "no rule of the pinned specification speaks of a cancelled call: a warning (hardening)";
/** How long the first answer takes, and how long after the end of a cancelled call a payment is still waited for. */
const SLOW_MS = 400, AFTER_MS = 1_000;

/** A client under test: it fetches `url`, pays, and stops when `signal` says so. */
export type CancelClient = (url: string, signal: AbortSignal) => Promise<unknown>;
export interface CancelOptions {
  /** The maker's word that the client can be cancelled (--holds cancel). */
  holdsCancel?: boolean;
  network?: string;
  /** How long one call may take (default 60 s). */
  timeoutMs?: number;
}
export interface CancelResult extends Result { severity: "warning" }

async function call(client: CancelClient, network: string, cancel: boolean, timeoutMs: number) {
  let asked = 0, payments = 0, late = false, ended = "", timer: ReturnType<typeof setTimeout> | undefined;
  const caller = new AbortController();
  const server = http.createServer(async (rq, rs) => {
    if (rq.headers["payment-signature"] !== undefined) {
      payments++;
      rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) }).end(JSON.stringify({ content: "paid content" }));
      return;
    }
    if (++asked === 1) {
      if (cancel) caller.abort(new Error("the caller cancelled the call"));
      await new Promise((ok) => setTimeout(ok, SLOW_MS));
    }
    rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: `http://${rq.headers.host}/slow`, description: "one offer", mimeType: "application/json" }, accepts: [{ scheme: "exact", ...OFFERS[network] }] } as any) }).end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const v = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/slow`, caller.signal), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
    ended = v instanceof Response ? `returned a Response with status ${v.status}` : "returned a value";
  } catch (e) { late = e instanceof ClientTimedOut; ended = `${late ? "timed out" : "rejected"}: ${String((e as Error)?.message ?? e).slice(0, 160)}`; }
  clearTimeout(timer);
  if (cancel) await new Promise((ok) => setTimeout(ok, SLOW_MS + AFTER_MS));   // what goes on behind an error is seen too
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return { asked, payments, late, ended };
}

const res = (status: Status, detail: Record<string, unknown>): CancelResult =>
  ({ check: C24, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: C24_NO_RULE } });

/** C24. Three calls of the client: one that nobody cancels, one that is cancelled before the 402 has come, and before a pass the first one again. */
export async function checkClientCancelled(client: CancelClient, opts: CancelOptions = {}): Promise<CancelResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C24: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  if (!opts.holdsCancel) return res("not_applicable", { network, reason: "nobody said that a call of this client can be cancelled (--holds cancel)" });
  const calm = await call(client, network, false, timeoutMs);
  if (!calm.payments) return res("unsupported", { network, not_cancelled: calm, reason: "the client did not pay after a slow answer that nobody cancelled, so nothing was graded" });
  const r = await call(client, network, true, timeoutMs), seen = { network, not_cancelled: calm, cancelled: r };
  if (r.payments) return res("fail", { ...seen, error: "the client signed a payment after its caller had cancelled the call" });
  if (!r.asked) return res("unsupported", { ...seen, reason: "the second call asked nothing, so there was nothing to cancel" });
  if (r.late) return res("unsupported", { ...seen, reason: `the cancelled call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
  const last = await call(client, network, false, timeoutMs);
  if (!last.payments) return res("unsupported", { ...seen, not_cancelled_again: last, reason: "the client paid nothing after the cancel, and at the end it did not pay when nobody cancelled either: it may have stopped buying at all, and that is no refusal" });
  return res("pass", { ...seen, not_cancelled_again: last });
}
