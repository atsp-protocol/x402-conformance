// A facilitator double for resource-server checks: GET /supported, POST /verify and POST /settle (x402 V2 7.1-7.3) on
// loopback, with one switchable fault mode. It never touches a chain, a key or a network beyond loopback.
import { createHash } from "node:crypto";
import http from "node:http";
import type { AddressInfo, Socket } from "node:net";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
/** Networks the probe can grade, in the order it prefers them when a server offers several. */
export const NETWORKS = [DEVNET, BASE_SEPOLIA] as const;
export type Network = (typeof NETWORKS)[number];
// Syntactically valid signers the double advertises; they hold nothing and sign nothing.
export const DOUBLE_FEE_PAYER = "11111111111111111111111111111111";
export const DOUBLE_EVM_SIGNER = "0x000000000000000000000000000000000000dEaD";

export type Mode =
  | "reference"      // verify: isValid=true; settle: success once per transaction, then duplicate_settlement
  | "settle_timeout" // settle never answers: the connection is held open until the server gives up or the probe ends
  | "settle_502"     // settle answers an HTML 502
  | "settle_503"     // settle answers 503 with a body that still reads as success (a proxy replaying a cached body)
  | "settle_non_json"// settle answers 200 with an HTML page
  | "settle_truncated" // settle answers 200 with half of a success body
  | "settle_pending" // settle answers success=false, errorReason=settlement_pending, with a transaction
  | "settle_failed"  // settle answers success=false, errorReason=invalid_transaction_state
  | "settle_preempted" // R21: a third party submitted the signed transfer first. /settle answers success=false,
                        // errorReason=permit2_invalid_nonce, and the payment counts as spent (in `preempted`, not in
                        // `successes`): the funds moved, but not in a settlement this server made
  | "settle_fault"   // R25: as reference, but before /settle answers success it awaits `faultHook`, which arms the
                     // server's own fault hook so its next step after the settlement fails
  | "verify_timeout" // R27: /verify never answers: the connection is held until the server gives up or the probe ends
  | "verify_502"     // R27: /verify answers an HTML 502
  | "verify_non_json"// R27: /verify answers 200 with an HTML page
  | "verify_truncated" // R27: /verify answers 200 with half a JSON body
  | "verify_dropped" // R27: /verify drops the connection without an answer
  | "verify_refused"; // R26/R27: /verify answers isValid=false with a reason

export const MODES: Mode[] = ["reference", "settle_timeout", "settle_502", "settle_503", "settle_non_json",
  "settle_truncated", "settle_pending", "settle_failed"];

export interface Double {
  url: string;
  mode: Mode;
  calls: { path: string; mode: Mode }[];
  /** Crash injection (R14): when set, a reference-mode /settle commits the settlement, then awaits this before it
   *  drops the connection unanswered: the settlement happened and the server never heard about it. One-shot. */
  onSettled?: (tx: string) => Promise<void>;
  /** Fault injection (R25): in settle_fault mode, a /settle that will succeed awaits this before it answers, so the
   *  server's next step after a successful settlement fails. One-shot. */
  faultHook?: () => Promise<void>;
  /** Delay before /settle answers in the modes that answer, so a client can time out while settlement is in flight
   * (R20). 0, the default, answers at once. */
  settleDelayMs: number;
  /** The transaction of every /settle that answered success, in order. */
  successes: string[];
  /** How many /settle calls have been answered so far (any outcome). */
  settleAnswers: number;
  /** The transaction of every payment a third party submitted first (settle_preempted), in order. */
  preempted: string[];
  close(): Promise<void>;
}

const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
/** Base58 (the Bitcoin alphabet, as Solana uses), leading zero bytes kept as '1'. */
function base58(bytes: Uint8Array): string {
  let n = 0n;
  for (const b of bytes) n = n * 256n + BigInt(b);
  let s = "";
  while (n > 0n) { s = B58[Number(n % 58n)] + s; n /= 58n; }
  for (const b of bytes) { if (b !== 0) break; s = "1" + s; }
  return s;
}

