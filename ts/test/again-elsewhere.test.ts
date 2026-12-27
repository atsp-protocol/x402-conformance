// R40 and R41 on a small shop written for them, sound and with one fault at a time.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { probeAgainElsewhere, sameGoods, spellings } from "../src/again-elsewhere.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { startExample } from "../example/server.js";
import { startAfterSaleServer } from "../example/after-sale-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { NO_WORD, SHUT, shutShop, speechless } from "./shut-shop.js";
import "./test-pay-to.js";

type Fault = "" | "letter_wall" | "late_repeat" | "by_text" | "by_address" | "by_letters" | "by_place" | "falls_silent" | "silent_elsewhere";
interface Shop { fault?: Fault; catchall?: boolean; moving?: boolean; stored?: boolean; folder?: boolean; sample?: boolean; worded?: boolean; empty?: boolean; leaflet?: boolean }
const b64 = (x: unknown) => Buffer.from(JSON.stringify(x)).toString("base64");
const read = (h: string) => JSON.parse(Buffer.from(h, "base64").toString());

/** Verifies, settles, serves, and keeps a record by payer and nonce (EVM) or transaction (Solana). */
async function shop(double: string, network: Network, s: Shop) {
  let runs = 0, port = 0, sold = false; const path = s.folder ? "/api/report" : "/report";
  const seen = new Map<string, { at: number; body: string; header: string; state: string }>();
  const evm = network === BASE_SEPOLIA;
  const offer = { scheme: "exact", network, amount: "1000", maxTimeoutSeconds: 60, payTo: evm ? "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf" : "9hSR6S7WPtxmTojgo6GG3k4yDPecgJY292j7xrsUGWBu",
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    extra: evm ? { name: "USDC", version: "2" } : { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } };
  const WORDS = ["ash", "birch", "cedar", "elm", "fir", "hazel", "larch", "maple", "oak", "pine", "rowan", "yew"];
  const goods = () => { runs++; return s.empty ? "" : s.worded ? `a poem about the ${WORDS[runs % WORDS.length]}` : JSON.stringify(s.folder ? { status: "ok" } : s.moving ? { report: "gold", price: runs * 7, at: new Date().toISOString() } : { report: "gold" }); };
  const same = (p: string) => { try { return "/" + decodeURIComponent(p).toLowerCase().split("/").filter(Boolean).join("/") === path; } catch { return false; } };
  const server = http.createServer(async (q, r) => {
    try { for await (const _ of q); } catch { return; } const at = q.url!.split("?")[0];
    const say = (code: number, body: string, h: Record<string, string> = {}) => { r.writeHead(code, { "content-type": "application/json", ...h }); r.end(body); };
    if (at === "/runs") return say(200, String(runs));
    if (s.folder && at.startsWith("/api/") && !same(at)) return say(200, JSON.stringify({ status: "ok" }));
    if (s.fault === "falls_silent" && sold) return void q.socket.destroy();
    if (s.fault === "silent_elsewhere" && at !== path) return void q.socket.destroy();
    if (s.leaflet && at === `${path}/`) return say(200, "what we sell");
    if (s.sample && at === `${path}/`) return say(200, JSON.stringify({ report: "a free sample, tin" }));
    if (!same(at)) return s.catchall ? say(200, "<h1>welcome</h1>") : say(404, "{}");
    if (s.folder && at.startsWith("/api/report") && at !== path) return say(200, JSON.stringify({ status: "ok" }));
    if (s.fault === "letter_wall" && at !== path) return say(200, goods());
    const resource = { url: `http://127.0.0.1:${port}${path}` }, no = () => say(402, "{}", { "payment-required": b64({ x402Version: 2, error: "pay", resource, accepts: [offer] }) });
    const h = q.headers["payment-signature"] as string | undefined;
    if (!h) return no();
    const p = read(h), a = p.payload.authorization, id = !a ? p.payload.transaction : s.fault === "by_letters" ? a.from + a.nonce : (a.from + a.nonce).toLowerCase();
    const key = s.fault === "by_text" ? createHash("sha256").update(JSON.stringify(p.payload)).digest("hex") : s.fault === "by_address" || s.fault === "by_place" ? at + id : id;
    const old = seen.get(key);
    if (old && !(s.fault === "late_repeat" && Date.now() - old.at > 300)) {
      if (old.state === "refused") return s.fault === "by_text" || s.fault === "by_address" ? say(200, goods()) : no();   // 'known, so it was paid'
      return s.stored ? say(200, old.body, { "payment-response": old.header }) : say(409, "{}");
    }
    const call = async (path: string) => (await fetch(double + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload: p, paymentRequirements: offer }) })).json() as any;
    if (!(await call("/verify")).isValid) return no();
    if (old) return say(200, goods());                                   // late_repeat: verified, never settled
    const done = await call("/settle");
    if (!done.success) { seen.set(key, { at: Date.now(), body: "", header: "", state: "refused" }); return no(); }
    const body = goods(), header = b64(done);
    sold = true;
    seen.set(key, { at: Date.now(), body, header, state: "sold" });
    return say(200, body, { "payment-response": header });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok)); port = (server.address() as AddressInfo).port;
  return { url: `http://127.0.0.1:${port}${path}`, executed: async () => Number(await (await fetch(`http://127.0.0.1:${port}/runs`)).text()),
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
async function run(s: Shop, network: Network = BASE_SEPOLIA, counted = false): Promise<Record<string, Result>> {
  const double = await startDouble(0), it = await shop(double.url, network, s);
  try {
    const rs = await probeAgainElsewhere(it.url, double, { network, laterMs: 400, ...(counted ? { executed: it.executed } : {}) });
    return Object.fromEntries(rs.map((r) => [r.check.split(" ")[0], r]));
  } finally { await it.close(); await double.close(); }
}
const words = (r: Record<string, Result>) => [r.R40.status, r.R41.status];

test("a sound shop passes both, with a refusal or a stored answer, with goods that change, beside a page for every address", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) for (const s of [{}, { stored: true }, { moving: true }, { moving: true, stored: true }, { catchall: true }] as Shop[]) {
    for (const counted of [false, true]) assert.deepEqual(words(await run(s, network, counted)), ["pass", "pass"], `${network} ${JSON.stringify(s)} ${counted}`);
  }
  assert.equal(typeof ((await run({ stored: true })).R41.detail as any).not_seen, "string", "the same bytes again: the result says what it could not tell");
  assert.equal(((await run({ stored: true }, BASE_SEPOLIA, true)).R41.detail as any).not_seen, undefined);
});

