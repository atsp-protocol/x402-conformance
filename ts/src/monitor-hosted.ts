// The monitor's counts, sent to a receiver of the seller's choice (XC-401, docs/MONITOR.md). An output for paymentMonitor, and
// off until the seller gives it an address and a key: this file knows no address.
//
// A report holds six things of a count (network, scheme, phase, outcome, reason and how many), the id, and how many earlier
// counts were not confirmed. The id is the SHA-256 of the key; the key itself is never sent. The hour is left out: the receiver
// sets its own.
//
// A report is sent once. If no 204 comes back within three seconds, its counts are named in the next report as not confirmed,
// because they may have arrived. That number is added again when the report that names it is lost too, so it can be too high and
// never too low.
import type { MonitorCount } from "./monitor.js";

export const REPORT_FORMAT = "x402-conformance.monitor/1";
export const REPORT_TIMEOUT_MS = 3_000;
/** The receiver takes no larger report. Rows that do not fit are added to one row in which every field is "other". */
export const REPORT_MAX_BYTES = 8_192;

export type ReportRow = Omit<MonitorCount, "hour" | "outcome"> & { outcome: string };
export interface HostedOptions {
  /** The receiver's address. https, or http on loopback. */
  url?: string;
  /** 32 random bytes as 64 lowercase hex characters: `openssl rand -hex 32`. Whoever has it reads and deletes the counts. */
  key?: string;
}

const LOOPBACK = /^(?:localhost|127(?:\.\d{1,3}){3}|\[::1\])$/;
const KEY = /^[0-9a-f]{64}$/;
const OTHER: Omit<ReportRow, "count"> = { network: "other", scheme: "other", phase: "other", outcome: "other", reason: "other" };

/** The id under which a key's counts are kept: the SHA-256 of its 32 bytes, in hex. */
export async function monitorId(key: string): Promise<string> {
  const bytes = Uint8Array.from(key.match(/../g) ?? [], (h) => parseInt(h, 16));
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The counts of all hours together, the largest first, and as many rows as fit. */
function rowsOf(counts: MonitorCount[], room: number): ReportRow[] {
  const by = new Map<string, ReportRow>();
  for (const { network, scheme, phase, outcome, reason, count } of counts) {
    const k = [network, scheme, phase, outcome, reason].join(" "), row = by.get(k);
    if (row) row.count += count; else by.set(k, { network, scheme, phase, outcome, reason, count });
  }
  const rows = [...by.values()].sort((a, b) => b.count - a.count);
  if (JSON.stringify(rows).length <= room) return rows;
  const rest = { ...OTHER, count: 0 }, kept: ReportRow[] = [];
  let left = room - JSON.stringify([{ ...rest, count: Number.MAX_SAFE_INTEGER }]).length;
  for (const row of rows) {
    const size = JSON.stringify(row).length + 1;
    if (size <= left && Object.keys(OTHER).some((f) => row[f as keyof ReportRow] !== "other")) { kept.push(row); left -= size; }
    else rest.count += row.count;
  }
  return [...kept, rest];
}

/** The output that sends the counts, or undefined when neither an address nor a key is set: then nothing is ever sent.
 * One of the two alone, a key of another form and an address that is not https are errors at the start of the server. */
export function hostedOutput(options: HostedOptions = {}): ((counts: MonitorCount[]) => Promise<void>) | undefined {
  const { url, key } = options;
  if (!url && !key) return undefined;
  if (!url || !key) throw new TypeError(`hostedOutput: ${url ? "the key" : "the address"} is missing`);
  if (!KEY.test(key)) throw new TypeError("hostedOutput: the key is not 64 lowercase hex characters");   // never the key itself
  let to: URL;
  try { to = new URL(url); } catch { throw new TypeError("hostedOutput: the address is not a URL"); }
  if (to.protocol !== "https:" && !(to.protocol === "http:" && LOOPBACK.test(to.hostname)))
    throw new TypeError("hostedOutput: the address is not https");
  if (to.username || to.password) throw new TypeError("hostedOutput: the address holds a user name or a password");

  let id: Promise<string> | undefined;
  let lost = 0;
  let last: Promise<unknown> = Promise.resolve();
  async function send(counts: MonitorCount[]): Promise<void> {
    const sum = counts.reduce((n, row) => n + row.count, 0);
    if (!sum && !lost) return;
    let status = 0;
    try {
      const report = { format: REPORT_FORMAT, id: await (id ??= monitorId(key!)), not_confirmed: lost, counts: [] as ReportRow[] };
      report.counts = rowsOf(counts, REPORT_MAX_BYTES - JSON.stringify(report).length + 2);
      const answer = await fetch(to, { method: "POST", redirect: "manual", headers: { "content-type": "application/json" },
        body: JSON.stringify(report), signal: AbortSignal.timeout(REPORT_TIMEOUT_MS) });
      status = answer.status;
      void answer.body?.cancel().catch(() => {});
    } catch { /* no answer in time */ }
    if (status === 204) { lost = 0; return; }
    lost += sum;
    throw new Error("the report was not confirmed");   // paymentMonitor's flush answers false
  }
  // One report at a time, also when two monitors share this output.
  return (counts) => {
    const mine = last.then(() => send(counts));
    last = mine.catch(() => {});
    return mine;
  };
}
