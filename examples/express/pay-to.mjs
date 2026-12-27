// The address this shop is paid at. Yours, when you give it: PAY_TO_EVM for Base Sepolia, PAY_TO_SOLANA for Solana devnet.
// Without it a key is made at each start and kept in a file of the system's temporary folder that only you can read, and one line on
// stderr says so. The key itself is never printed. Set your own before you sell: a payment names the address, and a new start has another.
// EACH WORKER of one shop makes its own too: with more than one, set your own from the first day.
import { generateKeyPairSync, randomBytes } from "node:crypto";
import { writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { getAddressDecoder } from "@solana/kit";
import { generatePrivateKey, privateKeyToAddress } from "viem/accounts";

export function payToFor(network) {
  const evm = network.startsWith("eip155:"), name = evm ? "PAY_TO_EVM" : "PAY_TO_SOLANA";
  if (process.env[name]) return process.env[name];
  let key, address;
  if (evm) {
    key = generatePrivateKey();
    address = privateKeyToAddress(key);
  } else {
    const { d, x } = generateKeyPairSync("ed25519").privateKey.export({ format: "jwk" });
    const seed = Buffer.from(d, "base64url"), owner = Buffer.from(x, "base64url");
    key = JSON.stringify([...seed, ...owner]); // the 64 numbers a Solana wallet reads
    address = getAddressDecoder().decode(owner);
  }
  const file = join(tmpdir(), `x402-pay-to-${randomBytes(8).toString("hex")}.${evm ? "key" : "json"}`);
  writeFileSync(file, key, { mode: 0o600, flag: "wx" });
  console.error(`pay-to: ${address}, a new address made for this run. Its key is in ${file}. To be paid at your own address, set ${name}=<your address>.`);
  return address;
}
