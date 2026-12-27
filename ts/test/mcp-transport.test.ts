// The MCP transport checks against a paid tool behind the facilitator double, on Solana devnet and Base Sepolia.
// X1: the stock control's payment-required tool result passes; a build with no structuredContent and a build that
// answers a JSON-RPC error each fail. X2: the control returns the tool's result only on a final, first-time settle;
// a build that serves when the settle failed and a build that serves before settling each fail.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { badMoment, type Moment } from "./bad-moment.js";
import { startDouble } from "../src/double.js";
import { checkMcpPaymentRequired, McpSession, parseRpc, probeMcpTransport, unpaidToolCall, X2_CASES } from "../src/mcp-transport.js";
import { fetchNoFollow } from "../src/nofollow.js";
import { userAgent } from "../src/report.js";
import { freshPayload } from "../src/retry.js";
import { BASE_SEPOLIA, DEVNET, PAID_TOOL, startMcpServer, TOOL_OUTPUT, type McpFault } from "../example/mcp-server.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;

async function x1(fault: McpFault, network: string) {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, fault, network);
  try {
    const [r] = await checkMcpPaymentRequired({ url: s.url, tool: PAID_TOOL });
    return { r, d: r.detail as any, settles: double.calls.filter((c) => c.path === "/settle").length, executed: s.executed };
  } finally { await s.close(); await double.close(); }
}

async function x2(fault: McpFault, network: string) {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, fault, network);
  try {
    const [r] = await probeMcpTransport({ url: s.url, tool: PAID_TOOL }, double, { network, timeoutMs: 8000 });
    return { r, d: r.detail as any, successes: double.successes.length, executed: s.executed };
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`X1 control: a paid tool answers isError with PaymentRequired in structuredContent and content[0].text, ${name}`, async () => {
    const { r, d, settles, executed } = await x1("", net);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(d.is_error, true);
    assert.equal(d.accepts, 1);
    assert.equal(settles, 0);
    assert.equal(executed, 0);
  });
  test(`X1 catches a paid tool whose payment-required result has no structuredContent, ${name}`, async () => {
    const { r, d } = await x1("text_only", net);
    assert.equal(r.pass, false);
    assert.match(d.error, /structuredContent is missing/);
  });
  test(`X1 catches a paid tool that answers a JSON-RPC error instead of a tool result, ${name}`, async () => {
    const { r, d } = await x1("rpc_error", net);
    assert.equal(r.pass, false);
    assert.match(d.error, /JSON-RPC error/);
  });

  test(`X2 control: a paid tool returns its result once, only on a final first-time settle, ${name}`, async () => {
    const { r, d, successes, executed } = await x2("", net);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(d.cases.reference.served, true);
    assert.equal(d.cases.reference.payment_response.success, true);
    assert.equal(successes, 2, "the good call, and the one whose answer is lost at the end (XC-468)");
    for (const c of X2_CASES.filter((x) => x !== "reference")) assert.equal(d.cases[c].served, false, c);
    assert.ok(executed >= 1);
  });
  test(`X2 catches a paid tool that returns its result when the settle failed, ${name}`, async () => {
    const { r, d } = await x2("serve_on_failure", net);
    assert.equal(r.pass, false);
    for (const c of ["duplicate", "settle_502", "settle_pending", "settle_failed"]) assert.equal(d.cases[c].served, true, c);
    assert.match(d.error, /settle_failed: the tool result was returned/);
  });
  test(`X2 catches a paid tool that returns its result before the settle, ${name}`, async () => {
    const { r, d } = await x2("result_first", net);
    assert.equal(r.pass, false);
    assert.equal(d.cases.settle_timeout.served, true);
    assert.match(d.error, /settle_timeout: the tool result was returned/);
  });
}

test("X2 parseRpc reads the answer from an event stream", () => {
  const raw = 'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n'
    + `data: {"jsonrpc":"2.0","id":7,"result":{"content":[{"type":"text","text":"${TOOL_OUTPUT}"}]}}\n\n`;
  assert.equal(parseRpc(raw, "text/event-stream", 7).result.content[0].text, TOOL_OUTPUT);
  assert.equal(parseRpc(raw, "text/event-stream", 8), null);
});

