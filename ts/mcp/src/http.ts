// x402-conformance-mcp-http: the read-only agent tools over Streamable HTTP, for a hosted deployment.
//
//   PORT=8080 node dist/src/http.js
//
// Only AGENT_TOOLS are served: the facilitator double and the probe need to reach YOUR server on YOUR machine,
// which a hosted process cannot do. Every outbound request goes through guardedFetch (installed as the global fetch
// for this dedicated process): http(s) only, no credentials in the URL, no redirects, and no private, loopback,
// link-local or metadata address. Volume is never refused (XC-313): only clear abuse is limited, and each limit is
// logged, never with an address or a URL.
import { lookup } from "node:dns/promises";
import { readFileSync } from "node:fs";
import { createServer as createHttpServer, type IncomingMessage, type ServerResponse } from "node:http";
import { isIP } from "node:net";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { createServer } from "./server.js";
import { request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";
import { answeredByTheHostedService, type Via } from "x402-conformance-svm";
import { AGENT_TOOLS, ALSO_HOSTED, checkPaymentRequiredTool, isHttp } from "./tools.js";
import { handleCheck } from "./check-http.js";
import { CODE_HEADER, callerGone, runStop, unexpected } from "./charge.js";
import { LIMITED, refusal, requestId, requestIds, sendRefusal } from "./refusal.js";
import { createPaidTier, handleFullRun, inRunQueue, paidConfigFromEnv, paymentRule, registerPaidTool, type PaidConfig, type PaidTier } from "./paid.js";
import { OAUTH_PATHS, bearer, handleOAuth, oauthConfigFromEnv, unauthorized, type OAuthConfig } from "./oauth.js";

// XC-309: OAuth sign-in beside anonymous access, only when the owner configured it (oauthConfigFromEnv). Without it,
// every request is served exactly as before, an Authorization header included.
let oauth: OAuthConfig | null = null;
// A report made in this process says that it was hosted (XC-387): the check tool, GET /check and the paid run alike.
process.env.X402CONF_RUN_AS = "hosted";
// Its buyer_facts says "hosted" only under the project's own public address (XC-407). The front Worker hands that address on in two
// settings: the paid tier's, which is left out when that tier is off, and the coordinator's. A copy of this server that somebody
// else runs has another address, or none, and says what every other report says, self_reported.
// The address is read from agent/index.json, which ships with this server and is generated from deploy/cloudflare/hosts.json.
const index: { entry_points: { url?: string }[] } = JSON.parse(readFileSync(new URL("../agent/index.json", import.meta.url), "utf8"));
export const OUR_HOST = new URL(index.entry_points.find((e) => e.url?.endsWith("/mcp"))!.url!).host;
export const isOurs = (base: string | undefined): boolean => { try { const u = new URL(base ?? ""); return u.protocol === "https:" && u.host === OUR_HOST; } catch { return false; } };
if ([process.env.X402_PAID_PUBLIC_BASE, process.env.X402_COORDINATOR_URL].some(isOurs)) answeredByTheHostedService();
export function setOAuth(cfg: OAuthConfig | null): void { oauth = cfg; }

// The hosted set: the read-only agent tools except x402_demo, which starts a server on loopback that this process
// would then have to reach, and the outbound guard refuses every loopback address (a hosted demo is not a live run).
// The one that sends requests to a target waits its turn, as GET /check does (XC-341).
export const HOSTED_TOOLS = [...AGENT_TOOLS, ...ALSO_HOSTED].filter((t) => t.name !== "x402_demo").map((t) => t.name !== checkPaymentRequiredTool.name ? t
  : { ...t, run: (args: any, via: Via) => isHttp(args.url) ? inRunQueue(args.url, () => t.run(args, via)) : t.run(args, via) });

// The real fetch, captured here: installGuard replaces the global, so the guard must never call the global itself.
let send: (url: URL, init: any) => Promise<Response> = nodeSend;
/** Tests only: replace what actually sends a request. */
export function setSendForTests(fn: typeof send): void { send = fn; }
let resolveHost: (host: string) => Promise<string[]> = async (host) => (await lookup(host, { all: true })).map((a) => a.address);
/** Tests only: replace name resolution. */
export function setResolveForTests(fn: typeof resolveHost): void { resolveHost = fn; }

/** The most an outbound answer's body may hold (XC-317): 1 MiB, as the Python path reads. A target that answers more
 * is cut off at the cap, so a hostile or broken target cannot exhaust the hosted process. */
export const MAX_OUTBOUND_BODY = 1 << 20;

/** The error an outbound answer over the cap ends in: the check that sent the request is not graded, never passed. */
export class OutboundTooLarge extends Error {
  constructor(readonly cap = MAX_OUTBOUND_BODY) {
    super(`the answer is larger than ${cap} bytes, the hosted cap: the connection was closed and the check is not graded`);
    this.name = "OutboundTooLarge";
  }
}

/** Send one request with node:http(s), never following a redirect, connecting through the given lookup; the answer
 * comes back as a fetch Response. Used instead of the global fetch, which installGuard replaces. The body is read up
 * to MAX_OUTBOUND_BODY; past it the connection is destroyed and the request fails with OutboundTooLarge. */
export function nodeSend(url: URL, init: any, cap = MAX_OUTBOUND_BODY): Promise<Response> {
  // the TLS handshake names a host by its name alone: an address goes without one, and a URL writes an IPv6 address in brackets
  const servername = isIP(url.hostname.replace(/^\[|\]$/g, "")) ? "" : url.hostname;
  return new Promise((resolve, reject) => {
    const req = (url.protocol === "https:" ? httpsRequest : httpRequest)(url, {
      method: init.method ?? "GET", headers: init.headers ? Object.fromEntries(new Headers(init.headers)) : {},
      lookup: init.lookup, servername, signal: init.signal, agent: init.agent,
    }, (res) => {
      const chunks: Buffer[] = [];
      let size = 0, over = false;
      res.on("data", (c: Buffer) => {
        if (over) return;
        size += c.length;
        if (size > cap) {
          over = true;
          reject(new OutboundTooLarge(cap));
          res.destroy();
          req.destroy();
          return;
        }
        chunks.push(c);
      });
      res.on("end", () => {
        if (over) return;
        const headers = new Headers();
        for (const [k, v] of Object.entries(res.headers)) {
          if (Array.isArray(v)) v.forEach((x) => headers.append(k, x)); else if (v !== undefined) headers.set(k, String(v));
        }
        const status = res.statusCode ?? 0;
        const body = status === 204 || status === 304 ? null : Buffer.concat(chunks);
        resolve(new Response(body, { status, statusText: res.statusMessage, headers }));
      });
      res.on("error", reject);
    });
    req.on("error", reject);
    if (init.body !== undefined && init.body !== null) req.write(init.body);
    req.end();
  });
}

/** A connection lookup that always returns the address the guard checked, so a second DNS answer cannot redirect it. */
export function pinnedLookup(address: string) {
  const family = isIP(address);
  return (_host: string, opts: any, cb: (...a: any[]) => void) =>
    opts && opts.all ? cb(null, [{ address, family }]) : cb(null, address, family);
}

const MAX_BODY = 1 << 20;
const WINDOW_MS = 60_000;
/** More than this many requests a minute from one client is abuse, not volume (XC-313). */
export const MAX_PER_WINDOW = 600;

let logLimit = (line: string): void => { process.stderr.write(`x402-conformance-mcp-http: ${line}\n`); };
/** Tests only: read what is logged. */
export function setLimitLogForTests(fn: typeof logLimit): void { logLimit = fn; }

/** True for an address a hosted probe must never reach: loopback, private, link-local, metadata, multicast. */
export function isPrivateAddress(address: string): boolean {
  const family = isIP(address);
  if (family === 4) {
    const [a, b] = address.split(".").map(Number);
    return a === 0 || a === 10 || a === 127 || (a === 100 && b >= 64 && b <= 127) ||
      (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) ||
      (a === 192 && b === 0) || (a === 198 && (b === 18 || b === 19)) || a >= 224;
  }
  if (family !== 6) return true;  // not an address: refuse
  // IPv6 by ALLOW-list: only global unicast 2000::/3 may be reached, and inside it not the ranges that embed or tunnel
  // an IPv4 address or are not routable. Everything else is refused: ::/96 and ::ffff:0:0/96 (IPv4-compatible and
  // -mapped), 64:ff9b::/96 and 64:ff9b:1::/48 (NAT64), 100::/64 (discard), fc00::/7, fe80::/10, ff00::/8, ::, ::1.
  const h = hextets(address);
  if (!h || (h[0] & 0xe000) !== 0x2000) return true;
  if (h[0] === 0x2002) return true;                                  // 6to4: embeds an IPv4 address
  if (h[0] === 0x2001 && h[1] === 0) return true;                    // Teredo 2001::/32: embeds an IPv4 address
  if (h[0] === 0x2001 && h[1] === 0x0db8) return true;               // documentation 2001:db8::/32
  if (h[0] === 0x2001 && (h[1] & 0xfff0) === 0x0010) return true;    // ORCHID 2001:10::/28
  if (h[0] === 0x2001 && (h[1] & 0xfff0) === 0x0020) return true;    // ORCHIDv2 2001:20::/28
  if (h[0] === 0x3fff && (h[1] & 0xf000) === 0) return true;         // documentation 3fff::/20
  return false;
}

/** The eight 16-bit groups of an IPv6 address (with "::" expanded and a dotted IPv4 tail folded in), or null. */
export function hextets(address: string): number[] | null {
  let s = address.toLowerCase().split("%")[0];
  const v4 = s.match(/(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (v4) {
    const n = v4.slice(1).map(Number);
    if (n.some((x) => x > 255)) return null;
    s = s.slice(0, v4.index) + ((n[0] << 8) | n[1]).toString(16) + ":" + ((n[2] << 8) | n[3]).toString(16);
  }
  const halves = s.split("::");
  if (halves.length > 2) return null;
  const part = (x: string) => (x ? x.split(":") : []);
  const head = part(halves[0]), tail = halves.length === 2 ? part(halves[1]) : [];
  const fill = halves.length === 2 ? 8 - head.length - tail.length : 0;
  if (fill < 0 || (halves.length === 1 && head.length !== 8)) return null;
  const all = [...head, ...Array(fill).fill("0"), ...tail];
  if (all.length !== 8 || all.some((x) => !/^[0-9a-f]{1,4}$/.test(x))) return null;
  return all.map((x) => parseInt(x, 16));
}

/** fetch with a host policy: http(s) only, no credentials, no redirects, and every resolved address public. */
export async function guardedFetch(input: string | URL | Request, init: RequestInit = {}): Promise<Response> {
  const stop = runStop.getStore();   // a paid run that is stopped sends nothing more, and its open request ends (XC-405)
  if (stop) {
    stop.throwIfAborted();
    init = { ...init, signal: init.signal ? AbortSignal.any([init.signal, stop]) : stop };
  }
  const refuse = (what: string, why: string): Error => {
    logLimit(`limited: the outbound guard refused a request (${why})`);   // never the URL or the host
    return new Error(what);
  };
  const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
  if (!["http:", "https:"].includes(url.protocol)) throw refuse(`refused ${url.protocol}: http or https only`, "not http or https");
  if (url.username || url.password) throw refuse("refused a URL carrying credentials", "credentials in the URL");
  // The paid tier's facilitator (XC-281): its exact origin was fixed by the operator at start, never by a caller.
  if (trusted.has(url.origin)) return send(url, { ...init, redirect: "manual" });
  const host = url.hostname.replace(/^\[|\]$/g, "");
  const addresses = isIP(host) ? [host] : await resolveHost(host);
  if (!addresses.length) throw new Error(`refused ${host}: it resolves to nothing`);
  for (const a of addresses) {
    if (isPrivateAddress(a)) throw refuse(`refused ${host}: it resolves to a private or local address`, "a private or local address");
  }
  // connect to the address just checked (not to a fresh DNS answer), with the original host for TLS and Host; on a
  // connection of its own, because one that is kept open for the next request holds this one's URL in memory (XC-387)
  return send(url, { ...init, redirect: "manual", lookup: pinnedLookup(addresses[0]), agent: false });
}

const trusted = new Set<string>();
let paidTier: PaidTier | null = null;
/** Serve the paid tier (XC-281), or none; its facilitator's origin becomes the one origin the guard trusts. */
export function setPaidTier(t: PaidTier | null): void {
  trusted.clear();
  paidTier = t;
  if (t) for (const o of t.trustedOrigins) trusted.add(o);
}

/** Build the paid tier from its settings and serve it. The facilitator's origin is trusted first, so reading its
 * /supported at start goes through the same path as every later /verify and /settle. */
export async function loadPaidTier(cfg: PaidConfig | null): Promise<void> {
  setPaidTier(null);
  if (!cfg) return;
  trusted.add(new URL(cfg.facilitator).origin);
  trusted.add(new URL(cfg.freeRunRecord).origin);
  try {
    setPaidTier(await createPaidTier(cfg));
  } catch (e) {
    trusted.clear();
    throw e;
  }
}

/** Make guardedFetch the process's fetch. The remote entry is dedicated to this server, so nothing else is affected. */
export function installGuard(): void {
  globalThis.fetch = guardedFetch as typeof fetch;
}

const windows = new Map<string, { start: number; n: number }>();

/** Whether one more request of `client` is served: MAX_PER_WINDOW in a window of a minute that opens with its first
 * request. Passing it is logged once a window. Exported for the test; the server calls it per request. */
export function allowed(client: string, now = Date.now()): boolean {
  let w = windows.get(client);
  if (!w || now - w.start >= WINDOW_MS) {
    if (windows.size > 10_000) for (const [k, v] of windows) if (now - v.start >= WINDOW_MS) windows.delete(k);
    w = { start: now, n: 0 };
    windows.set(client, w);
  }
  w.n++;
  if (w.n === MAX_PER_WINDOW + 1) logLimit(`limited: one client passed ${MAX_PER_WINDOW} requests in a minute`);
  return w.n <= MAX_PER_WINDOW;
}

async function body(req: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const c of req) {
    size += (c as Buffer).length;
    if (size > MAX_BODY) throw new Error("body too large");
    chunks.push(c as Buffer);
  }
  if (!chunks.length) return undefined;
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function cors(res: ServerResponse): void {
  res.setHeader("access-control-allow-origin", "*");
  res.setHeader("access-control-allow-headers", "content-type, accept, authorization, mcp-session-id, mcp-protocol-version, x-request-id");
  res.setHeader("access-control-allow-methods", "POST, GET, DELETE, OPTIONS");
  res.setHeader("access-control-expose-headers", "mcp-session-id, mcp-protocol-version, retry-after, x-request-id, x-ran");
}

/** The caller's address for the rate limit. Behind Cloudflare (TRUST_PROXY=cloudflare), the address Cloudflare reports
 * in CF-Connecting-IP; otherwise the socket's peer. The header is never trusted unless the operator says so. */
export function clientAddress(req: IncomingMessage, trust = process.env.TRUST_PROXY): string {
  const h = req.headers["cf-connecting-ip"];
  if (trust === "cloudflare" && typeof h === "string" && isIP(h.trim())) return h.trim();
  return req.socket.remoteAddress ?? "unknown";
}

/** Every request runs under its id: the front Worker's, or one made here. Every answer carries it (XC-358). */
export function handler(req: IncomingMessage, res: ServerResponse): void {
  const id = requestId(req.headers["x-request-id"]);
  res.setHeader("x-request-id", id);
  requestIds.run(id, () => serve(req, res));
}

function serve(req: IncomingMessage, res: ServerResponse): void {
  cors(res);
  if (req.method === "OPTIONS") { res.writeHead(204).end(); return; }
  if (req.method === "GET" && (req.url ?? "/") === "/healthz") { res.writeHead(200, { "content-type": "text/plain" }).end("ok"); return; }
  // One count for everything a client asks, but for the GET stream a standard MCP client opens and never uses: that has
  // a count of its own, so a hundred agents behind one address are not limited by it, and a flood of them still is.
  const stream = req.method === "GET" && (req.url ?? "/").split("?")[0] === "/mcp";
  if (!allowed(clientAddress(req) + (stream ? " stream" : ""))) {
    sendRefusal(res, refusal(LIMITED, { error: `limited: more than ${MAX_PER_WINDOW} requests a minute from one client`,
      notDone: "no tool was called, no check was run and nothing was charged", retryAfterS: 60 }, { rpc: -32000 }));
    return;
  }
  const path = (req.url ?? "/").split("?")[0];
  if (oauth && OAUTH_PATHS.includes(path)) {
    const cfg = oauth;
    void handleOAuth(cfg, req, res).catch(() => {
      if (!res.headersSent) res.writeHead(500, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: "server_error" }));
    });
    return;
  }
  if (oauth && bearer(oauth, req) === null) { unauthorized(oauth, res); return; }
  if (req.method === "GET" && path === "/check") { void handleCheck(req, res); return; }
  if (paidTier && req.method === "GET" && (req.url ?? "").split("?")[0] === "/full-run") {
    const tier = paidTier;
    void handleFullRun(req, res, tier).catch((e: unknown) => {
      const paid = req.headers["payment-signature"] !== undefined || req.headers[CODE_HEADER] !== undefined;
      const body = unexpected(e, paid);
      if (!res.headersSent) res.writeHead(500, { "content-type": "application/json", "cache-control": "no-store", "retry-after": String(body.retry_after_s) });
      res.end(JSON.stringify(body));
    });
    return;
  }
  const caller = { arrived: Date.now(), gone: callerGone(res) };
  void (async () => {
    const server = createServer(HOSTED_TOOLS);
    if (paidTier) registerPaidTool(server, paidTier, caller);
    const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
    res.on("close", () => { void transport.close(); void server.close(); });
    await server.connect(transport);
    await transport.handleRequest(req, res, await body(req));
  })().catch((e: unknown) => {
    if (!res.headersSent) res.writeHead(400, { "content-type": "application/json" });
    res.end(JSON.stringify({ jsonrpc: "2.0", error: { code: -32700, message: String(e instanceof Error ? e.message : e) }, id: null }));
  });
}

export function start(port = Number(process.env.PORT ?? 8080)): ReturnType<typeof createHttpServer> {
  installGuard();
  const server = createHttpServer(handler);
  // The paid tier, when configured, is ready before the first request; a misconfigured tier never starts.
  void (async () => {
    setOAuth(oauthConfigFromEnv(process.env));
    const paid = paidConfigFromEnv(process.env);
    await loadPaidTier(paid);
    if (paid) process.stderr.write(`x402-conformance-mcp-http: payments: ${paymentRule()}\n`);
    server.listen(port, "0.0.0.0");
  })().catch((e: unknown) => {
    process.stderr.write(`x402-conformance-mcp-http: startup: ${e instanceof Error ? e.message : String(e)}\n`);
    process.exit(2);
  });
  return server;
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) start();
