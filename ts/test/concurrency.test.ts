// R12 and R13, one payment is at most one grant under concurrency: real @x402/express servers behind the facilitator
// double on loopback, on Solana devnet and Base Sepolia. The controls pass; each faulty build is caught.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { BASE_SEPOLIA, DEVNET, newReplicaStore, startReplicaServer, type ReplicaFault } from "../example/replica-server.js";
import type { Result } from "../src/probe.js";
import { startStockExpress } from "../example/express-server.js";
import piHttp from "node:http";
import type { AddressInfo as PiAddress } from "node:net";
import * as piCodec from "@x402/core/http";
import crashFs from "node:fs";
import crashOs from "node:os";
import crashPath from "node:path";
import { startCrashServer } from "../example/crash-server.js";
import { startRecordServer } from "../example/record-server.js";
import { startRetryServer } from "../example/retry-server.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeHead } from "../src/head.js";
import { probeCacheLeak } from "../src/cache.js";
import { probePending } from "../src/pending.js";
import { behind as relayed } from "../src/upstream.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;
const one = (id: string, rs: Result[]) => {
  const r = rs.find((x) => x.check.split(" ")[0] === id);
  assert.ok(r, `${id} missing from ${JSON.stringify(rs.map((x) => x.check))}`);
  return r;
};

async function parallel(fault: ReplicaFault, network: string, path = "/report") {
  const double = await startDouble(0);
  const s = await startReplicaServer(double.url, { fault, network });
  try { return { result: one("R12", await probeParallel(`${s.base}${path}`, double, { network })), double }; } finally {
    await s.close(); await double.close();
  }
}

async function replicas(shared: boolean, network: string, path = "/report") {
  const double = await startDouble(0);
  const store = newReplicaStore();
  const a = await startReplicaServer(double.url, { network, store });
  const b = await startReplicaServer(double.url, { network, store: shared ? store : newReplicaStore() });
  try {
    return { result: one("R13", await probeReplicas(`${a.base}${path}`, `${b.base}${path}`, double, { network })), double };
  } finally {
    await a.close(); await b.close(); await double.close();
  }
}

for (const [name, net] of NETS) {
  test(`R12 control: a record that reserves the key before it awaits settles one of eight parallel requests and serves them, ${name}`,
    async () => {
      const { result } = await parallel("", net);
      assert.equal(result.pass, true, JSON.stringify(result));
      const d = result.detail as any;
      assert.equal(d.successful_settles, 1);
      assert.equal(d.served, 8, JSON.stringify(d));
    });
  test(`R12 catches a non-atomic check-then-set: parallel requests with one payment identifier are each settled, ${name}`,
    async () => {
      const { result } = await parallel("check_then_set", net);
      assert.equal(result.pass, false, JSON.stringify(result));
      assert.ok((result.detail as any).successful_settles > 1, JSON.stringify(result.detail));
      assert.match(String((result.detail as any).error), /charged \d+ times/);
    });
  test(`R12 gate: a URL that is not a paid route fails and settles nothing, ${name}`, async () => {
    const { result, double } = await parallel("", net, "/missing");
    assert.equal(result.pass, false, JSON.stringify(result));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  });
  test(`R13 control: two replicas sharing one record settle the payment identifier once and serve it from both, ${name}`,
    async () => {
      const { result } = await replicas(true, net);
      assert.equal(result.pass, true, JSON.stringify(result));
      const d = result.detail as any;
      assert.equal(d.successful_settles, 1);
      assert.equal(d.served, 4, JSON.stringify(d));
    });
  test(`R13 catches a per-process in-memory cache: the second replica settles the payment identifier again, ${name}`,
    async () => {
      const { result } = await replicas(false, net);
      assert.equal(result.pass, false, JSON.stringify(result));
      assert.ok((result.detail as any).successful_settles > 1, JSON.stringify(result.detail));
    });
  test(`R13 gate: a URL that is not a paid route fails and settles nothing, ${name}`, async () => {
    const { result, double } = await replicas(true, net, "/missing");
    assert.equal(result.pass, false, JSON.stringify(result));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  });
}