test("R40 fails a wall that knows one spelling, with goods that stand still and goods that change, and not for a home page", async () => {
  for (const s of [{}, { moving: true }, { catchall: true }] as Shop[]) {
    const r = await run({ ...s, fault: "letter_wall" });
    assert.equal(r.R40.status, "fail", JSON.stringify(r.R40.detail));
    assert.deepEqual((r.R40.detail as any).unpaid_goods_at, ["/report/", "//report", "/REPORT", "/%72eport"]);
  }
});

test("a folder that answers everybody the same, and a free sample with the same members, are no fault", async () => {
  for (const s of [{ folder: true }, { sample: true }] as Shop[]) assert.deepEqual(words(await run(s)), ["pass", "pass"], JSON.stringify(s));
  const told = (await run({ sample: true })).R40.detail as any;
  assert.deepEqual(told.same_members_at, ["/report/"], "told, and not graded");
});

test("R41 fails a payment that buys again later, by another text or at another spelling", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) for (const [fault, said] of [["late_repeat", /the same payment later/], ["by_text", /one more member/],
    ["by_address", /the same payment at \/report\//]] as [Fault, RegExp][]) {
    for (const [s, counted] of [[{ fault }, true], [{ fault, moving: true }, false]] as [Shop, boolean][]) {
      const r = await run(s, network, counted);
      assert.deepEqual(words(r), ["pass", "fail"], `${network} ${fault} ${JSON.stringify(r.R41.detail)}`);
      assert.match(String((r.R41.detail as any).error), said);
    }
  }
});

test("the stock example passes both", async () => {
  const double = await startDouble(0), ex = await startExample(double.url);
  try { for (const r of await probeAgainElsewhere(ex.url, double, { laterMs: 100 })) assert.equal(r.status, "pass", JSON.stringify(r)); } finally { await ex.close(); await double.close(); }
});

