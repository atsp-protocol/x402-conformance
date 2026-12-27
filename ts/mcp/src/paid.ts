// The hosted surface's paid tier (XC-281): one paid MCP tool, x402_full_run (the Full External Assessment), sold through x402 itself over MCP
// (specs/transports-v2/mcp.md), on testnets only: Base Sepolia or Solana devnet, nothing else. It is settled by a public
// testnet facilitator fixed at start by the operator (the x402.org testnet facilitator), used without credentials.
// The tool's pay-to addresses receive only testnet tokens. The suite itself still never pays with real money: here the endpoint
// is the one being paid.
//
// Nothing here holds a key. The operator sets, in the environment of the hosted process:
//   X402_PAID_FACILITATOR   https URL of the testnet facilitator, e.g. https://x402.org/facilitator
//   X402_PAID_NETWORKS      comma list, each one of PAID_NETWORKS (default: both)
//   X402_PAID_PAY_TO_EVM    the operator's Base Sepolia address (needed when eip155:84532 is offered)
//   X402_PAID_PAY_TO_SVM    the operator's Solana devnet address (needed when Solana devnet is offered)
//   X402_PAID_AMOUNT        the price of one assessment, in USDC atomic units (6 decimals)
//   X402_PAID_PUBLIC_BASE   the hosted surface's public https URL: the paid HTTP route's resource URL is built from
//                           it, never from a request's Host header
//   X402_FREE_RUN_RECORD    where XC-97's free-run record is published; defaults to the project site's
//                           matrix/rows.json. A run whose target belongs to a project inside its six-month free-run
//                           window (program_start..program_end in that record) is free; outside it the gate applies
//                           (the owner, 19 Dec 2026: 'the same as the main offering').
// The same assessment is sold two ways behind one gate: the MCP tool x402_full_run, and GET /full-run?url=... over x402's
// HTTP transport (402 with PAYMENT-REQUIRED, PAYMENT-SIGNATURE, PAYMENT-RESPONSE), whose 402 carries extensions.bazaar.
// With X402_PAID_FACILITATOR unset there is no paid tier and the free tools answer exactly as before. With it set and
// anything else missing or outside the allowlist, the process refuses to start.
import type { IncomingMessage, ServerResponse } from "node:http";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { declareDiscoveryExtension } from "@x402/extensions/bazaar";
import { x402ResourceServer } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { z } from "zod";
import { CODE_HEADER, CODE_META, FACILITATOR_TIMEOUT_MS, FIELDS_META, Payments, WatchedFacilitator, callerGone, pay, redeem, unexpected,
  type End, type Limits, type PaidCall } from "./charge.js";
import { admissionFromEnv, type Admission } from "./admission.js";
import { payShared, redeemShared, SharedPayments } from "./shared-payments.js";
import { BusyError, queueFromEnv, targetHost, type RunQueue } from "./queue.js";
import { BUSY, REFUSAL_META, facts, refusal, sendRefusal } from "./refusal.js";
import { GATED, R24_LABEL, fetchPermission, notAllowed, type Permission } from "./permission.js";
import { QUOTED } from "./tools.js";
import {
  checkDiscovery, checkPaymentRequired, D1, explain, funnelFooter, makeReport, probeMalformedHeader, probeUnpaidHead,
  R16A, type Result, type Via,
} from "x402-conformance-svm";

export const BASE_SEPOLIA = "eip155:84532";
export const SOLANA_DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
/** The only networks the paid tier accepts. Every other id, mainnets first of all, is refused. */
export const PAID_NETWORKS: readonly string[] = [BASE_SEPOLIA, SOLANA_DEVNET];
/** Circle's USDC on each testnet: the asset a full run is priced in. */
const USDC: Record<string, { asset: string; extra?: Record<string, string> }> = {
  [BASE_SEPOLIA]: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2" } },
  [SOLANA_DEVNET]: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU" },
};
export const PAID_TOOL = "x402_full_run";
/** The checks the paid run can grade, by what it needs for them (XC-365): one unpaid GET, a permission record from the
 * target's origin, a facilitator. The run takes its steps from this list and the sentence below is built from it; a
 * test holds the first entry to what the GET of the free check returns. P14 is not here: it grades a declared request
 * that is no GET, and this run sends none. */
export const ASSESSES = {
  get: "P1 P2 P3 P4 P5 P6 P7 P11 P12 P13 P15",
  permission: "R16a R24",
  facilitator: "D1",
} as const;

