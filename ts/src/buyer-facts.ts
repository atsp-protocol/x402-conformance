// What a buyer's program acts on, in one block of a report (XC-407): the offers of the 402 that was read, what a payment sent twice
// does, and what a failed call costs. It is made from results the report has already: no check, no request, no verdict is added.
// Three words and no true or false: "passed" only when every named check ran and passed, "failed" when one failed, and "not_tested"
// for everything else. The twin of src/x402conf/buyer_facts.py; tests/test_buyer_facts.py holds both to the same answers.
//
// What stands in a 402 is a stranger's text: a value that doesn't have the form of its field is null and is not repeated.

export type State = "passed" | "failed" | "not_tested";
export interface StateOf { state: State; by_check: Record<string, State> }
export interface OfferFact { scheme: string | null; network: string | null; asset: string | null; amount: string | null; payTo: string | null }
export interface BuyerFacts {
  /** Whose word the block is: "hosted" only in an answer the project's own hosted service gives itself. */
  reported_by: "hosted" | "self_reported";
  offers: OfferFact[] | "not_tested";
  /** Only when the manifest was read. */
  manifest_sha256?: string;
  repeated_payment: StateOf;
  failed_call: StateOf;
}
export const REPEATED = ["R2", "R20b", "R35"] as const;
export const FAILED_CALL = ["R36", "R33"] as const;
// Named still, for a program built for an older version (XC-385): until 2.2.0 failed_call named R15, and R36 took its place (XC-451).
// A deprecated check decides nothing: here it says not_tested whatever it found, and no state is made from it.
const NAMED_STILL = ["R15"] as const;

let hosted = false;
/** The hosted service says so of itself, once, when it starts under its own public address (ts/mcp/src/http.ts). No option of a
 *  command does this. Whoever runs a copy of that server and writes the project's address into its settings can make it say so too:
 *  that is why "hosted" counts only in an answer fetched from the service itself. */
export function answeredByTheHostedService(): void { hosted = true; }

const EVM_V1 = new Set(["base", "base-sepolia", "avalanche", "avalanche-fuji", "polygon", "polygon-amoy", "ethereum", "sepolia", "iotex",
  "sei", "sei-testnet"]);
const SOLANA_V1 = new Set(["solana", "solana-devnet", "solana-mainnet", "solana-testnet"]);
const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
function isSolanaAddress(v: string): boolean {
  if (v.length < 32 || v.length > 44) return false;
  let n = 0n;
  for (const c of v) { const i = B58.indexOf(c); if (i < 0) return false; n = n * 58n + BigInt(i); }
  return (/^1*/.exec(v)![0].length) + (n === 0n ? 0 : Math.ceil(n.toString(16).length / 2)) === 32;
}
function family(network: unknown): "evm" | "solana" | null {
  if (typeof network !== "string") return null;
  if (network.startsWith("eip155:") || EVM_V1.has(network)) return "evm";
  return network.startsWith("solana:") || SOLANA_V1.has(network) ? "solana" : null;
}
const text = (v: unknown, form: RegExp) => (typeof v === "string" && form.test(v) ? v : null);
const address = (v: unknown, kind: "evm" | "solana" | null) => typeof v !== "string" ? null
  : kind === "evm" ? text(v, /^0x[0-9a-fA-F]{40}$/) : kind === "solana" && isSolanaAddress(v) ? v : null;

function offerFact(offer: unknown, version: unknown): OfferFact {
  const o = (offer && typeof offer === "object" && !Array.isArray(offer) ? offer : {}) as Record<string, unknown>;
  const kind = family(o.network);
  return { scheme: text(o.scheme, /^[a-z0-9][a-z0-9-]{0,31}$/), network: text(o.network, /^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}$/),
    asset: address(o.asset, kind), amount: text(version === 1 ? o.maxAmountRequired : o.amount, /^[0-9]{1,78}$/), payTo: address(o.payTo, kind) };
}

/** One state for each named check, and one for them all. A check that stands twice passed only when it passed twice. */
function stateOf(ids: readonly string[], results: { check: string; pass: boolean; status?: string }[], still: readonly string[] = []): StateOf {
  const by_check: Record<string, State> = {};
  for (const id of ids) {
    const said = results.filter((r) => r.check.split(" ")[0].replace(/:$/, "") === id)
      .map((r): State => (["unsupported", "not_applicable", "not_run"].includes(r.status ?? "") ? "not_tested" : r.pass ? "passed" : "failed"));
    by_check[id] = said.includes("failed") ? "failed" : said.length && said.every((s) => s === "passed") ? "passed" : "not_tested";
  }
  const all = Object.values(by_check);
  const state: State = all.includes("failed") ? "failed" : all.every((s) => s === "passed") ? "passed" : "not_tested";
  for (const id of still) by_check[id] = "not_tested";
  return { state, by_check };
}

/** `required` is the decoded PaymentRequired of the 402 that was read, or nothing when none was. */
export function buyerFacts(results: { check: string; pass: boolean; status?: string }[], required?: unknown, manifestSha256?: string): BuyerFacts {
  const pr = (required && typeof required === "object" && !Array.isArray(required) ? required : {}) as Record<string, unknown>;
  return { reported_by: hosted ? "hosted" : "self_reported",
    offers: Array.isArray(pr.accepts) ? pr.accepts.map((a) => offerFact(a, pr.x402Version)) : "not_tested",
    ...(manifestSha256 && /^[0-9a-f]{64}$/.test(manifestSha256) ? { manifest_sha256: manifestSha256 } : {}),
    repeated_payment: stateOf(REPEATED, results), failed_call: stateOf(FAILED_CALL, results, NAMED_STILL) };
}
