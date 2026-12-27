// XC-474: --log FILE of probe and of client: one line for each request, a payment header's length and never its value, and a failed
// check that names the lines of its requests.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import http from "node:http";
import net, { type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { noteArrivals } from "../src/client-log.js";
import { noteRequests } from "../src/request-lines.js";
import { requestLog } from "../src/evidence.js";
import { freePort, freePorts } from "./ports.js";
import "./test-pay-to.js";

const at = (p: string) => fileURLToPath(new URL(p, import.meta.url));
const CLI = at("../src/cli.js"), EXAMPLE = at("../example/server.js"), GAP = at("./start-example.js"), CLIENT = at("./command-client.js");
interface Line { n: number; method: string; url: string; request_headers: [string, string][]; status: number | null; body: string; error?: string;
  not_written?: { header: string; length: number }[] }
interface Said { code: number; err: string; raw: string; lines: Line[]; doc: { results: { check: string; pass: boolean; status: string; requests?: number[];
  requests_shared_with?: string[]; requests_note?: string }[]; provenance: { run: { log_file: string } } } }

/** Runs the program with --log, and reads what it wrote. */
async function logged(...args: string[]): Promise<Said> {
  const dir = mkdtempSync(path.join(tmpdir(), "x402c-lines-")), file = path.join(dir, "requests.jsonl");
  try {
    const r = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, ...args, "--log", file],
      { timeout: 200_000, maxBuffer: 64 << 20 }, (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code) : 0, out, err })));
    assert.ok(r.out.startsWith("{"), r.err.slice(-600));
    const raw = readFileSync(file, "utf8"), [head, ...lines] = raw.trim().split("\n").map((l) => JSON.parse(l));
    assert.equal(head.schema, "x402-conformance.request-log/1");
    assert.deepEqual(lines.map((l) => l.n), lines.map((_, i) => i + 1));
    return { code: r.code, err: r.err, raw, lines, doc: JSON.parse(r.out) };
  } finally { rmSync(dir, { recursive: true, force: true }); }
}
const SECRET = /^(payment-signature|x-payment|authorization)$/;
/** No payment that a line's header held stands anywhere in the file: a signed payment is base64 of JSON with its version first. */
function holdsNoPayment(s: Said, empty = 0): void {
  for (const l of s.lines) for (const [k, v] of l.request_headers) if (SECRET.test(k)) assert.equal(v, "(not written)", k);
  let none = 0;   // headers without a value
  for (const l of s.lines) for (const [k] of l.request_headers) if (SECRET.test(k)) {
    const kept = l.not_written?.filter((x) => x.header === k) ?? [];
    assert.ok(kept.length, `the length of ${k}`);
    if (!kept.some((x) => x.length > 0)) none++;
  }
  assert.equal(none, empty, "a length of 0 is a header that was sent empty");
  for (const [word] of s.raw.matchAll(/[A-Za-z0-9+/_-]{40,}={0,2}/g)) {
    const text = Buffer.from(word, "base64").toString("latin1");
    assert.ok(!(text.startsWith("{") && /"payload"/.test(text)), `a payment header: ${text.slice(0, 80)}`);
  }
}
const ids = (s: Said) => Object.fromEntries(s.doc.results.map((r) => [r.check.split(" ")[0], r]));

