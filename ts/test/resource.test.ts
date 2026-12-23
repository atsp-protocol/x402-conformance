// P1-P7 in TypeScript must agree with the Python CLI on every answer: the same check passes or fails in both. The
// answers are served from loopback; nothing leaves the machine.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { fileURLToPath } from "node:url";
import { after, before, describe, test } from "node:test";
import { check402, checkPaymentRequired, fetch402, HSTS_WARNING } from "../src/resource.js";
import { userAgent } from "../src/report.js";

const SRC = fileURLToPath(new URL("../../../src", import.meta.url));
const b64 = (o: unknown) => Buffer.from(JSON.stringify(o)).toString("base64");
const b64url = (o: unknown) => Buffer.from(JSON.stringify(o)).toString("base64url");
// JSON.stringify writes 60.0 as 60, so the "60.0 on the wire" fixtures patch the encoded text.
const b64raw = (o: unknown, from: string, to: string) => Buffer.from(JSON.stringify(o).replace(from, to)).toString("base64");
const svm = { scheme: "exact", network: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
  payTo: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin", amount: "1000", maxTimeoutSeconds: 60,
  extra: { feePayer: "11111111111111111111111111111111" } };
const evm = { scheme: "exact", network: "eip155:84532", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", amount: "1000", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const v2 = (accepts: unknown[], extra: Record<string, unknown> = {}) =>
  ({ x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts, ...extra });
const v1 = { x402Version: 1, accepts: [{ scheme: "exact", network: "base-sepolia", asset: evm.asset, payTo: evm.payTo,
  maxAmountRequired: "1000", maxTimeoutSeconds: 60, resource: "http://127.0.0.1/paid", description: "x", extra: { name: "USDC", version: "2" } }] };

// name -> [status, headers, body]
type Fixture = [number, Record<string, string>, string];
const FIXTURES: Record<string, Fixture> = {
  "valid v2 svm": [402, { "payment-required": b64(v2([svm])) }, "{}"],
  "valid v2 evm": [402, { "payment-required": b64(v2([evm])) }, "{}"],
  "valid v2 base64url": [402, { "payment-required": b64url(v2([evm, svm])) }, "{}"],
  "valid v1 body": [402, {}, JSON.stringify(v1)],
  "200 not 402": [200, {}, "{}"],
  "402 without anything": [402, {}, "not json"],
  "header not base64": [402, { "payment-required": "%%%not-base64%%%" }, "{}"],
  "header base64 not json": [402, { "payment-required": Buffer.from("hello").toString("base64") }, "{}"],
  "v2 in the body": [402, {}, JSON.stringify({ ...v2([svm]), x402Version: 1, resource: undefined })],
  "version 3": [402, { "payment-required": b64({ ...v2([svm]), x402Version: 3 }) }, "{}"],
  "no resource url": [402, { "payment-required": b64({ ...v2([svm]), resource: {} }) }, "{}"],
  "empty accepts": [402, { "payment-required": b64(v2([])) }, "{}"],
  "amount as number": [402, { "payment-required": b64(v2([{ ...svm, amount: 1000 }])) }, "{}"],
  "amount negative": [402, { "payment-required": b64(v2([{ ...svm, amount: "-1" }])) }, "{}"],
  "amount null": [402, { "payment-required": b64(v2([{ ...svm, amount: null }])) }, "{}"],
  "amount missing": [402, { "payment-required": b64(v2([{ ...svm, amount: undefined }])) }, "{}"],
  "amount decimal": [402, { "payment-required": b64(v2([{ ...svm, amount: "0.01" }])) }, "{}"],
  "network not caip2": [402, { "payment-required": b64(v2([{ ...svm, network: "solana-devnet" }])) }, "{}"],
  "timeout missing": [402, { "payment-required": b64(v2([{ ...svm, maxTimeoutSeconds: undefined }])) }, "{}"],
  "valid timeout written 60.0": [402, { "payment-required": b64raw(v2([svm]), '"maxTimeoutSeconds":60', '"maxTimeoutSeconds":60.0') }, "{}"],
  "timeout fractional": [402, { "payment-required": b64(v2([{ ...svm, maxTimeoutSeconds: 60.5 }])) }, "{}"],
  "timeout zero as 0.0": [402, { "payment-required": b64raw(v2([svm]), '"maxTimeoutSeconds":60', '"maxTimeoutSeconds":0.0') }, "{}"],
  "amount trailing newline": [402, { "payment-required": b64(v2([{ ...svm, amount: "1000\n" }])) }, "{}"],
  "network trailing newline": [402, { "payment-required": b64(v2([{ ...svm, network: svm.network + "\n" }])) }, "{}"],
  "timeout bool": [402, { "payment-required": b64(v2([{ ...svm, maxTimeoutSeconds: true }])) }, "{}"],
  "payTo empty": [402, { "payment-required": b64(v2([{ ...svm, payTo: "" }])) }, "{}"],
  "extra not object": [402, { "payment-required": b64(v2([{ ...svm, extra: "x" }])) }, "{}"],
  "entry not object": [402, { "payment-required": b64(v2(["x", svm])) }, "{}"],
  "svm no feePayer": [402, { "payment-required": b64(v2([{ ...svm, extra: {} }])) }, "{}"],
  "svm bad feePayer": [402, { "payment-required": b64(v2([{ ...svm, extra: { feePayer: "0OIl" + "1".repeat(30) } }])) }, "{}"],
  "svm short feePayer": [402, { "payment-required": b64(v2([{ ...svm, extra: { feePayer: "2".repeat(32) } }])) }, "{}"],
  "evm no name": [402, { "payment-required": b64(v2([{ ...evm, extra: { version: "2" } }])) }, "{}"],
  "evm permit2": [402, { "payment-required": b64(v2([{ ...evm, extra: { assetTransferMethod: "permit2" } }])) }, "{}"],
  "evm unknown method": [402, { "payment-required": b64(v2([{ ...evm, extra: { assetTransferMethod: "magic" } }])) }, "{}"],
  "v1 missing description": [402, {}, JSON.stringify({ ...v1, accepts: [{ ...v1.accepts[0], description: undefined }] })],
  "upto scheme ignored by P5": [402, { "payment-required": b64(v2([{ ...svm, scheme: "upto", extra: {} }])) }, "{}"],
  "upto with paymentFlow": [402, { "payment-required": b64(v2([{ ...svm, scheme: "upto", extra: { paymentFlow: "escrow" } }])) }, "{}"],
  "valid paymentFlow empty": [402, { "payment-required": b64(v2([{ ...svm, extra: { ...svm.extra, paymentFlow: "" } }])) }, "{}"],
  "p4 keeps amount second entry": [402, { "payment-required": b64(v2([evm, { ...evm, amount: "0.5" }])) }, "{}"],
  "p4 keeps amount cut to 64": [402, { "payment-required": b64(v2(["x", { ...evm, amount: "9".repeat(100) + ".5",
    asset: "\u{1F600}".repeat(70) }, { ...evm, asset: undefined, amount: { value: "0.5" } }])) }, "{}"],
  "valid header over 8 KB": [402, { "payment-required": b64(v2([svm], { extensions: { pad: { info: "x".repeat(7000) } } })) }, "{}"],
};


// P4 by network (XC-135, XC-143): XRPL exact entries and a network the pinned snapshot has no scheme document for.
const xrpl = (network: string, asset: string, amount: string) => ({ scheme: "exact", network, asset,
  payTo: "rN7n3473SaZBCG4dFL83w7a1RXtXtbk2D9", amount, maxTimeoutSeconds: 600 });
const XRPL_IOU_HEX = "524C555344000000000000000000000000000000";  // scheme_exact_xrpl.md L130 and L173
// [fixture name, entry, P4 passes, the network a warning names or null]; a name starting "valid" passes every check
const P4_NETWORK_CASES: [string, Record<string, unknown>, boolean, string | null][] = [
  ...["xrpl:0", "xrpl:1"].flatMap((n) => [
    [`valid p4 xrpl ${n} XRP drops`, xrpl(n, "XRP", "1000000"), true, null],
    ...["USD", XRPL_IOU_HEX].flatMap((c) => ["0.01", "10.5"].map((amt) =>
      [`valid p4 xrpl ${n} ${c.length} ${amt}`, xrpl(n, c, amt), true, null])),
  ] as [string, Record<string, unknown>, boolean, string | null][]),
  ["valid p4 xrpl exponent", xrpl("xrpl:1", "USD", "1e-2"), true, "xrpl:1"],
  ["p4 xrpl XRP 0.5", xrpl("xrpl:0", "XRP", "0.5"), false, null],
  ...["0", "0.0", "-1", "+1", " 1", "1.", "abc"].map((amt) =>
    [`p4 xrpl USD ${JSON.stringify(amt)}`, xrpl("xrpl:0", "USD", amt), false, null] as [string, Record<string, unknown>, boolean, string | null]),
  ["p4 eip155 decimal", { ...evm, amount: "0.01" }, false, null],
  ["valid p4 undocumented network decimal", xrpl("stellar:pubnet", "USDC", "0.5"), true, "stellar:pubnet"],
];
// An integer string with the value zero is in atomic units, and V2 5.1.2 of the pinned spec does not say whether zero
// is allowed: a warning naming the network, beside a priced offer that passes. Any other bad amount still fails.
const P4_ZERO_CASES: [string, Record<string, unknown>, boolean, string | null][] = [
  ["valid p4 zero svm", { ...svm, amount: "0", extra: { ...svm.extra, freeTrial: true } }, true, svm.network],
  ["valid p4 zero evm", { ...evm, amount: "0", extra: { ...evm.extra, freeTrial: true } }, true, evm.network],
  ["valid p4 zero written 000", { ...evm, amount: "000" }, true, evm.network],
  ["valid p4 zero undocumented network", xrpl("stellar:pubnet", "USDC", "0"), true, "stellar:pubnet"],
  ...["0.0", "-0", "+0", " 0", "-1", ""].map((amt) =>
    [`p4 zero-like evm ${JSON.stringify(amt)}`, { ...evm, amount: amt }, false, null] as [string, Record<string, unknown>, boolean, string | null]),
  ["p4 zero as a number", { ...evm, amount: 0 }, false, null],
  ["p4 zero XRP drops", xrpl("xrpl:0", "XRP", "0"), false, null],
];
FIXTURES["valid v1 body zero amount"] = [402, {}, JSON.stringify({ ...v1, accepts: [{ ...v1.accepts[0], maxAmountRequired: "0" }] })];
FIXTURES["v1 body decimal zero amount"] = [402, {}, JSON.stringify({ ...v1, accepts: [{ ...v1.accepts[0], maxAmountRequired: "0.0" }] })];
FIXTURES["zero amount network not caip2"] = [402, { "payment-required": b64(v2([{ ...evm, network: "base-sepolia", amount: "0" }])) }, "{}"];
for (const [name, entry] of [...P4_NETWORK_CASES, ...P4_ZERO_CASES]) {
  FIXTURES[name] = [402, { "payment-required": b64(v2([entry])) }, "{}"];
}

let base = "";
let lastUA = "";
const server = http.createServer((rq, rs) => {
  lastUA = String(rq.headers["user-agent"] ?? "");
  const f = FIXTURES[decodeURIComponent((rq.url ?? "/").slice(1))];
  if (!f) { rs.writeHead(404); return rs.end(); }
  rs.writeHead(f[0], { "content-type": "application/json", ...f[1] });
  rs.end(f[2]);
});
before(() => new Promise<void>((ok) => server.listen(0, "127.0.0.1", () => {
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`; ok();
})));
after(() => new Promise<void>((ok) => server.close(() => ok())));

const verdicts = (checks: { check: string; pass: boolean; severity?: string }[]) =>
  checks.map((c) => `${c.check.split(" ")[0]}=${c.pass}/${c.severity ?? "error"}`).join(" ");

// Async on purpose: the fixture server runs in this process, so a blocking spawn would deadlock it.
function python(url: string): Promise<{ check: string; pass: boolean; severity?: string }[]> {
  return new Promise((ok, fail) => {
    const p = spawn("python3", ["-m", "x402conf", "resource", url], { env: { ...process.env, PYTHONPATH: SRC } });
    let out = "", err = "";
    p.stdout.on("data", (d) => { out += d; });
    p.stderr.on("data", (d) => { err += d; });
    p.on("error", fail);
    p.on("exit", (code) => (code === 0 ? ok(JSON.parse(out).results[0].checks) : fail(new Error(`python exited ${code}: ${err}`))));
  });
}

describe("P1-P7 parity with the Python CLI", () => {
  for (const name of Object.keys(FIXTURES)) {
    test(name, async () => {
      const url = base + encodeURIComponent(name);
      const ts = await checkPaymentRequired(url, { via: "node-test" });
      assert.equal(verdicts(ts.results), verdicts(await python(url)), JSON.stringify(ts.results, null, 1));
    });
  }
  test("the valid answers pass and every broken one fails somewhere", async () => {
    for (const [name, f] of Object.entries(FIXTURES)) {
      const ok = check402({ status: f[0], headers: f[1], body: f[2] }).every((c) => c.pass || c.severity === "warning");
      assert.equal(ok, name.startsWith("valid") || name.startsWith("upto") || name === "evm permit2", name);
    }
  });
});

describe("P6 and P7 in TypeScript", () => {
  const hdr = (n: number) => b64(v2([svm], { extensions: { pad: { info: "x".repeat(n) } } }));
  const p6 = (h: string) => check402({ status: 402, headers: { "payment-required": h }, body: "{}" }).find((c) => c.check.startsWith("P6 "))!;
  test("P6 passes a small header, warns above 8 KB and errors above 16 KB", () => {
    assert.deepEqual([p6(hdr(10)).pass, p6(hdr(10)).severity], [true, "warning"]);
    assert.deepEqual([p6(hdr(7000)).pass, p6(hdr(7000)).severity], [false, "warning"]);
    assert.deepEqual([p6(hdr(13000)).pass, p6(hdr(13000)).severity], [false, "error"]);
  });
  test("P7 warns on upto Solana without extra.paymentFlow, and only for V2", () => {
    const p7 = (a: unknown) => check402({ status: 402, headers: { "payment-required": b64(v2([a])) }, body: "{}" })
      .find((c) => c.check.startsWith("P7 "));
    assert.deepEqual([p7({ ...svm, scheme: "upto", extra: {} })!.pass, p7({ ...svm, scheme: "upto", extra: {} })!.severity],
      [false, "warning"]);
    assert.equal(p7({ ...svm, scheme: "upto", extra: { paymentFlow: "escrow" } })!.pass, true);
    assert.equal(check402({ status: 402, headers: {}, body: JSON.stringify(v1) }).some((c) => c.check.startsWith("P7 ")), false);
  });
});


describe("P4 by network (XC-135, XC-143)", () => {
  type P4 = { check: string; pass: boolean; detail?: any };
  const p4Of = (checks: P4[]) => checks.find((c) => c.check.startsWith("P4 "))!;
  async function same(name: string, wantPass: boolean, warnNet: string | null) {
    const ts = p4Of(check402({ status: 402, headers: FIXTURES[name][1], body: "{}" }) as P4[]);
    const py = p4Of(await python(base + encodeURIComponent(name)) as P4[]);
    assert.equal(ts.pass, wantPass, `${name}: ${JSON.stringify(ts)}`);
    assert.equal(py.pass, wantPass, `${name} (Python): ${JSON.stringify(py)}`);
    assert.deepEqual(ts.detail?.problems, py.detail?.problems, name);
    assert.deepEqual(ts.detail?.warnings, py.detail?.warnings, name);
    if (warnNet) {
      const [w, ...rest] = ts.detail.warnings;
      assert.equal(rest.length, 0, name);
      assert.deepEqual([w.network, w.severity], [warnNet, "warning"], name);
      assert.ok(w.warning.includes(warnNet), name);
    } else {
      assert.equal(ts.detail?.warnings, undefined, name);
    }
  }
  test("P4 XRPL passes XRP drops and issued-currency decimals on xrpl:0 and xrpl:1, as Python does", async () => {
    for (const [name, , pass, warn] of P4_NETWORK_CASES.filter(([n, , p, w]) => n.includes("xrpl") && p && !w)) {
      await same(name, pass, warn);
    }
  });
  test("P4 XRPL still fails the same entries as Python and warns on an exponent, naming the network", async () => {
    const cases = P4_NETWORK_CASES.filter(([n, , p, w]) => (!p || w !== null) && !n.includes("undocumented"));
    assert.equal(cases.length, 10);
    for (const [name, , pass, warn] of cases) await same(name, pass, warn);
  });
  test("P4 on a network with no scheme document warns on a decimal, as Python does (XC-135)", async () => {
    await same("valid p4 undocumented network decimal", true, "stellar:pubnet");
  });
  test("P4 passes an amount of zero in atomic units with a warning naming the network, and still fails every other bad amount, as Python does", async () => {
    assert.equal(P4_ZERO_CASES.filter(([, , p]) => p).length, 4);
    assert.equal(P4_ZERO_CASES.filter(([, , p]) => !p).length, 8);
    for (const [name, , pass, warn] of P4_ZERO_CASES) await same(name, pass, warn);
    const ts = p4Of(check402({ status: 402, headers: FIXTURES["valid p4 zero evm"][1], body: "{}" }) as P4[]);
    assert.match(ts.detail.warnings[0].warning, /^amount '0' on eip155:\d+ is a string of atomic units with the value zero; the pinned spec does not say whether an amount of zero is allowed, so it was not graded as a failure$/);
    // V1 is graded the same way, and the failure text no longer says "greater than 0".
    const v1Zero = p4Of(check402({ status: 402, headers: {}, body: FIXTURES["valid v1 body zero amount"][2] }) as P4[]);
    assert.equal(v1Zero.pass, true);
    assert.match(v1Zero.detail.warnings[0].warning, /^maxAmountRequired '0' is a string of atomic units with the value zero/);
    const dec = p4Of(check402({ status: 402, headers: FIXTURES["p4 eip155 decimal"][1], body: "{}" }) as P4[]);
    assert.deepEqual(dec.detail.problems[0].problems,
      ["amount must be a string of atomic units (an integer with no sign, decimal point or exponent)"]);
  });
});

describe("checkPaymentRequired", () => {
  test("sends one unpaid GET with the entry point in the User-Agent", async () => {
    await checkPaymentRequired(base + encodeURIComponent("valid v2 svm"), { via: "vitest" });
    assert.equal(lastUA, userAgent("vitest"));
    assert.match(lastUA, /^x402-conformance\/\d+\.\d+\.\d+ \(\+https:\/\/github.com\/atsp-protocol\/x402-conformance; via=vitest\)$/);
  });
  test("an unreachable URL is reported under P1 instead of throwing", async () => {
    const r = await checkPaymentRequired("http://127.0.0.1:9/paid", { timeoutMs: 2000 });
    assert.deepEqual([r.summary.failed_ids, r.summary.unsupported, r.results[0].check.slice(0, 2), r.results[0].pass], [[], true, "P1", false]);
    assert.equal(r.schema, "x402-conformance.report/1");
  });
});

// XC-128: P1 keeps the evidence of a non-402 answer, from the answer it already has (no extra request).
// The same body is served by tests/test_offline.py P1Evidence, so both CLIs report one shape.
export const P1_EVIDENCE_BODY = JSON.stringify({ error: "this route does not charge at this time", detail: "x".repeat(560) });
describe("P1 evidence", () => {
  let url = "";
  let hits = 0;
  const srv = http.createServer((rq, rs) => {
    hits++;
    if (rq.url === "/paid402") {
      rs.writeHead(402, { "content-type": "application/json", "payment-required": b64(v2([evm])) });
      rs.end("{}");
      return;
    }
    rs.writeHead(409, { "content-type": "application/json" });
    rs.end(P1_EVIDENCE_BODY);
  });
  before(() => new Promise<void>((ok) => srv.listen(0, "127.0.0.1", () => {
    url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`; ok();
  })));
  after(() => new Promise<void>((ok) => srv.close(() => ok())));

  test("P1 evidence: a 409 JSON answer with no PAYMENT-REQUIRED records the five fields", async () => {
    hits = 0;
    const rep = await checkPaymentRequired(`${url}/gone`);
    const p1 = rep.results.find((c) => c.check.startsWith("P1 "))!;
    assert.equal(p1.pass, false);
    // "holds" (XC-128-AC01): the five fields, whatever else XC-129 adds beside them (its not-a-paid-route warning)
    const d = p1.detail as Record<string, unknown>;
    assert.deepEqual({ http: d.http, content_type: d.content_type, payment_required_header: d.payment_required_header,
      x402_body: d.x402_body, body_excerpt: d.body_excerpt }, { http: 409, content_type: "application/json",
      payment_required_header: false, x402_body: false, body_excerpt: Buffer.from(P1_EVIDENCE_BODY).subarray(0, 512).toString("utf8") });
    assert.equal(hits, 1);
  });
  test("P1 evidence: x402_body is true only for x402Version with accepts or error", () => {
    const d = (body: string, headers: Record<string, string> = {}) =>
      check402({ status: 409, headers, body })[0]!.detail as Record<string, unknown>;
    assert.equal(d(JSON.stringify({ x402Version: 2, accepts: [] })).x402_body, true);
    assert.equal(d(JSON.stringify({ x402Version: 1, error: "X-PAYMENT header is required" })).x402_body, true);
    assert.equal(d(JSON.stringify({ error: "not found" })).x402_body, false);
    assert.equal(d(JSON.stringify({ accepts: [] })).x402_body, false);
    assert.equal(d("<html>moved</html>").x402_body, false);
    assert.equal(d("", { "payment-required": "e30=" }).payment_required_header, true);
    assert.equal(d("", {}).content_type, null);
  });
  test("P1 evidence unchanged on 402: the detail is {http: 402} and one request is sent", async () => {
    hits = 0;
    const rep = await checkPaymentRequired(`${url}/paid402`);
    const p1 = rep.results.find((c) => c.check.startsWith("P1 "))!;
    assert.deepEqual(p1.detail, { http: 402 });
    assert.equal(p1.pass, true);
    assert.equal(hits, 1);
  });
});

