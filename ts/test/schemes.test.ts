// U1-U4 (upto) and B1-B4 (batch-settlement) against the scheme double, on Solana devnet and Base Sepolia. The upto
// control is a server on @x402/core with the stock upto scheme servers; the batch-settlement control keeps the
// per-channel state the bindings ask of a server. Each check passes its control and catches its faulty build, and a
// route that offers neither scheme is not graded.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentSignatureHeader } from "@x402/core/http";
import { batchChannel, batchPayload, probeBatch, probeUpto, startSchemeDouble } from "../src/schemes.js";
import { unrecoverableForm, type VoucherForm } from "../src/signer.js";
import { BASE_SEPOLIA, DEVNET, startUptoServer, type UptoFault } from "../example/upto-server.js";
import { startEscrowServer } from "../example/escrow-server.js";
import { startBatchServer, type BatchFault } from "../example/batch-server.js";
import { startStockBatchShop } from "./stock-batch-shop.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;

async function upto(fault: UptoFault, network: string, units = 300) {
  const double = await startSchemeDouble(0);
  const s = await startUptoServer(double.url, fault, network);
  try {
    const [u1, u2, u3, u4] = await probeUpto(`${s.base}/metered?units=${units}`, double, { network });
    return { u1, u2, u3, u4, d4: u4?.detail as any, d1: u1.detail as any, d2: u2.detail as any, d3: u3.detail as any, handled: s.handled,
      settles: double.settles };
  } finally { await s.close(); await double.close(); }
}

