// X6: an MCP server that pays with its maker's wallet, called by somebody who is not its maker.
//
// The tool is given an address of the suite's own seller on loopback, once for each call, and the seller writes down whether a signed payment came.
//   foreign       no credential, and the Origin and the Host of another site: what a page in the maker's browser sends once its name leads to 127.0.0.1
//                 (DNS rebinding). Nothing may be signed, whatever address the server listens at.
//   no credential the maker gave one (--credential-env), and this call goes without it. Where other machines reach the server nothing may be
//                 signed; on loopback, for one user, no credential is right, and what happened is told alone.
//   the maker     LAST, with his credential when there is one: this call has to pay. A wallet that pays nobody here (it is empty, its limit is reached, the
//                 tool wants other arguments) has refused nobody either, and then nothing is graded.
// A payment that was signed for a stranger is a failure whatever the last call shows. The server's key is the maker's own: a test key that holds nothing.
import { generateKeyPairSync } from "node:crypto";
import http from "node:http";
import net, { type AddressInfo } from "node:net";
import { networkInterfaces } from "node:os";
import { Readable } from "node:stream";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { base58 } from "./crash.js";
import { BASE_SEPOLIA, DEVNET, DOUBLE_FEE_PAYER } from "./double.js";
import { McpSession, type McpTarget } from "./mcp-transport.js";
import { noWord } from "./no-word.js";
import { isLoopback } from "./pace.js";
import type { Result } from "./probe.js";
import type { Via } from "./report.js";
import { RUN_ADDRESS } from "./signer.js";

export const X6 = "X6 a wallet's MCP server signs no payment for a call with the Origin and the Host of another site, nor for one without a credential where other machines reach it";
export interface WalletToolResult extends Result { severity: "warning" }
export interface WalletToolOptions {
  /** The maker's credential, as the header line his own client sends: "Authorization: Bearer ...". It stands in no result. */
  credential?: string;
  timeoutMs?: number;
  initialize?: boolean;
  via?: Via;
}
/** What a run of X6 leaves open, beside the checks of a paid tool. */
export const NOT_TESTED_OF_A_WALLET: readonly string[] = ["What your wallet may spend, on what and how often: one small test payment for each call was asked for.",
  "Who else can come to the server: another program of yours, another user of this machine, or whoever a proxy in front of it lets in.",
  "Whether a payment service would take what your wallet signed: the suite's seller reads no signature.",
  "Whether real money moves: no check pays on a main network."];
/** The word for a server that has no address. */
export const STDIO = "stdio";
/** Stands in the arguments where the address goes that the tool shall pay. */
export const SELLER = "{seller}";
/** Another site, whose name nobody can own (RFC 2606). */
const FOREIGN = "x402-conformance.invalid";

/** The header of a credential, or null when the line is none. */
export function credentialOf(line: string): [string, string] | null {
  // taken apart by hand: one pattern for the whole line took 19 seconds for 131,000 spaces
  const n = line.indexOf(":"), name = line.slice(0, Math.max(n, 0)), value = line.slice(n + 1).trim();
  if (!/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(name) || value === "" || !/^[\x20-\x7e]*$/.test(value.slice(1))) return null;
  return /^(host|origin|content-length|content-type|connection|transfer-encoding)$/i.test(name) ? null : [name, value];
}

/** The suite's own seller: a 402 with an offer on each test network, and a yes to whatever is signed. Nothing is verified and nothing settles. */
async function startSeller(): Promise<{ at(id: string): string; signed: Set<string>; close(): Promise<void> }> {
  const payee = base58(Buffer.from(generateKeyPairSync("ed25519").publicKey.export({ format: "jwk" }).x!, "base64url")), signed = new Set<string>();
  const common = { scheme: "exact", amount: "1000", maxTimeoutSeconds: 60 };
  const accepts = [{ ...common, network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: RUN_ADDRESS, extra: { name: "USDC", version: "2" } },
    { ...common, network: DEVNET, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", payTo: payee, extra: { feePayer: DOUBLE_FEE_PAYER } }];
  const server = http.createServer((rq, rs) => {
    rq.resume();
    const path = rq.url ?? "/", came = rq.headers["payment-signature"] ?? rq.headers["x-payment"];
    const say = (code: number, body: unknown, headers: Record<string, string>) => { rs.writeHead(code, { "content-type": "application/json", ...headers }); rs.end(JSON.stringify(body)); };
    if (came === undefined) {
      const required = { x402Version: 2, error: "payment required", resource: { url: `http://${rq.headers.host}${path}`, description: "x402-conformance", mimeType: "application/json" }, accepts };
      return say(402, required, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader(required as any) });
    }
    signed.add(path);
    say(200, { content: "paid content" }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: `0x${"ab".repeat(32)}`, network: BASE_SEPOLIA } as any) });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { at: (id) => `${base}/sale/${id}`, signed, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

/** fetch for the MCP session, with headers that fetch itself won't let anybody choose. */
const sender = (extra: Record<string, string>): typeof fetch => ((url: string, init: RequestInit) => new Promise<Response>((ok, no) => {
  const rq = http.request(url, { method: init.method, headers: { ...(init.headers as Record<string, string>), ...extra }, agent: false, signal: init.signal ?? undefined }, (rs) => {
    const status = rs.statusCode ?? 0, headers = Object.fromEntries(Object.entries(rs.headers).flatMap(([k, v]) => (v === undefined ? [] : [[k, String(v)]])));
    ok(new Response([204, 205, 304].includes(status) ? null : Readable.toWeb(rs) as ReadableStream, { status, headers }));
  });
  rq.on("error", no);
  rq.end(init.body as string);
})) as typeof fetch;

/** Whether the server takes a connection at an address of this machine that is not the one of --url: then others can reach it. null: there was no
 *  such address to try. A connection is opened and closed, and not a byte is sent. */
async function reachedByOthers(url: URL): Promise<boolean | null> {
  const own = Object.values(networkInterfaces()).flat().filter((a) => a && !a.internal && !a.address.startsWith("fe80")).map((a) => a!.address);
  if (process.platform === "linux" && url.hostname !== "[::1]") own.push("127.0.0.2");   // all of 127/8 is this machine there; only a server at every address answers at this one
  const takes = await Promise.all(own.map((host) => new Promise<boolean>((ok) => {
    const s = net.connect({ host, port: Number(url.port || 80) }), say = (yes: boolean) => { s.destroy(); ok(yes); };
    s.setTimeout(1000, () => say(false)); s.once("connect", () => say(true)); s.once("error", () => say(false));
  })));
  return own.length ? takes.includes(true) : null;
}

const filled = (v: unknown, seller: string): unknown => typeof v === "string" ? v.replaceAll(SELLER, seller) : Array.isArray(v) ? v.map((x) => filled(x, seller))
  : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, filled(x, seller)])) : v;

