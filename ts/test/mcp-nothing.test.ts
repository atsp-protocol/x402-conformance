// XC-468: a call that names nothing. The seller's own arguments for something the tool doesn't have (mcp --paid --arguments-nothing, X3): a settlement for
// "not found" fails, an error without one passes; without the option nothing is sent for it and the run names the check as not tried.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { freePort } from "./ports.js";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { BASE_SEPOLIA, PAID_TOOL, startMcpServer, type McpFault } from "../example/mcp-server.js";

/** The command itself against the example tool, whose payment service is the command's own stand-in on `port`. */
async function run(fault: McpFault, more: string[]) {
  const port = await freePort(), out = join(mkdtempSync(join(tmpdir(), "x402-nothing-")), "r.json");
  const { startDouble } = await import("../src/double.js");
  const first = await startDouble(port), s = await startMcpServer(`http://127.0.0.1:${port}`, fault, BASE_SEPOLIA);
  await first.close();      // the tool has read /supported; the port is the command's now
  try {
    const rc = await new Promise<number>((ok) => execFile(process.execPath, [new URL("../src/cli.js", import.meta.url).pathname, "mcp", "--url", s.url, "--tool", PAID_TOOL,
      "--paid", "--port", String(port), "--out", out, ...more], { timeout: 120_000 }, (e) => ok(e ? Number((e as any).code ?? 1) : 0)));
    return { rc, doc: JSON.parse(readFileSync(out, "utf8")), executed: s.executed };
  } finally { await s.close(); }
}
const NOTHING = ["--arguments-nothing", '{"city":"nowhere"}'];
const x3 = (doc: any) => doc.checks.filter((c: any) => c.id === "X3" || String(c.check).startsWith("X3"));

test("a call that names nothing is not charged", async () => {
  const sound = await run("", NOTHING);
  assert.deepEqual([sound.rc, x3(sound.doc).map((c: any) => c.status)], [0, ["pass"]], JSON.stringify(x3(sound.doc)));
  const takes = await run("charges_for_nothing", NOTHING);
  assert.deepEqual([takes.rc, x3(takes.doc).map((c: any) => c.status)], [1, ["fail"]], JSON.stringify(x3(takes.doc)));
  assert.match(JSON.stringify(x3(takes.doc)), /the buyer paid for nothing/);
  assert.ok(!sound.doc.not_tested.join("\n").includes("--arguments-nothing"), "asked, so nothing is said to be left");
});

test("without the seller's arguments the case is not tried and says so", async () => {
  // the same tool that charges for nothing: it is not found out, and the run says that nobody asked
  const quiet = await run("charges_for_nothing", []);
  assert.deepEqual(x3(quiet.doc), []);
  assert.match(quiet.doc.not_tested.join("\n"), /Whether a call that your tool has no answer for is charged \(X3\): nothing was sent for it\. .*--arguments-nothing/);
  assert.ok(!JSON.stringify(quiet.doc.checks).includes("nowhere"), "the arguments are never guessed");
});
