// The facilitator of the x402 packages, untouched, behind Node's own http, for `x402conf facilitator` (XC-457). Its chain is whatever
// X402_RPC_URL names, and its key is made when it starts: it holds nothing.
//
//   X402_RPC_URL=... PORT=4022 node dist/example/stock-facilitator.js
//   STOCK_CAUGHT=1   answers a refusal where the package throws: for a version, scheme or network it doesn't know (issue 4696 of
//                    x402), and for a payment that is no object at all (a TypeError of the package: the same fault one step earlier)
//   STOCK_CHAINS     evm (the default), solana, or both: Base Sepolia, Solana devnet; one address of X402_RPC_URL serves the two
// The few lines of http in front are ours, and they add no fault of their own: a request that ends in the middle of its body is
// read inside the handler's own try, so it ends that one request and not the process; and a body over 1 MiB is refused unread (F45).
import http from "node:http";
import { createWalletClient, http as rpc, publicActions } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { baseSepolia } from "viem/chains";
import { x402Facilitator } from "@x402/core/facilitator";
import { toFacilitatorEvmSigner } from "@x402/evm";
import { registerExactEvmScheme } from "@x402/evm/exact/facilitator";
import { toFacilitatorSvmSigner } from "@x402/svm";
import { registerExactSvmScheme } from "@x402/svm/exact/facilitator";
import { createKeyPairSignerFromPrivateKeyBytes } from "@solana/kit";
import { randomBytes } from "node:crypto";

const account = privateKeyToAccount(generatePrivateKey());
const client = createWalletClient({ account, chain: baseSepolia, transport: rpc(process.env.X402_RPC_URL ?? "http://127.0.0.1:9") }).extend(publicActions) as any;
const facilitator = new x402Facilitator(), chains = process.env.STOCK_CHAINS ?? "evm";
if (chains !== "solana") registerExactEvmScheme(facilitator as any, { networks: "eip155:84532", signer: toFacilitatorEvmSigner({ address: account.address,
  getCode: (a: any) => client.getCode(a), readContract: (a: any) => client.readContract({ ...a, args: a.args ?? [] }),
  verifyTypedData: (a: any) => client.verifyTypedData(a), writeContract: (a: any) => client.writeContract({ ...a, args: a.args ?? [] }),
  sendTransaction: (a: any) => client.sendTransaction(a), waitForTransactionReceipt: (a: any) => client.waitForTransactionReceipt(a) } as any) });
if (chains !== "evm") registerExactSvmScheme(facilitator as any, { networks: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
  signer: toFacilitatorSvmSigner(await createKeyPairSignerFromPrivateKeyBytes(randomBytes(32)), { defaultRpcUrl: process.env.X402_RPC_URL ?? "http://127.0.0.1:9" }) });

/** An answer holds the specification's codes. What else there is to say goes to this program's own log. */
const CODE = /^[a-z0-9_]{1,80}$/;
function answer({ invalidMessage, errorMessage, ...said }: any): Record<string, unknown> {
  if (invalidMessage ?? errorMessage) console.error(String(invalidMessage ?? errorMessage));
  for (const [k, other] of [["invalidReason", "invalid_payload"], ["errorReason", "unexpected_settle_error"]]) {
    if (said[k] !== undefined && !CODE.test(String(said[k]))) { console.error(String(said[k])); said[k] = other; }
  }
  return said;
}
const MOST = 1 << 20;   // of one body, in bytes: a payment is a few hundred
const server = http.createServer(async (q, r) => {
  const send = (status: number, body: unknown) => { r.writeHead(status, { "content-type": "application/json" }); r.end(JSON.stringify(body)); };
  if (q.url === "/supported") return send(200, facilitator.getSupported());
  const tooLarge = () => { r.writeHead(413, { "content-type": "application/json", connection: "close" }).end("{}", () => q.destroy()); };
  if (Number(q.headers["content-length"] ?? 0) > MOST) return tooLarge();
  let text = "";
  try { for await (const c of q) { text += c; if (text.length > MOST) return tooLarge(); } } catch { return r.destroy(); }   // the sender went away in the middle: nobody to answer
  try {
    const { paymentPayload, paymentRequirements } = JSON.parse(text);
    send(200, answer(q.url === "/settle" ? await facilitator.settle(paymentPayload, paymentRequirements) : await facilitator.verify(paymentPayload, paymentRequirements)));
  } catch (e) {
    const known = /^No facilitator registered for/.test(e instanceof Error ? e.message : "") || e instanceof TypeError;
    if (process.env.STOCK_CAUGHT && known) return send(200, q.url === "/settle" ? { success: false, errorReason: "invalid_network", transaction: "", network: "" }
      : { isValid: false, invalidReason: "invalid_network" });
    console.error(String(e));
    send(500, { error: "internal_error" });
  }
});
server.listen(Number(process.env.PORT ?? 4022), "127.0.0.1", () => console.log(JSON.stringify({ listening: `http://127.0.0.1:${(server.address() as { port: number }).port}` })));
