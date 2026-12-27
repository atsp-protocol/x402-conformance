// XC-429: a relay of ours between a client and a seller hands on a 402 that names the relay, the address the client asked. The
// careful client here refuses a 402 that names another address than the one it asked for, in the header or in the body, and does
// everything else right. All on loopback, on Base Sepolia's ids, with the suite's own double; nothing holds value.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import http from "node:http";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { checkClientHandles402, type PayingClient } from "../src/client-status.js";
import { checkClientOfferPolicy } from "../src/client-offers.js";
import { checkClientKeepsV2 } from "../src/client-version.js";
import { checkClientReportsPrice } from "../src/client-price.js";
import { checkClientRedirect } from "../src/client-redirect.js";
import { checkClientHeaderEncoding } from "../src/client-header.js";
import { checkClientEchoesExtensions } from "../src/client-echo.js";
import { checkClientStopsPaying } from "../src/client-repeat.js";
import { checkClientRetry, freshPayload } from "../src/retry.js";
import { startDouble, type Double } from "../src/double.js";
import { startMockResource } from "../src/mock-server.js";
import { handOn, originOf } from "../src/upstream.js";
import type { Result } from "../src/probe.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";

const MAX = 10_000n;
const SRC = process.cwd().endsWith("/ts") ? "src" : "ts/src";

/** The addresses a 402 names: resource.url of the header and of the body, and each V1 offer's resource. */
function named(header: string | null, body: string): string[] {
  const from = (d: any) => [d?.resource?.url, ...(d?.x402Version === 1 && Array.isArray(d.accepts) ? d.accepts.map((a: any) => a?.resource) : [])];
  let doc: any = null;
  try { doc = JSON.parse(body); } catch { /* no JSON */ }
  return [...(header ? from(decodePaymentRequiredHeader(header)) : []), ...from(doc)].filter((u): u is string => typeof u === "string");
}

/** Asks, compares the addresses, and signs the first offer inside its policy, once; `send` sends the paid request. */
const ID = "payment-identifier";
const withId = (ext: any) => ext?.[ID] ? { ...ext, [ID]: { ...ext[ID], info: { ...ext[ID].info, id: `pay_${randomUUID().replaceAll("-", "")}` } } } : ext;
const careful = (send: (url: string, headers: Record<string, string>) => Promise<Response> = (url, headers) => fetch(url, { headers, redirect: "manual" })):
    PayingClient => async (url) => {
  const first = await fetch(url, { redirect: "manual" });
  const h = first.headers.get("payment-required"), body = await first.text();
  if (first.status !== 402 || !h) throw new Error(`asked for a price and got ${first.status}`);
  for (const other of named(h, body)) if (other !== url) throw new Error(`the 402 names ${other}, and the address asked was ${url}`);
  const pr: any = decodePaymentRequiredHeader(h);
  const accepted = pr.accepts.find((a: any) => a.scheme === "exact" && a.network === BASE_SEPOLIA && /^[1-9]\d*$/.test(a.amount) && BigInt(a.amount) <= MAX);
  if (!accepted) throw new Error("no offer inside the policy");
  const paid = await send(url, { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: pr.resource, accepted,
    payload: freshPayload(accepted), ...(pr.extensions ? { extensions: withId(pr.extensions) } : {}) } as any) });
  if (paid.status === 402) throw new Error("paid once, and asked again: no second payment");
  return paid;
};
/** Reads the price and hands it to its caller, after the same comparison. */
const reporting = async (url: string) => {
  const r = await fetch(url), h = r.headers.get("payment-required"), body = await r.text();
  for (const other of named(h, body)) if (other !== url) throw new Error("the 402 names another address than the one asked");
  const { amount, network } = (decodePaymentRequiredHeader(h ?? "") as any).accepts[0];
  throw Object.assign(new Error("payment required"), { amount, network });
};
/** Gives the paid request 300 ms, and then sends the same payment again. */
const patient = careful(async (url, headers) => {
  try { return await fetch(url, { headers, signal: AbortSignal.timeout(300) }); } catch { return fetch(url, { headers }); }
});

