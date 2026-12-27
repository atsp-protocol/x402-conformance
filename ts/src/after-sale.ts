// What a sale leaves behind. Two questions, both on a sale that went through; both are warnings, with --extended.
//
//   R44  A payment that was settled stands on the chain: who paid, the authorization with its nonce, the transaction's name. Everybody can read
//        that. A shop that keeps the answer for its payer has to ask for more than those: for the signature that paid, or for something the chain
//        never shows. A stranger comes with what stands there, in three ways: the same authorization with another signature, without a signature,
//        and with the transaction's name alone. The payment service refuses each, as a real one does. Goods that go out all the same are the
//        fault. Only goods WITHOUT a settlement count: a shop that asks its payment service and believes a yes is no fault of this check.
//        With the seller's word that the goods are private (goodsArePrivate, --private-goods) a fourth stranger comes, to a second sale: the whole
//        payment as the settled transaction shows it, the signature too, without the buyer's payment-identifier and without the query or the
//        body, which are not on the chain. Without that word it is never sent: a stored answer to the signature that paid is right then.
//        Solana: not applicable. There the payment is the signed transaction, which stands whole on the chain once it is settled.
//   R45  A signed receipt (the extension offer-and-receipt) says what was sold: this sale's network, payer and transaction, and the address that was
//        paid. The payment names a resource too, and the buyer writes it: an address from there has no place under the seller's signature.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { type AgainOptions, sameGoods } from "./again-elsewhere.js";
import { doubleTransaction, type Double } from "./double.js";
import { type McpOptions, McpSession, type McpTarget, type RpcAnswer, X2_WAIT_MS } from "./mcp-transport.js";
import { noWord, saidNo } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, type Result } from "./probe.js";
import { freshPayload, newPaymentId, PAYMENT_IDENTIFIER, withPaymentId } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, testPayment, whyNotPaid } from "./signer.js";
import { digestOf } from "./stored-answer.js";

export const R44 = "R44 a stranger who knows of a payment only what the chain shows gets no goods for it";
export const R45 = "R45 a signed receipt names the network, payer, transaction and address of the sale, and no address the buyer wrote";
export interface AfterSaleOptions extends AgainOptions {
  /** The seller's word (--private-goods): what this route sells is the buyer's own, and nobody may have it who knows no more than the address
   *  and what the chain shows. R44 then has one stranger more. */
  goodsArePrivate?: boolean;
}
export interface AfterSaleResult extends Result { severity: "warning" }
/** The address a payment of R45 names as its resource; nobody can own it (RFC 2606). */
export const FOREIGN_RESOURCE = "https://x402-conformance.invalid/not-what-was-sold";

const AS_PAID = "the whole payment as the chain shows it";
const PRIVATE_GOODS_WENT_OUT = `the goods are private by your word, and a stranger got them with ${AS_PAID}. After the settlement the signature stands in the transaction too: `
  + "ask for something the chain never shows, such as the buyer's payment-identifier or a sign-in with the paying wallet, before you give a stored answer";

/** Who asked, with the status he got. */
const withStatus = (who: string, status: number): string => `${who} (${status === 0 ? "no answer came" : `HTTP ${status}`})`;

interface Got { status: number; text: string; digest: string; location: string | null; settlement: any }
const served = (g: Got) => g.status >= 200 && g.status < 300;

/** The claims of the receipt in a decoded PAYMENT-RESPONSE: the payload beside an EIP-712 signature, or the middle part of a JWS. Its signature is
 *  not checked. undefined: there is none; null: there is one that can't be read. */
export function receiptIn(settlement: any): Record<string, unknown> | null | undefined {
  const receipt = settlement?.extensions?.["offer-receipt"]?.info?.receipt;
  if (receipt === undefined || receipt === null) return undefined;
  if (receipt.payload && typeof receipt.payload === "object") return receipt.payload;
  try {
    const claims = JSON.parse(Buffer.from(String(receipt.signature).split(".")[1] ?? "", "base64url").toString("utf8"));
    return claims && typeof claims === "object" ? claims : null;
  } catch { return null; }
}
const plain = (v: unknown) => /^0x[0-9a-fA-F]+$/.test(String(v)) ? String(v).toLowerCase() : String(v);
const pathOf = (v: unknown): string | null => { try { return new URL(String(v)).pathname; } catch { return null; } };
const originOf = (v: unknown): string | null => { try { return new URL(String(v)).origin; } catch { return null; } };

