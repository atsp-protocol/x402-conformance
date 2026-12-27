// R12's further question: a payment identifier belongs to the request it was used for. On loopback, behind the double: a shop written by hand that
// sells at two prices by path, by query and by body, and the ways in which it can get this wrong.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { execFile } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { payToFor } from "../example/pay-to.js";
import { probeParallel } from "../src/concurrency.js";
import { DOUBLE_FEE_PAYER, startDouble } from "../src/double.js";
import { askIdElsewhere, type PricedRequest, type TwoRequests } from "../src/id-elsewhere.js";
import { warningsOf } from "../src/report.js";
import { freePort } from "./ports.js";
import { startSayingOneThing, THINGS } from "./says-one-thing.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
/** What the shop does with an identifier that it knows from ANOTHER request: refuses it, sells anew (its record is kept by request), says no with a 200;
 *  or gives the first answer, gives the dear goods, takes the dear price and gives the first answer, gives the first answer and names nothing. */
type Way = "refuses" | "sells_anew" | "says_so_with_200" | "first_answer" | "dear_goods" | "paid_for_the_first_answer" | "first_answer_unnamed";
interface Shop { offer?: (o: any, dear: boolean) => any; required?: (r: any) => any; extension?: unknown; sameGoods?: boolean; /** what the last step gets: a status, or 0 for no answer */ last?: number }
interface Sale { on: string; body: string; header: string }

