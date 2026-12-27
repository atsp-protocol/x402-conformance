// R11h, R42 and X3: three checks that need one word from the seller. On loopback, behind the facilitator double.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { badMoment, type Moment } from "./bad-moment.js";
import { startMcpServer, PAID_TOOL, type McpFault } from "../example/mcp-server.js";
import { startOrderServer, type OrderFault } from "../example/order-server.js";
import { startDouble } from "../src/double.js";
import { probeEmptyAnswer, probeItemBinding, probeRefusedPaymentOrders } from "../src/seller-told.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", NETS = [EVM, SVM] as const;
async function shop<T>(fault: OrderFault, network: string, run: (base: string, d: Awaited<ReturnType<typeof startDouble>>) => Promise<T>): Promise<T> {
  const d = await startDouble(0), s = await startOrderServer(d.url, fault, network);
  try { return await run(s.base, d); } finally { await s.close(); await d.close(); }
}
const one = (rs: any[]) => { assert.equal(rs.length, 1); return { ...rs[0], said: JSON.stringify(rs[0], null, 1) }; };
const item = (base: string, id: string) => ({ url: `${base}/order?id=${id}`, body: JSON.stringify({ id }) });
const items = (fault: OrderFault, network: string, opts = {}) => shop(fault, network, async (b, d) => one(await probeItemBinding(item(b, "mug"), item(b, "car"), d, { network, ...opts })));
const orders = (fault: OrderFault, network: string, opts = {}) => shop(fault, network, async (b, d) => one(await probeRefusedPaymentOrders(`${b}/order?id=mug`, d,
  { orders: `${b}/orders`, paidSays: '"status":"paid"', network, method: "POST", body: "{}", ...opts })));

test("R11h control: a shop that refuses two names for the item passes", async () => {
  for (const network of NETS) for (const opts of [{}, { dearSays: "car" }]) {
    const r = await items("", network, opts);
    assert.equal(r.status, "pass", r.said);
    assert.equal(r.detail.cases["cheap address, dear body"].status, 400);
  }
});
test("R11h catches a price from the address and goods from the body, and the other way round", async () => {
  for (const network of NETS) for (const [fault, mix] of [["goods_from_body", "cheap address, dear body"], ["price_from_body", "dear address, cheap body"]] as const) {
    const r = await items(fault, network);
    assert.equal(r.status, "fail", r.said);
    assert.deepEqual([r.detail.cases[mix].asked, r.detail.cases[mix].goods], ["10000", "dear"]);
    assert.match(r.detail.error, new RegExp(mix));
  }
});
test("R11h is not graded when the items have one price, or their goods cannot be told apart", async () => {
  await shop("", EVM, async (b, d) => {
    const same = one(await probeItemBinding(item(b, "mug"), item(b, "mug"), d));
    assert.match(same.detail.reason, /at a higher price/);
    const words = one(await probeItemBinding(item(b, "mug"), item(b, "car"), d, { dearSays: "goods" }));
    assert.deepEqual([words.status, /words given/.test(words.detail.reason)], ["unsupported", true], words.said);
  });
});

test("R11h is not graded when the two items, or a mixed request, are priced in another token: such amounts say nothing of each other", async () => {
  const usdc = "0x036CbD53842c5426634e7929541eC2318f3dCF7e", other = "0x4200000000000000000000000000000000000006";
  // the dear item costs 1000000 USDC units; what the shop asks for a mix, and in which token, differs
  const priced = (dear: string, mix: string) => http.createServer(async (q, r) => {
    let text = ""; try { for await (const c of q) text += c; } catch { return; }
    const there = new URL(q.url!, "http://x").searchParams.get("id"), here = JSON.parse(text).id;
    const [amount, asset] = there !== here ? ["5", mix] : here === "car" ? ["1000000", dear] : ["1000", usdc];
    const accepts = [{ scheme: "exact", network: EVM, amount, asset, payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "T", version: "2" } }];
    if (q.headers["payment-signature"]) return void r.end(JSON.stringify({ goods: here }));
    r.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/order" }, accepts })).toString("base64") }).end();
  });
  for (const [dear, mix, status, why] of [[other, usdc, "unsupported", /in the same token/], [usdc, other, "unsupported", /nothing could be told/], [usdc, usdc, "fail", undefined]] as const) {
    const d = await startDouble(0), s = priced(dear, mix); await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    try {
      const base = `http://127.0.0.1:${(s.address() as AddressInfo).port}`, r = one(await probeItemBinding(item(base, "mug"), item(base, "car"), d, { network: EVM }));
      assert.equal(r.status, status, r.said);
      if (why) assert.match(r.detail.reason, why);
    } finally { s.closeAllConnections(); s.close(); await d.close(); }
  }
});

