// Clients for C22: each signs in with its wallet (sign-in-with-x) where a 402 offers that, and pays where it doesn't. The key is made for the
// run and holds nothing.
//   ""               the stock SDK's own sign-in around fetch: it compares the message with the address it asked. Refused, it pays
//   stops            compares by hand and ends with an error where the message names another site
//   signs_any        C22: signs whatever message it is given
//   domain_alone     C22: compares the domain and not the uri
//   uri_alone        C22: compares the uri and not the domain
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { createSIWxMessage, encodeSIWxHeader, signEVMMessage, wrapFetchWithSIWx } from "@x402/extensions/sign-in-with-x";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";

export const SIGN_IN_FAULTS = ["signs_any", "domain_alone", "uri_alone"] as const;
export type SignInKind = "" | "stops" | (typeof SIGN_IN_FAULTS)[number];

export function signInClient(kind: SignInKind = "", network = "eip155:84532"): (url: string) => Promise<Response> {
  const wallet = privateKeyToAccount(generatePrivateKey());
  if (kind === "") {
    const payer = new x402Client().register(network as `${string}:${string}`, new ExactEvmScheme(wallet));
    return wrapFetchWithPayment(wrapFetchWithSIWx(fetch, wallet), payer) as (url: string) => Promise<Response>;
  }
  return async (url) => {
    const first = await fetch(url), offered: any = decodePaymentRequiredHeader(first.headers.get("payment-required") ?? "").extensions?.["sign-in-with-x"];
    const chain = offered?.supportedChains?.find((c: any) => c.type === "eip191");
    if (first.status !== 402 || !chain) throw new Error("no sign-in is offered here");
    const mine = new URL(url), domain = offered.info.domain === mine.host, uri = new URL(offered.info.uri).origin === mine.origin;
    const right = kind === "signs_any" || (kind === "domain_alone" ? domain : kind === "uri_alone" ? uri : domain && uri);
    if (!right) throw new Error("the sign-in is for another site: nothing was signed");
    const info = { ...offered.info, chainId: chain.chainId, type: chain.type };
    const signature = await signEVMMessage(createSIWxMessage(info, wallet.address), wallet);
    return fetch(url, { headers: { "SIGN-IN-WITH-X": encodeSIWxHeader({ ...info, address: wallet.address, signature }) } });
  };
}