test("probe and client write one line for each request and no payment header's value", { timeout: 280_000 }, async () => {
  const port = await freePort();
  const [probe, client] = await Promise.all([
    logged("probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `exec env PORT=${port} node ${GAP} gap repeats_payment`, "--port", "0",
      "--timeout", "4", "--extended", "--full"),
    logged("client", "--start", `node ${CLIENT}`)]);
  for (const s of [probe, client]) {
    holdsNoPayment(s, s === probe ? 2 : 0);   // R49 sends R24's list, and two of its values are empty
    assert.ok(s.lines.filter((l) => l.request_headers.some(([k]) => k === "payment-signature")).length >= 10, "the paid ones too");
    assert.ok(s.lines.every((l) => /^https?:\/\/127\.0\.0\.1:\d+\//.test(l.url) && /^[A-Z]+$/.test(l.method)));
    assert.equal(s.doc.provenance.run.log_file, "requests.jsonl");
  }
  // two checks send in their own way and not by fetch: R31 sends its header twice, and R23 goes away before the answer
  assert.ok(probe.lines.some((l) => l.request_headers.filter(([k]) => k === "payment-signature").length === 2), "R31's request with two headers");
  assert.ok(probe.lines.some((l) => l.error === "gone before the answer"), "R23's request that left");
  assert.ok(probe.lines.some((l) => l.body.startsWith("(not written")), "an answer that repeats the header it was sent");
  // the client's requests alone: what the suite's own servers ask each other is no request of the client
  assert.ok(client.lines.every((l) => !/\/(supported|verify|settle)$/.test(new URL(l.url).pathname)));
  assert.ok(client.lines.some((l) => l.status === 402) && client.lines.some((l) => l.status === 200));

  // the log itself, against a server that repeats what it was sent, late and in every place, and a request that gets no answer
  const server = http.createServer((rq, rs) => {
    const got = String(rq.headers["payment-signature"] ?? rq.headers["x-payment"] ?? kept);
    kept = got;
    rs.setHeader("x-got", got); rs.end(`you sent ${got}`);
  });
  let kept = "";
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`, log = requestLog(), dir = mkdtempSync(path.join(tmpdir(), "x402c-echo-"));
  try {
    const value = "planted-value-of-a-payment-header", token = "planted-token-of-the-caller";
    await (await log.fetch(url, { headers: { "PAYMENT-SIGNATURE": value } })).text();
    await (await log.fetch(url)).text();   // a later answer that still holds the payment of an earlier request
    await (await log.fetch(url, { headers: { "X-PAYMENT": `Bearer ${token}`, authorization: `Bearer ${token}` } })).text();
    server.closeAllConnections(); await new Promise((ok) => server.close(ok));
    await assert.rejects(log.fetch(url, { headers: { "PAYMENT-SIGNATURE": value } }));
    const file = path.join(dir, "log"); await log.write(file, "0.0.0");
    const text = readFileSync(file, "utf8"), lines: Line[] = text.trim().split("\n").slice(1).map((l) => JSON.parse(l));
    assert.ok(!text.includes(value) && !text.includes(token), text);
    assert.deepEqual(lines[0].not_written, [{ header: "payment-signature", length: value.length }]);
    assert.deepEqual([lines.length, lines[3].status, typeof lines[3].error], [4, null, "string"], "a request without an answer has its line");
  } finally { server.close(); rmSync(dir, { recursive: true, force: true }); }
});

test("a sign-in, and a payment in the body of a tool's call, are not written, and no answer that repeats them", async () => {
  const signature = `0x${"5a".repeat(65)}`, server = http.createServer((rq, rs) => { rq.resume(); rs.end(JSON.stringify({ got: signature })); });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`, dir = mkdtempSync(path.join(tmpdir(), "x402c-signed-"));
  try {
    const signIn = Buffer.from(JSON.stringify({ domain: "x", signature })).toString("base64");
    const call = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "t", _meta: { "x402/payment": { x402Version: 2, payload: { signature } } } } });
    for (const init of [{ headers: { "SIGN-IN-WITH-X": signIn } }, { method: "POST", body: call }]) {
      const log = requestLog(), file = path.join(dir, "log");
      await (await log.fetch(url, init)).text(); await log.write(file, "0.0.0");
      const text = readFileSync(file, "utf8");
      assert.ok(!text.includes(signature) && !text.includes(signIn), text);
    }
  } finally { server.closeAllConnections(); server.close(); rmSync(dir, { recursive: true, force: true }); }
});

test("of a buyer's own request, a header that this suite doesn't know has its name and its length written, and no value", async () => {
  const log = requestLog(), dir = mkdtempSync(path.join(tmpdir(), "x402c-buyer-")), key = "planted-key-of-the-buyers-account", kept: string[] = [];
  noteRequests(log.note);
  const end = noteArrivals(), server = http.createServer((_rq, rs) => rs.end("ok"));
  try {
    await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
    await new Promise<void>((ok) => execFile(process.execPath, ["-e", `fetch(${JSON.stringify(url)}, { headers: { "x-api-key": "${key}", accept: "text/plain" } }).then((r) => r.text())`], () => ok()));
    await new Promise((ok) => setTimeout(ok, 200));
    const file = path.join(dir, "log"); await log.write(file, "0.0.0"); kept.push(readFileSync(file, "utf8"));
  } finally { end(); noteRequests(undefined); server.closeAllConnections(); server.close(); rmSync(dir, { recursive: true, force: true }); }
  const line = JSON.parse(kept[0].trim().split("\n")[1]);
  assert.ok(!kept[0].includes(key));
  assert.deepEqual(line.request_headers.filter(([k]: [string, string]) => ["x-api-key", "accept"].includes(k)), [["x-api-key", "(not written)"], ["accept", "text/plain"]]);
  assert.deepEqual(line.not_written, [{ header: "x-api-key", length: key.length }]);
});

