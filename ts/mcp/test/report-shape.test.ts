// XC-447: every member a report has stands in the outputSchema of the tools that answer with one. The official client refuses the whole
// answer for one member too many, so an agent would hear of an error where the suite had a result.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { makeReport } from "x402-conformance-svm";
import { createServer as mcpServer } from "../src/server.js";
import { reportOutput } from "../src/tools.js";

const KINDS = ["resource-402", "resource-server", "facilitator-supported", "self-test", "client"] as const;

test("each member of each kind of report is one the tools declare", () => {
  for (const kind of KINDS) {
    const r = makeReport(kind, "http://127.0.0.1:1/paid", [{ check: "R1 x", pass: false, detail: {} }], "mcp", "an error of this test");
    assert.deepEqual(Object.keys(r).filter((k) => !(k in reportOutput)), [], kind);
  }
});

test("the official client takes the answer of each tool that gives a report", async () => {
  const shop = createServer((_q, r) => { r.writeHead(402, { "content-type": "application/json" }).end("{}"); });
  await new Promise<void>((go) => shop.listen(0, "127.0.0.1", go));
  const [a, b] = InMemoryTransport.createLinkedPair(), server = mcpServer(), client = new Client({ name: "t", version: "0" });
  await Promise.all([server.connect(a), client.connect(b)]);
  try {
    await client.listTools();   // from here on the client holds each answer against the tool's outputSchema
    const url = `http://127.0.0.1:${(shop.address() as AddressInfo).port}/paid`;
    for (const [name, args] of [["x402_check_payment_required", { url }], ["x402_demo", { fault: "serve_on_any_settle" }]] as const) {
      const got: any = await client.callTool({ name, arguments: args });
      assert.ok(!got.isError, `${name}: ${JSON.stringify(got.content).slice(0, 300)}`);
      assert.equal(got.structuredContent.verdict, "fail", name);
      assert.ok(got.structuredContent.not_tested.length > 0 && got.structuredContent.exit_code_note, name);
    }
  } finally { await client.close(); await server.close(); shop.closeAllConnections(); shop.close(); }
});