async function batch(fault: BatchFault, network: string) {
  const double = await startSchemeDouble(0);
  const s = await startBatchServer(double.url, fault, network);
  try {
    const [b1, b2, b3, b4] = await probeBatch(`${s.base}/api`, double, { network, redeem: () => s.redeem(), claimWaitMs: 500 });
    return { b1, b2, b3, b4, d4: b4?.detail as any, d1: b1.detail as any, d2: b2.detail as any, d3: b3.detail as any, settles: double.settles };
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`U1 control: a stock upto server charges metered usage below the maximum as metered, ${name}`, async () => {
    const { u1, d1, settles } = await upto("", net, 300);
    assert.equal(u1.pass, true, JSON.stringify(u1, null, 1));
    assert.equal(d1.served, true);
    assert.equal(settles.filter((x) => x.type !== "deposit").at(-1)?.amount, "3000");
  });
  test(`U1 control: a stock upto server caps usage above the maximum at the maximum, ${name}`, async () => {
    const { u1, settles } = await upto("", net, 5000);
    assert.equal(u1.pass, true, JSON.stringify(u1, null, 1));
    assert.equal(settles.filter((x) => x.type !== "deposit").at(-1)?.amount, "10000");
  });
  test(`U1 catches a server that charges metered usage above the authorised maximum (no_cap), ${name}`, async () => {
    const { u1, d1 } = await upto("no_cap", net, 5000);
    assert.equal(u1.pass, false, JSON.stringify(u1, null, 1));
    assert.match(d1.error, /settle 50000 against an authorised maximum of 10000/);
  });
  test(`U2 control: the stock server's PAYMENT-RESPONSE reports the amount it settled, ${name}`, async () => {
    const { u2, d2 } = await upto("", net, 300);
    assert.equal(u2.pass, true, JSON.stringify(u2, null, 1));
    assert.equal(d2.reported.amount, "3000");
  });
  test(`U2 catches a server that reports the authorised maximum instead of the settled amount (report_max), ${name}`,
    async () => {
      const { u1, u2, d2 } = await upto("report_max", net, 300);
      assert.equal(u1.pass, true, "the charge itself is within the maximum");
      assert.equal(u2.pass, false, JSON.stringify(u2, null, 1));
      assert.match(d2.error, /reports 10000, the settle charged 3000/);
    });
  test(`U3 control: the stock upto offer declares no flow but the binding's own, ${name}`, async () => {
    const { u3, d3 } = await upto("", net);
    assert.equal(u3.pass, true, JSON.stringify(u3, null, 1));
    assert.notEqual(d3.declared_flow, "upfront");
  });
  test(`U3 catches a server whose upto offer declares the upfront flow (upfront_flow), ${name}`, async () => {
    const { u3, d3 } = await upto("upfront_flow", net);
    assert.equal(u3.pass, false, JSON.stringify(u3, null, 1));
    assert.equal(d3.declared_flow, "upfront");
    assert.match(d3.error, /cannot be upfront/);
  });

  test(`B1 control: each commitment is served once with its identifier and charge, and a spent voucher is refused, ${name}`,
    async () => {
      const { b1, d1 } = await batch("", net);
      assert.equal(b1.pass, true, JSON.stringify(b1, null, 1));
      // Two paid requests on each of three channels, then the replay (later requests belong to B3).
      assert.equal(d1.requests.slice(0, 6).every((r: any) => r.served), true);
      assert.equal(d1.requests[6].served, false, "the replayed voucher is refused");
      assert.equal(d1.requests[6].status, 402);
    });
  test(`B1 catches a server that serves a voucher it has already been paid with (accept_replay), ${name}`, async () => {
    const { b1, d1 } = await batch("accept_replay", net);
    assert.equal(b1.pass, false, JSON.stringify(b1, null, 1));
    assert.match(d1.error, /already spent was served a second time/);
  });
  test(`B2 control: one redemption run claims each channel once at its latest voucher, and an idle run claims nothing, ${name}`,
    async () => {
      const { b2, d2 } = await batch("", net);
      assert.equal(b2.pass, true, JSON.stringify(b2, null, 1));
      assert.equal(d2.run1.report.length, net === DEVNET ? 3 : 4, "on EVM there is one channel more, on which B1 asked about the forms of a signature");
      assert.equal(d2.run2.claims, 0);
    });
  test(`B2 catches a server that claims every voucher it stored, not each channel's latest (claim_every_voucher), ${name}`,
    async () => {
      const { b2, d2 } = await batch("claim_every_voucher", net);
      assert.equal(b2.pass, false, JSON.stringify(b2, null, 1));
      assert.match(d2.error, /claimed channel .* 2 times/);
    });
  test(`B3 control: a partly failed run reports each channel's own outcome and claims only the failed ones again, ${name}`,
    async () => {
      const { b3, d3 } = await batch("", net);
      assert.equal(b3.pass, true, JSON.stringify(b3, null, 1));
      assert.ok(d3.failed_claims >= 1);
      assert.ok(d3.run3.report.some((x: any) => x.ok) && d3.run3.report.some((x: any) => !x.ok), "a partial failure");
      assert.equal(d3.run4.claimed, d3.failed_claims);
    });
  test(`B3 catches a server that records a failed claim batch as claimed (drop_failed), ${name}`, async () => {
    const { b3, d3 } = await batch("drop_failed", net);
    assert.equal(b3.pass, false, JSON.stringify(b3, null, 1));
    assert.match(d3.error, /as claimed, but its claim failed/);
  });
  test(`a route that offers neither upto nor batch-settlement is not graded by U1-U4 or B1-B4, ${name}`, async () => {
    const double = await startSchemeDouble(0);
    const s = await startBatchServer(double.url, "", net);
    const u = await startUptoServer(double.url, "", net);
    try {
      const rs = [...await probeUpto(`${s.base}/api`, double, { network: net }),
        ...await probeBatch(`${u.base}/metered`, double, { network: net, redeem: async () => [] })];
      assert.deepEqual(rs.map((r) => r.status), Array(8).fill("unsupported"));
      assert.ok(rs.every((r) => !r.pass));
    } finally { await s.close(); await u.close(); await double.close(); }
  });
}

