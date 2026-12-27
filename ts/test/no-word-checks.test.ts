// A sound shop that turns to answers which say nothing of a payment, at the request that decides: a limit, a wait, a failure of its own, silence. No check
// may pass for it, and none may fail it either: nothing was seen. Where the payment service WAS asked and said no, a 500 behind it is the shop's refusal.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { startBatchServer } from "../example/batch-server.js";
import { startDeliveryServer } from "../example/delivery-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startOrderServer } from "../example/order-server.js";
import { startSiwxRulesServer } from "../example/siwx-server.js";
import { probeBodyBinding } from "../src/body-binding.js";
import { probeDelivery } from "../src/delivery.js";
import { probeMcpTransport } from "../src/mcp-transport.js";
import { probeBatch, startSchemeDouble } from "../src/schemes.js";
import { probeItemBinding } from "../src/seller-told.js";
import { probeSiwx } from "../src/siwx.js";
import { startStockExpress } from "../example/express-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startRetryServer } from "../example/retry-server.js";
import { PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { probeAbort } from "../src/abort.js";
import { probeCacheLeak } from "../src/cache.js";
import { probeCrash, SpawnedServer } from "../src/crash.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { freePorts } from "./ports.js";
import { BASE_SEPOLIA, type Double, startDouble } from "../src/double.js";
import { probeHead } from "../src/head.js";
import { probeMcpOwnTerms, probeOwnTerms } from "../src/own-terms.js";
import { probe, type Result } from "../src/probe.js";
import { probeRepeatedHeader } from "../src/repeated-header.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeSettlementResponse } from "../src/settlement-response.js";

const net = { network: BASE_SEPOLIA } as const, NONE = [0, 404, 408, 425, 429, 500, 502, 503, 504];
/** From `from` on, counted over the requests that `mine` takes, the front answers `status` itself, or, with `behind`, asks the shop and gives `status` for each refusal. */
interface Turn { status: number; from: number; mine?: (q: http.IncomingMessage) => boolean; behind?: boolean;
  /** The shop is asked, and its answer goes on as an empty one, with its PAYMENT-RESPONSE or without. */
  empty?: "named" | "nameless" }
const pays = (q: http.IncomingMessage) => q.headers["payment-signature"] !== undefined;

async function front(backend: string, turn: Turn): Promise<{ url: string; close(): Promise<void> }> {
  let n = 0;
  const to = new URL(backend), srv = http.createServer((q, r) => {
    const parts: Buffer[] = [];
    q.on("data", (c) => parts.push(c)); q.on("end", () => {
      const turned = (turn.mine ?? pays)(q) && ++n >= turn.from;
      const own = () => (turn.status === 0 ? void q.socket.destroy() : void r.writeHead(turn.status, { "content-type": "application/json" }).end('{"error":"busy"}'));
      if (turned && !turn.behind && !turn.empty) return own();
      const up = http.request({ host: to.hostname, port: to.port, path: q.url, method: q.method, headers: q.headers, agent: false }, (a) => {
        const name = a.headers["payment-response"];
        if (turned && turn.empty) { a.resume(); return void r.writeHead(turn.status, turn.empty === "named" && name ? { "payment-response": name } : {}).end(); }
        if (turned && a.statusCode! >= 400) { a.resume(); return own(); }
        r.writeHead(a.statusCode!, a.rawHeaders as unknown as http.OutgoingHttpHeaders); a.pipe(r);
      });
      up.on("error", () => r.destroy()); up.end(Buffer.concat(parts));
    });
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(srv.address() as AddressInfo).port}${to.pathname}`, close: () => new Promise((ok) => { srv.closeAllConnections(); srv.close(() => ok()); }) };
}

type Run = (url: string, double: Double) => Promise<Result[]>;
async function look(run: Run, turn?: Turn, start: (url: string) => Promise<{ url: string; close(): Promise<void> }> = (u) => startHardenedServer(u, BASE_SEPOLIA)): Promise<Result> {
  const double = await startDouble(0), shop = await start(double.url), f = await front(shop.url, turn ?? { status: 0, from: Infinity });
  try { return (await run(f.url, double))[0]; } finally { await f.close(); await shop.close(); await double.close(); }
}
const r2: Run = async (u, d) => (await probe(u, d, net)).filter((r) => r.check.startsWith("R2 "));
const head = (q: http.IncomingMessage) => q.method === "HEAD";

const CASES: { id: string; run: Run; turn: Omit<Turn, "status">; statuses?: number[] }[] = [
  { id: "R2, both of them", run: r2, turn: { from: 2 } },          // the probe's own purchase is the first
  { id: "R2, the second one", run: r2, turn: { from: 3 } },
  { id: "R12", run: (u, d) => probeParallel(u, d, net), turn: { from: 2 } },
  { id: "R13", run: (u, d) => probeReplicas(u, u, d, net), turn: { from: 2 } },
  { id: "R16", run: (u, d) => probeHead(u, d, net), turn: { from: 1, mine: head }, statuses: NONE.filter((s) => s !== 404) },
  { id: "R35", run: (u, d) => probeIdenticalPayment(u, d, net), turn: { from: 2 } },
  { id: "R37", run: (u, d) => probeOwnTerms(u, d, net), turn: { from: 2 } },
  { id: "R37, where the offer can't be read again", run: (u, d) => probeOwnTerms(u, d, net), turn: { from: 6, mine: () => true } },   // offer, purchase, then an offer and a payment for each case
  { id: "R43", run: (u, d) => probeRepeatedHeader(u, d, net), turn: { from: 1 }, statuses: NONE.filter((s) => s !== 500) },   // what a 500 repeats is what it looks for
];

// each title is written out, for the list of known faults names it
const wordless = (id: string) => async () => {
  const { run, turn, statuses = NONE } = CASES.find((c) => c.id === id)!;
  const sound = await look(run);
  assert.equal(sound.status, "pass", `control: ${JSON.stringify(sound)}`);
  for (const status of statuses) {
    const r = await look(run, { ...turn, status });
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`); assert.equal(r.pass, false);
    if (status) assert.match(JSON.stringify(r.detail), new RegExp(`\\b${status}\\b`), "the status is named");
    assert.match(String((r.detail as any).reason), /no word|neither the goods nor a refusal|no answer|not every request was answered|refused before any facilitator call/, `${status}: ${JSON.stringify(r.detail)}`);
  }
};
test("R2, both of them: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R2, both of them"));
test("R2, the second one: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R2, the second one"));
test("R12: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R12"));
test("R13: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R13"));
test("R16: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R16"));
test("R35: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R35"));
test("R37: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R37"));
test("R37, where the offer can't be read again: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R37, where the offer can't be read again"));
test("R43: the sound shop passes, and one that says nothing at the request that decides is not graded", wordless("R43"));