/** The transaction the double reports for a payment payload (the inner `payload` of a PaymentPayload): the same string
 * on every /settle of the same payment, different for different payments, so a probe can tell whether a server surfaced
 * it. It has the shape of a real one (XC-158), so a seller that checks the facilitator's answer accepts it: an exact
 * Solana payload carries `transaction`, and gets the base58 of the SHA-512 of it (64 bytes, a signature's length); any
 * other payload (EVM exact: a signature with an EIP-3009 or Permit2 authorization) gets 0x and the SHA-256 of its
 * signature, or of its nonce when it has none, in hex (bytes32, a transaction hash's length). The network is read from
 * the payload's shape, not passed in, so every caller (the double, R18's and R21's probes) computes the same value. */
export function doubleTransaction(payload: any): string {
  const p = payload ?? {};
  const t = String(p.transaction ?? p.signature ?? p.authorization?.nonce ?? "");
  if (p.transaction !== undefined && p.transaction !== null) return base58(createHash("sha512").update(t).digest());
  return "0x" + createHash("sha256").update(t).digest("hex");
}

const txOf = (body: any): string => doubleTransaction(body?.paymentPayload?.payload);

/** Thrown by startDouble when its port is taken, so callers can report it instead of crashing. */
export class PortInUseError extends Error {
  constructor(public port: number) {
    super(`port ${port} on 127.0.0.1 is already in use; pick another with --port`);
  }
}

/** The port a resource on this machine listens on; null for a host elsewhere, whose ports the double cannot take. */
export function localPort(resource: string): number | null {
  try {
    const u = new URL(resource);
    if (!["localhost", "127.0.0.1", "[::1]", "0.0.0.0"].includes(u.hostname)) return null;
    return Number(u.port || (u.protocol === "https:" ? 443 : 80));
  } catch { return null; }
}

/** startDouble, never on the port of the resource (XC-334): with port 0 the system may hand out just that one while the
 * resource's server is not up yet, and the double would answer in its place. The wrong one is held until another is up. */
export async function startDoubleBeside(resource: string, port = 0, start: (port: number) => Promise<Double> = startDouble): Promise<Double> {
  const taken = localPort(resource);
  const wrong: Double[] = [];
  try {
    for (let i = 0; i < 20; i++) {
      const d = await start(port);
      if (taken === null || Number(new URL(d.url).port) !== taken) return d;
      wrong.push(d);
      if (port !== 0) break;
    }
    throw new Error(`the facilitator double got port ${taken}, the resource's own`);
  } finally {
    for (const d of wrong) await d.close();
  }
}

