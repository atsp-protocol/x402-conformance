// What this repository tells people to copy, played against the stories in which money gets lost. A payment service and a chain
// of made-up logs in USDC's order, both on this machine: no key that holds anything, no network.
//
// THE RULES, whatever a shop is made of:
//   1  no goods without money
//   2  no new offer to a buyer who has paid and has nothing (and 3: a buyer who follows that offer is charged twice)
//   4  whoever has paid is served, or is told which payment it is about; a shop that can ask the chain serves
//   5  when nobody was charged and nobody can be any more, an offer comes again
//   6  one payment that comes eight times at once is asked of /settle once
import crypto from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { keccak256, toHex } from "viem";
import { signedExactPayload } from "../src/signer.js";

export const NETWORK = "eip155:84532";
export const RULES = { 1: "goods without money", 2: "a new offer to a buyer who has paid and has nothing", 3: "charged twice", 4: "paid, and neither served nor told which payment",
  "4c": "paid, and never served although it can ask the chain", 5: "nobody was charged, and no offer comes again", 6: "one payment was asked of /settle more than once at the same time" } as const;
export type Rule = keyof typeof RULES;
const USED = keccak256(toHex("AuthorizationUsed(address,bytes32)")), TRANSFER = keccak256(toHex("Transfer(address,address,uint256)"));
const word = (address: string) => `0x${"0".repeat(24)}${address.slice(2).toLowerCase()}`, random = () => `0x${crypto.randomBytes(32).toString("hex")}`;

export interface Said { goods: boolean; offer: boolean; named: boolean; text: string }
export interface Payment { header: string; nonce: string }
export interface Shop { url?: string; offer(): Promise<any>; pay(p: Payment): Promise<Said>; close(): Promise<void> | void }
/** lookUp: it was given a node to ask. memory: its record doesn't survive a restart. fails: the rows it is known to fail, "story | order": rules. */
export interface Seller { name: string; lookUp?: boolean; memory?: boolean; fails?: Record<string, Rule[]>; start(service: string, node: string, store: string): Promise<Shop> }

type First = "paid" | "lost" | "pending" | "to himself" | "nothing" | "no funds" | "no funds at settle";
/** The stock service names a used nonce before an empty purse; another may look at the balance first. */
export const ORDERS = ["the nonce first", "the balance first"] as const;
export type Order = (typeof ORDERS)[number];
export const STORIES: Record<string, { first: First; late?: true; crash?: true; atOnce?: number; anew?: true }> = {
  "paid at once": { first: "paid" },
  "the answer was lost, and the money moved": { first: "lost" },
  "the same, and the buyer comes back when the payment's time is over": { first: "lost", late: true },
  "the same, and the shop was started anew in between": { first: "lost", crash: true },
  "the same, started anew and late": { first: "lost", crash: true, late: true },
  "pending, then refused inside the one request, and the money moved": { first: "pending" },
  "no answer, and the payer used the nonce for himself, beside another payment to the shop": { first: "to himself" },
  "no answer, nothing moved, and the payment's time is over": { first: "nothing", late: true },
  "refused, the payer has no money": { first: "no funds" },
  "refused at /settle alone: the payer's money went after /verify said yes": { first: "no funds at settle" },
  "the same payment eight times at once": { first: "paid", atOnce: 8 },
  "the answer was lost, and then a new payment under the same payment identifier": { first: "lost", anew: true },
};
/** A story is played against the second order of the service as well when money moves in it before the shop hears a yes. */
export const rows = () => Object.keys(STORIES).flatMap((story) => ORDERS.filter((o) => o === ORDERS[0] || (["lost", "pending"].includes(STORIES[story].first) && !STORIES[story].anew))
  .map((order) => ({ story, order, key: order === ORDERS[0] ? story : `${story} | ${order}` })));

