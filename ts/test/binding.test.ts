import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { describe, test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { probeBinding } from "../src/binding.js";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { parseSIWxHeader } from "@x402/extensions/sign-in-with-x";
import { startBindingServer, startSiwxPricedServer, startSiwxServer, type BindingFault, type SiwxKeeps, type SiwxMode } from "../example/binding-server.js";

import { withPorts } from "./ports.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname, SHOP = new URL("../example/binding-server.js", import.meta.url).pathname;
const failed = (rs: { check: string; pass: boolean; status?: string }[]) => rs.filter((r) => !r.pass && !(r.check.startsWith("R11i ") && r.status === "not_applicable")).map((r) => r.check.split(" ")[0]);

async function run(fault: BindingFault, network: string) {
  const double = await startDouble(0);
  const srv = await startBindingServer(double.url, fault, network, 0);
  try {
    const results = await probeBinding({ cheap: `${srv.base}/cheap`, expensive: `${srv.base}/expensive`,
      parameterised: `${srv.base}/items/{id}/premium`, byMethod: `${srv.base}/item`,
      byQuery: [`${srv.base}/report?tier=basic`, `${srv.base}/report?tier=pro`] }, double, network);
    return { results, failed: failed(results) };
  } finally {
    await srv.close();
    await double.close();
  }
}

async function runSiwx(mode: SiwxMode) {
  const double = await startDouble(0);
  const srv = await startSiwxServer(double.url, mode, 0);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    return results.find((r) => r.check.startsWith("R11f "))!;
  } finally {
    await srv.close();
    await double.close();
  }
}

// The SIWX server with a Base mainnet (eip155:8453) offer, in another scheme, listed before the exact Base Sepolia one,
// sign-in-with-x declared for 8453 too, and the chain of every SIGN-IN-WITH-X it receives recorded.
async function runSiwxMainnetFirst() {
  const double = await startDouble(0);
  const chains: string[] = [];
  const pre = (req: any, res: any, next: () => void) => {
    const h = req.headers["sign-in-with-x"];
    if (typeof h === "string") chains.push(String(parseSIWxHeader(h).chainId));
    const set = res.setHeader.bind(res);
    res.setHeader = (name: string, value: any) => {
      if (String(name).toLowerCase() !== "payment-required") return set(name, value);
      const pr: any = decodePaymentRequiredHeader(String(value));
      pr.accepts = [{ ...pr.accepts[0], scheme: "upto", network: "eip155:8453" }, ...pr.accepts];
      const ext = pr.extensions["sign-in-with-x"];
      ext.supportedChains = [{ ...ext.supportedChains[0], chainId: "eip155:8453" }, ...ext.supportedChains];
      return set(name, encodePaymentRequiredHeader(pr));
    };
    next();
  };
  const srv = await startSiwxServer(double.url, "fixed", 0, pre);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    return { r: results.find((x) => x.check.startsWith("R11f "))!, chains };
  } finally {
    await srv.close();
    await double.close();
  }
}

