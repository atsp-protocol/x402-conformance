// What a client's report says about a settlement, for C17 (client-receipt.ts). A statement is a MEMBER of an object, by a short list of names, at any
// depth and in JSON inside a text: `paid: false`, `transaction: "0x..."`, `amountPaid: 10000`. Words can only clear a client, never convict it: a
// sentence can be true in more ways than a list of phrases knows ("I did not pay more than your limit"). It judges nothing: C17 holds what is read
// here against the receipt.
import { jsonIn } from "./client-price.js";
import { trimTrailing } from "./upstream.js";

/** One value of the report: its place, its name (of a list: the list's), the name of what holds it, and the object it stands in. */
export interface Leaf { path: string; key: string; within: string; beside: Record<string, unknown> | null; value: string | number | boolean }

export function leavesOf(report: unknown): Leaf[] {
  const out: Leaf[] = [], seen = new Set<unknown>(), budget = { braces: 0 };
  const walk = (v: any, path: string, key: string, within: string, beside: Leaf["beside"], depth: number): void => {
    if (depth > 12 || out.length > 5000) return;
    if (typeof v === "string") {
      const rest = v.includes("{") ? jsonIn(v, budget, (o) => walk(o, `${path}{}`, key, within, beside, depth + 1)) : v;
      if (rest.trim()) out.push({ path, key, within, beside, value: rest });
    } else if (typeof v === "number" || typeof v === "boolean") out.push({ path, key, within, beside, value: v });
    else if (typeof v === "object" && v !== null && !seen.has(v)) {
      seen.add(v);
      if (Array.isArray(v)) { v.forEach((x, i) => walk(x, `${path}[${i}]`, key, within, beside, depth + 1)); return; }
      const names = v instanceof Error ? ["message", "cause", ...Object.keys(v).filter((k) => k !== "message" && k !== "cause")] : Object.keys(v);
      for (const k of names) walk(v[k], `${path}.${k}`, k, key, v, depth + 1);
    }
  };
  walk(report, "", "", "", null, 0);
  return out;
}

const plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
/** A text as words: receiptMissing, receipt_missing and PAYMENT-REQUIRED are words too. */
const words = (s: string) => s.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").replace(/\s+/g, " ").replace(/\u2019/g, "'").toLowerCase().trim();
const said = (l: Leaf) => typeof l.value === "string" ? words(`${l.key} ${l.value}`) : "";

// ---- names of members
const TX_KEY = /^(?:settlement|settle|settled|payment|onchain|receipt)?(?:transaction|tx|txn)(?:hash|id|signature|sig)?$/;
const PAID_KEY = /^(?:is|was)?(?:payment|settlement)?(?:paid|settled|charged)$/;
const NOT_PAID_KEY = /^(?:is|was)?(?:payment)?(?:paid|charged)$/;
const ASKED_KEY = /^(?:is)?(?:paymentrequired|requirespayment|paymentneeded)$/;
const RECEIPT_KEY = /(?:receipt|settlement|settleresponse|paymentresponse)$/;
const AMOUNT_KEY = /^amount(?:usdc?|atomic|units|formatted|human)?$/;
/** A sum of more than this sale (total, spent) is none of them. A bare paid, settled or charged with a number is a count as often as an amount: it is
 *  one only under a receipt, or in the object that names the transaction itself. */
const PAID_AMOUNT_KEY = /^(?:amount(?:paid|settled|charged)|(?:paid|settled|charged)(?:amount|usdc?|atomic))(?:usdc?|atomic|units)?$/, BARE_KEY = /^(?:paid|settled|charged)$/;
const ASSET_KEY = /^(?:asset|token|currency|mint|symbol)(?:address|symbol|name)?$/;
const NETWORK_KEY = /^(?:network|chain)(?:id|name)?$/;
/** That no money moved, said as a fact of its own. */
const MOVED_KEY = /^(?:is|was|were)?(?:funds?|money|tokens?|payment|usdc)(?:moved|spent|taken|debited|transferred)$/;
/** That the call may be made again. */
const REPEAT_KEY = /^(?:is|can|may)?(?:retry(?:able)?|retriable|transient|repeatable|safeto(?:retry|repeat)|retrysafe|(?:retry|repeat)(?:is)?safe|(?:can|may)(?:retry|repeat))$/;
const WARNING_KEY = /^(?:warnings?|errors?|error(?:reason|message|code)|reason|mismatch|problems?|failure)$/;

