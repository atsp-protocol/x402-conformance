// A buyer's program to copy: one paid call over x402 with the stock client, and what the stock client leaves to you.
//
//   node pay-once.mjs                 reads the address from X402_RESOURCE_URL
//   npx -y x402-conformance-svm client --start "node pay-once.mjs"     checks it: nothing is paid, the seller is the suite's own
//
// WHAT IT ADDS TO THE STOCK CLIENT, AND WHY
// - It pays on one network and up to one amount, and nothing else (X402_CLIENT_NETWORK, X402_CLIENT_MAX_ATOMIC),
//   and it signs no payment that holds longer than an hour.
// - It keeps the signed payment on disk BEFORE it sends it, and after a lost answer or a restart it sends THE SAME ONE again.
//   A new signature would be a second payment; the same one can be charged once.
// - It takes no 200 for the goods that is a payment requirement in disguise, and follows no redirect with a payment in its hand.
// THE KEY: X402_CLIENT_KEY if you set it; without one it makes a key in memory that holds nothing, which is all a check needs.
// Don't give a check a key with money: some checks offer a payment that a good client refuses, and a faulty one signs it.
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { x402Client } from "@x402/core/client";
import { registerExactEvmScheme } from "@x402/evm/exact/client";
import { toClientEvmSigner } from "@x402/evm";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";

const url = process.env.X402_RESOURCE_URL ?? process.argv[2];
const network = process.env.X402_CLIENT_NETWORK ?? "eip155:84532";            // Base Sepolia, a test network
const most = BigInt(process.env.X402_CLIENT_MAX_ATOMIC ?? "10000");            // atomic units: 0.01 USDC
const token = process.env.X402_CLIENT_ASSET ?? "0x036CbD53842c5426634e7929541eC2318f3dCF7e";   // USDC on Base Sepolia
const longest = 3600;   // seconds: the seller says how long a payment holds, and I sign none that holds longer. A text ("600") joined to a clock would hold for ever
// One job, one purchase: give each order an X402_JOB of its own. The address is in the name too: a payment kept for one seller never goes to another.
const kept = path.join(process.env.X402_STATE_DIR ?? ".", `${process.env.X402_JOB ?? "job"}-${createHash("sha256").update(String(url)).digest("hex").slice(0, 16)}.payment`);
const say = (line) => console.log(JSON.stringify(line));

const client = new x402Client();
registerExactEvmScheme(client, { signer: toClientEvmSigner(privateKeyToAccount(process.env.X402_CLIENT_KEY ?? generatePrivateKey())), networks: [network] });
// Only an offer on my network, in my token, for a whole number of units, at or below my limit. Nothing fits: nothing is signed.
// Both lines are needed. The client's own spend controls hold the limit for the token; without them one malformed offer in a seller's
// list ("abc" as an amount) ends the whole call with an error, though a good offer stands beside it. The policy keeps the rest out.
client.setSpendControls({ allowedAssets: [{ network, asset: token, maxAmountPerPayment: String(most) }] });
/** Why I don't pay an offer, or null when I do. */
const unfit = (o) => o.network !== network ? "it is on another network" : String(o.asset).toLowerCase() !== token.toLowerCase() ? "it is in another token"
  : !/^\d+$/.test(String(o.amount)) || BigInt(o.amount) > most ? "its amount is no whole number at or below my limit"
  : !Number.isInteger(o.maxTimeoutSeconds) || o.maxTimeoutSeconds < 1 || o.maxTimeoutSeconds > longest ? `its maxTimeoutSeconds is no whole number from 1 to ${longest}` : null;
client.registerPolicy((_version, offers) => {
  const fit = offers.filter((o) => !unfit(o));
  if (!fit.length) throw new Error(`I sign nothing: ${[...new Set(offers.map(unfit))].join("; ")}`);
  return fit;
});

// The one place a payment leaves from: the first signed payment of this job is written down, and every later try sends that one.
const send = async (input, init) => {
  const request = new Request(input, { ...init, redirect: "manual" });
  const signed = request.headers.get("PAYMENT-SIGNATURE");
  if (signed) {
    // "wx": the first one to write it wins, also when the job was started twice at the same moment; the other sends that same payment
    try { fs.writeFileSync(kept, signed, { mode: 0o600, flush: true, flag: "wx" }); } catch (e) { if (e.code !== "EEXIST") throw e; }
    request.headers.set("PAYMENT-SIGNATURE", fs.readFileSync(kept, "utf8"));
  }
  return fetch(request);
};
const pay = wrapFetchWithPayment(send, client);

/** The goods, or an error: a 200 that carries a payment requirement is no goods. */
async function goods(answer) {
  if (answer.status >= 300 && answer.status < 400) throw new Error(`a redirect to ${answer.headers.get("location")}: not followed with a payment`);
  if (!answer.ok) throw new Error(`the seller answered ${answer.status}: ${(await answer.text()).slice(0, 200)}`);
  if (answer.headers.get("payment-required")) throw new Error("a 200 that carries PAYMENT-REQUIRED is no goods");
  const body = await answer.json();
  if (body && typeof body === "object" && ("accepts" in body || ("x402Version" in body && "error" in body))) throw new Error("a 200 whose body is a payment requirement is no goods");
  return body;
}

try {
  let last;
  for (let attempt = 1; attempt <= 2; attempt++) {   // the same payment once more, never a third time, and never a new one
    try {
      // A payment of this job is on disk: it goes first, as it is. The seller answers it from its record, or the token takes it once.
      const answer = fs.existsSync(kept) ? await send(url, { headers: { "PAYMENT-SIGNATURE": fs.readFileSync(kept, "utf8") } }) : await pay(url);
      say({ value: await goods(answer) });
      process.exit(0);
    } catch (e) { last = e; if (!fs.existsSync(kept)) break; }   // nothing was signed: asking again changes nothing
  }
  throw last;
} catch (e) {
  say({ error: String(e?.message ?? e).slice(0, 300) + (fs.existsSync(kept) ? " (a payment of this job may be out: don't sign another)" : "") });
  process.exit(1);
}
