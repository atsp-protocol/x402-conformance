#!/usr/bin/env node
// x402conf-svm probe --resource <url> [--port 4402] [--start "<command>"] [--network auto|<CAIP-2>] [--out file] [--share]
// x402conf-svm resource --url <url> [--method POST --body FILE [--operator-permission REF]] [--out file] [--share]
//                   (P1-P7, one unpaid request; a method other than GET off loopback needs --operator-permission)
// x402conf-svm live --url <url> [--operator-permission REF] [--min-interval 5] [--max-requests N] [--out file]
//                   (P1-P7, R24 and, on loopback or with --operator-permission, R16a; unpaid, paced)
// x402conf-svm mcp --url <mcp endpoint> --tool <name> [--arguments JSON] [--no-initialize] [--operator-permission REF] [--min-interval 5]
//                  [--max-requests N] [--out file]   (X1, P3-P5 and P7 on one unpaid tools/call, paced)
// x402conf-svm client --start "<command>" [--network <CAIP-2>] [--holds payee,amount,...] [--returns-response] [--out file]
//                  (C1-C8 and C10 to C12 against a client the command starts; client-command.ts)
// x402conf-svm upto|batch|siwx --resource <url> [--start "<command>"]   (U1-U3, B1-B3, W1-W3, behind a double on loopback)
// x402conf-svm a2a --agent <url> --url <url>; x402conf-svm discovery --url <url>   (G1; D1)
// What probe's further flags and these commands need is in route-checks.ts.
// Starts the facilitator double on 127.0.0.1:<port>, optionally starts your resource server with
// X402_FACILITATOR_URL pointing at it, waits for the resource to answer, runs R0-R10, and with the binding options
// R11 (payment-to-request binding), and with --crash R14 (a crash between /settle and the response). Every result carries its profile, spec basis and fix link (evidence v2).
// Exit codes: 0 all pass; 1 a check failed; 2 usage error, or the run could not be completed (port taken, server
// exited or never answered); 3 nothing failed but a check is unsupported (the server offers no network the probe can
// grade, or R3-R9 never reached their fault). A failed check exits 1 whatever else is unsupported (XC-140).
import { readFileSync, statSync, writeFileSync } from "node:fs";
import { localPort, NETWORKS, PortInUseError, startDouble, startDoubleBeside, type Network } from "./double.js";
import { probe, type Result } from "./probe.js";
import { ciFile, NoFile } from "./ci-file.js";
import { anonymise, funnelFooter, shareUrl } from "./corpus.js";
import { requestLog, type RunFacts } from "./evidence.js";
import { makeReport, VIAS, type Kind, type Via } from "./report.js";
import { check402, checkPaymentRequired, fetch402, headersTooLarge, unreadable } from "./resource.js";
import { createPacedFetch, DEFAULT_MIN_INTERVAL_MS, isLoopback, RequestBudgetExceeded, type PacedFetch } from "./pace.js";
import { headNeedsPermission, probeUnpaidHead } from "./head-unpaid.js";
import { liveRequestCount, MALFORMED_HEADERS, probeMalformedHeader } from "./header.js";
import { checkMcpSeller } from "./mcp-seller.js";
import { probeBinding, type BindingTargets } from "./binding.js";
import { probeRetry } from "./retry.js";
import { probeParallel } from "./concurrency.js";
import { probeHead } from "./head.js";
import { probeCacheLeak } from "./cache.js";
import { probePending } from "./pending.js";
import { probeAbort } from "./abort.js";
import { probeVerifyFaults } from "./verify-faults.js";
import { probeIdenticalPayment } from "./same-payment.js";
import { probeSettlementResponse } from "./settlement-response.js";
import { probeBrowserClient } from "./browser-client.js";
import { CATALOG, EVIDENCE_FORMAT, checkId, decidesListing, label } from "./catalog.js";
import { provenance } from "./provenance.js";
import { MOCK_FAULTS, startMockResource } from "./mock-server.js";
import { CLIENT_COMMAND_NETWORKS, ClientCommandError, runClientCommand } from "./client-command.js";
import { TERMS, type Term } from "./client-terms.js";
import { NEEDS, PROBE_FLAGS, probeRoutes, redeemWith, routeProblem, type Skipped } from "./route-checks.js";
import { probeBatch, probeUpto, startSchemeDouble } from "./schemes.js";
import { probeSiwx } from "./siwx.js";
import { checkA2aMirrorsHttp, checkDiscovery } from "./discovery.js";
import { probeMcpTransport } from "./mcp-transport.js";
import { commandControl, probeCrash, SpawnedServer, type ServerControl } from "./crash.js";
type Labelled = Result & { profile: string; basis: string; fix: string };

export const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

