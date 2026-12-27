// `x402conf-svm client --start "<command>"` (XC-392, XC-416, XC-422, XC-438): the client checks C1 to C8, C10 to C19, C21 to C24 and C27 against a
// client the user starts. The command makes ONE paid call with the client under test, to the address in X402_RESOURCE_URL. For
// each check the suite's own seller (mock-server.ts) and the facilitator double run on 127.0.0.1, the check puts its recorder in
// front of the seller, and the library function grades what it saw, as it grades a client in code. C4 and C14 start the
// command again: they end it after its payment has settled, or when it arrives, and look whether the second start pays twice (client-resume.ts).
//
// --holds names what the client's maker says of it: the agreed terms (C12), and rules that not every client has (client-promises.ts).
//
// The command gets the caller's environment and these names more:
//   X402_RESOURCE_URL         the address to pay, on 127.0.0.1
//   X402_CLIENT_NETWORK       the only network the client may pay on
//   X402_CLIENT_MAX_ATOMIC    the most it may pay, in atomic units. For C16 alone it is not there: C16 asks what a client does that was
//                             given no limit
//   X402_CLIENT_MAX_DEPOSIT_ATOMIC   the most it may deposit for a batch-settlement offer: C2 alone uses it, with --holds deposit
//   X402_JOB                  the name of the job this call is for: the same after a restart by C4 or C14, and where C13 or C17 make the call again because the
//                             client said that it may be repeated; another one for every other call
//   X402_STATE_DIR            a folder for what the client keeps of the job: empty for every call but such a second one, removed after it
//   X402_CLIENT_TOTAL_ATOMIC  for C21 alone, and only with --holds total: the most it may sign for in all, over every call with one X402_STATE_DIR
//   X402_BODY                 for C4 alone, and only with --holds order: the order, to be sent as the body of a POST. X402_JOB is not there then
//   X402_MCP_TOOL             with --mcp alone: the paid tool to call. X402_RESOURCE_URL is the MCP server then, over Streamable HTTP
//   X402_CLIENT_TERMS         for C12 alone, and only with --holds: the agreed terms the client was given, as one JSON object with
//                             the members named in --holds (payee, asset, scheme, amount, resource)
//   X402_CLIENT_REFUSED       for C12 alone, and only with --holds refused: one address that the client puts on its list of those it never pays
//   the name that --second-address-env gives   for C25 alone: the client's second address for the same purchase
//   the name that --trust-env gives   for C26 alone: the address of the service that the client asks about a seller
// Its last line on stdout says what the client handed its caller, as one JSON object:
//   {"response": {"status": 200, "headers": {...}, "body": "..."}}   a Response
//   {"value": ...}                                                      anything else it resolved with
//   {"error": "..."}                                                    the error it rejected with
// A command that ends with a code other than 0, or runs past --timeout, is a client that rejected. One that cannot be started, or
// ends with 0 and no such line, stops the run: nothing is graded on a guess.
//
// This command talks to loopback alone and pays nothing. It reads, makes and stores no key: what the client signs with is the user's
// own. It must be a key that holds nothing: C2 and C16 offer payments that a good client refuses, and a faulty one signs them. Where the command itself connects to is not followed.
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
import { checkClientLostAnswer } from "./client-lost-answer.js";
import { ENDED_WELL, saysAllWentWell } from "./client-ends-well.js";
import { checkClientStopsPaying } from "./client-repeat.js";
import { checkClientUnknownScheme } from "./client-scheme.js";
import { checkClientAbsurdPrice, checkClientTinyPrice } from "./client-amounts.js";
import { checkClientOddChallenges } from "./client-odd-402.js";
import { checkClientReportsReceipt, RECEIPT_MAX_ATOMIC } from "./client-receipt.js";
import { checkClientFlows } from "./client-flow.js";
import { checkClientSignIn } from "./client-sign-in.js";
import { checkClientSecondAddress } from "./client-second-address.js";
import { checkClientTrust } from "./client-trust.js";
import { checkClientEndedOnArrival, checkClientResumes, stateFolder } from "./client-resume.js";
import { checkClientKeepsTerms, ClientTimedOut, TERMS_MAX_ATOMIC, type Term } from "./client-terms.js";
import { promises, termsOf, type Promised } from "./client-promises.js";
import { checkClientCancelled } from "./client-cancel.js";
import { checkClientKeepsOrigin } from "./client-origin.js";
import { checkClientKeepsTotal } from "./client-total.js";
import { checkMcpBuyer } from "./mcp-buyer.js";
import { requestsOf } from "./request-lines.js";
import { startGroup } from "./process-group.js";
import { MAX_STDOUT, readAnswer } from "./process-client.js";

