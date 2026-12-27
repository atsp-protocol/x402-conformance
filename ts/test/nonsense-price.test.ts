// A price comes from the server under test, and it may be anything. What is no whole number grades nothing and ends no run: until 2.1.0 the
// checks that hold two prices against each other, and those of upto and batch-settlement, threw on it, and the run broke off.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { probeBinding } from "../src/binding.js";
import { probeBodyBinding } from "../src/body-binding.js";
import { startDouble } from "../src/double.js";
import { probeBatch, probeUpto, startSchemeDouble } from "../src/schemes.js";
import { probeItemBinding } from "../src/seller-told.js";

const SEPOLIA = "eip155:84532";
/** A shop that asks `price` for everything, by any method, and never serves. */
async function shop(scheme: string, price: unknown): Promise<{ base: string; paid: () => number; close(): Promise<void> }> {
  let paid = 0;
  const s = http.createServer(async (q, r) => {
    try { for await (const _ of q); } catch { return; }
    if (q.headers["payment-signature"]) paid++;
    const dear = /dear|premium/.test(q.url!) || q.method === "POST";
    const accepts = [{ scheme, network: SEPOLIA, amount: dear ? price : "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x789Df09f16803E86c01b6DF944eDB852504a1510",
      maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }];
    const required = { x402Version: 2, error: "payment required", resource: { url: `http://${q.headers.host}${q.url}`, description: "", mimeType: "application/json" }, accepts };
    r.writeHead(402, { "content-type": "application/json", "payment-required": Buffer.from(JSON.stringify(required)).toString("base64") }).end("{}");
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, paid: () => paid, close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
}
const NONSENSE = ["PLANTED", "1.5", "-1", "", null, 7, {}] as const;

test("a price that is no whole number ends no run where two prices are compared: R11, R11c, R11d, R11g and R11h", async () => {
  const double = await startDouble(0);
  try {
    for (const price of NONSENSE) {
      const s = await shop("exact", price);
      try {
        const got = [...await probeBinding({ cheap: `${s.base}/cheap`, expensive: `${s.base}/dear` }, double, SEPOLIA), ...await probeBinding({ byMethod: `${s.base}/item` }, double, SEPOLIA),
          ...await probeBinding({ byQuery: [`${s.base}/x?tier=basic`, `${s.base}/x?tier=premium`] }, double, SEPOLIA),
          ...await probeBodyBinding(`${s.base}/dear`, double, { network: SEPOLIA }),
          ...await probeItemBinding({ url: `${s.base}/cheap`, body: "{}" }, { url: `${s.base}/dear`, body: "{}" }, double, { network: SEPOLIA })];
        assert.deepEqual([...new Set(got.map((r) => r.check.split(" ")[0]))].sort(), ["R11", "R11c", "R11d", "R11h", "R11i"], JSON.stringify(got));
        assert.deepEqual(got.filter((r) => r.status !== (r.check.startsWith("R11i ") ? "not_applicable" : "unsupported")), [], `not graded, and no failure: ${JSON.stringify(price)}`);
        assert.ok(!JSON.stringify(got.filter((r) => !r.check.startsWith("R11h ")).map((r) => r.detail)).includes("PLANTED"));
      } finally { await s.close(); }
    }
  } finally { await double.close(); }
});
test("two sound prices that are the same stay a failure where two different ones were promised", async () => {
  const double = await startDouble(0), s = await shop("exact", "1000");
  try {
    const got = [...await probeBinding({ cheap: `${s.base}/cheap`, expensive: `${s.base}/dear` }, double, SEPOLIA), ...await probeBinding({ byMethod: `${s.base}/item` }, double, SEPOLIA),
      ...await probeBinding({ byQuery: [`${s.base}/x?tier=basic`, `${s.base}/x?tier=premium`] }, double, SEPOLIA), ...await probeBodyBinding(`${s.base}/dear`, double, { network: SEPOLIA })];
    const graded = got.filter((r) => !r.check.startsWith("R11i "));
    assert.ok(graded.length >= 4 && graded.every((r) => r.status === "fail"), JSON.stringify(got));
  } finally { await s.close(); await double.close(); }
});
test("a price that is no whole number ends no run of upto and batch-settlement, and nothing is paid for it", async () => {
  for (const [scheme, probe, ids] of [["upto", probeUpto, ["U1", "U2", "U4"]], ["batch-settlement", probeBatch, ["B1", "B2", "B3", "B4"]]] as [string, any, string[]][]) for (const price of NONSENSE) {
    const double = await startSchemeDouble(0), s = await shop(scheme, price);
    try {
      const got = await probe(`${s.base}/dear`, double, { network: SEPOLIA });
      for (const id of ids) {
        const r = got.find((x: any) => x.check.startsWith(`${id} `));
        assert.equal(r?.status, "unsupported", `${scheme} ${JSON.stringify(price)}: ${JSON.stringify(r)}`);
      }
      assert.equal(s.paid(), 0, "no payment was sent");
      assert.ok(!JSON.stringify(got.filter((x: any) => ids.includes(x.check.split(" ")[0])).map((x: any) => x.detail.reason)).includes("PLANTED"));
    } finally { await s.close(); await double.close(); }
  }
});
