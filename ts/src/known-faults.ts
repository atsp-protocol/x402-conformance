// XC-479: which faults of the suite's own a release is known to have. src/x402conf/known_faults.py is its twin, word for word.
// The list is docs/known-faults.json. A package carries it as it was at its release (known-faults-data.ts), and nothing is fetched:
// `--known-faults URL-or-FILE` reads a newer one, once. What can't be read is said, the package's own list is used, and no verdict and
// no exit code moves by any of it.
import { closeSync, openSync, readSync } from "node:fs";
import { DATA } from "./known-faults-data.js";
import { fetchNoFollow } from "./nofollow.js";
import { isLoopback } from "./pace.js";
import { bareId } from "./upstream.js";

export const FILE = "https://raw.githubusercontent.com/atsp-protocol/x402-conformance/main/docs/known-faults.json";
const SCHEMA = "x402-conformance.known-faults/1";
const PROGRAM = "x402conf-svm";
const MAX_BYTES = 1 << 20;
const WAIT_MS = 10_000;
const ADDRESS = /^[a-z][a-z0-9+.-]*:\/\//i;
const RELEASE = /^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$/;
const DATE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;
const ID = /^K[0-9]{1,4}$/;
const LINE = /^[ -~]{1,600}$/;   // one line of plain text: it is printed beside the suite's own words

/** Why a list can't be used, in the suite's own words: nothing of the file or of an answer is repeated. */
class NotRead extends Error {}

interface Entry { id: string; releases: string[]; where: string[]; beside?: string[]; sentence?: string; mended_in?: string; only_in?: string }
interface Faults { version: number; date: string; noneKnown: string[]; entries: Entry[]; readFrom: string; notRead?: string }
/** What an entry says of one line. */
export interface KnownFault { id: string; sentence: string; mended_in?: string }
/** `known_faults` of a report: which list was used, and which of its entries speak of the release that made the result: none known is
 *  [], and null says that the list doesn't speak of that release. */
export interface KnownFaults { file: string; version: number; date: string; read_from: string; releases: Record<string, string[] | null>; not_read?: string }

const texts = (v: unknown, form: RegExp): boolean => Array.isArray(v) && v.every((x) => typeof x === "string" && form.test(x));

function sound(e: any): boolean {
  if (e === null || typeof e !== "object" || Array.isArray(e)) return false;
  return texts([e.id], ID) && texts(e.releases, RELEASE) && texts(e.where, LINE)
    && (e.beside === undefined || (texts(e.beside, LINE) && texts([e.sentence], LINE)))
    && (e.mended_in === undefined || texts([e.mended_in], RELEASE)) && (e.only_in === undefined || texts([e.only_in], LINE));
}

/** The list, when a program can use it. A member that this release doesn't know is left aside: a newer file may have one. */
function accept(d: any, readFrom: string): Faults {
  if (d === null || typeof d !== "object" || d.schema !== SCHEMA) throw new NotRead(`it is no ${SCHEMA} file`);
  if (!Number.isInteger(d.version) || d.version <= 0 || d.version >= 1e9 || !texts([d.date], DATE)) {
    throw new NotRead("its version or its date is missing or malformed");
  }
  const none = d.none_known === undefined ? [] : d.none_known;
  if (!Array.isArray(d.entries) || !texts(none, RELEASE)) throw new NotRead("its entries are missing or malformed");
  const bad = d.entries.findIndex((e: unknown) => !sound(e));
  if (bad >= 0) throw new NotRead(`its entry number ${bad + 1} is malformed`);
  return { version: d.version, date: d.date, noneKnown: none, entries: d.entries, readFrom };
}