const USAGE = `x402conf-svm ${VERSION}: resource-server checks R0-R11, R14 and R20 for x402 V2 servers (Solana devnet, Base Sepolia)

usage:
  x402conf-svm probe --resource <url> [binding options] [--retry] [--full] [--browser] [--port 4402] [--start "<command>"]
                     [--network auto|${NETWORKS.join("|")}] [--out file] [--share]
                     [--crash] [--crash-kill "<command>" --crash-restart "<command>"] [--operator-permission REF]
                     [--extended] [--executed <url>] [--body-cheap FILE --body-dear FILE] [--replica <url>] [--error-route <url>]
                     [--redirect-route <url>] [--throws-route <url>] [--status-route 201=<url>]... [--fault-hook <url>]
  x402conf-svm probe <binding options> [--port 4402] [--start "<command>"] [--out file] [--share] [--operator-permission REF]
  x402conf-svm resource --url <url> [--method POST --body FILE [--operator-permission REF]] [--min-interval 5] [--max-requests N] [--out file] [--share]
  x402conf-svm live --url <url> [--operator-permission REF] [--min-interval 5] [--max-requests N] [--out file]
  x402conf-svm mcp --url <mcp endpoint> --tool <name> [--arguments '<json>'] [--no-initialize] [--operator-permission REF]
                   [--min-interval 5] [--max-requests N] [--out file] [--paid [--start "<command>"] [--port 4402]]
  x402conf-svm upto --resource <url> [--start "<command>"] [--port 4402] [--network <CAIP-2>] [--operator-permission REF] [--out file]
  x402conf-svm batch --resource <url> [--start "<command>"] [--redeem "<command>"] [--port 4402] [--network <CAIP-2>]
                     [--operator-permission REF] [--out file]
  x402conf-svm siwx --resource <url> [--start "<command>"] [--port 4402] [--operator-permission REF] [--out file]
  x402conf-svm a2a --agent <url> --url <url> [--operator-permission REF] [--out file]
  x402conf-svm discovery --url <url> [--out file]
  x402conf-svm client --start "<command>" [--network ${CLIENT_COMMAND_NETWORKS.join("|")}] [--holds ${TERMS.join(",")}]
                      [--returns-response] [--out file]
  x402conf-svm ci-file --from <report.json> [--gitlab]      the CI file that repeats the kind of run the report is of
  x402conf-svm demo [--fault ${MOCK_FAULTS.join("|")}] [--out file]
  x402conf-svm --help | --version

  demo              run R0-R10 against a bundled mock resource server and facilitator double on loopback: no project,
                    no wallet, no chain, well under a minute. --fault shows a failing run and its fix hints

  --resource        your paid route, e.g. http://127.0.0.1:4020/paid (R0-R10)
  binding options (R11; give at least --resource or one of these):
  --cheap, --expensive  two paid routes at different prices (R11 control, R11a, R11b)
  --by-method       a paid URL priced differently for GET and POST (R11c)
  --by-query        two paid URLs that differ only in the query, comma-separated (R11d)
  --param           a paid parameterised route with {id} for the parameter, e.g. http://host/items/{id}/premium (R11e)
  --siwx-cheap, --siwx-expensive  two paid routes at different prices that declare sign-in-with-x (R11f, EVM)
  --crash     also run R14 (needs --resource): kill your server after /settle succeeds and before its response, start
              it again and present the same payment. With --start the probe kills and restarts that command itself
  --crash-kill, --crash-restart  for a server --start did not launch: a command that kills it hard and returns once
              it is gone, and one that starts it again in the background and returns (R14)
  --full      also run these route-and-double checks on --resource: R12 (probeParallel), R16 (probeHead),
              R17 (probeCacheLeak), R18 (probePending), R23 (probeAbort), R27 (probeVerifyFaults), R28
              and R35 (probeIdenticalPayment) and R30 (probeSettlementResponse). A check whose prerequisite is absent
              (for example R12 on a route that does not declare payment-identifier) is reported unsupported
  --browser   also run R32 on --resource (loopback only): with an Origin header, PAYMENT-REQUIRED and PAYMENT-RESPONSE
              are exposed to a page and a preflight (OPTIONS) allows PAYMENT-SIGNATURE. It fails as a warning and
              never changes the exit code: the specification has no rule for it, and CORS is the application's to add
  --extended  also run R19, R21 and R31 on --resource: the flow of an upfront or escrow offer, a Permit2 payment that somebody else
              settled first, and duplicate payment headers. A route without the offer a check needs is reported unsupported
  --executed  also run R29: an address of yours that answers how often the paid handler has run, as one number
  --body-cheap, --body-dear  also run R11g: two files with request bodies that have two prices on the same route (sent with POST)
  --replica   also run R13: the same paid route on a second replica of your server
  --error-route, --redirect-route, --throws-route  also run R15: a paid route whose handler answers 5xx, redirects or throws
  --status-route  also run R22, once for each: the 2xx status a paid route's handler sets, then its URL, e.g. 201=http://...
  --fault-hook  also run R25: an address on loopback that makes your server's next step after a settlement fail
              With one of these flags the run names, in "skipped", the others' checks and what each needs; they fail nothing
  --redeem    (batch) a command that runs one redemption of your server and prints, as its last line, one item for each channel it
              tried: [{"channelId": "...", "ok": true}]. Without it B2 and B3 are skipped
  --agent     (a2a) an A2A agent's address; --url is the HTTP route whose 402 it has to mirror (G1). It gets one unpaid POST
  --paid      (mcp) also run X2: the paid tool behind the facilitator double, on loopback alone
  --retry     also run R20 on --resource: the client times out before /settle answers and retries, with a fresh
              payment under the same idempotency key (R20a) and with the same signed payment (R20b); the request
              must be paid once and the retry must get the earlier result. R20c grades the fresh-payment retry for
              safety only: a 409, or a 4xx naming the id, passes it as long as the retry is never settled. R20d sends
              a payment again whose first try died in the verification: it is served and charged once (a warning)
  --port      loopback port for the facilitator double (default 4402)
  --start     command that starts your server; it gets X402_FACILITATOR_URL and must use it as its facilitator
              (client) the command that makes ONE paid call with your client, to X402_RESOURCE_URL. It may pay on
              X402_CLIENT_NETWORK alone and at most X402_CLIENT_MAX_ATOMIC. Its last line on stdout says what the client handed
              its caller: {"response": {"status", "headers", "body"}}, {"value": ...} or {"error": "..."}; a code other than 0
              is an error too. Run once or more for each check, against a seller of the suite's own on 127.0.0.1. C4 ends
              it after its payment has settled and starts it again: X402_JOB names the job, the same after the restart, and
              X402_STATE_DIR is a folder for what your client keeps of it. The
              command pays nothing and reads no key. Give your client a key that holds nothing, not one with money: some
              checks offer a payment that a good client refuses, and a faulty one signs it
  --holds     (client) the agreed terms your client was given before it asked, by name: any of ${TERMS.join(", ")}. The command
              gets them as JSON in X402_CLIENT_TERMS, and C12 asks for others, one at a time. Without it C12 is not applicable
  --returns-response  (client) your client is a fetch wrapper and hands back a Response by design (C5)
  --network   which offered network to pay on (default auto: the first of ${NETWORKS.join(", ")});
              (client) the network the seller offers (default ${CLIENT_COMMAND_NETWORKS[0]})
  --out       also write the results JSON here (written on errors too)
  --url       (resource) a paid URL; one unpaid GET checks its 402 answer (P1-P7), on any network
              (live) a paid URL on a server you may test: one unpaid GET (P1-P7), one unpaid HEAD (R16a), then R24: its
              own unpaid GET, one GET per malformed payment header (R24, ${Object.keys(MALFORMED_HEADERS).length} values) and an unpaid control after them:
              ${liveRequestCount({ head: true, v1: false, v2: true })} requests on a V2 route, ${liveRequestCount({ head: true, v1: true, v2: true })} when it advertises V1 and V2 (one fewer without the HEAD).
              Nothing is paid or signed. HEAD is not a GET: off loopback R16a runs only with --operator-permission, and
              is skipped without it
              (mcp) an MCP server over Streamable HTTP, e.g. https://host/mcp: one unpaid tools/call of --tool (X1, and
              P3-P5 and P7 on the PaymentRequired in it), after initialize unless --no-initialize. This POSTs JSON-RPC:
              run it only against a server whose operator agreed. Nothing is paid or signed
  --operator-permission  (live) a reference to the operator's written permission for the unpaid HEAD off loopback,
              for example the matrix row's consent issue URL; recorded in the results
              (probe) the same, for the signed test payments: a probe sends them to a host off loopback only with it,
              and without it grades every paid check there unsupported and sends nothing paid; loopback needs no flag
              (resource) the same, for --method POST: a request other than GET goes to a host off loopback only with it
              (mcp) the same, for the JSON-RPC POSTs: mcp runs against a host off loopback only with it, and
              records it in the results
  --tool      (mcp) the paid tool to call
  --arguments (mcp) the tool's arguments as a JSON object (default {})
  --no-initialize  (mcp) call the tool without initialize, for a server that needs no session: 1 request, not 3
  --min-interval  (resource, live, mcp) at least this many seconds between requests to a non-loopback target (default 5);
              every request is logged on stderr
  --max-requests  (resource, live, mcp) send at most this many requests; a check that would need more is reported skipped
  --share     opt-in: also write an anonymised corpus case next to --out (or ./x402-conformance-case.json) and print
              a link to a pre-filled GitHub issue. Nothing is sent; you review the case and submit it yourself.

Every run's JSON has the same check IDs and report fields as the Python CLI, the Action, the test matchers, the MCP
server and the Docker image. X402CONF_VIA names the entry point in the report and User-Agent (no telemetry).
every subcommand also takes:
  --json      print the run as JSON (the default for probe, resource, live, mcp and client; demo prints a table without it)
  --log       with resource, live or mcp: also write each request and its answer to this file, one JSON line each, and put
              the file's sha256 into the results. Values of Authorization and Cookie headers are not written
  --list-checks  print the checks this subcommand can run, as JSON, and exit; nothing is sent
  --timeout   the longest any one request may take, in seconds; (client) the longest one run of the command may take (default 30)
  --fail-on-unsupported  exit 3 when nothing failed but a check could not be graded (the default exits 0 and prints
              a warning naming each one)

exit codes: 0 nothing failed (a check that could not be graded is reported unsupported, with a warning, unless
              --fail-on-unsupported), 1 a check failed, 2 usage error, no answer from the address, or the run could not complete,
            3 nothing failed, but a check is unsupported, with --fail-on-unsupported (the server offers no network the
              probe grades, or R3-R9 never reached the fault they test); any failed check exits 1`;

