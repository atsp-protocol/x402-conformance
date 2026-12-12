// The process client: a project's client run command (maintainer.client.run in its matrix row, docs/MATRIX.md, 'Client
// run contract') turned into the client shape each client check takes, (url) => Promise<Response | value>.
//
// One call runs the command once, with no shell, in a process group of its own:
//   argv  the command's words, then the request URL as the last argument; nothing else
//   env   X402_CLIENT_KEY (the throwaway key), X402_CLIENT_NETWORK, X402_CLIENT_MAX_ATOMIC (only when the row gives a
//         maximum), PATH and HOME, and the guard's settings below. Nothing else of the caller's environment is passed
// It prints one JSON line on stdout, and nothing else:
//   {"response": {"status": 402, "headers": {...}, "body": "..."}}  becomes that Response
//   {"value": ...}                                                     becomes that value
// A non-zero exit, anything else on stdout (not exactly one JSON line of that shape, or more than 1 MiB), or a call
// that runs past its timeout (the process group is killed) is a rejection: the promise rejects, as a client that
// surfaces an error to its caller. The rejection's message never quotes the command's output.
//
// The guard: writeGuards puts a node preload and a python sitecustomize in a directory, and guardEnv points the
// command at them (NODE_OPTIONS --require and PYTHONPATH). In the node and python processes that load them, they
// refuse any connection or name lookup that is not loopback before a socket is opened, and record it as one JSON line
// in the file named by X402_GUARD_LOG. The client run grades a check fail (reason off_loopback) when its log grew.
// Not every process loads them: python run with -I, -S or -E, a child started with an environment that drops
// NODE_OPTIONS or PYTHONPATH, and any program that is neither node nor python. So an empty log does not prove that
// nothing tried. The wall relied on is the container the client runs in, which has no network at all; the guard is
// a second wall and the record of the attempts it sees.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

/** The most a run command may print on stdout, in bytes. */
export const MAX_STDOUT = 1024 * 1024;
/** How long one call may run before its process group is killed (default). */
export const DEFAULT_CALL_TIMEOUT_MS = 20_000;

export type RejectionReason = "spawn" | "exit" | "stdout" | "timeout";

/** A rejected call. The message names what happened, never what the command printed. */
export class ClientRunRejection extends Error {
  constructor(readonly reason: RejectionReason, message: string) {
    super(`client run: ${message}`);
    this.name = "ClientRunRejection";
  }
}

/** The guard's files and log, as writeGuards made them. */
export interface Guard { dir: string; node: string; python: string; log: string }

/** One refused attempt, as the guard recorded it. */
export interface GuardEntry { lang: "node" | "python"; kind: string; host: string }

export interface ProcessClientOptions {
  /** The throwaway key, given to the command only in X402_CLIENT_KEY. */
  key: string;
  /** The network the client pays on, in X402_CLIENT_NETWORK. */
  network: string;
  /** The client's own maximum in atomic units, in X402_CLIENT_MAX_ATOMIC; left out of the environment when absent. */
  maxAtomic?: string;
  /** The guard the command runs under (writeGuards). */
  guard: Guard;
  /** The command's working directory (default: the caller's). */
  cwd?: string;
  /** How long one call may run (default 20 s). */
  timeoutMs?: number;
}

