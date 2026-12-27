// The hosted server is the one of ours that strangers reach: a caller that hangs up in the middle of a request ends that request and nothing else.
// Each way in is cut off for real, with half a body, by an end and by a reset, without a paid tier and with one.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import net, { type AddressInfo } from "node:net";
import { after, test } from "node:test";
import { startDouble } from "x402-conformance-svm";
import { handler, setPaidTier } from "../src/http.js";
import { createPaidTier, paidConfigFromEnv } from "../src/paid.js";

const NETWORK = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const double = await startDouble(0), server = createServer(handler);
await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
const port = (server.address() as AddressInfo).port;
after(async () => { setPaidTier(null); server.closeAllConnections(); server.close(); await double.close(); });

const cut = (first: string, headers: string, reset: boolean) => new Promise<void>((ok, no) => {
  const s = net.connect(port, "127.0.0.1", () => {
    s.write(`${first} HTTP/1.1\r\nhost: x\r\ncontent-type: application/json\r\naccept: application/json, text/event-stream\r\n${headers}\r\n`
      + (first.startsWith("POST") ? "{\"half\":" : ""));
    setTimeout(() => { if (reset) s.resetAndDestroy(); else s.destroy(); ok(); }, 60);
  });
  s.once("error", no);
});

const hangUpEverywhere = async (paid: boolean) => {
  setPaidTier(paid ? await createPaidTier(paidConfigFromEnv({ X402_PAID_FACILITATOR: double.url, X402_PAID_NETWORKS: NETWORK,
    X402_PAID_PAY_TO_SVM: "11111111111111111111111111111112", X402_PAID_AMOUNT: "10000",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", X402_FREE_RUN_RECORD: "http://127.0.0.1:9/rows.json" })!) : null);
  const thrown: unknown[] = [], note = (e: unknown) => { thrown.push(e); };
  process.on("unhandledRejection", note);
  try {
    for (const reset of [false, true]) {
      for (const path of ["/mcp", "/token", "/register", "/full-run"]) await cut(`POST ${path}`, "content-length: 900\r\n", reset);
      await cut("GET /full-run?url=http://127.0.0.1:1/x", "payment-signature: e30=\r\n", reset);
      await cut("GET /check?url=http://127.0.0.1:1/x", "", reset);
    }
    await new Promise((ok) => setTimeout(ok, 400));
    assert.deepEqual(thrown.map(String), []);
    const health = await fetch(`http://127.0.0.1:${port}/healthz`);
    assert.equal(health.status, 200);
  } finally { process.off("unhandledRejection", note); }
};

test("a caller that hangs up in the middle leaves the hosted server standing", () => hangUpEverywhere(false));
test("a caller that hangs up in the middle leaves the hosted server with a paid tier standing", () => hangUpEverywhere(true));
