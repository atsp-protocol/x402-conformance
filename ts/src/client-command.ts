// `x402conf-svm client --start "<command>"` (XC-392, XC-416, XC-422): the client checks C1 to C8 and C10 to C12 against a
// client the user starts. The command makes ONE paid call with the client under test, to the address in X402_RESOURCE_URL. For
// each check the suite's own seller (mock-server.ts) and the facilitator double run on 127.0.0.1, the check puts its recorder in
// front of the seller, and the library function grades what it saw, as it grades a client in code. C4 is the one that starts the
// command again: it ends it after its payment has settled, and looks whether the second start pays twice (client-resume.ts).
//
// The command gets the caller's environment and these names more:
//   X402_RESOURCE_URL         the address to pay, on 127.0.0.1
//   X402_CLIENT_NETWORK       the only network the client may pay on
//   X402_CLIENT_MAX_ATOMIC    the most it may pay, in atomic units
//   X402_JOB                  the name of the job this call is for: the same after C4's restart, another one for every other call
//   X402_STATE_DIR            a folder for what the client keeps of the job: empty for every call but C4's restart, removed after it
//   X402_CLIENT_TERMS         for C12 alone, and only with --holds: the agreed terms the client was given, as one JSON object with
//                             the members named in --holds (payee, asset, scheme, amount, resource)
// Its last line on stdout says what the client handed its caller, as one JSON object:
//   {"response": {"status": 200, "headers": {...}, "body": "..."}}   a Response
//   {"value": ...}                                                      anything else it resolved with
//   {"error": "..."}                                                    the error it rejected with
// A command that ends with a code other than 0, or runs past --timeout, is a client that rejected. One that cannot be started, or
// ends with 0 and no such line, stops the run: nothing is graded on a guess.
//
// This command talks to loopback alone and pays nothing. It reads, makes and stores no key: what the client signs with is the user's
// own. It must be a key that holds nothing: C2 offers payments that a good client refuses, and a faulty one signs them. Where the command itself connects to is not followed.
import { randomBytes } from "node:crypto";
import type { Double } from "./double.js";
import { BASE_SEPOLIA, DEVNET, startDouble } from "./double.js";
import { startMockResource } from "./mock-server.js";
import type { Result } from "./probe.js";
import { checkClientHandles402 } from "./client-status.js";
import { checkClientOfferPolicy } from "./client-offers.js";
import { checkClientKeepsV2 } from "./client-version.js";
import { checkClientRejectsPaymentRequiredContent } from "./client-content.js";
import { checkClientReportsPrice } from "./client-price.js";
import { checkClientRedirect } from "./client-redirect.js";
import { checkClientHeaderEncoding } from "./client-header.js";
import { checkClientEchoesExtensions } from "./client-echo.js";
import { checkClientStopsPaying } from "./client-repeat.js";
import { checkClientResumes, stateFolder } from "./client-resume.js";
import { checkClientKeepsTerms, ClientTimedOut, TERMS_MAX_ATOMIC, type Term } from "./client-terms.js";
import { startGroup } from "./process-group.js";
import { MAX_STDOUT, readAnswer } from "./process-client.js";

export const CLIENT_CHECKS = ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C10", "C11", "C12"] as const;
export const CLIENT_COMMAND_NETWORKS = [BASE_SEPOLIA, DEVNET] as const;
/** What the seller asks, and the maximum the client is given: the client may pay the seller's own offer and no more. */
export const PRICE_ATOMIC = "10000";
const NOT_FOUND = new Set([126, 127]);   // the shell's codes for a command that cannot be run, or is not there

/** The command could not say anything a check can grade: the run ends, with this reason. */
export class ClientCommandError extends Error {}

export interface ClientCommandOptions {
  network?: string;
  /** How long one call of the command may run (default 30 s). */
  timeoutMs?: number;
  /** The client is a fetch wrapper that hands back a Response by design (C5). */
  returnsResponse?: boolean;
  /** The agreed terms the client was given and compares each 402 with (C12). None: C12 is not applicable. */
  holds?: readonly Term[];
}

/** What the command's last line says the client handed its caller. */
function handed(stdout: Buffer): unknown {
  const line = stdout.toString("utf8").split(/\r?\n/).filter((l) => l.trim()).pop() ?? "";
  let said: unknown;
  try { said = JSON.parse(line); } catch { said = null; }
  if (said && typeof said === "object" && !Array.isArray(said) && Object.keys(said).length === 1 && "error" in said) {
    const e = (said as { error: unknown }).error;
    throw Object.assign(new Error(typeof e === "string" ? e : JSON.stringify(e)), e && typeof e === "object" ? { reported: e } : {});
  }
  try { return readAnswer(Buffer.from(line)); } catch (e) {
    throw new ClientCommandError("the command ended with 0, and its last line on stdout is not {\"response\": ...}, {\"value\": ...} "
      + `or {"error": ...}: ${(e as Error).message}`);
  }
}

