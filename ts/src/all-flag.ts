// probe --all (XC-464): every check that fits a seller's shop in one flag, and the end of such a run, which names what it did not try.
// No check and no verdict is made here. It ends the server on purpose (R14), so it belongs to `probe` alone. Used by cli.ts.
import { CATALOG, checkId, retiredFor } from "./catalog.js";
import { NEEDS } from "./route-checks.js";
import { NOT_TESTED, PASS_IS_NOT_THE_END } from "./verdict.js";

type Options = Record<string, string>;
interface Said { check: string; pass: boolean; status?: string; detail?: unknown }

const PARTS = ["full", "retry", "browser", "extended"];
/** Whether this run can end the server and start it again: it started the server itself, or it was given both commands. */
const canRestart = (o: Options): boolean => !!(o.start || o["crash-kill"] || o["crash-restart"]);   // one of the two alone is told by --crash's own rule

/** Puts the flags that --all stands for into `o`; says why it can't be had, or null. Read before anything is started or sent. */
export function applyAll(o: Options): string | null {
  if (!o.all) return null;
  if (o.cmd !== "probe") return `--all goes with probe alone: it ends your server on purpose and starts it again, and ${o.cmd} never ends a server; nothing was sent`;
  if (!o.resource) return "--all needs --resource, the paid route of your server";
  for (const f of PARTS) o[f] = "1";
  if (canRestart(o)) o.crash = "1";
  return null;
}

/** The one line that a short run says on stderr, or null when --all would add nothing to it. */
export const moreFit = (o: Options): string | null => o.all || !o.resource || (PARTS.every((f) => o[f]) && (o.crash || !canRestart(o))) ? null
  : "x402conf-svm: more checks fit your shop than this run tried: add --all (with --start it ends your server on purpose and starts it again)";

/** What a check needs that this run was not given: the option that asks for it (or two, of which one is enough), and the words. */
const R11 = ["cheap", NEEDS.R11] as const, LIVE = ["", 'x402conf-svm live --url URL --start "<command>": what your 402 itself says, malformed payment headers and an unpaid HEAD. '
  + "One command more, and `resource` asks nothing beyond it"] as const;
const MORE: Readonly<Record<string, readonly [option: string, words: string]>> = {
  R11, R11a: R11, R11b: R11,
  R11c: ["by-method", "--by-method URL: a paid address with one price for GET and another for POST"],
  R11d: ["by-query", "--by-query URL,URL: two paid addresses that differ in the query alone, at two prices"],
  R11e: ["param", "--param URL: a paid route with {id} where the parameter goes; or --free URL: a free address of the same server"],
  R11f: ["siwx-cheap", "--siwx-cheap URL and --siwx-expensive URL: two paid routes at different prices that declare sign-in-with-x"],
  R11i: ["by-query by-method", NEEDS.R11i],
  R14: ["crash", '--start "<command>", or --crash-kill "<command>" and --crash-restart "<command>": this program has to end your server and start it again'],
  R16a: LIVE, R24: LIVE,
  R33: ["", "probeRefusedOrder of the package x402-conformance-svm: no command runs it, because it needs a route of yours that refuses an order after the payment was verified"],
};
/** A case of a check that ran: what it needs is a number that only the seller knows. */
const BETWEEN_CASE = "one case more of R41: --payments-between N, how many payments of others come within the time that one payment is good for";
function needs(id: string, o: Options): string | null {
  const [option, words] = MORE[id] ?? [/--([a-z-]+)/.exec(NEEDS[id] ?? "")?.[1], NEEDS[id]];
  return words === undefined || option?.split(" ").some((f) => o[f] !== undefined) ? null : words;
}

/** Why a check could not be graded, in the suite's words alone. A reason may quote what the server sent (where it redirects to, the
 *  name of a network): those two are said without it, and a result that gives no reason of ours is looked up in the report. */
function why(detail: unknown): string {
  const d = (typeof detail === "object" && detail !== null ? detail : {}) as Record<string, unknown>;
  if (d.redirect) return "the route answered with a redirect, and the probe follows none: give the address it leads to";
  const said = [d.reason, d.note].find((x) => typeof x === "string" && x) as string | undefined;
  if (said === undefined) return "no reason is given in a word: its result in the report says what was seen";
  const list = /^(the probes (?:pay and )?sign only on test networks of their own list); /.exec(said);
  return list ? `${list[1]}, and the offer's network is not on it, so nothing was signed` : said;
}

/** What `live` asks beside R16a and R24, a command of its own; the test holds the list against the command's own. */
export const OF_LIVE = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P11", "P12", "P13", "P15"];

const number = (id: string): number => Number(id.replace(/\D/g, ""));
const grouped = (rows: [id: string, words: string][]): string[] => {
  const by = new Map<string, string[]>();
  for (const [id, words] of rows.sort(([a], [b]) => number(a) - number(b) || (a < b ? -1 : 1))) by.set(words, [...(by.get(words) ?? []), id]);
  return [...by].map(([words, ids]) => `  - ${ids.join(", ")}: ${words}`);
};

/** The end of a run with --all: each check it left out with the option it needs, each it could not grade with the reason, and what no
 *  check asks. A deprecated check is in none of them. */
export function didNotTry(o: Options, results: readonly Said[], verdict: unknown): string {
  const status = (r: Said) => r.status ?? (r.pass ? "pass" : "fail");
  const open = results.filter((r) => ["unsupported", "not_applicable"].includes(status(r)) && retiredFor(checkId(r.check)) === null);
  const there = new Set(results.map((r) => checkId(r.check)));
  const paid = results.some((r) => checkId(r.check) === "R1" && status(r) === "pass");
  // with --one-route R11 is among the results, and its parts that need a second route have nothing more to say
  const single = o["one-route"] ? ["R11a", "R11b", "R11f"] : [];
  const missing = Object.keys(CATALOG).filter((id) => /^R\d/.test(id) && retiredFor(id) === null && !there.has(id) && !single.includes(id));
  const left = [...OF_LIVE.map((id) => [id, LIVE[1]] as const), ...missing.map((id) => [id, needs(id, o)] as const)];
  const lines = ["WHAT THIS RUN DID NOT TRY", "Left out, each with what it needs:", ...grouped(left.filter((l): l is [string, string] => l[1] !== null))];
  if (paid && !o["payments-between"] && !o["pays-for-a-time"]) lines.push(`  - ${BETWEEN_CASE}`);
  const notGraded = grouped([...open.map((r): [string, string] => [checkId(r.check), why(r.detail)]),
    ...left.filter((l) => l[1] === null).map(([id]): [string, string] => [id, paid ? "the run did not get to it"
      : "the run did not get to it, because the ordinary purchase did not pass: see R0 and R1"])]);
  if (notGraded.length) lines.push("Not graded, each with the reason:", ...notGraded);
  return [...lines, verdict === "pass" ? PASS_IS_NOT_THE_END : "No check here tried:", ...NOT_TESTED["resource-server"].map((t) => `  - ${t}`)].join("\n");
}

/** The footer of a run with --all: its list of what was not tried goes to the end, where didNotTry says it in full. */
export function withoutTheList(footer: string, notTested: readonly string[]): string {
  const said = new Set([PASS_IS_NOT_THE_END, ...notTested.map((t) => `  - ${t}`)]);
  return footer.split("\n").filter((l) => !said.has(l)).join("\n");
}
