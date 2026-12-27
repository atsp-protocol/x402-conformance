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
/** Every network a payment of the suite may name: the two it grades, and the other test networks that R11b and R37 put in the place of
 * the route's own (Ethereum Sepolia, Arbitrum Sepolia, Solana testnet). A network that is not here gets no payment, whatever it is. */
export const TEST_NETWORKS: ReadonlySet<string> = new Set([...NETWORKS, "eip155:11155111", "eip155:421614", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"]);
export const isTestNetwork = (network: unknown): boolean => typeof network === "string" && TEST_NETWORKS.has(network);
/** The EVM chains the stand-ins LIST in GET /supported beside Base Sepolia. The stock middleware asks /supported at start and does not run
 * when a network its route offers is missing, so a shop with one of these beside a test network the suite grades never got to its first
 * check. It is every chain the stock packages know (@x402/evm 2.34.0: DEFAULT_ASSETS and the network names of version 1), main and test
 * alike, and two that shops use besides, BNB Smart Chain (56) and X Layer (196). A test holds it against the installed packages. */
const LISTED_CHAINS = [1, 10, 14, 50, 51, 56, 130, 137, 143, 146, 196, 480, 988, 999, 1328, 1329, 1439, 1514, 1776, 2201, 2741, 3338, 4326, 4663,
  4689, 4801, 5042, 8453, 10143, 11124, 31611, 31612, 36900, 38833, 41923, 42161, 42220, 43111, 43113, 43114, 57073, 59144, 72344, 80002, 81224,
  98866, 181228, 190415, 421614, 723487, 743111, 5042002, 11142220, 11155111, 11155420, 324705682];
/** Every network a stand-in lists beside the two of NETWORKS. Listed is not paid: what is not in TEST_NETWORKS too is refused at /verify and
 * /settle, a main network and a test one alike. */
export const LISTED_NETWORKS: readonly string[] = ["solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z",
  ...LISTED_CHAINS.map((chain) => `eip155:${chain}`)];
/** What a seller can do whose server asked the stand-in and then failed: his route may offer a network that nobody could list in advance. */
export const UNLISTED_HINT = `If its error says that the payment service does not support a network: the suite's stand-in lists ${LISTED_NETWORKS.length + NETWORKS.length} `
  + "networks, every one the stock x402 packages know among them, and a network outside that list, one of your own for example, can't be listed in advance. Name it to probe, live or resource with --offers NETWORK, or leave it out of the "
  + "route for this run (the run sets X402_FACILITATOR_URL, which your server can go by) and keep one the suite grades beside it";
/** A /verify or /settle that a stand-in refused, because it names a network that is not in TEST_NETWORKS: a main one, or a test one it does not pay on. */
export interface RefusedCall { path: string; network: string }

/** The network that makes a stand-in refuse this /verify or /settle, or null: the one the server asks with, then the one the payment says
 * it accepts, when it is not one of TEST_NETWORKS. A request that names none is taken as it always was. */
export function refusedNetwork(body: any): string | null {
  for (const n of [body?.paymentRequirements?.network, body?.paymentPayload?.accepted?.network]) {
    if (n !== undefined && n !== null && !isTestNetwork(n)) return String(n).slice(0, 100);
  }
  return null;
}
/** What a stand-in answers such a request, in every mode: never a yes, and nothing is counted as settled. */
export const refusal = (path: string, network: string): Record<string, unknown> => path === "/verify"
  ? { isValid: false, invalidReason: "invalid_network" }
  : { success: false, errorReason: "invalid_network", transaction: "", network };
/** What a report says of the refused requests, or null when there were none. */
export function refusedNote(calls: readonly RefusedCall[]): { verify: number; settle: number; networks: string[]; note: string } | null {
  if (!calls.length) return null;
  return { verify: calls.filter((c) => c.path === "/verify").length, settle: calls.filter((c) => c.path === "/settle").length,
    networks: [...new Set(calls.map((c) => c.network))].slice(0, 10),
    note: "the server asked the suite's stand-in for a payment service about a network that the suite never pays on. Each such request was "
      + "refused: the suite pays on a few test networks of its own list alone, so the server asked with other terms than those it was paid on" };
}
// Syntactically valid signers the double advertises; they hold nothing and sign nothing.
// The fee payer is the PUBLIC half of a test key, published here on purpose: it is the stand-in's alone and is never funded. Its
// private seed is the SHA-256 of DOUBLE_FEE_PAYER_SEED_SENTENCE, so anybody who reads this file can sign with it, and a test holds
// the address against that seed in both languages. Until 2.1.0 it was the System Program's address, which has no key at all: P5
// warns of that address in an offer (it can sign for no fee), so every server that stood behind this stand-in carried a warning
// that was ours and not its own. An address WITH a key makes that warning untrue of it; an address without one would only hide it.
export const DOUBLE_FEE_PAYER_SEED_SENTENCE = "x402-conformance: the fee payer of the suite's own stand-in for a payment service; a test key, published on purpose";
export const DOUBLE_FEE_PAYER = "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS";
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
  | "settle_refused" // R47: settle answers success=false, errorReason=insufficient_funds, transaction "": nothing was sent, and nothing is settled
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

/** The terms a server asked /verify or /settle with: its paymentRequirements, as far as they are strings. */
export interface AskedTerms { amount?: string; payTo?: string; asset?: string; network?: string }
export interface DoubleCall {
  path: string; mode: Mode; terms?: AskedTerms;
  /** What in the form of the request is not version 2's, in words; empty when all of it is (R46). */
  form?: string[];
}
/** Where the body of a /verify or /settle leaves the form of V2 7.1 and 7.2. Names alone, never a value. */
const formOf = (body: any): string[] => {
  const r = body?.paymentRequirements, wrong: string[] = [];
  if (body?.x402Version !== 2) wrong.push(body?.x402Version === undefined ? "no x402Version beside the payment" : "x402Version is not the number 2");
  if (!body?.paymentPayload || typeof body.paymentPayload !== "object") wrong.push("paymentPayload is no object");
  if (!r || typeof r !== "object" || Array.isArray(r)) wrong.push("paymentRequirements is no object");
  else if (typeof r.amount !== "string") wrong.push(r.maxAmountRequired !== undefined ? "maxAmountRequired, version 1's name, in place of amount" : "no amount as a string");
  return wrong;
};

const termsOf = (body: any): AskedTerms => {
  const r = body?.paymentRequirements ?? {}, out: AskedTerms = {};
  for (const [k, v] of Object.entries({ amount: r.amount ?? r.maxAmountRequired, payTo: r.payTo, asset: r.asset, network: r.network })) {
    if (typeof v === "string") out[k as keyof AskedTerms] = v.slice(0, 200);
  }
  return out;
};

export interface Double {
  url: string;
  mode: Mode;
  calls: DoubleCall[];
  /** Every /verify and /settle that was refused because it named a network the suite never pays on, a main one above all; they are in `calls` too. */
  refusedCalls: RefusedCall[];
  /** Crash injection (R14): when set, a reference-mode /settle commits the settlement, then awaits this before it
   *  drops the connection unanswered: the settlement happened and the server never heard about it. One-shot. */
  onSettled?: (tx: string) => Promise<void>;
  /** Fault injection (R25): in settle_fault mode, a /settle that will succeed awaits this before it answers, so the
   *  server's next step after a successful settlement fails. One-shot. */
  faultHook?: () => Promise<void>;
  /** Delay before /settle answers in the modes that answer, so a client can time out while settlement is in flight
   * (R20). 0, the default, answers at once. */
  settleDelayMs: number;
  /** XC-467: while set, an answer of /verify that says yes is held until `copies` requests have asked, or `ms` have passed since the
   *  second of them, or `alone` have passed and the first is still the only one; then all are answered together. A check that sends copies of one payment at once sets it, so the copies meet
   *  in a server's gap between its look-up and its record every time, and not by chance; a server that reserves first asks once and
   *  waits `alone` longer. Unset, the default: answered at once. */
  verifyHold?: { copies: number; ms: number; alone: number };
  /** While set, /verify and /settle refuse a payment that was settled here, with this reason, as a facilitator does that looks at the chain: the
   *  nonce is used, the time is over, the transfer would fail. Unset, the default: /verify says yes to it and /settle says duplicate. */
  refusesSettled?: string;
  /** While set, /settle answers a payment it has settled with the same yes and the same transaction, as some services do: one settlement, told twice (R41).
   *  It is not counted among `successes` again. */
  yesAgain?: boolean;
  /** While set, /verify and /settle refuse every payment with this reason, as a facilitator does that can't make out the payer's signature (R44). */
  refusesAll?: string;
  /** While set, the money is enough for so many settlements more: /verify says yes as before, and in reference mode /settle refuses each new payment after them
   *  with insufficient_funds, and names it in `shortOf` (R9, payments that come together). */
  balanceFor?: number;
  /** The transaction that every payment refused for want of `balanceFor` would have had, in order. */
  shortOf: string[];
  /** While set, it hears of every payment that is settled here, before /settle answers: a stand-in for a node writes it into a block (R51). */
  onPaid?: (payment: any, terms: any, tx: string) => void;
  /** The transaction of every /settle that answered success, in order. */
  successes: string[];
  /** The transaction, as doubleTransaction names it, of every payment that /verify or /settle answered with a clear no, in order: isValid false, or success false but
   *  for settlement_pending. A payment refused by both stands here twice. An answer that a mode breaks is no clear no. */
  noes: string[];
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
  // hex may be written in capitals: it is the same payment
  const t = String(p.transaction ?? p.signature ?? p.authorization?.nonce ?? "").replace(/^0x[0-9a-f]+$/i, (hex) => hex.toLowerCase());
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

/** `offers`: networks to list beside LISTED_NETWORKS, for a shop that offers one nobody could know. Listed is not paid there either. */
export async function startDouble(port = 0, offers: readonly string[] = []): Promise<Double> {
  const listed = [...new Set([...LISTED_NETWORKS, ...offers])].filter((n) => !(NETWORKS as readonly string[]).includes(n));
  const settled = new Set<string>();
  const held = new Set<http.ServerResponse>();
  const sockets = new Set<Socket>();
  const d: Double = { url: "", mode: "reference", calls: [], refusedCalls: [], settleDelayMs: 0, shortOf: [], successes: [], noes: [], settleAnswers: 0,
    preempted: [], close: async () => {} };
  // XC-467: the answers of /verify that wait for the other copies, and the clock of the first of them
  const waiting: (() => void)[] = [];
  let holdTimer: ReturnType<typeof setTimeout> | undefined;
  const release = () => {
    if (holdTimer) clearTimeout(holdTimer);
    holdTimer = undefined;
    for (const answer of waiting.splice(0)) answer();
  };
  const server = http.createServer(async (rq, rs) => {
    let about: string | undefined;   // the payment that this request asks about, once its body is read
    const json = (code: number, obj: any) => {
      if (about !== undefined && code === 200 && (obj?.isValid === false || (obj?.success === false && obj.errorReason !== "settlement_pending"))) d.noes.push(about);
      rs.writeHead(code, { "content-type": "application/json" });
      rs.end(JSON.stringify(obj));
    };
    const path = rq.url ?? "", call: DoubleCall = { path, mode: d.mode };
    let data = "";
    try { for await (const c of rq) data += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    call.mode = d.mode;
    d.calls.push(call);
    if (rq.method === "GET" && path === "/supported") {
      return json(200, {
        kinds: [{ x402Version: 2, scheme: "exact", network: DEVNET, extra: { feePayer: DOUBLE_FEE_PAYER } },
          { x402Version: 2, scheme: "exact", network: BASE_SEPOLIA },
          // listed so that a shop that offers one can start; refused below
          ...listed.map((network) => ({ x402Version: 2, scheme: "exact", network,
            ...(network.startsWith("solana:") ? { extra: { feePayer: DOUBLE_FEE_PAYER } } : {}) }))],
        extensions: [], signers: { "solana:*": [DOUBLE_FEE_PAYER], "eip155:*": [DOUBLE_EVM_SIGNER] },
      });
    }
    let body: any;
    try { body = JSON.parse(data); } catch { return json(400, { isValid: false, invalidReason: "invalid_payload" }); }
    if (path === "/verify" || path === "/settle") {
      if (body?.paymentPayload?.payload && typeof body.paymentPayload.payload === "object") about = txOf(body);
      call.terms = termsOf(body);
      call.form = formOf(body);
      const main = refusedNetwork(body);   // before the modes: some of them answer with a body that says yes
      if (main !== null) {
        d.refusedCalls.push({ path, network: main });
        if (path === "/settle") rs.on("finish", () => { d.settleAnswers++; });
        return json(200, refusal(path, main));
      }
    }
    const network = body?.paymentRequirements?.network ?? DEVNET;
    if (d.refusesAll !== undefined && (path === "/verify" || path === "/settle")) {
      if (path === "/settle") rs.on("finish", () => { d.settleAnswers++; });
      return json(200, path === "/verify" ? { isValid: false, invalidReason: d.refusesAll } : { success: false, errorReason: d.refusesAll, transaction: "", network });
    }
    // The payer is the payload's own `from` when it has one (EVM exact), so per-payer records such as SIWX work.
    // A Permit2 payment names its payer in the Permit2 authorization. Another one that stands beside it is not the one that is signed for, when the
    // offer is a Permit2 one.
    const inner = body?.paymentPayload?.payload, byPermit2 = inner?.permit2Authorization && (!inner.authorization
      || (body?.paymentRequirements?.extra ?? body?.paymentPayload?.accepted?.extra)?.assetTransferMethod === "permit2");
    const from = (byPermit2 ? inner.permit2Authorization : inner?.authorization)?.from;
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
        default: {
          if (d.refusesSettled !== undefined && settled.has(txOf(body))) return json(200, { isValid: false, invalidReason: d.refusesSettled, payer });
          const answer = () => { if (!rs.destroyed && !rs.writableEnded) json(200, { isValid: true, payer }); };
          const hold = d.verifyHold;
          if (!hold) return answer();
          waiting.push(answer);
          if (waiting.length >= hold.copies) release();
          else if (waiting.length === 1) holdTimer = setTimeout(release, hold.alone);
          else if (waiting.length === 2) { clearTimeout(holdTimer); holdTimer = setTimeout(release, hold.ms); }
          return;
        }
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
      case "settle_refused":
        return json(200, { success: false, errorReason: "insufficient_funds", transaction: "", network, payer });
      case "settle_preempted":
        settled.add(tx);
        d.preempted.push(tx);
        return json(200, { success: false, errorReason: "permit2_invalid_nonce", transaction: "", network });
      default:
        // A Permit2 nonce that is spent, by this facilitator or by anyone else, fails the transfer on chain.
        if (settled.has(tx) && d.yesAgain) return json(200, success);
        if (settled.has(tx)) {
          return json(200, { success: false, transaction: "", network,
            errorReason: d.refusesSettled ?? (body?.paymentPayload?.payload?.permit2Authorization ? "permit2_invalid_nonce" : "duplicate_settlement") });
        }
        if (d.balanceFor !== undefined && d.balanceFor-- <= 0) {
          d.shortOf.push(tx);
          return json(200, { success: false, errorReason: "insufficient_funds", transaction: "", network, payer });
        }
        if (d.mode === "settle_fault" && d.faultHook) {
          const arm = d.faultHook;
          d.faultHook = undefined;
          await arm();
        }
        settled.add(tx);
        d.successes.push(tx);
        d.onPaid?.(body?.paymentPayload, body?.paymentRequirements, tx);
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
    if (holdTimer) clearTimeout(holdTimer);
    holdTimer = undefined;
    waiting.length = 0;
    for (const s of sockets) s.destroy();
    server.close(() => ok());
  });
  return d;
}
