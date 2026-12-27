// XC-588, R11's own part: an error, a limit or silence at the payment that decides is no refusal, and so no pass for R11a to R11e. On loopback.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startBindingServer } from "../example/binding-server.js";
import { probeBinding, type BindingTargets } from "../src/binding.js";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";

/** The sound example behind a front that answers `status` itself (0: it cuts the connection) to every request that `mine` takes, from the nth of them on. */
async function run(targets: (base: string) => BindingTargets, status: number, from: number, mine: (q: http.IncomingMessage) => boolean) {
  const double = await startDouble(0), shop = await startBindingServer(double.url, "", BASE_SEPOLIA);
  let n = 0;
  const front = http.createServer((q, r) => {
    if (mine(q) && ++n >= from) { if (status) r.writeHead(status).end("{}"); else q.socket.destroy(); return; }
    const up = http.request(shop.base + q.url, { method: q.method, headers: q.headers }, (a) => { r.writeHead(a.statusCode!, a.headers); a.pipe(r); });
    up.on("error", () => r.destroy());
    q.pipe(up);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    const rs = await probeBinding(targets(`http://127.0.0.1:${(front.address() as AddressInfo).port}`), double, BASE_SEPOLIA);
    return Object.fromEntries(rs.filter((r) => !r.check.includes("control")).map((r) => [r.check.split(" ")[0], r]));
  } finally { front.closeAllConnections(); front.close(); await shop.close(); await double.close(); }
}
const pays = (q: http.IncomingMessage) => q.headers["payment-signature"] !== undefined;
const both = (b: string) => ({ cheap: `${b}/cheap`, expensive: `${b}/expensive` });
const reason = (r: any) => String(r.detail.reason);
const NOTHING = [503, 500, 429, 408, 425, 404, 0];

test("R11a and R11b give no pass where the payment that decides got an error, a limit or silence", async () => {
  for (const status of NOTHING) {
    const r = await run(both, status, 3, pays);   // the first two are the control's
    assert.deepEqual([r.R11a?.status, r.R11b?.status], ["unsupported", "unsupported"], `${status}: ${JSON.stringify(r)}`);
    assert.match(reason(r.R11b), /payTo.*asset.*network/);
    const last = await run(both, status, 6, pays);   // the network alone: the two others were refused
    assert.deepEqual([last.R11a.status, last.R11b.status], ["pass", "unsupported"], `${status}: ${JSON.stringify(last)}`);
    assert.doesNotMatch(reason(last.R11b), /payTo|asset/);
  }
});
test("R11c and R11d give no pass where the payment that decides got an error, a limit or silence", async () => {
  for (const status of NOTHING) {
    const c = await run((b) => ({ byMethod: `${b}/item` }), status, 1, pays);
    assert.equal(c.R11c.status, "unsupported", `${status}: ${JSON.stringify(c)}`);
    const d = await run((b) => ({ byQuery: [`${b}/report?tier=basic`, `${b}/report?tier=pro`] }), status, 1, pays);
    assert.equal(d.R11d.status, "unsupported", `${status}: ${JSON.stringify(d)}`);
  }
});
test("R11e gives no pass where a spelling got an error, a limit or silence, and names it", async () => {
  const at = (b: string) => ({ parameterised: `${b}/items/{id}/premium` });
  for (const status of [503, 500, 429, 0]) {
    const all = await run(at, status, 2, () => true);   // the first is the control
    assert.equal(all.R11e.status, "unsupported", `${status}: ${JSON.stringify(all)}`);
    const one = await run(at, status, 6, () => true);
    assert.equal(one.R11e.status, "unsupported", `${status}: ${JSON.stringify(one)}`);
    assert.match(reason(one.R11e), /42%2F\.\.%2F42/);
    assert.doesNotMatch(reason(one.R11e), /4%2F2/);
    const first = await run(at, status, 1, () => true);
    assert.equal(first.R11e.status, "unsupported", `without an answer of the paid address itself: ${status}`);
  }
});
test("R11a to R11e control: the sound server passes, a plain refusal is one, and so is a 404 or a redirect for a spelling that names nothing", async () => {
  const all = (b: string) => ({ ...both(b), byMethod: `${b}/item`, byQuery: [`${b}/report?tier=basic`, `${b}/report?tier=pro`] as [string, string], parameterised: `${b}/items/{id}/premium` });
  const sound = await run(all, 503, Infinity, pays);
  for (const id of ["R11a", "R11b", "R11c", "R11d", "R11e"]) assert.equal(sound[id].status, "pass", JSON.stringify(sound[id]));
  for (const status of [400, 402, 403, 409, 410]) {
    const r = await run(both, status, 3, pays);
    assert.deepEqual([r.R11a.status, r.R11b.status], ["pass", "pass"], String(status));
  }
  for (const status of [400, 404, 301]) assert.equal((await run((b) => ({ parameterised: `${b}/items/{id}/premium` }), status, 2, () => true)).R11e.status, "pass", String(status));
});

/** The sound example behind a front that does something to the nth paid request: an answer in the shop's place, or a payment taken to /settle once more and an error for the buyer. */
test("R11's control: a purchase that got an error is not graded, and one that went to /settle twice fails behind any status", async () => {
  const CONTROL = "R11 control: a correct payment for each route is served";
  for (const twice of [false, true]) for (const status of [503, 429, 0]) {
    const double = await startDouble(0), shop = await startBindingServer(double.url, "", BASE_SEPOLIA);
    const front = http.createServer(async (q, r) => {
      const headers = q.headers as Record<string, string>, paid = pays(q) && q.url === "/expensive";
      if (!paid) { const a = await fetch(shop.base + q.url, { method: q.method, headers }); r.writeHead(a.status, Object.fromEntries(a.headers)).end(Buffer.from(await a.arrayBuffer())); return; }
      const body = JSON.stringify({ x402Version: 2, paymentPayload: JSON.parse(Buffer.from(headers["payment-signature"], "base64").toString()), paymentRequirements: {} });
      for (let i = 0; i < (twice ? 2 : 0); i++) await fetch(`${double.url}/settle`, { method: "POST", headers: { "content-type": "application/json" }, body });
      if (status) r.writeHead(status).end("{}"); else q.socket.destroy();
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const rs = await probeBinding(both(`http://127.0.0.1:${(front.address() as AddressInfo).port}`), double, BASE_SEPOLIA);
      const control = rs.find((r) => r.check.startsWith(CONTROL))!;
      assert.equal(control.status, twice ? "fail" : "unsupported", `${twice} ${status}: ${JSON.stringify(rs)}`);
      if (!twice) assert.match(reason(control), /the expensive route: (HTTP|no answer)/);
    } finally { front.closeAllConnections(); front.close(); await shop.close(); await double.close(); }
  }
});
