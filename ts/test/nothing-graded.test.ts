// XC-461: a run that graded nothing ends with 2 and says why. A program reads the exit code first, and 0 told it that all was well.
// The servers of this test are on 127.0.0.1.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, before, test } from "node:test";

const CLI = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src", "cli.js");
const offer = (network: string) => Buffer.from(JSON.stringify({ x402Version: 2, error: "", resource: { url: "http://127.0.0.1/" },
  accepts: [{ scheme: "exact", network, amount: "10000", asset: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    maxTimeoutSeconds: 60, extra: { name: "USD Coin", version: "2" } }] })).toString("base64");
let base = "";
const server = http.createServer((q, r) => {
  q.resume();
  const say = (code: number, headers: Record<string, string> = {}, body = "{}") => { r.writeHead(code, { "content-type": "application/json", ...headers }); r.end(q.method === "HEAD" ? undefined : body); };
  const at = (q.url ?? "").split("?")[0];
  if (at === "/404") return say(404);
  if (at === "/405") return say(405, { allow: "POST" });
  if (at === "/main") return say(402, { "payment-required": offer("eip155:8453") });      // a main network alone: the probe grades nothing there
  if (at === "/test") return say(402, { "payment-required": offer("eip155:84532") });
  if (at === "/503") return say(503);
  say(404);
});
before(async () => { await new Promise<void>((go) => server.listen(0, "127.0.0.1", go)); base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`; });
after(() => { server.closeAllConnections(); server.close(); });
const run = (args: string[]) => new Promise<{ code: number; doc: any; err: string }>((done) => {
  execFile(process.execPath, [CLI, ...args], { timeout: 100_000, maxBuffer: 1 << 26 }, (e, out, err) => {
    let doc: any = null;
    try { doc = JSON.parse(out.slice(out.indexOf("{"))); } catch { doc = null; }
    done({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, doc, err });
  });
});
/** Each command that grades something, with an address that leaves it nothing to grade; or why no such case can be made for it. */
const TABLE: [string, ((b: string) => string[]) | string][] = [
  ["resource", (b) => ["resource", "--url", `${b}/404`]],
  ["resource", (b) => ["resource", "--url", `${b}/405`]],
  ["live", (b) => ["live", "--url", `${b}/404`]],
  ["probe", (b) => ["probe", "--port", "0", "--resource", `${b}/main`]],
  ["upto", (b) => ["upto", "--port", "0", "--resource", `${b}/404`]],
  ["batch", (b) => ["batch", "--port", "0", "--resource", `${b}/404`]],
  ["siwx", (b) => ["siwx", "--port", "0", "--resource", `${b}/404`]],
  ["client", "a buyer's program that asks nothing is GRADED, and fails C1; one that can't be run ends with 2 by the command's own line"],
  ["mcp", "an address that is no MCP server is GRADED, and fails X1"],
];
const COMMANDS = ["resource", "live", "probe", "client", "mcp", "upto", "batch", "siwx"];

test("each command that graded nothing ends with 2, says why and has written its report", async () => {
  const said = new Map<string, string>();
  assert.deepEqual([...new Set(TABLE.map(([name]) => name))].sort(), [...COMMANDS].sort(), "every command that grades something stands in the table");
  for (const [name, args] of TABLE) {
    if (typeof args === "string") { assert.match(args, /GRADED/, `${name} says why no such case can be made`); continue; }
    const r = await run(args(base));
    assert.equal(r.code, 2, `${name} ${args(base).at(-1)}: ${r.err.slice(-300)}`);
    assert.match(r.err, /NOTHING WAS GRADED \(exit 2\): \S/, name);
    assert.equal(r.doc?.verdict, "not_graded", `${name}: the report is written all the same`);
    said.set(`${name} ${args(base).at(-1)!.replace(base, "")}`, r.err.split("NOTHING WAS GRADED (exit 2): ")[1]?.split("\n")[0] ?? "");
  }
  // the line says the first thing a RESULT itself says, and never 'no check ran' where one did
  for (const [where, why] of said) assert.doesNotMatch(why, /^no check ran$|^no result says why$/, where);
  assert.match(said.get("resource /405")!, /not a paid route at this time/, "P1 ran, and says so in its warning");
  assert.match(said.get("probe /main")!, /offers no exact payment on a network the probe can grade.*Offer .* on a test build of the route/,
    "a shop on a main network alone: the row's own note, with what to do");
  assert.doesNotMatch(said.get("probe /main")!, /the address answered 402, and no check applies/);
});

test("one graded check keeps the exit code of today", async () => {
  const r = await run(["resource", "--url", `${base}/test`]);
  assert.equal(r.code, 0, r.err.slice(-300));
  assert.doesNotMatch(r.err, /NOTHING WAS GRADED/);
  assert.equal(r.doc.verdict, "pass");
});

test("a failure goes first, then 3 where it was asked for, then 2", async () => {
  const failed = await run(["resource", "--url", `${base}/503`]);
  assert.equal(failed.code, 1, "a failed check");
  const asked = await run(["probe", "--port", "0", "--resource", `${base}/main`, "--fail-on-unsupported"]);
  assert.equal(asked.code, 3, "unsupported, and the flag was given");
  assert.doesNotMatch(asked.err, /NOTHING WAS GRADED/);
  // the two that have no case in the table: what is said of them there is what happens
  const idle = await run(["client", "--start", `printf '{"value":"x"}\\n'`]);
  assert.equal(idle.code, 1, "a buyer's program that asks nothing is graded and fails");
  assert.equal(idle.doc?.verdict, "fail");
  const none = await run(["mcp", "--url", `${base}/404`, "--tool", "report"]);
  assert.equal(none.code, 1, "an address that is no MCP server is graded and fails");
});
