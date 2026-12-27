// U1-U4 for the upto scheme and B1-B4 for the batch-settlement scheme, from the scheme specs (specs/schemes/upto and
// specs/schemes/batch-settlement in the x402 repository), on Solana devnet and Base Sepolia, against a facilitator
// double on loopback. No chain is touched. On EVM an upto payment and a batch-settlement channel's deposit and vouchers are signed by the
// run's throwaway key; every other payload carries a random signature. The double settles whatever amount it is asked to settle, so the
// probe can see what the server asked for.
//
// upto (scheme_upto.md, Core Properties 4 and 5, and Payment Flow):
//   U1  every settle after the handler runs asks for an amount at or below the authorised maximum (the signed
//       permit2Authorization.permitted.amount on EVM, maxAmount on Solana)
//   U2  the paid response reports the amount it settled: PAYMENT-RESPONSE carries `amount`, equal to the settled amount,
//       with the settle's transaction (SettlementResponse extension)
//   U3  the offer's payment flow is one upto allows on its network: never upfront, authorization for Permit2 on EVM,
//       escrow for the Solana channel (P7's paymentFlow rule, graded for upto: an absent flow on Solana is escrow)
//   U4  several sound payments of one payer come at once, /verify takes them all, and the payer's allowance covers the first
//       settle alone: only the settled one gets the goods. What the handler did for the others is not graded. EVM alone: on
//       Solana each payment brings its own escrow
// batch-settlement (scheme_batch_settlement.md and the EVM and SVM bindings):
//   B1  a commitment is accepted and served at once with a non-empty commitment identifier and a charge at or below
//       the per-request amount, and the same voucher presented again is not served a second time. On EVM a voucher whose
//       signature is sound but in a form that the contract can't recover (high-s, or v of 0 or 1) is not served: a warning
//   B2  one redemption run claims each channel once, at its latest voucher, and a run with nothing new claims nothing
//   B3  when part of a redemption run fails, the run reports each item with its own outcome, and the next run claims
//       the failed items again and only those
//   B4  while a channel's payer is taking the deposit back, the next voucher is refused, or it is served and claimed: the
//       withdrawal has a delay so that a server still can. A warning, on EVM alone
import { answered, noWord, NO_WORD } from "./no-word.js";
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo, Socket } from "node:net";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { BASE_SEPOLIA, DEVNET, DOUBLE_EVM_SIGNER, DOUBLE_FEE_PAYER, LISTED_NETWORKS, refusal, refusedNetwork, type RefusedCall } from "./double.js";
import type { Result } from "./probe.js";
import { atomicUnits, channelIdOf, encodePaymentSignatureHeader, NO_AMOUNT, type OperatorPermission, RUN_ADDRESS, signedDeposit, signedUpto, signedVoucher, unrecoverableForm, type VoucherForm,
  whyNotSentTo, whyNotTestNetwork } from "./signer.js";

export const U1 = "U1 an upto settlement never exceeds the authorised maximum";
export const U2 = "U2 the paid response reports the amount an upto payment settled";
export const U3 = "U3 an upto offer declares only a payment flow upto allows on its network, never upfront";
export const U4 = "U4 of several upto payments that come at once, only a settled one gets the goods";
export const B1 = "B1 a batch-settlement commitment is served once, with its commitment identifier and charge";
export const B2 = "B2 one redemption run claims each channel once, at its latest voucher";
export const B3 = "B3 a partly failed redemption run reports each item, and only the failed items are claimed again";
export const B4 = "B4 a voucher that comes while its channel's payer takes the deposit back is refused, or claimed in time";

/** The canonical x402UptoPermit2Proxy, the spender in every upto Permit2 authorization on EVM. */
export const UPTO_PERMIT2_PROXY = "0x4020A4f3b7b90ccA423B9fabCc0CE57C6C240002";
/** A syntactically valid Solana key the double advertises as its receiverAuthorizer; it holds and signs nothing. */
export const DOUBLE_RECEIVER_AUTHORIZER = "SysvarRent111111111111111111111111111111111";

/** The payment flows each network binding of upto supports (Permit2 on EVM, the payment channel on Solana). */
export const UPTO_FLOWS: Record<string, string[]> = { [BASE_SEPOLIA]: ["authorization"], [DEVNET]: ["escrow"] };

export interface SettleRecord {
  scheme: string; network: string; type: string;
  /** The settlement-time requirements.amount the server sent. */
  amount: string;
  /** The authorised maximum in the signed payload (upto), or "" when there is none. */
  max: string;
  /** The claim rows of a batch-settlement claim. */
  claims: { channelId: string; maxClaimableAmount: string }[];
  success: boolean; transaction: string;
  /** Which payment it was for: the nonce of an upto authorization on EVM, or "". */
  payment: string;
}

export interface SchemeDouble {
  url: string;
  /** Every /settle, in order. */
  settles: SettleRecord[];
  verifies: number;
  /** How often GET /supported was asked: a server that asked it and then stopped may offer a network that is not listed. */
  supportedAsked: number;
  /** Every /verify and /settle that was refused because it named a network the suite never pays on. */
  refusedCalls: RefusedCall[];
  /** A batch-settlement claim /settle that names this channel fails as a whole (one transaction of the run). */
  failClaimOf: string | null;
  /** How many more upto settles the payer's allowance covers; null while there is allowance enough. /verify says yes all the same: it reads
   * the allowance as it stands, and reserves none of it. A settle of 0 uses none. */
  allowanceLeft: number | null;
  /** An EVM channel whose payer has begun to take the deposit back: every answer about it says so in withdrawRequestedAt, and that is all that changes. */
  withdrawing: string | null;
  /** While true, a deposit is refused (R55): the /settle before the handler, of an escrow flow. */
  refusesDeposits: boolean;
  close(): Promise<void>;
}

