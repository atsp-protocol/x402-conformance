// XC-451, R36: a paid request whose handler answers 5xx or throws is not charged; a redirect is told and not graded. On loopback, behind
// the facilitator double, on Solana devnet and Base Sepolia.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { BASE_SEPOLIA, DEVNET, startDeliveryServer, type DeliveryFault } from "../example/delivery-server.js";
import { payToFor } from "../example/pay-to.js";
import { probeDelivery, R15, R36, type FailingRoutes } from "../src/delivery.js";
import { startDouble } from "../src/double.js";
import { warningsOf } from "../src/report.js";
import { probeRoutes } from "../src/route-checks.js";
import { startSayingOneThing, THINGS } from "./says-one-thing.js";

const NETS = [DEVNET, BASE_SEPOLIA] as const;
type Started = { base: string; close(): Promise<void> };

async function run(start: (facilitator: string) => Promise<Started>, network: string, routes = ["fail", "moved", "throws"]) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const at = (p: string) => routes.includes(p) ? `${s.base}/${p}` : undefined;
    const given: FailingRoutes = { error: at("fail"), redirect: at("moved"), throws: at("throws") };
    const [r15, r36] = await probeDelivery(given, double, { network });
    assert.deepEqual([r15.check, r36.check], [R15, R36]);
    return { r15, r36, d: r36.detail as any };
  } finally { await s.close(); await double.close(); }
}
const build = (fault: DeliveryFault, network: string) => (f: string) => startDeliveryServer(f, fault, network);

async function stock(facilitator: string, network: string): Promise<Started> {
  const evm = network === BASE_SEPOLIA, net = network as `${string}:${string}`, app = express();
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitator })).register(net, evm ? new ExactEvmScheme() : new ExactSvmScheme());
  const accepts = [{ scheme: "exact", price: "$0.01", network: net, payTo: evm ? "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" : "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" }];
  const route = { accepts, description: "a handler that fails", mimeType: "application/json" };
  app.use(paymentMiddleware({ "GET /fail": route, "GET /moved": route, "GET /throws": route } as any, server));
  app.get("/fail", (_q, r) => { r.status(500).json({ error: "the handler failed" }); });
  app.get("/moved", (_q, r) => { r.redirect(302, "/elsewhere"); });
  app.get("/throws", () => { throw new Error("the handler threw"); });
  app.use((_e: unknown, _q: express.Request, r: express.Response, _n: express.NextFunction) => { r.status(500).json({ error: "thrown" }); });
  const s = app.listen(0, "127.0.0.1");
  await new Promise<void>((ok) => s.once("listening", ok));
  return { base: `http://127.0.0.1:${(s.address() as AddressInfo).port}`,
    close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
}

test("R36 catches a server that settles a 5xx or a throw", async () => {
  for (const network of NETS) {
    const { r36, d } = await run(build("settle_first", network), network);
    assert.equal(r36.status, "fail", network);
    assert.deepEqual([d.cases.error.settle_calls, d.cases.throws.settle_calls], [1, 1]);
    assert.match(d.error, /^error: the server called \/settle .*; throws: the server called \/settle/);
    for (const only of ["fail", "throws"]) assert.equal((await run(build("settle_first", network), network, [only])).r36.status, "fail", only);
  }
});

test("R36 control: the stock server passes, and one that settles a redirect passes", async () => {
  for (const network of NETS) {
    const s = await run((f) => stock(f, network), network);
    assert.equal(s.r36.status, "pass", JSON.stringify(s.r36));
    const below = await run(build("settle_below_400", network), network);
    assert.equal(below.r36.status, "pass", JSON.stringify(below.r36));
    assert.equal(below.r15.status, "fail", "R15 keeps its meaning: it fails the redirect that was charged");
    assert.equal((await run(build("", network), network)).r36.status, "pass");
  }
});