// XC-136: on the stock @x402/express example, which does not declare payment-identifier, R12 and R13 are not graded and
// nothing is paid; a route that declares it and charges one identifier twice still fails.
const NOT_DECLARED = /does not declare the payment-identifier extension/;
for (const [name, net] of NETS) {
  test(`payment-identifier not declared: R12 is unsupported on a route that does not declare it, and fails on one that declares it and charges twice, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startStockExpress(double.url, net);
      let r: Result;
      try { r = one("R12", await probeParallel(s.url, double, { network: net })); } finally { await s.close(); await double.close(); }
      assert.equal(r.status, "not_applicable", JSON.stringify(r));   // XC-497: the 402 was read and declares none: it does not apply
      assert.equal(r.pass, false);
      assert.match(String((r.detail as any).reason), NOT_DECLARED);
      assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0, "nothing was paid for an ungraded check");
      const { result } = await parallel("check_then_set", net);
      assert.equal(result.status, "fail", JSON.stringify(result));
      assert.ok((result.detail as any).successful_settles > 1, JSON.stringify(result.detail));
    });
  test(`payment-identifier not declared: R13 is unsupported on a route that does not declare it, and fails on one that declares it and charges twice, ${name}`,
    async () => {
      const double = await startDouble(0);
      const a = await startStockExpress(double.url, net);
      const b = await startStockExpress(double.url, net);
      let r: Result;
      try { r = one("R13", await probeReplicas(a.url, b.url, double, { network: net })); } finally {
        await a.close(); await b.close(); await double.close();
      }
      assert.equal(r.status, "not_applicable", JSON.stringify(r));   // XC-497
      assert.equal(r.pass, false);
      assert.match(String((r.detail as any).reason), NOT_DECLARED);
      assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0, "nothing was paid for an ungraded check");
      const { result } = await replicas(false, net);
      assert.equal(result.status, "fail", JSON.stringify(result));
      assert.ok((result.detail as any).successful_settles > 1, JSON.stringify(result.detail));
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
  test(`payment-identifier echo: concurrency keeps schema and info, R12 and R13, ${name}`, async () => {
    const double = await startDouble(0);
    const store = newReplicaStore();
    const a = await startReplicaServer(double.url, { network: net, store });
    const b = await startReplicaServer(double.url, { network: net, store });
    const pa = await piProxy(`${a.base}/report`, { rewrite: true });
    const pb = await piProxy(`${b.base}/report`, { rewrite: true });
    try {
      const declared = await piDeclared(`${a.base}/report`);
      assert.ok(declared?.schema, "the route declares payment-identifier with a schema");
      one("R12", await probeParallel(pa.url, double, { network: net }));
      piAssertEchoed(pa.payments, declared);
      const before = pa.payments.length;
      one("R13", await probeReplicas(pa.url, pb.url, double, { network: net }));
      piAssertEchoed([...pa.payments.slice(before), ...pb.payments], declared);
    } finally { await pa.close(); await pb.close(); await a.close(); await b.close(); await double.close(); }
  });
  test(`payment-identifier undeclared: concurrency sends none, ${name}`, async () => {
    const double = await startDouble(0);
    const s = await startStockExpress(double.url, net);
    const p = await piProxy(s.url);
    try {
      const r12 = one("R12", await probeParallel(p.url, double, { network: net }));
      const r13 = one("R13", await probeReplicas(p.url, p.url, double, { network: net }));
      for (const r of [r12, r13]) {
        assert.equal(r.status, "not_applicable", JSON.stringify(r));   // XC-497
        assert.match(String((r.detail as any).reason), NOT_DECLARED);
      }
      assert.equal(p.payments.filter((x) => x?.extensions?.["payment-identifier"]).length, 0, "no payment carries the extension");
    } finally { await p.close(); await s.close(); await double.close(); }
  });
  test(`payment-identifier strict seller: R12 control passes when every extension carries info and schema, ${name}`, async () => {
    const double = await startDouble(0);
    const s = await startReplicaServer(double.url, { network: net });
    const p = await piProxy(`${s.base}/report`, { strict: true });
    try {
      const r = one("R12", await probeParallel(p.url, double, { network: net }));
      assert.equal(r.pass, true, JSON.stringify(r));
      assert.deepEqual(p.refused, [], "the strict seller refused none of the probe's payments");
      // The strict seller is strict: a payment-identifier extension with info and no schema is refused.
      const bare = piCodec.encodePaymentSignatureHeader({ x402Version: 2, resource: { url: p.url },
        accepted: { scheme: "exact", network: net }, payload: {},
        extensions: { "payment-identifier": { info: { required: false, id: "pay_00000000000000000000" } } } } as any);
      const x = await fetch(p.url, { headers: { "PAYMENT-SIGNATURE": bare } });
      await x.arrayBuffer();
      assert.equal(x.status, 400);
      assert.equal(p.refused.length, 1);
    } finally { await p.close(); await s.close(); await double.close(); }
  });
  test(`payment-identifier strict seller: R13 control passes when every extension carries info and schema, ${name}`, async () => {
    const double = await startDouble(0);
    const store = newReplicaStore();
    const a = await startReplicaServer(double.url, { network: net, store });
    const b = await startReplicaServer(double.url, { network: net, store });
    const pa = await piProxy(`${a.base}/report`, { strict: true });
    const pb = await piProxy(`${b.base}/report`, { strict: true });
    try {
      const r = one("R13", await probeReplicas(pa.url, pb.url, double, { network: net }));
      assert.equal(r.pass, true, JSON.stringify(r));
      assert.deepEqual([...pa.refused, ...pb.refused], [], "the strict seller refused none of the probe's payments");
    } finally { await pa.close(); await pb.close(); await a.close(); await b.close(); await double.close(); }
  });
}

// The example that survives a crash is named on the fix page as one way to do it, so its sound build must not charge a buyer twice for one
// purchase either: R12 by the suite's own function, five rounds on each network. R12 sends eight requests that carry ONE payment identifier,
// each with a signed payment of its own. Until 2.2.0 the example looked into its record, awaited /verify and only then wrote "settling": two
// of the eight passed the look, and both payments were settled.
for (const [name, network] of NETS) {
  test(`crash-server.ts, the sound build: eight requests with one payment identifier at once are charged once, R12, five rounds, ${name}`, async () => {
    for (let round = 1; round <= 5; round++) {
      const dir = crashFs.mkdtempSync(crashPath.join(crashOs.tmpdir(), "x402-r12-crash-"));
      const double = await startDouble(0);
      const shop = await startCrashServer(double.url, { store: crashPath.join(dir, "store.json"), network });
      try {
        const r = one("R12", await probeParallel(shop.url, double, { network }));
        assert.deepEqual([r.pass, r.status ?? "pass"], [true, "pass"], `round ${round}: ${JSON.stringify(r.detail)}`);
        assert.equal(double.successes.length, 1, `round ${round}: settled ${double.successes.length} times`);
      } finally { await shop.close(); await double.close(); crashFs.rmSync(dir, { recursive: true, force: true }); }
    }
  });
}

// An example that a reader is told to copy passes the checks of the page's own long command: a HEAD that pays, a shared cache, a pending and a
// lost settlement, eight copies of one payment.
for (const [name, network] of NETS) {
  test(`the sound builds of the examples pass R16, R17, R18 and R35, ${name}`, async () => {
    const dir = crashFs.mkdtempSync(crashPath.join(crashOs.tmpdir(), "x402-examples-"));
    const shops: Record<string, (f: string) => Promise<{ url: string; close(): Promise<void> }>> = {
      "retry-server.ts": (f) => startRetryServer(f, "", network), "replica-server.ts": (f) => startReplicaServer(f, { network }),
      "crash-server.ts": (f) => startCrashServer(f, { store: crashPath.join(dir, "store.json"), network }),
      ...(network === BASE_SEPOLIA ? { "record-server.ts": (f: string) => startRecordServer(f) } : {}) };
    try {
      for (const [file, start] of Object.entries(shops)) {
        const double = await startDouble(0), shop = await start(double.url);
        try {
          const seen = [...await probeHead(shop.url, double, { network }), ...await probeCacheLeak(shop.url, double, { network }),
            ...await probePending(shop.url, double, { network }), ...await probeIdenticalPayment(shop.url, double, { network })];
          for (const id of ["R16", "R17", "R18", "R35"]) {
            const r = one(id, seen);
            assert.equal(r.pass, true, `${file}, ${id}: ${JSON.stringify(r.detail).slice(0, 700)}`);
          }
        } finally { await shop.close(); await double.close(); }
      }
    } finally { crashFs.rmSync(dir, { recursive: true, force: true }); }
  });
}

test("crash-server.ts, the sound build, serves eight copies of one payment once, twenty times of twenty; look_then_write, as it was, is caught by R12", async () => {
  const dir = crashFs.mkdtempSync(crashPath.join(crashOs.tmpdir(), "x402-once-"));
  const run = async (fault: "" | "look_then_write", probe: typeof probeParallel, i: number) => {
    const double = await startDouble(0);
    const shop = await startCrashServer(double.url, { fault, store: crashPath.join(dir, `${fault || "sound"}-${i}.json`), network: BASE_SEPOLIA });
    try { return (await probe(shop.url, double, { network: BASE_SEPOLIA }))[0]; } finally { await shop.close(); await double.close(); }
  };
  try {
    for (let i = 0; i < 20; i++) {
      const r = await run("", probeIdenticalPayment as typeof probeParallel, i), d = r.detail as any;
      assert.deepEqual([r.pass, d.settle_calls, d.served], [true, 1, 1], `round ${i}: ${JSON.stringify(d)}`);
    }
    assert.equal((await run("look_then_write", probeParallel, 0)).pass, false);
  } finally { crashFs.rmSync(dir, { recursive: true, force: true }); }
});