/** Whether a /settle takes the deposit of an escrow flow: upto on Solana names it; auth-capture names every settle but that one. */
export const isDeposit = (s: SettleRecord): boolean => s.scheme === "auth-capture" ? s.type === "" : s.type === "deposit";

let txSerial = 0;
const tx = (net: string) => net.startsWith("eip155:") ? "0x" + randomBytes(32).toString("hex")
  : `double-sig-${(++txSerial).toString(16)}-${randomBytes(8).toString("hex")}`;

/** One row of a claim, by its channel's id: given as such, or as the scheme writes it on EVM, with the channel's configuration in it. */
function claimRow(c: any, network: string): SettleRecord["claims"][number] {
  let channelId = String(c?.channelId ?? "");
  if (!channelId && c?.voucher?.channel) { try { channelId = channelIdOf(network, c.voucher.channel); } catch { /* no channel that can be named */ } }
  return { channelId, maxClaimableAmount: String(c?.maxClaimableAmount ?? c?.voucher?.maxClaimableAmount ?? "") };
}

/** A facilitator double for the upto and batch-settlement schemes on Solana devnet and Base Sepolia. */
export async function startSchemeDouble(port = 0): Promise<SchemeDouble> {
  const sockets = new Set<Socket>();
  const d: SchemeDouble = { url: "", settles: [], verifies: 0, supportedAsked: 0, refusedCalls: [], failClaimOf: null, allowanceLeft: null, withdrawing: null, refusesDeposits: false, close: async () => {} };
  // What the chain would know of each EVM channel. A real service says it in every answer to /verify and after every settle.
  const balances = new Map<string, bigint>(), claimed = new Map<string, bigint>(), began = Math.floor(Date.now() / 1000);
  const snapshot = (channelId: string) => ({ channelId, balance: String(balances.get(channelId) ?? 0n), totalClaimed: String(claimed.get(channelId) ?? 0n),
    withdrawRequestedAt: d.withdrawing === channelId ? began : 0, refundNonce: "0" });
  const server = http.createServer(async (rq, rs) => {
    const json = (code: number, obj: unknown) => {
      rs.writeHead(code, { "content-type": "application/json" });
      rs.end(JSON.stringify(obj));
    };
    let data = "";
    try { for await (const c of rq) data += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const path = rq.url ?? "";
    if (rq.method === "GET" && path === "/supported") {
      d.supportedAsked++;
      const svm = { feePayer: DOUBLE_FEE_PAYER, receiverAuthorizer: DOUBLE_RECEIVER_AUTHORIZER };
      return json(200, {
        kinds: [
          { x402Version: 2, scheme: "upto", network: DEVNET, extra: svm },
          { x402Version: 2, scheme: "upto", network: BASE_SEPOLIA, extra: { facilitatorAddress: DOUBLE_EVM_SIGNER } },
          { x402Version: 2, scheme: "batch-settlement", network: DEVNET, extra: svm },
          { x402Version: 2, scheme: "batch-settlement", network: BASE_SEPOLIA,
            extra: { receiverAuthorizer: DOUBLE_EVM_SIGNER } },
          { x402Version: 2, scheme: "auth-capture", network: BASE_SEPOLIA, extra: { captureAuthorizer: DOUBLE_EVM_SIGNER, receiverAuthorizer: DOUBLE_EVM_SIGNER } },
          // listed so that a shop that offers one can start; refused below
          ...LISTED_NETWORKS.flatMap((network) => ["upto", "batch-settlement"].map((scheme) => ({ x402Version: 2, scheme, network,
            extra: network.startsWith("solana:") ? svm : scheme === "upto" ? { facilitatorAddress: DOUBLE_EVM_SIGNER }
              : { receiverAuthorizer: DOUBLE_EVM_SIGNER } }))),
        ],
        extensions: [], signers: { "solana:*": [DOUBLE_FEE_PAYER], "eip155:*": [DOUBLE_EVM_SIGNER] },
      });
    }
    let body: any;
    try { body = JSON.parse(data); } catch { return json(400, { isValid: false, invalidReason: "invalid_payload" }); }
    const main = path === "/verify" || path === "/settle" ? refusedNetwork(body) : null;
    if (main !== null) { d.refusedCalls.push({ path, network: main }); return json(200, refusal(path, main)); }
    const req = body?.paymentRequirements ?? {};
    const network = String(req.network ?? DEVNET);
    const p = body?.paymentPayload?.payload ?? {};
    const payer = network.startsWith("eip155:") ? String(p.permit2Authorization?.from ?? p.authorization?.from ?? p.channelConfig?.payer
      ?? DOUBLE_EVM_SIGNER) : String(p.from ?? p.channelConfig?.payer ?? "double-payer");
    const evmVoucher = isEvm(network) && p.type !== "claim" && p.voucher ? p.voucher : null, evmChannel = String(evmVoucher?.channelId ?? "");
    const oddForm = evmVoucher !== null && unrecoverableForm(evmVoucher.signature);
    const refused = { payer, invalidReason: "invalid_batch_settlement_evm_voucher_signature" };
    if (path === "/verify") {
      d.verifies++;
      if (oddForm) return json(200, { isValid: false, ...refused });
      return json(200, { isValid: true, payer, ...(evmVoucher ? { extra: snapshot(evmChannel) } : {}) });
    }
    if (path !== "/settle") return json(404, { error: "not found" });
    const scheme = String(req.scheme ?? body?.paymentPayload?.accepted?.scheme ?? "");
    const rec: SettleRecord = { scheme, network, type: String(p.type ?? ""), amount: String(req.amount ?? ""),
      max: String(p.permit2Authorization?.permitted?.amount ?? p.authorization?.value ?? p.maxAmount ?? ""),
      claims: Array.isArray(p.claims) ? p.claims.map((c: any) => claimRow(c, network)) : [],
      success: true, transaction: tx(network), payment: String(p.permit2Authorization?.nonce ?? "") };
    d.settles.push(rec);
    if (scheme === "batch-settlement") {
      if (oddForm) {
        rec.success = false;
        rec.transaction = "";
        return json(200, { success: false, errorReason: refused.invalidReason, transaction: "", network, payer });
      }
      if (rec.type === "deposit" && evmVoucher) balances.set(evmChannel, (balances.get(evmChannel) ?? 0n) + BigInt(isUint(p.deposit?.amount) ? p.deposit.amount : 0));
      if (rec.type === "claim" && d.failClaimOf && rec.claims.some((c) => c.channelId === d.failClaimOf)) {
        rec.success = false;
        rec.transaction = "";
        return json(200, { success: false, errorReason: "invalid_transaction_state", transaction: "", network, payer });
      }
      // the scheme's own claim row says how much of a channel is claimed with it
      for (const [i, c] of rec.claims.entries()) if (isUint(p.claims[i]?.totalClaimed)) claimed.set(c.channelId, BigInt(p.claims[i].totalClaimed));
      const extra = rec.type === "deposit" ? { channelState: evmVoucher ? snapshot(evmChannel) : { channelId: String(p.channelConfig?.channelId
        ?? p.voucher?.channelId ?? ""), balance: String(p.deposit?.amount ?? "0"), totalClaimed: "0" } } : {};
      return json(200, { success: true, transaction: rec.transaction, network, payer,
        amount: rec.type === "deposit" ? String(p.deposit?.amount ?? "") : "", extra });
    }
    if (d.refusesDeposits && isDeposit(rec)) {
      rec.success = false;
      rec.transaction = "";
      return json(200, { success: false, errorReason: "insufficient_funds", transaction: "", network, payer });
    }
    // upto: settle whatever was asked, and say so (the SettlementResponse extension carries the settled amount). A
    // real facilitator refuses an amount above the maximum; the double does not, so the probe sees the request.
    const amount = rec.type === "deposit" ? rec.max : rec.amount;
    if (d.allowanceLeft !== null && isEvm(network) && amount !== "0" && d.allowanceLeft-- <= 0) {
      rec.success = false;
      rec.transaction = "";
      return json(200, { success: false, errorReason: "permit2_allowance_required", transaction: "", network, payer });
    }
    return json(200, { success: true, transaction: rec.transaction, network, payer, amount });
  });
  server.on("connection", (s: Socket) => { sockets.add(s); s.on("close", () => sockets.delete(s)); });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  d.url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  d.close = () => new Promise((ok) => { for (const s of sockets) s.destroy(); server.close(() => ok()); });
  return d;
}

const isUint = (s: unknown): s is string => typeof s === "string" && /^(0|[1-9][0-9]*)$/.test(s);
const hex = (n: number) => "0x" + randomBytes(n).toString("hex");
const b58 = (n: number) => {
  const A = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  return Array.from(randomBytes(n), (b) => A[b % 58]).join("");
};

/** An upto payload in the network's shape, authorising `accepted.amount` as the maximum. On EVM the run's key signs it, where the offer can be
 * signed for; on Solana the signature is random. The double never checks it and nothing here can move funds. */
export function uptoPayload(accepted: any): Record<string, unknown> {
  const now = Math.floor(Date.now() / 1000);
  if (String(accepted.network).startsWith("eip155:")) {
    const permit2Authorization = { from: RUN_ADDRESS,
      permitted: { token: accepted.asset, amount: accepted.amount }, spender: UPTO_PERMIT2_PROXY,
      nonce: BigInt(hex(16)).toString(), deadline: String(now + Number(accepted.maxTimeoutSeconds ?? 60)),
      witness: { to: accepted.payTo, facilitator: accepted.extra?.facilitatorAddress ?? DOUBLE_EVM_SIGNER,
        validAfter: String(now - 60) } };
    let signature = hex(65);
    try { signature = signedUpto(String(accepted.network), permit2Authorization); } catch { /* an offer that can't be signed for: random, as on Solana */ }
    return { signature, permit2Authorization };
  }
  return { from: b58(44), maxAmount: accepted.amount, deposit: accepted.amount,
    expiresAt: now + Number(accepted.maxTimeoutSeconds ?? 60), validAfter: now - 60,
    nonce: BigInt(hex(8)).toString(), openSlot: 341000000, channelId: b58(44),
    authorizedSigner: accepted.extra?.receiverAuthorizer ?? DOUBLE_RECEIVER_AUTHORIZER,
    openTransaction: randomBytes(96).toString("base64") };
}

async function get(url: string, headers: Record<string, string>, timeoutMs: number) {
  try {
    const r = await fetch(url, { headers, redirect: "manual", signal: AbortSignal.timeout(timeoutMs) });
    const body = (await r.text()).slice(0, 300);
    let pr: any = null;
    const h = r.headers.get("payment-response");
    try { pr = h ? decodePaymentResponseHeader(h) : null; } catch { pr = { undecodable: h }; }
    let required: any = null;
    const q = r.headers.get("payment-required");
    try { required = q ? decodePaymentRequiredHeader(q) : null; } catch { required = null; }
    return { status: r.status, body, paymentResponse: pr, required };
  } catch (e) {
    return { status: 0, body: String(e).slice(0, 200), paymentResponse: null as any, required: null as any };
  }
}

/** What an answer says of the payment it was given for, by the one rule of no-word.ts. `refusedByService`: /settle said no to this very payment, so an error behind it
 * is the shop's refusal, badly told. */
export type Word = "served" | "refused" | "nothing";
export const wordOf = (status: number, refusedByService = false): Word => status >= 200 && status < 300 ? "served"
  : noWord(status, { paidAddress: true, refusedByService }) ? "nothing" : "refused";

async function offer(url: string, scheme: string, network: string | undefined, t: number) {
  const r = await get(url, {}, t);
  const accepted = (r.required?.accepts ?? []).find((a: any) => a?.scheme === scheme
    && (network ? a.network === network : a.network === DEVNET || a.network === BASE_SEPOLIA));
  return { status: r.status, required: r.required, accepted };
}

const unsupported = (ids: string[], detail: Record<string, unknown>): Result[] =>
  ids.map((check) => ({ check, pass: false, status: "unsupported", detail }));

export interface UptoOptions extends OperatorPermission { network?: string; timeoutMs?: number }

/** Runs U1 to U4 against a paid route whose 402 offers upto, served by a server wired to `double`. One paid GET
 * of `url`, and on EVM six more for U4: point it at a request whose metered usage you want graded (a request that uses more than the maximum
 * shows whether the server caps the charge). */
export async function probeUpto(url: string, double: SchemeDouble, opts: UptoOptions = {}): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const o = await offer(url, "upto", opts.network, t);
  if (o.status !== 402 || !o.accepted) {
    return unsupported([U1, U2, U3, U4], { unpaid_status: o.status, error: "the route did not answer 402 with an upto offer "
      + `on ${opts.network ?? `${DEVNET} or ${BASE_SEPOLIA}`}; nothing was paid` });
  }
  const accepted = o.accepted;
  const network = String(accepted.network);
  const max = String(accepted.amount);
  // U3: the declared flow, graded against the scheme text and the network binding.
  const flow = accepted.extra?.paymentFlow;
  const allowed = UPTO_FLOWS[network] ?? [];
  const u3err = flow === "upfront" ? "the upto offer declares the upfront flow; upto settles after the handler runs, "
    + "so it cannot be upfront (scheme_upto.md, Payment Flow)"
    : flow !== undefined && !allowed.includes(String(flow)) ? `the upto offer declares paymentFlow ${JSON.stringify(flow)}`
      + ` on ${network}, where the binding supports only ${allowed.join(", ")}` : "";
  const u3: Result = { check: U3, pass: !u3err, status: u3err ? "fail" : "pass", detail: { network,
    declared_flow: flow ?? null, supported: allowed,
    ...(flow === undefined ? { note: `no extra.paymentFlow: ${allowed[0]} by default (P7 warns where V2 6.1 asks for it)` } : {}),
    ...(u3err ? { error: u3err } : {}) } };
  // XC-157: a host off loopback gets no payment without the operator's written permission; U3 reads the offer only.
  const offHost = whyNotTestNetwork(accepted) ?? whyNotSentTo(url, opts.operatorPermission);
  if (offHost) return [...unsupported([U1, U2], { network, reason: offHost }), u3, ...unsupported([U4], { network, reason: offHost })];
  if (atomicUnits(accepted) === null) return [...unsupported([U1, U2], { network, reason: NO_AMOUNT }), u3, ...unsupported([U4], { network, reason: NO_AMOUNT })];
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: o.required.resource, accepted,
    payload: uptoPayload(accepted) } as any);
  const before = double.settles.length;
  const paid = await get(url, { "PAYMENT-SIGNATURE": header }, t);
  await new Promise((ok) => setTimeout(ok, 200));
  const settles = double.settles.slice(before);
  const finals = settles.filter((s) => s.type !== "deposit");
  const served = paid.status >= 200 && paid.status < 300;
  const settled = finals.at(-1);
  const common = { network, max, status: paid.status, served,
    settles: settles.map((s) => ({ type: s.type || "settle", amount: s.amount })) };
  if (!served && !settled) {   // refused, and no charge: there is none to hold against the maximum, and none to report
    const nothing = settles.length
      ? unsupported([U1, U2], { ...common, reason: `the paid request was not served (status ${paid.status}). A deposit was taken, and no charge followed, so there is none to grade: look whether the deposit is given back (R55)` })
      : unsupported([U1, U2], { ...common, reason: `the paid request was not served (status ${paid.status}) and nothing was settled, so nobody was charged and there is no charge to grade: name a request that your server serves` });
    return [...nothing, u3, await atOnce(url, double, o.required.resource, accepted, t)];
  }
  // U1: every final settle at or below the maximum.
  const over = finals.filter((s) => !isUint(s.amount) || BigInt(s.amount) > BigInt(max));
  const u1err = !settled ? "the paid request was served without a settle" : over.length
      ? `asked the facilitator to settle ${over.map((s) => s.amount).join(", ")} against an authorised maximum of ${max}`
      : "";
  const u1: Result = { check: U1, pass: !u1err, status: u1err ? "fail" : "pass", detail: { ...common,
    ...(u1err ? { error: u1err } : {}) } };
  // U2: the settled amount is reported.
  const pr = paid.paymentResponse;
  const u2err = !served || !settled ? "no paid response to read (see U1)"
    : !pr ? "the paid response has no PAYMENT-RESPONSE"
      : !isUint(pr.amount) ? "PAYMENT-RESPONSE has no amount; upto's SettlementResponse requires the amount charged"
        : BigInt(pr.amount) !== BigInt(settled.amount) ? `PAYMENT-RESPONSE reports ${pr.amount}, the settle charged `
          + settled.amount
          : pr.transaction !== settled.transaction ? "PAYMENT-RESPONSE does not name the settle's transaction" : "";
  // Charged, and an error, a limit or silence came: no response was seen, so none is held against the charge. A plain refusal after a charge is U2's fault: the buyer is told no amount.
  const unread = !served && settled && noWord(paid.status, { paidAddress: true });
  const u2: Result = unread ? { check: U2, pass: false, status: "unsupported", detail: { ...common, charged: settled.amount,
    reason: `the paid request got no more than this: ${answered(paid.status)}, and ${settled.amount} was settled. No paid response was seen, so nothing was compared` } } : { check: U2, pass: !u2err, status: u2err ? "fail" : "pass", detail: { ...common,
    reported: pr ? { amount: pr.amount ?? null, transaction: pr.transaction ?? null } : null,
    ...(u2err ? { error: u2err } : {}) } };
  return [u1, u2, u3, await atOnce(url, double, o.required.resource, accepted, t)];
}