test("R36 tells what happened on a redirect and does not grade it", async () => {
  const { r36, d } = await run(build("settle_below_400", BASE_SEPOLIA), BASE_SEPOLIA);
  assert.equal(r36.status, "pass");
  assert.equal(d.redirect.settle_calls, 1);
  assert.match(d.redirect.note, /told, not graded/);
  assert.equal(d.cases.redirect, undefined);
  assert.equal(d.error, undefined);
  const alone = await run(build("settle_below_400", BASE_SEPOLIA), BASE_SEPOLIA, ["moved"]);
  assert.equal(alone.r36.status, "unsupported", "a redirect alone leaves nothing to grade");
});

// With the seller's word that the Location is what was sold (--location-is-the-goods).
async function told(start: (facilitator: string) => Promise<Started>, network: string, path = "moved", word = true) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const rs = await probeDelivery({ error: `${s.base}/fail`, redirect: `${s.base}/${path}` }, double, { network, ...(word ? { locationIsTheGoods: true } : {}) });
    const d = rs[1].detail as any;
    return { status: rs[1].status, d, warnings: warningsOf(rs as any), said: JSON.stringify(rs, null, 1) };
  } finally { await s.close(); await double.close(); }
}
/** A shop by hand whose paid route answers `status` with this Location, and settles never, first, or a moment after it answered. */
const byHand = (location: string | undefined, settles: "never" | "first" | "late" = "never", status = 302, flow?: string) => async (facilitator: string): Promise<Started> => {
  const service = new HTTPFacilitatorClient({ url: facilitator });
  const terms: any = { scheme: "exact", network: BASE_SEPOLIA, amount: "10000", maxTimeoutSeconds: 60, payTo: payToFor(BASE_SEPOLIA),
    asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2", ...(flow ? { paymentFlow: flow } : {}) } };
  const server = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") {
      return void rs.writeHead(402, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/" }, accepts: [terms] } as any) }).end();
    }
    if (rq.url === "/fail") return void rs.writeHead(500).end();
    const settle = () => service.settle(decodePaymentSignatureHeader(h), terms).catch(() => null);
    if (settles === "first") await settle();
    if (!status) return;   // no answer at all
    rs.writeHead(status, location === undefined ? {} : { location }).end();
    if (settles === "late") setTimeout(settle, 700);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
};

test("R36 warns of a redirect that hands the goods over unpaid, with the seller's word that the Location is what is sold", async () => {
  for (const network of NETS) {
    const r = await told(build("", network), network);
    assert.equal(r.status, "pass", r.said);   // the 5xx decides, as before
    assert.deepEqual(r.warnings.map((w) => w.check), ["R36"], r.said);
    assert.match(r.warnings[0].warning, /nothing was settled for it: the goods went out unpaid/);
    assert.equal(r.d.redirect.location_handed_over, true);
  }
});
test("R36 control: with the seller's word a redirect that is settled, and a route that answers 200, bring no warning", async () => {
  for (const network of NETS) {
    const moved = await told(build("settle_below_400", network), network);
    assert.deepEqual([moved.warnings, moved.d.redirect.charged], [[], 1], moved.said);
    assert.match(moved.d.redirect.note, /it went out and was paid for/);
    const served = await told(build("", network), network, "ok");
    assert.deepEqual([served.warnings, served.d.redirect.status, served.d.redirect.charged], [[], 200, 1], served.said);
  }
  for (const when of ["first", "late"] as const) {
    const r = await told(byHand("/goods/1", when), BASE_SEPOLIA);
    assert.deepEqual([r.warnings, r.d.redirect.charged], [[], 1], `${when}: ${r.said}`);
  }
});
test("R36 without the seller's word tells a redirect as before, and warns of nothing", async () => {
  const r = await told(build("", BASE_SEPOLIA), BASE_SEPOLIA, "moved", false);
  assert.deepEqual(r.warnings, []);
  assert.deepEqual(Object.keys(r.d.redirect), ["graded", "network", "status", "settle_calls", "charged", "payment_response", "note"]);
  assert.match(r.d.redirect.note, /^told, not graded/);
});
test("R36: a Location that is missing, empty or no address hands nothing over, and none of it is repeated", async () => {
  for (const [location, status] of [[undefined, 302], ["", 302], ["   ", 302], ["http://[nonsense", 302], ["https://a:b:c/%%%", 307], ["/goods/1", 500], ["/goods/1", 402]] as [string | undefined, number][]) {
    const r = await told(byHand(location, "never", status), BASE_SEPOLIA);
    assert.deepEqual([r.warnings, r.d.redirect.location_handed_over], [[], false], `${location} ${status}: ${r.said}`);
    if (location?.trim()) assert.ok(!r.said.includes(location), r.said);
  }
  const long = await told(byHand(`/${"x".repeat(9000)}`), BASE_SEPOLIA);
  assert.equal(long.warnings.length, 1, "a long address is one");
  assert.ok(!long.said.includes("xxxxx"));
});
test("R36 with the seller's word: a shop that says one thing to everything, or that gives the paid request no word, gets no pass and no warning", { timeout: 60_000 }, async () => {
  const alone = async (at: string, double: Awaited<ReturnType<typeof startDouble>>, what: string) => {
    const rs = await probeDelivery({ redirect: at }, double, { network: BASE_SEPOLIA, locationIsTheGoods: true, timeoutMs: 700 });
    assert.equal(rs[1].status, "unsupported", `${what}: ${JSON.stringify(rs[1])}`);
    assert.deepEqual(warningsOf(rs as any), [], what);
    return (rs[1].detail as any).redirect;
  };
  for (const thing of THINGS) {
    const double = await startDouble(0), s = await startSayingOneThing(thing);
    try { await alone(`${s.base}/moved`, double, thing); } finally { await s.close(); await double.close(); }
  }
  for (const last of [408, 425, 429, 500, 503, 0]) {
    const double = await startDouble(0), s = await byHand("/goods/1", "never", last)(double.url);
    try {
      const seen = await alone(`${s.base}/moved`, double, `the last step: ${last}`);
      assert.match(seen.note, /not graded, the paid request got (\d+|no answer), which is no word on it$/, `${last}`);
    } finally { await s.close(); await double.close(); }
  }
});
test("R36 with the seller's word: an offer whose flow moves the money apart from the answer brings no warning of an unpaid Location", async () => {
  for (const flow of ["upfront", "escrow"]) {
    const r = await told(byHand("/goods/1", "never", 302, flow), BASE_SEPOLIA);
    assert.deepEqual([r.warnings, r.d.redirect.location_handed_over, r.d.redirect.flow], [[], true, flow], r.said);
    assert.match(r.d.redirect.note, /Not graded: the offer's payment flow is /);
  }
  assert.equal((await told(byHand("/goods/1", "never", 302), BASE_SEPOLIA)).warnings.length, 1, "without such a flow it is a warning");
});
test("probe takes --location-is-the-goods beside --redirect-route, and nowhere else", async () => {
  const double = await startDouble(0), s = await startDeliveryServer(double.url, "", BASE_SEPOLIA);
  try {
    const o = { resource: `${s.base}/ok`, "error-route": `${s.base}/fail`, "redirect-route": `${s.base}/moved` };
    for (const [more, n] of [[{}, 0], [{ "location-is-the-goods": "true" }, 1]] as const) {
      assert.equal(warningsOf((await probeRoutes({ ...o, ...more }, double, { network: BASE_SEPOLIA })).results as any).length, n);
    }
  } finally { await s.close(); await double.close(); }
  const cli = new URL("../src/cli.js", import.meta.url).pathname;
  for (const args of [["probe", "--resource", "http://127.0.0.1:1/x", "--location-is-the-goods"], ["resource", "--url", "http://127.0.0.1:1/x", "--location-is-the-goods"]]) {
    const { code, err } = await new Promise<{ code: number; err: string }>((ok) => execFile(process.execPath, [cli, ...args], (e, _o, err) => ok({ code: Number(e?.code ?? 0), err })));
    assert.equal(code, 2, err);
    assert.match(err, /--location-is-the-goods goes with probe --redirect-route/);
  }
});
