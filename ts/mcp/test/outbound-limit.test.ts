// XC-317: the hosted outbound client reads at most MAX_OUTBOUND_BODY of an answer; past it the connection is closed
// and the check that sent the request is not graded, never passed.
import assert from "node:assert/strict";
import { createServer, type Server, type ServerResponse } from "node:http";
import { createServer as createTcp, type AddressInfo } from "node:net";
import { after, before, describe, test } from "node:test";
import { HOSTED_TOOLS, MAX_OUTBOUND_BODY, OutboundTooLarge, nodeSend, setResolveForTests, setSendForTests }
  from "../src/http.js";

const CAP = MAX_OUTBOUND_BODY;
let server: Server;
let base = "";
let closed = 0;

// Routes: /big answers CAP + 1 bytes at once; /chunked answers in 64 KiB chunks past the cap; /endless never stops;
// /small answers 1000 bytes; /paid answers 402 with a body over the cap.
function route(path: string, res: ServerResponse): void {
  res.on("close", () => { closed++; });
  if (path === "/big") { res.writeHead(200, { "content-type": "text/plain" }); res.end(Buffer.alloc(CAP + 1, 97)); return; }
  if (path === "/small") { res.writeHead(200, { "content-type": "text/plain" }); res.end(Buffer.alloc(1000, 98)); return; }
  if (path === "/chunked" || path === "/endless" || path === "/paid") {
    res.writeHead(path === "/paid" ? 402 : 200, { "content-type": "application/json" });
    const chunk = Buffer.alloc(64 * 1024, 99);
    let sent = 0;
    const limit = path === "/chunked" ? CAP * 2 : Infinity;
    const pump = (): void => {
      while (sent < limit) {
        sent += chunk.length;
        if (!res.write(chunk)) { res.once("drain", pump); return; }
      }
      res.end();
    };
    res.on("close", () => { sent = limit; });
    pump();
    return;
  }
  res.writeHead(404).end();
}

before(async () => {
  server = createServer((req, res) => route(new URL(req.url ?? "/", "http://x").pathname, res));
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
after(() => { server.closeAllConnections(); server.close(); });

describe("the outbound body cap (XC-317)", () => {
  test("an outbound answer larger than the cap aborts the connection and is never graded a pass", async () => {
    const before = closed;
    await assert.rejects(nodeSend(new URL(`${base}/big`), {}), (e: unknown) => e instanceof OutboundTooLarge);
    await new Promise((r) => setTimeout(r, 100));
    assert.ok(closed > before, "the connection was closed");
  });

  test("a chunked answer that passes the cap mid-stream is cut at the cap", async () => {
    await assert.rejects(nodeSend(new URL(`${base}/chunked`), {}), (e: unknown) => e instanceof OutboundTooLarge);
  });

  test("an answer that streams without end is cut at the cap", async () => {
    const started = Date.now();
    await assert.rejects(nodeSend(new URL(`${base}/endless`), {}), (e: unknown) => e instanceof OutboundTooLarge);
    assert.ok(Date.now() - started < 10_000, "the endless stream ended at the cap, not at a timeout");
  });

  test("an answer under the cap is read whole", async () => {
    const res = await nodeSend(new URL(`${base}/small`), {});
    assert.equal(res.status, 200);
    assert.equal((await res.arrayBuffer()).byteLength, 1000);
  });

  test("the report names the cap and the reason when the cap is hit", async () => {
    // The hosted check tool, through the guard: a public-looking host resolves, and the send goes to the loopback
    // server's oversized 402.
    setResolveForTests(async () => ["93.184.216.34"]);
    setSendForTests((url, init) => nodeSend(new URL(`${base}/paid${url.search}`), init));
    try {
      const { installGuard } = await import("../src/http.js");
      const realFetch = globalThis.fetch;
      installGuard();
      try {
        const tool = HOSTED_TOOLS.find((t) => t.name === "x402_check_payment_required");
        assert.ok(tool, "the hosted check tool");
        const out: any = await (tool as any).run({ url: "https://paid.example/route" }, "mcp");
        const report = out.data ?? JSON.parse(out.text.slice(out.text.indexOf("{")));
        const p1 = report.results.find((r: any) => r.check.startsWith("P1"));
        assert.equal(p1.pass, false, "never a pass");
        const detail = JSON.stringify(p1.detail);
        assert.match(detail, new RegExp(String(CAP)), "the report names the cap");
        assert.match(detail, /not graded/, "and the reason");
      } finally { globalThis.fetch = realFetch; }
    } finally {
      setResolveForTests(async () => []);
    }
  });
});

test("a TLS handshake names a host by its name, and an address by nothing: never '[::1]'", async (t) => {
  for (const host of ["127.0.0.1", "[::1]", "localhost"]) {
    let said: (b: Buffer) => void;
    const heard = new Promise<Buffer>((ok) => { said = ok; });
    const tcp = createTcp((s) => { s.on("error", () => {}); s.once("data", (b) => { said(b); s.destroy(); }); });
    const at = host === "[::1]" ? "::1" : "127.0.0.1";
    if (!await new Promise((ok) => { tcp.once("error", () => ok(false)); tcp.listen(0, at, () => ok(true)); })) { t.diagnostic(`no ${at} here`); continue; }
    try {
      const lookup = (_h: string, o: any, cb: any) => (o?.all ? cb(null, [{ address: at, family: 4 }]) : cb(null, at, 4));
      nodeSend(new URL(`https://${host}:${(tcp.address() as AddressInfo).port}/`), { lookup }).catch(() => {});
      const hello = await heard;
      assert.equal(hello[0], 0x16, "a TLS handshake");
      assert.equal(hello.includes(host), host === "localhost", host);
    } finally { tcp.close(); }
  }
});
