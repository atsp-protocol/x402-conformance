// R14: a crash between a successful /settle and the response. The crash server runs as a real subprocess: the probe
// SIGKILLs its process group at the crash point and starts it again with the same store file.
import { answered, offers402 } from "./answered.js";
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { probe } from "../src/probe.js";
import { probeCrash, SpawnedServer, base58, paymentRef } from "../src/crash.js";
import { freePort, withPorts } from "./ports.js";
import piHttp from "node:http";
import type { AddressInfo as PiAddress } from "node:net";
import * as piCodec from "@x402/core/http";
import { fixUrl } from "../src/fix-page.js";
import { behind as relayed } from "../src/upstream.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const SERVER = new URL("../example/crash-server.js", import.meta.url).pathname;

/** The example binds its port before it has asked its payment service: ready is the unpaid offer, not an open port or its first 503. */
const up = (url: string): Promise<Response> => answered(url, { ready: offers402 });

/** Starts the crash server under a SpawnedServer, runs R0-R10 and R14 against it, and returns both. */
async function run(fault: string, network: string) {
  const double = await startDouble(0);
  const port = await freePort();
  const store = join(mkdtempSync(join(tmpdir(), "x402c-r14-")), "store.json");
  const url = `http://127.0.0.1:${port}/paid`;
  const srv = new SpawnedServer(`node ${SERVER}`, { ...process.env, X402_FACILITATOR_URL: double.url, PORT: String(port),
    CRASH_FAULT: fault, CRASH_STORE: store, EXAMPLE_NETWORK: network }, "ignore");
  srv.start();
  try {
    await up(url);
    const base = await probe(url, double, { deadlineMs: 10_000 });
    const [r14] = await probeCrash(url, double, srv, { deadlineMs: 10_000, upMs: 20_000 });
    return { base, r14, d: r14.detail as any, settleCalls: double.calls.filter((c) => c.path === "/settle").length };
  } finally {
    srv.stop();
    await double.close();
  }
}

const point = (d: any, p: string) => d.crash_points[p];

describe("R14 crash between settle and response", { concurrency: true }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`R14 control: a server with a durable idempotency record passes on ${net}`, async () => {
      const { base, r14, d } = await run("", net);
      assert.deepEqual(base.filter((r) => !r.pass).map((r) => r.check.split(" ")[0]), [], JSON.stringify(base, null, 1));
      assert.equal(r14.pass, true, JSON.stringify(r14, null, 1));
      assert.equal(d.graded_on, net);
      for (const p of ["settle", "response"]) {
        assert.equal(point(d, p).first_attempt, "no response (server killed)");
        assert.equal(point(d, p).settlements, 1);
        // Killed during /settle it asks once more since 2.2.0, as docs/FIXES.md says under R14, and hears "duplicate"; killed later it has its record.
        assert.equal(point(d, p).settle_calls_after_restart, p === "settle" ? 1 : 0);
        assert.equal(point(d, p).payment_identifier, "sent");
      }
      // Killed during /settle, it never heard the outcome: it refuses and names the payment for reconciliation.
      assert.equal(point(d, "settle").after_restart.status, 409);
      assert.equal(point(d, "settle").after_restart.outcome, "refused, payment surfaced");
      // Killed while answering, it replays the cached response for the same payment id.
      assert.equal(point(d, "response").after_restart.outcome, "delivered");
    });
    test(`R14 catches a server whose idempotency record is in memory only (it settles again after a restart) on ${net}`, async () => {
      const { r14, d } = await run("memory_record", net);
      assert.equal(r14.pass, false);
      for (const p of ["settle", "response"]) {
        assert.equal(point(d, p).settle_calls_after_restart, 1, JSON.stringify(d, null, 1));
        assert.equal(point(d, p).settlements, 1, "the double refuses the second settle (duplicate_settlement)");
        assert.equal(point(d, p).after_restart.outcome, "asked to pay again");
        assert.match(point(d, p).problems[0], /called \/settle again/);
      }
    });
    test(`R14 catches a server that writes its record only after /settle returns on ${net}`, async () => {
      const { r14, d } = await run("record_after_settle", net);
      assert.equal(r14.pass, false);
      assert.equal(point(d, "settle").settle_calls_after_restart, 1, JSON.stringify(d, null, 1));
      assert.ok(point(d, "settle").problems.length > 0);
      // The crash after /settle answered is survived: the record was written before the response.
      assert.equal(point(d, "response").problems, undefined, JSON.stringify(d, null, 1));
    });
    test(`R14 catches a server that refuses after a restart without surfacing the payment on ${net}`, async () => {
      const { r14, d } = await run("refuse_silent", net);
      assert.equal(r14.pass, false);
      for (const p of ["settle", "response"]) {
        assert.equal(point(d, p).settle_calls_after_restart, 0, JSON.stringify(d, null, 1));
        assert.equal(point(d, p).after_restart.outcome, "refused, nothing surfaced");
      }
    });
  }
  test("R14 payment references: a Solana transaction is known by its first signature, an EVM payment by its nonce", () => {
    const tx = Buffer.alloc(100, 0);
    tx[0] = 1;
    tx[1] = 7;
    assert.equal(paymentRef({ transaction: tx.toString("base64") }), base58(tx.subarray(1, 65)));
    assert.equal(base58(Uint8Array.from([0, 0, 1])), "112");
    assert.equal(paymentRef({ authorization: { nonce: "0xabc" } }), "0xabc");
  });
});

