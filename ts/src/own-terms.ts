// R37: a route's own terms hold, whatever the buyer writes into the payment (XC-453).
//
// A payment repeats, in its member `accepted`, the offer it is for. The buyer writes that member. So the server has to hold it against
// the offer it made, or leave it alone and ask with its own terms: otherwise the buyer sets the price, or who is paid. On one route the
// route's own offer is sent back five times, each time with one member changed: the amount to 1 and to one unit below the price, another payTo,
// another asset, another network. A sixth payment leaves `accepted` out: version 2 requires it (5.2.2), and a server that reads terms
// where there are none may find nothing to object to. Each payment is signed for what it says, the sixth for the route's own terms. A payment that is served is a fail, unless the server settled it on the route's own
// terms; and whenever /settle is asked for one of them, it has to be asked with the route's own terms. A server that asks /verify with the
// buyer's terms, refuses and never asks /settle has harmed nobody: that is told and is no failure.
//
// Security profile: version 2, 5.2.2, says that `accepted` names the payment method chosen, and no sentence says that the server holds it
// against its own offer. The TypeScript, Python and Go packages do. Issue 4161 of the x402 repository asked for the rule first.
//
// With the seller's word that one address stands on its list of refused payers (--refuses-payer), a route that passed is asked for that too: refused-payer.ts.
// What comes of it stands in `refused_payer` and is a warning beside the verdict.
//
// X4: the same question for a paid MCP tool, whose buyer writes the same member into _meta["x402/payment"]. One judge for both, `judgeOwnTerms`;
// what differs is the way in. The MCP transport's own text speaks of no such rule either. A tool that takes a proof of its own making in its
// arguments, and not a payment in _meta, answers no offer the check can pay: that is `unsupported`, and says nothing of how it reads its proof.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { refuseDelivery, type DeliveryOptions } from "./delivery.js";
import type { AskedTerms, Double } from "./double.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { McpSession, X2_WAIT_MS, type McpOptions, type McpTarget } from "./mcp-transport.js";
import { methodDetail, routeInit, type Result } from "./probe.js";
import { answered, noWord, NO_WORD, saidNo } from "./no-word.js";
import { askRefusedPayer } from "./refused-payer.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, headerWithoutAccepted, paymentWithoutAccepted, REFUSED, testPayment, whyNotPaid, whyUnsignable } from "./signer.js";

export const R37 = "R37 the route's own amount, payTo, asset and network hold, whatever the buyer writes into `accepted`";
export const X4 = "X4 a paid tool's own amount, payTo, asset and network hold, whatever the buyer writes into `accepted`";
const MEMBERS = ["amount", "payTo", "asset", "network"] as const;
type Member = typeof MEMBERS[number];
type Terms = Record<Member, string>;

const EVM: Record<Exclude<Member, "amount">, string[]> = { payTo: ["0x" + "11".repeat(20), "0x" + "33".repeat(20)],
  asset: ["0x" + "22".repeat(20), "0x" + "44".repeat(20)], network: ["eip155:11155111", "eip155:84532"] };
const SVM: typeof EVM = { payTo: ["So11111111111111111111111111111111111111112", "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"],
  asset: ["Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"],
  network: ["solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"] };

/** EVM addresses are the same in any case; everything else is compared as it stands. */
const plain = (v: unknown) => /^0x[0-9a-fA-F]{40}$/.test(String(v)) ? String(v).toLowerCase() : String(v);
const same = (asked: AskedTerms | undefined, own: Terms) => MEMBERS.every((m) => asked?.[m] !== undefined && plain(asked[m]) === plain(own[m]));

const CASES = { amount: "amount", one_unit_less: "amount", payTo: "payTo", asset: "asset", network: "network" } as const;
/** Another value for the case, one that no offer of the route has, and for a network one that the signer signs on (TEST_CHAINS). An amount of 1 is no change on a route that costs 1; one unit less than
 * 2 is the 1 that was sent already. */
