// XC-156: no live probe follows a redirect. Each probe family, each client check's upstream request, the library entry
// points called without a fetch option, and R24's header check are pointed at a loopback target that answers 302 to a
// second loopback server. The second server must receive nothing, and the target must have seen the request in question
// (so a test cannot pass because the request was never sent). A 3xx is graded "unsupported" with the redirect in the
// detail, and never a failure for the redirect.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { describe, test } from "node:test";
import { DEVNET, DOUBLE_FEE_PAYER, startDouble } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { probe } from "../src/probe.js";
import { probeRetry } from "../src/retry.js";
import { probeHead } from "../src/head.js";
import { probeFlows } from "../src/flow.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { probePending } from "../src/pending.js";
import { probeCacheLeak } from "../src/cache.js";
import { probeAbort } from "../src/abort.js";
import { checkA2aMirrorsHttp, checkDiscovery } from "../src/discovery.js";
import { probeSiwx } from "../src/siwx.js";
import { probeBinding } from "../src/binding.js";
import { checkClientHandles402 } from "../src/client-status.js";
import { checkClientOfferPolicy } from "../src/client-offers.js";
import { checkClientKeepsV2 } from "../src/client-version.js";
import { checkClientRejectsPaymentRequiredContent } from "../src/client-content.js";
import { checkClientReportsPrice } from "../src/client-price.js";
import { checkClientRedirect } from "../src/client-redirect.js";
import { checkClientHeaderEncoding } from "../src/client-header.js";
import { checkClientEchoesExtensions } from "../src/client-echo.js";
import { checkClientStopsPaying } from "../src/client-repeat.js";
import { checkPaymentRequired, fetch402 } from "../src/resource.js";
import { probeMalformedHeader } from "../src/header.js";
import { McpSession } from "../src/mcp-transport.js";

interface Server { url: string; base: string; seen: { method: string; path: string; paid: boolean }[]; close(): Promise<void> }

