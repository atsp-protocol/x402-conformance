// XC-470: what a run of `mcp` says of itself: its own kind, whether it paid, and every request it sent.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { freePort } from "./ports.js";
import { BASE_SEPOLIA, PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { startDouble } from "../src/double.js";

async function run(paid: boolean) {
  const port = await freePort(), dir = mkdtempSync(join(tmpdir(), "x402-mcp-report-")), log = join(dir, "requests.jsonl");
  const first = await startDouble(port), s = await startMcpServer(`http://127.0.0.1:${port}`, "", BASE_SEPOLIA);
  await first.close();      // the tool has read /supported; the port is the command's now
  try {
    await new Promise<void>((ok) => execFile(process.execPath, [new URL("../src/cli.js", import.meta.url).pathname, "mcp", "--url", s.url, "--tool", PAID_TOOL,
      "--log", log, "--out", join(dir, "r.json"), "--min-interval", "0", ...(paid ? ["--paid", "--port", String(port)] : [])], { timeout: 120_000 }, () => ok()));
    const text = readFileSync(log, "utf8");
    return { doc: JSON.parse(readFileSync(join(dir, "r.json"), "utf8")), text, sent: text.trim().split("\n").slice(1).map((l) => JSON.parse(l)) };
  } finally { await s.close(); }
}

test("a paid MCP run says so, and its paid calls are in the evidence", async () => {
  const [paid, unpaid] = await Promise.all([run(true), run(false)]);
  assert.deepEqual([paid.doc.kind, paid.doc.mode, paid.doc.verdict], ["mcp-tool", "mcp-paid", "pass"], JSON.stringify(paid.doc).slice(0, 900));
  assert.deepEqual([unpaid.doc.kind, unpaid.doc.mode], ["mcp-tool", "mcp-unpaid"]);
  for (const r of [paid, unpaid]) {
    const e = r.doc.provenance.run;
    assert.equal(e.log_sha256, createHash("sha256").update(r.text).digest("hex"), "the report names this very log");
    assert.equal(e.options.tool, PAID_TOOL);
  }
  assert.equal(paid.doc.provenance.run.options.paid, true);
  assert.ok(unpaid.sent.length > 0 && paid.sent.length > unpaid.sent.length + 8, `${unpaid.sent.length} unpaid, ${paid.sent.length} with the paid calls`);
  assert.doesNotMatch(paid.text, /"signature"\s*:\s*\\?"0x[0-9a-f]{100}/i, "no signature is written");
});

test("a tool's server that reads a variable of its own is started with the stand-in's address in it", async () => {
  const port = await freePort(), own = await freePort(), dir = mkdtempSync(join(tmpdir(), "x402-mcp-own-")), file = join(dir, "tool.mjs"), out = join(dir, "r.json");
  writeFileSync(file, `import { startMcpServer } from ${JSON.stringify(new URL("../example/mcp-server.js", import.meta.url).href)};
delete process.env.X402_FACILITATOR_URL;
await startMcpServer(process.env.MY_PAYMENT_SERVICE, "", ${JSON.stringify(BASE_SEPOLIA)}, ${port});`);
  await new Promise<void>((ok) => execFile(process.execPath, [new URL("../src/cli.js", import.meta.url).pathname, "mcp", "--url", `http://127.0.0.1:${port}/mcp`, "--tool", PAID_TOOL,
    "--paid", "--port", String(own), "--start", `node ${file}`, "--facilitator-env", "MY_PAYMENT_SERVICE", "--out", out], { timeout: 120_000 }, () => ok()));
  assert.equal(JSON.parse(readFileSync(out, "utf8")).verdict, "pass");
});
