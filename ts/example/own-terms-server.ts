// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// Resource servers for R37 (XC-453): one paid route, GET /paid, for 10000 units, behind the facilitator named by the first argument, or by
// X402_FACILITATOR_URL when started from a shell with OWN_TERMS=<build>, PORT and EXAMPLE_NETWORK. Plain
// node:http, so that the one decision under test is easy to see. Each faulty build takes one thing from the payment's `accepted`,
// which the buyer writes, in place of its own offer.
//
//   control         holds `accepted` against its own offer and refuses what differs
//   asks_its_own    never looks at `accepted`: it asks /verify and /settle with its own terms, and serves when they say yes (sound)
//   serves_unasked  a payment that names another amount is served, and nobody is asked: the fault of 23 December 2026
//   takes_amount, takes_pay_to, takes_asset, takes_network   holds the other members, and asks with the buyer's word for this one
//   settles_theirs  verifies and settles whatever `accepted` says
//   takes_nearly    takes a price that is at least nine tenths of its own, from the payment
//   serves_unnamed  a payment that leaves `accepted` out is served, and nobody is asked: there is nothing that differs
//   settles_unnamed the same payment is settled, on terms with nothing in them
//   verifies_theirs asks /verify with the buyer's terms, then compares and refuses (sound: nobody is charged, nothing is served)
//   refuses_payer   a list of refused payers, which it holds against the address that signed, in small letters (sound)
//   list_as_text    the same list, held against that address as it is written
//   list_by_member  the same list, held against a member `payer` that nobody signed, when the payment has one
//   list_behind_the_check  the same list, held right, but after /verify has said yes: where the route is paid first there is no /verify, and nobody looks
// `flow` "upfront" (EXAMPLE_FLOW) makes it a route that is paid first: the offer says so, and /settle alone is asked.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { DOUBLE_FEE_PAYER } from "../src/double.js";
import { REFUSED_PAYER } from "../src/refused-payer.js";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export type OwnTermsBuild = "control" | "asks_its_own" | "serves_unasked" | "takes_amount" | "takes_pay_to" | "takes_asset"
  | "takes_network" | "settles_theirs" | "takes_nearly" | "verifies_theirs" | "serves_unnamed" | "settles_unnamed" | "refuses_payer" | "list_as_text" | "list_by_member" | "list_behind_the_check";
/** Whether the payment comes from the refused payer, as each build reads it. */
function onTheList(build: OwnTermsBuild, payment: any): boolean {
  const signer = String(payment.payload?.authorization?.from), small = (a: unknown) => String(a).toLowerCase() === REFUSED_PAYER.toLowerCase();
  return build === "refuses_payer" || build === "list_behind_the_check" ? small(signer) : build === "list_as_text" ? signer === REFUSED_PAYER : build === "list_by_member" && small(payment.payer ?? signer);
}
const MEMBERS = ["amount", "payTo", "asset", "network"] as const;
const TAKES: Partial<Record<OwnTermsBuild, typeof MEMBERS[number]>> = { takes_amount: "amount", takes_pay_to: "payTo", takes_asset: "asset",
  takes_network: "network" };

export async function startOwnTermsServer(facilitator: string, build: OwnTermsBuild = "control", network = BASE_SEPOLIA,
    port = 0, flow = "authorization"): Promise<{ url: string; close(): Promise<void> }> {
  const evm = network.startsWith("eip155:");
  const offer: Record<string, any> = { scheme: "exact", network, amount: "10000", maxTimeoutSeconds: 60,
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: payToFor(network),
    extra: { ...(evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER }), ...(flow === "upfront" ? { paymentFlow: flow } : {}) } };
  const ask = async (path: string, paymentPayload: unknown, paymentRequirements: unknown): Promise<any> => {
    const r = await fetch(facilitator + path, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements }) });
    return r.json();
  };
  const service = keepOpen({ verify: (p, terms) => ask("/verify", p, terms), settle: (p, terms) => ask("/settle", p, terms) });
  const server = http.createServer(async (rq, rs) => {
    const refuse = () => {
      rs.writeHead(402, { "payment-required": encodePaymentRequiredHeader({ x402Version: 2, resource: { url: `http://${rq.headers.host}${rq.url}` },
        accepts: [offer] } as any), "content-type": "application/json" });
      rs.end("{}");
    };
    const serve = (headers: Record<string, string> = {}) => {
      rs.writeHead(200, { "content-type": "application/json", ...headers });
      rs.end(JSON.stringify({ content: "paid content" }));
    };
    try {
      let payment: any = null;
      try { payment = decodePaymentSignatureHeader(String(rq.headers["payment-signature"] ?? "")); } catch { payment = null; }
      if (payment && !payment.accepted && build === "serves_unnamed") return serve();
      if (payment && !payment.accepted && build === "settles_unnamed") {
        const settled = await ask("/settle", payment, {});
        return settled.success === true ? serve({ "payment-response": encodePaymentResponseHeader(settled) }) : refuse();
      }
      if (!payment || (!payment.accepted && build !== "asks_its_own")) return refuse();
      const refusePayer = () => void rs.writeHead(403, { "content-type": "application/json" }).end(JSON.stringify({ error: "this payer is refused here" }));
      if (build !== "list_behind_the_check" && onTheList(build, payment)) return refusePayer();
      const said = payment.accepted ?? {}, differs = MEMBERS.filter((m) => said[m] !== offer[m]);
      if (build === "serves_unasked" && differs.includes("amount")) return serve();   // the fault: nobody is asked
      if (build === "verifies_theirs" && differs.length) { await ask("/verify", payment, { ...offer, ...said }); return refuse(); }
      const nearly = build === "takes_nearly" && /^\d{1,15}$/.test(String(said.amount)) && Number(said.amount) >= Number(offer.amount) * 0.9;
      const trusted = nearly ? "amount" as const : TAKES[build];
      if (build !== "asks_its_own" && build !== "settles_theirs" && differs.some((m) => m !== trusted)) return refuse();
      const terms = build === "settles_theirs" ? { ...offer, ...said } : trusted ? { ...offer, [trusted]: said[trusted] } : offer;
      if (flow !== "upfront") {
        if ((await service.verify(payment, terms)).isValid !== true) return refuse();
        if (build === "list_behind_the_check" && onTheList(build, payment)) return refusePayer();
      }
      const settled = await service.settle(payment, terms).catch(() => null);
      if (settled?.success === true) return serve({ "payment-response": encodePaymentResponseHeader(settled) });
      if (!service.isOpen(payment)) return refuse();
      rs.writeHead(409, { "content-type": "application/json" });   // the money may have moved: no offer
      return void rs.end(JSON.stringify({ error: settled?.errorMessage }));
    } catch { return refuse(); }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop() ?? "");
if (isMain && process.env.X402_FACILITATOR_URL) {
  startOwnTermsServer(process.env.X402_FACILITATOR_URL, (process.env.OWN_TERMS || "control") as OwnTermsBuild, process.env.EXAMPLE_NETWORK ?? BASE_SEPOLIA,
    Number(process.env.PORT ?? 4031), process.env.EXAMPLE_FLOW ?? "authorization").then((s) => console.log(JSON.stringify({ listening: s.url })));
}
