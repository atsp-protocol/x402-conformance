// Three warnings about what a seller's server says: to its payment service, and to its buyer. None of them is about money that went astray.
//
//   R46  /verify and /settle are asked in the form of version 2: `x402Version` beside the payment, and the requirements with `amount`. A server
//        that sends version 1's names works with a forgiving service and not with a strict one.
//   R47  a settlement that is plainly refused (its reason says that the payer has no money) is told as a refusal. A server that
//        calls it uncertain leaves a buyer who was never charged waiting for good, without the reason. The REASON says so; an
//        empty `transaction` alone proves nothing. So no other reason is graded here.
//   R48  the payee of an offer stays the same between unpaid requests. Some sellers have an address for each invoice, on purpose: so this is a
//        question to the seller, who knows which it is.
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import type { Double, Mode } from "./double.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R46 = "R46 /verify and /settle are asked in the form of version 2: x402Version beside the payment, and amount in the requirements (warning)";
export const R47 = "R47 a settlement that is plainly refused is told to the buyer as a refusal, not as uncertain (warning)";
export const R48 = "R48 the payee of an offer is the same from one unpaid request to the next (warning)";
const BASIS: Record<string, string> = {
  [R46]: "V2 7.1 and 7.2 show the body of both requests, and no sentence says what a service does with another form: a warning",
  [R47]: "V2 5.3.2: a failed settlement has `transaction` \"\" and its reason; no sentence names the status a buyer gets: a warning",
  [R48]: "no sentence asks for a payee that stays; an address for each invoice is allowed: a warning",
};
/** The reason that a refusal of R47 carries: the payer has no money, so nothing was sent and nothing can be. */
export const PLAIN_REASON = "insufficient_funds";
/** Answers that say "not settled yet, or not known": what R47 asks a plain refusal not to be. */
const OPEN_ENDED = new Set([202, 409, 425, 429]);
const LOOKS = 3;   // R48: unpaid requests

export interface ToldPlainlyResult extends Result { severity: "warning" }
export interface ToldPlainlyOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number }
interface Answer { status: number; required: any; reason: string | null; location: string | null }

