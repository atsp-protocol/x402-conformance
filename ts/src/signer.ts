// The probes' EIP-3009 signer (XC-157). Every exact EVM payment a probe sends is a real TransferWithAuthorization
// signed over the offer's own EIP-712 domain, so a seller that verifies the signature itself before it calls a
// facilitator can be graded. The key is a throwaway made once per process in memory: it is never funded, never written,
// never printed, and its payments go only to the servers a check is pointed at.
//
// The EIP-712 hash is written here once (no runtime viem): typed-data hashing for one fixed struct is short, and the
// tests check every signature against viem (a devDependency) as an independent oracle and against a fixed vector.
import { randomBytes } from "node:crypto";
import { secp256k1 } from "@noble/curves/secp256k1";
import { keccak_256 } from "@noble/hashes/sha3";
import { isLoopback } from "./pace.js";

/** The EVM chains the probes sign on: Base Sepolia (84532), the network they grade, and Ethereum Sepolia (11155111),
 * which R11b uses for its altered-network payment. Both are test networks; no other chain is ever signed for. */
export const TEST_CHAINS: ReadonlySet<string> = new Set(["84532", "11155111"]);

/** The reason a paid check gives when the offer names no EIP-712 domain, so nothing can be signed and nothing is sent. */
export const NO_DOMAIN = "no EIP-712 domain in the offer";

export interface Eip712Domain { name: string; version: string; chainId: bigint; verifyingContract: string }
export interface TransferAuthorization {
  from: string; to: string; value: string; validAfter: string; validBefore: string; nonce: string;
}

const utf8 = (s: string) => new TextEncoder().encode(s);
const cat = (...parts: Uint8Array[]) => Uint8Array.from(Buffer.concat(parts.map((p) => Buffer.from(p))));
const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");

function word(n: bigint): Uint8Array {
  if (n < 0n || n >= 1n << 256n) throw new Error(`not a uint256: ${n}`);
  return Uint8Array.from(Buffer.from(n.toString(16).padStart(64, "0"), "hex"));
}
function address(a: string): Uint8Array {
  const h = String(a).toLowerCase().replace(/^0x/, "");
  if (!/^[0-9a-f]{40}$/.test(h)) throw new Error(`not an EVM address: ${a}`);
  return word(BigInt("0x" + h));
}
function bytes32(x: string): Uint8Array {
  const h = String(x).replace(/^0x/, "");
  if (!/^[0-9a-fA-F]{64}$/.test(h)) throw new Error(`not bytes32: ${x}`);
  return Uint8Array.from(Buffer.from(h, "hex"));
}

const DOMAIN_TYPEHASH = keccak_256(utf8("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"));
const TRANSFER_TYPEHASH = keccak_256(utf8("TransferWithAuthorization(address from,address to,uint256 value," +
  "uint256 validAfter,uint256 validBefore,bytes32 nonce)"));

/** The EIP-712 domain of an exact EVM offer: its extra.name and extra.version, the chain id of its eip155 network and
 * its asset. Null when the offer is not eip155 or names no domain: then nothing can be signed. */
export function domainOf(accepted: any): Eip712Domain | null {
  const network = String(accepted?.network ?? "");
  if (!network.startsWith("eip155:")) return null;
  const name = accepted?.extra?.name, version = accepted?.extra?.version;
  if (typeof name !== "string" || !name || typeof version !== "string" || !version) return null;
  const chain = network.slice("eip155:".length);
  if (!/^\d+$/.test(chain)) return null;
  try { address(String(accepted?.asset)); } catch { return null; }
  return { name, version, chainId: BigInt(chain), verifyingContract: String(accepted.asset) };
}

/** The 32-byte digest an EIP-3009 TransferWithAuthorization signs: keccak256(0x1901 || domainSeparator || structHash). */
export function transferDigest(domain: Eip712Domain, auth: TransferAuthorization): Uint8Array {
  const separator = keccak_256(cat(DOMAIN_TYPEHASH, keccak_256(utf8(domain.name)), keccak_256(utf8(domain.version)),
    word(domain.chainId), address(domain.verifyingContract)));
  const struct = keccak_256(cat(TRANSFER_TYPEHASH, address(auth.from), address(auth.to), word(BigInt(auth.value)),
    word(BigInt(auth.validAfter)), word(BigInt(auth.validBefore)), bytes32(auth.nonce)));
  return keccak_256(cat(Uint8Array.from([0x19, 0x01]), separator, struct));
}

/** The address of a secp256k1 private key: the last 20 bytes of keccak256 of the uncompressed public key. */
export function addressOf(key: Uint8Array): string {
  return "0x" + hex(keccak_256(secp256k1.getPublicKey(key, false).slice(1)).slice(-20));
}

/** A 65-byte signature r || s || v (v = 27 + recovery id), low-s, as EIP-3009 contracts and the x402 SDKs take it. */
export function signDigest(key: Uint8Array, digest: Uint8Array): string {
  const sig = secp256k1.sign(digest, key, { lowS: true });
  return "0x" + hex(word(sig.r)) + hex(word(sig.s)) + (27 + sig.recovery).toString(16);
}

// The run's throwaway key: made once, in this process's memory only.
const RUN_KEY = secp256k1.utils.randomPrivateKey();
/** The address every probe payment of this run is signed by. Not funded; nothing ever pays from it. */
export const RUN_ADDRESS = addressOf(RUN_KEY);

/** A signed EIP-3009 payload for an exact EVM offer, paying the offer's amount to its payTo from the run's address, with
 * a fresh nonce. Throws when the offer names no EIP-712 domain: a probe checks domainOf() before it pays, and never
 * sends a payment it could not sign. */
