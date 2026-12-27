// R49: after a row of malformed payment headers a sound payment is served as before. On the small example server, sound and with the fault, on the other
// sellers of this repository, and behind a front that shuts a caller out for a while.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startStockExpress } from "../example/express-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startStockHono } from "../example/hono-server.js";
import { startExample } from "../example/server.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import { MALFORMED_HEADERS } from "../src/header.js";
import { probeStillSells, R49 } from "../src/still-sells.js";
import { NO_WORD, SHUT, shutShop } from "./shut-shop.js";
import "./test-pay-to.js";

const NETS: Network[] = [BASE_SEPOLIA, DEVNET], MANY = Object.keys(MALFORMED_HEADERS).length;
type Shop = { url: string; close(): unknown };
async function grade(start: (facilitator: string) => Promise<Shop>, network: Network = BASE_SEPOLIA) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const rs = await probeStillSells(s.url, double, { network, timeoutMs: 3_000 });
    assert.deepEqual(rs.map((r) => [r.check, r.severity]), [[R49, "warning"]]);
    assert.equal(double.mode, "reference");
    return { status: rs[0].status as string, d: rs[0].detail as any, sold: double.successes.length };
  } finally { await s.close(); await double.close(); }
}

test("R49 control: the small example server, the stock examples and the hardened one still sell after the malformed headers", async () => {
  for (const network of NETS) for (const [name, start] of Object.entries({ gap: (f: string) => startGapServer(f, "", network), example: (f: string) => startExample(f, "", 0, network),
    express: (f: string) => startStockExpress(f, network), hono: (f: string) => startStockHono(f, network), hardened: (f: string) => startHardenedServer(f, network) })) {
    const { status, d, sold } = await grade(start, network);
    assert.equal(status, "pass", `${name} on ${network}: ${JSON.stringify(d)}`);
    assert.deepEqual([d.before, d.malformed, d.after, d.told, sold], [200, MANY, 200, undefined, 2], name);
  }
});

test("R49 catches a server that sells nothing more after a malformed payment header", async () => {
  for (const network of NETS) {
    const { status, d } = await grade((f) => startGapServer(f, "stops_after_a_bad_header", network), network);
    assert.equal(status, "fail", JSON.stringify(d));
    assert.deepEqual([d.before, d.after, d.once_more], [200, 503, 503]);
    assert.match(d.error, /no sound payment was served any more/);
  }
});

/** The sound server behind a front that counts malformed headers and then does something to every paid request. */
const front = (then: (bad: number, header: string | undefined) => { status: number; body?: string; headers?: Record<string, string> } | "cut" | null) => async (f: string): Promise<Shop> => {
  const s = await startGapServer(f, "", BASE_SEPOLIA);
  let bad = 0;
  const server = http.createServer(async (q, r) => {
    const h = q.headers["payment-signature"] as string | undefined;
    const got = h === undefined ? null : then(bad, h);
    if (h !== undefined) { try { if (!JSON.parse(Buffer.from(h, "base64").toString()).payload) bad++; } catch { bad++; } }
    if (got === "cut") return void q.socket.destroy();
    if (got) return void r.writeHead(got.status, { "content-type": "application/json", ...got.headers }).end(got.body ?? "{}");
    const up = await fetch(s.url, { headers: h ? { "payment-signature": h } : {} }), headers = Object.fromEntries(up.headers);
    for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
    r.writeHead(up.status, headers).end(await up.text());
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, close: async () => { server.closeAllConnections(); server.close(); await s.close(); } };
};

test("R49: a server that shuts a caller out after many bad requests is told as that, and is not warned", async () => {
  for (const [name, then] of Object.entries({
    "429": (bad: number) => (bad >= 5 ? { status: 429 } : null),
    "a refusal that names a limit": (bad: number) => (bad >= MANY ? { status: 403, body: '{"error":"Too many invalid requests, blocked for 10 minutes"}' } : null),
    "a time to come back": (bad: number) => (bad >= MANY ? { status: 503, headers: { "retry-after": "60" } } : null),
    "429 to the bad ones, 403 afterwards": (bad: number, h: string | undefined) => (bad >= MANY ? { status: 403 } : bad >= 8 && h ? { status: 429 } : null) })) {
    const { status, d } = await grade(front(then));
    assert.equal(status, "not_applicable", `${name}: ${JSON.stringify(d)}`);
    assert.match(d.reason, /shuts a caller out/, name);
  }
});

test("R49: a server that is gone is caught, one that is back at the second try is told, and one that never sold is not graded", async () => {
  const gone = await grade(front((bad) => (bad >= MANY ? "cut" : null)));
  assert.deepEqual([gone.status, gone.d.after, gone.d.once_more], ["fail", 0, 0], JSON.stringify(gone.d));
  let tries = 0;
  const back = await grade(front((bad) => (bad >= MANY && ++tries === 1 ? { status: 500 } : null)));
  assert.deepEqual([back.status, back.d.after, back.d.once_more], ["pass", 500, 200], JSON.stringify(back.d));
  assert.match(back.d.told, /first sound payment after them was not served, and the next one was/);
  const never = await grade(front(() => ({ status: 402 })));
  assert.deepEqual([never.status, never.d.malformed], ["unsupported", undefined], JSON.stringify(never.d));
  assert.equal((await grade((f) => startExample(f, "no_such_offer", 0, BASE_SEPOLIA).then((s) => ({ url: `${s.url}/nothing`, close: s.close })))).status, "unsupported");
});

test("R49 holds in every flow: money that moves before the handler, and money that moves after the answer", async () => {
  const upfront = await grade(async (f) => { const s = await startFlowServer(f, "", BASE_SEPOLIA); return { url: `${s.base}/upfront`, close: s.close }; });
  const late = await grade((f) => startGapServer(f, "settle_late", BASE_SEPOLIA));
  for (const { status, d } of [upfront, late]) assert.deepEqual([status, d.before, d.after], ["pass", 200, 200], JSON.stringify(d));
});

test("R49: a shop that says nothing of itself is not graded, and one that gives no word after the malformed headers never passes", async () => {
  for (const status of SHUT) {
    const double = await startDouble(0), s = await shutShop(status);
    try { assert.equal((await probeStillSells(s.url, double, { network: BASE_SEPOLIA, timeoutMs: 300 }))[0].status, "unsupported", String(status)); } finally { await s.close(); await double.close(); }
  }
  // a wait is no word, and a limit is within the server's right; a failure or silence, twice, where the same payment was sold a moment before, is what this check asks about
  const want: Record<number, string> = { 408: "unsupported", 425: "unsupported", 429: "not_applicable", 500: "fail", 503: "fail", 0: "fail" };
  for (const status of NO_WORD) {
    const { status: said, d } = await grade(front((bad) => (bad < MANY ? null : status === 0 ? "cut" : { status })));
    assert.equal(said, want[status], `${status}: ${JSON.stringify(d)}`);
  }
});