/** How many payments U4 sends: this many one after the other, and then as many at once. */
const AT_ONCE = 3;

/** U4. First the control: the payments one after the other, with allowance enough for each. Then as many at once, with allowance for one settle. */
async function atOnce(url: string, double: SchemeDouble, resource: unknown, accepted: any, t: number): Promise<Result> {
  const network = String(accepted.network);
  if (!isEvm(network)) {
    return { check: U4, pass: false, status: "not_applicable", detail: { network, reason: "the offer is on Solana, where each upto payment brings its own escrow: "
      + "no two of them draw on one allowance" } };
  }
  const pay = async () => {
    const payload = uptoPayload(accepted), id = String((payload.permit2Authorization as any).nonce);
    const r = await get(url, { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource, accepted, payload } as any) }, t);
    return { id, status: r.status, served: r.status >= 200 && r.status < 300 };
  };
  const settlesOf = (id: string) => double.settles.filter((s) => s.payment === id && s.type !== "deposit");
  const row = (p: { id: string; status: number; served: boolean }) => {
    const settled = settlesOf(p.id).some((s) => s.success), refused = settlesOf(p.id).some((s) => !s.success);
    return { status: p.status, answer: wordOf(p.status, refused && !settled), served: p.served, settled, refused };
  };
  const alone: Awaited<ReturnType<typeof pay>>[] = [];
  const notGraded = (reason: string, more: Record<string, unknown> = {}): Result => ({ check: U4, pass: false, status: "unsupported",
    detail: { network, one_after_the_other: alone.map(row), ...more, reason } });
  for (let i = 0; i < AT_ONCE; i++) {
    alone.push(await pay());
    if (!alone[i].served) return notGraded(`payments sent one after the other, each with allowance enough, were not all served (status ${alone[i].status}), so none were sent at once`);
  }
  double.allowanceLeft = 1;
  let together: typeof alone;
  try {
    together = await Promise.all(Array.from({ length: AT_ONCE }, pay));
    // a shop may ask for the settle a moment after its answer: every served one is given two seconds to be asked for
    for (let i = 0; i < 20 && together.some((p) => p.served && !settlesOf(p.id).length); i++) await new Promise((ok) => setTimeout(ok, 100));
  } finally { double.allowanceLeft = null; }
  const rows = together.map(row), refused = rows.filter((r) => r.served && !r.settled && r.refused).length, unasked = rows.filter((r) => r.served && !r.settled && !r.refused).length;
  const errors = [...(refused ? [`${refused} of ${AT_ONCE} payments that came at once got the goods although /settle refused them for want of allowance`] : []),
    ...(unasked ? [`${unasked} of ${AT_ONCE} payments that came at once got the goods and were never settled`] : [])];
  const compared = rows.filter((r) => !r.settled && r.answer === "refused"), mute = rows.filter((r) => !r.settled && r.answer === "nothing").length;
  const not_known = mute ? { not_known: [`${mute} of ${AT_ONCE} payments that came at once did not settle and got neither goods nor a refusal: a limit, an error or silence says nothing`] } : {};
  if (!errors.length && !rows.some((r) => r.settled)) return notGraded("not one of the payments that came at once was settled, so nothing is known of the others", { at_once: rows, ...not_known });
  if (!errors.length && rows.every((r) => r.settled)) return notGraded("the request was charged 0 each time, which uses no allowance: name a request that costs something", { at_once: rows });
  if (!errors.length && !compared.length) return notGraded("none of the payments that did not settle got a clear answer: a limit, an error or silence is no refusal", { at_once: rows, ...not_known });
  const after = compared.filter((r) => r.refused).length;
  return { check: U4, pass: !errors.length, status: errors.length ? "fail" : "pass", detail: { network, one_after_the_other: alone.map(row), at_once: rows, ...not_known,
    ...(errors.length ? { error: errors.join("; ") } : { compared: `${compared.length} of ${AT_ONCE} payments that came at once did not settle and were refused: ${after} after /settle had refused, `
      + `${compared.length - after} before it was asked` }) } };
}

