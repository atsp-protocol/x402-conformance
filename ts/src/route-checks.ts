// The server-side checks that a library call alone reached before XC-393, for the command line: what each needs, and the calls. The
// grading is the library function's own. Used by cli.ts.
//
//   probe   R19, R21 and R31 with --extended; R29 with --executed; R11g with --body-cheap and --body-dear; R13 with --replica; R15 with
//           --error-route, --redirect-route or --throws-route; R22 with --status-route; R25 with --fault-hook
//   upto    U1 to U3; batch: B1 to B3; both behind the scheme double
//   siwx    W1 to W3; mcp --paid: X2; a2a: G1; discovery: D1
//
// `probe` runs none of these without its flag, and says nothing of them then: a run that somebody has in CI does not change. With one
// of the flags, the checks whose input is missing are named in `skipped`, beside the results: they are no results and fail nothing.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import type { Double } from "./double.js";
import { probeBodyBinding } from "./body-binding.js";
import { probeReplicas } from "./concurrency.js";
import { probeDelivery } from "./delivery.js";
import { probeDuplicateHeaders } from "./duplicate-headers.js";
import { probeFlows } from "./flow.js";
import { fetchNoFollow } from "./nofollow.js";
import { isLoopback } from "./pace.js";
import { probePreempt } from "./preempt.js";
import type { Result } from "./probe.js";
import type { RedeemItem } from "./schemes.js";
import { probeSettleFault } from "./settle-fault.js";
import { probeStatus, type StatusRoutes } from "./status.js";
import { probeUnpaidExecution } from "./unpaid-execution.js";

/** What a check needs beyond its command's own arguments, as --list-checks and `skipped` say it. */
export const NEEDS: Record<string, string> = {
  R19: "--extended",
  R21: "--extended",
  R31: "--extended",
  R29: "--executed URL: an address of yours that answers how often the paid handler has run, as one number",
  R11g: "--body-cheap FILE and --body-dear FILE: two request bodies with two prices for the same route",
  R13: "--replica URL: the same paid route on a second replica of your server",
  R15: "--error-route, --redirect-route or --throws-route URL: a paid route whose handler answers 5xx, redirects or throws",
  R22: "--status-route 201=URL: a paid route, after the 2xx status its handler sets",
  R25: "--fault-hook URL: an address of yours that makes the server's next step after a settlement fail",
  B2: "--redeem \"<command>\": one redemption run of your server",
  B3: "--redeem \"<command>\": one redemption run of your server",
  X2: "--paid: behind the facilitator double, on loopback alone",
};
export const PROBE_FLAGS = ["extended", "executed", "body-cheap", "body-dear", "replica", "error-route", "redirect-route", "throws-route",
  "status-route", "fault-hook"] as const;
const PROBE_CHECKS = ["R19", "R21", "R31", "R29", "R11g", "R13", "R15", "R22", "R25"];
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
  for (const f of ["body-cheap", "body-dear"].filter((k) => o[k] !== undefined)) {
    try { readFileSync(o[f], "utf8"); } catch (e) { return `--${f}: ${o[f]} cannot be read (${(e as NodeJS.ErrnoException).code ?? "error"})`; }
  }
  for (const v of (o["status-route"] ?? "").split("\n").filter(Boolean)) {
    if (!/^2\d\d=https?:\/\/./.test(v)) return `--status-route takes a 2xx status and a URL, e.g. 201=http://127.0.0.1:4020/order, not ${v}`;
  }
  const urls = [...["executed", "replica", "error-route", "redirect-route", "throws-route", "fault-hook"].filter((f) => o[f] !== undefined)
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

/** The checks the flags ask for, one after the other, and the ones whose input is missing. */
export async function probeRoutes(o: Options, double: Double, net: { network?: string; operatorPermission?: string },
    timeoutMs = 15_000): Promise<{ results: Result[]; skipped?: Skipped[] }> {
  if (!PROBE_FLAGS.some((f) => o[f] !== undefined)) return { results: [] };
  const url = o.resource, opts = { ...net, timeoutMs };
  const executed = o.executed === undefined ? undefined : () => count(o.executed, timeoutMs);
  const results: Result[] = [];
  const ran = new Set<string>();
  const add = async (ids: string[], run: Promise<Result[]>) => { results.push(...await run); ids.forEach((i) => ran.add(i)); };
  if (o.extended) {
    await add(["R19"], probeFlows(url, double, { ...opts, executed }));
    await add(["R21"], probePreempt(url, double, opts));
    await add(["R31"], probeDuplicateHeaders(url, double, opts));
  }
  if (executed) await add(["R29"], probeUnpaidExecution(url, { ...opts, executed }));
  if (o["body-cheap"] !== undefined) {
    await add(["R11g"], probeBodyBinding(url, double, { ...opts, cheapBody: readFileSync(o["body-cheap"], "utf8"),
      expensiveBody: readFileSync(o["body-dear"], "utf8") }));
  }
  if (o.replica !== undefined) await add(["R13"], probeReplicas(url, o.replica, double, net));
  const failing = { error: o["error-route"], redirect: o["redirect-route"], throws: o["throws-route"] };
  if (Object.values(failing).some((u) => u !== undefined)) await add(["R15"], probeDelivery(failing, double, opts));
  if (o["status-route"] !== undefined) await add(["R22"], probeStatus(statusRoutes(o), double, opts));
  if (o["fault-hook"] !== undefined) {
    await add(["R25"], probeSettleFault(url, double, { hook: o["fault-hook"], operatorPermission: net.operatorPermission }));
  }
  return { results, skipped: PROBE_CHECKS.filter((i) => !ran.has(i)).map((id) => ({ id, needs: NEEDS[id] })) };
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
