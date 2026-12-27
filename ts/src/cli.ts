#!/usr/bin/env node
// x402conf-svm probe --resource <url> [--port 4402] [--start "<command>"] [--network auto|<CAIP-2>] [--out file] [--share]
// x402conf-svm resource --url <url> [--method POST --body FILE [--operator-permission REF]] [--out file] [--share]
//                   (P1-P7, one unpaid request; a method other than GET off loopback needs --operator-permission)
// x402conf-svm resource --advertised FILE [--fail-on-error] [--operator-permission REF]   (P17 alone: advertised.ts)
// x402conf-svm live --url <url> [--operator-permission REF] [--min-interval 5] [--max-requests N] [--out file]
//                   (P1-P7, R24 and, on loopback or with --operator-permission, R16a; unpaid, paced)
// x402conf-svm mcp --url <mcp endpoint> --tool <name> [--arguments JSON] [--no-initialize] [--operator-permission REF] [--min-interval 5]
//                  [--max-requests N] [--out file]   (X1, P3-P5 and P7 on one unpaid tools/call, paced)
// x402conf-svm client --start "<command>" [--network <CAIP-2>] [--holds payee,amount,...] [--returns-response] [--out file]
//                  (C1-C8, C10 to C19, C21 to C24 and C27 against a client the command starts; client-command.ts)
// x402conf-svm upto|batch|siwx --resource <url> [--start "<command>"]   (U1-U4 and R55, B1-B4, W1-W3, behind a double on loopback)
// x402conf-svm a2a --agent <url> --url <url>; x402conf-svm discovery --url <url>   (G1; D1)
// What probe's further flags and these commands need is in route-checks.ts.
// Starts the facilitator double on 127.0.0.1:<port>, optionally starts your resource server with
// X402_FACILITATOR_URL pointing at it, waits for the resource to answer, runs R0-R10, and with the binding options
// R11 (payment-to-request binding), and with --crash R14 (a crash between /settle and the response). Every result carries its profile, spec basis and fix link (evidence v2).
// Exit codes: 0 all pass; 1 a check failed; 2 usage error, or the run could not be completed (port taken, server
// exited or never answered); 3 nothing failed but a check is unsupported (the server offers no network the probe can
// grade, or R3-R9 never reached their fault). A failed check exits 1 whatever else is unsupported (XC-140). A run in which
// no check ended as pass or fail ends with 2 and says NOTHING WAS GRADED (XC-461): after a failure, and after the 3.
import { readFileSync, statSync, writeFileSync } from "node:fs";
import { notTestedOfATool, ungraded } from "./verdict.js";
import { causesOf } from "./causes.js";
import { hooked, hookText, IN_PLACE, NEVER_ASKED, NOT_LOADED, wrongHook } from "./hooked.js";
import { dirname, resolve } from "node:path";
import { localPort, refusedNote, NETWORKS, PortInUseError, startDouble, startDoubleBeside, type RefusedCall, type Network, UNLISTED_HINT } from "./double.js";
import { OTHER_METHOD, probe, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import * as AD from "./advertised.js";
import { applyAll, didNotTry, moreFit, withoutTheList } from "./all-flag.js";
import { startChainDouble, type ChainDouble, writesPayments } from "./chain-double.js";
import { ciFile, NoFile } from "./ci-file.js";
import { noteArrivals } from "./client-log.js";
import { addressAlone, APART, COMMANDS } from "./commands.js";
import { compareFiles } from "./compare.js";
import { noteRequests, requestsOf, withLines } from "./request-lines.js";
import { anonymise, funnelFooter, shareUrl } from "./corpus.js";
import { recordRequests } from "./nofollow.js";
import { requestLog, type RunFacts } from "./evidence.js";
import { makeReport, userAgent, VIAS, type Kind, type Via, warningsOf } from "./report.js";
import { besideLine, closingFaults, faultLines, knownFaultsOf, useKnownFaults } from "./known-faults.js";
import { check402, checkPaymentRequired, fetch402, headersTooLarge, unreadable } from "./resource.js";
import { createPacedFetch, DEFAULT_MIN_INTERVAL_MS, isLoopback, RequestBudgetExceeded, type PacedFetch } from "./pace.js";
import { headNeedsPermission, probeUnpaidHead } from "./head-unpaid.js";
import { liveHint } from "./post-alone.js";
import { liveRequestCount, MALFORMED_HEADERS, probeMalformedHeader } from "./header.js";
import { checkMcpSeller } from "./mcp-seller.js";
import { probeBinding, type BindingTargets } from "./binding.js";
import { whyNoFreeAddress } from "./free-way-in.js";
import { probeRetry } from "./retry.js";
import { probeParallel } from "./concurrency.js";
import type { TwoRequests } from "./id-elsewhere.js";
import { lookByGet, probeHead } from "./head.js";
import { cacheLeakByAnotherMethod, probeCacheLeak, R17 } from "./cache.js";
import { probePending } from "./pending.js";
import { probeAbort } from "./abort.js";
import { probeVerifyFaults } from "./verify-faults.js";
import { probeIdenticalPayment } from "./same-payment.js";
import { probeSettlementResponse } from "./settlement-response.js";
import { probeBrowserClient } from "./browser-client.js";
import { CATALOG, EVIDENCE_FORMAT, checkId, label, retiredFor } from "./catalog.js";
import { provenance } from "./provenance.js";
import { MOCK_FAULTS, startMockResource } from "./mock-server.js";
import { CLIENT_CHECKS_BY_OPTION, CLIENT_COMMAND_NETWORKS, ClientCommandError, runClientCommand } from "./client-command.js";
import { TERMS, type Term } from "./client-terms.js";
import { HELD, PROMISES, type Promised } from "./client-promises.js";
import { probeLeavesEarly } from "./leaves-early.js";
import { probeMcpOwnTerms, probeOwnTerms } from "./own-terms.js";
import { REFUSED_PAYER } from "./refused-payer.js";
import { NEEDS, ONE_ROUTE, PROBE_FLAGS, probeLast, probeRoutes, redeemWith, routeProblem, type Skipped } from "./route-checks.js";
import { probeEscrow } from "./escrow.js";
import { probeBatch, probeUpto, startSchemeDouble } from "./schemes.js";
import { probeSiwx } from "./siwx.js";
import { MOST_BETWEEN } from "./payments-between.js";
import { checkA2aMirrorsHttp, checkDiscovery } from "./discovery.js";
import { probeMcpAfterSale } from "./after-sale.js";
import { credentialOf, NOT_TESTED_OF_A_WALLET, probeWalletTool, SELLER, STDIO } from "./wallet-tool.js";
import { probeMcpTransport, X2_WAIT_MS } from "./mcp-transport.js";
import { probeEmptyAnswer } from "./seller-told.js";
import { BETWEEN, each, FACILITATOR_VARIABLE, handedEnv, networkProblem, variableProblem } from "./handed.js";
import { NOT_HERE, startShop, StartError, type StandIn, type StartedShop } from "./start-option.js";
import { untilDone } from "./process-group.js";
import { commandControl, probeCrash, SpawnedServer, type ServerControl } from "./crash.js";
type Labelled = Result & { profile: string; basis: string; fix: string };

export const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

const USAGE = `x402conf-svm ${VERSION}: checks for x402 V2 sellers (probe, resource, live), buyers (client) and paid tools (mcp) on test
networks (Solana devnet, Base Sepolia). What a command grades, with the flags you give it: add --list-checks

usage:
  x402conf-svm {${COMMANDS.join(",")}} ...

  x402conf-svm probe --resource <url> --start "<command>" --all      every check that fits your shop: it ends your server on purpose
  x402conf-svm probe --resource <url> [binding options] [--all] [--retry] [--full] [--browser] [--port 4402]
                     [--start "<command>" [--facilitator-env NAME]...] [--method POST --body FILE] [--offers <CAIP-2>]...
                     [--network auto|${NETWORKS.join("|")}] [--out file] [--share]
                     [--crash] [--crash-kill "<command>" --crash-restart "<command>"] [--operator-permission REF]
                     [--extended] [--executed <url>] [--body-cheap FILE --body-dear FILE] [--replica <url>] [--error-route <url>]
                     [--redirect-route <url> [--location-is-the-goods]] [--throws-route <url>] [--status-route 201=<url>]... [--fault-hook <url>]
                     [--item-cheap <url> --item-cheap-body FILE --item-dear <url> --item-dear-body FILE [--item-dear-says TEXT]]
                     [--orders-url <url> --orders-paid-says TEXT] [--effects-url <url> [--effects-taken-back]] [--behind <url>]
                     [--chain-env NAME [--proof-header "NAME: FORM"] [--waits-for-blocks N]]
                     [--pays-for-a-time] [--one-route] [--private-goods] [--sign-in-opens-the-path] [--refuses-payer] [--payments-between N] [--goods-from N]
                     [--facilitator-is <url> [--let-out host:port]]
  x402conf-svm probe <binding options> [--port 4402] [--start "<command>"] [--sign-in-opens-the-path] [--out file] [--share] [--operator-permission REF]
  x402conf-svm resource --url <url> [--method POST --body FILE [--operator-permission REF]] [--min-interval 5] [--max-requests N] [--out file] [--share]
                     [--start "<command>" [--facilitator-env NAME]... [--offers <CAIP-2>]...]
  x402conf-svm resource --advertised FILE [--fail-on-error] [--operator-permission REF] [--min-interval 5] [--max-requests N] [--out file]
  x402conf-svm live --url <url> [--operator-permission REF] [--min-interval 5] [--max-requests N] [--out file]
                     [--start "<command>" [--facilitator-env NAME]... [--offers <CAIP-2>]...]
  x402conf-svm mcp --url <mcp endpoint> --tool <name> [--arguments '<json>'] [--no-initialize] [--operator-permission REF]
                   [--min-interval 5] [--max-requests N] [--out file] [--paid [--private-goods] [--arguments-nothing '<json>'] [--start "<command>" [--facilitator-env NAME]...] [--port 4402]]
  x402conf-svm mcp --pays --url <mcp endpoint>|stdio --tool <name> --arguments '<json with {seller}>' [--credential-env NAME] [--start "<command>"]
                   [--no-initialize] [--out file]            your wallet's own server: who may have it pay (X6)
  x402conf-svm upto --resource <url> [--error-route <url>] [--throws-route <url>] [--start "<command>"] [--port 4402] [--network <CAIP-2>] [--operator-permission REF] [--out file]
  x402conf-svm batch --resource <url> [--start "<command>"] [--redeem "<command>"] [--port 4402] [--network <CAIP-2>]
                     [--operator-permission REF] [--out file]
  x402conf-svm siwx --resource <url> [--start "<command>"] [--port 4402] [--operator-permission REF] [--out file]
  x402conf-svm a2a --agent <url> --url <url> [--operator-permission REF] [--out file]
  x402conf-svm discovery --url <url> [--out file]
  x402conf-svm client --start "<command>" [--network ${CLIENT_COMMAND_NETWORKS.join("|")}] [--holds ${HELD.join(",")}]
                      [--returns-response] [--out file] [--log file]
  x402conf-svm client --start "<command>" --second-address-env NAME   the same, and C25 beside them
  x402conf-svm client --start "<command>" --trust-env NAME (--trust-answer FILE | --pays-without-trust)   the same, and C26 beside them
  x402conf-svm client --start "<command>" --mcp   the same for a client that buys a paid MCP tool: X5 alone
  x402conf-svm compare <old.json> <new.json> [--json]       two reports of the same kind: what was mended, what got worse, what one run
                                                            alone graded; 0 nothing got worse, 1 a check that passed fails now, 2 they
                                                            can't be compared. It sends nothing
  x402conf-svm ci-file --from <report.json> [--gitlab]      the CI file that repeats the kind of run the report is of
  x402conf-svm demo [--fault ${MOCK_FAULTS.join("|")}] [--out file]
  x402conf-svm --help | --version | --show-hook

  demo              run R0-R10 against a bundled mock resource server and facilitator double on loopback: no project,
                    no wallet, no chain, well under a minute. --fault shows a failing run and its fix hints

  --resource        your paid route, e.g. http://127.0.0.1:4020/paid (R0-R10, and R37: the route's own amount, payTo, asset and
                    network hold, whatever the buyer writes; "skipped" names R11, which needs a second price)
  binding options (R11; give at least --resource or one of these):
  --cheap, --expensive  two paid routes at different prices (R11 control, R11a, R11b)
  --by-method       a paid URL priced differently for GET and POST (R11c; and R11i where both answers declare sign-in-with-x)
  --by-query        two paid URLs that differ only in the query, comma-separated (R11d; and R11i where both answers declare sign-in-with-x)
  --param           a paid parameterised route with {id} for the parameter, e.g. http://host/items/{id}/premium (R11e)
  --free            a free address of the same server, e.g. http://host/free: from there an encoded separator and dot segments (/free/..%2Fpaid) must
                    not lead to --resource (or --expensive) unpaid, nor for a cheaper price, which is a warning (R11e)
  --siwx-cheap, --siwx-expensive  two paid routes at different prices that declare sign-in-with-x (R11f, EVM)
  --all       every check that fits a seller's shop: --full, --retry, --browser and --extended in one, and --crash where the probe can
              end your server and start it again: with --start, or with --crash-kill and --crash-restart. IT ENDS THAT SERVER ON
              PURPOSE. The run ends on stderr with what it did not try, and what each of those checks needs
  --crash     also run R14 (needs --resource): kill your server after /settle succeeds and before its response, start
              it again and present the same payment. With --start the probe kills and restarts that command itself
  --crash-kill, --crash-restart  for a server --start did not launch: a command that kills it hard and returns once
              it is gone, and one that starts it again in the background and returns (R14)
  --full      also run these route-and-double checks on --resource: R12 (probeParallel), R16 (probeHead),
              R17 (probeCacheLeak), R18 (probePending), R23 (probeAbort), R50 (probeLeavesEarly), R27 (probeVerifyFaults), R28
              and R35 (probeIdenticalPayment) and R30 (probeSettlementResponse). A check whose prerequisite is absent
              (for example an offer on a network the probe can pay on) is reported unsupported,
              and one that your route's own answer shows it does not offer is not_applicable and counts nowhere. Where two prices are named
              (--cheap and --expensive, --by-query, or --body-cheap and --body-dear) R12 also asks whether a payment identifier that
              bought the cheap request is good for the dear one (a warning)
  --one-route  your word that this server sells one paid route alone: R11 does not apply then. Without it, and without --cheap and
              --expensive, the run is not complete: nobody said whether there is a second price
  --pays-for-a-time  your word that one payment buys a time (an hour, a day), so the same payment is served again on purpose: R2, R35 and R41
              don't apply then. Two settlements for one payment, or a second /settle, fail as before
  --private-goods  (with --extended or --all) your word that what the route sells is the buyer's own: nobody may have it who knows no more than the
              address and what the chain shows. R44 then tries the whole payment too, as the chain shows it, without the buyer's id.
              (mcp --paid) the same word for a paid tool, and R44 is asked of it
  --refuses-payer  your word that your shop keeps a list of refused payers, and that ${REFUSED_PAYER} stands on it for this
              run. R37 then pays from that address, in small and in mixed letters and with another payer named beside it (a warning)
  --sign-in-opens-the-path  your word that a purchase opens the whole path here, whatever its query and its method: R11i does not apply then.
              Without it, with --by-query or --by-method, a sign-in-with-x after the cheaper purchase must not open the dearer one (a warning)
  --payments-between  (with --extended or --all, on this machine alone) a whole number N, 1 to 5000: R41 also buys once, then N times with other payments, and
              sends the first one again before its own end, behind a payment service that says yes again. Your record must still know it (a
              warning). Take as many as you sell within the time that one payment is good for; each is a paid request of its own
  --goods-from  your word for an answer that is streamed: how many bytes of its body go out before the goods (0: all of it is goods). R50 then
              pays, takes the first byte of the goods and cuts the connection: that buyer is charged all the same (a warning). With --full it
              is not applicable without this word
  --browser   also run R32 on --resource (loopback only): with an Origin header, PAYMENT-REQUIRED and PAYMENT-RESPONSE
              are exposed to a page and a preflight (OPTIONS) allows PAYMENT-SIGNATURE. It fails as a warning and
              never changes the exit code: the specification has no rule for it, and CORS is the application's to add
  --method, --body  (probe) the method --resource is paid on and a file with its JSON body, for a route that takes POST alone, such as an MCP
              server that answers tools/call with 402: every check that fits such a route asks it that way. R16 (HEAD) and R17 (a
              shared cache) ask about GET: with --full ONE unpaid GET shows whether the route is paid that way too, and both say
              what it showed; no answer to it is a failure. A check with addresses or bodies of its own keeps its own way
  --extended  also run R19, R21, R31, R40, R41, R43 to R49 on --resource: the flow of an upfront or escrow offer, a Permit2 payment that
              somebody else settled first, duplicate payment headers, the same route under other spellings of its address, one payment
              sent again later, at those spellings and written in another way, and error answers that repeat the payment header or the
              Authorization header they were sent (a warning). R44 and R45 look at what a sale leaves
              behind: goods for a stranger who knows only what the chain shows, and a receipt that names another sale. They and R46 to R48 are warnings too: the form in which your payment
              service is asked, a plain refusal that is told as uncertain, and a payee that changes between unpaid requests. R49, a warning
              and the last thing the run sends, asks whether your shop still sells after a row of malformed payment headers. A route without the offer a check needs is reported unsupported
  --executed  also run R29: an address of yours that answers how often the paid handler has run, as one number
  --body-cheap, --body-dear  also run R11g: two files with request bodies that have two prices on the same route (sent with POST)
  --replica   also run R13: the same paid route on a second replica of your server
  --error-route, --redirect-route, --throws-route  also run R36: a paid route whose handler answers 5xx or throws. What
              happens on a redirect is told and not graded; R15, which graded it, is deprecated: shown, counted nowhere
  --location-is-the-goods  (with --redirect-route) your word that the address in the redirect's Location is what you sell: R36 then warns when it goes
              out and nothing is settled
  --status-route  also run R22, once for each: the 2xx status a paid route's handler sets, then its URL, e.g. 201=http://...
  --fault-hook  also run R25: an address on loopback that makes your server's next step after a settlement fail
  --item-cheap, --item-cheap-body, --item-dear, --item-dear-body  also run R11h: two items of one POST route, each named in its address
              (?id=...) and in its body (a file). The check mixes them: the dear goods must not go for the cheap price
  --item-dear-says  (R11h) words that stand in the dear goods alone, for a route whose answers differ each time
  --orders-url, --orders-paid-says  also run R42: an address where your orders can be read, and the words by which a paid one is known
              there, e.g. '"status":"paid"'. A refused payment must add none
  --behind    also run R52: --resource is your proxy, and this is the same route at the shop's own address behind it. The same requests go to both, one
              without a payment, one with a sound one and one with the payment header twice: neither may serve what the other refuses (a warning)
  --chain-env  (with --start) also run R53, for a server that looks at the chain itself: the name of the variable it reads its node's address
              from. It gets a stand-in for a node of Base Sepolia there, on loopback, with transfers of the suite's own: no real node is asked
  --proof-header  (R53) for a server whose buyer pays by himself and hands in the transaction's name: the header and its form, with {tx} where
              the name goes, e.g. "X-PAYMENT-TX: {tx}". {payer} and {amount} may stand there too, and base64(...) around the form encodes it
  --waits-for-blocks  (--chain-env) also run R51: a whole number, 2 to 1000, how many blocks your server waits for before it serves a transfer that it reads on
              the chain. The block that the transfer stands in is the first. No transfer may be served one block earlier (a warning)
  --effects-url  also run R54: an address of yours that answers how many effects of paid work there were, as one number: letters sent, jobs
              started, parcels ordered. A paid request must move it by one, and one whose payment is refused must not move it (a warning)
  --effects-taken-back  (--effects-url) your word that an effect of refused work is taken back later: R54 does not apply then
              With one of these flags the run names, in "skipped", the others' checks and what each needs; they fail nothing
  --error-route, --throws-route  (upto) the same for R55, on an escrow flow (upto on Solana, auth-capture on Base Sepolia): a request whose
              handler failed is not charged (on auth-capture a charge is a warning). Without them the run says that this was not asked
  --redeem    (batch) a command that runs one redemption of your server and prints, as its last line, one item for each channel it
              tried: [{"channelId": "...", "ok": true}]. Without it B2, B3 and B4 are skipped
  --agent     (a2a) an A2A agent's address; --url is the HTTP route whose 402 it has to mirror (G1). It gets one unpaid POST
  --paid      (mcp) also run X2 and X4: the paid tool behind the facilitator double, on loopback alone
  --pays      (mcp) X6 alone, for the MCP server of a wallet, whose --tool pays: a call without a credential, with the Origin and the Host of
              another site, must have nothing signed. {seller} in --arguments becomes the address of a seller of the suite's own on
              loopback, which asks for 0.001 test USDC and notes what is signed. Give the wallet a test key that holds nothing. The
              run also tells whether other machines can reach the server. --url stdio is your word that it has no address
  --credential-env  (mcp --pays) the name of a variable that holds your own client's credential as a header line, e.g.
              "Authorization: Bearer ...". The call with it has to pay; it is written into no report
  --arguments-nothing  (mcp --paid) also run X3: arguments for which your tool has no answer, as a JSON object; that call must not be charged
  --retry     also run R20 on --resource: the client times out before /settle answers and retries, with a fresh
              payment under the same idempotency key (R20a) and with the same signed payment (R20b); the request
              must be paid once and the retry must get the earlier result. R20c grades the fresh-payment retry for
              safety only: a 409, or a 4xx naming the id, passes it as long as the retry is never settled. R20d sends
              a payment again whose first try died in the verification: it is served and charged once (a warning)
  --facilitator-is  the address of your payment service, when it stands in your shop's code: a Node shop is then tested without a change. With
              --start one small file of ours goes into the shop's own process for this run: it hands the calls to that address to
              the double, and holds back requests that pay or are no plain reads, and connections to other machines. An aid, not a
              fence: another program that the shop starts is named and not held. --show-hook prints the file; nothing is written
  --let-out   (--facilitator-is) host:port of a database or a price feed on another machine that the shop may dial; several with commas
  --port      loopback port for the facilitator double (default 4402)
  --start     command that starts your server; it gets X402_FACILITATOR_URL and must use it as its facilitator
              (live, resource) the same for an address on this machine, and nothing is paid: the double is asked what it supports, and
              a /verify or /settle is refused and named. The run waits up to 60 s for an answer, asking with unpaid GETs, and ends
              the command and all it started. What your server prints goes to stderr, with [your server] before each line
              (client) the command that makes ONE paid call with your client, to X402_RESOURCE_URL. It may pay on
              X402_CLIENT_NETWORK alone and at most X402_CLIENT_MAX_ATOMIC. Its last line on stdout says what the client handed
              its caller: {"response": {"status", "headers", "body"}}, {"value": ...} or {"error": "..."}; a code other than 0
              is an error too. Run once or more for each check, against a seller of the suite's own on 127.0.0.1. C4 ends
              it after its payment has settled and starts it again: X402_JOB names the job, the same after the restart, and
              X402_STATE_DIR is a folder for what your client keeps of it. For C16 alone there is no
              X402_CLIENT_MAX_ATOMIC: it asks what your client does when nobody gave it a limit. The
              command pays nothing and reads no key. Give your client a key that holds nothing, not one with money: some
              checks offer a payment that a good client refuses, and a faulty one signs it
  --facilitator-env  (probe, live, resource, mcp) the name of a variable your server reads its facilitator's address from, when it isn't
              X402_FACILITATOR_URL: the run sets it as well. As often as you need; a name such as PATH is refused
  --offers    (probe, live, resource) a network your route offers that the facilitator double doesn't list, e.g. eip155:31337, so that your
              server starts. As often as you need. No payment there is ever accepted: the suite pays on test networks alone
  --holds     (client) the agreed terms your client was given before it asked, by name: any of ${TERMS.join(", ")}. The command
              gets them as JSON in X402_CLIENT_TERMS, and C12 asks for others, one at a time. Without it C12 is not applicable.
              And ${PROMISES.join(", ")}, your word that your client does more than every client has to; a fault there is a warning:
              job: it pays once for one X402_JOB, also when it is started twice at the same moment (C14)
              total: it signs for no more than X402_CLIENT_TOTAL_ATOMIC in all, over every call with one X402_STATE_DIR (C21)
              one-token: beside total, that total is of one token, and purchases in another are not in it (C21)
              limit: it sends a payment that it kept only while that lies within the X402_CLIENT_MAX_ATOMIC of the start that sends it (C14)
              expiry: for some seconds after a payment's validBefore it signs no other for the same job (C14)
              order: with X402_BODY in its environment it POSTs that, and tells its orders apart by the address and the body, without X402_JOB (C4)
              spelling: the same, and one JSON order written in another way is no new order to it (C4)
              cancel: after SIGINT, as from Ctrl-C, it signs nothing any more (C24)
              origin: the shops it buys from name their own address in the 402, and it pays for no other origin than the one it asked (C23)
              deposit: it pays batch-settlement offers, and deposits no more than X402_CLIENT_MAX_DEPOSIT_ATOMIC for one (C2)
              network: it knows which token belongs to which network (C12, asked with --network ${CLIENT_COMMAND_NETWORKS[1]})
              refused: it keeps a list of addresses that it never pays. It gets one for the run in X402_CLIENT_REFUSED (C12)
  --second-address-env  (client) the variable that your client reads its second address from, for a purchase that failed at the first one. C25 puts a
              seller of its own there, and looks where your client buys (a warning). Without it "skipped" names C25
  --trust-env  (client) for a client that asks a service about a seller before it pays: the variable that holds the address of that service. C26 puts a
              stand-in there that is down, or answers what nobody knows, and looks whether your client pays (a warning). Without it "skipped" names C26
  --trust-answer  (with --trust-env) a file with the body that the service answers, with status 200, when all is well with a seller
  --pays-without-trust  (with --trust-env) your word that your client pays when the service gives no usable answer: C26 does not apply then
  --mcp       (client) your client buys a paid MCP tool: X5 alone is run. The command calls the tool X402_MCP_TOOL of the MCP server at
              X402_RESOURCE_URL (Streamable HTTP), pays at most X402_CLIENT_MAX_ATOMIC and ends as every client command does
  --returns-response  (client) your client is a fetch wrapper and hands back a Response by design (C5)
  --network   which offered network to pay on (default auto: the first of ${NETWORKS.join(", ")});
              (client) the network the seller offers (default ${CLIENT_COMMAND_NETWORKS[0]})
  --out       also write the results JSON here (written on errors too)
  --url       (resource, live) the address may also stand alone, as x402conf takes it: x402conf-svm resource <url>
              (resource) a paid URL; one unpaid GET checks its 402 answer (P1-P7), on any network
              (live) a paid URL on a server you may test (x402conf live, in Python, asks a payment service instead): one unpaid GET (P1-P7), one unpaid HEAD (R16a), then R24: its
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
              (resource) the same, for --method POST: a request other than GET goes to a host off loopback only with it, and
              so does a row of --advertised that says POST, PUT or PATCH
              (mcp) the same, for the JSON-RPC POSTs: mcp runs against a host off loopback only with it, and
              records it in the results
  --advertised  (resource) P17 alone: one unpaid request for each address in your own list of what you advertise, held against
              the terms the list gives (docs/ADVERTISED.md); a GET, or the POST, PUT or PATCH a row names; takes no --url
  --fail-on-error  (resource --advertised) exit 1 when a row failed, when no row was graded and when the cap cut the run short.
              Without it a failed row and a run cut short end with 0, as the Python command's do, and a run in which no row was
              graded ends with 2; every other command ends with 1 on a failed check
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
  --log       with probe, resource, live, mcp or client: also write each request and its answer to this file, one JSON line each, and
              put the file's sha256 into the results. The value of a payment header, of Authorization and of Cookie is not written, its
              length is; nor is an answer that repeats one. A failed check of probe and client names the lines of its requests. Of
              client the lines are the requests that your command sent to the suite's own sellers, with the status they got
  --list-checks  print the checks this subcommand can run, as JSON, and exit; nothing is sent
  --timeout   the longest any one request may take, in seconds; (client) the longest one run of the command may take (default 30)
  --fail-on-unsupported  exit 3 when nothing failed but a check could not be graded (the default exits 0 and prints
              a warning naming each one)
  --fail-on-warning  exit 1 when nothing failed but a warning stands (by default a warning fails no run)
  --known-faults  read the list of this suite's own known faults from here (https, http on loopback, or a file) in place of the
              one the package carries; without it nothing is fetched. It changes no verdict and no exit code

exit codes (a failed row of resource --advertised: see --fail-on-error): 0 nothing failed (a check that could not be graded is reported unsupported, with a warning, unless
              --fail-on-unsupported), 1 a check failed, 2 usage error, no answer from the address, or the run could not complete,
            3 nothing failed, but a check is unsupported, with --fail-on-unsupported (the server offers no network the
              probe grades, or R3-R9 never reached the fault they test); any failed check exits 1.
            A run in which no check ended as pass or fail ends with 2 and says NOTHING WAS GRADED, and its report is written
              all the same; a failure goes first (1), then 3 where it was asked for, then this 2`;

const BINDING = ["cheap", "expensive", "by-method", "by-query", "param", "free", "siwx-cheap", "siwx-expensive"];
const FLAGS = new Set(["--resource", "--port", "--start", "--out", "--network", "--url", "--crash-kill", "--crash-restart",
  "--min-interval", "--max-requests", "--tool", "--arguments", "--operator-permission", "--method", "--body", "--log", "--agent", "--redeem", "--holds", "--second-address-env", "--trust-env", "--trust-answer",
  "--executed", "--body-cheap", "--body-dear", "--replica", "--error-route", "--redirect-route", "--throws-route", "--status-route",
  "--fault-hook", "--advertised", "--item-cheap", "--item-cheap-body", "--item-dear", "--item-dear-body", "--item-dear-says", "--orders-url",
  "--orders-paid-says", "--payments-between", "--effects-url", "--behind", "--arguments-nothing", "--credential-env", "--facilitator-env", "--chain-env", "--proof-header", "--waits-for-blocks", "--offers", "--facilitator-is", "--let-out", "--goods-from",
  ...BINDING.map((b) => `--${b}`)]);
const BOOL = new Set(["--share", "--crash", "--retry", "--full", "--browser", "--no-initialize", "--json", "--list-checks",
  "--fail-on-unsupported", "--fail-on-warning", "--returns-response", "--mcp", "--pays-without-trust", "--pays-for-a-time", "--one-route", "--private-goods", "--sign-in-opens-the-path", "--effects-taken-back", "--location-is-the-goods", "--refuses-payer", "--extended", "--paid", "--pays", "--fail-on-error", "--all"]);
FLAGS.add("--timeout").add("--known-faults");

/** The checks each subcommand grades with the flags it has: what --list-checks prints (XC-294). They are named one by one
 * and held against what a run really grades, in tests/test_listed_checks.py and tools/catalog_walk.py (XC-335). */
const RUNS: Record<string, string> = {
  probe: "R0 R1 R2 R3 R4 R5 R6 R7 R8 R9 R10 R11 R11a R11b R11c R11d R11e R11f R11g R11h R11i R12 R13 R14 R15 R16 R17 R18 R19 R20 R20a R20b R20c R20d R21 R22 R23 R25 R27 R28 R29 R30 R31 R32 R35 R36 R37 R40 R41 R42 R43 R44 R45 R46 R47 R48 R49 R50 R51 R52 R53 R54",
  resource: "P1 P2 P3 P4 P5 P6 P7 P11 P12 P13 P14 P15 P17",
  live: "P1 P2 P3 P4 P5 P6 P7 P11 P12 P13 P15 R16a R24",
  mcp: "P3 P4 P5 P7 R44 X1 X2 X3 X4 X6",
  upto: "U1 U2 U3 U4 R55",
  batch: "B1 B2 B3 B4",
  siwx: "W1 W2 W3",
  a2a: "G1",
  discovery: "D1",
  client: "C1 C2 C3 C4 C5 C6 C7 C8 C10 C11 C12 C13 C14 C15 C16 C17 C18 C19 C21 C22 C23 C24 C25 C26 C27 X5",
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
  const unsupported = results.filter((r) => r.status === "unsupported" && retiredFor(checkId(r.check)) === null).map((r) => checkId(r.check));
  const silent = results.map((r) => (r as { detail?: { not_graded?: unknown } | null }).detail?.not_graded).find((w) => typeof w === "string");
  if (silent !== undefined) {
    console.error(`x402conf-svm: the address gave no answer (${silent}), so nothing was graded there (exit ${failed ? 1 : 2})`);
    return failed ? 1 : 2;
  }
  if (unsupported.length) {
    console.error(`x402conf-svm: warning: unsupported, not graded: ${unsupported.join(", ")}` +
      (failOnUnsupported || failed || unsupported.length === results.length ? "" : " (exit 0; --fail-on-unsupported makes this exit 3)"));
  }
  if (failed) return 1;
  if (unsupported.length && failOnUnsupported) return 3;
  if (!results.some((r) => retiredFor(checkId(r.check)) === null && r.status !== "unsupported" && r.status !== "not_applicable")) {
    // XC-461: a program reads the exit code, and 0 would tell it that something had been looked at
    console.error(`x402conf-svm: NOTHING WAS GRADED (exit 2): ${whyNothing(results)}`);
    return 2;
  }
  return 0;
}
/** exitFor, and after it --fail-on-warning: exit 1 where nothing failed and a warning stands. A warning fails no run by itself. */
const exitWith = (o: Record<string, string>, results: Parameters<typeof exitFor>[0], failed: boolean): number => {
  const code = exitFor(results, !!o["fail-on-unsupported"], failed);
  const warned = o["fail-on-warning"] ? [...new Set(warningsOf(results.map((r) => label(r as Result))).map((w) => w.check))] : [];
  if (code !== 0 || !warned.length) return code;
  console.error(`x402conf-svm: a warning stands, and --fail-on-warning was given (exit 1): ${warned.join(", ")}`);
  return 1;
};
/** Why no check could be graded: the first reason a result gives, in the suite's own words. */
function whyNothing(results: { check: string; detail?: unknown }[]): string {
  const details = results.map((r) => r.detail as Record<string, unknown> | null | undefined);
  // what a result SAYS goes before a bare status, whichever result says it: a note in the second beats a number in the first
  for (const d of details) for (const k of ["reason", "error", "note", "warning"]) if (typeof d?.[k] === "string" && d[k]) return (d[k] as string).slice(0, 300);
  for (const d of details) for (const k of ["status", "http"]) if (typeof d?.[k] === "number") return `the address answered ${d[k]}, and no check applies to that answer`;
  return results.length ? "no result says why" : "no check ran";
}

/** Whether a failed result makes the run fail. A failed check of warning severity never changes the exit code, and no result of a
 * deprecated check does (XC-451); every other failed result does. */
const counts = (results: Result[]): boolean => results.some((r) => !r.pass && retiredFor(checkId(r.check)) === null && r.status !== "unsupported" && r.status !== "not_applicable"
  && !((r as { severity?: string }).severity === "warning"));

/** Why a variable that an option of client names can't be used, or null. The names of this run's own stay its own. */
const CLIENT_VARIABLES: Record<string, string> = { "second-address-env": "your client reads its second address from", "trust-env": "your client reads its service's address from" };
function clientVariables(o: Record<string, string>): string | null {
  const given = Object.keys(CLIENT_VARIABLES).filter((k) => o[k] !== undefined);
  if (o.mcp && given.length) return `--mcp runs X5 alone, and --${given[0]} is for a check it doesn't run`;
  if ((o["trust-answer"] !== undefined || o["pays-without-trust"]) && !o["trust-env"]) return "--trust-answer and --pays-without-trust go with --trust-env";
  if (o["trust-env"] && (o["trust-answer"] === undefined) === !o["pays-without-trust"]) return "--trust-env needs --trust-answer FILE, or --pays-without-trust, and not both";
  if (o["trust-env"] && o["trust-env"] === o["second-address-env"]) return "one variable can't hold two addresses: --second-address-env and --trust-env name different ones";
  if (o["trust-answer"] !== undefined) { try { readFileSync(o["trust-answer"], "utf8"); } catch (e) { return `--trust-answer: ${o["trust-answer"]} cannot be read (${(e as NodeJS.ErrnoException).code ?? "error"})`; } }
  return given.map((k) => variableProblem(o[k], `--${k}`, CLIENT_VARIABLES[k]) ?? (/^X402_/.test(o[k]) ? `--${k} ${o[k]} is refused: the names that begin with X402_ are this run's own. Nothing was started` : null)).find((p) => p !== null) ?? null;
}

/** The names --holds gives, or null when one is none, or stands twice. */
function holdsOf(text: string): (Term | Promised)[] | null {
  const names = text.split(",").map((n) => n.trim());
  return names.every((n) => HELD.includes(n)) && new Set(names).size === names.length ? names as (Term | Promised)[] : null;
}
const timeoutMs = (o: Record<string, string>, d: number) => (o.timeout !== undefined ? Number(o.timeout) * 1000 : d);

function bindingTargets(o: Record<string, string>): BindingTargets | string | null {
  if (!BINDING.some((b) => o[b])) return null;
  if (!!o.cheap !== !!o.expensive) return "--cheap and --expensive go together";
  if (!!o["siwx-cheap"] !== !!o["siwx-expensive"]) return "--siwx-cheap and --siwx-expensive go together";
  if (o.param && !o.param.includes("{id}")) return "--param needs {id} where the parameter goes";
  const paid = o.resource ?? o.expensive, noFree = o.free === undefined ? null : whyNoFreeAddress(o.free, paid);
  if (noFree) return noFree;
  const q = o["by-query"]?.split(",");
  if (q && q.length !== 2) return "--by-query takes two URLs, comma-separated";
  return { cheap: o.cheap, expensive: o.expensive, byMethod: o["by-method"], parameterised: o.param, ...(o.free ? { free: { url: o.free, paid: paid! } } : {}),
    byQuery: q as [string, string] | undefined,
    siwx: o["siwx-cheap"] ? { cheap: o["siwx-cheap"], expensive: o["siwx-expensive"] } : undefined };
}

/** The requests at two prices that the options name, for R12's question about an identifier that comes on another request. */
function twoPrices(o: Record<string, string>): TwoRequests[] {
  const at = (url: string) => ({ url }), q = o["by-query"]?.split(",");
  const body = (f: string) => ({ url: o.resource, method: "POST", body: readFileSync(o[f], "utf8") });
  return [...(o.cheap && o.expensive ? [{ named: "--cheap and --expensive", one: at(o.cheap), other: at(o.expensive) }] : []),
    ...(q?.length === 2 ? [{ named: "--by-query", one: at(q[0]), other: at(q[1]) }] : []),
    ...(o["body-cheap"] && o["body-dear"] ? [{ named: "--body-cheap and --body-dear", one: body("body-cheap"), other: body("body-dear") }] : [])];
}

class RunError extends Error {}

/** XC-447: a command that doesn't exist is named, with the nearest one that does; without a command the whole help is shown. */
function unknownCommand(said: string | undefined): string {
  if (!said || said.startsWith("-")) return USAGE;
  const commands = COMMANDS;
  const distance = (a: string, b: string): number => {
    let row = [...Array(b.length + 1).keys()];
    for (let i = 1; i <= a.length; i++) row = row.reduce<number[]>((out, up, j) => [...out, j === 0 ? i
      : Math.min(up + 1, out[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))], []);
    return row[b.length];
  };
  const word = said.toLowerCase().slice(0, 40), near = commands.map((c) => [distance(word, c), c] as const).sort((x, y) => x[0] - y[0])[0];
  return `x402conf-svm: ${JSON.stringify(said.slice(0, 40))} is no command of this program.` +
    `${near[0] <= Math.max(2, near[1].length / 2) ? ` Did you mean ${near[1]}?` : ""} It has: ${commands.join(", ")}. x402conf-svm --help shows each.`;
}

function parse(argv: string[]): Record<string, string> | number {
  if (argv.includes("--help") || argv.includes("-h")) { console.log(USAGE); return 0; }
  if (argv[0] === "--show-hook") { process.stdout.write(hookText()); return 0; }
  if (argv.includes("--version") || argv.includes("-V")) { console.log(VERSION); return 0; }
  const at = argv[0]?.startsWith("-") ? argv.findIndex((x) => (COMMANDS as readonly string[]).includes(x)) : -1;
  if (at > 0) {   // `x402conf-svm --list-checks resource`: the same words as in Python
    const line = [argv[at], ...argv.slice(at + 1), ...argv.slice(0, at)].map((x) => (/^[\w@%+=:,./-]+$/.test(x) ? x : `'${x.replace(/'/g, `'"'"'`)}'`)).join(" ");
    console.error(`x402conf-svm: an option goes behind the command it belongs to. Write: x402conf-svm ${line}`);
    return 2;
  }
  if (!(COMMANDS as readonly string[]).includes(argv[0]) || APART.includes(argv[0])) { console.error(unknownCommand(argv[0])); return 2; }
  if (argv.includes("--list-checks")) { console.log(listChecks(argv[0])); return 0; }
  const written = addressAlone(argv, FLAGS);
  if (typeof written === "string") { console.error(`x402conf-svm: ${written}\n\n${USAGE}`); return 2; }
  argv = written;
  const o: Record<string, string> = { cmd: argv[0] };
  for (let i = 1; i < argv.length; i += 2) {
    const k = argv[i], v = argv[i + 1];
    if (BOOL.has(k)) { o[k.slice(2)] = "1"; i -= 1; continue; }
    if (!FLAGS.has(k) || v === undefined || v.startsWith("--")) {
      console.error(`x402conf-svm: unknown or incomplete option ${k}\n\n${USAGE}`);
      return 2;
    }
    o[k.slice(2)] = k === "--status-route" && o["status-route"] ? `${o["status-route"]}\n${v}`
      : ["--facilitator-env", "--chain-env", "--offers"].includes(k) && o[k.slice(2)] !== undefined ? o[k.slice(2)] + BETWEEN + v : v;
  }
  const notAll = applyAll(o);   // before every rule about the flags it stands for
  if (notAll) { console.error(`x402conf-svm: ${notAll}`); return 2; }
  const handed = handedProblem(o);
  if (handed) { console.error(`x402conf-svm: ${handed}`); return 2; }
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
    const own = ["cmd", "start", "network", "holds", "returns-response", "mcp", "second-address-env", "trust-env", "trust-answer", "pays-without-trust", "out", "json", "log", "timeout", "fail-on-unsupported", "fail-on-warning", "known-faults"];
    if (!o.start?.trim() || Object.keys(o).some((k) => !own.includes(k))) {
      console.error("x402conf-svm: client takes --start \"<command>\" (and optionally --network, --holds, --returns-response, --second-address-env, --trust-env, --trust-answer, --pays-without-trust, --mcp, --timeout, " +
        `--json, --out, --log, --fail-on-unsupported, --fail-on-warning, --known-faults)\n\n${USAGE}`); return 2;
    }
    if (o.mcp && (o.holds !== undefined || o["returns-response"])) {
      console.error("x402conf-svm: --mcp runs X5 alone, and --holds and --returns-response are for checks it doesn't run"); return 2;
    }
    const named = clientVariables(o);
    if (named) { console.error(`x402conf-svm: ${named}`); return 2; }
    if (o.holds !== undefined && !holdsOf(o.holds)) {
      console.error(`x402conf-svm: --holds takes names out of ${HELD.join(", ")}, each once, with commas between them`); return 2;
    }
    if (o.network !== undefined && !(CLIENT_COMMAND_NETWORKS as readonly string[]).includes(o.network)) {
      console.error(`x402conf-svm: --network of client must be one of ${CLIENT_COMMAND_NETWORKS.join(", ")}`); return 2;
    }
    return o;
  }
  if (o["fail-on-error"] && o.advertised === undefined) {
    console.error(`x402conf-svm: --fail-on-error goes with resource --advertised; every other run ends with 1 when a check failed\n\n${USAGE}`); return 2;
  }
  if (o.advertised !== undefined && o.cmd !== "resource") { console.error(`x402conf-svm: --advertised goes with resource\n\n${USAGE}`); return 2; }
  const more = moreProblem(o);
  if (more) { console.error(`x402conf-svm: ${more}\n\n${USAGE}`); return 2; }
  if (BEHIND.includes(o.cmd) || o.cmd === "a2a" || o.cmd === "discovery") return o;
  if (o.holds !== undefined) { console.error(`x402conf-svm: --holds goes with client\n\n${USAGE}`); return 2; }
  const ofClient = [...Object.keys(CLIENT_VARIABLES), "trust-answer", "pays-without-trust"].find((k) => o[k] !== undefined);
  if (ofClient) { console.error(`x402conf-svm: --${ofClient} goes with client\n\n${USAGE}`); return 2; }
  if (o.mcp) { console.error(`x402conf-svm: --mcp goes with client\n\n${USAGE}`); return 2; }
  if (o["returns-response"]) { console.error(`x402conf-svm: --returns-response goes with client\n\n${USAGE}`); return 2; }
  if (o.full && o.cmd !== "probe") { console.error(`x402conf-svm: --full goes with probe\n\n${USAGE}`); return 2; }
  if (o.full && !o.resource) { console.error(`x402conf-svm: --full needs --resource\n\n${USAGE}`); return 2; }
  if (o["pays-for-a-time"] && (o.cmd !== "probe" || !o.resource)) { console.error(`x402conf-svm: --pays-for-a-time goes with probe --resource\n\n${USAGE}`); return 2; }
  if (o["sign-in-opens-the-path"] && o.cmd !== "probe") { console.error(`x402conf-svm: --sign-in-opens-the-path goes with probe\n\n${USAGE}`); return 2; }
  if (o["one-route"] && (o.cmd !== "probe" || !o.resource || BINDING.some((b) => b !== "free" && o[b]))) {
    console.error(`x402conf-svm: --one-route goes with probe --resource, and not beside the address of a second route\n\n${USAGE}`); return 2;
  }
  if (o["private-goods"] && !(o.cmd === "mcp" ? o.paid : o.cmd === "probe" && o.resource && o.extended)) {
    console.error(`x402conf-svm: --private-goods goes with probe --resource and --extended or --all, and with mcp --paid\n\n${USAGE}`); return 2;
  }
  if (o["effects-taken-back"] && !o["effects-url"]) { console.error(`x402conf-svm: --effects-taken-back goes with --effects-url\n\n${USAGE}`); return 2; }
  const between = o["payments-between"];
  if (between !== undefined) {
    const wrong = o.cmd !== "probe" || !o.resource || !o.extended ? "goes with probe --resource and --extended or --all"
      : !/^[1-9]\d{0,3}$/.test(between) || Number(between) > MOST_BETWEEN ? `takes a whole number from 1 to ${MOST_BETWEEN}`
      : o["pays-for-a-time"] ? "does not go with --pays-for-a-time: there the same payment is served again on purpose"
      : !isLoopback(o.resource) ? `runs on this machine alone, since it sends so many payments: ${o.resource}` : null;
    if (wrong) { console.error(`x402conf-svm: --payments-between ${wrong}\n\n${USAGE}`); return 2; }
  }
  if (o["goods-from"] !== undefined && (o.cmd !== "probe" || !o.resource || !/^[0-9]{1,12}$/.test(o["goods-from"]))) {
    console.error(`x402conf-svm: --goods-from goes with probe --resource and takes a number of bytes, 0 or more\n\n${USAGE}`); return 2;
  }
  if (o["location-is-the-goods"] && (o.cmd !== "probe" || o["redirect-route"] === undefined)) {
    console.error(`x402conf-svm: --location-is-the-goods goes with probe --redirect-route\n\n${USAGE}`); return 2;
  }
  if (o["refuses-payer"] && (o.cmd !== "probe" || !o.resource)) { console.error(`x402conf-svm: --refuses-payer goes with probe --resource\n\n${USAGE}`); return 2; }
  if (o.browser && (o.cmd !== "probe" || !o.resource)) {
    console.error(`x402conf-svm: --browser goes with probe --resource\n\n${USAGE}`); return 2;
  }
  if (o.cmd === "probe" && (o["min-interval"] || o["max-requests"])) {
    console.error("x402conf-svm: --min-interval and --max-requests go with resource, live or mcp (probe runs on loopback)");
    return 2;
  }
  const badHook = (o["facilitator-is"] ?? o["let-out"]) !== undefined && o.cmd !== "probe" ? "--facilitator-is goes with probe" : wrongHook(o);
  if (badHook) { console.error(`x402conf-svm: ${badHook}\n\n${USAGE}`); return 2; }
  if (o.cmd !== "mcp" && (o.tool || o.arguments || o["arguments-nothing"] || o["no-initialize"])) {
    console.error(`x402conf-svm: --tool, --arguments, --arguments-nothing and --no-initialize go with mcp\n\n${USAGE}`); return 2;
  }
  if (o.cmd === "mcp") {
    if (!o.url || !o.tool || o.share || o.resource || (!o.paid && !o.pays && (o.start || o.port)) || o.network || o.crash || o.retry || o.full ||
        o["crash-kill"] || o["crash-restart"] || BINDING.some((b) => o[b])) {
      console.error("x402conf-svm: mcp takes --url and --tool (and optionally --arguments, --no-initialize, " +
        `--min-interval, --max-requests, --operator-permission, --out)\n\n${USAGE}`);
      return 2;
    }
    if (o.pays) {
      const problem = walletProblem(o);
      if (problem) { console.error(`x402conf-svm: ${problem}`); return 2; }
      return o;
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
    if (o["arguments-nothing"] !== undefined) {
      let n: unknown = null;
      try { n = JSON.parse(o["arguments-nothing"]); } catch { n = null; }
      if (!o.paid || !n || typeof n !== "object" || Array.isArray(n)) { console.error("x402conf-svm: --arguments-nothing takes a JSON object, and goes with --paid"); return 2; }
    }
    return o;
  }
  const nonGet = (o.method ?? "GET").toUpperCase() !== "GET";
  if (o.advertised !== undefined) {   // the list alone: any other target, or option of the one-address run, is refused
    const goes = [...COMMON, "advertised", "fail-on-error", "min-interval", "max-requests", "log"];
    const first = ["url", "method", "body", "share"];   // the order in which the Python command names them
    const other = [...first.filter((k) => o[k] !== undefined), ...Object.keys(o).filter((k) => !first.includes(k))]
      .filter((k) => !goes.includes(k) && !(k === "method" && !nonGet)).map((k) => `--${k}`);
    if (!other.length) return o;
    console.error(`x402conf-svm resource: --advertised runs the list alone and does not go with ${other.join(", ")}; nothing was sent`); return 2;
  }
  if (o["operator-permission"] !== undefined && o.cmd !== "live" && o.cmd !== "probe" && !(o.cmd === "resource" && nonGet)) {
    console.error(`x402conf-svm: --operator-permission goes with live, probe, mcp, or resource with --method\n\n${USAGE}`); return 2;
  }
  // XC-145: a route paid on POST only. --method and --body go with resource, and since XC-434 with probe --resource; a body needs a
  // method other than GET.
  const asked = o.method !== undefined || o.body !== undefined;
  if (asked && o.cmd !== "resource" && !(o.cmd === "probe" && o.resource)) {
    console.error(`x402conf-svm: --method and --body go with resource, or with probe --resource\n\n${USAGE}`); return 2;
  }
  if (o.cmd === "probe" && ["HEAD", "OPTIONS"].includes((o.method ?? "").toUpperCase())) {
    console.error(`x402conf-svm: probe pays the route, so --method takes the method it is paid on, e.g. POST\n\n${USAGE}`); return 2;
  }
  if (o.method !== undefined && !/^[A-Za-z]+$/.test(o.method)) {
    console.error(`x402conf-svm: --method takes an HTTP method, e.g. POST\n\n${USAGE}`); return 2;
  }
  if (o.body !== undefined && ["GET", "HEAD"].includes((o.method ?? "GET").toUpperCase())) {
    console.error(`x402conf-svm: --body needs --method POST (or another method that takes a body)\n\n${USAGE}`); return 2;
  }
  // The owner rule: live requests to third parties are GET only. Another method goes to a host off loopback only with
  // the operator's written permission, as R16a's HEAD does (XC-145).
  const route = o.cmd === "probe" ? o.resource : o.url;
  if (nonGet && route && !isLoopback(route) && !(o["operator-permission"] ?? "").trim()) {
    console.error(`x402conf-svm: --method ${o.method!.toUpperCase()} off loopback needs --operator-permission REF (the ` +
      `operator's written permission for requests other than GET): ${route}`); return 2;
  }
  if (o.cmd === "resource" || o.cmd === "live") {
    if (o.cmd === "live" && o.share) { console.error(`x402conf-svm: live takes no --share\n\n${USAGE}`); return 2; }
    if (o.start !== undefined && (!o.start.trim() || !URL.canParse(o.url ?? "") || !isLoopback(o.url))) {
      console.error(`x402conf-svm: ${NOT_HERE}`);
      return 2;
    }
    if (!o.url || o.resource || o.port || o.network || o.crash || o.full || o["crash-kill"] || o["crash-restart"] ||
        BINDING.some((b) => o[b])) {
      console.error(`x402conf-svm: ${o.cmd} takes --url (and optionally --start, --min-interval, --max-requests, --out` +
        `${o.cmd === "resource" ? ", --share" : ""})\n\n${USAGE}`);
      return 2;
    }
    return o;
  }
  if (o.url) { console.error(`x402conf-svm: probe takes --resource, not --url\n\n${USAGE}`); return 2; }
  const unread = typeof routeRequest(o) === "string" ? routeRequest(o) : null;
  if (unread) { console.error(`x402conf-svm: ${unread}`); return 2; }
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

/** Why `mcp --pays` can't run as given, or null (XC-552). */
function walletProblem(o: Record<string, string>): string | null {
  if (o.paid) return "--pays and --paid are two questions: --paid pays your tool, and --pays has your wallet's tool pay. Give one";
  if (o.url !== STDIO && !(URL.canParse(o.url) && isLoopback(o.url))) return `--pays runs on loopback alone, or takes --url stdio: ${o.url}`;
  if (o.log !== undefined || o["arguments-nothing"] !== undefined) return `--${o.log !== undefined ? "log" : "arguments-nothing"} does not go with --pays`;
  let a: unknown = null;
  try { a = JSON.parse(o.arguments ?? "{}"); } catch { /* said below */ }
  if (!a || typeof a !== "object" || Array.isArray(a) || !JSON.stringify(a).includes(SELLER)) return `--pays needs ${SELLER} in --arguments, a JSON object, where the address goes that your tool shall pay`;
  if (o["credential-env"] !== undefined && !credentialOf(process.env[o["credential-env"]] ?? "")) return `--credential-env: ${o["credential-env"].slice(0, 60)} holds no header line, e.g. "Authorization: Bearer ..."`;
  return null;
}

/** The commands that put a server of the caller's behind a double (XC-393). */
const BEHIND = ["upto", "batch", "siwx"];
/** What resource, live and mcp use. Whatever else they take without refusing it is told, never passed over in silence. */
const USED: Record<string, readonly string[]> = {
  resource: ["url", "advertised", "fail-on-error", "method", "body", "share", "min-interval", "max-requests", "log", "start", "facilitator-env", "offers"],
  live: ["url", "min-interval", "max-requests", "log", "start", "facilitator-env", "offers"],
  mcp: ["url", "tool", "arguments", "arguments-nothing", "no-initialize", "paid", "pays", "credential-env", "start", "port", "facilitator-env", "min-interval", "max-requests", "log"],
};
const WHERE: Record<string, string> = { retry: "it goes with probe", method: "every request of mcp is a POST of its own", body: "every request of mcp has a body of its own" };
function sayIdle(o: Record<string, string>): void {
  const used = USED[o.cmd];
  for (const k of used ? Object.keys(o).filter((x) => !COMMON.includes(x) && !used.includes(x)) : []) {
    console.error(`x402conf-svm: --${k} does nothing with ${o.cmd}: ${WHERE[k] ?? "this command doesn't use it"}. The run goes on without it`);
  }
}
const COMMON = ["cmd", "json", "out", "timeout", "fail-on-unsupported", "fail-on-warning", "operator-permission", "known-faults"];
const TAKES: Record<string, string[]> = {
  upto: ["resource", "error-route", "throws-route", "start", "port", "network"], batch: ["resource", "start", "port", "network", "redeem"],
  siwx: ["resource", "start", "port"], a2a: ["agent", "url"], discovery: ["url"] };

function moreProblem(o: Record<string, string>): string | null {
  const own = TAKES[o.cmd];
  if (own) {
    const other = Object.keys(o).find((k) => !COMMON.includes(k) && !own.includes(k));
    if (other) return `${o.cmd} takes no --${other}`;
    for (const k of own.filter((f) => ["resource", "agent", "url"].includes(f))) {
      if (!o[k] || !URL.canParse(o[k])) return `${o.cmd} needs --${k} <url>`;
    }
    for (const k of ["error-route", "throws-route"].filter((f) => o[f] !== undefined)) {
      if (!URL.canParse(o[k]) || !/^https?:$/.test(new URL(o[k]).protocol)) return `--${k} takes an http or https URL`;
      if (!isLoopback(o[k]) && !(o["operator-permission"] ?? "").trim()) return `--${k} off loopback needs --operator-permission REF (the operator's written permission): ${o[k]}`;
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
  if (o.pays && o.cmd !== "mcp") return "--pays goes with mcp";
  if (o["credential-env"] !== undefined && !o.pays) return "--credential-env goes with mcp --pays";
  if (o.paid && !o.pays && !isLoopback(o.url ?? "")) return `--paid runs on loopback alone: ${o.url}`;
  if (o.cmd !== "probe" && PROBE_FLAGS.some((f) => o[f] !== undefined)) return `--${PROBE_FLAGS.find((f) => o[f] !== undefined)} goes with probe`;
  return o.cmd === "probe" ? routeProblem(o) : null;
}

/** Why --facilitator-env or --offers can't be used as given, or null (XC-463). */
function handedProblem(o: Record<string, string>): string | null {
  if (o["facilitator-env"] !== undefined && !["probe", "live", "resource", "mcp"].includes(o.cmd)) return "--facilitator-env goes with probe, live, resource and mcp";
  if (o.offers !== undefined && !["probe", "live", "resource"].includes(o.cmd)) return "--offers goes with probe, live and resource";
  if (o["facilitator-env"] !== undefined && !o.start && !o["crash-restart"]) return "--facilitator-env goes with --start: it names a variable of the command that this run starts";
  if (o.offers !== undefined && o.cmd !== "probe" && !o.start) return `--offers goes with --start in ${o.cmd}: it names a network to the stand-in that --start brings`;
  const nodes = each(o["chain-env"]), services = [FACILITATOR_VARIABLE, ...each(o["facilitator-env"])];
  if (o.cmd === "probe" && nodes.length && !o.start) return "--chain-env goes with --start: it names a variable of the command that this run starts";
  if (o.cmd === "probe" && nodes.some((n) => services.includes(n))) return "one variable can't hold both the payment service's address and the node's: --chain-env and --facilitator-env name different ones";
  return nodes.map((n) => variableProblem(n, "--chain-env", "your server reads its node's address from")).find((p) => p !== null) ?? each(o["facilitator-env"]).map((n) => variableProblem(n)).find((p) => p !== null) ?? each(o.offers).map(networkProblem).find((p) => p !== null) ?? null;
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

let waiting: ((by: typeof fetch) => typeof fetch) | undefined;   // --log: the questions whether the server is up have their lines too
async function answers(url: string, ms: number, rr: RouteRequest = {}): Promise<boolean> {
  try { await (waiting?.(fetch) ?? fetch)(url, { ...(rr.method ? routeInit(rr) : {}), signal: AbortSignal.timeout(ms) }); return true; } catch { return false; }
}

/** How `probe` asks the route of --resource: the method and the body of --method and --body FILE, or {} without them, which is GET as
 *  ever (XC-434). A string says why the file can't be used; the parser says it before anything is started or sent. */
function routeRequest(o: Record<string, string>): RouteRequest | string {
  if (o.method === undefined && o.body === undefined) return {};
  const method = (o.method ?? "GET").toUpperCase();
  if (o.body === undefined) return { method };
  let body: string;
  try { body = readFileSync(o.body, "utf8"); } catch (e) { return `--body ${o.body} could not be read: ${e instanceof Error ? e.message : String(e)}`; }
  try { JSON.parse(body); } catch { return `--body ${o.body} holds no JSON: the probe sends it as application/json`; }
  return { method, body };
}

function via(): Via {
  const v = process.env.X402CONF_VIA as Via | undefined;
  return v && VIAS.includes(v) ? v : "cli-ts";
}

/** The options that change what is graded, as they were given; a file's content is not repeated. */
const GRADING = ["all", "network", "method", "timeout", "max-requests", "retry", "full", "browser", "crash", "no-initialize", "tool", "paid", "pays", "pays-for-a-time", "one-route", "private-goods", "sign-in-opens-the-path", "payments-between", "effects-taken-back", "location-is-the-goods", "goods-from", "refuses-payer",
  "returns-response", "mcp", "second-address-env", "trust-env", "pays-without-trust",
  ...PROBE_FLAGS.filter((f) => !f.startsWith("body-") && f !== "chain-env"), ...BINDING];
const given = (o: Record<string, string>): Record<string, unknown> => ({
  ...Object.fromEntries(GRADING.filter((k) => o[k] !== undefined).map((k) => [k.replaceAll("-", "_"), BOOL.has(`--${k}`) ? true : o[k]])),
  ...(o["facilitator-env"] !== undefined ? { facilitator_env: each(o["facilitator-env"]) } : {}), ...(o.offers !== undefined ? { offers: each(o.offers) } : {}),
  ...(o["chain-env"] !== undefined ? { chain_env: each(o["chain-env"]) } : {}),
  ...(o["facilitator-is"] !== undefined ? { facilitator_is: true } : {}), ...(o["let-out"] !== undefined ? { let_out: true } : {}),   // that they were given, and no address
  ...(o["trust-answer"] !== undefined ? { trust_answer: true } : {}),
  ...(o.start || o["crash-kill"] ? { started: true } : {}), ...(o.body !== undefined ? { body: true } : {}), ...(o.arguments !== undefined ? { arguments: true } : {}), ...(o["credential-env"] !== undefined ? { credential: true } : {}), ...(o["operator-permission"] ? { operator_permission: true } : {}) });

// Writes --out, and with --share the anonymised case; prints the JSON, then the funnel footer on stderr.
function finish(o: Record<string, string>, kind: Kind, target: string, results: Result[] | ReturnType<typeof makeReport>["results"],
    doc: Record<string, unknown>, facts: RunFacts = {}): void {
  const report = makeReport(kind, target, results, via(), doc.error as string | undefined,
    { ...facts, options: { ...given(o), ...(facts.options ?? {}) } });
  // XC-447: what corpus/report.schema.json asks of every report, and the words a program reads first
  if (facts.asked) results = withLines(results as Result[], facts.asked) as typeof results;   // XC-474: a failed check names its lines of the log
  if (facts.asked && Array.isArray(doc.results)) doc.results = withLines(doc.results, facts.asked);
  doc.results ??= report.results;   // `resource` names them checks, and that stays beside it
  if (Array.isArray(doc.results) && doc.results.length === report.results.length) {
    doc.results = doc.results.map((r, i) => ({ severity: report.results[i].severity, ...r, ...(({ id, fix, known_fault }) => ({ ...(id ? { id } : {}), ...(fix ? { fix } : {}),
      ...(known_fault ? { known_fault } : {}) }))(report.results[i]) }));
  }
  Object.assign(doc, { schema: report.schema, version: report.version, target: report.target, via: report.via, kind, verdict: report.verdict,
    complete: report.complete, not_tested: doc.not_tested ?? report.not_tested, exit_code_note: doc.exit_code_note ?? report.exit_code_note,
    // evidence stays the name of the results format in these documents, so the object of XC-387 stands here (XC-385's rule)
    provenance: { ...report.provenance, run: report.evidence }, summary: report.summary, links: report.links, known_faults: report.known_faults,
    ...(doc.buyer_facts ?? report.buyer_facts ? { buyer_facts: doc.buyer_facts ?? report.buyer_facts } : {}) });
  // XC-483: the warnings are the first thing in the written report, above everything a reader would have to look through
  const text = JSON.stringify(report.warnings ? { warnings: report.warnings, ...doc } : doc, null, 1);
  if (o.out) writeFileSync(o.out, text + "\n");
  console.log(text);
  for (const r of results) if (r.check.startsWith("P1 ")) for (const k of ["hint", "other_command"]) {   // XC-462
    const told = (r.detail as Record<string, unknown> | null)?.[k];
    if (typeof told === "string") console.error(`x402conf-svm: ${told}`);
  }
  if (o.share) {
    const c = anonymise(report);
    const path = o.out ? o.out.replace(/(\.json)?$/, ".case.json") : "x402-conformance-case.json";
    writeFileSync(path, JSON.stringify(c, null, 1) + "\n");
    const link = shareUrl(c);
    console.error(link ? `x402conf-svm: anonymised case written to ${path}. Review it, then submit it here (nothing was sent):\n${link}`
      : `x402conf-svm: nothing failed, so there is no case to share (${path} records the passing run).`);
  }
  const footer = funnelFooter(report, kind === "client" ? undefined : doc.subject);
  console.error(o.all ? withoutTheList(footer, report.not_tested) : footer);
}

/** Says on stderr, and in the report, that a stand-in was asked about a network the suite never pays on, a main one above all, and refused; says nothing when it was not. */
function tellRefused(doc: Record<string, unknown>, double: { refusedCalls: RefusedCall[] }): void {
  const n = refusedNote(double.refusedCalls);
  if (!n) return;
  doc.refused_network_calls = n;
  console.error(`x402conf-svm: the server asked the suite's stand-in ${n.verify} time(s) to /verify and ${n.settle} time(s) to /settle a payment `
    + `for a network the suite never pays on (${n.networks.join(", ")}). Each was refused: the suite pays on a few test networks of its own list alone.`);
}

/** --start of live and resource: the shop and the stand-in, or null without the option. */
const startOf = async (o: Record<string, string>): Promise<StartedShop | null> => (!o.start ? null
  : startShop({ command: o.start, url: o.url, names: each(o["facilitator-env"]), offers: each(o.offers) }));
/** Puts what the stand-in was asked into the report, and says it when it was more than what it supports. */
function tellStandIn(doc: Record<string, unknown>, standIn: StandIn | undefined): void {
  if (!standIn) return;
  doc.stand_in = standIn;
  if (standIn.note) console.error(`x402conf-svm: ${standIn.note}`);
}
/** The report of a run that --start could not bring to its first question, or whose server ended by itself: nothing was graded (exit 2). */
function notStarted(o: Record<string, string>, why: string, standIn?: StandIn): number {
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, run_at: new Date().toISOString(), target: o.url, error: why, checks: [] };
  tellStandIn(doc, standIn);
  finish(o, "resource-402", o.url, [], doc);
  console.error(`x402conf-svm: ${why}`);
  return 2;
}

type Logged = PacedFetch & { facts: () => Promise<RunFacts>; /** The same log without the pace, for the paid calls on loopback (XC-470). */ atOnce?: typeof fetch };
function pacedFetch(o: Record<string, string>): Logged {
  const log = o.log ? requestLog() : undefined;
  const f = createPacedFetch({ fetch: log?.fetch, minIntervalMs: o["min-interval"] !== undefined ? Number(o["min-interval"]) * 1000
    : DEFAULT_MIN_INTERVAL_MS, maxRequests: o["max-requests"] ? Number(o["max-requests"]) : undefined });
  return Object.assign(f, { atOnce: log?.fetch, facts: async () => (log ? { log: await log.write(o.log, VERSION) } : {}) });
}

const pacing = (o: Record<string, string>, f: PacedFetch) => ({
  min_interval_s: o["min-interval"] !== undefined ? Number(o["min-interval"]) : DEFAULT_MIN_INTERVAL_MS / 1000,
  max_requests: o["max-requests"] ? Number(o["max-requests"]) : null, sent: f.requests.length, requests: f.requests });

/** resource --advertised FILE (P17): the whole list is read and accepted before the first request. The exit code is the Python
 * command's, and like there the count stands last on stderr. */
async function advertisedMain(o: Record<string, string>): Promise<number> {
  let list: AD.List, sent: Map<number, Buffer>;
  try {
    list = AD.read(AD.listed(o.advertised));
    sent = AD.bodies(list.rows, dirname(resolve(o.advertised)));
  } catch (e) {
    if (!(e instanceof AD.ListRefused)) throw e;
    console.error(`x402conf-svm resource: --advertised ${o.advertised}: ${e.message}; nothing was sent`); return 2;
  }
  const f = pacedFetch(o);
  const check = await AD.run(list.rows, { sent, fetch: f, via: via(), timeoutMs: timeoutMs(o, 15_000), operatorPermission: o["operator-permission"] });
  const target = list.origins[0], report = makeReport("resource-402", target, [check], via());
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, run_at: report.run_at, target, origins: list.origins,
    mode: "resource-advertised", checks: report.results, pacing: pacing(o, f), exit_code_note: "x402conf-svm resource --advertised ends with 0 on a "
      + "failed check unless --fail-on-error is given; read `verdict`, not the exit code alone" };
  finish(o, "resource-402", target, report.results, doc, { ...await f.facts(), options: { advertised: list.rows.length } });
  const code = exitWith(o, [check], !!o["fail-on-error"] && !check.pass);   // a run that the cap cut short has graded a row
  for (const line of AD.linesOf(check.detail)) console.error(line);
  return code;
}

async function resourceMain(o: Record<string, string>): Promise<number> {
  if (o.advertised !== undefined) return advertisedMain(o);
  const f = pacedFetch(o);
  const method = (o.method ?? "GET").toUpperCase();
  let body: string | undefined;
  if (o.body !== undefined) {
    try { body = readFileSync(o.body, "utf8"); } catch (e) {
      console.error(`x402conf-svm: --body ${o.body} could not be read: ${e instanceof Error ? e.message : String(e)}`); return 2;
    }
  }
  const shop = await startOf(o);
  let report: Awaited<ReturnType<typeof checkPaymentRequired>>, standIn: StandIn | undefined;
  try {
    report = await checkPaymentRequired(o.url, { via: via(), fetch: f, method, body, operatorPermission: o["operator-permission"],
      timeoutMs: timeoutMs(o, 15_000) });
  } finally { standIn = await shop?.end(); }
  const lost = shop?.lost();
  if (lost) return notStarted(o, lost, standIn);
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, run_at: report.run_at, target: o.url,
    // A non-GET run is "resource-unpaid", the mode the matrix tools already read beside "resource-GET-only".
    mode: method === "GET" ? "resource-GET-only" : "resource-unpaid", checks: report.results, buyer_facts: report.buyer_facts, pacing: pacing(o, f),
    ...(method !== "GET" ? { method, operator_permission: o["operator-permission"] ?? null } : {}) };
  tellStandIn(doc, standIn);
  finish(o, "resource-402", o.url, report.results, doc, await f.facts());
  // A warning fails no run, P6 and P7 too: until 2.1.0 this command ended with 1 on those two while its report said verdict: pass.
  const failed = report.results.some((r) => !r.pass && r.status !== "unsupported" && r.status !== "not_applicable" && r.severity !== "warning");
  return exitWith(o, report.results as any, failed);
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
  const shop = await startOf(o);
  let standIn: StandIn | undefined;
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
    const other = answer && liveHint(answer.status), p1 = results[0]?.detail as { other_command?: string } | undefined;
    if (other && p1) p1.other_command ??= other;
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
  } finally { standIn = await shop?.end(); }
  const lost = shop?.lost();
  if (lost) return notStarted(o, lost, standIn);
  tellStandIn(doc, standIn);
  doc.checks = results.map(label);
  doc.pacing = pacing(o, f);
  if (skipped.length) doc.skipped = skipped;
  finish(o, "resource-402", o.url, results, doc, await f.facts());
  return exitWith(o, results,
    results.some((r) => !r.pass && r.status === "fail" && (r as any).severity !== "warning"));
}

/** mcp: one unpaid tools/call (after initialize unless --no-initialize), paced and logged; X1, then P3-P5 and P7 on
 * the PaymentRequired in the tool result. Without --paid it never pays or signs, and the report's mode is "mcp-unpaid". With
 * --paid, on loopback alone, X2 pays the tool through the suite's own double with test payments: the mode is "mcp-paid". */
async function mcpMain(o: Record<string, string>): Promise<number> {
  const f = pacedFetch(o);
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    run_at: new Date().toISOString(), target: o.url, mcp_tool: o.tool, mode: o.paid ? "mcp-paid" : "mcp-unpaid",
    ...(o["operator-permission"] ? { operator_permission: o["operator-permission"] } : {}) };
  let results: Result[] = [];
  const skipped: string[] = [];
  try {
    const target = { url: o.url, tool: o.tool, arguments: JSON.parse(o.arguments ?? "{}") };
    // a paid run waits as long as X2 does by itself: longer than our own paid tool waits for its payment service
    const how = { initialize: !o["no-initialize"], via: via(), timeoutMs: timeoutMs(o, o.paid ? X2_WAIT_MS : 15_000) };
    const unpaid = () => checkMcpSeller(target, { ...how, fetch: f as typeof fetch, operatorPermission: o["operator-permission"] });
    const pays = { ...how, ...(f.atOnce ? { fetch: f.atOnce } : {}) };   // with --log the paid calls stand in it as every other request does
    // X2 pays through the double, so --paid runs on loopback alone (XC-393)
    results = !o.paid ? await unpaid()
      : await behindDouble(o, doc, o.url, startDouble, async (d) => [...await unpaid(), ...await probeMcpTransport(target, d, pays), ...await probeMcpOwnTerms(target, d, pays),
        ...(o["private-goods"] ? await probeMcpAfterSale(target, d, pays) : []),
        ...(o["arguments-nothing"] === undefined ? [] : await probeEmptyAnswer(target, JSON.parse(o["arguments-nothing"]), d, pays))]);
  } catch (e) {
    if (e instanceof RunError) doc.error = e.message;
    else if (e instanceof RequestBudgetExceeded) skipped.push(e.message);
    else throw e;
  }
  doc.checks = results.map(label);
  doc.pacing = pacing(o, f);
  if (skipped.length) doc.skipped = skipped;
  if (!doc.error) doc.not_tested = notTestedOfATool(results, !!o.paid);
  finish(o, "mcp-tool", o.url, results, doc, await f.facts());
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitWith(o, results,
    results.some((r) => !r.pass && r.status === "fail" && (r as any).severity !== "warning"));
}

/** mcp --pays: X6 on the server of a wallet, which is started when --start names it. The mode is "mcp-wallet". */
async function walletMain(o: Record<string, string>): Promise<number> {
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    run_at: new Date().toISOString(), target: o.url, mcp_tool: o.tool, mode: "mcp-wallet" };
  const ask = () => probeWalletTool({ url: o.url, tool: o.tool, arguments: JSON.parse(o.arguments) }, { initialize: !o["no-initialize"], via: via(), timeoutMs: timeoutMs(o, 15_000),
    ...(o["credential-env"] !== undefined ? { credential: process.env[o["credential-env"]] } : {}) });
  let results: Result[] = [];
  try {
    results = o.start && o.url !== STDIO ? await behindDouble({ ...o, port: o.port ?? "0" }, doc, o.url, startDouble, ask) : await ask();
  } catch (e) {
    if (!(e instanceof RunError)) throw e;
    doc.error = e.message;
  }
  doc.checks = results.map(label);
  if (!doc.error) doc.not_tested = [...ungraded("mcp-tool", results), ...NOT_TESTED_OF_A_WALLET];
  finish(o, "mcp-tool", o.url, results, doc);
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitWith(o, results, counts(results));
}

/** One line per check, a fix link under each failure. */
export function table(results: Labelled[]): string {
  const lines = results.map((r) => `  ${r.pass ? "pass" : r.status === "unsupported" ? "n/a " : "FAIL"}  ${r.check}` +
    (r.pass ? "" : `\n        fix: ${r.fix}`));
  const failed = results.filter((r) => !r.pass).length;
  return lines.join("\n") + `\n\n${results.length - failed}/${results.length} checks pass`;
}

/** What is said beside "it exited": a server that had asked its payment service first may offer a network the stand-in can't know. */
const stopped = (asked: number): string => asked > 0 ? `. ${UNLISTED_HINT}` : "";

/** Runs `grade` with a double on loopback and, with --start, the caller's server behind it, once it answers. */
async function behindDouble<D extends { url: string; refusedCalls: RefusedCall[]; supportedAsked?: number; calls?: unknown[]; close(): Promise<void> }>(o: Record<string, string>, doc: Record<string, unknown>, target: string,
    startIt: (port: number) => Promise<D>, grade: (double: D, env: NodeJS.ProcessEnv) => Promise<Result[]>): Promise<Result[]> {
  if (o.start && await answers(target, 1500)) {
    throw new RunError(`something is already answering at ${target} before --start ran. Stop it or use a free port.`);
  }
  const double = await startIt(Number(o.port ?? "4402"))
    .catch((e) => { throw new RunError(`the double failed to start: ${e instanceof Error ? e.message : e}`); });
  const env = handedEnv(double.url, each(o["facilitator-env"]));
  const server = o.start ? new SpawnedServer(o.start, env, "marked") : null, done = untilDone(() => server?.killNow());
  try {
    server?.start();
    let up = false;
    for (let i = 0; i < 60 && !up && !server?.unexpectedExit; i++) {
      up = await answers(target, 2000);
      if (!up) await new Promise((ok) => setTimeout(ok, 1000));
    }
    if (server?.unexpectedExit) throw new RunError(`${server.unexpectedExit} before it answered at ${target}${stopped(double.supportedAsked ?? double.calls?.length ?? 0)}`);
    if (!up) throw new RunError(`no answer from ${target} within 60 s`);
    const results = await grade(double, env);
    if (server?.unexpectedExit) throw new RunError(`${server.unexpectedExit} during the run; the results are not trustworthy`);
    return results;
  } finally {
    await server?.end();
    done();
    tellRefused(doc, double);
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
    if (o.cmd === "upto") results = await behindDouble(o, doc, target, startSchemeDouble, async (d) => [...await probeUpto(target, d, opts),
      ...await probeEscrow({ paid: target, error: o["error-route"], throws: o["throws-route"] }, d, opts)]);
    else if (o.cmd === "siwx") results = await behindDouble(o, doc, target, startDouble, (d) => probeSiwx(target, d, opts));
    else if (o.cmd === "a2a") results = await checkA2aMirrorsHttp({ a2aUrl: o.agent, httpUrl: o.url }, opts);
    else if (o.cmd === "discovery") results = await checkDiscovery(o.url, opts);
    else {
      let broken: unknown = null;   // a --redeem that says nothing usable is not the server's fault: the run ends with its reason
      results = await behindDouble(o, doc, target, startSchemeDouble, (d, env) => probeBatch(target, d, { ...opts,
        redeem: o.redeem ? () => redeemWith(o.redeem, env, timeoutMs(o, 60_000))().catch((e) => { broken ??= e; throw e; }) : undefined }));
      if (broken) throw new RunError(broken instanceof Error ? broken.message : String(broken));
      if (!o.redeem) {
        skipped = ["B2", "B3", "B4"].map((id) => ({ id, needs: NEEDS[id] }));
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
  return exitWith(o, results, counts(results));
}

async function clientMain(o: Record<string, string>): Promise<number> {
  const network = o.network ?? CLIENT_COMMAND_NETWORKS[0];
  const doc: Record<string, unknown> = { tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: provenance(VERSION),
    versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: new Date().toISOString(), network };
  let results: Labelled[] = [];
  const log = o.log ? requestLog() : undefined;
  noteRequests(log?.note);
  const end = log ? noteArrivals() : undefined;
  try {
    results = (await runClientCommand(o.start, { network, holds: holdsOf(o.holds ?? "") ?? [], returnsResponse: !!o["returns-response"], mcp: !!o.mcp, secondAddressEnv: o["second-address-env"],
      ...(o["trust-env"] ? { trust: { env: o["trust-env"], paysWithout: !!o["pays-without-trust"], ...(o["trust-answer"] !== undefined ? { goodAnswer: readFileSync(o["trust-answer"], "utf8") } : {}) } } : {}), timeoutMs: timeoutMs(o, 30_000) }))
      .map(label);
  } catch (e) {
    doc.error = e instanceof ClientCommandError ? e.message : `the run crashed: ${e instanceof Error ? e.message : String(e)}`;
  }
  end?.(); noteRequests(undefined); requestsOf();
  doc.results = results;
  if (!o.mcp) {
    const left = Object.entries(CLIENT_CHECKS_BY_OPTION).filter(([, option]) => o[option] === undefined).map(([id]) => ({ id, needs: NEEDS[id] }));
    if (left.length) doc.skipped = left;
  }
  doc.subject = "client";   // as it was; `kind` says it too since 2.2.0
  finish(o, "client", "the client that --start runs", results, doc, log ? { log: await log.write(o.log, VERSION), asked: log.asked } : {});
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  return exitWith(o, results, counts(results));
}

async function demo(argv: string[]): Promise<number> {
  const o: Record<string, string> = {};
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (["--json", "--list-checks", "--fail-on-unsupported", "--fail-on-warning"].includes(argv[i])) { o[k.slice(2)] = "1"; continue; }
    if (!["--fault", "--out", "--timeout", "--known-faults"].includes(argv[i]) || argv[i + 1] === undefined || argv[i + 1].startsWith("--")) {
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
  await useKnownFaults(o["known-faults"], userAgent(via()));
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
  results = results.map((r) => {
    const beside = besideLine(r.check, r.status, VERSION);
    return beside.length ? { ...r, known_fault: beside } : r;
  });
  // XC-465: the document is a report as every other command's is, and what it held stays beside it
  const { warnings, evidence, provenance: made, results: rows, ...report } = makeReport("self-test", `demo://bundled-mock${o.fault ? `?fault=${o.fault}` : ""}`, results, via());
  const first = warnings ? { warnings } : {};
  const said = results.map((r, i) => ({ severity: rows[i].severity, ...r, ...(rows[i].id ? { id: rows[i].id } : {}) }));
  if (o.out) {
    writeFileSync(o.out, JSON.stringify({ ...first, ...report, tool: `x402-conformance-svm ${VERSION}`, evidence: EVIDENCE_FORMAT, provenance: { ...made, run: evidence },
      versions: { "x402-conformance-svm": VERSION, node: process.versions.node }, run_at: report.run_at,
      resource: "demo://bundled-mock" + (o.fault ? `?fault=${o.fault}` : ""), demo: true, seconds: Number(secs),
      results: said }, null, 1) + "\n");
  }
  if (o.json) {
    console.log(JSON.stringify({ ...first, ...report, tool: `x402-conformance-svm ${VERSION}`, evidence, provenance: made, demo: true, seconds: Number(secs), results: said }, null, 1));
    return exitWith(o, results, results.some((r) => !r.pass && r.status !== "unsupported"));
  }
  console.log(`x402conf-svm ${VERSION} demo: a bundled mock resource server${o.fault ? ` (fault: ${o.fault})` : ""} ` +
    "behind a facilitator double on loopback. No wallet, no chain.\n");
  console.log(table(results) + ` in ${secs} s\n`);
  console.log([...faultLines(results), ...closingFaults(report.known_faults)].join("\n") + "\n");
  console.log("Next, point it at your own server (it gets X402_FACILITATOR_URL and must use it):\n" +
    "  npx x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start \"node server.js\"");
  return exitWith(o, results, results.some((r) => !r.pass && r.status !== "unsupported"));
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

/** compare OLD NEW (XC-474): two files are read, and nothing is sent. */
function compareMain(argv: string[]): number {
  if (argv.includes("--help") || argv.includes("-h")) { console.log(USAGE); return 0; }
  if (argv.includes("--list-checks")) {
    console.log(JSON.stringify({ command: "compare", checks: [], note: "compare reads two reports; it runs no check" }, null, 1));
    return 0;
  }
  const files = argv.filter((a) => a !== "--json");
  if (files.length !== 2 || files.some((a) => a.startsWith("--"))) {
    console.error(`x402conf-svm: compare takes two reports, OLD and NEW, and --json\n\n${USAGE}`); return 2;
  }
  const said = compareFiles(files[0], files[1], argv.includes("--json"));
  process.stdout.write(said.out); process.stderr.write(said.err);
  return said.code;
}

async function main(): Promise<number> {
  if (process.argv[2] === "compare") return compareMain(process.argv.slice(3));
  if (process.argv[2] === "demo") return demo(process.argv.slice(3));
  if (process.argv[2] === "ci-file") return ciFileMain(process.argv.slice(3));
  const o = parse(process.argv.slice(2));
  if (typeof o === "number") return o;
  sayIdle(o);
  await useKnownFaults(o["known-faults"], userAgent(via()));   // XC-479: read once, before the run, and only when it is asked for
  if (o.cmd === "resource" || o.cmd === "live") {
    return (o.cmd === "live" ? liveMain(o) : resourceMain(o)).catch((e) => { if (e instanceof StartError) return notStarted(o, e.message, e.standIn); throw e; });
  }
  if (o.cmd === "mcp") return o.pays ? walletMain(o) : mcpMain(o);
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
  const operatorPermission = o["operator-permission"], paysForATime = !!o["pays-for-a-time"];
  const asked = o.resource ? routeRequest(o) : {};   // a binding route is asked as it always was
  if (typeof asked === "string") { console.error(`x402conf-svm: ${asked}`); return 2; }
  let required: unknown;
  let results: Result[] = [];
  let server: SpawnedServer | null = null;
  let log: ReturnType<typeof requestLog> | undefined;
  if (o.log) {
    recordRequests((base) => (log = requestLog(base)).fetch);
    noteRequests(log!.note);
    waiting = (by) => log!.through(by, "asks whether the server is up");
  }
  const exited = () => server?.unexpectedExit ?? null, done = untilDone(() => server?.killNow());
  let inPlace = false, tail = "";   // --facilitator-is: whether the file said that it is in the shop
  const neverAsked = () => o.start && !o["facilitator-is"] && double?.calls.length === 0 ? `. ${NEVER_ASKED}` : "";
  let double: Awaited<ReturnType<typeof startDouble>> | null = null, chain: ChainDouble | undefined;
  try {
    if (o.start && await answers(resource, 1500, asked)) {
      throw new RunError(`something is already answering at ${resource} before --start ran; refusing to probe a server ` +
        "this run did not start. Stop it or use a free port.");
    }
    try {
      double = await startDoubleBeside(resource, port, (p) => startDouble(p, each(o.offers)));
    } catch (e) {
      throw new RunError(e instanceof PortInUseError ? e.message : `facilitator double failed to start: ${e}`);
    }
    doc.facilitator_double = double.url;
    const ports = `(resource port ${own ?? (new URL(resource).port || "default")}, facilitator double port ${new URL(double.url).port})`;
    if (o["chain-env"] !== undefined) chain = await startChainDouble();
    if (chain && o["waits-for-blocks"] !== undefined) double.onPaid = writesPayments(chain, Number(o["waits-for-blocks"]));
    const env = { ...handedEnv(double.url, each(o["facilitator-env"])), ...Object.fromEntries(each(o["chain-env"]).map((n) => [n, chain?.url])), ...hooked(o, double.url) };
    if (o.start) {
      server = new SpawnedServer(o.start, env, "marked");
      server.start();
      if (o["facilitator-is"]) server.child?.stderr?.on("data", (d) => { inPlace ||= (tail += d).includes(IN_PLACE); tail = tail.slice(-IN_PLACE.length); });
    }
    let up = false;
    for (let i = 0; i < 60 && !up; i++) {
      if (exited()) throw new RunError(`${exited()} before it answered at ${resource} ${ports}${stopped(double.calls.length)}${neverAsked()}`);
      up = await answers(resource, 2000, asked);
      if (!up) await new Promise((ok) => setTimeout(ok, 1000));
    }
    if (exited()) throw new RunError(`${exited()} before it answered at ${resource} ${ports}${stopped(double.calls.length)}${neverAsked()}`);
    if (!up) throw new RunError(`no answer from ${resource} within 60 s ${ports}${neverAsked()}`);
    if (o["facilitator-is"] && !inPlace) throw new RunError(NOT_LOADED);   // before anything is paid: nothing is held back in that shop
    const net = o.network as Network | "auto" | undefined;
    if (o.resource) results = await probe(o.resource, double, { network: net, via: via(), operatorPermission, paysForATime, ...asked, onRequired: (r) => { required = r; },
      ...(o.timeout !== undefined ? { deadlineMs: timeoutMs(o, 60_000) } : {}) });
    const r0 = results.find((r) => r.check.startsWith("R0 ") && !r.pass && (r.status !== "unsupported" || "why" in ((r.detail ?? {}) as object)));
    if (r0) {
      console.error(`x402conf-svm: R0 ${r0.status === "unsupported" ? "could not be graded" : "failed"} at ${resource} ${ports}`);
      const { why = "", hint } = (r0.detail ?? {}) as { why?: string; hint?: string };   // XC-462: the hint names the command, so why needn't
      if (hint) console.error(`x402conf-svm: ${hint}`);
      console.error(`x402conf-svm: ${hint ? why.replace(OTHER_METHOD, "") : why}`);
      if (neverAsked()) console.error(`x402conf-svm: ${neverAsked().slice(2)}`);
    }
    // a shop that asks nobody when it starts shows its 402 all the same: the payment then went elsewhere, and that stands before every red line
    if (!r0 && neverAsked() && results.some((r) => r.check.startsWith("R1 ") && !r.pass && r.status !== "unsupported")) {
      console.error(`x402conf-svm: READ THIS FIRST: a payment was sent, and ${neverAsked().slice(2)}. Until then the red lines below say little of your shop`);
    }
    const unpayable = results.find((r) => r.check.startsWith("R0 ") && r.status === "unsupported" && "gradable" in (r.detail as object));
    if (unpayable) console.error(`x402conf-svm: ${(unpayable.detail as { note: string }).note}`);
    if (o.resource && results.some((r) => r.check.startsWith("R0 ") && r.pass)) {
      const offered2 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      requestsOf("R37");
      results = results.concat(await probeOwnTerms(o.resource, double, { operatorPermission, refusesPayer: !!o["refuses-payer"], ...asked,   // XC-453: one route is enough for it
        network: (o.network && o.network !== "auto" ? o.network : offered2?.graded_on) as string | undefined }));
    }
    if (binding) {
      const offered = results.find((r) => r.check.startsWith("R0"))?.detail as any;
      const bnet = (o.network && o.network !== "auto" ? o.network : offered?.network) as string | undefined;
      requestsOf("R11", "R11a", "R11b", "R11c", "R11d", "R11e", "R11f", "R11i");   // asked as one family
      results = results.concat(await probeBinding(binding.free && o.resource ? { ...binding, free: { ...binding.free, ...asked } } : binding, double, bnet, { operatorPermission, signInOpensThePath: !!o["sign-in-opens-the-path"] }));
    }
    if (o.retry && o.resource) {
      const offered = results.find((r) => r.check.startsWith("R0"))?.detail as any;
      const rnet = (o.network && o.network !== "auto" ? o.network : offered?.network) as string | undefined;
      results = results.concat(await probeRetry(o.resource, double, { network: rnet, operatorPermission, ...asked }));
    }
    const beside = double, leavesEarly = async (how: { network?: string }) => {   // R50: with --full, or by its own word alone
      requestsOf("R50");
      results = results.concat(await probeLeavesEarly(o.resource, beside, { operatorPermission, ...asked, ...how, timeoutMs: timeoutMs(o, 15_000),
        ...(o["goods-from"] !== undefined ? { goodsFrom: Number(o["goods-from"]) } : {}) }));
    };
    if (!o.full && o["goods-from"] !== undefined) {
      const graded = (results.find((r) => r.check.startsWith("R0 "))?.detail as any)?.graded_on;
      await leavesEarly({ network: (o.network && o.network !== "auto" ? o.network : graded) as string | undefined });
    }
    if (o.full && o.resource && double) {
      const offered0 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const fnet = (o.network && o.network !== "auto" ? o.network : offered0?.graded_on) as string | undefined;
      const fopts = { network: fnet, operatorPermission, ...asked };
      requestsOf("R12");
      results = results.concat(await probeParallel(o.resource, double, { ...fopts, ...(paysForATime ? {} : { twoPrices: twoPrices(o) }) }));
      // a route paid by another method: ONE unpaid GET shows whether R16 and R17 apply to it at all, and both read that one look
      requestsOf("R16", "R17");
      const look = (asked.method ?? "GET") === "GET" ? undefined : await lookByGet(o.resource, asked.method!, { operatorPermission });
      requestsOf("R16");
      results = results.concat(await probeHead(o.resource, double, { ...fopts, look }));
      requestsOf("R17");
      results = results.concat(look === undefined ? await probeCacheLeak(o.resource, double, fopts)
        : [cacheLeakByAnotherMethod(asked.method!, look)]);
      requestsOf("R18");
      results = results.concat(await probePending(o.resource, double, fopts));
      requestsOf("R23");
      results = results.concat(await probeAbort(o.resource, double, fopts));
      await leavesEarly(fopts);
      requestsOf("R27");
      results = results.concat(await probeVerifyFaults(o.resource, double, fopts));
      requestsOf("R28", "R35");
      results = results.concat(tagMethod(await probeIdenticalPayment(o.resource, double, { ...fopts, paysForATime }), asked));
      requestsOf("R30");
      results = results.concat(tagMethod(await probeSettlementResponse(o.resource, double, fopts), asked));
    }
    if (o.resource && double) {
      const offered1 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const more = await probeRoutes(o, double, { operatorPermission, paysForATime,
        network: (o.network && o.network !== "auto" ? o.network : offered1?.graded_on) as string | undefined }, timeoutMs(o, 15_000), asked, chain);
      results = results.concat(more.results);
      if (o["one-route"]) results.push(ONE_ROUTE);
      const oneprice: Skipped[] = binding?.cheap || o["one-route"] ? [] : [{ id: "R11", needs: NEEDS.R11 }];
      if (more.skipped || oneprice.length) doc.skipped = [...oneprice, ...(more.skipped ?? [])];
    }
    // R32 runs only when it is asked for (XC-351): a run without the flag has the checks it had before.
    if (o.browser && o.resource && double) {
      const offered0 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      const bnet = (o.network && o.network !== "auto" ? o.network : offered0?.graded_on) as string | undefined;
      requestsOf("R32");
      results = results.concat(await probeBrowserClient(o.resource, double, { network: bnet, ...asked }));
    }
    // XC-475: one cause, one line, before every other line of this run
    if (o.resource && double) {
      requestsOf();   // the one question behind the causes is no check's
      const causes = doc.causes = await causesOf(o.resource, results, double, 0, { ...asked, operatorPermission });
      for (const c of causes) console.error(`x402conf-svm: ONE CAUSE, ${c.follows.length} red line${c.follows.length === 1 ? "" : "s"} (${c.follows.join(", ") || "none"}): ${c.cause}`);
    }
    if (exited()) throw new RunError(`${exited()} during the probe; the results are not trustworthy`);
    // R14 runs last: it kills and restarts the server. Only on a server R1 showed is wired to the double.
    if (o.crash && o.resource && results.some((r) => r.check.startsWith("R1 ") && r.pass)) {
      const control: ServerControl = server ?? commandControl(o["crash-kill"], o["crash-restart"], env);
      requestsOf("R14");
      results = results.concat(await probeCrash(o.resource, double, control, { network: net, via: via(), operatorPermission, ...asked }));
      if (exited()) throw new RunError(`${exited()} after the R14 restart; the results are not trustworthy`);
    }
    // the payment headers that no server can read go last, after R14 too: a server that sells nothing any more after one spoils no other line
    if (o.extended && o.resource) {
      const offered3 = results.find((r) => r.check.startsWith("R0 "))?.detail as any;
      results = results.concat(await probeLast(o.resource, double, { operatorPermission,
        network: (o.network && o.network !== "auto" ? o.network : offered3?.graded_on) as string | undefined }, timeoutMs(o, 15_000), asked));
    }
  } catch (e) {
    doc.error = e instanceof RunError ? e.message : `the probe crashed: ${e instanceof Error ? e.message : String(e)}`;
  } finally {
    await server?.end();
    done();
    if (double) tellRefused(doc, double);
    await double?.close();
    await chain?.close();
  }
  doc.results = results.map(label);
  recordRequests(undefined); noteRequests(undefined); requestsOf(); waiting = undefined;
  finish(o, "resource-server", resource, doc.results as Labelled[], doc, { required, ...(o.resource && !binding?.cheap && !o["one-route"] ? { untold: ["R11"] } : {}), ...(log ? { log: await log.write(o.log, VERSION), asked: log.asked } : {}) });
  if (doc.error) { console.error(`x402conf-svm: ${doc.error}`); return 2; }
  const untold = o.resource && !binding?.cheap && !o["one-route"];
  if (untold) console.error("x402conf-svm: this report reads complete: false, because nobody said whether your server sells a second route: name two with --cheap and --expensive, or say --one-route");
  const more = moreFit(o);
  if (more) console.error(more);
  // A run with --all, green or red, ends with what it did not try: after every other line.
  const ended = (c: number): number => { if (o.all) console.error(didNotTry(o, doc.results as Labelled[], doc.verdict)); return c; };
  // A failure outranks "unsupported": a run in which any check failed exits 1, whatever else could not be graded (XC-140).
  // With nothing failed, an unsupported check exits 3 only with --fail-on-unsupported (XC-294).
  const code = exitWith(o, results, counts(results));
  // A route that never named its price was not tried, whatever else of the run is green.
  const noPrice = results.find((r) => r.check.startsWith("R0 ") && r.status === "unsupported");
  if (code === 0 && noPrice) {
    console.error(`x402conf-svm: NO PAYMENT WAS TRIED (exit 2): ${whyNothing([noPrice])}`);
    return ended(2);
  }
  // A shop whose offer cannot be paid (no payTo, say) shows R0 green and nothing else: that is no green run.
  const r1 = results.find((r) => r.check.startsWith("R1 "));
  // A host off loopback without the operator's permission is not paid by our own rule: that run ends as before.
  if (code !== 0 || r1?.status !== "unsupported" || !(isLoopback(resource) || o["operator-permission"]?.trim())) return ended(code);
  console.error(`x402conf-svm: NO PAYMENT WAS TRIED (exit 2): ${whyNothing([r1])}`);
  return ended(2);
}

// Exit only once stdout and stderr have flushed. On macOS a pipe is written asynchronously, and process.exit() drops
// what is still queued, so a report longer than one pipe buffer (8 KB) reached `| jq` or a parent process cut short, and
// an error printed just before the exit could be cut the same way. An empty write's callback runs after every write
// queued before it on that stream. process.exitCode alone would wait for every open handle instead.
const exitAfterFlush = (c: number) => {
  process.stdout.write("", () => { process.stderr.write("", () => process.exit(c)); });
};
main().then(exitAfterFlush, (e) => { console.error(e); exitAfterFlush(2); });
