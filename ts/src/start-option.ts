// --start of `live` and `resource`: the user's shop and the stand-in for its payment service, started for one unpaid run and ended with it.
// These two commands send no payment, so the stand-in is asked what it supports and nothing else; whatever else reaches it is refused and
// told. src/x402conf/start_option.py is its twin and says the same words.
import net from "node:net";
import { SpawnedServer } from "./crash.js";
import { localPort, startDouble, startDoubleBeside, UNLISTED_HINT, type Double } from "./double.js";
import { handedEnv } from "./handed.js";
import { isLoopback } from "./pace.js";
import { untilDone } from "./process-group.js";

export const START_WAIT_MS = 60_000;
export const NOT_HERE = "--start goes with an address on this machine, and with a command: the run starts it and waits until it answers there. Nothing was started";
/** The run could not be made: nothing was graded, and the message says why. */
export class StartError extends Error { constructor(message: string, public standIn?: StandIn) { super(message); } }
export interface StandIn { url: string; supported: number; verify: number; settle: number; note?: string }
export interface StartedShop {
  /** Ends the command with all it started, and the stand-in. The second time it does nothing. */
  end(): Promise<StandIn>;
  /** Why the results can't be trusted: the shop ended by itself. */
  lost(): string | null;
}
export interface StartOptions { command: string; url: string; names?: readonly string[]; offers?: readonly string[]; waitMs?: number }

/** Whether anything takes a connection at the address, also a server that is slow to answer. */
function taken(url: string): Promise<boolean> {
  return new Promise((ok) => {
    const s = net.connect({ port: localPort(url) ?? Number(new URL(url).port || 80), host: new URL(url).hostname.replace(/^\[|\]$/g, "") });
    const say = (yes: boolean) => { s.destroy(); ok(yes); };
    s.setTimeout(1500, () => say(true));
    s.once("connect", () => say(true));
    s.once("error", () => say(false));
  });
}
async function answers(url: string, ms: number): Promise<boolean> {
  try { await (await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(ms) })).body?.cancel(); return true; } catch { return false; }
}

function told(double: Double): StandIn {
  const n = (path: string) => double.calls.filter((c) => c.path === path).length, verify = n("/verify"), settle = n("/settle");
  return { url: double.url, supported: n("/supported"), verify, settle, ...(verify + settle ? { note: `the server asked the suite's stand-in ${verify} time(s) to /verify `
    + `and ${settle} time(s) to /settle a payment, and this run sends no payment: each was refused` } : {}) };
}

export async function startShop(o: StartOptions): Promise<StartedShop> {
  const waitMs = o.waitMs ?? START_WAIT_MS;
  if (!isLoopback(o.url)) throw new StartError(NOT_HERE);   // the wait asks again and again, which no host elsewhere is asked
  if (await taken(o.url)) {
    throw new StartError(`something is already answering at ${o.url} before --start ran; refusing to grade a server this run did not start. Stop it or use a free port`);
  }
  const double = await startDoubleBeside(o.url, 0, (port) => startDouble(port, o.offers))
    .catch((e) => { throw new StartError(`the stand-in for the payment service failed to start: ${e instanceof Error ? e.message : String(e)}`); });
  double.refusesAll = "unpaid_run";
  const server = new SpawnedServer(o.command, handedEnv(double.url, o.names), "marked");
  const done = untilDone(() => server.killNow());
  let over: Promise<StandIn> | undefined;
  const end = () => (over ??= (async () => {
    try { await server.end(); } finally { done(); await double.close(); }
    return told(double);
  })());
  try {
    server.start();
    const until = Date.now() + waitMs;
    for (let up = false; !up;) {
      up = await answers(o.url, Math.max(1, Math.min(2000, until - Date.now())));
      if (server.unexpectedExit) {
        throw new StartError(`${server.unexpectedExit} before it answered at ${o.url}${double.calls.length ? `. ${UNLISTED_HINT}` : ""}`);
      }
      if (up) break;
      if (Date.now() >= until) throw new StartError(`no answer from ${o.url} within ${waitMs / 1000} s of --start`);
      await new Promise((ok) => setTimeout(ok, 200));
    }
  } catch (e) {
    const standIn = await end();
    if (e instanceof StartError) e.standIn = standIn;
    throw e;
  }
  return { end, lost: () => (server.unexpectedExit ? `${server.unexpectedExit} during the run; the results are not trustworthy` : null) };
}
