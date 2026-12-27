// The server-side checks that a library call alone reached before XC-393, for the command line: what each needs, and the calls. The
// grading is the library function's own. Used by cli.ts.
//
//   probe   R19, R21, R31, R40, R41, R43 to R49 with --extended (R31, R43 and R49 last of all, by probeLast); R29 with --executed; R11g with --body-cheap and --body-dear; R13 with --replica; R36, and R15 (deprecated), with
//           --error-route, --redirect-route or --throws-route; R22 with --status-route; R25 with --fault-hook; R11h with --item-*; R42 with --orders-url; R52 with --behind; R54 with --effects-url
//           R53 with --chain-env, and --proof-header beside it; R51 with --waits-for-blocks beside --chain-env
//   upto    U1 to U4, R55; batch: B1 to B4; both behind the scheme double
//   siwx    W1 to W3; mcp --paid: X2 and X4, and X3 with --arguments-nothing; mcp --pays: X6; a2a: G1; discovery: D1
//
// `probe` runs none of these without its flag, and says nothing of them then. (R37 needs no flag and no second route: own-terms.ts. A run
// with one price names R11 in `skipped`, since XC-453.) With one
// of the flags, the checks whose input is missing are named in `skipped`, beside the results: they are no results and fail nothing.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { probeAfterSale } from "./after-sale.js";
import { probeAgainElsewhere } from "./again-elsewhere.js";
import { probeBehind } from "./behind.js";
import { BLOCKS_MAX, BLOCKS_MIN, probeBlockDepth } from "./block-depth.js";
import type { ChainDouble } from "./chain-double.js";
import { parseProof, probeChainProof } from "./chain-proof.js";
import type { Double } from "./double.js";
import { probeBodyBinding } from "./body-binding.js";
import { probeReplicas } from "./concurrency.js";
import { probeDelivery } from "./delivery.js";
import { probeDuplicateHeaders } from "./duplicate-headers.js";
import { probeFlows } from "./flow.js";
import { fetchNoFollow } from "./nofollow.js";
import { isLoopback } from "./pace.js";
import { probePreempt } from "./preempt.js";
import { tagMethod, type Result, type RouteRequest } from "./probe.js";
import type { RedeemItem } from "./schemes.js";
import { probeItemBinding, probeRefusedEffects, probeRefusedPaymentOrders } from "./seller-told.js";
import { requestsOf } from "./request-lines.js";
import { probeRepeatedHeader } from "./repeated-header.js";
import { probeShutOut, withShutOut } from "./shut-out.js";
import { probeStillSells } from "./still-sells.js";
import { probeToldPlainly } from "./told-plainly.js";
import { probeSettleFault } from "./settle-fault.js";
import { probeStatus, type StatusRoutes } from "./status.js";
import { probeUnpaidExecution } from "./unpaid-execution.js";

/** R11 where the seller says that there is no second route (XC-486). */
export const ONE_ROUTE: Result = { check: "R11 a payment for one route buys no other", pass: false, status: "not_applicable", detail: {
  reason: "the seller says that this server sells one route alone (--one-route), so there is no second price that a payment could be carried to",
  rests_on: "the seller's word (--one-route)" } };