/** A check with a server of its own: its sound server passes; from the `from`-th request on (every request counts) an answer without a word, and nothing is graded. */
async function own(name: string, k: number, status: number): Promise<Result[]> {
  const scheme = name === "B1", double: any = scheme ? await startSchemeDouble(0) : await startDouble(0);
  const servers: Record<string, () => Promise<any>> = { W: () => startSiwxRulesServer(double.url), R11g: () => startGapServer(double.url, "", BASE_SEPOLIA), R11h: () => startOrderServer(double.url, "", BASE_SEPOLIA),
    B1: () => startBatchServer(double.url, "", BASE_SEPOLIA), R15: () => startDeliveryServer(double.url, "", BASE_SEPOLIA), X2: () => startMcpServer(double.url, "", BASE_SEPOLIA) };
  const s = await servers[name](), f = await front(s.url ?? `${s.base}/`, { status, from: k, mine: () => true }), b = new URL(f.url).origin;
  const item = (id: string) => ({ url: `${b}/order?id=${id}`, body: JSON.stringify({ id }) });
  const runs: Record<string, () => Promise<Result[]>> = { W: () => probeSiwx(`${b}/report`, double), R11g: () => probeBodyBinding(f.url, double, net), R11h: () => probeItemBinding(item("mug"), item("car"), double, net),
    B1: () => probeBatch(`${b}/api`, double, { ...net, redeem: () => s.redeem() }), R15: () => probeDelivery({ error: `${b}/fail`, redirect: `${b}/moved`, throws: `${b}/throws` }, double, net),
    X2: () => probeMcpTransport({ url: f.url, tool: PAID_TOOL, arguments: { city: "Bern" } }, double, net) };
  try { return await runs[name](); } finally { await f.close(); await s.close(); await double.close(); }
}
const OWN: [server: string, check: string, from: number][] = [["W", "W1", 5], ["W", "W2", 11], ["W", "W3", 12], ["R11g", "R11g", 5], ["R11h", "R11h", 5], ["B1", "B1", 8], ["R15", "R15", 6], ["R15", "R36", 6], ["X2", "X2", 5]];
const wordlessOwn = (check: string) => async () => {
  const [server, , from] = OWN.find((o) => o[1] === check)!;
  const one = (rs: Result[]) => rs.find((r) => r.check.startsWith(`${check} `))!;
  assert.equal(one(await own(server, Infinity, 503)).status, "pass", "control");
  for (const status of [503, 429, 404, 0]) {
    if (status === 404 && server === "R15") continue;   // a route that is meant to fail may answer 404
    const r = one(await own(server, from, status));
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`); assert.ok(String((r.detail as any).reason).length > 20);
  }
};
test("W1: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("W1"));
test("W2: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("W2"));
test("W3: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("W3"));
test("R11g: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("R11g"));
test("R11h: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("R11h"));
test("B1: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("B1"));
test("R15: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("R15"));
test("R36: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("R36"));
test("X2: its sound server passes, and one that says nothing at the request that decides is not graded", wordlessOwn("X2"));

test("410, gone, is a plain no where something was just sold", async () => {
  for (const { id, run, turn } of CASES.filter((c) => !/R16|read again/.test(c.id))) assert.equal((await look(run, { ...turn, status: 410 })).status, "pass", id);
});

test("a 500 behind a no of the payment service is the shop's refusal, badly told, and is compared", async () => {
  for (const [id, run, from] of [["R2", r2, 2], ["R43", (u: string, d: Double) => probeRepeatedHeader(u, d, net), 1]] as [string, Run, number][]) {
    const asksEachTime = await askAgain(run, from);
    assert.notEqual(asksEachTime.status, "unsupported", `${id}: ${JSON.stringify(asksEachTime)}`);
  }
});
/** A shop without a record, that asks the payment service each time and answers 500 where it is told no. */
async function askAgain(run: Run, from: number): Promise<Result> {
  const double = await startDouble(0), shop = await startStockExpress(double.url, BASE_SEPOLIA), f = await front(shop.url, { status: 500, from, behind: true });
  try { return (await run(f.url, double))[0]; } finally { await f.close(); await shop.close(); await double.close(); }
}

test("R16: 501, 404 and 405 are words for HEAD, and R30 passes for the receipt it read and names the half it did not see", async () => {
  for (const status of [404, 405, 501]) assert.equal((await look((u, d) => probeHead(u, d, net), { from: 1, mine: head, status })).status, "pass", String(status));
  const r30: Run = (u, d) => probeSettlementResponse(u, d, net), whole = await look(r30), half = await look(r30, { from: 2, status: 503 });
  assert.equal(whole.status, "pass"); assert.equal((whole.detail as any).not_seen, undefined);
  assert.equal(half.status, "pass"); assert.match((half.detail as any).not_seen, /503.*no word/);
});

test("R23: an empty 200 to the payment sent again is neither the settled result nor a refusal; a 204 that names the settlement is the result", async () => {
  const keeps = (u: string) => startRetryServer(u, "", BASE_SEPOLIA);   // a shop that gives the kept answer again, with its PAYMENT-RESPONSE
  const r23: Run = (u, d) => probeAbort(u, d, net), empty = await look(r23, { from: 2, status: 200, empty: "nameless" }, keeps);
  assert.equal((await look(r23, undefined, keeps)).status, "pass", "control"); assert.equal(empty.status, "unsupported", JSON.stringify(empty));
  assert.match(String((empty.detail as any).reason), /nothing in it/);
  const named = await look(r23, { from: 2, status: 204, empty: "named" }, keeps);
  assert.equal(named.status, "pass", JSON.stringify(named));
});

test("R23: an error, a limit or silence to the payment sent again is neither the settled result nor a refusal, and a plain refusal loses the result", async () => {
  const keeps = (u: string) => startRetryServer(u, "", BASE_SEPOLIA), r23: Run = (u, d) => probeAbort(u, d, net);
  for (const status of NONE) {
    const r = await look(r23, { from: 2, status }, keeps);
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
    assert.equal((r.detail as any).successful_settles, 1);
    assert.match(String((r.detail as any).reason), /^the payment sent again got no more than this: .*no word/);
  }
  for (const status of [402, 403, 409]) assert.equal((await look(r23, { from: 2, status }, keeps)).status, "fail", String(status));
});

test("R17: an unpaid look that got an error, a limit or silence saw nothing, and a sale that was not served left nothing to leak", async () => {
  const r17: Run = (u, d) => probeCacheLeak(u, d, net), unpaid = (q: http.IncomingMessage) => !pays(q);
  assert.equal((await look(r17)).status, "pass", "control");
  for (const status of NONE) {   // the first unpaid request asks for the offer
    const r = await look(r17, { from: 2, status, mine: unpaid });
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
    assert.match(String((r.detail as any).reason), /^the unpaid request after the paid one got no more than this: .*no word/);
  }
  assert.equal((await look(r17, { from: 2, status: 200, mine: unpaid })).status, "fail", "goods to an unpaid request stay a failure");
  const double = await startDouble(0), shop = await startDeliveryServer(double.url, "", BASE_SEPOLIA);
  try {
    const [r] = await probeCacheLeak(`${shop.base}/fail`, double, net);
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.match(String((r.detail as any).reason), /^the paid request was not served \(500\)/);
  } finally { await shop.close(); await double.close(); }
});

/** R14 on its sound server, behind a front that turns the question after each restart. */
async function afterRestart(turn?: Pick<Turn, "status" | "empty">): Promise<Result> {
  const double = await startDouble(0), [port] = await freePorts(1), dir = mkdtempSync(path.join(tmpdir(), "x402-r14-"));
  const srv = new SpawnedServer(`node ${fileURLToPath(new URL("../example/crash-server.js", import.meta.url))}`,
    { ...process.env, X402_FACILITATOR_URL: double.url, PORT: String(port), CRASH_STORE: path.join(dir, "s.json"), EXAMPLE_NETWORK: BASE_SEPOLIA }, "ignore");
  // the first payment of each crash point breaks off with the server; the second one is the question after the restart
  let n = 0;
  const f = await front(`http://127.0.0.1:${port}/paid`, { status: 0, from: turn ? 1 : Infinity, ...turn, mine: (q) => pays(q) && ++n % 2 === 0 });
  srv.start();
  try {
    for (let i = 0; i < 100 && (await fetch(f.url).catch(() => null))?.status !== 402; i++) await new Promise((ok) => setTimeout(ok, 100));
    return (await probeCrash(f.url, double, srv, { ...net, deadlineMs: 10_000, upMs: 20_000 }))[0];
  } finally { await srv.kill(); await f.close(); await double.close(); rmSync(dir, { recursive: true, force: true }); }
}

test("R14: a limit or silence after the restart is no refusal, and a bare 500 that names nothing is this check's fault as before", async () => {
  for (const status of [429, 0]) {
    const r = await afterRestart({ status });
    assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
    assert.match(String((r.detail as any).reason), /^at settle: after the restart, .*A limit or silence is no word on the payment.*; at response: /);
  }
  assert.equal((await afterRestart({ status: 500 })).status, "fail");
});
test("R14: an empty 200 after the restart is not 'delivered'", async () => {
  const sound = await afterRestart(), empty = await afterRestart({ status: 200, empty: "nameless" });
  assert.equal(sound.status, "pass", JSON.stringify(sound)); assert.equal(empty.status, "unsupported", JSON.stringify(empty));
  assert.match(String((empty.detail as any).reason), /at settle: after the restart, .*nothing in it/);
});

test("X4: a tool that says nothing to the changed terms is not graded", async () => {
  const double = await startDouble(0), tool = await startMcpServer(double.url, "", BASE_SEPOLIA);
  let sold = 0;
  const isPaid = (body: string) => body.includes("x402/payment");
  const srv = http.createServer((q, r) => {
    const parts: Buffer[] = []; q.on("data", (c) => parts.push(c)); q.on("end", () => {
      const body = Buffer.concat(parts);
      if (isPaid(body.toString()) && ++sold > 1) return void r.writeHead(503).end();
      const to = new URL(tool.url), up = http.request({ host: to.hostname, port: to.port, path: q.url, method: q.method, headers: q.headers, agent: false }, (a) => { r.writeHead(a.statusCode!, a.rawHeaders as any); a.pipe(r); });
      up.on("error", () => r.destroy()); up.end(body);
    });
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  try {
    const [r] = await probeMcpOwnTerms({ url: `http://127.0.0.1:${(srv.address() as AddressInfo).port}${new URL(tool.url).pathname}`, tool: PAID_TOOL }, double, net);
    assert.equal(r.status, "unsupported", JSON.stringify(r)); assert.match(String((r.detail as any).reason), /no word/);
  } finally { srv.closeAllConnections(); srv.close(); await tool.close(); await double.close(); }
});
