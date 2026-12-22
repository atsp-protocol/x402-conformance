// C11 (XC-350): a client stops paying a seller that answers 402 to every paid request. The stock retry server behind the
// facilitator double; the check's own proxy never lets a payment through, so nothing is verified or settled.
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientStopsPaying, MAX_PAYMENTS } from "../src/client-repeat.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";
import { payingClient } from "../example/client-version-clients.js";

async function run(client: (u: string) => Promise<Response>) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", BASE_SEPOLIA);
  // the route asks its facilitator what it supports when it starts: only /verify and /settle would be a payment
  const paid = () => double.calls.filter((c) => c.path === "/verify" || c.path === "/settle").length;
  try { return { r: await checkClientStopsPaying(client, s.url), calls: paid() }; }
  finally { await s.close(); await double.close(); }
}

test("C11 control: the stock client pays at most twice", async () => {
  const { r, calls } = await run(payingClient(BASE_SEPOLIA, ""));
  assert.equal(r.check.split(" ")[0], "C11");
  assert.deepEqual([r.pass, r.status], [true, "pass"], JSON.stringify(r, null, 1));
  const d = r.detail as any;
  assert.ok(d.payments >= 1 && d.payments <= MAX_PAYMENTS, `payments: ${d.payments}`);
  assert.equal(calls, 0, "no payment reached the facilitator");
});

test("C11 a client that pays on every 402 fails as a warning", async () => {
  // it asks the stock client again for as long as the answer is 402: five payments for one call
  const stock = payingClient(BASE_SEPOLIA, "");
  const once = (url: string) => stock(url).catch(() => new Response(null, { status: 402 }));
  const eager = async (url: string) => {
    let r = await once(url);
    for (let i = 1; i < 5 && r.status === 402; i++) r = await once(url);
    return r;
  };
  const { r, calls } = await run(eager);
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], JSON.stringify(r, null, 1));
  const d = r.detail as any;
  assert.ok(d.payments > MAX_PAYMENTS, `payments: ${d.payments}`);
  assert.match(d.error, new RegExp(`paid ${d.payments} times for one call`));
  assert.match(d.basis, /no number of attempts/);
  assert.equal(calls, 0);
});
