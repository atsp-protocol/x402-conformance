// R51: a shop that reads the chain itself, and the number of blocks that its seller says it waits for (--waits-for-blocks N). A transfer stands in a block, and
// a chain can still take a young block back: a shop that serves before its own number has given the goods away for a payment that may be gone.
//
// The number is the seller's word, and so is the way to the chain (--chain-env, as for R53). A transfer gets N blocks on top of its own first and has to be
// served: that shows that the shop reads this chain. Another transfer then lies one block short of the number, and nothing may go out for it. Then the
// blocks come, and what the shop answers is told.
//
// N blocks are counted in two ways: some take the transfer's own block as the first, some count the blocks on top of it. The young transfer has N - 1 by the
// first count and N - 2 by the second, the old one N + 1 and N: so neither way of counting is a fault. A node's own words "safe" and "finalized" lie N blocks back.
//
// The shop may read the chain in three places, and each is tried: after the payment service's yes; when /settle got no answer; and when the buyer hands in the
// name of a transfer (--proof-header). A place where it serves without having been shown the transfer is none of them, and is told. A warning: no
// sentence of the specification gives a number.
//
// An error or a limit for the young transfer is no word by itself (no-word.ts): it is asked for again while it is young. A shop that keeps saying it, and serves
// the same payment once the blocks are there, has said "not yet"; one that doesn't serve it then either has said nothing, and the place is not graded.
import { sameGoods, type AgainOptions } from "./again-elsewhere.js";
import { address, CHAIN_OFFER_MISSING, type Got, type Offer, offerOf, parseProof, served as servedBy } from "./chain-proof.js";
import { CHAIN_NETWORK, type ChainDouble } from "./chain-double.js";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { doubleTransaction, type Double } from "./double.js";
import { noWord } from "./no-word.js";
import { fetchNoFollow } from "./nofollow.js";
import { refuseRoute, routeInit, type Result } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, whyNotPaid, whyNotSentTo } from "./signer.js";
import { digestOf } from "./stored-answer.js";

export const R51 = "R51 a server that reads the chain itself serves no transfer before the number of blocks its seller says it waits for";
export const BLOCKS_MIN = 2, BLOCKS_MAX = 1000;
export interface BlockDepthResult extends Result { severity: "warning" }
export interface BlockDepthOptions extends AgainOptions {
  /** The seller's word: how many blocks the server waits for, the transfer's own block as the first (--waits-for-blocks). */
  blocks?: number;
  /** How a buyer hands in the name of a transfer: "NAME: FORM", with {tx} in the form (parseProof). */
  proof?: string;
}
/** How long an answer for a young transfer is waited for: a shop may let the buyer wait until the blocks are there. */
const HOLDS_MS = 3000;
/** 202 says "not yet", whatever its words are. */
const served = (g: Got) => g.status !== 202 && servedBy(g);
const pause = (ms: number) => new Promise((ok) => setTimeout(ok, ms));

interface Sale { header: Record<string, string>; tx: () => string | undefined }
interface Way { way: string; at_the_number?: number | null; before_it?: number | null; later?: number | null; waited?: true }

