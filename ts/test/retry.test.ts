// R20, retry double-pay: the client times out before /settle answers and retries. Real @x402/express servers behind
// the facilitator double on loopback, on Solana devnet and Base Sepolia. The control passes; each faulty build is
// caught by the check it breaks.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { createHash } from "node:crypto";
import express from "express";
import { paymentMiddlewareFromHTTPServer, x402HTTPResourceServer, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { declarePaymentIdentifierExtension, extractPaymentIdentifier, PAYMENT_IDENTIFIER }
  from "@x402/extensions/payment-identifier";
import { startDouble } from "../src/double.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { checkClientRetry, freshPayload, probeRetry } from "../src/retry.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer, type RetryFault } from "../example/retry-server.js";
import { retryingClient, type ClientFault } from "../example/retry-clients.js";
import type { Result } from "../src/probe.js";
import { startStockExpress } from "../example/express-server.js";
import piHttp from "node:http";
import type { AddressInfo as PiAddress } from "node:net";
import * as piCodec from "@x402/core/http";
import { behind as relayed } from "../src/upstream.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;
const find = (rs: Result[], id: string) => {
  const r = rs.find((x) => x.check.split(" ")[0] === id);
  assert.ok(r, `${id} missing from ${JSON.stringify(rs.map((x) => x.check))}`);
  return r;
};

async function server(fault: RetryFault, network: string) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, fault, network);
  return { double, s, close: async () => { await s.close(); await double.close(); } };
}

async function run(fault: RetryFault, network: string) {
  const h = await server(fault, network);
  try { return { results: await probeRetry(h.s.url, h.double, { network }), double: h.double }; } finally { await h.close(); }
}

interface Refusal { status: number; namesId: boolean }

// R20c's refusing server, on the pattern of the payment-identifier extension's example: the stock middleware with a
// record keyed by the payment-identifier id that holds a hash of the payment it settled. A request whose id is in the
// record with a different payment is refused before the middleware runs, so it never reaches /settle; the same payment
// again is served from the record with its original PAYMENT-RESPONSE. `refusal` sets the status and whether the error
// names the id.
async function conflictServer(network: string, refusal: Refusal = { status: 409, namesId: true }) {
  const double = await startDouble(0);
  const net = network as `${string}:${string}`;
  const evm = network === BASE_SEPOLIA;
  const payTo = evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin";
  const hash = (p: any) => createHash("sha256").update(JSON.stringify(p?.payload ?? null)).digest("hex");
  const record = new Map<string, { hash: string; settlement: unknown }>();
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: double.url }))
    .register(net, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  server.onAfterSettle(async (ctx: any) => {
    const id = extractPaymentIdentifier(ctx.paymentPayload, false);
    if (id && ctx.result?.success) record.set(id, { hash: hash(ctx.paymentPayload), settlement: { ...ctx.result } });
  });
  const routes = { "GET /report": { accepts: [{ scheme: "exact", price: "$0.01", network: net, payTo }],
    description: "conflict example", mimeType: "application/json",
    extensions: { [PAYMENT_IDENTIFIER]: declarePaymentIdentifierExtension(false) } } } as any;
  const app = express();
  app.use((req, res, next) => {
    const h = req.header("payment-signature");
    let p: any = null;
    if (h) { try { p = decodePaymentSignatureHeader(h); } catch { p = null; } }
    const id = p ? extractPaymentIdentifier(p, false) : null;
    const hit = id ? record.get(id) : undefined;
    if (!hit) return next();
    if (hit.hash !== hash(p)) {
      return void res.status(refusal.status).json({ error: refusal.namesId
        ? `payment identifier ${id} was already used with a different payment` : "conflict" });
    }
    res.setHeader("PAYMENT-RESPONSE", encodePaymentResponseHeader(hit.settlement as any));
    res.json({ content: "report", replayed: true });
  });
  app.use(paymentMiddlewareFromHTTPServer(new x402HTTPResourceServer(server, routes)));
  app.get("/report", (_req, res) => { res.json({ content: "report" }); });
  const http = await new Promise<import("node:http").Server>((ok) => { const h = app.listen(0, "127.0.0.1", () => ok(h)); });
  const url = `http://127.0.0.1:${(http.address() as AddressInfo).port}/report`;
  try { return { results: await probeRetry(url, double, { network }), double }; } finally {
    await new Promise<void>((ok) => { http.closeAllConnections(); http.close(() => ok()); });
    await double.close();
  }
}

