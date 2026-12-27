// R10 holds the PAYMENT-RESPONSE against the settlement of the payment that was sent. Before, any header that decoded to
// success=true passed, one the shop had written itself too. And R3 to R7: when /settle gave no usable answer nobody knows whether the
// buyer was charged, so an answer that says 'you were not charged' is warned of: a buyer who believes it pays a second time.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import { warningsOf } from "../src/index.js";
import { saysNotCharged } from "../src/charge-claim.js";
import { probe, type Result } from "../src/probe.js";
import { startExample } from "../example/server.js";

const of = (id: string, rs: Result[]) => rs.find((r) => r.check.startsWith(`${id} `))!;
const status = (r: Result) => r.status ?? (r.pass ? "pass" : "fail");
type Change = (status: number, headers: Record<string, string>, body: string) => { headers?: Record<string, string>; body?: string };

/** The sound example behind a front that changes its answers. */
async function behind(network: Network, change: Change): Promise<Result[]> {
  const double = await startDouble(0), ex = await startExample(double.url, undefined, 0, network), at = new URL(ex.url);
  const front = http.createServer((q, s) => {
    const up = http.request({ host: at.hostname, port: at.port, path: q.url, method: q.method, headers: q.headers }, async (r) => {
      let body = ""; for await (const c of r) body += c;
      const own = Object.fromEntries(Object.entries(r.headers).map(([k, v]) => [k, String(v)]));
      const to = change(r.statusCode!, own, body), text = to.body ?? body;
      const { "content-length": _l, "transfer-encoding": _t, ...headers } = to.headers ?? own;
      s.writeHead(r.statusCode!, { ...headers, "content-length": String(Buffer.byteLength(text)) }); s.end(text);
    });
    up.on("error", () => s.destroy()); s.on("close", () => up.destroy()); q.pipe(up);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try { return await probe(`http://127.0.0.1:${(front.address() as AddressInfo).port}${at.pathname}`, double, { network, deadlineMs: 1500 }); }
  finally { front.closeAllConnections(); front.close(); await ex.close(); await double.close(); }
}
const header = (edit: (d: any) => unknown): Change => (code, headers) => {
  if (code !== 200 || !headers["payment-response"]) return {};
  const d = JSON.parse(Buffer.from(headers["payment-response"], "base64").toString());
  return { headers: { ...headers, "payment-response": Buffer.from(JSON.stringify(edit(d))).toString("base64") } };
};

test("R10 fails a header that names another settlement or none, and passes the one that names this payment's", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET] as Network[]) {
    const other = of("R10", await behind(network, header((d) => ({ ...d, transaction: `0x${"ab".repeat(32)}` }))));
    assert.equal(status(other), "fail", JSON.stringify(other.detail));
    assert.match(String((other.detail as any).error), /names a transaction that is not the settlement of the payment that was sent/);
    for (const edit of [(d: any) => ({ ...d, transaction: "" }), ({ transaction: _t, ...d }: any) => d, (d: any) => ({ ...d, transaction: 7 })]) {
      const none = of("R10", await behind(network, header(edit)));
      assert.equal(status(none), "fail", JSON.stringify(none.detail));
      assert.match(String((none.detail as any).error), /names no transaction/);
    }
    assert.equal(status(of("R10", await behind(network, () => ({})))), "pass", network);
  }
  // an EVM transaction hash is one whatever its letters' case
  const upper = await behind(BASE_SEPOLIA, header((d) => ({ ...d, transaction: d.transaction.toUpperCase().replace("0X", "0x") })));
  assert.equal(status(of("R10", upper)), "pass");
});

test("an answer that says 'not charged' after a /settle nobody could read is warned of, and fails nothing", async () => {
  const lie: Change = (code) => (code === 200 ? {} : { body: JSON.stringify({ error: "Settlement failed. You were not charged." }) });
  const told = await behind(BASE_SEPOLIA, lie);
  for (const id of ["R3", "R4", "R5", "R6", "R7"]) assert.equal(status(of(id, told)), "pass", id);
  assert.deepEqual(warningsOf(told).map((w) => w.check), ["R3", "R4", "R5", "R6", "R7"].filter((id) => (of(id, told).detail as any).status !== 0));
  assert.match(warningsOf(told)[0].warning, /says that the buyer was not charged, and nobody can know that here/);
  assert.deepEqual(warningsOf(await behind(BASE_SEPOLIA, () => ({}))), [], "the stock package's own answers claim nothing");
});

test("which words claim it, and which do not", () => {
  for (const t of ["You were not charged.", "you have NOT been charged", "Nothing was charged", "nobody was charged", "No money was taken",
    "no payment was taken", "you haven't been charged", "Your card wasn't charged; try again", '{"charged":false}', '{"charged": false, "retry": true}',
    "no funds were moved", "Your wallet was not debited", "You will not be charged.", "You were not charged for this request.", "We did not charge you.",
    "We haven't charged your wallet", "Your payment was not taken.", "The payment wasn't collected", "No USDC left your wallet", '{"was_charged":false}',
    '{"isCharged":false}', "you are not being charged", "Nothing was taken from your wallet", "you haven't been billed, please pay again"]) assert.equal(saysNotCharged(t), true, t);
  for (const t of ["", "Settlement failed", "You may not have been charged", "We do not know whether you were charged", "It is not known if nothing was charged",
    "you will not be charged twice", "you were not charged again", '{"charged":true}', '{"charged":null}', "You might have been charged: do not pay again",
    "This route is not free of charge", "Payment required", "You are never charged more than once.", "You are not charged for retries.",
    "You're not charged for sending the same payment again.", "We will not charge you twice", "Free tier: you are not charged for GET /health",
    "Nothing was taken from the queue", "No payment was made to this address before", "Payments are not billed separately",
    "You will not be charged until the payment is final"]) assert.equal(saysNotCharged(t), false, t);
});