test("R42 control: a shop that writes an order as paid only after a yes of /settle passes", async () => {
  for (const network of NETS) {
    const r = await orders("", network);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual([r.detail.control.added, r.detail.cases.verify_refused.added, r.detail.cases.settle_failed.added], [1, 0, 0]);
  }
});
test("R42 catches an order written as paid before /settle, and one written before /verify", async () => {
  for (const network of NETS) {
    const late = await orders("writes_before_settle", network), early = await orders("writes_before_verify", network);
    assert.deepEqual([late.status, late.detail.cases.settle_failed.added, late.detail.cases.verify_refused.added], ["fail", 1, 0], late.said);
    assert.match(early.detail.error, /verify_refused, settle_failed/);
  }
});
/** A shop that offers `flow`, asks its payment service `asks` in this order, and writes the order as paid after them: when each said yes, or whatever they said. */
async function flowShop(flow: string, asks: string[], heeds: boolean, broken: { sale?: number; look?: number } = {}) {
  const d = await startDouble(0), paid: unknown[] = []; let sales = 0, looks = 0;
  const s = http.createServer(async (q, r) => {
    let text = ""; try { for await (const c of q) text += c; } catch { return; }
    if (q.url === "/orders") return void (++looks === broken.look ? r.writeHead(503).end() : r.end(JSON.stringify(paid.map(() => ({ status: "paid" })))));
    const terms = { scheme: "exact", network: EVM, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x789Df09f16803E86c01b6DF944eDB852504a1510",
      maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2", ...(flow ? { paymentFlow: flow } : {}) } };
    const no = () => r.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/order" }, accepts: [terms] })).toString("base64") }).end();
    const h = q.headers["payment-signature"];
    if (typeof h !== "string") return void no();
    if (++sales === broken.sale) return void r.writeHead(503).end();
    const body = JSON.stringify({ x402Version: 2, paymentPayload: JSON.parse(Buffer.from(h, "base64").toString()), paymentRequirements: terms });
    for (const path of asks) {
      const said: any = await fetch(d.url + path, { method: "POST", headers: { "content-type": "application/json" }, body }).then((x) => x.json()).catch(() => null);
      if (heeds && said?.isValid !== true && said?.success !== true) return void no();
    }
    paid.push(1); r.end('{"goods":"mug"}');
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  try { return one(await probeRefusedPaymentOrders(`${base}/order`, d, { method: "POST", body: "{}", orders: `${base}/orders`, paidSays: '"status":"paid"', network: EVM })); }
  finally { s.closeAllConnections(); s.close(); await d.close(); }
}
test("R42 control: a shop that takes the money first and asks no /verify has sold where /settle said yes", async () => {
  const r = await flowShop("upfront", ["/settle"], true);
  assert.equal(r.status, "pass", r.said);
  assert.deepEqual([r.detail.not_reached, r.detail.cases.verify_refused.added, r.detail.cases.settle_failed.added], [["verify_refused"], 1, 0]);
  assert.equal((await flowShop("", ["/verify", "/settle"], true)).status, "pass");
});
test("R42 catches a paid order after a no in any flow, and one of a shop that asks nobody", async () => {
  for (const [flow, asks, after] of [["upfront", ["/settle"], "settle_failed"], ["", ["/verify", "/settle"], "verify_refused, settle_failed"], ["", [], "verify_refused, settle_failed"]] as const) {
    const r = await flowShop(flow, [...asks], false);
    assert.equal(r.status, "fail", r.said);
    assert.ok(r.detail.error.includes(`after a refused payment: ${after}.`), r.detail.error);
  }
});
test("R42 gives no pass when one of its two cases says nothing: an error before the payment service was asked, or orders that can't be read", async () => {
  // the first sale is the control, the second meets a no of /verify and the third one of /settle; each sale looks at the orders before and after
  for (const [broken, why] of [[{ sale: 2 }, /verify_refused \(HTTP 503, and the payment service was not asked\)/], [{ sale: 3 }, /settle_failed \(HTTP 503, and/],
    [{ look: 4 }, /verify_refused \(the orders could not be read\)/], [{ look: 5 }, /settle_failed \(the orders could not be read\)/]] as const) {
    const r = await flowShop("", ["/verify", "/settle"], true, broken);
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, why);
  }
  const late = await flowShop("upfront", ["/settle"], false, { sale: 2 });
  assert.equal(late.status, "fail", "an order written after a no is a fault, whatever the other case says: " + late.said);
});
test("R42 is not graded when the orders cannot be read, or a sound payment adds none", async () => {
  await shop("", EVM, async (b, d) => {
    const how = { method: "POST", body: "{}", paidSays: '"status":"paid"' };
    assert.match(one(await probeRefusedPaymentOrders(`${b}/order?id=mug`, d, { ...how, orders: `${b}/nowhere` })).detail.reason, /did not answer 200/);
    assert.match(one(await probeRefusedPaymentOrders(`${b}/order?id=mug`, d, { ...how, orders: `${b}/orders`, paidSays: "settled!" })).detail.reason, /look at the address and at the words/);
    assert.match(one(await probeRefusedPaymentOrders(`${b}/order?id=mug`, d, { ...how, orders: `${b}/orders`, paidSays: "" })).detail.reason, /missing/);
  });
});

const tool = async (fault: McpFault, nothing: Record<string, unknown>, network: string) => {
  const d = await startDouble(0), s = await startMcpServer(d.url, fault, network);
  try { return one(await probeEmptyAnswer({ url: s.url, tool: PAID_TOOL }, nothing, d, { network, timeoutMs: 5_000 })); } finally { await s.close(); await d.close(); }
};
test("X3 control: a tool that says it has nothing and settles nothing passes", async () => {
  for (const network of NETS) {
    const r = await tool("", { city: "nowhere" }, network);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual([r.detail.control.settle_calls, r.detail.nothing.settle_calls, r.detail.nothing.is_error], [1, 0, true]);
  }
});
test("X3 catches a tool that charges for an answer it does not have", async () => {
  for (const network of NETS) {
    const r = await tool("charges_for_nothing", { city: "nowhere" }, network);
    assert.deepEqual([r.status, r.detail.nothing.settle_calls], ["fail", 1], r.said);
    assert.match(r.detail.error, /paid for nothing/);
  }
});
test("X3 is not graded when the tool's good call does not settle", async () => {
  const d = await startDouble(0), s = await startMcpServer(d.url, "", EVM);
  try {
    const r = one(await probeEmptyAnswer({ url: s.url, tool: "echo" }, { text: "" }, d, { network: EVM, timeoutMs: 5_000 }));
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /good call was not answered and settled/);
  } finally { await s.close(); await d.close(); }
});

const toolBeside = async (fault: McpFault, moment: Moment) => {
  const d = await startDouble(0), s = await startMcpServer(d.url, fault, EVM), f = await badMoment(new URL(s.url).origin, moment);
  try { const r = one(await probeEmptyAnswer({ url: f.base + new URL(s.url).pathname, tool: PAID_TOOL }, { city: "nowhere" }, d, { network: EVM, timeoutMs: 5_000 })); assert.equal(f.hits(), 1, r.said); return r; } finally { await f.close(); await s.close(); await d.close(); }
};
const forNothing = (paid: boolean): Moment["hit"] => (q) => q.body.includes('"nowhere"') && q.paid === paid;
test("X3 gives no pass where the paid call, or the unpaid one before it, got an error, a limit or silence, and names it", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [404, "HTTP 404"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) for (const paid of [true, false]) {
    const r = await toolBeside("", { status, way, hit: forNothing(paid) });
    assert.equal(r.status, "unsupported", r.said);
    assert.ok(r.detail.reason.startsWith(`the ${paid ? "paid" : "unpaid"} call that has no answer got no word: ${says}. `), r.detail.reason);
  }
});
test("X3 catches the charge for nothing also when the paid call gets an error", async () => {
  for (const status of [503, 0]) {
    const r = await toolBeside("charges_for_nothing", { status, way: "behind", hit: forNothing(true) });
    assert.deepEqual([r.status, r.detail.nothing.settle_calls], ["fail", 1], r.said);
  }
});
