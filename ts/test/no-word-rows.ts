// Rows of ts/test/no-word-everywhere.test.ts: which probe grades a check, and the sound shop it is run on. What a row may hold is said in no-word-frame.ts.
import "./test-pay-to.js";
import { startBatchServer } from "../example/batch-server.js";
import { startBindingServer } from "../example/binding-server.js";
import { startDeliveryServer } from "../example/delivery-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { startOrderServer } from "../example/order-server.js";
import { startRetryServer } from "../example/retry-server.js";
import { startSiwxRulesServer } from "../example/siwx-server.js";
import { probeAbort } from "../src/abort.js";
import { probeBinding } from "../src/binding.js";
import { probeBodyBinding } from "../src/body-binding.js";
import { probeCacheLeak } from "../src/cache.js";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { probeDelivery } from "../src/delivery.js";
import { BASE_SEPOLIA } from "../src/double.js";
import { probeHead } from "../src/head.js";
import { probeMcpTransport } from "../src/mcp-transport.js";
import { probeMcpOwnTerms, probeOwnTerms } from "../src/own-terms.js";
import { probe, type Result } from "../src/probe.js";
import { probeRepeatedHeader } from "../src/repeated-header.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeBatch } from "../src/schemes.js";
import { probeItemBinding } from "../src/seller-told.js";
import { probeSettlementResponse } from "../src/settlement-response.js";
import { probeSiwx } from "../src/siwx.js";
import { type At, orBehind, type Row, type Seen, type Started, type Turn } from "./no-word-frame.js";
import { MORE } from "./no-word-rows-more.js";

const net = { network: BASE_SEPOLIA } as const;
const on = (s: { close(): Promise<unknown> }, origin: string, run: (at: At, double: any) => Promise<Result[]>): Started => ({ origins: [origin], run, close: () => s.close() });
/** The sound shop that keeps a record, and a probe that takes its address. */
const onHardened = (ids: string[], run: (url: string, double: any) => Promise<Result[]>, more: Partial<Row> = {}): Row => ({ ids, ...more,
  start: async (f) => { const s = await startHardenedServer(f, BASE_SEPOLIA); return on(s, s.url, (at, d) => run(at(s.url), d)); } });
/** None of the turned requests is one of the nth paid ones. */
const notPaid = (...nth: number[]) => (turned: Seen[]) => turned.every((q) => !nth.includes(q.nthPaid));
const OWN = "the turned request is another check's: this one's own payment was answered, and it is the only one it looks at";
/** Or the shop took the request, met the fault of the payment service and did its work, and only its answer was lost: no goods went out, which is all these ask. */
const orReached = (when: (turned: Seen[]) => boolean) => (turned: Seen[], turn: Turn) => when(turned) || turn.behind === true;
const REACHED = "the turned request is another check's; or the shop had met the fault of the payment service before its answer was lost, and gave no goods for it";
/** Of `copies` that were sent at least two were answered: they were compared, and the result names the rest. */
const twoLeft = (copies: number) => ({ when: (turned: Seen[]) => turned.every((q) => q.paid) && turned.length <= copies - 2, says: /no_word_from/,
  why: "at least two of the copies were answered and compared, and the result says how many were not" });
const NOTICE = { when: (turned: Seen[]) => turned.every((q) => q.rpc === "notifications/initialized"), why: "it is a notification: nobody waits for an answer, and no call depends on it" };
const tool = (url: string) => ({ url, tool: PAID_TOOL, arguments: { city: "Bern" } });

