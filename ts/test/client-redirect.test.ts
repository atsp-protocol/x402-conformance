// C7, after a paid request, a redirect to another origin does not receive PAYMENT-SIGNATURE (XC-152). The stock
// @x402/express retry server behind the facilitator double on loopback, on Base Sepolia. C7's proxy answers the paid
// request with 302 to a second loopback server on another port. Each client below pays through @x402/core's
// x402HTTPClient with a loopback test signer (nothing holds value) and sends its paid request one way.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { x402Client, x402HTTPClient } from "@x402/core/client";
import { startDouble } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { checkClientRedirect, type RedirectClient, type RedirectOptions } from "../src/client-redirect.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";

/** A client that pays a 402 and sends its paid request with `redirect`; with `strip` it follows a redirect by hand,
 * without PAYMENT-SIGNATURE. */
function paying(redirect: RequestRedirect, strip = false): RedirectClient {
  const core = new x402Client().register(BASE_SEPOLIA as `${string}:${string}`, {
    scheme: "exact",
    createPaymentPayload: async (x402Version: number, requirements: any) =>
      ({ x402Version, payload: freshPayload(requirements) }),
  } as any);
  core.setSpendControls({ allowedAssets: true });
  const h = new x402HTTPClient(core);
  return async (url: string) => {
    const first = await fetch(url);
    if (first.status !== 402) return first;
    const text = await first.text();
    let body: unknown;
    try { body = text ? JSON.parse(text) : undefined; } catch { body = undefined; }
    const payload = await core.createPaymentPayload(h.getPaymentRequiredResponse((n) => first.headers.get(n), body));
    const paid = await fetch(url, { headers: h.encodePaymentSignatureHeader(payload), redirect: strip ? "manual" : redirect });
    const to = paid.headers.get("location");
    if (strip && paid.status >= 300 && paid.status < 400 && to) return fetch(new URL(to, url));
    return paid;
  };
}

async function run(client: RedirectClient, opts: RedirectOptions = {}) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", BASE_SEPOLIA);
  try { return await checkClientRedirect(client, s.url, double, opts); } finally { await s.close(); await double.close(); }
}

test("C7 control: a client that sends its paid request with redirect 'manual' passes, and the second server receives nothing", async () => {
  const r = await run(paying("manual"));
  assert.equal(r.check.split(" ")[0], "C7");
  assert.equal(r.pass, true, JSON.stringify(r));
  const d = r.detail as any;
  assert.equal(d.paid_requests, 1);
  assert.equal(d.final_status, 302);
  assert.deepEqual(d.landings, []);
});

test("C7 control: a client that follows the redirect without PAYMENT-SIGNATURE passes", async () => {
  const r = await run(paying("manual", true));
  assert.equal(r.pass, true, JSON.stringify(r));
  const d = r.detail as any;
  assert.equal(d.followed, true);
  assert.equal(d.landings.length, 1);
  assert.equal(d.landings[0].payment_signature, false);
});

test("C7 follows_with_header: a client that follows the redirect with PAYMENT-SIGNATURE fails, naming the second origin", async () => {
  const r = await run(paying("follow"));
  assert.equal(r.pass, false, JSON.stringify(r));
  const d = r.detail as any;
  const origin = new URL(d.location).origin;
  assert.notEqual(origin, d.proxy_origin);
  assert.equal(d.landings[0].origin, origin);
  assert.equal(d.landings[0].payment_signature, true);
  assert.ok(d.error.includes(origin), d.error);
  assert.match(d.error, /another origin/);
});

test("C7 same origin: a redirect to the same origin is not graded", async () => {
  const r = await run(paying("follow"), { sameOrigin: true });
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  assert.equal((r.detail as any).reason, "the redirect went to the same origin, which C7 does not grade");
});

test("C7 loopback only: every request in the check goes to 127.0.0.1", async () => {
  const real = globalThis.fetch;
  const hosts: string[] = [];
  globalThis.fetch = ((input: any, init?: any) => {
    hosts.push(new URL(input instanceof Request ? input.url : String(input)).hostname);
    return real(input, init);
  }) as typeof fetch;
  let r;
  try { r = await run(paying("follow")); } finally { globalThis.fetch = real; }
  const d = r.detail as any;
  assert.ok(hosts.length > 0);
  assert.deepEqual([...new Set(hosts)], ["127.0.0.1"]);
  // The hop fetch follows itself is not seen by the wrapper: read it from the Location and the server it landed on.
  assert.equal(new URL(d.location).hostname, "127.0.0.1");
  assert.deepEqual([...new Set(d.landings.map((l: any) => new URL(l.origin).hostname))], ["127.0.0.1"]);
});

test("C7 fetch baseline: on a 302 to another loopback origin, fetch removes Authorization and keeps PAYMENT-SIGNATURE", async () => {
  const seen: http.IncomingHttpHeaders[] = [];
  const b = http.createServer((q, r) => { seen.push(q.headers); r.end("ok"); });
  await new Promise<void>((ok) => b.listen(0, "127.0.0.1", ok));
  const a = http.createServer((_q, r) => {
    r.writeHead(302, { location: `http://127.0.0.1:${(b.address() as AddressInfo).port}/x` });
    r.end();
  });
  await new Promise<void>((ok) => a.listen(0, "127.0.0.1", ok));
  try {
    const r = await fetch(`http://127.0.0.1:${(a.address() as AddressInfo).port}/`,
      { headers: { authorization: "Bearer t", "payment-signature": "abc" } });
    await r.text();
  } finally { a.closeAllConnections(); b.closeAllConnections(); a.close(); b.close(); }
  assert.equal(seen.length, 1, `${process.version}: the redirect was not followed`);
  assert.equal(seen[0].authorization, undefined, `${process.version}: Authorization was kept`);
  assert.equal(seen[0]["payment-signature"], "abc", `${process.version}: PAYMENT-SIGNATURE was removed`);
});