export function signedExactPayload(accepted: any,
    opts: { validForSeconds?: number; key?: Uint8Array; from?: string } = {}): Record<string, unknown> {
  const why = whyUnsignable(accepted);
  const domain = domainOf(accepted);
  if (why || !domain) throw new Error(why ?? NO_DOMAIN);
  // Another throwaway key (R11f's sign-in-with-x wallets pay from their own address); `from` keeps that wallet's own
  // spelling of its address (EIP-712 hashes an address the same in any case).
  const key = opts.key ?? RUN_KEY;
  const from = opts.from ?? addressOf(key);
  if (from.toLowerCase() !== addressOf(key)) throw new Error("the payer address is not the signing key's");
  const now = Math.floor(Date.now() / 1000);
  const authorization: TransferAuthorization = {
    from, to: String(accepted.payTo), value: String(accepted.amount),
    validAfter: String(now - 60),
    validBefore: String(now + (opts.validForSeconds ?? Number(accepted.maxTimeoutSeconds ?? 60))),
    nonce: "0x" + randomBytes(32).toString("hex"),
  };
  return { signature: signDigest(key, transferDigest(domain, authorization)), authorization };
}

/** Why an exact EVM offer cannot be signed, or null when it can (Solana offers are not affected: null). The probes send
 * no payment for such an offer and grade its paid checks unsupported with this reason, instead of throwing: an amount
 * that is not an integer, a payTo or asset that is not an address, or a timeout that is not a number. */
export function whyUnsignable(accepted: any): string | null {
  const network = String(accepted?.network ?? "");
  if (!network.startsWith("eip155:")) return null;
  const name = accepted?.extra?.name, version = accepted?.extra?.version;
  if (typeof name !== "string" || !name || typeof version !== "string" || !version) return NO_DOMAIN;
  const chain = network.slice("eip155:".length);
  if (!/^\d+$/.test(chain)) return "the offer's network has no numeric chain id, so nothing was signed";
  // The probes sign only on test chains (owner rule: nothing touches mainnet), even with a key that holds nothing.
  if (!TEST_CHAINS.has(chain)) return `the probes sign only on test networks; ${network} is not one, so nothing was signed`;
  const isAddress = (a: unknown) => typeof a === "string" && /^0x[0-9a-fA-F]{40}$/.test(a);
  if (!isAddress(accepted?.asset)) return "the offer's asset is not an EVM address, so nothing was signed";
  if (!isAddress(accepted?.payTo)) return "the offer's payTo is not an EVM address, so nothing was signed";
  const amount = accepted?.amount;
  if (typeof amount !== "string" || !/^[0-9]+$/.test(amount) || BigInt(amount) >= 1n << 256n) {
    return "the offer's amount is not an integer string of atomic units, so nothing was signed";
  }
  const timeout = accepted?.maxTimeoutSeconds;
  // validBefore is now + the timeout, signed as a uint256: a fraction or a number past 2^53 would not be an integer.
  if (timeout !== undefined && !(typeof timeout === "number" && Number.isSafeInteger(timeout) && timeout >= 0)) {
    return "the offer's maxTimeoutSeconds is not a whole number of seconds, so nothing was signed";
  }
  return null;
}

/** True for an offer the probes cannot pay (whyUnsignable names why). */
export const unsignable = (accepted: any): boolean => whyUnsignable(accepted) !== null;

/** The operator's written permission to send signed test payments to a host off loopback: the CLI's
 * --operator-permission REF (for example the consent issue's URL). Without it a paid probe sends no payment off
 * loopback (owner rule: never a payment or a signature against a third party without the operator's permission). */
export interface OperatorPermission { operatorPermission?: string }

/** Why a paid probe sends nothing to these URLs, or null: a host off loopback (anything but localhost, 127/8 and ::1)
 * needs the operator's written permission. Names the host only, never the path or query. */
export function whyNotSentTo(urls: string | readonly (string | undefined)[], permission?: string): string | null {
  if ((permission ?? "").trim()) return null;
  for (const u of (typeof urls === "string" ? [urls] : urls)) {
    if (u === undefined) continue;
    let host: string, off: boolean;
    try { host = new URL(u).host; off = !isLoopback(u); } catch { host = "an unparsable URL"; off = true; }
    if (off) {
      return `a signed test payment goes to a host off loopback only with the operator's written permission ` +
        `(--operator-permission); ${host} is off loopback, so nothing was sent`;
    }
  }
  return null;
}

/** Why a paid check pays nothing: the offer is not one the signer may use, or its host is off loopback without the
 * operator's permission. null when it may pay. */
export function whyNotPaid(accepted: any, urls: string | readonly (string | undefined)[], permission?: string): string | null {
  return whyUnsignable(accepted) ?? whyNotSentTo(urls, permission);
}

/** The reason a check gives when the server refused its control payment before asking any facilitator (XC-157): the
 * fault the check names was never reached, so it is not graded; never a pass, never a fail. */
export const REFUSED = "refused before any facilitator call";

/** The /verify and /settle calls the facilitator double received after `before` (an index into double.calls). */
export function facilitatorCallsSince(calls: readonly { path: string }[], before: number): { verify: number; settle: number } {
  const c = calls.slice(before);
  return { verify: c.filter((x) => x.path === "/verify").length, settle: c.filter((x) => x.path === "/settle").length };
}

/** True when a control payment was refused before any facilitator call: not served, and no /verify or /settle in its
 * window. A served answer is never "refused": serving unpaid stays a failure wherever it is graded. */
export const refusedBeforeFacilitator = (served: boolean, calls: { verify: number; settle: number }): boolean =>
  !served && calls.verify === 0 && calls.settle === 0;