/** Check ids as a reader wants them: "P1-P7, P11-P13 and P15". Three or more in a row become a range. */
export function spelled(ids: string): string {
  const parts: string[] = [];
  const list = ids.split(" ");
  for (let i = 0; i < list.length;) {
    const [, family, n] = /^([A-Z]+)(\d+)$/.exec(list[i]) ?? [];
    let j = i + 1;
    while (family && j < list.length && list[j] === `${family}${Number(n) + j - i}`) j++;
    if (j - i > 2) parts.push(`${list[i]}-${list[j - 1]}`); else parts.push(...list.slice(i, j));
    i = j;
  }
  return parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
}

/** What the paid run is, in the words every 402 and the hosted x402 manifest use (XC-320): never "all checks". */
export const ASSESSMENT = `x402 Full External Assessment of one URL, read-only: ${spelled(ASSESSES.get)}; ` +
  `${spelled(ASSESSES.permission)} with a permission record from its origin; ` +
  `${spelled(ASSESSES.facilitator)} with a facilitator that serves one. Local or self-hosted runs cover the rest.`;

export interface PaidConfig {
  facilitator: string;
  networks: string[];
  payTo: Record<string, string>;
  amount: string;
  publicBase: string;
  freeRunRecord: string;
}

/** XC-97's free-run record as the project site publishes it. */
export const FREE_RUN_RECORD = "https://atsp-protocol.github.io/x402-conformance/matrix/rows.json";

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

/** The paid tier's settings from the environment; null when X402_PAID_FACILITATOR is unset (no paid tier). Throws on
 * anything else that is missing, malformed or outside the testnet allowlist: a misconfigured tier never starts. */
/** https, or plain http on this machine only (the tests), never across a network; no credentials. */
function httpsUrl(name: string, value: string): string {
  let u: URL;
  try { u = new URL(value); } catch { throw new Error(`${name} is not a URL`); }
  if (!(u.protocol === "https:" || (u.protocol === "http:" && LOOPBACK.has(u.hostname)))) {
    throw new Error(`${name} must be an https URL`);
  }
  if (u.username || u.password) throw new Error(`${name} must not carry credentials`);
  return value;
}

export function paidConfigFromEnv(env: Record<string, string | undefined>): PaidConfig | null {
  const facilitator = (env.X402_PAID_FACILITATOR ?? "").trim().replace(/\/+$/, "");
  if (!facilitator) return null;
  httpsUrl("X402_PAID_FACILITATOR", facilitator);
  const publicBase = httpsUrl("X402_PAID_PUBLIC_BASE", (env.X402_PAID_PUBLIC_BASE ?? "").trim().replace(/\/+$/, ""));
  const networks = (env.X402_PAID_NETWORKS ?? PAID_NETWORKS.join(",")).split(",").map((s) => s.trim()).filter(Boolean);
  if (!networks.length) throw new Error("X402_PAID_NETWORKS names no network");
  for (const n of networks) {
    if (!PAID_NETWORKS.includes(n)) {
      throw new Error(`refused network ${n}: the paid tier accepts only ${PAID_NETWORKS.join(" and ")} (testnets)`);
    }
  }
  const payTo: Record<string, string> = {};
  for (const n of networks) {
    const v = (n === BASE_SEPOLIA ? env.X402_PAID_PAY_TO_EVM : env.X402_PAID_PAY_TO_SVM)?.trim() ?? "";
    const ok = n === BASE_SEPOLIA ? /^0x[0-9a-fA-F]{40}$/.test(v) : /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(v);
    if (!ok) throw new Error(`${n === BASE_SEPOLIA ? "X402_PAID_PAY_TO_EVM" : "X402_PAID_PAY_TO_SVM"} is missing or not an address`);
    payTo[n] = v;
  }
  const amount = (env.X402_PAID_AMOUNT ?? "").trim();
  if (!/^[1-9][0-9]{0,17}$/.test(amount)) throw new Error("X402_PAID_AMOUNT must be a positive whole number of atomic units");
  const freeRunRecord = httpsUrl("X402_FREE_RUN_RECORD", (env.X402_FREE_RUN_RECORD ?? FREE_RUN_RECORD).trim());
  return { facilitator, networks, payTo, amount, publicBase, freeRunRecord };
}

