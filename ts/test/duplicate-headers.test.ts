// R31: duplicate or conflicting PAYMENT-SIGNATURE headers are refused before any settlement.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { startDouble, BASE_SEPOLIA } from "../src/double.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";

async function run(fault: GapFault) {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, fault, BASE_SEPOLIA);
  try { return { r: (await probeDuplicateHeaders(srv.url, double, { network: BASE_SEPOLIA }))[0], double }; }
  finally { await srv.close(); await double.close(); }
}
test("R31 control: a server that refuses duplicate payment headers with a structured 400 passes", async () => {
  const { r } = await run("");
  assert.equal(r.pass, true, JSON.stringify(r, null, 1));
});
test("R31 catches a server that accepts a conflicting duplicate PAYMENT-SIGNATURE header", async () => {
  const { r } = await run("accept_conflicting");
  assert.equal(r.pass, false, JSON.stringify(r, null, 1));
  assert.match(String((r.detail as any).error), /called \/settle|served content/);
});
test("R31 gate: a URL that is not a paid route is unsupported and settles nothing", async () => {
  const double = await startDouble(0);
  const srv = await startGapServer(double.url, "", BASE_SEPOLIA);
  try {
    const r = (await probeDuplicateHeaders(`${srv.base}/missing`, double, { network: BASE_SEPOLIA }))[0];
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.equal(double.calls.filter((c) => c.path === "/settle").length, 0);
  } finally { await srv.close(); await double.close(); }
});
test("R31 records duplicate identical values and rejects them", async () => {
  const { r } = await run("");
  const d = r.detail as any;
  assert.ok(d.cases.identical_valid, JSON.stringify(d));
  assert.equal(d.cases.identical_valid.status, 400);
});
test("R31 passes a refusal whose error stands behind a long text, and fails a server that breaks its answer off", async () => {
  for (const broken of [false, true]) {
    const double = await startDouble(0), srv = await startGapServer(double.url, "", BASE_SEPOLIA);
    const front = http.createServer(async (q, r) => {
      if (q.headers["payment-signature"] === undefined) {
        const a = await fetch(srv.url);
        r.writeHead(a.status, { "payment-required": a.headers.get("payment-required")!, "content-type": "application/json" });
        return void r.end(await a.text());
      }
      r.writeHead(400, { "content-type": "application/json" });
      if (broken) { r.write('{"error":'); return void setTimeout(() => r.destroy(), 20); }
      r.end(JSON.stringify({ help: "how to pay here: ".repeat(60), error: "two payment headers" }));
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const [r] = await probeDuplicateHeaders(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double, { network: BASE_SEPOLIA, timeoutMs: 3000 });
      assert.equal(r.status, broken ? "fail" : "pass", JSON.stringify(r).slice(0, 600));
      for (const c of Object.values((r.detail as any).cases) as any[]) assert.ok(c.body.length <= 400, "the result quotes the beginning alone");
    } finally { front.closeAllConnections(); front.close(); await srv.close(); await double.close(); }
  }
});
