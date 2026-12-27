// XC-431: an address that gives no answer is not graded, and is no pass. The same words as tests/test_no_answer.py.
import { test, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import net from "node:net";
import { execFile } from "node:child_process";
import { checkPaymentRequired } from "../src/resource.js";
import { freePort } from "./ports.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const OFFER = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const LIMIT = 2000, LATE = 1000;   // the late answer comes one second before the limit

const seller = http.createServer((q, s) => {
  const path = q.url ?? "/", status = path.startsWith("/status/") ? Number(path.slice(8)) : 402;
  const terms = { x402Version: 2, resource: { url: `http://${q.headers.host}${path}` }, accepts: [OFFER] };
  if (path === "/headers") { s.writeHead(402, { "PAYMENT-REQUIRED": "A".repeat(20_000) }); s.end("{}"); return; }
  if (path === "/cut") { s.writeHead(402, { "content-length": "50" }); s.write("{}"); setTimeout(() => s.destroy(), 50); return; }
  setTimeout(() => {
    s.writeHead(status, status === 402 ? { "PAYMENT-REQUIRED": Buffer.from(JSON.stringify(terms)).toString("base64") } : {});
    s.end("{}");
  }, path === "/late" ? LATE : 0);
});
const open = new Set<net.Socket>();
const silent = net.createServer((c) => { open.add(c); c.on("error", () => {}); });
const listen = (s: net.Server) => new Promise<string>((ok) => s.listen(0, "127.0.0.1", () => ok(`http://127.0.0.1:${(s.address() as net.AddressInfo).port}`)));
const [shop, mute] = await Promise.all([listen(seller), listen(silent)]);
after(() => { for (const c of open) c.destroy(); silent.close(); seller.closeAllConnections(); seller.close(); });

const ask = async (url: string) => {
  const report = await checkPaymentRequired(url, { timeoutMs: LIMIT });
  return { report, first: report.results[0], detail: report.results[0].detail as Record<string, unknown> };
};
const command = (url: string) => new Promise<{ code: number; err: string }>((ok) => {
  execFile(process.execPath, [CLI, "resource", "--url", url, "--timeout", String(LIMIT / 1000)], { timeout: 30_000 },
    (e, _out, err) => ok({ code: e ? Number(e.code ?? 1) : 0, err: String(err) }));
});

test("an address that gives no answer is not graded and the result says how long it was waited for", async () => {
  const quiet = await ask(`${mute}/paid`);
  assert.deepEqual([quiet.first.check.slice(0, 3), quiet.first.pass, quiet.first.status], ["P1 ", false, "unsupported"]);
  assert.equal(quiet.detail.not_graded, "no answer in 2 s");
  assert.ok(Number(quiet.detail.waited_s) >= 1.9 && Number(quiet.detail.waited_s) < 10, String(quiet.detail.waited_s));
  assert.deepEqual([quiet.report.results.length, quiet.report.summary.failed, quiet.report.summary.unsupported], [1, 0, true]);
  const free = `http://127.0.0.1:${await freePort()}`;   // nobody listens there, and no other program is handed this number
  assert.equal((await ask(`${free}/paid`)).detail.not_graded, "the connection was refused");
  assert.equal((await ask("http://127.0.0.1:9/paid")).detail.not_graded, "Node opens no connection to this port, so nothing was sent");
  assert.equal((await ask("http://no-such-name.invalid/paid")).detail.not_graded, "the name does not resolve");
  const cli = await command(`${free}/paid`);
  assert.equal(cli.code, 2, cli.err);
  assert.match(cli.err, /gave no answer \(the connection was refused\), so nothing was graded there \(exit 2\)/);
});

test("an answer one second before the limit is graded", async () => {
  const late = await ask(`${shop}/late`);
  assert.deepEqual([late.first.pass, late.first.status], [true, "pass"]);
  assert.ok(late.report.results.length > 1);
});

test("a wrong answer and any other status fail as before", async () => {
  for (const status of [200, 500, 503]) {
    const got = await ask(`${shop}/status/${status}`);
    assert.deepEqual([got.first.pass, got.first.status, got.detail.not_graded], [false, "fail", undefined], String(status));
  }
  assert.equal((await ask(`${shop}/status/404`)).first.status, "not_applicable");
  const cut = await ask(`${shop}/cut`);   // a status came and the body broke off: an answer that can't be read
  assert.deepEqual([cut.first.status, cut.detail.not_graded, cut.detail.http], ["fail", undefined, 402], "the status that came is told");
  assert.equal((await command(`${shop}/status/200`)).code, 1);
});

test("headers too large for Node are a failed P6 as before", async () => {
  const big = await ask(`${shop}/headers`);
  assert.deepEqual([big.report.results.length, big.first.check.slice(0, 3), big.first.status], [1, "P6 ", "fail"]);
});
