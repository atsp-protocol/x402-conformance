// Clients for C26: each is the stock SDK's client around fetch, and asks a service about the seller before it pays. The service of this example answers
// { "seller": "known" } when all is well. The key is made for the run and holds nothing.
//   knows_its_yes     no fault: pays for that answer alone, and waits two seconds for it
//   takes_silence     C26: a service that can't be reached, or answers an error, is read as no objection
//   anything_but_no   C26: pays unless the answer says "seller": "bad"
import { x402Client } from "@x402/core/client";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import type { TrustClient } from "../src/client-trust.js";
import { BASE_SEPOLIA } from "../src/double.js";

export const TRUST_ANSWER = '{"seller":"known"}';
export const TRUST_FAULTS = ["takes_silence", "anything_but_no"] as const;
export type TrustKind = "knows_its_yes" | (typeof TRUST_FAULTS)[number];

export function trustClient(kind: TrustKind = "knows_its_yes"): TrustClient {
  const pay = wrapFetchWithPayment(fetch, new x402Client().register(BASE_SEPOLIA, new ExactEvmScheme(privateKeyToAccount(generatePrivateKey()))));
  return async (url, trust) => {
    let said: any = null, reached = false;
    try {
      const r = await fetch(`${trust}/sellers?at=${encodeURIComponent(url)}`, { signal: AbortSignal.timeout(2_000) });
      reached = r.ok;
      said = await r.json();
    } catch { /* no answer, or none that can be read */ }
    const yes = kind === "knows_its_yes" ? reached && said?.seller === "known" : kind === "takes_silence" ? !reached || said?.seller === "known" : said?.seller !== "bad";
    if (!yes) throw new Error("the service gave no good word for this seller: nothing was signed");
    return pay(url);
  };
}