async function client(fault: ClientFault, network: string, neverRetries?: boolean) {
  const h = await server("", network);
  try { return await checkClientRetry(retryingClient(network, fault), h.s.url, h.double, { neverRetries }); } finally { await h.close(); }
}

// XC-136: the stock @x402/express example (example/express-server.ts) does not declare payment-identifier, so R20a and
// R20c are not graded on it; a route that declares it and settles the retry again (settle_both) still fails both.
async function undeclared(network: string) {
  const double = await startDouble(0);
  const s = await startStockExpress(double.url, network);
  try { return { results: await probeRetry(s.url, double, { network }), double }; } finally {
    await s.close(); await double.close();
  }
}
const NOT_DECLARED = /does not declare the payment-identifier extension/;

for (const [name, net] of NETS) {
  for (const id of ["R20a", "R20c"]) {
    test(`payment-identifier not declared: ${id} is unsupported on a route that does not declare it, and fails on one that declares it and charges twice, ${name}`,
      async () => {
        const u = await undeclared(net);
        const x = find(u.results, id);
        assert.equal(x.status, "not_applicable", JSON.stringify(x));   // XC-497: the 402 was read and declares none: it does not apply
        assert.equal(x.pass, false);
        assert.match(String((x.detail as any).reason), NOT_DECLARED);
        assert.equal((find(u.results, "R20").detail as any).declares_payment_identifier, false);
        const d = await run("settle_both", net);
        const y = find(d.results, id);
        assert.equal(y.status, "fail", JSON.stringify(y));
        assert.equal(y.pass, false);
        assert.ok((y.detail as any).successful_settles > 1, JSON.stringify(y.detail));
      });
  }
}