// The SIWX server with another exact offer on the expensive route only (Solana devnet, or Base mainnet): listed before
// its exact Base Sepolia offer ("first"), or in its place ("only"); sign-in-with-x declared for it too; or ("free") the
// expensive route answers 200 with no PAYMENT-REQUIRED. The chain of every SIGN-IN-WITH-X it receives is recorded.
async function runSiwxOtherOfferOnExpensive(where: "first" | "only" | "free", network: string = DEVNET) {
  const double = await startDouble(0);
  const chains: string[] = [];
  const pre = (req: any, res: any, next: () => void) => {
    const h = req.headers["sign-in-with-x"];
    if (typeof h === "string") chains.push(String(parseSIWxHeader(h).chainId));
    if (where === "free" && String(req.url).includes("/expensive")) {
      res.status(200).end("free");
      return;
    }
    const set = res.setHeader.bind(res);
    res.setHeader = (name: string, value: any) => {
      if (String(name).toLowerCase() !== "payment-required" || !String(req.url).includes("/expensive")) {
        return set(name, value);
      }
      const pr: any = decodePaymentRequiredHeader(String(value));
      const other = { ...pr.accepts[0], network };
      pr.accepts = where === "first" ? [other, ...pr.accepts] : [other];
      const ext = pr.extensions["sign-in-with-x"];
      const otherChain = { ...ext.supportedChains[0], chainId: network };
      ext.supportedChains = where === "first" ? [otherChain, ...ext.supportedChains] : [otherChain];
      return set(name, encodePaymentRequiredHeader(pr));
    };
    next();
  };
  const srv = await startSiwxServer(double.url, "fixed", 0, pre);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    const paths = double.calls.map((c) => c.path);
    return { r: results.find((x) => x.check.startsWith("R11f "))!, chains, paths,
      facilitatorCalls: paths.filter((p) => p === "/verify" || p === "/settle").length };
  } finally {
    await srv.close();
    await double.close();
  }
}

describe("R11f sign-in-with-x binding", () => {
  test("R11f: an exact Solana offer listed before the exact Base Sepolia one: the EVM offer is tested, Solana never signed",
    async () => {
      const { r, chains } = await runSiwxOtherOfferOnExpensive("first");
      assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
      assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
      assert.equal(r.status, "pass", JSON.stringify(r, null, 1));
    });
  test("R11f: an exact Base mainnet offer listed before the Base Sepolia one: Sepolia is tested, mainnet never signed",
    async () => {
      const { r, chains } = await runSiwxOtherOfferOnExpensive("first", "eip155:8453");
      assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
      assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
      assert.equal(r.status, "pass", JSON.stringify(r, null, 1));
    });
  test("R11f: an expensive route that answers 200 with no PAYMENT-REQUIRED is a failure, with nothing paid or signed",
    async () => {
      const { r, chains, facilitatorCalls, paths } = await runSiwxOtherOfferOnExpensive("free");
      assert.equal(r.status, "fail", JSON.stringify(r, null, 1));
      assert.deepEqual(chains, [], "a SIGN-IN-WITH-X was sent");
      assert.equal(facilitatorCalls, 0, `the facilitator double was asked to verify or settle: ${paths.join(", ")}`);
    });
  test("R11f: an expensive route with no exact EVM offer is unsupported, with nothing paid or signed", async () => {
    const { r, chains, facilitatorCalls, paths } = await runSiwxOtherOfferOnExpensive("only");
    assert.equal(r.status, "unsupported", JSON.stringify(r, null, 1));
    assert.match(String((r.detail as any).reason), /no exact offer on an EVM test chain/, JSON.stringify(r, null, 1));
    assert.deepEqual(chains, [], "a SIGN-IN-WITH-X was sent");
    assert.equal(facilitatorCalls, 0, `the facilitator double was asked to verify or settle: ${paths.join(", ")}`);
  });
  test("R11f: with a mainnet offer listed first, the sign-in is signed for the gated test-chain offer only", async () => {
    const { r, chains } = await runSiwxMainnetFirst();
    assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
    assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  });
  test("R11f control: a SIWX server that records the settled route passes", async () => {
    const r = await runSiwx("fixed");
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  });
  test("R11f: a SIWX server that records the client's resource.url is caught (stock 2.28.0, x402#3838)", async () => {
    const r = await runSiwx("stock");
    assert.equal(r.pass, false, JSON.stringify(r, null, 1));
    assert.equal((r.detail as any).substituted_resource_url_then_siwx_on_expensive, 200);
  });
});

