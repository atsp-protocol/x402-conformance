// A payment record for a shop on Express: one file to copy. It sells GET routes over x402 (scheme "exact" on an EVM
// network, EIP-3009) and remembers every signed payment: without a record, a buyer
// whose answer got lost has paid and gets nothing.
//
//   settling   the handler, /verify or /settle is running: copies of the same payment wait for it
//   unsure     /settle was asked and gave no clear yes: nothing is served, the payment is named, a resend asks again
//   settled    paid: whoever sends the same signed payment for the same address again gets the same answer
//
// WHAT IT DOES NOT DO, AND WHAT TO KNOW
// - One process for each file. A second one refuses to start. Two replicas need a shared store with an atomic
//   reservation in place of this file. Two shops that share a payTo share one record, or each gets an address of its own.
// - A payment service that answers "duplicate" has seen the payment before; that doesn't say that you were paid. Only the transfer on
//   the chain does. Give `sell` a `lookUp` (lookUpOnChain below) and the shop finds it; without one it answers 409 and names the payment.
// - GET alone, one price for a route, EIP-3009 alone. No other scheme, no Solana, no request body.
// - The answer that was bought lies in the file in clear, with the payer's address and the nonce. No signature does.
//   Whoever holds the signed payment gets that answer again until `keepSeconds` after the payment's own time limit.
// - Each payment waits for the disk (fsync). No load was measured. Tested by x402-conformance, not audited.
import { createHash, randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { x402HTTPResourceServer } from "@x402/core/server";

const HOLDER_LEAVES_MS = 5_000;  // how long a new shop waits for the one before it to be gone
const HOLDER_SILENT_MS = 10_000; // a holder on another machine that hasn't touched its lock for so long is gone
const SEEN_BEFORE = /^duplicate_settlement$|nonce_already_used$/;
// Reasons of a payment service that say nobody was charged: the payer has no money. Short on purpose: a reason that isn't here keeps the
// payment open. Each word with who says it: insufficient_funds (the specification's own word); invalid_exact_evm_insufficient_balance
// (the packages @x402/evm 2.34.0 and x402 2.32.0 for Python, scheme exact); invalid_exact_evm_insufficient_funds (the Go module, protocol version 1).
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

/** Counts the calls of /settle that really leave for the payment service, for each payment. The stock server asks a second time by itself
 * when the first answer was "pending" and hands on the second answer alone; without a count of your own, a refusal can't be told from the
 * second word about a payment that the first call moved. Give `facilitator` to x402ResourceServer and `calls` to sell(). */
export function countSettles(facilitatorClient) {
  const made = new Map();
  const key = (payload) => { const a = payload?.payload?.authorization; return a ? `${a.from}:${a.nonce}`.toLowerCase() : ""; };
  const facilitator = new Proxy(facilitatorClient, { get: (target, name) => name !== "settle" ? Reflect.get(target, name, target) : (payload, ...rest) => {
    const k = key(payload); made.set(k, (made.get(k) ?? 0) + 1);
    return target.settle(payload, ...rest);
  } });
  return { facilitator, calls: (k) => made.get(k) ?? 0 };
}
const now = () => Date.now() / 1000;

/** The EIP-3009 authorization in a payment header, or null when there is none to find: the SDK then refuses it. */
function readPayment(header) {
  try {
    const paymentPayload = decodePaymentSignatureHeader(header);
    const { authorization: a, signature } = paymentPayload.payload;
    if (![a.from, a.to, a.nonce, signature].every((v) => /^0x[0-9a-fA-F]+$/.test(v))) return null;
    if (![a.value, a.validAfter, a.validBefore].every((v) => /^\d{1,78}$/.test(String(v)))) return null;
    // By payer and nonce, which is what the token contract spends: a re-encoded copy is the same payment.
    const signed = [a.to, a.value, a.validAfter, a.validBefore, signature].map(String).join(" ").toLowerCase();
    return { paymentPayload, key: `${a.from}:${a.nonce}`.toLowerCase(), ref: a.nonce, validBefore: Number(a.validBefore), validAfter: Number(a.validAfter),
      digest: createHash("sha256").update(signed).digest("hex") };
  } catch { return null; }
}

const AUTHORIZATION_USED = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"; // (address payer, bytes32 nonce)
const TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"; // (address from, address to, uint256 value)

/** Finds the transfer that a payment made: the transaction's hash, or null when there is none in the last `blocks` blocks. A mined one
 * counts at once; how many blocks to wait for is your choice, and none are waited for here. A used nonce
 * alone proves nothing, since a payer can cancel one: it takes the transfer that follows it, to your address, for the price. */
export function lookUpOnChain(rpcUrl, { blocks = 5000, afterBlocks = 12 } = {}) {
  const ask = async (method, params) => {
    const r = await fetch(rpcUrl, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(5000),
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
    const { result, error } = await r.json();
    if (error || result === undefined) throw new Error(`${method}: ${error?.message ?? "no result"}`);
    return result;
  };
  const same = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();
  const word = (address) => `0x${address.slice(2).toLowerCase().padStart(64, "0")}`;
  return async ({ network, payer, nonce, asset, payTo, amount, validAfter, validBefore }) => {
    const chain = `eip155:${Number(await ask("eth_chainId", []))}`;
    if (chain !== network) throw new Error(`the node is on ${chain}, the payment on ${network}`);
    const latest = Number(await ask("eth_blockNumber", [])), from = Math.max(0, latest - blocks);
    const used = await ask("eth_getLogs", [{ address: asset, topics: [AUTHORIZATION_USED, word(payer), nonce], fromBlock: `0x${from.toString(16)}` }]);
    for (const { transactionHash, logIndex } of used) {
      const receipt = await ask("eth_getTransactionReceipt", [transactionHash]);
      if (receipt?.status !== "0x1") continue;
      const next = receipt.logs.find((l) => Number(l.logIndex) > Number(logIndex) && same(l.address, asset) && l.topics[0] === TRANSFER);
      if (next && same(next.topics[1], word(payer)) && same(next.topics[2], word(payTo)) && BigInt(next.data) >= BigInt(amount)) return transactionHash;
    }
    // NEVER, and not only "not found": the chain's own clock is past the payment's time by `afterBlocks` blocks, so the token refuses it
    // from now on; and the blocks that were read reach back to before the payment could be used.
    // The shop's own clock is not asked. A node that lags, or answers a part, ends up at "not found": the payment stays open.
    if (validBefore === undefined || validAfter === undefined) return null;
    // A block without a time that can be read is no answer: it throws, and the payment stays open.
    const time = async (n) => {
      const stamp = (await ask("eth_getBlockByNumber", [`0x${n.toString(16)}`, false]))?.timestamp;
      if (typeof stamp !== "string" || !/^0x[0-9a-fA-F]+$/.test(stamp)) throw new Error("the node named no time for a block");
      return Number(stamp);
    };
    if (latest - afterBlocks < 0 || await time(latest - afterBlocks) < validBefore) return null;
    if (from > 0 && await time(from) > validAfter) return null;
    return "never";
  };
}

/** One holder for each file; every write looks whether that is still this process. */
// The locks have a number: <file>.lock, then .lock.1, .lock.2 and so on, and the highest one is the holder's. A shop that finds that one left, dead or
// silent makes the next number, which only one process can do, and it holds the file only if the lock it judged is still there as it was: the winner of a
// number takes the lower ones away from the lowest up, so then nobody has had this number before. A lock is never taken away by its bare name, and
// a shop that ends marks its own and leaves it there, so that a number never comes twice.
const HERE = new Set(); // the files that this process holds: a lock with its own number can be a dead shop's, so the process itself has to know
function holdLock(file) {
  if (HERE.has(path.resolve(file))) throw new Error(`${file} is open in this program already: one record for each file`);
  const me = { host: os.hostname(), pid: process.pid, id: randomUUID() }, patience = Date.now() + HOLDER_LEAVES_MS;
  const dir = path.dirname(path.resolve(file)), base = `${path.basename(file)}.lock`, name = (n) => path.join(dir, n ? `${base}.${n}` : base);
  const numbers = () => fs.readdirSync(dir).filter((x) => x === base || (x.startsWith(`${base}.`) && /^[1-9]\d{0,14}$/.test(x.slice(base.length + 1))))
    .map((x) => Number(x.slice(base.length + 1))).sort((a, b) => a - b);
  const look = (n) => { try { return { touched: fs.statSync(name(n)).mtimeMs, text: fs.readFileSync(name(n), "utf8") }; } catch { return null; } };
  const said = (text = "") => { try { return JSON.parse(text) ?? {}; } catch { return {}; } };
  // A process that ended and that nobody has waited for keeps its number (Linux says so in /proc): it holds nothing any more.
  const ended = (pid) => { try { return /^[ZX]/.test(fs.readFileSync(`/proc/${pid}/stat`, "utf8").replace(/^.*\) /s, "")); } catch { return false; } };
  const alive = (pid) => { try { process.kill(pid, 0); return !ended(pid); } catch (e) { return e.code === "EPERM"; } };
  const first = new Map();   // when a lock had been touched at the first look at it
  let n = 0;
  for (let tries = 0; ; tries++) {
    if (tries > 10_000) throw new Error(`${file}: no lock could be had`);
    const top = numbers().at(-1), before = top === undefined ? null : look(top);
    if (top !== undefined) {
      if (!before) continue;   // it went between the two looks
      const h = said(before.text), here = h.host === me.host;
      if (!first.has(top)) first.set(top, before.touched);
      // Its number alone proves nothing: after a restart of the machine another program can have it.
      const held = !h.left && Date.now() - before.touched < HOLDER_SILENT_MS && (!here || (h.pid !== me.pid && alive(h.pid)));
      // One on another machine (a container that was made anew has another name) can't be asked whether it lives: its lock is waited for
      // until it is touched again, or silent for long enough.
      if (held && (Date.now() < patience || (!here && before.touched === first.get(top)))) { Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 100); continue; }
      if (held) throw new Error(`${file} is in use by another shop (process ${h.pid} on ${h.host}): one process for each file`);
    }
    n = top === undefined ? 0 : top + 1;
    try { fs.writeFileSync(name(n), JSON.stringify(me), { flag: "wx", mode: 0o600 }); } catch (e) { if (e.code === "EEXIST") continue; throw e; }
    const after = top === undefined ? null : look(top);
    if (top === undefined ? numbers().at(-1) === 0 : after && after.touched === before.touched && after.text === before.text) break;
    fs.rmSync(name(n), { force: true });
  }
  for (const old of numbers()) if (old < n) fs.rmSync(name(old), { force: true });
  // What a shop before this one may still lay over the file: it was stopped between its last look at the lock and its rename. That file goes BEFORE
  // this shop reads: the rename was sooner, and is read, or it finds nothing to rename. One with a higher number is of a shop after this one.
  const tmp = `${path.basename(file)}.tmp.`;
  for (const x of fs.readdirSync(dir)) if (x.startsWith(tmp) && !(Number(x.slice(tmp.length)) > n)) fs.rmSync(path.join(dir, x), { force: true });
  // The next number first: whoever has it took this one away before.
  const ours = () => !fs.existsSync(name(n + 1)) && said(look(n)?.text).id === me.id;
  setInterval(() => { try { if (ours()) fs.utimesSync(name(n), now(), now()); } catch { /* the next write says it */ } }, HOLDER_SILENT_MS / 4).unref();
  process.once("exit", () => {
    try { if (ours()) fs.writeFileSync(name(n), JSON.stringify({ ...me, left: true })); } catch { /* the next shop sees that this process has ended */ }
  });
  HERE.add(path.resolve(file));
  return { mine: () => { if (!ours()) throw new Error(`${file}: another shop has taken this file over`); }, tmp: `${file}.tmp.${n}` };
}