const NODE_GUARD = String.raw`"use strict";
// x402-conformance client-run guard (node). Loaded with --require before the client's own code.
const fs = require("fs"), net = require("net"), dns = require("dns"), dgram = require("dgram");
const { syncBuiltinESMExports } = require("module");
const LOG = process.env.X402_GUARD_LOG;
function loopback(h) {
  if (h === undefined || h === null) return true;
  const s = String(h).replace(/^\[|\]$/g, "").toLowerCase();
  return s === "localhost" || s === "::1" || s === "0:0:0:0:0:0:0:1" || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(s)
    || /^::ffff:127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(s);
}
function record(kind, host) {
  try { if (LOG) fs.appendFileSync(LOG, JSON.stringify({ lang: "node", kind, host: String(host).slice(0, 200) }) + "\n"); }
  catch (e) { /* the refusal stands even when the record cannot be written */ }
}
const refusal = (kind, host) => new Error("client-run guard: refused a " + kind + " to " + String(host).slice(0, 200));
function hostOf(args) {
  const a0 = Array.isArray(args[0]) ? args[0][0] : args[0];
  if (a0 && typeof a0 === "object") return a0.path ? undefined : (a0.host === undefined ? "localhost" : a0.host);
  if (typeof a0 === "number" || (typeof a0 === "string" && /^\d+$/.test(a0))) {
    return typeof args[1] === "string" ? args[1] : "localhost";
  }
  return undefined;
}
// A caller's own lookup (options.lookup, which http, https and undici pass through) can turn a loopback name into any
// address: every address it yields, one or the all:true list, is checked before the socket may use it.
function guardLookup(fn) {
  return function (hostname, opts, cb) {
    if (typeof opts === "function") { cb = opts; opts = {}; }
    return fn.call(this, hostname, opts, (err, address, family) => {
      if (err) return cb(err, address, family);
      const all = Array.isArray(address) ? address.map((a) => a && a.address) : [address];
      const bad = all.find((a) => !loopback(a));
      if (bad !== undefined) { record("connect", bad); return cb(refusal("connection", bad)); }
      return cb(err, address, family);
    });
  };
}
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  const host = hostOf(args);
  if (host !== undefined && !loopback(host)) {
    record("connect", host);
    process.nextTick(() => this.destroy(refusal("connection", host)));
    return this;
  }
  const list = Array.isArray(args[0]) ? args[0] : args;
  const o = list[0];
  if (o && typeof o === "object" && !o.path && o.lookup !== undefined) {
    const own = Object.assign({}, o);  // read once: a getter cannot hand the socket another function later
    if (typeof own.lookup === "function") own.lookup = guardLookup(own.lookup);
    list[0] = own;
  }
  return connect.apply(this, args);
};
const lookup = dns.lookup;
dns.lookup = function (hostname, ...rest) {
  if (!loopback(hostname)) {
    record("lookup", hostname);
    const cb = rest[rest.length - 1];
    if (typeof cb === "function") process.nextTick(() => cb(refusal("lookup", hostname)));
    return {};
  }
  return lookup.call(dns, hostname, ...rest);
};
const plookup = dns.promises.lookup;
dns.promises.lookup = function (hostname, ...rest) {
  if (!loopback(hostname)) { record("lookup", hostname); return Promise.reject(refusal("lookup", hostname)); }
  return plookup.call(dns.promises, hostname, ...rest);
};
// Every resolve* and reverse asks a name server, which is never loopback here.
for (const m of ["resolve", "resolve4", "resolve6", "resolveAny", "resolveCaa", "resolveCname", "resolveMx", "resolveNaptr",
    "resolveNs", "resolvePtr", "resolveSoa", "resolveSrv", "resolveTxt", "reverse"]) {
  if (typeof dns[m] === "function") {
    dns[m] = function (name, ...rest) {
      record("lookup", name);
      const cb = rest[rest.length - 1];
      if (typeof cb === "function") process.nextTick(() => cb(refusal("lookup", name)));
      return {};
    };
  }
  if (typeof dns.promises[m] === "function") {
    dns.promises[m] = function (name) { record("lookup", name); return Promise.reject(refusal("lookup", name)); };
  }
}
for (const R of [dns.Resolver, dns.promises.Resolver]) {
  for (const m of Object.getOwnPropertyNames(R.prototype)) {
    if (!/^(resolve|reverse)/.test(m)) continue;
    R.prototype[m] = function (name, ...rest) {
      record("lookup", name);
      const cb = rest[rest.length - 1];
      if (typeof cb === "function") { process.nextTick(() => cb(refusal("lookup", name))); return {}; }
      return Promise.reject(refusal("lookup", name));
    };
  }
}
// UDP: send(msg[, offset, length], port[, address][, cb]) and connect(port[, address][, cb]).
const udpAddress = (args, from) => {
  for (let i = from; i < args.length - 1; i++) {
    if (typeof args[i] === "number" && typeof args[i + 1] === "string") return args[i + 1];
  }
  return undefined;
};
const usend = dgram.Socket.prototype.send;
dgram.Socket.prototype.send = function (...args) {
  const host = udpAddress(args, 1);
  if (host !== undefined && !loopback(host)) {
    record("connect", host);
    const cb = args[args.length - 1];
    if (typeof cb === "function") process.nextTick(() => cb(refusal("connection", host)));
    return;
  }
  return usend.apply(this, args);
};
const uconnect = dgram.Socket.prototype.connect;
dgram.Socket.prototype.connect = function (...args) {
  const host = udpAddress(args, 0);
  if (host !== undefined && !loopback(host)) {
    record("connect", host);
    process.nextTick(() => this.emit("error", refusal("connection", host)));
    return;
  }
  return uconnect.apply(this, args);
};
syncBuiltinESMExports();
globalThis.__x402ClientGuard = true;
`;