export interface PaidTier {
  config: PaidConfig;
  /** The facilitator's origin: the one host the hosted outbound guard lets through without its public-address check,
   * because the operator fixed it at start; a caller never chooses it. */
  facilitatorOrigin: string;
  server: x402ResourceServer;
  requirements: any[];
  /** The origins fixed at start that the outbound guard lets through: the facilitator and the free-run record. */
  trustedOrigins: string[];
  /** The paid HTTP route's resource and its bazaar discovery extension (P9 grades it). */
  httpResource: { url: string; description: string; mimeType: string };
  extensions: Record<string, unknown>;
  /** What is held of the payments this process has seen, in memory only (XC-405). */
  payments: Payments;
}

/** The paid route's bazaar discovery extension. Its example input is a real URL: the route's own address, since a full
 * run of the paid route itself is a meaningful run (P9 validates the example against the schema). */
function discovery(publicBase: string): Record<string, unknown> {
  return declareDiscoveryExtension({
    method: "GET",
    input: { url: `${publicBase}/full-run` },
    inputSchema: { type: "object", properties: {
      url: { type: "string", description: "The paid URL to assess" },
      facilitator: { type: "string", description: "A facilitator base URL, to check its discovery endpoints" },
      operator_permission: { type: "string", description: "Ignored by the hosted service: R16a, R24 and D1 run only when the target origin serves a permission record at /.well-known/x402-conformance-permission.json" },
    }, required: ["url"] },
    output: { example: { schema: "x402-conformance.report/1" } },
  } as any) as Record<string, unknown>;
}

/** Ready the tier: the facilitator's /supported is read once and the offer is built once, at start. */
export async function createPaidTier(config: PaidConfig, limits: Partial<Limits> & { facilitatorTimeoutMs?: number } = {}): Promise<PaidTier> {
  const { facilitatorTimeoutMs = FACILITATOR_TIMEOUT_MS, ...clock } = limits;
  const server = new x402ResourceServer(new WatchedFacilitator({ url: config.facilitator, timeoutMs: facilitatorTimeoutMs }));
  for (const n of config.networks) {
    server.register(n as `${string}:${string}`, n === BASE_SEPOLIA ? new ExactEvmScheme() : new ExactSvmScheme());
  }
  await server.initialize();
  const requirements: any[] = [];
  for (const n of config.networks) {
    const built = await server.buildPaymentRequirements({ scheme: "exact", network: n as `${string}:${string}`,
      payTo: config.payTo[n], price: { asset: USDC[n].asset, amount: config.amount, ...(USDC[n].extra ? { extra: USDC[n].extra } : {}) } } as any);
    requirements.push(...(Array.isArray(built) ? built : [built]));
  }
  for (const r of requirements) {
    if (!PAID_NETWORKS.includes(r.network)) throw new Error(`refused network ${r.network} in the built offer`);
  }
  return { config, facilitatorOrigin: new URL(config.facilitator).origin, server, requirements,
    trustedOrigins: [new URL(config.facilitator).origin, new URL(config.freeRunRecord).origin],
    httpResource: { url: `${config.publicBase}/full-run`, description: ASSESSMENT,
      mimeType: "application/json" }, extensions: discovery(config.publicBase), payments: new Payments(clock) };
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
/** A real calendar date in YYYY-MM-DD: 2099-13-45 matches the pattern but is no date, and frees nothing. */
const isDay = (s: unknown): s is string =>
  typeof s === "string" && DAY.test(s) && !Number.isNaN(Date.parse(`${s}T00:00:00Z`))
  && new Date(`${s}T00:00:00Z`).toISOString().slice(0, 10) === s;
let recordCache: { url: string; at: number; rows: any[] } | null = null;

/** The rows of the published free-run record, read at most every five minutes. Null when it cannot be read. */
async function freeRunRows(record: string, now: number): Promise<any[] | null> {
  if (recordCache && recordCache.url === record && now - recordCache.at < 300_000) return recordCache.rows;
  try {
    const r = await fetch(record, { headers: { accept: "application/json" }, redirect: "manual",
      signal: AbortSignal.timeout(10_000) });
    if (!r.ok) return null;
    const doc: any = await r.json();
    const rows = Array.isArray(doc) ? doc : Array.isArray(doc?.rows) ? doc.rows : null;
    if (!rows) return null;
    recordCache = { url: record, at: now, rows };
    return rows;
  } catch { return null; }
}

/** Tests only: forget the cached record. */
export function clearFreeRunCache(): void { recordCache = null; }

const originOf = (u: unknown) => { try { return typeof u === "string" ? new URL(u).origin : null; } catch { return null; } };

/** The project whose free-run window covers a run on `target` today, or null. The project is the row whose
 * testnet_endpoint or site has the target's origin: the target decides, never anything the caller asserts, and the
 * window is the record's program_start..program_end (UTC dates, both ends included). An unreadable record frees
 * nothing. */
export async function freeRunProject(target: string, record: string, now = Date.now()): Promise<string | null> {
  const origin = originOf(target);
  if (!origin) return null;
  const rows = await freeRunRows(record, now);
  if (!rows) return null;
  const today = new Date(now).toISOString().slice(0, 10);
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    if (originOf(row.testnet_endpoint) !== origin && originOf(row.site) !== origin) continue;
    const end = row.program_end, start = row.program_start;
    if (!isDay(end) || today > end) continue;
    if (start !== null && start !== undefined && (!isDay(start) || today < start)) continue;
    return typeof row.slug === "string" ? row.slug : "unnamed";
  }
  return null;
}