const BINDING = ["cheap", "expensive", "by-method", "by-query", "param", "siwx-cheap", "siwx-expensive"];
const FLAGS = new Set(["--resource", "--port", "--start", "--out", "--network", "--url", "--crash-kill", "--crash-restart",
  "--min-interval", "--max-requests", "--tool", "--arguments", "--operator-permission", "--method", "--body", "--log", "--agent", "--redeem", "--holds",
  "--executed", "--body-cheap", "--body-dear", "--replica", "--error-route", "--redirect-route", "--throws-route", "--status-route",
  "--fault-hook",
  ...BINDING.map((b) => `--${b}`)]);
const BOOL = new Set(["--share", "--crash", "--retry", "--full", "--browser", "--no-initialize", "--json", "--list-checks",
  "--fail-on-unsupported", "--returns-response", "--extended", "--paid"]);
FLAGS.add("--timeout");

/** The checks each subcommand grades with the flags it has: what --list-checks prints (XC-294). They are named one by one
 * and held against what a run really grades, in tests/test_listed_checks.py and tools/catalog_walk.py (XC-335). */
const RUNS: Record<string, string> = {
  probe: "R0 R1 R2 R3 R4 R5 R6 R7 R8 R9 R10 R11 R11a R11b R11c R11d R11e R11f R11g R12 R13 R14 R15 R16 R17 R18 R19 R20 R20a R20b R20c R20d R21 R22 R23 R25 R27 R28 R29 R30 R31 R32 R35",
  resource: "P1 P2 P3 P4 P5 P6 P7 P11 P12 P13 P14 P15",
  live: "P1 P2 P3 P4 P5 P6 P7 P11 P12 P13 P15 R16a R24",
  mcp: "P3 P4 P5 P7 X1 X2",
  upto: "U1 U2 U3",
  batch: "B1 B2 B3",
  siwx: "W1 W2 W3",
  a2a: "G1",
  discovery: "D1",
  client: "C1 C2 C3 C4 C5 C6 C7 C8 C10 C11 C12",
  demo: "R0 R1 R2 R3 R4 R5 R6 R7 R8 R9 R10",
};

export function listChecks(cmd: string): string {
  const runs = RUNS[cmd].split(" ");
  const checks = Object.entries(CATALOG).filter(([id]) => runs.includes(id))
    .map(([id, c]) => ({ id, profile: c.profile, basis: c.basis, ...(NEEDS[id] ? { needs: NEEDS[id] } : {}) }));
  return JSON.stringify({ command: cmd, checks }, null, 1);
}

/** The exit code for a run with no error: 1 when a check failed; otherwise 0, or 3 with --fail-on-unsupported when a
 * check could not be graded. Each unsupported check is named on stderr either way (XC-294). An address that gave no answer
 * goes before that and after a failure: 2, whatever the flags (XC-431). */
export function exitFor(results: { check: string; pass: boolean; status?: string; severity?: string }[],
    failOnUnsupported: boolean, failed: boolean): number {
  const unsupported = results.filter((r) => r.status === "unsupported").map((r) => checkId(r.check));
  const silent = results.map((r) => (r as { detail?: { not_graded?: unknown } | null }).detail?.not_graded).find((w) => typeof w === "string");
  if (silent !== undefined) {
    console.error(`x402conf-svm: the address gave no answer (${silent}), so nothing was graded there (exit ${failed ? 1 : 2})`);
    return failed ? 1 : 2;
  }
  if (unsupported.length) {
    console.error(`x402conf-svm: warning: unsupported, not graded: ${unsupported.join(", ")}` +
      (failOnUnsupported ? "" : " (exit 0; --fail-on-unsupported makes this exit 3)"));
  }
  if (failed) return 1;
  return unsupported.length && failOnUnsupported ? 3 : 0;
}

/** Whether a failed result makes the run fail. A failed warning of a check that decides no listing (XC-345: R32 and C11, which no
 * rule of the specification covers) never changes the exit code; every other failed result does. */
const counts = (results: Result[]): boolean => results.some((r) => !r.pass && r.status !== "unsupported" && r.status !== "not_applicable"
  && !((r as { severity?: string }).severity === "warning" && !decidesListing(checkId(r.check))));

/** The agreed terms --holds names, or null when a name is none, or stands twice. */
function holdsOf(text: string): Term[] | null {
  const names = text.split(",").map((n) => n.trim());
  return names.every((n) => (TERMS as readonly string[]).includes(n)) && new Set(names).size === names.length ? names as Term[] : null;
}
const timeoutMs = (o: Record<string, string>, d: number) => (o.timeout !== undefined ? Number(o.timeout) * 1000 : d);

function bindingTargets(o: Record<string, string>): BindingTargets | string | null {
  if (!BINDING.some((b) => o[b])) return null;
  if (!!o.cheap !== !!o.expensive) return "--cheap and --expensive go together";
  if (!!o["siwx-cheap"] !== !!o["siwx-expensive"]) return "--siwx-cheap and --siwx-expensive go together";
  if (o.param && !o.param.includes("{id}")) return "--param needs {id} where the parameter goes";
  const q = o["by-query"]?.split(",");
  if (q && q.length !== 2) return "--by-query takes two URLs, comma-separated";
  return { cheap: o.cheap, expensive: o.expensive, byMethod: o["by-method"], parameterised: o.param,
    byQuery: q as [string, string] | undefined,
    siwx: o["siwx-cheap"] ? { cheap: o["siwx-cheap"], expensive: o["siwx-expensive"] } : undefined };
}

class RunError extends Error {}

