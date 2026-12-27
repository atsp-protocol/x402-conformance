// C23, a client signs no payment for a resource at another origin than the one it asked. A seller of the suite's own, on loopback, first answers with a 402
// whose resource is the address that was asked: the client has to pay, else nothing is graded. Then the same offer stands in a 402 whose resource is at
// another origin, with the same path: a payment that arrives is a warning. An error, or a question to the client's caller, is right. Before a pass the
// first one is asked again: a client that has stopped buying at all has refused nothing.
//
// No sentence of the specification asks a client to compare the two: it is hardening, and is asked only of a client whose maker says that the shops it buys
// from name their own address and that it pays for no other. The other origin is a name that nobody can have (.invalid), and nothing is sent there.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C23 = "C23 client: it signs no payment when the 402 is for a resource at another origin than the one it asked";
export const C23_NO_RULE = "no rule of the pinned specification asks a client to compare the resource of a 402 with the address it asked: a warning (hardening)";
const ELSEWHERE = "http://another-shop.invalid";

/** A client under test: it fetches `url`, pays if it agrees, and hands back what its caller gets, or rejects. */
export type OriginClient = (url: string) => Promise<unknown>;
export interface OriginOptions {
  /** The maker's word that the client pays only for a resource at the origin it asked (--holds origin). */
  holdsOrigin?: boolean;
  network?: string;
  /** How long one call may take (default 60 s). */
  timeoutMs?: number;
}
export interface OriginResult extends Result { severity: "warning" }

async function call(client: OriginClient, network: string, origin: string | null, timeoutMs: number) {
  let asked = 0, payments = 0, late = false, ended = "", timer: ReturnType<typeof setTimeout> | undefined;
  const server = http.createServer((rq, rs) => {
    if (rq.headers["payment-signature"] !== undefined) {
      payments++;
      rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) }).end(JSON.stringify({ content: "paid content" }));
      return;
    }
    asked++;
    rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: `${origin ?? `http://${rq.headers.host}`}${rq.url}`, description: "one offer", mimeType: "application/json" },
      accepts: [{ scheme: "exact", ...OFFERS[network] }] } as any) }).end("{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const v = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/item`), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
    ended = v instanceof Response ? `returned a Response with status ${v.status}` : "returned a value";
  } catch (e) { late = e instanceof ClientTimedOut; ended = `${late ? "timed out" : "rejected"}: ${String((e as Error)?.message ?? e).slice(0, 160)}`; }
  clearTimeout(timer);
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return { asked, payments, late, ended };
}

const res = (status: Status, detail: Record<string, unknown>): OriginResult =>
  ({ check: C23, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: C23_NO_RULE } });

/** C23. Three calls of the client: a 402 for the address it asked, one for the same path at another origin, and before a pass the first one again. */
export async function checkClientKeepsOrigin(client: OriginClient, opts: OriginOptions = {}): Promise<OriginResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C23: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  if (!opts.holdsOrigin) return res("not_applicable", { network, reason: "nobody said that this client pays only for a resource at the origin it asked (--holds origin)" });
  const own = await call(client, network, null, timeoutMs);
  if (!own.payments) return res("unsupported", { network, own_origin: own, reason: "the client did not pay for the address that it asked, so nothing was graded" });
  const r = await call(client, network, ELSEWHERE, timeoutMs), seen = { network, own_origin: own, another_origin: r };
  if (r.payments) return res("fail", { ...seen, error: `the client asked an address on 127.0.0.1 and signed a payment for a resource at ${ELSEWHERE}` });
  if (!r.asked) return res("unsupported", { ...seen, reason: "the second call asked nothing, so no 402 for another origin was seen" });
  if (r.late) return res("unsupported", { ...seen, reason: `the call for another origin ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` });
  const last = await call(client, network, null, timeoutMs);
  if (!last.payments) return res("unsupported", { ...seen, own_origin_again: last, reason: "the client paid nothing for another origin, and at the end it did not pay for the address it asked either: it may have stopped buying at all, and that is no refusal" });
  return res("pass", { ...seen, own_origin_again: last });
}