let queue: RunQueue = queueFromEnv(process.env);
/** Replace the full-run queue (the tests set a small cap). */
export function setRunQueue(q: RunQueue): void { queue = q; }
let admission: Admission | null = admissionFromEnv(process.env);
/** Ask this coordinator before every run, or none (the tests set one). */
export function setAdmission(a: Admission | null): void { admission = a; shared = a && new SharedPayments(a); }
let shared: SharedPayments | null = admission && new SharedPayments(admission);
/** Which rule holds for paid runs, for the log at the start. */
export const paymentRule = (): string => shared ? "one coordinator holds every payment for all containers; without its answer no paid run starts"
  : "no coordinator is set: this container holds its payments by itself";
const payOnce = <R>(rs: any, payment: any, reqs: any, call: PaidCall<R>) => shared ? payShared(rs, payment, reqs, call, shared) : pay(rs, payment, reqs, call);
const redeemOnce = <R>(code: string, call: PaidCall<R>) => shared ? redeemShared(code, call, shared) : redeem(code, call);
/** Run `f`, a check of `url`, in that queue, once the coordinator has a place for it when there is one (XC-357): GET /check and the hosted check tool wait their turn here too (XC-312, XC-341). */
export const inRunQueue = <T>(url: string, f: () => Promise<T>, stop?: AbortSignal, paid = false): Promise<T> =>
  admission ? admission.run(queue, f, targetHost(url), stop, paid) : queue.run(f, targetHost(url), stop);
/** Every full run, free or paid, MCP or HTTP, waits its turn here (XC-291). */
// The MCP tool's runs report via "mcp"; the HTTP route's via "http" (XC-303).
const queuedRun = (args: any, via: Via = "mcp", stop?: AbortSignal, first?: () => Promise<void>) => {
  const run = async () => {
    await first?.();
    const made = await fullRun(args, via), why = silent(made.data);
    // XC-432: `stop` belongs to a paid run and to one for a code. No answer at all is neither a pass nor a failure: nothing is charged
    if (stop && why !== null) throw new NoAnswer(why);
    return made;
  };
  return isHttp(args.url) ? inRunQueue(args.url, run, stop, stop !== undefined) : fullRun(args, via);   // not an http URL: refused at once, nothing to wait for
};
const busy = (e: unknown) => e instanceof BusyError;
const BUSY_AGAIN_S = 30;
const NOT_CHARGED = "the run was not made and nothing was charged";
/** What did not happen, for a paid request that is refused. Of a payment that may have been charged before, only this request is told. */
const notDone = (state: string) => state === "unknown" ? "this request made no run and charged nothing; whether the payment was charged before is not known" : NOT_CHARGED;
const NOT_RUN = "the run was not made";
/** The address the buyer named brought no HTTP status to the one unpaid GET (XC-432). */
class NoAnswer extends Error {
  constructor(why: string) {
    super(`the address gave no answer (${why}): nothing was graded and nothing was charged`);
  }
}
/** Why the first request brought no HTTP status, or null when it brought one, whatever it was. */
function silent(report: { results: { check: string; pass: boolean; detail: unknown }[] }): string | null {
  const first = report.results[0], d = first?.detail as { http?: unknown; not_graded?: unknown; error?: unknown } | null | undefined;
  if (!first || first.pass || !first.check.startsWith("P1 ") || typeof d?.http === "number") return null;
  return String(d?.not_graded ?? d?.error ?? "no reason is known").slice(0, 200);
}
/** What becomes of a payment that came with such a request. Never said to a code: the payment behind it was charged. */
const UNUSED = ". This server does not use the payment: it ends by itself at its validBefore, or with its blockhash on Solana, "
  + "and until then you can send it again, for this address or another one";