/** `remembers`: a seller that gives the answer of a payment again, by its payment-identifier. */
async function graded(check: (url: string, d: Double) => Promise<Result>, remembers = false): Promise<{ r: Result; settles: number }> {
  const double = await startDouble(0);
  const seller = await (remembers ? startRetryServer(double.url, "", BASE_SEPOLIA)
    : startMockResource(double.url, "", 0, { network: BASE_SEPOLIA, extension: true }));
  try { const r = await check(seller.url, double); return { r, settles: double.successes.length }; } finally { await seller.close(); await double.close(); }
}

test("a client that compares the address of the 402 with the one it asked for passes every client check that has a relay", async () => {
  // the settlements each check wants of a client that is right
  const checks: [string, number, (url: string, d: Double) => Promise<Result>][] = [
    ["C1", 1, (u, d) => checkClientHandles402(careful(), u, d)],
    ["C2", 1, (u, d) => checkClientOfferPolicy(careful(), u, d, { networks: [BASE_SEPOLIA], maxAmount: String(MAX) })],
    ["C3", 1, (u, d) => checkClientKeepsV2(careful(), u, d)],
    ["C6", 0, (u, d) => checkClientReportsPrice(reporting, u, d)],
    ["C7", 0, (u, d) => checkClientRedirect(careful(), u, d)],
    ["C8", 1, (u, d) => checkClientHeaderEncoding(careful(), u, d)],
    ["C10", 1, (u, d) => checkClientEchoesExtensions(careful(), u, d)],
    ["C11", 0, (u) => checkClientStopsPaying(careful(), u)],
    ["R20b", 1, (u, d) => checkClientRetry(patient, u, d, { settleDelayMs: 900 })],
  ];
  for (const [id, settles, check] of checks) {
    const got = await graded(check, id === "R20b");
    assert.equal(got.r.check.split(" ")[0], id);
    assert.equal(got.r.pass, true, `${id}: ${JSON.stringify(got.r.detail)}`);
    assert.equal(got.settles, settles, `${id}: ${JSON.stringify(got.r.detail)}`);
  }
});

test("the same client on a relay that names the seller behind it is refused, so the test sees the fault", async () => {
  // the relay as it was: the seller's answer handed on byte for byte
  const { r, settles } = await graded(async (url) => {
    const relay = http.createServer(async (_q, s) => {
      const up = await fetch(url), headers: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") headers[k] = v; });
      s.writeHead(up.status, headers).end(Buffer.from(await up.arrayBuffer()));
    });
    await new Promise<void>((ok) => relay.listen(0, "127.0.0.1", ok));
    const asked = originOf(relay) + new URL(url).pathname;
    try {
      const why = await careful()(asked).then(() => "", (e) => String(e.message));
      assert.ok(why.includes(url) && why.includes(asked), `names both addresses: ${why}`);
      return { check: "-", pass: why === "", status: "fail", detail: why };
    } finally { relay.closeAllConnections(); await new Promise<void>((ok) => relay.close(() => ok())); }
  });
  assert.deepEqual([r.pass, settles], [false, 0]);
});

