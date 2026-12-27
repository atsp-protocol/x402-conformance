// XC-469: loaded into YOUR SHOP'S OWN PROCESS by `x402conf-svm probe --start "..." --facilitator-is URL`, for that one run and by nobody else.
// `--show-hook` prints this file as it is loaded. It writes nothing, and asks nobody anything.
//
// It hands the calls to the ONE address you named to the suite's stand-in on this machine, and says so on stderr. Beside that it holds back:
//   - every request through fetch, node:http or node:https that is no plain read, or goes to /verify, /settle or /supported, or carries a payment
//     header, whoever it is meant for. One over http/2, or made by undici itself, is judged by its address alone;
//   - every connection and datagram to another machine, judged by the address that is dialled. --let-out host:port lets one through, a database
//     or a price feed; what that one is asked is not held back, and your payment service's host is never let through.
// IT IS AN AID AND NOT A FENCE. Another program that the shop starts is not held: it is named on stderr. A program on this machine is reached by
// design. A name is looked up before it is judged, so the question for its address goes out. An addon in machine code can do what it likes.
import childProcess from "node:child_process";
import dgram from "node:dgram";
import dns from "node:dns";
import http from "node:http";
import https from "node:https";
import { syncBuiltinESMExports } from "node:module";
import net from "node:net";
import workerThreads from "node:worker_threads";

const { is, to, out = [] } = JSON.parse(process.env.X402C_HOOK ?? "{}") as { is?: string; to?: string; out?: string[] };
if (!is || !to) throw new Error("x402conf-svm: this file is loaded by --facilitator-is, and by nothing else");
/** `s` without the slashes at its end; a pattern for them starts again at every slash of a long run. */
const bare = (s: string): string => { let n = s.length; while (s[n - 1] === "/") n--; return s.slice(0, n); };
const service = new URL(is), standIn = new URL(to), base = bare(service.pathname);
const HERE = /^(127\.\d+\.\d+\.\d+|::1|::ffff:127\.\d+\.\d+\.\d+|::ffff:7f[0-9a-f]{2}:[0-9a-f]{1,4})$/i;
const said = new Set<string>();
const say = (line: string) => { if (!said.has(line)) { said.add(line); process.stderr.write(`x402conf-svm (--facilitator-is): ${line}\n`); } };
const stop = (what: string): Error => { say(`stopped: ${what}`); return Object.assign(new Error(`x402conf-svm stopped this: ${what}`), { code: "EX402CONF" }); };
const letOut = (host: unknown, port: unknown) => String(host).toLowerCase() !== service.hostname && out.includes(`${String(host).toLowerCase()}:${Number(port)}`);

/** The stand-in's address for a URL of the named service, or null for any other. */
function handedOn(url: URL): URL | null {
  if (url.origin !== service.origin || (url.pathname !== base && !url.pathname.startsWith(base + "/"))) return null;
  say(`calls to ${service.origin}${base} go to the suite's stand-in`);
  return new URL(standIn.origin + bare(standIn.pathname) + url.pathname.slice(base.length) + url.search);
}
/** Why a request is held back, or null. */
function held(method: string, path: string, headers: string[]): string | null {
  const m = method.toUpperCase(), end = bare(path.split("?")[0]).split("/").pop() ?? "";
  if (headers.some((h) => /^(payment-signature|x-payment|payment-authorization)$/i.test(h))) return "a request that carries a payment";
  if (/^(verify|settle|supported)$/i.test(end)) return `${m} to /${end.toLowerCase()} of another address than the one you named`;
  return /^(GET|HEAD|OPTIONS)$/.test(m) ? null : `a ${m} request: only plain reads go through`;
}

