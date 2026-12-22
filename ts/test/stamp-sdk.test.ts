// XC-399: a stamp in the 402 of the stock @x402/express server, bought from by the stock @x402/fetch client, behind the
// facilitator double on loopback. Every key is made in this process and dropped with it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import type { AddressInfo } from "node:net";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { x402Client } from "@x402/core/client";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { ExactEvmScheme as ExactServer } from "@x402/evm/exact/server";
import { ExactEvmScheme as ExactClient } from "@x402/evm";
import { wrapFetchWithPayment } from "@x402/fetch";
import { privateKeyToAccount, generatePrivateKey } from "viem/accounts";
import { startDouble, type Double } from "../src/double.js";
import { STAMP_HEADER_MAX, STAMP_KEY, STAMP_SCHEMA, stampExtension, stampHeaderBytes, stampHook, type Stamp, type StampCheck, type StampKeys } from "../src/stamp.js";

const NET = "eip155:84532" as const, PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const k = generateKeyPairSync("ed25519");
const KEYS: StampKeys = { schema: "x402-conformance.stamp-keys/1", withdrawn: [],
  keys: [{ kid: "s1", x: (k.publicKey.export({ format: "jwk" }) as any).x, from: "2020-01-01T00:00:00Z", until: "2099-01-01T00:00:00Z" }] };
const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
const b64 = (v: unknown) => Buffer.from(JSON.stringify(v)).toString("base64url");
function stamp(url: string, change: Partial<Stamp> = {}): string {
  const u = new URL(url), now = Date.now();
  const body: Stamp = { schema: STAMP_SCHEMA, id: "st_0123456789abcdef", target_origin: u.origin, endpoint: u.pathname, method: "GET",
    recipients: [{ network: NET, payTo: PAY_TO }], suite_version: "2.1.0", source_commit: "a".repeat(40), catalogue_sha256: "b".repeat(64),
    passed: ["P1"], not_applicable: [], settlement_status: "not_run", run_at: iso(now - 7200_000), repository: "github.com/shop/api",
    run_sha256: "c".repeat(64), issued_at: iso(now - 3600_000), expires_at: iso(now + 86_400_000), ...change };
  const text = `${b64({ alg: "Ed25519", kid: "s1" })}.${b64(body)}`;
  return `${text}.${sign(null, Buffer.from(text), k.privateKey).toString("base64url")}`;
}

interface Shop { url: string; use(jws: string | null, register?: boolean): void; close(): Promise<void> }
/** A stock server. `use` puts another stamp into its 402, as a seller does who renews one and starts again. */
async function shop(double: Double): Promise<Shop> {
  let app: express.Express = express();
  const http = await new Promise<import("node:http").Server>((ok) => { const h = express().use((q, r) => app(q, r)).listen(0, "127.0.0.1", () => ok(h)); });
  const url = `http://127.0.0.1:${(http.address() as AddressInfo).port}/paid`;
  return { url,
    use(jws, register = true) {
      const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: double.url })).register(NET, new ExactServer());
      const s = jws ? stampExtension(jws) : null;
      if (s && register) server.registerExtension(s.extension);
      app = express();
      app.use(paymentMiddleware({ "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network: NET, payTo: PAY_TO }],
        description: "d", mimeType: "application/json", ...(s ? { extensions: s.declaration } : {}) } }, server));
      app.get("/paid", (_q, r) => { r.json({ content: "paid content" }); });
    },
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }) };
}
type Hook = ReturnType<typeof stampHook>;
/** The stock client, and what it sent. */
function buyer(hook?: Hook, onPay?: (header: string) => Promise<void> | void) {
  const client = new x402Client().register(NET, new ExactClient(privateKeyToAccount(generatePrivateKey())));
  if (hook) client.onBeforePaymentCreation(hook);
  const sent: string[] = [];
  const f: typeof fetch = async (i, o) => {
    const h = new Request(i as any, o).headers.get("payment-signature");
    if (h) { sent.push(h); await onPay?.(h); }
    return fetch(i, o);
  };
  return { fetch: wrapFetchWithPayment(f, client), sent };
}
async function run(f: (s: Shop, d: Double) => Promise<void>): Promise<void> {
  const d = await startDouble(0), s = await shop(d);
  try { await f(s, d); } finally { await s.close(); await d.close(); }
}
const echoed = (header: string) => JSON.parse(Buffer.from(header, "base64").toString()).extensions?.[STAMP_KEY]?.info?.stamp;

test("the stock express server sends the stamp and the stock client pays as before", () => run(async (s, d) => {
  s.use(null);
  assert.equal((await buyer().fetch(s.url)).status, 200, "without a stamp");
  const jws = stamp(s.url);
  s.use(jws);
  const unpaid = await fetch(s.url);
  assert.equal(unpaid.status, 402);
  const pr: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required")!);
  assert.deepEqual(pr.extensions[STAMP_KEY], stampExtension(jws).declaration[STAMP_KEY]);
  const b = buyer();
  const r = await b.fetch(s.url);
  assert.deepEqual([r.status, await r.json()], [200, { content: "paid content" }]);
  assert.equal(echoed(b.sent[0]), jws, "the client sends the extension back, as the specification asks");
  assert.equal(d.successes.length, 2);
}));