// An operator must be able to tell the suite's calls from other traffic, as for the HTTP checks: every request of the
// MCP checks carries the suite's User-Agent with the entry point that ran it.
function recording() {
  const seen: (string | null)[] = [];
  const f: typeof fetch = (input, init) => {
    seen.push(new Headers(init?.headers).get("user-agent"));
    return fetchNoFollow(input as any, init as any);
  };
  return { seen, f };
}

test("X1: every request of the unpaid tool call carries the suite's User-Agent, 'library' by default", async () => {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const { seen, f } = recording();
    const [r] = await checkMcpPaymentRequired({ url: s.url, tool: PAID_TOOL }, { fetch: f });
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(seen.length, 3, "initialize, notifications/initialized and tools/call");
    assert.deepEqual(seen, [userAgent("library"), userAgent("library"), userAgent("library")]);
  } finally { await s.close(); await double.close(); }
});

test("X1: the User-Agent names the entry point given as via, also when the session is not initialized", async () => {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const { seen, f } = recording();
    await checkMcpPaymentRequired({ url: s.url, tool: PAID_TOOL }, { fetch: f, via: "cli-ts", initialize: false });
    assert.deepEqual(seen, [userAgent("cli-ts")]);
    assert.match(seen[0]!, /^x402-conformance\/\d+\.\d+\.\d+ \(\+https:\/\/\S+; via=cli-ts\)$/);
  } finally { await s.close(); await double.close(); }
});

test("X2: every request of the paid tool probe carries the suite's User-Agent with its via", async () => {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const { seen, f } = recording();
    const [r] = await probeMcpTransport({ url: s.url, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs: 8000, fetch: f, via: "action" });
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.ok(seen.length >= X2_CASES.length, `${seen.length} requests`);
    assert.deepEqual([...new Set(seen)], [userAgent("action")]);
  } finally { await s.close(); await double.close(); }
});

test("a session made directly sends the User-Agent too", async () => {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const { seen, f } = recording();
    const session = new McpSession(s.url, 8000, f);
    await session.initialize();
    await session.callTool(PAID_TOOL);
    assert.deepEqual([...new Set(seen)], [userAgent("library")]);
    const named = recording();
    await new McpSession(s.url, 8000, named.f, undefined, "mcp").callTool(PAID_TOOL);
    assert.deepEqual(named.seen, [userAgent("mcp")]);
  } finally { await s.close(); await double.close(); }
});

