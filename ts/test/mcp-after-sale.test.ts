// R44 for a paid MCP tool, with the seller's word that its goods are private. On loopback, behind the double.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { type McpFault, PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { probeMcpAfterSale, R44 } from "../src/after-sale.js";
import { startDouble } from "../src/double.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", AS_PAID = "the whole payment as the chain shows it";
type Front = (call: any, session: string, on: () => Promise<any>) => Promise<any>;
/** What a front answers in the tool's place when it is no result: a status, and a JSON-RPC error if it has one. */
class Plain { constructor(readonly status: number, readonly error?: object) {} }
/** `sessions`: the status a front gives to the second initialize, the stranger's. */
async function run(fault: McpFault, network = EVM, front?: Front, sessions = 200) {
  let started = 0;
  const d = await startDouble(0), tool = await startMcpServer(d.url, fault, network);
  const s = http.createServer(async (rq, rs) => {   // hands each message on; `front` may answer a call in the tool's place
    let sent = "";
    try { for await (const c of rq) sent += c; } catch { return; }
    const session = String(rq.headers["mcp-session-id"] ?? ""), msg = JSON.parse(sent);
    if (msg.method === "initialize" && ++started > 1 && sessions !== 200) return void rs.writeHead(sessions).end("one session alone");
    const got = await fetch(tool.url, { method: "POST", headers: { "content-type": "application/json", ...(session ? { "mcp-session-id": session } : {}) }, body: sent });
    const text = await got.text(), id = got.headers.get("mcp-session-id"), on = async () => JSON.parse(text).result;
    const said = msg.method === "tools/call" && front ? await front(msg.params, session, on) : null;
    if (said instanceof Plain) return void rs.writeHead(said.status, { "content-type": "application/json" }).end(said.error ? JSON.stringify({ jsonrpc: "2.0", id: msg.id, error: said.error }) : "");
    const body = said ? JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: said }) : text;
    rs.writeHead(got.status, { "content-type": "application/json", ...(id ? { "mcp-session-id": id } : {}) }).end(body);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  try {
    const url = front ? `http://127.0.0.1:${(s.address() as AddressInfo).port}/mcp` : tool.url;
    const rs = await probeMcpAfterSale({ url, tool: PAID_TOOL, arguments: { city: "Bern" } }, d, { network, timeoutMs: 3_000 });
    assert.deepEqual(rs.map((r) => [r.check, r.severity]), [[R44, "warning"]]);
    assert.equal(d.refusesAll, undefined, "the double is left as it was found");
    return { r: rs[0] as any, said: JSON.stringify(rs, null, 1) };
  } finally { s.closeAllConnections(); s.close(); await tool.close(); await d.close(); }
}

