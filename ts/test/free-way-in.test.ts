// R11e's second way in: from an address that is free, by an encoded separator and dot segments, to a paid route. On the binding example, sound and with
// each fault, on small sites of this file that look like a fault and are none, and from the command line.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startBindingServer, type BindingFault } from "../example/binding-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { probeBinding } from "../src/binding.js";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { freeWayIn } from "../src/free-way-in.js";
import { NO_WORD, SHUT, shutShop, speechless } from "./shut-shop.js";
import "./test-pay-to.js";

const NETS = [BASE_SEPOLIA, DEVNET] as const;
const WAYS = ["..%2F", "%2e%2e%2F", "..%5C", "..%252F"];
async function grade(base: (facilitator: string) => Promise<{ base: string; close(): Promise<void> }>, network: string = BASE_SEPOLIA, more: object = {}, paid = "/expensive") {
  const d = await startDouble(0), s = await base(d.url);
  try {
    const rs = await probeBinding({ free: { url: `${s.base}/free`, paid: s.base + paid }, ...more }, d, network);
    const r = rs.find((x) => x.check.startsWith("R11e "));
    return { r: r!, said: (r?.detail as any)?.from_a_free_address, warning: (r?.detail as any)?.warning as string | undefined, sold: d.successes.length };
  } finally { await s.close(); await d.close(); }
}
const example = (fault: BindingFault, network: string) => (f: string) => startBindingServer(f, fault, network);

test("R11e catches a wall that lets everything below a free address through to the paid route", async () => {
  for (const network of NETS) {
    const { r, said } = await grade(example("free_prefix", network), network);
    assert.equal(r?.status, "fail", JSON.stringify(r));
    assert.deepEqual(said.unpaid_goods_at, ["..%2F", "%2e%2e%2F", "..%5C"].map((w) => `/free/${w}expensive`));
    assert.match((r.detail as any).error, /got the paid content without a payment/);
  }
});

test("R11e warns of a wall that sells the paid route at a cheaper price below a free address", async () => {
  for (const network of NETS) {
    const { r, said, warning, sold } = await grade(example("cheap_prefix", network), network);
    assert.equal(r?.status, "pass", JSON.stringify(r));
    assert.match(warning ?? "", /sold the paid content for less than its own address asks/);
    assert.deepEqual([said.cheaper_at, sold], ["/free/..%2Fexpensive", 2], "one purchase shows it");
  }
});

test("R11e control: the paid route is served when it is paid, the free address stays free, and no way leads from one to the other", async () => {
  for (const network of NETS) {
    const { r, said, warning, sold } = await grade(example("", network), network);
    assert.deepEqual([r?.status, warning, sold], ["pass", undefined, 1], JSON.stringify(r));
    assert.deepEqual([said.free, said.paid_route, Object.keys(said.statuses)], [200, 402, WAYS.map((w) => `/free/${w}expensive`)]);
  }
  // with --param beside it both are in one line, and one of them red is red
  const both = await grade(example("decoded_match", BASE_SEPOLIA), BASE_SEPOLIA, {});
  assert.equal(both.r.status, "pass");
});

