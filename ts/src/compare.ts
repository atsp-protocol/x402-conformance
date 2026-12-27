// XC-474: `x402conf-svm compare OLD NEW`: two reports of the same kind, and what is different. src/x402conf/compare.py is its twin: for
// the same two files both print the same bytes.
//
// It reads two files and sends nothing. Either file may come from somebody else, so what stands in it is data: nothing of it is run, a
// check is named by its id alone, and the few texts that are repeated (an address, a version, the name of an option) are printed in
// plain ASCII between quotes, the way `x402conf report` prints a file's name, and cut when they are long.
import { closeSync, openSync, readSync } from "node:fs";
import { retiredFor } from "./catalog.js";

export const COMPARE_SCHEMA = "x402-conformance.compare/1";
const MAX_BYTES = 32 << 20, MAX_DEPTH = 200, MAX_TEXT = 300;
const KINDS = ["resource-402", "resource-server", "facilitator-supported", "facilitator", "self-test", "client", "mcp-tool"];
// What a document that names no kind says it is: what the commands wrote before they named one.
const MODES = new Map([["resource-GET-only", "resource-402"], ["resource-unpaid", "resource-402"], ["resource-advertised", "resource-402"],
  ["live-unpaid", "resource-402"], ["mcp-unpaid", "mcp-tool"], ["mcp-paid", "mcp-tool"], ["live-GET-only", "facilitator-supported"], ["offline", "self-test"]]);
const STATES = ["pass", "fail", "unsupported", "not_applicable", "not_run"];
const RANK = ["fail", "pass", "unsupported", "not_run", "not_applicable"];
const ID = /^([A-Z]{1,3})([0-9]{1,4})([a-z]?)(?=[ :]|$)/;
const WHY: Record<string, string> = { not_run: "not run there", unsupported: "unsupported there", not_applicable: "not applicable there",
  newer_version: "a newer version has it" };
type Obj = Record<string, unknown>;
interface Row { check: string; target?: string }
interface Alone extends Row { graded_in: "old" | "new"; result: string; why: string }
interface Asked { what: string; old?: string | string[]; new?: string | string[]; names?: string[] }
export interface Compared { schema: string; kind: string; same_question: boolean; question: Asked[]; mended: Row[]; worse: Row[];
  still_failing: Row[]; in_one_alone: Alone[]; graded_in_both: number; exit_code: number }

/** The two files can't be compared; the text is the suite's own. */
class NoCompare extends Error {}

