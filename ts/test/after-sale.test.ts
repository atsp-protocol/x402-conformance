// R44 and R45: what a sale leaves behind. On loopback, behind the double: a shop written for them, and the shops of this repository that sell.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { execFile } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentSignatureHeader } from "@x402/core/http";
import { startAfterSaleServer, type AfterSaleFault } from "../example/after-sale-server.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startOwnTermsServer } from "../example/own-terms-server.js";
import { startExample } from "../example/server.js";
import { type AfterSaleOptions, FOREIGN_RESOURCE, probeAfterSale, receiptIn, R44, R45 } from "../src/after-sale.js";
import { startDouble } from "../src/double.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
type Started = { url: string; close(): Promise<void>; executed?: () => number };
async function run(start: (double: string) => Promise<Started>, network: string, counted = false, more: AfterSaleOptions = {}) {
  const d = await startDouble(0), s = await start(d.url);
  try {
    const rs = await probeAfterSale(s.url, d, { network, timeoutMs: 5_000, ...more, ...(counted && s.executed ? { executed: s.executed } : {}) });
    assert.deepEqual(rs.map((r) => [r.check, r.severity]), [[R44, "warning"], [R45, "warning"]]);
    assert.equal(d.refusesAll, undefined, "the double is left as it was found");
    return { r44: rs[0] as any, r45: rs[1] as any, said: JSON.stringify(rs, null, 1) };
  } finally { await s.close(); await d.close(); }
}
const shop = (fault: AfterSaleFault, network = EVM, format: "eip712" | "jws" = "eip712", counted = false) =>
  run((f) => startAfterSaleServer(f, fault, network, 0, format), network, counted);