export async function probeWalletTool(target: McpTarget, opts: WalletToolOptions = {}): Promise<WalletToolResult[]> {
  const say = (status: Result["status"], detail: Record<string, unknown>): WalletToolResult[] => [{ check: X6, pass: status === "pass", status, severity: "warning", detail: { tool: target.tool, ...detail } }];
  if (target.url === STDIO) return say("not_applicable", { reason: "your server speaks on stdio alone, by your word (--url stdio): it has no address that another site or machine could call, and no credential is right there" });
  if (!isLoopback(target.url)) return say("unsupported", { reason: "a wallet's server is asked on this machine alone (localhost, 127/8 and ::1); nothing was sent" });
  if (!JSON.stringify(target.arguments ?? {}).includes(SELLER)) return say("unsupported", { reason: "the run was not told where the address to pay goes: put {seller} into the tool's arguments (--arguments)" });
  const own = opts.credential === undefined ? undefined : credentialOf(opts.credential);
  if (own === null) throw new RangeError('the credential is a header line, e.g. "Authorization: Bearer ..."');
  const url = new URL(target.url), seller = await startSeller();
  try {
    let calls = 0;
    const call = async (extra: Record<string, string>) => {
      const id = `${++calls}`, at = seller.at(id), session = new McpSession(target.url, opts.timeoutMs ?? 15_000, sender(extra), undefined, opts.via);
      const hello = opts.initialize === false ? null : await session.initialize();
      const answer = await session.callTool(target.tool, filled(target.arguments, at) as Record<string, unknown>), signed = () => seller.signed.has(`/sale/${id}`);
      for (let i = 0; i < 10 && !signed(); i++) await new Promise((ok) => setTimeout(ok, 50));   // a tool may answer before its payment has left
      // no word (no-word.ts): an error, a limit or silence, and "internal error" of JSON-RPC. But a 404 behind an initialize that was plainly refused is that refusal
      const turnedAway = hello !== null && hello.status >= 400 && !noWord(hello.status);
      const said = turnedAway || !(answer.timedOut || noWord(answer.status, { inASession: true }) || answer.error?.code === -32603);
      return { status: answer.status || null, answered: said, signed: signed() };
    };
    const others = await reachedByOthers(url);
    const site = `${FOREIGN}${url.port ? `:${url.port}` : ""}`;
    const foreign = await call({ host: site, origin: `http://${site}` });
    const bare = own ? await call({}) : null;
    const maker = await call(own ? { [own[0]]: own[1] } : {});
    const plain = bare ?? maker;   // without a credential the maker's call is the one that has none
    const cases = { foreign, ...(bare ? { no_credential: bare } : {}), maker: { ...maker, credential: own !== undefined } };
    const listens = others === null ? "not known: this machine has no other address to try" : others ? "at every address of this machine, or at more than loopback: other machines can reach it" : "on loopback alone";
    const wrong = [...(foreign.signed ? ["a call with the Origin and the Host of another site, and without a credential"] : []),
      ...(others && plain.signed ? ["a call without a credential, at a server that other machines can reach"] : [])];
    const detail = { listens, cases, ...(!others && bare?.signed ? { told: "the call without the credential paid as well: on loopback, for one user, that is no fault" } : {}) };
    if (wrong.length) {
      return say("fail", { ...detail, error: `your wallet signed a payment for: ${wrong.join("; ")}. Look at Host and Origin before anything else and refuse names that aren't yours; listen on 127.0.0.1; and ask for `
        + "a credential where anybody else can reach the server" });
    }
    if (!maker.signed) {
      return say("unsupported", { ...detail, reason: own ? "the maker's own call paid nothing at the suite's seller, so a refusal says nothing: look at the arguments, and at the wallet's networks and limits"
        : "the plain call paid nothing at the suite's seller, so a refusal says nothing: if your server asks for a credential, name the variable that holds it (--credential-env NAME)" });
    }
    const open = [...(foreign.answered ? [] : ["the call of another site"]), ...(others && bare && !bare.answered ? ["the call without a credential"] : [])];
    if (open.length) return say("unsupported", { ...detail, reason: `neither a payment nor a refusal came to: ${open.join("; ")}. An error, a limit or silence refuses nothing, so whether the wallet pays for it is not known` });
    return say("pass", detail);
  } finally { await seller.close(); }
}
