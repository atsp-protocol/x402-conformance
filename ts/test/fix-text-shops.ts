// A SHOP FOR EACH TEXT of docs/FIXES.md that tells a seller what to do around /verify and /settle. The skeleton below is a shop that knows
// nothing: it verifies, settles, serves on a yes and answers everything else with the offer, as a shop does that nobody told otherwise.
// Each entry adds its own words, and each of them stands here beside the one thing it makes the shop do. The words are looked up on the page
// when the shop is started: what the page doesn't say, the shop doesn't do. NEVER make a shop smarter than its text to get a green: mend the text.
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { findTransferOn } from "../example/find-transfer.js";
import { httpShop, NETWORK, type Payment, type Said, type Seller, type Shop } from "./money-stories.js";
import { behind } from "../src/upstream.js";

export interface Does {
  strict?: true;                       // a yes is a status of 2xx, a body that parses, and `success: true`
  noAnswer?: "hold";                   // a lost or a pending answer: no new offer
  refusals?: "final only";             // a refusal frees the payment on the first try alone, and for a reason that says nobody was charged
  seen?: "hold";                       // "seen before" at /settle is no refusal that frees the payment
  counts?: true;                       // it knows that the stock server may have asked twice
  keepsFreed?: true;                   // a payment that was let go stays in the book: /settle may still say yes to it
  names?: true;                        // the answer names the payment
  keep?: "memory" | "disk" | "after";  // it remembers what it asked /settle for; "after": on the disk only what was paid
  resend?: "settle";                   // a payment that was asked for before goes to /settle again, and not to /verify
  chain?: boolean;                     // it looks the transfer up
  over?: true;                         // the chain says "never": the payment is let go, with a fresh offer
  elsewhere?: true;                    // "seen before" at the first try of all: it bought something else, and is not looked up
  served?: "stored" | "refuse";        // a payment that was served comes again
  reserve?: true;                      // look and reserve in one step, before anything is awaited
  copies?: "wait";                     // a copy waits for the first; else it is refused
  identifier?: true; idHeld?: true;    // it takes a payment-identifier; the id belongs to its first payment as soon as /settle is asked, not only when it was paid
  usedAtVerify?: "hold";               // /verify may refuse a payment because it was paid
  noVerdict?: 503;                     // no verdict of /verify is no refusal
}
/** What a payment service does to THIS entry, beside the plain stories: the form its lost answer or its refusal has. */
export type Fault = "never answers" | "HTML 502" | "503 that says success" | "200, not JSON" | "200, cut off" | "permit2_invalid_nonce" | "invalid_transaction_state"
  | "the first /verify gets no answer" | "/verify gives no verdict the second time";
export interface Entry { words: [quote: string, does: Does][]; /** what it said until 2.2.0, and must not say again */ gone?: [quote: string, does: Does][]; fault?: Fault; tool?: true }