/** What a check needs beyond its command's own arguments, as --list-checks and `skipped` say it. */
export const NEEDS: Record<string, string> = {
  R11: "--cheap URL and --expensive URL: two paid routes of the same server at different prices (R11, R11a and R11b); or --one-route, your word that the server sells one route alone",
  R19: "--extended",
  R21: "--extended",
  R31: "--extended",
  R40: "--extended",
  R41: "--extended; --executed URL beside it tells a stored answer from a handler that ran again, and --payments-between N sends the first payment again after N others",
  R43: "--extended",
  R44: "--extended; --private-goods beside it is your word that the goods are the buyer's own, and one stranger more is tried; of a paid tool: mcp --paid --private-goods",
  R45: "--extended",
  R46: "--extended",
  R47: "--extended",
  R48: "--extended",
  R49: "--extended",
  R50: "--goods-from N: your word from which byte on a streamed answer is goods, as the number of bytes before them",
  R29: "--executed URL: an address of yours that answers how often the paid handler has run, as one number",
  R11g: "--body-cheap FILE and --body-dear FILE: two request bodies with two prices for the same route",
  R13: "--replica URL: the same paid route on a second replica of your server",
  R15: "--error-route, --redirect-route or --throws-route URL: a paid route whose handler answers 5xx, redirects or throws",
  R36: "--error-route or --throws-route URL: a paid route whose handler answers 5xx or throws; --location-is-the-goods beside --redirect-route is your word that the Location is what you sell",
  R22: "--status-route 201=URL: a paid route, after the 2xx status its handler sets",
  R25: "--fault-hook URL: an address of yours that makes the server's next step after a settlement fail",
  B2: "--redeem \"<command>\": one redemption run of your server",
  B3: "--redeem \"<command>\": one redemption run of your server",
  B4: "--redeem \"<command>\": one redemption run of your server",
  R11h: "--item-cheap URL, --item-cheap-body FILE, --item-dear URL and --item-dear-body FILE: two items of one POST route, each named in its address and in its body",
  R11i: "--by-query URL,URL or --by-method URL: two prices on one path, by its query or by its method, where both answers declare sign-in-with-x",
  R42: "--orders-url URL and --orders-paid-says TEXT: where your orders can be read, and the words by which a paid one is known there",
  R52: "--behind URL: the shop's own address behind the proxy that --resource names, for the same route",
  R51: "--waits-for-blocks N beside --chain-env NAME: how many blocks your server waits for before it serves a transfer that it reads on the chain, the transfer's own block as the first",
  R53: "--chain-env NAME, with --start: the variable your server reads its node's address from; and --proof-header \"NAME: FORM\" where a buyer hands in the name of a transaction",
  R54: "--effects-url URL: an address of yours that answers how many effects of paid work there were (letters, jobs, shipments), as one number; --effects-taken-back beside it is your word that one of refused work is taken back",
  X3: "--paid and --arguments-nothing JSON: arguments for which your tool has no answer",
  X2: "--paid: behind the facilitator double, on loopback alone",
  X4: "--paid: behind the facilitator double, on loopback alone",
  C25: "--second-address-env NAME: the variable that your client reads its second address from",
  C26: "--trust-env NAME and --trust-answer FILE: the variable that holds the address of the service your client asks about a seller, and what it answers when all is well",
  X5: "--mcp: your client buys a paid MCP tool, and X5 alone is run",
  X6: "--pays, and {seller} in --arguments: the MCP server of your own wallet, on loopback alone, with a test key that holds nothing",
};
export const PROBE_FLAGS = ["extended", "executed", "body-cheap", "body-dear", "replica", "error-route", "redirect-route", "throws-route",
  "status-route", "fault-hook", "item-cheap", "item-cheap-body", "item-dear", "item-dear-body", "item-dear-says", "orders-url", "orders-paid-says", "behind", "effects-url", "chain-env", "proof-header", "waits-for-blocks"] as const;
const ITEM = ["item-cheap", "item-cheap-body", "item-dear", "item-dear-body"] as const;
const PROBE_CHECKS = ["R19", "R21", "R31", "R40", "R41", "R43", "R44", "R45", "R46", "R47", "R48", "R49", "R29", "R11g", "R13", "R15", "R36", "R22", "R25", "R11h", "R42", "R51", "R52", "R53", "R54"];
type Options = Record<string, string>;
export interface Skipped { id: string; needs: string }

const statusRoutes = (o: Options): StatusRoutes => Object.fromEntries((o["status-route"] ?? "").split("\n").filter(Boolean).map((v) => {
  const at = v.indexOf("=");
  return [v.slice(at + 1), { url: v.slice(at + 1), status: Number(v.slice(0, at)) }];
}));