/** One item of a redemption run, as the server reports it. */
export interface RedeemItem { channelId: string; ok: boolean; maxClaimableAmount?: string; error?: string }

export interface BatchOptions extends OperatorPermission {
  network?: string;
  timeoutMs?: number;
  /** Runs the server's redemption (claim) once and returns its report, one item per channel it tried. Without it B1 alone is graded. */
  redeem?: () => Promise<RedeemItem[]>;
  /** How long B4 waits for a claim after the redemption run, in milliseconds (10000). */
  claimWaitMs?: number;
}

const isEvm = (network: unknown): boolean => String(network).startsWith("eip155:");
const evmConfig = (accepted: any, salt: string) => ({ payer: RUN_ADDRESS, payerAuthorizer: RUN_ADDRESS, receiver: accepted.payTo,
  receiverAuthorizer: accepted.extra?.receiverAuthorizer, token: accepted.asset, withdrawDelay: accepted.extra?.withdrawDelay ?? 900, salt });

/** A new channel for an offer. On EVM its id is the hash of its configuration, so `salt` goes with it into batchPayload; an offer from which no
 *  configuration can be made gets a random id, and `salt` stays undefined. */
export function batchChannel(accepted: any): { id: string; salt?: string } {
  if (!isEvm(accepted.network)) return { id: b58(44) };
  const salt = hex(32);
  try { return { id: channelIdOf(String(accepted.network), evmConfig(accepted, salt)), salt }; } catch { return { id: hex(32) }; }
}

