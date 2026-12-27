// R23, a client abort during settle: the client drops its connection while the server's /settle is in flight. Real
// @x402/express servers behind the facilitator double on loopback, on Solana devnet and Base Sepolia. The control
// passes; each faulty build is caught.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { probeAbort } from "../src/abort.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer, type RetryFault } from "../example/retry-server.js";
import type { Result } from "../src/probe.js";
import piHttp from "node:http";
import type { AddressInfo as PiAddress } from "node:net";
import * as piCodec from "@x402/core/http";
import { behind as relayed } from "../src/upstream.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;
const r23 = (rs: Result[]) => {
  const r = rs.find((x) => x.check.split(" ")[0] === "R23");
  assert.ok(r, `R23 missing from ${JSON.stringify(rs.map((x) => x.check))}`);
  return r;
};

async function run(fault: RetryFault, network: string, path = "") {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, fault, network);
  try {
    return { result: r23(await probeAbort(path ? `${s.base}${path}` : s.url, double, { network })), double };
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`R23 control: the stock @x402/express server with an idempotency record returns the settled result after the client aborted, ${name}`,
    async () => {
      const { result } = await run("", net);
      assert.equal(result.pass, true, JSON.stringify(result));
      const d = result.detail as any;
      assert.equal(d.settled_on_abort, 1, JSON.stringify(d));
      assert.equal(d.successful_settles, 1, JSON.stringify(d));
      assert.ok(d.resend.status >= 200 && d.resend.status < 300, JSON.stringify(d));
      assert.equal(d.resend.settlement_ref, d.first_transaction, "the resend names the original transaction");
    });
  test(`R23 record_on_delivery: a server that records the result only once the response is delivered loses it when the client aborts, ${name}`,
    async () => {
      const { result } = await run("record_on_delivery", net);
      assert.equal(result.pass, false, JSON.stringify(result));
      const d = result.detail as any;
      assert.equal(d.settled_on_abort, 1, JSON.stringify(d));
      assert.equal(d.successful_settles, 1, "the double refuses the duplicate, so nothing is charged twice");
      assert.match(String(d.error), /did not return the settled result/);
    });
  test(`R23 settle_both: a server with no idempotency record loses the settled result when the client aborts, ${name}`,
    async () => {
      const { result, double } = await run("settle_both", net);
      assert.equal(result.pass, false, JSON.stringify(result));
      assert.equal((result.detail as any).successful_settles, 1, JSON.stringify(result.detail));
      assert.ok(double.calls.filter((c) => c.path === "/settle").length >= 2, "the resend was settled again and refused");
    });
  test(`R23 control: a URL that is not a paid route fails and settles nothing, ${name}`, async () => {
    const { result, double } = await run("", net, "/free");
    assert.equal(result.pass, false, JSON.stringify(result));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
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
  test(`payment-identifier echo: abort keeps schema and info, R23, ${name}`, async () => {
    const double = await startDouble(0);
    const s = await startRetryServer(double.url, "", net);
    const p = await piProxy(s.url, { rewrite: true });
    try {
      const declared = await piDeclared(s.url);
      assert.ok(declared?.schema, "the route declares payment-identifier with a schema");
      r23(await probeAbort(p.url, double, { network: net }));
      piAssertEchoed(p.payments, declared);
    } finally { await p.close(); await s.close(); await double.close(); }
  });
}
