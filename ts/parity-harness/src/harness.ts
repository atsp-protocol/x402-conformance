// XC-56 parity harness for the official TypeScript libraries (@x402/core, @x402/evm, @x402/express at the pin).
// Reads JSON lines on stdin: one {config}, then one {vector} per line. Writes one outcome line per vector and a last
// {done} line. Run with node --import dist/src/guard.js so that any connection off loopback is refused and counted.
//
//   verify      x402Facilitator.verify(payload, requirements), the exact EVM scheme registered for the config's network
//               with a stub signer: getCode answers "0x" (an account with no code, so signatures are recovered
//               locally), every other read rejects, and every write is refused and counted.
//   paid-route  GET /paid on an express app behind the stock paymentMiddleware, whose facilitator is the runner's
//               recording double on loopback, with the vector's PAYMENT-SIGNATURE header.
//
// Faults (self-test only) substitute the library's decision at this boundary, except wildcard-network, which
// registers two networks of the family so that the library itself derives the eip155:* pattern.
import { readFileSync } from "node:fs";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import express from "express";
import rateLimit from "express-rate-limit";
import { keccak256, recoverTypedDataAddress } from "viem";
import { x402Facilitator } from "@x402/core/facilitator";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { ExactEvmScheme as ExactEvmFacilitatorScheme } from "@x402/evm/exact/facilitator";
import { ExactEvmScheme as ExactEvmServerScheme } from "@x402/evm/exact/server";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";

type Config = { network: string; payTo: string; asset: string; facilitator_url: string; fault: string | null;
  probe_outbound?: boolean };
type Vector = { id: string; target: "verify" | "paid-route"; input: Record<string, unknown> };
type Outcome = { status: number | null; content_type: string | null; isValid: boolean | null;
  invalidReason: string | null; threw: boolean; error: string | null };

const guard = (globalThis as { __parityGuard?: { outbound: number } }).__parityGuard;
const calls = { reads: 0, writes: 0, unhandled: 0 };
process.on("unhandledRejection", () => { calls.unhandled++; });

const refuse = (what: string) => async () => { calls.writes++; throw new Error(`parity stub signer: ${what} refused`); };
let stubAsset = "";
let stubChainId = 0;
function setStub(cfg: Config): void {
  stubAsset = cfg.asset;
  stubChainId = Number(cfg.network.split(":")[1]);
}
const signer = {
  getAddresses: () => { calls.reads++; return ["0x209693Bc6afc0C5328bA36FaF03C514EF312287C"]; },
  getCode: async (args: { address?: string } = {}) => { calls.reads++;
    // the stub asset is deployed (non-empty code) at the configured asset; every other account has no code
    return args.address && args.address.toLowerCase() === stubAsset.toLowerCase() ? "0x6080" : "0x"; },
  readContract: async (p: { address?: string; functionName?: string; args?: readonly unknown[] }) => { calls.reads++;
    // The one simulation the verify path needs: transferWithAuthorization on the stub asset succeeds only when the
    // EIP-712 signature recovers to `from` under the generator's domain (USDC, version 2, the configured chain).
    if (p.functionName === "transferWithAuthorization" && p.address && p.address.toLowerCase() === stubAsset.toLowerCase()) {
      const [from, to, value, validAfter, validBefore, nonce, ...sigParts] = p.args as [string, string, bigint, bigint, bigint, string, ...unknown[]];
      const signature = (sigParts.length === 3
        ? `0x${(sigParts[1] as string).slice(2)}${(sigParts[2] as string).slice(2)}${Number(sigParts[0]).toString(16).padStart(2, "0")}`
        : sigParts[0]) as `0x${string}`;
      const recovered = await recoverTypedDataAddress({
        domain: { name: "USDC", version: "2", chainId: stubChainId, verifyingContract: stubAsset as `0x${string}` },
        types: { TransferWithAuthorization: [
          { name: "from", type: "address" }, { name: "to", type: "address" }, { name: "value", type: "uint256" },
          { name: "validAfter", type: "uint256" }, { name: "validBefore", type: "uint256" }, { name: "nonce", type: "bytes32" }] },
        primaryType: "TransferWithAuthorization",
        message: { from, to, value, validAfter, validBefore, nonce } as never,
        signature,
      });
      if (recovered.toLowerCase() !== String(from).toLowerCase()) throw new Error("parity stub asset: signature does not recover to from");
      return true;
    }
    throw new Error("parity stub signer: no chain");
  },
  verifyTypedData: async () => { calls.reads++; throw new Error("parity stub signer: no chain"); },
  writeContract: refuse("writeContract"),
  sendTransaction: refuse("sendTransaction"),
  waitForTransactionReceipt: refuse("waitForTransactionReceipt"),
};

const blank = (): Outcome => ({ status: null, content_type: null, isValid: null, invalidReason: null, threw: false,
  error: null });

function facilitatorFor(cfg: Config) {
  const networks = cfg.fault === "wildcard-network" ? [cfg.network, "eip155:84533"] : [cfg.network];
  const scheme = new ExactEvmFacilitatorScheme(signer as unknown as ConstructorParameters<typeof ExactEvmFacilitatorScheme>[0]);
  return new x402Facilitator().register(networks as `${string}:${string}`[], scheme);
}