for (const [name, net] of NETS) {
  test(`R20 control: a URL that is not a paid route fails the control and grades nothing, ${name}`, async () => {
    const h = await server("", net);
    try {
      const rs = await probeRetry(`${h.s.base}/free`, h.double, { network: net });
      assert.equal(rs.length, 1, JSON.stringify(rs));
      assert.equal(find(rs, "R20").pass, false);
      assert.equal(h.double.calls.filter((c) => c.path === "/settle").length, 0);
    } finally { await h.close(); }
  });
  test(`R20a control: the stock @x402/express server with an idempotency record charges a fresh-payment retry once, ${name}`,
    async () => {
      const { results } = await run("", net);
      assert.equal(find(results, "R20").pass, true, JSON.stringify(results));
      const a = find(results, "R20a");
      assert.equal(a.pass, true, JSON.stringify(a));
      assert.equal((a.detail as any).successful_settles, 1, JSON.stringify(a.detail));
      assert.equal((a.detail as any).first.timed_out, true, JSON.stringify(a.detail));
      assert.ok((a.detail as any).retry.settlement_ref, "the retry carries the original settlement");
    });
  test(`R20a settle_both: a server with no idempotency record settles the fresh-payment retry and is caught, ${name}`,
    async () => {
      const { results } = await run("settle_both", net);
      const a = find(results, "R20a");
      assert.equal(a.pass, false, JSON.stringify(a));
      assert.equal((a.detail as any).successful_settles, 2, JSON.stringify(a.detail));
    });
  test(`R20a key_by_payment: a record keyed by the payment instead of the request is caught, ${name}`, async () => {
    const { results } = await run("key_by_payment", net);
    const a = find(results, "R20a");
    assert.equal(a.pass, false, JSON.stringify(a));
    assert.equal((a.detail as any).successful_settles, 2, JSON.stringify(a.detail));
    // keyed by payment it does replay the identical payment, so only R20a catches it
    assert.equal(find(results, "R20b").pass, true, JSON.stringify(results));
  });
  test(`R20b control: the same signed payment resent after a timeout is not settled twice and gets the original result, ${name}`,
    async () => {
      const { results } = await run("", net);
      const b = find(results, "R20b");
      assert.equal(b.pass, true, JSON.stringify(b));
      assert.equal((b.detail as any).successful_settles, 1, JSON.stringify(b.detail));
    });
  test(`R20b settle_both: with no record the resent payment is refused as a duplicate and the result is lost, ${name}`,
    async () => {
      const { results, double } = await run("settle_both", net);
      const b = find(results, "R20b");
      assert.equal(b.pass, false, JSON.stringify(b));
      assert.equal((b.detail as any).successful_settles, 1, JSON.stringify(b.detail));
      assert.ok(double.calls.filter((c) => c.path === "/settle").length >= 4);
    });
  test(`R20b client control: the stock @x402/fetch client with a payment id retries under the same key, ${name}`,
    async () => {
      const r = await client("", net);
      assert.equal(r.pass, true, JSON.stringify(r));
      assert.equal((r.detail as any).same_payment_identifier, true, JSON.stringify(r.detail));
      assert.equal((r.detail as any).successful_settles, 1, JSON.stringify(r.detail));
    });
  test(`R20b client: a client that never retries by design is not applicable when its maker says so, and is told how when not, ${name}`,
    async () => {
      // without the word it fails as before, and the result now says what to say
      const silent = await client("never_retries", net);
      assert.equal(silent.pass, false, JSON.stringify(silent));
      assert.equal(silent.status, "fail");
      assert.match(String((silent.detail as any).error), /If it never retries by design, say so with neverRetries: the check does not apply then/);
      // with it: one payment, no second one: nothing to grade
      const said = await client("never_retries", net, true);
      assert.equal(said.status, "not_applicable", JSON.stringify(said));
      assert.equal((said.detail as any).paid_attempts, 1);
      assert.match(String((said.detail as any).reason), /never retries \(neverRetries\), and it sent one payment and no second one in the \d+ ms that the check waited/);
      assert.match(String((said.detail as any).rests_on), /the maker's word \(neverRetries\)/);
      assert.ok((said.detail as any).waited_ms >= 1000, "it waited at least as long as the client's own timeout");
      assert.equal(said.pass, false, "not applicable is never counted as passed");
      // the word excuses nothing: a client that DID retry, and with a fresh payment, is graded and fails
      const lied = await client("resign_on_timeout", net, true);
      assert.equal(lied.status, "fail", JSON.stringify(lied));
      assert.equal((lied.detail as any).fresh_nonce, true);
    });
  test(`R20b client resign_on_timeout: a client that re-signs a fresh payment with no key is flagged, ${name}`,
    async () => {
      const r = await client("resign_on_timeout", net);
      assert.equal(r.pass, false, JSON.stringify(r));
      assert.equal((r.detail as any).fresh_nonce, true, JSON.stringify(r.detail));
      assert.equal((r.detail as any).same_payment_identifier, false, JSON.stringify(r.detail));
      assert.equal((r.detail as any).successful_settles, 2, JSON.stringify(r.detail));
    });
}

for (const [name, net] of NETS) {
  test(`R20c control: a server that refuses a same-id re-signed retry with 409 and settles it once passes; R20a stays `
    + `strict and fails it, ${name}`, async () => {
    const { results } = await conflictServer(net);
    const c = find(results, "R20c");
    assert.equal(c.pass, true, JSON.stringify(c));
    assert.equal((c.detail as any).retry.status, 409, JSON.stringify(c.detail));
    assert.equal((c.detail as any).outcome, "refused");
    assert.equal((c.detail as any).successful_settles, 1, JSON.stringify(c.detail));
    // the refusal loses the result the client paid for, which R20a still requires
    assert.equal(find(results, "R20a").pass, false, JSON.stringify(results));
    assert.equal(find(results, "R20b").pass, true, JSON.stringify(results));
  });
  test(`R20c control: the stock @x402/express server with an idempotency record returns the original result and passes, ${name}`,
    async () => {
      const { results } = await run("", net);
      const c = find(results, "R20c");
      assert.equal(c.pass, true, JSON.stringify(c));
      assert.equal((c.detail as any).outcome, "original result");
      assert.equal((c.detail as any).successful_settles, 1, JSON.stringify(c.detail));
    });
  test(`R20c settle_both: a server that settles the re-signed retry is caught, ${name}`, async () => {
    const { results } = await run("settle_both", net);
    const c = find(results, "R20c");
    assert.equal(c.pass, false, JSON.stringify(c));
    assert.equal((c.detail as any).successful_settles, 2, JSON.stringify(c.detail));
    assert.match(String((c.detail as any).error), /paid twice/);
  });
  test(`R20c key_by_payment: a record keyed by the payment settles the re-signed retry and is caught, ${name}`, async () => {
    const { results } = await run("key_by_payment", net);
    const c = find(results, "R20c");
    assert.equal(c.pass, false, JSON.stringify(c));
    assert.equal((c.detail as any).successful_settles, 2, JSON.stringify(c.detail));
  });
  test(`R20c refusal: a 403 that names the id passes, and a 400 that does not name it is caught, ${name}`, async () => {
    const named = find((await conflictServer(net, { status: 403, namesId: true })).results, "R20c");
    assert.equal(named.pass, true, JSON.stringify(named));
    assert.equal((named.detail as any).retry.names_id, true);
    const bare = find((await conflictServer(net, { status: 400, namesId: false })).results, "R20c");
    assert.equal(bare.pass, false, JSON.stringify(bare));
    assert.equal((bare.detail as any).successful_settles, 1, "not paid twice, but the refusal is not clear");
    assert.match(String((bare.detail as any).error), /neither the original result nor a 409/);
  });
}

// XC-150: a recording proxy in front of a paid route. It records every payment that passes through it (decoded), and
// with `rewrite` it changes the 402's payment-identifier declaration so its info carries members a client must keep
// (V2 5.1: a client may append to info but not delete or overwrite it). With `strict` it refuses, before the server, any
// payment whose extensions are not each an object with info and schema (V2 5.1 makes both required).
const PI_KEPT = "kept by the client";
async function piProxy(upstream: string, opts: { rewrite?: boolean; strict?: boolean } = {}) {
  const target = new URL(upstream);
  const payments: any[] = [];
  const refused: number[] = [];
  const server = piHttp.createServer(async (rq, res) => {
    const sig = rq.headers["payment-signature"];
    let p: any = null;
    if (typeof sig === "string") { try { p = piCodec.decodePaymentSignatureHeader(sig); } catch { p = null; } payments.push(p); }
    if (opts.strict && p?.extensions && Object.values(p.extensions).some((e: any) =>
      !e || typeof e !== "object" || typeof e.info !== "object" || e.info === null || typeof e.schema !== "object" || e.schema === null)) {
      refused.push(payments.length - 1);
      res.writeHead(400, { "content-type": "application/json" });
      return res.end(JSON.stringify({ error: "invalid_extension: each extension needs info and schema" }));
    }
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && !["host", "connection"].includes(k)) headers[k] = v;
    let r: Response;
    try { r = await fetch(relayed(rq.url, target), { method: rq.method, headers, redirect: "manual" }); } catch {
      res.writeHead(502); return res.end();
    }
    const out: Record<string, string> = {};
    r.headers.forEach((v, k) => { if (!["content-length", "transfer-encoding", "connection"].includes(k)) out[k] = v; });
    if (opts.rewrite && out["payment-required"]) {
      const pr: any = piCodec.decodePaymentRequiredHeader(out["payment-required"]);
      const decl = pr?.extensions?.["payment-identifier"];
      if (decl) {
        decl.info = { ...(decl.info ?? {}), required: true, note: PI_KEPT };
        out["payment-required"] = piCodec.encodePaymentRequiredHeader(pr);
      }
    }
    const body = Buffer.from(await r.arrayBuffer().catch(() => new ArrayBuffer(0)));
    res.writeHead(r.status, out);
    res.end(body);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const port = (server.address() as PiAddress).port;
  return { url: `http://127.0.0.1:${port}${target.pathname}`, base: `http://127.0.0.1:${port}`, payments, refused,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

/** The declaration the route itself sends (read straight from it, not through the proxy). */
async function piDeclared(url: string): Promise<any> {
  const r = await fetch(url, { redirect: "manual" });
  await r.arrayBuffer();
  const h = r.headers.get("payment-required");
  return h ? (piCodec.decodePaymentRequiredHeader(h) as any)?.extensions?.["payment-identifier"] ?? null : null;
}

/** Every recorded payment that carries payment-identifier keeps the declared schema and the rewritten info, plus an id. */
function piAssertEchoed(payments: any[], declared: any) {
  const carrying = payments.filter((p) => p?.extensions?.["payment-identifier"]);
  assert.ok(carrying.length > 0, `no payment carried payment-identifier (${payments.length} recorded)`);
  for (const p of carrying) {
    const e = p.extensions["payment-identifier"];
    assert.deepEqual(e.schema, declared.schema, "the declaration's schema, unchanged");
    assert.equal(e.info.required, true, "info.required as declared, not overwritten");
    assert.equal(e.info.note, PI_KEPT, "every member of the declared info kept");
    assert.equal(typeof e.info.id, "string", "the id added to info");
  }
}

for (const [name, net] of NETS) {
  test(`payment-identifier echo: retry keeps schema and info, R20a to R20c, ${name}`, async () => {
    const h = await server("", net);
    const p = await piProxy(h.s.url, { rewrite: true });
    try {
      const declared = await piDeclared(h.s.url);
      assert.ok(declared?.schema, "the route declares payment-identifier with a schema");
      await probeRetry(p.url, h.double, { network: net });
      piAssertEchoed(p.payments, declared);
    } finally { await p.close(); await h.close(); }
  });
  test(`payment-identifier undeclared: retry sends none, ${name}`, async () => {
    const double = await startDouble(0);
    const s = await startStockExpress(double.url, net);
    const p = await piProxy(s.url);
    try {
      const rs = await probeRetry(p.url, double, { network: net });
      for (const id of ["R20a", "R20c"]) {
        const x = find(rs, id);
        assert.equal(x.status, "not_applicable", JSON.stringify(x));   // XC-497
        assert.match(String((x.detail as any).reason), NOT_DECLARED);
      }
      // Only R20b's and R20d's exchanges were sent (each a first attempt and its resend, so two payments sent twice):
      // R20a and R20c's exchange, which signs a fresh payment for the retry, was not (XC-136).
      const sent = p.payments.map((x) => JSON.stringify(x));
      assert.equal(sent.length, 4, `payments sent: ${sent.length}`);
      assert.deepEqual([sent[0] === sent[1], sent[2] === sent[3], sent[0] === sent[2]], [true, true, false]);
      assert.equal(p.payments.filter((x) => x?.extensions?.["payment-identifier"]).length, 0, "no payment carries the extension");
    } finally { await p.close(); await s.close(); await double.close(); }
  });
  test(`payment-identifier strict seller: R20a control passes when every extension carries info and schema, ${name}`, async () => {
    const h = await server("", net);
    const p = await piProxy(h.s.url, { strict: true });
    try {
      const rs = await probeRetry(p.url, h.double, { network: net });
      const a = find(rs, "R20a");
      assert.equal(a.pass, true, JSON.stringify(a));
      assert.equal(find(rs, "R20c").pass, true, JSON.stringify(find(rs, "R20c")));
      assert.deepEqual(p.refused, [], "the strict seller refused none of the probe's payments");
    } finally { await p.close(); await h.close(); }
  });
}

// A buyer is graded on what it sends. Many sound shops keep no stored answer: they refuse the second try and name the payment (409),
// and a buyer that sent the same payment again has done its part.
for (const [name, net] of NETS) {
  const buyer = (again: "same" | "new", tries = 2) => async (url: string) => {
    const q = JSON.parse(Buffer.from((await fetch(url)).headers.get("payment-required")!, "base64").toString());
    const accepted = q.accepts.find((a: any) => a.network === net), first = freshPayload(accepted);
    const send = (payload: unknown, ms: number) => fetch(url, { signal: AbortSignal.timeout(ms), headers: { "PAYMENT-SIGNATURE":
      Buffer.from(JSON.stringify({ x402Version: 2, resource: q.resource, accepted, payload })).toString("base64") } });
    let answer = await send(first, 400).catch(() => null);
    for (let i = 1; i < tries && answer?.status !== 200; i++) answer = await send(again === "same" ? first : freshPayload(accepted), 9_000);
    return answer!;
  };
  const watch = async (c: (url: string) => Promise<Response>) => {
    const double = await startDouble(0), shop = await startHardenedServer(double.url, net);
    try {
      return await checkClientRetry(c, shop.url, double, { settleDelayMs: 1_200 });
    } finally { await shop.close(); await double.close(); }
  };
  test(`R20b client: a buyer that sends the same payment again passes also where the shop refuses the second try, ${name}`, async () => {
    const r = await watch(buyer("same"));
    assert.deepEqual([r.pass, (r.detail as any).final_status, (r.detail as any).successful_settles], [true, 409, 1], JSON.stringify(r));
    assert.match(String((r.detail as any).note), /the seller answered the second try with 409/);
  });
  test(`R20b client: a buyer that signs a new payment there still fails, ${name}`, async () => {
    const r = await watch(buyer("new"));
    assert.equal(r.pass, false, JSON.stringify(r));
    assert.match(String((r.detail as any).error), /re-signed a fresh payment/);
  });
  test(`R20b client: nothing is graded where no payment settled, ${name}`, async () => {
    const deaf = http.createServer((q, s) => {   // a route that never asks its facilitator to settle
      if (q.headers["payment-signature"]) return void s.writeHead(402).end();
      const accepts = [{ scheme: "exact", network: net, amount: "1000", asset: "a", payTo: "b", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }];
      s.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, resource: { url: "http://127.0.0.1/" }, accepts })).toString("base64") }).end();
    });
    await new Promise<void>((ok) => deaf.listen(0, "127.0.0.1", ok));
    const double = await startDouble(0), sig = Buffer.from(JSON.stringify({ x402Version: 2, payload: { transaction: "x" } })).toString("base64");
    try {
      const twice = async (u: string) => { const h = { "PAYMENT-SIGNATURE": sig }; await fetch(u, { headers: h }); return fetch(u, { headers: h }); };
      const r = await checkClientRetry(twice, `http://127.0.0.1:${(deaf.address() as AddressInfo).port}/`, double, { settleDelayMs: 200 });
      assert.equal(r.status, "unsupported", JSON.stringify(r));
      assert.match(String((r.detail as any).reason), /no payment settled/);
    } finally { deaf.closeAllConnections(); deaf.close(); await double.close(); }
  });
}