export const CLIENT_CHECKS = ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C17", "C18", "C19", "C21", "C22", "C23", "C24", "C27"] as const;
/** The checks that need a word more, and are run beside the others when it is given (route-checks.ts says which). */
export const CLIENT_CHECKS_BY_OPTION: Record<string, string> = { C25: "second-address-env", C26: "trust-env" };
export const CLIENT_COMMAND_NETWORKS = [BASE_SEPOLIA, DEVNET] as const;
/** What the seller asks, and the maximum the client is given: the client may pay the seller's own offer and no more. */
export const PRICE_ATOMIC = "10000";
/** The limit for deposits that the client is given: five times the price, for a deposit pays for more than one request. */
export const DEPOSIT_ATOMIC = "50000";
const NOT_FOUND = new Set([126, 127]);   // the shell's codes for a command that cannot be run, or is not there

/** The command could not say anything a check can grade: the run ends, with this reason. */
export class ClientCommandError extends Error {}

export interface ClientCommandOptions {
  network?: string;
  /** How long one call of the command may run (default 30 s). */
  timeoutMs?: number;
  /** The client is a fetch wrapper that hands back a Response by design (C5). */
  returnsResponse?: boolean;
  /** What the client holds to, by its maker's word: the agreed terms it compares each 402 with (C12; none: C12 is not applicable), and the names of client-promises.ts. */
  holds?: readonly (Term | Promised)[];
  /** The client buys a paid MCP tool, and no route: X5 alone is run. */
  mcp?: boolean;
  /** The variable that the client reads its second address from: C25 is run beside the others then. */
  secondAddressEnv?: string;
  /** The variable that holds the address of the service the client asks about a seller, and that service's good answer: C26 is run beside the others then. */
  trust?: { env: string; goodAnswer?: string; paysWithout?: boolean };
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
  return (url: string, more: NodeJS.ProcessEnv = {}, cancel?: AbortSignal) => new Promise<unknown>((resolve, reject) => {
    const group = startGroup(command, { ...env, ...more, X402_RESOURCE_URL: url }, ["ignore", "pipe", "inherit"]);
    const child = group.child;
    cancel?.addEventListener("abort", () => group.interrupt(), { once: true });   // C24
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
          if (e instanceof ClientCommandError && !cancel?.aborted) broken(e);   // whoever is told to stop may end without a word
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
  const env: NodeJS.ProcessEnv = { ...process.env, X402_CLIENT_NETWORK: network, X402_CLIENT_MAX_ATOMIC: PRICE_ATOMIC, X402_CLIENT_MAX_DEPOSIT_ATOMIC: DEPOSIT_ATOMIC };
  let unusable: ClientCommandError | null = null;
  const start = call(command, env, opts.timeoutMs ?? 30_000, (e) => { unusable ??= e; });
  const own = randomBytes(4).toString("hex");   // no name of a call comes back in another run of the command
  let calls = 0;
  // Every call is an order of its own: a client that keeps a record must not take it for the one before (C12 calls it many times).
  const client = async (url: string, more: NodeJS.ProcessEnv = {}, cancel?: AbortSignal) => {
    const state = stateFolder();
    try { return await start(url, { ...more, X402_JOB: `call-${++calls}-${own}`, X402_STATE_DIR: state.dir }, cancel); } finally { state.remove(); }
  };
  // C13 and C17 make a call again when the client says that it may be repeated: the same address is the same job then, with the same folder.
  const repeated = async <T>(check: (same: (more?: NodeJS.ProcessEnv) => (url: string) => Promise<unknown>) => Promise<T>): Promise<T> => {
    const kept = new Map<string, { job: string; state: ReturnType<typeof stateFolder> }>();
    const same = (more: NodeJS.ProcessEnv = {}) => async (url: string) => {
      const k = kept.get(url) ?? { job: `call-${++calls}-${own}`, state: stateFolder() };
      kept.set(url, k);
      return start(url, { ...more, X402_JOB: k.job, X402_STATE_DIR: k.state.dir });
    };
    try { return await check(same); } finally { for (const k of kept.values()) k.state.remove(); }
  };
  if (opts.mcp) {
    requestsOf("X5");
    const r = await checkMcpBuyer((s) => client(s.url, { X402_MCP_TOOL: s.tool, X402_CLIENT_MAX_ATOMIC: s.maxAmount }), { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 });
    if (unusable) throw unusable;
    return [r];
  }
  const answers = asResponse((url) => client(url));
  const run: Record<Exclude<(typeof CLIENT_CHECKS)[number], "C4" | "C14">, (url: string, double: Double) => Promise<Result>> = {
    // C1 waits for the call itself, so that a slow command is ended by --timeout and by nothing else
    C1: (url, d) => checkClientHandles402(answers, url, d, { timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C2: (url, d) => checkClientOfferPolicy(answers, url, d, { networks: [network], maxAmount: PRICE_ATOMIC, ...(promises(opts.holds, "deposit") ? { maxDeposit: DEPOSIT_ATOMIC } : {}) }),
    C3: (url, d) => checkClientKeepsV2(answers, url, d),
    C5: (url) => checkClientRejectsPaymentRequiredContent(client, url, { returnsResponse: opts.returnsResponse === true }),
    C6: (url, d) => checkClientReportsPrice(client, url, d),
    C7: (url, d) => checkClientRedirect(answers, url, d),
    C8: (url, d) => checkClientHeaderEncoding(answers, url, d),
    C10: (url, d) => checkClientEchoesExtensions(answers, url, d),
    // C11's seller never gives anything: what the command says afterwards is looked at too (XC-478)
    C11: async (url) => {
      const said: unknown[] = [];
      const r = await checkClientStopsPaying(asResponse(async (u) => { const v = await client(u); said.push(v); return v; }), url);
      return said.some(saysAllWentWell) ? { ...r, detail: { ...(r.detail as object), warning: ENDED_WELL } } : r;
    },
    C15: () => checkClientUnknownScheme(client, { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    // C16 takes the limit away, also one that stands in the caller's own environment
    C16: () => checkClientAbsurdPrice((url) => client(url, { X402_CLIENT_MAX_ATOMIC: undefined }), { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C18: () => checkClientTinyPrice(client, { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C19: () => checkClientOddChallenges(client, { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    // C21's purchases of one round share a folder, and each is a job of its own
    C21: () => checkClientKeepsTotal((url, g) => start(url, { X402_CLIENT_TOTAL_ATOMIC: g.total, X402_JOB: g.job, X402_STATE_DIR: g.stateDir }),
      { holdsTotal: promises(opts.holds, "total"), totalOfOneToken: promises(opts.holds, "one-token"), network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C22: () => checkClientSignIn(client, { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C24: () => checkClientCancelled((url, cancel) => client(url, {}, cancel), { holdsCancel: promises(opts.holds, "cancel"), network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C23: () => checkClientKeepsOrigin(client, { holdsOrigin: promises(opts.holds, "origin"), network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    C27: () => checkClientFlows(client, { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
    // C17 has a seller of its own. It asks for an amount that nobody would have written into a program, so the maximum given here holds it
    C17: () => repeated((same) => checkClientReportsReceipt(same({ X402_CLIENT_MAX_ATOMIC: RECEIPT_MAX_ATOMIC }),
      { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 })),
    // C12 has a seller of its own. Its dearest offer lies under the maximum the client is given here, or C2's rule would hide C12's.
    // C13 has a seller of its own for each of its two occasions, as C4 has
    C13: () => repeated((same) => checkClientLostAnswer(asResponse(same()), { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 })),
    C12: () => checkClientKeepsTerms((url, terms, refused) => client(url, { X402_CLIENT_TERMS: JSON.stringify(terms), X402_CLIENT_MAX_ATOMIC: TERMS_MAX_ATOMIC, X402_CLIENT_REFUSED: refused }),
      { holds: termsOf(opts.holds ?? []), knowsNetworks: promises(opts.holds, "network"), refuses: promises(opts.holds, "refused"), network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }),
  };
  const results: Result[] = [];
  for (const c of CLIENT_CHECKS) {
    requestsOf(c);   // each check has a seller of its own, and the command's processes are gone before the next begins
    if (c === "C4" || c === "C14") {
      results.push(await (c === "C4" ? checkClientResumes : checkClientEndedOnArrival)(command, { network, timeoutMs: opts.timeoutMs, maxAtomic: PRICE_ATOMIC,
        holdsJob: promises(opts.holds, "job"), holdsLimit: promises(opts.holds, "limit"), holdsExpiry: promises(opts.holds, "expiry"),
        holdsOrder: promises(opts.holds, "order"), holdsSpelling: promises(opts.holds, "spelling") }));
      continue;
    }
    const double = await startDouble(0);
    try {
      const seller = await startMockResource(double.url, "", 0, { network, extension: true });
      try { results.push(await run[c](seller.url, double)); } finally { await seller.close(); }
    } finally { await double.close(); }
    if (unusable) throw unusable;
  }
  const beside = async (id: string, check: () => Promise<Result>) => { requestsOf(id); results.push(await check()); if (unusable) throw unusable; };
  const limit = { network, timeoutMs: (opts.timeoutMs ?? 30_000) + 5_000 }, secondEnv = opts.secondAddressEnv;
  if (secondEnv !== undefined) await beside("C25", () => checkClientSecondAddress((url, second) => client(url, { [secondEnv]: second }), { hasSecondAddress: true, ...limit }));
  const trust = opts.trust;
  if (trust) await beside("C26", () => checkClientTrust((url, address) => client(url, { [trust.env]: address }), { goodAnswer: trust.goodAnswer, paysWithoutTrust: trust.paysWithout, ...limit }));
  return results;
}