test("R44 control: a paid tool with private goods that asks for the buyer's own id refuses the stranger, and the buyer still gets the stored result", async () => {
  const { r, said } = await run("private_goods");
  assert.equal(r.status, "pass", said);
  assert.deepEqual(r.detail.tries, [{ stranger: AS_PAID, served: false, status: 200, id_left_out: true, arguments_left_out: true }], said);
  assert.deepEqual(r.detail.the_buyer_again, { served: true, stored_answer: true }, said);
});
test("R44 catches a paid tool with private goods that gives the stored result to the signature that paid", async () => {
  const { r, said } = await run("knows_by_signature");
  assert.equal(r.status, "fail", said);
  assert.match(r.detail.error, /the goods are private by your word, and a stranger got them with the whole payment as the chain shows it/);
});
test("R44: a paid tool that gives no result twice, and one that knows its buyer by the session, pass", async () => {
  const never = await run("");
  assert.equal(never.r.status, "pass", never.said);
  assert.deepEqual(never.r.detail.the_buyer_again, { served: false, stored_answer: false }, "told, and not graded");
  let owner = "";
  const bySession = await run("knows_by_signature", EVM, async (call, session, on) => {
    if (!call._meta) return on();
    owner ||= session;
    return session === owner ? on() : { isError: true, content: [{ type: "text", text: "another session bought that" }] };
  });
  assert.equal(bySession.r.status, "pass", bySession.said);
});
test("R44: a tool that keeps results by its arguments too, and holds them from who doesn't know those, passes", async () => {
  const { r, said } = await run("knows_by_signature", EVM, async (call, _s, on) => (call._meta && call.arguments?.city !== "Bern" ? { isError: true, content: [{ type: "text", text: "city is missing" }] } : on()));
  assert.equal(r.status, "pass", said);
});
test("R44: a result with other words for the stranger is told and is no failure; silence is no pass", async () => {
  let paid = 0;
  const other = await run("knows_by_signature", EVM, async (call, _s, on) => (call._meta && ++paid === 2 ? { content: [{ type: "text", text: "you find our prices at the front door" }] } : on()));
  assert.equal(other.r.status, "pass", other.said);
  assert.deepEqual(other.r.detail.other_answer_to, [AS_PAID]);
  paid = 0;
  const mute = await run("knows_by_signature", EVM, (call, _s, on) => (call._meta && ++paid === 2 ? new Promise(() => {}) : on()));
  assert.equal(mute.r.status, "unsupported", mute.said);
});
/** The second paid call is the stranger's: what the tool answers him. */
const him = (answer: Plain): Front => { let paid = 0; return async (call, _s, on) => (call._meta && ++paid === 2 ? answer : on()); };
test("R44 of a paid tool: a stranger whose session is refused has asked nobody, and that is no pass", async () => {
  const asIs: Front = (_c, _s, on) => on();
  for (const status of [503, 429, 400]) {
    const { r, said } = await run("knows_by_signature", EVM, asIs, status);   // the fault is there, and this run can't see it
    assert.equal(r.status, "unsupported", said);
    assert.match(r.detail.reason, new RegExp(`session was refused with HTTP ${status}`));
    assert.equal(r.detail.the_buyer_again, undefined);
  }
  assert.equal((await run("knows_by_signature", EVM, asIs)).r.status, "fail", "with a session of his own the same tool is caught");
});
test("R44 of a paid tool: a 5xx to the stranger's call, or a word that he comes too often, is no refusal; a no is one", async () => {
  for (const answer of [new Plain(503), new Plain(500, { code: -32000, message: "broken" }), new Plain(200, { code: -32603, message: "internal error" }), new Plain(429), new Plain(408), new Plain(425), new Plain(404), new Plain(202)]) {
    const { r, said } = await run("knows_by_signature", EVM, him(answer));
    assert.equal(r.status, "unsupported", said);
    assert.match(r.detail.reason, new RegExp(`HTTP ${answer.status} `));
    assert.equal(r.detail.tries[0].status, answer.status);
  }
  for (const answer of [new Plain(402), new Plain(403), new Plain(200, { code: -32000, message: "not yours" })]) {
    const { r, said } = await run("knows_by_signature", EVM, him(answer));
    assert.equal(r.status, "pass", said);
  }
});
test("R44 of a paid tool: when its payment service said no to the stranger's payment, a 500 behind it is a refusal told badly", async () => {
  const { r, said } = await run("buyers_price", EVM, him(new Plain(500)));   // this build keeps no record of a sale: it asks again
  assert.equal(r.status, "pass", said);
  assert.equal(r.detail.tries[0].status, 500);
});
test("R44 of a paid tool: not applicable on Solana, not graded where the sale did not go through", async () => {
  assert.equal((await run("private_goods", SVM)).r.status, "not_applicable");
  const none = await run("private_goods", EVM, async (call, _s, on) => (call._meta ? { isError: true, content: [{ type: "text", text: "closed" }] } : on()));
  assert.equal(none.r.status, "unsupported", none.said);
});
test("mcp --paid asks R44 of a tool with --private-goods alone", async () => {
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "mcp", ...args],
    { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const [port] = await freePorts(1), first = await startDouble(port), tool = await startMcpServer(`http://127.0.0.1:${port}`, "knows_by_signature", EVM);
  await first.close();   // the tool has read what its payment service supports; the port is the command's now
  try {
    const args = ["--url", tool.url, "--tool", PAID_TOOL, "--port", String(port), "--paid"];
    const rows = async (more: string[]) => JSON.parse((await cli([...args, ...more])).out).results.filter((r: any) => r.check === R44).map((r: any) => [r.status, r.severity]);
    assert.deepEqual(await rows([]), [], "without the word nothing of it is sent");
    assert.deepEqual(await rows(["--private-goods"]), [["fail", "warning"]]);
    const unpaid = await cli(["--url", tool.url, "--tool", PAID_TOOL, "--private-goods"]);
    assert.deepEqual([unpaid.code, /--private-goods goes with/.test(unpaid.err)], [2, true]);
  } finally { await tool.close(); }
});