async function startIdShop(facilitator: string, way: Way, network = EVM, how: Shop = {}, port = 0) {
  const evm = network === EVM, service = new HTTPFacilitatorClient({ url: facilitator }), record = new Map<string, Promise<Sale | null>>(), asked: string[] = [];
  let copies = 0;
  const server = http.createServer(async (rq, rs) => {
    let sent = "";
    try { for await (const c of rq) sent += c; } catch { return; }
    const url = new URL(rq.url ?? "/", "http://127.0.0.1"), dear = /dear/.test(url.pathname + url.search + sent), on = `${rq.method} ${rq.url} ${sent}`;
    const say = (code: number, body: unknown, headers: Record<string, string> = {}) => {
      rs.writeHead(code, { "content-type": "application/json", ...headers });
      rs.end(typeof body === "string" ? body : JSON.stringify(body));
    };
    const terms = { scheme: "exact", network, amount: dear ? "20000" : "10000", maxTimeoutSeconds: 60, payTo: payToFor(network),
      asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
      extra: evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER } } as any;
    const required = { x402Version: 2, error: "pay", resource: { url: `http://${rq.headers.host}${rq.url}` }, accepts: [how.offer ? how.offer(terms, dear) : terms],
      extensions: { "payment-identifier": "extension" in how ? how.extension : { info: { required: false }, schema: { type: "object" } } } };
    const offer = () => say(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader((how.required ? how.required(required) : required) as any) });
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") return offer();
    asked.push(on);
    const payment: any = decodePaymentSignatureHeader(h), id = String(payment.extensions?.["payment-identifier"]?.info?.id ?? "");
    const goods = () => JSON.stringify({ goods: how.sameGoods ? "a report" : dear ? "the dear report" : "the cheap one", copy: ++copies });
    const settle = async (): Promise<any> => {
      if ((await service.verify(payment, terms).catch(() => null))?.isValid !== true) return null;
      const s: any = await service.settle(payment, terms).catch(() => null);
      return s?.success ? s : null;
    };
    const key = way === "sells_anew" ? `${on} ${id}` : id, kept = id ? record.get(key) : undefined;
    if (kept) {
      const old = await kept;
      if (!old) return say(409, { error: "the first try is open" });
      const stored = () => say(200, old.body, { "PAYMENT-RESPONSE": old.header });
      if (old.on !== on && how.last !== undefined) return how.last ? say(how.last, {}) : undefined;
      if (old.on === on || way === "first_answer") return stored();
      if (way === "refuses") return say(409, { error: "this identifier belongs to another request" });
      if (way === "says_so_with_200") return say(200, { error: "this identifier belongs to another request" });
      if (way === "dear_goods") return say(200, goods());
      if (way === "first_answer_unnamed") return say(200, old.body);
      const s = await settle();
      return s ? say(200, old.body, { "PAYMENT-RESPONSE": encodePaymentResponseHeader(s) }) : offer();
    }
    let done!: (s: Sale | null) => void;
    if (id) record.set(key, new Promise((ok) => { done = ok; }));
    const s = await settle();
    const sale = s ? { on, body: goods(), header: encodePaymentResponseHeader(s) } : null;
    if (id) { done(sale); if (!sale) record.delete(key); }
    return sale ? say(200, sale.body, { "PAYMENT-RESPONSE": sale.header }) : offer();
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, asked, close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

const PAIRS = (base: string): TwoRequests[] => {
  const two = (named: string, one: PricedRequest, other: PricedRequest): TwoRequests => ({ named, one, other });
  const order = (kind: string): PricedRequest => ({ url: `${base}/order`, method: "POST", body: JSON.stringify({ kind }) });
  return [two("by path", { url: `${base}/cheap` }, { url: `${base}/dear` }), two("by query", { url: `${base}/report?kind=dear` }, { url: `${base}/report?kind=small` }),
    two("by body", order("small"), order("dear"))];
};
async function run(way: Way, network = EVM, how: Shop = {}, only?: number, own = "/cheap") {
  const double = await startDouble(0), s = await startIdShop(double.url, way, network, how);
  try {
    const [r] = await probeParallel(`${s.base}${own}`, double, { network, parallel: 3, settleDelayMs: 50, twoPrices: PAIRS(s.base).filter((_, i) => only === undefined || i === only) });
    return { r, more: ((r.detail as any).id_on_another_request ?? []) as any[], warnings: warningsOf([r as any]).map((w) => w.warning), asked: s.asked, said: JSON.stringify(r, null, 1) };
  } finally { await s.close(); await double.close(); }
}

test("R12 warns of a shop whose payment identifier is good for another request: the first answer comes back for it", async () => {
  for (const network of [EVM, SVM]) for (const way of ["first_answer", "first_answer_unnamed"] as const) {
    const got = await run(way, network);
    assert.equal(got.r.status, "pass", got.said);   // the verdict on parallel requests is what it was
    assert.deepEqual(got.more.map((m) => [m.pair, m.outcome]), ["by path", "by query", "by body"].map((p) => [p, "the first answer came back for another request, and nothing was settled"]), got.said);
    assert.equal(got.warnings.length, 3, got.said);
    assert.match(got.warnings[0], /\(by path\): the first answer came back as if it were the answer to this request, and nothing was settled\. Keep the identifier together with the request/);
  }
});
test("R12 warns of a shop that gives the dear goods to an identifier that bought the cheap ones", async () => {
  const got = await run("dear_goods");
  assert.equal(got.r.status, "pass", got.said);
  assert.equal(got.warnings.length, 3, got.said);
  assert.match(got.warnings[1], /\(by query\): the dear goods went out, and nothing was settled for them/);
});
test("R12 warns of a shop that takes the dear price and gives the first answer", async () => {
  const got = await run("paid_for_the_first_answer");
  assert.equal(got.warnings.length, 3, got.said);
  assert.match(got.warnings[2], /\(by body\): the dear price was taken, and the buyer got the first answer/);
});
test("R12 control: a shop that keeps an identifier with its request gives the same request its stored answer, and refuses another or sells it anew", async () => {
  for (const network of [EVM, SVM]) {
    const refuses = await run("refuses", network);
    assert.equal(refuses.r.status, "pass", refuses.said);
    assert.equal((refuses.r.detail as any).served, 3, "the same identifier for the same request: every copy gets the one stored answer");
    assert.equal((refuses.r.detail as any).successful_settles, 1);
    assert.deepEqual(refuses.more.map((m) => m.outcome), Array(3).fill("refused, and nothing was settled for it"), refuses.said);
    const anew = await run("sells_anew", network);
    assert.deepEqual(anew.more.map((m) => m.outcome), Array(3).fill("sold anew, and settled"), anew.said);
    assert.deepEqual([...refuses.warnings, ...anew.warnings], []);
  }
});
test("R12 control: two requests with the same goods, and a refusal that comes as a 200, bring no warning", async () => {
  const same = await run("sells_anew", EVM, { sameGoods: true });
  assert.deepEqual([same.warnings, same.more.map((m) => m.outcome)], [[], Array(3).fill("sold anew, and settled")], same.said);
  const worded = await run("says_so_with_200");
  assert.deepEqual(worded.warnings, [], worded.said);
  assert.match(worded.more[0].outcome, /in words that are neither request's goods/);
});
test("R12: a price, a token or an extension that is nonsense ends nothing and is no warning", async () => {
  const strange: [string, Shop, RegExp][] = [
    ...[null, 1e400, -5, "ten", "", "1.5", {}, "9".repeat(5000)].map((amount): [string, Shop, RegExp] => [`amount ${JSON.stringify(amount)}`.slice(0, 30), { offer: (o, dear) => dear ? { ...o, amount } : o }, /^not asked: /]),
    ["no token", { offer: (o, dear) => dear ? { ...o, asset: null } : o }, /^not asked: /],
    ["another token", { offer: (o, dear) => dear ? { ...o, asset: o.payTo } : o }, /two prices in one token/],
    ["one price", { offer: (o) => ({ ...o, amount: "10000" }) }, /two prices in one token/],
    ["accepts is a word", { required: (r) => /dear/.test(r.resource.url) ? { ...r, accepts: "x" } : r }, /must both answer 402/],
    ["extensions are a word", { required: (r) => /dear/.test(r.resource.url) ? { ...r, extensions: "x" } : r }, /does not declare/],
    ["a flow that settles first", { offer: (o) => ({ ...o, extra: { ...o.extra, paymentFlow: "upfront" } }) }, /payment flow is upfront or escrow/],
    ["a flow that holds the money first", { offer: (o) => ({ ...o, extra: { ...o.extra, paymentFlow: "escrow" } }) }, /payment flow is upfront or escrow/],
    ["the declaration is a word", { extension: "yes" }, /^(refused|not asked)/]];
  for (const [name, how, says] of strange) {
    const got = await run("refuses", EVM, how, 0);
    assert.equal(got.more.length, 1, `${name}: ${got.said}`);
    assert.match(got.more[0].outcome, says, `${name}: ${got.said}`);
    assert.deepEqual(got.warnings, [], `${name}: ${got.said}`);
  }
});
test("R12: a shop that says one thing to everything gets no pass, and a last step without a word is not graded", { timeout: 120_000 }, async () => {
  for (const thing of THINGS) {
    const double = await startDouble(0), s = await startSayingOneThing(thing);
    try {
      const [r] = await probeParallel(`${s.base}/cheap`, double, { network: EVM, parallel: 2, twoPrices: PAIRS(s.base).slice(0, 1) });
      assert.equal(r.status, "unsupported", `${thing}: ${JSON.stringify(r)}`);
      const alone = await askIdElsewhere(PAIRS(s.base)[0], double, { network: EVM, timeoutMs: 500 });
      assert.match(alone.outcome, /^not asked: /, thing);
      assert.equal(alone.warning, undefined);
    } finally { await s.close(); await double.close(); }
  }
  for (const last of [302, 408, 425, 429, 500, 503, 0]) {
    const double = await startDouble(0), s = await startIdShop(double.url, "refuses", EVM, { last });
    try {
      const got = await askIdElsewhere(PAIRS(s.base)[0], double, { network: EVM, timeoutMs: 700 });
      assert.match(got.outcome, /^not graded: the dear request got (\d+|no answer), which is no word on the identifier/, `${last}: ${JSON.stringify(got)}`);
      assert.equal(got.warning, undefined);
      const [r] = await probeParallel(`${s.base}/cheap`, double, { network: EVM, parallel: 2, settleDelayMs: 50, twoPrices: PAIRS(s.base).slice(0, 1) });
      assert.equal(r.status, "pass", `${last}: ${JSON.stringify(r)}`);
      assert.match((r.detail as any).told, /^This verdict is on the parallel requests alone\. .* was not graded: .*no word on the identifier/, `${last}`);
    } finally { await s.close(); await double.close(); }
  }
  const double = await startDouble(0), s = await startIdShop(double.url, "refuses", EVM);
  try {
    const [r] = await probeParallel(`${s.base}/cheap`, double, { network: EVM, parallel: 2, settleDelayMs: 50, twoPrices: PAIRS(s.base).slice(0, 1) });
    assert.equal("told" in (r.detail as object), false, "a question that was answered leaves nothing to tell");
  } finally { await s.close(); await double.close(); }
});
test("R12: without two prices, or where the route declares no extension, nothing more is sent", async () => {
  const double = await startDouble(0), s = await startIdShop(double.url, "first_answer");
  try {
    const [r] = await probeParallel(`${s.base}/cheap`, double, { network: EVM, parallel: 3, settleDelayMs: 50 });
    assert.equal(s.asked.length, 3);
    assert.equal("id_on_another_request" in (r.detail as object), false);
  } finally { await s.close(); await double.close(); }
  const none = await run("first_answer", EVM, { extension: undefined });
  assert.equal(none.r.status, "not_applicable", none.said);
  assert.equal(none.asked.length, 0);
});
test("R12: probe --full asks with the two prices that --cheap, --by-query and --body-cheap name, and a warning fails no run", { timeout: 120_000 }, async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "x402-id-"));
  const port = await freePort(), ds = await freePort(), files = ["small", "dear"].map((kind) => { const f = path.join(dir, kind); writeFileSync(f, JSON.stringify({ kind })); return f; });
  const shop = await startIdShop(`http://127.0.0.1:${ds}`, "first_answer", EVM, {}, port);
  try {
    const cli = fileURLToPath(new URL("../src/cli.js", import.meta.url)), at = shop.base;
    const { code, out, err } = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [cli, "probe", "--resource", `${at}/cheap`, "--full", "--network", EVM, "--timeout", "4", "--port", String(ds),
      "--cheap", `${at}/cheap`, "--expensive", `${at}/dear`, "--by-query", `${at}/report?kind=small,${at}/report?kind=dear`, "--body-cheap", files[0], "--body-dear", files[1]],
      { timeout: 100_000, maxBuffer: 1 << 26 }, (e, o, x) => ok({ code: e ? Number(e.code ?? 99) : 0, out: o, err: x })));
    const doc = JSON.parse(out), r12 = doc.results.find((r: any) => r.check.startsWith("R12 "));
    assert.deepEqual(r12.detail.id_on_another_request.map((m: any) => m.pair), ["--cheap and --expensive", "--by-query", "--body-cheap and --body-dear"], err);
    assert.equal(r12.status, "pass");
    assert.equal(doc.warnings.filter((w: any) => w.check === "R12").length, 3, JSON.stringify(doc.warnings));
    assert.notEqual(code, 2, err);
  } finally { await shop.close(); rmSync(dir, { recursive: true, force: true }); }
});