function parse(argv: string[]): Record<string, string> | number {
  if (argv.includes("--help") || argv.includes("-h")) { console.log(USAGE); return 0; }
  if (argv.includes("--version") || argv.includes("-V")) { console.log(VERSION); return 0; }
  if (!["probe", "resource", "live", "mcp", "client", ...BEHIND, "a2a", "discovery"].includes(argv[0])) { console.error(USAGE); return 2; }
  if (argv.includes("--list-checks")) { console.log(listChecks(argv[0])); return 0; }
  const o: Record<string, string> = { cmd: argv[0] };
  for (let i = 1; i < argv.length; i += 2) {
    const k = argv[i], v = argv[i + 1];
    if (BOOL.has(k)) { o[k.slice(2)] = "1"; i -= 1; continue; }
    if (!FLAGS.has(k) || v === undefined || v.startsWith("--")) {
      console.error(`x402conf-svm: unknown or incomplete option ${k}\n\n${USAGE}`);
      return 2;
    }
    o[k.slice(2)] = k === "--status-route" && o["status-route"] ? `${o["status-route"]}\n${v}` : v;
  }
  if (o["min-interval"] !== undefined && !(Number(o["min-interval"]) >= 0)) {
    console.error("x402conf-svm: --min-interval must be 0 or more seconds"); return 2;
  }
  if (o["max-requests"] !== undefined && !/^[1-9]\d*$/.test(o["max-requests"])) {
    console.error("x402conf-svm: --max-requests must be a whole number, at least 1"); return 2;
  }
  if (o.timeout !== undefined && !(Number(o.timeout) > 0)) {
    console.error("x402conf-svm: --timeout must be more than 0 seconds"); return 2;
  }
  if (o.cmd === "client") {
    const own = ["cmd", "start", "network", "holds", "returns-response", "out", "json", "timeout", "fail-on-unsupported"];
    if (!o.start?.trim() || Object.keys(o).some((k) => !own.includes(k))) {
      console.error("x402conf-svm: client takes --start \"<command>\" (and optionally --network, --holds, --returns-response, --timeout, " +
        `--json, --out, --fail-on-unsupported)\n\n${USAGE}`); return 2;
    }
    if (o.holds !== undefined && !holdsOf(o.holds)) {
      console.error(`x402conf-svm: --holds takes names out of ${TERMS.join(", ")}, each once, with commas between them`); return 2;
    }
    if (o.network !== undefined && !(CLIENT_COMMAND_NETWORKS as readonly string[]).includes(o.network)) {
      console.error(`x402conf-svm: --network of client must be one of ${CLIENT_COMMAND_NETWORKS.join(", ")}`); return 2;
    }
    return o;
  }
  const more = moreProblem(o);
  if (more) { console.error(`x402conf-svm: ${more}\n\n${USAGE}`); return 2; }
  if (BEHIND.includes(o.cmd) || o.cmd === "a2a" || o.cmd === "discovery") return o;
  if (o.holds !== undefined) { console.error(`x402conf-svm: --holds goes with client\n\n${USAGE}`); return 2; }
  if (o["returns-response"]) { console.error(`x402conf-svm: --returns-response goes with client\n\n${USAGE}`); return 2; }
  if (o.full && o.cmd !== "probe") { console.error(`x402conf-svm: --full goes with probe\n\n${USAGE}`); return 2; }
  if (o.full && !o.resource) { console.error(`x402conf-svm: --full needs --resource\n\n${USAGE}`); return 2; }
  if (o.browser && (o.cmd !== "probe" || !o.resource)) {
    console.error(`x402conf-svm: --browser goes with probe --resource\n\n${USAGE}`); return 2;
  }
  if (o.cmd === "probe" && (o["min-interval"] || o["max-requests"])) {
    console.error("x402conf-svm: --min-interval and --max-requests go with resource, live or mcp (probe runs on loopback)");
    return 2;
  }
  if (o.log !== undefined && o.cmd === "probe") {
    console.error("x402conf-svm: --log goes with resource, live or mcp"); return 2;
  }
  if (o.cmd !== "mcp" && (o.tool || o.arguments || o["no-initialize"])) {
    console.error(`x402conf-svm: --tool, --arguments and --no-initialize go with mcp\n\n${USAGE}`); return 2;
  }
  if (o.cmd === "mcp") {
    if (!o.url || !o.tool || o.share || o.resource || (!o.paid && (o.start || o.port)) || o.network || o.crash || o.retry || o.full ||
        o["crash-kill"] || o["crash-restart"] || BINDING.some((b) => o[b])) {
      console.error("x402conf-svm: mcp takes --url and --tool (and optionally --arguments, --no-initialize, " +
        `--min-interval, --max-requests, --operator-permission, --out)\n\n${USAGE}`);
      return 2;
    }
    // Owner rule 2: every MCP request is a POST, and an unpaid request other than GET goes to a host off loopback only
    // with the operator's written permission. Refused here, before anything is sent, as resource --method is.
    if (!isLoopback(o.url) && !(o["operator-permission"] ?? "").trim()) {
      console.error("x402conf-svm: mcp off loopback needs --operator-permission REF (the operator's written " +
        `permission: every MCP request is a POST): ${o.url}`); return 2;
    }
    let a: unknown;
    try { a = JSON.parse(o.arguments ?? "{}"); } catch { a = null; }
    if (!a || typeof a !== "object" || Array.isArray(a)) {
      console.error("x402conf-svm: --arguments must be a JSON object"); return 2;
    }
    return o;
  }
  const nonGet = (o.method ?? "GET").toUpperCase() !== "GET";
  if (o["operator-permission"] !== undefined && o.cmd !== "live" && o.cmd !== "probe" && !(o.cmd === "resource" && nonGet)) {
    console.error(`x402conf-svm: --operator-permission goes with live, probe, mcp, or resource with --method\n\n${USAGE}`); return 2;
  }
  // XC-145: a route paid on POST only. --method and --body go with resource; a body needs a method other than GET.
  if ((o.method !== undefined || o.body !== undefined) && o.cmd !== "resource") {
    console.error(`x402conf-svm: --method and --body go with resource\n\n${USAGE}`); return 2;
  }
  if (o.method !== undefined && !/^[A-Za-z]+$/.test(o.method)) {
    console.error(`x402conf-svm: --method takes an HTTP method, e.g. POST\n\n${USAGE}`); return 2;
  }
  if (o.body !== undefined && ["GET", "HEAD"].includes((o.method ?? "GET").toUpperCase())) {
    console.error(`x402conf-svm: --body needs --method POST (or another method that takes a body)\n\n${USAGE}`); return 2;
  }
  // The owner rule: live requests to third parties are GET only. Another method goes to a host off loopback only with
  // the operator's written permission, as R16a's HEAD does (XC-145).
  if (nonGet && o.url && !isLoopback(o.url) && !(o["operator-permission"] ?? "").trim()) {
    console.error(`x402conf-svm: --method ${o.method!.toUpperCase()} off loopback needs --operator-permission REF (the ` +
      `operator's written permission for requests other than GET): ${o.url}`); return 2;
  }
  if (o.cmd === "resource" || o.cmd === "live") {
    if (o.cmd === "live" && o.share) { console.error(`x402conf-svm: live takes no --share\n\n${USAGE}`); return 2; }
    if (!o.url || o.resource || o.start || o.port || o.network || o.crash || o.full || o["crash-kill"] || o["crash-restart"] ||
        BINDING.some((b) => o[b])) {
      console.error(`x402conf-svm: ${o.cmd} takes --url (and optionally --min-interval, --max-requests, --out` +
        `${o.cmd === "resource" ? ", --share" : ""})\n\n${USAGE}`);
      return 2;
    }
    return o;
  }
  if (o.url) { console.error(`x402conf-svm: probe takes --resource, not --url\n\n${USAGE}`); return 2; }
  const b = bindingTargets(o);
  if (typeof b === "string") { console.error(`x402conf-svm: ${b}`); return 2; }
  if (!o.resource && !b) { console.error(`x402conf-svm: give --resource or a binding option\n\n${USAGE}`); return 2; }
  if (o.retry && !o.resource) { console.error(`x402conf-svm: --retry needs --resource\n\n${USAGE}`); return 2; }
  if (o.network && o.network !== "auto" && !(NETWORKS as readonly string[]).includes(o.network)) {
    console.error(`x402conf-svm: --network must be auto or one of ${NETWORKS.join(", ")}`);
    return 2;
  }
  if (o.port && !/^\d+$/.test(o.port)) { console.error("x402conf-svm: --port must be a number"); return 2; }
  const crashUsage = crashProblem(o);
  if (crashUsage) { console.error(`x402conf-svm: ${crashUsage}`); return 2; }
  return o;
}

