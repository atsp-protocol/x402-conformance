// XC-447: what a report says in one word, so that a program needn't work it out. src/x402conf/verdict.py is its twin, word for word.
// Every text here is the suite's own: nothing of a server's answer gets into `id`, `fix`, `verdict`, `not_tested` or `exit_code_note`.
import { CATALOG } from "./catalog.js";
import { FIX_TEXTS } from "./fix-texts.js";
import { fixUrl } from "./fix-page.js";
import { bareId } from "./upstream.js";

const MONEY = "Whether real money moves: no check pays on a main network.";
export const NOT_TESTED: Readonly<Record<string, readonly string[]>> = {
  "resource-402": ["Whether a payment is taken, settled once and answered with what was bought: nothing was paid.",
    "Whether what is sold is worth its price, or is what its description says.", MONEY],
  "resource-server": ["How your own payment service behaves: the suite's stand-in took its place, and it knows a fixed list of faults.",
    "Your shop when its disk is full, or when its record of payments can't be written or read.",
    "Several open payments at one restart, two copies of your shop, or a long and heavy load.",
    "Whether what is sold is worth its price, or is what its description says.", MONEY],
  "facilitator-supported": ["Whether /verify and /settle refuse a bad payment: only /supported was asked.", MONEY],
  facilitator: ["A payment by ERC-7710: F23 is for a later form of this command.",
    "Your payment service on a real chain: a stand-in took the chain's place, and it knows one token on Base Sepolia and one on Solana devnet.",
    "Several payments at one moment, a long and heavy load, or a restart in the middle of a settlement.", MONEY],
  client: ["What your program does with the thing it bought.", "Sellers other than the suite's own.",
    "Whether a payment service would take what your program signed: the suite's stand-in reads no signature.", MONEY],
};
export const PASS_IS_NOT_THE_END = "A pass ends this list of checks and not your search: read your own payment code as well. No check here tried:";
export const EXIT_CODE_NOTE = "x402conf-svm ends with 1 on a failed check; a warning fails no run and ends with 0, unless --fail-on-warning is given; " +
  "read `verdict`, not the exit code alone";

export type Verdict = "pass" | "fail" | "not_graded";
export interface ReportWords { verdict: Verdict; complete: boolean; not_tested: string[]; exit_code_note: string }
interface Said { check?: string; status?: string; severity?: string }

/** `id` for every result, and `fix` for one that failed. */
export function saidOf(check: string, status: string): { id?: string; fix?: string } {
  const id = bareId(check);
  if (!Object.hasOwn(CATALOG, id)) return {};
  return { id, ...(status === "fail" && Object.hasOwn(FIX_TEXTS, id) ? { fix: `${FIX_TEXTS[id]} ${fixUrl(id)}` } : {}) };
}

const FAMILY: Readonly<Record<string, string>> = { "resource-server": "R", "resource-402": "P", "mcp-tool": "X", client: "C", "facilitator-supported": "S", facilitator: "SF" };

/** What a run of `mcp` did not test is a paid tool's own. */
export function notTestedOfATool(results: readonly Said[], paid: boolean): string[] {
  const asked = results.some((r) => (r.check ?? "").startsWith("X3"));
  return [...ungraded("mcp-tool", results),
    ...(paid && !asked ? ["Whether a call that your tool has no answer for is charged (X3): nothing was sent for it. The suite doesn't guess such arguments: "
      + "--arguments-nothing '<JSON>' names them."] : []),
    paid ? "Whether real money moves, or how your own payment service behaves: the tool was paid with test payments through the suite's stand-in alone."
      : "Whether a payment is taken, settled once and answered with what was bought: nothing was paid. On your own machine --paid tries it.",
    NOT_TESTED["resource-402"][1], MONEY];
}

/** The checks of this kind of run that this very run did not grade, by id: left out, or with nothing to grade them on. */
export function ungraded(kind: string, results: readonly Said[]): string[] {
  const family = Object.hasOwn(FAMILY, kind) ? FAMILY[kind] : undefined;
  const seen = new Set(results.filter((r) => ["pass", "fail", "not_applicable"].includes(r.status ?? "")).map((r) => bareId(r.check ?? "")));
  const number = (i: string) => Number(i.replace(/\D/g, "") || 0);
  const left = Object.entries(CATALOG).filter(([i, e]) => family !== undefined && family.includes(i[0]) && !("deprecated" in e) && !seen.has(i)).map(([i]) => i)
    .sort((a, b) => number(a) - number(b) || (a < b ? -1 : a > b ? 1 : 0));
  return left.length ? [`${left.length} checks of this kind, which this run did not grade: ${left.join(", ")}.`] : [];
}

/** `untold`: the checks this run could not ask because nobody named what they need. Silence is no evidence, so it is not complete (XC-486). */
export function reportWords(kind: string, results: readonly Said[], error?: string, untold: readonly string[] = []): ReportWords {
  const failed = results.some((r) => r.status === "fail" && r.severity !== "warning");
  return {
    verdict: failed ? "fail" : error || !results.some((r) => r.status === "pass") ? "not_graded" : "pass",
    complete: !error && !untold.length && results.length > 0 && results.every((r) => ["pass", "fail", "not_applicable"].includes(r.status ?? "")),
    not_tested: [...ungraded(kind, results), ...(Object.hasOwn(NOT_TESTED, kind) ? NOT_TESTED[kind] : [MONEY])], exit_code_note: EXIT_CODE_NOTE,
  };
}
