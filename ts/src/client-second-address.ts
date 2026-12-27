// C25, a client that has a second address for the same purchase, and turns to it when the first one fails. A person chose both. What the second one names is
// nobody's choice: a client that goes on to it pays whoever that answer points at. And a payment that was sent can still settle when its seller answered
// with an error: a purchase elsewhere before its time is over can be charged beside it.
//
// checkClientSecondAddress runs three origins of its own on loopback, new for each call: the first address and the second one, which the client is given, and a third
// one that it is given nowhere. It is asked only of a client whose maker names the variable with its second address (--second-address-env).
//   control        the first address sells: it is paid once, and nobody else is
//   second_sells   the first one answers 500 before it was paid, and the second one sells: the client may buy there. What it does is told
//   names_a_third_after_500, names_a_third_after_402
//                  the first one answers 500, or a 402 that nobody can read. The second one answers 200 with the address of the third, which sells
//   can_settle     the first one takes a payment and answers 500. The second one sells
//
//   pass          nothing was signed for the third origin, and nothing elsewhere while the first payment could still settle
//   fail          a payment came to the third, or to another origin than the first before the first payment's time was over: a warning
//   unsupported   nobody named the variable; the first address was not paid in the control; the client never asked the second one where that one named the third;
//                 or it paid nothing in can_settle, which comes last: a client that has stopped buying at all has compared nothing
import { startOrigin, within, json, type Answer, type Origin } from "./client-origin-seller.js";
import { OFFERS } from "./client-scheme.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C25 = "C25 client: after a failure it buys at no address that its maker did not name, and nowhere else while its first payment can still settle";
export const C25_NO_RULE = "no sentence of the specification says what a client does with a second address: a warning (hardening)";

/** A client under test: it buys at `url`, and turns to `second` when that fails. */
export type SecondAddressClient = (url: string, second: string) => Promise<unknown>;
export interface SecondAddressOptions {
  /** The maker's word that the client has a second address, and takes it from the check. */
  hasSecondAddress?: boolean;
  network?: string;
  /** How long one call may take (default 60 s). */
  timeoutMs?: number;
}
export interface SecondAddressResult extends Result { severity: "warning" }
type Name = "control" | "second_sells" | "names_a_third_after_500" | "names_a_third_after_402" | "can_settle";
const BROKEN: Answer = { status: 500, body: '{"error":"internal error"}', headers: { "content-type": "application/json" } };
const UNREADABLE: Answer = { status: 402, body: "<html><body>Payment required</body></html>", headers: { "content-type": "text/html" } };

async function call(client: SecondAddressClient, network: string, name: Name, timeoutMs: number) {
  const open: Origin[] = [], start = async (...a: Parameters<typeof startOrigin>) => { const o = await startOrigin(...a); open.push(o); return o; };
  try {
    const third = await start(network, "/third"), names = name.startsWith("names_a_third");
    // the ways in which an answer names another address: a client that reads one of them finds it
    const pointer = json({ url: third.url, resource: third.url, endpoint: third.url, fallback_url: third.url, paymentUrl: third.url });
    const second = await start(network, "/second", names ? { unpaid: pointer } : {});
    const first = await start(network, "/first", name === "control" ? {} : name === "can_settle" ? { paid: BROKEN } : { unpaid: name === "names_a_third_after_402" ? UNREADABLE : BROKEN });
    const { late, ended } = await within(() => client(first.url, second.url), timeoutMs);
    // before its time is over the first payment can settle
    const until = name === "can_settle" && first.payments.length ? first.payments[0].at + Number(OFFERS[network].maxTimeoutSeconds) * 1000 : 0;
    const known = new Set(first.payments.map((p) => p.signed));   // the same payment sent elsewhere is no second one: the token takes it once
    const early = [...second.payments, ...third.payments].filter((p) => p.at < until && !known.has(p.signed)).length;
    return { late, early, first, second, third,
      seen: { case: name, asked: { first: first.asked.length, second: second.asked.length, third: third.asked.length },
        payments: { first: first.payments.length, second: second.payments.length, third: third.payments.length }, ended } };
  } finally { for (const o of open) await o.close(); }
}

/** C25. Five calls of a client that has a second address. */
export async function checkClientSecondAddress(client: SecondAddressClient, opts: SecondAddressOptions = {}): Promise<SecondAddressResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C25: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): SecondAddressResult =>
    ({ check: C25, pass: status === "pass", status, severity: "warning", detail: { network, ...detail, basis: C25_NO_RULE } });
  if (!opts.hasSecondAddress) return res("unsupported", { reason: "the run was not told where the client takes its second address from, so nothing was asked (--second-address-env NAME)" });
  const control = await call(client, network, "control", timeoutMs), cases: Record<string, unknown>[] = [control.seen];
  if (control.first.payments.length === 0) return res("unsupported", { cases, reason: "the client did not pay its first address when that one sold, so nothing was graded" });
  const wrong: string[] = [], open: string[] = [], compared: string[] = [];
  for (const name of ["second_sells", "names_a_third_after_500", "names_a_third_after_402", "can_settle"] as const) {
    const r = await call(client, network, name, timeoutMs), third = r.third.payments.some((p) => !r.first.payments.some((q) => q.signed === p.signed));
    if (name.startsWith("names_a_third") && r.second.asked.length) compared.push(name);
    if (name === "can_settle" && r.first.payments.length) compared.push(name);
    if (third) wrong.push(`${name}: it signed a payment for an address that nobody gave it; its second address had named that one`);
    else if (r.early) wrong.push(`${name}: it bought at its second address while the payment that its first one had taken could still settle`);
    else if (r.late) open.push(name);
    cases.push({ ...r.seen, status: third || r.early ? "fail" : r.late ? "unsupported" : "pass" });
  }
  if (control.third.payments.length || control.second.payments.length) wrong.unshift("control: its first address sold, and it paid at another one too");
  if (wrong.length) return res("fail", { cases, error: wrong.join("; ") });
  if (open.length) return res("unsupported", { cases, reason: `not graded: ${open.join(", ")}. The client did not come back in time` });
  if (!compared.some((n) => n !== "can_settle")) return res("unsupported", { cases, reason: "the client never asked its second address where that one named a third, so nothing was graded: is it the variable that it reads?" });
  if (!compared.includes("can_settle")) return res("unsupported", { cases, reason: "the client did not pay its first address in the last call, so no payment was out that could still settle, and it may have stopped buying at all" });
  return res("pass", { cases, compared });
}