test("R44 control: a shop that gives the stored answer to the signature that paid passes", async () => {
  for (const counted of [false, true]) {
    const r = await shop("", EVM, "eip712", counted);
    assert.equal(r.r44.status, "pass", r.said);
    assert.deepEqual(r.r44.detail.tries.map((t: any) => t.status >= 400), [true, true, true], r.said);
  }
});
test("R44 catches a shop that knows its payer by the nonce, which stands on the chain", async () => {
  const r = await shop("knows_by_nonce");
  assert.equal(r.r44.status, "fail", r.said);
  assert.match(r.r44.detail.error, /with another signature; the same authorization without a signature\. Payer/);
  assert.equal(r.r45.status, "pass", r.said);
});
test("R44 catches a shop that takes a transaction's name for a payment", async () => {
  const r = await shop("knows_by_name");
  assert.equal(r.r44.status, "fail", r.said);
  assert.match(r.r44.detail.error, /payment with the transaction's name alone\. Payer/);
});
test("R44 is not applicable where the whole payment stands on the chain", async () => {
  const r = await shop("", SVM);
  assert.equal(r.r44.status, "not_applicable", r.said);
  assert.equal(r.r45.status, "pass", r.said);
});
test("R45 control: a receipt with this sale's facts passes, in both forms and on both networks", async () => {
  for (const network of [EVM, SVM]) for (const format of ["eip712", "jws"] as const) {
    const r = await shop("", network, format);
    assert.equal(r.r45.status, "pass", r.said);
    assert.notEqual(r.r45.detail.with_a_foreign_resource.receipt.resourceUrl, FOREIGN_RESOURCE);
  }
});
test("R45 catches a receipt with the address the buyer wrote", async () => {
  for (const format of ["eip712", "jws"] as const) {
    const r = await shop("buyers_address", EVM, format);
    assert.equal(r.r45.status, "fail", r.said);
    assert.match(r.r45.detail.error, /resourceUrl is the address the buyer wrote into the payment/);
    assert.equal(r.r44.status, "pass", r.said);
  }
});
test("R45 catches a receipt with a fixed network, and is not applicable without a receipt", async () => {
  const r = await shop("fixed_facts");
  assert.equal(r.r45.status, "fail", r.said);
  assert.match(r.r45.detail.error, /network says "eip155:1", the sale was on eip155:84532/);
  assert.equal((await shop("no_receipt")).r45.status, "not_applicable");
});
test("R45: a shop behind a public address names that one in its 402 and its receipt, and passes", async () => {
  const r = await run((f) => startAfterSaleServer(f, "", EVM, 0, "eip712", "https://shop.example/v1/report"), EVM);
  assert.equal(r.r45.status, "pass", r.said);
  assert.equal(r.r45.detail.receipt.resourceUrl, "https://shop.example/v1/report");
});
test("a receipt that can't be read is told apart from none", () => {
  const pr = (receipt: unknown) => ({ extensions: { "offer-receipt": { info: { receipt } } } });
  assert.equal(receiptIn({}), undefined);
  assert.equal(receiptIn(null), undefined);
  assert.equal(receiptIn(pr({ format: "jws", signature: "no" })), null);
  assert.deepEqual(receiptIn(pr({ format: "eip712", payload: { network: "x" } })), { network: "x" });
});
test("R44: the stock example, the model shop and the shops with another fault hand a stranger nothing", async () => {
  const shops: [string, (f: string) => Promise<Started>][] = [["the stock example", (f) => startExample(f, "", 0, EVM) as Promise<Started>],
    ["own-terms-server", (f) => startOwnTermsServer(f, "control", EVM)],
    ...(["", "same_atomic", "late_duplicate", "no_record"] as GapFault[]).map((g): [string, (f: string) => Promise<Started>] => [`gap-server ${g}`, (f) => startGapServer(f, g, EVM)])];
  for (const [name, start] of shops) {
    const r = await run(start, EVM);
    assert.equal(r.r44.status, "pass", `${name}: ${r.said}`);
    assert.equal(r.r45.status, "not_applicable", `${name}: ${r.said}`);
  }
});
test("R44 and R45 are not graded where the good sale did not go through", async () => {
  const r = await run((f) => startGapServer(f, "verify_only", EVM), EVM);
  assert.deepEqual([r.r44.status, r.r45.status], ["unsupported", "unsupported"], r.said);
});

// With the seller's word that the goods are private: the signature that paid can be read on the chain too.
const WORD: AfterSaleOptions = { goodsArePrivate: true };
const AS_PAID = "the whole payment as the chain shows it";
const mine = (fault: AfterSaleFault, more = WORD, counted = false) => run((f) => startAfterSaleServer(f, fault), EVM, counted, more);

test("R44 control: with private goods a shop that asks for the buyer's own id refuses the stranger, and the buyer still gets the stored answer", async () => {
  for (const counted of [false, true]) {
    const r = await mine("private_goods", WORD, counted);
    assert.equal(r.r44.status, "pass", r.said);
    assert.equal(r.r44.detail.tries.at(-1).stranger, AS_PAID);
    assert.ok(r.r44.detail.tries.at(-1).status >= 400, r.said);
    assert.deepEqual(r.r44.detail.the_buyer_again, { status: 200, stored_answer: true }, r.said);
    assert.equal(r.r45.status, "pass", r.said);
  }
});
test("R44 catches a shop with private goods that knows its buyer by the signature, which stands on the chain after the sale", async () => {
  const r = await mine("knows_by_signature");
  assert.equal(r.r44.status, "fail", r.said);
  assert.match(r.r44.detail.error, /with the whole payment as the chain shows it.*payment-identifier/s);
  assert.deepEqual(r.r44.detail.tries.map((t: any) => t.status), [402, 402, 402, 200], r.said);
});
test("R44: a shop with private goods that takes no id and gives the stored answer to the signature is caught too", async () => {
  const r = await mine("");
  assert.equal(r.r44.status, "fail", r.said);
});
test("R44 without the seller's word sends no whole payment, also where the route takes an id", async () => {
  for (const fault of ["", "private_goods", "knows_by_signature"] as const) {
    const r = await mine(fault, {});
    assert.equal(r.r44.status, "pass", r.said);
    assert.equal(r.r44.detail.tries.length, 3, r.said);
    assert.equal(r.r44.detail.the_buyer_again, undefined);
  }
});
test("R44 with private goods: the stranger does not know the query of the buyer, and a shop that never gives an answer twice passes", async () => {
  const asked: string[] = [];
  const front = (answers: "never_twice" | "by_query") => async (f: string): Promise<Started> => {
    const shop = await startAfterSaleServer(f, "knows_by_signature"), kept = new Map<string, string>();
    const s = http.createServer(async (rq, rs) => {
      const h = rq.headers["payment-signature"] as string | undefined, a = h ? decodePaymentSignatureHeader(h).payload as any : null;
      const nonce = a?.authorization?.nonce ?? "", at = answers === "by_query" ? String(rq.url) : "";
      if (h) asked.push(String(rq.url));
      if (nonce && kept.has(nonce) && (answers === "never_twice" || kept.get(nonce) !== at)) return void rs.writeHead(409).end("{}");
      const got = await fetch(`${shop.base}${rq.url}`, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {});
      if (got.status === 200) kept.set(nonce, at);
      rs.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
    });
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report?for=alice`,
      close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await shop.close(); } };
  };
  const never = await run(front("never_twice"), EVM, false, WORD);
  assert.equal(never.r44.status, "pass", never.said);
  assert.deepEqual(never.r44.detail.the_buyer_again, { status: 409, stored_answer: false }, "told, and not graded");
  asked.length = 0;
  const query = await run(front("by_query"), EVM, false, WORD);
  assert.equal(query.r44.status, "pass", query.said);
  assert.ok(asked.includes("/report"), "the stranger asked without the query");
});
test("R44 with private goods is not graded where the sale with an id did not go through", async () => {
  let sales = 0;
  const r = await run(async (f) => {
    const shop = await startAfterSaleServer(f, "private_goods");
    const s = http.createServer(async (rq, rs) => {
      const h = rq.headers["payment-signature"] as string | undefined, id = h && (decodePaymentSignatureHeader(h) as any).extensions?.["payment-identifier"]?.info?.id;
      if (id && ++sales) return void rs.writeHead(503).end("{}");
      const got = await fetch(`${shop.base}${rq.url}`, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {});
      rs.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
    });
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await shop.close(); } };
  }, EVM, false, WORD);
  assert.equal(sales, 1);
  assert.equal(r.r44.status, "unsupported", r.said);
});
test("--private-goods is handed from the command line to R44, and goes with --extended alone", async () => {
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "probe", ...args],
    { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const [port] = await freePorts(1), shop = await startAfterSaleServer(`http://127.0.0.1:${port}`, "knows_by_signature");
  try {
    const args = ["--resource", shop.url, "--port", String(port), "--network", EVM, "--extended"];
    const r = await cli([...args, "--private-goods", "--timeout", "2"]), doc = JSON.parse(r.out), row = doc.results.find((x: any) => x.check === R44);
    assert.deepEqual([row.status, row.severity, doc.provenance.run.options.private_goods], ["fail", "warning", true], JSON.stringify(row, null, 1));
    const alone = await cli([...args.slice(0, -1), "--private-goods"]);
    assert.equal(alone.code, 2);
    assert.match(alone.err, /--private-goods goes with probe --resource and --extended or --all/);
  } finally { await shop.close(); }
});

// An answer that is no word: a stranger who meets an error, a limit or silence was refused nothing, and that is no pass.
/** A front before the sound shop. `n` counts the payments that came: 1 the sale, 2 to 4 the three strangers; with private goods 5 is the second sale, 6 its
 *  stranger, 7 the buyer again; then R45's purchase. It answers those in `at` with `status` alone, 0 with a cut connection, and hands on the rest. */
const answering = (at: number[], status: number, fault: AfterSaleFault = "private_goods", headers: Record<string, string> = {}) => async (f: string): Promise<Started> => {
  const shop = await startAfterSaleServer(f, fault);
  let n = 0;
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined;
    if (h && at.includes(++n)) return void (status === 0 ? rq.socket.destroy() : rs.writeHead(status, headers).end("{}"));
    const got = await fetch(`${shop.base}${rq.url}`, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {});
    rs.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await shop.close(); } };
};
/** A front that lets the sound shop look at the payment, and then puts `status` in the place of its refusal. */
const breaksAfter = (status: number, fault: AfterSaleFault = "private_goods") => async (f: string): Promise<Started> => {
  const shop = await startAfterSaleServer(f, fault);
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined, got = await fetch(`${shop.base}${rq.url}`, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {});
    if (h && got.status >= 400) return void (status === 0 ? rq.socket.destroy() : rs.writeHead(status).end("{}"));
    rs.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/report`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await shop.close(); } };
};
/** A shop that keeps no record: it asks its payment service about every payment. */
const forgets = (status: number) => async (f: string): Promise<Started> => {
  const shop = await startGapServer(f, "no_record", EVM);
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined, got = await fetch(shop.url, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {});
    if (h && got.status >= 400) return void (status === 0 ? rq.socket.destroy() : rs.writeHead(status).end("{}"));
    rs.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await shop.close(); } };
};
const SIGNED = "the same authorization with another signature", UNSIGNED = "the same authorization without a signature", NAMED = "the transaction's name alone";

test("R44: an error, a limit or silence to each stranger is no refusal and no pass, and the status is said", async () => {
  for (const status of [503, 500, 429, 408, 425]) {
    const three = await run(answering([2, 3, 4], status), EVM);
    assert.equal(three.r44.status, "unsupported", three.said);
    for (const who of [SIGNED, UNSIGNED, NAMED]) assert.ok(three.r44.detail.reason.includes(`${who} (HTTP ${status})`), three.said);
    const four = await run(answering([2, 3, 4, 6], status), EVM, false, WORD);
    assert.equal(four.r44.status, "unsupported", four.said);
    assert.ok(four.r44.detail.reason.includes(`${AS_PAID} (HTTP ${status})`), four.said);
  }
});
test("R44: one stranger without a word is no pass, though the others were refused plainly", async () => {
  for (const [at, who] of [[2, SIGNED], [3, UNSIGNED], [4, NAMED], [6, AS_PAID]] as const) for (const status of [503, 0]) {
    const r = await run(answering([at], status), EVM, false, WORD);
    assert.equal(r.r44.status, "unsupported", r.said);
    assert.ok(r.r44.detail.reason.includes(who), r.said);
    assert.equal([SIGNED, UNSIGNED, NAMED, AS_PAID].filter((x) => r.r44.detail.reason.includes(x)).length, 1, `and no other is named: ${r.said}`);
  }
});
test("R44: a redirect is no refusal, nor is a 404 where the sale was made; a plain 4xx is one, 410 too; and goods for one stranger fail whatever the others met", async () => {
  assert.equal((await run(answering([2, 3, 4], 302, "private_goods", { location: "/elsewhere" }), EVM)).r44.status, "unsupported");
  for (const status of [400, 401, 403, 409, 410, 422]) assert.equal((await run(answering([2, 3, 4, 6], status), EVM, false, WORD)).r44.status, "pass", String(status));
  const gone = (await run(answering([2, 3, 4, 6], 404), EVM, false, WORD)).r44;
  assert.equal(gone.status, "unsupported");
  assert.match(JSON.stringify(gone), /HTTP 404.*nor does a 404 where the sale was made/);
  assert.equal((await run(answering([2, 4], 503, "knows_by_nonce"), EVM)).r44.status, "fail");
  assert.equal((await run(answering([2, 3, 4], 503, "knows_by_signature"), EVM, false, WORD)).r44.status, "fail");
});
test("R45: a second purchase that met an error, or was served without a receipt, compares nothing and is no pass; a plain refusal is as good as a right receipt", async () => {
  for (const status of [503, 429, 0]) {
    const r = await run(answering([5], status, ""), EVM);
    assert.equal(r.r45.status, "unsupported", r.said);
    assert.equal(r.r44.status, "pass", r.said);
  }
  assert.equal((await run(answering([5], 400, ""), EVM)).r45.status, "pass");
  assert.equal((await run(answering([5], 200, ""), EVM)).r45.status, "unsupported", "served, and no receipt to look at");
});
test("R44: a shop whose payment service said no, and that then answers 500 or 503, has refused, and told it badly; a cut connection stays no word", async () => {
  for (const status of [500, 503, 425]) {
    const r = await run(forgets(status), EVM);
    assert.equal(r.r44.status, "pass", r.said);
    assert.deepEqual(r.r44.detail.tries.map((t: any) => t.status), [status, status, status], "and the status stays in the result");
  }
  assert.equal((await run(forgets(0), EVM)).r44.status, "unsupported");
  const own = await run(breaksAfter(503), EVM);   // this one refuses from its record and asks nobody: from outside a 503 alone
  assert.equal(own.r44.status, "unsupported", own.said);
});