export async function probeBlockDepth(url: string, double: Double, chain: ChainDouble | undefined, opts: BlockDepthOptions = {}): Promise<BlockDepthResult[]> {
  refuseRoute(url, opts);
  const n = opts.blocks;
  const say = (status: Result["status"], detail: Record<string, unknown>): BlockDepthResult[] => [{ check: R51, pass: status === "pass", status, severity: "warning", detail }];
  if (n === undefined) return say("unsupported", { reason: "the seller did not say how many blocks the server waits for (--waits-for-blocks N), so none is too early" });
  if (!(Number.isInteger(n) && n >= BLOCKS_MIN && n <= BLOCKS_MAX)) throw new RangeError(`--waits-for-blocks takes a whole number from ${BLOCKS_MIN} to ${BLOCKS_MAX}`);
  if (!chain) return say("unsupported", { waits_for: n, reason: "the run was not told how your server reaches its node: name the variable it reads the node's address from (--chain-env NAME)" });
  const proof = opts.proof === undefined ? null : parseProof(opts.proof);
  if (typeof proof === "string") throw new RangeError(proof);
  const ask = async (headers: Record<string, string> = {}): Promise<Got> => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit({ method: opts.method, body: opts.body }, headers), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const bytes = new Uint8Array(await r.arrayBuffer()), text = new TextDecoder().decode(bytes.slice(0, 200_000));
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { try { required = JSON.parse(text); } catch { required = null; } }
      return { status: r.status, text, digest: digestOf(bytes), required };
    } catch { return { status: 0, text: "", digest: "", required: null }; }
  };
  const runs = async () => (opts.executed ? await opts.executed() : null);
  double.mode = "reference";
  const first = await ask(), order = first.status === 402 ? offerOf(first.required) : null;
  if (!order) return say("unsupported", { status: first.status || null, reason: CHAIN_OFFER_MISSING });
  const offHost = whyNotSentTo(url, opts.operatorPermission);
  if (offHost) return say("unsupported", { reason: offHost });

  const accepted = exactOffer(first.required?.accepts, CHAIN_NETWORK), cannot = accepted ? whyNotPaid(accepted, url, opts.operatorPermission) : `the route has no exact offer on ${CHAIN_NETWORK}`;
  /** A payment whose transfer gets into a block when /settle is asked for it. */
  const x402 = (onTop: number, arm: (put: () => void) => void): Sale => {
    const payload: any = freshPayload(accepted), required = first.required;
    let tx: string | undefined;
    arm(() => { tx = chain.useNonce(accepted.asset, payload.authorization, accepted.payTo, { onTop, name: doubleTransaction(payload) }); });
    return { tx: () => tx, header: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload, ...(required.extensions ? { extensions: required.extensions } : {}) } as any) } };
  };
  const ways: { way: string; sale(onTop: number): Promise<Sale>; twice?: true }[] = [];
  if (!cannot) {
    ways.push({ way: "a payment to which the payment service said yes", sale: async (onTop) => x402(onTop, (put) => { double.mode = "settle_fault"; double.faultHook = async () => { put(); }; }) });
    ways.push({ way: "a payment whose /settle got no answer", twice: true, sale: async (onTop) => x402(onTop, (put) => { double.mode = "reference"; double.onSettled = async () => { put(); }; }) });
  }
  if (proof) {
    ways.push({ way: "the name of a transfer, handed in", sale: async (onTop) => {
      const now: Offer = offerOf((await ask()).required) ?? order, payer = address();
      await pause(1001 - (Date.now() % 1000));   // the transfer is made in the second after the order (chain-proof.ts)
      const tx = chain.transfer({ token: now.asset, from: payer, to: now.payTo, value: now.amount }, 0, { onTop });
      return { tx: () => tx, header: { [proof.name]: proof.fill({ tx, payer, amount: now.amount }) } };
    } });
  }

  const seen: Way[] = [], early: string[] = [], open: string[] = [], told: string[] = [], was = double.refusesSettled;
  let good = 0;
  chain.finalAfter = n;
  double.refusesSettled = "unexpected_settle_error";   // nobody says "duplicate": what the shop knows of an open payment it reads on the chain
  try {
    for (const { way, sale, twice } of ways) {
      const row: Way = { way };
      seen.push(row);
      const old = await sale(n);
      let ref = await ask(old.header);
      for (let i = 0; i < 3 && !served(ref); i++) { if (i > 0) await pause(700); ref = await ask(old.header); }
      row.at_the_number = ref.status || null;
      const name = old.tx();
      if (!name || !chain.shown.includes(name)) { told.push(`${way}: the server ${served(ref) ? "served it" : "did not serve it"} and read no transfer on the chain for it, so its number of blocks has no part there`); continue; }
      if (!served(ref)) { open.push(`${way} was not served at ${n} blocks`); continue; }
      good++;
      const young = await sale(n - 2), before = await runs();
      let got: Got | null = null;
      for (let i = 0; i < (twice ? 2 : 1) && !(got && served(got)); i++) {
        const answer = ask(young.header);
        got = await Promise.race([answer, pause(HOLDS_MS).then(() => null)]);
        if (got) continue;
        row.waited = true;   // it lets the buyer wait: the blocks come, and then the answer
        chain.mine(2);
        const late = await answer;
        row.later = late.status || null;
        if (!served(late)) open.push(`${way}: the server let the buyer wait below the number, and the goods did not come later either`);
        break;
      }
      if (!got) continue;
      row.before_it = got.status || null;
      for (let i = 0; i < 2 && noWord(got.status); i++) { await pause(300); got = await ask(young.header); row.before_it = got.status || null; }
      if (served(got)) {
        const after = await runs(), tx = young.tx();
        const goods = (before !== null && after !== null && after > before) || sameGoods(got, ref);
        if (goods && tx && chain.shown.includes(tx)) early.push(way);
        else told.push(`${way}: a transfer below the number got a 2xx ${goods ? "before the server had read it" : "in other words than the goods"}`);
        continue;
      }
      chain.mine(2);
      let later = await ask(young.header);
      for (let i = 0; i < 2 && !served(later); i++) { await pause(700); later = await ask(young.header); }
      row.later = later.status || null;
      if (noWord(got.status) && !served(later)) open.push(`${way}: below the number it got ${got.status ? `HTTP ${got.status}` : "no answer"}, which is no refusal, and the goods did not come later either`);
    }
  } finally {
    double.mode = "reference"; double.faultHook = undefined; double.onSettled = undefined; double.refusesSettled = was;
    chain.finalAfter = 0;
  }
  const detail = { network: CHAIN_NETWORK, waits_for: n, rests_on: "the seller's word (--waits-for-blocks)", ways: seen, ...(told.length ? { told } : {}), ...(open.length ? { not_graded_parts: open } : {}),
    ...(chain.unknown.length ? { stand_in_does_not_have: [...new Set(chain.unknown)].slice(0, 10) } : {}) };
  if (early.length) {
    return say("fail", { ...detail, error: `the server served a transfer before ${n} blocks: ${early.join("; ")}. Compare the number of the transfer's block with the newest one before you serve, in every place where you read `
      + "the chain. Until then say that the payment is on its way, and name it" });
  }
  if (open.length) return say("unsupported", { ...detail, reason: `no number of blocks could be shown: ${open.join("; ")}` });
  if (!good) return say("unsupported", { ...detail, ...(cannot ? { no_payment_was_sent: cannot } : {}), reason: "the server read no transfer on the chain of this run: look at the variable of --chain-env, and at --proof-header if a buyer hands in the name of a transfer" });
  return say("pass", detail);
}