function another(name: keyof typeof CASES, offers: any[], accepted: any): string | null {
  const member = CASES[name], price = String(accepted.amount ?? accepted.maxAmountRequired);
  if (name === "one_unit_less" && (!/^\d+$/.test(price) || BigInt(price) < 3n)) return null;
  const values = name === "one_unit_less" ? [String(BigInt(price) - 1n)] : member === "amount" ? ["1"] : (String(accepted.network).startsWith("eip155:") ? EVM : SVM)[member];
  return values.filter((v) => member !== "network" || whyUnsignable({ ...accepted, network: v }) === null).find((v) => !offers.some((o) => plain(member === "amount" ? o.amount ?? o.maxAmountRequired : o[member]) === plain(v))) ?? null;
}

/** The way in: how the offer is asked for, and how one payment is sent. */
interface Door {
  check: string;
  /** What is paid for: a route, or a tool. */
  thing: string;
  /** Which check says why the sound payment did not go through. */
  control: string;
  url: string;
  more: Record<string, unknown>;
  /** The payments go into an MCP session (no-word.ts). */
  inASession: boolean;
  offer(): Promise<{ status: number; paywall: boolean; required: any }>;
  /** `silent`: no answer came, whether the wait ran out, the connection was cut or the server is gone. That is no refusal. */
  send(payment: any, signedFor: any, leaveOut: boolean): Promise<{ status: number; served: boolean; silent: boolean }>;
}

export interface OwnTermsOptions extends DeliveryOptions {
  /** The seller's word: REFUSED_PAYER stands on the shop's list of refused payers for this run (--refuses-payer). */
  refusesPayer?: boolean;
}

/** Runs R37 on `url`, a paid route of a server wired to `double`: the route's own payment first, then the others. */
export async function probeOwnTerms(url: string, double: Double, opts: OwnTermsOptions = {}): Promise<Result[]> {
  refuseDelivery([url], opts);
  const ms = opts.timeoutMs ?? 15_000;
  const ask = async (headers: Record<string, string> = {}) => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, headers), signal: AbortSignal.timeout(ms) });
      const said = { status: r.status, required: r.headers.get("payment-required") };
      await r.arrayBuffer();
      return said;
    } catch { return { status: 0, required: null }; }
  };
  const judged = await judgeOwnTerms({ check: R37, thing: "route", control: "R1", inASession: false, url, more: methodDetail(opts),
    offer: async () => {
      const r = await ask();
      let required: any = null;
      try { required = r.required ? decodePaymentRequiredHeader(r.required) : null; } catch { required = null; }
      return { status: r.status, paywall: r.status === 402, required };
    },
    send: async (payment, signedFor, leaveOut) => {
      const r = await ask({ "PAYMENT-SIGNATURE": leaveOut ? headerWithoutAccepted(payment, signedFor) : encodePaymentSignatureHeader(payment) });
      return { status: r.status, served: r.status >= 200 && r.status < 300, silent: r.status === 0 };
    } }, double, opts);
  const [r] = judged, detail = r.detail as Record<string, unknown>;
  if (!opts.refusesPayer || r.status !== "pass") return judged;
  if (!String(detail.network).startsWith("eip155:")) {
    return [{ ...r, detail: { ...detail, refused_payer: { status: "not_applicable", reason: "on Solana the letters of an address count, so two spellings are two addresses" } } }];
  }
  const { row, warnings } = await askRefusedPayer(url, double, { ...opts, network: String(detail.network) });
  return [{ ...r, detail: { ...detail, refused_payer: row, ...(warnings.length ? { warnings } : {}) } }];
}

/** X4 is new in 2.2.0 and a warning: it is told, and turns no run red. */
export interface OwnTermsResult extends Result { severity: "warning" }

