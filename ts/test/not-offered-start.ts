// What `probe --start` runs in not-offered.test.ts: the model server, and with NOT_OFFERED=identifier a front before it that takes the
// payment-identifier declaration out of every 402: a sound shop that does not offer that optional extension.
import "./test-pay-to.js";
import http from "node:http";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { startHardenedServer } from "../example/hardened-server.js";
import { behind } from "../src/upstream.js";

const { X402_FACILITATOR_URL, PORT, NOT_OFFERED } = process.env as Record<string, string>;
if (NOT_OFFERED !== "identifier") {
  await startHardenedServer(X402_FACILITATOR_URL, "eip155:84532", Number(PORT));
} else {
  const shop = await startHardenedServer(X402_FACILITATOR_URL, "eip155:84532", 0), target = new URL(shop.url);
  http.createServer(async (rq, rs) => {
    const parts: Buffer[] = [];
    try { for await (const c of rq) parts.push(c as Buffer); } catch { return; }
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && !["host", "connection", "content-length"].includes(k)) headers[k] = v;
    let r: Response;
    try {
      r = await fetch(behind(rq.url, target), { method: rq.method, headers, redirect: "manual",
        body: rq.method === "GET" || rq.method === "HEAD" ? undefined : Buffer.concat(parts) });
    } catch { rs.writeHead(502); return void rs.end(); }
    const out: Record<string, string> = {};
    r.headers.forEach((v, k) => { if (!["content-length", "transfer-encoding", "connection"].includes(k)) out[k] = v; });
    if (out["payment-required"]) {
      const pr = decodePaymentRequiredHeader(out["payment-required"]) as { extensions?: Record<string, unknown> };
      if (pr.extensions) { delete pr.extensions["payment-identifier"]; if (Object.keys(pr.extensions).length === 0) delete pr.extensions; }
      out["payment-required"] = encodePaymentRequiredHeader(pr as never);
    }
    const body = Buffer.from(await r.arrayBuffer().catch(() => new ArrayBuffer(0)));
    rs.writeHead(r.status, out);
    rs.end(rq.method === "HEAD" ? undefined : body);
  }).listen(Number(PORT), "127.0.0.1");
}
