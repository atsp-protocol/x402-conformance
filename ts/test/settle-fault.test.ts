// R25, a server that fails after a successful settlement serves or names the transaction (XC-148). Each server below
// is ts/example/settle-fault-server.ts behind the facilitator double on loopback, on Base Sepolia, with its fault hook
// at POST /fault. The double's settle_fault mode arms the hook before /settle answers success.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { probeSettleFault, type SettleFaultOptions } from "../src/settle-fault.js";
import { startSettleFaultServer, type SettleFault, BASE_SEPOLIA } from "../example/settle-fault-server.js";

async function run(fault: SettleFault, opts: (hook: string) => SettleFaultOptions = (hook) => ({ hook })) {
  const d = await startDouble(0);
  const s = await startSettleFaultServer(d.url, fault, BASE_SEPOLIA);
  try { return { r: (await probeSettleFault(s.url, d, opts(s.hook)))[0], served: s.served, settled: d.successes.length }; }
  finally { await s.close(); await d.close(); }
}

test("R25 drops_settled: a server that answers 500 with no PAYMENT-RESPONSE and no transaction after a successful settlement fails", async () => {
  const { r, settled } = await run("drops_settled");
  assert.equal(r.check.split(" ")[0], "R25");
  assert.equal(r.status, "fail", JSON.stringify(r));
  const d = r.detail as any;
  assert.equal(settled, 1);
  assert.equal(d.status, 500);
  assert.equal(d.outcome, "failed, nothing named");
  assert.match(d.error, /holds nothing to claim with/);
});

test("R25 control: a server that names the transaction in PAYMENT-RESPONSE when its next step fails passes", async () => {
  const { r } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r));
  const d = r.detail as any;
  assert.equal(d.status, 500);
  assert.equal(d.transaction_named_in.payment_response, true);
  assert.equal(d.outcome, "failed, transaction named");
});

test("R25 control: a server that serves after a successful settlement passes", async () => {
  const { r, served } = await run("serve");
  assert.equal(r.pass, true, JSON.stringify(r));
  assert.equal((r.detail as any).outcome, "served");
  assert.equal(served, 1);
});

test("R25 no hook: without the server's fault hook R25 is unsupported and pays nothing", async () => {
  const { r, settled } = await run("drops_settled", () => ({}));
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.match((r.detail as any).reason, /needs your server's fault hook/);
  assert.equal(settled, 0);
  const off = await run("drops_settled", () => ({ hook: "http://hook.example.com/fault" }));
  assert.equal(off.r.status, "unsupported");
  assert.match((off.r.detail as any).reason, /not on loopback/);
  assert.equal(off.settled, 0);
});

test("R25 loopback only: every request the probe and the double send goes to 127.0.0.1", async () => {
  const real = globalThis.fetch;
  const hosts: string[] = [];
  globalThis.fetch = ((input: any, init?: any) => {
    hosts.push(new URL(input instanceof Request ? input.url : String(input)).hostname);
    return real(input, init);
  }) as typeof fetch;
  try { await run("drops_settled"); await run("drops_settled", () => ({ hook: "http://hook.example.com/fault" })); }
  finally { globalThis.fetch = real; }
  assert.ok(hosts.length > 0);
  assert.deepEqual([...new Set(hosts)], ["127.0.0.1"]);
});