/** The answer when a run could not be made: nothing was charged. */
const failedFor = (code: boolean): PaidCall<unknown>["failed"] => (e) => {
  const what = (e instanceof Error ? e.message : String(e)) + (e instanceof NoAnswer && !code ? UNUSED : "");
  const f = { status: busy(e) ? BUSY : 400, retryAfterS: busy(e) ? BUSY_AGAIN_S : null, error: `not charged: ${what}` };
  return e instanceof NoAnswer ? { ...f, status: 422 } : f;
};

const isHttp = (u: string) => { try { return ["http:", "https:"].includes(new URL(u).protocol); } catch { return false; } };

/** The Full External Assessment, the read-only checks the hosted process can run on one URL (ASSESSES): one unpaid GET, plus one GET per origin
 * for its permission record; R16a (an unpaid HEAD), R24 (malformed payment headers) and, with a facilitator base, its
 * discovery endpoints (D1) only when the origin they reach serves a permission record that allows them (XC-318):
 * without one they are not run, with the reason. Free text in operator_permission unlocks nothing. It never pays or signs anything. */
export async function fullRun(args: { url: string; facilitator?: string; operator_permission?: string }, via: Via) {
  if (!isHttp(args.url)) throw new Error("url must be an http or https URL");
  if (args.facilitator !== undefined && !isHttp(args.facilitator)) throw new Error("facilitator must be an http or https URL");
  const p = await checkPaymentRequired(args.url, { via });
  const results: Result[] = [...(p.results as Result[])];
  const errors: string[] = p.error ? [`${spelled(ASSESSES.get)}: ${p.error}`] : [];
  // A check the record does not allow is not run: no request is sent, and the result says why. The TS report schema
  // has no not_run status, so it is "unsupported" (nothing was graded) with not_run: true and the reason.
  const notRun = (label: string, check: string, reason: string): Result =>
    ({ check: label, pass: false, status: "unsupported", detail: { not_run: true, method: GATED[check], reason } });
  const gated = async (check: string, label: string, perm: Permission, f: (ref: string) => Promise<Result[]>) => {
    const why = notAllowed(perm, check);
    if (why || !perm.ok) { results.push(notRun(label, check, why ?? "no permission record")); return; }
    const record = { url: perm.url, sha256: perm.sha256 };
    try {
      const got = await f(`permission record ${perm.url} sha256 ${perm.sha256}`);
      results.push(...got.map((r) => ({ ...r, detail: { ...(r.detail as object), permission_record: record } })));
    } catch (err) { errors.push(`${check}: ${err instanceof Error ? err.message : String(err)}`); }
  };
  const steps: Record<string, [string, (ref: string) => Promise<Result[]>]> = {
    R16a: [R16A, (ref) => probeUnpaidHead(args.url, { operatorPermission: ref } as any)],
    R24: [R24_LABEL, (ref) => probeMalformedHeader(args.url, { calls: [] }, { operatorPermission: ref })],
    D1: [D1, (ref) => checkDiscovery(args.facilitator as string, { operatorPermission: ref })],
  };
  if (silent(p as any) !== null) {   // nothing more is asked of an address that gave no answer; what is left out is named
    for (const id of [...ASSESSES.permission.split(" "), ...(args.facilitator ? ASSESSES.facilitator.split(" ") : [])])
      results.push(notRun(steps[id][0], id, "the address gave no answer to the first request"));
    const report = makeReport("resource-402", args.url, results as any, via, errors.length ? errors.join("; ") : undefined);
    return { text: `${explain(report)}\n\n${funnelFooter(report)}\n\n${JSON.stringify(report, null, 1)}`, data: report };
  }
  const target = await fetchPermission(args.url);
  for (const id of ASSESSES.permission.split(" ")) await gated(id, steps[id][0], target, steps[id][1]);
  if (args.facilitator) {
    const fac = await fetchPermission(args.facilitator);
    for (const id of ASSESSES.facilitator.split(" ")) await gated(id, steps[id][0], fac, steps[id][1]);
  }
  const report = makeReport("resource-402", args.url, results as any, via, errors.length ? errors.join("; ") : undefined);
  return { text: `${explain(report)}\n\n${funnelFooter(report)}\n\n${JSON.stringify(report, null, 1)}`, data: report };
}

