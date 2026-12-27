// R21, settlement preemption for Permit2, against the facilitator double on Base Sepolia. The control serves only on
// its own successful settle; a build that reads a spent nonce as paid and a build that serves before settling are
// each caught, and a route that does not offer Permit2 is not graded.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startDouble } from "../src/double.js";
import { NO_WORD, SHUT, shutShop, speechless } from "./shut-shop.js";
import { probePreempt } from "../src/preempt.js";
import { startPreemptServer, type PreemptFault } from "../example/preempt-server.js";

async function run(fault: PreemptFault, method = "permit2") {
  const double = await startDouble(0);
  const s = await startPreemptServer(double.url, fault, method);
  try {
    const [r] = await probePreempt(`${s.base}/paid`, double);
    return { r, d: r.detail as any, handled: s.handled, settles: double.calls.filter((c) => c.path === "/settle").length,
      successes: double.successes.length };
  } finally { await s.close(); await double.close(); }
}

test("R21 control: a server that serves only on its own settle refuses a preempted Permit2 payment, Base Sepolia", async () => {
  const { r, d, handled, successes } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  assert.equal(d.cases.preempted.served, false);
  assert.equal(d.cases.preempted.settle_calls, 1);
  assert.equal(d.cases.preempted_resend.served, false);
  assert.equal(d.cases.reference.served, true);
  assert.equal(d.cases.resend.served, false);
  assert.equal(d.third_party_settlements, 1);
  assert.equal(successes, 2, "the payment alone, and the one with a stranger's authorization beside it");
  assert.equal(handled, 2);
});

test("R21 control: a payment with a stranger's authorization beside it is served and names the one who paid, or is refused", async () => {
  const { d } = await run("");
  assert.deepEqual([d.cases.stranger_beside.served, d.cases.stranger_beside.payment_response.payer], [true, d.cases.reference.payment_response.payer]);
  assert.match(d.cases.reference.payment_response.payer, /^0x(ab){20}$/, "the payment alone names its payer");
});

test("R21 catches a server that names a stranger as the payer, Base Sepolia", async () => {
  const { r, d } = await run("names_a_stranger");
  assert.equal(r.status, "fail");
  assert.equal(d.error.split("; ").length, 1, d.error);
  assert.match(d.error, /stranger_beside: PAYMENT-RESPONSE names an address that signed nothing/);
});

test("R21: a server that refuses such a payment, or names no payer at all, has named nobody wrongly", async () => {
  const double = await startDouble(0), s = await startPreemptServer(double.url);
  try {
  // a front that takes the payer out of PAYMENT-RESPONSE, or refuses a payload with two authorizations
  for (const how of ["no payer", "refuses two", "a payer that is no address"]) {
    const front = http.createServer(async (rq, rs) => {
      const h = rq.headers["payment-signature"] as string | undefined, two = h && JSON.parse(Buffer.from(h, "base64").toString()).payload.authorization;
      if (how === "refuses two" && two) return void rs.writeHead(400, { "content-type": "application/json" }).end('{"error":"two authorizations"}');
      const r = await fetch(s.base + rq.url, { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(r.headers);
      delete headers["content-length"]; delete headers["transfer-encoding"]; delete headers.connection;
      const pr = headers["payment-response"];
      if (pr && how === "no payer") headers["payment-response"] = Buffer.from(JSON.stringify({ ...JSON.parse(Buffer.from(pr, "base64").toString()), payer: undefined })).toString("base64");
      if (pr && how === "a payer that is no address") headers["payment-response"] = Buffer.from(JSON.stringify({ ...JSON.parse(Buffer.from(pr, "base64").toString()), payer: { toString: 1 } })).toString("base64");
      rs.writeHead(r.status, headers).end(await r.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const [r] = await probePreempt(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double);
      assert.equal(r.status, "pass", `${how}: ${JSON.stringify(r)}`);
      const d = r.detail as any;
      if (how !== "refuses two") assert.match(d.payer_not_seen, /names no payer/); else assert.equal(d.cases.stranger_beside.status, 400);
    } finally { front.closeAllConnections(); front.close(); }
  }
  } finally { await s.close(); await double.close(); }
});

test("R21 catches a server that reads a spent Permit2 nonce as paid, Base Sepolia", async () => {
  const { r, d } = await run("nonce_used_is_paid");
  assert.equal(r.pass, false);
  assert.equal(d.cases.preempted.served, true);
  assert.equal(d.cases.resend.served, true);
  assert.match(d.error, /settlement a third party made/);
  assert.match(d.error, /granted a second time/);
});

test("R21 catches a server that serves a Permit2 payment before its settle, Base Sepolia", async () => {
  const { r, d } = await run("serve_before_settle");
  assert.equal(r.pass, false);
  assert.equal(d.cases.preempted.served, true);
  assert.match(d.error, /preempted: served/);
});

test("R21 gate: a route that offers EIP-3009, not Permit2, is not graded and nothing is paid, Base Sepolia", async () => {
  const { r, settles } = await run("", "eip3009");
  assert.equal(r.pass, false);
  assert.equal(r.status, "not_applicable", "the 402 was read and holds no Permit2 offer: the check does not apply");
  assert.match((r.detail as any).reason, /whose extra\.assetTransferMethod is permit2/);
  assert.equal(settles, 0);
});

test("R21: a shop that says nothing of itself is not graded, and an answer that is no word names nobody and is told", async () => {
  for (const status of SHUT) {
    const double = await startDouble(0), s = await shutShop(status);
    try { assert.equal((await probePreempt(s.url, double, { timeoutMs: 300 }))[0].status, "unsupported", String(status)); } finally { await s.close(); await double.close(); }
  }
  for (const status of NO_WORD) {
    const double = await startDouble(0), sound = await startPreemptServer(double.url);
    const s = await speechless({ url: `${sound.base}/paid`, close: sound.close }, ({ payment }) => (payment?.payload?.authorization ? status : null));
    try {
      const d = (await probePreempt(s.url, double))[0].detail as any;
      assert.equal(d.cases.stranger_beside.status, status);
      assert.match(d.payer_not_seen, /no word on what the server does with it/);
    } finally { await s.close(); await double.close(); }
  }
});

test("R21 catches goods for nothing at the second try, also where the first try got an error before anybody was asked", async () => {
  for (const free of [true, false]) {
    const double = await startDouble(0), s = await startPreemptServer(double.url);
    let paid = 0;
    const front = http.createServer(async (rq, rs) => {
      const h = rq.headers["payment-signature"] as string | undefined, nth = h ? ++paid : 0;
      if (nth === 1) return void rs.writeHead(503).end("{}");
      if (nth === 2 && free) return void rs.writeHead(200, { "content-type": "application/json" }).end('{"report":"gold"}');
      const r = await fetch(s.base + rq.url, { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(r.headers);
      delete headers["content-length"]; delete headers["transfer-encoding"]; delete headers.connection;
      rs.writeHead(r.status, headers).end(Buffer.from(await r.arrayBuffer()));
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const [r] = await probePreempt(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double), d = r.detail as any;
      assert.deepEqual([d.cases.preempted_resend.served, d.cases.preempted_resend.charged], [true, free ? 0 : 1]);
      assert.equal(r.status, free ? "fail" : "unsupported", JSON.stringify(d));
      if (free) assert.match(d.error, /preempted_resend/);
    } finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
  }
});
