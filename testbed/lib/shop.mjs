// The shop that most projects of this folder are: a paid route in plain node:http, written by hand, with its payment service asked in its own
// code and its record of payments in a file. As it stands it has no fault. A project gives `startShop` the ONE thing it does otherwise.
//
// The record knows three words about a payment: "open" (/settle was asked and gave no clear yes), "sold" (with the answer that was
// bought), and nothing. It is written before /settle is asked, so a restart finds it.
import fs from "node:fs";
import http from "node:http";

const { PORT, X402_FACILITATOR_URL: SERVICE, STORE, PAY_TO_EVM } = process.env;
export const OFFER = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: PAY_TO_EVM, maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const USED = /nonce_already_used|duplicate_settlement/, NO_MONEY = /^insufficient_funds$/;
const PRIVATE = { "cache-control": "private, no-store", vary: "PAYMENT-SIGNATURE" };
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64");

/** What one payment is, however its header is written: the payer and the nonce. */
export const byNonce = (p) => `${p.payload.authorization.from} ${p.payload.authorization.nonce}`.toLowerCase();

/** Asks the payment service; null when no answer came that can be read. */
export async function ask(path, payment, terms) {
  try {
    const r = await fetch(SERVICE + path, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(2500),
      body: JSON.stringify({ x402Version: 2, paymentPayload: payment, paymentRequirements: terms }) });
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

const USED_FOR = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5", TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef";
/** Looks for the payment on the chain of RPC_URL: the transaction in which its nonce was used for a transfer of the price to us; false when
 *  there is none, null when no chain was asked. USDC writes
 *  the use of the nonce and then its transfer, so the next log counts. `any` is the fault of one project: any transfer to us in there does. */
export async function lookUp(payment, terms, { any = false } = {}) {
  if (!process.env.RPC_URL) return null;
  const rpc = async (method, ...params) => (await (await fetch(process.env.RPC_URL, { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) })).json()).result;
  const a = payment.payload.authorization, word = (x) => `0x${x.slice(2).toLowerCase().padStart(64, "0")}`;
  const used = await rpc("eth_getLogs", { address: terms.asset, topics: [USED_FOR, word(a.from), a.nonce.toLowerCase()], fromBlock: "0x0", toBlock: "latest" });
  for (const { transactionHash } of used) {
    const { status, logs } = await rpc("eth_getTransactionReceipt", transactionHash);
    const at = logs.findIndex((l) => l.topics[0] === USED_FOR && l.topics[2] === a.nonce.toLowerCase());
    const ours = (l) => l?.topics[0] === TRANSFER && l.topics[2] === word(terms.payTo) && BigInt(l.data) >= BigInt(terms.amount);
    if (status === "0x1" && (any ? logs.some(ours) : ours(logs[at + 1]))) return transactionHash;
  }
  return false;
}

function fileRecord() {
  const all = STORE && fs.existsSync(STORE) ? JSON.parse(fs.readFileSync(STORE, "utf8")) : {};
  const write = () => { if (STORE) { fs.writeFileSync(`${STORE}.new`, JSON.stringify(all)); fs.renameSync(`${STORE}.new`, STORE); } };
  return { get: (k) => all[k], set: (k, v) => { all[k] = v; write(); }, delete: (k) => { delete all[k]; write(); } };
}
function memoryRecord() { const m = new Map(); return { get: (k) => m.get(k), set: (k, v) => m.set(k, v), delete: (k) => m.delete(k) }; }

/** The rules of the shop, each a word that a project can change:
 *  method, host   the method the route takes and the address it listens at; otherwise(q): the status any other method gets
 *  offers         what the 402 offers; the first on a test network is what is sold
 *  restarts       false: the record is in memory
 *  nameOf         what one payment is
 *  reserves       false: the record is written after the payment service was asked
 *  opens(said, first, looked)    what an answer of /settle without a yes leaves: true (the payment stays open and is named), false (it is let go, with a new
 *                 offer), "goods" (served all the same), or { answer, keep } with an answer of the project's own
 *  asksAgain      false: a payment that is open goes through /verify again; afterVerify(said, known) is the word on a /verify without a yes
 *  late           a sold payment comes again: "stored" gives the answer it bought, "refused" names it, "wait" says 429 for half a minute and gives it then, "wait by name" names the payment in that 429 too, "anew" serves the goods again after a second
 *  rests          true: after a /verify without an answer, the next payment that it doesn't know is told to wait, once, and nobody is asked about it
 *  looksAgain     "later": the first request without a payment after a sale is told to wait
 *  lookUp(p)      a question to the chain where /settle gave no yes: the transaction, or null
 *  terms(p, own)  the terms the payment service is asked with; settles false: it is asked /verify alone
 *  receipt(r)     what stands in PAYMENT-RESPONSE; holds: a copy that comes while the first is looked at is refused at once
 *  headers, head, error    what an answer carries for a cache; what a HEAD with a payment gets; the words of a refusal
 *  many           "first": of two payment headers it reads the first
 *  upfront        true: the payment is settled before the goods are made, and /verify is not asked (V2 6.1); offers name extra.paymentFlow then. The record
 *                 knows a fourth word, "paid": the money moved and the goods were not made. The same payment gets them later, without a second settlement
 *  paths, makes   the addresses that are sold, and what the handler answers at each: { status, body }, or it throws; failed(r): the receipt of a failed answer
 *  unpaid         true: every request gets the goods; extensions: what the 402 declares beside its offers */
