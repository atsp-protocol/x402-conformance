// XC-375: the hosted check's answer carries the way from this run to the project's own CI. Loopback only.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { LINKS } from "x402-conformance-svm";
import { handleCheck } from "../src/check-http.js";
import { checkPaymentRequiredTool } from "../src/tools.js";

test("the answer of the hosted check carries the pointer to the ci-file command in its links", async () => {
  const seller = createServer((_q, r) => { r.writeHead(402, { "content-type": "application/json" }).end("{}"); });
  const front = createServer((q, r) => void handleCheck(q, r));   // GET /check, as the hosted process answers it
  for (const s of [seller, front]) await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const at = (s: typeof seller) => `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  try {
    const url = `${at(seller)}/paid`, res = await fetch(`${at(front)}/check?url=${encodeURIComponent(url)}`);
    assert.equal(res.status, 200);
    const tool = (await checkPaymentRequiredTool.run({ url }, "http")).data;
    for (const report of [await res.json(), tool] as { links: Record<string, string> }[]) {
      assert.equal(report.links.ci_file, LINKS.ci_file);
      assert.match(report.links.ci_file, /\/docs\/USING\.md#from-a-run-to-your-own-ci$/);
    }
  } finally { for (const s of [seller, front]) { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); } }
});