test("spellings and goods", () => {
  assert.deepEqual(spellings("http://a.b/x/Paid?q=1"), ["http://a.b/x/Paid/?q=1", "http://a.b//x/Paid?q=1", "http://a.b/X/PAID?q=1", "http://a.b/x/%50aid?q=1"]);
  assert.deepEqual(spellings("http://a.b/"), []);
  const g = (text: string) => ({ status: 200, text, digest: createHash("sha256").update(text).digest("hex"), location: null });
  assert.equal(sameGoods(g("rate 1.23 at 10:00"), g("rate 4.56 at 11:30")), true);
  assert.equal(sameGoods(g("<h1>welcome</h1>"), g('{"report":"gold"}')), false);
  assert.equal(sameGoods(g('{"error":"no"}'), g('{"report":"gold"}')), false);
  assert.equal(sameGoods(g("{}"), g("[]")), false);
  assert.equal(sameGoods(g('{"report":"gold"}'), g('{"report":"tin"}')), false, "the same members are no proof of the same goods");
});
test("goods whose words change: with a counter a payment that buys again fails, and so does a spelling that serves unpaid", async () => {
  const late = await run({ worded: true, fault: "late_repeat" }, BASE_SEPOLIA, true);
  assert.deepEqual(words(late), ["pass", "fail"]);
  assert.match((late.R41.detail as any).error, /the same payment later/);
  assert.deepEqual(words(await run({ worded: true, fault: "letter_wall" }, BASE_SEPOLIA, true)), ["fail", "pass"]);
  assert.deepEqual(words(await run({ worded: true }, BASE_SEPOLIA, true)), ["pass", "pass"]);
});
test("without a counter an answer in other words is told and never graded", async () => {
  const late = await run({ worded: true, fault: "late_repeat" });
  assert.equal(late.R41.status, "pass");
  assert.match((late.R41.detail as any).not_seen, /other words/);
  const wall = await run({ worded: true, fault: "letter_wall" });
  assert.equal(wall.R40.status, "pass");
  assert.ok((wall.R40.detail as any).other_answer_at.includes("/report/"), JSON.stringify(wall.R40.detail));
  const leaflet = await run({ leaflet: true });
  assert.deepEqual([leaflet.R40.status, (leaflet.R40.detail as any).other_answer_at], ["pass", ["/report/"]]);
});
test("a server that gives no answer any more is not graded, and neither is a spelling without an answer", async () => {
  const gone = await run({ fault: "falls_silent" });
  assert.deepEqual(words(gone), ["unsupported", "unsupported"]);
  const elsewhere = await run({ fault: "silent_elsewhere" });
  assert.deepEqual(words(elsewhere), ["unsupported", "unsupported"]);
  assert.match((elsewhere.R40.detail as any).reason, /no word at \/report\/ \(no answer\)/);
});
test("two empty answers are not the same goods", async () => {
  assert.equal(sameGoods({ status: 200, text: "", digest: "0", location: null }, { status: 200, text: "", digest: "0", location: null }), false);
  assert.equal((await run({ empty: true, fault: "letter_wall" })).R40.status, "pass", "nothing was handed out that can be named");
  assert.deepEqual(words(await run({ empty: true, fault: "letter_wall" }, BASE_SEPOLIA, true)), ["fail", "pass"], "the counter knows better");
});