const listen = async (handler: (q: http.IncomingMessage, r: http.ServerResponse) => Promise<unknown>) => {
  // A story kills its shop, also in the middle of what the shop asks here: that request ends, and the program goes on. Anything else is thrown.
  const s = http.createServer((q, r) => { handler(q, r).catch((e) => { if (!(q.destroyed && !q.complete)) throw e; }); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, close: () => { s.closeAllConnections(); s.close(); } };
};
const read = async (q: http.IncomingMessage) => { let t = ""; for await (const c of q) t += c; return t ? JSON.parse(t) : {}; };

/** The payment service and the chain behind it. Its book (who was paid what) is the truth of a story; the suite's checks have no part in it. */
export async function world() {
  const used = new Set<string>(), empty = new Set<string>(), txs: { hash: string; logs: any[] }[] = [];
  let first: First = "paid", order: Order = ORDERS[0], asked = 0, late = false, moved = 0, atOnce = 0, waiting: (() => void)[] = [], settleNow = 0, settleMost = 0;
  const book = (a: any, token: string, to: string, beside: any[] = []) => {
    const hash = random(), money = `0x${BigInt(a.value).toString(16).padStart(64, "0")}`;
    const logs = [{ topics: [USED, word(a.from), a.nonce.toLowerCase()], data: "0x" }, { topics: [TRANSFER, word(a.from), word(to)], data: money }, ...beside];
    txs.push({ hash, logs: logs.map((l, i) => ({ address: token.toLowerCase(), logIndex: toHex(i), transactionHash: hash, ...l })) });
    used.add(a.nonce); empty.add(a.from.toLowerCase());   // the payer had the price and no more
    return hash;
  };
  const service = await listen(async (q, r) => {
    const say = (o: unknown) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
    if (q.url === "/supported") return say({ kinds: [{ x402Version: 2, scheme: "exact", network: NETWORK }], extensions: [], signers: {} });
    const body = await read(q), a = body.paymentPayload.payload.authorization, token = body.paymentRequirements.asset, payer = a.from;
    // In the second order the payer had the price and no more; in the first he has plenty, so that a second payment of his goes through.
    const poor = first === "no funds" || (order === ORDERS[1] && empty.has(payer.toLowerCase())), spent = used.has(a.nonce);
    const why = late ? "invalid_exact_evm_payload_authorization_valid_before" : order === ORDERS[0]
      ? (spent ? "invalid_exact_evm_nonce_already_used" : poor ? "insufficient_funds" : "") : (poor ? "insufficient_funds" : spent ? "invalid_exact_evm_nonce_already_used" : "");
    if (q.url === "/verify") {
      if (atOnce) { await new Promise<void>((ok) => { waiting.push(ok); if (waiting.length >= atOnce) { waiting.splice(0).forEach((f) => f()); } else setTimeout(() => waiting.splice(0).forEach((f) => f()), 300); }); }
      return say(why ? { isValid: false, invalidReason: why, payer } : { isValid: true, payer });
    }
    const no = (errorReason: string, transaction = "") => say({ success: false, errorReason, transaction, network: NETWORK, payer });
    settleNow++; settleMost = Math.max(settleMost, settleNow);
    try {
      if (atOnce) await new Promise((ok) => setTimeout(ok, 200));
      if (asked++ === 0 && first !== "paid") {
        if (first === "no funds" || first === "no funds at settle") return no("insufficient_funds");
        if (first === "lost" || first === "pending") { const hash = book(a, token, a.to); moved++; if (first === "pending") return no("settlement_pending", hash); }
        if (first === "to himself") {   // his other payment to the shop, of another nonce, stands in the same transaction
          const money = `0x${BigInt(a.value).toString(16).padStart(64, "0")}`;
          book(a, token, payer, [{ topics: [USED, word(payer), random()], data: "0x" }, { topics: [TRANSFER, word(payer), word(a.to)], data: money }]);
        }
        return void q.socket.destroy();
      }
      if (first === "no funds at settle") return no("insufficient_funds");
      if (why || used.has(a.nonce)) return no(why || "invalid_exact_evm_nonce_already_used");
      const hash = book(a, token, a.to); moved++;
      say({ success: true, transaction: hash, network: NETWORK, payer });
    } finally { settleNow--; }
  });
  const node = await listen(async (q, r) => {
    const { id, method, params } = await read(q), find = (hash: string) => txs.find((t) => t.hash === hash);
    const logs = (f: any) => txs.flatMap((t) => t.logs).filter((l) => l.address === f.address.toLowerCase() && f.topics.every((t: string, i: number) => l.topics[i] === t.toLowerCase()));
    // The chain's own clock: two seconds a block; once the payment's time is over, the latest block lies a day ahead.
    const clock = (n: number) => toHex(Math.floor(Date.now() / 1000) + (late ? 86_400 : 0) - (0x100 - n) * 2);
    const result = method === "eth_chainId" ? "0x14a34" : method === "eth_blockNumber" ? "0x100" : method === "eth_getBlockByNumber" ? { number: params[0], timestamp: clock(Number(params[0])) }
      : method === "eth_getLogs" ? logs(params[0])
      : method === "eth_call" ? `0x${(txs.some((t) => t.logs.some((l) => l.topics[2] === `0x${params[0].data.slice(-64)}`.toLowerCase())) ? "1" : "0").padStart(64, "0")}`
      : find(params[0]) ? { status: "0x1", blockNumber: "0xf0", logs: find(params[0])!.logs } : null;
    r.setHeader("content-type", "application/json"); r.end(JSON.stringify({ jsonrpc: "2.0", id, result }));
  });
  return { service: service.url, node: node.url,
    begin: (f: First, o: Order, n = 0) => { first = f; order = o; atOnce = n; asked = 0; late = false; moved = 0; settleMost = 0; used.clear(); empty.clear(); txs.length = 0; },
    timeIsOver: () => { late = true; }, moved: () => moved, settledAtOnce: () => settleMost, close: () => { service.close(); node.close(); } };
}
type World = Awaited<ReturnType<typeof world>>;

/** One story in one shop: the rules it broke; an empty list is right. The buyer sends the same payment four times; if an offer came and no goods, it follows the offer once. */
export async function play(w: World, seller: Seller, story: string, order: Order, store: string): Promise<{ wrong: Rule[]; seen: Said[]; notAsked?: true }> {
  const { first, late, crash, atOnce, anew } = STORIES[story];
  w.begin(first, order, atOnce);
  let shop = await seller.start(w.service, w.node, store);
  try {
    const required = await shop.offer(), accepted = required.accepts.find((a: any) => a.network === NETWORK);
    // The one second charge that no chain stops: only a shop that takes a payment identifier can tell it from another purchase.
    const known = required.extensions?.["payment-identifier"], id = `pay_${crypto.randomBytes(16).toString("hex")}`;
    if (anew && !known) return { wrong: [], seen: [], notAsked: true };
    const extensions = anew ? { extensions: { ...required.extensions, "payment-identifier": { ...known, info: { ...(known.info ?? {}), id } } } } : {};
    const sign = (): Payment => { const payload: any = signedExactPayload(accepted);
      return { header: Buffer.from(JSON.stringify({ x402Version: 2, resource: required.resource, accepted, payload, ...extensions })).toString("base64"), nonce: payload.authorization.nonce }; };
    const p = sign(), seen: Said[] = [];
    if (anew) {
      for (const one of [p, sign(), p]) seen.push(await shop.pay(one));
      return { wrong: w.moved() > 1 ? [3] : seen.some((s) => s.offer) ? [2] : [], seen };
    }
    if (atOnce) seen.push(...await Promise.all(Array.from({ length: atOnce }, () => shop.pay(p))));
    else for (let i = 0; i < 4; i++) {
      seen.push(await shop.pay(p));
      if (i > 0) continue;
      if (late) w.timeIsOver();
      if (crash) { await shop.close(); shop = await seller.start(w.service, w.node, store); }
    }
    const wrong: Rule[] = [], goods = seen.some((s) => s.goods), moved = w.moved(), served = seen.findIndex((s) => s.goods);
    if (goods && !moved) wrong.push(1);
    if (moved && seen.some((s, i) => s.offer && (served < 0 || i < served))) {
      wrong.push(2);
      if (!late) { await shop.pay(sign()); if (w.moved() > 1) wrong.push(3); }   // the buyer takes the offer: a second payment
    }
    if (first === "paid" && !goods) wrong.push(4);
    if (moved && !goods && seller.lookUp && !(crash && seller.memory)) wrong.push("4c");
    else if (moved && !goods && !seen.some((s) => s.named)) wrong.push(4);
    if (!moved && (first.startsWith("no funds") || (first === "nothing" && seller.lookUp)) && !seen.some((s) => s.offer)) wrong.push(5);
    if (atOnce && w.settledAtOnce() > 1) wrong.push(6);
    return { wrong, seen };
  } finally { await shop.close(); }
}

/** A shop that answers over HTTP at `url`. */
export function httpShop(url: string, close: () => Promise<void> | void, init: { method?: string; headers?: Record<string, string>; body?: string } = {}): Shop {
  return { url, close,
    offer: async () => JSON.parse(Buffer.from((await fetch(url, init)).headers.get("payment-required")!, "base64").toString()),
    pay: async (p) => {
      const r = await fetch(url, { ...init, headers: { ...init.headers, "PAYMENT-SIGNATURE": p.header } }), text = await r.text(), receipt = r.headers.get("payment-response");
      return { goods: r.ok, offer: r.headers.has("payment-required") || /"accepts"\s*:/.test(text), text: `${r.status} ${text.slice(0, 160)}`,
        named: `${text} ${receipt ? Buffer.from(receipt, "base64").toString() : ""}`.toLowerCase().includes(p.nonce.toLowerCase()) || /"transaction":"0x[0-9a-f]{64}"/.test(text) };
    } };
}