/** The commands that put a server of the caller's behind a double (XC-393). */
const BEHIND = ["upto", "batch", "siwx"];
const COMMON = ["cmd", "json", "out", "timeout", "fail-on-unsupported", "operator-permission"];
const TAKES: Record<string, string[]> = {
  upto: ["resource", "start", "port", "network"], batch: ["resource", "start", "port", "network", "redeem"],
  siwx: ["resource", "start", "port"], a2a: ["agent", "url"], discovery: ["url"] };

function moreProblem(o: Record<string, string>): string | null {
  const own = TAKES[o.cmd];
  if (own) {
    const other = Object.keys(o).find((k) => !COMMON.includes(k) && !own.includes(k));
    if (other) return `${o.cmd} takes no --${other}`;
    for (const k of own.filter((f) => ["resource", "agent", "url"].includes(f))) {
      if (!o[k] || !URL.canParse(o[k])) return `${o.cmd} needs --${k} <url>`;
    }
    if (o.port && !/^\d+$/.test(o.port)) return "--port must be a number";
    if (o.network && !(NETWORKS as readonly string[]).includes(o.network)) return `--network must be one of ${NETWORKS.join(", ")}`;
    if (o.cmd === "a2a" && !isLoopback(o.agent) && !(o["operator-permission"] ?? "").trim()) {
      return `a2a off loopback needs --operator-permission REF (the operator's written permission: the agent gets a POST): ${o.agent}`;
    }
    return null;
  }
  if (o.agent !== undefined) return "--agent goes with a2a";
  if (o.redeem !== undefined) return "--redeem goes with batch";
  if (o.paid && o.cmd !== "mcp") return "--paid goes with mcp";
  if (o.paid && !isLoopback(o.url ?? "")) return `--paid runs on loopback alone: ${o.url}`;
  if (o.cmd !== "probe" && PROBE_FLAGS.some((f) => o[f] !== undefined)) return `--${PROBE_FLAGS.find((f) => o[f] !== undefined)} goes with probe`;
  return o.cmd === "probe" ? routeProblem(o) : null;
}

function crashProblem(o: Record<string, string>): string | null {
  const kill = o["crash-kill"], restart = o["crash-restart"];
  if ((kill || restart) && !o.crash) return "--crash-kill and --crash-restart go with --crash";
  if (!o.crash) return null;
  if (!o.resource) return "--crash needs --resource (the paid route R14 pays for)";
  if (!!kill !== !!restart) return "--crash-kill and --crash-restart go together";
  if (kill && o.start) return "give --start or --crash-kill and --crash-restart, not both";
  if (!kill && !o.start) return "--crash needs --start (the probe restarts that command) or --crash-kill and --crash-restart";
  return null;
}

async function answers(url: string, ms: number): Promise<boolean> {
  try { await fetch(url, { signal: AbortSignal.timeout(ms) }); return true; } catch { return false; }
}

function via(): Via {
  const v = process.env.X402CONF_VIA as Via | undefined;
  return v && VIAS.includes(v) ? v : "cli-ts";
}

/** The options that change what is graded, as they were given; a file's content is not repeated. */
const GRADING = ["network", "method", "timeout", "max-requests", "retry", "full", "browser", "crash", "no-initialize", "tool", "paid",
  ...PROBE_FLAGS.filter((f) => !f.startsWith("body-")), ...BINDING];
const given = (o: Record<string, string>): Record<string, unknown> => ({
  ...Object.fromEntries(GRADING.filter((k) => o[k] !== undefined).map((k) => [k.replaceAll("-", "_"), BOOL.has(`--${k}`) ? true : o[k]])),
  ...(o.body !== undefined ? { body: true } : {}), ...(o["operator-permission"] ? { operator_permission: true } : {}) });

// Writes --out, and with --share the anonymised case; prints the JSON, then the funnel footer on stderr.
function finish(o: Record<string, string>, kind: Kind, target: string, results: Result[] | ReturnType<typeof makeReport>["results"],
    doc: Record<string, unknown>, facts: RunFacts = {}): void {
  const report = makeReport(kind, target, results, via(), doc.error as string | undefined,
    { ...facts, options: { ...given(o), ...(facts.options ?? {}) } });
  Object.assign(doc, { schema: report.schema, via: report.via, kind,
    // evidence stays the name of the results format in these documents, so the object of XC-387 stands here (XC-385's rule)
    provenance: { ...report.provenance, run: report.evidence }, summary: report.summary, links: report.links,
    ...(doc.buyer_facts ?? report.buyer_facts ? { buyer_facts: doc.buyer_facts ?? report.buyer_facts } : {}) });
  const text = JSON.stringify(doc, null, 1);
  if (o.out) writeFileSync(o.out, text + "\n");
  console.log(text);
  if (o.share) {
    const c = anonymise(report);
    const path = o.out ? o.out.replace(/(\.json)?$/, ".case.json") : "x402-conformance-case.json";
    writeFileSync(path, JSON.stringify(c, null, 1) + "\n");
    const link = shareUrl(c);
    console.error(link ? `x402conf-svm: anonymised case written to ${path}. Review it, then submit it here (nothing was sent):\n${link}`
      : `x402conf-svm: nothing failed, so there is no case to share (${path} records the passing run).`);
  }
  console.error(funnelFooter(report, doc.subject));
}

type Logged = PacedFetch & { facts: () => Promise<RunFacts> };
function pacedFetch(o: Record<string, string>): Logged {
  const log = o.log ? requestLog() : undefined;
  const f = createPacedFetch({ fetch: log?.fetch, minIntervalMs: o["min-interval"] !== undefined ? Number(o["min-interval"]) * 1000
    : DEFAULT_MIN_INTERVAL_MS, maxRequests: o["max-requests"] ? Number(o["max-requests"]) : undefined });
  return Object.assign(f, { facts: async () => (log ? { log: await log.write(o.log, VERSION) } : {}) });
}

const pacing = (o: Record<string, string>, f: PacedFetch) => ({
  min_interval_s: o["min-interval"] !== undefined ? Number(o["min-interval"]) : DEFAULT_MIN_INTERVAL_MS / 1000,
  max_requests: o["max-requests"] ? Number(o["max-requests"]) : null, sent: f.requests.length, requests: f.requests });