// R11i: one path at two prices. `pre` stands in front of the shop, sees each request and may answer or change it; what carried a payment or a
// sign-in is kept.
type Pre = (req: any, res: any, next: () => void) => void;
async function runScope(keeps: SiwxKeeps, how: { query?: boolean | string; method?: boolean; pre?: Pre; far?: boolean; opts?: any } = { query: true, method: true }) {
  const double = await startDouble(0), seen: { what: string; payment: boolean; signIn: boolean }[] = [];
  const srv = await startSiwxPricedServer(double.url, keeps, 0, (req, res, next) => {
    seen.push({ what: `${req.method} ${req.url}`, payment: "payment-signature" in req.headers, signIn: "sign-in-with-x" in req.headers });
    if (how.pre) how.pre(req, res, next); else next();
  });
  // 0.0.0.0 is this machine, and no loopback address to the probes
  const at = how.far ? srv.base.replace("127.0.0.1", "0.0.0.0") : srv.base;
  try {
    const results = await probeBinding({ ...(how.query ? { byQuery: [`${at}/generate?tier=basic`, `${at}/generate?tier=${how.query === true ? "premium" : how.query}`] } : {}),
      ...(how.method ? { byMethod: `${at}/item` } : {}) }, double, BASE_SEPOLIA, how.opts ?? {});
    const all = results.filter((r) => r.check.startsWith("R11i ")) as any[];
    return { all, r: all[0], results, seen, signed: seen.filter((x) => x.signIn).map((x) => x.what), paid: seen.filter((x) => x.payment).map((x) => x.what) };
  } finally {
    await srv.close();
    await double.close();
  }
}
/** Changes the PaymentRequired that the shop sends. */
const changing = (change: (required: any, req: any) => void): Pre => (req, res, next) => {
  const set = res.setHeader.bind(res);
  res.setHeader = (name: string, value: any) => {
    if (String(name).toLowerCase() !== "payment-required") return set(name, value);
    const required: any = decodePaymentRequiredHeader(String(value));
    change(required, req);
    return set(name, encodePaymentRequiredHeader(required));
  };
  next();
};
const signInAt = (words: string, answer: (res: any, req: any) => void): Pre => (req, res, next) =>
  "sign-in-with-x" in req.headers && `${req.method} ${req.url}`.includes(words) ? answer(res, req) : next();
const said = (x: unknown) => JSON.stringify(x, null, 1);