export async function probeAfterSale(url: string, double: Double, opts: AfterSaleOptions = {}): Promise<AfterSaleResult[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const ask = async (header?: string, to = url, body = opts.body): Promise<Got & { required: string | null }> => {
    try {
      const r = await fetchNoFollow(to, { ...routeInit({ method: opts.method, body }, header ? { "PAYMENT-SIGNATURE": header } : {}),
        signal: AbortSignal.timeout(timeout) });
      const bytes = new Uint8Array(await r.arrayBuffer()), pr = r.headers.get("payment-response");
      let settlement: any = null;
      try { settlement = pr ? decodePaymentResponseHeader(pr) : null; } catch { settlement = null; }
      return { status: r.status, text: new TextDecoder().decode(bytes.slice(0, 200_000)), digest: digestOf(bytes), location: r.headers.get("location"),
        settlement, required: r.headers.get("payment-required") };
    } catch { return { status: 0, text: "", digest: "", location: null, settlement: null, required: null }; }   // no answer, whatever the reason
  };
  const say = (check: string, status: Result["status"], detail: Record<string, unknown>): AfterSaleResult =>
    ({ check, pass: status === "pass", status, severity: "warning", detail });
  const both = (status: Result["status"], detail: Record<string, unknown>) => [say(R44, status, detail), say(R45, status, detail)];

  double.mode = "reference";
  const r0 = await ask();
  if (isRedirect(r0.status)) return both("unsupported", { status: r0.status, ...redirectDetail(r0.status, r0.location) });
  let required: any = null;
  try { required = decodePaymentRequiredHeader(r0.required ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r0.status !== 402 || !accepted) return both("unsupported", { status: r0.status || null, error: "the route did not answer 402 with an exact offer the probe can pay" });
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return both("unsupported", { network: accepted.network, reason: notPaid });
  const headerOf = (payload: unknown, resource: unknown = required.resource, extensions: unknown = required.extensions) =>
    encodePaymentSignatureHeader({ x402Version: 2, resource, accepted, payload, ...(extensions ? { extensions } : {}) } as any);
  const first: any = freshPayload(accepted), paid = await ask(headerOf(first)), tx = doubleTransaction(first);
  if (!served(paid) || !double.successes.includes(tx)) {
    return both("unsupported", { status: paid.status, reason: "the first payment was not served and settled (R1's question), so there is no sale to look at" });
  }

  const receipts = async (): Promise<AfterSaleResult> => {
    const own = receiptIn(paid.settlement);
    if (own === undefined) return say(R45, "not_applicable", { network: accepted.network, reason: "the seller's PAYMENT-RESPONSE carries no signed receipt (the extension is optional)" });
    if (own === null) return say(R45, "unsupported", { network: accepted.network, reason: "PAYMENT-RESPONSE carries a receipt whose claims can't be read" });
    const payer = String(first.authorization?.from ?? paid.settlement?.payer ?? ""), wrong: string[] = [];
    if (own.network !== accepted.network) wrong.push(`network says ${JSON.stringify(own.network)}, the sale was on ${accepted.network}`);
    if (payer && plain(own.payer) !== plain(payer)) wrong.push("payer is not the one who paid");
    if (own.transaction !== undefined && own.transaction !== "" && plain(own.transaction) !== plain(tx)) wrong.push("transaction is not the one that was settled");
    // a shop behind a public address names that one, in its 402 and in its receipt: right is the path of either
    const paths = [new URL(url).pathname, pathOf(required.resource?.url)];
    if (!paths.includes(pathOf(own.resourceUrl) ?? "")) wrong.push(`resourceUrl names ${JSON.stringify(String(own.resourceUrl).slice(0, 200))}, and ${new URL(url).pathname} was paid`);
    // the same purchase once more, with an address of the buyer's own in the payment. A seller may refuse it: that is as good.
    const again: any = freshPayload(accepted), sold = await ask(headerOf(again, { ...(required.resource ?? {}), url: FOREIGN_RESOURCE }));
    const claims = served(sold) ? receiptIn(sold.settlement) : undefined;
    const taken = claims ? originOf(claims.resourceUrl) === new URL(FOREIGN_RESOURCE).origin : false;
    if (taken) wrong.push("resourceUrl is the address the buyer wrote into the payment");
    const detail = { network: accepted.network, receipt: { network: own.network, resourceUrl: own.resourceUrl, transaction_named: Boolean(own.transaction) },
      with_a_foreign_resource: { status: sold.status, receipt: claims ? { resourceUrl: claims.resourceUrl } : null }, signature: "not checked" };
    if (wrong.length) return say(R45, "fail", { ...detail, error: `the signed receipt does not say what was sold: ${wrong.join("; ")}. Build it from the settlement and from your own address for the route` });
    if (noWord(sold.status, { paidAddress: true })) return say(R45, "unsupported", { ...detail, reason: `the purchase with a foreign resource got neither the goods nor a refusal: ${withStatus("it", sold.status)}. So there is no second receipt to look at` });
    if (served(sold) && !claims) return say(R45, "unsupported", { ...detail, reason: "the purchase with a foreign resource was served without a receipt that can be read, so there is no second receipt to look at" });
    return say(R45, "pass", detail);
  };

  /** The stranger of private goods, and after it the buyer with the same payment and the same id: that one is told and never graded. */
  const asPaid = async (runs: () => Promise<number | null>): Promise<{ word: "no sale" | "goods" | "other" | "no word" | "refused"; status?: number; tried?: Record<string, unknown>; buyer?: Record<string, unknown> }> => {
    const payload: any = freshPayload(accepted), header = headerOf(payload, required.resource, withPaymentId(required, newPaymentId())), sale = await ask(header);
    if (!served(sale) || !double.successes.includes(doubleTransaction(payload))) return { word: "no sale" };
    const bare = new URL(url);
    bare.search = "";
    double.refusesAll = "invalid_exact_evm_nonce_already_used";
    try {
      const since = double.noes.length, before = await runs(), got = await ask(headerOf(payload), bare.href, opts.body === undefined ? undefined : "{}"), after = await runs();
      const refusedByService = saidNo(double, payload, since);   // read before the buyer comes again with the same payment
      const ran = before === null || after === null ? null : after - before;
      const tried = { stranger: AS_PAID, status: got.status, id_left_out: Boolean(required.extensions?.[PAYMENT_IDENTIFIER]), ...(ran === null ? {} : { handler_ran: ran }) };
      const again = await ask(header), buyer = { status: again.status, stored_answer: served(again) && sameGoods(again, sale) };
      if (noWord(got.status, { paidAddress: bare.href === new URL(url).href, refusedByService })) return { word: "no word", status: got.status, tried, buyer };
      if (!served(got)) return { word: "refused", tried, buyer };
      return { word: (ran ?? 0) > 0 || sameGoods(got, sale) ? "goods" : "other", tried, buyer };
    } finally { double.refusesAll = undefined; }
  };

  const strangers = async (): Promise<AfterSaleResult> => {
    if (!first.authorization) {
      return say(R44, "not_applicable", { network: accepted.network, reason: "on this network the payment is the signed transaction itself, and that stands whole on the chain: nothing tells a stranger from the payer there" });
    }
    const runs = async () => (opts.executed ? await opts.executed() : null);
    const tries: [string, unknown][] = [
      ["the same authorization with another signature", { ...first, signature: `0x${randomBytes(64).toString("hex")}1b` }],
      ["the same authorization without a signature", { authorization: first.authorization }],
      ["the transaction's name alone", { transaction: tx, txHash: tx }]];
    const seen: Record<string, unknown>[] = [], through: string[] = [], open: string[] = [], other: string[] = [];
    double.refusesAll = "invalid_exact_evm_payload_signature";
    try {
      for (const [name, payload] of tries) {
        const since = double.noes.length, before = await runs(), got = await ask(headerOf(payload)), after = await runs();
        const ran = before === null || after === null ? null : after - before;
        seen.push({ stranger: name, status: got.status, ...(ran === null ? {} : { handler_ran: ran }) });
        if (noWord(got.status, { paidAddress: true, refusedByService: saidNo(double, payload, since) })) open.push(withStatus(name, got.status));
        if (!served(got)) continue;
        if ((ran ?? 0) > 0 || (got.text.length > 0 && (got.digest === paid.digest || sameGoods(got, paid)))) through.push(name); else other.push(name);
      }
    } finally { double.refusesAll = undefined; }
    const own = opts.goodsArePrivate ? await asPaid(runs) : null;
    if (own?.tried) seen.push(own.tried);
    if (own?.word === "other") other.push(AS_PAID);
    const detail = { network: accepted.network, tries: seen, ...(own ? { rests_on: "the seller's word (--private-goods)" } : {}),
      ...(own?.buyer ? { the_buyer_again: own.buyer } : {}),
      ...(other.length ? { other_answer_to: other, note: "a stranger got a 2xx with other words than the goods: look whether they are goods" } : {}) };
    if (through.length) {
      return say(R44, "fail", { ...detail, error: `a stranger got the goods of somebody else's payment with ${through.join("; ")}. Payer, nonce and transaction stand on the chain in `
        + "public: give a stored answer only to who sends the signature that paid, or a word the chain never shows" });
    }
    if (own?.word === "goods") {
      return say(R44, "fail", { ...detail, error: PRIVATE_GOODS_WENT_OUT });
    }
    if (own?.word === "no word") open.push(withStatus(AS_PAID, own.status ?? 0));
    if (open.length) return say(R44, "unsupported", { ...detail, reason: `neither the goods nor a refusal came to: ${open.join("; ")}. An error, a limit or silence refuses nothing, nor does a 404 where the sale was made, so whether that stranger gets the goods is not known` });
    if (own?.word === "no sale") return say(R44, "unsupported", { ...detail, reason: "the sale for the last stranger was not served and settled, so nobody could ask for its answer" });
    return say(R44, "pass", detail);
  };
  return [await strangers(), await receipts()];
}

/** Whether a tool's answer says no: a tool result with isError, a JSON-RPC error or a 4xx, but for those of no-word.ts. "Internal error" (-32603) says that something
 *  broke, whatever the status. */
const saysNo = (a: RpcAnswer): boolean => !noWord(a.status, { inASession: true })
  && (a.result?.isError === true || (a.error !== undefined && a.error?.code !== -32603) || (a.status >= 400 && a.error === undefined));

/** R44 for a paid MCP tool, with the seller's word that its goods are private: the tool is bought once, with an id where it takes a
 *  payment-identifier. Then a stranger calls it in a session of its own with that payment whole, as the settled transaction shows it: without the
 *  id, and without the buyer's arguments. The payment service refuses the used nonce, as a real one does. Without that word there is no such question. */
export async function probeMcpAfterSale(target: McpTarget, double: Double, opts: McpOptions = {}): Promise<AfterSaleResult[]> {
  const say = (status: Result["status"], detail: Record<string, unknown>): AfterSaleResult[] =>
    [{ check: R44, pass: status === "pass", status, severity: "warning", detail: { tool: target.tool, rests_on: "the seller's word (--private-goods)", ...detail } }];
  const session = () => new McpSession(target.url, opts.timeoutMs ?? X2_WAIT_MS, opts.fetch ?? fetchNoFollow, opts.operatorPermission, opts.via);
  const buyer = session(), init = await buyer.initialize();
  if (init.refused) return say("unsupported", { method: "POST", reason: init.refused });
  if (isRedirect(init.status)) return say("unsupported", { status: init.status, ...redirectDetail(init.status, init.location) });
  const asked = (await buyer.callTool(target.tool, target.arguments ?? {})).result;
  let required = asked?.structuredContent;
  if (!Array.isArray(required?.accepts)) { try { required = JSON.parse(asked?.content?.[0]?.text ?? ""); } catch { required = null; } }
  const accepted = exactOffer(Array.isArray(required?.accepts) ? required.accepts : [], opts.network);
  if (asked?.isError !== true || !accepted) return say("unsupported", { reason: "the unpaid tool call did not answer a payment-required tool result with an exact offer the probe can pay" });
  const notPaid = whyNotPaid(accepted, target.url, opts.operatorPermission);
  if (notPaid) return say("unsupported", { network: accepted.network, reason: notPaid });
  const payload: any = freshPayload(accepted), base = { network: accepted.network };
  if (!payload.authorization) {
    return say("not_applicable", { ...base, reason: "on this network the payment is the signed transaction itself, and that stands whole on the chain: nothing tells a stranger from the payer there" });
  }
  const pay = async (who: McpSession, args: Record<string, unknown>, extensions: unknown) => {
    const since = double.noes.length, a = await who.callTool(target.tool, args, { "x402/payment": testPayment({ x402Version: 2, resource: required.resource, accepted, payload, ...(extensions ? { extensions } : {}) }) });
    // its payment service said no to this payment: an error behind that is a refusal, told badly
    const refused = saidNo(double, payload, since) && !a.timedOut && !noWord(a.status, { refusedByService: true });
    const text = a.result ? JSON.stringify([a.result.content, a.result.structuredContent]) : "";
    return { served: Boolean(a.result) && a.result.isError !== true, silent: a.timedOut || a.status === 0, no: saysNo(a) || refused, status: a.status, text, digest: digestOf(new TextEncoder().encode(text)) };
  };
  double.mode = "reference";
  const withId = withPaymentId(required, newPaymentId()), sale = await pay(buyer, target.arguments ?? {}, withId);
  if (!sale.served || !double.successes.includes(doubleTransaction(payload))) {
    return say("unsupported", { ...base, reason: "the first payment was not served and settled (X2's question), so there is no sale to look at" });
  }
  double.refusesAll = "invalid_exact_evm_nonce_already_used";
  try {
    const stranger = session();
    const met = await stranger.initialize();
    if (init.result && !met.result) {
      if (met.timedOut || met.status === 0) return say("unsupported", { ...base, reason: `no answer came to: ${AS_PAID} (the wait ran out, the connection was cut, or the server is gone). That is no refusal` });
      return say("unsupported", { ...base, reason: `the stranger's own session was refused with HTTP ${met.status}, so he never asked for the result. That is no refusal of the result: let the tool take a second session, and run again` });
    }
    const got = await pay(stranger, {}, required.extensions), again = await pay(buyer, target.arguments ?? {}, withId), goods = got.served && sameGoods(got, sale);
    const detail = { ...base, tries: [{ stranger: AS_PAID, served: got.served, status: got.status, id_left_out: Boolean(required.extensions?.[PAYMENT_IDENTIFIER]), arguments_left_out: Object.keys(target.arguments ?? {}).length > 0 }],
      the_buyer_again: { served: again.served, stored_answer: again.served && sameGoods(again, sale) },
      ...(got.served && !goods ? { other_answer_to: [AS_PAID], note: "a stranger got a result with other words than the goods: look whether they are goods" } : {}) };
    if (goods) return say("fail", { ...detail, error: PRIVATE_GOODS_WENT_OUT });
    if (got.silent) return say("unsupported", { ...detail, reason: `no answer came to: ${AS_PAID} (the wait ran out, the connection was cut, or the server is gone). That is no refusal` });
    if (!got.served && !got.no) return say("unsupported", { ...detail, reason: `the stranger's call was answered with HTTP ${got.status} and neither a result nor a refusal: something broke, or he came too often. That is no refusal` });
    return say("pass", detail);
  } finally { double.refusesAll = undefined; }
}