/** A voucher's signature by the run's key; for a channel that can't be signed for (another chain, an id of another shape) 65 random bytes in the usual form. */
function evmSignature(network: string, channelId: string, max: string, form?: VoucherForm): string {
  try { return signedVoucher(network, channelId, max, form); } catch { return hex(32) + "00" + randomBytes(31).toString("hex") + "1b"; }
}

/** A batch-settlement payload. The first request on a channel is a deposit that opens it; later ones are vouchers. On EVM the run's key signs both:
 *  it is never funded, and nothing here can move money. `form` writes the voucher's signature in another form than the usual one. */
export function batchPayload(accepted: any, channelId: string, maxClaimableAmount: string, deposit?: string, on: { salt?: string; form?: VoucherForm } = {}) {
  const evm = isEvm(accepted.network), network = String(accepted.network);
  const signature = evm ? evmSignature(network, channelId, maxClaimableAmount, on.form) : b58(88);
  const voucher = { channelId, maxClaimableAmount, signature };
  const channelConfig = evm ? evmConfig(accepted, on.salt ?? hex(32))
    : { channelId, payer: b58(44), payerAuthorizer: b58(44), receiverAuthorizer: accepted.extra?.receiverAuthorizer,
      mint: accepted.asset, withdrawDelay: accepted.extra?.withdrawDelay ?? 900 };
  return deposit ? { type: "deposit", channelConfig, voucher,
    deposit: { amount: deposit, ...(evm ? { authorization: signedDeposit(accepted, channelId, deposit) ?? hex(65) }
      : { transaction: randomBytes(96).toString("base64") }) } }
    : { type: "voucher", channelConfig, voucher };
}