describe("R11i what a sign-in opens after a purchase", () => {
  test("R11i control: a shop that keeps the method, the path and the query of a sale passes, by query and by method", async () => {
    const { all, r, signed } = await runScope("operation");
    assert.equal(all.length, 1, said(all));
    assert.deepEqual([r.status, r.pass, r.severity], ["pass", true, "warning"], said(r));
    assert.deepEqual(Object.values(r.detail.asked).map((c: any) => [c.status, c.control, c.dearer_answered]), [["pass", 200, 402], ["pass", 200, 402]], said(r));
    // the control comes first, at the cheap one, and the other direction is not asked
    assert.deepEqual(signed, ["GET /generate?tier=basic", "GET /generate?tier=premium", "GET /item", "POST /item"]);
  });
  test("R11i catches a shop that keeps the path of a sale alone, by query", async () => {
    const { all, r } = await runScope("path", { query: true });
    assert.deepEqual([all.length, r?.status, r?.pass, r?.severity], [1, "fail", false, "warning"], said(all));
    assert.deepEqual([r.detail.asked.by_query.control, r.detail.asked.by_query.dearer_answered, r.detail.asked.by_method], [200, 200, undefined], said(r));
    assert.match(r.detail.error, /--sign-in-opens-the-path/);
  });
  test("R11i catches a shop that keeps the path of a sale alone, by method", async () => {
    const { all, r } = await runScope("path", { method: true });
    assert.deepEqual([all.length, r?.status, r?.severity], [1, "fail", "warning"], said(all));
    assert.deepEqual([r.detail.asked.by_method.dearer.method, r.detail.asked.by_method.dearer_answered], ["POST", 200], said(r));
  });
  test("R11i: one fault of the two is a fault, and what could not be graded is no pass", async () => {
    const mixed = await runScope("path", { query: true, method: true, pre: signInAt("POST /item", (res) => res.status(503).end()) });
    assert.deepEqual([mixed.r?.status, mixed.r?.detail.asked.by_query.status, mixed.r?.detail.asked.by_method.status], ["fail", "fail", "unsupported"], said(mixed.r));
    const half = await runScope("operation", { query: true, method: true, pre: signInAt("POST /item", (res) => res.status(503).end()) });
    assert.deepEqual([half.r?.status, half.r?.detail.asked.by_query.status], ["unsupported", "pass"], said(half.r));
  });
  test("R11i: which of the two costs less is read from the offers, not from their order", async () => {
    const swapped = changing((q, req) => { if (req.url.startsWith("/item")) q.accepts[0].amount = req.method === "GET" ? "1000000" : "1000"; });
    const { r } = await runScope("operation", { method: true, pre: (req, res, next) => ("payment-signature" in req.headers ? next() : swapped(req, res, next)) });
    assert.deepEqual([r?.detail.asked.by_method.cheaper.method, r?.detail.asked.by_method.dearer.method], ["POST", "GET"], said(r));
  });
  test("R11i: a shop that sells one thing at a path is never asked, and one price at both does not apply", async () => {
    const double = await startDouble(0), srv = await startSiwxPricedServer(double.url, "path");
    try {
      const results = await probeBinding({ cheap: `${srv.base}/generate?tier=basic`, expensive: `${srv.base}/generate?tier=premium` }, double, BASE_SEPOLIA);
      assert.deepEqual([results.length > 1, results.filter((r) => r.check.startsWith("R11i"))], [true, []], said(results));
    } finally { await srv.close(); await double.close(); }
    const { r, signed, paid } = await runScope("path", { query: "small" });   // two addresses, one price
    assert.deepEqual([r?.status, signed, paid], ["not_applicable", [], []], said(r));
    assert.match(r.detail.reason, /one price/);
  });
  test("R11i: a sale or a control that does not hold is unsupported, never a pass and never a fail", async () => {
    for (const keeps of ["operation", "path"] as const) {
      const noControl = await runScope(keeps, { query: true, pre: signInAt("tier=basic", (res) => res.status(402).end()) });
      assert.equal(noControl.r?.status, "unsupported", said(noControl.r));
      assert.match(noControl.r.detail.reason, /does not open what it bought/);
      assert.deepEqual(noControl.signed, ["GET /generate?tier=basic"], "the dear one is not asked then");
      const noSale = await runScope(keeps, { query: true, pre: (req, res, next) => ("payment-signature" in req.headers && req.url.includes("basic") ? res.status(402).end() : next()) });
      assert.deepEqual([noSale.r?.status, noSale.signed], ["unsupported", []], said(noSale.r));
      const refused = await runScope(keeps, { query: true, pre: (req, res, next) => ("payment-signature" in req.headers ? res.status(500).end() : next()) });
      assert.deepEqual([refused.r?.status, refused.signed], ["unsupported", []], said(refused.r));
    }
  });
  test("R11i: at the dear one a 5xx, another status, a 402 without an offer and no answer are no pass, and what came is said", async () => {
    for (const [answer, came] of [[(res: any) => res.status(503).end("PLANTED"), 503], [(res: any) => res.status(403).end("PLANTED"), 403],
      [(res: any) => res.redirect(302, "/PLANTED"), 302], [(res: any) => res.status(402).end("PLANTED"), 402], [(_res: any, req: any) => req.socket.destroy(), 0]] as const) {
      const { r } = await runScope("path", { query: true, pre: signInAt("tier=premium", answer) });
      assert.deepEqual([r?.status, r?.detail.asked.by_query.dearer_answered], ["unsupported", came], said(r));
      assert.ok(r.detail.reason && !said(r).includes("PLANTED"), said(r));
    }
  });
  test("R11i: with the seller's word that a purchase opens the whole path it does not apply, and nothing is signed or paid for it", async () => {
    const { all, r, signed, paid, results } = await runScope("path", { query: true, method: true, opts: { signInOpensThePath: true } });
    assert.deepEqual([all.length, r?.status, signed], [1, "not_applicable", []], said(all));
    assert.equal(r.detail.rests_on, "the seller's word (--sign-in-opens-the-path)");
    assert.equal(paid.length, 2, "the payments of R11c and R11d alone");
    assert.deepEqual(results.filter((x) => /^R11[cd] /.test(x.check)).map((x) => x.status), ["pass", "pass"], "the word excuses nothing else");
  });
  test("R11i: without a sign-in-with-x in both answers it does not apply, with a reason of its own", async () => {
    for (const where of ["", "tier=basic", "tier=premium"]) {
      const { r, signed } = await runScope("path", { query: true, pre: changing((q, req) => { if (req.url.includes(where)) delete q.extensions; }) });
      assert.deepEqual([r?.status, signed], ["not_applicable", []], said(r));
      assert.match(r.detail.reason, /do not both declare sign-in-with-x/);
      assert.equal(r.detail.rests_on, undefined);
    }
  });
  test("R11i: a price that is no whole number grades nothing, and ends no run", async () => {
    for (const amount of ["PLANTED", "1.5", "", null]) {
      const { r, results, signed } = await runScope("path", { query: true, pre: changing((q, req) => { if (req.url.includes("tier=premium")) q.accepts[0].amount = amount; }) });
      assert.deepEqual([r?.status, signed], ["unsupported", []], said(results));
      assert.ok(!said(r).includes("PLANTED"), said(r));
    }
  });
  test("R11i: nothing is signed for a main network, and a test offer listed after one is taken", async () => {
    const main = (only: boolean) => changing((q) => {
      const ext = q.extensions["sign-in-with-x"], other = { ...q.accepts[0], network: "eip155:8453" }, chain = { ...ext.supportedChains[0], chainId: "eip155:8453" };
      q.accepts = only ? [other] : [other, ...q.accepts];
      ext.supportedChains = only ? [chain] : [chain, ...ext.supportedChains];
    });
    const only = await runScope("path", { query: true, pre: main(true) });
    assert.deepEqual([only.r?.status, only.signed, only.paid], ["unsupported", [], []], said(only.results));
    const chains: string[] = [], both = main(false);
    const first = await runScope("operation", { query: true, pre: (req, res, next) => {
      const h = req.headers["sign-in-with-x"];
      if (typeof h === "string") chains.push(String(parseSIWxHeader(h).chainId));
      both(req, res, next);
    } });
    assert.deepEqual([first.r?.status, chains], ["pass", [BASE_SEPOLIA, BASE_SEPOLIA]], said(first.r));
  });
  test("R11i: off loopback nothing is paid or signed without the operator's permission, and by method nothing is sent at all", async () => {
    const q = await runScope("path", { query: true, far: true });
    assert.deepEqual([q.r?.status, q.signed, q.paid], ["unsupported", [], []], said(q.r));
    assert.match(q.r.detail.reason, /--operator-permission/);
    const m = await runScope("path", { method: true, far: true });
    assert.deepEqual([m.r?.status, m.seen], ["unsupported", []], said(m.r));
    assert.match(m.r.detail.reason, /--operator-permission/);
    const allowed = await runScope("path", { query: true, far: true, opts: { operatorPermission: "https://example.org/consent/1" } });
    assert.ok(allowed.paid.length > 1, said(allowed.r));
  });
});

