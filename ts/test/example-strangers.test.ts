// What anybody may send to the example servers: a payment header that can't be read, and one payment to two replicas at the same moment.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { startRecordServer } from "../example/record-server.js";
import { newReplicaStore, startReplicaServer } from "../example/replica-server.js";

const b64 = (x: unknown) => Buffer.from(JSON.stringify(x)).toString("base64");
async function pay(url: string): Promise<string> {
  const required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required")!);
  const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA);
  return encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
}
const ask = (url: string, h: string) => fetch(url, { headers: { "PAYMENT-SIGNATURE": h }, signal: AbortSignal.timeout(5_000) });

test("a payment header that can't be read gets a 402, and the record example goes on selling", async () => {
  const double = await startDouble(0), shop = await startRecordServer(double.url);
  try {
    for (const h of ["x", b64(null), b64({}), b64({ x402Version: 2, payload: null })]) assert.equal((await ask(shop.url, h)).status, 402, h);
    assert.equal(double.successes.length, 0);
    assert.equal((await ask(shop.url, await pay(shop.url))).status, 200);
  } finally { await shop.close(); await double.close(); }
});

test("one payment without an identifier, sent to two replicas with one store at the same moment, is settled once", async () => {
  const double = await startDouble(0), store = newReplicaStore(), opts = { network: BASE_SEPOLIA, store } as const;
  const a = await startReplicaServer(double.url, opts), b = await startReplicaServer(double.url, opts);
  try {
    double.settleDelayMs = 150;
    const h = await pay(a.url), before = double.calls.filter((c) => c.path === "/settle").length;
    const said = (await Promise.all([ask(a.url, h), ask(b.url, h)])).map((r) => r.status).sort();
    assert.deepEqual([said, double.calls.filter((c) => c.path === "/settle").length - before], [[200, 409], 1]);
  } finally { await a.close(); await b.close(); await double.close(); }
});