// 1. fetch
const plainFetch = globalThis.fetch;
globalThis.fetch = async function fetch(input: any, init?: any) {
  const asked = new Request(input, init), on = handedOn(new URL(asked.url));
  if (on) return plainFetch(new Request(on, asked as RequestInit));
  if (new URL(asked.url).origin === standIn.origin) return plainFetch(asked);
  const why = held(asked.method, new URL(asked.url).pathname, [...asked.headers.keys()]);
  if (why) throw stop(why);
  return plainFetch(asked);
} as typeof fetch;

// 2. http and https, by every name they are imported under: the address is changed as the call is made, the rest is judged by the head that is sent
let making = false;
const ours = new WeakSet<object>();
for (const [mod, scheme] of [[http, "http:"], [https, "https:"]] as const) {
  const plain = mod.request;
  const request = function (this: unknown, ...args: any[]) {
    const url = typeof args[0] === "string" ? new URL(args[0]) : args[0] instanceof URL ? args[0] : null;
    const cb = args.find((a) => typeof a === "function"), o = { ...(url ? args[1] !== cb ? args[1] : {} : args[0]) };
    const host = o.hostname ?? (typeof o.host === "string" ? o.host.replace(/:\d+$/, "") : undefined) ?? url?.hostname ?? "localhost";
    const port = o.port ?? url?.port ?? "";
    let full: URL | null = null;
    try { full = new URL(`${o.protocol ?? url?.protocol ?? scheme}//${host}${port ? `:${port}` : ""}${o.path ?? (url ? url.pathname + url.search : "/")}`); } catch { /* the call itself will say so */ }
    const on = full && handedOn(full);
    if (!on) return (plain as any).apply(mod, args);
    for (const k of ["agent", "host", "hostname", "port", "path", "protocol", "servername", "lookup", "socketPath", "createConnection", "defaultPort", "auth"]) delete o[k];
    making = true;   // headers given as a list are written while the request is made
    try { const r = http.request(on, o as any, cb); ours.add(r); return r; } finally { making = false; }
  };
  mod.request = request as any;
  mod.get = function (...args: any[]) { const r = (request as any)(...args); r.end(); return r; } as any;
}
const store = (http.OutgoingMessage.prototype as any)._storeHeader;
(http.OutgoingMessage.prototype as any)._storeHeader = function (first: string, headers: unknown) {
  if (this instanceof http.ClientRequest && !toStandIn(this)) {
    const [method, path] = first.split(" "), why = held(method, path, [...this.getHeaderNames(), ...namesIn(headers)]);
    if (why) throw stop(why);
  }
  return store.call(this, first, headers);
};
/** The names in the headers of a call, however they were given: an object, a list of pairs, or one flat list, where a value is looked at as well. */
const namesIn = (h: unknown): string[] => (Array.isArray(h) ? h.map((x) => String(Array.isArray(x) ? x[0] : x)) : Object.keys(h ?? {}));
const toStandIn = (r: any) => making || ours.has(r) || r.host === standIn.hostname && String(r.getHeader("host") ?? "").endsWith(`:${standIn.port}`);

const dnsLookup = dns.lookup;
// 3. what is dialled, whoever dials: http, TLS, http/2, WebSocket and any driver end in a socket of node:net
const plainConnect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (this: net.Socket, ...args: any[]) {
  const [o] = Array.isArray(args[0]) ? args[0] : (net as any)._normalizeArgs(args);
  if (o.path || o.fd !== undefined) return (plainConnect as any).apply(this, args);     // a socket file: a program on this machine
  const host = o.host ?? "localhost", away = (address: string) => `a connection to ${host}:${o.port}${address === host ? "" : ` (${address})`}, on another machine. --let-out ${host}:${o.port} lets it through`;
  if (letOut(host, o.port)) { say(`let out: ${host}:${o.port}`); return (plainConnect as any).apply(this, args); }
  const refuse = (address: string) => { const e = stop(away(address)); process.nextTick(() => this.destroy(e)); return this; };
  if (net.isIP(host)) return HERE.test(host) ? (plainConnect as any).apply(this, args) : refuse(host);
  const look = o.lookup ?? dnsLookup;
  o.lookup = (name: string, how: any, done: any) => look(name, how, (e: any, a: any, family: any) => {
    const wrong = e ? undefined : (Array.isArray(a) ? a.map((x: any) => x.address) : [a]).find((x: string) => !HERE.test(x));
    if (wrong) done(stop(away(wrong))); else done(e, a, family);
  });
  return (plainConnect as any).apply(this, args);
} as typeof plainConnect;