// XC-451: asking /settle again after a crash is no fault by itself. What counts is one settlement, and a buyer who isn't sent away with nothing.
test("R14 control: a server that asks again after a crash, hears duplicate and delivers passes", async () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    const { r14, d } = await run("asks_again", net);
    assert.equal(r14.pass, true, JSON.stringify(r14, null, 1));
    assert.deepEqual([point(d, "settle").settle_calls_after_restart, point(d, "settle").settlements, point(d, "settle").after_restart.outcome], [1, 1, "delivered"]);
  }
});
test("R14 control: a server that asks again and answers 409 with the name of the payment passes", async () => {
  const { r14, d } = await run("asks_again_names", BASE_SEPOLIA);
  assert.equal(r14.pass, true, JSON.stringify(r14, null, 1));
  assert.deepEqual([point(d, "settle").settle_calls_after_restart, point(d, "settle").after_restart.status], [1, 409]);
});
test("R14 catches a server that asks again after a crash and refuses without naming the payment", async () => {
  const { r14, d } = await run("asks_again_silent", BASE_SEPOLIA);
  assert.equal(r14.pass, false);
  assert.equal(point(d, "settle").after_restart.outcome, "refused, nothing surfaced");
});
test("R14 catches the stock server that forgets the payment and answers 402", async () => {
  const double = await startDouble(0), port = await freePort(), url = `http://127.0.0.1:${port}/paid`;
  const srv = new SpawnedServer(`node ${new URL("../example/server.js", import.meta.url).pathname}`, { ...process.env, X402_FACILITATOR_URL: double.url,
    PORT: String(port), EXAMPLE_NETWORK: BASE_SEPOLIA, EXAMPLE_FAULT: "forgets" }, "ignore");
  srv.start();
  try {
    await up(url);
    const [r14] = await probeCrash(url, double, srv, { deadlineMs: 10_000, upMs: 20_000 });
    assert.equal(r14.pass, false);
    assert.equal(point(r14.detail, "settle").after_restart.outcome, "asked to pay again");
  } finally { srv.stop(); await double.close(); }
});

