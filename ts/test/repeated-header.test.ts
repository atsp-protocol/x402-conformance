// R43: a seller's error answer repeats no payment header and no Authorization header it was sent. On the small example server
// (ts/example/gap-server.ts), sound and with both faults; on the stock examples; on a shop of this file that repeats the value in one way at a
// time; and from the command line, where a warning fails no run and the log of --log holds none of the values.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startStockExpress } from "../example/express-server.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startStockHono } from "../example/hono-server.js";
import { startExample } from "../example/server.js";
import { CATALOG } from "../src/catalog.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { probeRepeatedHeader, R43, REPEATED_MIN, repeats, secretsOf } from "../src/repeated-header.js";
import { freePort } from "./ports.js";
import "./test-pay-to.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "..", "src", "cli.js");
const NETS: Network[] = [BASE_SEPOLIA, DEVNET];
type Shop = { url: string; close(): Promise<void> };

async function grade(start: (facilitator: string) => Promise<Shop>, network: Network, timeoutMs = 10_000) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const [r] = await probeRepeatedHeader(s.url, double, { network, timeoutMs });
    assert.deepEqual([r.check, r.severity, double.mode], [R43, "warning", "reference"]);
    return { r, d: r.detail as any, status: r.status };
  } finally { await s.close(); await double.close(); }
}
const gap = (fault: GapFault, network: Network) => grade((f) => startGapServer(f, fault, network), network);

test("R43 control: the small example server repeats nothing it was sent", async () => {
  for (const network of NETS) {
    const { status, d } = await gap("", network);
    assert.equal(status, "pass", JSON.stringify(d));
    assert.deepEqual(d.answers.map((a: any) => [a.header, a.status, a.looked_at]), [["PAYMENT-SIGNATURE", 402, true], ["PAYMENT-SIGNATURE", 409, true],
      ["PAYMENT-SIGNATURE", 400, true], ["X-PAYMENT", 402, true], ["Authorization", 402, true]]);
  }
});

test("R43 catches a server whose error answers repeat the payment header", async () => {
  for (const network of NETS) {
    const { status, d } = await gap("repeats_payment", network);
    assert.equal(status, "fail", JSON.stringify(d));
    assert.deepEqual(d.repeated.map((x: any) => [x.header, x.status, x.where, x.whole]), [["PAYMENT-SIGNATURE", 402, "the body", true],
      ["PAYMENT-SIGNATURE", 409, "the body", true], ["PAYMENT-SIGNATURE", 400, "the body", true], ["X-PAYMENT", 402, "the body", true]]);
    assert.match(d.error, /PAYMENT-SIGNATURE in the body of the 402 to a payment that \/verify refuses/);
  }
});

test("R43 catches a server whose error answers repeat the Authorization header", async () => {
  for (const network of NETS) {
    const { status, d } = await gap("repeats_authorization", network);
    assert.equal(status, "fail", JSON.stringify(d));
    assert.deepEqual(d.repeated.map((x: any) => [x.header, x.status, x.where]), [["Authorization", 402, "the body"]]);
  }
});

test("R43 control: the stock examples and the hardened one repeat nothing", async () => {
  for (const network of NETS) for (const start of [(f: string) => startExample(f, "", 0, network), (f: string) => startStockExpress(f, network),
    (f: string) => startStockHono(f, network), (f: string) => startHardenedServer(f, network)]) {
    const { status, d } = await grade(start, network);
    assert.equal(status, "pass", JSON.stringify(d));
    assert.ok(d.answers.length === 5 && d.answers.every((a: any) => a.looked_at), "every answer was looked at");
  }
});