/** Why the flags cannot run; null when they can. Read before anything is started or sent. */
export function routeProblem(o: Options): string | null {
  if (!PROBE_FLAGS.some((f) => o[f] !== undefined)) return null;
  if (!o.resource) return `--${PROBE_FLAGS.find((f) => o[f] !== undefined)} needs --resource`;
  if ((o["body-cheap"] === undefined) !== (o["body-dear"] === undefined)) return "--body-cheap and --body-dear go together";
  if ([...ITEM, "item-dear-says"].some((f) => o[f] !== undefined) && !ITEM.every((f) => o[f] !== undefined)) return `${ITEM.map((f) => `--${f}`).join(", ")} go together`;
  if ((o["orders-url"] === undefined) !== (o["orders-paid-says"] === undefined)) return "--orders-url and --orders-paid-says go together";
  if (o["waits-for-blocks"] !== undefined) {
    if (o["chain-env"] === undefined) return "--waits-for-blocks goes with --chain-env: the blocks are those of the chain of this run";
    if (!/^[1-9]\d{0,3}$/.test(o["waits-for-blocks"]) || Number(o["waits-for-blocks"]) < BLOCKS_MIN || Number(o["waits-for-blocks"]) > BLOCKS_MAX) {
      return `--waits-for-blocks takes a whole number from ${BLOCKS_MIN} to ${BLOCKS_MAX}: the block that the transfer stands in is the first`;
    }
  }
  if (o["proof-header"] !== undefined) {
    if (o["chain-env"] === undefined) return "--proof-header goes with --chain-env: the transaction it names stands on the chain of this run";
    const proof = parseProof(o["proof-header"]);
    if (typeof proof === "string") return proof;
  }
  for (const f of ["body-cheap", "body-dear", "item-cheap-body", "item-dear-body"].filter((k) => o[k] !== undefined)) {
    try { readFileSync(o[f], "utf8"); } catch (e) { return `--${f}: ${o[f]} cannot be read (${(e as NodeJS.ErrnoException).code ?? "error"})`; }
  }
  if (o.behind !== undefined && URL.canParse(o.behind) && URL.canParse(o.resource) && new URL(o.behind).href === new URL(o.resource).href) {
    return "--behind takes the address of the shop itself, and not the one of --resource, which is the proxy's";
  }
  for (const v of (o["status-route"] ?? "").split("\n").filter(Boolean)) {
    if (!/^2\d\d=https?:\/\/./.test(v)) return `--status-route takes a 2xx status and a URL, e.g. 201=http://127.0.0.1:4020/order, not ${v}`;
  }
  const urls = [...["executed", "replica", "error-route", "redirect-route", "throws-route", "fault-hook", "item-cheap", "item-dear", "orders-url", "behind", "effects-url"].filter((f) => o[f] !== undefined)
    .map((f) => [f, o[f]]), ...Object.keys(statusRoutes(o)).map((u) => ["status-route", u])];
  for (const [flag, url] of urls) {
    if (!URL.canParse(url) || !/^https?:$/.test(new URL(url).protocol)) return `--${flag} takes an http or https URL`;
    if (isLoopback(url)) continue;
    if (flag === "fault-hook") return `--fault-hook is asked on loopback alone: ${url}`;
    if (!(o["operator-permission"] ?? "").trim()) {
      return `--${flag} off loopback needs --operator-permission REF (the operator's written permission): ${url}`;
    }
  }
  return null;
}

async function count(url: string, timeoutMs: number): Promise<number> {
  const r = await fetchNoFollow(url, { signal: AbortSignal.timeout(timeoutMs) });
  const n = (await r.text()).trim();
  if (r.status !== 200 || !/^\d{1,15}$/.test(n)) throw new Error(`--executed: ${url} did not answer 200 with one number`);
  return Number(n);
}