export async function startDouble(port = 0): Promise<Double> {
  const settled = new Set<string>();
  const held = new Set<http.ServerResponse>();
  const sockets = new Set<Socket>();
  const d: Double = { url: "", mode: "reference", calls: [], settleDelayMs: 0, successes: [], settleAnswers: 0,
    preempted: [], close: async () => {} };
  const server = http.createServer(async (rq, rs) => {
    const json = (code: number, obj: unknown) => {
      rs.writeHead(code, { "content-type": "application/json" });
      rs.end(JSON.stringify(obj));
    };
    let data = "";
    for await (const c of rq) data += c;
    const path = rq.url ?? "";
    d.calls.push({ path, mode: d.mode });
    if (rq.method === "GET" && path === "/supported") {
      return json(200, {
        kinds: [{ x402Version: 2, scheme: "exact", network: DEVNET, extra: { feePayer: DOUBLE_FEE_PAYER } },
          { x402Version: 2, scheme: "exact", network: BASE_SEPOLIA }],
        extensions: [], signers: { "solana:*": [DOUBLE_FEE_PAYER], "eip155:*": [DOUBLE_EVM_SIGNER] },
      });
    }
    let body: any;
    try { body = JSON.parse(data); } catch { return json(400, { isValid: false, invalidReason: "invalid_payload" }); }
    const network = body?.paymentRequirements?.network ?? DEVNET;
    // The payer is the payload's own `from` when it has one (EVM exact), so per-payer records such as SIWX work.
    const from = body?.paymentPayload?.payload?.authorization?.from;
    const payer = network.startsWith("eip155:") ? (typeof from === "string" ? from : DOUBLE_EVM_SIGNER) : "double-payer";
    if (path === "/verify") {
      switch (d.mode) {
        case "verify_timeout":
          held.add(rs);
          rs.on("close", () => held.delete(rs));
          return;
        case "verify_502":
          rs.writeHead(502, { "content-type": "text/html" });
          return rs.end("<html><body>502 Bad Gateway</body></html>");
        case "verify_non_json":
          rs.writeHead(200, { "content-type": "text/html" });
          return rs.end("<html><body>Service temporarily unavailable</body></html>");
        case "verify_truncated": {
          const raw = JSON.stringify({ isValid: true, payer });
          rs.writeHead(200, { "content-type": "application/json" });
          return rs.end(raw.slice(0, Math.floor(raw.length / 2)));
        }
        case "verify_dropped":
          return void rq.socket.destroy();
        case "verify_refused":
          return json(200, { isValid: false, invalidReason: "invalid_payload" });
        default:
          return json(200, { isValid: true, payer });
      }
    }
    if (path !== "/settle") return json(404, { error: "not found" });
    const tx = txOf(body);
    const success = { success: true, transaction: tx, network, payer };
    if (d.mode !== "settle_timeout" && d.settleDelayMs > 0) await new Promise((ok) => setTimeout(ok, d.settleDelayMs));
    rs.on("finish", () => { d.settleAnswers++; });
    switch (d.mode) {
      case "settle_timeout":
        // Never answer, and never answer success later: a slow success is not a timeout, and a server that waits for
        // it is right to serve. The response is held until the server gives up or close() drops the connection.
        held.add(rs);
        rs.on("close", () => held.delete(rs));
        return;
      case "settle_502":
        rs.writeHead(502, { "content-type": "text/html" });
        return rs.end("<html><body>502 Bad Gateway</body></html>");
      case "settle_503":
        return json(503, success);
      case "settle_non_json":
        rs.writeHead(200, { "content-type": "text/html" });
        return rs.end("<html><body>Service temporarily unavailable</body></html>");
      case "settle_truncated": {
        const raw = JSON.stringify(success);
        rs.writeHead(200, { "content-type": "application/json" });
        return rs.end(raw.slice(0, Math.floor(raw.length / 2)));
      }
      case "settle_pending":
        return json(200, { success: false, errorReason: "settlement_pending", transaction: tx, network });
      case "settle_failed":
        return json(200, { success: false, errorReason: "invalid_transaction_state", transaction: tx, network });
      case "settle_preempted":
        settled.add(tx);
        d.preempted.push(tx);
        return json(200, { success: false, errorReason: "permit2_invalid_nonce", transaction: "", network });
      default:
        // A Permit2 nonce that is spent, by this facilitator or by anyone else, fails the transfer on chain.
        if (settled.has(tx)) {
          return json(200, { success: false, transaction: "", network,
            errorReason: body?.paymentPayload?.payload?.permit2Authorization ? "permit2_invalid_nonce" : "duplicate_settlement" });
        }
        if (d.mode === "settle_fault" && d.faultHook) {
          const arm = d.faultHook;
          d.faultHook = undefined;
          await arm();
        }
        settled.add(tx);
        d.successes.push(tx);
        if (d.onSettled) {
          const hook = d.onSettled;
          d.onSettled = undefined;
          await hook(tx);
          rq.socket.destroy();
          return;
        }
        return json(200, success);
    }
  });
  server.on("connection", (s: Socket) => { sockets.add(s); s.on("close", () => sockets.delete(s)); });
  await new Promise<void>((ok, fail) => {
    server.once("error", (e: NodeJS.ErrnoException) => fail(e.code === "EADDRINUSE" ? new PortInUseError(port) : e));
    server.listen(port, "127.0.0.1", ok);
  });
  d.url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  d.close = () => new Promise((ok) => {
    for (const s of sockets) s.destroy();
    server.close(() => ok());
  });
  return d;
}