const connected = new WeakSet<object>();
// 4. datagrams, and the questions to a name server of one's own choice
const plainSend = dgram.Socket.prototype.send, plainUdp = dgram.Socket.prototype.connect;
dgram.Socket.prototype.send = function (this: dgram.Socket, ...args: any[]) {
  const cb = args.find((a) => typeof a === "function"), rest = args.slice(1).filter((a) => a !== cb);
  const address = [...rest].reverse().find((a) => typeof a === "string") ?? (connected.has(this) ? "127.0.0.1" : "localhost");
  const port = typeof rest[2] === "number" ? rest[2] : rest[0];
  if (!HERE.test(address) && address !== "localhost" && !letOut(address, port)) {
    const e = stop(`a datagram to ${address}:${port}, on another machine`);
    if (cb) process.nextTick(cb, e); else process.nextTick(() => this.emit("error", e));
    return;
  }
  return (plainSend as any).apply(this, args);
} as any;
dgram.Socket.prototype.connect = function (this: dgram.Socket, port: number, address?: any, cb?: any) {
  const host = typeof address === "string" ? address : "127.0.0.1";
  if (!HERE.test(host) && host !== "localhost" && !letOut(host, port)) throw stop(`a datagram to ${host}:${port}, on another machine`);
  connected.add(this);
  return (plainUdp as any).call(this, port, address, cb);
} as any;
for (const c of [dns.Resolver, dns.promises.Resolver]) {
  c.prototype.setServers = function () { throw stop("a name server of the program's own choice"); };
}
dns.setServers = dns.promises.setServers = () => { throw stop("a name server of the program's own choice"); };

// 5. the pieces of Node under all this
const binding = (process as any).binding;
(process as any).binding = (name: string) => { if (/_wrap$|^spawn_sync$|^cares|^http_parser$/.test(name)) throw stop(`process.binding("${name}")`); return binding.call(process, name); };

// 6. a worker thread gets this file first; one from a string can't be given it
const me = import.meta.url;
class Worker extends workerThreads.Worker {
  constructor(file: any, o: any = {}) {
    if (o.eval || (file instanceof URL && file.protocol === "data:") || /^data:/.test(String(file))) throw stop("a worker thread made from a string: it can't be given this file. Put its code in a file");
    super(file, { ...o, execArgv: ["--import", me, ...(o.execArgv ?? process.execArgv).filter((a: string, i: number, all: string[]) => a !== me && !(a === "--import" && all[i + 1] === me))],
      ...(o.env && o.env !== workerThreads.SHARE_ENV ? { env: { ...o.env, X402C_HOOK: process.env.X402C_HOOK } } : {}) });
  }
}
(workerThreads as any).Worker = Worker;

// 7. another program: not held, and named
const another = (file: unknown) => say(`the shop starts another program, which is NOT held back by this: ${String(file).split(/[\s]/)[0].split(/[\\/]/).pop()}`);
const plainSpawn = (childProcess.ChildProcess.prototype as any).spawn;
(childProcess.ChildProcess.prototype as any).spawn = function (o: any) { another(o?.file); return plainSpawn.call(this, o); };
for (const name of ["spawnSync", "execFileSync", "execSync"] as const) {
  const plain = childProcess[name] as any;
  (childProcess as any)[name] = (...args: any[]) => { another(args[0]); return plain(...args); };
}
syncBuiltinESMExports();
say(`in place, for this run alone; ${service.origin}${base} is the stand-in's now`);