/** The sound example behind a front that answers what lies below /free itself. */
const site = (below: (at: string, paid: boolean, terms: (amount: string) => string) => { status: number; body: string; headers?: Record<string, string> } | null) => async (f: string) => {
  const s = await startBindingServer(f, "", BASE_SEPOLIA);
  const front = http.createServer(async (q, r) => {
    const h = q.headers["payment-signature"] as string | undefined, own = await fetch(`${s.base}/expensive`), required = JSON.parse(Buffer.from(own.headers.get("payment-required")!, "base64").toString());
    const got = q.url!.startsWith("/free") ? below(q.url!, !!h, (amount) => Buffer.from(JSON.stringify({ ...required, accepts: required.accepts.map((a: any) => ({ ...a, amount })) })).toString("base64")) : null;
    if (got) return void r.writeHead(got.status, { "content-type": "application/json", ...got.headers }).end(got.body);
    const up = await fetch(s.base + q.url, { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(up.headers);
    for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
    r.writeHead(up.status, headers).end(await up.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(front.address() as AddressInfo).port}`, close: async () => { front.closeAllConnections(); front.close(); await s.close(); } };
};

test("R11e: one page below the free address, and other goods there at a price of their own, are no fault", async () => {
  const page = await grade(site((at) => ({ status: 200, body: '{"content":"expensive content"}'.replace("expensive", at === "/free" ? "free" : "expensive") })));
  assert.deepEqual([page.r?.status, page.warning], ["pass", undefined], JSON.stringify(page.r));   // everybody gets it at any address there
  const other = await grade(site((at) => (at === "/free" ? null : { status: 200, body: '{"content":"a leaflet"}' })));
  assert.deepEqual([other.r?.status, other.warning], ["pass", undefined], JSON.stringify(other.r));
  const cheap = await grade(site((at, paid, terms) => (at === "/free" ? null : paid ? { status: 200, body: '{"content":"a small thing"}' } : { status: 402, body: "{}", headers: { "payment-required": terms("1000") } })));
  assert.deepEqual([cheap.r?.status, cheap.warning, cheap.said.cheaper_at], ["pass", undefined, undefined], JSON.stringify(cheap.r));
});

test("R11e: an amount or a token that is no amount and no token, below the free address or at the paid route, ends no run", async () => {
  const odd: any[] = ["lots", "", "-1", "0.5", "1e3", "9".repeat(400), null, 7, {}, [], { toString: 1 }];
  for (const amount of odd) {
    const r = await grade(site((at, paid, terms) => (at === "/free" ? null : { status: paid ? 200 : 402, body: '{"content":"a small thing"}', headers: (paid ? {} : { "payment-required": terms(amount) }) as Record<string, string> })));
    assert.deepEqual([r.r?.status, r.warning, r.sold], ["pass", undefined, 1], `${JSON.stringify(amount)}: ${JSON.stringify(r.r)}`);
  }
  // the paid route's own offer, on Solana, where nothing is signed for an amount
  for (const more of [{ amount: "lots" }, { amount: null }, { amount: { toString: 1 } }, { asset: { toString: 1 } }, { asset: 5 }]) {
    const d = await startDouble(0), s = await startBindingServer(d.url, "", DEVNET);
    const required = JSON.parse(Buffer.from((await fetch(`${s.base}/expensive`)).headers.get("payment-required")!, "base64").toString());
    const terms = (x: object) => ({ "payment-required": Buffer.from(JSON.stringify({ ...required, accepts: [{ ...required.accepts[0], ...x }] })).toString("base64") });
    const front = http.createServer(async (q, r) => {
      const h = q.headers["payment-signature"] as string | undefined;
      if (q.url === "/free") return void r.writeHead(200).end("free");
      if (h) {   // it settles whatever it is paid with, and has other goods below /free
        const paymentPayload = JSON.parse(Buffer.from(h, "base64").toString());
        await fetch(`${d.url}/settle`, { method: "POST", body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: paymentPayload.accepted }) });
        return void r.writeHead(200).end(q.url === "/expensive" ? "the dear goods" : "a small thing");
      }
      r.writeHead(402, { "content-type": "application/json", ...terms(q.url === "/expensive" ? more : { amount: "1" }) }).end("{}");
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    const base = `http://127.0.0.1:${(front.address() as AddressInfo).port}`;
    try {
      const r = (await probeBinding({ free: { url: `${base}/free`, paid: `${base}/expensive` } }, d, DEVNET)).find((x) => x.check.startsWith("R11e "));
      assert.deepEqual([r?.status, d.successes.length], ["pass", 1], `${JSON.stringify(more)}: ${JSON.stringify(r)}`);
    } finally { front.closeAllConnections(); front.close(); await s.close(); await d.close(); }
  }
});

test("R11e: a free address that asks for money, and a paid route that can't be paid, leave it open", async () => {
  const d = await startDouble(0), s = await startBindingServer(d.url, "", BASE_SEPOLIA), bad = await startBindingServer(d.url, "refuse_paid", BASE_SEPOLIA);
  try {
    for (const [free, paid, why] of [[`${s.base}/cheap`, `${s.base}/expensive`, /free address did not answer 2xx/], [`${s.base}/free`, `${s.base}/free`, /did not answer 402/],
      [`${bad.base}/free`, `${bad.base}/expensive`, /was not served and settled/]] as const) {
      const r = (await probeBinding({ free: { url: free, paid } }, d, BASE_SEPOLIA)).find((x) => x.check.startsWith("R11e "));
      assert.equal(r?.status, "unsupported", JSON.stringify(r));
      assert.match((r!.detail as any).reason, why);
    }
  } finally { await s.close(); await bad.close(); await d.close(); }
});

const CLI = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src", "cli.js");
const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, "probe", ...args], { timeout: 60_000, encoding: "utf8", maxBuffer: 1 << 26 },
  (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));
test("--free goes with a paid route of the same server, and nothing is sent without one", async () => {
  const at = "http://127.0.0.1:1";
  for (const args of [["--free", `${at}/free`], ["--resource", `${at}/paid`, "--free", "http://127.0.0.1:2/free"], ["--resource", `${at}/paid`, "--free", "free"], ["--resource", `${at}/paid`, "--free", `${at}/`]]) {
    const r = await cli(args);
    assert.equal(r.code, 2, args.join(" "));
    assert.match(r.err, /--free takes a free address of the same server as --resource \(or --expensive\), with a path of its own/);
  }
});

test("R11e holds in a flow where the money moves before the handler runs", async () => {
  const { r, warning, sold } = await grade((f) => startFlowServer(f, "", BASE_SEPOLIA), BASE_SEPOLIA, {}, "/upfront");
  assert.deepEqual([r?.status, warning, sold], ["pass", undefined, 1], JSON.stringify(r));
});

test("R11e: a shop that says nothing of itself is not graded, and neither is one whose answer below the free address is no word", async () => {
  for (const status of SHUT) {
    const d = await startDouble(0), s = await shutShop(status);
    try { assert.equal((await freeWayIn({ url: s.url.replace("paid", "free"), paid: s.url }, d, { network: BASE_SEPOLIA, timeoutMs: 300 })).status, "unsupported", String(status)); } finally { await s.close(); await d.close(); }
  }
  for (const status of NO_WORD) {
    const { r } = await grade(async (f) => {
      const b = await startBindingServer(f, "", BASE_SEPOLIA), s = await speechless({ url: `${b.base}/free`, close: b.close }, ({ path: at }) => (at.startsWith("/free/..%252F") ? status : null));
      return { base: new URL(s.url).origin, close: s.close };
    });
    assert.equal(r?.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
    assert.match((r!.detail as any).reason, /^no word at \/free\/\.\.%252Fexpensive \(/);
  }
});