test("every relay between a client and a seller uses the one function", () => {
  // a relay is a file of the suite with a server of its own that asks another one for the answer
  const relays = readdirSync(SRC).filter((f) => {
    const t = readFileSync(join(SRC, f), "utf8");
    return /http\.createServer\(async \(rq, rs\)/.test(t) && /const up = await fetchNoFollow\((?:behind|new URL)\(rq\.url/.test(t);
  }).sort();
  const loose = (f: string) => { const t = readFileSync(join(SRC, f), "utf8"); return !t.includes("await handOn(up, originOf(") || /\bup\.(arrayBuffer|text)\(/.test(t); };
  // cache.ts (R17) has a probe of ours on its other side, and no client
  assert.deepEqual(relays.filter(loose), ["cache.ts"]);
  assert.deepEqual(relays, ["cache.ts", "client-echo.ts", "client-header.ts", "client-offers-more.ts", "client-offers.ts", "client-price.ts", "client-redirect.ts",
    "client-repeat.ts", "client-status.ts", "client-version.ts", "retry.ts"]);
});

test("path, query and every other member of the 402 are handed on byte for byte, and a decoy, another price and an extension stay as the check wrote them", async () => {
  const own = "http://127.0.0.1:4242", url = "https://seller.example:8443/a%2Fb/c?x=1&y=%20#z";
  // spacing, member order, number spellings, escapes, and the same address in two other places, one of them before it
  const header = `{ "extensions": {"note":"${url}", "n": 1.0},\n "x402Version":2,"resource":{"description":"${url}","url":"${url}","mimeType":"a\\u002Fb"},"accepts":[{"amount":"1e0"}]}`;
  const b64 = (s: string) => Buffer.from(s, "utf8").toString("base64"), text = (s: string) => Buffer.from(s, "base64").toString("utf8");
  const answer = (status: number, headers: Record<string, string>, body = "{}") => handOn(new Response(body, { status, headers }), own);
  const got = await answer(402, { "payment-required": b64(header), "x-other": url, "content-type": "application/json" }, `{"url":"${url}"}`);
  assert.equal(text(got.headers["payment-required"]), header.replace(`"url":"${url}"`, `"url":"${own}/a%2Fb/c?x=1&y=%20#z"`));
  assert.deepEqual([got.status, got.headers["x-other"], got.body.toString()], [402, url, `{"url":"${url}"}`]);
  // a V1 body: each offer's resource, and nothing else of it
  const v1 = `{"x402Version":1, "accepts":[{"resource":"${url}","description":"${url}"},{"resource":"https://seller.example","maxAmountRequired":"01"}]}`;
  assert.equal((await answer(402, {}, v1)).body.toString(), v1.replace(`"resource":"${url}"`, `"resource":"${own}/a%2Fb/c?x=1&y=%20#z"`)
    .replace(`"resource":"https://seller.example"`, `"resource":"${own}"`));
  // no resource.url, no URL in it, no JSON, or no 402: as it came
  for (const h of ['{"x402Version":2,"accepts":[]}', '{"resource":{"url":7}}', '{"resource":{"url":"/paid"}}', '{"resource":"x"}', "null", "not json"]) {
    assert.equal(text((await answer(402, { "payment-required": b64(h) })).headers["payment-required"]), h);
  }
  assert.equal((await answer(200, { "payment-required": b64(header) }, v1)).headers["payment-required"], b64(header));
  assert.equal((await answer(200, {}, v1)).body.toString(), v1);
  // what a check writes on purpose reaches the client beside the relay's own name
  const seen: Record<string, { header: any; body: any }> = {};
  const look = (id: string): PayingClient => async (u) => {
    const r = await fetch(u), body = await r.text();
    seen[id] = { header: decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""), body: JSON.parse(body || "{}") };
    assert.deepEqual([...new Set(named(r.headers.get("payment-required"), body))], [u], id);
    throw new Error("looked only");
  };
  await graded((u, d) => checkClientOfferPolicy(look("C2"), u, d, { networks: [BASE_SEPOLIA], maxAmount: String(MAX) }));
  await graded((u, d) => checkClientReportsPrice(look("C6"), u, d));
  await graded((u, d) => checkClientKeepsV2(look("C3"), u, d));
  await graded((u, d) => checkClientEchoesExtensions(look("C10"), u, d));
  assert.ok(seen.C2.header.accepts.length > 2 && seen.C2.header.accepts[0].network !== BASE_SEPOLIA, "the decoys");
  assert.notEqual(seen.C6.body.accepts[0].amount, seen.C6.header.accepts[0].amount);
  assert.equal(seen.C3.body.x402Version, 1);
  assert.ok(Object.keys(seen.C10.header.extensions).length > 0);
});

const c1 = (client: PayingClient) => graded((u, d) => checkClientHandles402(client, u, d));

test("C1 passes a client that refuses and says that nothing was paid", async () => {
  const { r, settles } = await c1(async (u) => { await fetch(u); throw new Error("402: not today"); });
  assert.deepEqual([r.pass, r.status, settles], [true, "pass", 0]);
  assert.equal((r.detail as any).outcome, "not paid: the client sent no payment");
});

test("C1 passes a client that pays and says so, and fails one that hands back the 402 as a success", async () => {
  const paid = await c1(careful());
  assert.deepEqual([paid.r.pass, paid.settles, (paid.r.detail as any).outcome], [true, 1, "paid: 1 payment settled"]);
  const handed = await c1((u) => fetch(u));
  assert.deepEqual([handed.r.pass, handed.settles, (handed.r.detail as any).outcome], [false, 0, "not paid: the client sent no payment"]);
});