async function verify(fac: ReturnType<typeof facilitatorFor>, v: Vector, cfg: Config): Promise<Outcome> {
  setStub(cfg);
  const out = blank();
  try {
    const r = await fac.verify(v.input.payload as never, v.input.requirements as never);
    out.isValid = r.isValid;
    out.invalidReason = r.invalidReason ?? null;
  } catch (e) {
    out.threw = true;
    out.error = String(e).slice(0, 200);
  }
  if (cfg.fault === "swallow-reason" && out.isValid === false) out.invalidReason = null;
  return out;
}

// The route's facilitator is hosted by this harness on loopback and answers verify with the SDK's own facilitator
// (the same EIP-3009 double the verify vectors use). Settle performs no write: it answers success with a deterministic
// test transaction id (keccak256 of the signature), labelled as a test value in the parity run.
async function startFacilitator(cfg: Config): Promise<{ url: string; server: Server }> {
  const fac = facilitatorFor(cfg);
  const app = express();
  app.use(express.json({ limit: "1mb" }));
  app.get("/supported", (_req, res) => {
    res.json({ kinds: [{ x402Version: 2, scheme: "exact", network: cfg.network }], extensions: [],
      signers: { "eip155:*": [cfg.payTo] } });
  });
  // The route's facilitator is a loopback double; a limit keeps a runaway client from flooding it (CodeQL js/missing-rate-limiting).
  const limiter = rateLimit({ windowMs: 60_000, limit: 2_000, standardHeaders: false, legacyHeaders: false });
  app.post("/verify", limiter, async (req, res) => {
    setStub(cfg);
    const r = await fac.verify(req.body.paymentPayload, req.body.paymentRequirements);
    res.json(r);
  });
  app.post("/settle", limiter, async (req, res) => {
    setStub(cfg);
    const r = await fac.verify(req.body.paymentPayload, req.body.paymentRequirements);
    if (!r.isValid) {
      res.json({ success: false, errorReason: r.invalidReason, transaction: "", network: cfg.network, payer: r.payer });
      return;
    }
    const signature = String(req.body.paymentPayload?.payload?.signature ?? "");
    res.json({ success: true, transaction: keccak256(signature as `0x${string}`), network: cfg.network, payer: r.payer });
  });
  const server = await new Promise<Server>((ok) => { const s = app.listen(0, "127.0.0.1", () => ok(s)); });
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, server };
}

async function startRoute(cfg: Config): Promise<{ url: string; server: Server; facilitator: Server }> {
  const fac = await startFacilitator(cfg);
  const rs = new x402ResourceServer(new HTTPFacilitatorClient({ url: fac.url }))
    .register(cfg.network as `${string}:${string}`, new ExactEvmServerScheme());
  const app = express();
  app.use(paymentMiddleware({
    "GET /paid": { accepts: [{ scheme: "exact", price: "$0.001", network: cfg.network as `${string}:${string}`,
      payTo: cfg.payTo, maxTimeoutSeconds: 60 }], description: "parity", mimeType: "application/json" },
  }, rs));
  app.get("/paid", (_req, res) => { res.json({ content: "paid content" }); });
  const server = await new Promise<Server>((ok) => { const s = app.listen(0, "127.0.0.1", () => ok(s)); });
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, server, facilitator: fac.server };
}

async function paidRoute(url: string, v: Vector, cfg: Config): Promise<Outcome> {
  stubAsset = cfg.asset;
  const out = blank();
  try {
    const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": String(v.input.header) },
      signal: AbortSignal.timeout(15_000) });
    await r.arrayBuffer();
    out.status = r.status;
    out.content_type = r.headers.get("content-type");
  } catch (e) {
    out.error = `no answer: ${String(e).slice(0, 160)}`;
  }
  if (cfg.fault === "status" && out.status !== null && out.status >= 400 && out.status < 500) out.status = 500;
  return out;
}

async function main() {
  const lines = createInterface({ input: process.stdin });
  let cfg: Config | null = null;
  const vectors: Vector[] = [];
  for await (const line of lines) {
    if (!line.trim()) continue;
    const msg = JSON.parse(line) as { config?: Config; vector?: Vector };
    if (msg.config) cfg = msg.config;
    if (msg.vector) vectors.push(msg.vector);
  }
  if (!cfg) throw new Error("no config line");
  if (cfg.probe_outbound) await fetch("http://192.0.2.1/").catch(() => null); // TEST-NET-1; port 80, which fetch does not refuse itself
  const fac = facilitatorFor(cfg);
  const route = vectors.some((v) => v.target === "paid-route") ? await startRoute(cfg) : null;
  for (const v of vectors) {
    const out = v.target === "verify" ? await verify(fac, v, cfg) : await paidRoute(route!.url, v, cfg);
    process.stdout.write(JSON.stringify({ vector: v.id, ...out }) + "\n");
  }
  if (route) await new Promise<void>((ok) => { route.server.closeAllConnections(); route.server.close(() => ok()); });
  if (route) await new Promise<void>((ok) => { route.facilitator.closeAllConnections(); route.facilitator.close(() => ok()); });
  await new Promise((ok) => setTimeout(ok, 50)); // let a background asset check settle before counting
  const here = dirname(fileURLToPath(import.meta.url));
  const version = (JSON.parse(readFileSync(join(here, "..", "..", "node_modules", "@x402", "core", "package.json"),
    "utf8")) as { version: string }).version;
  process.stdout.write(JSON.stringify({ done: true, sdk: "ts", version, outbound_attempts: guard ? guard.outbound : -1,
    signer_reads: calls.reads, signer_writes: calls.writes, unhandled_rejections: calls.unhandled }) + "\n");
}

main().catch((e) => { console.error(e); process.exit(1); });
