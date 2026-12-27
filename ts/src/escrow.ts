// R55 (XC-583): a route on the escrow flow, behind the scheme double. V2 6.1 has the order settle, resource, settle: the first takes the buyer's
// deposit or places a hold on his money, the second takes the charge. What fails, on the seller's own server:
//   refused   the deposit is refused, and the content is served all the same: nothing was checked before the resource ran. On both schemes
//   failed    the handler fails, and the buyer is charged for it. On upto alone: its text says that the server MUST NOT charge for work it did not
//             deliver (scheme_upto_svm.md:606). The texts of auth-capture say "capture or void afterwards" (scheme_auth_capture.md:36 and :48), and no
//             sentence there forbids the capture: so it is a WARNING there, beside the verdict
// Two things are told and fail nothing, because the texts allow them: no charge after a sale (it may come after the answer), and a hold that nobody
// gives back after a failed handler (the buyer can take it back himself once the deadline is over).
//
// It grades an `upto` offer on Solana devnet and an `auth-capture` offer on Base Sepolia, which are settled in this flow; R19 grades `exact`
// alone. Nothing is signed: the payloads carry random signatures, as those of U1 and U2 do.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import { noWord } from "./no-word.js";
import type { Result } from "./probe.js";
import { isDeposit, uptoPayload, type SchemeDouble, type SettleRecord } from "./schemes.js";
import { atomicUnits, encodePaymentSignatureHeader, NO_AMOUNT, type OperatorPermission, whyNotSentTo, whyNotTestNetwork } from "./signer.js";

export const R55 = "R55 on an escrow flow nothing is served before the deposit is taken, and a request whose handler failed is not charged";
/** How long after the answer a settle that belongs to it may come. */
const SETTLE_WAIT_MS = 1500;

/** Said after a charge on auth-capture, whose text does not forbid it. */
const SELLERS_CHOICE = "The text of auth-capture leaves a capture or a void to the seller, so this is a warning: if you don't mean it, send a void when your handler fails";

/** `paid` answers 200 to a buyer who has paid; the handlers of the other two fail. */
export interface EscrowRoutes { paid: string; error?: string; throws?: string }
export interface EscrowOptions extends OperatorPermission { network?: string; timeoutMs?: number }

function payloadOf(accepted: any): Record<string, unknown> {
  if (accepted.scheme === "upto") return uptoPayload(accepted);
  const now = Math.floor(Date.now() / 1000), hex = (n: number) => "0x" + randomBytes(n).toString("hex");
  return { signature: hex(65), salt: hex(32), authorization: { from: "0x" + "ab".repeat(20), to: hex(20), value: accepted.amount, validAfter: "0",
    validBefore: String(now + Number(accepted.maxTimeoutSeconds ?? 60)), nonce: hex(32) } };
}
const inEscrow = (a: any): boolean => (a?.scheme === "upto" && a.network === DEVNET) || (a?.scheme === "auth-capture" && a.network === BASE_SEPOLIA && a.extra?.paymentFlow !== "authorization");
/** What a settle after the deposit takes from the buyer. */
const takes = (s: SettleRecord): boolean => s.type !== "void" && s.type !== "refund" && !/^0+$/.test(s.amount);

