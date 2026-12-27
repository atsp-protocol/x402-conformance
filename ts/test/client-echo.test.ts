// C10 (XC-350): a client sends back the extensions it was offered. The stock @x402/express retry server, which declares
// the payment-identifier extension, behind the facilitator double on loopback, on Base Sepolia. The stock @x402/fetch
// client is the control; two clients built from it drop the extension, or overwrite a member of its info.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientEchoesExtensions, echoProblems, holds } from "../src/client-echo.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";
import { startExample } from "../example/server.js";
import { payingClient } from "../example/client-version-clients.js";

const EXTENSION = "payment-identifier";

/** The stock client, with the payment it sends rewritten by `mutate` before it leaves. */
function rewritingClient(mutate: (payment: any) => void) {
  const stock = payingClient(BASE_SEPOLIA, "");
  return async (url: string): Promise<Response> => {
    const real = globalThis.fetch;
    globalThis.fetch = ((input: any, init?: any) => {
      const h = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
      const v = h.get("payment-signature");
      if (v === null) return real(input, init);
      const payment = JSON.parse(Buffer.from(v, "base64").toString("utf8"));
      mutate(payment);
      h.set("payment-signature", Buffer.from(JSON.stringify(payment)).toString("base64"));
      return real(input instanceof Request ? input.url : input, { ...init, headers: h });
    }) as typeof fetch;
    try { return await stock(url); } finally { globalThis.fetch = real; }
  };
}

async function run(client: (u: string) => Promise<Response>, extensions = true) {
  const double = await startDouble(0);
  const s = extensions ? await startRetryServer(double.url, "", BASE_SEPOLIA) : await startExample(double.url, "", 0, BASE_SEPOLIA);
  try { return await checkClientEchoesExtensions(client, s.url, double); } finally { await s.close(); await double.close(); }
}

test("C10 control: the stock client sends back the extensions it was offered", async () => {
  const r = await run(payingClient(BASE_SEPOLIA, ""));
  assert.equal(r.check.split(" ")[0], "C10");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  const d = r.detail as any;
  assert.deepEqual(d.offered, [EXTENSION]);
  assert.ok(d.payments.length >= 1 && d.payments.every((p: any) => p.extensions.includes(EXTENSION) && !p.problems.length));
  assert.equal(d.final_status, 200);
});

test("C10 dropped: a client that leaves an offered extension out fails", async () => {
  const r = await run(rewritingClient((p) => { delete p.extensions; }));
  assert.deepEqual([r.pass, r.status], [false, "fail"], JSON.stringify(r, null, 1));
  assert.match((r.detail as any).error, new RegExp(`^dropped: the payment carries no "${EXTENSION}" extension$`));
});

test("C10 changed: a client that overwrites an offered extension fails", async () => {
  // it keeps the extension and what it added to it, and changes one member the seller sent
  const r = await run(rewritingClient((p) => { p.extensions[EXTENSION].info.required = !p.extensions[EXTENSION].info.required; }));
  assert.deepEqual([r.pass, r.status], [false, "fail"], JSON.stringify(r, null, 1));
  assert.match((r.detail as any).error, new RegExp(`^changed: the info of "${EXTENSION}" is not what was offered`));
  // the rule itself: what a client adds is no fault, what it takes away or changes is
  const offered = { [EXTENSION]: { info: { required: false }, schema: { type: "object" } } };
  assert.deepEqual(echoProblems(offered, { [EXTENSION]: { info: { required: false, id: "pay_1" } }, other: {} }), []);
  assert.equal(echoProblems(offered, { [EXTENSION]: { info: { id: "pay_1" } } }).length, 1);
  assert.equal(echoProblems(offered, undefined).length, 1);
  assert.equal(holds({ a: [1, 2] }, { a: [1, 2, 3] }), false, "a list is taken as it is");
});

test("C10 does not apply when the offer carries no extension", async () => {
  const r = await run(payingClient(BASE_SEPOLIA, ""), false);
  assert.deepEqual([r.pass, r.status], [false, "not_applicable"], JSON.stringify(r, null, 1));
  assert.match((r.detail as any).reason, /no extension/);
});
