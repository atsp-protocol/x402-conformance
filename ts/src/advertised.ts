// P17: what a seller advertises, held against what its server answers. The twin of src/x402conf/advertised.py, sentence for
// sentence: tests/test_advertised_both.py runs both on the same lists and the same server and holds their answers equal. So a text
// here never repeats what Node itself says of an error.
//
// The seller writes the list (docs/ADVERTISED.md). It is read and refused, or accepted, before anything is sent; then each row gets
// one unpaid request: a GET, or the POST, PUT or PATCH it names with a body of its own, which off loopback needs the operator's
// permission. No redirect is followed, nothing is paid or signed, and nothing is fetched but the addresses in the list.
import { lstatSync, readFileSync, readlinkSync, realpathSync, statSync } from "node:fs";
import { isIP, isIPv6 } from "node:net";
import path from "node:path";
import { RequestBudgetExceeded, type PacedFetch } from "./pace.js";
import type { CheckResult, Status, Via } from "./report.js";
import { asSent, decodeHeader, fetch402, headersTooLarge, noAnswerOf, quoted, V1_CAIP2, type Answer } from "./resource.js";
import { trimTrailing } from "./upstream.js";

export const SCHEMA = "x402-conformance.advertised/1";
export const MAX_ROWS = 50;
export const BODY_MAX = 64 * 1024;
export const P17 = "P17 each address a seller advertises answers 402 with the terms it advertises (no rule in the pinned spec: graded "
  + "only from the seller's own list)";
