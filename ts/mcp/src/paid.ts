// The hosted surface's paid tier (XC-281): one paid MCP tool, x402_full_run, sold through x402 itself over MCP
// (specs/transports-v2/mcp.md), on testnets only: Base Sepolia or Solana devnet, nothing else. It is settled by a public
// testnet facilitator fixed at start by the operator (the x402.org testnet facilitator), used without credentials.
// The tool's pay-to addresses receive only testnet tokens. The suite itself still never pays anyone: here the endpoint
// is the one being paid.
//
// Nothing here holds a key. The operator sets, in the environment of the hosted process:
//   X402_PAID_FACILITATOR   https URL of the testnet facilitator, e.g. https://x402.org/facilitator
//   X402_PAID_NETWORKS      comma list, each one of PAID_NETWORKS (default: both)
//   X402_PAID_PAY_TO_EVM    the operator's Base Sepolia address (needed when eip155:84532 is offered)
//   X402_PAID_PAY_TO_SVM    the operator's Solana devnet address (needed when Solana devnet is offered)
//   X402_PAID_AMOUNT        the price of one full run, in USDC atomic units (6 decimals)
// With X402_PAID_FACILITATOR unset there is no paid tier and the free tools answer exactly as before. With it set and
// anything else missing or outside the allowlist, the process refuses to start.
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { HTTPFacilitatorClient, x402ResourceServer } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { z } from "zod";
import {
  checkDiscovery, checkPaymentRequired, explain, funnelFooter, makeReport, probeMalformedHeader, probeUnpaidHead,
  type Result, type Via,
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

export interface PaidConfig {
  facilitator: string;
  networks: string[];
  payTo: Record<string, string>;
  amount: string;
}

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

/** The paid tier's settings from the environment; null when X402_PAID_FACILITATOR is unset (no paid tier). Throws on
 * anything else that is missing, malformed or outside the testnet allowlist: a misconfigured tier never starts. */
export function paidConfigFromEnv(env: Record<string, string | undefined>): PaidConfig | null {
  const facilitator = (env.X402_PAID_FACILITATOR ?? "").trim().replace(/\/+$/, "");
  if (!facilitator) return null;
  let u: URL;
  try { u = new URL(facilitator); } catch { throw new Error("X402_PAID_FACILITATOR is not a URL"); }
  // https only; plain http is allowed for a facilitator on this machine (the tests' double), never across a network.
  if (!(u.protocol === "https:" || (u.protocol === "http:" && LOOPBACK.has(u.hostname)))) {
    throw new Error("X402_PAID_FACILITATOR must be an https URL");
  }
  if (u.username || u.password) throw new Error("X402_PAID_FACILITATOR must not carry credentials");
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
  return { facilitator, networks, payTo, amount };
}

export interface PaidTier {
  config: PaidConfig;
  /** The facilitator's origin: the one host the hosted outbound guard lets through without its public-address check,
   * because the operator fixed it at start; a caller never chooses it. */
  facilitatorOrigin: string;
  server: x402ResourceServer;
  requirements: any[];
}

/** Ready the tier: the facilitator's /supported is read once and the offer is built once, at start. */
export async function createPaidTier(config: PaidConfig): Promise<PaidTier> {
  const server = new x402ResourceServer(new HTTPFacilitatorClient({ url: config.facilitator, timeoutMs: 15_000 }));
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
  return { config, facilitatorOrigin: new URL(config.facilitator).origin, server, requirements };
}

const isHttp = (u: string) => { try { return ["http:", "https:"].includes(new URL(u).protocol); } catch { return false; } };

/** Every read-only check the hosted process can run on one URL: P1-P7 from one unpaid GET, R16a (an unpaid HEAD, off
 * loopback only with the operator's written permission, else skipped), R24 (malformed payment headers, GETs) and,
 * when a facilitator base is given, its discovery endpoints (D1). It never pays or signs anything. */
export async function fullRun(args: { url: string; facilitator?: string; operator_permission?: string }, via: Via) {
  if (!isHttp(args.url)) throw new Error("url must be an http or https URL");
  if (args.facilitator !== undefined && !isHttp(args.facilitator)) throw new Error("facilitator must be an http or https URL");
  const permission = args.operator_permission?.trim() || undefined;
  const p = await checkPaymentRequired(args.url, { via });
  const results: Result[] = [...(p.results as Result[])];
  const errors: string[] = p.error ? [`P1-P7: ${p.error}`] : [];
  const step = async (name: string, f: () => Promise<Result[]>) => {
    try { results.push(...await f()); } catch (e) { errors.push(`${name}: ${e instanceof Error ? e.message : String(e)}`); }
  };
  await step("R16a", () => probeUnpaidHead(args.url, { operatorPermission: permission } as any));
  await step("R24", () => probeMalformedHeader(args.url, { calls: [] }, { operatorPermission: permission }));
  if (args.facilitator) await step("D1", () => checkDiscovery(args.facilitator as string, { operatorPermission: permission }));
  const report = makeReport("resource-402", args.url, results as any, via, errors.length ? errors.join("; ") : undefined);
  return { text: `${explain(report)}\n\n${funnelFooter(report)}\n\n${JSON.stringify(report, null, 1)}`, data: report };
}

const RESOURCE = { url: `mcp://tool/${PAID_TOOL}`, description: "A full read-only x402 conformance run on one URL",
  mimeType: "application/json" };

/** Register x402_full_run on an MCP server. Without a payment it answers a tool result with isError true and the
 * PaymentRequired object (X1); with one it verifies, runs, settles, and returns the run only on a successful settle,
 * with _meta["x402/payment-response"] (X2). A failed settle returns the payment error alone, never the run. */
export function registerPaidTool(mcp: McpServer, tier: PaidTier): void {
  const rs = tier.server;
  const paymentError = async (error: string) => {
    const pr = await rs.createPaymentRequiredResponse(tier.requirements, RESOURCE, error);
    return { isError: true, structuredContent: pr as any, content: [{ type: "text" as const, text: JSON.stringify(pr) }] };
  };
  mcp.registerTool(PAID_TOOL, {
    title: "Full x402 run (paid, testnet)",
    description: "Runs every read-only check the hosted suite can run on one paid URL: P1-P7, R16a (unpaid HEAD, with " +
      "operator_permission off loopback), R24 (malformed payment headers) and, with a facilitator base, its discovery " +
      `endpoints. Paid through x402 on ${tier.config.networks.join(" or ")} (testnet USDC only); it never pays the target.`,
    inputSchema: {
      url: z.string().describe("The paid URL, http or https"),
      facilitator: z.string().optional().describe("A facilitator base URL, to check its discovery endpoints"),
      operator_permission: z.string().optional().describe("A reference to the target operator's written permission"),
    },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: true },
  }, async (args: any, extra: any) => {
    const payment = extra?._meta?.["x402/payment"];
    if (!payment) return paymentError("Payment required to access this resource");
    if (!PAID_NETWORKS.includes(payment?.accepted?.network)) {
      return paymentError(`Payment refused: ${String(payment?.accepted?.network)} is not a testnet this tier accepts`);
    }
    const req = rs.findMatchingRequirements(tier.requirements, payment);
    if (!req) return paymentError("The payment does not match an offered requirement");
    let verified: any;
    try { verified = await rs.verifyPayment(payment, req); } catch (e) { verified = { isValid: false, invalidReason: String(e) }; }
    if (!verified?.isValid) return paymentError(`Payment invalid: ${verified?.invalidReason ?? "unknown"}`);
    let run: { text: string };
    try { run = await fullRun(args, "mcp"); } catch (e) {
      return { isError: true, content: [{ type: "text" as const, text: `not charged: ${e instanceof Error ? e.message : String(e)}` }] };
    }
    let settled: any = null;
    try { settled = await rs.settlePayment(payment, req); } catch { settled = null; }
    if (!settled?.success) return paymentError(`Settlement failed${settled?.errorReason ? `: ${settled.errorReason}` : ""}`);
    return { content: [{ type: "text" as const, text: run.text }],
      _meta: { "x402/payment-response": { success: true, transaction: settled.transaction, network: settled.network,
        payer: settled.payer } } };
  });
}