async function resourceMain(o: Record<string, string>): Promise<number> {
  const f = pacedFetch(o);
  const method = (o.method ?? "GET").toUpperCase();
  let body: string | undefined;
  if (o.body !== undefined) {
    try { body = readFileSync(o.body, "utf8"); } catch (e) {
      console.error(`x402conf-svm: --body ${o.body} could not be read: ${e instanceof Error ? e.message : String(e)}`); return 2;
    }
  }
  const report = await checkPaymentRequired(o.url, { via: via(), fetch: f, method, body, operatorPermission: o["operator-permission"],
    timeoutMs: timeoutMs(o, 15_000) });
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, run_at: report.run_at, target: o.url,
    // A non-GET run is "resource-unpaid", the mode the matrix tools already read beside "resource-GET-only".
    mode: method === "GET" ? "resource-GET-only" : "resource-unpaid", checks: report.results, buyer_facts: report.buyer_facts, pacing: pacing(o, f),
    ...(method !== "GET" ? { method, operator_permission: o["operator-permission"] ?? null } : {}) };
  finish(o, "resource-402", o.url, report.results, doc, await f.facts());
  // As it was: any result that failed counts, a warning of P6 or P7 too. XC-346: a failed WARNING of an id added after
  // 1.8.0 (one that decides no listing, XC-345) does not, so a new check never turns a run that was green red.
  const failed = report.results.filter((r) => !r.pass && r.status !== "unsupported" && r.status !== "not_applicable")
    .some((r) => !(r.severity === "warning" && !decidesListing(checkId(r.check))));
  return exitFor(report.results as any, !!o["fail-on-unsupported"], failed);
}

/** live: P1-P7 from one unpaid GET, then R16a (one HEAD, on loopback or with --operator-permission) and R24 (its own
 * unpaid GET, the malformed headers and a control after them) on the same URL, every request paced and logged; the
 * count is liveRequestCount. Never pays or signs. */
async function liveMain(o: Record<string, string>): Promise<number> {
  const f = pacedFetch(o);
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    run_at: new Date().toISOString(), target: o.url, mode: "live-unpaid",
    ...(o["operator-permission"] ? { operator_permission: o["operator-permission"] } : {}) };
  let results: Result[] = [];
  const skipped: string[] = [];
  const head = !headNeedsPermission(o.url, o["operator-permission"]);
  try {
    let answer: Awaited<ReturnType<typeof fetch402>> | null = null;
    try {
      answer = await fetch402(o.url, { via: via(), fetch: f, timeoutMs: timeoutMs(o, 15_000) });
    } catch (e) {
      // XC-352: headers too large for Node are a result under P6, as resource reports them; any other failure of the
      // first request ends the run as before.
      if (!headersTooLarge(e)) throw e;
      results = unreadable(e) as Result[];
      skipped.push("R16a and R24: the unpaid GET could not be read (its headers are larger than Node reads)");
    }
    if (answer) results = check402(answer) as Result[];
    if (!answer) {
      // nothing more can be graded: every further request would get the same headers
    } else if (answer.status === 402) {
      if (head) {
        results.push(...await probeUnpaidHead(o.url, { fetch: f, unpaidGetStatus: answer.status,
          operatorPermission: o["operator-permission"] }));
      }
      else skipped.push("R16a: an unpaid HEAD is not a GET; off loopback it needs --operator-permission");
      results.push(...await probeMalformedHeader(o.url, { calls: [] }, { fetch: f, unpaidGetStatus: answer.status }));
    } else {
      skipped.push("R16a and R24: the unpaid GET was not answered 402");
    }
  } catch (e) {
    if (!(e instanceof RequestBudgetExceeded)) throw e;
    skipped.push(e.message);
  }
  doc.checks = results.map(label);
  doc.pacing = pacing(o, f);
  if (skipped.length) doc.skipped = skipped;
  finish(o, "resource-402", o.url, results, doc, await f.facts());
  return exitFor(results, !!o["fail-on-unsupported"],
    results.some((r) => !r.pass && r.status === "fail" && (r as any).severity !== "warning"));
}

/** mcp: one unpaid tools/call (after initialize unless --no-initialize), paced and logged; X1, then P3-P5 and P7 on
 * the PaymentRequired in the tool result. Never pays or signs. */
async function mcpMain(o: Record<string, string>): Promise<number> {
  const f = pacedFetch(o);
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    run_at: new Date().toISOString(), target: o.url, mcp_tool: o.tool, mode: "mcp-unpaid",
    ...(o["operator-permission"] ? { operator_permission: o["operator-permission"] } : {}) };
  let results: Result[] = [];
  const skipped: string[] = [];
  try {
    const target = { url: o.url, tool: o.tool, arguments: JSON.parse(o.arguments ?? "{}") };
    const how = { initialize: !o["no-initialize"], via: via(), timeoutMs: timeoutMs(o, 15_000) };
    const unpaid = () => checkMcpSeller(target, { ...how, fetch: f as typeof fetch, operatorPermission: o["operator-permission"] });
    // X2 pays through the double, so --paid runs on loopback alone (XC-393)
    results = !o.paid ? await unpaid()
      : await behindDouble(o, o.url, startDouble, async (d) => [...await unpaid(), ...await probeMcpTransport(target, d, how)]);
  } catch (e) {
    if (e instanceof RunError) doc.error = e.message;
    else if (e instanceof RequestBudgetExceeded) skipped.push(e.message);
    else throw e;
  }
  doc.checks = results.map(label);
  doc.pacing = pacing(o, f);
  if (skipped.length) doc.skipped = skipped;
  finish(o, "resource-402", o.url, results, doc, await f.facts());
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitFor(results, !!o["fail-on-unsupported"],
    results.some((r) => !r.pass && r.status === "fail" && (r as any).severity !== "warning"));
}

/** One line per check, a fix link under each failure. */
export function table(results: Labelled[]): string {
  const lines = results.map((r) => `  ${r.pass ? "pass" : r.status === "unsupported" ? "n/a " : "FAIL"}  ${r.check}` +
    (r.pass ? "" : `\n        fix: ${r.fix}`));
  const failed = results.filter((r) => !r.pass).length;
  return lines.join("\n") + `\n\n${results.length - failed}/${results.length} checks pass`;
}

/** Runs `grade` with a double on loopback and, with --start, the caller's server behind it, once it answers. */
async function behindDouble<D extends { url: string; close(): Promise<void> }>(o: Record<string, string>, target: string,
    startIt: (port: number) => Promise<D>, grade: (double: D, env: NodeJS.ProcessEnv) => Promise<Result[]>): Promise<Result[]> {
  if (o.start && await answers(target, 1500)) {
    throw new RunError(`something is already answering at ${target} before --start ran. Stop it or use a free port.`);
  }
  const double = await startIt(Number(o.port ?? "4402"))
    .catch((e) => { throw new RunError(`the double failed to start: ${e instanceof Error ? e.message : e}`); });
  const env = { ...process.env, X402_FACILITATOR_URL: double.url };
  const server = o.start ? new SpawnedServer(o.start, env) : null;
  try {
    server?.start();
    let up = false;
    for (let i = 0; i < 60 && !up && !server?.unexpectedExit; i++) {
      up = await answers(target, 2000);
      if (!up) await new Promise((ok) => setTimeout(ok, 1000));
    }
    if (server?.unexpectedExit) throw new RunError(`${server.unexpectedExit} before it answered at ${target}`);
    if (!up) throw new RunError(`no answer from ${target} within 60 s`);
    const results = await grade(double, env);
    if (server?.unexpectedExit) throw new RunError(`${server.unexpectedExit} during the run; the results are not trustworthy`);
    return results;
  } finally {
    server?.stop();
    await double.close();
  }
}

