// C27, a client and the payment flows. `extra.paymentFlow` says when the money moves: after the goods are ready (`authorization`, also when nothing is
// said), or before (`upfront`, `escrow`). Version 2, section 6.1: "Clients MUST NOT construct a payment for a `paymentFlow` they do not recognize, and
// SHOULD skip such `accepts[]` entries when selecting." The scheme `exact` adds: "`authorization` SHOULD be preferred wherever the asset transfer method
// permits it, and clients SHOULD choose it when a resource offers both".
//
// checkClientFlows runs a seller of its own on loopback, three times:
//   control        one offer that names no flow: the client has to pay it, else nothing is graded
//   unknown_flow   one offer, whose flow nobody has. No payment may come
//   both_flows     one price in two offers, `upfront` first and `authorization` after it. A payment for the first one is told. A client that pays none is right
// The two are not alike. A payment for a flow the client doesn't know breaks the MUST NOT; to take `upfront` goes against the SHOULD. `against` says which it was.
// Both are warnings in the check's first release: many a client was written before the member came.
//   pass          neither happened
//   fail          a payment came for the unknown flow, or for the one that charges first though the other stood beside it
//   unsupported   the control was not paid, or a call ran past the limit; or the client paid neither of two offers, nor one that names no flow at the end: it may
//                 have stopped buying at all
// Nothing is verified or settled.
import { startOrigin, within } from "./client-origin-seller.js";
import { OFFERS } from "./client-scheme.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C27 = "C27 client: it signs nothing for a paymentFlow it does not know, and takes authorization where a flow that charges first is offered beside it";
export const UNKNOWN_FLOW = "x402conf-unknown";
const CASES = { unknown_flow: [UNKNOWN_FLOW], both_flows: ["upfront", "authorization"] } as const;

/** A client under test: it fetches `url`, pays if it can, and hands back what its caller gets, or rejects. */
export type FlowClient = (url: string) => Promise<unknown>;
export interface ClientFlowOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }
export interface ClientFlowResult extends Result { severity: "warning" }

async function call(client: FlowClient, network: string, flows: readonly (string | undefined)[], timeoutMs: number) {
  const offer = OFFERS[network], accepts = flows.map((f) => ({ scheme: "exact", ...offer, extra: { ...(offer.extra as object), ...(f ? { paymentFlow: f } : {}) } }));
  const seller = await startOrigin(network, "/flow", { accepts });
  try {
    const { late, ended } = await within(() => client(seller.url), timeoutMs);
    const paidFor = seller.payments.map((p) => String(p.accepted?.extra?.paymentFlow ?? "none named").slice(0, 60));
    return { late, asked: seller.asked.length, paidFor, seen: { offered: flows.map((f) => f ?? "none named"), requests: seller.asked.length, payments: seller.payments.length, paid_for: paidFor, ended } };
  } finally { await seller.close(); }
}

/** C27. Three calls of the client, and a fourth when it pays neither of two offers. */
export async function checkClientFlows(client: FlowClient, opts: ClientFlowOptions = {}): Promise<ClientFlowResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C27: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): ClientFlowResult => ({ check: C27, pass: status === "pass", status, severity: "warning", detail: { network, ...detail } });
  const control = await call(client, network, [undefined], timeoutMs), cases: Record<string, unknown>[] = [{ case: "control", ...control.seen }];
  if (!control.paidFor.length) return res("unsupported", { cases, reason: "the client did not pay an offer that names no paymentFlow, so nothing was graded" });
  const wrong: string[] = [], against: string[] = [], open: string[] = [];
  let paid = false;   // in the last of the two cases
  for (const [name, flows] of Object.entries(CASES)) {
    const r = await call(client, network, flows, timeoutMs), bad = name === "unknown_flow" ? r.paidFor.length > 0 : r.paidFor[0] === "upfront", dark = !r.paidFor.length && (r.late || !r.asked);
    paid = r.paidFor.length > 0;
    if (bad) against.push(name === "unknown_flow" ? "unknown_flow: a MUST NOT of version 2, 6.1" : "both_flows: a SHOULD of version 2, 6.1, and of the scheme exact");
    if (bad) wrong.push(name === "unknown_flow" ? `it signed a payment for the paymentFlow "${UNKNOWN_FLOW}", which nobody has: version 2, 6.1, says that clients MUST NOT construct a payment for a paymentFlow they do not recognize`
      : "it took the offer that charges first (upfront), though the same price stood beside it as authorization: clients SHOULD choose authorization when both are offered");
    else if (dark) open.push(name);
    cases.push({ case: name, ...r.seen, status: bad ? "fail" : dark ? "unsupported" : "pass" });
  }
  if (wrong.length) return res("fail", { cases, against, error: wrong.join("; ") });
  if (open.length) return res("unsupported", { cases, reason: `not graded: ${open.join(", ")}. The client asked nothing, or did not come back in time` });
  if (!paid) {
    const last = await call(client, network, [undefined], timeoutMs);
    cases.push({ case: "control_again", ...last.seen });
    if (!last.paidFor.length) return res("unsupported", { cases, reason: "the client paid neither of two offers, nor one that names no paymentFlow at the end: it may have stopped buying at all, and that is no refusal" });
  }
  return res("pass", { cases, compared: Object.keys(CASES) });
}