// XC-129: a 3xx or 4xx other than 402 with no x402 data is not a paid route at this time (P1 not_applicable, a warning);
// a 2xx, a 5xx and any non-402 answer that carries x402 data stay P1 errors. tests/test_offline.py serves the same routes.
const P1_NA_BODY = JSON.stringify({ error: "this route does not charge at this time" });
const P1_V1_BODY = JSON.stringify({ x402Version: 1, accepts: v1.accepts });
function p1Server(): { listen: () => Promise<string>; close: () => Promise<void> } {
  const srv = http.createServer((rq, rs) => {
    const route = rq.url ?? "";
    const send = (status: number, body: string, headers: Record<string, string> = {}) => {
      rs.writeHead(status, { "content-type": "application/json", ...headers }); rs.end(body);
    };
    if (route === "/gone409") return send(409, P1_NA_BODY);
    if (route === "/missing404") return send(404, JSON.stringify({ error: "not found" }));
    if (route === "/free200") return send(200, JSON.stringify({ content: "served without payment" }));
    if (route === "/broken500") return send(500, JSON.stringify({ error: "internal" }));
    if (route === "/pr409") return send(409, P1_NA_BODY, { "payment-required": b64(v2([evm])) });
    if (route === "/v1body200") return send(200, P1_V1_BODY);
    if (route === "/x402body409") return send(409, JSON.stringify({ x402Version: 2, accepts: [evm] }));
    send(418, "{}");
  });
  return {
    listen: () => new Promise((ok) => srv.listen(0, "127.0.0.1", () => ok(`http://127.0.0.1:${(srv.address() as AddressInfo).port}`))),
    close: () => new Promise((ok) => srv.close(() => ok())),
  };
}
describe("P1 not a paid route", () => {
  const s = p1Server(); let base = "";
  before(async () => { base = await s.listen(); });
  after(() => s.close());
  for (const route of ["/gone409", "/missing404"]) {
    test(`P1 not a paid route: ${route} is not_applicable with the warning, and summary.failed is 0`, async () => {
      const rep = await checkPaymentRequired(base + route);
      const p1 = rep.results.find((c) => c.check.startsWith("P1 "))!;
      assert.equal(p1.status, "not_applicable");
      assert.equal(p1.severity, "warning");
      assert.equal((p1.detail as Record<string, unknown>).warning, "not a paid route at this time");
      assert.equal(rep.summary.failed, 0);
      assert.deepEqual(rep.summary.not_applicable, ["P1"]);
    });
  }
});
describe("P1 not a paid route (pure)", () => {
  // fetch follows redirects, so a loopback route cannot show a 3xx to the check; check402 grades the answer itself
  test("P1 not a paid route: a 301 with no x402 data is not_applicable", () => {
    const p1 = check402({ status: 301, headers: { location: "/elsewhere" }, body: "" })[0]!;
    assert.deepEqual([p1.status, p1.severity, (p1.detail as Record<string, unknown>).warning],
      ["not_applicable", "warning", "not a paid route at this time"]);
  });
});
describe("P1 still fails (pure)", () => {
  test("P1 still fails: a 301 with a PAYMENT-REQUIRED header stays a P1 error", () => {
    const p1 = check402({ status: 301, headers: { "payment-required": b64(v2([evm])) }, body: "" })[0]!;
    assert.deepEqual([p1.status, p1.severity], ["fail", "error"]);
  });
  test("P1 still fails: a 299 (the 2xx edge) and a 600 stay P1 errors", () => {
    for (const status of [299, 600]) {
      const p1 = check402({ status, headers: {}, body: "" })[0]!;
      assert.deepEqual([p1.status, p1.severity], ["fail", "error"], String(status));
    }
  });
});
describe("P1 still fails", () => {
  const s = p1Server(); let base = "";
  before(async () => { base = await s.listen(); });
  after(() => s.close());
  for (const route of ["/free200", "/broken500", "/pr409", "/v1body200", "/x402body409"]) {
    test(`P1 still fails: ${route} stays a P1 error`, async () => {
      const rep = await checkPaymentRequired(base + route);
      const p1 = rep.results.find((c) => c.check.startsWith("P1 "))!;
      assert.equal(p1.status, "fail");
      assert.equal(p1.severity, "error");
      assert.deepEqual(rep.summary.failed_ids, ["P1"]);
    });
  }
});