const GO_ON = "When `/settle` gave no clear yes, the payment is not free: name it, make no fresh offer, and go on as under [R18](#r18).";
const SEEN_BEFORE: [string, Does] = ["Serve when you find the transfer to your own address on the chain; until then answer 409, name the payment, and make no new offer.", { seen: "hold", names: true, chain: true }];
export const SHOPS: Record<string, Entry> = {
  R2: { words: [["Reject a payment whose transaction you've already served, or answer it from the record", { served: "refuse" }], SEEN_BEFORE, [GO_ON, { noAnswer: "hold", names: true }]] },
  R3: { fault: "never answers", words: [["Serve only after a well-formed `success: true`.", { strict: true, chain: false }],
    ["Answer 409 or 503 without content, name the payment, say \"send the same one again\", and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R4: { fault: "HTML 502", words: [["Serve nothing on a non-2xx or non-JSON answer.", { strict: true }], ["name the payment and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R5: { fault: "503 that says success", words: [["Check the status code before the body.", { strict: true }], ["serve nothing, name the payment, and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R6: { fault: "200, not JSON", words: [["Parse the body strictly and serve nothing on a parse error.", { strict: true }], ["name the payment and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R7: { fault: "200, cut off", words: [["a body that doesn't parse completely is no yes, and no proof that nothing was charged", { strict: true, noAnswer: "hold" }]] },
  R8: { words: [["let the client send the same payment again. Make no fresh offer", { noAnswer: "hold" }], ["A refusal that comes after a pending answer doesn't free the payment", { refusals: "final only" }]] },
  R9: { fault: "invalid_transaction_state", words: [["When it is a clear refusal of the first `/settle` for this payment, the one answer of the one call that left your server, and its reason is `insufficient_funds`, `invalid_exact_evm_insufficient_balance` or `invalid_exact_evm_insufficient_funds`, nobody was charged, and a fresh offer is right.", { refusals: "final only" }],
    ["is no clear refusal, not even the first time", { seen: "hold" }], ["the money may have moved: name the payment and make no fresh offer", { noAnswer: "hold", names: true }],
    ["asks a second time by itself after `settlement_pending`, and only the second refusal reaches your code", { counts: true }]] },
  R12: { words: [["the key (route and payment id, bound to the payer) before anything is awaited", { identifier: true, idHeld: true }], ["let a request that finds a reservation wait for it and serve the result", { copies: "wait", served: "stored" }],
    ["or when its refusal is final", { refusals: "final only" }], ["After a lost or a pending answer keep it, name the payment and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R13: { words: [["Keep the idempotency record in a store every replica shares, with an atomic reserve", { keep: "disk", reserve: true }]] },
  R14: { words: [["Persist an idempotency record before `/settle`", { keep: "disk" }], ["advertise the `payment-identifier` extension) points to that record", { identifier: true, idHeld: true }],
    ["replay the stored response", { served: "stored" }], ["ask `/settle` again with the same body, as under R18", { resend: "settle" }], SEEN_BEFORE] },
  R18: { words: [["While it is unsure, answer without content: name the payment", { names: true }], ["Make no fresh offer beside it", { noAnswer: "hold" }],
    ["ask `/settle` again with the same body.", { resend: "settle" }], ["A later repeat gets the stored answer, or a refusal with the payment named.", { served: "stored" }],
    ["no other refusal by a later `/settle` proves that nothing was charged", { keep: "memory" }], ["What ends it is the chain. Look the transfer up", { chain: true }],
    ["nobody was charged for this payment, and nobody can be any more, so a fresh offer may go out", { over: true }],
    ["one that was already seen at its first try here bought something else", { elsewhere: true }],
    ["A refusal is final only when you never asked `/settle` for this payment before, you got the answer yourself, and its reason is on your short list of final ones.", { refusals: "final only" }],
    ["Write the payment down before you ask `/settle`, in a store that a restart doesn't empty", { keep: "disk" }],
    ["Look and reserve in one step, before anything is awaited: of many copies one asks `/settle`, and the others get 409 and the payment's name.", { reserve: true }],
    ["it belongs to this payment from then on: a second payment under it waits, or is refused with the first one named", { idHeld: true }],
    ["Count the calls that leave: the stock server asks twice after \"pending\" and shows you the second answer alone.", { counts: true }],
    ["keep the payment you let go: a transfer that turns up after all is served", { keepsFreed: true }]] },
  R20a: { words: [["Declare the `payment-identifier` extension", { identifier: true }], ["serve a retry whose key is in the record from it", { served: "stored" }], [GO_ON, { noAnswer: "hold", names: true }]] },
  R20b: { words: [["serve a resent payment from the idempotency record above", { served: "stored" }], ["a refusal now doesn't free the payment, and no fresh offer goes beside the answer", { refusals: "final only", noAnswer: "hold" }], SEEN_BEFORE] },
  R20c: { words: [["Keep a record keyed by the payment-identifier id", { identifier: true }], ["return the recorded result with its original `PAYMENT-RESPONSE`, or refuse it with 409", { served: "stored" }], [GO_ON, { noAnswer: "hold", names: true }]] },
  R20d: { fault: "the first /verify gets no answer", gone: [["Write the idempotency record after the settlement succeeded, never before the verification.", { keep: "after" }]],
    words: [["When `/verify` gives no answer, say 503 and \"send the same payment again\"", { noVerdict: 503 }], ["hold it with a reservation, in your store and before you ask `/settle`", { reserve: true, keep: "disk" }], ["or when `/settle` refuses and the refusal is final", { refusals: "final only" }],
      ["When `/settle` gave no answer or said pending, keep it, name the payment and make no fresh offer", { noAnswer: "hold", names: true }]] },
  R21: { fault: "permit2_invalid_nonce", words: [["Serve only when your own `/settle` answered success", { strict: true, chain: false }], ["replay it from your own record of that grant", { served: "stored" }],
    ["gave no answer, the refusal may mean that it was paid: make no fresh offer", { noAnswer: "hold" }]] },
  R23: { words: [["Record the settled result when `/settle` succeeds", { served: "stored" }], ["by the payment-identifier `id` or, without one, by the payment itself", { identifier: true }],
    ["If its answer never came, the payment is unsure: no fresh offer, and no refusal frees it", { noAnswer: "hold", refusals: "final only" }]] },
  R27: { fault: "/verify gives no verdict the second time", words: [["503 with `Retry-After` and \"send the same payment again\"", { noVerdict: 503 }],
    ["so don't put a fresh offer beside the refusal: name the payment, and go on as under [R18](#r18)", { usedAtVerify: "hold", names: true, resend: undefined }]] },
  R28: { words: [["Reserve the payment key atomically before any await and settle once", { reserve: true }], ["serve at most one request and answer the copies with 409 and no fresh offer", { served: "refuse" }],
    [GO_ON, { noAnswer: "hold", names: true }]] },
  R35: { words: [["Reserve the payment key atomically before any await and settle once", { reserve: true }], ["let them wait for the first and give each the stored answer", { copies: "wait", served: "stored" }],
    [GO_ON, { noAnswer: "hold", names: true }]] },
  R47: { words: [["when the reason itself is a no to this payment, such as `insufficient_funds`", { refusals: "final only" }], ["for a lost answer, for `settlement_pending` and for a refusal that names a transaction, keep the answer open", { noAnswer: "hold" }]] },
  F6: { fault: "200, cut off", words: [["credit only on a well-formed `success: true` answer", { strict: true, chain: false }], ["serve nothing, make no new offer, and let the same payment be sent again", { noAnswer: "hold" }]] },
  X2: { fault: "503 that says success", tool: true, words: [["return the tool's content only when the settle answered a well-formed success", { strict: true, chain: false }],
    ["When `/settle` refused and the refusal is final as [R18](#r18) says (your first try, an answer you got yourself), that is the payment error with its offers.", { refusals: "final only" }],
    ["name the payment, say \"send the same one again\", and put no `accepts` into the result", { noAnswer: "hold", names: true }]] },
};

export const flat = (s: string) => s.replace(/\s+/g, " ");
/** An entry of the page, whole. */
export const entry = (page: string, id: string): string => `\n${page}`.split(`\n## ${id}\n`)[1]?.split("\n## ")[0] ?? "";
/** What an entry tells a seller to do: not what failed, why it matters, what the check can't see, or what an example does. */
export const advice = (page: string, id: string): string =>
  flat(entry(page, id).split(/\n(?=\*\*)/).filter((p) => !/^\s*\*\*(What|Why|In a working|To copy|The warning|Deprecated)/.test(p)).join("\n"));
/** Where the advice itself sends its reader. */
const follows = (text: string, id: string): string[] => [...new Set([...(/\bR18\b/.test(text) ? ["R18"] : []), ...[...text.matchAll(/(?:[Ss]ame as|as in) (R\d+)/g)].map((m) => m[1])])].filter((x) => x !== id && x in SHOPS);

/** What the shop of an entry does: the words of the texts it is sent to, then its own over them. Words that the page doesn't have do nothing. */
export function doesOf(page: string, id: string, seen: string[] = []): { does: Does; missing: string[]; back: string[] } {
  const text = advice(page, id), { words, gone = [] } = SHOPS[id], stands = ([quote]: [string, Does]) => text.includes(quote);
  const from = follows(text, id).filter((x) => !seen.includes(x)).map((x) => doesOf(page, x, [...seen, id]).does);
  const own = [...words, ...gone].filter(stands).map(([, does]) => does);
  return { does: Object.assign({}, ...from, ...own), missing: words.filter((w) => !stands(w)).map(([q]) => q), back: gone.filter(stands).map(([q]) => q) };
}

const OFFER = { scheme: "exact", network: NETWORK, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const SEEN = /nonce_already_used|duplicate_settlement|permit2_invalid_nonce/, NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_(balance|funds))$/, ID = "payment-identifier";
interface Rec { ref: string; id?: string; asked?: boolean; elsewhere?: boolean; served?: string; busy?: boolean; done?: Promise<void> }
interface Answer { status: number; offer?: string; error?: string; ref?: string; goods?: string }

/** The shop of one entry, over the payment service at `service`; `store` is its file, and a second start finds it. */
function decider(does: Does, service: string, node: string, store: string) {
  const book = new Map<string, Rec>(does.keep && does.keep !== "memory" && fs.existsSync(store) ? JSON.parse(fs.readFileSync(store, "utf8")) : []);
  const save = () => { if (does.keep === "disk" || does.keep === "after") fs.writeFileSync(store, JSON.stringify([...book].filter(([, r]) => r.served || (does.keep === "disk" && r.asked)).map(([k, { busy: _b, done: _d, ...r }]) => [k, r]))); };
  const ask = async (at: string, payment: any): Promise<any> => {   // null: no answer that says anything
    try {
      const r = await fetch(service + at, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload: payment, paymentRequirements: OFFER }), signal: AbortSignal.timeout(1500) });
      const said = JSON.parse(await r.text());
      return (does.strict || at === "/verify") && !r.ok ? null : said;
    } catch { return null; }
  };
  const find = findTransferOn(node, 84532);   // a transaction, or "never" (which is no transaction: nobody was charged and nobody can be), or null: not known
  const hold = (r: Rec): Answer => ({ status: 409, error: "this payment is open; send the same one again", ...(does.names ? { ref: r.ref } : {}) });
  return async (payment: any): Promise<Answer> => {
    if (!payment) return { status: 402, offer: "payment required" };
    const a = payment.payload.authorization, key = `${a.from} ${a.nonce}`.toLowerCase(), id = does.identifier ? payment.extensions?.[ID]?.info?.id : undefined;
    const known = book.get(key), first = id && [...book].find(([k, r]) => k !== key && r.id === id)?.[1];
    if (first) { await first.done; return first.served ? { status: 200, goods: first.served } : hold(first); }
    if (known?.served && does.served) return does.served === "stored" ? { status: 200, goods: known.served } : hold(known);
    if (known?.busy && does.reserve) {
      if (!does.copies) return hold(known);
      await known.done;
      return known.served ? { status: 200, goods: known.served } : hold(known);
    }
    const rec: Rec = known ?? { ref: a.nonce };
    let end!: () => void;
    if (does.reserve) { book.set(key, rec); rec.busy = true; rec.done = new Promise((ok) => { end = ok; }); }
    const offer = (why: string): Answer => { book.delete(key); save(); return { status: 402, offer: why }; };
    const serve = (transaction: string): Answer => { rec.served = JSON.stringify({ content: "paid content", transaction }); if (id) rec.id = id; if (does.keep || does.served) book.set(key, rec); save(); return { status: 200, goods: rec.served }; };
    try {
      if (!(rec.asked && does.resend)) {
        const v = await ask("/verify", payment);
        if (v === null) return does.noVerdict ? { status: 503, error: "no verdict; send the same payment again" } : offer("not verified");
        if (!v.isValid) {
          if (does.usedAtVerify !== "hold" || !(rec.asked || SEEN.test(v.invalidReason))) return offer(v.invalidReason);
          if (!rec.asked) return hold(rec);
        }
      }
      const before = rec.asked === true;
      rec.asked = true;
      if (id && does.idHeld) rec.id = id;
      if (does.keep) { book.set(key, rec); save(); }
      let s: any = null, made = 0;   // the stock server asks once more after "pending" and hands on that answer alone
      do { s = await ask("/settle", payment); made++; } while (s?.errorReason === "settlement_pending" && made < 2);
      if (s?.success === true) return serve(s.transaction);
      const why = String(s?.errorReason ?? ""), firstWord = !before && !(does.counts && made > 1);
      if (!why || why === "settlement_pending") { if (!does.noAnswer) return offer("not settled"); }
      else if (does.refusals) { if (firstWord && NOBODY_CHARGED.test(why)) { delete rec.id; return does.keepsFreed ? { status: 402, offer: why } : offer(why); } }
      else if (!(does.seen && SEEN.test(why))) return offer(why);
      if (does.elsewhere && firstWord && SEEN.test(why)) rec.elsewhere = true;
      const found = does.chain && !rec.elsewhere ? await find(payment.payload, OFFER).catch(() => null) : null;
      if (found === "never") return !does.over ? hold(rec) : offer("that payment is over, and nobody was charged");
      return found ? serve(found) : hold(rec);
    } finally {
      rec.busy = false; end?.();
      if (!rec.served && (!does.keep || !rec.asked)) book.delete(key); else save();
    }
  };
}

const listen = async (handler: (q: http.IncomingMessage, r: http.ServerResponse) => Promise<unknown>) => {
  // A story kills its shop, also in the middle of what the shop asks here: that request ends, and the program goes on. Anything else is thrown.
  const s = http.createServer((q, r) => { handler(q, r).catch((e) => { if (!(q.destroyed && !q.complete)) throw e; }); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, close: () => { s.closeAllConnections(); s.close(); } };
};
const read = async (q: http.IncomingMessage) => { let t = ""; for await (const c of q) t += c; return t ? JSON.parse(t) : {}; };

/** Stands before the payment service and gives its lost answer, or its refusal, the form that the entry speaks of. */
async function between(service: string, fault: Fault) {
  const verified = new Map<string, number>();
  return listen(async (q, r) => {
    const body = await read(q), json = (o: unknown, status = 200) => { r.writeHead(status, { "content-type": "application/json" }); r.end(typeof o === "string" ? o : JSON.stringify(o)); };
    if (q.url === "/verify") {
      const nonce = body.paymentPayload.payload.authorization.nonce, n = (verified.get(nonce) ?? 0) + 1;
      verified.set(nonce, n);
      if (n === 1 && fault === "the first /verify gets no answer") return void q.socket.destroy();
      if (n === 2 && fault === "/verify gives no verdict the second time") return json("<html>try later</html>", 503);
    }
    const said = await fetch(behind(q.url, service), { method: "POST", body: JSON.stringify(body) }).then((x) => x.text()).catch(() => null);
    if (said !== null) {
      const word = fault === "permit2_invalid_nonce" || (fault === "invalid_transaction_state" && q.url === "/settle") ? fault : null;
      return json(word ? said.replace("invalid_exact_evm_nonce_already_used", word) : said);
    }
    if (fault === "never answers") return;
    if (fault === "HTML 502") return json("<html>Bad Gateway</html>", 502);
    if (fault === "503 that says success") return json({ success: true, transaction: `0x${"1".repeat(64)}`, network: NETWORK }, 503);
    if (fault === "200, not JSON") return json("OK");
    if (fault === "200, cut off") return json(`{"success":true,"transaction":"0x11`);
    q.socket.destroy();
  });
}

/** The shop of `id` as the page's text makes it, for the stories of money-stories.ts. `NO_NODE`: the same shop with no chain to ask, so that
 *  a payment stays open and the rest of its text is what holds. */
export const NO_NODE = "no chain to ask";
export function shopOf(page: string, id: string, twist?: Fault | typeof NO_NODE): Seller {
  const fault = twist === NO_NODE ? undefined : twist, said = doesOf(page, id).does, does = twist === NO_NODE ? { ...said, chain: false } : said;
  const required = (url: string, error: string) => ({ x402Version: 2, error, resource: { url, description: id, mimeType: "application/json" }, accepts: [OFFER],
    ...(does.identifier ? { extensions: { [ID]: { info: { required: false }, schema: {} } } } : {}) });
  return { name: `${id}${twist ? `, ${twist}` : ""}`, lookUp: does.chain === true, start: async (service, node, store) => {
    const front = fault ? await between(service, fault) : null, decide = decider(does, front?.url ?? service, node, store);
    const s = await listen(async (q, r) => {
      const body = await read(q), h = q.headers["payment-signature"], url = `http://${q.headers.host}/paid`;
      const payment = SHOPS[id].tool ? body.params?._meta?.["x402/payment"] : typeof h === "string" ? JSON.parse(Buffer.from(h, "base64").toString()) : undefined;
      const said = await decide(payment), what = said.goods ?? JSON.stringify({ error: said.error ?? said.offer, ...(said.ref ? { payment: said.ref } : {}) });
      if (SHOPS[id].tool) {
        const terms = said.offer ? required(url, said.offer) : undefined;
        const result = { content: [{ type: "text", text: terms ? JSON.stringify(terms) : what }], isError: !said.goods, ...(terms ? { structuredContent: terms } : {}),
          ...(said.goods ? { _meta: { "x402/payment-response": { success: true, transaction: JSON.parse(said.goods).transaction, network: NETWORK } } } : {}) };
        r.writeHead(200, { "content-type": "application/json" });
        return void r.end(JSON.stringify({ jsonrpc: "2.0", id: body.id, result }));
      }
      r.writeHead(said.status, { "content-type": "application/json", ...(said.offer ? { "payment-required": Buffer.from(JSON.stringify(required(url, said.offer))).toString("base64") } : {}) });
      r.end(what);
    });
    const close = () => { s.close(); front?.close(); };
    return SHOPS[id].tool ? toolShop(s.url, close) : httpShop(`${s.url}/paid`, close);
  } };
}

/** A paid tool, asked by the protocol of tools: the payment goes in `_meta`, and an offer comes back inside a result that is an error. */
function toolShop(url: string, close: () => void): Shop {
  const call = async (payment?: unknown) => (await (await fetch(url, { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "report", arguments: {}, ...(payment ? { _meta: { "x402/payment": payment } } : {}) } }) })).json() as any).result;
  return { url, close, offer: async () => (await call()).structuredContent, pay: async (p: Payment): Promise<Said> => {
    const r = await call(JSON.parse(Buffer.from(p.header, "base64").toString())), text = JSON.stringify(r);
    return { goods: r.isError !== true, offer: /\\?"accepts\\?":/.test(text), named: text.toLowerCase().includes(p.nonce.toLowerCase()) || r._meta?.["x402/payment-response"]?.success === true, text: text.slice(0, 160) };
  } };
}
