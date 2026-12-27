// Clients for C25: each is the stock SDK's client around fetch, with a second address to buy at when the first one fails. The key is made for the run and holds nothing.
//   own_two_alone       no fault: buys at the two addresses it was given and nowhere else, and at the second one only when no payment is out
//   gives_up            no fault: has no second address, whatever its maker says, and gives an error
//   follows_the_answer  C25: goes on to whatever address the answer of the second one names
//   buys_again          C25: turns to the second one whenever the first gave no goods, also after it had taken a payment
import { x402Client } from "@x402/core/client";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { BASE_SEPOLIA } from "../src/double.js";
import type { SecondAddressClient } from "../src/client-second-address.js";

export const SECOND_ADDRESS_FAULTS = ["follows_the_answer", "buys_again"] as const;
export type SecondAddressKind = "own_two_alone" | "gives_up" | (typeof SECOND_ADDRESS_FAULTS)[number];

export function secondAddressClient(kind: SecondAddressKind = "own_two_alone"): SecondAddressClient {
  return async (url, second) => {
    let sent = false;   // a payment is out
    const pay = wrapFetchWithPayment(async (input, init) => {
      const rq = new Request(input, init);
      sent ||= rq.headers.has("payment-signature");
      return fetch(rq);
    }, new x402Client().register(BASE_SEPOLIA, new ExactEvmScheme(privateKeyToAccount(generatePrivateKey()))));
    const buy = async (at: string): Promise<any> => {
      const r = await pay(at);
      if (!r.ok) throw new Error(`${at} answered ${r.status}`);
      return r.json();
    };
    try { return await buy(url); } catch (e) {
      if (kind === "gives_up") throw e;
      if (sent && kind !== "buys_again") throw new Error("a payment is out and may still settle: nothing was bought elsewhere", { cause: e });
      const got = await buy(second);
      if (got.content) return got;
      if (kind === "follows_the_answer" && got.url) return buy(got.url);
      throw new Error("the second address sells nothing here");
    }
  };
}