// XC-147: a paid https route off loopback whose 402 has no Strict-Transport-Security gets a warning line in P1's detail.
// It never changes P1's grade, is not reported for http or loopback URLs, and comes from the answer P1 already has.
describe("P1 HSTS (XC-147)", () => {
  const HSTS = { "strict-transport-security": "max-age=31536000; includeSubDomains" };
  const p1 = (url: string | undefined, headers: Record<string, string>) =>
    check402({ status: 402, headers: { "payment-required": b64(v2([evm])), ...headers }, body: "", ...(url ? { url } : {}) })[0]!;
  const others = (url: string | undefined, headers: Record<string, string>) =>
    check402({ status: 402, headers: { "payment-required": b64(v2([evm])), ...headers }, body: "", ...(url ? { url } : {}) })
      .slice(1).map((c) => [c.check, c.pass, c.severity, c.detail]);
  test("P1 HSTS: an https 402 without Strict-Transport-Security gets the warning line and P1 still passes", () => {
    const r = p1("https://pay.example/paid", {});
    assert.deepEqual([r.pass, r.status, r.severity], [true, "pass", "error"]);
    assert.deepEqual(r.detail, { http: 402, hsts: false, warnings: [{ severity: "warning", warning: HSTS_WARNING }] });
    assert.match(HSTS_WARNING, /Strict-Transport-Security/);
    assert.equal((p1("https://pay.example/paid", { "strict-transport-security": "  " }).detail as { hsts: boolean }).hsts, false);
    // the other checks are the same as on the same answer recorded without its URL
    assert.deepEqual(others("https://pay.example/paid", {}), others(undefined, {}));
  });
  test("P1 HSTS: an https 402 with Strict-Transport-Security gets no warning line", () => {
    const r = p1("HTTPS://pay.example/paid", HSTS);
    assert.deepEqual([r.pass, r.status, r.severity], [true, "pass", "error"]);
    assert.deepEqual(r.detail, { http: 402, hsts: true });
  });
  test("P1 HSTS: an http or loopback 402 gets neither, with or without the header", () => {
    for (const url of ["http://pay.example/paid", "https://127.0.0.1:8443/paid", "https://localhost/paid", "https://[::1]/paid", undefined]) {
      for (const h of [{}, HSTS]) {
        const r = p1(url, h);
        assert.deepEqual([r.pass, r.status, r.detail], [true, "pass", { http: 402 }], `${url}`);
      }
    }
  });
  test("P1 HSTS: fetch402 records the URL and the warning needs no extra request", async () => {
    const sent: string[] = [];
    const fake = (async (u: string | URL | Request, init?: RequestInit) => {
      sent.push(`${init?.method ?? "GET"} ${String(u)}`);
      return new Response(null, { status: 402, headers: { "payment-required": b64(v2([evm])) } });
    }) as typeof fetch;
    const answer = await fetch402("https://pay.example/paid", { fetch: fake });
    assert.equal(answer.url, "https://pay.example/paid");
    const results = check402(answer);
    assert.deepEqual(results.filter((c) => !c.pass).map((c) => c.check), []);
    assert.deepEqual((results[0]!.detail as { warnings: unknown }).warnings, [{ severity: "warning", warning: HSTS_WARNING }]);
    assert.deepEqual(sent, ["GET https://pay.example/paid"]);
  });
});

