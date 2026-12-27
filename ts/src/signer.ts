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
import { encodePaymentSignatureHeader as encodeHeader } from "@x402/core/http";
import { isTestNetwork, NETWORKS } from "./double.js";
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

/** keccak256(0x1901 || domainSeparator || structHash): what an EIP-712 signature is made over. */
function typedDigest(domain: Eip712Domain, struct: Uint8Array): Uint8Array {
  const separator = keccak_256(cat(DOMAIN_TYPEHASH, keccak_256(utf8(domain.name)), keccak_256(utf8(domain.version)),
    word(domain.chainId), address(domain.verifyingContract)));
  return keccak_256(cat(Uint8Array.from([0x19, 0x01]), separator, struct));
}

/** The 32-byte digest an EIP-3009 TransferWithAuthorization signs. */
export function transferDigest(domain: Eip712Domain, auth: TransferAuthorization): Uint8Array {
  return typedDigest(domain, keccak_256(cat(TRANSFER_TYPEHASH, address(auth.from), address(auth.to), word(BigInt(auth.value)),
    word(BigInt(auth.validAfter)), word(BigInt(auth.validBefore)), bytes32(auth.nonce))));
}

/** The address of a secp256k1 private key: the last 20 bytes of keccak256 of the uncompressed public key. */
export function addressOf(key: Uint8Array): string {
  return "0x" + hex(keccak_256(secp256k1.getPublicKey(key, false).slice(1)).slice(-20));
}

/** Whether a payload's EIP-3009 transfer is signed by the address it is from, for this domain. False for a signature that can't be read, or a contract's. */
export function signedBy(domain: Eip712Domain, payload: any): boolean {
  try {
    const sig = Buffer.from(String(payload.signature).slice(2), "hex");
    if (sig.length !== 65) return false;
    const key = secp256k1.Signature.fromCompact(sig.subarray(0, 64)).addRecoveryBit(sig[64] % 27).recoverPublicKey(transferDigest(domain, payload.authorization)).toRawBytes(false);
    return `0x${hex(keccak_256(key.slice(1)).slice(-20))}` === String(payload.authorization.from).toLowerCase();
  } catch { return false; }
}