const RESOURCE = { url: `mcp://tool/${PAID_TOOL}`, description: ASSESSMENT,
  mimeType: "application/json" };

/** Register x402_full_run on an MCP server. Without a payment it answers a tool result with isError true and the
 * PaymentRequired object (X1); with one it verifies, runs, settles, and returns the run only on a successful settle,
 * with _meta["x402/payment-response"] (X2). A refused settle returns the payment error alone, never the run; every other
 * end of a paid call is charge.ts's (XC-405). */
export function registerPaidTool(mcp: McpServer, tier: PaidTier, caller?: { arrived: number; gone: AbortSignal }): void {
  const rs = tier.server;
  const paymentError = async (error: string) => {
    const pr = await rs.createPaymentRequiredResponse(tier.requirements, RESOURCE, error);
    return { isError: true, structuredContent: pr as any, content: [{ type: "text" as const, text: JSON.stringify(pr) }] };
  };
  mcp.registerTool(PAID_TOOL, {
    title: "x402 Full External Assessment (paid, testnet)",
    description: `${ASSESSMENT} It sends the URL one unpaid GET, and one GET per origin for its permission record at ` +
      "/.well-known/x402-conformance-permission.json; without a record R16a, R24 and D1 are not run, with the reason. " +
      `Paid through x402 on ${tier.config.networks.join(" or ")} (testnet USDC only); it never pays the target.${QUOTED}`,
    inputSchema: {
      url: z.string().describe("The paid URL, http or https"),
      facilitator: z.string().optional().describe("A facilitator base URL, to check its discovery endpoints"),
      operator_permission: z.string().optional().describe("Ignored by the hosted service: R16a, R24 and D1 run only when the target origin serves a permission record at /.well-known/x402-conformance-permission.json"),
    },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: true },
  }, async (args: any, extra: any) => {
    try { return await called(args, extra); } catch (e) {
      const { error, ...fields } = unexpected(e, !!(extra?._meta?.["x402/payment"] || extra?._meta?.[CODE_META]));
      const told = { error, ...fields };
      return { isError: true, structuredContent: told as any, content: [{ type: "text" as const, text: JSON.stringify(told) }], _meta: { [FIELDS_META]: fields } };
    }
  });
  const called = async (args: any, extra: any): Promise<any> => {
    const code = extra?._meta?.[CODE_META];
    const call: PaidCall<{ text: string }> = { payments: tier.payments, arrived: caller?.arrived ?? Date.now(),
      gone: AbortSignal.any([caller?.gone, extra?.signal].filter((x): x is AbortSignal => !!x)),
      run: (stop, first) => queuedRun(args, "mcp", stop, first), failed: failedFor(typeof code === "string" && code !== "") };
    const answer = async (end: End<{ text: string }>): Promise<any> => {
      if (end.kind === "gone") return { isError: true, content: [{ type: "text" as const, text: "not charged: the caller left" }] };
      if (end.kind === "offer") return { ...await paymentError(end.error), _meta: { [FIELDS_META]: end.fields } };
      if (end.kind === "told") {
        const told = { error: end.error, ...end.fields, ...(end.status === BUSY ? facts({ error: end.error, notDone: notDone(end.fields.state),
          retryAfterS: end.fields.retry_after_s ?? BUSY_AGAIN_S }) : {}) };
        return { isError: true, structuredContent: told, content: [{ type: "text" as const, text: JSON.stringify(told) }], _meta: { [FIELDS_META]: end.fields } };
      }
      end.delivered(!call.gone.aborted);
      return { content: [{ type: "text" as const, text: end.run.text }], ...(end.settled ? { _meta: { "x402/payment-response": {
        success: true, transaction: end.settled.transaction, network: end.settled.network, payer: end.settled.payer } } } : {}) };
    };
    if (typeof code === "string" && code) return answer(await redeemOnce(code, call));
    const payment = extra?._meta?.["x402/payment"];
    if (!payment && typeof args?.url === "string") {
      const project = await freeRunProject(args.url, tier.config.freeRunRecord);
      if (project) {
        try {
          const run = await queuedRun(args);
          return { content: [{ type: "text" as const, text: run.text }], _meta: { "x402-conformance/free-run": project } };
        } catch (e) {
          return { isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }],
            ...(busy(e) ? { _meta: { [REFUSAL_META]: facts({ error: "", notDone: NOT_RUN, retryAfterS: BUSY_AGAIN_S }) } } : {}) };
        }
      }
    }
    if (!payment) return paymentError("Payment required to access this resource");
    if (!PAID_NETWORKS.includes(payment?.accepted?.network)) {
      return paymentError(`Payment refused: ${String(payment?.accepted?.network)} is not a testnet this tier accepts`);
    }
    const req = rs.findMatchingRequirements(tier.requirements, payment);
    if (!req) return paymentError("The payment does not match an offered requirement");
    return answer(await payOnce(rs, payment, req, call));
  };
}