const WITH_BODY = ["POST", "PUT", "PATCH"];
const JSON_TYPE = "application/json";
const TYPE = /^[A-Za-z0-9!#$&^_.+-]{1,100}\/[A-Za-z0-9!#$&^_.+-]{1,100}(;[ -~]{0,200})?$/;
/** An address both languages read alike: plain ASCII, and a host that is written as it is asked for. */
const ADDRESS = /^(https?):\/\/(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::([0-9]*))?((?:[/?#][!-~]*)?)$/i;
const TERMS = ["network", "asset", "payTo", "amount"] as const;
const SOURCES = ["generated", "hand-written"];
/** The nesting past which untrusted.py takes a text for no JSON. */
const MAX_DEPTH = 200;

/** The list may not be run: nothing was sent. */
export class ListRefused extends Error {}

export type Row = Record<string, any>;
export interface List { origins: string[]; rows: Row[] }
export interface Line { row: number; url: string; source: string; method: string; result: "pass" | "fail" | "not_checked" | "not_reached"; why: string;
  asked_at?: string; status?: number | null; ms?: number; differs?: string[]; advertised?: Record<string, string>; live?: Record<string, unknown> }
export interface Detail { rows: Line[]; count: { pass: number; fail: number; not_checked: number; not_reached: number }; /** why no row was graded */ reason?: string }

const obj = (x: unknown): x is Record<string, any> => typeof x === "object" && x !== null && !Array.isArray(x);
const own = (o: Record<string, any>, k: string): any => (Object.hasOwn(o, k) ? o[k] : undefined);
const text = (x: unknown): x is string => typeof x === "string" && x.length > 0;

/** An address in its parts, or null for one that readers of an address don't read alike: a backslash, a user part, a letter outside
 * ASCII, an escape in the host, or a part of the path that is . or .. */
function parts(url: unknown): { scheme: string; host: string; port: number; path: string; query: string } | null {
  const m = typeof url === "string" && !url.includes("\\") ? ADDRESS.exec(url) : null;
  if (!m) return null;
  const digits = (m[3] ?? "").replace(/^0+/, "");
  const scheme = m[1].toLowerCase(), host = m[2].toLowerCase(), port = digits.length <= 5 ? Number(digits) : 65536;
  const before = m[4].split("#", 1)[0], at = before.indexOf("?");
  const p = at < 0 ? before : before.slice(0, at);
  if (p.split("/").some((x) => [".", ".."].includes(x.toLowerCase().replaceAll("%2e", "."))) || port > 65535 || !trimTrailing(host, ".")) return null;
  if (host[0] === "[" && !isIPv6(host.slice(1, -1))) return null;
  return { scheme, host, port, path: p, query: at < 0 ? "" : before.slice(at + 1) };
}

/** The origin of an http(s) address in one form, or null when there is none: no user part, no other scheme. */
export function origin(url: unknown): string | null {
  const p = parts(url);
  return p && `${p.scheme}://${trimTrailing(p.host, ".")}` + (p.port && p.port !== (p.scheme === "http" ? 80 : 443) ? `:${p.port}` : "");
}

/** Whether the address is on this machine, by the host as it is written: 127.1 and 2130706433 are not, as in pacing.py. */
function onLoopback(url: string): boolean {
  const h = parts(url)!.host.replace(/^\[|\]$/g, "");
  return h === "localhost" || (isIP(h) === 4 && h.startsWith("127.")) || (isIPv6(h) && new URL(`http://[${h}]/`).hostname === "[::1]");
}

const methodOf = (r: Row): string => String(own(r, "method") || "GET").toUpperCase();

/** The bytes of the list, or ListRefused, which says why there are none. */
export function listed(file: string): Buffer {
  try { return readFileSync(file); } catch (e) {
    const code = (e as NodeJS.ErrnoException).code;
    throw new ListRefused(code === "ENOENT" || code === "ENOTDIR" ? "the file is not there" : code === "EISDIR" ? "it is a folder and no file"
      : "the file can't be read");
  }
}

function parsed(bytes: Uint8Array): unknown {
  try {
    const doc: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));   // a byte order mark is left out
    const stack: [unknown, number][] = [[doc, 1]];
    while (stack.length) {
      const [x, depth] = stack.pop()!;
      if (typeof x !== "object" || x === null) continue;
      if (depth > MAX_DEPTH) throw new RangeError("nested too deep");
      for (const v of Object.values(x)) stack.push([v, depth + 1]);
    }
    return doc;
  } catch { throw new ListRefused("the list is not JSON that can be read"); }
}

/** The list that may be run; ListRefused, with the row's number, for any other. */
export function read(bytes: Uint8Array): List {
  const doc = parsed(bytes);
  if (!obj(doc) || own(doc, "schema") !== SCHEMA) throw new ListRefused(`the list must say "schema": "${SCHEMA}"`);
  const named = own(doc, "origins"), rows = own(doc, "rows");
  if (!Array.isArray(named) || !named.length) throw new ListRefused("the list names no origins");
  const origins = named.map((o: unknown, i) => {
    if (typeof o !== "string") throw new ListRefused(`origin ${i + 1} is not a string`);
    const one = origin(o), p = parts(o);
    if (one === null || p === null || !["", "/"].includes(p.path) || p.query) throw new ListRefused(`${quoted(o)} is not an origin (scheme and host, no path)`);
    return one;
  });
  if (!Array.isArray(rows) || !rows.length) throw new ListRefused("the list has no rows, so there is nothing to check");
  if (rows.length > MAX_ROWS) throw new ListRefused(`the list has ${rows.length} rows and at most ${MAX_ROWS} are run`);
  rows.forEach((r: unknown, i) => {
    const refuse = (why: string): never => { throw new ListRefused(`row ${i + 1}${why}`); };
    if (!obj(r)) return refuse(" is not an object");
    const missing = ["url", ...TERMS].filter((k) => !text(own(r, k)));
    if (missing.length) refuse(` has no ${missing.join(", ")} (each is a string)`);
    if (!SOURCES.includes(own(r, "source"))) refuse(`: source is ${SOURCES.join(" or ")}`);
    const has = (k: string) => Object.hasOwn(r, k);
    if (has("method") && !(typeof r.method === "string" && /^\p{L}+$/u.test(r.method))) refuse(": method is an HTTP method, such as GET");
    for (const k of ["body_file", "content_type"]) if (has(k) && !text(r[k])) refuse(`: ${k} is a string`);
    if (has("body_file") && !WITH_BODY.includes(methodOf(r))) refuse(`: body_file goes with method ${WITH_BODY.join(", ")}, and the row says ${methodOf(r)}`);
    if (has("content_type") && !has("body_file")) refuse(": content_type says what body_file holds, and the row names none");
    if (has("content_type") && !TYPE.test(r.content_type)) refuse(`: content_type is a media type, such as ${JSON_TYPE}`);
    const at = origin(r.url);
    if (at === null) return refuse(": its url is no http or https address without a user part (in ASCII, no backslash, no part . or .. in its path)");
    if (!at.startsWith("https:") && !onLoopback(r.url)) refuse(`: ${at} is not https`);
    if (!origins.includes(at)) refuse(`: ${at} is not one of the origins the list names`);
  });
  return { origins, rows };
}

/** Where a path leads once every link in it is followed, also when its end is not there (Python's os.path.realpath). */
function realpath(file: string): string {
  if (path.sep !== "/") { try { return realpathSync(file); } catch { return path.resolve(file); } }   // a system with drive letters
  let at = "/", links = 0;
  const left = file.split("/").reverse();
  while (left.length) {
    const name = left.pop()!;
    if (!name || name === ".") continue;
    if (name === "..") { at = path.dirname(at); continue; }
    const next = path.join(at, name);
    let to: string | null = null;
    try { if (lstatSync(next).isSymbolicLink()) to = readlinkSync(next); } catch (e) {
      if ((e as NodeJS.ErrnoException).code === "ERR_INVALID_ARG_VALUE") throw e;
    }
    if (to === null || ++links > 40) { at = next; continue; }
    if (to.startsWith("/")) at = "/";
    left.push(...to.split("/").reverse());
  }
  return at;
}

/** The body of each row that names a body_file, by the row's number, all read before anything is sent. A file outside the list's own
 * folder (a link that leads out of it too), one that is not there and one over BODY_MAX is ListRefused. */
export function bodies(rows: Row[], folder: string): Map<number, Buffer> {
  const home = realpath(path.resolve(folder)), out = new Map<number, Buffer>();
  rows.forEach((r, i) => {
    const name = own(r, "body_file");
    if (name === undefined) return;
    const refuse = (why: string): never => { throw new ListRefused(`row ${i + 1}: body_file ${quoted(name)} ${why}`); };
    if (name.includes("\0")) refuse("is no file name");
    const file = path.isAbsolute(name) ? null : realpath(`${home}/${name}`);
    if (file === null || (file !== home && !file.startsWith(home.endsWith(path.sep) ? home : home + path.sep))) return refuse("is not in the folder of the list");
    let size: number | null = null;
    try { const s = statSync(file); size = s.isFile() ? s.size : null; } catch { /* it is not there */ }
    if (size === null) return refuse("is not there, or is no file");
    let data = Buffer.alloc(0);
    if (size <= BODY_MAX) { try { data = readFileSync(file); } catch { refuse("can't be read"); } }
    if (size > BODY_MAX || data.length > BODY_MAX) refuse(`is larger than ${BODY_MAX} bytes`);
    out.set(i + 1, data);
  });
  return out;
}

function same(field: string, advertised: string, live: unknown): boolean {
  if (typeof live !== "string") return false;
  if ((field === "asset" || field === "payTo") && advertised.toLowerCase().startsWith("0x")) return advertised.toLowerCase() === live.toLowerCase();
  return advertised === live;
}

/** An offer's four terms, a V1 offer's under the V2 names. */
function terms(offer: unknown): Record<string, unknown> {
  const o = obj(offer) ? offer : {}, net = own(o, "network");
  return { network: typeof net === "string" && Object.hasOwn(V1_CAIP2, net) ? V1_CAIP2[net] : net, asset: own(o, "asset"), payTo: own(o, "payTo"),
    amount: Object.hasOwn(o, "amount") ? o.amount : own(o, "maxAmountRequired") };
}

/** The live accepts[] of a 402 answer (the header first, then the body), or [] when there is none: offers_of in harness.py. */
function offersOf(a: Answer): unknown[] {
  try {
    const h = a.headers["payment-required"], pr: unknown = h ? decodeHeader(h.trim()) : JSON.parse(a.body || "null");
    const offers = obj(pr) ? own(pr, "accepts") : null;
    return Array.isArray(offers) ? offers : [];
  } catch { return []; }
}

type Graded = Pick<Line, "why" | "differs" | "advertised" | "live"> & { ok: boolean };

/** Whether one row's answer passes, what to say, and more for the detail. */
export function grade(row: Row, status: number, offers: unknown[]): Graded {
  if (status === 200) return { ok: false, why: "answered 200 without asking for payment" };
  if (status !== 402) return { ok: false, why: `answered ${status}, not 402${status >= 300 && status < 400 ? " (a redirect, not followed)" : ""}` };
  if (!offers.length) return { ok: false, why: "answered 402 with no offer that can be read" };
  const all = offers.map(terms).map((t) => ({ t, differs: TERMS.filter((k) => !same(k, row[k], t[k])) as string[] }));
  const near = all.reduce((a, b) => (b.differs.length < a.differs.length ? b : a)), differs = near.differs;
  if (!differs.length) return { ok: true, why: "answered 402 with the advertised terms" };
  return { ok: false, why: `no live offer has the advertised terms: ${differs.join(", ")} differ${differs.length === 1 ? "s" : ""}`, differs,
    advertised: Object.fromEntries(differs.map((k) => [k, row[k]])), live: Object.fromEntries(differs.map((k) => [k, asSent(near.t[k])])) };
}

/** Why this row is not asked for, or null when it may be. */
function notAsked(row: Row, n: number, sent: Map<number, Buffer>, permission?: string): string | null {
  const method = methodOf(row);
  if (method === "GET") return null;
  if (!WITH_BODY.includes(method)) return `the row says ${method}, and only GET, ${WITH_BODY.join(", ")} are sent`;
  if (!Object.hasOwn(row, "body_file")) return `the row says ${method} and names no body_file, and nothing is sent without one`;
  if (!sent.has(n)) return "its body_file was not read";
  if (!onLoopback(row.url) && !(permission ?? "").trim()) return `a ${method} off loopback is sent only with --operator-permission`;
  return null;
}

function noAnswer(e: unknown, timeoutMs: number): string {
  // a limit of Node's own: the Python command reads such an answer
  if (headersTooLarge(e)) return "gave an answer whose headers are larger than Node reads (16 KB in all)";
  const why = noAnswerOf(e, timeoutMs);
  return why === undefined ? "gave an answer that can't be read" : `gave no answer: ${why}`;
}

/** One unpaid request for each row that may be asked, in the list's order. What was not checked is never called passed. `sent` holds the
 * rows' bodies (bodies()). A row is asked when its request leaves, after its wait: the paced fetch keeps that time. */
export async function run(rows: Row[], opts: { sent: Map<number, Buffer>; fetch: PacedFetch; via?: Via; timeoutMs: number; operatorPermission?: string }):
    Promise<CheckResult & { detail: Detail }> {
  const lines: Line[] = [], left = opts.fetch.requests;
  let capped: string | null = null;
  for (const [i, row] of rows.entries()) {
    const n = i + 1, method = methodOf(row), base = { row: n, url: row.url as string, source: row.source as string, method };
    const no = capped === null ? notAsked(row, n, opts.sent, opts.operatorPermission) : null;
    if (capped !== null || no !== null) {
      lines.push({ ...base, result: capped !== null ? "not_reached" : "not_checked", why: (capped ?? no)! });
      continue;
    }
    // the body goes out as the bytes of the file: fetch402 takes a text, so it only learns that there is one
    const body = opts.sent.get(n);
    const send = (method === "GET" ? opts.fetch : (url: any, init: any) => opts.fetch(url, { ...init, body })) as typeof fetch;
    const before = left.length, now = new Date().toISOString();
    const asked_at = () => `${(left.length > before ? left[left.length - 1].at : now).slice(0, 19)}Z`;
    try {
      const a = await fetch402(row.url, { fetch: send, via: opts.via, timeoutMs: opts.timeoutMs, operatorPermission: opts.operatorPermission, method,
        ...(method === "GET" ? {} : { body: "", contentType: own(row, "content_type") ?? JSON_TYPE }) });
      const { ok, ...said } = grade(row, a.status, offersOf(a));
      lines.push({ ...base, result: ok ? "pass" : "fail", asked_at: asked_at(), status: a.status, ms: a.ms, ...said });
    } catch (e) {
      if (e instanceof RequestBudgetExceeded) {
        capped = "the request cap (--max-requests) was reached";
        lines.push({ ...base, result: "not_reached", why: capped });
      } else lines.push({ ...base, result: "fail", asked_at: asked_at(), status: null, why: noAnswer(e, opts.timeoutMs) });
    }
  }
  const of = (r: Line["result"]) => lines.filter((x) => x.result === r).length;
  const count = { pass: of("pass"), fail: of("fail"), not_checked: of("not_checked"), not_reached: of("not_reached") };
  const status: Status = count.fail ? "fail" : count.not_reached ? "not_run" : count.pass ? "pass" : "unsupported";
  return { check: P17, pass: status === "pass", status, severity: "error",
    detail: { rows: lines, count, ...(status === "unsupported" ? { reason: `no row was asked; row 1: ${lines[0].why}` } : {}) } };
}

/** What a person reads: the generated rows, then the hand-written ones, and the count last. */
export function linesOf(d: Detail): string[] {
  const out: string[] = [], c = d.count;
  for (const source of SOURCES) {
    const some = d.rows.filter((x) => x.source === source);
    if (some.length) out.push(`${source} rows (${some.length}):`);
    for (const x of some) out.push(`  ${x.result.replace("_", " ")}: row ${x.row}, ${x.method} ${x.url}${x.asked_at ? ` at ${x.asked_at}` : ""}: ${x.why}`);
  }
  return [...out, `P17: ${c.pass} of ${d.rows.length} rows passed, ${c.fail} failed`
    + (c.not_checked ? `, ${c.not_checked} not checked (another method than GET)` : "")
    + (c.not_reached ? `, ${c.not_reached} not reached (the request cap)` : "")
    + (!c.pass && !c.fail ? ". No row was graded, and that is no pass" : "")];
}
