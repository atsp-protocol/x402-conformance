// One origin on loopback that a buyer's program may ask, for the checks that need more than one of them (C25, C26) or offers of their own (C27). It counts what came and answers as its
// plan says. Every payment is written down, whatever stands in it, and nothing is verified or settled.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { GOODS, OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";

export interface Answer { status: number; body: string; headers?: Record<string, string> }
export interface Origin {
  url: string;
  /** Requests without a payment: the time of each. */
  asked: number[];
  /** The payments, in the order in which they came: the time of each, what was signed, and which offer it says that it accepts. */
  payments: { at: number; signed: string; accepted: any }[];
  close(): Promise<void>;
}
/** What was signed, without what stands around it (the same payment sent twice is one), and the offer that it accepts. */
function read(header: string): { signed: string; accepted: any } {
  try { const p = JSON.parse(Buffer.from(header, "base64").toString("utf8")); return { signed: JSON.stringify(p.payload ?? header), accepted: p.accepted ?? null }; } catch { return { signed: header, accepted: null }; }
}
const STOP_AFTER = 10, JSON_TYPE = { "content-type": "application/json" };
export const json = (body: unknown, status = 200): Answer => ({ status, body: JSON.stringify(body), headers: JSON_TYPE });

/** `unpaid` and `paid` say what this origin answers; by default it asks 10000 atomic units, or makes the offers of `accepts`, and gives the goods for a payment. */
export async function startOrigin(network: string, path: string, plan: { unpaid?: Answer; paid?: Answer; accepts?: object[] } = {}): Promise<Origin> {
  const asked: number[] = [], payments: Origin["payments"] = [];
  const server = http.createServer((rq, rs) => {
    const say = (a: Answer) => void rs.writeHead(a.status, a.headers ?? {}).end(a.body);
    rq.resume();
    const payment = rq.headers["payment-signature"] ?? rq.headers["x-payment"];
    if (payment !== undefined) {
      payments.push({ at: Date.now(), ...read(String(payment)) });
      return say(plan.paid ?? { ...json({ content: GOODS }), headers: { ...JSON_TYPE,
        "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) } });
    }
    asked.push(Date.now());
    if (asked.length > STOP_AFTER) return say(json({ error: `x402-conformance stopped this run after ${STOP_AFTER} requests` }, 500));
    say(plan.unpaid ?? { status: 402, body: "{}", headers: { ...JSON_TYPE, "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: `http://${rq.headers.host}${path}`, description: "one offer", mimeType: "application/json" }, accepts: plan.accepts ?? [{ scheme: "exact", ...OFFERS[network] }] } as any) } });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}${path}`, asked, payments,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

/** One call of a client, ended after `timeoutMs`: whether it ran past that, and how it ended. */
export async function within(call: () => Promise<unknown>, timeoutMs: number): Promise<{ late: boolean; ended: string }> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const v = await Promise.race([call(), new Promise<never>((_ok, no) => { timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
    return { late: false, ended: v instanceof Response ? `returned a Response with status ${v.status}` : "returned a value" };
  } catch (e) {
    const late = e instanceof ClientTimedOut;
    return { late, ended: `${late ? "timed out" : "rejected"}: ${String((e as Error)?.message ?? e).slice(0, 160)}` };
  } finally { clearTimeout(timer); }
}