/** upto, batch, siwx, a2a and discovery (XC-393): the library function of each family, unchanged. */
async function familyMain(o: Record<string, string>): Promise<number> {
  const target = o.resource ?? o.url;
  const opts = { operatorPermission: o["operator-permission"], timeoutMs: timeoutMs(o, 15_000), ...(o.network ? { network: o.network } : {}) };
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: new Date().toISOString(), target,
    ...(opts.operatorPermission ? { operator_permission: opts.operatorPermission } : {}) };
  let results: Result[] = [], skipped: Skipped[] = [];
  try {
    if (o.cmd === "upto") results = await behindDouble(o, target, startSchemeDouble, (d) => probeUpto(target, d, opts));
    else if (o.cmd === "siwx") results = await behindDouble(o, target, startDouble, (d) => probeSiwx(target, d, opts));
    else if (o.cmd === "a2a") results = await checkA2aMirrorsHttp({ a2aUrl: o.agent, httpUrl: o.url }, opts);
    else if (o.cmd === "discovery") results = await checkDiscovery(o.url, opts);
    else {
      let broken: unknown = null;   // a --redeem that says nothing usable is not the server's fault: the run ends with its reason
      results = await behindDouble(o, target, startSchemeDouble, (d, env) => probeBatch(target, d, { ...opts,
        redeem: o.redeem ? () => redeemWith(o.redeem, env, timeoutMs(o, 60_000))().catch((e) => { broken ??= e; throw e; }) : async () => [] }));
      if (broken) throw new RunError(broken instanceof Error ? broken.message : String(broken));
      if (!o.redeem) {
        skipped = ["B2", "B3"].map((id) => ({ id, needs: NEEDS[id] }));
        results = results.filter((r) => checkId(r.check) === "B1");
      }
    }
  } catch (e) {
    results = [];
    doc.error = e instanceof RunError ? e.message : `the run crashed: ${e instanceof Error ? e.message : String(e)}`;
  }
  doc.results = results.map(label);
  if (skipped.length) doc.skipped = skipped;
  finish(o, o.cmd === "discovery" ? "facilitator-supported" : o.cmd === "a2a" ? "resource-402" : "resource-server", target,
    doc.results as Labelled[], doc);
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitFor(results, !!o["fail-on-unsupported"], counts(results));
}

async function clientMain(o: Record<string, string>): Promise<number> {
  const network = o.network ?? CLIENT_COMMAND_NETWORKS[0];
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: new Date().toISOString(), network };
  let results: Labelled[] = [];
  try {
    results = (await runClientCommand(o.start, { network, holds: holdsOf(o.holds ?? "") ?? [], returnsResponse: !!o["returns-response"], timeoutMs: timeoutMs(o, 30_000) }))
      .map(label);
  } catch (e) {
    doc.error = e instanceof ClientCommandError ? e.message : `the run crashed: ${e instanceof Error ? e.message : String(e)}`;
  }
  doc.results = results;
  // The report format has a closed list of kinds (corpus/report.schema.json): this is a run against the suite's own doubles.
  doc.subject = "client";
  finish(o, "self-test", "the client that --start runs", results, doc);
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitFor(results, !!o["fail-on-unsupported"], counts(results));
}

async function demo(argv: string[]): Promise<number> {
  const o: Record<string, string> = {};
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (["--json", "--list-checks", "--fail-on-unsupported"].includes(argv[i])) { o[k.slice(2)] = "1"; continue; }
    if (!["--fault", "--out", "--timeout"].includes(argv[i]) || argv[i + 1] === undefined || argv[i + 1].startsWith("--")) {
      console.error(`x402conf-svm: unknown or incomplete option ${k}\n\n${USAGE}`);
      return 2;
    }
    o[k.slice(2)] = argv[++i];
  }
  if (o["list-checks"]) { console.log(listChecks("demo")); return 0; }
  if (o.timeout !== undefined && !(Number(o.timeout) > 0)) {
    console.error("x402conf-svm: --timeout must be more than 0 seconds"); return 2;
  }
  if (o.fault && !(MOCK_FAULTS as readonly string[]).includes(o.fault)) {
    console.error(`x402conf-svm: --fault must be one of ${MOCK_FAULTS.join(", ")}`);
    return 2;
  }
  const t0 = Date.now();
  const double = await startDouble(0);
  const mock = await startMockResource(double.url, o.fault ?? "");
  let results: Labelled[];
  try {
    results = (await probe(mock.url, double, { network: "auto", deadlineMs: timeoutMs(o, 10_000) })).map(label);
  } finally {
    await mock.close();
    await double.close();
  }
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  if (o.out) {
    writeFileSync(o.out, JSON.stringify({ tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
      versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: new Date().toISOString(),
      resource: "demo://bundled-mock" + (o.fault ? `?fault=${o.fault}` : ""), demo: true, seconds: Number(secs),
      results }, null, 1) + "\n");
  }
  if (o.json) {
    console.log(JSON.stringify({ tool: `x402-conformance-svm ${VERSION}`, demo: true, seconds: Number(secs), results }, null, 1));
    return exitFor(results, !!o["fail-on-unsupported"], results.some((r) => !r.pass && r.status !== "unsupported"));
  }
  console.log(`x402conf-svm ${VERSION} demo: a bundled mock resource server${o.fault ? ` (fault: ${o.fault})` : ""} ` +
    "behind a facilitator double on loopback. No wallet, no chain.\n");
  console.log(table(results) + ` in ${secs} s\n`);
  console.log("Next, point it at your own server (it gets X402_FACILITATOR_URL and must use it):\n" +
    "  npx x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start \"node server.js\"");
  return exitFor(results, !!o["fail-on-unsupported"], results.some((r) => !r.pass && r.status !== "unsupported"));
}

const CI_FLAGS = new Set(["--from", "--gitlab"]);
/** ci-file (XC-375): the file on stdout, what is left to fill in on stderr. It runs no check and sends nothing. */
function ciFileMain(argv: string[]): number {
  if (argv.includes("--help") || argv.includes("-h")) { console.log(USAGE); return 0; }
  if (argv.includes("--list-checks")) {
    console.log(JSON.stringify({ command: "ci-file", checks: [], note: "ci-file writes a CI file from a report; it runs no check" }, null, 1));
    return 0;
  }
  let file: string | undefined, gitlab = false, bad = false;
  for (let i = 0; i < argv.length; i++) {
    if (!CI_FLAGS.has(argv[i])) bad = true;
    else if (argv[i] === "--gitlab") gitlab = true;
    else if (file !== undefined || !argv[i + 1] || argv[i + 1].startsWith("--")) bad = true;
    else file = argv[++i];
  }
  if (bad || file === undefined) { console.error(`x402conf-svm: ci-file needs --from REPORT.json, and takes --gitlab\n\n${USAGE}`); return 2; }
  let made: ReturnType<typeof ciFile>;
  try {
    if (statSync(file).size > 32 * 1024 * 1024) throw new NoFile("the file is too large to be a report");
    made = ciFile(JSON.parse(readFileSync(file, "utf8")), { gitlab });
  } catch (e) {
    const why = e instanceof NoFile ? e.message : `it can't be read as JSON (${(e as Error).name})`;
    console.error(`x402conf-svm ci-file: no file from ${file}: ${why}`);
    return 2;
  }
  process.stdout.write(made.text);
  console.error(`x402conf-svm ci-file: put this into ${gitlab ? ".gitlab-ci.yml" : ".github/workflows/x402-conformance.yml"}`
    + (made.left.length ? `; still to fill in: ${made.left.join(", ")}` : ""));
  return 0;
}

