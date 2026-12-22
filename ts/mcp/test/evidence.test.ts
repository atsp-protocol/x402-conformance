// XC-387: the check tool and the hosted check carry the evidence object, and the hosted process keeps neither the address
// it was asked for nor the result it gave. Loopback only.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { checkPaymentRequiredTool } from "../src/tools.js";

const MEMBERS = ["suite_version", "source_commit", "catalogue_schema", "catalogue_sha256", "checks", "target", "run_as", "os",
  "runtime", "options", "run_at", "log_file", "log_sha256"];
const servers: Server[] = [];
after(() => { for (const s of servers) { s.closeAllConnections(); s.close(); } });

const named = (site: string) => site.replace("127.0.0.1", "seller.example");

/** A paid route. Under /odd/<word> its offer names <word> as its network, which a check repeats in its result. */
async function seller(): Promise<string> {
  const s = createServer((q, r) => {
    const odd = (q.url ?? "").match(/^\/odd\/(\w+)/)?.[1];
    const pr = { x402Version: 2, error: "payment required",
      resource: { url: `http://${q.headers.host}${q.url}`, description: "d", mimeType: "application/json" },
      accepts: [{ scheme: "exact", network: odd ? `n${odd}` : "eip155:84532", amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
    r.writeHead(402, { "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(pr)).toString("base64"), "content-type": "application/json" });
    r.end("{}");
  });
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}

test("the check tool returns the evidence object with every member", async () => {
  delete process.env.X402CONF_RUN_AS;
  const url = `${await seller()}/paid`;
  const { data } = await checkPaymentRequiredTool.run({ url } as any, "mcp") as { data: any };
  assert.deepEqual(Object.keys(data.evidence), MEMBERS);
  assert.deepEqual([data.evidence.run_as, data.evidence.target], ["mcp", url]);
  assert.ok(data.evidence.checks.includes("P1"));
  // no log is written here, and a checkout with uncommitted changes has no commit to name; nothing else may be empty
  const empty = MEMBERS.filter((m) => data.evidence[m] === null || data.evidence[m] === "");
  assert.deepEqual(empty.filter((m) => m !== "source_commit"), ["log_file", "log_sha256"]);
});

/** The hosted server in a process of its own, with the guard installed, so its requests go out as they do in the hosted
 * service. The seller has a name; that it resolves to a public address, which is this machine, is all the test makes up. */
async function hosted(cwd: string) {
  const code = `const { handler, installGuard, nodeSend, pinnedLookup, setResolveForTests, setSendForTests } = await import(${JSON.stringify(new URL("../src/http.js", import.meta.url).href)});
    installGuard();
    setResolveForTests(async () => ["203.0.113.7"]);
    setSendForTests((url, init) => nodeSend(url, { ...init, lookup: pinnedLookup("127.0.0.1") }));
    const s = (await import("node:http")).createServer(handler);
    s.listen(0, "127.0.0.1", () => console.log("port " + s.address().port));`;
  const p = spawn(process.execPath, ["--heapsnapshot-signal=SIGUSR2", "--input-type=module", "-e", code],
    { cwd, stdio: ["ignore", "pipe", "pipe"] });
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

test("the hosted check names its way of running as hosted", async () => {
  const dir = mkdtempSync(join(tmpdir(), "x402-hosted-"));
  const site = named(await seller());
  const h = await hosted(dir);
  try {
    const rep = await check(h.base, `${site}/paid`);
    assert.deepEqual([rep.via, rep.evidence.run_as], ["http", "hosted"]);
    assert.deepEqual(Object.keys(rep.evidence), MEMBERS);
  } finally { h.p.kill("SIGKILL"); rmSync(dir, { recursive: true, force: true }); }
});

test("the hosted check keeps neither the address nor the result after it answers", async () => {
  const dir = mkdtempSync(join(tmpdir(), "x402-hosted-"));
  const site = named(await seller());
  const h = await hosted(dir);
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
  try {
    const word = `w${randomBytes(12).toString("hex")}`;
    const rep = await check(h.base, `${site}/odd/${word}`);
    assert.ok(JSON.stringify(rep.results).includes(`n${word}`) && rep.target.includes(`/odd/${word}`), "the report holds both");
    for (let i = 0; i < 30; i++) await check(h.base, `${site}/another${i}`);   // buffers that are used again are used again
    const text = await memory();
    assert.ok(text.includes("X402CONF_RUN_AS") || text.includes("x402-conformance.check-catalog/2"), "the snapshot is this process's");
    assert.equal(text.split(word).length - 1, 0, "the address or the result is still held");
    assert.ok(!h.said().includes(word), "nothing of it is logged");
    assert.deepEqual(readdirSync(dir).filter((n) => !n.endsWith(".heapsnapshot")), [], "nothing is written");
  } finally { h.p.kill("SIGKILL"); rmSync(dir, { recursive: true, force: true }); }
});