/** The checks the flags ask for, one after the other, and the ones whose input is missing. `route` is how the route of --resource is
 *  asked (--method, --body): R11g has bodies of its own, and R15 and R22 have routes of their own, so those three keep their way (XC-434). */
export async function probeRoutes(o: Options, double: Double, net: { network?: string; operatorPermission?: string; paysForATime?: boolean },
    timeoutMs = 15_000, route: RouteRequest = {}, chain?: ChainDouble): Promise<{ results: Result[]; skipped?: Skipped[] }> {
  if (!PROBE_FLAGS.some((f) => o[f] !== undefined)) return { results: [] };
  const url = o.resource, opts = { ...net, timeoutMs }, asked = { ...opts, ...route };
  const executed = o.executed === undefined ? undefined : () => count(o.executed, timeoutMs);
  const results: Result[] = [];
  const ran = new Set<string>();
  const add = async (ids: string[], run: () => Promise<Result[]>) => { requestsOf(...ids); results.push(...await run()); requestsOf(); ids.forEach((i) => ran.add(i)); };
  if (o.extended) {
    await add(["R19"], () => probeFlows(url, double, { ...asked, executed }));
    await add(["R21"], () => probePreempt(url, double, asked));
    await add(["R40", "R41"], () => probeAgainElsewhere(url, double, { ...asked, executed, paymentsBetween: o["payments-between"] === undefined ? undefined : Number(o["payments-between"]) }).then((r) => tagMethod(r, route)));
    await add(["R44", "R45"], () => probeAfterSale(url, double, { ...asked, executed, goodsArePrivate: o["private-goods"] !== undefined }).then((r) => tagMethod(r, route)));
    await add(["R46", "R47", "R48"], () => probeToldPlainly(url, double, asked));
  }
  if (executed) await add(["R29"], () => probeUnpaidExecution(url, { ...asked, executed }).then((r) => tagMethod(r, route)));
  if (o["body-cheap"] !== undefined) {
    await add(["R11g"], () => probeBodyBinding(url, double, { ...opts, cheapBody: readFileSync(o["body-cheap"], "utf8"),
      expensiveBody: readFileSync(o["body-dear"], "utf8") }));
  }
  if (o.replica !== undefined) await add(["R13"], () => probeReplicas(url, o.replica, double, { ...net, ...route }));
  const failing = { error: o["error-route"], redirect: o["redirect-route"], throws: o["throws-route"] };
  if (Object.values(failing).some((u) => u !== undefined)) await add(["R15", "R36"], () => probeDelivery(failing, double, { ...opts, locationIsTheGoods: o["location-is-the-goods"] !== undefined }));
  if (o["status-route"] !== undefined) await add(["R22"], () => probeStatus(statusRoutes(o), double, opts));
  if (o["fault-hook"] !== undefined) {
    await add(["R25"], () => probeSettleFault(url, double, { hook: o["fault-hook"], operatorPermission: net.operatorPermission, ...route }));
  }
  if (o["item-cheap"] !== undefined) {
    const named = (w: "cheap" | "dear") => ({ url: o[`item-${w}`], body: readFileSync(o[`item-${w}-body`], "utf8") });
    await add(["R11h"], () => probeItemBinding(named("cheap"), named("dear"), double, { ...opts, ...(o["item-dear-says"] === undefined ? {} : { dearSays: o["item-dear-says"] }) }));
  }
  if (o["orders-url"] !== undefined) await add(["R42"], () => probeRefusedPaymentOrders(url, double, { ...asked, orders: o["orders-url"], paidSays: o["orders-paid-says"] }));
  if (o.behind !== undefined) await add(["R52"], () => probeBehind(url, double, { ...asked, behind: o.behind }));
  if (chain) {   // these two write the chain themselves, transfer by transfer
    const onPaid = double.onPaid;
    double.onPaid = undefined;
    try {
      await add(["R53"], () => probeChainProof(url, double, chain, { ...asked, executed, proof: o["proof-header"] }).then((r) => tagMethod(r, route)));
      if (o["waits-for-blocks"] !== undefined) {
        await add(["R51"], () => probeBlockDepth(url, double, chain, { ...asked, executed, proof: o["proof-header"], blocks: Number(o["waits-for-blocks"]) }).then((r) => tagMethod(r, route)));
      }
    } finally { double.onPaid = onPaid; }
  }
  if (o["effects-url"] !== undefined) await add(["R54"], () => probeRefusedEffects(url, double, { ...asked, effects: o["effects-url"], takenBack: o["effects-taken-back"] !== undefined }));
  return { results, skipped: PROBE_CHECKS.filter((i) => !ran.has(i) && !(LAST.includes(i) && o.extended)).map((id) => ({ id, needs: NEEDS[id] })) };
}

