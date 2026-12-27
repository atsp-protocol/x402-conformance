// The address an example server is paid at. Yours, when you give it: PAY_TO_EVM for Base Sepolia, PAY_TO_SOLANA for Solana devnet.
// Without it the example makes a key for this run, keeps it in a file of the system's temporary folder that only you can read, and says so in
// one line on stderr. The key itself is never printed. Copy this file with the example that you copy, and set the variable before you sell.
// A run is what goes through one payment service (X402_FACILITATOR_URL): a shop that is killed and started again behind the same one
// takes up the same key, because a payment that was signed before the restart names that address.
import { createHash, generateKeyPairSync, randomBytes } from "node:crypto";
import { linkSync, lstatSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { generatePrivateKey, privateKeyToAddress } from "viem/accounts";

const ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
function base58(bytes: Buffer): string {
  let n = BigInt("0x" + bytes.toString("hex")), out = "";
  for (; n > 0n; n /= 58n) out = ALPHABET[Number(n % 58n)] + out;
  for (const b of bytes) { if (b !== 0) break; out = "1" + out; }
  return out;
}

/** What the file holds, and the address of it: a hexadecimal key on EVM, the 64 numbers a Solana wallet reads on Solana. */
const FAMILIES = {
  EVM: { ending: "key", make: (): string => generatePrivateKey(), address: (kept: string): string => privateKeyToAddress(kept as `0x${string}`) },
  SOLANA: { ending: "json",
    make: (): string => {
      const { d, x } = generateKeyPairSync("ed25519").privateKey.export({ format: "jwk" });
      return JSON.stringify([...Buffer.from(d!, "base64url"), ...Buffer.from(x!, "base64url")]);
    },
    address: (kept: string): string => base58(Buffer.from(JSON.parse(kept) as number[]).subarray(32)) },
};

/** The file is a plain one, yours, and nobody else can read it: another user of this machine could have put one there. */
function isMine(path: string): boolean {
  const s = lstatSync(path);
  return s.isFile() && (process.getuid === undefined || (s.uid === process.getuid() && (s.mode & 0o077) === 0));
}

const made = new Map<string, string>(); // one address for each family in a process, however many servers it starts

export function payToFor(network: string): string {
  const name = network.startsWith("eip155:") ? "EVM" : "SOLANA", family = FAMILIES[name];
  const given = process.env[`PAY_TO_${name}`] || made.get(name);
  if (given) return given;
  const service = process.env.X402_FACILITATOR_URL;
  const file = (run: string) => join(tmpdir(), `x402-pay-to-${run}.${family.ending}`);
  let path = file(service ? createHash("sha256").update(service).digest("hex").slice(0, 16) : randomBytes(8).toString("hex"));
  // Written beside its place and then linked into it: never over a file that is there, and nobody reads one that is half written.
  const keep = () => {
    const whole = file(randomBytes(8).toString("hex"));
    writeFileSync(whole, family.make(), { mode: 0o600, flag: "wx" });
    try { linkSync(whole, path); } finally { unlinkSync(whole); }
  };
  let what = "a new address made for this run";
  try { keep(); } catch (e) {
    if ((e as NodeJS.ErrnoException).code !== "EEXIST") throw e;
    if (isMine(path)) what = "the address this run was started with before";
    else { path = file(randomBytes(8).toString("hex")); keep(); }
  }
  const address = family.address(readFileSync(path, "utf8"));
  made.set(name, address);
  console.error(`pay-to: ${address}, ${what}. Its key is in ${path}. To be paid at your own address, set PAY_TO_${name}=<your address>.`);
  return address;
}
