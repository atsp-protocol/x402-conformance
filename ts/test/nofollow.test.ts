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

const offer = (url: string, amount = "10000", extra: Record<string, unknown> = {}) => ({
  x402Version: 2, resource: { url, mimeType: "application/json" },
  accepts: [{ scheme: "exact", network: DEVNET, amount, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: "11111111111111111111111111111112", maxTimeoutSeconds: 60, extra: { feePayer: DOUBLE_FEE_PAYER, ...extra } }],
});

/** "all": every request is answered 302 to `to`. "paid": an unpaid request gets a 402 offer (priced per path, `extra`
 * added) and any request carrying PAYMENT-SIGNATURE or X-PAYMENT is answered 302 to `to`. "after-first": the first
 * request gets the 402 offer and every later one a 302 (a client check's own GET, then its forwarded requests). */
async function target(mode: "all" | "paid" | "after-first", to: string,
    opts: { price?: (path: string) => string; extra?: Record<string, unknown> } = {}): Promise<Server> {
  const seen: Server["seen"] = [];
  return listen((rq, rs) => {
    const paid = !!(rq.headers["payment-signature"] ?? rq.headers["x-payment"]);
    const redirect = mode === "all" || (mode === "paid" && paid) || (mode === "after-first" && seen.length > 1);
    if (redirect) { rs.writeHead(302, { location: `${to}/moved` }); return rs.end(); }
    const path = rq.url ?? "/";
    const pr = offer(`http://127.0.0.1${path}`, opts.price?.(path) ?? "10000", opts.extra);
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
  extra?: Record<string, unknown>; paidSite?: boolean };
const FAMILIES: Family[] = [
  { name: "retry", run: (u, d) => probeRetry(u, d, { network: DEVNET, clientTimeoutMs: 200, settleDelayMs: 300 }), paidSite: true },
  { name: "head", run: (u, d) => probeHead(u, d, { network: DEVNET, timeoutMs: 5000 }), paidSite: true },
  { name: "flow", run: (u, d) => probeFlows(u, d, { network: DEVNET }), extra: { paymentFlow: "upfront" }, paidSite: true },
  { name: "concurrency", run: (u, d) => probeParallel(u, d, { network: DEVNET, parallel: 2 }), paidSite: true },
  { name: "pending", run: (u, d) => probePending(u, d, { network: DEVNET, timeoutMs: 5000, retries: 1 }), paidSite: true },
  { name: "cache", run: (u, d) => probeCacheLeak(u, d, { network: DEVNET, timeoutMs: 5000 }), paidSite: true },
  { name: "abort", run: (u, d) => probeAbort(u, d, { network: DEVNET }), paidSite: true },
  { name: "discovery", run: (u) => checkA2aMirrorsHttp({ httpUrl: u, a2aUrl: u, text: "x" } as any, { timeoutMs: 5000 }) },
  { name: "siwx", run: (u, d) => probeSiwx(u, d, { timeoutMs: 5000 } as any) },
  { name: "probe", run: (u, d) => probe(u, d, { network: DEVNET, deadlineMs: 5000 }), paidSite: true },
  { name: "binding", run: (u, d) => probeBinding({ cheap: u, expensive: u.replace("/paid", "/dear") }, d, DEVNET), paidSite: true },
];

describe("nofollow", { concurrency: 4 }, () => {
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
            { extra: f.extra, price: (p) => (p.startsWith("/dear") ? "20000" : "10000") });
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

  // The client checks: their own first GET gets the 402, and every request they forward upstream gets the 302. The
  // client under test does not follow redirects either, so a request at the Location could only come from the check.
  const noFollowClient = async (url: string) => fetch(url, { redirect: "manual" });
  // mode: client-status and C2 send their own GET first (it gets the 402), then forward the client's requests (they
  // get the 302); C3 has no request of its own, only the forwarded one; C5's only request is its own GET.
  const clients: [string, "after-first" | "all", number,
      (url: string, d: Awaited<ReturnType<typeof startDouble>>) => Promise<unknown>][] = [
    ["client-status", "after-first", 2, (u, d) => checkClientHandles402(noFollowClient, u, d, { timeoutMs: 5000 } as any)],
    ["C2", "after-first", 2, (u, d) => checkClientOfferPolicy(noFollowClient, u, d, { networks: [DEVNET], maxAmount: "100000" })],
    ["C3", "all", 1, (u, d) => checkClientKeepsV2(noFollowClient, u, d)],
    ["C5", "all", 1, (u) => checkClientRejectsPaymentRequiredContent(async (x) => noFollowClient(x), u)],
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