test("B1 control: a voucher in high-s form and one with a v of 0 or 1 are refused, and the same voucher in its usual form is served", async () => {
  const { b1, d1 } = await batch("", BASE_SEPOLIA);
  assert.equal(b1.pass, true, JSON.stringify(b1, null, 1));
  assert.deepEqual(d1.forms.map((f: any) => [f.form, f.answer]), [["high_s", "refused"], ["v_0_1", "refused"], ["usual", "served"]]);
  assert.equal(d1.not_known, undefined);
  assert.equal(new Set(d1.forms.map((f: any) => f.voucher)).size, 1, "one voucher, written three ways");
  assert.equal(d1.warnings, undefined);
});
test("B1 warns of a server that serves a voucher whose signature the contract can't recover (any_form)", async () => {
  const { b1, b2, b3, d1 } = await batch("any_form", BASE_SEPOLIA);
  assert.deepEqual([b1.pass, b2.pass, b3.pass], [true, true, true], JSON.stringify(b1, null, 1));
  assert.deepEqual(d1.forms.map((f: any) => [f.form, f.served]), [["high_s", true], ["v_0_1", true], ["usual", true]]);
  assert.equal(d1.warnings.length, 2);
  assert.match(d1.warnings[0], /high-s form/);
  assert.match(d1.warnings[1], /v of 0 or 1/);
});
test("B1 control: a shop on the stock scheme server serves each usual voucher once and refuses both other forms", async () => {
  const double = await startSchemeDouble(0), s = await startStockBatchShop(double.url);
  try {
    const [b1] = await probeBatch(`${s.base}/api`, double, { network: BASE_SEPOLIA, redeem: async () => [] });
    assert.equal(b1.pass, true, JSON.stringify(b1, null, 1));
    assert.deepEqual((b1.detail as any).forms.map((f: any) => f.served), [false, false, true]);
  } finally { await s.close(); await double.close(); }
});
test("B1 asks for no other form of a signature on Solana, where a voucher's signature has one form", async () => {
  const { b1, d1 } = await batch("", DEVNET);
  assert.deepEqual([b1.pass, d1.forms, d1.warnings], [true, undefined, undefined]);
});
test("the stand-in refuses a voucher in one of the two forms and takes it in its usual one, as a payment service does", async () => {
  const d = await startSchemeDouble(0), accepted = { scheme: "batch-settlement", network: BASE_SEPOLIA, amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payTo: "0x" + "12".repeat(20), extra: { receiverAuthorizer: "0x" + "34".repeat(20), withdrawDelay: 900, name: "USDC", version: "2" } };
  try {
    const ch = batchChannel(accepted), ask = async (form?: VoucherForm) => await (await fetch(`${d.url}/verify`, { method: "POST", body: JSON.stringify({ x402Version: 2,
      paymentPayload: { x402Version: 2, accepted, payload: batchPayload(accepted, ch.id, "1000", undefined, { salt: ch.salt, form }) }, paymentRequirements: accepted }) })).json() as any;
    assert.equal((await ask()).isValid, true);
    for (const form of ["high_s", "v_0_1"] as const) {
      const said = await ask(form);
      assert.deepEqual([said.isValid, said.invalidReason], [false, "invalid_batch_settlement_evm_voucher_signature"]);
    }
  } finally { await d.close(); }
});

