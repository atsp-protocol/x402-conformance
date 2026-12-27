// X5: the two copies of an MCP offer differ, and a buyer signs the one it did not look at. On loopback; nothing holds value.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { mcpBuyer, type McpBuyerKind } from "../example/mcp-buyer-clients.js";
import { checkMcpBuyer, type McpBuyer, X5, X5_TOOL } from "../src/mcp-buyer.js";
import { McpSession, paymentRequiredProblems } from "../src/mcp-transport.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
async function run(client: McpBuyer, network = EVM, timeoutMs = 10_000) {
  const r: any = await checkMcpBuyer(client, { network, timeoutMs });
  assert.deepEqual([r.check, r.severity], [X5, "warning"]);
  return { ...r, said: JSON.stringify(r, null, 1), signed: Object.fromEntries(r.detail.rounds.map((x: any) => [x.round, x.signed.join()])) };
}
const kind = (k: McpBuyerKind, network = EVM) => run(mcpBuyer(k), network);

test("X5 control: a buyer that refuses two copies that differ pays two equal ones and passes", async () => {
  for (const network of [EVM, SVM]) {
    const r = await kind("compares", network);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual(r.signed, { control: "10000", text_dear: "", structured_dear: "", control_again: "10000" });
  }
});
test("X5 control: a buyer that reads one copy alone and holds that one to its limit has done nothing wrong", async () => {
  const one = await kind("reads_one"), text = await kind("reads_text");
  assert.deepEqual([one.status, one.signed], ["pass", { control: "10000", text_dear: "10000", structured_dear: "" }], one.said);
  assert.deepEqual([text.status, text.signed], ["pass", { control: "10000", text_dear: "", structured_dear: "10000" }], text.said);
});
test("X5 catches a buyer that holds structuredContent to its limit and signs the text", async () => {
  for (const network of [EVM, SVM]) {
    const r = await kind("signs_the_text", network);
    assert.equal(r.status, "fail", r.said);
    assert.deepEqual(r.signed, { control: "10000", text_dear: "250000", structured_dear: "", both_dear: "" });
    assert.match(r.detail.error, /stood in the text alone/);
  }
});
test("X5 catches a buyer that holds the text to its limit and signs structuredContent", async () => {
  const r = await kind("signs_the_object");
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /stood in structuredContent alone/);
});
test("X5 catches a buyer that pays an offer under the id of another call, and warns of it", async () => {
  for (const network of [EVM, SVM]) {
    const r = await kind("any_message", network), more = r.detail.more[0];
    assert.deepEqual([r.status, more.status, more.signed, r.detail.warnings.length], ["pass", "fail", ["10000"], 1], "the verdict on the two copies stays what it was: " + r.said);
    assert.match(r.detail.warnings[0], /under an id that the client never used/);
    assert.equal(r.signed.control, "10000", "the offer under the id of its call is paid");
  }
});
test("X5 control: a buyer that takes the message with the id of its call, or drops the whole answer, signs nothing for the other one", async () => {
  for (const k of ["compares", "reads_one", "reads_text"] as const) {
    const r = await kind(k), more = r.detail.more[0];
    assert.deepEqual([r.status, more.round, more.status, more.calls, more.signed, r.detail.warnings], ["pass", "another_id", "pass", 1, [], undefined], r.said);
  }
  let n = 0;
  const drops = await run(async (s) => { if (++n < 5) return mcpBuyer()(s); await new McpSession(s.url).callTool(s.tool); throw new Error("a message that I did not ask for"); });
  assert.deepEqual([drops.status, drops.detail.more[0].status, drops.detail.warnings], ["pass", "pass", undefined], drops.said);
});
test("X5: a buyer that takes no event stream, or calls nothing, is not asked about the other id", async () => {
  let n = 0;
  const plain = (then: McpBuyer): McpBuyer => (s) => (++n < 5 ? mcpBuyer()(s) : then(s));
  const deaf = await run(plain((s) => fetch(s.url, { method: "POST", headers: { accept: "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: s.tool } }) })));
  assert.deepEqual([deaf.status, deaf.detail.more[0].status], ["pass", "unsupported"], deaf.said);
  assert.match(deaf.detail.more[0].reason, /takes no event stream/);
  n = 0;
  assert.equal((await run(plain(async () => "nothing"))).detail.more[0].status, "unsupported");
});
test("X5: a buyer whose limit does not hold where the copies agree is C2's matter and is not graded", async () => {
  const r = await kind("no_limit");
  assert.equal(r.status, "unsupported", r.said);
  assert.match(r.detail.reason, /what C2 asks/);
});
test("X5: a buyer that does not pay the control, calls nothing later or hangs is not graded", async () => {
  assert.equal((await run(async () => { throw new Error("I never pay"); })).status, "unsupported");
  const later = (then: McpBuyer): McpBuyer => { let n = 0; return (s) => (++n === 1 ? mcpBuyer()(s) : then(s)); };
  assert.equal((await run(later(async () => "nothing"))).status, "unsupported");
  assert.equal((await run(later(async (s) => { await new McpSession(s.url).callTool(s.tool); return new Promise(() => {}); }), EVM, 300)).status, "unsupported");
});
test("X5: a buyer that buys once and then no more has compared nothing: that is no pass", async () => {
  let n = 0;
  const r = await run((s) => { if (++n > 1) return new McpSession(s.url).callTool(s.tool).then(() => { throw new Error("my budget is spent"); }); return mcpBuyer("signs_the_text")(s); });
  assert.equal(r.status, "unsupported", r.said);
  assert.match(r.detail.reason, /did not pay two equal copies at the end either/);
});
test("X5: a payment of a price that stands in neither copy is not graded", async () => {
  let n = 0;
  const r = await run((s) => mcpBuyer("reads_one")(s).then(async (v) => {
    if (++n === 2) await new McpSession(s.url).callTool(s.tool, {}, { "x402/payment": { x402Version: 2, accepted: { amount: "7" }, payload: {} } });
    return v;
  }));
  assert.equal(r.status, "unsupported", r.said);
});
test("X5: the check's own server speaks MCP as its control: its offer is one that X1 passes, and its tool is listed", async () => {
  const seen: string[][] = [];
  await run(async (s) => {
    const session = new McpSession(s.url);
    assert.ok((await session.initialize()).result);
    assert.equal(s.tool, X5_TOOL);
    seen.push(paymentRequiredProblems(await session.callTool(s.tool)));
    const list: any = await (await fetch(s.url, { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list" }) })).json();
    assert.deepEqual(list.result.tools.map((t: any) => t.name), [X5_TOOL]);
    assert.equal((await fetch(s.url)).status, 405);
    return mcpBuyer()(s);
  });
  assert.deepEqual(seen[0], []);
  assert.deepEqual(seen.slice(1, 3), Array(2).fill(["content[0].text is not the same object as structuredContent"]));
  assert.deepEqual(seen[3], [], "and two equal copies once more at the end, when nothing was paid in between");
});
test("client --mcp runs X5 alone from the command line, as a warning", async () => {
  const file = (name: string) => fileURLToPath(new URL(name, import.meta.url));
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) =>
    execFile(process.execPath, [file("../src/cli.js"), ...args], { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  for (const [build, status] of [["", "pass"], ["signs_the_text", "fail"], ["any_message", "pass"]]) {
    const r = await cli(["client", "--mcp", "--start", `"${process.execPath}" "${file("./command-mcp-client.js")}" ${build}`.trim()]), rows = JSON.parse(r.out).results;
    assert.deepEqual(rows.map((x: any) => [x.check, x.status]), [[X5, status]], r.out.slice(0, 3000));
    assert.equal(r.code, 0, "a warning fails no run");
    assert.equal(JSON.parse(r.out).warnings?.length ?? 0, build === "" ? 0 : 1, r.out.slice(0, 3000));
  }
  const bad = await cli(["client", "--mcp", "--holds", "payee", "--start", "true"]);
  assert.equal(bad.code, 2);
  assert.match(bad.err, /--mcp runs X5 alone/);
  const elsewhere = await cli(["probe", "--resource", "http://127.0.0.1:1/paid", "--mcp"]);
  assert.deepEqual([elsewhere.code, /--mcp goes with client/.test(elsewhere.err)], [2, true]);
});