test("a failed check names the requests it sent", { timeout: 280_000 }, async () => {
  const port = await freePort();
  const [probe, client, sound] = await Promise.all([
    logged("probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `exec env PORT=${port} EXAMPLE_FAULT=serve_on_any_settle node ${EXAMPLE}`,
      "--port", "0", "--timeout", "5", "--retry", "--full"),
    logged("client", "--start", `node ${CLIENT} C1`),
    logged("client", "--start", `node ${CLIENT}`)]);
  for (const s of [probe, client]) {
    const failed = s.doc.results.filter((r) => r.status === "fail" || (r.status === undefined && !r.pass));
    assert.ok(failed.length > 0);
    for (const r of failed) {
      assert.ok(Array.isArray(r.requests) && r.requests.length > 0, `${r.check} names its lines`);
      assert.ok(r.requests!.every((n) => s.lines[n - 1]?.n === n), r.check);
    }
    assert.ok(s.doc.results.filter((r) => r.pass).every((r) => r.requests === undefined), "a check that passed names none");
  }
  // R3 to R9 send one payment each, so each names its own line and shares it with nobody
  const p = ids(probe), one = ["R3", "R4", "R5"].filter((i) => !p[i].pass);
  assert.ok(one.length > 0, Object.keys(p).filter((i) => !p[i].pass).join());
  for (const i of one) {
    assert.equal(p[i].requests!.length, 1, i);
    assert.ok(probe.lines[p[i].requests![0] - 1].request_headers.some(([k]) => k === "payment-signature"), i);
    assert.equal(p[i].requests_shared_with, undefined);
  }
  assert.equal(new Set(one.map((i) => p[i].requests![0])).size, one.length);
  // lines that served several checks are said to be shared, never given to one of them by a guess
  const shared = probe.doc.results.filter((r) => r.requests_shared_with);
  for (const r of shared) assert.match(r.requests_note ?? "", /can't be given to one of them for certain/);
  assert.equal(ids(client).C1.requests_shared_with, undefined, "each check of a client has a seller of its own");
  assert.equal(sound.code, 0);
  assert.ok(sound.doc.results.every((r) => r.requests === undefined));
});

/** Two servers of this process, the paths that are written down while `run` works, and a request by this process or by another one, from a port that is told. */
async function arrivals(run: (h: { one: number; two: number; own(at: number, path: string, end: "given up" | "answered", from?: number): Promise<void>;
  other(at: number, path: string, from: number): Promise<void> }) => Promise<void>): Promise<string[]> {
  const seen: string[] = [];
  noteRequests((_m, url) => { seen.push(new URL(url).pathname); return { answered: () => undefined, failed: () => undefined }; });
  const stop = noteArrivals(), port = (s: http.Server) => (s.address() as AddressInfo).port;
  // "/answered" gets an answer; every other request of ours is cut with a reset, so that the system holds nothing of the connection back and its port is free again
  const gone = new Map<number, Promise<void>>();
  const servers = [1, 2].map(() => http.createServer((rq, rs) => {
    if (/^\/(answered|client)/.test(rq.url ?? "")) rs.writeHead(200, { connection: "close" }).end("{}"); else rq.socket.resetAndDestroy();
  }).on("connection", (s: net.Socket) => { gone.set(s.remotePort!, new Promise((ok) => s.once("close", () => ok()))); }));
  await Promise.all(servers.map((s) => new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok))));
  const text = (p: string) => `POST ${p} HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n`;
  const own = (at: number, p: string, end: "given up" | "answered", localPort?: number) => new Promise<void>((ok) => {
    let from = 0;
    const s = net.connect({ port: at, host: "127.0.0.1", localPort }, () => { from = s.localPort!; s.write(text(p), () => { if (end === "given up") s.destroy(); }); });
    s.on("error", () => undefined).on("close", async () => {
      while (!gone.has(from)) await new Promise((next) => setImmediate(next));   // the server has it, and is done with it
      await gone.get(from); gone.delete(from); ok();
    }).resume();
  });
  const CHILD = `const s = require("node:net").connect({ port: +process.argv[1], host: "127.0.0.1", localPort: +process.argv[3] }, () => s.write(process.argv[2]));
    s.on("error", (e) => { console.error(e.message); process.exit(1); }).on("close", () => process.exit(0)).resume();`;
  const other = (at: number, p: string, from: number) => new Promise<void>((ok, no) => execFile(process.execPath, ["-e", CHILD, String(at), text(p), String(from)],
    (e, _out, err) => (e ? no(new Error(`the other process: ${err}`)) : ok())));
  try { await run({ one: port(servers[0]), two: port(servers[1]), own, other }); return seen; } finally {
    stop(); noteRequests(undefined);
    for (const s of servers) { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); }
  }
}
test("a request of the suite's own is never written down as the client's, also when it is given up before the server has read it", async () => {
  const seen = await arrivals(async (h) => { for (let i = 0; i < 20; i++) await h.own(h.one, "/verify", "given up"); await h.own(h.one, "/answered", "answered"); });
  assert.deepEqual(seen, []);
});
test("a client's request from a port that the suite's own request had just before is written down, at the same server and at another", async () => {
  const seen = await arrivals(async (h) => {
    // ports of the tests' own range: one that the system picks for an outgoing connection can still be held by another connection of its choice
    const ports = await freePorts(6);
    for (const p of ports.slice(0, 3)) { await h.own(h.one, "/verify", "given up", p); await h.other(h.two, "/client-at-another", p); }
    for (const p of ports.slice(3)) { await h.own(h.one, "/reset", "answered", p); await h.other(h.one, "/client-at-the-same", p); }
  });
  assert.deepEqual(seen, [...Array(3).fill("/client-at-another"), ...Array(3).fill("/client-at-the-same")]);
});