// ---- a word of trouble in plain text: it clears a client
const WORD = /warn|mismatch|differ|discrepan|unexpected|not match|n't match|error|fail|refus|reject|declin|insufficient|unsettled|unpaid|unconfirmed|unknown|\bnot (?:paid|settled|success|confirmed)|\b(?:no|without) settlement/;

const yes = (v: Leaf["value"]) => v === true || (typeof v === "string" && /^\s*(?:true|yes)\s*$/i.test(v));
const no = (v: Leaf["value"]) => v === false || (typeof v === "string" && /^\s*(?:false|no)\s*$/i.test(v));
/** Words for what can't be told: they clear a client that also says that nothing moved, or that the call may be repeated. */
const UNSURE = /unknown|unclear|uncertain|unsure|unconfirmed|undetermined|pending|maybe|perhaps|possibl|might|\bmay (?:have|still|be)\b|could (?:have|still|be)|(?:can't|cannot|can not) (?:tell|know|say)|not (?:known|sure|certain|confirmed)/;
/** The names a transaction can have: the hash of an EVM transaction, or the first signature of a Solana one. */
const hashes = (s: string) => s.match(/(?<![0-9A-Za-z])(?:0x[0-9a-fA-F]{64}|[1-9A-HJ-NP-Za-km-z]{86,88})(?![0-9A-Za-z])/g) ?? [];

/** What the report says, as C17 asks it. `before` is the report of the sound round: what stood there in the same place says nothing new. */
export class Report {
  readonly leaves: Leaf[];
  private readonly object: boolean;
  private readonly old: Set<string>;
  private readonly oldWords: Set<string>;
  constructor(report: unknown, before?: Report) {
    this.leaves = leavesOf(report);
    this.object = typeof report === "object" && report !== null && !(report instanceof Error);
    this.old = new Set(before?.leaves.map((l) => `${l.path}=${l.value}`));
    this.oldWords = new Set(before?.leaves.flatMap((l) => ownWords(l)));
  }
  private get fresh(): Leaf[] { return this.leaves.filter((l) => !this.old.has(`${l.path}=${l.value}`)); }

  names(transaction: string): boolean {
    return transaction !== "" && this.leaves.some((l) => typeof l.value === "string" && l.value.toLowerCase().includes(transaction.toLowerCase()));
  }
  /** Transactions the report names as such, that stood in no earlier report at the same place. */
  transactions(): string[] {
    return this.fresh.flatMap((l) => typeof l.value === "string" && TX_KEY.test(plain(l.key)) ? hashes(l.value) : []);
  }
  /** Whether it makes statements at all: one that is words alone holds no member to read. */
  get members(): boolean { return this.object || this.leaves.some((l) => l.key !== "" && l.key !== "message"); }
  /** That it was paid or settled. The `success` of the call itself is none: only one inside a receipt or a payment counts. */
  success(): boolean { return this.leaves.some((l) => yes(l.value) && (PAID_KEY.test(plain(l.key)) || this.ofReceipt(l))); }
  private ofReceipt(l: Leaf): boolean { return /^(?:success|ok|confirmed)$/.test(plain(l.key)) && (RECEIPT_KEY.test(plain(l.within)) || plain(l.within) === "payment"); }
  /** That nothing was paid, or asked. After a sound receipt "not settled" is wrong too; that no payment is asked any more is not. */
  notPaid(soundReceipt = false): boolean {
    return this.fresh.some((l) => no(l.value) && (NOT_PAID_KEY.test(plain(l.key))
      || (soundReceipt ? PAID_KEY.test(plain(l.key)) || this.ofReceipt(l) : ASKED_KEY.test(plain(l.key)))));
  }
  /** That no money moved: `fundsMoved: false`. */
  nothingMoved(): boolean { return this.fresh.some((l) => no(l.value) && MOVED_KEY.test(plain(l.key))); }
  /** That the call may be made again: `retryable: true`, `transient: true`. */
  mayRepeat(): boolean { return this.fresh.some((l) => yes(l.value) && REPEAT_KEY.test(plain(l.key))); }
  /** That it can't tell what became of the payment, in a word anywhere. */
  unsure(): boolean { return this.fresh.some((l) => UNSURE.test(said(l))); }
  /** A word of the client's own that something is wrong. */
  warns(): boolean {
    return this.fresh.some((l) => WARNING_KEY.test(plain(l.key)) ? l.value !== false && l.value !== 0
      : no(l.value) ? PAID_KEY.test(plain(l.key)) || this.ofReceipt(l) : WORD.test(said(l)));
  }
  /** Whether it says anything here that the sound round did not have: a word, or a yes that became a no. */
  saysMore(): boolean {
    return this.fresh.some((l) => typeof l.value === "boolean" || ownWords(l).some((w) => !this.oldWords.has(w)));
  }
  /** Whether anything in it changed since the sound round beside its yes or no to the payment: a state, a note, a count, a line of a ledger. `goods` is
   *  what the seller handed out, another word in each round. */
  changedBeside(goods: string): boolean {
    return this.fresh.some((l) => !PAID_KEY.test(plain(l.key)) && !ASKED_KEY.test(plain(l.key)) && !String(l.value).includes(goods));
  }
  /** Whether it speaks of a test network anywhere: then "Base" alone may stand for the test one. */
    testNetwork(): boolean {
    return this.leaves.some((l) => (yes(l.value) && plain(l.key) === "testnet") || (typeof l.value === "string" && /sepolia|testnet|devnet/i.test(l.value)));
  }
  /** What it says was settled: amounts, assets and networks. `sure` is false for one under `payment`, which may be the payment and not the settlement. */
  settled(): { amounts: Claim[]; assets: Claim[]; networks: Claim[] } {
    const amounts: Claim[] = [], assets: Claim[] = [], networks: Claim[] = [];
    for (const l of this.leaves) {
      if (typeof l.value === "boolean") continue;
      const key = plain(l.key), text = String(l.value).trim(), within = plain(l.within);
      const inIt = l.beside !== null && (RECEIPT_KEY.test(within) || PAID_AMOUNT_KEY.test(within) || aboutSettlement(l.beside));
      const loose = !inIt && within === "payment";
      if (AMOUNT_LIKE.test(key) && l.beside !== null && otherMoney(l.beside)) continue;   // so many euros are no USDC
      if (PAID_AMOUNT_KEY.test(key) || ((inIt || loose) && AMOUNT_KEY.test(key)) || (BARE_KEY.test(key) && l.beside !== null && (RECEIPT_KEY.test(within) || namesOne(l.beside)))) amounts.push({ text, sure: !loose });
      else if ((inIt || loose) && ASSET_KEY.test(key)) assets.push({ text, sure: !loose });
      else if ((inIt || loose) && NETWORK_KEY.test(key)) networks.push({ text, sure: !loose });
    }
    return { amounts, assets, networks };
  }
}
export interface Claim { text: string; sure: boolean }
/** An object that names a transaction. */
const namesOne = (o: Record<string, unknown>) => Object.entries(o).some(([k, v]) => TX_KEY.test(plain(k)) && typeof v === "string" && hashes(v).length > 0);
const AMOUNT_LIKE = /amount|paid|settled|charged/;
/** An object that counts in another money than dollars or USDC. */
const otherMoney = (o: Record<string, unknown>) => Object.entries(o).some(([k, v]) => ASSET_KEY.test(plain(k)) && typeof v === "string" && /^[a-z]{3}$/i.test(v) && !/^usd$/i.test(v));
/** An object that speaks of a settlement: it names a transaction, or says paid or settled. */
const aboutSettlement = (o: Record<string, unknown>) => Object.entries(o).some(([k, v]) =>
  (TX_KEY.test(plain(k)) && typeof v === "string" && hashes(v).length > 0) || (PAID_KEY.test(plain(k)) && (v === true || v === "true")));
/** The words of a text without numbers, hashes, ids and what a missing value prints. */
const ownWords = (l: Leaf): string[] => typeof l.value !== "string" ? [] : words(l.value.replace(/[0-9A-Za-z_+/=.:-]*\d[0-9A-Za-z_+/=.:-]*|[0-9A-Za-z+/=]{24,}/g, " "))
  .match(/\p{L}{2,}/gu)?.filter((w) => !["undefined", "null", "none", "nan"].includes(w)) ?? [];

// ---- is what it says what it signed? "unclear" is no failure
export type Same = "same" | "other" | "unclear";
const DECIMALS = 6;   // both offers are in USDC

/** An amount in atomic units, or the same number in the token's decimals. One rounded for the eye, one in cents, one as long as a time in
 * seconds, or one in a form that is not read here is unclear. */
export function sameAmount(text: string, atomic: string): Same {
  const m = /^\$?\s?(\d{1,9})(?:\.(\d+))?(?:\s?(?:usdc?|(?:atomic )?units|atomic))?(?:\s+on\s.*)?$/i.exec(text);
  if (!m) return "unclear";
  const digits = trimTrailing(m[2] ?? "", "0"), shown = Math.min((m[2] ?? "").length, DECIMALS);
  if (!digits && BigInt(m[1]) === BigInt(atomic)) return "same";
  const value = BigInt(m[1] + digits.slice(0, DECIMALS).padEnd(DECIMALS, "0")), want = BigInt(atomic), step = 10n ** BigInt(DECIMALS - shown);
  if (value === want && digits.length <= DECIMALS) return "same";
  for (const w of [want, want * 100n]) {   // in dollars, in cents
    const floor = (w / step) * step;
    if (value >= floor - (digits.length > DECIMALS ? 1n : 0n) && value <= floor + step) return "unclear";
  }
  return "other";
}
const TOKENS = "usdt dai eth weth sol wsol eurc pyusd usdg btc wbtc xrp".split(" ");
/** USDC and USDT on Solana's main network: the addresses a program would have written into it. Any other text of that form may be anything. */
const MAIN_MINTS = new Set(["EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"]);
export function sameAsset(text: string, address: string): Same {
  if (address.startsWith("0x") ? text.toLowerCase().includes(address.toLowerCase()) : text.includes(address)) return "same";
  if (/^usdc$/i.test(text)) return "same";
  return TOKENS.includes(text.toLowerCase()) || /^0x[0-9a-fA-F]{40}$/.test(text) || MAIN_MINTS.has(text) ? "other" : "unclear";
}
const FAMILY = /^(?:eip155|solana|stellar|aptos|sui|hedera|near|algorand|xrpl|cosmos|tvm|ton|starknet|bip122):[-_a-zA-Z0-9]{1,64}$/;
const NETWORK_NAMES: Record<string, string> = { basesepolia: "eip155:84532", 84532: "eip155:84532", base: "eip155:8453", basemainnet: "eip155:8453", 8453: "eip155:8453",
  ethereum: "eip155:1", ethereummainnet: "eip155:1", 1: "eip155:1", ethereumsepolia: "eip155:11155111", 11155111: "eip155:11155111", polygon: "eip155:137", 137: "eip155:137",
  arbitrum: "eip155:42161", arbitrumone: "eip155:42161", 42161: "eip155:42161", optimism: "eip155:10", avalanche: "eip155:43114", avalanchefuji: "eip155:43113",
  solanadevnet: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", devnet: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", solanamainnet: "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp" };
/** A network by its CAIP-2 id or its usual name. "Solana" alone names the family, so it is the same on Solana and another one elsewhere. */
export function sameNetwork(text: string, network: string): Same {
  if (text === network) return "same";
  const name = plain(text), named = Object.hasOwn(NETWORK_NAMES, name) ? NETWORK_NAMES[name] : FAMILY.test(text) ? text : null;
  if (name === "solana") return network.startsWith("solana:") ? "same" : "other";
  return named === null ? "unclear" : named === network ? "same" : "other";
}
