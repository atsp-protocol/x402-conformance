// The client run: the client checks C1, C3, C5 and C2 against a project's client run command (the process client,
// process-client.ts), as the maintainer run's client kind does it in its container (tools/maintainer_run.py).
//
// For each check it starts the suite's stock seller (ts/example/retry-server.ts, no fault) and the facilitator double
// on 127.0.0.1, on the row's network (eip155:84532 or solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1), and grades the command
// as the check grades any client. C2 runs only when the row gives max_amount_atomic: the policy is the row's network
// and that maximum. The key is a throwaway made in memory for the run; it holds nothing and goes only to the command's
// environment. Every node and python process the command starts runs under the guard: a check during which the guard
// refused anything off loopback is graded fail, reason off_loopback, whatever the client then answered.
//
// Run as a program (node dist/src/client-run.js), it reads the run plan from plan.json beside the suite (/suite in the
// image), runs, and prints one JSON line with the results. The plan carries no key.
import fs from "node:fs";
import { pathToFileURL } from "node:url";
import { secp256k1 } from "@noble/curves/secp256k1";
import { ed25519 } from "@noble/curves/ed25519";
import { BASE_SEPOLIA, DEVNET, startDouble } from "./double.js";
import type { Result } from "./probe.js";
import { checkClientHandles402 } from "./client-status.js";
import { checkClientKeepsV2 } from "./client-version.js";
import { checkClientRejectsPaymentRequiredContent } from "./client-content.js";
import { checkClientOfferPolicy } from "./client-offers.js";
import { processClient, readGuardLog, writeGuards, type Guard, type GuardEntry } from "./process-client.js";
import { VERSION } from "./report.js";

/** The networks a client run pays on. */
export const CLIENT_NETWORKS = [BASE_SEPOLIA, DEVNET] as const;

