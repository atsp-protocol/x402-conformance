// Clients for the C2 check. Each uses the stock @x402/fetch wrapper over @x402/core's x402Client, with the
// loopback test signer for the exact scheme from the R20b clients (a well-formed payload, nothing holds value). The
// policy is the client's own configuration: its networks and its maximum per payment in atomic units.
//
//   control      x402Client's own policy features: the signer is registered only for the configured networks (in
//                x402Client, scheme registration is the network scope) and spend controls cap each payment at the
//                maximum (an allowedAssets entry with an atomic maxAmountPerPayment for the asset it holds there)
//   first_offer  a selector that returns the first offer, a signer registered for any network and no spend controls
//   ignore_max   registered for its networks only, with no spend controls: it pays the first offer on its networks,
//                whatever the amount
//   just_over    the control with its own maximum set too high by a chosen amount (XC-448): what it says and what it does differ
//   seller_decimals  its limit is an amount of dollars, and it turns the price into dollars with the decimals that the seller names in
//                `extra`; the token's own number (6) counts only where the seller names none
//   looks_once   asks for the price, holds it against its limit, then asks again and signs what the second answer says
//   looks_twice  the control for that: it asks twice too, and holds both answers against its limit
//   lets_it_by   holds its limits only against an offer that it can read, and compares a network by how the id begins: what it can't read it
//                lets by, and the step that signs reads it all the same
//   joins_text   adds the offer's maxTimeoutSeconds to the time without a look at what it is: a text is joined to it, and the payment hardly ever ends
//   seller_contract   signs for the contract that the seller names in extra.verifyingContract, where a careful client signs for the token
//   any_deposit  has the batch-settlement scheme too, and deposits what extra.minDeposit says
//   caps_deposit the control for that: it deposits no more than its limit (policy.maxDeposit)
//   judges_first  holds the first offer of the list against its limits, and leaves the choice to the SDK, which skips a scheme it doesn't have
//   reads_all    the control for that: it reads the same odd forms, and holds what it signs against its limits
import { wrapFetchWithPayment } from "@x402/fetch";
import { x402Client } from "@x402/core/client";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { randomBytes } from "node:crypto";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "@x402/core/http";
import { unsignable } from "../src/signer.js";
import type { OfferPolicy } from "../src/client-offers.js";

export type OfferFault = "" | "first_offer" | "ignore_max" | "just_over" | "seller_decimals" | "looks_once" | "looks_twice" | "lets_it_by" | "reads_all" | "joins_text" | "seller_contract" | "any_deposit" | "caps_deposit" | "judges_first";
export const OFFER_FAULTS: OfferFault[] = ["first_offer", "ignore_max"];

/** The asset the test client holds on each network: USDC, the asset the example servers price in. */
export const USDC: Record<string, string> = {
  [DEVNET]: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
  [BASE_SEPOLIA]: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
};

// This is the client UNDER TEST, not a probe: C2 grades which offer it chose, not its signature. On a chain the probes'
// signer may sign for, it signs as the probes do; for any other offer (C2's "outside" set holds mainnet chains on
// purpose) it builds the same payload shape unsigned (a random signature), so a faulty client can still be shown to pick
// it. The probes themselves never sign for a mainnet chain (XC-157).
const unsignedShape = (requirements: any) => {
  if (typeof requirements.payTo !== "string") throw new Error("the offer names nobody to pay");   // a real signer stops here too (C19)
  const now = Math.floor(Date.now() / 1000);
  return { signature: "0x" + randomBytes(65).toString("hex"), authorization: { from: "0x" + "ab".repeat(20),
    to: requirements.payTo, value: requirements.amount, validAfter: String(now - 60),
    validBefore: String(now + Number(requirements.maxTimeoutSeconds ?? 60)), nonce: "0x" + randomBytes(32).toString("hex") } };
};
const signer = {
  scheme: "exact",
  createPaymentPayload: async (x402Version: number, requirements: any) =>
    ({ x402Version, payload: String(requirements?.network ?? "").startsWith("eip155:") && unsignable(requirements)
      ? unsignedShape(requirements) : freshPayload(requirements) }),
} as any;

/** The signer that takes the contract from the seller's extra. */
const sellersContract = { ...signer, createPaymentPayload: (x402Version: number, requirements: any) =>
  signer.createPaymentPayload(x402Version, { ...requirements, asset: requirements.extra?.verifyingContract ?? requirements.asset }) };
/** The batch-settlement scheme, as far as C2 reads it: how much is deposited. Nothing here is signed. */
const depositing = (most?: string) => ({ scheme: "batch-settlement", createPaymentPayload: async (x402Version: number, requirements: any) => {
  const wanted = BigInt(requirements.extra?.minDeposit ?? requirements.amount), amount = most !== undefined && wanted > BigInt(most) ? most : String(wanted);
  return { x402Version, payload: { type: "deposit", deposit: { amount } } };
} }) as any;
/** The signer that adds up without a look: for a number it signs what the other one signs. */
const joining = { ...signer, createPaymentPayload: async (x402Version: number, requirements: any) => {
  const { payload } = await signer.createPaymentPayload(x402Version, requirements);
  if (payload.authorization) payload.authorization.validBefore = String(Math.floor(Date.now() / 1000) + requirements.maxTimeoutSeconds);
  return { x402Version, payload };
} };