/** Opens the record. `keepSeconds`: how long an answer is kept after its payment's time limit. `maxBytes`: when the
 * file has grown past it and nothing in it is old enough to go, new payments are refused before anybody is charged. */
export function openPayments(file, { keepSeconds = 24 * 3600, maxBytes = 64 * 1024 * 1024 } = {}) {
  const { mine: stillMine, tmp } = holdLock(file);
  const payments = new Map();
  let text = "", fd, bytes = 0, nextSweep = 0;
  try { text = fs.readFileSync(file, "utf8"); } catch (e) { if (e.code !== "ENOENT") throw e; }
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    if (!line) return;
    let p;
    try { p = JSON.parse(line); } catch (e) {
      if (i === lines.length - 1) return; // no line end behind it: the write that a crash cut off
      throw new Error(`${file} line ${i + 1} is damaged`, { cause: e });
    }
    if (p.state === "free") payments.delete(p.key); else payments.set(p.key, p);
  });
  // The process ended while these were open. /settle may have been asked: only the buyer's resend can find out. One that was seen before
  // its first try here stays closed: what it paid for, it bought somewhere else.
  for (const p of payments.values()) if (p.state !== "settled") Object.assign(p, { state: "unsure", asked: true, open: !p.seen });

  const FIELDS = ["key", "ref", "validBefore", "validAfter", "digest", "url", "state", "transaction", "requirements", "extensions", "body",
    "headers", "seen", "noMoney"];
  const row = (p) => JSON.stringify(Object.fromEntries(FIELDS.map((f) => [f, p[f]]))) + "\n";
  const sweep = () => { // drops what is too old, and writes the file anew
    stillMine();
    for (const [key, p] of payments) if (p.state !== "settling" && p.validBefore + keepSeconds < now()) payments.delete(key);
    const all = [...payments.values()].filter((p) => p.requirements).map(row).join("");
    fs.writeFileSync(tmp, all, { mode: 0o600, flush: true });
    stillMine(); // a process that was stopped for a while finds out here, and not after it laid its old rows over the file
    fs.renameSync(tmp, file);
    const dir = fs.openSync(path.dirname(path.resolve(file)), "r");
    try { fs.fsyncSync(dir); } finally { fs.closeSync(dir); }
    if (fd !== undefined) fs.closeSync(fd);
    fd = fs.openSync(file, "a", 0o600);
    bytes = Buffer.byteLength(all);
    nextSweep = now() + 3600;
  };
  sweep();
  return { payments,
    /** Throws when the line isn't safely on the disk. `room`: ask first whether a new payment still fits. */
    write(p, { room = false } = {}) {
      stillMine();
      const line = Buffer.from(row(p));
      if (now() > nextSweep || (room && bytes + line.length > maxBytes)) sweep();
      if (room && bytes + line.length > maxBytes) throw new Error(`${file} is full (${maxBytes} bytes)`);
      const before = bytes;
      try {
        for (let at = 0; at < line.length;) at += fs.writeSync(fd, line, at);
        fs.fsyncSync(fd);
        bytes += line.length;
        stillMine(); // taken over while this line was written: it may stand in a file that nobody reads any more, so it is not promised
      } catch (e) {
        try { fs.ftruncateSync(fd, before); } catch { /* the next start says that the line is damaged */ }
        throw e;
      }
    } };
}

