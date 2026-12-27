// The frame of ts/test/no-word-everywhere.test.ts: a front that turns one answer of a SOUND shop, or that one and all after it, into an answer that says nothing
// (an error, a limit, silence), and one run of a check's own probe behind it. The rows, one for each probe and shop, stand in no-word-rows*.ts.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { startDouble } from "../src/double.js";
import { retiredFor } from "../src/catalog.js";
import type { Result } from "../src/probe.js";
import { startSchemeDouble } from "../src/schemes.js";

/** One request as the front saw it. `n` counts all requests of the run in the order they came; `nthPaid` those that
 *  carry a payment and `nthSignIn` those that carry a sign-in; they are 0 for the others. */
export interface Seen { n: number; method: string; path: string; paid: boolean; nthPaid: number; nthSignIn: number; /** The JSON-RPC method, of an MCP server. */ rpc?: string;
  /** What the shop itself had answered, when it was asked before the front put its own answer there. */ shopSaid?: number }
/** Which request is turned: the nth alone, or the nth and all after it. `behind`: the shop takes the request and does its work, and only its answer is lost. */
export interface Turn { status: number; n: number; alone: boolean; behind?: true }
/** `at` puts the front before an address of the shop. */
export type At = (url: string) => string;
/** The front as a middleware, for a shop that knows its own address and would refuse a buyer who comes by another (a sign-in names it): it stands inside the shop then. */
export type Inside = (q: http.IncomingMessage, r: http.ServerResponse, next: () => void) => void;
export interface Started { /** The addresses the front stands before; none when it stands inside. */ origins: string[]; run(at: At, double: any): Promise<Result[]>; close(): Promise<unknown> }
export interface Row {
  /** The checks that this row answers for. */
  ids: string[];
  /** Starts the sound shop with `service` as its payment service. */
  start(service: string, inside: Inside): Promise<Started>;
  /** The payment service is the stand-in for the schemes upto, escrow and batch-settlement. */
  scheme?: true;
  /** The requests that are counted and turned; the others go through as they come. Without it all are: only a run that asks again and again until a server is up needs it. */
  counts?: (q: Pick<Seen, "paid" | "method" | "path">) => boolean;
  /** When a check's pass is right although these requests were turned: they decide nothing for it, or enough was left to compare. `why` says it, and `says` is what the
   *  result has to name then. Without an entry every request decides, and no pass is right. */
  passes?: Record<string, { when: (turned: Seen[], turn: Turn) => boolean; why: string; says?: RegExp | ((turn: Turn) => RegExp | null) }>;
  /** When a check may fail the shop, since the turned answer itself is what it grades, and why. */
  mayFail?: Record<string, { when: (turned: Seen[], turn: Turn) => boolean; why: string }>;
  /** When the probe may throw, and who says it then. */
  mayThrow?: { when: (turned: Seen[], turn: Turn) => boolean; why: string };
}

function counter(turn: Turn | null, counts: NonNullable<Row["counts"]> = () => true) {
  const seen: Seen[] = [], turned: Seen[] = [];
  let n = 0, paidSoFar = 0, signedIn = 0;
  const paysBy = (q: http.IncomingMessage) => q.headers["payment-signature"] !== undefined || q.headers["x-payment-tx"] !== undefined;
  /** Counts a request as it comes; what is called later, with its body, says whether it is turned. */
  const come = (q: http.IncomingMessage) => {
    const now = counts({ paid: paysBy(q), method: q.method ?? "", path: q.url ?? "" }), mine = now ? ++n : 0;
    return (text = ""): Seen | null => {
      if (!now) return null;
      const paid = paysBy(q) || text.includes('"x402/payment"'), rpc = /"method":"([^"]+)"/.exec(text)?.[1];
      const s: Seen = { n: mine, method: q.method ?? "", path: q.url ?? "", paid, nthPaid: paid ? ++paidSoFar : 0, nthSignIn: q.headers["sign-in-with-x"] !== undefined ? ++signedIn : 0, ...(rpc ? { rpc } : {}) };
      seen.push(s);
      if (!turn || !(turn.alone ? mine === turn.n : mine >= turn.n)) return null;
      turned.push(s);
      return s;
    };
  };
  const own = (q: http.IncomingMessage, r: http.ServerResponse) => (turn!.status === 0 ? void q.socket.destroy()
    : void r.writeHead(turn!.status, { "content-type": "application/json" }).end(q.method === "HEAD" ? undefined : '{"error":"busy"}'));
  const inside: Inside = (q, r, next) => {
    const s = come(q)();
    if (!s) return next();
    if (!turn!.behind) return own(q, r);
    const { writeHead, end } = r;   // the shop works as always; at its last word another one goes out
    r.write = (() => true) as any; r.writeHead = ((status: number) => { r.statusCode = status; return r; }) as any;
    r.end = (() => {
      s.shopSaid = r.statusCode; r.writeHead = writeHead; r.end = end;
      for (const h of r.getHeaderNames()) r.removeHeader(h);
      own(q, r); return r;
    }) as any;
    next();
  };
  return { seen, turned, come, own, inside };
}

