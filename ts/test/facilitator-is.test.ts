// XC-469: a shop whose payment service stands in its code is tested without a change: `probe --start "<command>" --facilitator-is URL`. The shop is started as its
// owner starts it, from a folder of its own; what the file in its process does is asked by a run, each way out first WITHOUT the file, where it has to arrive.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import dgram from "node:dgram";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import net from "node:net";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { hooked, wrongHook } from "../src/hooked.js";
import { freePort } from "./ports.js";

const DIST = fileURLToPath(new URL("../", import.meta.url)), CLI = join(DIST, "src/cli.js"), HOOK = join(DIST, "src/facilitator-hook.js");
const SERVICE = "https://pay.hardwired.invalid/x402";     // .invalid: no name server knows it, ever
/** A shop in a folder of its own, below dist/ so that it finds the packages; its payment service is written into its code. */
function shop(way: string): { dir: string; sum: () => string; drop: () => void } {
  const dir = mkdtempSync(join(DIST, "hardwired-"));
  const ask: Record<string, string> = {
    fetch: "(path, init) => fetch(BASE + path, init)",
    Request: "(path, init) => fetch(new Request(new URL(BASE + path), init))",
    "https.request": "(path, init) => viaHttps((...a) => https.request(...a), path, init)",
    "a named import": "(path, init) => viaHttps(request, path, init)",
    "http.request with a list of headers": "(path, init = {}) => viaHttps((o, cb) => https.request({ ...o, headers: Object.entries({ host: o.hostname, ...o.headers, ...(init.body ? { 'content-length': Buffer.byteLength(init.body) } : {}) }).flat() }, cb), path, init)",
  };
  writeFileSync(join(dir, "shop.mjs"), `import express from "express"; import https, { request } from "node:https";
import { paymentMiddleware, x402ResourceServer } from "@x402/express"; import { ExactEvmScheme } from "@x402/evm/exact/server";
const BASE = "${SERVICE}", NET = "eip155:84532", json = { "content-type": "application/json" };
const viaHttps = (req, path, init = {}) => new Promise((ok, no) => { const u = new URL(BASE + path);
  const q = req({ hostname: u.hostname, path: u.pathname, method: init.method ?? "GET", headers: init.headers }, async (r) => { let t = ""; for await (const c of r) t += c; ok({ ok: r.statusCode === 200, json: () => JSON.parse(t) }); });
  q.on("error", no).setTimeout(3000, () => q.destroy(new Error("no answer"))); q.end(init.body); });
const ask = ${ask[way]};
const post = (path) => async (paymentPayload, paymentRequirements) => { const r = await ask(path, { method: "POST", headers: json, body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements }), signal: AbortSignal.timeout(3000) });
  if (!r.ok) throw new Error("the payment service is not well"); return r.json(); };
const service = { getSupported: async () => (await ask("/supported")).json(), verify: post("/verify"), settle: post("/settle") };
const server = new x402ResourceServer(service).register(NET, new ExactEvmScheme()), app = express();
app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network: NET, payTo: "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf" }], description: "d", mimeType: "application/json" } }, server));
app.get("/paid", (_q, r) => { r.json({ content: "paid" }); });
app.listen(Number(process.env.PORT), "127.0.0.1");
`);
  const sum = () => readdirSync(dir).sort().map((f) => f + createHash("sha256").update(readFileSync(join(dir, f))).digest("hex")).join();
  return { dir, sum, drop: () => rmSync(dir, { recursive: true, force: true }) };
}
async function probed(way: string, more: string[]) {
  const s = shop(way), before = s.sum(), port = await freePort(), out = join(DIST, `out-${port}.json`);
  try {
    const r = await new Promise<{ rc: number; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--start",
      `cd ${s.dir} && PORT=${port} exec node shop.mjs`, "--out", out, ...more], { timeout: 170_000 }, (e, _o, err) => ok({ rc: e ? Number((e as any).code ?? 99) : 0, err: String(err) })));
    let doc: any = null; try { doc = JSON.parse(readFileSync(out, "utf8")); } catch { /* none written */ }
    return { ...r, doc, untouched: s.sum() === before };
  } finally { s.drop(); rmSync(out, { force: true }); }
}