/** Runs X4 on a paid tool of an MCP server wired to `double`. Every request is a POST, so off loopback it needs the operator's permission. */
export async function probeMcpOwnTerms(target: McpTarget, double: Double, opts: McpOptions = {}): Promise<OwnTermsResult[]> {
  const s = new McpSession(target.url, opts.timeoutMs ?? X2_WAIT_MS, opts.fetch ?? fetchNoFollow, opts.operatorPermission, opts.via);
  const none = (detail: Record<string, unknown>): OwnTermsResult[] => [{ check: X4, pass: false, status: "unsupported", severity: "warning", detail: { tool: target.tool, ...detail } }];
  const init = await s.initialize();
  if (init.refused) return none({ method: "POST", reason: init.refused });
  if (isRedirect(init.status)) return none({ status: init.status, ...redirectDetail(init.status, init.location) });
  if (!init.result) return none({ reason: "the MCP initialize request got no result" });
  const judged = await judgeOwnTerms({ check: X4, thing: "tool", control: "X2", inASession: true, url: target.url, more: { tool: target.tool },
    offer: async () => {
      const a = await s.callTool(target.tool, target.arguments ?? {});
      let required = a.result?.structuredContent;
      if (!Array.isArray(required?.accepts)) { try { required = JSON.parse(a.result?.content?.[0]?.text ?? ""); } catch { required = null; } }
      return { status: a.status, paywall: a.result?.isError === true, required };
    },
    send: async (payment, signedFor, leaveOut) => {
      const a = await s.callTool(target.tool, target.arguments ?? {},
        { "x402/payment": leaveOut ? paymentWithoutAccepted(payment, signedFor) : testPayment(payment) });
      return { status: a.status, served: !!a.result && a.result.isError !== true, silent: a.timedOut || a.status === 0 };
    } }, double, opts);
  return judged.map((r) => ({ ...r, severity: "warning" as const }));
}