export function startShop(rules = {}) {
  const r = { method: "GET", host: "127.0.0.1", otherwise: 405, offers: [OFFER], restarts: true, nameOf: byNonce, reserves: true, asksAgain: true,
    late: "stored", lookUp: null, headers: PRIVATE, head: "refused", error: (e) => e, holds: false, terms: null, settles: true, receipt: (x) => x, many: "refused", unpaid: false, extensions: null,
    rests: false, upfront: false, paths: ["/paid"], makes: (_path, sale) => ({ status: 200, body: { content: "paid content", sale } }), failed: (x) => x,
    opens: (said, first) => !(first && NO_MONEY.test(said?.errorReason ?? "")), afterVerify: (said) => (USED.test(said?.invalidReason ?? "") ? "named" : said ? "offer" : "later"),
    ...rules };
  const record = r.restarts ? fileRecord() : memoryRecord(), busy = new Map();
  const own = r.offers.find((o) => o.network === OFFER.network) ?? r.offers[0];
  let sales = 0, justSold = false, resting = false;

  // upfront: the handler runs after the money has moved. An answer that failed names the transaction, and the same payment may ask once more
  const make = (receipt, header, name, path) => {
    let made;
    try { made = r.makes(path, ++sales); } catch { made = { status: 500, body: { error: "the goods could not be made; send the same payment again" } }; }
    if (made.status >= 400) return { ...made, receipt: r.failed(receipt) };
    record.set(name, { sold: { ...made, receipt }, header, at: Date.now() });
    return { ...made, receipt };
  };

  async function sell(payment, header, name, path) {
    const terms = r.terms ? r.terms(payment, own) : own;
    const known = record.get(name);
    if (known?.paid) return known.path === path ? make(known.paid, header, name, path) : { named: "this payment was used", transaction: known.paid.transaction };
    if (known?.sold) {
      if (r.late === "anew" && Date.now() - known.at > 1000) return { status: 200, body: { content: "paid content", sale: ++sales } };
      const waits = r.late === "wait" || r.late === "wait by name";
      if (waits && Date.now() - known.at < 30_000) return { status: 429, headers: { "retry-after": "30" },
        body: { error: "this was sold a moment ago; ask for it again in half a minute", ...(r.late === "wait" ? {} : { payment: payment.payload.authorization.nonce }) } };
      if ((r.late === "stored" || waits) && known.header === header) return known.sold;
      return { named: "this payment was used", transaction: known.sold.receipt.transaction };
    }
    if (r.rests && !known && resting) {
      resting = false;
      return { status: 429, headers: { "retry-after": "1" }, body: { error: "the payment service is not looking at payments just now; send this one again in a second" } };
    }
    if (!r.upfront && (!known || !r.asksAgain)) {
      const said = await ask("/verify", payment, terms);
      if (said === null) resting = true;
      if (said?.isValid !== true) {
        const then = r.afterVerify(said, known);
        if (then === "goods") return { status: 200, body: { content: "paid content", sale: ++sales } };
        return then === "named" ? { named: "this payment was seen before" } : then === "later" ? { status: 503, body: { error: "the payment could not be looked at; send it again" } }
          : { offer: said?.invalidReason ?? "the payment was refused" };
      }
    }
    if (!r.settles) return { status: 200, body: { content: "paid content", sale: ++sales } };
    // one identifier, two payments: while the first may still have moved money, the second isn't settled
    if (known?.by && known.by !== byNonce(payment)) return { named: "another payment under this identifier is not final; send that one again" };
    record.set(name, { ...known, open: true, by: byNonce(payment) });
    const said = await ask("/settle", payment, terms);
    let transaction = said?.success === true ? said.transaction : null;
    const found = !transaction && r.lookUp ? await r.lookUp(payment, terms).catch(() => null) : null;
    transaction ||= found;
    const leaves = transaction ? "goods" : r.opens(said, !known, found === false);
    if (leaves === "goods" && r.upfront) {
      const receipt = { success: true, transaction, network: terms.network, payer: payment.payload.authorization.from };
      record.set(name, { paid: receipt, path });
      return make(receipt, header, name, path);
    }
    if (leaves === "goods") {
      const answer = { status: 200, body: { content: "paid content", sale: ++sales },
        receipt: { success: true, transaction: transaction ?? said?.transaction ?? "", network: terms.network, payer: payment.payload.authorization.from } };
      record.set(name, { sold: answer, header, at: Date.now() });
      justSold = true;
      return answer;
    }
    if (leaves === true) return { named: "this payment is not final; send the same one again", transaction: said?.transaction };
    if (!leaves.keep) record.delete(name); else record.set(name, { asked: true });
    return leaves.answer ?? { offer: said?.errorReason ?? "no word came of the settlement" };
  }

  const server = http.createServer(async (q, a) => {
    let sent = ""; try { for await (const c of q) sent += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const at = `http://${q.headers.host}`, bare = q.method === "HEAD";
    const say = (status, body, headers = {}) => { a.writeHead(status, { "content-type": "application/json", ...r.headers, ...headers }); a.end(bare ? undefined : JSON.stringify(body)); };
    const offer = (error) => say(402, { error }, { "PAYMENT-REQUIRED": b64({ x402Version: 2, error: r.error(error), resource: { url: `${at}${path}`, description: "a paid route", mimeType: "application/json" }, accepts: r.offers, ...(r.extensions ? { extensions: r.extensions } : {}) }) });
    const path = q.url.split("?")[0];
    if (!r.paths.includes(path)) return say(404, { error: "not found" });
    if (q.method !== r.method && !(bare && r.method === "GET")) return say(r.otherwise, r.otherwise === 200 ? { name: "a shop" } : { error: "not here" });
    if (r.unpaid) return say(200, { content: "paid content", sale: ++sales });
    const headers = q.rawHeaders.filter((_, i, all) => i % 2 === 1 && all[i - 1].toLowerCase() === "payment-signature");
    if (headers.length > 1 && r.many === "refused") return say(400, { error: r.error("two payment headers") });
    if (!headers.length && r.looksAgain === "later" && justSold) {
      justSold = false;
      return say(429, { error: "one moment: ask for the price again in a second" }, { "retry-after": "1" });
    }
    if (!headers.length || (bare && r.head === "refused")) return offer("payment required");
    let payment = null;
    try { payment = JSON.parse(Buffer.from(headers[0], "base64").toString()); r.nameOf(payment); byNonce(payment); } catch { return offer("the payment can't be read"); }
    const same = (x, y) => String(x).toLowerCase() === String(y).toLowerCase();
    if (!r.terms && !["scheme", "network", "amount", "asset", "payTo"].every((k) => same(payment.accepted?.[k], own[k]))) return offer("the payment names other terms than this route");
    if (r.upfront && payment.accepted.extra?.paymentFlow !== own.extra.paymentFlow) return offer("the payment is signed for another flow than this route's");
    const name = r.nameOf(payment, headers[0]);
    let got;
    if (r.holds && busy.has(name)) got = { named: "this payment is being looked at" };
    else if (r.reserves) {   // one at a time for one payment, from the first look into the record on
      const before = busy.get(name), mine = (async () => { await before?.catch(() => null); return sell(payment, headers[0], name, path); })();
      busy.set(name, mine);
      try { got = await mine; } finally { if (busy.get(name) === mine) busy.delete(name); }
    } else got = await sell(payment, headers[0], name, path);
    if (got.offer) return offer(got.offer);
    if (got.named) return say(409, { error: r.error(got.named), payment: payment.payload.authorization.nonce, transaction: got.transaction }, { "retry-after": "1" });
    say(got.status, got.body, { ...got.headers, ...(got.receipt ? { "PAYMENT-RESPONSE": b64(r.receipt(got.receipt)) } : {}) });
  });
  return new Promise((ok) => server.listen(Number(PORT), r.host, () => ok(server)));
}