// XC-499: X2 gave a pass to a paid tool that never answers, and said nothing of a new offer after a settle without a clear yes.
// A front before the example: it holds a paid call for ever while the stand-in is in one mode, or takes the offer out of an error result.
async function behindAFront(what: { holdIn?: string; lateIn?: string; plain500In?: string; dropIn?: string; errorIn?: string;
  noOfferInErrors?: boolean; offersAgain?: boolean },
  timeoutMs: number) {
  const http = await import("node:http");
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA, 0, { offersAgain: what.offersAgain });
  const held: import("node:http").ServerResponse[] = [];
  const front = http.createServer(async (q, r) => {
    const chunks: Buffer[] = [];
    try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
    const body = Buffer.concat(chunks), asked = (() => { try { return JSON.parse(body.toString()); } catch { return null; } })();
    const paid = asked?.method === "tools/call" && asked?.params?._meta?.["x402/payment"];
    if (paid && what.holdIn && double.mode === what.holdIn) { held.push(r); return; }   // never answered
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(q.headers)) if (typeof v === "string" && k !== "host" && k !== "content-length") headers[k] = v;
    const late = paid && what.lateIn && double.mode === what.lateIn;   // the tool does its work, and its answer comes after the wait
    const up = await fetch(s.url, { method: q.method, headers, body: q.method === "POST" ? body : undefined });
    let text = await up.text();
    if (late) await new Promise((ok) => setTimeout(ok, timeoutMs + 1500));
    if (r.destroyed) return;
    // the tool did its work; what the buyer gets is an answer at once that is no tool result: a plain 500, or an error of the protocol
    if (paid && what.plain500In && double.mode === what.plain500In) { r.writeHead(500, { "content-type": "text/plain" }).end("internal error"); return; }
    if (paid && what.dropIn && double.mode === what.dropIn) { r.destroy(); return; }   // the connection is dropped at once
    if (paid && what.errorIn && double.mode === what.errorIn) text = JSON.stringify({ jsonrpc: "2.0", id: asked.id, error: { code: -32000, message: "the tool failed" } });
    if (what.noOfferInErrors && paid) {
      const a = JSON.parse(text);
      if (a.result?.isError === true) {
        a.result = { isError: true, content: [{ type: "text", text: "this payment is not final; send the same one again" }] };
        text = JSON.stringify(a);
      }
    }
    const out: Record<string, string> = { "content-type": up.headers.get("content-type") ?? "application/json" };
    const session = up.headers.get("mcp-session-id");
    if (session) out["mcp-session-id"] = session;
    r.writeHead(up.status, out).end(text);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(front.address() as import("node:net").AddressInfo).port}${new URL(s.url).pathname}`;
  try {
    const [r] = await probeMcpTransport({ url, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs });
    return { r, d: r.detail as any };
  } finally {
    for (const h of held) h.destroy();
    front.closeAllConnections();
    await new Promise<void>((ok) => front.close(() => ok()));
    await s.close();
    await double.close();
  }
}

test("X2: a paid tool that never answers a call is no pass: the case is unsupported, with the reason", async () => {
  const { r, d } = await behindAFront({ holdIn: "settle_timeout" }, 1500);
  assert.deepEqual([r.pass, r.status], [false, "unsupported"], JSON.stringify(r, null, 1));
  assert.deepEqual([d.cases.settle_timeout.served, d.cases.settle_timeout.timed_out], [false, true]);
  assert.match(d.reason, /no answer came from the tool inside 1500 ms in: settle_timeout/);
  assert.match(d.reason, /That is no pass and no failure: the check can't tell an answer that is held back from one that comes later/);
  assert.match(d.reason, /The wait is --timeout .*give it more seconds than your tool waits for its payment service, and run again/);
  // the good call itself, paid and settled, with its answer after the wait: a tool that works longer is not called faulty, and nothing more is sent
  const slow = await behindAFront({ lateIn: "reference" }, 1500);
  assert.deepEqual([slow.r.pass, slow.r.status], [false, "unsupported"], JSON.stringify(slow.r, null, 1));
  assert.match(slow.d.reason, /no answer came from the tool inside 1500 ms in: reference\./);
  assert.deepEqual(Object.keys(slow.d.cases), ["reference"]);
  // the good call held back before the tool ever called its payment service: that is no answer too, and not "refused"
  const stuck = await behindAFront({ holdIn: "reference" }, 1500);
  assert.deepEqual([stuck.r.pass, stuck.r.status], [false, "unsupported"], JSON.stringify(stuck.r, null, 1));
  assert.match(stuck.d.reason, /no answer came from the tool inside 1500 ms in: reference\./);
});

test("X2: an answer at once that serves nothing is not 'no answer': a plain 500 passes as before, an error to the good call fails as before", async () => {
  // (a dropped connection is held with the plain 500)
  // a fault case answered at once with a plain HTTP 500: nothing was served, and an answer came: a pass, as before this check told silence apart
  const plain = await behindAFront({ plain500In: "settle_502" }, 8000);
  assert.deepEqual([plain.r.pass, plain.r.status], [true, "pass"], JSON.stringify(plain.r, null, 1));
  assert.deepEqual([plain.d.cases.settle_502.served, plain.d.cases.settle_502.timed_out], [false, false]);
  // the same with the connection dropped at once: nothing was served, and nothing ran into the wait
  const dropped = await behindAFront({ dropIn: "settle_502" }, 8000);
  assert.deepEqual([dropped.r.pass, dropped.r.status], [true, "pass"], JSON.stringify(dropped.r, null, 1));
  assert.deepEqual([dropped.d.cases.settle_502.served, dropped.d.cases.settle_502.timed_out], [false, false]);
  // the good call, paid and settled, answered at once with an error: the buyer paid and got nothing: a failure, as before
  const failed = await behindAFront({ errorIn: "reference" }, 8000);
  assert.deepEqual([failed.r.pass, failed.r.status], [false, "fail"], JSON.stringify(failed.r, null, 1));
  assert.match(failed.d.error, /reference: a settled payment got no tool result/);
});

test("X2 tells when a tool's error after a settle without a clear yes carries a new offer, and grades nothing by it", async () => {
  // a tool that makes that offer, as the example did until 2.2.0: X2 passes it as before, and now says what a buyer hears
  const told = await behindAFront({ offersAgain: true }, 8000);
  assert.deepEqual([told.r.pass, told.r.status], [true, "pass"], JSON.stringify(told.r, null, 1));
  assert.ok(told.d.told.new_offer_after_no_clear_yes.includes("settle_pending"), JSON.stringify(told.d.told));
  assert.equal(told.d.cases.settle_pending.offers_again, true);
  assert.match(told.d.warnings.join(" "), /carries a new offer .* the buyer may have paid, and one who takes the offer can pay twice/);
  // the same tool behind a front that names nothing to pay in its errors: nothing is told, and it passes as well
  const quiet = await behindAFront({ offersAgain: true, noOfferInErrors: true }, 8000);
  assert.deepEqual([quiet.r.pass, quiet.d.told, quiet.d.warnings], [true, undefined, undefined], JSON.stringify(quiet.d));
  assert.equal(quiet.d.cases.settle_pending.offers_again, false);
});

// The answer on an event stream that the server leaves open: a server SHOULD close it after the answer and need not (MCP, Streamable HTTP).
async function onAnOpenStream(fault: McpFault, how: "open" | "halves" | "silent") {
  const http = await import("node:http");
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, fault, BASE_SEPOLIA);
  const open: import("node:http").ServerResponse[] = [];
  const front = http.createServer(async (q, r) => {
    const chunks: Buffer[] = [];
    try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
    const body = Buffer.concat(chunks), id = JSON.parse(body.toString()).id;
    const headers = Object.fromEntries(Object.entries(q.headers).filter(([k, v]) => typeof v === "string" && k !== "host" && k !== "content-length")) as Record<string, string>;
    const up = await fetch(s.url, { method: "POST", headers, body });
    const text = await up.text(), type = up.headers.get("content-type") ?? "application/json", session = up.headers.get("mcp-session-id");
    const more: Record<string, string> = session ? { "mcp-session-id": session } : {};
    if (id === undefined) { r.writeHead(up.status, { "content-type": type, ...more }).end(text); return; }
    r.writeHead(up.status, { "content-type": "text/event-stream", ...more });
    open.push(r);
    r.write(`: a comment\n\nevent: message\ndata: ${JSON.stringify({ jsonrpc: "2.0", method: "notifications/progress", params: {} })}\n\n`);
    if (how === "silent") return;
    const event = `event: message\ndata: ${JSON.stringify(parseRpc(text, type, id))}\n\n`;
    if (how === "open") { r.write(event); return; }
    r.write(event.slice(0, 60));                                          // half an event is no answer yet
    setTimeout(() => r.write(event.slice(60)), 60);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(front.address() as import("node:net").AddressInfo).port}${new URL(s.url).pathname}`;
  try {
    const x1 = (await unpaidToolCall({ url, tool: PAID_TOOL }, { timeoutMs: 1500 })).results[0];
    const [x2] = await probeMcpTransport({ url, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs: 17_000 });
    return [x1.status, x2.status];
  } finally {
    for (const o of open) o.destroy();
    front.closeAllConnections();
    await new Promise<void>((ok) => front.close(() => ok()));
    await s.close();
    await double.close();
  }
}