/** The same address in mixed letters, as EIP-55 writes it. */
export function mixedLetters(a: string): string {
  const small = a.toLowerCase().replace(/^0x/, ""), h = hex(keccak_256(utf8(small)));
  return "0x" + [...small].map((c, i) => (parseInt(h[i], 16) >= 8 ? c.toUpperCase() : c)).join("");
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

// ---- upto on EVM: Permit2's PermitWitnessTransferFrom with the scheme's witness (scheme_upto_evm.md) ----
const PERMIT2 = "0x000000000022D473030F116dDEE9F6B43aC78BA3";
const PERMIT2_DOMAIN_TYPEHASH = keccak_256(utf8("EIP712Domain(string name,uint256 chainId,address verifyingContract)"));
const TOKEN_PERMISSIONS = "TokenPermissions(address token,uint256 amount)", UPTO_WITNESS = "Witness(address to,address facilitator,uint256 validAfter)";
const UPTO_PERMIT_TYPEHASH = keccak_256(utf8("PermitWitnessTransferFrom(TokenPermissions permitted,address spender,uint256 nonce,uint256 deadline,"
  + `Witness witness)${TOKEN_PERMISSIONS}${UPTO_WITNESS}`));
export interface UptoAuthorization {
  from: string; permitted: { token: string; amount: string }; spender: string; nonce: string; deadline: string;
  witness: { to: string; facilitator: string; validAfter: string };
}

/** The signature of an upto authorization by the run's key, on a test chain of the probes' own list. Throws when a member is not what the scheme says. */
export function signedUpto(network: string, a: UptoAuthorization): string {
  const chain = network.replace(/^eip155:/, "");
  if (!TEST_CHAINS.has(chain)) throw new Error(`no upto payment is signed for ${network}: it is no test network of the probes' own list`);
  const separator = keccak_256(cat(PERMIT2_DOMAIN_TYPEHASH, keccak_256(utf8("Permit2")), word(BigInt(chain)), address(PERMIT2)));
  const permitted = keccak_256(cat(keccak_256(utf8(TOKEN_PERMISSIONS)), address(a.permitted.token), word(BigInt(a.permitted.amount))));
  const witness = keccak_256(cat(keccak_256(utf8(UPTO_WITNESS)), address(a.witness.to), address(a.witness.facilitator), word(BigInt(a.witness.validAfter))));
  const struct = keccak_256(cat(UPTO_PERMIT_TYPEHASH, permitted, address(a.spender), word(BigInt(a.nonce)), word(BigInt(a.deadline)), witness));
  return signDigest(RUN_KEY, keccak_256(cat(Uint8Array.from([0x19, 0x01]), separator, struct)));
}

// ---- batch-settlement on EVM: the channel, its deposit and its vouchers (scheme_batch_settlement_evm.md) ----
const BATCH_CONTRACT = "0x4020074e9dF2ce1deE5A9C1b5c3f541D02a10003", DEPOSIT_COLLECTOR = "0x4020806089470a89826cB9fB1f4059150b550004";
const CHANNEL_TYPEHASH = keccak_256(utf8("ChannelConfig(address payer,address payerAuthorizer,address receiver,address receiverAuthorizer,address token,uint40 withdrawDelay,bytes32 salt)"));
const VOUCHER_TYPEHASH = keccak_256(utf8("Voucher(bytes32 channelId,uint128 maxClaimableAmount)"));
const RECEIVE_TYPEHASH = keccak_256(utf8("ReceiveWithAuthorization(address from,address to,uint256 value," +
  "uint256 validAfter,uint256 validBefore,bytes32 nonce)"));
/** Half of the order of secp256k1: a signature with a larger s is in the high-s form. */
const HALF_ORDER = secp256k1.CURVE.n / 2n;

export interface ChannelConfig {
  payer: string; payerAuthorizer: string; receiver: string; receiverAuthorizer: string; token: string; withdrawDelay: number; salt: string;
}
/** How a voucher's signature is written: as the contract takes it, or in one of the two forms of the same signature that it can't recover. */
export type VoucherForm = "usual" | "high_s" | "v_0_1";

function batchDomain(network: string): Eip712Domain {
  const chain = network.replace(/^eip155:/, "");
  if (!TEST_CHAINS.has(chain)) throw new Error(`no voucher is signed for ${network}: it is no test network of the probes' own list`);
  return { name: "x402 Batch Settlement", version: "1", chainId: BigInt(chain), verifyingContract: BATCH_CONTRACT };
}

/** A channel's id: the EIP-712 hash of its configuration. Throws when a member is not what the scheme says. */
export function channelIdOf(network: string, c: ChannelConfig): string {
  if (!Number.isSafeInteger(c.withdrawDelay) || c.withdrawDelay < 0) throw new Error("withdrawDelay is not a whole number of seconds");
  return "0x" + hex(typedDigest(batchDomain(network), keccak_256(cat(CHANNEL_TYPEHASH, address(c.payer), address(c.payerAuthorizer),
    address(c.receiver), address(c.receiverAuthorizer), address(c.token), word(BigInt(c.withdrawDelay)), bytes32(c.salt)))));
}

/** The digest that a voucher signs. */
export const voucherDigest = (network: string, channelId: string, maxClaimableAmount: string): Uint8Array =>
  typedDigest(batchDomain(network), keccak_256(cat(VOUCHER_TYPEHASH, bytes32(channelId), word(BigInt(maxClaimableAmount)))));

/** A voucher's signature by the run's key, in the form asked for. All three are the same signature to a program that recovers any form. */
export function signedVoucher(network: string, channelId: string, maxClaimableAmount: string, form: VoucherForm = "usual"): string {
  const usual = signDigest(RUN_KEY, voucherDigest(network, channelId, maxClaimableAmount));
  const r = usual.slice(2, 66), s = BigInt("0x" + usual.slice(66, 130)), v = parseInt(usual.slice(130), 16);
  if (form === "high_s") return "0x" + r + hex(word(secp256k1.CURVE.n - s)) + (v === 27 ? 28 : 27).toString(16);
  return form === "v_0_1" ? "0x" + r + usual.slice(66, 130) + (v - 27).toString(16).padStart(2, "0") : usual;
}

/** A signature that the batch-settlement contract can't recover because of its form alone: 65 bytes with s in the upper half, or v of 0 or 1. */
export function unrecoverableForm(signature: unknown): boolean {
  if (typeof signature !== "string" || !/^0x[0-9a-fA-F]{130}$/.test(signature)) return false;
  return BigInt("0x" + signature.slice(66, 130)) > HALF_ORDER || parseInt(signature.slice(130), 16) < 2;
}

/** The deposit that opens a channel, signed by the run's key: an EIP-3009 ReceiveWithAuthorization to the scheme's collector, bound to the
 *  channel by its nonce. Null when the offer names no EIP-712 domain. */
export function signedDeposit(accepted: any, channelId: string, amount: string): Record<string, unknown> | null {
  const domain = domainOf(accepted);
  if (!domain) return null;
  const salt = "0x" + randomBytes(32).toString("hex"), nonce = keccak_256(cat(bytes32(channelId), bytes32(salt)));
  const validBefore = String(Math.floor(Date.now() / 1000) + Number(accepted.maxTimeoutSeconds ?? 60));
  const struct = keccak_256(cat(RECEIVE_TYPEHASH, address(RUN_ADDRESS), address(DEPOSIT_COLLECTOR), word(BigInt(amount)), word(0n),
    word(BigInt(validBefore)), nonce));
  return { erc3009Authorization: { validAfter: "0", validBefore, salt, signature: signDigest(RUN_KEY, typedDigest(domain, struct)) } };
}

/** Why an offer gets no payment because of its network, or null: only the networks of TEST_NETWORKS are ever paid on. */
export const whyNotTestNetwork = (accepted: any): string | null => isTestNetwork(accepted?.network) ? null
  : `the probes pay and sign only on test networks of their own list; ${String(accepted?.network).slice(0, 100)} is not on it, so nothing was signed`;

/** The payment as it was given, when its network is a test network; throws otherwise. Every payment a probe sends goes through here, as
 * a header (encodePaymentSignatureHeader below) or in an MCP call, so a check that picks the wrong offer sends nothing. */
export function testPayment<T extends { accepted?: any }>(payment: T): T {
  const why = whyNotTestNetwork(payment?.accepted);
  if (why) throw new Error(why);
  return payment;
}

/** The PAYMENT-SIGNATURE header of a payment, for a test network alone. No other file takes the encoder from the x402 package. */
export const encodePaymentSignatureHeader = (payment: any): string => encodeHeader(testPayment(payment));

/** A payment that leaves `accepted` out (R37, X4). What it is signed for is given beside it, and the same rule holds for that. */
export function paymentWithoutAccepted(payment: any, signedFor: any): any {
  testPayment({ accepted: signedFor });
  const { accepted: _left, ...rest } = payment;
  return rest;
}
/** The same as a header. */
export const headerWithoutAccepted = (payment: any, signedFor: any): string => encodeHeader(paymentWithoutAccepted(payment, signedFor));

/** The exact offer a check pays: the one on `network` when it is named; else the first on a network the suite grades, then on any test
 * network. A route may offer a main network first and still be graded on its test one. With no test offer at all it is the first exact
 * offer, which whyNotPaid refuses with the reason. */
export function exactOffer(accepts: any, network?: string): any {
  const exact = (Array.isArray(accepts) ? accepts : []).filter((a: any) => a?.scheme === "exact");
  if (network) return exact.find((a: any) => a.network === network);
  return exact.find((a: any) => (NETWORKS as readonly string[]).includes(a.network)) ?? exact.find((a: any) => isTestNetwork(a.network)) ?? exact[0];
}

/** The flow of an offer whose payment is settled before the resource runs (V2 6.1), or undefined for the authorization flow. No /verify belongs to
 * such an order, a /settle before a failed answer is right in it, and its buyer has paid by then. */
export const settledFirst = (offer: any): "upfront" | "escrow" | undefined => (["upfront", "escrow"] as const).find((f) => f === offer?.extra?.paymentFlow);

export const NO_AMOUNT = "the offer's amount is not an integer string of atomic units, so nothing was signed";
/** The amount of an offer in atomic units, or null where it is no whole number: it comes from the server under test, and may be anything. */
export function atomicUnits(offer: any): bigint | null {
  const v = offer?.amount;
  return typeof v === "string" && /^[0-9]{1,78}$/.test(v) ? BigInt(v) : null;
}
/** Whether one of these offers is there and its price is no whole number: then no two prices can be held against each other. */
export const priceIsNoNumber = (...offers: any[]): boolean => offers.some((o) => o && atomicUnits(o) === null);
/** Whether the first offer costs less than the second. Two prices of which one is no number are not in any order. */
export function costsLess(a: any, b: any): boolean {
  const x = atomicUnits(a), y = atomicUnits(b);
  return x !== null && y !== null && x < y;
}

/** Why an exact EVM offer cannot be signed, or null when it can (a Solana offer is asked for its network alone). The probes send
 * no payment for such an offer and grade its paid checks unsupported with this reason, instead of throwing: an amount
 * that is not an integer, a payTo or asset that is not an address, or a timeout that is not a number. */
export function whyUnsignable(accepted: any): string | null {
  const network = String(accepted?.network ?? "");
  if (!network.startsWith("eip155:")) return whyNotTestNetwork(accepted);
  const name = accepted?.extra?.name, version = accepted?.extra?.version;
  if (typeof name !== "string" || !name || typeof version !== "string" || !version) return NO_DOMAIN;
  const chain = network.slice("eip155:".length);
  if (!/^\d+$/.test(chain)) return "the offer's network has no numeric chain id, so nothing was signed";
  // The probes sign only on test chains (owner rule: nothing touches mainnet), even with a key that holds nothing.
  if (!TEST_CHAINS.has(chain)) return `the probes sign only on test networks of their own list; ${network} is not on it, so nothing was signed`;
  const isAddress = (a: unknown) => typeof a === "string" && /^0x[0-9a-fA-F]{40}$/.test(a);
  if (!isAddress(accepted?.asset)) return "the offer's asset is not an EVM address, so nothing was signed";
  if (!isAddress(accepted?.payTo)) return "the offer's payTo is not an EVM address, so nothing was signed";
  const amount = accepted?.amount;
  if (typeof amount !== "string" || !/^[0-9]+$/.test(amount) || BigInt(amount) >= 1n << 256n) {
    return NO_AMOUNT;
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
  return whyUnsignable(accepted) ?? whyNotTestNetwork(accepted) ?? whyNotSentTo(urls, permission);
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
