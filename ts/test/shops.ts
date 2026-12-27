// Finds and starts every shop under ts/example, by walking the folder: for the tests that ask all of them the same thing. A new file is asked by
// itself; one that can't be started is red in each of them, never skipped.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { decodePaymentRequiredHeader } from "@x402/core/http";

export const HERE = new URL("../example/", import.meta.url), EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
/** Files that speak of payments and are no shop that settles inside a request, each with why. */
export const NO_SHOP: Record<string, string> = {
  "batch-server.js": "a voucher of a batch is claimed later by the seller: no request of a buyer asks /settle",
  "express-server.js": "the packages as the compatibility matrix measures them, no shop to copy", "hono-server.js": "the same",
  "upfront-server.js": "the packages as they are, on the flow upfront, for R36, R33 and R19: no shop to copy",
  "escrow-server.js": "the packages as they are, on the escrow flow, for R55 and its faulty builds: no shop to copy",
  "stock-facilitator.js": "a payment service", "find-transfer.js": "a look-up on the chain", "open-payments.js": "the guard itself", "payment-file.js": "the file that hardened-server.ts keeps its record in", "pay-to.js": "the address a shop is paid at",
  "post-front.js": "a front that passes requests on", "proxy-front.js": "a proxy in front of another example, for R52",
  "discovery-server.js": "a list of resources, and an agent that answers the unpaid request alone: it never asks /settle",
  "wallet-server.js": "a wallet that pays, and sells nothing",
  "mcp-server.js": "no HTTP offer: ts/test/example-lost-answer.test.ts asks it by its own protocol",
};
/** Files that sell, and not by the scheme exact: the stories of money-stories.ts are that scheme's. */
export const OTHER_SCHEME: Record<string, string> = { "upto-server.js": "it sells by the scheme upto, which settles for less than was signed: ts/test/schemes.test.ts" };
export const CLIENT = /-clients?\.js$/;
export const soon = <T>(p: Promise<T>, what: string) => Promise.race([p, new Promise<T>((_, no) => setTimeout(() => no(new Error(`${what}: no answer in 8 s`)), 8000).unref())]);
const PATHS = ["", "/paid", "/report", "/metered", "/cheap", "/siwx/cheap", "/authorization", "/created", "/ok", "/generate"];

/** What a start function is given, by the names of its own parameters: the payment service, the network, a free port, and what its own default says
 * for the rest. A name that isn't here is an error: the test says so and does not guess. */
function given(start: (...a: any[]) => unknown, service: string, dir: string, network: string): any[] {
  const src = start.toString(), list = src.slice(src.indexOf("(") + 1);
  let depth = 0, end = 0;
  for (; end < list.length; end++) { const c = list[end]; if ("({[".includes(c)) depth++; else if (")}]".includes(c) && depth-- === 0) break; }
  const params: string[] = [];
  let part = "";
  depth = 0;
  for (const c of list.slice(0, end)) { if ("({[".includes(c)) depth++; if (")}]".includes(c)) depth--; if (c === "," && !depth) { params.push(part); part = ""; } else part += c; }
  params.push(part);
  return params.filter((p) => p.trim()).map((p) => {
    const [name, byDefault] = p.split("=").map((x) => x.trim());
    if (/^facilitator(Url)?$/.test(name)) return service;
    if (name === "network") return network;
    if (name === "port") return 0;
    if (name === "opts") return { network, ...(/\bfileStore\(/.test(src) ? { store: path.join(dir, "store.json") } : {}) };
    if (name === "mode") return "fixed";
    if (name === "store") return path.join(dir, "payments.jsonl");   // a shop that can keep its record in a file is asked with one
    if (byDefault !== undefined || name === "findTransfer" || name === "pre") return undefined;
    throw new Error(`the parameter ${name} is new to this test`);
  });
}

/** Starts a shop and finds the address that answers 402 with an offer. */
export async function shop(start: (...a: any[]) => Promise<any>, service: string, dir: string) {
  // Base Sepolia, and Solana devnet for a shop whose scheme the stand-in offers there alone
  const s = await soon(start(...given(start, service, dir, EVM)).catch(() => start(...given(start, service, dir, SVM))), "start"), base = String(s?.url || s?.base || "");
  const at = base ? [...new Set([base, ...PATHS.map((p) => new URL(p || "/", base).href)])] : [];
  for (const url of at) for (const method of ["GET", "POST"]) {
    const init = method === "POST" ? { method, headers: { "content-type": "application/json" }, body: "{}" } : { method };
    const r = await soon(fetch(url, init), url).catch(() => null), offer = r?.headers.get("payment-required");
    await r?.arrayBuffer().catch(() => null);
    if (r?.status === 402 && offer) return { s, url, init, required: decodePaymentRequiredHeader(offer) as any };
  }
  await s?.close?.();
  throw new Error(`started, and no 402 with an offer at ${at.join(", ")}`);
}

export const files = fs.readdirSync(HERE).filter((f) => f.endsWith(".js") && !CLIENT.test(f)).sort();
/** The start functions of one shop's file, by name. */
export async function startsOf(file: string): Promise<[string, (...a: any[]) => Promise<any>][]> {
  const module = await import(new URL(file, HERE).href);
  const starts = Object.entries(module).filter(([n, v]) => /^start[A-Z]/.test(n) && typeof v === "function") as [string, any][];
  assert.ok(starts.length, `${file} starts nothing: if it is no shop, say so and why in NO_SHOP`);
  return starts;
}
