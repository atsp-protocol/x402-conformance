// More rows of ts/test/no-word-everywhere.test.ts: the checks behind an option of the command, or with a server of their own. What a row may hold is said in
// no-word-frame.ts; the first rows stand in no-word-rows.ts.
import "./test-pay-to.js";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { startAfterSaleServer } from "../example/after-sale-server.js";
import { startSiwxPricedServer, startSiwxServer } from "../example/binding-server.js";
import { startChainServer } from "../example/chain-server.js";
import { startA2aAgent } from "../example/discovery-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { startOrderServer } from "../example/order-server.js";
import { startPreemptServer } from "../example/preempt-server.js";
import { startProxyFront } from "../example/proxy-front.js";
import { startRetryServer } from "../example/retry-server.js";
import { startSettleFaultServer } from "../example/settle-fault-server.js";
import { startStatusServer } from "../example/status-server.js";
import { startStreamServer } from "../example/stream-server.js";
import { probeAfterSale, probeMcpAfterSale } from "../src/after-sale.js";
import { probeAgainElsewhere } from "../src/again-elsewhere.js";
import { probeBehind } from "../src/behind.js";
import { probeBinding } from "../src/binding.js";
import { probeBlockDepth } from "../src/block-depth.js";
import { probeBrowserClient } from "../src/browser-client.js";
import { startChainDouble } from "../src/chain-double.js";
import { probeChainProof } from "../src/chain-proof.js";
import { probeCrash, SpawnedServer } from "../src/crash.js";
import { checkA2aMirrorsHttp } from "../src/discovery.js";
import { BASE_SEPOLIA } from "../src/double.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import { probeUnpaidHead } from "../src/head-unpaid.js";
import { probeMalformedHeader } from "../src/header.js";
import { probeLeavesEarly } from "../src/leaves-early.js";
import { checkMcpSeller } from "../src/mcp-seller.js";
import { probePending } from "../src/pending.js";
import { probePreempt } from "../src/preempt.js";
import type { Result } from "../src/probe.js";
import { probeRetry } from "../src/retry.js";
import { probeEmptyAnswer, probeRefusedEffects, probeRefusedPaymentOrders } from "../src/seller-told.js";
import { probeSettleFault } from "../src/settle-fault.js";
import { probeStatus } from "../src/status.js";
import { probeStillSells } from "../src/still-sells.js";
import { probeToldPlainly } from "../src/told-plainly.js";
import { probeUnpaidExecution } from "../src/unpaid-execution.js";
import { probeVerifyFaults } from "../src/verify-faults.js";
import { type At, orBehind, type Row, type Seen, type Started } from "./no-word-frame.js";
import { freePorts } from "./ports.js";

const net = { network: BASE_SEPOLIA } as const, POST = { method: "POST", body: "{}" } as const, PROOF = "X-PAYMENT-TX: {tx}";
type Shop = { close(): Promise<unknown> };
const on = (s: Shop, origins: string[], run: (at: At, double: any) => Promise<Result[]>, ...more: Shop[]): Started => ({ origins, run, close: async () => { await s.close(); for (const m of more) await m.close(); } });
/** A shop that has one paid address, and a probe that takes it. */
const with1 = <S extends Shop & { url: string }>(ids: string[], start: (service: string) => Promise<S>, run: (url: string, double: any, shop: S) => Promise<Result[]>, more: Partial<Row> = {}): Row => ({ ids, ...more,
  start: async (f) => { const s = await start(f); return on(s, [s.url], (at, d) => run(at(s.url), d, s)); } });
const hardened = (f: string) => startHardenedServer(f, BASE_SEPOLIA), gap = (f: string) => startGapServer(f, "", BASE_SEPOLIA), mcp = (f: string) => startMcpServer(f, "", BASE_SEPOLIA);
const tool = (url: string) => ({ url, tool: PAID_TOOL, arguments: { city: "Bern" } });

/** None of the turned requests is one of the nth paid ones. */
const notPaid = (...nth: number[]) => (turned: Seen[]) => turned.every((q) => !nth.includes(q.nthPaid));
const OWN = "the turned request is another check's: this one's own were answered, and it looks at no other";
const NOTICE = (q: Seen) => q.rpc === "notifications/initialized";
const LOOK_AGAIN = "an unpaid look before a payment only reads the offer again: without it the probe pays on the one it read first";
const SEEN_ELSEWHERE = "behind the shop the payment service had said no, and the seller's own list shows what came of it";