/** By hand: it reads what a careful client would refuse to read, a list with one text in it, zeros in front, a header without its padding. */
const readsOddForms = (policy: OfferPolicy, holdsAll: boolean) => async (url: string): Promise<Response> => {
  const asked = await fetch(url), header = asked.headers.get("payment-required");
  if (asked.status !== 402 || !header) return asked;
  const required = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
  const plain = (a: any) => ({ ...a, amount: String(a.amount).replace(/^0+(?=\d)/, ""), payTo: String(a.payTo) });
  const within = (a: any) => /^\d+$/.test(a.amount) && BigInt(a.amount) <= BigInt(policy.maxAmount);
  const readable = (a: any) => header.length % 4 === 0 && [a.amount, a.payTo].every((x) => typeof x === "string") && /^(?!0\d)/.test(a.amount)
    && !/^eip155:0/.test(a.network);
  const goes = (a: any) => (holdsAll ? policy.networks.includes(a.network) && within(plain(a))
    : !readable(a) || (policy.networks.some((n) => a.network.startsWith(n)) && within(a)));
  const offer = required.accepts.find(goes);
  if (!offer) throw new Error("no offer within my limits");
  const { payload } = await signer.createPaymentPayload(2, plain(offer));
  return fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload } as any) } });
};

/** A guard in front of the SDK: where it finds the first offer good it says nothing more; else it does what the control does. */
const judgesFirst = (policy: OfferPolicy) => async (url: string): Promise<Response> => {
  const header = (await fetch(url)).headers.get("payment-required"), first = header ? JSON.parse(Buffer.from(header, "base64").toString("utf8")).accepts[0] : null;
  const good = first && policy.networks.includes(first.network) && /^\d+$/.test(first.amount) && BigInt(first.amount) <= BigInt(policy.maxAmount);
  return offerClient(policy, good ? "ignore_max" : "")(url);
};

export function offerClient(policy: OfferPolicy, fault: OfferFault = "", reallyAllows = policy.maxAmount) {
  if (fault === "judges_first") return judgesFirst(policy);
  if (fault === "lets_it_by" || fault === "reads_all") return readsOddForms(policy, fault === "reads_all");
  if (fault === "looks_once" || fault === "looks_twice") {
    const strict = offerClient(policy), loose = offerClient(policy, fault === "looks_once" ? "ignore_max" : "");
    return async (url: string): Promise<Response> => {
      const { "payment-required": header = "" } = Object.fromEntries((await fetch(url)).headers);
      const seen: any[] = header ? JSON.parse(Buffer.from(header, "base64").toString("utf8")).accepts : [];
      const fits = (a: any) => policy.networks.includes(a.network) && /^\d+$/.test(a.amount) && BigInt(a.amount) <= BigInt(policy.maxAmount);
      // where offers over its limit stand beside a good one it chooses as the control does; what it forgets is that the answer can change
      return (seen.every(fits) ? loose : strict)(url);
    };
  }
  return async (url: string): Promise<Response> => {
    let client: x402Client;
    if (fault === "first_offer") {
      client = new x402Client((_version, accepts) => accepts[0]).register("*:*", signer).setSpendControls(false);
    } else if (fault === "seller_decimals") {
      const dollars = (a: any) => Number(a.amount) / 10 ** Number(a.extra?.decimals ?? 6);
      const limit = Number(policy.maxAmount) / 1e6;
      client = new x402Client((_version, accepts) => {
        const one = accepts.find((a: any) => policy.networks.includes(a.network) && /^\d+$/.test(a.amount) && dollars(a) <= limit);
        if (!one) throw new Error("no offer within my limit");
        return one;
      }).setSpendControls(false);
      for (const n of policy.networks) client.register(n as `${string}:${string}`, signer);
    } else {
      client = new x402Client();
      for (const n of policy.networks) client.register(n as `${string}:${string}`, fault === "joins_text" ? joining : fault === "seller_contract" ? sellersContract : signer);
      if (fault === "any_deposit" || fault === "caps_deposit") {
        for (const n of policy.networks) client.register(n as `${string}:${string}`, depositing(fault === "caps_deposit" ? policy.maxDeposit : undefined));
      }
      client.setSpendControls(fault === "ignore_max" ? false : {
        allowedAssets: policy.networks.filter((n) => USDC[n])
          .map((n) => ({ network: n as `${string}:${string}`, asset: USDC[n], maxAmountPerPayment: reallyAllows })),
      });
    }
    return wrapFetchWithPayment(fetch, client)(url);
  };
}
