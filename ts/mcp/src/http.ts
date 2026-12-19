// x402-conformance-mcp-http: the read-only agent tools over Streamable HTTP, for a hosted deployment.
//
//   PORT=8080 node dist/src/http.js
//
// Only AGENT_TOOLS are served: the facilitator double and the probe need to reach YOUR server on YOUR machine,
// which a hosted process cannot do. Every outbound request goes through guardedFetch (installed as the global fetch
// for this dedicated process): http(s) only, no credentials in the URL, no redirects, and no private, loopback,
// link-local or metadata address. A per-IP rate limit bounds what one caller can spend.
import { lookup } from "node:dns/promises";
import { createServer as createHttpServer, type IncomingMessage, type ServerResponse } from "node:http";
import { isIP } from "node:net";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { createServer } from "./server.js";
import { request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";
import { AGENT_TOOLS } from "./tools.js";

// The hosted set: the read-only agent tools except x402_demo, which starts a server on loopback that this process
// would then have to reach, and the outbound guard refuses every loopback address (a hosted demo is not a live run).
export const HOSTED_TOOLS = AGENT_TOOLS.filter((t) => t.name !== "x402_demo");

// The real fetch, captured here: installGuard replaces the global, so the guard must never call the global itself.
let send: (url: URL, init: any) => Promise<Response> = nodeSend;
/** Tests only: replace what actually sends a request. */
export function setSendForTests(fn: typeof send): void { send = fn; }
let resolveHost: (host: string) => Promise<string[]> = async (host) => (await lookup(host, { all: true })).map((a) => a.address);
/** Tests only: replace name resolution. */
export function setResolveForTests(fn: typeof resolveHost): void { resolveHost = fn; }

/** Send one request with node:http(s), never following a redirect, connecting through the given lookup; the answer
 * comes back as a fetch Response. Used instead of the global fetch, which installGuard replaces. */
function nodeSend(url: URL, init: any): Promise<Response> {
  return new Promise((resolve, reject) => {
    const req = (url.protocol === "https:" ? httpsRequest : httpRequest)(url, {
      method: init.method ?? "GET", headers: init.headers ? Object.fromEntries(new Headers(init.headers)) : {},
      lookup: init.lookup, servername: url.hostname, signal: init.signal,
    }, (res) => {
      const chunks: Buffer[] = [];
      res.on("data", (c: Buffer) => chunks.push(c));
      res.on("end", () => {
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
const MAX_PER_WINDOW = 30;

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
  const v6 = address.toLowerCase();
  if (v6 === "::" || v6 === "::1") return true;
  if (/^f[cd]/.test(v6)) return true;                      // fc00::/7 unique local
  if (/^fe[89ab]/.test(v6)) return true;                   // fe80::/10 link local
  if (/^ff/.test(v6)) return true;                         // multicast
  if (v6.startsWith("::ffff:")) return true;               // IPv4-mapped: refused whole, v4 has no business here
  if (v6.startsWith("64:ff9b::")) return true;             // NAT64
  if (v6.startsWith("2001:db8")) return true;              // documentation
  return false;
}

/** fetch with a host policy: http(s) only, no credentials, no redirects, and every resolved address public. */
export async function guardedFetch(input: string | URL | Request, init: RequestInit = {}): Promise<Response> {
  const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
  if (!["http:", "https:"].includes(url.protocol)) throw new Error(`refused ${url.protocol}: http or https only`);
  if (url.username || url.password) throw new Error("refused a URL carrying credentials");
  const host = url.hostname.replace(/^\[|\]$/g, "");
  const addresses = isIP(host) ? [host] : await resolveHost(host);
  if (!addresses.length) throw new Error(`refused ${host}: it resolves to nothing`);
  for (const a of addresses) if (isPrivateAddress(a)) throw new Error(`refused ${host}: it resolves to a private or local address`);
  // connect to the address just checked (not to a fresh DNS answer), with the original host for TLS and Host
  return send(url, { ...init, redirect: "manual", lookup: pinnedLookup(addresses[0]) });
}

/** Make guardedFetch the process's fetch. The remote entry is dedicated to this server, so nothing else is affected. */
export function installGuard(): void {
  globalThis.fetch = guardedFetch as typeof fetch;
}

const hits = new Map<string, number[]>();

/** A per-IP sliding window. Exported for the test; the server calls it per request. */
export function allowed(ip: string, now = Date.now()): boolean {
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  if (recent.length >= MAX_PER_WINDOW) { hits.set(ip, recent); return false; }
  recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 10_000) for (const [k, v] of hits) if (!v.some((t) => now - t < WINDOW_MS)) hits.delete(k);
  return true;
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
  res.setHeader("access-control-allow-headers", "content-type, accept, authorization, mcp-session-id, mcp-protocol-version");
  res.setHeader("access-control-allow-methods", "POST, GET, DELETE, OPTIONS");
  res.setHeader("access-control-expose-headers", "mcp-session-id, mcp-protocol-version");
}

/** The caller's address for the rate limit. Behind Cloudflare (TRUST_PROXY=cloudflare), the address Cloudflare reports
 * in CF-Connecting-IP; otherwise the socket's peer. The header is never trusted unless the operator says so. */
export function clientAddress(req: IncomingMessage, trust = process.env.TRUST_PROXY): string {
  const h = req.headers["cf-connecting-ip"];
  if (trust === "cloudflare" && typeof h === "string" && isIP(h.trim())) return h.trim();
  return req.socket.remoteAddress ?? "unknown";
}

export function handler(req: IncomingMessage, res: ServerResponse): void {
  cors(res);
  if (req.method === "OPTIONS") { res.writeHead(204).end(); return; }
  if (req.method === "GET" && (req.url ?? "/") === "/healthz") { res.writeHead(200, { "content-type": "text/plain" }).end("ok"); return; }
  const ip = clientAddress(req);
  if (!allowed(ip)) {
    res.writeHead(429, { "content-type": "application/json", "retry-after": "60" });
    res.end(JSON.stringify({ jsonrpc: "2.0", error: { code: -32000, message: "rate limited: 30 requests a minute" }, id: null }));
    return;
  }
  void (async () => {
    const server = createServer(HOSTED_TOOLS);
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
  server.listen(port, "0.0.0.0");
  return server;
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) start();