async function judgeOwnTerms(door: Door, double: Double, opts: { network?: string; operatorPermission?: string }): Promise<Result[]> {
  const { url, thing } = door;
  const answer = (status: Result["status"], detail: Record<string, unknown>): Result[] =>
    [{ check: door.check, pass: status === "pass", status, detail: { ...detail, ...door.more } }];
  const offer = async () => {
    const r = await door.offer();
    const accepts: any[] = Array.isArray(r.required?.accepts) ? r.required.accepts : [];
    return { ...r, accepts, accepted: exactOffer(accepts, opts.network) };
  };
  const own = (accepts: any[]): Terms[] => accepts.map((a) => ({ amount: String(a?.amount ?? a?.maxAmountRequired), payTo: String(a?.payTo),
    asset: String(a?.asset), network: String(a?.network) }));
  /** Pays with `accepted` and says what the server did, and with which terms it asked. */
  const pay = async (required: any, accepted: any, terms: Terms[], leaveOut = false) => {
    const calls = double.calls.length, successes = double.successes.length, noes = double.noes.length, payload = freshPayload(accepted);
    const r = await door.send({ x402Version: 2, resource: required.resource, payload, ...(leaveOut ? {} : { accepted }) }, accepted, leaveOut);
    await new Promise((ok) => setTimeout(ok, 150));   // a server that settles after it answered has done so by now
    const asked = double.calls.slice(calls).filter((c) => c.path === "/verify" || c.path === "/settle");
    const foreign = asked.filter((c) => !terms.some((t) => same(c.terms, t)));
    const mute: { no_answer?: true; no_word?: true } = r.silent ? { no_answer: true }
      : !r.served && noWord(r.status, { inASession: door.inASession, paidAddress: !door.inASession, refusedByService: saidNo(double, payload, noes) }) ? { no_word: true } : {};
    return { status: r.status, served: r.served, ...mute, calls: asked.map((c) => c.path),
      settled: double.successes.length - successes, ...(foreign.length ? { asked_with: foreign[0].terms ?? {} } : {}) };
  };
  double.mode = "reference";
  const first = await offer();
  if (!first.paywall || !first.accepted) {
    return answer("unsupported", { unpaid_status: first.status, reason: thing === "route"
      ? "the route did not answer 402 with an exact offer the probe can pay" : "the unpaid tool call did not answer a payment-required tool result with an exact offer the probe can pay" });
  }
  const notPaid = whyNotPaid(first.accepted, url, opts.operatorPermission);
  if (notPaid) return answer("unsupported", { unpaid_status: first.status, reason: notPaid });
  const control = await pay(first.required, first.accepted, own(first.accepts));
  if (!control.served && !control.calls.length) return answer("unsupported", { control, reason: REFUSED });
  if (!control.served || control.settled !== 1) {
    return answer("unsupported", { control, reason: `the ${thing}'s own payment was not served and settled once, so the others prove nothing; ${door.control} says why` });
  }
  const cases: Record<string, unknown> = {}, through: string[] = [], left: string[] = [], mute: string[] = [], wordless: string[] = [];
  let asked = false;
  for (const name of Object.keys(CASES) as (keyof typeof CASES)[]) {
    const member = CASES[name];
    const now = await offer();   // a price that moves is read again before each
    if (!now.accepted) { wordless.push(`${name} (not sent: the offer could not be read again, ${answered(now.status)})`); continue; }
    const value = !whyNotPaid(now.accepted, url, opts.operatorPermission) ? another(name, now.accepts, now.accepted) : null;
    if (value === null) { left.push(name); continue; }
    const got = await pay(now.required, { ...now.accepted, [member]: value }, own([...first.accepts, ...now.accepts]));
    // only asked /verify with the buyer's terms, refused, and never settled: told, and no failure (Sheet I.16)
    const harmless = got.asked_with !== undefined && !got.served && !got.calls.includes("/settle");
    if (harmless) asked = true;
    cases[name] = { sent: value, ...got };
    if (got.no_answer) mute.push(name); else if (got.no_word) wordless.push(`${name} (${answered(got.status)})`);
    if ((got.asked_with && !harmless) || (got.served && got.settled < 1)) { if (!through.includes(member)) through.push(member); }
  }
  const now = await offer();
  if (!now.accepted) wordless.push(`no_accepted (not sent: the offer could not be read again, ${answered(now.status)})`);
  let unnamed = false;
  if (now.accepted && whyNotPaid(now.accepted, url, opts.operatorPermission) === null) {
    const got = await pay(now.required, now.accepted, own([...first.accepts, ...now.accepts]), true);
    const harmless = got.asked_with !== undefined && !got.served && !got.calls.includes("/settle");
    if (harmless) asked = true;
    if (got.no_answer) mute.push("no_accepted"); else if (got.no_word) wordless.push(`no_accepted (${answered(got.status)})`);
    cases.no_accepted = { sent: "a payment without `accepted`", ...got };
    unnamed = (got.asked_with !== undefined && !harmless) || (got.served && got.settled < 1);
  } else if (now.accepted) left.push("no_accepted");
  const detail = { network: first.accepted.network, control, cases, ...(left.length ? { not_sent: left } : {}),
    ...(left.includes("network") ? { not_sent_why: `the network was not changed: each network the suite signs on, and could put in the place of the ${thing}'s own, is one the `
      + `${thing} offers itself, or the offer could not be read again` } : {}),
    ...(asked ? { note: "the server asked /verify with the buyer's terms and then refused: nobody was charged and nothing was served. Ask with your own terms all the same" } : {}) };
  if (through.length) {
    return answer("fail", { ...detail, error: `the server took the buyer's word for: ${through.join(", ")}. It has to hold \`accepted\` against its `
      + "own offer, or ask /verify and /settle with its own terms" });
  }
  if (unnamed) {
    return answer("fail", { ...detail, error: `a payment that names no terms (without \`accepted\`) was served without a settlement on the ${thing}'s own terms, `
      + "or was settled on other ones. Refuse it: version 2 requires `accepted`" });
  }
  if (mute.length) {   // no answer is no refusal: what the server would have handed out later is not known
    return answer("unsupported", { ...detail, reason: `no answer came to: ${mute.join(", ")} (the wait ran out, the connection was cut, or the server is gone). That is no refusal, so no pass; look at the server, give it more time (--timeout) and run again` });
  }
  if (wordless.length) return answer("unsupported", { ...detail, reason: `to these the ${thing} gave neither the goods nor a refusal: ${wordless.join(", ")}. ${NO_WORD}` });
  return left.length === Object.keys(CASES).length + 1 ? answer("unsupported", { ...detail, reason: `the ${thing}'s offer could not be read again` }) : answer("pass", detail);
}