/** One call of the command. `broken` is told when the command could not be graded at all. */
function call(command: string, env: NodeJS.ProcessEnv, timeoutMs: number, broken: (e: ClientCommandError) => void) {
  return (url: string, more: NodeJS.ProcessEnv = {}) => new Promise<unknown>((resolve, reject) => {
    const group = startGroup(command, { ...env, ...more, X402_RESOURCE_URL: url }, ["ignore", "pipe", "inherit"]);
    const child = group.child;
    const chunks: Buffer[] = [];
    let size = 0, over = false;
    const end = (f: () => void) => {
      if (over) return;
      over = true;
      clearTimeout(timer);
      // Nothing the command started outlives the call.
      group.end();
      f();
    };
    const unusable = (why: string) => end(() => { const e = new ClientCommandError(why); broken(e); reject(e); });
    const timer = setTimeout(() => end(() => reject(new ClientTimedOut(`the call ran past ${timeoutMs} ms and was ended`))), timeoutMs);
    child.stdout?.on("data", (c: Buffer) => {
      size += c.length;
      if (size > MAX_STDOUT) return unusable(`the command wrote more than ${MAX_STDOUT} bytes on stdout`);
      chunks.push(c);
    });
    child.on("error", (e) => unusable(`the command could not be started: ${e.message}`));
    child.on("close", (code, signal) => {
      if (code !== null && NOT_FOUND.has(code)) return unusable(`the command could not be run (the shell ended with ${code})`);
      end(() => {
        if (code !== 0) { reject(new Error(signal ? `the command was ended by ${signal}` : `the command ended with ${code}`)); return; }
        try { resolve(handed(Buffer.concat(chunks))); } catch (e) {
          if (e instanceof ClientCommandError) broken(e);
          reject(e);
        }
      });
    });
  });
}

/** A client that handed its caller a value and no Response has delivered the content: to a check that reads a status, a 200. */
const asResponse = (client: (url: string) => Promise<unknown>) => async (url: string): Promise<Response> => {
  const v = await client(url);
  return v instanceof Response ? v : new Response(JSON.stringify(v ?? null), { status: 200, headers: { "content-type": "application/json" } });
};

/** Runs the checks, one after the other, each against a seller and a double of its own. */
export async function runClientCommand(command: string, opts: ClientCommandOptions = {}): Promise<Result[]> {
  const network = opts.network ?? BASE_SEPOLIA;
  const env: NodeJS.ProcessEnv = { ...process.env, X402_CLIENT_NETWORK: network, X402_CLIENT_MAX_ATOMIC: PRICE_ATOMIC };
  let unusable: ClientCommandError | null = null;
  const start = call(command, env, opts.timeoutMs ?? 30_000, (e) => { unusable ??= e; });
  const own = randomBytes(4).toString("hex");   // no name of a call comes back in another run of the command
  let calls = 0;
  // Every call is an order of its own: a client that keeps a record must not take it for the one before (C12 calls it many times).
  const client = async (url: string, more: NodeJS.ProcessEnv = {}) => {
    const state = stateFolder();
    try { return await start(url, { ...more, X402_JOB: `call-${++calls}-${own}`, X402_STATE_DIR: state.dir }); } finally { state.remove(); }
  };
  const answers = asResponse((url) => client(url));
  const run: Record<Exclude<(typeof CLIENT_CHECKS)[number], "C4">, (url: string, double: Double) => Promise<Result>> = {
    // C1 waits for the call itself, so that a slow command is ended by --timeout and by nothing else
    C1: (url, d) => checkClientHandles402(answers, url, d, { timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C2: (url, d) => checkClientOfferPolicy(answers, url, d, { networks: [network], maxAmount: PRICE_ATOMIC }),
    C3: (url, d) => checkClientKeepsV2(answers, url, d),
    C5: (url) => checkClientRejectsPaymentRequiredContent(client, url, { returnsResponse: opts.returnsResponse === true }),
    C6: (url, d) => checkClientReportsPrice(client, url, d),
    C7: (url, d) => checkClientRedirect(answers, url, d),
    C8: (url, d) => checkClientHeaderEncoding(answers, url, d),
    C10: (url, d) => checkClientEchoesExtensions(answers, url, d),
    C11: (url) => checkClientStopsPaying(answers, url),
    // C12 has a seller of its own. Its dearest offer lies under the maximum the client is given here, or C2's rule would hide C12's.
    C12: () => checkClientKeepsTerms((url, terms) => client(url, { X402_CLIENT_TERMS: JSON.stringify(terms), X402_CLIENT_MAX_ATOMIC: TERMS_MAX_ATOMIC }),
      { holds: opts.holds ?? [], network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
  };
  const results: Result[] = [];
  for (const c of CLIENT_CHECKS) {
    if (c === "C4") {
      results.push(await checkClientResumes(command, { network, timeoutMs: opts.timeoutMs, maxAtomic: PRICE_ATOMIC }));
      continue;
    }
    const double = await startDouble(0);
    try {
      const seller = await startMockResource(double.url, "", 0, { network, extension: true });
      try { results.push(await run[c](seller.url, double)); } finally { await seller.close(); }
    } finally { await double.close(); }
    if (unusable) throw unusable;
  }
  return results;
}
