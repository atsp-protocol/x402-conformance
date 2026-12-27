// A caller that hangs up in the middle of its request ends that request and nothing else. Reading a request whose sender is gone throws
// ("aborted", ECONNRESET), and in a handler that nobody waits for that ended the whole program: our stand-in of the payment service took the
// suite with it, without a report, when a shop died while it asked. Each server runs as a program of its own here and is cut off for real.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import net from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkClientHandles402 } from "../src/client-status.js";
import { startDouble } from "../src/double.js";
import { checkMcpBuyer } from "../src/mcp-buyer.js";
import { startPostServer } from "../example/post-server.js";
import "./test-pay-to.js";

const PATHS: Record<string, string> = { "double": "/verify", "schemes": "/verify", "after-sale-server": "/report", "discovery-server": "/a2a", "mcp-server": "/mcp",
  "order-server": "/order", "stream-server": "/report", "the stories' payment service": "/verify" };
const NAMES = ["double", "chain-double", "schemes", "mock-server", "after-sale-server", "chain-server", "delivery-server", "discovery-server", "gap-server",
  "hardened-server", "mcp-server", "order-server", "post-front", "post-server", "proxy-front", "stream-server", "wallet-server",
  "the stories' payment service", "the stories' chain"];

/** Half a POST, and then nothing: the caller is gone. */
const cut = (url: string) => new Promise<void>((ok, no) => {
  const u = new URL(url), s = net.connect(Number(u.port), u.hostname, () => {
    s.write(`POST ${u.pathname} HTTP/1.1\r\nhost: ${u.host}\r\ncontent-type: application/json\r\ncontent-length: 900\r\n\r\n{"half":`);
    setTimeout(() => { s.destroy(); ok(); }, 60);
  });
  s.once("error", no);
});

for (const name of NAMES) test(`${name}: a caller that hangs up in the middle ends its request and not the program`, async () => {
  const p = spawn(process.execPath, [fileURLToPath(new URL("./cut-off-start.js", import.meta.url)), name], { stdio: ["ignore", "pipe", "pipe"] });
  let out = "", err = "", ended: number | string | null = null;
  p.stderr.on("data", (d) => { err += d; });
  const gone = new Promise<void>((ok) => p.once("exit", (code, signal) => { ended = code ?? signal; ok(); }));
  try {
    await Promise.race([gone, new Promise<void>((ok) => p.stdout.on("data", (d) => { out += d; if (out.includes("\n")) ok(); }))]);
    const origin = out.trim();
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/, out + err);
    await cut(`${origin}${PATHS[name] ?? "/paid"}`);
    await Promise.race([gone, new Promise((ok) => setTimeout(ok, 300))]);
    assert.equal(ended, null, `the program ended with it: ${err.slice(-600)}`);
    // Whatever it says: it still answers. The chain knows no question but one of JSON-RPC.
    const ask = name.endsWith("chain") ? { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "eth_chainId", params: [] }) } : {};
    await (await fetch(`${origin}/supported`, { ...ask, signal: AbortSignal.timeout(5000) })).arrayBuffer();
    assert.equal(ended, null, err.slice(-600));
  } finally { p.kill("SIGKILL"); await gone; }
});

test("a client of the user's own that hangs up in the middle leaves the checks of clients standing", async () => {
  const double = await startDouble(), shop = await startPostServer(double.url);
  try {
    const said = await checkClientHandles402(async (url) => { await cut(url); await new Promise((ok) => setTimeout(ok, 300)); throw new Error("the client gave up"); }, shop.url, double, { timeoutMs: 5000 });
    assert.ok(said);
    const buyer = await checkMcpBuyer(async ({ url }) => { await cut(url); await new Promise((ok) => setTimeout(ok, 300)); throw new Error("the client gave up"); }, { timeoutMs: 5000 });
    assert.ok(buyer.check);
  } finally { await shop.close(); await double.close(); }
});

test("no program of ours reads a request without a thought for a caller that hangs up", () => {
  const root = fileURLToPath(new URL("../../../", import.meta.url)), bare: string[] = [];
  let reads = 0;
  // These stand in a try, or behind a catch, that is further up than the line itself.
  const FURTHER_UP: Record<string, string> = { "ts/src/retry.ts": "upstreamFailed(rs, e", "ts/src/client-status.ts": "upstreamFailed(rs, e", "ts/example/hardened-server.ts": "} catch",
    "ts/mcp/src/http.ts": ".catch((e: unknown) =>", "ts/mcp/src/oauth.ts": "try { f = await readForm(req); } catch", "ts/test/money-stories.ts": "handler(q, r).catch(", "ts/test/fix-text-shops.ts": "handler(q, r).catch(" };
  for (const dir of ["ts/src", "ts/example", "ts/test", "ts/mcp/src", "ts/mcp/test", "testbed/lib", "testbed/sellers", "testbed/tools", "testbed/facilitators",
    "deploy/cloudflare/mcp-container/src", "deploy/cloudflare/mcp-container/test"]) {
    for (const name of readdirSync(root + dir).filter((n) => /\.(ts|mjs)$/.test(n))) {
      const file = `${dir}/${name}`, text = readFileSync(root + file, "utf8");
      text.split("\n").forEach((line, i) => {
        const at = line.search(/for await \((?:const|let) \w+ of (?:rq|q|req|request)\)/);
        if (at < 0) return;
        reads++;
        if (/try \{[^}]*$/.test(line.slice(0, at))) return;
        if (!(FURTHER_UP[file] && text.includes(FURTHER_UP[file]))) bare.push(`${file}:${i + 1}: ${line.trim().slice(0, 120)}`);
      });
    }
  }
  assert.ok(reads > 60, String(reads));
  assert.deepEqual(bare, [], "write: try { for await (...) ...; } catch { return; }");
});