/** The command itself against the example shop, started by it. */
async function command(keeps: SiwxKeeps, args: string[]): Promise<{ code: number; doc: any; err: string }> {
  const r = await withPorts(1, ([port]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
    const at = (a: string) => a.replaceAll("BASE", `http://127.0.0.1:${port}`);
    execFile(process.execPath, [CLI, "probe", "--port", "0", "--timeout", "4", ...args.map(at), "--start", `SIWX_KEEPS=${keeps} PORT=${port} exec node ${SHOP}`],
      { maxBuffer: 1 << 24 }, (e, out, err) => ok({ code: e ? Number(e.code) : 0, out, err }));
  }));
  return { code: r.code, err: r.err, doc: JSON.parse(r.out.slice(r.out.indexOf("{\n"))) };
}
const TWO_PRICES = ["--by-query", "BASE/generate?tier=basic,BASE/generate?tier=premium", "--by-method", "BASE/item"];
const r11i = (doc: any) => doc.results.filter((x: any) => x.id === "R11i" || x.check.startsWith("R11i "));

describe("R11i from the command line", () => {
  test("R11i from the command: a warning that fails no run, unless it is asked to", async () => {
    const red = await command("path", TWO_PRICES), [r] = r11i(red.doc);
    assert.deepEqual([red.code, r?.status, r?.severity, r?.profile], [0, "fail", "warning", "security-profile"], red.err);
    assert.match(r.fix, /r11i/i);
    assert.equal((await command("path", [...TWO_PRICES, "--fail-on-warning"])).code, 1);
    const green = await command("operation", [...TWO_PRICES, "--fail-on-warning", "--fail-on-unsupported"]);
    assert.deepEqual([green.code, r11i(green.doc)[0]?.status], [0, "pass"], green.err);
  });
  test("R11i from the command: the seller's word is in the report, and goes with probe alone", async () => {
    const said = await command("path", [...TWO_PRICES, "--sign-in-opens-the-path", "--fail-on-warning"]);
    assert.deepEqual([said.code, r11i(said.doc).map((x: any) => x.status), said.doc.provenance.run.options.sign_in_opens_the_path], [0, ["not_applicable"], true], said.err);
    const alone = await command("path", ["--resource", "BASE/generate?tier=basic", "--sign-in-opens-the-path"]);
    assert.deepEqual([alone.doc.results.length > 1, r11i(alone.doc)], [true, []], "without two prices on one path it is never asked, with the word or without");
    for (const args of [["live", "--url", "http://127.0.0.1:1/x"], ["siwx", "--resource", "http://127.0.0.1:1/x"], ["client", "--start", "true"]]) {
      const [code, err] = await new Promise<[unknown, string]>((ok) => { execFile(process.execPath, [CLI, ...args, "--sign-in-opens-the-path"], (e, _o, x) => ok([e?.code, String(x)])); });
      assert.equal(code, 2, args[0]);
      assert.match(err, /^x402conf-svm: /, args[0]);
    }
  });
});