/** What the suite's own seller is paid at, on 127.0.0.1 behind the double: no payment to it ever reaches a chain. */
const SELLER_PAY_TO: Record<string, string> = { [BASE_SEPOLIA]: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
  [DEVNET]: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" };

/** The run plan, as tools/maintainer_run.py writes it from the row. */
export interface ClientPlan {
  /** maintainer.client.run: the command's words. */
  run: string[];
  /** Where the release is installed; the command runs there. */
  cwd?: string;
  network: string;
  /** The client's own maximum in atomic units; C2 runs only with it. */
  max_amount_atomic?: string;
  /** The client is a fetch wrapper that hands back a Response by design (C5). */
  returns_response?: boolean;
}

export interface ClientRunOptions {
  /** The guard to run under (default: written to a new temporary directory). */
  guard?: Guard;
  /** How long one call of the command may run (default 20 s). */
  callTimeoutMs?: number;
  /** Run only these checks (default: C1, C3, C5, and C2 with a maximum). */
  only?: Check[];
}

export type Check = "C1" | "C3" | "C5" | "C2";

export interface ClientRunOutcome { results: Result[]; refused: GuardEntry[] }

const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
function base58(bytes: Uint8Array): string {
  let n = 0n;
  for (const b of bytes) n = n * 256n + BigInt(b);
  let s = "";
  while (n > 0n) { s = B58[Number(n % 58n)] + s; n /= 58n; }
  for (const b of bytes) { if (b !== 0) break; s = "1" + s; }
  return s;
}

/** A throwaway key for `network`, made in memory: 0x and 64 hex digits on EVM, the base58 of the 64-byte secret and
 * public key on Solana. It is never funded. */
export function throwawayKey(network: string): string {
  if (network === BASE_SEPOLIA) return "0x" + Buffer.from(secp256k1.utils.randomSecretKey()).toString("hex");
  if (network === DEVNET) {
    const secret = ed25519.utils.randomSecretKey();
    const both = new Uint8Array(64);
    both.set(secret, 0);
    both.set(ed25519.getPublicKey(secret), 32);
    return base58(both);
  }
  throw new Error(`a client run pays only on ${CLIENT_NETWORKS.join(" or ")}`);
}

/** The plan's problems; empty when it can run. */
export function planProblems(plan: unknown): string[] {
  const p = plan as ClientPlan;
  const out: string[] = [];
  if (!p || typeof p !== "object") return ["the plan is not an object"];
  if (!Array.isArray(p.run) || p.run.length === 0 || !p.run.every((w) => typeof w === "string" && w.length > 0)) {
    out.push("run must be a non-empty list of words");
  }
  if (!(CLIENT_NETWORKS as readonly string[]).includes(p.network)) out.push(`network must be ${CLIENT_NETWORKS.join(" or ")}`);
  if (p.max_amount_atomic !== undefined && !(typeof p.max_amount_atomic === "string" && /^[1-9]\d*$/.test(p.max_amount_atomic))) {
    out.push("max_amount_atomic must be a positive integer in atomic units, as a string");
  }
  if (p.cwd !== undefined && typeof p.cwd !== "string") out.push("cwd must be a path");
  if (p.returns_response !== undefined && typeof p.returns_response !== "boolean") out.push("returns_response must be true or false");
  if ("key" in (p as object) || Object.keys(p).some((k) => /key|secret/i.test(k))) out.push("the plan carries no key");
  return out;
}

/** The check's result when the guard refused something during it. */
export function offLoopback(r: Result, refused: GuardEntry[]): Result {
  return { check: r.check, pass: false, status: "fail", detail: {
    reason: "off_loopback",
    error: "the client tried to connect or look up a name off loopback; the guard refused it, and the check fails "
      + "whatever the client answered",
    refused: refused.slice(0, 20), graded_without_it: { pass: r.pass, status: r.status } } };
}

/** Removes the key, and any 8 characters of it, from text the run prints. */
export function redact(text: string, key: string): string {
  let out = text.split(key).join("[throwaway key]");
  for (let i = 0; i + 8 <= key.length; i++) out = out.split(key.slice(i, i + 8)).join("[key part]");
  return out;
}

/** Runs C1, C3, C5 and (with a maximum) C2 against the plan's command. */
export async function runClientChecks(plan: ClientPlan, opts: ClientRunOptions = {}): Promise<ClientRunOutcome> {
  const problems = planProblems(plan);
  if (problems.length) throw new Error(`the run plan cannot run: ${problems.join("; ")}`);
  // The stock seller needs @x402/express, which the suite's image has; it is loaded only when a run starts.
  // Named through a variable, so a build that ships ts/src alone (the suite's own image, the npm package) compiles.
  const sellerModule = "../example/retry-server.js";
  const { startRetryServer } = await import(sellerModule) as { startRetryServer:
    (facilitatorUrl: string, fault: "", network: string, port: number, payTo: string) => Promise<{ url: string; close: () => Promise<void> }> };
  const guard = opts.guard ?? writeGuards();
  const key = throwawayKey(plan.network);
  const client = processClient(plan.run, { key, network: plan.network, maxAtomic: plan.max_amount_atomic, guard,
    cwd: plan.cwd, timeoutMs: opts.callTimeoutMs });
  const all: Check[] = ["C1", "C3", "C5", ...(plan.max_amount_atomic ? ["C2" as const] : [])];
  const checks = opts.only ? all.filter((c) => opts.only!.includes(c)) : all;
  const results: Result[] = [];
  const refused: GuardEntry[] = [];
  for (const c of checks) {
    const double = await startDouble(0);
    const seller = await startRetryServer(double.url, "", plan.network, 0, SELLER_PAY_TO[plan.network]);
    const before = readGuardLog(guard).length;
    let r: Result;
    try {
      const url = seller.url;
      if (c === "C1") r = await checkClientHandles402(client as (u: string) => Promise<Response>, url, double);
      else if (c === "C3") r = await checkClientKeepsV2(client as (u: string) => Promise<Response>, url, double);
      else if (c === "C5") r = await checkClientRejectsPaymentRequiredContent(client, url,
        { returnsResponse: plan.returns_response === true });
      else r = await checkClientOfferPolicy(client as (u: string) => Promise<Response>, url, double,
        { networks: [plan.network], maxAmount: plan.max_amount_atomic! });
    } finally {
      await seller.close();
      await double.close();
    }
    const now = readGuardLog(guard).slice(before);
    refused.push(...now);
    results.push(now.length ? offLoopback(r, now) : r);
  }
  // What the client answered reaches the results (C5 shows a value it resolved with); the key never does.
  return JSON.parse(redact(JSON.stringify({ results, refused }), key)) as ClientRunOutcome;
}

/** The program: reads plan.json beside the suite, runs, prints one JSON line. Exit 0 when the run completed (the
 * results say what passed), 2 when the plan cannot run. */
export async function main(planPath = new URL("../../plan.json", import.meta.url)): Promise<number> {
  let plan: ClientPlan;
  try { plan = JSON.parse(fs.readFileSync(planPath, "utf8")); } catch {
    process.stdout.write(JSON.stringify({ suite_version: VERSION, error: "no readable plan.json beside the suite" }) + "\n");
    return 2;
  }
  const problems = planProblems(plan);
  if (problems.length) {
    process.stdout.write(JSON.stringify({ suite_version: VERSION, error: problems.join("; ") }) + "\n");
    return 2;
  }
  const out = await runClientChecks(plan);
  process.stdout.write(JSON.stringify({ suite_version: VERSION, network: plan.network, results: out.results,
    refused: out.refused }) + "\n");
  return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  main().then((code) => { process.exitCode = code; }, (e) => {
    process.stdout.write(JSON.stringify({ suite_version: VERSION, error: String(e).slice(0, 300) }) + "\n");
    process.exitCode = 2;
  });
}