const obj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
/** A member of its own, never one that every object has. */
const own = (o: Obj, k: string): unknown => (Object.hasOwn(o, k) ? o[k] : undefined);
/** JSON in plain ASCII, as Python writes it. */
const ascii = (x: unknown, indent?: number): string => JSON.stringify(x, null, indent)
  .replace(/[\u007f-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
/** A text of a file for a terminal: ASCII between quotes, every other character written as its number, cut when long. */
const plain = (text: string): string => { const s = ascii(text); return s.length <= MAX_TEXT ? s : `${s.slice(0, MAX_TEXT)}..."`; };
/** The same text for --json: itself, or what is printed of it when it is long. */
const kept = (text: string): string => (ascii(text).length <= MAX_TEXT ? text : plain(text));
const byText = (a: string, b: string): number => { const x = ascii(a), y = ascii(b); return x < y ? -1 : x > y ? 1 : 0; };

/** The document of one file. */
function read(raw: Buffer, name: string): Obj {
  if (raw.length > MAX_BYTES) throw new NoCompare(`${name} is too large to be a report`);
  let text: string, doc: unknown;
  try { text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw); } catch { throw new NoCompare(`${name} is no text in UTF-8`); }
  let depth = 0;
  for (const m of text.matchAll(/"[^"\\]*(?:\\[\s\S][^"\\]*)*"|[[\]{}]/g)) {
    depth += m[0] === "[" || m[0] === "{" ? 1 : m[0] === "]" || m[0] === "}" ? -1 : 0;
    if (depth > MAX_DEPTH) throw new NoCompare(`${name} is nested too deep to be a report`);
  }
  try { doc = JSON.parse(text); } catch { throw new NoCompare(`${name} is no JSON`); }
  if (!obj(doc)) throw new NoCompare(`${name} holds no report of this suite`);
  return doc;
}

function kindOf(doc: Obj, name: string): string {
  const kind = own(doc, "kind") ?? undefined, mode = own(doc, "mode") ?? undefined;
  if (kind === "self-test" && own(doc, "subject") === "client") return "client";   // so written until 2.1.0
  if (kind === "resource-402" && (mode === "mcp-paid" || mode === "mcp-unpaid")) return "mcp-tool";   // a paid tool's run, until 2.1.0
  if (typeof kind === "string" && KINDS.includes(kind)) return kind;
  if (kind === undefined && typeof mode === "string" && MODES.has(mode)) return MODES.get(mode)!;
  if (kind === undefined && mode === undefined && typeof own(doc, "resource") === "string" && !Object.hasOwn(doc, "demo")) return "resource-server"; // probe, until 2.1.0
  throw new NoCompare(`${name} holds no report of this suite`);
}

/** Each check with its state. One id may stand in several rows (a route each): the worst of them counts. A deprecated check counts nowhere. */
function checksOf(rows: unknown, name: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const r of Array.isArray(rows) ? rows : [null]) {
    const said = obj(r) ? own(r, "status") : undefined, passed = obj(r) ? own(r, "pass") : undefined, check = obj(r) ? own(r, "check") : undefined;
    const id = typeof check === "string" ? ID.exec(check)?.[0] : undefined;
    const state = typeof said === "string" && STATES.includes(said) ? said : typeof passed === "boolean" ? (passed ? "pass" : "fail") : undefined;
    if (id === undefined || state === undefined) throw new NoCompare(`${name}: its results are not those of a run`);
    if (retiredFor(id) !== null) continue;
    const was = out.get(id);
    out.set(id, was !== undefined && RANK.indexOf(was) < RANK.indexOf(state) ? was : state);
  }
  return out;
}

/** [address, its checks] for each address of the report. */
function runsOf(doc: Obj, name: string): [string, Map<string, string>][] {
  const rows = own(doc, "results"), inner = own(doc, "reports");
  const each = [rows, inner].flatMap((part) => (Array.isArray(part) ? part.filter((r) => obj(r) && Object.hasOwn(r, "target")) : []));
  if ([doc, ...each].some((d) => (own(d as Obj, "error") ?? null) !== null)) {
    throw new NoCompare(`${name} is of a run that broke off, or that had no answer from an address: what it holds is not the whole run`);
  }
  let found: [unknown, unknown][];
  if (Array.isArray(inner) && inner.length) found = inner.map((r) => (obj(r) ? [own(r, "target"), own(r, "results")] : [undefined, undefined]));
  else if (obj(rows) && Object.hasOwn(rows, "reference")) found = [["the suite's own reference", rows.reference]];
  else if (Array.isArray(rows) && rows.length && rows.every((r) => obj(r) && Object.hasOwn(r, "checks") && Object.hasOwn(r, "target"))) {
    found = rows.map((r) => [r.target, r.checks]);
  } else found = [[own(doc, "target") ?? own(doc, "resource") ?? "", rows ?? own(doc, "checks")]];
  const out: [string, Map<string, string>][] = [];
  for (const [target, checks] of found) {
    if (typeof target !== "string") throw new NoCompare(`${name}: its results are not those of a run`);
    if (out.some(([t]) => t === target)) throw new NoCompare(`${name}: it holds one address twice`);
    out.push([target, checksOf(checks, name)]);
  }
  return out;
}

/** What produced the report: the object of evidence, wherever this document keeps it. */
function blockOf(doc: Obj): Obj {
  const made = own(doc, "provenance"), rows = own(doc, "results"), first = Array.isArray(rows) && obj(rows[0]) ? rows[0] : {};
  return [obj(made) ? own(made, "run") : undefined, own(doc, "evidence"), own(first, "evidence")].find(obj) ?? {};
}

function versionOf(doc: Obj, block: Obj): string {
  for (const v of [own(doc, "version"), own(block, "suite_version")]) if (typeof v === "string") return v;
  const tool = own(doc, "tool");
  return (typeof tool === "string" ? / ([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})$/.exec(tool)?.[1] : undefined) ?? "";
}

function same(a: unknown, b: unknown): boolean {
  if (obj(a) && obj(b)) { const k = Object.keys(a); return k.length === Object.keys(b).length && k.every((x) => Object.hasOwn(b, x) && same(a[x], b[x])); }
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => same(x, b[i]));
  return a === b;
}