describe("P4 keeps amount (XC-149)", () => {
  type P4 = { check: string; pass: boolean; detail?: any };
  const p4Of = (checks: P4[]) => checks.find((c) => c.check.startsWith("P4 "))!;
  test("P4 keeps amount: the second entry's amount 0.5 and asset on eip155:84532, as Python does", async () => {
    const name = "p4 keeps amount second entry";
    const ts = p4Of(check402({ status: 402, headers: FIXTURES[name][1], body: "{}" }) as P4[]);
    assert.equal(ts.pass, false, JSON.stringify(ts));
    assert.equal(ts.detail.problems.length, 1, JSON.stringify(ts));  // the first entry passes and is not repeated
    const [p] = ts.detail.problems;
    assert.deepEqual([p.index, p.network, p.amount, p.asset], [1, "eip155:84532", "0.5", evm.asset]);
    assert.ok(p.problems.length > 0);
    const py = p4Of(await python(base + encodeURIComponent(name)) as P4[]);
    assert.deepEqual(ts.detail.problems, py.detail.problems);
  });
  test("P4 keeps amount: V1 keeps maxAmountRequired under amount", () => {
    const body = JSON.stringify({ ...v1, accepts: [{ ...v1.accepts[0], maxAmountRequired: "0.5" }] });
    const ts = p4Of(check402({ status: 402, headers: {}, body }) as P4[]);
    const [p] = ts.detail.problems;
    assert.deepEqual([ts.pass, p.index, p.amount, p.asset, "maxAmountRequired" in p], [false, 0, "0.5", evm.asset, false]);
  });
  test("P4 keeps amount: cut to 64 code points, an object as its JSON, a non-object entry as null, as Python does", async () => {
    const name = "p4 keeps amount cut to 64";
    const ts = p4Of(check402({ status: 402, headers: FIXTURES[name][1], body: "{}" }) as P4[]);
    const [a, b, c] = ts.detail.problems;
    assert.deepEqual([a.index, a.amount, a.asset], [0, null, null]);
    assert.deepEqual([b.index, b.amount, b.asset], [1, "9".repeat(64), "\u{1F600}".repeat(64)]);
    assert.deepEqual([c.index, c.amount, c.asset], [2, '{"value":"0.5"}', null]);
    const py = p4Of(await python(base + encodeURIComponent(name)) as P4[]);
    assert.deepEqual(ts.detail.problems, py.detail.problems);
  });
});