/** Runs R46, R47 and R48 on `url`, a paid route of a server wired to `double`. */
export async function probeToldPlainly(url: string, double: Double, opts: ToldPlainlyOptions = {}): Promise<ToldPlainlyResult[]> {
  refuseRoute(url, opts);
  const say = (check: string, status: Result["status"], detail: Record<string, unknown>) => tagMethod(
    [{ check, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: BASIS[check] } } as Result], opts)[0] as ToldPlainlyResult;
  const all = (detail: Record<string, unknown>) => [R46, R47, R48].map((c) => say(c, "unsupported", detail));
  const ask = async (headers?: Record<string, string>): Promise<Answer> => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, headers), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const text = (await r.text()).slice(0, 65536);
      const read = (f: (h: string) => any, name: string) => { try { return f(r.headers.get(name) ?? ""); } catch { return null; } };
      const required = read(decodePaymentRequiredHeader, "payment-required");
      const told = [read(decodePaymentResponseHeader, "payment-response")?.errorReason, required?.error, text].some((t) => typeof t === "string" && t.includes(PLAIN_REASON));
      return { status: r.status, required, reason: told ? PLAIN_REASON : null, location: r.headers.get("location") };
    } catch { return { status: 0, required: null, reason: null, location: null }; }
  };
  double.mode = "reference";
  const looks: Answer[] = [];
  for (let i = 0; i < LOOKS; i++) looks.push(await ask());
  const first = looks[0], accepted = exactOffer(first.required?.accepts, opts.network);
  if (isRedirect(first.status)) return all({ status: first.status, ...redirectDetail(first.status, first.location) });
  if (first.status !== 402 || !accepted) return all({ status: first.status || null, error: "the route did not answer 402 with an exact offer the probe can pay" });

  // R48. An offer is the same one when scheme, network and token are; a seller may name several payees for it, in any order.
  const r48 = ((): ToldPlainlyResult => {
    if (looks.some((a) => a.status !== 402 || !Array.isArray(a.required?.accepts))) {
      return say(R48, "unsupported", { statuses: looks.map((a) => a.status), reason: "not every unpaid request got a 402 with an offer, so the offers can't be compared" });
    }
    const payees = looks.map((a) => {
      const by = new Map<string, string[]>();
      for (const o of a.required.accepts) {
        const low = (v: unknown) => (/^0x/i.test(String(v)) ? String(v).toLowerCase() : String(v));   // an EVM address is the same in any case; a Solana one is not
        const key = `${o?.scheme} ${o?.network} ${low(o?.asset)}`;
        by.set(key, [...by.get(key) ?? [], low(o?.payTo)].sort());
      }
      return by;
    });
    const moved = [...payees[0].keys()].filter((k) => payees.some((p) => p.has(k) && String(p.get(k)) !== String(payees[0].get(k))));
    const detail = { unpaid_requests: LOOKS, offers: payees[0].size };
    return moved.length ? say(R48, "fail", { ...detail, moved: moved.map((k) => k.slice(0, 160)), error: "the payee of the same offer changed from one unpaid request to the next. "
      + "With an address for each invoice that is as you mean it; without one, look where the address comes from: a placeholder, a list, or somebody else's hand" })
      : say(R48, "pass", detail);
  })();

  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [R46, R47].map((c) => say(c, "unsupported", { network: accepted.network, reason: notPaid })).concat(r48);
  const pay = async (mode: Mode) => {
    const from = double.calls.length;
    double.mode = mode;
    try {
      const a = await ask({ "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: first.required.resource, accepted, payload: freshPayload(accepted) } as any) });
      return { ...a, calls: double.calls.slice(from).filter((c) => c.path === "/verify" || c.path === "/settle") };
    } finally { double.mode = "reference"; }
  };
  const sold = await pay("reference"), served = sold.status >= 200 && sold.status < 300;

  const r46 = ((): ToldPlainlyResult => {
    if (!sold.calls.length) return say(R46, "unsupported", { network: accepted.network, status: sold.status, reason: "a sound payment brought no request to the payment service, so there is no body to look at" });
    const wrong = sold.calls.flatMap((c) => (c.form ?? []).map((w) => `${c.path}: ${w}`)), detail = { network: accepted.network, asked: sold.calls.map((c) => c.path) };
    return wrong.length ? say(R46, "fail", { ...detail, wrong: [...new Set(wrong)], error: `the payment service was asked in another form than version 2's: ${[...new Set(wrong)].join("; ")}` })
      : say(R46, "pass", detail);
  })();

  const r47 = await (async (): Promise<ToldPlainlyResult> => {
    if (!served) return say(R47, "unsupported", { network: accepted.network, control: sold.status, reason: "a sound payment was not served, so a refused one proves nothing" });
    const no = await pay("settle_refused"), detail = { network: accepted.network, control: sold.status, status: no.status, reason_told: no.reason !== null };
    if (!no.calls.some((c) => c.path === "/settle")) return say(R47, "unsupported", { ...detail, reason: "/settle was not asked, so nothing was refused" });
    if (no.status === 0) return say(R47, "unsupported", { ...detail, reason: "no answer came" });
    if (no.status >= 200 && no.status < 300 && no.status !== 202) return say(R47, "unsupported", { ...detail, reason: "the request was served without a settlement: R3 to R9 grade that" });
    const open = no.status >= 500 || OPEN_ENDED.has(no.status);
    return open ? say(R47, "fail", { ...detail, error: `/settle said no, with the reason ${PLAIN_REASON}, and the buyer was answered ${no.status}, as if it were not known. `
      + "Nobody was charged: answer 402 with the reason. An empty transaction alone does not say that: keep the answer open for a lost answer, settlement_pending, a refusal that names a transaction, "
      + "and any reason that is no plain no to this payment" })
      : say(R47, "pass", detail);
  })();
  return [r46, r47, r48];
}