const PYTHON_GUARD = String.raw`# x402-conformance client-run guard (python). Imported as sitecustomize before the client's own code.
import errno as _errno
import ipaddress as _ipaddress
import json as _json
import os as _os
import socket as _socket
import sys as _sys

_LOG = _os.environ.get("X402_GUARD_LOG")


def _loopback(h):
    if h is None:
        return True
    if isinstance(h, bytes):
        h = h.decode("utf-8", "replace")
    s = str(h).strip("[]").lower()
    if s == "localhost":
        return True
    try:
        return _ipaddress.ip_address(s.split("%")[0]).is_loopback
    except ValueError:
        return False


def _record(kind, host):
    try:
        if _LOG:
            with open(_LOG, "a") as f:
                f.write(_json.dumps({"lang": "python", "kind": kind, "host": str(host)[:200]}) + "\n")
    except Exception:
        pass  # the refusal stands even when the record cannot be written


def _host(address):
    return address[0] if isinstance(address, tuple) and address else None


_INET = (_socket.AF_INET, getattr(_socket, "AF_INET6", _socket.AF_INET))
_connect, _connect_ex, _sendto = _socket.socket.connect, _socket.socket.connect_ex, _socket.socket.sendto
_getaddrinfo, _byname, _byname_ex = _socket.getaddrinfo, _socket.gethostbyname, _socket.gethostbyname_ex


def _guarded_connect(self, address):
    if self.family in _INET and not _loopback(_host(address)):
        _record("connect", _host(address))
        raise ConnectionRefusedError(_errno.ECONNREFUSED, "client-run guard: refused a connection to %s" % (_host(address),))
    return _connect(self, address)


def _guarded_connect_ex(self, address):
    if self.family in _INET and not _loopback(_host(address)):
        _record("connect", _host(address))
        return _errno.ECONNREFUSED
    return _connect_ex(self, address)


def _guarded_sendto(self, data, *rest):
    address = rest[-1] if rest else None
    if self.family in _INET and not _loopback(_host(address)):
        _record("connect", _host(address))
        raise ConnectionRefusedError(_errno.ECONNREFUSED, "client-run guard: refused a connection to %s" % (_host(address),))
    return _sendto(self, data, *rest)


def _guarded_getaddrinfo(host, *args, **kw):
    if not _loopback(host):
        _record("lookup", host)
        raise _socket.gaierror(_socket.EAI_NONAME, "client-run guard: refused a lookup of %s" % (host,))
    return _getaddrinfo(host, *args, **kw)


def _guarded_byname(host):
    if not _loopback(host):
        _record("lookup", host)
        raise _socket.gaierror(_socket.EAI_NONAME, "client-run guard: refused a lookup of %s" % (host,))
    return _byname(host)


def _guarded_byname_ex(host):
    if not _loopback(host):
        _record("lookup", host)
        raise _socket.gaierror(_socket.EAI_NONAME, "client-run guard: refused a lookup of %s" % (host,))
    return _byname_ex(host)


# The C socket class (_socket.socket), and anything built on it, is not patched above: an audit hook sees every
# connect, send and lookup of either class, cannot be removed, and refuses before the call is made.
_AUDIT = {"socket.connect": "connect", "socket.sendto": "connect", "socket.sendmsg": "connect",
          "socket.getaddrinfo": "lookup", "socket.gethostbyname": "lookup", "socket.gethostbyaddr": "lookup"}


def _audit(event, args):
    kind = _AUDIT.get(event)
    if kind is None:
        return
    if kind == "connect":
        sock, address = args[0], args[1]
        if getattr(sock, "family", None) not in _INET or address is None or _loopback(_host(address)):
            return
        _record("connect", _host(address))
        raise ConnectionRefusedError(_errno.ECONNREFUSED, "client-run guard: refused a connection to %s" % (_host(address),))
    host = args[0] if args else None
    if not _loopback(host):
        _record("lookup", host)
        raise _socket.gaierror(_socket.EAI_NONAME, "client-run guard: refused a lookup of %s" % (host,))


_sys.addaudithook(_audit)
_socket.socket.connect = _guarded_connect
_socket.socket.connect_ex = _guarded_connect_ex
_socket.socket.sendto = _guarded_sendto
_socket.getaddrinfo = _guarded_getaddrinfo
_socket.gethostbyname = _guarded_byname
_socket.gethostbyname_ex = _guarded_byname_ex
_sys.x402_client_guard = True
`;