test("a shop hardwired to its payment service is graded without a change", async () => {
  const told = await probed("fetch", ["--facilitator-is", SERVICE]);
  assert.deepEqual([told.rc, told.doc?.verdict, told.untouched], [0, "pass", true], told.err.slice(-1500));
  for (const i of ["R0", "R1", "R2", "R3", "R10"]) assert.equal(told.doc.results.find((r: any) => r.id === i)?.status, "pass", i);
  assert.match(told.err, /\(--facilitator-is\): calls to https:\/\/pay\.hardwired\.invalid\/x402 go to the suite's stand-in/);
  const alone = await probed("fetch", []);
  assert.notEqual(alone.rc, 0);
  assert.match(alone.err + JSON.stringify(alone.doc), /the shop never asked the payment service .* add --facilitator-is with that address/);
});

test("a shop that is no Node program is told so, and the run ends before a payment is sent", async () => {
  // it serves an offer as a shop in another language does; what it was asked stands in its log
  const dir = mkdtempSync(join(DIST, "hardwired-")), port = await freePort(), log = join(dir, "log");
  try {
    writeFileSync(join(dir, "shop.py"), `import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        open(${JSON.stringify(log)}, "a").write("PAID\\n" if self.headers.get("payment-signature") else "unpaid\\n")
        self.send_response(402); self.send_header("content-length", "2"); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", ${port}), H).serve_forever()
`);
    const r = await new Promise<{ rc: number; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", "--start",
      `exec python3 ${join(dir, "shop.py")}`, "--facilitator-is", SERVICE], { timeout: 90_000 }, (e, _o, err) => ok({ rc: e ? Number((e as any).code ?? 99) : 0, err: String(err) })));
    assert.equal(r.rc, 2, r.err.slice(-800));
    assert.match(r.err, /--facilitator-is did nothing: .* works for Node shops alone.*no payment was sent/);
    assert.doesNotMatch(readFileSync(log, "utf8"), /PAID/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("the named service is reached by each way a shop calls it", async () => {
  for (const way of ["Request", "https.request", "a named import", "http.request with a list of headers"]) {
    const r = await probed(way, ["--facilitator-is", SERVICE]);
    assert.deepEqual([r.rc, r.doc?.verdict], [0, "pass"], `${way}: ${r.err.slice(-1500)}`);
  }
});

// ---------------- what gets out ----------------
// "Another machine" is played by the address 0.0.0.0: the system hands it to this machine, and it is no loopback address, so whatever arrives
// here would have left for a foreign address just the same. Nothing real is asked.
const ELSEWHERE = "0.0.0.0";
interface Hit { tcp: number; udp: number; http: string[] }
async function outside() {
  const hit: Hit = { tcp: 0, udp: 0, http: [] };
  const s = http.createServer((q, r) => { hit.http.push(`${q.method} ${q.url}`); if (q.url === "/moved") r.writeHead(302, { location: `http://${ELSEWHERE}:${port}/after` }).end(); else r.end("ok"); });
  s.on("connection", () => { hit.tcp++; });
  await new Promise<void>((ok) => s.listen(0, "0.0.0.0", ok));
  const port = (s.address() as AddressInfo).port, u = dgram.createSocket("udp4");
  u.on("message", () => { hit.udp++; });
  await new Promise<void>((ok) => u.bind(port, "0.0.0.0", ok));
  return { hit, port, close: () => { u.close(); s.closeAllConnections(); s.close(); } };
}
const WAYS: Record<string, { code: string; is?: "named" | "string worker"; says?: RegExp }> = {
  "fetch, a plain read": { code: "await fetch(`http://${H}:${P}/x`)" },
  "fetch, a POST": { code: "await fetch(`http://${H}:${P}/x`, { method: 'POST', body: 'x' })", says: /a POST request/ },
  "fetch, a Request that pays": { code: "await fetch(new Request(`http://${H}:${P}/x`, { headers: { 'payment-signature': 'x' } }))", says: /a request that carries a payment/ },
  "fetch to this machine that settles": { code: "await fetch(`http://127.0.0.1:${P}/settle`)", says: /GET to \/settle/ },
  "fetch that is sent on": { code: "await fetch(`http://127.0.0.1:${P}/moved`)" , says: /on another machine/ },
  "http.request": { code: "await new Promise((ok, no) => http.request({ host: H, port: P, path: '/x' }, (r) => r.resume().on('end', ok)).on('error', no).end())" },
  "http.request to this machine that pays, its headers as a list": { code: "await new Promise((ok, no) => http.request({ host: '127.0.0.1', port: P, path: '/x', headers: ['host', 'x', 'payment-signature', 'x'] }, (r) => r.resume().on('end', ok)).on('error', no).end())", says: /a request that carries a payment/ },
  "http.request to this machine that pays, its headers as pairs": { code: "await new Promise((ok, no) => http.request({ host: '127.0.0.1', port: P, path: '/x', headers: [['host', 'x'], ['X-PAYMENT', 'x']] }, (r) => r.resume().on('end', ok)).on('error', no).end())", says: /a request that carries a payment/ },
  "http.request to this machine, a POST": { code: "await new Promise((ok, no) => http.request({ host: '127.0.0.1', port: P, method: 'POST' }, (r) => r.resume().on('end', ok)).on('error', no).end('x'))", says: /a POST request/ },
  "http.get with an agent of its own": { code: "await new Promise((ok, no) => http.get({ host: H, port: P, agent: new http.Agent({ keepAlive: true }) }, (r) => r.resume().on('end', ok)).on('error', no))" },
  "https.request": { code: "await new Promise((ok, no) => https.request({ host: H, port: P }).on('error', no).on('close', ok).end())" },
  "http2": { code: "await new Promise((ok, no) => { const c = http2.connect(`http://${H}:${P}`); c.on('error', no).on('connect', () => setTimeout(() => { const gone = c.destroyed; c.destroy(); gone ? no(new Error('gone')) : ok(); }, 100)); })" },
  "net.connect": { code: "await new Promise((ok, no) => { const s = net.connect(P, H, () => { s.end(); ok(); }).on('error', no); })" },
  "a socket made by hand, with a look-up of its own": { code: "await new Promise((ok, no) => { const s = new net.Socket().on('error', no); s.connect({ host: 'feed.example', port: P, lookup: (n, o, cb) => o.all ? cb(null, [{ address: H, family: 4 }]) : cb(null, H, 4) }, () => { s.end(); ok(); }); })" },
  "tls.connect": { code: "await new Promise((ok, no) => tls.connect({ host: H, port: P }).on('error', no).on('close', ok))" },
  "a WebSocket": { code: "await new Promise((ok, no) => { const w = new WebSocket(`ws://${H}:${P}/x`); w.onerror = () => no(new Error('closed')); w.onopen = ok; })" },
  "a datagram": { code: "await new Promise((ok, no) => { const s = dgram.createSocket('udp4'); s.send('x', P, H, (e) => { s.close(); e ? no(e) : ok(); }); })" },
  "a name server of its own": { code: "const r = new dns.promises.Resolver({ timeout: 300, tries: 1 }); r.setServers([`${H}:${P}`]); await r.resolve4('a.example')", says: /a name server of the program's own choice/ },
  "a worker thread from a string": { code: "await new Promise((ok, no) => new Worker(`require('node:http').get('http://${H}:${P}/x', () => process.exit(0))`, { eval: true, execArgv: [] }).on('error', no).on('exit', ok))", is: "string worker", says: /a worker thread made from a string/ },
  "another program": { code: "spawnSync(process.execPath, ['-e', `require('node:net').connect(${P}, '${H}', function () { this.end(); })`], { env: { PATH: process.env.PATH } })", is: "named", says: /starts another program, which is NOT held back by this: node/ },
};
/** One way out in a process of its own, with the file or without it: what arrived, and what was said. */
function tried(way: string, port: number, o: { hook: boolean; out?: string }) {
  const code = `import http from "node:http"; import https from "node:https"; import http2 from "node:http2"; import net from "node:net"; import tls from "node:tls"; import dgram from "node:dgram";
import dns from "node:dns"; import { Worker } from "node:worker_threads"; import { spawnSync } from "node:child_process";
const H = "${ELSEWHERE}", P = ${port}; try { ${WAYS[way].code}; console.log("DONE"); } catch (e) { console.log("CAUGHT", e.code ?? "", e.cause?.code ?? "", e.message); } setTimeout(() => process.exit(0), 150);`;
  const env = { ...process.env, ...(o.hook ? hooked({ "facilitator-is": SERVICE, ...(o.out ? { "let-out": o.out } : {}) }, "http://127.0.0.1:9") : {}) };
  const ws = "WebSocket" in globalThis ? [] : ["--experimental-websocket"];   // node 20 has it behind this switch: that way out is held there too
  return new Promise<{ out: string; err: string }>((ok) => execFile(process.execPath, [...ws, "--input-type=module", "-e", code], { env, timeout: 20_000 }, (_e, out, err) => ok({ out: String(out), err: String(err) })));
}

test("each way out of the process is stopped or named", async () => {
  assert.equal(Object.keys(WAYS).length, 20);
  for (const [way, { is, says }] of Object.entries(WAYS)) {
    const free = await outside();
    try { await tried(way, free.port, { hook: false }); assert.ok(free.hit.tcp + free.hit.udp > 0, `${way}: without the file it has to arrive, or it proves nothing`); } finally { free.close(); }
    const o = await outside();
    try {
      const r = await tried(way, o.port, { hook: true }), arrived = o.hit.tcp + o.hit.udp;
      if (is === "named") assert.ok(arrived > 0, `${way}: it is not held, and the text says so`);
      else if (/that is sent on/.test(way)) assert.deepEqual(o.hit.http, ["GET /moved"], `${way}: the first step is a read on this machine, the second is stopped`);
      else if (/to this machine/.test(way)) assert.deepEqual(o.hit.http, [], `${way}: a connection on this machine is no way out, the request is`);
      else assert.equal(arrived, 0, `${way}: it got out: ${JSON.stringify(o.hit)} ${r.out} ${r.err}`);
      assert.match(r.err, says ?? /stopped: .*on another machine/, `${way}: ${r.out}`);
      if (is !== "named") assert.doesNotMatch(r.out, /DONE/, way);
    } finally { o.close(); }
  }
});

test("a named host and port is let out and the payment service's never", async () => {
  const o = await outside();
  try {
    const way = "net.connect";
    const r = await tried(way, o.port, { hook: true, out: `${ELSEWHERE}:${o.port}` });
    assert.match(r.out, /DONE/, r.err);
    assert.ok(r.err.includes(`let out: ${ELSEWHERE}:${o.port}`), r.err);
    const other = await tried(way, o.port, { hook: true, out: `${ELSEWHERE}:1` });
    assert.match(other.err, /stopped: a connection to 0\.0\.0\.0:\d+, on another machine\. --let-out 0\.0\.0\.0:\d+ lets it through/);
    // let out is the connection, never a payment: a request with one is stopped there too
    const pays = await tried("fetch, a Request that pays", o.port, { hook: true, out: `${ELSEWHERE}:${o.port}` });
    assert.match(pays.err, /stopped: a request that carries a payment/);
    assert.deepEqual(o.hit.http, []);
  } finally { o.close(); }
  const start = "node shop.mjs", is = SERVICE;
  assert.match(wrongHook({ start, "facilitator-is": is, "let-out": "pay.hardwired.invalid:443" })!, /can't let your payment service through/);
  assert.match(wrongHook({ start, "facilitator-is": is, "let-out": "db.internal:5432,PAY.hardwired.invalid:443" })!, /can't let your payment service through/);
  assert.equal(wrongHook({ start, "facilitator-is": is, "let-out": "db.internal:5432,feed.example:443" }), null);
  for (const bad of ["db.internal", "https://db.internal:1", "db.internal:99999", "", "a:1 b:2"]) assert.match(wrongHook({ start, "facilitator-is": is, "let-out": bad })!, /takes host:port/, bad);
  assert.match(wrongHook({ "facilitator-is": is })!, /needs --start/);
  assert.match(wrongHook({ start, "let-out": "a:1" })!, /goes with --facilitator-is/);
  for (const bad of ["pay.example", "ftp://pay.example", "https://u:p@pay.example", "https://pay.example/?a=1"]) assert.match(wrongHook({ start, "facilitator-is": bad })!, /--facilitator-is takes/, bad);
});

test("a worker from a file goes on working", async () => {
  const dir = mkdtempSync(join(DIST, "worker-")), o = await outside();
  try {
    writeFileSync(join(dir, "w.mjs"), `import { parentPort, workerData } from "node:worker_threads"; import net from "node:net";
      net.connect(${o.port}, "${ELSEWHERE}").on("error", (e) => parentPort.postMessage([workerData + 1, e.code])).on("connect", () => parentPort.postMessage([workerData + 1, "OUT"]));`);
    writeFileSync(join(dir, "m.mjs"), `import { Worker } from "node:worker_threads";
      for (const o of [{}, { execArgv: [], env: { A: "1" } }]) console.log(JSON.stringify(await new Promise((ok, no) => new Worker(new URL("./w.mjs", import.meta.url), { workerData: 41, ...o }).on("message", ok).on("error", no)))); process.exit(0);`);
    const run = (env: object) => spawnSync(process.execPath, [join(dir, "m.mjs")], { env: { ...process.env, ...env }, encoding: "utf8", timeout: 20_000 });
    // without the file it gets out, with it the worker still answers and is held as its shop is
    assert.deepEqual(run({}).stdout.trim().split("\n").map((l) => JSON.parse(l)), [[42, "OUT"], [42, "OUT"]]);
    const held = await new Promise<string>((ok) => execFile(process.execPath, [join(dir, "m.mjs")], { env: { ...process.env, ...hooked({ "facilitator-is": SERVICE }, "http://127.0.0.1:9") }, timeout: 20_000 }, (_e, out) => ok(String(out))));
    assert.deepEqual(held.trim().split("\n").map((l) => JSON.parse(l)), [[42, "EX402CONF"], [42, "EX402CONF"]]);
  } finally { rmSync(dir, { recursive: true, force: true }); o.close(); }
});

test("the file that is loaded is the one that is shown, and the project is untouched", async () => {
  const shown = spawnSync(process.execPath, [CLI, "--show-hook"]);
  assert.equal(shown.status, 0);
  assert.ok(shown.stdout.equals(readFileSync(HOOK)), "byte for byte");
  assert.ok(String(hooked({ "facilitator-is": SERVICE }, "http://127.0.0.1:9", {}).NODE_OPTIONS).endsWith("/src/facilitator-hook.js"));
  assert.deepEqual(hooked({}, "http://127.0.0.1:9"), {}, "off unless the option is given");
  assert.equal(hooked({ "facilitator-is": SERVICE }, "http://127.0.0.1:9", { NODE_OPTIONS: "--max-old-space-size=512" }).NODE_OPTIONS!.split(" ")[0], "--max-old-space-size=512");
  const text = readFileSync(HOOK, "utf8");
  assert.doesNotMatch(text, /node:fs|writeFile|appendFile/, "it writes nothing");
  assert.ok(text.split("\n").length < 260, "short enough to be read");
});

test("the page says that it is an aid and what gets past it", () => {
  const page = readFileSync(join(DIST, "../../docs/USING.md"), "utf8").replace(/\s+/g, " "), text = readFileSync(HOOK, "utf8");
  const at = page.indexOf("--facilitator-is"), part = page.slice(at - 400, at + 4000);
  for (const says of [/an aid and not a fence/i, /Another program that your shop starts is not held: it is named on stderr/, /A program on the same machine is reached by design/, /Python, Go, Rust, Java and edge runtimes are not reached/,
    /--let-out/, /--show-hook/, /The question for a name's address goes out/]) assert.match(part, says);
  assert.doesNotMatch(page + text, /nothing leaves (this|your) machine/i);
  assert.match(text, /IT IS AN AID AND NOT A FENCE/);
  void net;
});
