// XC-474: which check a request of --log belongs to, and the requests that don't go by fetch.
//
// The checks of a run come one after the other, so the check that is at work when a request leaves is the one that sent it. Each says
// its id with requestsOf() before it sends. Where one request serves several checks, or a family of checks is asked as one, all of them
// are named, and the report says that the line can't be given to one of them.
import { bareId } from "./upstream.js";

export interface Noted { answered(status: number | null, headers?: [string, string][], body?: string): void; failed(why: string): void }
/** `known`: of a request that is somebody else's, the headers whose value may be written; of every other one the name and the length are. */
export type Note = (method: string, url: string, headers: [string, string][], bodyBytes?: number, known?: ReadonlySet<string>) => Noted;

let atWork: readonly string[] = [];
let note: Note | undefined;

/** From now on the requests of this run are those of these checks; without one, of none. */
export function requestsOf(...ids: string[]): void { atWork = ids; }
export const checksAtWork = (): readonly string[] => atWork;

/** --log: where a check that sends by node:http says so. undefined ends it. */
export function noteRequests(to: Note | undefined): void { note = to; }
/** Says a request that doesn't go by fetch, before it is sent; the answer is said on what comes back. Without --log nothing is kept. */
export const noteRequest: Note = (...said) => note?.(...said) ?? { answered: () => undefined, failed: () => undefined };

interface Row { check: string; pass: boolean; status?: string }
const NOTE = "these requests served several checks, so a line can't be given to one of them for certain";
const NONE = "no request of this run is known to be this check's own";

/** Each failed result with the lines of its requests in the log. `asked[n - 1]` holds the ids of the checks of line n. */
export function withLines<T>(results: readonly T[], asked: readonly (readonly string[])[]): T[] {
  const rows = results as readonly (T & Row)[], ran = new Set(rows.map((r) => bareId(r.check)));
  return rows.map((r) => {
    if ((r.status ?? (r.pass ? "pass" : "fail")) !== "fail") return r;
    const id = bareId(r.check), mine = asked.flatMap((ids, i) => (ids.includes(id) ? [i + 1] : []));
    const others = [...new Set(mine.flatMap((n) => asked[n - 1]))].filter((i) => i !== id && ran.has(i));
    return { ...r, requests: mine, ...(others.length ? { requests_shared_with: others, requests_note: NOTE } : mine.length ? {} : { requests_note: NONE }) };
  });
}