/** GET /full-run?url=...: the same full run, sold over x402's HTTP transport behind the same gate. */
export async function handleFullRun(req: IncomingMessage, res: ServerResponse, tier: PaidTier): Promise<void> {
  const arrived = Date.now(), gone = callerGone(res);
  const rs = tier.server;
  const send = (status: number, body: unknown, headers: Record<string, string> = {}) => {
    res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store", ...headers });
    res.end(JSON.stringify(body));
  };
  const required = async (error: string, body: unknown = {}) => {
    const pr = await rs.createPaymentRequiredResponse(tier.requirements, tier.httpResource, error, tier.extensions);
    send(402, body, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(pr) });
  };
  const q = new URL(req.url ?? "/", "http://route.invalid").searchParams;
  const args = { url: q.get("url") ?? "", facilitator: q.get("facilitator") ?? undefined,
    operator_permission: q.get("operator_permission") ?? undefined };
  const code = req.headers[CODE_HEADER];
  const call: PaidCall<{ data: unknown }> = { payments: tier.payments, arrived, gone,
    run: (stop, first) => queuedRun(args, "http", stop, first), failed: failedFor(typeof code === "string" && code !== "") };
  const answer = async (end: End<{ data: unknown }>): Promise<void> => {
    if (end.kind === "gone") { res.destroy(); return; }
    if (end.kind === "offer") return required(end.error, { error: end.error, ...end.fields });
    if (end.kind === "told" && end.status === BUSY) {
      return sendRefusal(res, refusal(BUSY, { error: end.error, notDone: notDone(end.fields.state), retryAfterS: end.fields.retry_after_s ?? BUSY_AGAIN_S }, { fields: end.fields }));
    }
    if (end.kind === "told") return send(end.status, { error: end.error, ...end.fields },
      end.fields.retry_after_s === null ? {} : { "retry-after": String(end.fields.retry_after_s) });
    res.once("finish", () => end.delivered(true));
    res.once("close", () => { if (!res.writableFinished) end.delivered(false); });
    if (gone.aborted) return end.delivered(false);
    send(200, end.run.data, end.settled ? { "PAYMENT-RESPONSE": encodePaymentResponseHeader(end.settled) } : {});
  };
  if (typeof code === "string" && code) return answer(await redeemOnce(code, call));
  const header = req.headers["payment-signature"];
  if ((typeof header !== "string" || !header) && args.url) {
    const project = await freeRunProject(args.url, tier.config.freeRunRecord);
    if (project) {
      try {
        const run = await queuedRun(args, "http");
        return send(200, run.data, { "X402-CONFORMANCE-FREE-RUN": project });
      } catch (e) {
        if (busy(e)) return sendRefusal(res, refusal(BUSY, { error: (e as Error).message, notDone: NOT_RUN, retryAfterS: BUSY_AGAIN_S }));
        return send(400, { error: e instanceof Error ? e.message : "invalid request" });
      }
    }
  }
  if (typeof header !== "string" || !header) return required("Payment required to access this resource");
  let payment: any;
  try { payment = decodePaymentSignatureHeader(header); } catch { return required("The PAYMENT-SIGNATURE header does not decode"); }
  if (!PAID_NETWORKS.includes(payment?.accepted?.network)) {
    return required(`Payment refused: ${String(payment?.accepted?.network)} is not a testnet this tier accepts`);
  }
  const reqs = rs.findMatchingRequirements(tier.requirements, payment);
  if (!reqs) return required("The payment does not match an offered requirement");
  return answer(await payOnce(rs, payment, reqs, call));
}