/** The checks that send payment headers no server can read, or two at once. */
const LAST = ["R31", "R43", "R49"];
/** Those of --extended, the last thing a run sends: a server that sells nothing any more after such a header makes no other line red, and R49 says so. Its sound
 *  payment goes before the first of these headers and before R31 and R43, and the next one after them all. */
export async function probeLast(url: string, double: Double, net: { network?: string; operatorPermission?: string }, timeoutMs = 15_000, route: RouteRequest = {}): Promise<Result[]> {
  const asked = { ...net, timeoutMs, ...route }, out: Result[] = [];
  let sent = false;
  const others = async () => {
    sent = true;
    requestsOf("R31");
    out.push(...tagMethod(await probeDuplicateHeaders(url, double, asked), route));
    requestsOf("R43");
    out.push(...await probeRepeatedHeader(url, double, asked));
    requestsOf("R49");
  };
  requestsOf("R49");
  const last = await probeStillSells(url, double, { ...asked, between: others });
  if (!sent) await others();   // R49 had nothing to compare with; the two are graded all the same
  // its other questions, once the malformed headers have cost nobody anything: payments whose signature is false
  if (last[0].status === "pass") { requestsOf("R49"); last[0] = withShutOut(last[0], await probeShutOut(url, double, asked)); }
  requestsOf();
  return [...out, ...last];
}

/** `batch --redeem`: runs the command once and reads its last line on stdout, [{"channelId": "...", "ok": true}, ...]. */
export function redeemWith(command: string, env: NodeJS.ProcessEnv, timeoutMs: number): () => Promise<RedeemItem[]> {
  return () => new Promise((resolve, reject) => {
    const child = spawn(command, { shell: true, detached: true, stdio: ["ignore", "pipe", "inherit"], env });
    let out = "", over = false;
    const end = (f: () => void) => {
      if (over) return;
      over = true;
      clearTimeout(timer);
      if (child.pid) { try { process.kill(-child.pid, "SIGKILL"); } catch { /* the group is gone */ } }
      f();
    };
    const timer = setTimeout(() => end(() => reject(new Error(`--redeem ran past ${timeoutMs} ms and was ended`))), timeoutMs);
    child.stdout.on("data", (d) => {
      out += d;
      if (out.length > 1_000_000) end(() => reject(new Error("--redeem wrote more than 1 MB on stdout")));
    });
    child.on("error", (e) => end(() => reject(new Error(`--redeem could not be started: ${e.message}`))));
    child.on("close", (code) => end(() => {
      let items: unknown = null;
      try { items = JSON.parse(out.split(/\r?\n/).filter((l) => l.trim()).pop() ?? ""); } catch { /* said below */ }
      if (code !== 0) reject(new Error(`--redeem ended with ${code}`));
      else if (!Array.isArray(items) || !items.every((i) => typeof i?.channelId === "string" && typeof i?.ok === "boolean")) {
        reject(new Error('--redeem: its last line on stdout is not [{"channelId": "...", "ok": true}, ...]'));
      } else resolve(items as RedeemItem[]);
    }));
  });
}