async function listen(handler: http.RequestListener, seen: Server["seen"]): Promise<Server> {
  const s = http.createServer((rq, rs) => {
    seen.push({ method: rq.method ?? "", path: rq.url ?? "",
      paid: !!(rq.headers["payment-signature"] ?? rq.headers["x-payment"]) });
    rq.resume();
    rq.on("end", () => handler(rq, rs));
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  return { url: `${base}/paid`, base, seen,
    close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
}

/** The server a redirect points at. It must never be reached. */
const elsewhere = () => listen((_q, rs) => { rs.writeHead(200, { "content-type": "application/json" }); rs.end('{"content":"x"}'); }, []);

const offer = (url: string, amount = "10000", extra: Record<string, unknown> = {}, extensions?: Record<string, unknown>) => ({
  x402Version: 2, resource: { url, mimeType: "application/json" }, ...(extensions ? { extensions } : {}),
  accepts: [{ scheme: "exact", network: DEVNET, amount, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: DOUBLE_FEE_PAYER, ...extra } }],
});

/** "all": every request is answered 302 to `to`. "paid": an unpaid request gets a 402 offer (priced per path, `extra`
 * added) and any request carrying PAYMENT-SIGNATURE or X-PAYMENT is answered 302 to `to`. "after-first": the first
 * request gets the 402 offer and every later one a 302 (a client check's own GET, then its forwarded requests). */
async function target(mode: "all" | "paid" | "after-first", to: string,
    opts: { price?: (path: string) => string; extra?: Record<string, unknown>; extensions?: Record<string, unknown> } = {}):
    Promise<Server> {
  const seen: Server["seen"] = [];
  return listen((rq, rs) => {
    const paid = !!(rq.headers["payment-signature"] ?? rq.headers["x-payment"]);
    const redirect = mode === "all" || (mode === "paid" && paid) || (mode === "after-first" && seen.length > 1);
    if (redirect) { rs.writeHead(302, { location: `${to}/moved` }); return rs.end(); }
    const path = rq.url ?? "/";
    const pr = offer(`http://127.0.0.1${path}`, opts.price?.(path) ?? "10000", opts.extra, opts.extensions);
    rs.writeHead(402, { "content-type": "application/json",
      "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") });
    rs.end(JSON.stringify(pr));
  }, seen);
}

const ids = (rs: Result[]) => rs.map((r) => `${r.check.split(" ")[0]}:${r.status}`);
/** Every result is unsupported and names the redirect it met, or (for a probe that grades other things first) no result
 * passes or fails because of a request the probe did not send. */
function gradedAsRedirect(rs: Result[], to: string) {
  assert.ok(rs.length > 0);
  for (const r of rs) {
    assert.equal(r.status, "unsupported", `${r.check}: ${JSON.stringify(r.detail)}`);
    assert.equal(r.pass, false);
    const red = (r.detail as any)?.redirect;
    assert.equal(red?.status, 302, JSON.stringify(r.detail));
    assert.equal(red?.location, `${to}/moved`);
    assert.match(String(red?.reason), /does not follow redirects/);
  }
}

type Family = { name: string; run(url: string, d: Awaited<ReturnType<typeof startDouble>>): Promise<Result[]>;
  extra?: Record<string, unknown>; extensions?: Record<string, unknown>; paidSite?: boolean };
// R12 and R13 send their paid requests only on a route that declares payment-identifier (XC-136).
const PAYMENT_ID = { "payment-identifier": { info: { required: false },
  schema: { type: "object", properties: { required: { type: "boolean" }, id: { type: "string" } } } } };
const FAMILIES: Family[] = [
  { name: "retry", run: (u, d) => probeRetry(u, d, { network: DEVNET, clientTimeoutMs: 200, settleDelayMs: 300 }), paidSite: true },
  { name: "head", run: (u, d) => probeHead(u, d, { network: DEVNET, timeoutMs: 5000 }), paidSite: true },
  { name: "flow", run: (u, d) => probeFlows(u, d, { network: DEVNET }), extra: { paymentFlow: "upfront" }, paidSite: true },
  { name: "concurrency", run: (u, d) => probeParallel(u, d, { network: DEVNET, parallel: 2 }), extensions: PAYMENT_ID,
    paidSite: true },
  { name: "pending", run: (u, d) => probePending(u, d, { network: DEVNET, timeoutMs: 5000, retries: 1 }), paidSite: true },
  { name: "cache", run: (u, d) => probeCacheLeak(u, d, { network: DEVNET, timeoutMs: 5000 }), paidSite: true },
  { name: "abort", run: (u, d) => probeAbort(u, d, { network: DEVNET }), paidSite: true },
  { name: "discovery", run: (u) => checkA2aMirrorsHttp({ httpUrl: u, a2aUrl: u, text: "x" } as any, { timeoutMs: 5000 }) },
  { name: "siwx", run: (u, d) => probeSiwx(u, d, { timeoutMs: 5000 } as any) },
  { name: "probe", run: (u, d) => probe(u, d, { network: DEVNET, deadlineMs: 5000 }), paidSite: true },
  { name: "binding", run: (u, d) => probeBinding({ cheap: u, expensive: u.replace("/paid", "/dear") }, d, DEVNET), paidSite: true },
];

describe("nofollow", { concurrency: 4 }, () => {
  const noFollowClient = async (url: string) => fetch(url, { redirect: "manual" });
  for (const f of FAMILIES) {
    test(`nofollow: probe ${f.name}: a route that answers 302 is unsupported with the redirect, and nothing reaches its Location`,
      async () => {
        const away = await elsewhere();
        const t = await target("all", away.base);
        const d = await startDouble(0);
        try {
          const rs = await f.run(t.url, d);
          assert.ok(t.seen.length >= 1, "the target was asked");
          assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
          gradedAsRedirect(rs, away.base);
        } finally { await t.close(); await away.close(); await d.close(); }
      });
    if (f.paidSite) {
      test(`nofollow: probe ${f.name}: a 302 on the paid request sends nothing, PAYMENT-SIGNATURE included, to its Location`,
        async () => {
          const away = await elsewhere();
          const t = await target("paid", away.base,
            { extra: f.extra, extensions: f.extensions, price: (p) => (p.startsWith("/dear") ? "20000" : "10000") });
          const d = await startDouble(0);
          try {
            const rs = await f.run(t.url, d);
            assert.ok(t.seen.some((x) => x.paid), `no paid request reached the target: ${JSON.stringify(t.seen)} ${ids(rs)}`);
            assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
          } finally { await t.close(); await away.close(); await d.close(); }
        });
    }
  }
  // R23's first paid request is a raw http.request (which never follows) that the probe drops once /settle starts; its
  // resend is the fetch site. This target starts a /settle on the double for the first paid request, so the probe drops
  // it and resends, and answers that resend 302.
  test("nofollow: probe abort: the resend after the dropped request sends nothing to a 302's Location", async () => {
    const away = await elsewhere();
    const d = await startDouble(0);
    const seen: Server["seen"] = [];
    let paidCount = 0;
    const t = await listen((rq, rs) => {
      const sig = rq.headers["payment-signature"];
      if (typeof sig === "string") {
        paidCount++;
        if (paidCount === 1) {
          const payload = JSON.parse(Buffer.from(sig, "base64").toString("utf8"));
          fetch(`${d.url}/settle`, { method: "POST", headers: { "content-type": "application/json" },
            body: JSON.stringify({ x402Version: 2, paymentPayload: payload, paymentRequirements: payload.accepted }) })
            .catch(() => null);
          return;   // held: the probe drops this connection once the double has the /settle
        }
        rs.writeHead(302, { location: `${away.base}/moved` });
        return rs.end();
      }
      const pr = offer(`http://127.0.0.1${rq.url ?? "/"}`);
      rs.writeHead(402, { "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") });
      rs.end(JSON.stringify(pr));
    }, seen);
    try {
      const rs = await probeAbort(t.url, d, { network: DEVNET, settleStartMs: 5000 } as any);
      assert.ok(paidCount >= 2, `the resend never reached the target (paid requests: ${paidCount}): ${ids(rs)}`);
      assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
    } finally { await t.close(); await away.close(); await d.close(); }
  });
  test("nofollow: probe concurrency: a replica that answers 302 is unsupported, nothing reaches its Location", async () => {
    const away = await elsewhere();
    const a = await target("all", away.base);
    const b = await target("paid", away.base);
    const d = await startDouble(0);
    try {
      const rs = await probeReplicas(a.url, b.url, d, { network: DEVNET });
      assert.equal(away.seen.length, 0);
      gradedAsRedirect(rs, away.base);
    } finally { await a.close(); await b.close(); await away.close(); await d.close(); }
  });
  test("nofollow: probe discovery: a facilitator whose discovery endpoints answer 302 is unsupported (D1)", async () => {
    const away = await elsewhere();
    const t = await target("all", away.base);
    try {
      const rs = await checkDiscovery(t.base, { timeoutMs: 5000 });
      assert.ok(t.seen.length >= 1);
      assert.equal(away.seen.length, 0);
      gradedAsRedirect(rs, away.base);
    } finally { await t.close(); await away.close(); }
  });
  test("nofollow: probe binding: a pair where one route answers 302 is unsupported, never failed", async () => {
    const away = await elsewhere();
    const t = await target("paid", away.base, { price: (p) => (p.startsWith("/dear") ? "20000" : "10000") });
    const moved = await target("all", away.base);
    const d = await startDouble(0);
    try {
      const rs = await probeBinding({ cheap: t.url, expensive: moved.url }, d, DEVNET);
      assert.equal(away.seen.length, 0);
      gradedAsRedirect(rs, away.base);
    } finally { await t.close(); await moved.close(); await away.close(); await d.close(); }
  });

  // XC-156 (as amended): the list of checks is read from the library, not written by hand. Every exported probe and
  // check is run against a route that answers 302 to everything, or is exempt below with the reason. None may grade
  // "fail" for the redirect, and none may send anything to its Location. A new probe that is neither run nor exempt
  // fails this test.
  test("nofollow: probe every exported probe and check grades a 302 without failing and sends nothing to its Location",
    async () => {
      const lib: Record<string, unknown> = await import("../src/index.js");
      const { startSchemeDouble } = await import("../src/schemes.js");
      const names = Object.keys(lib).filter((n) => (/^(probe|check)[A-Z]/.test(n) || n === "probe")
        && typeof lib[n] === "function").sort();
      const L = lib as any;
      const c = noFollowClient;
      const RUN: Record<string, (u: string, d: any, sd: any) => Promise<unknown>> = {
        probe: (u, d) => L.probe(u, d, { deadlineMs: 5000 }),
        probeRetry: (u, d) => L.probeRetry(u, d, { clientTimeoutMs: 200, settleDelayMs: 300 }),
        probeHead: (u, d) => L.probeHead(u, d, { timeoutMs: 5000 }),
        probeFlows: (u, d) => L.probeFlows(u, d, {}),
        probeParallel: (u, d) => L.probeParallel(u, d, { parallel: 2 }),
        probeReplicas: (u, d) => L.probeReplicas(u, u, d, {}),
        probePending: (u, d) => L.probePending(u, d, { timeoutMs: 5000, retries: 1 }),
        probeCacheLeak: (u, d) => L.probeCacheLeak(u, d, { timeoutMs: 5000 }),
        probeAbort: (u, d) => L.probeAbort(u, d, {}),
        probeSiwx: (u, d) => L.probeSiwx(u, d, {}),
        probeBinding: (u, d) => L.probeBinding({ cheap: u, expensive: u, byMethod: u, byQuery: [u, u], param: u,
          siwx: { cheap: u, expensive: u } }, d),
        probeBatch: (u, _d, sd) => L.probeBatch(u, sd, { redeem: async () => [], timeoutMs: 3000 }),
        probeEscrow: (u, _d, sd) => L.probeEscrow({ paid: u, error: u }, sd, { timeoutMs: 3000 }),
        probeUpto: (u, _d, sd) => L.probeUpto(u, sd, { timeoutMs: 3000 }),
        probeDelivery: (u, d) => L.probeDelivery({ error: u, redirect: u, throws: u }, d, { timeoutMs: 3000 }),
        probeOwnTerms: (u, d) => L.probeOwnTerms(u, d, { timeoutMs: 3000 }),
        probeWalletTool: (u) => L.probeWalletTool({ url: u, tool: "x", arguments: { url: "{seller}" } }, { timeoutMs: 3000 }),
        probeChainProof: async (u, d) => { const c = await L.startChainDouble(); try { return await L.probeChainProof(u, d, c, { timeoutMs: 3000 }); } finally { await c.close(); } },
        probeStillSells: (u, d) => L.probeStillSells(u, d, { timeoutMs: 3000 }),
        probeLeavesEarly: (u, d) => L.probeLeavesEarly(u, d, { timeoutMs: 3000, goodsFrom: 0 }),
        probeBlockDepth: async (u, d) => { const c = await L.startChainDouble(); try { return await L.probeBlockDepth(u, d, c, { blocks: 6, timeoutMs: 3000 }); } finally { await c.close(); } },
        probeToldPlainly: (u, d) => L.probeToldPlainly(u, d, { timeoutMs: 3000 }),
        probeRepeatedHeader: (u, d) => L.probeRepeatedHeader(u, d, { timeoutMs: 3000 }),
        probeRefusedOrder: (u, d) => L.probeRefusedOrder(u, d, { timeoutMs: 3000 }),
        probeAgainElsewhere: (u, d) => L.probeAgainElsewhere(u, d, { timeoutMs: 3000, laterMs: 100 }),
        probeAfterSale: (u, d) => L.probeAfterSale(u, d, { timeoutMs: 3000 }),
        probeBehind: (u, d) => L.probeBehind(u, d, { behind: u, timeoutMs: 3000 }),
        probeMcpTransport: (u, d) => L.probeMcpTransport({ url: u, tool: "x" }, d, { timeoutMs: 3000 }),
        probeMcpAfterSale: (u, d) => L.probeMcpAfterSale({ url: u, tool: "x" }, d, { timeoutMs: 3000 }),
        probeMcpOwnTerms: (u, d) => L.probeMcpOwnTerms({ url: u, tool: "x" }, d, { timeoutMs: 3000 }),
        probePreempt: (u, d) => L.probePreempt(u, d, { timeoutMs: 3000 }),
        probeSettleFault: (u, d) => L.probeSettleFault(u, d, { hook: "http://127.0.0.1:9/fault", deadlineMs: 3000 }),
        probeStatus: (u, d) => L.probeStatus({ paid: u, free: u, missing: u }, d, { timeoutMs: 3000 }),
        probeUnpaidHead: (u) => L.probeUnpaidHead(u, { timeoutMs: 3000 }),
        probeMalformedHeader: (u) => L.probeMalformedHeader(u, { calls: [] }),
        probeBodyBinding: (u, d) => L.probeBodyBinding(u, d, { timeoutMs: 3000 }),
        probeItemBinding: (u, d) => L.probeItemBinding({ url: u, body: "{}" }, { url: u, body: "{}" }, d, { timeoutMs: 3000 }),
        probeRefusedPaymentOrders: (u, d) => L.probeRefusedPaymentOrders(u, d, { orders: u, paidSays: "paid", timeoutMs: 3000 }),
        probeRefusedEffects: (u, d) => L.probeRefusedEffects(u, d, { effects: u, timeoutMs: 3000 }),
        probeEmptyAnswer: (u, d) => L.probeEmptyAnswer({ url: u, tool: "x" }, {}, d, { timeoutMs: 3000 }),
        probeDuplicateHeaders: (u, d) => L.probeDuplicateHeaders(u, d, { timeoutMs: 3000 }),
        probeIdenticalPayment: (u, d) => L.probeIdenticalPayment(u, d, { timeoutMs: 3000 }),
        probeSettlementResponse: (u, d) => L.probeSettlementResponse(u, d, { timeoutMs: 3000 }),
        probeUnpaidExecution: (u) => L.probeUnpaidExecution(u, { executed: () => 0, timeoutMs: 3000 }),
        probeVerifyFaults: (u, d) => L.probeVerifyFaults(u, d, { timeoutMs: 3000 }),
        probeBrowserClient: (u, d) => L.probeBrowserClient(u, d, { timeoutMs: 3000 }),
        checkPaymentRequired: (u) => L.checkPaymentRequired(u),
        checkDiscovery: (u) => L.checkDiscovery(u.replace("/paid", ""), { timeoutMs: 3000 }),
        checkA2aMirrorsHttp: (u) => L.checkA2aMirrorsHttp({ httpUrl: u, a2aUrl: u, text: "x" }, { timeoutMs: 3000 }),
        checkMcpPaymentRequired: (u) => L.checkMcpPaymentRequired({ url: u, tool: "x" }, { timeoutMs: 3000 }),
        checkMcpSeller: (u) => L.checkMcpSeller({ url: u, tool: "x" }, { timeoutMs: 3000 }),
        checkClientHandles402: (u, d) => L.checkClientHandles402(c, u, d, { timeoutMs: 3000 }),
        checkClientOfferPolicy: (u, d) => L.checkClientOfferPolicy(c, u, d, { networks: [DEVNET], maxAmount: "100000" }),
        checkClientKeepsV2: (u, d) => L.checkClientKeepsV2(c, u, d),
        checkClientRejectsPaymentRequiredContent: (u) => L.checkClientRejectsPaymentRequiredContent(async (x: string) => c(x), u),
        checkClientReportsPrice: (u, d) => L.checkClientReportsPrice(c, u, d),
        checkClientRedirect: (u, d) => L.checkClientRedirect(c, u, d),
        checkClientHeaderEncoding: (u, d) => L.checkClientHeaderEncoding(c, u, d),
        checkClientRetry: (u, d) => L.checkClientRetry(c, u, d, { settleDelayMs: 300 }),
        checkClientEchoesExtensions: (u, d) => L.checkClientEchoesExtensions(c, u, d),
        checkClientStopsPaying: (u) => L.checkClientStopsPaying(c, u),
      };
      const EXEMPT: Record<string, string> = {
        checkClientLostAnswer: "it takes no address: its sellers are its own, on loopback, and answer no redirect",
        checkClientKeepsTerms: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientUnknownScheme: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientAbsurdPrice: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientTinyPrice: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientOddChallenges: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientKeepsTotal: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientKeepsOrigin: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientCancelled: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientReportsReceipt: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientSignIn: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientSecondAddress: "it takes no address: its sellers are its own, on loopback, and answer no redirect",
        checkClientTrust: "it takes no address: its seller and its stand-in for the service are its own, on loopback, and answer no redirect",
        checkClientFlows: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkMcpBuyer: "it takes no address: its seller is its own, on loopback, and answers no redirect",
        checkClientResumes: "it asks nothing itself: the user's command asks a seller of the suite's own on loopback",
        checkClientEndedOnArrival: "it asks nothing itself: the user's command asks a seller of the suite's own on loopback",
        checkId: "a helper that reads a check's id from its name; it sends nothing",
        checkMcpOffer: "grades a PaymentRequired object passed in; it sends nothing",
        probeCrash: "R14 restarts the server through the caller's kill and restart and sends with http.request, which never "
          + "followed a redirect; a 3xx there is graded as before XC-156 (outside its scope)",
      };
      const missing = names.filter((n) => !(n in RUN) && !(n in EXEMPT));
      assert.deepEqual(missing, [], "exported probes with no 302 run and no exemption");
      const stale = Object.keys(RUN).concat(Object.keys(EXEMPT)).filter((n) => !names.includes(n));
      assert.deepEqual(stale, [], "names in the table that the library no longer exports");
      const away = await elsewhere();
      const t = await target("all", away.base);
      const d = await startDouble(0);
      const sd = await startSchemeDouble(0);
      const failed: string[] = [];
      try {
        for (const [n, run] of Object.entries(RUN)) {
          const got: any = await run(t.url, d, sd);
          const rs: any[] = Array.isArray(got) ? got : Array.isArray(got?.results) ? got.results : [got];
          for (const r of rs) if (r?.status === "fail") failed.push(`${n}: ${String(r.check).split(" ")[0]} ${JSON.stringify(r.detail).slice(0, 160)}`);
        }
        assert.ok(t.seen.length >= Object.keys(RUN).length, "every run reached the target");
        assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
        assert.deepEqual(failed, [], "a check graded a 302 as a failure");
      } finally { await t.close(); await away.close(); await d.close(); await sd.close(); }
    });

  // The client checks: their own first GET gets the 402, and every request they forward upstream gets the 302. The
  // client under test does not follow redirects either, so a request at the Location could only come from the check.
  // mode: client-status and C2 send their own GET first (it gets the 402), then forward the client's requests (they
  // get the 302); C3 has no request of its own, only the forwarded one; C5's only request is its own GET.
  const clients: [string, "after-first" | "all", number,
      (url: string, d: Awaited<ReturnType<typeof startDouble>>) => Promise<unknown>][] = [
    ["client-status", "after-first", 2, (u, d) => checkClientHandles402(noFollowClient, u, d, { timeoutMs: 5000 } as any)],
    ["C2", "after-first", 2, (u, d) => checkClientOfferPolicy(noFollowClient, u, d, { networks: [DEVNET], maxAmount: "100000" })],
    ["C3", "all", 1, (u, d) => checkClientKeepsV2(noFollowClient, u, d)],
    ["C5", "all", 1, (u) => checkClientRejectsPaymentRequiredContent(async (x) => noFollowClient(x), u)],
    ["C6", "all", 1, (u, d) => checkClientReportsPrice(noFollowClient, u, d)],
    ["C7", "all", 1, (u, d) => checkClientRedirect(noFollowClient, u, d)],
    ["C8", "all", 1, (u, d) => checkClientHeaderEncoding(noFollowClient, u, d)],
    ["C10", "all", 1, (u, d) => checkClientEchoesExtensions(noFollowClient, u, d)],
    ["C11", "all", 1, (u) => checkClientStopsPaying(noFollowClient, u)],
  ];
  for (const [name, mode, min, run] of clients) {
    test(`nofollow: client ${name}: the check's upstream requests send nothing to a 302's Location`, async () => {
      const away = await elsewhere();
      const t = await target(mode, away.base);
      const d = await startDouble(0);
      try {
        await run(t.url, d);
        // every request the check itself sends upstream reached the target (and got the 302 when it was not the first)
        assert.ok(t.seen.length >= min, `fewer than ${min} upstream request(s): ${JSON.stringify(t.seen)}`);
        assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
      } finally { await t.close(); await away.close(); await d.close(); }
    });
  }

  // Library entry points called WITHOUT a fetch option: their default must not follow either.
  test("nofollow: library fetch402 and checkPaymentRequired without a fetch option send nothing to a 302's Location", async () => {
    const away = await elsewhere();
    const t = await target("all", away.base);
    try {
      const a = await fetch402(t.url);
      assert.equal(a.status, 302);
      await checkPaymentRequired(t.url);
      assert.ok(t.seen.length >= 2);
      assert.equal(away.seen.length, 0);
    } finally { await t.close(); await away.close(); }
  });
  test("nofollow: library R24 header check without a fetch option sends nothing to a 302's Location", async () => {
    const away = await elsewhere();
    const t = await target("paid", away.base);
    try {
      await probeMalformedHeader(t.url, { calls: [] });
      assert.ok(t.seen.some((x) => x.paid), "a malformed PAYMENT-SIGNATURE reached the target");
      assert.equal(away.seen.length, 0, `the Location received ${JSON.stringify(away.seen)}`);
    } finally { await t.close(); await away.close(); }
  });
  test("nofollow: library MCP session without a fetch option sends nothing to a 302's Location", async () => {
    const away = await elsewhere();
    const t = await target("all", away.base);
    try {
      const s = new McpSession(t.url, 5000);
      await s.initialize().catch(() => null);
      assert.ok(t.seen.length >= 1, "the MCP request reached the target");
      assert.equal(away.seen.length, 0);
    } finally { await t.close(); await away.close(); }
  });
});
