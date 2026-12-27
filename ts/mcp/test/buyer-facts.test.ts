// XC-407: the check tool and the hosted check answer with buyer_facts, send nothing more for it, keep nothing of it, and only the
// service at the project's own public address says "hosted". Loopback only.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { isOurs, OUR_HOST } from "../src/http.js";
import { checkPaymentRequiredTool } from "../src/tools.js";

const OURS = `https://${OUR_HOST}`;
const PAYEE = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const servers: Server[] = [];
after(() => { for (const s of servers) { s.closeAllConnections(); s.close(); } });
const named = (site: string) => site.replace("127.0.0.1", "seller.example");

/** A paid route; under /to/<40 hex digits> its offer pays that address. `seen` has every request that reached it. */
async function seller(): Promise<{ site: string; seen: string[] }> {
  const seen: string[] = [];
  const s = createServer((q, r) => {
    seen.push(`${q.method} ${q.url}`);
    const to = /^\/to\/([0-9a-f]{40})/.exec(q.url ?? "")?.[1];
    const pr = { x402Version: 2, error: "payment required", resource: { url: `http://${q.headers.host}${q.url}`, description: "d", mimeType: "application/json" },
      accepts: [{ scheme: "exact", network: "eip155:84532", amount: "1000", asset: USDC, payTo: to ? `0x${to}` : PAYEE, maxTimeoutSeconds: 60,
        extra: { name: "USDC", version: "2" } }] };
    r.writeHead(402, { "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(pr)).toString("base64"), "content-type": "application/json" }).end("{}");
  });
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { site: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, seen };
}
const NOT = "not_tested";
const block = (reported_by: string, payTo = PAYEE) => ({ reported_by,
  offers: [{ scheme: "exact", network: "eip155:84532", asset: USDC, amount: "1000", payTo }],
  repeated_payment: { state: NOT, by_check: { R2: NOT, R20b: NOT, R35: NOT } }, failed_call: { state: NOT, by_check: { R36: NOT, R33: NOT, R15: NOT } } });

/** The hosted server in a process of its own, with the guard installed, so its requests go out as they do in the hosted
 * service. The seller has a name; that it resolves to a public address, which is this machine, is all the test makes up. */
async function hosted(cwd: string, publicBase?: string, coordinator?: string) {
  const code = `const { handler, installGuard, nodeSend, pinnedLookup, setResolveForTests, setSendForTests } = await import(${JSON.stringify(new URL("../src/http.js", import.meta.url).href)});
    installGuard();
    setResolveForTests(async () => ["203.0.113.7"]);
    setSendForTests((url, init) => nodeSend(url, { ...init, lookup: pinnedLookup("127.0.0.1") }));
    const s = (await import("node:http")).createServer(handler);
    s.listen(0, "127.0.0.1", () => console.log("port " + s.address().port));`;
  const p = spawn(process.execPath, ["--heapsnapshot-signal=SIGUSR2", "--input-type=module", "-e", code],
    { cwd, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, X402_PAID_PUBLIC_BASE: publicBase, X402_COORDINATOR_URL: coordinator } });
  let said = "";
  p.stderr.on("data", (d) => { said += d; });
  const base = await new Promise<string>((ok, no) => {
    p.stdout.on("data", (d) => { said += d; const m = said.match(/port (\d+)/); if (m) ok(`http://127.0.0.1:${m[1]}`); });
    p.on("exit", () => no(new Error(`the server ended: ${said}`)));
  });
  return { p, base, said: () => said };
}
const check = async (base: string, url: string): Promise<any> => {
  const r = await fetch(`${base}/check?url=${encodeURIComponent(url)}`, { headers: { connection: "close" } });
  assert.equal(r.status, 200);
  return r.json();
};


async function withHosted<T>(base: string | undefined, use: (h: Awaited<ReturnType<typeof hosted>>, dir: string) => Promise<T>, coordinator?: string): Promise<T> {
  const dir = mkdtempSync(join(tmpdir(), "x402-facts-"));
  const h = await hosted(dir, base, coordinator);
  try { return await use(h, dir); } finally { h.p.kill("SIGKILL"); rmSync(dir, { recursive: true, force: true }); }
}

test("the check tool and the hosted check give the block with the report", async () => {
  const { site } = await seller();
  const { data, text } = await checkPaymentRequiredTool.run({ url: `${site}/paid` } as any, "mcp") as { data: any; text: string };
  assert.deepEqual(data.buyer_facts, block("self_reported"));
  assert.ok(text.includes('"buyer_facts"'), "the text a model reads has it too");
  assert.ok("buyer_facts" in checkPaymentRequiredTool.output, "the tool's output schema names it");
  await withHosted(OURS, async (h) => assert.deepEqual((await check(h.base, `${named(site)}/paid`)).buyer_facts, block("hosted")));
});

test("the block sends no request more", async () => {
  const { site, seen } = await seller();
  await checkPaymentRequiredTool.run({ url: `${site}/paid` } as any, "mcp");
  await withHosted(OURS, (h) => check(h.base, `${named(site)}/paid`));
  assert.deepEqual(seen, ["GET /paid", "GET /paid"], "one unpaid GET for each check, as before");
});

test("the hosted check keeps neither the address nor the block after it answers", { timeout: 180_000 }, async () => {
  const { site } = await seller(), to = randomBytes(20).toString("hex");
  await withHosted(OURS, async (h, dir) => {
    /** Everything the process holds in memory, as V8 writes it down. */
    const memory = async (): Promise<string> => {
      const before = readdirSync(dir).length;
      h.p.kill("SIGUSR2");
      for (let last = -1, i = 0; i < 240; i++) {
        await new Promise((ok) => setTimeout(ok, 250));
        const f = readdirSync(dir).filter((n) => n.endsWith(".heapsnapshot")).sort();
        if (f.length <= before) continue;
        const text = readFileSync(join(dir, f[f.length - 1]), "utf8");
        if (text.length === last && text.trimEnd().endsWith("}")) return text;
        last = text.length;
      }
      throw new Error("no heap snapshot came");
    };
    const rep = await check(h.base, `${named(site)}/to/${to}`);
    assert.deepEqual(rep.buyer_facts, block("hosted", `0x${to}`), "the answer holds both");
    for (let i = 0; i < 30; i++) await check(h.base, `${named(site)}/another${i}`);   // buffers that are used again are used again
    const text = await memory();
    assert.ok(text.includes("X402CONF_RUN_AS") || text.includes("x402-conformance.check-catalog/2"), "the snapshot is this process's");
    assert.equal(text.split(to).length - 1, 0, "the address or the block is still held");
    assert.ok(!h.said().includes(to), "nothing of it is logged");
    assert.deepEqual(readdirSync(dir).filter((n) => !n.endsWith(".heapsnapshot")), [], "nothing is written");
  });
});

test("the hosted check says hosted and the same tool run locally says self_reported", async () => {
  const { site } = await seller();
  const by = (base?: string, coordinator?: string) => withHosted(base, async (h) => (await check(h.base, `${named(site)}/paid`)).buyer_facts.reported_by, coordinator);
  assert.equal(await by(OURS), "hosted");
  assert.equal(await by(undefined, `${OURS}/coordinator`), "hosted", "our own service with its paid tier off");
  assert.equal(await by(undefined, "https://mcp.somebody-else.example/coordinator"), "self_reported");
  assert.equal(await by("https://mcp.somebody-else.example"), "self_reported", "a copy that somebody else runs");
  assert.equal(await by(undefined), "self_reported", "a copy without an address");
  const { data } = await checkPaymentRequiredTool.run({ url: `${site}/paid` } as any, "mcp") as { data: any };
  assert.equal(data.buyer_facts.reported_by, "self_reported");
  for (const base of ["", "x", `http://${OUR_HOST}`, `https://${OUR_HOST}.evil.example`, `https://${OUR_HOST}:8443`, `https://user@evil.example/${OUR_HOST}`]) assert.equal(isOurs(base), false, base);
  assert.equal(isOurs(`${OURS}/`), true);
});