async function main(): Promise<number> {
  if (process.argv[2] === "demo") return demo(process.argv.slice(3));
  if (process.argv[2] === "ci-file") return ciFileMain(process.argv.slice(3));
  const o = parse(process.argv.slice(2));
  if (typeof o === "number") return o;
  if (o.cmd === "resource") return resourceMain(o);
  if (o.cmd === "live") return liveMain(o);
  if (o.cmd === "mcp") return mcpMain(o);
  if (o.cmd === "client") return clientMain(o);
  if (TAKES[o.cmd]) return familyMain(o);
  const binding = bindingTargets(o) as BindingTargets | null;
  const resource = o.resource ?? binding?.cheap ?? binding?.byMethod ?? binding?.byQuery?.[0] ?? binding?.siwx?.cheap
    ?? binding?.parameterised?.replace("{id}", "1") ?? "";
  // XC-334: the double and the resource never share a port, or the double would answer in the resource's place.
  const port = Number(o.port ?? "4402"), own = localPort(resource);
  if (port !== 0 && port === own) {
    console.error(`x402conf-svm: --port ${port} is the port of the resource ${resource}: the facilitator double needs one of ` +
      "its own; give another with --port, or --port 0 for any free one. Nothing was started.");
    return 2;
  }
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: new Date().toISOString(),
    resource: o.resource ?? null, ...(binding ? { binding } : {}),
    ...(o["operator-permission"] ? { operator_permission: o["operator-permission"] } : {}) };
  // XC-157: the operator's written permission for signed test payments off loopback; without it nothing paid goes there.
  const operatorPermission = o["operator-permission"];
  let required: unknown;
  let results: Result[] = [];
  let server: SpawnedServer | null = null;
  const exited = () => server?.unexpectedExit ?? null;
  let double: Awaited<ReturnType<typeof startDouble>> | null = null;
  try {
    if (o.start && await answers(resource, 1500)) {
      throw new RunError(`something is already answering at ${resource} before --start ran; refusing to probe a server ` +
        "this run did not start. Stop it or use a free port.");
    }
    try {
      double = await startDoubleBeside(resource, port);
    } catch (e) {
      throw new RunError(e instanceof PortInUseError ? e.message : `facilitator double failed to start: ${e}`);
    }
    doc.facilitator_double = double.url;
    const ports = `(resource port ${own ?? (new URL(resource).port || "default")}, facilitator double port ${new URL(double.url).port})`;
    const env = { ...process.env, X402_FACILITATOR_URL: double.url };
    if (o.start) {
      server = new SpawnedServer(o.start, env);
      server.start();
    }
    let up = false;
    for (let i = 0; i < 60 && !up; i++) {
      if (exited()) throw new RunError(`${exited()} before it answered at ${resource} ${ports}`);
      up = await answers(resource, 2000);
      if (!up) await new Promise((ok) => setTimeout(ok, 1000));
    }
    if (exited()) throw new RunError(`${exited()} before it answered at ${resource} ${ports}`);
    if (!up) throw new RunError(`no answer from ${resource} within 60 s ${ports}`);
    const net = o.network as Network | "auto" | undefined;
    if (o.resource) results = await probe(o.resource, double, { network: net, via: via(), operatorPermission, onRequired: (r) => { required = r; },
      ...(o.timeout !== undefined ? { deadlineMs: timeoutMs(o, 60_000) } : {}) });
    if (results.some((r) => r.check.startsWith("R0 ") && !r.pass && r.status !== "unsupported")) {
      console.error(`x402conf-svm: R0 failed at ${resource} ${ports}`);
    }
    if (binding) {
      const offered = results.find((r) => r.check.startsWith("R0"))?.detail as any;
      const bnet = (o.network && o.network !== "auto" ? o.network : offered?.network) as string | undefined;
      results = results.concat(await probeBinding(binding, double, bnet, { operatorPermission }));
    }
    if (o.retry && o.resource) {
      const offered = results.find((r) => r.check.startsWith("R0"))?.detail as any;
      const rnet = (o.network && o.network !== "auto" ? o.network : offered?.network) as string | undefined;
      results = results.concat(await probeRetry(o.resource, double, { network: rnet, operatorPermission }));
    }
    if (o.full && o.resource && double) {
      const offered0 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const fnet = (o.network && o.network !== "auto" ? o.network : offered0?.graded_on) as string | undefined;
      const fopts = { network: fnet, operatorPermission };
      results = results.concat(await probeParallel(o.resource, double, fopts));
      results = results.concat(await probeHead(o.resource, double, fopts));
      results = results.concat(await probeCacheLeak(o.resource, double, fopts));
      results = results.concat(await probePending(o.resource, double, fopts));
      results = results.concat(await probeAbort(o.resource, double, fopts));
      results = results.concat(await probeVerifyFaults(o.resource, double, fopts));
      results = results.concat(await probeIdenticalPayment(o.resource, double, fopts));
      results = results.concat(await probeSettlementResponse(o.resource, double, fopts));
    }
    if (o.resource && double) {
      const offered1 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const more = await probeRoutes(o, double, { operatorPermission,
        network: (o.network && o.network !== "auto" ? o.network : offered1?.graded_on) as string | undefined }, timeoutMs(o, 15_000));
      results = results.concat(more.results);
      if (more.skipped) doc.skipped = more.skipped;
    }
    // R32 runs only when it is asked for (XC-351): a run without the flag has the checks it had before.
    if (o.browser && o.resource && double) {
      const offered0 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const bnet = (o.network && o.network !== "auto" ? o.network : offered0?.graded_on) as string | undefined;
      results = results.concat(await probeBrowserClient(o.resource, double, { network: bnet }));
    }
    if (exited()) throw new RunError(`${exited()} during the probe; the results are not trustworthy`);
    // R14 runs last: it kills and restarts the server. Only on a server R1 showed is wired to the double.
    if (o.crash && o.resource && results.some((r) => r.check.startsWith("R1 ") && r.pass)) {
      const control: ServerControl = server ?? commandControl(o["crash-kill"], o["crash-restart"], env);
      results = results.concat(await probeCrash(o.resource, double, control, { network: net, via: via(), operatorPermission }));
      if (exited()) throw new RunError(`${exited()} after the R14 restart; the results are not trustworthy`);
    }
  } catch (e) {
    doc.error = e instanceof RunError ? e.message : `the probe crashed: ${e instanceof Error ? e.message : String(e)}`;
  } finally {
    server?.stop();
    await double?.close();
  }
  doc.results = results.map(label);
  finish(o, "resource-server", resource, doc.results as Labelled[], doc, { required });
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  // A failure outranks "unsupported": a run in which any check failed exits 1, whatever else could not be graded (XC-140).
  // With nothing failed, an unsupported check exits 3 only with --fail-on-unsupported (XC-294).
  return exitFor(results, !!o["fail-on-unsupported"], counts(results));
}

// Exit only once stdout and stderr have flushed. On macOS a pipe is written asynchronously, and process.exit() drops
// what is still queued, so a report longer than one pipe buffer (8 KB) reached `| jq` or a parent process cut short, and
// an error printed just before the exit could be cut the same way. An empty write's callback runs after every write
// queued before it on that stream. process.exitCode alone would wait for every open handle instead.
const exitAfterFlush = (c: number) => {
  process.stdout.write("", () => { process.stderr.write("", () => process.exit(c)); });
};
main().then(exitAfterFlush, (e) => { console.error(e); exitAfterFlush(2); });
