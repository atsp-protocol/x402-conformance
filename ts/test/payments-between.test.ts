// R41 with --payments-between: a payment that was served, sent again after N others and before its end. On loopback, behind the stand-in for a payment service.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startAfterSaleServer, type AfterSaleFault } from "../example/after-sale-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { probeAgainElsewhere, R41 } from "../src/again-elsewhere.js";
import { doubleTransaction, startDouble } from "../src/double.js";
import { paymentsBetween } from "../src/payments-between.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", NETS = [EVM, SVM] as const;
type Shop = { url: string; executed?: () => number; close(): Promise<void> };
type Start = (service: string, network: string) => Promise<Shop>;
const after = (fault: AfterSaleFault): Start => (f, n) => startAfterSaleServer(f, fault, n);

/** R41 of one shop with n payments in between, and that the stand-in is left as it was found. */
async function r41(start: Start, n: number | undefined, network: string = EVM, counted = false) {
  const d = await startDouble(0), s = await start(d.url, network);
  try {
    const opts: object = { network, laterMs: 20, timeoutMs: 5_000, ...(n === undefined ? {} : { paymentsBetween: n }), ...(counted ? { executed: s.executed } : {}) };
    const r: any = (await probeAgainElsewhere(s.url, d, opts))[1];
    assert.equal(r.check, R41);
    assert.equal(d.yesAgain, undefined, "the stand-in says no to a copy again");
    return { status: r.status as string, detail: r.detail, between: r.detail.after_other_payments, settles: d.successes.length, said: JSON.stringify(r, null, 1) };
  } finally { await s.close(); await d.close(); }
}
/** A shop with something in front of it that changes what goes out, or answers in its place. */
const front = (shop: Start, change: (paid: number, body: string) => { status?: number; body: string }): Start => async (f, n) => {
  const inner = await shop(f, n);
  let paid = 0;
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined;
    if (h) paid++;
    const early = change(paid, "");
    if (h && early.status) return void rs.writeHead(early.status).end("{}");
    const got = await fetch(new URL(inner.url).origin + rq.url!, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {}), text = await got.text(), body = got.status === 200 ? change(paid, text).body : text;
    rs.writeHead(got.status, Object.fromEntries([...got.headers].filter(([k]) => k !== "content-length"))).end(body);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report`, executed: inner.executed,
    close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await inner.close(); } };
};

/** A shop without any record, that sells so many times and then answers `then`. */
async function noRecord(sales: number, then: number) {
  const double: any = { successes: [], calls: [], yesAgain: undefined }; let n = 0;
  const accepted = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x857b06519E91e3A54538791bDbb0E22373e36b66", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
  return paymentsBetween(3, { double, accepted, headerOf: (p) => JSON.stringify(p), runs: async () => null, sameGoods: (a, b) => a.text.slice(0, 4) === b.text.slice(0, 4),
    ask: async (h) => {
      if (++n > sales) return { status: then, text: "", digest: "" };
      double.calls.push({ path: "/settle" }); double.successes.push(doubleTransaction(JSON.parse(h)));
      return { status: 200, text: `gold ${n}`, digest: String(n) };
    } });
}
test("R41 with payments between: a limit, an error or silence at the two that come again is no word on the shop's record", async () => {
  for (const status of [404, 408, 425, 429, 500, 503, 0]) for (const sales of [4, 5]) {   // both of them run into it, or the first payment alone
    const got = await noRecord(sales, status);
    assert.match(String(got.stopped), new RegExp(`answered ${status || "nothing"}.*no word on its record`), `${status} after ${sales}: ${JSON.stringify(got)}`);
  }
  assert.match(String((await noRecord(5, 402)).told), /nothing was forgotten here with time/, "the last one sold again and the first one refused: told, and not passed in silence");
  assert.match(String((await noRecord(99, 402)).told), /nothing was forgotten here that was on a record before/, "control: without a limit that shop is told as before");
  assert.deepEqual(Object.keys(await noRecord(4, 409)).filter((k) => ["stopped", "told", "warning"].includes(k)), [], "control: a refusal of both by the shop itself is what a record does");
});
test("R41 with payments between control: a shop that keeps every sale sells nothing for the first payment, nor for the last of the others", async () => {
  for (const network of NETS) for (const [start, counted] of [[after(""), false], [after(""), true], [(f: string, n: string) => startHardenedServer(f, n), false]] as [Start, boolean][]) {
    const r = await r41(start, 5, network, counted);
    assert.deepEqual([r.status, r.detail.warning, r.detail.warnings, r.between?.told], ["pass", undefined, undefined, undefined], r.said);
    assert.deepEqual([r.between.asked, r.between.paid], [5, 5], r.said);
    assert.equal(r.between.last_again.settle_asked, 0, r.said);
    assert.equal(r.between.first_again.settle_asked, 0, r.said);
  }
});
test("R41 with payments between warns of a shop whose record forgets a payment that is still good", async () => {
  for (const network of NETS) for (const counted of [false, true]) {
    const r = await r41(after("keeps_three"), 3, network, counted);
    assert.equal(r.status, "pass", "a warning moves no verdict");
    assert.match(r.detail.warning ?? "", /after 3 other payments the first one bought the goods again, before its end/, r.said);
    assert.equal(r.between.last_again.settle_asked, 0, "the last of them was on the record");
  }
  const few = await r41(after("keeps_three"), 2);
  assert.deepEqual([few.status, few.detail.warning], ["pass", undefined], "two others are not enough to push it out: the number is the seller's to choose");
});
test("R41 without the option asks nothing of it and says nothing of it", async () => {
  const [without, sound] = [await r41(after("keeps_three"), undefined), await r41(after(""), undefined)];
  for (const r of [without, sound]) {
    assert.deepEqual([r.status, r.between, r.detail.warning, r.settles], ["pass", undefined, undefined, 4], r.said);   // its own two, and the second buyer's two
    assert.deepEqual(Object.keys(r.detail).sort(), ["network", "tries", "two_buyers_one_nonce", "when_the_service_says_yes_again", ...(r.detail.not_seen ? ["not_seen"] : [])].sort());
  }
});
test("R41 with payments between: a shop without a record, and goods that are the same bytes, are told and not warned of", async () => {
  const none = await r41((f, n) => startGapServer(f, "no_record", n), 3);
  assert.deepEqual([none.status, none.detail.warning], ["pass", undefined], none.said);
  assert.match(none.between.told, /the last of the others bought again as well/);
  const same = front(after("keeps_three"), (_paid, body) => ({ body: body.replace(/copy \d+/, "copy") }));
  const r = await r41(same, 3);
  assert.deepEqual([r.status, r.detail.warning], ["pass", undefined], r.said);
  assert.match(r.between.told, /--executed tells them apart/);
  const counted = await r41(same, 3, EVM, true);
  assert.match(counted.detail.warning ?? "", /the first one bought the goods again/, "with a counter it is no question");
});
test("R41 is not graded where a limit of the shop, or the first payment's end, stops the payments in between", async () => {
  const limited = await r41(front(after(""), (paid, body) => ({ body, ...(paid > 30 ? { status: 429 } : {}) })), 40);   // R41 has other questions before this one, and they need their own payments
  assert.equal(limited.status, "unsupported", limited.said);
  assert.match(limited.detail.reason, /stopped after \d+ of 40: the server answered 429/);
  assert.ok(limited.between.paid < 40 && limited.between.first_again === undefined, limited.said);
  // the offer's own time: a payment that is good for three seconds alone is over before the others are through
  const short: Start = async (f, n) => {
    const inner = await startAfterSaleServer(f, "", n), s = http.createServer(async (rq, rs) => {
      const h = rq.headers["payment-signature"] as string | undefined, got = await fetch(inner.url, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {}), hs = Object.fromEntries(got.headers);
      if (h) await new Promise((ok) => setTimeout(ok, 150));
      if (hs["payment-required"]) hs["payment-required"] = Buffer.from(Buffer.from(hs["payment-required"], "base64").toString().replace('"maxTimeoutSeconds":60', '"maxTimeoutSeconds":3')).toString("base64");
      rs.writeHead(got.status, hs).end(await got.text());
    });
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await inner.close(); } };
  };
  const over = await r41(short, 50);
  assert.equal(over.status, "unsupported", over.said);
  assert.match(over.detail.reason, /stopped after \d+ of 50: the first payment's own time was nearly over/);
});
test("--payments-between is handed from the command line to R41, wants a whole number and goes with --extended alone", async () => {
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "probe", ...args],
    { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const [port] = await freePorts(1), shop = await startAfterSaleServer(`http://127.0.0.1:${port}`, "keeps_three");
  try {
    const args = ["--resource", shop.url, "--port", String(port), "--network", EVM, "--timeout", "4"];
    const r = await cli([...args, "--extended", "--payments-between", "3"]), row = r.out && JSON.parse(r.out).results.find((x: any) => x.check === R41);
    assert.match(row?.detail?.warning ?? "", /after 3 other payments/, r.err.slice(-800));
    assert.equal(JSON.parse(r.out).provenance.run.options.payments_between, "3");
    for (const [more, said] of [[["--payments-between", "3"], /goes with probe --resource and --extended or --all/], [["--extended", "--payments-between", "0"], /whole number from 1 to 5000/],
      [["--extended", "--payments-between", "5001"], /whole number from 1 to 5000/], [["--extended", "--payments-between", "3", "--pays-for-a-time"], /does not go with --pays-for-a-time/]] as [string[], RegExp][]) {
      const no = await cli([...args, ...more]);
      assert.deepEqual([no.code, no.out], [2, ""], no.err.slice(0, 300));
      assert.match(no.err, said);
    }
    const all = await cli([...args, "--all"]);
    assert.match(all.err.slice(all.err.indexOf("WHAT THIS RUN DID NOT TRY")), /^  - one case more of R41: --payments-between N/m, all.err.slice(-2500));
  } finally { await shop.close(); }
});