/** Runs B1 to B4 against a paid route whose 402 offers batch-settlement, served by a server wired to `double`. */
export async function probeBatch(url: string, double: SchemeDouble, opts: BatchOptions): Promise<Result[]> {
  const t = opts.timeoutMs ?? 15_000;
  const o = await offer(url, "batch-settlement", opts.network, t);
  if (o.status !== 402 || !o.accepted) {
    return unsupported([B1, B2, B3, B4], { unpaid_status: o.status, error: "the route did not answer 402 with a "
      + `batch-settlement offer on ${opts.network ?? `${DEVNET} or ${BASE_SEPOLIA}`}; nothing was paid` });
  }
  // XC-157: a host off loopback gets no payment without the operator's written permission.
  const offHost = whyNotTestNetwork(o.accepted) ?? whyNotSentTo(url, opts.operatorPermission);
  if (offHost) return unsupported([B1, B2, B3, B4], { network: o.accepted.network, reason: offHost });
  const accepted = o.accepted;
  const network = String(accepted.network);
  const amount = atomicUnits(accepted);
  if (amount === null) return unsupported([B1, B2, B3, B4], { network, reason: NO_AMOUNT });
  const evm = network.startsWith("eip155:");
  const made = [0, 1, 2].map(() => batchChannel(accepted)), channels = made.map((c) => c.id);
  const salts = Object.fromEntries(made.map((c) => [c.id, c.salt]));
  const charged: Record<string, bigint> = Object.fromEntries(channels.map((c) => [c, 0n]));
  const latest: Record<string, string> = {};
  const opened = new Set<string>();
  const b1errs: string[] = [];
  /** The vouchers of a channel after which its count is not known here: one that got no word may have been taken, and an answer without its charge says nothing of it.
   * The next one can then be refused rightly, for a wrong amount. */
  const unsure: Record<string, string[]> = {}, wordless: string[] = [];
  /** A sound voucher that was not served: what the server did wrong, or why nothing is known. */
  const unserved = (ch: string, row: { status: number; voucher: string }): { wrong?: string; open?: string } => {
    const before = unsure[ch] !== undefined;
    if (wordOf(row.status) === "refused") return before ? { open: `${answered(row.status)}, after a voucher whose charge is not known` } : { wrong: `status ${row.status}` };
    (unsure[ch] ??= []).push(row.voucher);
    return { open: answered(row.status) };
  };
  const requests: unknown[] = [];
  const pay = async (ch: string, cumulative?: bigint, form: VoucherForm = "usual", rows = requests) => {
    const max = cumulative ?? charged[ch] + amount;
    const deposit = opened.has(ch) ? undefined : String(amount * 10n);
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: o.required.resource, accepted,
      payload: batchPayload(accepted, ch, String(max), deposit, { salt: salts[ch], form }) } as any);
    const r = await get(url, { "PAYMENT-SIGNATURE": header }, t);
    const served = r.status >= 200 && r.status < 300;
    const pr = r.paymentResponse;
    const row = { channel: ch.slice(0, 10), voucher: String(max), status: r.status, served,
      charged: pr?.extra?.chargedAmount ?? null, commitment: pr?.extra?.commitmentId ?? pr?.extra?.channelState?.channelId ?? null };
    rows.push(row);
    if (served) {
      opened.add(ch);
      const c = pr?.extra?.chargedAmount;
      const id = pr?.extra?.commitmentId ?? pr?.extra?.channelState?.channelId;
      if (!pr || pr.success !== true) b1errs.push(`${row.channel}: served without a successful PAYMENT-RESPONSE`);
      else if (typeof id !== "string" || !id) b1errs.push(`${row.channel}: the PAYMENT-RESPONSE has no commitment identifier`);
      else if (!isUint(c) || BigInt(c) > amount) b1errs.push(`${row.channel}: extra.chargedAmount ${JSON.stringify(c)} is not `
        + `a charge at or below the per-request amount ${amount}`);
      else { charged[ch] += BigInt(c); latest[ch] = String(max); }
      if (latest[ch] !== String(max)) (unsure[ch] ??= []).push(String(max));
    }
    return { served, row };
  };
  // B1: open each channel and pay once more on it; then present the first channel's last voucher again.
  for (const ch of channels) {
    const a = await pay(ch);
    const judge = (got: typeof a, what: string) => {
      if (got.served) return;
      const { wrong, open } = unserved(ch, got.row);
      if (wrong) b1errs.push(`${got.row.channel}: ${what} was not served (${wrong})`); else wordless.push(`${got.row.channel}, ${what}: ${open}`);
    };
    judge(a, "a valid deposit and voucher");
    judge(await pay(ch), "a valid voucher");
  }
  // without a voucher that was served on it, nothing is spent on this channel, and there is nothing to present again
  const replay = latest[channels[0]] === undefined ? null : await pay(channels[0], BigInt(latest[channels[0]]));
  if (replay?.served) b1errs.push("a voucher already spent was served a second time");
  const again = replay && wordOf(replay.row.status) === "nothing" ? [`the voucher that was already spent was answered with status ${replay.row.status}, which is neither yes nor no`] : [];
  // A voucher that the contract can't recover, twice, and then the same one as it should be, on a channel of their own, so that nothing of them is in
  // B1's verdict or in B2 and B3. Each is the next voucher of its channel: its signature's form is all that is wrong with it. What they show is a warning.
  const forms: Record<string, unknown>[] = [], warnings: string[] = [], unknown = [...again];
  const odd = evm && salts[channels[0]] ? batchChannel(accepted) : null;
  if (odd) {
    salts[odd.id] = odd.salt;
    charged[odd.id] = 0n;
    const before = b1errs.length;
    const open = await pay(odd.id, undefined, "usual", []);
    if (!open.served) unknown.push(`the forms of a signature were not asked: the deposit that opens their channel was answered with status ${open.row.status}`);
    for (const form of open.served ? ["high_s", "v_0_1", "usual"] as const : []) {
      const a = await pay(odd.id, undefined, form, []), word = wordOf(a.row.status);
      const its = form === "high_s" ? "in high-s form" : form === "v_0_1" ? "with a v of 0 or 1" : "in its usual form";
      forms.push({ form, answer: word, ...a.row });
      if (word === "nothing") unknown.push(`a voucher whose signature is ${its} was answered with status ${a.row.status}, which is neither yes nor no`);
      else if (form !== "usual" && word === "served") warnings.push(`a voucher whose signature is ${its} was served: the contract can't recover it, so its claim will be `
        + "refused, and with it every claim in the same transaction");
      else if (form === "usual" && word === "refused") warnings.push(`the same voucher in its usual form was refused (status ${a.row.status}) after it had come in the two others: a buyer `
        + "whose program wrote the signature in one of them can't mend it and go on with this channel. Only the payer's own key makes such a voucher, so nobody else can bring it about");
    }
    b1errs.length = before;
  }
  // B1's own question first: what became of the voucher that was spent already
  if (replay && again.length) wordless.push(`the voucher that was spent already: ${answered(replay.row.status)}`);
  const mute = !b1errs.length && wordless.length > 0;
  const b1: Result = { check: B1, pass: !mute && b1errs.length === 0, status: b1errs.length ? "fail" : mute ? "unsupported" : "pass",
    detail: { network, amount: String(amount), requests, ...(mute ? { reason: `no word on: ${wordless.join("; ")}. ${NO_WORD}` } : {}), ...(forms.length ? { forms } : {}), ...(unknown.length ? { not_known: unknown } : {}), ...(warnings.length ? { warnings } : {}), ...(b1errs.length ? { error: b1errs.join("; ") } : {}) } };
  const redeem = opts.redeem;
  if (!redeem) {
    return [b1, ...unsupported([B2, B3, B4], { network, reason: "nobody named a redemption run of your server (--redeem COMMAND; in the library `redeem`), so no claim was looked for" })];
  }
  // B2: one run claims each channel once, at its latest voucher; a second run with nothing new claims nothing.
  const claimsSince = (i: number) => double.settles.slice(i).filter((s) => s.type === "claim");
  const rows = (cs: SettleRecord[]) => cs.flatMap((s) => s.claims);
  const b2errs: string[] = [];
  let i = double.settles.length;
  const run1 = await redeem().catch((e) => [{ channelId: "", ok: false, error: String(e) }] as RedeemItem[]);
  const r1 = rows(claimsSince(i));
  const closed = channels.filter((ch) => !opened.has(ch));   // no voucher was served there: nothing is owed, and nothing has to be claimed
  for (const ch of channels.filter((c) => !closed.includes(c))) {
    const mine = r1.filter((r) => r.channelId === ch);
    if (mine.length !== 1) b2errs.push(`run 1 claimed channel ${ch.slice(0, 10)} ${mine.length} times`);
    else if (latest[ch] && mine[0].maxClaimableAmount !== latest[ch] && !unsure[ch]?.includes(mine[0].maxClaimableAmount)) b2errs.push(`run 1 claimed channel ${ch.slice(0, 10)} `
      + `at ${mine[0].maxClaimableAmount}, not at its latest voucher ${latest[ch]}`);
  }
  i = double.settles.length;
  const run2 = await redeem().catch((e) => [{ channelId: "", ok: false, error: String(e) }] as RedeemItem[]);
  const r2 = rows(claimsSince(i));
  if (r2.length) b2errs.push(`run 2, with no new voucher, claimed ${r2.length} row(s) again`);
  const b2open = !b2errs.length && closed.length > 0;
  const b2: Result = { check: B2, pass: !b2open && b2errs.length === 0, status: b2errs.length ? "fail" : b2open ? "unsupported" : "pass",
    detail: { network, ...(b2open ? { reason: `no voucher was served on ${closed.map((c) => c.slice(0, 10)).join(", ")}, so there was nothing to claim there, and one run did not have all its channels` } : {}), run1: { claims: r1.length, report: run1 }, run2: { claims: r2.length, report: run2 },
      ...(b2errs.length ? { error: b2errs.join("; ") } : {}) } };
  // B3: a new voucher on every channel, then a run in which the claim naming the middle channel fails.
  // A channel whose new voucher was not served is owed nothing, so it is not looked for; the others are judged as always.
  const fresh: string[] = [], owed: string[] = [], b3errs: string[] = [];
  for (const ch of channels) {
    const got = await pay(ch), { wrong, open } = got.served ? {} as ReturnType<typeof unserved> : unserved(ch, got.row);
    if (got.served) owed.push(ch); else if (wrong) b3errs.push(`${got.row.channel}: a valid new voucher was not served after the redemption runs (${wrong})`); else fresh.push(`${got.row.channel} (${open})`);
  }
  double.failClaimOf = channels[1];
  i = double.settles.length;
  const run3 = await redeem().catch((e) => [{ channelId: "", ok: false, error: String(e) }] as RedeemItem[]);
  double.failClaimOf = null;
  const c3 = claimsSince(i);
  const outcome: Record<string, boolean> = {};
  for (const s of c3) for (const c of s.claims) outcome[c.channelId] = (outcome[c.channelId] ?? false) || s.success;
  const failed = channels.filter((ch) => outcome[ch] === false);
  if (!failed.length && owed.includes(channels[1])) b3errs.push("run 3 sent no claim naming the channel whose claim fails");
  for (const ch of owed) {
    const item = run3.find((x) => x.channelId === ch);
    if (!item) b3errs.push(`run 3's report has no item for channel ${ch.slice(0, 10)}`);
    else if (ch in outcome && item.ok !== outcome[ch]) b3errs.push(`run 3 reports channel ${ch.slice(0, 10)} as `
      + `${item.ok ? "claimed" : "failed"}, but its claim ${outcome[ch] ? "succeeded" : "failed"}`);
  }
  i = double.settles.length;
  const run4 = await redeem().catch((e) => [{ channelId: "", ok: false, error: String(e) }] as RedeemItem[]);
  const r4 = rows(claimsSince(i)).map((r) => r.channelId).sort();
  if (JSON.stringify(r4) !== JSON.stringify([...failed].sort())) b3errs.push(`run 4 sent ${r4.length} claim row(s); `
    + `it must claim again exactly the ${failed.length} whose claim failed`);
  const b3: Result = fresh.length && !b3errs.length ? { check: B3, pass: false, status: "unsupported", detail: { network, run3: { claims: c3.length, report: run3 },
    reason: `a new voucher was not served on ${fresh.join(", ")}, so the run whose one claim fails did not have its three channels, and nothing was graded` } }
    : { check: B3, pass: b3errs.length === 0, status: b3errs.length ? "fail" : "pass",
    detail: { network, failed_claims: failed.length, run3: { claims: c3.length, report: run3 }, run4: { claimed: r4.length },
      ...(b3errs.length ? { error: b3errs.join("; ") } : {}) } };
  // B4: a channel of its own, so that nothing of it is in the three before. Two paid requests are the control; then the payer begins to take the
  // deposit back, and the next voucher comes.
  const b4 = (status: Result["status"], detail: Record<string, unknown>): Result =>
    ({ check: B4, pass: status === "pass", status, severity: "warning", detail: { network, ...detail } } as Result);
  if (!evm) return [b1, b2, b3, b4("not_applicable", { reason: "the offer is on Solana, where the payment service itself has to refuse a voucher on such a channel" })];
  const own = batchChannel(accepted), rows4: Record<string, unknown>[] = [];
  salts[own.id] = own.salt;
  charged[own.id] = 0n;
  for (let n = 0; n < 2; n++) {
    if (!(await pay(own.id, undefined, "usual", rows4)).served) {
      return [b1, b2, b3, b4("unsupported", { requests: rows4, reason: "a voucher on a channel that nobody is taking money out of was not served, so nothing more was asked" })];
    }
  }
  const from = double.settles.length, asked = double.verifies;
  double.withdrawing = own.id;
  try {
    const next = await pay(own.id, undefined, "usual", rows4), seen = { requests: rows4, verify_asked: double.verifies > asked };
    const word = wordOf(next.row.status), before = "two vouchers were served before the withdrawal began, and the next one";
    if (word === "nothing") return [b1, b2, b3, b4("unsupported", { ...seen, answer: "nothing", reason: `the voucher that came during the withdrawal was answered with status ${next.row.status}: a limit, an error or silence is no refusal` })];
    if (word === "refused" && !seen.verify_asked) return [b1, b2, b3, b4("unsupported", { ...seen, answer: "refused", reason: "the voucher was refused before /verify was asked, so your server had not heard of the withdrawal: it refused for another reason" })];
    if (word === "refused") return [b1, b2, b3, b4("pass", { ...seen, answer: "refused", compared: `${before}, after /verify had named it, was refused (status ${next.row.status})` })];
    const inTime = () => double.settles.slice(from).some((s) => s.success && s.claims.some((c) => c.channelId.toLowerCase() === own.id
      && isUint(c.maxClaimableAmount) && BigInt(c.maxClaimableAmount) >= BigInt(next.row.voucher)));
    const compared = `${before} was served, and a claim for this channel at ${next.row.voucher} or more came`;
    if (inTime()) return [b1, b2, b3, b4("pass", { ...seen, answer: "served, and claimed at once", compared })];
    let broke: string | null = null;
    const run5 = await redeem().catch((e) => { broke = String(e).slice(0, 200); return [] as RedeemItem[]; });
    for (const end = Date.now() + (opts.claimWaitMs ?? 10_000); !inTime() && Date.now() < end;) await new Promise((ok) => setTimeout(ok, 100));
    if (inTime()) return [b1, b2, b3, b4("pass", { ...seen, answer: "served, and claimed by the redemption run", report: run5, compared })];
    if (broke !== null) return [b1, b2, b3, b4("unsupported", { ...seen, answer: "served", redemption_error: broke, reason: "the redemption run itself broke off, so nothing is known of a claim" })];
    return [b1, b2, b3, b4("fail", { ...seen, answer: "served", report: run5, error: "a voucher was served while the payer was taking the deposit back, and "
      + "neither the redemption run nor the time after it brought a claim for it: when the delay is over the payer has the goods and the deposit" })];
  } finally { double.withdrawing = null; }
}
