// XC-589: R19 asks whether a check ran before the work, and whether a payment for a foreign flow is rejected. The status of a refusal is told and decides
// nothing; an error or silence is no refusal; a fault is said before either. On loopback, behind the facilitator double.
import { TEST_PAY_TO } from "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { startDouble } from "../src/double.js";
import { probeFlows } from "../src/flow.js";

type Case = "check_fails" | "check_passes" | "wrong_flow" | "unknown_flow";
/** What a shop does otherwise in one case: the status of its answer (0: it hangs up), without a reason, with the goods, after its handler ran, or before it asked anybody. */
interface Otherwise { status?: number; reason?: false; serves?: true; works?: true; unasked?: true; settles?: true }
const NET = "eip155:84532";
const ACCEPTED = { scheme: "exact", network: NET, amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: TEST_PAY_TO.PAY_TO_EVM, maxTimeoutSeconds: 60,
  extra: { name: "USDC", version: "2", paymentFlow: "upfront" } };

async function r19(otherwise: Partial<Record<Case, Otherwise>> = {}) {
  const double = await startDouble(0);
  let ran = 0;
  const s = http.createServer(async (q, a) => {
    const say = (status: number, body: unknown, headers = {}) => { a.writeHead(status, { "content-type": "application/json", ...headers }); a.end(JSON.stringify(body)); };
    const offer = () => say(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required", resource: { url: "http://127.0.0.1/paid" }, accepts: [ACCEPTED] } as any) });
    const header = q.headers["payment-signature"];
    if (typeof header !== "string") return offer();
    const paymentPayload: any = decodePaymentSignatureHeader(header), flow = paymentPayload.accepted.extra.paymentFlow;
    const which: Case = flow === "escrow" ? "wrong_flow" : flow !== "upfront" ? "unknown_flow" : double.mode === "settle_failed" ? "check_fails" : "check_passes", o = otherwise[which] ?? {};
    const settle = async () => (await fetch(`${double.url}/settle`, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: ACCEPTED }) })).json() as any;
    const foreign = which === "wrong_flow" || which === "unknown_flow";
    const said = o.unasked || (foreign && !o.settles) ? null : await settle();
    if (o.works) ran++;
    if (o.serves || (which === "check_passes" && o.status === undefined && said?.success)) {
      ran += o.works ? 0 : 1;
      return say(200, { content: "paid content" }, said?.success ? { "PAYMENT-RESPONSE": encodePaymentResponseHeader(said) } : {});
    }
    if (o.status === 0) return void q.socket.destroy();
    say(o.status ?? 402, o.reason === false ? {} : { error: "this payment is refused" });
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  try {
    const [r] = await probeFlows(`http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, double, { network: NET, executed: () => ran });
    return { status: r.status, d: r.detail as any, text: JSON.stringify(r) };
  } finally { s.closeAllConnections(); await new Promise<void>((ok) => s.close(() => ok())); await double.close(); }
}
const REFUSALS = ["check_fails", "wrong_flow", "unknown_flow"] as const;

test("R19 fails no sound shop for the status of a refusal: 409, 403 and 422 pass in each refusal case, and the status is told", async () => {
  const plain = await r19();
  assert.deepEqual([plain.status, plain.d.note], ["pass", undefined], plain.text);
  for (const which of REFUSALS) for (const status of [409, 403, 422]) {
    const { status: got, d, text } = await r19({ [which]: { status } });
    assert.equal(got, "pass", `${which} ${status}: ${text}`);
    assert.match(d.note, which === "check_fails" ? new RegExp(`^told, not graded: a settlement that failed was answered ${status}; the transport's table has 402 for it \\(transports-v2/http\\.md, Payment Failed\\)$`)
      : new RegExp(`^told, not graded: a payment for the (escrow|bogus) flow was rejected with ${status}; V2 6\\.1 names no status$`));
  }
});

test("R19 tells of a 402 without a reason, and of a 5xx behind the payment service's clear no, and fails neither", async () => {
  const mute = await r19({ check_fails: { reason: false } }), badly = await r19({ check_fails: { status: 500 } });
  assert.deepEqual([mute.status, badly.status], ["pass", "pass"], mute.text + badly.text);
  assert.match(mute.d.note, /gives no reason/);
  assert.match(badly.d.note, /was answered 500; the transport's table has 402/);
});

test("R19 gives no pass where a refusal was an error or silence, and names the case", async () => {
  for (const [which, o] of [["wrong_flow", { status: 503 }], ["unknown_flow", { status: 429 }], ["check_fails", { status: 503, unasked: true }], ["check_fails", { status: 0 }],
    ["check_passes", { status: 503, unasked: true }], ["check_passes", { status: 0, unasked: true }],
    // charged once and an error came: a server that ate the money and a front that ate the answer look alike
    ["check_passes", { status: 500 }]] as [Case, Otherwise][]) {
    const { status, d, text } = await r19({ [which]: o });
    assert.equal(status, "unsupported", `${which}: ${text}`);
    assert.match(d.reason, new RegExp(`no check before the work: ${which}[^;]*\\(${o.status || "no answer"}(, [^)]*)?\\)$`));
  }
});

test("R19 says a fault first, whatever stands beside it", async () => {
  for (const [which, o, says] of [["check_fails", { serves: true }, /served although the check/], ["check_fails", { status: 409, works: true }, /executed before a check had passed/],
    ["check_fails", { status: 500, works: true }, /executed before a check had passed/], ["unknown_flow", { serves: true }, /signed for the bogus flow.*was served/],
    ["unknown_flow", { status: 409, settles: true }, /for the bogus flow.*reached \/settle/], ["check_passes", { status: 409 }, /the check passed was not served \(409\)/]] as [Case, Otherwise, RegExp][]) {
    const { status, d, text } = await r19({ wrong_flow: { status: 503 }, [which]: o });
    assert.equal(status, "fail", `${which} beside a 503: ${text}`);
    assert.match(d.error, says);
  }
  const beside = await r19({ check_passes: { status: 403, unasked: true }, check_fails: { serves: true } });
  assert.equal(beside.status, "fail", "a control that was refused before anybody was asked hides no goods given away");
  assert.match((await r19({ check_passes: { status: 403, unasked: true } })).d.reason, /refused before any facilitator call/);
});