/** Runs R55 against the routes of a server wired to `double`. */
export async function probeEscrow(routes: EscrowRoutes, double: SchemeDouble, opts: EscrowOptions = {}): Promise<Result[]> {
  const say = (status: Result["status"], detail: Record<string, unknown>): Result[] => [{ check: R55, pass: status === "pass", status, detail }];
  const ask = async (url: string, headers: Record<string, string> = {}) => {
    try {
      const r = await fetch(url, { headers, redirect: "manual", signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      await r.arrayBuffer();
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { required = null; }
      return { status: r.status, required };
    } catch { return { status: 0, required: null }; }
  };
  const pay = async (url: string, refused = false) => {
    const q = await ask(url), offers: any[] = q.required?.accepts ?? [];
    const accepted = offers.find((a) => inEscrow(a) && (!opts.network || a.network === opts.network));
    if (q.status !== 402 || !accepted) return { none: q.status === 402 && offers.length > 0, why: null, look: q.status } as const;
    const why = whyNotTestNetwork(accepted) ?? whyNotSentTo(url, opts.operatorPermission) ?? (atomicUnits(accepted) === null ? NO_AMOUNT : null);
    if (why) return { none: false, why, look: q.status } as const;
    const before = double.settles.length;
    double.refusesDeposits = refused;
    const a = await ask(url, { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: q.required.resource, accepted, payload: payloadOf(accepted) } as any) })
      .finally(() => { double.refusesDeposits = false; });
    const later = () => double.settles.slice(before).filter((s) => !isDeposit(s));
    for (const until = Date.now() + SETTLE_WAIT_MS; !refused && !later().length && Date.now() < until;) await new Promise((ok) => setTimeout(ok, 50));
    const all = double.settles.slice(before);
    return { status: a.status, served: a.status >= 200 && a.status < 300, deposit: all.some(isDeposit), later: later(),
      told: { scheme: accepted.scheme, network: accepted.network, status: a.status, settles: all.map((s) => ({ type: s.type || "authorize", amount: s.amount })) } };
  };

  const cases: Record<string, unknown> = {}, wrong: string[] = [], charged: string[] = [], mute: string[] = [], notes: string[] = [];
  const sold = await pay(routes.paid);
  if ("none" in sold) {
    if (sold.none) return say("not_applicable", { reason: "the route offers no payment that is held in escrow: no upto on Solana devnet, and no auth-capture on Base Sepolia" });
    const notPaid = sold.why;
    if (notPaid) return say("unsupported", { reason: notPaid });
    return say("unsupported", { reason: "the route did not answer 402 with payment requirements, so nothing was graded" });
  }
  cases.sold = sold.told;
  if (!sold.served) return say("unsupported", { cases, reason: "a sound payment was not served, so a refused one proves nothing" });
  if (!sold.deposit) wrong.push("sold: the content was served, and no deposit was taken");
  else if (!sold.later.length) notes.push("sold: no charge followed within the request. It may come later; look whether it does, for the hold ends at its deadline");
  const refused = await pay(routes.paid, true);
  if ("none" in refused) mute.push("refused (the route made no offer the second time)");
  else {
    cases.refused = refused.told;
    if (refused.served) wrong.push("refused: the deposit was refused, and the content was served");
    else if (noWord(refused.status, { refusedByService: refused.deposit })) mute.push(`refused (${refused.status || "no answer"})`);
  }
  for (const name of ["error", "throws"] as const) {
    if (!routes[name]) continue;
    const f = await pay(routes[name]!);
    if ("none" in f && noWord(f.look ?? 0, { paidAddress: true })) { mute.push(`${name} (the unpaid look at it got ${f.look || "no answer"})`); continue; }
    if ("none" in f || (f.status > 0 && f.status < 400)) { notes.push(`${name}: not asked: this route has no escrow offer, or its handler did not fail`); continue; }
    cases[name] = f.told;
    if (f.status === 0 || !f.deposit) mute.push(`${name} (${f.status || "no answer"}${f.deposit ? "" : ", and no deposit was asked for"})`);   // was it the handler that failed?
    if (f.later.some(takes)) (f.told.scheme === "upto" ? wrong : charged).push(`${name}: the handler failed, and the buyer was charged for it`);
    else if (f.deposit && !f.later.length) notes.push(`${name}: the handler failed, and the hold was left untouched. That is allowed; the buyer's money stays held until its deadline, or until he takes it back`);
  }
  if (!cases.error && !cases.throws && !mute.some((m) => /^(error|throws) /.test(m))) notes.push("no route whose handler fails was asked, so nothing is known of a charge for a failure");
  const beside = { ...(notes.length ? { note: notes.join("; ") } : {}), ...(charged.length ? { warning: `${charged.join("; ")}. ${SELLERS_CHOICE}` } : {}) };
  if (mute.length && !wrong.length) {
    return say("unsupported", { cases, ...beside, reason: `the decisive request got an error, a limit or silence, which is no refusal and shows no handler that ran: ${mute.join("; ")}` });
  }
  return say(wrong.length ? "fail" : "pass", { cases, ...beside, ...(wrong.length ? { error: wrong.join("; ") } : {}) });
}