/** One GET, no redirect followed, with a limit on the size and on the whole time. */
async function fetched(address: string, userAgent: string): Promise<Buffer> {
  const scheme = URL.canParse(address) ? new URL(address).protocol : "";
  if (scheme !== "https:" && !(scheme === "http:" && isLoopback(address))) {
    throw new NotRead("an address is https, or http on this machine alone; nothing was sent");
  }
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    const res = await fetchNoFollow(address, { headers: { accept: "application/json", "user-agent": userAgent }, signal: stop.signal });
    if (res.status !== 200) throw new NotRead(`the address answered ${res.status}`);
    const parts: Uint8Array[] = [];
    let size = 0;
    for await (const part of res.body ?? []) {
      parts.push(part);
      if ((size += part.length) > MAX_BYTES) break;
    }
    return Buffer.concat(parts);
  } catch (e) {
    throw e instanceof NotRead ? e : new NotRead("the address gave no whole answer");   // the run goes on with the package's own list
  } finally {
    clearTimeout(timer);
    stop.abort();
  }
}

function fromFile(path: string): Buffer {
  const buf = Buffer.alloc(MAX_BYTES + 1);
  let fd: number | undefined, size = 0;
  try {
    fd = openSync(path, "r");
    for (let n = 1; n > 0 && size < buf.length; size += n) n = readSync(fd, buf, size, buf.length - size, null);
  } catch {
    throw new NotRead("the file can't be read");
  } finally {
    if (fd !== undefined) closeSync(fd);
  }
  return buf.subarray(0, size);
}

const packaged = (): Faults => accept(DATA, "the package");
let current: Faults | undefined;
const list = (): Faults => (current ??= packaged());

/** The list for this run: what --known-faults names, or without it the package's own. */
export async function useKnownFaults(source: string | undefined, userAgent: string): Promise<void> {
  current = undefined;
  if (source === undefined) return;
  const address = ADDRESS.test(source);
  try {
    const raw = address ? await fetched(source, userAgent) : fromFile(source);
    if (raw.length > MAX_BYTES) throw new NotRead("it is too large: more than 1 MiB");
    let doc: unknown;
    try { doc = JSON.parse(raw.toString("utf8")); } catch { throw new NotRead("it holds no JSON"); }
    current = accept(doc, address ? "the address given" : "the file given");
  } catch (e) {
    if (!(e instanceof NotRead)) throw e;
    current = { ...packaged(), notRead: e.message };
  }
}

/** What the entries of a release say of one line: the check's id, and whether it is a pass, a failure or unsupported. */
export function besideLine(check: string, status: string, release: string): KnownFault[] {
  const id = bareId(check);
  return list().entries.filter((e) => e.releases.includes(release) && e.where.includes(id) && e.beside?.includes(status)
      && (e.only_in ?? PROGRAM) === PROGRAM)
    .map((e) => ({ id: e.id, sentence: e.sentence!, ...(e.mended_in ? { mended_in: e.mended_in } : {}) }));
}

export function knownFaultsOf(release: string): KnownFaults {
  const l = list(), ids = l.entries.filter((e) => e.releases.includes(release)).map((e) => e.id);
  return { file: FILE, version: l.version, date: l.date, read_from: l.readFrom,
    releases: { [release]: ids.length || l.noneKnown.includes(release) ? ids : null }, ...(l.notRead ? { not_read: l.notRead } : {}) };
}

/** Each sentence in a line of its own, with the check it stands beside. */
export const faultLines = (results: ReadonlyArray<{ check: string; pass: boolean; status?: string; known_fault?: KnownFault[] }>): string[] =>
  results.flatMap((r) => (r.known_fault ?? []).map((k) => `KNOWN FAULT beside ${bareId(r.check)} `
    + `(${r.status ?? (r.pass ? "pass" : "fail")}): ${k.sentence} (${k.id}${k.mended_in ? `, mended in ${k.mended_in}` : ""})`));

/** For a person: the list's address, its version and date, and how many of its entries speak of the release. */
export function closingFaults(said: KnownFaults): string[] {
  const told = Object.entries(said.releases).map(([release, ids]) => `${release}: ${ids === null ? "the list says nothing of it" : ids.length || "none"}`);
  return [...(said.not_read ? [`Known faults: what --known-faults names was not used: ${said.not_read}. The package's own list stands in.`] : []),
    `Known faults of ${told.join("; of ")}. The list is version ${said.version} of ${said.date}, from ${said.read_from}; `
      + `the newest is at ${said.file} (--known-faults reads it).`];
}
