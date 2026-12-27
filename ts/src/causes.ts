// XC-475: one cause, one line. A cache in front of a paywall is ONE fault, and it reddens a dozen checks: each of them asks the route again and gets the goods.
// Whoever mends the twelve lines one by one mends nothing. So the run asks the route once more WITHOUT a payment, after its first sale, and when that gets
// the goods it names this cause first. No verdict moves, and the exit code doesn't either.
import type { Double } from "./double.js";
import { fetchNoFollow } from "./nofollow.js";
import { routeInit, type Result, type RouteRequest, whyRouteRefused } from "./probe.js";
import type { OperatorPermission } from "./signer.js";
import { bareId } from "./upstream.js";

export interface Cause { check: string; cause: string; follows: string[] }
const id = (r: { check: string }) => bareId(r.check);

const FREE_AFTER_A_SALE = "after its first sale the route gives what it sells to a request WITHOUT a payment, which it had answered 402 before. That is what a cache in front of the "
  + "paywall does, or one in the shop that keeps the paid answer for everybody. Mend this first (R17 says how) and run again: the lines named here ask the same route again, and "
  + "are read against goods that nobody paid for. What is still red then has a cause of its own";

/** The known causes of this run's red lines, the first one first; empty when there is none. `sales`: how many payments the stand-in had settled before the run.
 *  Each failed check that asked after the sale gets `follows_from` into its detail; its verdict stays. */
export async function causesOf(url: string, results: Result[], double: Double, sales: number, opts: RouteRequest & OperatorPermission & { timeoutMs?: number } = {}): Promise<Cause[]> {
  const r0 = results.find((r) => id(r) === "R0"), before = (r0?.detail as { unpaid_status?: unknown } | null | undefined)?.unpaid_status;
  if (!r0?.pass || double.successes.length <= sales || (before !== undefined && before !== 402)) return [];
  if (whyRouteRefused(url, opts.method, opts.operatorPermission)) return [];   // another method than GET off loopback: not without the operator's word
  const again = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) }).catch(() => null);
  await again?.arrayBuffer().catch(() => null);
  if (!again || again.status < 200 || again.status >= 300) return [];
  const follow = results.filter((r) => r.status === "fail" && !["R0", "R17"].includes(id(r)));
  for (const r of follow) if (r.detail && typeof r.detail === "object" && !Array.isArray(r.detail)) (r.detail as Record<string, unknown>).follows_from = "R17";
  return [{ check: "R17", cause: FREE_AFTER_A_SALE, follows: follow.map(id) }];
}
