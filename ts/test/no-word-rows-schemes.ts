// Rows of ts/test/no-word-everywhere.test.ts for the schemes upto, batch-settlement and auth-capture, and for the flows that take the money first: U1 to U4, B2 to
// B4, R55, R19 and R33. What a row may hold is said in no-word-frame.ts.
import "./test-pay-to.js";
import { startBatchServer } from "../example/batch-server.js";
import { startDeliveryServer } from "../example/delivery-server.js";
import { startEscrowServer } from "../example/escrow-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { startUpfrontServer } from "../example/upfront-server.js";
import { startUptoServer } from "../example/upto-server.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { probeEscrow } from "../src/escrow.js";
import { probeFlows } from "../src/flow.js";
import type { Result } from "../src/probe.js";
import { probeRefusedOrder } from "../src/refused-order.js";
import { probeBatch, probeUpto } from "../src/schemes.js";
import { type At, orBehind, type Row, type Seen, type Started } from "./no-word-frame.js";

type Shop = { base: string; close(): Promise<unknown> };
/** A row on a server that has one address, and a probe that takes it. */
const onShop = <S extends Shop>(ids: string[], start: (service: string) => Promise<S>, run: (at: At, double: any, shop: S) => Promise<Result[]>, more: Partial<Row> = {}): Row => ({ ids, ...more,
  start: async (service): Promise<Started> => { const s = await start(service); return { origins: [s.base], run: (at, d) => run(at, d, s), close: () => s.close() }; } });
/** Every turned request carried a payment, and none of these: the unpaid look, which brings the offer, was answered. */
const paidBut = (...nth: number[]) => (turned: Seen[]) => turned.every((q) => q.nthPaid > 0 && !nth.includes(q.nthPaid));

/** Or only the shop's answer was lost, and the payment service's own book says what became of the money. */
const orBooked = (...nth: number[]) => orBehind(() => false, ...nth);
const BOOKED = "only the shop's answer was lost: the payment service was asked, and its own book says what was charged and what was refused";

const METERED = "/metered?units=300";
const ONE_CHARGE = { when: paidBut(1), why: "it grades the one charge of the first payment, and that payment was answered; the later ones are U4's" };
const OFFER_ALONE = { when: (t: Seen[]) => t.every((q) => q.n > 1), why: "it reads the offer of the first unpaid answer and nothing else, and that one was answered" };
const metered = (ids: string[], network: string, more: Partial<Row>): Row => onShop(ids, (f) => startUptoServer(f, "", network), (at, d, s) => probeUpto(at(`${s.base}${METERED}`), d, { network }), { scheme: true, ...more });

/** B2 and B3 pay on three channels, two payments each and in this order: the first that is served opens the channel. */
const CHANNELS = [[1, 2], [3, 4], [5, 6]];
const eachOpened = (t: Seen[]) => t.every((q) => q.nthPaid > 0) && CHANNELS.every((two) => !two.every((k) => t.some((q) => q.nthPaid === k)));
const vouchers = (network: string, ids: string[], itsOwn: number[], more: Row["passes"] = {}): Row => onShop(ids, (f) => startBatchServer(f, "", network),
  (at, d, s) => probeBatch(at(`${s.base}/api`), d, { network, redeem: () => s.redeem() } as any), { scheme: true, passes: {
    B2: { when: eachOpened, why: "one of the two payments on each channel was served, so each had a voucher, and one run was seen to claim each once at its latest" },
    B3: { when: paidBut(...itsOwn), why: "the three new vouchers of its own round were answered; what came before them is graded by B1 and B2" }, ...more } });

const escrow = (network: string): Row => onShop(["R55"], (f) => startEscrowServer(f, "", network),
  (at, d, s) => probeEscrow({ paid: at(`${s.base}/paid`), error: at(`${s.base}/fail`), throws: at(`${s.base}/throws`) }, d, { network }), { scheme: true, passes: { R55: { when: orBooked(2, 3, 4), why: `${BOOKED}; the first payment, which has to be served, was answered` } } });

export const SCHEME_ROWS: Record<string, Row> = {
  "a metered charge": metered(["U1", "U2", "U3", "U4"], BASE_SEPOLIA, { passes: { U1: { when: (t, turn) => ONE_CHARGE.when(t) || orBooked(1)(t, turn), why: `${ONE_CHARGE.why}. ${BOOKED}` }, U2: ONE_CHARGE, U3: OFFER_ALONE,
    U4: { when: (t) => t.every((q) => q.nthPaid === 1) || (t.length === 1 && t[0].nthPaid > 4),
      says: (turn) => (turn.behind ? null : /not_known|^(?!.*"status":(?:503|429|0)[,}])/),
      why: "the first payment is U1's; and of the three that come at once one may be missing, for two are left to compare, and the result names the one; behind the shop the payment service's book says whether it was settled" } } }),
  "a metered charge on Solana": metered(["U1", "U2", "U3"], DEVNET, { passes: { U1: { when: orBooked(1), why: BOOKED }, U3: OFFER_ALONE } }),
  "a redemption run": vouchers(BASE_SEPOLIA, ["B2", "B3", "B4"], [12, 13, 14], { B4: { when: paidBut(15, 16, 17), why: "its three vouchers are on a channel of their own, and they were answered" } }),
  "a redemption run on Solana": vouchers(DEVNET, ["B2", "B3"], [8, 9, 10]),
  "money held in escrow": escrow(BASE_SEPOLIA),
  "money held in escrow on Solana": escrow(DEVNET),
  "settled before the handler": onShop(["R19"], (f) => startFlowServer(f, "", BASE_SEPOLIA), (at, d, s) => probeFlows(at(`${s.base}/upfront`), d, { network: BASE_SEPOLIA, executed: () => s.handled["/upfront"] ?? 0 }),
    { passes: { R19: { when: orBooked(1), why: `${BOOKED}, and the seller's count says that no handler ran for it` } } }),
  "an order that is refused": onShop(["R33"], (f) => startDeliveryServer(f, "", BASE_SEPOLIA), (at, d, s) => probeRefusedOrder(at(`${s.base}/refuses`), d, { network: BASE_SEPOLIA })),
  "an order that is refused after the money moved": onShop(["R33"], (f) => startUpfrontServer(f, "", BASE_SEPOLIA), (at, d, s) => probeRefusedOrder(at(`${s.base}/refuses`), d, { network: BASE_SEPOLIA })),
};