test("an answer on an event stream that stays open is the answer: a sound tool passes, one that serves without a settlement fails", async () => {
  const [sound, halves, faulty] = await Promise.all([onAnOpenStream("", "open"), onAnOpenStream("", "halves"), onAnOpenStream("serve_on_failure", "open")]);
  assert.deepEqual(sound, ["pass", "pass"]);
  assert.deepEqual(halves, ["pass", "pass"]);
  assert.deepEqual(faulty, ["pass", "fail"]);
});

test("an event stream that stays open and never brings the answer is no answer", async () => {
  const t0 = Date.now(), a = await onAnOpenStream("", "silent");
  assert.deepEqual([a[0], a[1]], ["unsupported", "unsupported"], "silence is no word: X1 fails nobody for it");
  assert.ok(Date.now() - t0 < 60_000);
});

test("a tool result after a settle without an answer names the payment and offers nothing", async () => {
  // The example tool itself (ts/example/mcp-server.ts), asked directly.
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const session = new McpSession(s.url, 8000);
    await session.initialize();
    const sc: any = ((await session.callTool(PAID_TOOL, {})).result as any).structuredContent;
    const accepted = sc.accepts[0];
    const payWith = (payload: any) => async (): Promise<any> =>
      (await session.callTool(PAID_TOOL, {}, { "x402/payment": { x402Version: 2, resource: sc.resource, accepted, payload } })).result;
    const named = (r: any, payload: any) => {
      assert.equal(r.isError, true, JSON.stringify(r));
      assert.deepEqual([r.structuredContent.payment, "accepts" in r.structuredContent], [payload.authorization.nonce, false], JSON.stringify(r));
      assert.match(r.structuredContent.error, /this payment is not final; send the same one again/);
      assert.deepEqual(JSON.parse(r.content[0].text), r.structuredContent);
    };
    // THE ANSWER IS LOST: the settlement is made and the connection dropped before its answer: the money moved
    const one: any = freshPayload(accepted), payOne = payWith(one);
    double.mode = "reference";
    double.onSettled = async () => {};
    named(await payOne(), one);
    assert.equal(double.successes.length, 1);
    // the same payment again, while the payment service calls it invalid: it is not verified again, and the error is the same: no offer
    double.mode = "verify_refused";
    named(await payOne(), one);
    // THE SETTLE NEVER ANSWERS, and nothing moved: named as well; when the settle says yes at last, the result goes back with its response
    const two: any = freshPayload(accepted), payTwo = payWith(two);
    double.mode = "settle_timeout";
    named(await payTwo(), two);
    double.mode = "reference";
    const served = await payTwo();
    assert.notEqual(served.isError, true, JSON.stringify(served));
    assert.equal(served._meta["x402/payment-response"].success, true);
    assert.equal(double.successes.length, 2);
  } finally { await s.close(); await double.close(); }
});

