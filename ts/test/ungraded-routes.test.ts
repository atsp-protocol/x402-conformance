// XC-489: a check that could grade nothing says so. A sound shop on a main network alone is no failure of these three.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { encodePaymentRequiredHeader } from "@x402/core/http";
import { probeAbort } from "../src/abort.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { startDouble } from "../src/double.js";

/** A shop that asks for 10000 units of a token on `network`; with "" it has no paid route at all. */
async function shop(network: string): Promise<{ url: string; close(): void }> {
  const s = http.createServer((q, r) => {
    if (!network) return void r.writeHead(404).end();
    const url = `http://${q.headers.host}${q.url}`;
    r.writeHead(402, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required", resource: { url, description: "a page", mimeType: "text/plain" },
      accepts: [{ scheme: "exact", network, amount: "10000", asset: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", payTo: "0x789Df09f16803E86c01b6DF944eDB852504a1510", maxTimeoutSeconds: 60,
        extra: { name: "USD Coin", version: "2" } }] } as any) }).end("{}");
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, close: () => { s.closeAllConnections(); s.close(); } };
}

test("R12, R13 and R23 grade nothing, and fail nothing, where a route has no offer that the probe can pay", async () => {
  const double = await startDouble(0), on = { network: "eip155:84532" };   // as the command asks, on its test network
  try {
    for (const network of ["eip155:8453", ""]) {
      const a = await shop(network), b = await shop(network);
      try {
        const got = [...await probeParallel(a.url, double, on), ...await probeReplicas(a.url, b.url, double, on), ...await probeAbort(a.url, double, on)];
        assert.deepEqual(got.map((r) => r.check.split(" ")[0]), ["R12", "R13", "R23"]);
        for (const r of got) {
          assert.equal(r.status, "unsupported", `${network || "no paid route"}: ${JSON.stringify(r)}`);
          assert.match(String((r.detail as any).reason), /did not answer 402 with an exact offer the probe can pay/);
        }
      } finally { a.close(); b.close(); }
    }
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0, "nothing was paid");
  } finally { await double.close(); }
});