export const ROWS: Record<string, Row> = {
  ...MORE,
  "the double's faults": onHardened(["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10"], (u, d) => probe(u, d, { ...net, deadlineMs: 4_000 }), {
    passes: { R0: { when: (t) => t.every((q) => q.n > 1), why: "it looks at the first unpaid request alone, and that one was answered" }, R1: { when: notPaid(1), why: OWN }, R2: { when: orBehind(notPaid(2, 3), 2), why: "the turned request is another check's; or the first of its two payments was settled and only its answer was lost, and the second one was refused in words" },
      ...Object.fromEntries([3, 4, 5, 6, 7, 8].map((i) => [`R${i}`, { when: orReached(notPaid(i + 1)), why: REACHED }])), R10: { when: notPaid(1), why: OWN },
      R9: { when: orReached(notPaid(10)), why: "its own payment was answered, or the shop had met the fault before its answer was lost; what comes after it, payments of one payer side by side, is told beside the verdict, with what was not seen" } },
    mayFail: { R1: { when: (t) => t.some((q) => q.nthPaid === 1), why: "it grades that a settled payment is served, and says of an answer without goods that nothing was served" } },
    mayThrow: { when: (t, turn) => turn.status === 0 && t.some((q) => q.n === 1), why: "no answer at all to the first request: the command says that the address gave no answer, and grades nothing" } }),
  "parallel requests": onHardened(["R12"], (u, d) => probeParallel(u, d, net), { passes: { R12: twoLeft(8) } }),
  "two replicas": onHardened(["R13"], (u, d) => probeReplicas(u, u, d, net), { passes: { R13: twoLeft(4) } }),
  "HEAD": onHardened(["R16"], (u, d) => probeHead(u, d, net)),
  "a cache": onHardened(["R17"], (u, d) => probeCacheLeak(u, d, net)),
  "a lost connection": { ids: ["R23"], start: async (f) => { const s = await startRetryServer(f, "", BASE_SEPOLIA); return on(s, s.url, (at, d) => probeAbort(at(s.url), d, net)); },
    passes: { R23: { when: orBehind(() => false, 1), why: "the probe itself hangs up before that answer comes: it reads none there, by design" } } },
  "the receipt": onHardened(["R30"], (u, d) => probeSettlementResponse(u, d, net), { passes: { R30: { when: notPaid(1), says: (turn) => (turn.behind ? null : /not_seen/),
    why: "it passes for the receipt of the settled payment, which it read, and names the half that it did not see; behind the shop the payment service had said no, and an error is the refusal then" } } }),
  "one payment at once": onHardened(["R28", "R35"], (u, d) => probeIdenticalPayment(u, d, net), { passes: { R35: { says: /no_word_from/,
    when: (t, turn) => t.every((q) => q.paid) && t.length <= 6 && !(turn.behind === true && t.some((q) => q.shopSaid !== undefined && q.shopSaid >= 200 && q.shopSaid < 300)),
    why: "at least two copies were answered and compared, and the result names the rest; a pass is not right where the one copy that was served had its own answer lost behind the shop (charged once, served nobody): that is no word, not a pass" } } }),
  "own terms": onHardened(["R37"], (u, d) => probeOwnTerms(u, d, net)),
  "a repeated header": onHardened(["R43"], (u, d) => probeRepeatedHeader(u, d, net), { passes: { R43: { when: orBehind(() => false, 1, 2), why: "the payment service had said no to that payment, so the error is what a buyer gets for a refusal: it was read, and it repeats nothing" } } }),
  "two prices": { ids: ["R11", "R11a", "R11b", "R11c", "R11d", "R11e"],
    passes: { R11: { when: (t) => t.every((q) => q.n > 4), why: "it is the control of the two addresses, and its four requests were answered" }, R11a: { when: (t) => t.every((q) => q.n > 3 && q.nthPaid !== 3), why: OWN },
      R11b: { when: (t) => t.every((q) => q.n > 3 && ![4, 5, 6].includes(q.nthPaid)), why: OWN },
      ...Object.fromEntries([["R11c", "/item"], ["R11d", "/report"], ["R11e", "/items/"]].map(([id, at]) => [id, { when: (t: Seen[]) => t.every((q) => !(at === "/item" ? q.path === at : q.path.startsWith(at)) || (at !== "/items/" && q.n > 20)),
        why: "the turned request went to another address, or came after this check's own, for the one on sign-ins (R11i): its own requests were all answered" }])) }, start: async (f) => { const s = await startBindingServer(f, "", BASE_SEPOLIA), b = s.base;
    return on(s, b, (at, d) => probeBinding({ cheap: at(`${b}/cheap`), expensive: at(`${b}/expensive`), byMethod: at(`${b}/item`), byQuery: [at(`${b}/report?tier=basic`), at(`${b}/report?tier=pro`)],
      parameterised: at(`${b}/items/{id}/premium`) }, d, BASE_SEPOLIA)); } },
  "two bodies": { ids: ["R11", "R11g"], passes: { R11: { when: notPaid(1, 2), why: OWN } }, start: async (f) => { const s = await startGapServer(f, "", BASE_SEPOLIA); return on(s, s.url, (at, d) => probeBodyBinding(at(s.url), d, net)); } },
  "two items": { ids: ["R11h"], start: async (f) => { const s: any = await startOrderServer(f, "", BASE_SEPOLIA), b = new URL(s.url ?? s.base).origin;
    return on(s, b, (at, d) => { const item = (id: string) => ({ url: at(`${b}/order?id=${id}`), body: JSON.stringify({ id }) }); return probeItemBinding(item("mug"), item("car"), d, net); }); } },
  "a handler that fails": { ids: ["R15", "R36"], passes: { R36: { when: (t, turn) => t.every((q) => q.path === "/moved" || (turn.behind === true && q.paid)), why: "what happens on a redirect is told and not graded; and behind the shop the handler had failed, and the payment service's book says that nothing was charged" } }, start: async (f) => { const s = await startDeliveryServer(f, "", BASE_SEPOLIA), b = s.base;
    return on(s, b, (at, d) => probeDelivery({ error: at(`${b}/fail`), redirect: at(`${b}/moved`), throws: at(`${b}/throws`) }, d, net)); } },
  "sign-in": { ids: ["W1", "W2", "W3"],
    passes: Object.fromEntries([["W1", [1, 2, 3]], ["W2", [1, 4, 5]], ["W3", [1, 6, 7, 8]]].map(([id, own]) => [id, { when: (t: Seen[]) => t.every((q) => q.n > 2 && !(own as number[]).includes(q.nthSignIn)),
      why: "its own sign-ins were answered. An unpaid look before one of them only fetches a new nonce, and without it the probe signs with the first one, which nobody has used" }])), start: async (f) => { const s = await startSiwxRulesServer(f); return on(s, s.base, (at, d) => probeSiwx(at(`${s.base}/report`), d)); } },
  "vouchers": { ids: ["B1"], scheme: true, passes: { B1: { when: (t) => t.every((q) => q.nthPaid > 7), why: "its seven vouchers were answered; what comes after them is asked for the other checks of this scheme" } }, start: async (f) => { const s = await startBatchServer(f, "", BASE_SEPOLIA);
    return on(s, s.base, (at, d) => probeBatch(at(`${s.base}/api`), d, { ...net, redeem: () => s.redeem() } as any)); } },
  "a paid tool": { ids: ["X2"], passes: { X2: { when: orBehind((t) => t.every((q) => q.rpc === "notifications/initialized" || q.nthPaid > 9), 3, 4, 5, 6, 7, 8, 9),
    why: "a notification has no answer; and the two paid calls after the nine cases show what a buyer hears after a lost answer, which is told and never graded. Behind the shop the tool had met the fault of the payment service, and no result went out" } }, start: async (f) => { const s = await startMcpServer(f, "", BASE_SEPOLIA); return on(s, s.url, (at, d) => probeMcpTransport(tool(at(s.url)), d, net)); } },
  "a paid tool's own terms": { ids: ["X4"], passes: { X4: NOTICE }, start: async (f) => { const s = await startMcpServer(f, "", BASE_SEPOLIA); return on(s, s.url, (at, d) => probeMcpOwnTerms(tool(at(s.url)), d, net)); } },
};