/** Whether version a is an earlier one than b, both read as three numbers. */
function older(a: string, b: string): boolean {
  const [x, y] = [a, b].map((v) => /^([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})$/.exec(v)?.slice(1).map(Number));
  const at = x && y ? x.findIndex((n, i) => n !== y[i]) : -1;
  return at >= 0 && x![at] < y![at];
}

function byId(a: string, b: string): number {
  const [x, y] = [a, b].map((i) => ID.exec(i)!), less = (p: string | number, q: string | number) => (p < q ? -1 : p > q ? 1 : 0);
  return less(x[1], y[1]) || less(Number(x[2]), Number(y[2])) || less(x[3], y[3]) || less(a, b);
}

/** What is different between two documents, as --json prints it. */
export function compare(old: Obj, now: Obj): Compared {
  const kind = kindOf(old, "OLD"), other = kindOf(now, "NEW");
  if (kind !== other) throw new NoCompare(`the two files are reports of different kinds: ${kind} and ${other}`);
  const before = runsOf(old, "OLD"), after = runsOf(now, "NEW"), blocks = [blockOf(old), blockOf(now)];
  const v = [versionOf(old, blocks[0]), versionOf(now, blocks[1])];
  const [o, n] = blocks.map((b) => own(b, "options")).map((x): Obj => (obj(x) ? x : {}));
  const names = [...new Set([...Object.keys(o), ...Object.keys(n)])].filter((k) => !Object.hasOwn(o, k) || !Object.hasOwn(n, k) || !same(o[k], n[k])).sort(byText);
  const targets = [before.map(([t]) => t), after.map(([t]) => t)];
  const asked: Asked[] = [];
  if (!same([...targets[0]].sort(byText), [...targets[1]].sort(byText))) asked.push({ what: "target", old: targets[0].map(kept), new: targets[1].map(kept) });
  if (names.length) asked.push({ what: "options", names: names.map(kept) });
  if (v[0] !== v[1]) asked.push({ what: "version", old: kept(v[0]), new: kept(v[1]) });
  const there = new Map(before);
  // one address each: they are the pair, also where a port or a host is another
  const pairs: [string, Map<string, string>, Map<string, string>][] = before.length === 1 && after.length === 1 ? [[after[0][0], before[0][1], after[0][1]]]
    : after.filter(([t]) => there.has(t)).map(([t, c]) => [t, there.get(t)!, c]);
  const out: Compared = { schema: COMPARE_SCHEMA, kind, same_question: !asked.length, question: asked, mended: [], worse: [], still_failing: [],
    in_one_alone: [], graded_in_both: 0, exit_code: 0 };
  const graded = (s: string | undefined): s is string => s === "pass" || s === "fail";
  for (const [target, a, b] of pairs) {
    const at = pairs.length > 1 ? { target: kept(target) } : {};
    for (const i of [...new Set([...a.keys(), ...b.keys()])].sort(byId)) {
      const x = a.get(i), y = b.get(i);
      if (graded(x) && graded(y)) {
        out.graded_in_both++;
        if (x === "fail" || y === "fail") (x === y ? out.still_failing : y === "pass" ? out.mended : out.worse).push({ check: i, ...at });
      } else if (graded(x) || graded(y)) {
        const here = graded(x) ? "old" : "new", gone = graded(x) ? y : x, [lacks, has] = graded(x) ? [v[1], v[0]] : v;
        out.in_one_alone.push({ check: i, ...at, graded_in: here, result: (graded(x) ? x : y)!,
          why: gone ?? (older(lacks, has) && !names.length ? "newer_version" : "not_run") });
      }
    }
  }
  if (!out.graded_in_both) throw new NoCompare("no check was graded in both, so there is nothing to compare");
  out.exit_code = out.worse.length ? 1 : 0;
  return out;
}

