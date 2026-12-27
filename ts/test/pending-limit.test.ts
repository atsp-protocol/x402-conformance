// XC-588, R18's own part: a payment that was sold and served comes once more, and a limit or silence answers. That refuses nothing; a bare 5xx stays R18's fault. On loopback.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startHardenedServer } from "../example/hardened-server.js";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { probePending } from "../src/pending.js";

/** R18 of the hardened example behind a front that answers a payment itself once that payment was served (or, with `everyRetry`, once it has come at all): `status`, or 0 for a cut connection. */
async function r18(status: number, everyRetry = false) {
  const double = await startDouble(0), shop = await startHardenedServer(double.url, BASE_SEPOLIA), target = new URL(shop.url), served = new Set<string>();
  let mine = 0;
  const front = http.createServer((q, r) => {
    const paid = String(q.headers["payment-signature"] ?? "");
    if (status !== 200 && paid && served.has(paid)) { mine++; if (status) r.writeHead(status).end("{}"); else q.socket.destroy(); return; }
    const up = http.request({ host: target.hostname, port: target.port, path: q.url, method: q.method, headers: q.headers }, (a) => {
      if (paid && a.statusCode === 200) served.add(paid);
      r.writeHead(a.statusCode!, a.headers); a.pipe(r);
    });
    if (paid && everyRetry) served.add(paid);
    up.on("error", () => r.destroy());
    q.pipe(up);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    const [r] = await probePending(`http://127.0.0.1:${(front.address() as AddressInfo).port}${target.pathname}`, double, { network: BASE_SEPOLIA, timeoutMs: 5_000 });
    return { status: r.status, detail: r.detail as any, mine };
  } finally { front.closeAllConnections(); front.close(); await shop.close(); await double.close(); }
}

test("R18 fails no shop for a limit or silence to a payment it has served, and gives no pass; a bare 500 there stays its fault", async () => {
  assert.equal((await r18(200)).status, "pass", "the control: the front hands everything on");
  for (const status of [408, 425, 429, 0]) {
    const r = await r18(status);
    assert.ok(r.mine > 0, "the front did answer one itself");
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r.detail)}`);
    assert.match(r.detail.reason, /the payment that was served, sent once more.*A limit or silence is no word/);
  }
  const bare = await r18(500);
  assert.equal(bare.status, "fail", JSON.stringify(bare.detail));
  assert.match(bare.detail.error, /refused without surfacing the payment/);
});

test("R18 fails a payment that was settled and never served, also where each retry gets a limit or silence", async () => {
  for (const status of [429, 0]) {
    const r = await r18(status, true);
    assert.equal(r.status, "fail", `${status}: ${JSON.stringify(r.detail)}`);
    assert.match(r.detail.error, /settled, never served/);
  }
});

test("R18 fails a payment that was pending, settled and then never served, also where both retries get a limit", async () => {
  // the front stands behind the shop for the first payment's retries: the shop settles, and the buyer hears a limit each time
  for (const lost of [2, 1]) {
    const double = await startDouble(0), shop = await startHardenedServer(double.url, BASE_SEPOLIA), target = new URL(shop.url), came: string[] = [];
    const front = http.createServer((q, r) => {
      const paid = String(q.headers["payment-signature"] ?? "");
      if (paid) came.push(paid);
      const nth = paid && paid === came[0] ? came.filter((p) => p === paid).length : 0, mute = nth === 2 || (nth === 3 && lost === 2);
      const up = http.request({ host: target.hostname, port: target.port, path: q.url, method: q.method, headers: q.headers }, (a) => {
        if (mute) { a.resume(); a.on("end", () => r.writeHead(429).end("{}")); } else { r.writeHead(a.statusCode!, a.headers); a.pipe(r); }
      });
      up.on("error", () => r.destroy());
      q.pipe(up);
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const [r] = await probePending(`http://127.0.0.1:${(front.address() as AddressInfo).port}${target.pathname}`, double, { network: BASE_SEPOLIA, timeoutMs: 5_000 }), d = r.detail as any;
      assert.equal(d.pending_then_success.successful_settles, 1, "the shop did settle it");
      assert.equal(r.status, lost === 2 ? "fail" : "unsupported", JSON.stringify(d));
      if (lost === 2) assert.match(d.error, /settled, never served/);
    } finally { front.closeAllConnections(); front.close(); await shop.close(); await double.close(); }
  }
});