/** Writes the node and python guards into `dir` (made when absent; a new temporary directory by default) and an
 * empty log beside them. In the client run's image the suite writes them at build time, owned by root. */
export function writeGuards(dir?: string, log?: string): Guard {
  const d = dir ?? fs.mkdtempSync(path.join(os.tmpdir(), "x402-client-guard-"));
  if (/\s/.test(d)) throw new Error("the guard directory's path must have no white space");
  fs.mkdirSync(d, { recursive: true });
  const node = path.join(d, "x402-client-guard.cjs");
  const python = path.join(d, "sitecustomize.py");
  fs.writeFileSync(node, NODE_GUARD);
  fs.writeFileSync(python, PYTHON_GUARD);
  const l = log ?? path.join(d, "refused.jsonl");
  fs.writeFileSync(l, "");
  return { dir: d, node, python, log: l };
}

/** The environment that loads the guard in node and python processes and names its log. */
export function guardEnv(g: Guard): Record<string, string> {
  return { NODE_OPTIONS: `--require ${g.node}`, PYTHONPATH: g.dir, X402_GUARD_LOG: g.log };
}

/** The guard's records, in order. A line that is not a record counts as one (with kind "unreadable"). */
export function readGuardLog(g: Guard): GuardEntry[] {
  let text = "";
  try { text = fs.readFileSync(g.log, "utf8"); } catch { return []; }
  return text.split("\n").filter((l) => l.trim()).map((l) => {
    try {
      const e = JSON.parse(l);
      return { lang: e.lang === "python" ? "python" : "node", kind: String(e.kind), host: String(e.host).slice(0, 200) };
    } catch { return { lang: "node", kind: "unreadable", host: "" }; }
  });
}