async function front(origins: string[], turn: Turn | null, { come, own }: ReturnType<typeof counter>) {
  const servers: http.Server[] = [], stands = new Map<string, string>();
  for (const origin of origins.map((o) => new URL(o))) {
    const srv = http.createServer((q, r) => {
      const read = come(q), parts: Buffer[] = [];
      q.on("data", (c) => parts.push(c)); q.on("end", () => {
        const body = Buffer.concat(parts), s = read(body.toString("utf8"));
        if (s) {
          if (!turn!.behind) return own(q, r);
          const asked = http.request({ host: origin.hostname, port: origin.port, path: q.url, method: q.method, headers: q.headers, agent: false }, (a) => { s.shopSaid = a.statusCode; a.resume(); a.on("end", () => own(q, r)); a.on("error", () => own(q, r)); });
          asked.on("error", () => own(q, r)); r.on("close", () => asked.destroy());
          return void asked.end(body);
        }
        const up = http.request({ host: origin.hostname, port: origin.port, path: q.url, method: q.method, headers: q.headers, agent: false }, (a) => {
          r.writeHead(a.statusCode!, a.rawHeaders as unknown as http.OutgoingHttpHeaders); a.pipe(r);
        });
        up.on("error", () => r.destroy()); r.on("close", () => up.destroy());
        up.end(body);
      });
    });
    await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
    servers.push(srv); stands.set(origin.origin, `http://127.0.0.1:${(srv.address() as AddressInfo).port}`);
  }
  const at: At = (url) => { const o = new URL(url).origin, to = stands.get(o); if (!to) throw new Error(`no front stands before ${o}`); return to + url.slice(o.length); };
  return { at, close: async () => { for (const s of servers) { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); } } };
}

/** One run of a row's probe, with one request turned, that one and the rest, or none. */
export async function look(row: Row, turn: Turn | null): Promise<{ results: Result[]; seen: Seen[]; turned: Seen[]; threw?: string }> {
  const double: any = row.scheme ? await startSchemeDouble(0) : await startDouble(0), c = counter(turn, row.counts), shop = await row.start(double.url, c.inside), f = await front(shop.origins, turn, c);
  try { return { results: await shop.run(f.at, double), seen: c.seen, turned: c.turned }; }
  catch (e) { if (!turn) throw e; return { results: [], seen: c.seen, turned: c.turned, threw: String((e as Error)?.message ?? e).slice(0, 200) }; }
  finally { await f.close(); await shop.close(); await double.close(); }
}

export const idOf = (r: Result): string => r.check.split(" ")[0];
/** What a sound shop may not hear, for one run in which `turned` was turned: an empty list, or one line for each wrong word. */
export function wrongWords(row: Row, turn: Turn, results: Result[], turned: Seen[], threw?: string): string[] {
  const at = `${turn.status || "silence"}${turn.behind ? " behind the shop" : ""} at request ${turn.n}${turn.alone ? " alone" : " and after"}`, out: string[] = [];
  if (!turned.length) return out;   // the run was shorter this time: nothing was turned
  if (threw !== undefined && !row.mayThrow?.when(turned, turn)) out.push(`THE PROBE THROWS, ${at}: ${threw}`);
  for (const r of results.filter((x) => retiredFor(idOf(x)) === null)) {   // a deprecated check is shown as not applicable and counted nowhere
    const id = idOf(r), right = row.passes?.[id];
    if (r.status === "fail" && !row.mayFail?.[id]?.when(turned, turn)) out.push(`${id} FAILS the sound shop, ${at}: ${JSON.stringify(r.detail)}`);
    if (r.status !== "pass" || !row.ids.includes(id)) continue;
    if (!right?.when(turned, turn)) out.push(`${id} PASSES, ${at}, and that request decides: ${JSON.stringify(r.detail)}`);
    else if (typeof right.says === "function" ? right.says(turn)?.test(JSON.stringify(r.detail)) === false : right.says?.test(JSON.stringify(r.detail)) === false) out.push(`${id} PASSES, ${at}, and doesn't name what it did not see: ${JSON.stringify(r.detail)}`);
  }
  return out;
}
/** The wrong words of many runs, one line for each check and kind: at which turns, and the first of them as it came. */
export function grouped(wrong: string[]): string[] {
  const by = new Map<string, string[]>();
  for (const w of wrong) { const k = w.slice(0, w.indexOf(", ")); by.set(k, [...(by.get(k) ?? []), w]); }
  return [...by].sort(([a], [b]) => a.localeCompare(b)).map(([k, ws]) => `${k}: ${ws.length} turns (${ws.map((w) => w.slice(k.length + 2).split(/[:,] /)[0].replace(" at request ", "@").replace(" and after", "+").replace(" alone", "").replace(" behind the shop", "behind")).join(" ")}). The first: ${ws[0].slice(0, 600)}`);
}
/** For a row's `passes`: `when`, or the turn was "behind" and each turned request is one of the nth paid ones: the shop had them, and what they ask was seen elsewhere. */
export const orBehind = (when: (turned: Seen[]) => boolean, ...nth: number[]) => (turned: Seen[], turn: Turn): boolean =>
  when(turned) || (turn.behind === true && turned.every((q) => nth.includes(q.nthPaid)));
/** Every turn of a run of `count` requests: each request alone and with all after it at 503, at a limit and at silence each one alone, and at 503 behind the shop. */
export const turnsOf = (count: number): Turn[] => Array.from({ length: count }, (_, i) => i + 1).flatMap((n) =>
  [{ status: 503, n, alone: true }, { status: 503, n, alone: false }, { status: 429, n, alone: true }, { status: 0, n, alone: true }, { status: 503, n, alone: true, behind: true }]);
/** Runs `job` for each of `list`, `width` side by side: each run has a shop, a stand-in and a front of its own. */
export async function sideBySide<T>(list: T[], width: number, job: (x: T) => Promise<void>): Promise<void> {
  let next = 0;
  await Promise.all(Array.from({ length: width }, async () => { while (next < list.length) await job(list[next++]); }));
}