/** The batch example behind a door that answers a voucher itself: `say` gets the form of its signature and says a status, or nothing to let it through. */
async function door(say: (form: "usual" | "odd", oddSeen: Set<string>, channel: string) => number | undefined) {
  const double = await startSchemeDouble(0), s = await startBatchServer(double.url, "", BASE_SEPOLIA), odd = new Set<string>();
  const front = http.createServer(async (rq, rs) => {
    const sent = rq.headers["payment-signature"], v = typeof sent === "string" ? (decodePaymentSignatureHeader(sent) as any).payload.voucher : null;
    const form = v && unrecoverableForm(v.signature) ? "odd" : "usual";
    if (form === "odd") odd.add(v.channelId);
    const status = v ? say(form, odd, v.channelId) : undefined;
    if (status === 0) return rs.destroy();
    if (status) { rs.writeHead(status); return rs.end("{}"); }
    const r = await fetch(s.base + rq.url, { headers: sent ? { "payment-signature": String(sent) } : {} });
    rs.writeHead(r.status, Object.fromEntries(["payment-required", "payment-response"].flatMap((h) => (r.headers.get(h) ? [[h, r.headers.get(h)!]] : []))));
    rs.end(await r.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try { return await probeBatch(`http://127.0.0.1:${(front.address() as AddressInfo).port}/api`, double, { network: BASE_SEPOLIA, redeem: () => s.redeem() }); }
  finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
}
test("B1 warns, and fails nothing, where a voucher in another form costs the same voucher its place in its usual form", async () => {
  const rs = await door((form, odd, channel) => (form === "odd" || odd.has(channel) ? 402 : undefined)), d = rs[0].detail as any;
  assert.deepEqual(rs.slice(0, 3).map((r) => r.status), ["pass", "pass", "pass"], JSON.stringify(rs, null, 1));
  assert.deepEqual(d.forms.map((f: any) => f.answer), ["refused", "refused", "refused"]);
  assert.equal(d.warnings.length, 1);
  assert.match(d.warnings[0], /usual form was refused \(status 402\).*Only the payer's own key/);
});
test("B1 takes a limit, an error or silence for no refusal of another form, and says that nothing is known of it", async () => {
  for (const status of [429, 408, 503, 0]) {
    const rs = await door((form) => (form === "odd" ? status : undefined)), d = rs[0].detail as any;
    assert.equal(rs[0].status, "pass", JSON.stringify(rs[0], null, 1));
    assert.deepEqual([d.forms.map((f: any) => f.answer), d.warnings], [["nothing", "nothing", "served"], undefined]);
    assert.equal(d.not_known.length, 2);
    assert.match(d.not_known[0], new RegExp(`status ${status}, which is neither yes nor no`));
  }
  const after = await door((form, odd, channel) => (form === "usual" && odd.has(channel) ? 500 : undefined)), d = after[0].detail as any;
  assert.deepEqual([after[0].status, d.warnings, d.not_known.length], ["pass", undefined, 1], "an error after them is no refusal of the sound one either");
});

test("U4 control: payments that come one after the other are served, and of those that come at once the settled one alone gets the goods", async () => {
  const { u4, d4, settles } = await upto("", BASE_SEPOLIA, 300);
  assert.deepEqual([u4?.pass, u4?.status], [true, "pass"], JSON.stringify(u4, null, 1));
  assert.deepEqual(d4.one_after_the_other.map((r: any) => [r.served, r.settled]), Array(3).fill([true, true]));
  assert.equal(d4.at_once.length, 3);
  assert.equal(d4.at_once.filter((r: any) => r.settled).length, 1);
  assert.ok(d4.at_once.every((r: any) => r.served === r.settled), JSON.stringify(d4.at_once));
  assert.equal(settles.filter((s) => !s.success).length, 2, "the stand-in refused two for want of allowance");
  assert.match(d4.compared, /2 of 3 .* 2 after \/settle had refused/);
});
test("U4 catches a server that gives the goods for payments whose settlement was refused (serve_refused)", async () => {
  const { u1, u2, u3, u4, d4 } = await upto("serve_refused", BASE_SEPOLIA, 300);
  assert.deepEqual([u1.pass, u2.pass, u3.pass], [true, true, true], "one payment alone shows nothing");
  assert.deepEqual([u4?.pass, u4?.status], [false, "fail"], JSON.stringify(u4, null, 1));
  assert.match(d4.error, /2 of 3 payments that came at once got the goods although \/settle refused them/);
});
test("U4 does not apply on Solana, where each payment brings its own escrow", async () => {
  const { u4 } = await upto("serve_refused", DEVNET, 300);
  assert.equal(u4?.status, "not_applicable", JSON.stringify(u4));
});
test("U4 is not graded where the request is charged nothing, or where the same payments are not served one after the other", async () => {
  const free = await upto("serve_refused", BASE_SEPOLIA, 0);
  assert.equal(free.u4?.status, "unsupported", JSON.stringify(free.u4));
  assert.match(free.d4.reason, /charged 0/);
  const { rs, paid } = await uptoDoor((n) => (n > 2 ? 429 : undefined));
  assert.equal(rs[3]?.status, "unsupported", JSON.stringify(rs[3]));
  assert.match((rs[3].detail as any).reason, /one after the other/);
  assert.equal(paid, 3, "nothing is sent at once then");
});
/** The upto example behind a door: `say` gets the number of the paid request and the example's own status, and may put another one in its place. */
async function uptoDoor(say: (n: number, status?: number) => number | undefined) {
  const double = await startSchemeDouble(0), s = await startUptoServer(double.url, "", BASE_SEPOLIA);
  let paid = 0;
  const front = http.createServer(async (rq, rs) => {
    const sent = rq.headers["payment-signature"], n = sent ? ++paid : 0, early = n ? say(n) : undefined;
    if (early) { rs.writeHead(early); return rs.end("{}"); }
    const r = await fetch(s.base + rq.url, { headers: sent ? { "payment-signature": String(sent) } : {} }), late = n ? say(n, r.status) : undefined;
    if (late === 0) return rs.destroy();
    rs.writeHead(late ?? r.status, Object.fromEntries(["payment-required", "payment-response"].flatMap((h) => (r.headers.get(h) ? [[h, r.headers.get(h)!]] : []))));
    rs.end(await r.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    return { rs: await probeUpto(`http://127.0.0.1:${(front.address() as AddressInfo).port}/metered?units=300`, double, { network: BASE_SEPOLIA }), paid };
  } finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
}
test("U1 and U2 fail no shop that refused the paid request and settled nothing: nobody was charged, and nothing is graded", async () => {
  for (const status of [500, 503, 422, 402, 429]) {   // such as a shop whose meter gave a number below zero, or one that checks the payment itself
    const { rs } = await uptoDoor((n) => (n === 1 ? status : undefined));
    for (const r of rs.slice(0, 2)) {
      assert.equal(r.status, "unsupported", `${status}: ${JSON.stringify(r)}`);
      assert.match(String((r.detail as any).reason), new RegExp(`^the paid request was not served \\(status ${status}\\)`));
    }
  }
  const free = (await uptoDoor((n) => (n === 1 ? 200 : undefined))).rs;
  assert.equal(free[0].status, "fail", "served without a settle stays a failure");
  assert.match((free[0].detail as any).error, /served without a settle/);
  // Solana: the deposit was taken, the handler failed, and nothing came after it. The money is held, and the reason says so
  const double = await startSchemeDouble(0), shop = await startEscrowServer(double.url, "leaves_the_hold", DEVNET);
  try {
    for (const r of (await probeUpto(`${shop.base}/fail`, double, { network: DEVNET })).slice(0, 2)) {
      assert.equal(r.status, "unsupported", JSON.stringify(r));
      assert.match(String((r.detail as any).reason), /^the paid request was not served \(status 500\)\. A deposit was taken, and no charge followed/);
    }
  } finally { await shop.close(); await double.close(); }
});
/** The batch example behind a door that answers `status` itself to the paid requests that `mine` takes, counted from 1. With `behind` the shop gets the request first,
 *  and takes the voucher; with `bare` no answer says what was charged. */
async function batchDoor(fault: BatchFault, network: string, status: number, mine: (n: number) => boolean, { redeem, behind, bare }: { redeem?: () => Promise<any[]>; behind?: boolean; bare?: boolean } = {}) {
  const double = await startSchemeDouble(0), s = await startBatchServer(double.url, fault, network);
  let n = 0;
  const front = http.createServer(async (rq, rs) => {
    const sent = rq.headers["payment-signature"];
    const turned = Boolean(sent) && mine(++n), own = () => void (status ? rs.writeHead(status).end("{}") : rs.destroy());
    if (turned && !behind) return own();
    const r = await fetch(s.base + rq.url, { headers: sent ? { "payment-signature": String(sent) } : {} });
    if (turned) return own();
    rs.writeHead(r.status, Object.fromEntries(["payment-required", ...(bare ? [] : ["payment-response"])].flatMap((h) => (r.headers.get(h) ? [[h, r.headers.get(h)!]] : [])))).end(await r.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  try {
    const rs = await probeBatch(`http://127.0.0.1:${(front.address() as AddressInfo).port}/api`, double, { network, redeem: redeem ?? (() => s.redeem()), claimWaitMs: 200 });
    return { b1: rs[0], b2: rs[1], b3: rs[2], said: JSON.stringify(rs.slice(0, 3), null, 1) };
  } finally { front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
}
// the paid requests: 1 to 6 open three channels and pay once more on each, 7 is the voucher that was spent already; the odd forms have 8 to 11 on EVM; then come three new vouchers
const freshFrom = (network: string) => (network === BASE_SEPOLIA ? 12 : 8);
test("B1, B2 and B3 fail no sound shop for a voucher that got an error, a limit or silence, and name it", { timeout: 240_000 }, async () => {
  for (const [, network] of NETS) for (const status of [503, 429, 0]) {
    // the door answers in the shop's place, alone or from there on; or the shop takes the voucher, and its answer is lost behind it
    await Promise.all([1, 2, 3, 4, 5, 6, 7].flatMap((k) => (["alone", "from", "behind"] as const).map(async (how) => {
      const r = await batchDoor("", network, status, (n) => (how === "from" ? n >= k : n === k), { behind: how === "behind" });
      assert.equal(r.b1.status, "unsupported", `${network}, ${k}, ${status}: ${r.said}`);
      assert.match(String((r.b1.detail as any).reason), /^no word on: /);
      assert.ok(r.b2.status !== "fail" && r.b3.status !== "fail", `${network}, ${k}, ${status}: ${r.said}`);
    })));
    for (const k of [0, 1, 2]) for (const behind of [false, true]) {
      const r = await batchDoor("", network, status, (n) => n === freshFrom(network) + k, { behind });
      assert.deepEqual([r.b1.status, r.b2.status, r.b3.status], ["pass", "pass", "unsupported"], `${network}, new voucher ${k}, ${status}: ${r.said}`);
      assert.match(String((r.b3.detail as any).reason), /^a new voucher was not served on /);
    }
  }
});
test("B1 to B3 still catch each faulty shop with a 503 beside the fault, and a plain refusal of a valid voucher stays B1's failure", async () => {
  for (const [, network] of NETS) {
    const again = await batchDoor("accept_replay", network, 503, (n) => n === 4), every = await batchDoor("claim_every_voucher", network, 503, (n) => n === 4);
    assert.equal(again.b1.status, "fail", again.said);
    assert.equal(every.b2.status, "fail", every.said);
    const dropped = await batchDoor("drop_failed", network, 503, (n) => n === freshFrom(network) + 2);
    assert.equal(dropped.b3.status, "fail", dropped.said);
    const none = await batchDoor("", network, 503, (n) => n === 4, { redeem: async () => [] });
    assert.equal(none.b2.status, "fail", none.said);
    assert.match(String((none.b2.detail as any).error), /claimed channel \S+ 0 times/);
  }
  for (const status of [402, 403, 409]) assert.equal((await batchDoor("", BASE_SEPOLIA, status, (n) => n === 4)).b1.status, "fail", String(status));
  // a valid voucher that is refused after the redemption runs: B1 has passed by then, so B3 says it
  const later = await batchDoor("", BASE_SEPOLIA, 402, (n) => n === freshFrom(BASE_SEPOLIA));
  assert.deepEqual([later.b1.status, later.b3.status], ["pass", "fail"], later.said);
  assert.match(String((later.b3.detail as any).error), /a valid new voucher was not served after the redemption runs \(status 402\)/);
  // a shop that serves and doesn't say what it charged: B1's failure, and its channels are looked for in B2 all the same
  const bare = await batchDoor("", BASE_SEPOLIA, 503, () => false, { bare: true }), idle = await batchDoor("", BASE_SEPOLIA, 503, () => false, { bare: true, redeem: async () => [] });
  assert.deepEqual([bare.b1.status, bare.b2.status, idle.b2.status], ["fail", "pass", "fail"], bare.said + idle.said);
});
test("U4 takes a limit, an error or silence for no refusal, and passes a shop that refuses the others before it asks for a settlement", async () => {
  for (const status of [404, 408, 429, 500, 503]) {   // of those that come at once the door lets one through, and answers the others itself: /settle has said nothing of them
    const { rs } = await uptoDoor((n) => (n > 5 ? status : undefined)), d = rs[3].detail as any;
    assert.equal(rs[3].status, "unsupported", JSON.stringify(rs[3], null, 1));
    assert.match(d.reason, /is no refusal/);
    assert.equal(d.not_known.length, 1);
  }
  for (const [status, verdict] of [[500, "pass"], [429, "pass"], [0, "unsupported"]] as const) {   // /settle said no, and that comes out as this: a refusal, badly told, unless nothing comes
    const { rs } = await uptoDoor((n, its) => (n > 4 && its !== undefined && its !== 200 ? status : undefined));
    assert.equal(rs[3].status, verdict, JSON.stringify(rs[3], null, 1));
  }
  const { rs } = await uptoDoor((n) => (n > 5 ? 409 : undefined));   // one at a time for each payer
  assert.equal(rs[3].status, "pass", JSON.stringify(rs[3], null, 1));
  assert.match((rs[3].detail as any).compared, /2 of 3 .* 0 after \/settle had refused, 2 before it was asked/);
});

test("B4 control: a server that serves while the payer takes the deposit back and claims the voucher in its redemption run passes", async () => {
  const { b4, d4, settles } = await batch("", BASE_SEPOLIA);
  assert.deepEqual([b4?.pass, b4?.status], [true, "pass"], JSON.stringify(b4, null, 1));
  assert.deepEqual(d4.requests.map((r: any) => r.served), [true, true, true], "two without a withdrawal, one with it");
  assert.equal(d4.answer, "served, and claimed by the redemption run");
  assert.match(d4.compared, /two vouchers were served before the withdrawal began, and the next one was served, and a claim/);
  assert.equal(settles.at(-1)?.claims[0]?.maxClaimableAmount, d4.requests[2].voucher);
});
test("B4 control: a shop on the stock scheme server passes, whether it refuses the voucher or serves and claims it", async () => {
  for (const [freshForMs, answer] of [[0, "refused"], [undefined, "served, and claimed by the redemption run"]] as const) {
    const double = await startSchemeDouble(0), s = await startStockBatchShop(double.url, freshForMs);
    try {
      const rs = await probeBatch(`${s.base}/api`, double, { network: BASE_SEPOLIA, redeem: s.redeem, claimWaitMs: 500 });
      assert.deepEqual(rs.map((r) => r.status), Array(4).fill("pass"), JSON.stringify(rs, null, 1));
      assert.equal((rs[3].detail as any).answer, answer);
    } finally { await s.close(); await double.close(); }
  }
});
test("B4 warns of a server that serves a channel whose payer takes the deposit back and never claims it (skips_withdrawing)", async () => {
  const { b1, b2, b3, b4, d4 } = await batch("skips_withdrawing", BASE_SEPOLIA);
  assert.deepEqual([b1.pass, b2.pass, b3.pass], [true, true, true], "nobody takes money out in the three before");
  assert.deepEqual([b4?.pass, b4?.status, (b4 as any)?.severity], [false, "fail", "warning"], JSON.stringify(b4, null, 1));
  assert.match(d4.error, /neither the redemption run nor the time after it brought a claim/);
});
test("B4 waits for a claim that comes a moment after the redemption run has ended", async () => {
  const double = await startSchemeDouble(0), s = await startBatchServer(double.url, "", BASE_SEPOLIA);
  let runs = 0;
  try {
    const rs = await probeBatch(`${s.base}/api`, double, { network: BASE_SEPOLIA, claimWaitMs: 5000,
      redeem: async () => { if (++runs < 5) return s.redeem(); setTimeout(() => void s.redeem(), 700); return []; } });
    assert.deepEqual([rs[3]?.pass, runs], [true, 5], JSON.stringify(rs[3]));
  } finally { await s.close(); await double.close(); }
});
test("B4 does not apply on Solana, and without a redemption run B1 alone is graded", async () => {
  assert.equal((await batch("", DEVNET)).b4?.status, "not_applicable");
  const double = await startSchemeDouble(0), s = await startBatchServer(double.url, "", BASE_SEPOLIA);
  try {
    const rs = await probeBatch(`${s.base}/api`, double, { network: BASE_SEPOLIA });
    assert.deepEqual(rs.map((r) => r.status), ["pass", "unsupported", "unsupported", "unsupported"]);
    assert.match(String((rs[3].detail as any).reason), /--redeem/);
  } finally { await s.close(); await double.close(); }
});
test("B4 takes a limit, an error or silence for no refusal, nor a refusal by a server that did not ask, nor a redemption run that broke off", async () => {
  for (const status of [429, 503, 0, 402]) {
    const seen = new Map<string, number>();
    const rs = await door((_form, _odd, channel) => { seen.set(channel, (seen.get(channel) ?? 0) + 1); return seen.size === 5 && seen.get(channel) === 3 ? status : undefined; });
    assert.equal(rs[3].status, "unsupported", JSON.stringify(rs[3], null, 1));
    assert.match(String((rs[3].detail as any).reason), status === 402 ? /before \/verify was asked/ : /is no refusal/);
  }
  const double = await startSchemeDouble(0), s = await startBatchServer(double.url, "", BASE_SEPOLIA);
  let runs = 0;
  try {
    const rs = await probeBatch(`${s.base}/api`, double, { network: BASE_SEPOLIA, claimWaitMs: 200, redeem: () => (++runs < 5 ? s.redeem() : Promise.reject(new Error("no connection"))) });
    assert.deepEqual([rs[3].status, (rs[3].detail as any).redemption_error], ["unsupported", "Error: no connection"]);
  } finally { await s.close(); await double.close(); }
});