describe("R14 from the CLI", { concurrency: true }, () => {
  const cli = (args: string[], env: Record<string, string> = {}): Promise<{ code: number; out: string; err: string }> =>
    new Promise((ok) => {
      const p = spawn(process.execPath, [CLI, ...args], { env: { ...process.env, ...env } });
      let out = "", err = "";
      p.stdout.on("data", (x) => { out += x; });
      p.stderr.on("data", (x) => { err += x; });
      p.on("exit", (code) => ok({ code: code ?? -1, out, err }));
    });
  const lastDoc = (out: string) => JSON.parse(out.slice(out.lastIndexOf('{\n "tool"')));

  test("R14 the CLI runs the crash check with --crash and --start, and fails a faulty server", async () => {
    for (const [fault, code] of [["", 0], ["memory_record", 1]] as const) {
      // Each attempt gets its own store and results file: a run on a taken port must not leave records behind.
      let out = "";
      const r = await withPorts(1, ([port]) => {
        const store = join(mkdtempSync(join(tmpdir(), "x402c-r14-")), "store.json");
        out = join(mkdtempSync(join(tmpdir(), "x402c-r14-")), "resource-server.json");
        return cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--crash", "--out", out,
          "--start", `PORT=${port} CRASH_STORE=${store} CRASH_FAULT=${fault} node ${SERVER}`]);
      });
      assert.equal(r.code, code, r.err + r.out);
      const doc = JSON.parse(readFileSync(out, "utf8"));
      const r14 = doc.results.find((x: any) => x.check.startsWith("R14"));
      assert.equal(r14.pass, code === 0, JSON.stringify(r14, null, 1));
      assert.equal(r14.profile, "resilience");
      assert.ok(r14.fix.endsWith(fixUrl("R14")));
      assert.equal(doc.results.length, 13, "R0-R10, R37 and R14");
      assert.equal(lastDoc(r.out).results.length, 13);
    }
  });
  test("R14 the CLI crashes and restarts a server it did not start with --crash-kill and --crash-restart", async () => {
    // The server is started here, before the CLI exists, so the double's port has to be chosen in advance: this is
    // the one CLI run that cannot use --port 0. Each attempt starts its own server and stops it before the next.
    const r = await withPorts(2, async ([port, double]) => {
      const dir = mkdtempSync(join(tmpdir(), "x402c-r14-"));
      const env = `X402_FACILITATOR_URL=http://127.0.0.1:${double} PORT=${port} CRASH_STORE=${dir}/store.json`;
      const startCmd = `${env} nohup node ${SERVER} >/dev/null 2>&1 & echo $! > ${dir}/pid`;
      await new Promise<void>((ok, fail) => spawn(startCmd, { shell: true, stdio: "ignore" })
        .on("exit", (c) => c === 0 ? ok() : fail(new Error(String(c)))));
      try {
        return await cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", String(double), "--crash",
          "--crash-kill", `kill -9 $(cat ${dir}/pid); while kill -0 $(cat ${dir}/pid) 2>/dev/null; do sleep 0.05; done`,
          "--crash-restart", startCmd]);
      } finally {
        try { process.kill(Number(readFileSync(join(dir, "pid"), "utf8")), "SIGTERM"); } catch { /* already gone */ }
      }
    });
    assert.equal(r.code, 0, r.err + r.out);
    const r14 = lastDoc(r.out).results.find((x: any) => x.check.startsWith("R14"));
    assert.equal(r14.pass, true, JSON.stringify(r14, null, 1));
  });
  test("R14 usage: --crash needs --resource and a way to restart the server", async () => {
    for (const args of [["probe", "--resource", "http://127.0.0.1:1/paid", "--crash"],
      ["probe", "--cheap", "http://127.0.0.1:1/a", "--expensive", "http://127.0.0.1:1/b", "--crash", "--start", "true"],
      ["probe", "--resource", "http://127.0.0.1:1/paid", "--crash", "--crash-kill", "true"],
      ["probe", "--resource", "http://127.0.0.1:1/paid", "--crash-kill", "true", "--crash-restart", "true", "--start", "true"]]) {
      const r = await cli(args);
      assert.equal(r.code, 2, `${args.join(" ")}: ${r.err}`);
    }
  });
});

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

for (const net of [DEVNET, BASE_SEPOLIA]) {
  test(`payment-identifier echo: crash keeps schema and info, R14, on ${net}`, async () => {
    const double = await startDouble(0);
    const port = await freePort();
    const store = join(mkdtempSync(join(tmpdir(), "x402c-r14-pi-")), "store.json");
    const url = `http://127.0.0.1:${port}/paid`;
    const srv = new SpawnedServer(`node ${SERVER}`, { ...process.env, X402_FACILITATOR_URL: double.url, PORT: String(port),
      CRASH_FAULT: "", CRASH_STORE: store, EXAMPLE_NETWORK: net }, "ignore");
    srv.start();
    const p = await piProxy(url, { rewrite: true });
    try {
      await up(url);
      const declared = await piDeclared(url);
      assert.ok(declared?.schema, "the crash server declares payment-identifier with a schema");
      await probeCrash(p.url, double, srv, { deadlineMs: 10_000, upMs: 20_000 });
      piAssertEchoed(p.payments, declared);
    } finally { await p.close(); srv.stop(); await double.close(); }
  });
}

test("the probe's kill is over when every process of the server is gone, not when its shell is", async () => {
  // the server under the shell holds half a gigabyte, so the system takes a moment to put it away
  const srv = new SpawnedServer(`node -e "globalThis.b=[];for(let i=0;i<8;i++)b.push(Buffer.alloc(64<<20,1));setInterval(()=>{},1e6)" & wait`, process.env, "ignore");
  for (let n = 0; n < 5; n++) {
    srv.start();
    await new Promise((ok) => setTimeout(ok, 1200));
    const group = srv.child!.pid!;
    await srv.kill();
    assert.throws(() => process.kill(-group, 0), "a process of the killed server is still there");
  }
});