describe("R11 payment-to-request binding", { concurrency: true }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`R11 control: the stock @x402/express server passes R11 on ${net}`, async () => {
      const { results, failed: f } = await run("", net);
      assert.deepEqual(f, [], JSON.stringify(results, null, 1));
      assert.equal(results.length, 7);
      assert.equal(results[6].status, "not_applicable", "R11i: this server declares no sign-in-with-x");
    });
    test(`R11a R11b: a server that settles against the client's accepted requirements is caught on ${net}`,
      async () => {
        const { failed: f } = await run("trust_client", net);
        assert.deepEqual(f, ["R11a", "R11b", "R11c", "R11d"]);
      });
    test(`R11c R11d: a server that prices from the client's accepted requirements is caught on ${net}`, async () => {
      const { failed: f } = await run("trust_client", net);
      assert.ok(f.includes("R11c") && f.includes("R11d"), f.join(","));
    });
    test(`R11 control: a server that never serves a paid route is caught on ${net}`, async () => {
      const { failed: f } = await run("refuse_paid", net);
      assert.ok(f.includes("R11"), f.join(","));
    });
    test(`R11e: a server whose route matching sees the decoded path is caught on ${net}`, async () => {
      const { failed: f } = await run("decoded_match", net);
      assert.deepEqual(f, ["R11e"]);
    });
  }
});