/** What a shop writes into its error answer, from the value it was sent and the payment inside it (null when there is none). */
type Says = (sent: string, payment: any) => { body?: string; headers?: Record<string, string>; status?: number; silent?: boolean };
const b64 = (x: unknown) => Buffer.from(typeof x === "string" ? x : JSON.stringify(x)).toString("base64");
/** Asks nobody and refuses everything: only its words count here. */
async function shop(network: Network, says: Says) {
  const evm = network === BASE_SEPOLIA, sent: string[] = [];
  const offer = { scheme: "exact", network, amount: "1000", maxTimeoutSeconds: 60, payTo: evm ? "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf" : "9hSR6S7WPtxmTojgo6GG3k4yDPecgJY292j7xrsUGWBu",
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    extra: evm ? { name: "USDC", version: "2" } : { feePayer: "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS" } };
  const server = http.createServer((q, r) => {
    const got = String(q.headers["payment-signature"] ?? q.headers["x-payment"] ?? q.headers.authorization ?? "");
    const required = { "payment-required": b64({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/paid" }, accepts: [offer] }) };
    if (!got) { r.writeHead(402, required); return void r.end("{}"); }
    sent.push(got);
    let payment: any = null;
    try { payment = JSON.parse(Buffer.from(got, "base64").toString()); } catch { /* one of the made-up values */ }
    const out = says(got, payment);
    if (out.silent) return void q.socket.destroy();
    r.writeHead(out.status ?? 402, { ...required, ...out.headers });
    r.end(out.body ?? "{}");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { sent, url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
const secret = (payment: any) => String(payment.payload.signature ?? payment.payload.transaction);

test("R43 finds the value however it is written, in the body or a header, and never hands it on", async () => {
  const ways: Record<string, [Says, RegExp]> = {
    "as it was": [(v) => ({ body: `bad header: ${v}`, status: 500 }), /the body/],
    "URL-encoded": [(v) => ({ body: `/pay?h=${encodeURIComponent(v)}` }), /the body/],
    "HTML-escaped": [(v) => ({ body: `<pre>${v.replace(/[+/=]/g, (c) => `&#x${c.charCodeAt(0).toString(16)};`)}</pre>`, headers: { "content-type": "text/html" } }), /the body/],
    "JSON-escaped": [(v) => ({ body: JSON.stringify({ error: v }).replace(/\//g, "\\/").replace(/[+=]/g, (c) => `\\u00${c.charCodeAt(0).toString(16)}`) }), /the body/],
    "in the PAYMENT-REQUIRED header": [(v) => ({ headers: { "payment-required": b64({ x402Version: 2, error: `cannot read ${v}`, accepts: [] }) } }), /the header payment-required/],
    "in a header of its own": [(v) => ({ headers: { "x-debug": v } }), /the header x-debug/],
    "in the Location of a redirect": [(v) => ({ status: 303, headers: { location: `/login?back=${encodeURIComponent(v)}` } }), /the header location/],
    "on a 200 without a PAYMENT-RESPONSE": [(v) => ({ status: 200, body: `{"error":"${v}"}` }), /the body/],
  };
  for (const network of NETS) for (const [name, [says, where]] of Object.entries(ways)) {
    let s!: Awaited<ReturnType<typeof shop>>;
    const { r, d } = await grade(async () => (s = await shop(network, says)), network);
    assert.deepEqual([r.status, d.repeated?.length], ["fail", 5], `${network} ${name}: ${JSON.stringify(d)}`);
    for (const x of d.repeated) assert.match(x.where, where, name);
    const said = JSON.stringify(r);
    assert.equal(s.sent.length, 5);
    for (const v of s.sent) for (const reading of [v, Buffer.from(v, "base64").toString(), v.replace("Bearer ", "")]) {
      assert.ok(!said.includes(reading) && repeats(said, [reading.slice(-80)]) === null, `${name}: the result holds a value that was sent`);
    }
  }
});

test("R43 finds the signature or the signed transaction alone, and a piece of it", async () => {
  for (const network of NETS) for (const [cut, whole] of [[(s: string) => s, true], [(s: string) => s.slice(5, 5 + REPEATED_MIN), false]] as [(s: string) => string, boolean][]) {
    const { status, d } = await grade(() => shop(network, (_v, p) => ({ body: p ? JSON.stringify({ error: "refused", got: cut(secret(p)) }) : "{}" })), network);
    assert.equal(status, "fail");
    assert.deepEqual(d.repeated.map((x: any) => [x.header, x.whole]), [["PAYMENT-SIGNATURE", whole], ["PAYMENT-SIGNATURE", whole]]);
  }
});

test("R43 control: a payment's name, its terms, a hash, a short piece and the start of the header are no repetition", async () => {
  const named: Says = (v, p) => ({ body: JSON.stringify({ error: "refused", sha256: createHash("sha256").update(v).digest("hex"),
    header_starts: v.startsWith("Bearer") ? v.slice(0, 16) : `${v.slice(0, 120)}...`, length: v.length,
    ...(p ? { ...p.payload.authorization, accepted: p.accepted, resource: p.resource, piece: `${secret(p).slice(0, REPEATED_MIN - 1)}...` } : {}) }) });
  for (const network of NETS) {
    const { status, d } = await grade(() => shop(network, named), network);
    assert.equal(status, "pass", JSON.stringify(d));
  }
});

test("R43 looks at no served answer, and grades nothing when an answer is missing or nothing is payable", async () => {
  const sold = await grade(() => shop(BASE_SEPOLIA, (v) => ({ status: 200, body: v, headers: { "payment-response": b64({ success: true }) } })), BASE_SEPOLIA);
  assert.equal(sold.status, "unsupported", "nothing was looked at, so nothing passes");
  assert.match(sold.d.reason, /every request was served/);
  assert.ok(sold.d.answers.every((a: any) => a.looked_at === false && /PAYMENT-RESPONSE/.test(a.reason)));
  const silent = await grade(() => shop(BASE_SEPOLIA, (v) => (v.startsWith("Bearer") ? { silent: true } : {})), BASE_SEPOLIA);
  assert.deepEqual([silent.status, silent.d.answers.at(-1).looked_at], ["unsupported", false]);
  assert.match(silent.d.reason, /not every request was answered/);
  const none = await grade(async (f) => { const s = await startGapServer(f, ""); return { ...s, url: `${s.base}/missing` }; }, BASE_SEPOLIA);
  assert.equal(none.status, "unsupported");
  assert.match(none.d.error, /did not answer 402 with an exact offer/);
});

test("the limit of a repetition, and the part of a header that is secret", () => {
  const s = "k3+Q/9aZ=".repeat(8) + "Zm9vYmFyYmF6", at = (n: number, from = 7) => `x ${s.slice(from, from + n)} y`;
  assert.equal(repeats(at(REPEATED_MIN), [s]), "part");
  assert.equal(repeats(at(REPEATED_MIN - 1), [s]), null);
  assert.equal(repeats(`x${s}y`, [s]), "whole");
  assert.equal(repeats(b64(encodeURIComponent(s)), [s]), "whole", "one way inside another");
  assert.equal(repeats("a%zz &#99999999; &nope; \\u12 %%%", [s]), null, "broken escapes are read as they stand");
  const header = b64({ public: "p".repeat(60), signature: "S".repeat(60) }), [inner, part] = secretsOf(header, "S".repeat(60));
  assert.equal(inner, "S".repeat(60));
  assert.ok(header.includes(part) && Buffer.from(part, "base64").toString() === "S".repeat(Buffer.from(part, "base64").length) && part.length >= 72);
});

async function cli(fault: string, flags: string[]) {
  const port = await freePort();
  const r = await new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`,
    "--port", "0", "--timeout", "4", ...flags, "--start", `node ${path.join(HERE, "start-example.js")} gap ${fault}`.trim()],
  { timeout: 120_000, encoding: "utf8", maxBuffer: 1 << 26, env: { ...process.env, PORT: String(port) } },
  (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
  const doc = JSON.parse(r.out.slice(Math.max(r.out.lastIndexOf('{"tool"'), r.out.indexOf("{")))) as { results: (Result & { severity?: string })[]; skipped?: { id: string; needs: string }[] };
  return { ...doc, code: r.code, r43: doc.results.find((x) => x.check.startsWith("R43 ")) };
}

test("probe --extended runs R43 as a warning: the run stays green, and --log writes none of the values", async () => {
  assert.deepEqual([CATALOG.R43.profile, CATALOG.R43.listing], ["security-profile", false]);
  for (const [fault, header] of [["repeats_payment", "PAYMENT-SIGNATURE"], ["repeats_authorization", "Authorization"]]) {
    const plain = await cli(fault, []);
    assert.deepEqual([plain.code, plain.r43], [0, undefined], "without the flag it is not run, and the build passes");
    const log = path.join(mkdtempSync(path.join(tmpdir(), "repeated-")), "log.jsonl"), run = await cli(fault, ["--extended", "--log", log]);
    assert.deepEqual([run.r43?.status, run.r43?.severity, run.code], ["fail", "warning", 0], JSON.stringify(run.r43));
    assert.equal((run.r43!.detail as any).repeated[0].header, header);
    // the entries of R43 are the only ones that hide a payment header: five requests in a row, the last with an Authorization header
    const lines = readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l)).slice(1);
    const last = lines.findIndex((l) => l.request_headers?.some(([k]: string[]) => k === "authorization")), mine = lines.slice(last - 4, last + 1);
    for (const l of mine) for (const [k, v] of l.request_headers) if (/^(payment-signature|x-payment|authorization)$/.test(k)) assert.equal(v, "(not written)", k);
    assert.equal(mine.filter((l) => /^\(not written/.test(l.body)).length, fault === "repeats_payment" ? 4 : 1);
  }
});
test("a long run of one letter, as an unsigned Solana transaction holds, is no repetition", () => {
  const tx = `AQ${"A".repeat(85)}Zm9vYmFyMTIzNDU2Nzg5MHF3ZXJ0eXVpb3Bhc2Rm`;
  assert.equal(repeats(`<img src="data:image/gif;base64,R0lGODlh${"A".repeat(60)}">`, [tx]), null);
  assert.equal(repeats(`got ${tx.slice(-30)}`, [tx]), "part");
  assert.equal(repeats(`got ${tx}`, [tx]), "whole");
});