/** The same for a person. */
function linesOf(d: Compared): string[] {
  const at = (r: Row) => r.check + (r.target === undefined ? "" : ` at ${plain(r.target)}`);
  const of = (texts: string | string[] = []) => [texts].flat().map((t) => (t ? plain(t) : "none named")).join(", ");
  const out: string[] = [];
  if (d.question.length) {
    out.push("THE TWO RUNS DID NOT ASK THE SAME THING, so what follows says less than it seems to:");
    for (const q of d.question) out.push(q.what === "options" ? `  options that differ: ${of(q.names)}` : `  ${q.what}: ${of(q.old)} before, ${of(q.new)} now`);
  } else out.push("The two runs asked the same thing: the same target, options and version.");
  out.push(`${d.kind}: ${d.graded_in_both} ${d.graded_in_both === 1 ? "check" : "checks"} graded in both runs.`);
  for (const [rows, words] of [[d.worse, "WORSE, passed before and fails now"], [d.mended, "MENDED, failed before and passes now"],
    [d.still_failing, "STILL FAILS, before and now"]] as const) if (rows.length) out.push(`${words}: ${rows.map(at).join(", ")}`);
  for (const [here, words] of [["old", "GRADED BEFORE ALONE"], ["new", "GRADED NOW ALONE"]]) {
    const rows = d.in_one_alone.filter((r) => r.graded_in === here);
    if (rows.length) out.push(`${words}: ${rows.map((r) => `${at(r)} (${r.result}; ${WHY[r.why]})`).join(", ")}`);
  }
  out.push(d.worse.length ? "A check that passed before fails now (exit 1)." : "Nothing got worse (exit 0).");
  return out;
}

function load(path: string, name: string): Buffer {
  let fd: number | undefined;
  try {
    fd = openSync(path, "r");
    const parts: Buffer[] = [];
    for (let size = 0; size <= MAX_BYTES;) {
      const part = Buffer.alloc(1 << 20), n = readSync(fd, part);
      if (!n) break;
      parts.push(part.subarray(0, n)); size += n;
    }
    return Buffer.concat(parts);
  } catch { throw new NoCompare(`${name} could not be read`); } finally { if (fd !== undefined) closeSync(fd); }
}

/** The command: what goes to stdout and to stderr, and the exit code. */
export function compareFiles(old: string, now: string, json: boolean): { code: number; out: string; err: string } {
  try {
    const raw = [load(old, "OLD"), load(now, "NEW")], d = compare(read(raw[0], "OLD"), read(raw[1], "NEW"));
    return { code: d.exit_code, out: `${json ? ascii(d, 1) : linesOf(d).join("\n")}\n`, err: "" };
  } catch (e) {
    if (!(e instanceof NoCompare)) throw e;
    return { code: 2, out: json ? `${ascii({ schema: COMPARE_SCHEMA, error: e.message, exit_code: 2 }, 1)}\n` : "",
      err: `compare: the two files can't be compared: ${e.message} (exit 2)\n` };
  }
}
