// C6, a client that reports the price of a 402 reports PAYMENT-REQUIRED's amount and network (XC-138). The stock
// @x402/express retry server behind the facilitator double on loopback, on Base Sepolia, with C6's proxy making the
// 402's JSON body name a different amount and network. Each client below hands its caller an error built one way.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "../src/double.js";
import { checkClientReportsPrice } from "../src/client-price.js";
import { makeReport } from "../src/report.js";
import { freshPayload } from "../src/retry.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";

/** A client that fetches, and on a 402 throws an error naming the price it read from `from`. */
function reporting(from: "header" | "body_amount" | "body_network" | "none") {
  return async (url: string): Promise<unknown> => {
    const r = await fetch(url);
    if (r.status !== 402) return r;
    const hdr: any = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? "").accepts[0];
    const body: any = (await r.json()).accepts[0];
    if (from === "none") throw new Error("payment required");
    const amount = from === "body_amount" ? body.amount : hdr.amount;
    const network = from === "body_network" ? body.network : hdr.network;
    throw Object.assign(new Error(`payment required: ${amount} atomic units on ${network}`), { amount, network });
  };
}

async function run(client: (u: string) => Promise<unknown>) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", BASE_SEPOLIA);
  try { return await checkClientReportsPrice(client, s.url, double); } finally { await s.close(); await double.close(); }
}

test("C6 control: a client that reports PAYMENT-REQUIRED's amount and network passes when the body names others", async () => {
  const r = await run(reporting("header"));
  assert.equal(r.check.split(" ")[0], "C6");
  assert.equal(r.pass, true, JSON.stringify(r));
  const d = r.detail as any;
  assert.notEqual(d.body.amount, d.header.amount);
  assert.notEqual(d.body.network, d.header.network);
  assert.deepEqual(d.named, { header_amount: true, header_network: true, body_amount: false, body_network: false });
});

test("C6 body_amount: a client that reports the body's amount fails, naming it", async () => {
  const r = await run(reporting("body_amount"));
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match((r.detail as any).error, /the body's amount/);
});

test("C6 body_network: a client that reports the body's network fails, naming it", async () => {
  const r = await run(reporting("body_network"));
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match((r.detail as any).error, /the body's network/);
});

test("C6 no price: a client whose error names no price is not_applicable and not counted as a failure", async () => {
  const r = await run(reporting("none"));
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  assert.equal((r.detail as any).reason, "the client reports no price");
  const rep = makeReport("self-test", "loopback", [r]);
  assert.deepEqual(rep.summary.not_applicable, ["C6"]);
  assert.equal(rep.summary.failed, 0, JSON.stringify(rep.summary));
});

test("C6 a client that bought and hands back a receipt without an amount reports no price; one that names the body's network still fails", async () => {
  const buys = (network?: string) => async (url: string) => {
    const required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required") ?? ""), accepted = required.accepts[0];
    const paid = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any) } });
    assert.equal(paid.status, 200);
    return { goods: "a report", receipt: { success: true, network: network ?? accepted.network } };
  };
  const r = await run(buys());
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  assert.match((r.detail as any).reason, /bought the content/);
  const other = (r.detail as any).body.network;
  assert.equal((await run(buys(other))).pass, false, "the body's network is wrong after a purchase too");
});

test("C6 loopback only: every request the check and the client send goes to 127.0.0.1", async () => {
  const real = globalThis.fetch;
  const hosts: string[] = [];
  globalThis.fetch = ((input: any, init?: any) => {
    hosts.push(new URL(input instanceof Request ? input.url : String(input)).hostname);
    return real(input, init);
  }) as typeof fetch;
  try { await run(reporting("header")); } finally { globalThis.fetch = real; }
  assert.ok(hosts.length > 0);
  assert.deepEqual([...new Set(hosts)], ["127.0.0.1"]);
});