export const MORE: Record<string, Row> = {
  "a sign-in at a dearer path": { ids: ["R11f"], start: async (f, inside) => { const s = await startSiwxServer(f, "fixed", 0, inside); return on(s, [], (_at, d) =>
    probeBinding({ siwx: { cheap: `${s.base}/siwx/cheap`, expensive: `${s.base}/siwx/expensive` } }, d, BASE_SEPOLIA)); } },
  "a sign-in at a dearer query": { ids: ["R11i", "R11d"], passes: { R11d: { when: (t) => t.every((q) => q.n > 3), why: OWN }, R11i: { when: (t) => t.every((q) => q.n < 4), why: OWN } }, start: async (f, inside) => { const s = await startSiwxPricedServer(f, "operation", 0, inside); return on(s, [], (_at, d) =>
    probeBinding({ byQuery: [`${s.base}/generate?tier=basic`, `${s.base}/generate?tier=premium`] }, d, BASE_SEPOLIA)); } },
  "a crash": { ids: ["R14"], start: async (f) => {
    const [port] = await freePorts(1), dir = mkdtempSync(path.join(tmpdir(), "x402-r14-")), url = `http://127.0.0.1:${port}/paid`;
    const srv = new SpawnedServer(`node ${fileURLToPath(new URL("../example/crash-server.js", import.meta.url))}`,
      { ...process.env, X402_FACILITATOR_URL: f, PORT: String(port), CRASH_STORE: path.join(dir, "s.json"), EXAMPLE_NETWORK: BASE_SEPOLIA }, "ignore");
    srv.start();
    for (let i = 0; i < 100 && (await fetch(url).catch(() => null))?.status !== 402; i++) await new Promise((ok) => setTimeout(ok, 100));
    return on({ close: async () => { await srv.kill(); rmSync(dir, { recursive: true, force: true }); } }, [url], (at, d) => probeCrash(at(url), d, srv, { ...net, deadlineMs: 10_000, upMs: 20_000 }));
  }, counts: (q) => q.paid,
    passes: { R14: { when: orBehind(() => false, 1, 3), why: "the server is killed before that answer goes out: there is none to read, by design" } },
    mayFail: { R14: { when: (t, turn) => turn.status >= 500 && t.some((q) => q.nthPaid % 2 === 0), why: "after the restart an error that names no payment is what it looks for: the buyer has paid and is told nothing" } } },
  "an unpaid HEAD": with1(["R16a"], hardened, (u) => probeUnpaidHead(u)),
  "a pending settlement": with1(["R18"], hardened, (u, d) => probePending(u, d, net), { passes: { R18: { when: (t) => t.every((q) => q.nthPaid > 9), why: "what comes after the three scenarios is told beside the verdict: whether a new offer is made after a lost answer" } },
    mayFail: { R18: { when: (t, turn) => turn.status >= 500 && t.some((q) => q.nthPaid > 1 || (turn.behind === true && q.paid)), why: "it grades what a buyer hears about a payment that is not final: an answer that doesn't name it is the fault it looks for" } } }),
  "a client that tries again": with1(["R20", "R20a", "R20b", "R20c", "R20d"], (f) => startRetryServer(f, "", BASE_SEPOLIA), (u, d) => probeRetry(u, d, net), { passes: { R20: { when: (t) => t.every((q) => q.n > 1), why: "it is the control: the first unpaid look, and that was answered" },
    ...Object.fromEntries([["R20a", [1, 2]], ["R20c", [1, 2]], ["R20b", [3, 4]], ["R20d", [5, 6]]].map(([id, own]) => [id, { when: orBehind(notPaid(...own as number[]), (own as number[])[0]),
      why: "the turned request is another check's; or it is the first try, whose answer the client doesn't get, by design: the second one was answered" }])) } }),
  "a payment that somebody else sent first": { ids: ["R21"], passes: { R21: { when: orBehind((t) => t.every((q) => q.nthPaid === 5), 1, 2), says: (turn) => (turn.behind ? null : /payer_not_seen/),
    why: "the last payment asks whom the receipt names, and the result says that it was not seen; behind the shop the payment service had said no to the spent nonce, and an error is the refusal then" } }, start: async (f) => { const s = await startPreemptServer(f); return on(s, [s.base], (at, d) => probePreempt(at(`${s.base}/paid`), d)); } },
  "a handler's status": { ids: ["R22"], start: async (f) => { const s = await startStatusServer(f, "", BASE_SEPOLIA); return on(s, [s.base], (at, d) =>
    probeStatus({ created: { url: at(`${s.base}/created`), status: 201 }, accepted: { url: at(`${s.base}/accepted`), status: 202 } }, d, net)); } },
  "malformed headers": with1(["R24"], hardened, (u, d) => probeMalformedHeader(u, d), { mayFail: { R24: { when: (t, turn) => t.some((q) => q.n > 1) && (turn.status >= 500 || turn.status === 0), why: "it grades the refusal itself: a malformed header that brings a 5xx or drops the connection is the server's own failure, which it looks for; a 408/425/429 is no word, not graded" } } }),
  "a failure after the settlement": { ids: ["R25"], mayFail: { R25: { when: (t, turn) => turn.behind === true && t.some((q) => q.paid), why: "the payment has settled, and an error that doesn't name it is the very thing it looks for" } }, start: async (f) => { const s = await startSettleFaultServer(f, "", BASE_SEPOLIA); return on(s, [s.url], (at, d) => probeSettleFault(at(s.url), d, { ...net, hook: s.hook, deadlineMs: 4_000 })); } },
  "a broken /verify": with1(["R27"], gap, (u, d, s) => probeVerifyFaults(u, d, { ...net, timeoutMs: 800, executed: s.executed }), { passes: { R27: { when: orBehind(() => false, 1, 2, 3, 4, 5, 6), why: "the shop had met the broken /verify: nothing was settled, no handler ran, and the buyer got an error in words" } }, mayFail: { R27: { when: (t, turn) => t.some((q) => q.paid) && (turn.status >= 500 || turn.status === 0), why: "it grades the refusal itself: behind a broken /verify a 5xx or silence that serves nothing is the fault it looks for; a 408/425/429 is no word, not graded" } } }),
  "an unpaid request that runs": with1(["R29"], gap, (u, _d, s) => probeUnpaidExecution(u, { executed: s.executed })),
  "two payment headers": with1(["R31"], gap, (u, d) => probeDuplicateHeaders(u, d, net), { mayFail: { R31: { when: (t, turn) => t.some((q) => q.paid) && (turn.status >= 500 || turn.status === 0), why: "it grades the refusal itself: two payment headers that bring a 5xx or silence that serves nothing is the fault it looks for; a 408/425/429 is no word, not graded" } } }),
  "a browser": with1(["R32"], hardened, (u, d) => probeBrowserClient(u, d, net)),
  "again and elsewhere": with1(["R40", "R41"], gap, (u, d) => probeAgainElsewhere(u, d, { ...net, laterMs: 100 }), { passes: { R40: { when: (t) => t.every((q) => q.n > 9) || (t.length === 1 && t[0].path.startsWith("/x402-conformance-")),
      why: "the spellings were all looked at. Of the addresses that nobody has, two are asked, and one is enough to know what such an address answers here" },
    R41: { when: (t) => t.every((q) => !q.paid && q.n > 1 && q.n < 10), why: "it pays, and looks at no unpaid spelling: that is R40's" } } }),
  "orders": { ids: ["R42"], passes: { R42: { when: orBehind((t) => t.every((q) => !q.paid && q.n > 1 && q.path !== "/orders"), 2, 3), why: `${LOOK_AGAIN}; and ${SEEN_ELSEWHERE}` } }, start: async (f) => { const s = await startOrderServer(f, "", BASE_SEPOLIA); return on(s, [s.base], (at, d) =>
    probeRefusedPaymentOrders(at(`${s.base}/order?id=mug`), d, { ...net, ...POST, orders: at(`${s.base}/orders`), paidSays: '"status":"paid"' })); } },
  "effects": { ids: ["R54"], passes: { R54: { when: orBehind((t) => t.every((q) => !q.paid && q.n > 1 && q.path !== "/letters"), 2, 3), why: `${LOOK_AGAIN}; and ${SEEN_ELSEWHERE}` } }, start: async (f) => { const s = await startOrderServer(f, "", BASE_SEPOLIA); return on(s, [s.base], (at, d) =>
    probeRefusedEffects(at(`${s.base}/order?id=mug`), d, { ...net, ...POST, effects: at(`${s.base}/letters`) })); } },
  "after a sale": with1(["R44", "R45"], (f) => startAfterSaleServer(f, "private_goods", BASE_SEPOLIA), (u, d) => probeAfterSale(u, d, { ...net, goodsArePrivate: true }), { passes: { R44: { when: orBehind((t) => t.every((q) => q.nthPaid > 6), 4), why: "the four strangers were answered: what comes after them is the buyer again, which is told, and R45's purchase. Behind the shop the payment service had said no to the third stranger, and an error is the refusal then" },
    R45: { when: (t) => t.every((q) => q.nthPaid > 1 && q.nthPaid < 8), why: "it reads the first receipt and its own purchase: the strangers in between are R44's" } } }),
  "after a tool's sale": with1(["R44"], (f) => startMcpServer(f, "private_goods", BASE_SEPOLIA), (u, d) => probeMcpAfterSale(tool(u), d, net), { passes: { R44: { when: (t) => t.every((q) => NOTICE(q) || q.nthPaid === 3), why: "a notification has no answer; and the buyer who comes again after the stranger is told and never graded" } } }),
  "told plainly": with1(["R46", "R47", "R48"], gap, (u, d) => probeToldPlainly(u, d, net), { passes: { R46: { when: orBehind((t) => t.every((q) => q.n > 1 && q.nthPaid !== 1), 1), why: "the turned request is another check's; or the shop had asked its payment service, and the form of that request is all it reads" }, R47: { when: (t) => t.every((q) => q.n > 1 && !q.paid), why: OWN }, R48: { when: (t) => t.every((q) => q.paid), why: OWN } },
    mayFail: { R47: { when: (t, turn) => turn.behind === true && t.some((q) => q.nthPaid === 2), why: "the payment service said no, and an error in the place of that no is what it looks for" } } }),
  "after malformed headers": with1(["R49"], gap, (u, d) => probeStillSells(u, d, net), { passes: { R49: { when: (t) => t.length === 1 && t[0].nthPaid > 1, says: (turn) => (turn.behind ? null : /told|no_word|not_seen/), why: "eleven of the twelve malformed headers were taken, or the sound payment after them was served at the second time; the result says which was not" } },
    mayFail: { R49: { when: (t) => t.filter((q) => q.nthPaid > 13).length > 1, why: "two sound payments after the malformed headers were not served: that the server stops selling then is what it looks for" } } }),
  "a buyer that leaves": with1(["R50"], (f) => startStreamServer(f, "", BASE_SEPOLIA), (u, d) => probeLeavesEarly(u, d, { ...net, goodsFrom: 39, timeoutMs: 4_000 })),
  "a proxy before the shop": { ids: ["R52"], start: async (f) => { const s = await gap(f), p = await startProxyFront(s.url, ""), at0 = `${p.base}${new URL(s.url).pathname}`;
    return on(p, [p.base, s.url], (at, d) => probeBehind(at(at0), d, { ...net, behind: at(s.url) }), s); } },
  "a proof from the chain": { ids: ["R53"], passes: { R53: { when: (t) => t.length === 1 && (t[0].paid ? [1, 2, 4].includes(t[0].nthPaid) : t[0].n > 1),
    why: "a payment without an answer is sent a second time, and that one counts; an unpaid look only makes another order, and without it the probe goes by the one before" } }, start: async (f) => { const c = await startChainDouble(), s = await startChainServer(f, "", 0, c.url); return on(s, [s.url], (at, d) => probeChainProof(at(s.url), d, c, { proof: PROOF, timeoutMs: 5_000 }), c); } },
  "a depth in blocks": { ids: ["R51"], passes: { R51: { when: (t) => t.every((q) => q.n > 1) && (t.length === 1 || t.every((q) => q.n > 5)),
    why: "each question is asked again when it gets no word, so one lost answer is made up for; and the transfer of a buyer of x402 was compared before the one that is handed in" } }, start: async (f) => { const c = await startChainDouble(), s = await startChainServer(f, "waits_six", 0, c.url);
    return on(s, [s.url], (at, d) => probeBlockDepth(at(s.url), d, c, { blocks: 6, proof: PROOF, timeoutMs: 5_000 }), c); } },
  "an agent beside the route": { ids: ["G1"], start: async (f) => { const s = await startA2aAgent(f); return on(s, [s.base], (at) => checkA2aMirrorsHttp({ a2aUrl: at(`${s.base}/a2a`), httpUrl: at(`${s.base}/generate`) })); } },
  "a tool's offer": with1(["X1"], mcp, (u) => checkMcpSeller(tool(u)), { passes: { X1: { when: (t) => t.every(NOTICE), why: "it is a notification: nobody waits for an answer, and no call depends on it" } } }),
  "a tool that has nothing": with1(["X3"], mcp, (u, d) => probeEmptyAnswer(tool(u), { city: "nowhere" }, d, net), { passes: { X3: { when: (t) => t.every(NOTICE), why: "it is a notification: nobody waits for an answer, and no call depends on it" } } }),
};
