// Turning a failing run into a public corpus case, opt-in only. Nothing here sends anything: shareUrl() returns a link
// to a pre-filled GitHub issue form that a person reviews and submits themselves. anonymise() keeps what the suite wrote
// itself (check IDs, statuses, numbers, its own sentences) and replaces everything else by its kind and its length.
import { repeatable } from "./ci-file.js";
import { CATALOG } from "./catalog.js";
import { PASS_IS_NOT_THE_END } from "./verdict.js";
import { CI_LINE, CI_NONE, LINKS, REPO, VERSION, VIAS, checkId, warned, warningsOf, type Report, type Via, type Warning } from "./report.js";
import { closingFaults, faultLines } from "./known-faults.js";

export const CASE_SCHEMA = "x402-conformance.case/1";
export interface Stack { framework?: string; sdk?: string; sdk_version?: string; network?: string; language?: string }
export interface CorpusCase {
  schema: typeof CASE_SCHEMA;
  tool_version: string;
  via: Via;
  kind: Report["kind"];
  target: "loopback" | "redacted";
  stack: Stack;
  failed_ids: string[];
  results: { id: string; check: string; status: string; severity: string; detail: unknown }[];
}

// XC-445: what a shared case may hold. The rule is turned round: a text is kept when the suite wrote it, and everything
// else is replaced by its kind and its length. The same lists and the same steps stand in src/x402conf/cli.py.
const KEEP = new Set(["EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
  "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "0x036CbD53842c5426634e7929541eC2318f3dCF7e"]);
const NETWORK = new RegExp("^(?:eip155:[0-9]{1,12}|solana:(?:EtWTRABZaYq6iMfeYKouRu166VU2xqa1|5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp|" +
  "4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z)|sui:(?:mainnet|testnet|devnet))$");
const list = (s: string): ReadonlySet<string> => new Set(s.trim().split(/\s+/));
/** Members whose text the suite writes. Whatever a server's answer can put into one goes through own() below. */
const OWN = list(`after_restart_outcome answer asked_for basis crash_after ended error first_attempt fix graded_by holds
  never_valid_reason not_seen note outcome problem problems reason role payment_identifier cause sent sequence shape term why`);
/** Values that mean the same everywhere: kept under any known member, and nothing beside them. */
const VALUES = list(`exact upto escrow upfront authorization batch-settlement deposit claim refund GET HEAD POST PUT PATCH DELETE OPTIONS
  pass fail warn unsupported not_applicable not_run error warning v1 v2 http mcp a2a USDC PAYMENT-SIGNATURE PAYMENT-REQUIRED
  PAYMENT-RESPONSE X-PAYMENT X-PAYMENT-RESPONSE payment-identifier sign-in-with-x bazaar dict list str int float bool NoneType
  true false null generated {}
  settlement_pending duplicate_settlement insufficient_funds invalid_payload invalid_payment_requirements invalid_asset
  invalid_network invalid_scheme unsupported_scheme invalid_x402_version unexpected_verify_error unexpected_settle_error
  invalid_exact_evm_payload_signature invalid_exact_evm_payload_authorization_value invalid_exact_evm_payload_recipient_mismatch
  invalid_exact_evm_payload_authorization_valid_after invalid_exact_evm_payload_authorization_valid_before invalid_transaction_state`);
const VERSIONS = list(`0.1.0 1.0.0 1.0.1 1.1.0 1.2.0 1.2.1 1.3.0 1.3.1 1.4.0 1.5.0 1.6.0 1.7.0 1.7.1 1.7.2 1.8.0
  2.0.0 2.1.0 2.2.0`);
const KINDS = list("resource-402 resource-server facilitator-supported self-test client discovery agent");
const STATUSES = list("pass fail unsupported not_applicable not_run");
const SEVERITIES = list("error warning info");
const LANGUAGES = list("typescript javascript python go java rust ruby php csharp kotlin swift elixir");
const V = "[0-9]{1,6}(?:\\.[0-9]{1,6}){0,2}(?:-?(?:alpha|beta|rc|canary|dev|post|a|b)\\.?[0-9]{0,6})?";
const PACKAGE = new RegExp(`^(?=.{1,40}(?:$|[ @]))(?:@[a-z0-9][a-z0-9-]*/)?[a-z][a-z0-9_-]*(?:\\.js)?(?:[ @]v?${V})?$`, "i");
const VERSION_FORM = new RegExp(`^v?${V}$`);
/** In a sentence: a known network and a section of the specification are one word each. */
const WHOLE = "eip155:(?:1|10|56|97|137|8453|42161|42220|43113|43114|80002|84532|421614|5042002|11155111)(?![0-9])|" +
  "solana:(?:EtWTRABZaYq6iMfeYKouRu166VU2xqa1|5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp)|" +
  "V[12] (?:[4-9]|1[01])(?:\\.[1-9]){0,2}(?![0-9.]*[0-9])";
const IS_WHOLE = new RegExp(`^(?:${WHOLE})$`);
const WORD = "(?:/[A-Za-z0-9_'.%~-]+){2,}|[A-Za-z0-9_'-]+(?:[.@][A-Za-z0-9_'-]+)+|[A-Za-z0-9_'-]+"; // a path or a dotted name is one
const TOKENS = new RegExp(`${WHOLE}|${WORD}|[^A-Za-z0-9_'-]`, "gu");
const URLS = /[A-Za-z][A-Za-z0-9+.-]*:\/\/[^ \t\n\r\f\v\u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*/g;
const PLAIN = new Set(" .,:;()[]<>=+*/%!?{}$@#&|\n");
/** What follows one of these is somebody else's sentence; so is what stands in double quotes or backticks. */
const QUOTES = /\b(raised [A-Za-z]+|no answer(?: to [a-z ]+)?|failed|could not (?:complete|start)): [\s\S]*/i;
const QUOTED = /"[^"]*"|`[^`]*`/g;

// XC-445, written by tools/corpus_build.py --words: the words and members' names of the suite's results
const WORDS = new Set(`
  . /.well-known/x402 /.well-known/x402.json. /X402Conformance/Settlement.lean /atsp-protocol/x402-conformance
  /core/http /dev/null /discovery/resources /discovery/search /example/siwx-server.ts /example/upto-server.ts
  /input/queryParams/limit /queue/suite.json /range/P3 /range/S2 /schemes/exact/scheme_exact.md /source/delegate
  /src/advertised.ts /src/buyer-facts.ts /src/compare.ts /src/double.ts /src/evidence.ts /src/fix-page.ts /src/handed.ts
  /src/head-unpaid.ts /src/header.ts /src/known-faults.ts /src/post-alone.ts /src/start-option.ts /src/token-domains.ts
  /src/verdict.ts /their.facilitator/base /x402conf/token_domains.py 0-9 0-9A-Za-z 0-9A-Za-z_ 0-9a-fA-F 0.0.0.0 0.000005
  0.001 0x 1's 1-9 1.0.0 1.0.1 1.1 1.2 1.4 1.5 1.7.0 1.8.0 10.1 10000.0 10_000 11.1 12.1 127.0.0.0 127.0.0.1 127.0.0.2
  15.5.6 15_000 1_0 1b 1n 2's 2.1 2.1.0 2.1.1 2.1.2 2.1.4 2.2.0 2.x 200_000 2020-12 2026-10-20 2n 2xx 3's 3.10 3.12 3.2
  32-byte 3xx 3xx's 4.99 402's 4xx 5.1 5.1.2 5.2 5.2.1 5.2.2 5.3.2 5b1f 5xx 6.1 60.0 60.5 65-byte 7.1 7.2 7.3 7.3.1 8.3
  8.6 86_400 9.3.2 A A's A-Z A-Za-z A-Za-z0-9 A2A ADVERTISED.md AF_INET6 ALONE ALTs ANSWER ANY API ASCII ASK ATA
  AbortSignal.timeout Access-Control-Allow-Headers Access-Control-Allow-Methods Access-Control-Allow-Origin
  Access-Control-Expose-Headers Action Action's Add Advertise After All Allow Allowed An Another Answer Anything
  ApproveChecked Array.isArray As Ask Asked Asking Asks Asset At Authorization B B1 B1's B2 B3 B4 BASE_SEPOLIA BEFORE
  BODY_FILE BODY_MAX Bad Base Batch Bazaar Bearer Before Behaves Behind BigInt Both Buffer.from Build Buy By Bytes C C1
  C10 C11 C12 C13 C14 C15 C16 C17 C18 C19 C2 C2's C21 C22 C23 C24 C25 C26 C27 C3 C4 C5 C6 C7 C8 CAIP-2 CAN CHAIN_NETWORK
  CHAIN_OFFER_MISSING CHANGELOG.md CHILD_FAILED CI CLI CLIENT_COMMAND CLIENT_FLAGS COMMAND COMMAND_LINE CONTROL CORS CPI
  CSPRNG CURRENT Cache-Control Call Canonical Cap ChainDouble ChainProofOptions ChainProofResult ChannelConfig Check
  Checks Client-submitted Coin Compare Compute Conformance Connection ConnectionRefusedError Considerations
  Content-Length Content-Type Copy Core Corpus Count Counts Custom D1 DEAD_PAY_TO DECIDES DEFAULT_BRANCH DEVNET DID DIR
  DOMAIN_SEPARATOR DOUBLE_FEE_PAYER Date.now Decide Declare Discovery Does Don't Double Draft Duplicate Dust ECDSA
  ECMA-262 EIP-155 EIP-1559 EIP-2930 EIP-3009 EIP-55 EIP-712 EIP712Domain ERC-7710 ERC20 EVM EXTERNAL Each Ed25519 Eight
  Either Else Emit Emitted Empty Ends Error EtWTRABZaYq6iMfeYKouRu166VU2xqa1 Every Everything Evidence Exact Exception
  Exclude Exit Express External-verified F F1 F1-F24 F10 F11 F12 F13 F14 F14a F14a's F15 F16 F16's F16_NETWORK_REASONS
  F16_SIGNED_PAYLOAD F2 F20 F21 F22 F23 F24 F3 F3a F4 F43 F43's F44 F45 F46 F47 F48 F49 F5 F6 F7 F8 F9
  FACILITATOR_COMMAND FACILITATOR_URL FAILS FAULT FILE FIXES.md FOR FORM Fail-closed Failed Fails False Fetch
  FiatTokenV2 File Filter Find Five Flow Follow For From Full G1 GET GET's GETs GH-1 GRADED Gateway Generate GitHub
  GitLab Give Given Gone Goods Got Grade Graded Grades Grading HEAD HTML HTTP HTTPError HTTPS Hand Handling Hash Hold
  Hook Host How ID IDs INSTALL_COMMAND IPv6 IS ISO ITEM.map Identifiers If Imported In In-process InMemorySIWxStorage
  IncompleteRead Index Indexes Infinity Install Installed Invalid It Its JSON JSON-RPC JSON-encoded JSON.parse
  JSON.stringify Jacobian JavaScript KB KNOWN Keccak-256 Keep Keywords Know Known LIMIT_S LOCAL_FACILITATOR_URL
  LOCAL_MCP_URL LOCAL_PAID_URL LOCAL_ROUTE_URL LOG LOST Leave Left Let Limit Linux ListRefused Live Location Look
  Loopback MALFORMED_HEADERS MATCH_COST MAX_DEPTH MB MCP MCP_URL MENDED METHOD METHOD_FLAGS MODEL MUST
  Maintainer-verified Make Malformed Markdown Match Matcher Math.max McpSession McpTarget Mend Method MiB Mitigation
  More Multicall3.aggregate3 N NAME NETWORK NEVER NEW NO NOT NOTE NOTHING NOT_COMPILED NOT_OURS.test NOW NO_CHILD NUL
  NaN Name Never No Nobody Node None Nor Not NotRead NotStarted NotTheCallersRun Nothing Now Number OIDC OLD OLD_DAYS
  ONE OPTIONS OS OUT Object.assign Object.entries Object.fromEntries Object.getOwnPropertyNames Object.values Of Off
  Offer Offline On Once One Only OpenAPI Options Or Origin Otherwise Our P P1 P1's P1-P7 P10 P11 P12 P13 P14 P15 P17 P2
  P3 P4 P4's P5 P6 P7 P9 PAID PAID_URL PATCH PATH PATTERN_BUDGET_S PAYMENT-REQUIRED PAYMENT-REQUIRED's PAYMENT-RESPONSE
  PAYMENT-SIGNATURE PERMISSION PORT POST PUT Pacer Paid Parse Pay Payer Payment PaymentPayload PaymentRequired
  PaymentRequired's PaymentRequirements PaymentRequirements.amount PaymentRequirements.asset Per-check Permit2
  PermitWitnessTransferFrom Persist Point Polite Price Procfile Program's Promise Promise.all Promise.reject Property
  Put Python Python's R R.prototype R0 R0-R10 R1 R1's R10 R11 R11a R11b R11c R11d R11e R11f R11g R11h R11i R12 R13 R14
  R15 R16 R16a R16a's R17 R18 R19 R2 R20 R20a R20b R20c R20d R21 R21's R22 R23 R24 R24's R25 R27 R28 R29 R3 R30 R31 R32
  R33 R35 R36 R37 R4 R40 R41 R42 R43 R44 R45 R46 R47 R48 R49 R5 R50 R51 R52 R53 R54 R55 R6 R7 R8 R9 README REF RFC RLP
  RPC-URL RUN RUNS RUN_ADDRESS Raises Range RangeError Read Readable.toWeb ReadableStream Reads ReceiveWithAuthorization
  Recompute Record RecursionError Reference's Refuse Registered Reject Replay Replaying RequestBudgetExceeded
  RequestInit Requests Required Reserve Resolve Resource-server ResourceInfo Response Result Retry-After Return
  ReturnType Review Run S S0 S0-S4 S1 S1-S4 S2 S3 S4 S5 SAME SAYS SDK SDK's SDKs SELLER SHOULD SIGN-IN-WITH-X SIGNED
  SIWX SPEC_EXAMPLE_PAY_TO START_COMMAND STDIO STILL SVM Safety Same Say Schema Scheme Scheme-specific Second Security
  Sellers Send Sends Sepolia Serialise Serve Server Service Set Settle Settlement SettlementResponse Several Share Sign
  Signers Signs Sigstore Silence Since Six Sixteen So Solana Solana's Somebody Starts State Status Stop Strict
  Strict-Transport-Security String Success Such SupportedResponse System TEXT THE THING THIS TLS TOKEN TOOL_FLAGS
  TOOL_NAME TOO_SLOW TRY TWO Take Test Text TextDecoder That The Then There These They This Three Tier To Token
  TokenPermissions Told Traceback Track Transaction Transfer TransferChecked TransferWithAuthorization Treat True Two
  TypeScript Typed U1 U2 U3 U4 URL URL's URL-or-FILE URLs USD USDC UTF-8 Uint8Array Undecided Unreleased Until
  UsageError Use User-Agent V1 V1's V2 V2's Validate Validation ValueError Vary Verify Voucher W1 W2 W3 WARNING WHAT
  WITHOUT WORK_LIMIT WORSE Wait Walk WalletToolOptions WalletToolResult We What When Where Whether While Who Whoever Why
  With Without Witness Write X X-Forwarded-Host X-PAYMENT X-PAYMENT-RESPONSE X-PAYMENT-TX X1 X2 X2's X3 X4 X402CONF_SVM
  X402_BODY X402_FACILITATOR_URL X402_GUARD_LOG X402_JOB X402_RESOURCES X402_RESOURCE_URL X402_RESULTS_DIR X402_RPC_URL
  X402_START X402_STATE_DIR X5 X6 XC-110 XC-128 XC-129 XC-134 XC-142 XC-145 XC-146 XC-147 XC-149 XC-171 XC-255
  XC-255-AC11 XC-258 XC-262 XC-263 XC-282 XC-337 XC-349 XC-353 XC-379 XC-387 XC-406 XC-407 XC-414 XC-417 XC-421 XC-423
  XC-425 XC-426 XC-431 XC-433 XC-439 XC-447 XC-451 XC-457 XC-458 XC-462 XC-465 XC-473 XC-474 XC-476 XC-479 XC-75 XC-90
  XC-98 XRP XRPL Y YOUR YOUR_TEST_ADDRESS Your Z a a-z a.address a.address.startsWith a.asset a.internal a.payTo a0
  a0.host a0.path a_json_string a_number a_payer_without_the_money a_second_to_somebody_else a_word abort about above
  absence absent absurd accept acceptIndexes accept_any_status accept_approval_as_transfer accept_dust
  accept_multiple_transfers accept_replay accept_zero_transfers accepted accepted.amount accepted.asset
  accepted.extra.paymentFlow accepted.payTo accepted_noncanonical_amounts accepting accepts accepts_empty
  accepts_no_list access account accounting accounts across actions acts actual actually adapter add added additional
  additionalProperties additions address address.map addresses adds adopt advance advertise advertise_unhandled
  advertised advertises advice affair after after_a_false_signature afterwards again again.digest again.status against
  age agent agent's agent_surface.py agents ago agree agreed aiohttp alarm alike all all-zero all.find all_headers_bytes
  all_pass allow allow-list allowFailure allow_extra_signers allow_int allowance allowed allows alone alphabet already
  already_processed also altered although always among amount amount_no_number amounts an anchor and anew anonymised
  another another_asset another_domain another_id another_network another_payer_beside another_payment_with_its_nonce
  another_recipient another_signer another_site another_token another_uri answer answer's answer.error answer.status
  answer.timedOut answered answering answers answers_after_it any anyOf any_form any_signed_amount any_signed_network
  any_signed_recipient any_signed_token any_signer any_transfer_recipient anybody anyone anything anyway anywhere apart
  app appear appears append appends applicable application application's applied applies apply applying approval
  approval_for_a_transfer are args args.length arguments arguments-nothing arithmetic armed around array arrive arrived
  arrives artifact as asSent aside ask asked asked_at asked_while_it_caught_up asking asks assert_passed assertion asset
  assetTransferMethod asset_not_deployed_contract asset_without_code associated async at at_s atomic atomic-reservation
  atomic-unit atomically atsp-protocol attacker attempt attempt's attempts attest attest-build-provenance attestation
  attestation.py attestations audit auth-capture auth-hints authentication authorised authoritative authority
  authorization authorization's authorization-less authorization.from authorization.to authorization.value
  authorization_less authorized authorized_network await awaited awaiting awaits away b b.error b.isValid b.paid
  b.success back backslash backtick bad bad_kinds badge balance balancer bare bare.answered base base-sepolia base58
  base64 base64-encode base64-encoded base64_not_json base64url basis batch batch-settlement batches bazaar
  bazaar-lint.ts be became because become becomes been before before_a_block before_script began begin begins behaves
  behaviour behind being believes belong belongs below beside between beyond billed bind binding binding's binds block
  blockhash blocks bnode bodies body body's body-cheap body-dear bodyFields bodyType body_amount body_bytes_read
  body_excerpt body_file body_network body_type books bool boolean booleans both both_dear both_flows both_under_way
  bought bound boundary bounds branch branches break breaks bring brings broke broken broken_signature
  broken_transport_credit brought browser browser-visible btc budget budgets buffer build builder-code builds built burn
  burn_on_pending burns busy but buy buyer buyer's buyer_facts buyers buying buys by by-method by-query by_check by_hand
  by_method by_query byte bytes bytes.slice bytes32 c cache cacheable cached caches caching call callData called caller
  caller's caller-unbound callers calling calls came can can't can_settle cancel canceled cancelled cannot canonical cap
  capital capitals caps capture card carriage carried carries carry carrying case case's cases cases.push catalog
  cataloging catalogue catalogue_schema catalogue_sha256 catch catches caught cause cb ceiling certain chain chain's
  chain-env chain.asked.length chain.fund chain.transfer chain.unknown chain.unknown.length chain.url chain.useNonce
  chainId chain_asked chain_double.py chain_double.py's chain_env chainless chainless_domain chains challenge chance
  change changed changes channel channel's channelId channels character characters charge charged
  chargedCumulativeAmount charges cheap cheap_went_through cheaper check check's check-ids.json check-then-set
  checkPaymentRequired check_fails check_passes check_payment_required check_safety check_supported checked checkout
  checkout@v4 checks checksummed child children choice choose chooses chose chosen ci ci-file claim claim_every_voucher
  claimable claimed claims class classic clause cleanly clear cli cli.py client client's client-offers client-run
  client-status client-version clients clocks clone close closed closer closes closing code coded codes collect_checked
  come comes comma command command's commands comment commit commit's commitment commits committed common compact
  compact-u16 compare compared compares comparing compile complete completed completely completes completion compute
  concerns concluded concurrent concurrently config configuration configured confirm confirmation confirmed conflicting
  conformance conftest connect connect.apply connection connection's const constant-time construct consumed contacts
  contain container content content-length content-type content_type contents context continue contract contract's
  contracts contradicted control control_again control_on_a controls convention convert cookies coordinates copied
  copies copy core corpus correct corrected correction corrective correctly correctness cost costs could could_not_grade
  count counted counter counting counts cover covers crash crashed crawlers createPaymentRequiredResponse credential
  credential-env credentialOf credentials credit credit_on_error credited credits cron cross-request
  cross_request_replay cumulative curl currency cursor curve customer cut cut_off cut_short cuts cwd cycle d dEaD dai
  dangerous data database datagram date dates day days dead deadline dear dearer dearer_answered dearest debited decide
  decided decides decimal decimals decisive declaration declarations declare declared declares declaring declined
  declines decodable decode decodePaymentRequiredHeader decode_unchecked decoded decodes decoding decoy deduplicate
  deduplicates deep deeply def default defaultBranchRef defaults defaults_every_field defined defines delay delegate
  delegationManager delegator delete deliberately deliver delivered delivers delivery demo denominator dependency
  dependency-free depends deployable deployment deposit deposits deprecated depth derived describe described describes
  description design destination detail devnet dgram dgram.Socket.prototype.connect dgram.Socket.prototype.send dialect
  dialed dials did didn't died differ difference different differently differs digest digestOf digests digit digits dir
  directly directory directory's disagree disagrees disconnects discovery disk dispatch distinct diverges division dns
  dns.Resolver dns.lookup dns.promises dns.promises.Resolver dns.promises.lookup do docker docs document documents does
  doesn't doing dollars domain domain's domainSeparator don't done dot double double's double-sig double.calls.length
  double.mode double.onSettled double.refusesSettled doubled doubles down downgrade draft-hawkins-x402-dns-discovery
  draw drive drop_failed drop_on_bad_header dropped drops drops_settled dual_field dual_field_extra due dup_no_reason
  dup_same_reason dup_unlisted_reason duplicate duplicate-settlement duplicate_settlement durable during e e.g each
  earlier early echoed ed25519 effect effects effects-taken-back effects-url effects_taken_back effects_url eight eip155
  eip191 eip2612 eip3009 eip712.throwaway_key either elapses else else's emit empty empty-object empty_authorization
  empty_object empty_then_valid encodePaymentRequiredHeader encodePaymentResponseHeader encodePaymentSignatureHeader
  encoded encoding end ended endpoint endpoints ends ends_on_empty_authorization ends_on_null_payment enforce enforced
  enforces enough entries entry entry's entrypoint enum environment equal equals erc20 erc7710 err errno error error's
  error-route errorReason error_above error_route errors escalation escape escrow established establishes eth eth_call
  eth_signTypedData eth_syncing eurc even event event-stream eventual ever every everybody everything evidence exact
  exactOffer exactly example example's example.com examples exceed exceeds except exception exceptions exec execute
  executed executes executing execution exercised existing exists exit exit_code exit_code_note exited expect
  expectation expected expensive expirationTime expired expires expiry explicit exponent export expose exposed exposes
  exposure express expression expressions extended extension extension's extension_echo_mismatch extensions
  extensions.bazaar extensions.bazaar.info extensions.bazaar.info.input extensions.bazaar.schema external external.py
  extra extra.assetTransferMethod extra.channelState extra.chargedAmount extra.decimals extra.feePayer extra.minDeposit
  extra.name extra.paymentFlow extra.verifyingContract extra.version extra_required_signer f f.write facilitator
  facilitator's facilitator-env facilitator-is facilitator-layer facilitator-submitted facilitator.js facilitator_calls
  facilitator_env facilitator_is facilitators fact facts fail fail-on-error fail-on-warning failed failed_call
  failed_ids failing fails failure failures fall falls false family far far_below fast fault fault-hook fault_hook
  faulthandler faults faulty fe80 fee fee-payer feePayer fee_payer_as_authority fee_payer_in_accounts feed fees fetch
  fetch-level fetchNoFollow fetch_well_known fetch_well_known's fetched few fewer ffff field fields fifty file file's
  files fill filled fills filter final finality finalized finally find finding finds finish finished first first-time
  first.required first.status first_offer first_release first_run fit fits five fix fixed fixture fixtures flag flat
  flatMap flight float floats flow flows fn fn.call folder folders follow follow-up followed following follows
  follows_with_header for for_an_hour forbid forbids foreign foreign.answered foreign.signed forgets forgotten form
  form.fill form.name form.replace format forms forty forward forwarded forwards found found_in found_instead four
  fourth fragment frames framework framework's free frees fresh freshPayload from front fs fs.appendFileSync ftp fulfil
  full full_url function funded funds further future g g.status g.text gap gap-server garbage garbage_credit gas gate
  gates gateway's gave generateKeyPairSync generated generated_at genesis-hash get get-listed get_method get_pr
  get_status getattr gets getter gh ghcr.io git gitlab-ci.yml give give_up_after_error given given.slice gives
  globalThis.__x402ClientGuard go goes goes_through gone good goods goods-from goodsFrom goods_from goroutine got
  got.status gradable grade grade_covers graded graded_as graded_in graded_in_both grades grading grant granted grants
  greater green group groups grows guard guardLookup guard_credit_on_error guard_give_up_after_error
  guard_trust_any_status guards guess guessed guide h h.decode had half hand hand-written handed handedIn handed_in
  handler handler's handler_ran handles hands hangs happened happens hardened hardening harness harness.check_supported
  harness.f16_rejects_unregistered harness.grade_refusal harness.py has hasUsedNonce hash hashStruct hashed hashes have
  he head head_offers head_payment_required head_payment_response head_settles head_status header header's header_only
  headers heard hears heavy held held_seconds hello hello.status help helper helps here hex hexadecimal hidden high
  high-s high_s higher his his_own_terms his_own_terms_in_the_payment hit hold holding holds hollow honest honour
  honoured honours hook hook's host host's hostOf hosted hostedOutput hostname hour how however html http
  http-message-signatures http.client http.createServer http.md http.request http503 http_500_empty
  http_500_no_authorization http_500_non_object https hundred hung i i.test id idempotency identical identical_valid
  identifiable identifier identity idle ids if ignore ignore_fee_payer_isolation ignore_max ignore_transfer_method
  ignore_validity_window ignored ignores image implement implementation implementation-specific implements import in
  in-flight in-memory in-process in-window inASession in_one_alone incinerator include included includes including
  incomplete index index.php inferred info info.input info.input's info.input.type init init.body init.headers
  init.method init.signal initialize input input-required input_type inside inst install installation installed installs
  instance instead instruction instruction's instructions insufficient_funds int integer integers integral interface
  internal interpreter interpreter's interval into invalid invalidReason invalid_asset invalid_network invalid_payload
  invalid_payment_requirements invalid_scheme invalid_transaction_state invalid_x402_version invoice invoke ipaddress is
  isAddress isError isLoopback isValid is_loopback isinstance isn't isolated isolated-fee-payer isolation issue issued
  issued-currency issuedAt it it's item item's item-cheap item-cheap-body item-dear item-dear-body item-dear-says
  item_cheap items its its_own_failed itself job job's jobs join joined json json.dumps json.loads json_array
  json_empty_object json_false json_null json_null_members json_number json_string json_true judge judged judges junit
  junit.xml just just_over jwk k k.mended_in keccak256 keep keeps kept key key's key_by_payment keyed keys keyword
  keywords keywords_not_graded kill killed kills kind kind's kinds kinds_total know known known-broken known-faults
  known-faults.json known_fault known_faults knows knowsNetworks kw labels lack lacks lands lang language large larger
  last lastUpdated lasted lasts late late_seconds later latest lay layer lead leading leads leak leaked leaks lean learn
  least leave leaves leaving ledger left left_out legacy length lenient_amounts less let let-out let_out lets letter
  letters level levels library lies lift lifted like limit limit_ms limits line line.replace line_bytes line_end
  line_start lines link linked links linux list list's listed listens listing listing's listings lists literal little
  live live.json lives load loaded loader loads local localhost location-is-the-goods location_handed_over
  location_is_the_goods location_not_followed lock locked log log_file log_sha256 logged logs long longer look looked
  lookedUp looking looks lookup lookup.call loop loopback lose loses lost low low-s lower lower-case lowercase m macOS
  machine machines made main main's maintainer major make maker maker's maker.signed makes malformed malformed-header
  malformed_empty malformed_fraction malformed_header malformed_negative malformed_not_a_number malformed_then_valid
  manager manager's manifest manifest's manifest_sha256 manifests manual many map mapping maps margin mark marked marker
  marks markup match matched matcher matches matches_live_offer matching matrix max max-requests maxAmount
  maxAmountRequired maxClaimableAmount maxDeposit maxTimeoutSeconds max_amount_atomic max_requests max_timeout_seconds
  maximum may mcp mcp-server md mean meaningless means meant meanwhile measure measured media meet meets member members
  memo memory memos mend mended mended_in mention merchant message messages met metadata meter metered method method's
  methods middle middleware mimeType min min-interval min_interval min_interval_s minor mint minute minutes mirrors
  misconfiguration misconfigured misleads misled misses missing missing_delegation_manager missing_delegator
  missing_permission_context mistakes mixed mkdir mock.Reference model models modes module module's moment money more
  most move moved moves ms much multiple must mute mute.map my_app my_client n name named names names_a_third
  names_a_third_after_402 names_a_third_after_500 namespace naming ndata near nearly need needn't needs
  needs_self_hosted negative neither nested nesting nests net net.Socket.prototype.connect net.connect net_version
  network network's network-class networkInterfaces network_a network_b network_reason networks never neverRetries
  never_valid_reason new newer newer_version newest next ninclude njobs nname no no-record no-store noMaximum noWord
  no_accepted no_amount no_answer no_base64 no_cap no_chain_in_the_domain no_credential no_dup_cache
  no_facilitator_for_network no_memo_check no_pay_to no_payment no_receipt no_recipient_signed no_signature nobody node
  node's node-version node_asked non non-200 non-2xx non-402 non-ASCII non-JSON non-atomic non-authorization non-base64
  non-canonical non-empty non-object non-string non-terminal non_caip2 non_json non_object nonce nonces none none_at_all
  none_known nor normal normative not not-applicable not-yet-valid notAPaidRoute notBefore not_applicable not_base64
  not_checked not_graded not_graded_parts not_json not_object not_reached not_read not_run not_sent not_settled
  not_tested not_written not_yet_valid notation notations note note's noted notes nothing nothing_moved nothing_signed
  notice notify now nowhere npermissions npm npx null null_payment number numbers numeric nx402-conformance o o.amount
  o.asset o.lookup o.path o.payTo object objection objects observed odd of off offHost off_loopback offer offer's
  offer-and-receipt offer-receipt offerOf offered offering offers offline offset often ok old older omits omitted
  omitting on on-chain onAfterSettle once one one's one-matching-transfer one-route one-token one-transfer one.signal
  oneCharge oneOf one_route one_signer_more one_unit_below one_unit_less ones only only_in only_in_openapi
  only_in_the_manifest open open.length open.map open.push open_on_malformed openapi openapi.json opened opener opening
  opens operation operator operator's operator-permission operator_permission opt-in option optional options opts
  opts.body opts.credential opts.executed opts.initialize opts.maxRequests opts.method opts.network
  opts.operatorPermission opts.paysForATime opts.proof opts.timeoutMs opts.via or order order's order.amount orders
  orders-paid-says orders-url orders_url ordinary origin origin's original origins os other other_amount other_command
  others otherwise our ours out out-of-range outage outcome outer outlive outputSchema outside outside_network
  outstanding over over-long over_long over_max overlong override's overrides overwrite overwrites owed own own.length
  own.lookup own.map own.push own_limit owner owner's owns p p1Evidence p5HasARule pace paced pacer pacer's paces pacing
  package package's package-lock.json package.json packages pad padding page page's pages pagination paid paidAddress
  paid_address paid_operations pair pairs parallel param parameter parcel parity parse parseProof parser parses parsing
  part partialResults partly parts party pass passed passes passing password past patch patched path paths pattern
  pattern-checked patternProperties patterns patterns_not_graded_because pause pay pay-to payTo payable payee payee's
  payees payer payer's payerAuthorizer payers paying payload payload's payload.authorization payloads payment payment's
  payment-identifier payment-required payment-response payment-signature paymentFlow paymentPayload
  paymentPayload.accepted paymentPayload.resource.url paymentRequirements payment_required_header payments
  payments-between payments_arrived payments_between pays pays-for-a-time pays-without-trust pays_for_a_time paywall
  pending pending_fail pending_ok pending_without_tx per per-client per-payment per-process per-request perhaps
  permalink permission permissionContext permit2 permit2_allowance_required permit2_invalid_nonce permitted persisted
  person phase pick piece pin pin's pinned pinned-suite pip pipx place placeholder placeholders places plain
  plain.signed plainly plan plan.json plenty plookup plookup.call plugin plus point pointing points policy poll_interval
  port ports positive possibly post-server practice preempted preempted_resend preemption prefer preflight present
  presented presents prevention price priced prices primitive print printed prints private private-goods private_goods
  probably probe probe's probeAfterSale probeBlockDepth probeChainProof probeEmptyAnswer probeItemBinding
  probeLeavesEarly probeMcpOwnTerms probeRefusedEffects probeRefusedOrder probeRefusedPaymentOrders probeStillSells
  probeWalletTool probes problem problems process process.binding process.env.X402_GUARD_LOG process.nextTick
  process.platform processSettlement produce produced profile program program's programs project project's promise
  promised promises proof proof-header properties property protected protection protocol protocol's prove provenance.run
  proves proxy proxy's public public-key publicKey.export published publishes pull purchase purchases purpose purse push
  put puts pytest python python-version python3 pyusd query query's queryParams question queue quote quoted
  quoted_text_sha256 quotes r r.arrayBuffer r.headers.get r.payments r.status race racy raise raised raises raising ran
  random range rather raw raw_json rc re re-run re-settled re-settles re-signed re-verified re.error re.search reach
  reached reachedByOthers reaches read read-only read_at_block read_from read_in_part read_the_payers_terms readable
  reader reader's readers reading reads ready real really reason reasonless_invalid reasons rebuild receipt receipts
  receive received receiver receiverAuthorizer receives recent recipient reclaimed recognize recomputes reconcilable
  reconcile reconciliation record recordNonce record_on_delivery recorded recording records recover recovered recovers
  recovery recursion red redeem redemption redirect redirect-route redirect_request redirect_route redirected redirects
  ref ref_type reference refund refusal refuse refuseRoute refused refuses refuses-payer refuses_payer refusing regard
  register registered registers registration registrationUrl registry regular reject rejected rejects relay release
  release's released releases releases_note remain remaining remains remote removed repeat repeated repeated.map
  repeated_payment repeats replace replaces replacing replay replay_on_b replayed replays replica replicas repo report
  report's report.schema.json report_max reported reported_by reporting reports repository repository's reproduces
  request request's request_body request_headers requested requests require required required.accepts
  required.extensions required.resource requirement requirement's requirements requirements.amount requirements.txt
  requires resend resending resends resent reservation reserve reserved reserves resign_on_timeout resilience resolve
  resolve4 resolve6 resolveAny resolveCaa resolveCname resolveMx resolveNaptr resolveNs resolvePtr resolveSoa resolveSrv
  resolveTxt resolved resolves resource resource's resource-402.json resource-body resource-method resource-server
  resource-server.json resource-url resource.ts resource.url resourceUrl resources response response's responses rest
  rest.length restart restarted restarts restates rests result result's result.json results results_dir resume resumes
  retried retries retries_after retries_after_chain_failure retry retry_after_confirm retryable return returnData
  returned returns returnsResponse returns_any_2xx returns_response reusable reuse reuses reverse revert reverted review
  rewrites rewritten right right.got right.got.digest right.got.status right.header right.looked right.reached rightly
  rm role root round rounds route route's routeInit router routes routing row row's rows rows.map rq rq.end rq.headers
  rq.on rq.resume rq.url rs rs.end rs.headers rs.statusCode rs.writeHead rule run run's run.json runConformance run_as
  run_at run_attempt run_id runner running runs runs-on runtime s s.destroy s.got s.got.status s.name s.once s.ran
  s.setTimeout s.split safety said sale sale's sales salt same same-address same-document same-id sameGoods sameTerm
  same_memo_new_tx same_question sample sarif satisfies saved saw say says schedule schema schema's schemas scheme
  scheme's scheme-specific scheme_exact.md scheme_upto.md schemes scope screenshots script search second
  second-address-env second_sells seconds secp256k1 secret secrets section sections security-profile see seed seems seen
  seen.map seen.push sees segment selector self self-hosted self-test self.family self_reported sell seller seller's
  seller.at seller.signed.has sellers selling sells semantics send sender sender's sends sent sent_by_verify sentence
  sentences separate separately separator separators sepolia seq serve serve_on_any_settle serve_refused served server
  server's server.close server.closeAllConnections server.listen servers serves service service's serving session
  session.callTool session.initialize set setSettlementOverrides setTimeout sets settings settle settle's settle-time
  settle_502 settle_503 settle_against_other settle_alone settle_both settle_calls settle_failed settle_fault
  settle_first settle_for_another_offer settle_non_json settle_pending settle_preempted settle_refused settle_timeout
  settle_truncated settle_unanswered settled settled_on_abort settlement settlement's settlement_pending
  settlement_retry settlements settles settling setup-node@v4 setup-python@v5 seven several severity sha256 shallow
  shape shape-checking shapes share shared shares sharing shell ship shipments shipped ships shop shop's shops short
  shorter should show shown shows shut shuts side sig sign sign-in sign-in-opens-the-path sign-in-with-x
  sign_in_opens_the_path signal signalled signature signatureSchemes signatures signed signed.add signed_by
  signed_network signed_to signed_token signed_value signer signers signing signs signsPayments silence silently
  simulate simulated simulation simultaneous since single single-use sister site site's sitecustomize siwx-cheap
  siwx-expensive siwx_cheap six size skill skip skipped skips_withdrawing slash sleep sleeps slice slow slowed slower
  slug small small_letters smaller smart_wallet_unexpected_signer smuggling snapshot so sock socket socket.connect
  socket.getaddrinfo socket.gethostbyaddr socket.gethostbyname socket.sendmsg socket.sendto software sol solana
  solana_exact_kinds solana_v2_kinds sold some somebody something somewhere soon sorted sound sound_beside source
  source_commit source_commit.py source_owner space spaced speak speaks spec spec's spec.CATALOG spec_file specific
  specification specification's specs spelling spellings spend spender spending spends spent spoke sponsor sponsor's
  sponsoring src stable stack stale stand stand-in stand-in's stand_in stand_in_does_not_have standard standing stands
  start startSeller started starts state state-related stateless statement states static status status-route
  status_route stay stays stderr stdio stdout step steps still still_failing stock stock_client stood stop stopped
  stopped_after stops storage store store_true stored stores story str straight stranger stranger's stranger_beside
  stream streamed strict strictly string strings strip structurally structure structured structuredContent
  structuredContent.accepts structuredContent.resource.url structuredContent.x402Version structured_dear
  structured_error stuck stuck_pending subdomain submit submitted subset substituted_mint substitution succeed succeeded
  succeeds success success_before_final successful successful_settles successfully such sufficient suite suite's
  suite_version suites sum summary supersedes supplied supplies support supported supports sure surface surfaced
  surfaces surfacing svm svm_another_recipient svm_control switched syncBuiltinESMExports sys sys.argv sys.stdin
  sys.stdout.flush sys.stdout.write system system's t table tables tag tags take taken taken_whole takes takes.includes
  taking talks target target's target.arguments target.tool target.url targets task tell tells temporarily ten term
  terminal terms terms_changed terms_compared test test_advertised_both.py test_buyer_facts.py test_my_402_answer
  test_p10_atomic_amount_mismatch test_p1_served_without_payment test_p2_missing_header test_p3_p4_p5_field_problems
  test_p6_header_budget test_p7_payment_flow_declared test_p9_example_matches_schema test_p9_example_type_mismatch
  test_p_all_pass_on_spec_example test_p_svm_needs_fee_payer test_p_v1_body_graded_as_v1 test_reference_passes_all
  test_s1_shape test_s2_non_caip2 test_s3_v1_name_in_v2 test_s4_bad_fee_payer test_s4_exact_network_signer_key
  test_s4_fee_payer_not_signer test_the_advice_counts_from_now test_token_domain.py test_twice_the_window_is_caught
  tested testnet testnet's testnet_id tests text text_dear texts than that the the_false_one
  the_fee_payer_in_an_instruction the_fee_payers_own_sol the_fee_payers_own_tokens the_full_price_beside_them
  the_payer_with_the_money the_sound_one their them then there these they thing things third this this.destroy this.emit
  those though thought thousand thousands thread three three.late threw through throw throwaway throwaway_key thrown
  throws throws-route throws_route tier tier-1 tiers time time-out time.monotonic timed timeout timeout-minutes
  timeoutMs timeout_credit times timestamp timing title to toLowerCase toString today together token token's
  tokenDomainFindings token_domains.py tokens told told.length told.push too took tool tool's tools top top-level total
  touches trace track tracks trailing transaction transaction's transactions transactions_named transfer transfer's
  transfer-encoding transferWithAuthorization transfer_to transient transmitted transport transport's transport_retry
  transports-v2 traps treat treats tree tried tries trips true truncate truncated trust-answer trust-env
  trust_any_status trust_asset trust_kind trust_network trusted trusts trustworthy truth try ts tuple turn turned
  turnedAway turns twelve twenty-seven twice twice_as_long twin twins two two_different_valid two_halves two_matching tx
  type typed-data typeof types typo u00a0 u2019 u2028 u2029 u202f u20ac ubuntu-latest uconnect uconnect.apply udpAddress
  uint128 uint256 uint40 unanswered unavailable uncapped uncaught uncertain unchanged unchecked unconfirmed uncounted
  undecided undeclared undefined under underpayment underscores unencrypted unexpected_settle_error
  unexpected_verify_error unhandled unheard.map unique uniqueness unit units unknown unknown_asset_transfer_method
  unknown_flow unknown_method unless unlisted unlocks unlogged unpaid unpaid-head unpaid_head unpaid_run unparsable
  unrecognised_solana_ids unreleased unshallow unsigned unspaced unsupported unsupported_network unsupported_scheme
  unsure until untouched untrusted untrusted.DEFAULT up updated upfront upfront_flow upstream_commit upto upto's uri url
  url.hostname url.port url_sha256 urllib urllib's urllib.request.urlopen's urlopen_no_redirect us usable usage usdc
  usdg usdt use used usend usend.apply user user's uses using usual utf-8 uv uvicorn v v.map v.replaceAll v1.8.0 v1_body
  v1_fallback v1_kinds v1_names_in_v2 v2 v2_error_body v2_kinds v_0_1 valid validAfter validBefore validUntil
  valid_then_malformed validate validateSIWxMessage validates validation validator validators validity value value.slice
  values variable variables varies vary vector vectors vendored verdict verification verified verifier verifies verify
  verify_502 verify_against_other verify_commits verify_dropped verify_for_another_offer verify_non_json verify_refused
  verify_timeout verify_truncated verifying verifyingContract version version's very via viem view violates violation
  virtual void voucher voucher's vouchers vouches w wait waited waited_for_a_block waited_s waiting waits
  waits-for-blocks waits_for_blocks wake walk walk's walked walks wall wallet wallet's wallets want wanted wants warm
  warn_above warned warning warnings warnings_by_design warns was watch way ways wbtc we weather weather_report web
  weekly well well-formed well-known well-known-url well_known well_known_at went went_through were weth what whatever
  when whenever where wherever whether which whichever while while_the_chain_was_late white who whoever whole whom whose
  why whyNotPaid whyNotSentTo why_not wildcard will window wire with withdraw withdrawDelay withdrawRequestedAt
  withdrawal within without witness wk word words work worked worker workflow workflow_dispatch workflow_ref workflows
  works worse worst worth would wrapper wraps write writes writing written written-out written_by wrong wrong.length
  wrong.push wrong_flow wrote wsol www x x-payment x.asked_at x20 x402 x402-conformance x402-conformance-svm
  x402-conformance-svm@2 x402-conformance.report x402-conformance.sarif x402-conformance@v2 x402-foundation
  x402-report-dir x402-share x402-specification-v2.md x402.assert_passed x402.check_payment_required
  x402.payment.required x402.payment.required.accepts x402.payment.status x402.probe x402Client x402ExactPermit2Proxy
  x402Version x402_body x402_report_dir x402_share x402_status x402_waited_s x402conf x402conf-svm x402conf.range
  x402conf.safety_index x7e xrp y yes yet you you've young your yours yourself zero zero_matching zeros
`.trim().split(/\s+/));
const MEMBERS = new Set(`
  ABSURD APART ARGUMENTS ASKS_OF_GET AS_PAID AT_ONCE Accept Access-Control-Request-Headers Access-Control-Request-Method
  AddressInfo AskedTerms B1 B2 B3 B4 BASE_SEPOLIA BASIS BETWEEN_CASE BLOCKS_MAX BLOCKS_MIN BODY_FILE BODY_MAX BROKEN C1
  C10 C11 C12 C13 C14 C15 C16 C17 C18 C19 C2 C21 C22 C23 C24 C25 C26 C27 C3 C4 C5 C6 C7 C8 CASES CATALOG
  CATALOGUE_SHA256 CHAIN_NETWORK CHAIN_OFFER_MISSING CLIENT_CHECKS_BY_OPTION CLIENT_COMMAND CRASH_POINTS ChainDouble
  CheckResult ClientSigningOptions ClientTimedOut Content-Length Content-Type Custom D1 DATA DEAD_PAY_TO DEAR
  DEFAULT_BRANCH DEVNET DOUBLE_EVM_SIGNER DOUBLE_FEE_PAYER Double ELSEWHERE EMPTY ENDED_WELL EVM EXTENSIONS_MAX Err
  Exception F1 F10 F11 F12 F13 F14 F14a F15 F16 F2 F20 F21 F22 F23 F24 F3 F3a F4 F43 F44 F45 F46 F47 F48 F49 F5 F6 F7 F8
  F9 FACILITATOR_COMMAND FACILITATOR_URL FAMILIES FAMILY FAULTS FILE FIXES FIX_TEXTS FOREIGN FOREIGN_HOST
  FROM_THE_RECORD FRONT_FILE G1 GET GIT_NO_LAZY_FETCH GIT_OPTIONAL_LOCKS GOODS GOOD_FOR HAS_GROUPS HELD HOME HTML
  INSTALL_COMMAND IS Idempotency-Key IncomingMessage InstructionError JSON JSON_TYPE KEEP KNOWN L LANDING LET_OUT LIMIT
  LISTED LISTED_NETWORKS LOCAL_FACILITATOR_URL LOCAL_MCP_URL LOCAL_PAID_URL LOCAL_ROUTE_URL MALFORMED_HEADERS MARK
  MAX_PAYMENTS MAX_ROWS MAX_STDOUT MCP_URL MEMBER MODES MORE MOST_PAYMENTS McpSession Mode MonitorCount N NAME NAMED
  NEEDS NETWORKS NETWORK_NAMES NODE_OPTIONS NON_AUTHORIZATION_DEFAULTS NOT NOT_DECLARED NOT_KNOWN NOT_TESTED
  NOT_TESTED_OF_A_WALLET NOT_WRITTEN NO_AMOUNT NO_WORD NUL None OFFERS OLD_DAYS ONE_ADDRESS ONE_ROUTE OPENS_THE_PATH
  ORDINARY ORIGINAL_MALFORMED_HEADERS OTHER OURS Ok OperatorPermission Origin P1 P10 P11 P12 P13 P14 P15 P17 P2 P3 P4 P5
  P6 P7 P9 PAID_AT_PAY_TO PAID_URL PASS_IS_NOT_THE_END PATH PAYMENT-REQUIRED PAYMENT-RESPONSE PAYMENT-SIGNATURE
  PAYMENT_IDENTIFIER PAYMENT_SERVICE_URL PAYS_FOR_A_TIME PERMISSION PLAIN_REASON POST PRICE PRICES PROXY PYTHONPATH
  Permit2 R0 R1 R10 R11 R11a R11b R11c R11d R11e R11f R11g R11h R11i R12 R13 R14 R15 R16 R16a R17 R18 R19 R2 R20 R20A
  R20C R20a R20b R20c R20d R21 R22 R23 R24 R25 R27 R28 R29 R3 R30 R31 R32 R33 R35 R36 R37 R4 R40 R41 R42 R43 R44 R45 R46
  R47 R48 R49 R5 R50 R51 R52 R53 R54 R55 R6 R7 R8 R9 RECEIPT_MAX_ATOMIC REFUSALS REFUSED REFUSES_SETTLED RIGHT_ADVICE
  RUN_ADDRESS Readable RedeemItem RepeatResult Report RequestBudgetExceeded Result RouteAnswer S0 S1 S2 S3 S4 S5 SAY_SO
  SCHEMA SELLERS_CHOICE SELLER_PAY_TO SHOP SIGN-IN-WITH-X SITE SPEC_EXAMPLE_PAY_TO START_COMMAND STOP_AFTER SVM
  ServerResponse SettlementResponse Socket SpawnedServer Status TAKEN TERMS TERMS_MAX_ATOMIC TEST_CHAINS TEST_NETWORKS
  TEXT TINY TOGETHER TOKEN_DOMAINS TOKEN_PERMISSIONS TOOL_NAME TOTAL_ATOMIC U1 U2 U3 U4 UNDO UNIT UNKNOWN_FLOW
  UNKNOWN_SCHEME UNLISTED_HINT UNREADABLE UPTO_FLOWS UPTO_WITNESS URL User-Agent V1 V1_CAIP2 V1_NAMES V2 VERIFY_FAULTS
  VERSION ValueError Via W1 W2 W3 WHY X1 X2 X2_CASES X2_WAIT_MS X3 X4 X402C_HOOK X402_BODY X402_CLIENT_KEY
  X402_CLIENT_MAX_ATOMIC X402_CLIENT_MAX_DEPOSIT_ATOMIC X402_CLIENT_NETWORK X402_CLIENT_REFUSED X402_CLIENT_TERMS
  X402_CLIENT_TOTAL_ATOMIC X402_GUARD_LOG X402_JOB X402_MCP_TOOL X402_RESOURCES X402_RESOURCE_URL X402_RPC_URL
  X402_START X402_STATE_DIR X5 X5_MAX_ATOMIC X5_TOOL X6 a a2aUrl a2a_accepts a2a_status a_json_string a_number
  a_payer_without_the_money a_second_to_somebody_else a_word aborted about above absoluteSlot accept acceptIndexes
  accept_approval_as_transfer accept_dust accept_multiple_transfers accept_zero_transfers accepted
  accepted_noncanonical_amounts accepts accepts_empty accepts_no_list accessList account accounts action added address
  addressOf adopt advertise_unhandled advertised advice after afterMs after_a_false_signature after_a_lost_answer
  after_false_payments after_other_payments after_restart again against ageSeconds agent agreed alike all
  all_headers_bytes all_pass allow allow_extra_signers allow_int allow_nan allowance allowanceLeft allowed alone already
  already_processed also amount amountKey amount_no_number amounts amp amt anchor anonymise another_asset another_domain
  another_id another_network another_nonce another_origin another_payer_beside another_payment_with_its_nonce
  another_recipient another_signer another_site another_status_for another_token another_uri answer answered
  answered_402 answered_from_record answers answers_after_it any_signed_amount any_signed_network any_signed_recipient
  any_signed_token any_signer any_transfer_recipient apart apiVersion apos applicable applies approval_for_a_transfer
  arbitrum arbitrumone args arguments arguments_left_out argv arm armed arrayBuffer as asSent ask askIdElsewhere
  askMoreOffers askRefusedPayer asked asked_again asked_at asked_for asked_together asked_while_it_caught_up asked_with
  asks asset assetTransferMethod asset_without_code assets at atWork at_once at_s at_the_number atomic atomicUnits
  atomically attacker attackerBack attempts auth auth-hints authorities authorization authorization_less
  authorizedSigner authorized_network avalanche avalanchefuji b b1 b1errs b2 b2errs b3 b3errs back bad bad_kinds balance
  balanceFor bareId base base-sepolia base58 base64_not_json baseFeePerGas basemainnet basename basesepolia basis
  bazaarLint before before_a_block before_it behaves behind beside best between big binding block blockHash blockHeight
  blockNumber blockhash blocks bodies body bodyBytes body_amount body_bytes_read body_excerpt body_file body_network
  body_type body_x402Version boolean both_dear both_flows both_under_way bought bound braces branch branches breaks
  broke broken broken_signature broken_transport_credit budget buf builder-code burn_on_pending busy buyer buyer_facts
  by byMethod byProxy byQuery byShop byText by_check by_hand by_method by_query byte bytes bytes32 c cache-control
  cacheControl cache_control call callTimeoutMs called_again caller calls came can_settle cancel cancelled cap
  capabilities capped captureAuthorizer capture_output carried carry case cases catalogue catalogue_schema
  catalogue_sha256 cause cb ch chain chainId chain_asked chain_env chainless_domain change changed channel channelConfig
  channelId channelIdOf channelState charge charged charges cheap cheapBody cheapUrl cheap_went_through cheaper
  cheaper_at cheaper_body check check402 checkClientAbsurdPrice checkClientCancelled checkClientEchoesExtensions
  checkClientEndedOnArrival checkClientFlows checkClientHandles402 checkClientHeaderEncoding checkClientKeepsOrigin
  checkClientKeepsTerms checkClientKeepsTotal checkClientKeepsV2 checkClientLostAnswer checkClientOddChallenges
  checkClientOfferPolicy checkClientRedirect checkClientRejectsPaymentRequiredContent checkClientReportsPrice
  checkClientReportsReceipt checkClientResumes checkClientSecondAddress checkClientSignIn checkClientStopsPaying
  checkClientTinyPrice checkClientTrust checkClientUnknownScheme checkId checkMcpBuyer checkPaymentRequired check_fails
  check_passes checks checksAtWork child choose chosen chunks claimWaitMs claimed claims client clientError clientInfo
  clientTimeoutMs client_error clock close closeSync closed closes cmd code codes command commands commit commitment
  compared complete confirmationStatus confirmations connect connect_ex connection content content-length content-type
  contentType content_type contents context contractAddress control controlOk control_after control_again control_on_a
  control_status control_unpaid controls copies copy costsLess could_not_grade count counts crash crash_after
  crash_points createHash credential credit_on_error credits cron cross_request_replay cs cumulative cumulativeGasUsed
  current cursor cut cut_off cut_short cwd d d11 daemon dark data date dead deadline deadlineMs dear dearBody dearSays
  dearUrl dearer dearer_answered dearer_body decimals declared declared_flow declares_payment_identifier decode
  decodeHeader decodePaymentRequiredHeader decodePaymentResponseHeader decodePaymentSignatureHeader decoded decoys
  default delegationManager delegator deposit deprecated depth description dest detached detail devnet did differ
  different_payments differing differs difficulty digest digestOf dir dirname disagree disconnected doc domain domainOf
  done door double doubleTransaction drop dropped dual_field dual_field_extra dup_no_reason dup_same_reason
  dup_unlisted_reason duplicate duplicate_settlement e each earlier early ed25519 effect effectiveGasPrice effects
  effects_taken_back effects_url eip155 eip2612GasSponsoring either else elsewhere empty empty_authorization
  empty_object empty_then_valid encodePaymentRequiredHeader encodePaymentResponseHeader encodePaymentSignatureHeader
  encoding end ended endpoint ends ends_on_empty_authorization ends_on_null_payment enforced enough ensure_ascii entries
  entry env epilog epoch equals erc20ApprovalGasSponsoring erc3009Authorization err error errorReason error_above
  error_route errors escrow eth_blockNumber eth_call eth_chainId eth_gasPrice eth_getBalance eth_getBlockByHash
  eth_getBlockByNumber eth_getCode eth_getLogs eth_getTransactionByHash eth_getTransactionCount
  eth_getTransactionReceipt eth_maxPriorityFeePerGas eth_syncing ethereum ethereummainnet ethereumsepolia ev event
  events evidence exact exactOffer example exception exclusiveMaximum exclusiveMinimum execArgv execFileSync executable
  executed executed_after executed_before executed_delta execution_observed exercised exist_ok existsSync exitCode
  exit_code exit_code_note expectAnswer expected expecting expensive expensiveBody expirationTime expired expiresAt
  explain ext extension extension_echo_mismatch extensions extra extraData extra_required_signer f facilitator
  facilitator-supported facilitatorAddress facilitatorCallsSince facilitatorUrl facilitator_calls facilitator_calls_seen
  facilitator_env facilitator_is facilitators facts fail failClaimOf failed failed_call failed_claims failed_ids
  failed_settlement failing fails failure fallback_url false family far far_below fatal fault faultHook fault_hook
  faults faulty fd feature-set fee feePayer fee_payer_as_authority fee_payer_in_accounts fetch fetch402 fetchImpl
  fetchNoFollow fi field fields fifty_at_once file fileURLToPath fill final finalAfter finalLocation finalStatus
  final_status finalized finished first firstTx first_again first_attempt first_order_again first_release first_run
  first_status first_transaction first_use firsts fix fixUrl flag flags flow flows folder folders followed follows
  follows_from footer for for_an_hour force foreign foreign_host forged form format formatter_class forms forwarded
  found found_in found_instead free freeWayIn fresh freshPayload fresh_nonce from from_a_free_address from_cache frozen
  full full_url funnelFooter further g garbage_credit gas gasLimit gasPrice gasUsed gasUsedRatio generateKeyPairSync
  generated_at get getBalance getBlockHeight getEpochInfo getFeeForMessage getGenesisHash getHeader getHealth
  getLatestBlockhash getMinimumBalanceForRentExemption getRecentPrioritizationFees getSlot getVersion get_method get_pr
  get_status getaddrinfo gethostbyname gethostbyname_ex gets github gitlab give_up_after_error given goes goes_through
  good goodAnswer goods goodsArePrivate goodsAt goodsFrom goods_from got gradable grade grade_covers graded graded_as
  graded_by graded_in graded_in_both graded_on graded_without_it grades gt guard guard_credit_on_error
  guard_give_up_after_error guard_trust_any_status h hand handOn handedEnv handed_back handed_in handler handler_ran
  handsOver happens has hasSecondAddress hash head headHeader head_offers head_payment_required head_payment_response
  head_status header headerCause headerOf headerVal headerWithoutAccepted header_amount header_cause header_network
  header_only header_x402Version headers headersOf headersTooLarge held held_seconds help here hi hide high_s hint
  his_own_terms his_own_terms_in_the_payment holdFor holdTimer holds holdsCancel holdsExpiry holdsJob holdsLimit
  holdsOrder holdsOrigin holdsSpelling holdsTotal hollow home honest honestBack hook host hostOf host_header hostname
  how hs hsts html http http-message-signatures httpUrl http_500_empty http_500_no_authorization http_500_non_object
  http_accepts http_status https i id id_left_out id_on_another_request identical_valid ids ignoreBOM
  ignore_fee_payer_isolation ignore_transfer_method ignore_validity_window in inASession inCapitals inOne in_one_alone
  incomplete indent index info init initialize initialized inner innerInstructions input inputSchema input_type inside
  instead instruction instructions insufficient_funds interrupt invalidReason invalid_asset invalid_network
  invalid_payload invalid_payment_requirements invalid_scheme invalid_transaction_state invalid_x402_version is
  isDeposit isError isIP isIPv6 isInitialized isJson isLimit isLoopback isNative isNot isRedirect isTestNetwork isValid
  is_error issuedAt issued_at_in_future issued_at_too_old it item item_cheap items its its_own_failed itself job jobs
  join json jsonIn json_array json_empty_object json_false json_null json_null_members json_number json_string json_true
  jsonrpc just_over k keccak_256 kept key keywords_not_graded kill killCmd killed kind kinds kinds_total know known
  known_fault known_faults knowsNetworks kwargs l lamports landings lang large last lastValidBlockHeight last_again
  lasts late late_seconds late_success later laterMs latest lb least leave leaveOut leaves leaves_with_the_goods left
  leftAt left_out length lenient_amounts let_out letters library limit limitMs limit_ms line line_bytes line_end
  line_start lines links listed listens listing live live-GET-only live-unpaid localPort localhost location
  locationIsTheGoods location_handed_over location_is_the_goods location_not_followed log logIndex log_file log_sha256
  logs logsBloom look looked looked_at looks lookup loopback lost low lowS lstatSync lt m mainToken makeReport maker
  malformed malformed_empty malformed_fraction malformed_negative malformed_not_a_number malformed_offers
  malformed_then_valid manifest manifestSha256 manifest_sha256 manifests many marked matcher matches_live_offer max
  maxAmount maxAmountRequired maxAtomic maxClaimableAmount maxDeposit maxFeePerGas maxPriorityFeePerGas maxRequests
  maxTimeoutSeconds max_amount max_amount_atomic max_requests max_timeout_seconds maximum maximum_now maxsize may
  may_pay mcp mcp-paid mcp-protocol-version mcp-session-id mcp-tool mcp-tool-remote mcp-tool-unpaid mcp-unpaid me member
  memo memory mend mended mended_in message messageId meta metavar method methodDetail methods mimeType minDeposit
  minIntervalMs min_interval_s mine miner minimum mint missing missing_delegation_manager missing_delegator
  missing_permission_context mixHash mixedLetters mixed_letters mixes mkdirSync mode modes more more_starts most moved
  moves ms msg mute muteOn mutePair my_app my_client n name nameOfPayment named namedTransaction names namesAmount
  names_a_third names_a_third_after_402 names_a_third_after_500 names_a_time_to_retry names_id names_the_scheme needs
  needs_self_hosted net net_version network networkInterfaces network_a network_b network_filter networks neverRetries
  never_valid_reason new newPaymentId new_offer_after_no_clear_yes newer_version next no noAnswerOf noMaximum noWord
  noWordSaid no_accepted no_amount no_answer no_base64 no_chain_in_the_domain no_credential no_dup_cache
  no_facilitator_for_network no_memo_check no_offer no_pay_to no_payment no_payment_was_sent no_receipt
  no_recipient_signed no_signature no_verdict no_word no_word_from nobody node node_asked noes noesOfB non_caip2
  non_json non_object nonce none noneKnown none_at_all none_known not notApplicable notFromTheRecord notPaid notRead
  notTested not_applicable not_asked not_base64 not_cancelled not_cancelled_again not_checked not_confirmed not_graded
  not_graded_parts not_held not_json not_known not_offered not_reached not_read not_run not_seen not_sent not_sent_why
  not_settled not_tested not_written not_yet_valid note noteRequest notes nothing nothing_moved nothing_signed now
  nowhere null null_payment number o oa ob obj object observed occasion occasions of off off_loopback off_network offer
  offer-and-receipt offerOf offered offers offersNoTestNetwork offers_again offers_differ_in offline offset often ok
  ok11 old oldWords oldestBlock on onFirstByte onPaid onRequired onSettled onTop on_no_list on_the_list once once_more
  one oneBalance oneRoute one_after_the_other one_balance one_route one_signer_more one_unit_below one_unit_less only
  only_in only_in_openapi only_in_the_manifest open openSlot openSync openTransaction open_on_malformed openapi opened
  opener operatorPermission operator_permission optimism option options opts or order orders orders_url ordinary_offer
  origin originOf origins os other otherAmount other_amount other_answer_at other_answer_to other_command others out
  outcome outside outside_network over over_long over_max owed own own_origin own_origin_again owner owns p p15 p4 pad
  padding pagination paid paidAddress paidFor paidSays paid_address paid_attempts paid_cheap paid_expensive paid_for
  paid_operations paid_requests paid_route paid_status pair pairs pairsOf parallel parameterised params parentHash
  parseProof parse_constant parse_float parse_int parsed part parts pass passOn passed path pathToFileURL paths pattern
  patterns patterns_not_graded_because pay payTo payee payer payerAuthorizer payerOf payer_not_seen payload payment
  payment-identifier payment-required paymentFlow paymentPayload paymentRef paymentRequired paymentRequirements
  paymentResponse paymentServiceHint paymentUrl paymentWithoutAccepted payment_identifier payment_required_header
  payment_response payment_signature payments paymentsBetween payments_arrived payments_between paysForATime paysWithout
  paysWithoutTrust pays_for_a_time paywall pending pending_acknowledged pending_fail pending_ok pending_then_success
  pending_until_deadline pending_without_tx permission permissionContext permit2Authorization permit2_allowance_required
  permit2_invalid_nonce permitted phase pid piece pk place plan plus point points policy poll_interval polygon port
  postAloneHint pr preempted preempted_resend preflight price priceIsNoNumber price_named priced prices print
  private_goods probe probeAfterSale probeAgainElsewhere probeBehind probeBlockDepth probeBodyBinding probeChainProof
  probeDelivery probeDuplicateHeaders probeFlows probeItemBinding probePreempt probeRefusedEffects
  probeRefusedPaymentOrders probeRepeatedHeader probeReplicas probeSettleFault probeShutOut probeStatus probeStillSells
  probeToldPlainly probeUnpaidExecution problem problems probs processClient profile prog program promises proof
  properties protocolVersion proxy proxy_origin published publisher purchases put python pytrace q query question
  questions queue quot quoted quoted_text_sha256 r r20c r40 r47 r49 race ran randomBytes randomInt raw rawRequest
  reached read readAnswer readFileSync readFrom readGuardLog readSync read_at_block read_from read_in_part
  read_the_payers_terms readdirSync readlinkSync reads reads_to_the_end real realpathSync reason reason_told
  reasonless_invalid reasons rec receipt receiptsRoot received receiver receiverAuthorizer recentBlockhash recipient
  record recorder recursive redeem redemption_error redirect redirectDetail redirect_route redirects ref ref_type
  reference refs refundNonce refusal refuseDelivery refuseRoute refused refusedBeforeFacilitator refusedByService
  refusedCalls refusedNetwork refusedNote refused_address refused_by_service refused_payer refused_when_it_comes_again
  refuses refusesAll refusesDeposits refusesPayer refusesSettled refuses_payer registrationUrl rejected release releases
  releases_note remark remote remove removed rentEpoch repeat repeated repeated_payment replay_on_b repo report
  reportText reported reported_by reports repository req request request_body request_headers requests requestsOf
  requests_note requests_shared_with requests_with_a_payment required requiredSigners requirement res resend resent
  resolve resource resource-402 resource-402-method resource-GET-only resource-advertised resource-server
  resource-server-method resource-unpaid resourceUrl resources resources_status resp response rest restart restartCmd
  rests_on result results results_dir retiredFor retries retries_after retries_after_chain_failure retry retry-after
  retryAfter retry_after retry_after_confirm returnData returned returnsResponse returns_response
  returns_response_declared reused_payment reward rewritten right role room root round rounds route routeInit
  routeRedirect route_status routes row rows rows4 rpc_error rq rr rs rules run run1 run2 run3 run4 run_as run_at
  run_attempt run_id runner runs runtime s said saidNo sale sales salt same sameAmount sameAsset sameGoods sameNetwork
  sameOrigin same_members_at same_memo_new_tx same_nonce same_payment_identifier same_question saw says saysAllWentWell
  saysNotCharged saysYes sb scenarios schema scheme script search search_status second secondAddressEnv secondOrigin
  second_order second_run second_sells second_use seconds secp256k1 secrets seen seenByGet self-test self_reported
  seller seller_asked send sends sendto sent sentNow sent_after sent_again sent_by_verify sent_in sentence separator
  separators sequence serve serve_on_any_settle served server serverInfo servername serves service_asked session
  setServers settle settleAnswers settleCalls settleDelayMs settleStartMs settle_502 settle_503 settle_against_other
  settle_alone settle_asked settle_calls settle_calls_after_restart settle_calls_on_retry settle_failed settle_fault
  settle_for_another_offer settle_non_json settle_pending settle_preempted settle_refused settle_timeout
  settle_truncated settle_unanswered settled settledAt settledBefore settledFirst settled_after_the_answer
  settled_before_it settled_before_the_goods settled_by_the_first_call settled_on_abort settled_this_payment
  settled_when_the_second_run_ended settlement settlement_pending settlement_ref settlement_refused settlement_retry
  settlements settles settlesLate severity sha256 sha3Uncles shape shapes share shareUrl shared shell shop short shortOf
  shown shows sig sign-in-with-x signDigest signInOpensThePath signIns sign_in_opens_the_path sign_ins signal signature
  signatureSchemes signed signedBy signedDeposit signedExactPayload signedFor signedTransaction signedUpto signedVoucher
  signed_anew signed_in_all signed_network signed_to signed_token signed_value signer signers signsPayments silence
  silent silentControl simulate since site siwx siwx_cheap siwx_on_expensive size skipped sleep slot slotIndex
  slotsInEpoch slow small_letters smart_wallet_unexpected_signer socket sol solana solana-core solana-devnet
  solana_exact_kinds solana_v2_kinds solanadevnet solanamainnet sold soon sort_keys sound sound_beside sound_payment
  source sourceCommit source_commit source_owner space spawn spec spec_file spelling spellings spelt spender sponsor sr
  srv st stack stale standIn stand_in stand_in_does_not_have stands start startDouble startDoubleBeside startGroup
  startMockResource startOrigin startRetryServer start_new_session started starts starts_with statSync state stateDir
  stateFolder stateRoot statement status statusText status_429 status_500 status_route statuses stderr stdin stdio
  stdout step steps still still_failing stock_client stood stopped stopped_after stopped_by_the_check store_true
  stored_answer stranger stranger_beside strays stream streams strict string struct structured structuredContent
  structured_dear structured_error stuck_pending subscribe substituted_mint success success_before_final success_header
  successes successful_settles suite suite_version summary supply supported supportedAsked supportedChains sure surfaced
  svm_another_recipient svm_control syncBuiltinESMExports t tag tagMethod tags tail taken takenBack taken_whole takes
  target targets task tells templates term terms termsOf terms_changed terms_compared test testPayment
  test_p10_atomic_amount_mismatch test_p1_served_without_payment test_p2_missing_header test_p3_p4_p5_field_problems
  test_p6_header_budget test_p7_payment_flow_declared test_p9_example_matches_schema test_p9_example_type_mismatch
  test_p_all_pass_on_spec_example test_p_svm_needs_fee_payer test_p_v1_body_graded_as_v1 test_reference_passes_all
  test_s1_shape test_s2_non_caip2 test_s3_v1_name_in_v2 test_s4_bad_fee_payer test_s4_exact_network_signer_key
  test_s4_fee_payer_not_signer test_the_advice_counts_from_now test_twice_the_window_is_caught testnet_id tests text
  text_dear texts that the_buyer_again the_false_one the_false_ones the_fee_payer_in_an_instruction
  the_fee_payers_own_sol the_fee_payers_own_tokens the_full_price_beside_them the_payer_with_the_money
  the_same_payment_again the_sound_one them then there thing things third third_party_settlements this threw through
  thrown throws throws_route tier time timedOut timed_out timeout timeoutMs timeout_credit timer timestamp title to
  together token tokenAmount tokens told told_apart_by told_from_a_refusal too tool tools topics total totalClaimed
  totalDifficulty totalOfOneToken transaction transactionCount transactionHash transactionIndex transaction_named
  transaction_named_in transactions transactionsRoot transactions_named transfer transferDigest transfer_to transfers
  transport transport_error transport_retry traps tried tries trimTrailing true trust trust_any_status trust_asset
  trust_kind trust_network try twice twicePaid twice_as_long two twoBuyersOneNonce twoPrices two_buyers_one_nonce
  two_different_valid two_halves two_matching tx txHash txs type types u u1 u2 u3 uiAmountString uint256 unanswered
  unasked unchanged unchecked uncles undecodable undefined undo unexpectedExit unexpected_settle_error
  unexpected_verify_error unheard unit unitsConsumed unknown unknown_asset_transfer_method unknown_flow unknown_method
  unlike unpadded unpaid unpaidGetPaymentRequired unpaidGetStatus unpaidToolCall unpaid_after unpaid_goods_at
  unpaid_requests unpaid_run unpaid_status unread unreadable unrecognised_solana_ids unrecoverableForm unsaid unseen
  unsubscribe unsupported unsupported_network unsupported_scheme unsure until untilDone untold unusable upMs upstream
  upstreamFailed upstream_commit uptoPayload uri url urlStr url_sha256 urls us use useNonce used user-agent userAgent
  uses v v1 v1_body v1_kinds v1_names_in_v2 v2 v2_error_body v2_header v2_kinds v_0_1 valid validAfter validBefore
  validForSeconds valid_then_malformed validate value values variants vary vendor verdict verifies verify verifyHold
  verify_502 verify_against_other verify_asked verify_calls verify_commits verify_dropped verify_for_another_offer
  verify_non_json verify_refused verify_timeout verify_truncated verifyingContract version via visit voucher w w3 wait
  waitMs waited waited_for_a_block waited_ms waited_s waiting waits_for waits_for_blocks wallet want warn_above warning
  warnings warnings_by_design warns was way ways weather_report web3_clientVersion well went_through were what when
  when_the_service_says_yes_again where while_the_chain_was_late whitespace who whole why whyNotPaid whyNotSentTo
  whyNotTestNetwork whyRouteRefused whyUnsignable window wire with withFileTypes withPaymentId withShutOut
  with_a_foreign_resource with_the_same_id withdrawDelay withdrawRequestedAt withdrawal withdrawing within within_policy
  witness word wordless words work workflow_ref worse wrap write writeFileSync writeGuards written written_another_way
  written_by wrong wrong_flow x x-cache x-forwarded-host x-forwarded-proto x402 x402Version x402_body x402_client_guard
  x402_report_dir x402_share x402_status x402_version x402_waited_s x_forwarded_host x_payment y yParity yes yesAgain
  yet zero zero_matching
`.trim().split(/\s+/));
// XC-445 end

/** What this rule wrote itself, and the one before it. */
const MARK = /^(?:<(?:text|member [0-9]{1,6}), [0-9]{1,9} characters>|<number>|<truncated>|<redacted>|<url>|<host>|<ip>|<hex>|<base58>)$/;
const characters = (v: string): number => [...v].length;
const byLength = (v: string): string => `<text, ${characters(v)} characters>`;

/** A text of the suite's own without what it quotes: a word that no text of the suite has is replaced, one by one. */
function own(v: string): string {
  const tokens = v.replace(QUOTES, "$1: <quoted>").replace(QUOTED, "<quoted>").replace(URLS, "<url>").match(TOKENS) ?? [];
  const said = tokens.map((_, i) => i).filter((i) => /^[A-Za-z0-9_'-]/.test(tokens[i]) || (tokens[i][0] === "/" && tokens[i].length > 1));
  // A status or a count stands alone and is short. Numbers side by side are a card, a phone, a date or a key.
  const number = new Map(said.map((i) => [i, /[0-9]/.test(tokens[i]) && (tokens[i].match(/[A-Za-z]/g) ?? []).length < 3
    && tokens[i].toLowerCase() !== "x402" && !IS_WHOLE.test(tokens[i])]));
  const crowded = new Set(said.flatMap((a, n) => (n + 1 < said.length && number.get(a) && number.get(said[n + 1]) ? [a, said[n + 1]] : [])));
  const out = tokens.map((t, i) => {
    if (!number.has(i)) return [...t].map((c) => (PLAIN.has(c) ? c : "?")).join("");
    if (IS_WHOLE.test(t)) return t;
    if (crowded.has(i) || /^[0-9]{4,}$/.test(t)) return "<number>";
    const bare = t.replace(/^['-]+|['-]+$/g, "");
    return /^[0-9]+$/.test(t) || !bare || WORDS.has(bare) ? t : "<word>";
  });
  let size = 0; // cut between two words, never in one
  return out.filter((p) => (size += p.length) <= 300).join("");
}

const text = (v: string, member: string): string =>
  !v || KEEP.has(v) || VALUES.has(v) || NETWORK.test(v) || MARK.test(v) ? v : OWN.has(member) ? own(v) : byLength(v);

export function scrub(v: unknown, depth = 0, member = ""): unknown {
  if (depth > 8) return "<truncated>";
  if (typeof v === "string") return text(v, member);
  if (Array.isArray(v)) return v.slice(0, 10).map((x) => scrub(x === undefined ? null : x, depth + 1, member));
  if (v && typeof v === "object") {
    const o: Record<string, unknown> = {};
    Object.entries(v).filter(([, x]) => x !== undefined).forEach(([k, x], n) => {
      const known = MEMBERS.has(k) || MARK.test(k);
      o[known ? k : `<member ${n + 1}, ${characters(k)} characters>`] = scrub(x, depth + 1, known ? k : "");
    });
    return o;
  }
  // a number this long is somebody's id, and the two ports would write it differently
  if (typeof v === "number") return Math.abs(v) < 2 ** 53 ? (v === 0 ? 0 : v) : "<number>";
  return typeof v === "boolean" || v === null || v === undefined ? v : `<${typeof v}>`;
}

const loopback = (t: string): boolean => {
  try { return ["127.0.0.1", "localhost", "[::1]", "::1"].includes(new URL(t).hostname); } catch { return false; }
};

/** A handed-over report says something the suite never says. The message names the member and not its value. */
export class NotACase extends Error {}
function oneOf<T extends string>(v: T, known: ReadonlySet<string>, member: string): T {
  if (typeof v !== "string" || !known.has(v)) throw new NotACase(`this report can't become a case: its ${member} is not one that the suite writes`);
  return v;
}
function known(id: string): string {
  if (!Object.hasOwn(CATALOG, id)) throw new NotACase("this report can't become a case: the id of one of its checks is not in the catalogue");
  return id;
}

/** What whoever shares says of the stack: a package's name and a version, or a word from a list. Else its length. */
function cleanStack(stack: Stack): Stack {
  const out: Stack = {};
  for (const k of ["framework", "sdk", "sdk_version", "network", "language"] as const) {
    const v = stack[k];
    if (typeof v !== "string" || !v) continue;
    const ok = k === "sdk_version" ? VERSION_FORM.test(v) : k === "network" ? NETWORK.test(v)
      : k === "language" ? LANGUAGES.has(v.toLowerCase()) : PACKAGE.test(v);
    out[k] = ok ? v : byLength(v);
  }
  return out;
}

/** A corpus case that holds what the suite wrote, and of everything else its kind and its length. Passing checks are kept
 * (as status only) so the case shows what held. */
export function anonymise(report: Report, stack: Stack = {}): CorpusCase {
  const results = report.results.map((x) => {
    const id = known(checkId(String(x.check)));
    return { id, check: `${id} ${CATALOG[id].basis}`, status: oneOf(x.status, STATUSES, "status"),
      severity: oneOf(x.severity, SEVERITIES, "severity"), detail: x.pass ? null : scrub(x.detail) };
  });
  return {
    schema: "x402-conformance.case/1", tool_version: oneOf(report.version || VERSION, new Set([...VERSIONS, VERSION]), "version"),
    via: oneOf(report.via, new Set(VIAS), "entry point"), kind: oneOf(report.kind, KINDS, "kind"),
    target: loopback(report.target) ? "loopback" : "redacted", stack: cleanStack(stack),
    failed_ids: report.summary.failed_ids.map((i) => known(String(i))), results,
  };
}

/**
 * A link to the "corpus case" issue form, pre-filled with the anonymised case. The person opening it reads the case,
 * edits it if they want, and decides whether to submit. Returns null when nothing failed: only failures are cases.
 */
export function shareUrl(c: CorpusCase): string | null {
  if (!c.failed_ids.length) return null;
  const caseJson = JSON.stringify(c, null, 1);
  const q = new URLSearchParams({
    template: "corpus-case.yml",
    title: `[corpus] ${c.failed_ids.join(", ")} via ${c.via}${c.stack.framework ? ` on ${c.stack.framework}` : ""}`,
    labels: "corpus-case",
    via: c.via,
    checks: c.failed_ids.join(", "),
    stack: Object.entries(c.stack).map(([k, v]) => `${k}: ${v}`).join("\n"),
    // GitHub caps URLs at about 8 KB; a longer case is cut and the form asks for the full file to be attached.
    case: caseJson.length > 5000 ? caseJson.slice(0, 5000) + "\n... (cut; attach the full case file)" : caseJson,
  });
  return `${REPO}/issues/new?${q.toString()}`;
}

/** XC-447: the options of `probe` that would have run more checks on the same route. The command line alone is asked: whoever calls
 * the library picks the checks himself. */
export function leftOut(report: Report): string[] {
  const o = report.evidence?.options;
  if (!report.via.startsWith("cli") || !o || !(report.results ?? []).some((r) => checkId(r.check) === "R1")) return [];
  // --crash ends the server and starts it again, so it fits only where the run was told how
  return [["full", "--full"], ["retry", "--retry"], ...(o.started ? [["crash", "--crash"]] : [])]
    .filter(([k]) => o[k] === undefined).map(([, f]) => f);
}

/** Why a run with no failure still earns no badge, or null when it does: the badge needs a completed run in which at
 * least one check passed and none failed or was unsupported. A run that checked nothing passed nothing. */
export function whyNoBadge(report: Report): string | null {
  const rs = report.results ?? [];
  const passed = rs.filter((r) => r.pass && r.status === "pass").length;
  const unsupported = rs.filter((r) => r.status === "unsupported").length;
  const na = rs.filter((r) => r.status === "not_applicable").length;
  if (report.error) return `the run did not complete (${report.error})`;
  if (!rs.length) return "no check ran";
  if (!passed) return `no check passed (${unsupported} unsupported, ${na} not applicable)`;
  if (unsupported) return `${unsupported} check(s) unsupported, so the run is not a full pass`;
  const left = leftOut(report);
  if (left.length) return `${passed} checks passed, and this was the short run. Not run: ${left.join(", ")}. Run it again with them`;
  return standing(warningsOf(rs)) || null;   // XC-483: no badge beside a warning
}

/** XC-483: how many warnings stand and on which checks, for the closing line; "" when none does. */
export function standing(warnings: Warning[]): string {
  if (!warnings.length) return "";
  const ids = [...new Set(warnings.map((w) => w.check))].join(", ");
  return warnings.length === 1 ? `1 warning stands (${ids}), in its line above` : `${warnings.length} warnings stand (${ids}), each in its line above`;
}

/** XC-483: what the closing line adds after a failure. "Beside it" are the warnings that stand in a result's detail, whichever check
 *  carries them. A failed check that is itself of warning severity is no warning BESIDE the failure: the two are the one thing, and it
 *  is said as what it is, once. */
export function besideAFailure(results: Parameters<typeof warned>[0]): string {
  const found = warned(results);
  const others = found.filter((w) => !w.itself);
  const own = [...new Set(found.filter((w) => w.itself).map((w) => w.check))];
  return (others.length ? ` Beside it: ${standing(others)}.` : "")
    + (own.length === 1 ? ` ${own[0]} is of warning severity: it fails no run, and its line stands above.`
      : own.length ? ` ${own.join(", ")} are of warning severity: they fail no run, and their lines stand above.` : "");
}

/** XC-483: each warning of a run in one line, with its check's id: they stand before the closing line. */
export const warningLines = (warnings: Warning[]): string[] => warnings.map((w) => `WARNING ${w.check}: ${w.warning}`);

/** Whether a check failed that is not of warning severity: a warning fails no run, whatever its status says. */
export const failsTheRun = (results: { pass: boolean; status?: string; severity?: string }[]): boolean =>
  results.some((r) => r.severity !== "warning" && (r.status ?? (r.pass ? "pass" : "fail")) === "fail");

/** The footer every integration prints after a run: the corpus, how to contribute, and the badge. */
export function funnelFooter(report: Report, subject?: unknown): string {
  const lines = [`x402-conformance ${report.version} via ${report.via}. Corpus of known x402 failures: ${LINKS.corpus}`];
  const noBadge = whyNoBadge(report);
  // XC-483: a warning is seen. Each stands in a line of its own BEFORE the closing line, and the closing line counts them, whatever
  // else it says; while one stands no badge is offered. No verdict and no exit code moves by it.
  const warnings = warningsOf(report.results ?? []);
  const stands = standing(warnings);
  lines.push(...warningLines(warnings), ...faultLines(report.results ?? []));   // XC-479: and each sentence of the known faults
  if (failsTheRun(report.results ?? [])) {
    lines.push(`Share this failure as an anonymised corpus case (opt-in, reviewed by you first): re-run with --share, or ${LINKS.contribute}`
      + besideAFailure(report.results ?? []));
  } else if (noBadge === stands && stands) {
    lines.push(`No badge: ${stands}. A warning fails no run: the verdict and the exit code are what they are without it. Read it before you ship.`);
  } else if (noBadge) lines.push(`No badge: ${noBadge}.` + (stands ? ` And ${stands}.` : ""));
  else lines.push(`All checks passed. Add the badge to your README: ${LINKS.badge}`);
  if (report.verdict === "pass") lines.push(PASS_IS_NOT_THE_END, ...report.not_tested.map((t) => `  - ${t}`));
  if (report.known_faults) lines.push(...closingFaults(report.known_faults));
  lines.push(`Using it from other stacks: ${LINKS.using}`,
    repeatable(report.kind, report.results.map((r) => r.check), subject, String(report.evidence?.options.method ?? "GET")) ? CI_LINE : CI_NONE);
  return lines.join("\n");
}