test("a payment begun under the old stamp still settles after the seller renews it", () => run(async (s, d) => {
  const old = stamp(s.url), renewed = stamp(s.url, { id: "st_fedcba9876543210" });
  s.use(old);
  const b = buyer(undefined, () => s.use(renewed));   // the seller renews between the 402 and the payment
  const r = await b.fetch(s.url);
  assert.equal(r.status, 200, r.headers.get("payment-required") ?? "");
  assert.equal(echoed(b.sent[0]), old);
  assert.deepEqual([b.sent.length, d.successes.length], [1, 1]);
  // it is the registered part that does it: a seller who only puts the member into the route loses that sale
  s.use(old, false);
  const c = buyer(undefined, () => s.use(renewed, false));
  const lost = await c.fetch(s.url).then((x) => x.status, () => 0);
  assert.notEqual(lost, 200);
  assert.equal(d.successes.length, 1);
}));

test("the hook reports by default and stops nothing", () => run(async (s, d) => {
  const seen: StampCheck[] = [];
  const hook = stampHook({ url: s.url, keys: KEYS, onAnswer: (c) => seen.push(c) });
  s.use(stamp(s.url));
  assert.equal((await buyer(hook).fetch(s.url)).status, 200);
  s.use(null);
  assert.equal((await buyer(hook).fetch(s.url)).status, 200);
  s.use(stamp("https://other.example/paid"));
  assert.equal((await buyer(hook).fetch(s.url)).status, 200);
  assert.deepEqual(seen.map((c) => c.answer), ["valid", "none", "other site"]);
  assert.equal(d.successes.length, 3);
  assert.equal((await buyer(stampHook({ url: s.url, keys: KEYS })).fetch(s.url)).status, 200, "nobody has to listen");
}));

test("the hook never takes the address from the 402 and a second site is not valid under it", () => run(async (one, d) => {
  const two = await shop(d);
  try {
    const seen: string[] = [];
    const hook = stampHook({ url: one.url, keys: KEYS, onAnswer: (c) => seen.push(c.answer) });
    one.use(stamp(one.url));
    two.use(stamp(two.url));   // a good stamp of its own, and its 402 names its own address in resource.url
    const b = buyer(hook);
    await b.fetch(one.url);
    await b.fetch(two.url);
    assert.deepEqual(seen, ["valid", "other site"]);
    two.use(stamp(one.url));   // the first site's stamp, shown by the second: the hook cannot see where it was asked
    const strict = stampHook({ url: two.url, keys: KEYS, requireValid: true });
    const before = d.successes.length;
    await assert.rejects(buyer(strict).fetch(two.url), /other site/);
    assert.equal(d.successes.length, before);
  } finally { await two.close(); }
}));

test("the hook stops the payment for every answer but valid when the buyer asks for that", () => run(async (s, d) => {
  const hook = (o: object = {}) => stampHook({ url: s.url, keys: KEYS, requireValid: true, ...o });
  const good = stamp(s.url), [h, p, sig] = good.split(".");
  const cases: [string, string | null, Hook][] = [
    ["none", null, hook()], ["altered", `${h}.${p}.${sig[0] === "A" ? "B" : "A"}${sig.slice(1)}`, hook()],
    ["unreadable", `${b64({ alg: "none" })}.${p}.${sig}`, hook()], ["unknown key", good, hook({ keys: { ...KEYS, keys: [] } })],
    ["withdrawn", good, hook({ keys: { ...KEYS, withdrawn: ["st_0123456789abcdef"] } })],
    ["expired", good, hook({ now: new Date(Date.now() + 2 * 86_400_000) })], ["not yet valid", good, hook({ now: new Date(Date.now() - 86_400_000) })],
    ["other site", stamp("https://other.example/paid"), hook()], ["other address", good, hook({ method: "POST" })],
    ["other recipient", stamp(s.url, { recipients: [{ network: NET, payTo: "0x34a2c31888db8b2EaE797Eb4F5EB4f89f09Ba801" }] }), hook()],
    ["site not compared", good, hook({ url: "" })]];
  for (const [answer, jws, at] of cases) {
    s.use(jws);
    const b = buyer(at);
    await assert.rejects(b.fetch(s.url), new RegExp(`x402-conformance stamp: ${answer}:`), answer);
    assert.equal(b.sent.length, 0, `${answer}: nothing was signed and sent`);
  }
  assert.equal(d.successes.length, 0);
  s.use(good);
  assert.equal((await buyer(hook()).fetch(s.url)).status, 200, "a valid one is let through");
}));

test("the whole extension stays under 2048 bytes in the header", () => run(async (s) => {
  // every id the live run grades, three recipients and names of an ordinary length
  const all = { passed: ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10", "P11", "P13", "P15", "R16a"], not_applicable: ["P12", "P14"],
    method: "POST", target_origin: "https://api.shop.example", endpoint: "/v1/report", repository: "github.com/shop-example/api",
    recipients: [{ network: NET, payTo: PAY_TO }, { network: "eip155:8453", payTo: PAY_TO },
      { network: "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", payTo: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" }] };
  const size = async (j: string | null) => { s.use(j); return (await fetch(s.url)).headers.get("payment-required")!.length; };
  const [ordinary, full] = [stamp(s.url), stamp(s.url, all)];
  const [bare, small, big] = [await size(null), await size(ordinary), await size(full)];
  console.log(`header bytes: the ordinary stamp ${small - bare}, a full one ${big - bare}`);
  assert.ok(small > bare && big - bare < STAMP_HEADER_MAX, `${big - bare} bytes`);
  for (const [j, real] of [[ordinary, small - bare], [full, big - bare]] as const) {
    assert.ok(stampHeaderBytes(j) >= real && stampHeaderBytes(j) <= real + 24, `counted ${stampHeaderBytes(j)}, sent ${real}`);
  }
  // one that is longer never gets into a 402
  const long = stamp(s.url, { ...all, endpoint: `/v1/${"b".repeat(200)}` });
  assert.throws(() => stampExtension(long), /would take \d+ bytes .* less than 2048/);
}));
