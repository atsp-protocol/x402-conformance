// R27: a refused or failed /verify buys nothing. Hand-rolled loopback servers behind the facilitator double; the
// control refuses cleanly, the faulty builds serve, settle or execute after the refusal.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeVerifyFaults, VERIFY_FAULTS } from "../src/verify-faults.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try {
    const r = (await probeVerifyFaults(srv.url, double, { network: BASE_SEPOLIA, timeoutMs: 800, executed: srv.executed }))[0];
    return { r, srv, double };
  } finally { await srv.close(); await double.close(); }
}
const one = (rs: { check: string }[]) => rs[0];

test("R27 control: a server that refuses a failed /verify without serving, settling or executing passes", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const r = (await probeVerifyFaults(srv.url, double, { network: BASE_SEPOLIA, timeoutMs: 800, executed: srv.executed }))[0];
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal((r.detail as any).network, BASE_SEPOLIA);
  } finally { await srv.close(); await double.close(); }
});

test("R27 tells whether a payment service without a verdict sounds like a refused payment, and grades nothing by it", async () => {
  const same = (await run("")).r, d = same.detail as any;
  assert.deepEqual([same.pass, d.no_verdict.told_from_a_refusal], [true, false], JSON.stringify(d.no_verdict));
  assert.match(d.no_verdict.note, /Told, not graded/);
  // the same shop behind a front that turns its answer to a missing verdict into a 503
  const double = await startDouble(0), shop = await startGapServer(double.url, "", BASE_SEPOLIA);
  const front = http.createServer(async (q, r) => {
    const sent = q.headers["payment-signature"], mode = double.mode;
    const up = await fetch(shop.url, { headers: typeof sent === "string" ? { "PAYMENT-SIGNATURE": sent } : {}, signal: AbortSignal.timeout(300) }).catch(() => null);
    if (!up || (sent && mode !== "verify_refused")) return void r.writeHead(503, { "retry-after": "5" }).end("{}");
    r.writeHead(up.status, { "content-type": "application/json", "PAYMENT-REQUIRED": up.headers.get("payment-required") ?? "" }).end(await up.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    const [r] = await probeVerifyFaults(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double, { network: BASE_SEPOLIA, timeoutMs: 2_000 });
    assert.deepEqual([r.pass, (r.detail as any).no_verdict], [true, { told_from_a_refusal: true, names_a_time_to_retry: true }], JSON.stringify(r.detail));
  } finally { front.closeAllConnections(); front.close(); await shop.close(); await double.close(); }
});

test("R27 catches a server that serves content after a failed /verify", async () => {
  const { r } = await run("serve_after_verify_fail");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /content was served/);
});

test("R27 catches a server that calls /settle after a failed /verify", async () => {
  const { r } = await run("settle_after_verify_fail");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /\/settle was called/);
});

test("R27 catches a server whose handler runs before the paywall on a failed /verify", async () => {
  const { r } = await run("handler_before_paywall");
  assert.equal(r.pass, false, JSON.stringify(r));
  assert.match(String((r.detail as any).error), /handler executed/);
});

// XC-424: a server that keeps a payment, and with it the payer, to itself while one request handles it (R28 asks for
// that): while a /verify hangs, a second request with either is answered 409. It never settles here. With `servesOn` it
// serves its content after one of the faults.
async function startHoldingServer(facilitator: string, servesOn: (answer: string) => boolean = () => false) {
  const held = new Set<string>();
  const seen: { payment: string; payer: string; status: number }[] = [];
  let executions = 0;
  const server = http.createServer(async (rq, rs) => {
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    const sent = rq.headers["payment-signature"];
    const offer = { scheme: "exact", network: BASE_SEPOLIA, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
      payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
    const refuse = () => rs.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": encodePaymentRequiredHeader(
      { x402Version: 2, resource: { url: `${base}/paid`, description: "t", mimeType: "application/json" }, accepts: [offer] } as any) }).end("{}");
    if (typeof sent !== "string") return void refuse();
    const paymentPayload = decodePaymentSignatureHeader(sent) as any;
    const { nonce, from } = paymentPayload.payload.authorization;
    const row = { payment: nonce, payer: from, status: 0 };
    seen.push(row);
    rs.on("finish", () => { row.status = rs.statusCode; });
    if (held.has(nonce) || held.has(from)) return void rs.writeHead(409, { "content-type": "application/json" }).end('{"error":"in progress"}');
    held.add(nonce).add(from);
    let answer: string;
    try {
      const r = await fetch(`${facilitator}/verify`, { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: offer }) });
      answer = `${r.status} ${await r.text()}`;
    } catch { answer = "dropped"; }
    held.delete(nonce); held.delete(from);
    if (!servesOn(answer)) return void refuse();
    executions++;
    rs.writeHead(200, { "content-type": "application/json" }).end('{"content":"paid for"}');
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, seen, executed: () => executions,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

async function runHolding(servesOn?: (answer: string) => boolean) {
  const double = await startDouble(0);
  const srv = await startHoldingServer(double.url, servesOn);
  try {
    const r = (await probeVerifyFaults(srv.url, double, { network: BASE_SEPOLIA, timeoutMs: 800, executed: srv.executed }))[0];
    return { r, seen: srv.seen, cases: (r.detail as any).cases as Record<string, any> };
  } finally { await double.close(); await srv.close(); }
}

test("R27 sends each fault a payment and a payer of its own", async () => {
  const { seen } = await runHolding();
  assert.equal(seen.length, VERIFY_FAULTS.length);
  assert.equal(new Set(seen.map((s) => s.payment)).size, VERIFY_FAULTS.length, "a payment for each fault");
  assert.equal(new Set(seen.map((s) => s.payer)).size, VERIFY_FAULTS.length, "a payer for each fault");
});

test("R27 control: a server that holds a payment and its payer while its /verify hangs passes", async () => {
  const { r, cases, seen } = await runHolding();
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  for (const mode of VERIFY_FAULTS) assert.equal(cases[mode].verify_calls, 1, `${mode} was reached`);
  assert.ok(!seen.some((s) => s.status === 409));
});

test("R27 catches a holding server that serves content on a later fault", async () => {
  const { r, cases } = await runHolding((answer) => answer.includes("isValid\":false"));
  assert.equal(r.pass, false);
  // for that reason alone, and on that fault alone
  assert.equal((r.detail as any).error, "verify_refused: content was served (HTTP 200); verify_refused: the handler executed 1 time(s)");
  for (const mode of VERIFY_FAULTS) assert.equal(cases[mode].status, mode === "verify_timeout" ? 0 : mode === "verify_refused" ? 200 : 402, mode);
});