/** Sells GET `route` at `config`'s price. `produce(req)` makes the JSON answer BEFORE the settlement: one that throws
 * charges nobody. `origin`: which pages in a browser may read the payment headers; null for none. `lookUp`: finds a payment's transfer. */
export function sell(app, route, config, resourceServer, record, produce, { origin = "*", lookUp, settleCalls } = {}) {
  const http = new x402HTTPResourceServer(resourceServer, { [`GET ${route}`]: config });
  const { payments, write } = record;
  let ready;
  const init = () => (ready ??= http.initialize().catch((e) => { ready = undefined; throw e; }));

  // Always asked about `route` and GET, however the request spelled it: nothing gets past the paywall by its spelling.
  const paywall = (req, paymentHeader) => {
    const adapter = {
      getHeader: (n) => (/^(payment-signature|x-payment)$/i.test(n) ? paymentHeader : req.get(n)),
      getMethod: () => "GET", getPath: () => route, getUrl: () => `${req.protocol}://${req.get("host")}${route}`,
      getAcceptHeader: () => req.get("accept") ?? "", getUserAgent: () => req.get("user-agent") ?? "",
    };
    return http.processHTTPRequest({ adapter, path: route, method: "GET", paymentHeader });
  };
  const common = (res) => {
    res.set("Cache-Control", "private, no-store").vary("PAYMENT-SIGNATURE");
    if (origin) res.set({ "Access-Control-Allow-Origin": origin, "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE" });
  };
  const sendSdk = (res, { status, headers, body, isHtml }) => {
    res.status(status).set(headers);
    common(res); // after the SDK's own headers: none of them may open the answer to a shared cache
    return isHtml ? res.send(body) : res.json(body ?? {});
  };
  // Names the payment and makes no new offer: a buyer who followed one would pay twice.
  const refuse = (res, status, error, p) => res.status(status).set("Retry-After", "2")
    .json({ error, payment: p.ref, ...(p.transaction ? { transaction: p.transaction } : {}) });
  // After the settlement the buyer has paid: a disk that fails now is the shop's trouble, and the answer goes out.
  const save = (p) => { try { write(p); } catch (e) { console.error("payment record, NOT WRITTEN:", p.ref, e); } };
  const deliver = (res, p) => res.status(200).set(p.headers).type("json").send(p.body);

  if (origin) app.options(route, (_req, res) => {
    common(res);
    res.set({ "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS", "Access-Control-Allow-Headers": "PAYMENT-SIGNATURE, Content-Type",
      "Access-Control-Max-Age": "600" }).status(204).end();
  });

  app.get(route, async (req, res) => { // Express sends HEAD here too
    common(res);
    let p, end;
    try {
      await init();
      // A HEAD has no content to deliver, so its payment is not looked at.
      const header = req.method === "HEAD" ? undefined : req.get("payment-signature") || req.get("x-payment");
      const payment = header && readPayment(header);
      if (!payment) {
        const r = await paywall(req, header);
        return r.type === "payment-error" ? sendSdk(res, r.response) : res.status(400).json({ error: "unsupported payment" });
      }

      const known = payments.get(payment.key);
      if (known) {
        if (known.digest !== payment.digest) return refuse(res, 409, "another payment used this nonce", known);
        if (known.url !== req.originalUrl) return refuse(res, 409, "this payment was made for another address", known);
        if (known.state === "settling") await known.done;
        if (known.state === "settled") return deliver(res, known);
        // Several copies waited: the first of them asks again, the others are told to come back.
        if (known.state !== "unsure" || payments.get(payment.key) !== known) {
          return refuse(res, 409, "this payment is not final; send the same one again", known);
        }
        p = known;
      }
      // Reserved in the same turn as the look-up, before anything is awaited: of many copies one goes on.
      p ??= { key: payment.key, ref: payment.ref, validBefore: payment.validBefore, validAfter: payment.validAfter, digest: payment.digest, url: req.originalUrl };
      p.state = "settling";
      p.done = new Promise((ok) => { end = ok; });
      payments.set(p.key, p);

      if (!p.asked) {
        const r = await paywall(req, header);
        if (r.type === "payment-error") return sendSdk(res, r.response);
        if (r.type !== "payment-verified") return res.status(400).json({ error: "unsupported payment" });
        p.body = JSON.stringify(await produce(req));
        p.requirements = r.paymentRequirements;
        p.extensions = r.declaredExtensions;
        write(p, { room: true }); // before /settle: if this fails, nobody is asked and nobody is charged
      }
      const again = p.asked;
      p.asked = true;
      // "Every word about this payment so far was no money" stands in the payment's own line of the file, so that a shop that starts anew
      // doesn't send a buyer who was never charged to the seller's desk. Before the next call leaves, the file says that one is on its
      // way: a shop that falls over during it comes back with a call that has no answer, and then no offer may go out.
      const onlyNoMoney = again && p.noMoney === true;
      if (onlyNoMoney) { write({ ...p, noMoney: false }); p.noMoney = false; }
      const before = settleCalls?.(p.key);
      const s = await http.processSettlement(payment.paymentPayload, p.requirements, p.extensions)
        .catch(() => ({ success: false, errorReason: "no_answer" }));
      // How many calls of /settle left for THIS request: one, or two when the first answer was "pending". Not known without a count.
      const made = settleCalls ? settleCalls(p.key) - before : undefined;
      // Every word about this payment so far was "no money", each the one answer of one call, and this one is again: as on a first try.
      // Any other word, or more than one call, and the offers have ended for this payment: the file said so before the call left.
      const noMoneyAgain = onlyNoMoney && made === 1 && NOBODY_CHARGED.test(s.errorReason ?? "") && !p.seen;
      if (s.network === p.requirements.network && /^0x[0-9a-fA-F]{64}$/.test(s.transaction ?? "")) p.transaction = s.transaction;

      const proven = s.success && p.transaction && s.transaction === p.transaction; // a yes that names no transaction is none
      if (proven) {
        p.headers = s.headers;
        p.state = "settled";
        save(p);
        return deliver(res, p);
      }
      // An earlier try of ours stayed open. "Duplicate" or "nonce used" says that this payment was seen, not that it was settled, and
      // no other word says that it wasn't: only the transfer does.
      if (p.open && !noMoneyAgain) {
        const { asset, payTo, amount, network } = p.requirements;
        const found = await lookUp?.({ network, payer: p.key.split(":")[0], nonce: p.ref, asset, payTo, amount, validAfter: p.validAfter, validBefore: p.validBefore })
          .catch((e) => { console.error("payment record, could not look it up:", p.ref, e); });
        if (found === "never") {   // the chain says that nobody was charged and nobody can be: the payment is let go, and an offer goes out
          p.asked = false; p.open = false;   // the finally below writes it as free
          const offer = await paywall(req, undefined);
          res.status(402).set(offer.response?.headers ?? {});
          common(res);
          return res.json({ error: "that payment is over: its time has passed on the chain, and nobody was charged", payment: p.ref });
        }
        if (!found) return refuse(res, 409, "this payment is not confirmed; ask us about it", p);
        p.transaction = found;
        p.headers = { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: found, network, payer: p.key.split(":")[0] }) };
        p.state = "settled";
        save(p);
        return deliver(res, p);
      }
      // The SDK gives a lost answer as a failure with the error's text, so any other word leaves this try open. "Seen before" on our
      // first try means somebody else's.
      // With two calls in this one request the first said "pending": then "seen before" is the second word about our OWN first call.
      if (!again && SEEN_BEFORE.test(s.errorReason) && made !== 2) {
        p.seen = true;
        save(p); // on the disk as well: a restart must not take it for a try of our own
      }
      if (!again && made === 2 && lookUp) {   // our own try, moved or not: the transfer says which
        p.open = true;
        const { asset, payTo, amount, network } = p.requirements;
        const found = await lookUp({ network, payer: p.key.split(":")[0], nonce: p.ref, asset, payTo, amount })
          .catch((e) => { console.error("payment record, could not look it up:", p.ref, e); });
        if (found && found !== "never") {
          p.transaction = found;
          p.headers = { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: found, network, payer: p.key.split(":")[0] }) };
          p.state = "settled";
          save(p);
          return deliver(res, p);
        }
      }
      if (p.seen) return refuse(res, 409, "this payment was seen before it came here", p);
      p.open = true;
      // The payment stays open whatever the reason: the SDK asks a second time when the first answer was "pending" and tells only the
      // second, and an empty purse can be the first try's work.
      // FREED, and offered anew, only when three things hold: this shop never asked /settle for the payment before; its own count says
      // ONE call left for it, so the answer is the first and only word; and the reason says that nobody was charged.
      if ((!again || noMoneyAgain) && made === 1 && NOBODY_CHARGED.test(s.errorReason) && !p.seen) {
        p.noMoney = true;
        save(p);   // in the file with this answer: after a restart the same payment gets the same answer
        // The buyer gets an offer. The record KEEPS this payment as a try of its own: if the same one comes again it is asked and
        // looked up as any open one, and a transfer that turns up after all is served.
        const offer = await paywall(req, undefined);
        res.status(402).set(offer.response?.headers ?? {});
        common(res);
        return res.json({ error: `${s.errorReason}: nobody was charged; sign a new payment when you can pay`, payment: p.ref });
      }
      // Any other word: from now on only the transfer says whether this payment was made. The answer is the record's own, never the
      // SDK's bare one: it names the payment and says what to do, also when the last word was "no money" after a first call that may
      // have moved it.
      const errorReason = /^[a-z0-9_]{1,80}$/.test(s.errorReason) ? s.errorReason : "no_answer"; // a word, never the text
      res.set("PAYMENT-RESPONSE", encodePaymentResponseHeader({ success: false, errorReason, transaction: p.transaction ?? "",
        network: p.requirements.network }));
      return refuse(res, 402, "this payment is not final; send the same one again", p);
    } catch (e) {
      console.error(e);
      if (!res.headersSent) {
        // The payment is named when it is known, and one that /settle was ever asked about here is never called uncharged.
        const words = p?.asked ? "the payment is not final; send the same one again" : "nothing was charged";
        res.status(p || !ready ? 503 : 500).json({ error: `the request could not be handled; ${words}`, ...(p ? { payment: p.ref } : {}) });
      }
    } finally {
      if (end) {
        if (p.state === "settling") {
          if (p.asked) p.state = "unsure";
          else { // /settle was never asked, or said a clear no: the payment is free again
            p.state = "free";
            payments.delete(p.key);
            if (p.requirements) save(p);
          }
        }
        end();
      }
    }
  });
}