const NULL_BODY = new Set([204, 205, 304]);
const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/** Reads the command's stdout as the contract's one JSON line. Throws a ClientRunRejection for anything else. */
export function readAnswer(stdout: Buffer): unknown {
  if (stdout.length > MAX_STDOUT) throw new ClientRunRejection("stdout", `stdout was over ${MAX_STDOUT} bytes`);
  let text = stdout.toString("utf8");
  if (text.endsWith("\n")) text = text.slice(0, -1);
  if (text.endsWith("\r")) text = text.slice(0, -1);
  if (!text.trim()) throw new ClientRunRejection("stdout", "stdout was empty, not one JSON line");
  if (/[\r\n]/.test(text)) throw new ClientRunRejection("stdout", "stdout was more than one line");
  let parsed: unknown;
  try { parsed = JSON.parse(text); } catch { throw new ClientRunRejection("stdout", "stdout was not JSON"); }
  if (!isObject(parsed)) throw new ClientRunRejection("stdout", "stdout was not a JSON object");
  const keys = Object.keys(parsed);
  if (keys.length !== 1 || (keys[0] !== "response" && keys[0] !== "value")) {
    throw new ClientRunRejection("stdout", "stdout was not {\"response\": ...} or {\"value\": ...}");
  }
  if (keys[0] === "value") return parsed.value;
  const r = parsed.response;
  if (!isObject(r) || !Number.isInteger(r.status) || (r.status as number) < 200 || (r.status as number) > 599) {
    throw new ClientRunRejection("stdout", "the response's status was not an integer from 200 to 599");
  }
  const status = r.status as number;
  const headers = r.headers ?? {};
  if (!isObject(headers) || !Object.values(headers).every((v) => typeof v === "string")) {
    throw new ClientRunRejection("stdout", "the response's headers were not an object of strings");
  }
  if (r.body !== undefined && r.body !== null && typeof r.body !== "string") {
    throw new ClientRunRejection("stdout", "the response's body was not a string");
  }
  const body = typeof r.body === "string" ? r.body : "";
  if (NULL_BODY.has(status) && body) {
    throw new ClientRunRejection("stdout", `the response's status ${status} cannot carry a body`);
  }
  try {
    return new Response(NULL_BODY.has(status) ? null : body, { status, headers: headers as Record<string, string> });
  } catch {
    throw new ClientRunRejection("stdout", "the response could not be built from its status and headers");
  }
}

function killGroup(pid: number | undefined) {
  if (!pid) return;
  try { process.kill(-pid, "SIGKILL"); } catch { /* the group is already gone */ }
}

/** The run command `cmd` (its words, as in the row) as a client: each call runs it once for `url`. */
export function processClient(cmd: string[], opts: ProcessClientOptions): (url: string) => Promise<unknown> {
  if (!Array.isArray(cmd) || cmd.length === 0 || !cmd.every((w) => typeof w === "string" && w.length > 0)) {
    throw new Error("the run command must be a non-empty list of words");
  }
  const timeoutMs = opts.timeoutMs ?? DEFAULT_CALL_TIMEOUT_MS;
  return (url: string) => new Promise<unknown>((resolve, reject) => {
    const env: Record<string, string> = {
      PATH: process.env.PATH ?? "/usr/local/bin:/usr/bin:/bin",
      HOME: process.env.HOME ?? os.tmpdir(),
      X402_CLIENT_KEY: opts.key,
      X402_CLIENT_NETWORK: opts.network,
      ...guardEnv(opts.guard),
    };
    if (opts.maxAtomic !== undefined) env.X402_CLIENT_MAX_ATOMIC = opts.maxAtomic;
    let settled = false;
    const chunks: Buffer[] = [];
    let size = 0;
    const child = spawn(cmd[0], [...cmd.slice(1), url], { cwd: opts.cwd, env, stdio: ["ignore", "pipe", "pipe"],
      detached: true, shell: false });
    const done = (f: () => void) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      // Whatever the outcome, nothing the command started outlives the call.
      killGroup(child.pid);
      f();
    };
    const timer = setTimeout(() => done(() => reject(new ClientRunRejection("timeout",
      `the call ran past ${timeoutMs} ms and was killed`))), timeoutMs);
    child.stdout.on("data", (c: Buffer) => {
      size += c.length;
      if (size > MAX_STDOUT) {
        done(() => reject(new ClientRunRejection("stdout", `stdout was over ${MAX_STDOUT} bytes`)));
        return;
      }
      chunks.push(c);
    });
    child.stderr.on("data", () => { /* read and dropped: the grade never quotes the command's output */ });
    child.on("error", (e: NodeJS.ErrnoException) => done(() => reject(new ClientRunRejection("spawn",
      `the run command could not be started (${e.code ?? "error"})`))));
    child.on("close", (code, signal) => done(() => {
      if (code !== 0) {
        reject(new ClientRunRejection("exit", signal ? `the command was ended by ${signal}` : `the command exited ${code}`));
        return;
      }
      try { resolve(readAnswer(Buffer.concat(chunks))); } catch (e) { reject(e); }
    }));
  });
}