/** A shop on EVM whose goods are always the same bytes, whose record is by the header's text, and which refuses what its payment service refuses. */
async function sameBytes(double: string) {
  let runs = 0; const known = new Set<string>();
  const offer = { scheme: "exact", network: BASE_SEPOLIA, amount: "1000", maxTimeoutSeconds: 60, payTo: "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2" } };
  const server = http.createServer(async (q, r) => {
    try { for await (const _ of q); } catch { return; }
    const say = (code: number, h: Record<string, string> = {}) => { r.writeHead(code, { "content-type": "application/json", ...h }); r.end(code === 200 ? '{"report":"gold"}' : "{}"); };
    const no = () => say(402, { "payment-required": b64({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/report" }, accepts: [offer] }) }), h = q.headers["payment-signature"] as string | undefined;
    if (q.url !== "/report") return say(404);
    if (!h) return no();
    if (known.has(h)) return say(409);
    const call = async (path: string): Promise<any> => (await fetch(double + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload: read(h), paymentRequirements: offer }) })).json();
    if (!(await call("/verify")).isValid) return no();
    const done = await call("/settle");
    if (!done.success) return no();
    known.add(h); runs++;
    return say(200, { "payment-response": b64(done) });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/report`, executed: () => runs, close: () => { server.closeAllConnections(); server.close(); } };
}
/** R41 of one shop, and that the stand-in is as it was afterwards. */
async function r41(start: (d: string, n: Network) => Promise<{ url: string; executed?: () => number | Promise<number>; close(): unknown }>, network: Network, count = false) {
  const d = await startDouble(0), s = await start(d.url, network);
  try {
    const r = (await probeAgainElsewhere(s.url, d, { network, laterMs: 20, timeoutMs: 5_000, ...(count ? { executed: s.executed } : {}) }))[1], detail = r.detail as any;
    assert.equal(d.yesAgain, undefined, "the stand-in says no to a copy again");
    return { status: r.status, warning: detail.warning as string | undefined, yes: detail.when_the_service_says_yes_again };
  } finally { await s.close(); await d.close(); }
}
test("R41 passes and warns of a shop that knows a payment by its text, when the payment service says yes to it again", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) for (const count of [false, true]) {
    const { status, warning, yes } = await r41((d, n) => startAfterSaleServer(d, "knows_by_text", n), network, count);
    assert.equal(status, "pass", "a warning moves no verdict");
    assert.match(warning ?? "", /one payment bought the goods again once it was written another way: .*with one member more.*Know it by what it IS/);
    assert.deepEqual([yes.copies[0].copy, yes.copies[0].settle_asked, yes.told], ["unchanged", 0, undefined], "the same text is on its record");
  }
});
test("R41 warns of a shop that tells a nonce in capitals, or the same payment at another spelling of its address, from the one it sold", async () => {
  for (const [fault, copy] of [["by_letters", "with its hex in capitals"], ["by_place", "at /report/"]] as [Fault, string][]) for (const count of [false, true]) {
    const { status, warning, yes } = await r41((d, n) => shop(d, n, { fault, moving: true }), BASE_SEPOLIA, count);
    assert.equal(status, "pass", "a warning moves no verdict");
    assert.ok(warning?.includes(`one payment bought the goods again once it was written another way or sent to another spelling of the address: ${copy}. `), `${fault}: ${warning} ${JSON.stringify(yes)}`);
    const sound = await r41((d, n) => shop(d, n, { moving: true }), BASE_SEPOLIA, count);
    assert.deepEqual([sound.status, sound.warning, sound.yes.told], ["pass", undefined, undefined]);
    assert.deepEqual(sound.yes.copies.map((c: any) => c.copy).slice(-2), ["with its hex in capitals", "at /report/"], "both were asked of the sound one");
  }
  const solana = await r41((d, n) => shop(d, n, { moving: true }), DEVNET);
  assert.ok(!solana.yes.copies.some((c: any) => /capitals/.test(c.copy)), "a Solana transaction has no hex");
});
test("goods that are the same bytes for everybody: a record by the text is told with both readings, and warned of only with a counter", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) for (const stored of [false, true]) {
    const { status, warning, yes } = await r41((d, n) => shop(d, n, { fault: "by_text", stored }), network);
    assert.equal(status, "pass");
    assert.equal(warning, undefined, "from outside it can't be told from a record that is found afterwards");
    assert.match(yes.told, /for the rewritten copy alone and served it: .*Either its record knows a payment by its text.*or it found the payment on its record only afterwards.*--executed tells them apart/);
    assert.deepEqual([yes.copies[0].settle_asked, yes.copies[0].status], [0, stored ? 200 : 409]);
    assert.ok(yes.copies.slice(1).some((c: any) => c.settle_asked === 1 && c.status === 200));
    const sound = await r41((d, n) => shop(d, n, { stored }), network);
    assert.deepEqual([sound.warning, sound.yes.told], [undefined, undefined], "the same shop with a record by the payment");
    const counted = await r41(async (d) => sameBytes(d), BASE_SEPOLIA, true);
    assert.deepEqual([counted.status, counted.yes.told], ["pass", undefined]);
    assert.match(counted.warning ?? "", /The record knows a payment by its text/, "with a counter it is no question");
  }
});
test("behind a payment service that says yes again a record by the payment gets no word, stored answer or refusal", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as const) for (const start of [(d: string, n: Network) => startAfterSaleServer(d, "", n), (d: string, n: Network) => startHardenedServer(d, n),
    (d: string, n: Network) => shop(d, n, {}), (d: string, n: Network) => shop(d, n, { stored: true, moving: true })]) {
    const { status, warning, yes } = await r41(start, network);
    assert.deepEqual([status, warning, yes.told], ["pass", undefined, undefined], JSON.stringify(yes));
  }
});
test("behind a payment service that says yes again a shop without a record is told so, and is not warned", async () => {
  for (const start of [(d: string, n: Network) => startGapServer(d, "no_record", n), (d: string, n: Network) => startExample(d, "forgets", 0, n)]) {
    const { status, warning, yes } = await r41(start, BASE_SEPOLIA);
    assert.deepEqual([status, warning], ["pass", undefined]);
    assert.match(yes.told, /asked for the money again and gave the same bytes|keeps no record of its own/);
    assert.deepEqual(yes.copies.slice(0, 5).map((c: any) => [c.copy, c.settle_asked]), [["unchanged", 1], ["with its members in another order", 1],
      ["with the whole message in another order", 1], ["with one member more", 1], ["with its hex in capitals", 1]]);
  }
});
test("a shop that has failed R41 already gets no second word about its record", async () => {
  const { status, warning, yes } = await r41((d, n) => shop(d, n, { fault: "by_text", moving: true }), BASE_SEPOLIA);
  assert.deepEqual([status, warning, yes], ["fail", undefined, undefined]);
});

/** R41's detail and the money's own book, for a shop that sells on Base Sepolia. */
async function twoBuyers(start: (d: string) => Promise<{ url: string; close(): unknown }>, network: Network = BASE_SEPOLIA) {
  const d = await startDouble(0), s = await start(d.url);
  try {
    const r = (await probeAgainElsewhere(s.url, d, { network, laterMs: 20, timeoutMs: 5_000 }))[1], detail = r.detail as any;
    return { status: r.status, reason: detail.reason as string | undefined, warning: detail.warning as string | undefined, two: detail.two_buyers_one_nonce };
  } finally { await s.close(); await d.close(); }
}
test("R41 warns of a shop that knows a payment by its nonce alone: the second buyer gets the first one's answer", async () => {
  const { status, warning, two } = await twoBuyers((d) => startAfterSaleServer(d, "nonce_alone"));
  assert.equal(status, "pass", "a warning moves no verdict");
  assert.match(warning ?? "", /two buyers signed with the same nonce, and the second one got the goods without a settlement and the first one's receipt.*belongs to its payer/);
  assert.deepEqual([two.another_nonce, two.same_nonce], [{ status: 200, settled: true }, { status: 200, settled: false }]);
});
test("R41 tells of a shop that refuses the second buyer of one nonce: a sale is lost, and nothing is given away", async () => {
  const { status, warning, two } = await twoBuyers((d) => startAfterSaleServer(d, "nonce_refused"));
  assert.deepEqual([status, warning], ["pass", undefined]);
  assert.match(two.told, /was refused, .*loses that sale and gives nothing away/);
  assert.deepEqual([two.another_nonce, two.same_nonce], [{ status: 200, settled: true }, { status: 402, settled: false }]);
});
test("R41 control: two buyers with two nonces, or with one, are each served and charged, whatever the goods are", async () => {
  for (const start of [(d: string) => startAfterSaleServer(d), (d: string) => startHardenedServer(d, BASE_SEPOLIA), (d: string) => startGapServer(d, "", BASE_SEPOLIA),
    (d: string) => startExample(d, "", 0, BASE_SEPOLIA), (d: string) => shop(d, BASE_SEPOLIA, {}), (d: string) => shop(d, BASE_SEPOLIA, { stored: true })]) {
    const { status, warning, two } = await twoBuyers(start);
    assert.deepEqual([status, warning, two], ["pass", undefined, { another_nonce: { status: 200, settled: true }, same_nonce: { status: 200, settled: true } }]);
  }
});
test("R41 sends no second buyer where a payment has no nonce of its payer's", async () => {
  const { two } = await twoBuyers((d) => shop(d, DEVNET, {}), DEVNET);
  assert.equal(two, undefined);
});
test("R40: a site whose front file answers every address with one page is no fault, and one that asks for the payment there passes", async () => {
  for (const front of ["one page", "the wall"]) {
    const d = await startDouble(0), it = await shop(d.url, BASE_SEPOLIA, {}), asked: string[] = [];
    const site = http.createServer(async (q, r) => {
      const at = q.url!, h = q.headers["payment-signature"] as string | undefined;
      if (at.startsWith("/index.php/")) asked[asked.length] = `${at} ${h ? "paid" : "unpaid"}`;
      if (at.startsWith("/index.php/") && front === "one page") return void r.writeHead(200, { "content-type": "application/json" }).end('{"report":"gold"}');
      const up = await fetch(new URL(it.url).origin + at.replace("/index.php", ""), { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(up.headers);
      for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
      r.writeHead(up.status, headers).end(await up.text());
    });
    await new Promise<void>((ok) => site.listen(0, "127.0.0.1", ok));
    try {
      const [r40] = await probeAgainElsewhere(`http://127.0.0.1:${(site.address() as AddressInfo).port}/report`, d, { network: BASE_SEPOLIA, laterMs: 20 });
      assert.equal(r40.status, "pass", JSON.stringify(r40));   // even a page with the very words of the goods: everybody gets it, everywhere
      assert.equal((r40.detail as any).statuses["/index.php/report"], front === "one page" ? 200 : 402);
      assert.deepEqual([asked[0], asked.length, asked.some((a) => a.endsWith(" paid"))], ["/index.php/report unpaid", front === "one page" ? 2 : 1, false], asked.join());
    } finally { site.closeAllConnections(); site.close(); await it.close(); await d.close(); }
  }
});
test("R41: two buyers with one nonce are asked about in the same way where the money moves before the handler runs", async () => {
  const { status, warning, two } = await twoBuyers(async (d) => { const s = await startFlowServer(d, "", BASE_SEPOLIA); return { url: `${s.base}/upfront`, close: s.close }; });
  assert.deepEqual([status, warning, two], ["pass", undefined, { another_nonce: { status: 200, settled: true }, same_nonce: { status: 200, settled: true } }]);
});
test("R41: a receipt whose members are no text ends no run and names nobody", async () => {
  const { status, warning, two } = await twoBuyers(async (d) => {
    const it = await startAfterSaleServer(d);
    const front = http.createServer(async (q, r) => {
      const h = q.headers["payment-signature"] as string | undefined, up = await fetch(new URL(it.url).origin + q.url, { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(up.headers);
      for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
      if (headers["payment-response"]) headers["payment-response"] = b64({ success: true, payer: { toString: 1 }, transaction: { toString: 1 } });
      r.writeHead(up.status, headers).end(await up.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/report`, close: async () => { front.closeAllConnections(); front.close(); await it.close(); } };
  });
  assert.deepEqual([status, warning, two.same_nonce], ["pass", undefined, { status: 200, settled: true }]);
});
test("R40: an answer that is no word behind the front file's name leaves the check open, and a redirect is a word", async () => {
  for (const status of [...NO_WORD, 301, 404]) {
    const d = await startDouble(0), s = await speechless(await shop(d.url, BASE_SEPOLIA, {}), ({ path }) => (path.startsWith("/index.php") ? status : null));
    try {
      const [r40] = await probeAgainElsewhere(s.url, d, { network: BASE_SEPOLIA, laterMs: 20 });
      assert.equal(r40.status, status === 301 || status === 404 ? "pass" : "unsupported", JSON.stringify(r40));
      if (r40.status !== "pass") assert.ok((r40.detail as any).reason.includes(`no word at /index.php/report (${status || "no answer"})`), JSON.stringify(r40));
    } finally { await s.close(); await d.close(); }
  }
});
test("R41: a shop that says nothing of itself passes nothing, and an answer that is no word is taken for no refusal of the second buyer", async () => {
  for (const status of SHUT) {
    const d = await startDouble(0), s = await shutShop(status);
    try { for (const r of await probeAgainElsewhere(s.url, d, { network: BASE_SEPOLIA, timeoutMs: 300 })) assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`); } finally { await s.close(); await d.close(); }
  }
  for (const status of NO_WORD) {
    let first: any;
    const { status: r41, reason, warning, two } = await twoBuyers(async (d) => speechless(await startAfterSaleServer(d), ({ payment }) => {
      const a = payment?.payload?.authorization;
      first ??= a;
      return a && a.nonce === first.nonce && a.from !== first.from ? status : null;
    }));
    assert.deepEqual([r41, warning, two.same_nonce], ["unsupported", undefined, { status, settled: false }]);
    assert.ok(reason?.includes(`no word on a second buyer whose payment has the first one's nonce (${status || "no answer"})`), reason);
  }
});
test("R40 and R41: a shop that is sound first and says 503 from a certain request on, whichever it is, passes neither once it has said it", async () => {
  /** One run in front of a shop that answers `status` to each request from the nth on; the requests are counted, and those of R40 are the ones before the first copy. */
  const from = async (nth: number, status: number) => {
    let n = 0, lastOfR40 = 0;
    const d = await startDouble(0), s = await speechless(await startAfterSaleServer(d.url), ({ path }) => { n++; if (path.startsWith("/index.php")) lastOfR40 = n; return n >= nth ? status : null; });
    try {
      const rs = await probeAgainElsewhere(s.url, d, { network: BASE_SEPOLIA, laterMs: 5, timeoutMs: 2_000 });
      return { rs, n, lastOfR40, said: rs.map((r) => r.status) };
    } finally { await s.close(); await d.close(); }
  };
  const sound = await from(Infinity, 0);
  assert.deepEqual(sound.said, ["pass", "pass"], JSON.stringify(sound.rs));
  for (let nth = 1; nth <= sound.n; nth++) {
    const { rs, said } = await from(nth, 503);
    assert.equal(said[1], "unsupported", `R41, 503 from request ${nth} of ${sound.n} on: ${JSON.stringify(rs[1])}`);
    assert.equal(said[0], nth <= sound.lastOfR40 ? "unsupported" : "pass", `R40, 503 from request ${nth} on: ${JSON.stringify(rs[0])}`);
    if (nth > sound.lastOfR40) assert.match(JSON.stringify(rs[1].detail), /503/, "the status is named");
  }
  for (const status of NO_WORD) assert.deepEqual((await from(sound.lastOfR40 + 1, status)).said, ["pass", "unsupported"], String(status));
});
test("R41: a 500 behind a payment service that was asked and said no is the shop's refusal, badly told", async () => {
  const d = await startDouble(0), sold = new Set<string>();
  const offer = { scheme: "exact", network: BASE_SEPOLIA, amount: "1000", maxTimeoutSeconds: 60, payTo: "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2" } };
  const server = http.createServer(async (q, r) => {
    const say = (code: number, h: Record<string, string> = {}) => { r.writeHead(code, { "content-type": "application/json", ...h }).end(code === 200 ? `{"report":"gold ${sold.size}"}` : "{}"); }, h = q.headers["payment-signature"] as string | undefined;
    if (q.url !== "/report") return say(404);
    if (!h) return say(402, { "payment-required": b64({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/report" }, accepts: [offer] }) });
    const p = read(h), a = p.payload.authorization, id = a.from + a.nonce;
    if (sold.has(id) && d.yesAgain) return say(409);
    const done: any = await (await fetch(`${d.url}/settle`, { method: "POST", body: JSON.stringify({ x402Version: 2, paymentPayload: p, paymentRequirements: offer }) })).json();
    if (!done.success) return say(500);
    sold.add(id);
    return say(200, { "payment-response": b64(done) });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    const rs = await probeAgainElsewhere(`http://127.0.0.1:${(server.address() as AddressInfo).port}/report`, d, { network: BASE_SEPOLIA, laterMs: 5 });
    assert.deepEqual(rs.map((r) => r.status), ["pass", "pass"], JSON.stringify(rs));
    assert.ok((rs[1].detail as any).tries.some((t: any) => t.status === 500));
  } finally { server.closeAllConnections(); server.close(); await d.close(); }
});