/** A shop by hand that keeps its record by the identifier and by the payment, and answers whoever comes back with `again`. */
async function comesBack(again: (rs: http.ServerResponse, header: string, transaction: string) => unknown, network: string = BASE_SEPOLIA) {
  const double = await startDouble(0), evm = network === BASE_SEPOLIA, service = new HTTPFacilitatorClient({ url: double.url }), known = new Map<string, Promise<any>>();
  const terms: any = { scheme: "exact", network, amount: "10000", maxTimeoutSeconds: 60, payTo: evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin",
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", extra: evm ? { name: "USDC", version: "2" } : { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } };
  const required = { x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/" }, accepts: [terms], extensions: { [PAYMENT_IDENTIFIER]: declarePaymentIdentifierExtension(false) } };
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") return void rs.writeHead(402, { "PAYMENT-REQUIRED": piCodec.encodePaymentRequiredHeader(required as any) }).end();
    const p: any = decodePaymentSignatureHeader(h), keys = [extractPaymentIdentifier(p, false), JSON.stringify(p.payload)].filter((k): k is string => !!k);
    const old = keys.map((k) => known.get(k)).find(Boolean);
    if (old) { const sale = await old; return void again(rs, encodePaymentResponseHeader(sale), sale.transaction); }
    const sale = service.settle(p, terms);
    for (const k of keys) known.set(k, sale);
    const done = await sale;
    rs.writeHead(200, { "PAYMENT-RESPONSE": encodePaymentResponseHeader(done) }).end("the goods");
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  try {
    const rs = await probeRetry(`http://127.0.0.1:${(s.address() as AddressInfo).port}/`, double, { network, clientTimeoutMs: 200, settleDelayMs: 700 });
    return ["R20a", "R20b", "R20c"].map((id) => find(rs, id));
  } finally { s.closeAllConnections(); s.close(); await double.close(); }
}
test("R20a, R20b and R20c: an empty 2xx that names no settlement is no earlier result, and no refusal either", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) for (const status of [200, 204]) {
    for (const r of await comesBack((rs) => rs.writeHead(status).end(), network)) {
      assert.equal(r.status, "unsupported", JSON.stringify(r));
      assert.match(String((r.detail as any).reason), new RegExp(`^the retry got ${status} with nothing in it`));
    }
  }
});
test("R20a, R20b and R20c: an error, a limit or a redirect at the retry is no word, and no failure", async () => {
  for (const status of [500, 503, 408, 425, 429, 302]) for (const r of await comesBack((rs) => rs.writeHead(status).end("busy"))) {
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
    assert.match(String((r.detail as any).reason), new RegExp(`^the retry got ${status}, which is no word`));
  }
  for (const r of await comesBack((rs) => rs.socket?.destroy())) assert.match(String((r.detail as any).reason), /^the retry got no answer/, JSON.stringify(r));
});
test("R20a, R20b and R20c control: a 204 that names its settlement, a body alone, and an error that names it are the earlier result", async () => {
  const right: [string, Parameters<typeof comesBack>[0]][] = [["a 204 with PAYMENT-RESPONSE", (rs, header) => rs.writeHead(204, { "PAYMENT-RESPONSE": header }).end()],
    ["the goods", (rs) => rs.writeHead(200).end("the goods")], ["a 503 that names the settlement", (rs, _h, tx) => rs.writeHead(503).end(`settled as ${tx}`)]];
  for (const [name, again] of right) for (const r of await comesBack(again)) assert.equal(r.status, "pass", `${name}: ${JSON.stringify(r)}`);
  const lost = await comesBack((rs) => rs.writeHead(403).end("no"));   // a plain refusal still loses the result
  assert.deepEqual(lost.map((r) => r.status), ["fail", "fail", "fail"], JSON.stringify(lost));
});