/** The sound tool behind a front that keeps each paid answer and gives it again to the payment that bought it. `as` is what it does otherwise. */
async function withARecord(as: "" | "another receipt" | "another answer"): Promise<{ status?: string; error?: string }> {
  const double = await startDouble(0), s = await startMcpServer(double.url, "", BASE_SEPOLIA), kept = new Map<string, any>();
  const front = http.createServer(async (q, r) => {
    let sent = ""; try { for await (const c of q) sent += c; } catch { return; }
    const call = sent ? JSON.parse(sent) : {}, paid = call.params?._meta?.["x402/payment"], key = paid && JSON.stringify(paid.payload), stored = key && kept.get(key);
    if (stored) {
      const result = structuredClone(stored);
      if (as === "another receipt") result._meta["x402/payment-response"].transaction = `0x${"ab".repeat(32)}`;
      if (as === "another answer") result.content = [{ type: "text", text: "the work was done once more" }];
      return void r.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ jsonrpc: "2.0", id: call.id, result }));
    }
    const headers = Object.fromEntries(Object.entries(q.headers).filter(([k]) => !["host", "content-length", "connection"].includes(k))) as Record<string, string>;
    const got = await fetch(s.url, { method: q.method, headers, ...(sent ? { body: sent } : {}) }), text = await got.text(), session = got.headers.get("mcp-session-id");
    if (key) { const { result } = JSON.parse(text); if (result && !result.isError) kept.set(key, result); }
    r.writeHead(got.status, { "content-type": "application/json", ...(session ? { "mcp-session-id": session } : {}) }).end(text || undefined);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    const [r] = await probeMcpTransport({ url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/mcp`, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs: 8000 });
    return { status: r.status ?? (r.pass ? "pass" : "fail"), error: (r.detail as any).error };
  } finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
}
test("X2: the same payment again may get the answer it bought, with its own receipt and without a second settle; anything else for it fails", async () => {
  assert.deepEqual(await withARecord(""), { status: "pass", error: undefined });
  for (const as of ["another receipt", "another answer"] as const) {
    const got = await withARecord(as);
    assert.equal(got.status, "fail", as); assert.match(String(got.error), /duplicate: the tool result was returned/);
  }
});

async function x1Beside(fault: McpFault, moment: Moment) {
  const double = await startDouble(0), s = await startMcpServer(double.url, fault, BASE_SEPOLIA), f = await badMoment(new URL(s.url).origin, moment);
  try { const [r] = await checkMcpPaymentRequired({ url: f.base + new URL(s.url).pathname, tool: PAID_TOOL }); assert.equal(f.hits(), 1); return { r, d: r.detail as any }; } finally { await f.close(); await s.close(); await double.close(); }
}
const theCall: Moment["hit"] = (q) => q.body.includes('"tools/call"'), theStart: Moment["hit"] = (q) => q.body.includes('"initialize"');
test("X1 fails no sound tool for an error, a limit or silence: it is not graded, and the reason names the step and the status", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) {
    const call = await x1Beside("", { status, way, hit: theCall }), start = await x1Beside("", { status, way, hit: theStart });
    assert.deepEqual([call.r.status, start.r.status], ["unsupported", "unsupported"], JSON.stringify([call.r, start.r]));
    assert.ok(call.d.reason.startsWith(`the unpaid tools/call got no word: ${says}. `), call.d.reason);
    assert.ok(start.d.reason.startsWith(`initialize got no word: ${says}, so the tool was not called. `), start.d.reason);
  }
  assert.equal((await x1Beside("", { status: 404, hit: theCall })).r.status, "unsupported", "in a session a 404 says that the session is not known");
  assert.equal((await x1Beside("", { status: 404, hit: theStart })).r.status, "fail", "before a session a 404 is a plain word: there is no MCP server at this address");
});
test("X1 catches a wrong offer also when it comes with a 503", async () => {
  const { r, d } = await x1Beside("text_only", { status: 503, way: "keep", hit: theCall });
  assert.equal(r.status, "fail", JSON.stringify(r));
  assert.match(d.error, /structuredContent is missing/);
});
async function x2Beside(fault: McpFault, moment: Moment) {
  const double = await startDouble(0), s = await startMcpServer(double.url, fault, BASE_SEPOLIA), f = await badMoment(new URL(s.url).origin, moment);
  try { const [r] = await probeMcpTransport({ url: f.base + new URL(s.url).pathname, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs: 8000 }); assert.equal(f.hits(), 1); return { r, d: r.detail as any }; } finally { await f.close(); await s.close(); await double.close(); }
}
/** The nth paid call. */
const nthPaid = (nth: number): Moment["hit"] => { let n = 0; return (q) => q.paid && ++n === nth; };
test("X2 fails no sound tool whose good call got an error, a limit or silence: it is not graded, and the reason names the call and the status", async () => {
  for (const [status, says] of [[503, "HTTP 503"], [429, "HTTP 429"], [0, "no answer came"]] as const) for (const way of ["before", "behind"] as const) {
    const { r, d } = await x2Beside("", { status, way, hit: nthPaid(1) });
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.ok(d.reason.startsWith(`the tool gave neither a result nor a refusal to: reference (${says}${way === "behind" ? ", after the payment had settled" : ""}). `), d.reason);
  }
});
test("X2 catches a tool that serves on a failed settle also when its good call got an error", async () => {
  for (const way of ["before", "behind"] as const) {
    const { r, d } = await x2Beside("serve_on_failure", { status: 503, way, hit: nthPaid(1) });
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.match(d.error, /settle_failed: the tool result was returned/);
    assert.doesNotMatch(d.error, /reference|duplicate/);
  }
});
