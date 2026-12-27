"""Command line.

    x402conf live <facilitator-base-url> ... [--evidence DIR] [--fail-on-error]   S0-S4, GET /supported only
    x402conf resource <paid-url> ... [--fail-on-error] [--share] [--well-known]   P1-P7 and P9, one unpaid GET per URL
             [--method POST --body FILE]                                         (or one POST with the body, XC-145; off
                                                                                  loopback with --operator-permission);
             [--malformed-header] [--unpaid-head --operator-permission REF]      P10 with --well-known; R24 (one unpaid
                                                                                  GET per malformed value); R16a (one unpaid
                                                                                  HEAD)
    live and resource take --min-interval SECONDS (default 5, live targets only) and --max-requests N
    x402conf offline                                                F1-F24, F3a, F14a and S5 on the reference and faulty doubles
    x402conf devnet [--faults] [--evidence DIR] ...                  F1-F6 over real /verify and /settle on Solana devnet
    x402conf ci-file --from REPORT.json [--gitlab]                   the CI file that repeats the kind of run a report is of
    x402conf report [--dir DIR] [--sarif FILE] [--junit FILE] [--fail-on-error]   SARIF 2.1.0 and JUnit XML

Exit codes: 0 done (and, with --fail-on-error, no error-severity check failed); 1 an error-severity check failed
(offline always; live, resource and report only with --fail-on-error); 2 usage or configuration error, report found
no results JSON, or NOTHING WAS GRADED: no check of the run ended as pass or fail (the report is written all the same). A
failure goes first, with 1; then 3, where --fail-on-unsupported was given and a check is unsupported; then this 2."""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import ipaddress
import json
import os
import platform
import re
import shlex
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final
from xml.sax.saxutils import escape, quoteattr

from . import __version__, openapi_note, signed_report
from . import advertised as AD
from . import ci_file as CF
from . import compare as CMP
from . import evidence as EV
from . import external as EXT
from . import facilitator_command as FC
from . import harness as H
from . import known_faults as KF
from . import mock as M
from . import one_shape as SHAPE
from . import pacing as PG
from . import spec as S
from . import start_option as ST
from . import verdict as VD
from . import watch as W
from .buyer_facts import buyer_facts
from .discovery import P10, manifest_lines, manifests_asked, same_origin, well_known_url
from .fix_page import fix_url, fixes

REPO = "https://github.com/atsp-protocol/x402-conformance"
LINKS = {
    "repo": REPO,
    "fixes": fixes(),
    "corpus": f"{REPO}/tree/main/corpus",
    "contribute": f"{REPO}/issues/new?template=corpus-case.yml",
    "using": f"{REPO}/blob/main/docs/USING.md",
    "ci_file": f"{REPO}/blob/main/docs/USING.md#from-a-run-to-your-own-ci",
    "badge": "[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with-x402--conformance-2ea44f)]"
             f"({REPO})",
}


# XC-375: the last line of every report a person reads, the same words as CI_LINE in ts/src/report.ts
CI_LINE = "Repeat this run in your own CI: x402conf ci-file --from REPORT.json writes the file"
CI_NONE = "Repeat this run in your own CI with the same command: x402conf ci-file has no file for this kind of run"


# ---------------- the shared report and the opt-in corpus case ----------------
# The same report (x402-conformance.report/1) and case (x402-conformance.case/1) as ts/src/report.ts and
# ts/src/corpus.ts. corpus/fixtures holds one report and the case both languages must derive from it.
def _labels(check: str) -> dict[str, str]:
    """Evidence v2 labels for the shared report, the same as normalise() in ts/src/report.ts."""
    e = S.CATALOG.get(check.split(" ")[0])
    return {"profile": str(e["profile"]), "basis": str(e["basis"])} if e else {}


def _warned(results: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, bool]]:
    """Every warning of a run as (the check's id, the sentence, whether it IS a failed check of warning severity)."""
    out: list[tuple[str, str, bool]] = []

    def add(check: str, said: object, itself: bool = False) -> None:
        warning = " ".join(said.split()) if isinstance(said, str) else ""
        if warning and not any((check, warning) == (c, w) for c, w, _ in out):
            out.append((check, warning, itself))

    for r in results:
        name = str(r.get("check", ""))
        cid = name.split(" ")[0].rstrip(":")
        if S.retired_for(cid) is not None:
            continue
        d = r.get("detail")
        detail: Mapping[str, Any] = d if isinstance(d, Mapping) else {}
        status = r.get("status") or ("pass" if r.get("pass") else "fail")
        if r.get("severity") == "warning" and status == "fail":
            problems = detail.get("problems")
            first = problems[0] if isinstance(problems, list) and problems else None
            error = detail.get("error")
            add(cid, error if isinstance(error, str) and error else first if isinstance(first, str) and first
                else f"{name.partition(' ')[2]}: this did not hold", True)
        add(cid, detail.get("warning"))
        listed = detail.get("warnings")
        for w in listed if isinstance(listed, list) else []:
            add(cid, w if isinstance(w, str) else w.get("warning") if isinstance(w, Mapping) else None)
    return out


def warnings_of(results: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """XC-483: every warning that a run's results carry, in the results' order, each in one line: the check's id and the
    suite's own sentence. Three shapes count: a check of warning severity that FAILED (its own sentence: its error, else
    its first problem, else its title); a line `warning` in a result's detail; and each entry of `warnings` there, a
    sentence or an object that holds one. A note is no warning. A check of warning severity that was not graded (not run,
    unsupported, not applicable) is none by its severity; a `warning` that such a result carries in its detail is one.
    The result of a deprecated check decides nothing. The same rule as warningsOf() in ts/src/report.ts: the Action's
    summary reads Node's results with this one."""
    return [{"check": c, "warning": w} for c, w, _ in _warned(results)]


def counted_warnings(warnings: Sequence[Mapping[str, str]]) -> str:
    """XC-483: how many warnings stand and on which checks: "1 warning stands (P4)"; "" when none does."""
    if not warnings:
        return ""
    ids = ", ".join(dict.fromkeys(w["check"] for w in warnings))
    return f"1 warning stands ({ids})" if len(warnings) == 1 else f"{len(warnings)} warnings stand ({ids})"


def standing(warnings: Sequence[Mapping[str, str]]) -> str:
    """XC-483: the same for a closing line, which has the warnings' own lines above it; "" when none stands."""
    count = counted_warnings(warnings)
    return count and count + (", in its line above" if len(warnings) == 1 else ", each in its line above")


def beside_a_failure(results: Sequence[Mapping[str, Any]]) -> str:
    """XC-483: what the closing line adds after a failure. 'Beside it' are the warnings that stand in a result's detail,
    whichever check carries them. A failed check that is itself of warning severity is no warning BESIDE the failure: the
    two are the one thing, and it is said as what it is, once."""
    found = _warned(results)
    others = [{"check": c, "warning": w} for c, w, itself in found if not itself]
    own = list(dict.fromkeys(c for c, _, itself in found if itself))
    said = f" Beside it: {standing(others)}." if others else ""
    if own:
        said += (f" {own[0]} is of warning severity: it fails no run, and its line stands above." if len(own) == 1 else
                 f" {', '.join(own)} are of warning severity: they fail no run, and their lines stand above.")
    return said


SAID_WARNINGS: list[str] = []   # the checks whose warnings this command printed


def warning_lines(warnings: Sequence[Mapping[str, str]]) -> list[str]:
    """XC-483: each warning of a run in one line, with its check's id: they stand before the closing line. Every command
    prints its warnings through here, so this is where --fail-on-warning learns that one stands."""
    SAID_WARNINGS.extend(w["check"] for w in warnings)
    return [f"WARNING {w['check']}: {w['warning']}" for w in warnings]


def whole_text(doc: Mapping[str, Any]) -> str:
    """The text of a run's whole document as `resource` and `live` print it: its members by the alphabet, as before, and
    XC-483: the member `warnings` FIRST when there is one, above everything a reader would have to look through."""
    rest = json.dumps({k: v for k, v in doc.items() if k != "warnings"}, indent=1, sort_keys=True)
    if not doc.get("warnings"):
        return rest
    first = json.dumps({"warnings": doc["warnings"]}, indent=1, sort_keys=True)
    if rest == "{}":
        return first
    return first[:first.rindex("\n}")] + ",\n" + rest[rest.index("{\n") + 2:]


def said_warnings(prog: str, warnings: Sequence[Mapping[str, str]]) -> None:
    """XC-483, for a command that has no closing line of its own: each warning in one line on stderr, with the address it
    is about where the run had several, and then how many stand."""
    several = len({w.get("target") for w in warnings}) > 1
    for w, line in zip(warnings, warning_lines(warnings), strict=True):
        print(line + (f" [{w['target']}]" if several and w.get("target") else ""), file=sys.stderr)
    if warnings:
        print(f"{prog}: {standing(warnings)}. A warning fails no run.", file=sys.stderr)


def make_report(kind: str, target: str, checks: list[dict[str, Any]], via: str | None = None,
                error: str | None = None, options: Mapping[str, Any] | None = None,
                log: tuple[str, str] | None = None, facts: dict[str, Any] | None = None) -> dict[str, Any]:
    rs = [{"check": c["check"], "pass": bool(c["pass"]), "status": c.get("status") or ("pass" if c["pass"] else "fail"),
           "severity": c.get("severity", "error"), "detail": c.get("detail"), **_labels(c["check"]),
           **VD.said(c["check"], c.get("status") or ("pass" if c["pass"] else "fail"))}
          for c in map(S.shown, checks)]
    rs = KF.with_faults(rs, __version__)   # XC-479: beside a line that this release is known to have wrong
    counted = [r for r in rs if S.retired_for(r["check"].split(" ")[0]) is None]
    failed = [r for r in rs if not r["pass"] and r["status"] not in ("unsupported", "not_applicable", "not_run")]
    na = [r["check"].split(" ")[0] for r in counted if r["status"] == "not_applicable"]
    retired = [r["check"].split(" ")[0] for r in rs if r not in counted]
    way, run_at = via or H.via(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    warned = warnings_of(rs)
    out: dict[str, Any] = {
        # XC-483: every warning of the run, restated so that it is read FIRST: the first member when one stands, absent when
        # none does
        **({"warnings": warned} if warned else {}),
        "schema": "x402-conformance.report/1", "tool": "x402-conformance", "version": __version__,
        "via": way, "kind": kind, "run_at": run_at, "target": target,
        "evidence": EV.block(rs, target, way, run_at=run_at, options=options, log=log),
        # XC-407: in a report about a paid route, what a buyer's program acts on; `facts` when the run has made it already
        **({"buyer_facts": facts or buyer_facts(rs)} if kind in ("resource-402", "resource-server") else {}), "results": rs,
        "summary": {"checks": len(counted), "failed": len(failed), "failed_ids": [r["check"].split(" ")[0] for r in failed],
                    "unsupported": any(r["status"] == "unsupported" for r in rs), **({"not_applicable": na} if na else {}),
                    **({"deprecated": retired} if retired else {})},
        **VD.members(kind, counted, error), "known_faults": KF.member([__version__]), "links": LINKS}
    if error:
        out["error"] = error
    return out


# XC-445: what a shared case may hold. The rule is turned round: a text is kept when the suite wrote it, and everything
# else is replaced by its kind and its length. The same lists and the same steps stand in ts/src/corpus.ts.
_KEEP = frozenset({"EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
                   "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "0x036CbD53842c5426634e7929541eC2318f3dCF7e"})
_NETWORK = re.compile(r"eip155:[0-9]{1,12}|solana:(?:EtWTRABZaYq6iMfeYKouRu166VU2xqa1|5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp|"
                      r"4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z)|sui:(?:mainnet|testnet|devnet)")
# Members whose text the suite writes. Whatever a server's answer can put into one goes through _own() below.
_OWN = frozenset("""after_restart_outcome answer asked_for basis crash_after ended error first_attempt fix graded_by holds
    never_valid_reason not_seen note outcome problem problems reason role payment_identifier cause sent sequence shape
    term why""".split())
# Values that mean the same everywhere: kept under any known member, and nothing beside them.
_VALUES = frozenset("""exact upto escrow upfront authorization batch-settlement deposit claim refund GET HEAD POST PUT PATCH
    DELETE OPTIONS pass fail warn unsupported not_applicable not_run error warning v1 v2 http mcp a2a USDC
    PAYMENT-SIGNATURE PAYMENT-REQUIRED
    PAYMENT-RESPONSE X-PAYMENT X-PAYMENT-RESPONSE payment-identifier sign-in-with-x bazaar dict list str int float bool NoneType
    true false null generated {}
    settlement_pending duplicate_settlement insufficient_funds invalid_payload invalid_payment_requirements invalid_asset
    invalid_network invalid_scheme unsupported_scheme invalid_x402_version unexpected_verify_error unexpected_settle_error
    invalid_exact_evm_payload_signature invalid_exact_evm_payload_authorization_value
    invalid_exact_evm_payload_recipient_mismatch
    invalid_exact_evm_payload_authorization_valid_after invalid_exact_evm_payload_authorization_valid_before
    invalid_transaction_state""".split())
_VERSIONS = frozenset("""0.1.0 1.0.0 1.0.1 1.1.0 1.2.0 1.2.1 1.3.0 1.3.1 1.4.0 1.5.0 1.6.0 1.7.0 1.7.1 1.7.2 1.8.0
    2.0.0 2.1.0 2.2.0""".split())
_VIAS = frozenset("""cli-ts cli-py action testing vitest jest node-test mcp ai-sdk langchain pytest docker gitlab library
    http""".split())
_KINDS = frozenset("resource-402 resource-server facilitator-supported self-test client discovery agent".split())
_STATUSES = frozenset("pass fail unsupported not_applicable not_run".split())
_SEVERITIES = frozenset({"error", "warning", "info"})
_LANGUAGES = frozenset("typescript javascript python go java rust ruby php csharp kotlin swift elixir".split())
_PACKAGE = re.compile(r"(?=.{1,40}(?:$|[ @]))(?:@[a-z0-9][a-z0-9-]*/)?[a-z][a-z0-9_-]*(?:\.js)?(?:[ @]v?%s)?" % (
    _V := r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,2}(?:-?(?:alpha|beta|rc|canary|dev|post|a|b)\.?[0-9]{0,6})?"), re.I | re.A)
_VERSION = re.compile("v?" + _V, re.A)
# In a sentence: a known network and a section of the specification are one word each.
_WHOLE = (r"eip155:(?:%s)(?![0-9])|solana:(?:EtWTRABZaYq6iMfeYKouRu166VU2xqa1|5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp)|"
          r"V[12] (?:[4-9]|1[01])(?:\.[1-9]){0,2}(?![0-9.]*[0-9])")
_WHOLE %= ("1|10|56|97|137|8453|42161|42220|43113|43114"
           "|80002|84532|421614|5042002|11155111")
_WORD = r"(?:/[A-Za-z0-9_'.%~-]+){2,}|[A-Za-z0-9_'-]+(?:[.@][A-Za-z0-9_'-]+)+|[A-Za-z0-9_'-]+"   # a path, a dotted name: one
_TOKEN = re.compile(rf"{_WHOLE}|{_WORD}|[^A-Za-z0-9_'-]", re.S)
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S*")
_PLAIN = frozenset(" .,:;()[]<>=+*/%!?{}$@#&|\n")
# What follows one of these is somebody else's sentence; so is what stands in double quotes or backticks.
_QUOTES = re.compile(r"\b(raised [A-Za-z]+|no answer(?: to [a-z ]+)?|failed|could not (?:complete|start)): .*", re.S | re.I)
_QUOTED = re.compile(r"\"[^\"]*\"|`[^`]*`", re.S)


# XC-445, written by tools/corpus_build.py --words: the words and members' names of the suite's results
_WORDS = frozenset("""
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
""".split())
_MEMBERS = frozenset("""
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
""".split())
# XC-445 end


_MARK = re.compile(r"<(?:text|member [0-9]{1,6}), [0-9]{1,9} characters>|<number>|<truncated>|"
                   r"<redacted>|<url>|<host>|<ip>|<hex>|<base58>")   # what this rule wrote, and the one before it


def _length(v: str) -> str:
    return f"<text, {len(v)} characters>"


def _own(v: str) -> str:
    """A text of the suite's own without what it quotes: a word that no text of the suite has is replaced, one by one."""
    tokens = _TOKEN.findall(_URL.sub("<url>", _QUOTED.sub("<quoted>", _QUOTES.sub(r"\1: <quoted>", v))))
    said = [i for i, t in enumerate(tokens) if len(t) > 1 or re.match(r"[A-Za-z0-9_'-]", t)]
    # A status or a count stands alone and is short. Numbers side by side are a card, a phone, a date or a key.
    number = {i: bool(re.search(r"[0-9]", tokens[i])) and len(re.findall(r"[A-Za-z]", tokens[i])) < 3
              and tokens[i].lower() != "x402" and not re.fullmatch(_WHOLE, tokens[i]) for i in said}
    crowded = {i for a, b in zip(said, said[1:], strict=False) if number[a] and number[b] for i in (a, b)}
    out = []
    for i, t in enumerate(tokens):
        if i not in number:
            out.append("".join(c if c in _PLAIN else "?" for c in t))
        elif re.fullmatch(_WHOLE, t):
            out.append(t)
        elif i in crowded or (re.fullmatch("[0-9]+", t) and len(t) > 3):
            out.append("<number>")
        else:
            out.append(t if re.fullmatch("[0-9]+", t) or not t.strip("'-") or t.strip("'-") in _WORDS else "<word>")
    sizes = [sum(len(p) for p in out[:n + 1]) for n in range(len(out))]   # cut between two words, never in one
    return "".join(p for p, size in zip(out, sizes, strict=True) if size <= 300)


# In a warning's sentence: a value in quotes, an amount in single quotes, an EVM network, and what DEAD_PAY_TO says
_IN_WARNING = re.compile("|".join([r'"(?:[^"\\]|\\.)*"', r"'[0-9][0-9.eE+-]{0,63}'", r"eip155:[0-9]{1,12}(?![^\s,;.)])",
                                   *(re.escape(why) for table in H.DEAD_PAY_TO.values() for why in table.values())]))


def public_warning(sentence: str) -> str:
    """A warning's sentence for a text that may stand in a public issue (watch): the suite's own words, a seller's value in
    the plain form such a value has, and any other one as a mark. With plain values it is the sentence itself."""
    def value(quoted: str) -> str | None:
        try:
            return W.shown(json.loads(quoted))
        except ValueError:   # quotes that a seller wrote, and not ours
            return W.shown(quoted)

    out, end = [], 0
    for m in _IN_WARNING.finditer(sentence):
        out += [_own(sentence[end:m.start()]), f'"{value(m[0])}"' if m[0][0] == '"' else m[0]]
        end = m.end()
    return "".join([*out, _own(sentence[end:])])


def _text(v: str, member: str) -> str:
    if not v or v in _KEEP or v in _VALUES or _NETWORK.fullmatch(v) or _MARK.fullmatch(v):
        return v
    return _own(v) if member in _OWN else _length(v)


def _members(v: dict[str, Any]) -> list[tuple[str, Any]]:
    """In the order a JavaScript object has them: whole numbers first, by size."""
    whole = [k for k in v if re.fullmatch(r"0|[1-9][0-9]{0,9}", str(k)) and int(k) < 2**32 - 1]
    return [(k, v[k]) for k in (*sorted(whole, key=int), *(k for k in v if k not in whole))]


def scrub(v: Any, depth: int = 0, member: str = "") -> Any:
    if depth > 8:
        return "<truncated>"
    if isinstance(v, str):
        return _text(v, member)
    if isinstance(v, list | tuple):
        return [scrub(x, depth + 1, member) for x in v[:10]]
    if isinstance(v, dict):
        out: dict[str, Any] = {}
        for n, (k, x) in enumerate(_members(v), 1):
            known = str(k) in _MEMBERS or bool(_MARK.fullmatch(str(k)))
            name = str(k) if known else f"<member {n}, {len(str(k))} characters>"
            out[name] = scrub(x, depth + 1, str(k) if known else "")
        return out
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int | float):
        if not abs(v) < 2**53:   # a number this long is somebody's id, and the two ports would write it differently
            return "<number>"
        return int(v) if v == int(v) else v
    return f"<{type(v).__name__}>"


def _loopback(target: str) -> bool:
    host = urllib.parse.urlsplit(target).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host) in (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))
    except ValueError:
        return False


class NotACase(ValueError):
    """A handed-over report says something the suite never says. The message names the member and not its value."""


def _one_of(v: Any, known: frozenset[str], member: str) -> str:
    if not isinstance(v, str) or v not in known:
        raise NotACase(f"this report can't become a case: its {member} is not one that the suite writes")
    return v


def _stack(stack: dict[str, str] | None) -> dict[str, str]:
    """What whoever shares says of the stack: a package's name and a version, or a word from a list. Else its length."""
    out: dict[str, str] = {}
    for k in ("framework", "sdk", "sdk_version", "network", "language"):
        v = (stack or {}).get(k)
        if not isinstance(v, str) or not v:
            continue
        ok = {"sdk_version": bool(_VERSION.fullmatch(v)), "network": bool(_NETWORK.fullmatch(v)),
              "language": v.lower() in _LANGUAGES}.get(k, bool(_PACKAGE.fullmatch(v)))
        out[k] = v if ok else _length(v)
    return out


def anonymise(report: dict[str, Any], stack: dict[str, str] | None = None) -> dict[str, Any]:
    """A corpus case that holds what the suite wrote, and of everything else its kind and its length. Sends nothing."""
    results = []
    for r in report["results"]:
        cid = str(r["check"]).split(" ")[0]
        if cid not in S.CATALOG:
            raise NotACase("this report can't become a case: the id of one of its checks is not in the catalogue")
        results.append({"id": cid, "check": f"{cid} {S.CATALOG[cid]['basis']}",
                        "status": _one_of(r["status"], _STATUSES, "status"),
                        "severity": _one_of(r["severity"], _SEVERITIES, "severity"),
                        "detail": None if r["pass"] else scrub(r["detail"])})
    failed = [str(i) for i in report["summary"]["failed_ids"]]
    if any(i not in S.CATALOG for i in failed):
        raise NotACase("this report can't become a case: the id of one of its checks is not in the catalogue")
    return {"schema": "x402-conformance.case/1",
            "tool_version": _one_of(report.get("version") or __version__, _VERSIONS | {__version__}, "version"),
            "via": _one_of(report["via"], _VIAS, "entry point"), "kind": _one_of(report["kind"], _KINDS, "kind"),
            "target": "loopback" if _loopback(report["target"]) else "redacted", "stack": _stack(stack), "failed_ids": failed,
            "results": results}


def share_url(case: dict[str, Any]) -> str | None:
    """A link to the pre-filled corpus case issue form, or None when nothing failed. A person submits it, or not."""
    if not case["failed_ids"]:
        return None
    text = json.dumps(case, indent=1)
    if len(text) > 5000:
        text = text[:5000] + "\n... (cut; attach the full case file)"
    fw = case["stack"].get("framework")
    q = {"template": "corpus-case.yml",
         "title": f"[corpus] {', '.join(case['failed_ids'])} via {case['via']}" + (f" on {fw}" if fw else ""),
         "labels": "corpus-case", "via": case["via"], "checks": ", ".join(case["failed_ids"]),
         "stack": "\n".join(f"{k}: {v}" for k, v in case["stack"].items()), "case": text}
    return f"{REPO}/issues/new?" + urllib.parse.urlencode(q)


def why_no_badge(report: dict[str, Any]) -> str | None:
    """Why a run with no failure still earns no badge, or None when it does: the badge needs a completed run in which at
    least one check passed and none failed or was unsupported. A run that checked nothing passed nothing. The same rule
    as whyNoBadge() in ts/src/corpus.ts."""
    rs = report.get("results") or []
    passed = sum(1 for r in rs if r.get("pass") and r.get("status", "pass") == "pass")
    unsupported = sum(1 for r in rs if r.get("status") == "unsupported")
    na = sum(1 for r in rs if r.get("status") == "not_applicable")
    if report.get("error"):
        return f"the run did not complete ({report['error']})"
    if not rs:
        return "no check ran"
    if not passed:
        return f"no check passed ({unsupported} unsupported, {na} not applicable)"
    if unsupported:
        return f"{unsupported} check(s) unsupported, so the run is not a full pass"
    return standing(warnings_of(rs)) or None   # XC-483: no badge beside a warning


def fails_the_run(results: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a check failed that is not of warning severity: a warning fails no run, whatever its status says."""
    return any(r.get("severity") != "warning" and (r.get("status") or ("pass" if r.get("pass") else "fail")) == "fail"
               for r in results)


def funnel_footer(report: dict[str, Any]) -> str:
    lines = [f"x402-conformance {report['version']} via {report['via']}. Corpus of known x402 failures: {LINKS['corpus']}"]
    for r in report["results"]:  # XC-404: a pass that left something uncompared says so beside its check
        if r["check"].split(" ")[0] == "P10" and isinstance(r["detail"], dict) and r["detail"].get("note"):
            lines.append(f"P10 ({r['status']}), note: {r['detail']['note']}")
    no_badge = why_no_badge(report)
    # XC-483: a warning is seen. Each stands in a line of its own BEFORE the closing line, and the closing line counts
    # them, whatever else it says; while one stands no badge is offered. No verdict and no exit code moves by it.
    warned = warnings_of(report.get("results") or [])
    stands = standing(warned)
    lines += warning_lines(warned)
    lines += KF.lines(report.get("results") or [])   # XC-479: and each sentence of the known faults
    if fails_the_run(report.get("results") or []):
        lines.append("Share this failure as an anonymised corpus case (opt-in, reviewed by you first): re-run with "
                     f"--share, or {LINKS['contribute']}" + beside_a_failure(report.get("results") or []))
    elif stands and no_badge == stands:
        lines.append(f"No badge: {stands}. A warning fails no run: the verdict and the exit code are what they are "
                     "without it. Read it before you ship.")
    elif no_badge:
        lines.append(f"No badge: {no_badge}." + (f" And {stands}." if stands else ""))
    else:
        lines.append(f"All checks passed. Add the badge to your README: {LINKS['badge']}")
    if report.get("verdict") == "pass":
        lines += [VD.PASS_IS_NOT_THE_END, *(f"  - {t}" for t in report["not_tested"])]
    if report.get("known_faults"):
        lines += KF.closing(report["known_faults"])
    lines.append(f"Using it from other stacks: {LINKS['using']}")
    ev = report.get("evidence")
    options = ev.get("options") if isinstance(ev, dict) else None
    again = CF.repeatable(report["kind"], [r["check"] for r in report["results"]], report.get("subject"),
                          str((options or {}).get("method") or "GET"))
    lines.append(CI_LINE if again else CI_NONE)
    return "\n".join(lines)


def write_cases(reports: list[dict[str, Any]], directory: str = ".") -> list[tuple[str, str | None]]:
    """--share: one anonymised case file per report, and the link to submit each failing one. Nothing is sent."""
    out = []
    for i, rep in enumerate(reports):
        case = anonymise(rep)
        path = os.path.join(directory, f"x402-conformance-case-{rep['kind']}-{i + 1}.json")
        with open(path, "w") as f:
            f.write(json.dumps(case, indent=1) + "\n")
        out.append((path, share_url(case)))
    return out


class MalformedResults(ValueError):
    """A results file that is not JSON (a crashed or truncated write) or not of the shape the suite writes."""

    def __init__(self, problems: list[tuple[str, str]]) -> None:
        self.problems = problems
        super().__init__("; ".join(f"{n}: {w}" for n, w in problems))


def with_reports(rows: list[dict[str, Any]], reports: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """XC-447: each address of a run is a report of its own, as corpus/report.schema.json asks: its members are added beside
    those that were there. What comes back stands at the top: the words for the whole run, worked out from all its addresses."""
    for row, rep in zip(rows, reports, strict=True):
        for k, v in rep.items():
            row.setdefault(k, v)
        # XC-479: the sentence of a known fault stands beside its line in `checks` too: the Action's summary reads that member
        for c, r in zip(row.get("checks") or [], rep.get("results") or [], strict=False):
            if "known_fault" in r and c.get("check") == r["check"]:
                c["known_fault"] = r["known_fault"]
    verdicts = [str(r["verdict"]) for r in reports]
    worst = next((v for v in ("fail", "not_graded") if v in verdicts), "pass" if verdicts else "not_graded")
    # XC-483: the warnings of every address, at the top of the whole run, each with the address it is about
    warned = [{**w, "target": str(rep.get("target", ""))} for rep in reports for w in rep.get("warnings") or []]
    return {"version": __version__, "verdict": worst, **({"warnings": warned} if warned else {}),
            "complete": bool(reports) and all(r["complete"] for r in reports),
            "not_tested": list(dict.fromkeys(t for r in reports for t in r["not_tested"])), "exit_code_note": VD.EXIT_CODE_NOTE,
            "known_faults": KF.member([__version__]),
            **SHAPE.members(reports)}   # XC-465: the whole document is one report


OFFLINE_NOTE = ("x402conf offline ends with 1 when the reference fails a check or a faulty build is not caught; read "
                "`verdict`, not the exit code alone")


def self_test(res: Mapping[str, Any]) -> dict[str, Any]:
    """What makes the self-test's document a report (XC-465): that of its reference. A faulty build that
    no check caught fails it."""
    rep = make_report("self-test", "the suite's own reference", res["reference"])
    whole = with_reports([{}], [rep])
    caught = all(any(not r["pass"] for r in v) for k, v in res.items() if k != "reference")
    # its results are the builds and not addresses, so what produced it stands where a report of the TypeScript command has it
    return {**whole, "provenance": {**_evidence()["provenance"], "run": rep["evidence"]}, "exit_code_note": OFFLINE_NOTE,
            **({} if caught else {"verdict": "fail"})}


def _out(path: str | None) -> bool:
    """--out FILE: whether the file can be written, asked before anything is sent."""
    if path is None:
        return True
    try:
        with open(path, "a", encoding="utf-8"):
            return True
    except OSError as e:
        print(f"x402conf: --out {path} can't be written: {e.strerror}; nothing was sent", file=sys.stderr)
        return False


def said_and_written(text: str, path: str | None) -> None:
    """The document on stdout, and the same in --out FILE."""
    if path is not None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


KNOWN_NAMES = ("live.json", "resource-402.json", "resource-server.json", "offline.json")   # what the Action writes


def what_it_is(doc: Any) -> tuple[str, str]:
    """XC-447: (the kind of result, "") by its content, or ("", why it's none), in the suite's own words alone."""
    if not isinstance(doc, dict):
        return "", "JSON, but no object"
    if str(doc.get("schema", "")).startswith("x402-conformance.case/"):
        return "", "a case made for sharing, not a result"
    res = doc.get("results")
    if isinstance(res, dict) and "reference" in res:
        return "offline", ""
    if not isinstance(res, list):
        return "", "JSON without the results of a run"
    items = [r for r in res if isinstance(r, dict)]
    if items and all("checks" in r and "target" in r for r in items):
        return "live", ""
    if items and all("check" in r and "pass" in r for r in items):
        return "server", ""
    return "", "its results are not those of a run"


def other_results(d: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """XC-447: the results under any other name: [(kind, name)], and what else was seen: [(name, why it was left)]."""
    found, left = [], []
    names = [os.path.basename(d)] if os.path.isfile(d) else sorted(os.listdir(d)) if os.path.isdir(d) else []
    for name in names:
        path = d if os.path.isfile(d) else os.path.join(d, name)
        if os.path.isdir(path):
            left.append((name, "a folder"))
            continue
        try:
            with open(path, encoding="utf-8") as f:
                kind, why = what_it_is(json.load(f))
        except (OSError, ValueError, RecursionError) as e:
            kind, why = "", f"it can't be read as JSON ({type(e).__name__})"
        if kind:
            found.append((kind, name))
        else:
            left.append((name, why))
    return found, left


def collect(d: str) -> list[dict[str, Any]]:
    """One row per check from live.json, resource-server.json and offline.json in d, the files the Action writes; where there is
    none of them, from every result in d under any name, or from d itself when it is a file (XC-447).

    Offline rows cover the reference double only, plus one row saying whether every fault-injected double was caught:
    a fault-injected double failing its target check is the expected result, not a finding. A results file that cannot
    be read as the suite writes it raises MalformedResults naming it, never a bare traceback."""
    rows, problems = collect_checked(d)
    if problems:
        raise MalformedResults(problems)
    return rows


def collect_checked(d: str) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """collect(), keeping the rows of every file that can be read and naming each file that cannot: (name, why)."""
    rows: list[dict[str, Any]] = []
    problems: list[tuple[str, str]] = []
    made: tuple[str, str] | None = None   # XC-479: the release and the program that wrote the file which is being read

    def load(name: str) -> Any:
        nonlocal made
        made = None
        p = d if os.path.isfile(d) else os.path.join(d, name)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            doc = json.load(f)
        made = KF.made_by(doc) if isinstance(doc, dict) else None
        return doc

    def row(target: str, check: str, ok: bool, severity: str, detail: Any, source: str, status: str = "",
            said: Mapping[str, Any] | None = None) -> None:
        # a deprecated check is a row that is read and counted nowhere (XC-451)
        now = S.shown({"check": check, "pass": bool(ok), "status": status, "detail": detail, "severity": severity})
        ok, status, detail, severity = now["pass"], now["status"], now["detail"], now["severity"]
        # XC-483: the warnings are read from the result as the run wrote it (`said`): the row has another severity or status
        # where the file's reader gave it one. A row that counts as an error is a failure, and no warning by its severity.
        warned = [(w, itself) for _, w, itself in _warned([said] if said else []) if not (itself and severity == "error")]
        faults = KF.of_row(said, made) if said else []
        rows.append({"id": check.split()[0], "target": target, "check": check, "pass": bool(ok),
                     "severity": severity, "detail": detail, "source": source, **({"warned": warned} if warned else {}),
                     **({"release": made[0]} if made else {}),
                     **({"known_fault": faults, "line": KF.status_of(said)} if faults and said else {}),
                     **({"status": status} if status else {})})

    def live(name: str) -> None:
        for r in (load(name) or {}).get("results", []):
            checks = r.get("checks", [])
            if r.get("error") and not checks:  # results written before 1.3.0 carried the error without an S0 check
                row(r["target"], H.S0, False, "error", r["error"], name)
            for c in checks:
                # XC-461: a check that says of itself that it does not apply keeps that word in its row
                row(r["target"], c["check"], c["pass"], c.get("severity", "error"), c.get("detail"), name,
                    "unsupported" if no_answer_of(c) else "not_applicable" if c.get("status") == "not_applicable" else "", c)

    def resource_server(name: str) -> None:
        rsv = load(name)
        if rsv is None:
            return
        subject = rsv.get("resource") or rsv.get("target")
        if rsv.get("error"):
            row(subject or "resource server", "RX the probe ran to completion", False, "error", {"error": rsv["error"]}, name)
        for c in rsv.get("results", []):
            detail = c.get("detail")
            if c.get("status") == "unsupported":
                detail = {"status": "unsupported", "detail": detail}
            # A failed check of warning severity fails no job, as it fails no run of the probe. One that could not be graded
            # counts as before whatever its severity: the run is incomplete, and never a pass.
            level = "error" if name in KNOWN_NAMES and c.get("status") == "unsupported" else c.get("severity", "error")
            row(subject or "resource server (binding)", c["check"], c["pass"], level, detail,
                name, "not_applicable" if c.get("status") == "not_applicable" else "", c)

    def offline(name: str) -> None:
        off = load(name)
        if off is None:
            return
        res = off["results"]
        for c in res["reference"]:
            row("reference double", c["check"], c["pass"], c.get("severity", "error"), c.get("detail"), name, said=c)
        missed = [k for k, v in res.items() if k != "reference" and all(c["pass"] for c in v)]
        row("fault-injected doubles", FX, not missed,
            "error", {"uncaught": missed}, name)

    kinds: dict[str, Callable[[str], None]] = {"live": live, "server": resource_server, "offline": offline}
    def held(kind: str, name: str) -> str:
        """The kind of a file of the Action's names: what it holds, where that can be told (XC-465)."""
        try:
            return what_it_is(load(name))[0] or kind
        except (OSError, ValueError, RecursionError):
            return kind
    readers = [(held(k, n), n) for k, n in zip(("live", "live", "server", "offline"), KNOWN_NAMES, strict=True)]
    named = os.path.isdir(d) and any(os.path.exists(os.path.join(d, n)) for n in KNOWN_NAMES)
    if not named:
        readers = other_results(d)[0]
    for kind, name in readers:
        start = len(rows)
        try:
            kinds[kind](name)
        except json.JSONDecodeError as e:
            del rows[start:]
            problems.append((name, f"not valid JSON ({e.msg} at line {e.lineno}): the run that wrote it did not finish"))
        except (KeyError, TypeError, AttributeError, IndexError) as e:
            del rows[start:]
            problems.append((name, f"not the shape the suite writes ({type(e).__name__}: {str(e)[:80]})"))
    return rows, problems


SUPPORTED_INDEX = "supported-index.json"


def supported_evidence_name(target: str) -> str:
    """The file a facilitator's saved /supported body is written to: the host's safe characters plus
    the first 16 hex of the URL's sha256, so two URLs never share a file and nothing of the path, a query or userinfo
    reaches the name. supported-index.json maps each name back to its URL."""
    host = (urllib.parse.urlsplit(target).hostname or "").lower()
    safe = re.sub(r"[^a-z0-9.-]", "-", host)[:64] or "facilitator"
    return f"supported-{safe}-{hashlib.sha256(target.encode()).hexdigest()[:16]}.json"


def index_url(target: str) -> str:
    """A URL as supported-index.json records it: no userinfo, no fragment, and a query shown only as '?<query elided>',
    so no password or key value reaches the evidence folder. The file name still hashes the full URL."""
    u = urllib.parse.urlsplit(target)
    host = u.hostname or ""
    netloc = (f"[{host}]" if ":" in host else host) + (f":{u.port}" if u.port else "")
    return urllib.parse.urlunsplit((u.scheme, netloc, u.path, "", "")) + ("?<query elided>" if u.query else "")


def write_supported_evidence(evidence: str | None, runs: list[dict[str, Any]]) -> dict[str, str]:
    """Take each run's raw /supported body (it never stays in the results), record its sha256 and, with an evidence
    folder, write it under supported_evidence_name() and the index of names. Returns {target: file name}."""
    names: dict[str, str] = {}
    for r in runs:
        raw = r.pop("raw", None)
        if raw is None:
            continue
        r["body_sha256"] = hashlib.sha256(raw).hexdigest()
        if evidence:
            os.makedirs(evidence, exist_ok=True)
            name = supported_evidence_name(r["target"])
            with open(os.path.join(evidence, name), "wb") as fb:
                fb.write(raw)
            names[r["target"]] = name
    if evidence and names:
        with open(os.path.join(evidence, SUPPORTED_INDEX), "w") as f:
            json.dump({n: index_url(t) for t, n in sorted(names.items())}, f, indent=1, sort_keys=True)
            f.write("\n")
    return names


def anchor(check_id: str) -> str:
    return fix_url(check_id)


def beside(r: Mapping[str, Any]) -> list[str]:
    """XC-483: the warnings of a row that no failure tells: a failed check of warning severity is in both files as itself."""
    return [w for w, itself in r.get("warned", []) if not itself]


def fault_lines(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """XC-479: what the known faults say of these rows, each in a line of its own. `line` is what the run called it."""
    return KF.lines([{**r, "status": r["line"]} for r in rows if r.get("known_fault")])


def sarif(rows: list[dict[str, Any]], results_dir: str) -> dict[str, Any]:
    """SARIF 2.1.0 for GitHub code scanning: one rule per check id, one result per failed check, and one of level "warning"
    for each warning that stands in a result's detail, whether its check passed or not (XC-483).

    A result points at the results file it came from, because a failed x402 check is a property of a running service,
    not of a line of source code."""
    rules: dict[str, dict[str, Any]] = {}
    for r in rows:
        rules.setdefault(r["id"], {
            "id": r["id"], "name": "x402" + r["id"],
            "shortDescription": {"text": r["check"][len(r["id"]):].strip() or r["id"]},
            "helpUri": anchor(r["id"]),
            "help": {"text": f"What failed and how to fix it: {anchor(r['id'])}"},
            "properties": {"tags": ["x402", "payments", "security"]},
        })
    ids = sorted(rules)
    results: list[dict[str, Any]] = []

    def add(r: dict[str, Any], level: str, text: str, key: str) -> None:
        results.append({
            "ruleId": r["id"], "ruleIndex": ids.index(r["id"]), "level": level, "message": {"text": f"{r['target']}: {text}"},
            "locations": [{"physicalLocation": {"artifactLocation": {
                "uri": os.path.join(results_dir, r["source"]).replace(os.sep, "/")}}}],
            "partialFingerprints": {"x402ConformanceCheck/v1": hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()},
        })

    for r in rows:
        key = f"{r['target']}|{r['id']}"
        if not r["pass"] and r.get("status") != "not_applicable":
            detail = json.dumps(r["detail"], sort_keys=True)[:500]
            add(r, {"error": "error", "warning": "warning"}.get(r["severity"], "note"),
                f"{r['check']} " + (f"was not graded: {why}." if (why := no_answer_of(r)) else
                                    f"failed. Detail: {detail}. Fix: {anchor(r['id'])}")
                + "".join(f" {line}." for line in fault_lines([r])), key)
        for w in beside(r):
            add(r, "warning", f"{w}. Fix: {anchor(r['id'])}", f"{key}|{w}")
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": "x402-conformance", "version": __version__,
                                      "informationUri": "https://github.com/atsp-protocol/x402-conformance",
                                      "rules": [rules[i] for i in ids]}},
                  "results": results}],
    }


def junit(rows: list[dict[str, Any]]) -> str:
    """JUnit XML: one test suite per target, one test case per check. Warning and info failures are reported as skipped.
    A warning that stands in a result's detail is in the test case's system-out, and moves no count (XC-483)."""
    suites: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        suites.setdefault(r["target"], []).append(r)
    def failing(r: dict[str, Any]) -> bool:
        return not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"

    fails = sum(1 for r in rows if failing(r))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<testsuites name="x402-conformance" tests="{len(rows)}" failures="{fails}">']
    for target, rs in suites.items():
        nf = sum(1 for r in rs if failing(r))
        ns = sum(1 for r in rs if not r["pass"] and not failing(r))
        out.append(f'  <testsuite name={quoteattr(target)} tests="{len(rs)}" failures="{nf}" skipped="{ns}">')
        for r in rs:
            case = f'    <testcase classname={quoteattr("x402." + r["id"])} name={quoteattr(r["check"])}'
            lines = "\n".join(warning_lines([{"check": r["id"], "warning": w} for w in beside(r)]))
            # XML holds no control character, and a seller's word may stand in the sentence: what is not plain ASCII is escaped
            lines = re.sub(r"[^\n\x20-\x7e]", lambda m: f"\\u{ord(m[0]):04x}", lines)
            lines = "\n".join([*([lines] if lines else []), *fault_lines([r])])   # XC-479
            seen = [f"      <system-out>{escape(lines)}</system-out>"] if lines else []
            if r["pass"]:
                out += [case + ">", *seen, "    </testcase>"] if seen else [case + "/>"]
                continue
            na = r.get("status") == "not_applicable"
            why = no_answer_of(r)
            msg = quoteattr(f"{r['id']} not applicable to this implementation" if na
                            else f"{r['id']} not graded: {why}" if why
                            else f"{r['id']} failed; how to fix it: {anchor(r['id'])}")
            body = json.dumps(r["detail"], sort_keys=True)[:2000]
            body = escape(body)
            tag = "failure" if failing(r) else "skipped"
            out += [case + ">", f"      <{tag} message={msg}>{body}</{tag}>", *seen, "    </testcase>"]
        out.append("  </testsuite>")
    out.append("</testsuites>")
    return "\n".join(out) + "\n"


def report(a: argparse.Namespace) -> int:
    try:
        rows = collect(a.dir)
    except MalformedResults as e:
        for name, why in e.problems:
            print(f"x402conf report: {os.path.join(a.dir, name)}: {why}", file=sys.stderr)
        return 2
    if not rows:
        print(f"no results JSON found in {a.dir}", file=sys.stderr)
        print("x402conf report looked for: a result of this suite, under any name: the JSON that a command of x402conf or "
              "x402conf-svm wrote, with the checks it ran in `results`", file=sys.stderr)
        for name, why in other_results(a.dir)[1][:20]:   # XC-447: what was seen, and why it is none
            print(f"  {json.dumps(name)}: {why}", file=sys.stderr)
        return 2
    if a.sarif:
        with open(a.sarif, "w") as f:
            json.dump(sarif(rows, a.dir), f, indent=1)
            f.write("\n")
    if a.junit:
        with open(a.junit, "w") as f:
            f.write(junit(rows))
    unsup = unsupported_ids(rows)
    bad = [r for r in rows if not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"
           and r["id"] not in unsup]
    na = sorted({r["id"] for r in rows if r.get("status") == "not_applicable" and S.retired_for(r["id"]) is None})
    if a.badge:
        with open(a.badge, "w") as f:
            json.dump(badge(rows), f, indent=1)
            f.write("\n")
    counted = [r for r in rows if S.retired_for(r["id"]) is None]
    warned = [{"check": r["id"], "warning": w, "target": r["target"]} for r in rows for w, _ in r.get("warned", [])]
    # XC-479: what is known of the releases that made the results; nothing is said where nothing is, and no list was given
    known = KF.member(sorted({r["release"] for r in rows if "release" in r}))
    tell = a.known_faults is not None or any(ids != [] for ids in known["releases"].values()) or fault_lines(rows)
    print(json.dumps({**({"warnings": warned} if warned else {}), "checks": len(counted), "failed": len(bad),
                      "failed_ids": sorted({r["id"] for r in bad}),
                      **({"not_applicable": na} if na else {}),
                      **({"unsupported": unsup, "result": "incomplete"} if unsup and not bad else {}),
                      **({"known_faults": known} if tell else {})}))
    said_warnings("x402conf report", warned)
    for line in (*fault_lines(rows), *KF.closing(known)) if tell else ():
        print(line, file=sys.stderr)
    return finish_exit("x402conf report", said_zero("x402conf report", bool(bad), a.fail_on_error), unsup,
                       a.fail_on_unsupported,
                       silent_of([(r["target"], r) for r in rows]), a.fail_on_error, rows)


def failed_errors(runs: list[dict[str, Any]]) -> bool:
    return any(not c["pass"] and c.get("severity", "error") == "error" and not no_answer_of(c)
               for r in runs for c in r.get("checks", []))


def no_answer_of(c: Mapping[str, Any]) -> str | None:
    """Why the address gave no answer, when this result says so (XC-431): the member not_graded of P1's or S0's detail."""
    d = c.get("detail")
    why = d.get("not_graded") if isinstance(d, dict) else None
    return str(why) if why else None


def silent_of(results: Sequence[tuple[str, Mapping[str, Any]]]) -> tuple[int, int]:
    """(addresses that gave no answer, addresses with a result)."""
    return len({t for t, c in results if no_answer_of(c)}), len({t for t, _ in results})


def _pacing_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--min-interval", type=float, default=PG.DEFAULT_MIN_INTERVAL, metavar="SECONDS",
                   help="at least this many seconds between requests to a live (non-loopback) target, default "
                        f"{PG.DEFAULT_MIN_INTERVAL:g}; every request is logged on stderr")
    p.add_argument("--max-requests", type=int, default=None, metavar="N",
                   help="send at most N requests in this run; a request over the cap is not sent and its target is "
                        "reported as skipped")


def _ci_file(path: str, gitlab: bool) -> int:
    """ci-file (XC-375): the file on stdout, what is left to fill in on stderr."""
    try:
        with open(path, "rb") as f:
            raw = f.read(CF.MAX_BYTES + 1)
        if len(raw) > CF.MAX_BYTES:
            raise CF.NoFile("the file is too large to be a report")
        text, left = CF.ci_file(json.loads(raw), gitlab=gitlab)
    except (OSError, ValueError, RecursionError) as e:
        why = str(e) if isinstance(e, CF.NoFile) else f"it can't be read as JSON ({type(e).__name__})"
        print(f"x402conf ci-file: no file from {path}: {why}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    print("x402conf ci-file: put this into " + (".gitlab-ci.yml" if gitlab else ".github/workflows/x402-conformance.yml")
          + (f"; still to fill in: {', '.join(left)}" if left else ""), file=sys.stderr)
    return 0


def _watch(a: argparse.Namespace) -> int:
    """watch (XC-379): the state is read and accepted before anything is sent, and written after the run."""
    if not a.url or not a.state:
        print("x402conf watch: needs --url URL and --state FILE; nothing was sent", file=sys.stderr)
        return 2
    try:
        PG.require_http(a.url)
        if not a.url.startswith("https:") and not PG.is_loopback(a.url):
            raise ValueError("--url is https, or http on loopback")
        raw = None
        if os.path.exists(a.state):
            with open(a.state, "rb") as f:
                raw = f.read()
        before = W.read_state(raw, a.url)
    except (OSError, ValueError) as e:
        print(f"x402conf watch: {e}; nothing was sent", file=sys.stderr)
        return 2
    state, result = W.watch(a.url, before, timeout=TIMEOUT or 15)
    lines = W.lines_of(result)
    tmp = f"{a.state}.new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, a.state)
    known = KF.member([__version__])
    text = whole_text({"tool": f"x402-conformance {__version__}", "known_faults": known, **result})
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    if a.text:
        with open(a.text, "w", encoding="utf-8") as f:
            f.write(W.markdown(result))
    print(text)
    said_warnings("x402conf watch", result.get("warnings") or [])
    KF.tell([], known)
    for line in lines:
        print(f"x402conf watch: {line}", file=sys.stderr)
    return 1 if result["events"] else 0 if result["graded"] else 3


def _advertised(a: argparse.Namespace, pacer: PG.Pacer, stamp: str) -> int:
    """resource --advertised FILE (P17, XC-406): the whole list is read and accepted before the first request."""
    other = [n for n, v in (("a PAID_URL", a.targets), ("--method", a.method.upper() != "GET"), ("--body", a.body is not None),
                            ("--well-known", a.well_known), ("--well-known-url", a.well_known_url),
                            ("--openapi", a.openapi), ("--malformed-header", a.malformed_header),
                            ("--unpaid-head", a.unpaid_head),
                            ("--share", a.share), ("--start", a.start is not None)) if v]
    if other:
        print(f"x402conf resource: --advertised runs the list alone and does not go with {', '.join(other)}; nothing was "
              "sent", file=sys.stderr)
        return 2
    try:
        origins, rows = AD.read(AD.listed(a.advertised))
        sent = AD.bodies(rows, os.path.dirname(os.path.abspath(a.advertised)))
    except AD.ListRefused as e:
        print(f"x402conf resource: --advertised {a.advertised}: {e}; nothing was sent", file=sys.stderr)
        return 2
    reqlog = EV.RequestLog() if a.log else None
    send = pacer.wrap(reqlog.wrap(PG.urlopen_no_redirect) if reqlog else None)
    run = AD.run(origins, rows, timeout=TIMEOUT or 15, opener=send, sent=sent, operator_permission=a.operator_permission,
                 requests=pacer.requests)
    written = reqlog.write(a.log) if reqlog else None
    options = {k: v for k, v in (("advertised", len(rows)), ("operator_permission", bool(a.operator_permission)),
                                 ("timeout", TIMEOUT), ("max_requests", pacer.max_requests)) if v}
    whole = with_reports([run], [make_report("resource-402", run["target"], run["checks"], options=options, log=written)])
    said_and_written(json.dumps({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": run["mode"],
                                 "via": H.via(), "links": LINKS, **whole, "results": [run], "pacing": pacer.summary()},
                                indent=1, sort_keys=True), a.out)
    KF.tell(run["results"], whole["known_faults"])
    unsup = unsupported_ids(run["checks"])
    # a run that the cap cut short has graded a row: only one in which no row was asked has graded nothing
    code = finish_exit("x402conf resource", a.fail_on_error and not run["checks"][0]["pass"], unsup, a.fail_on_unsupported,
                       checks=run["checks"] if unsup else None)
    for line in AD.lines_of(run):   # the count stands last
        print(line, file=sys.stderr)
    return code


def _pacer(a: argparse.Namespace) -> PG.Pacer:
    return PG.Pacer(a.min_interval, a.max_requests)


# XC-294: one convention for every subcommand. RUNS names the checks each one grades with the flags it has;
# tests/test_listed_checks.py holds it against what a run really grades (XC-335).
# F16 is graded by a unit test only. F43 to F49 need a running facilitator and a stand-in for its chain: `facilitator`
# alone asks them.
NOT_OFFLINE = ("F16", "F43", "F44", "F45", "F46", "F47", "F48", "F49")
RUNS: dict[str, Any] = {
    # P15 (XC-353): the demo's route offers on Solana devnet, and P15 grades EVM offers of the tokens it has read
    "demo": lambda i: i[0] in "SF" and i not in NOT_OFFLINE or (
        i[0] == "P" and i not in ("P9", "P10", "P13", "P14", "P15", "P17")),
    "live": lambda i: i[0] == "S" and i != "S5",
    "facilitator": lambda i: i in FC.GRADED,
    "resource": lambda i: i[0] == "P" or i in ("R16a", "R24"),
    "offline": lambda i: i[0] == "F" and i not in NOT_OFFLINE or i == "S5",
    "report": lambda i: False,
    "pr-comment": lambda i: False,
    "devnet": lambda i: i in ("F1", "F2", "F3", "F4", "F5", "F6"),
    "parity": lambda i: False,
    "ci-file": lambda i: False,
    # one GET without the bazaar extension, a list, a declared body or a second address
    "watch": lambda i: i[0] == "P" and i not in ("P10", "P14", "P17"),
}
NOTE = {"report": "report reads results files; it runs no check", "pr-comment": "pr-comment posts a comment; it runs no "
        "check", "parity": "parity compares the libraries' answers to one vector set (docs/parity/vectors.json)",
        "ci-file": "ci-file writes a CI file from a report; it runs no check"}
TIMEOUT: float | None = None  # --timeout, in seconds, for every request this run sends


def list_checks(mode: str) -> str:
    from .spec import CATALOG  # noqa: PLC0415
    checks = [{"id": i, "profile": c.get("profile"), "basis": c.get("basis")} for i, c in CATALOG.items() if RUNS[mode](i)]
    return json.dumps({"command": mode, "checks": checks, **({"note": NOTE[mode]} if mode in NOTE else {})}, indent=1)


def unsupported_ids(checks: Sequence[Mapping[str, Any]]) -> list[str]:
    """The checks that could not be graded: status unsupported, on the result or in its detail (as collect keeps it)."""
    out = []
    for c in checks:
        detail = c.get("detail")
        d: Mapping[str, Any] = detail if isinstance(detail, dict) else {}
        if c.get("status") == "unsupported" or d.get("status") == "unsupported":
            out.append(c.get("id") or str(c.get("check", "")).split(" ")[0])
    return sorted(set(out))


def said_zero(prog: str, failed: bool, fail_on_error: bool) -> bool:
    """XC-447: a check failed and the command is about to end with 0 all the same: say so. True when it will end with 1."""
    if failed and not fail_on_error:
        print(f"{prog}: A CHECK FAILED, and this command still ends with 0, as it does in every 2.x: add --fail-on-error to "
              "make it 1. The report's `verdict` says fail.", file=sys.stderr)
    return failed and fail_on_error


def graded_any(checks: Sequence[Mapping[str, Any]]) -> bool:
    """Whether one check of a run ended as pass or fail. A deprecated check is counted nowhere (XC-451)."""
    return any((c.get("status") or ("pass" if c.get("pass") else "fail")) in ("pass", "fail")
               and S.retired_for(str(c.get("id") or str(c.get("check", "")).split(" ")[0])) is None for c in checks)


def why_nothing(checks: Sequence[Mapping[str, Any]]) -> str:
    """Why no check could be graded: the first reason a result gives, in the suite's own words."""
    details: list[dict[str, Any]] = [d for d in (c.get("detail") for c in checks) if isinstance(d, dict)]
    # what a result SAYS goes before a bare status, whichever result says it: a note in the second beats a number in the first
    for d in details:
        for k in ("reason", "error", "note", "warning"):
            if isinstance(d.get(k), str) and d[k]:
                return str(d[k])[:300]
    for d in details:
        for k in ("status", "http"):
            if isinstance(d.get(k), int) and not isinstance(d.get(k), bool):
                return f"the address answered {d[k]}, and no check applies to that answer"
    return "no result says why" if checks else "no check ran"


def finish_exit(prog: str, failed: bool, unsupported: list[str], fail_on_unsupported: bool,
                silent: tuple[int, int] = (0, 0), fail_on_error: bool = False,
                checks: Sequence[Mapping[str, Any]] | None = None) -> int:
    """1 when a check failed; then 2 when an address gave no answer, with --fail-on-error, or when none gave one (XC-431);
    otherwise 0, or 3 with --fail-on-unsupported when a check could not be graded. Each such check is named on stderr either
    way (XC-294), and how many addresses gave no answer stands last."""
    dead, asked = silent
    if dead:
        code = 1 if failed else 2 if fail_on_error or dead == asked else 3 if fail_on_unsupported else 0
        print(f"{prog}: {dead} of {asked} gave no answer, so nothing was graded there (exit {code})", file=sys.stderr)
        return code
    nothing = checks is not None and not graded_any(checks)
    if unsupported:
        print(f"{prog}: warning: unsupported, not graded: {', '.join(unsupported)}"
              + ("" if fail_on_unsupported or failed or nothing else " (exit 0; --fail-on-unsupported makes this exit 3)"),
              file=sys.stderr)
    if failed:
        return 1
    if unsupported and fail_on_unsupported:
        return 3
    if checks is not None and nothing:
        # XC-461: a program reads the exit code, and 0 would tell it that something had been looked at
        print(f"{prog}: NOTHING WAS GRADED (exit 2): {why_nothing(checks)}", file=sys.stderr)
        return 2
    return 0


def _where(p: argparse.ArgumentParser, what: str) -> None:
    """--url and --out, as the Node command and `facilitator` have them (XC-465)."""
    p.add_argument("--url", metavar="URL", action="append", default=[], help=f"{what}; may be given again for another")
    p.add_argument("--out", metavar="FILE", default=None, help="also write the results JSON here")


def _convention(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="print the run as JSON (the default where the output is JSON)")
    p.add_argument("--list-checks", action="store_true",
                   help="print the checks this subcommand can run, as JSON, and exit; nothing is sent")
    p.add_argument("--timeout", type=float, metavar="SECONDS", help="the longest any one request may take")
    p.add_argument("--known-faults", metavar="URL-or-FILE", default=None,
                   help="read the list of this suite's own known faults from here (https, http on loopback, or a file) in "
                        "place of the one the package carries; without it nothing is fetched. It changes no verdict and no "
                        "exit code")
    p.add_argument("--fail-on-warning", action="store_true",
                   help="exit 1 when nothing failed but a warning stands (default: a warning fails no run)")
    p.add_argument("--fail-on-unsupported", action="store_true",
                   help="exit 3 when nothing failed but a check could not be graded (default: exit 0, with a warning "
                        "naming each one)")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="x402conf", description="Experimental conformance and safety checks for x402.",
                                 epilog="Exit codes: 0 done; 1 an error-severity check failed (offline always; live, "
                                        "resource and report with --fail-on-error); 2 usage or configuration error, "
                                        "or an address gave no answer (with --fail-on-error, or when none gave one); "
                                        "3 nothing failed, but a check is unsupported, with --fail-on-unsupported. "
                                        "A run in which no check ended as pass or fail ends with 2 and says NOTHING WAS "
                                        "GRADED; a failure goes first (1), then 3 where it was asked for, then this 2. "
                                        "Every subcommand takes --json, --list-checks, --timeout and "
                                        "--fail-on-unsupported. "
                                        "Docs: https://github.com/atsp-protocol/x402-conformance")
    ap.add_argument("--version", action="version", version=f"x402conf {__version__}")
    # no metavar: the usage line is made from the commands this parser holds, so it can't name fewer than there are
    sub = ap.add_subparsers(dest="mode", required=True)
    dm = sub.add_parser("demo",
                        help="run S0-S4, P1-P7 and F1-F24, F3a, F14a and S5 against a bundled mock on loopback, no wallet",
                        description="A first run with nothing to set up: a bundled mock facilitator and paid route on "
                                    "127.0.0.1, then the offline self-test. No wallet, no chain, well under a minute. "
                                    "--fault shows a failing run and its fix links.")
    dm.add_argument("--fault", choices=DEMO_FAULTS, help="serve a faulty mock to see what a failure looks like")
    dm.add_argument("--dir", help="also write the results JSON here (then x402conf report --dir works on it)")
    _convention(dm)
    pc = sub.add_parser("pr-comment", help="create or update one sticky pull request comment from a markdown file",
                        description="Posts FILE as a comment on the pull request in GITHUB_EVENT_PATH, or updates the "
                                    "comment this tool posted before. Needs GITHUB_TOKEN with pull-requests: write. "
                                    "Outside a pull request, or when the token can't comment (a fork), it warns and "
                                    "exits 0.")
    pc.add_argument("file", nargs="?")
    _convention(pc)
    fe = ("exit 1 when an error-severity check fails, and 2 when an address gives no answer (default: exit 0 and read the pass "
          "fields; 2 when no address gave one)")
    lv = sub.add_parser("live", help="S0-S4 over a facilitator's GET /supported; never signs, pays or POSTs",
                        description="S0-S4 over a payment service's GET /supported. x402conf-svm live, in TypeScript, asks a "
                                    "paid route instead; here that is x402conf resource. Optional credentials come from the "
                                    "environment only: "
                                    f"{H.AUTH_ENV} is sent as the Authorization header to the host named in "
                                    f"{H.AUTH_HOST_ENV} and to no other host, and is never printed.")
    lv.add_argument("targets", nargs="*", metavar="FACILITATOR_URL")
    _convention(lv)
    lv.add_argument("--evidence", help="directory for raw bodies, run.json and SHA256SUMS")
    lv.add_argument("--fail-on-error", action="store_true", help=fe)
    _where(lv, "a facilitator's address, as FACILITATOR_URL")
    _pacing_args(lv)
    ST.arguments(lv, "your facilitator")
    _convention(FC.arguments(sub))
    rs = sub.add_parser("resource", help="P1-P7 and P9 over one unpaid GET of a paid URL: the 402 answer and its "
                                         "PaymentRequired; P10 with --well-known",
                        description="P1-P7 (and P9 when the 402 carries the bazaar extension): one unpaid GET per URL, "
                                    "any network, V1 or V2; or one request with --method and --body for a route paid "
                                    "on POST only. Never pays.")
    rs.add_argument("targets", nargs="*", metavar="PAID_URL")
    _convention(rs)
    rs.add_argument("--fail-on-error", action="store_true", help=fe)
    rs.add_argument("--well-known", action="store_true",
                    help="also GET each origin's /.well-known/x402 once and check it against the live 402 (P10)")
    rs.add_argument("--well-known-url", metavar="URL",
                    help="P10 on this manifest in place of the root file, which is then not requested; on the paid URL's "
                         "own origin only, and a redirect of it is reported, never followed")
    rs.add_argument("--openapi", action="store_true",
                    help="also GET each origin's /openapi.json once and note where the seller's own lists of paid routes "
                         "differ: that file, /.well-known/x402 with --well-known, and the live answer; it fails nothing")
    rs.add_argument("--malformed-header", action="store_true",
                    help=f"also R24: one unpaid GET per malformed PAYMENT-SIGNATURE value "
                         f"({len(EXT.MALFORMED_HEADERS)} values), after a 402")
    rs.add_argument("--unpaid-head", action="store_true",
                    help="also R16a: one unpaid HEAD after a 402. HEAD is not a GET: off loopback it is sent only with "
                         "--operator-permission, and skipped without it")
    rs.add_argument("--method", default="GET", metavar="METHOD",
                    help="the paid route's method, for a route paid on POST only (default GET); recorded in each P "
                         "result and the pacing log. Off loopback a method other than GET needs --operator-permission")
    rs.add_argument("--body", metavar="FILE", default=None,
                    help="a JSON file sent as the request body (needs --method POST or another method that takes a "
                         "body); never written to the output")
    rs.add_argument("--operator-permission", metavar="REF", default=None,
                    help="reference to the operator's written permission for requests other than GET off loopback "
                         "(for example the row's consent issue URL); recorded in the results")
    rs.add_argument("--advertised", metavar="FILE", default=None,
                    help="P17 alone: one unpaid request for each address in your own list of what you advertise, held "
                         "against the terms the list gives (docs/ADVERTISED.md); a GET, or the POST, PUT or PATCH a row "
                         "names, which off loopback needs --operator-permission; takes no PAID_URL")
    _where(rs, "a paid address, as PAID_URL")
    _pacing_args(rs)
    ST.arguments(rs, "your server")
    rs.add_argument("--log", metavar="FILE", default=None,
                    help="also write each request and its answer to FILE, one JSON line each, and put the file's sha256 "
                         "into the results. The value of a payment header, of Authorization and of Cookie is not written, "
                         "its length is; nor is an answer that repeats one")
    rs.add_argument("--share", action="store_true",
                    help="opt-in: write an anonymised corpus case per URL and print the link to submit a failing one; "
                         "nothing is sent")
    off = sub.add_parser("offline",
                         help="F1-F24, F3a, F14a and S5 against the built-in reference and fault-injected facilitator doubles",
                   description="Self-test of the suite: F1-F24, F3a, F14a and S5 against in-process doubles. Exits 1 unless "
                               "the reference passes and every fault-injected double is caught. It does not test your code.")
    _convention(off)
    rp = sub.add_parser("report", help="convert results JSON in a directory to SARIF 2.1.0 and JUnit XML",
                        description="Convert live.json, resource-402.json, resource-server.json and offline.json to "
                                    "SARIF or JUnit")
    rp.add_argument("--dir", default="x402-conformance", help="directory holding the results JSON files")
    rp.add_argument("--sarif", help="write SARIF 2.1.0 here (for GitHub code scanning)")
    rp.add_argument("--junit", help="write JUnit XML here (for test-report viewers)")
    rp.add_argument("--badge", help="write a shields.io endpoint badge (JSON) here")
    rp.add_argument("--fail-on-error", action="store_true", help=fe)
    _convention(rp)
    cf = sub.add_parser("ci-file", help="write the CI file that repeats the kind of run a report is of",
                        description="Reads a report of this suite and prints the workflow that repeats the same kind of run in "
                                    "your own CI: GitHub Actions, or GitLab CI with --gitlab. What a report can't know stays a "
                                    "placeholder, and the head of the file says how each is found. Nothing of the report's "
                                    "results goes into the file. It sends nothing.",
                        epilog="Exit codes: 0 the file is on stdout; 2 no file can be written from this report, and why.")
    cf.add_argument("--from", dest="report", metavar="REPORT.json", default=None,
                    help="a report of this suite, yours or one you were given")
    cf.add_argument("--gitlab", action="store_true", help="write the GitLab CI job instead")
    cf.add_argument("--list-checks", action="store_true", help="print the checks this command runs (none) as JSON, and exit")
    wt = sub.add_parser("watch", help="one unpaid GET of your own paid URL, compared with the run before",
                        description="Sends one unpaid GET to --url, and a second one 30 seconds later only when the first had "
                                    "no answer, grades it as `resource` does and compares it with --state, the file the "
                                    "run before wrote. An event is a check that passed and now fails or the other way round, "
                                    "a change of the terms, or no answer twice. github-actions-watch.yml runs it "
                                    "once a day in your own repository. Nothing is sent to anybody else.",
                        epilog="Exit codes: 0 no event; 1 an event; 2 a wrong call or a state file that is none, nothing was "
                               "sent; 3 nothing could be graded, which is no pass.")
    wt.add_argument("--url", required=False, help="your own paid URL: https, or http on loopback")
    wt.add_argument("--state", metavar="FILE", default=None, help="read when it is there, and written after the run")
    wt.add_argument("--out", metavar="FILE", default=None, help="also write the result as JSON")
    wt.add_argument("--text", metavar="FILE", default=None, help="also write what a person reads, as Markdown")
    _convention(wt)
    ev = sub.add_parser("evidence", help="verify what a report says produced it: `evidence verify REPORT [--log FILE]`; or who "
                                         "signed it: `evidence verify-signature REPORT --repo OWNER/NAME`",
                        description="Recomputes the catalogue hash of the release a report names, and the log's hash with "
                                    "--log, and compares the source commit with that release's where it is known. Reads "
                                    "files and nothing else. verify-signature asks GitHub's gh tool whether that repository's "
                                    "CI signed exactly this file (XC-396).",
                        epilog="Exit codes: 0 no difference (what could not be checked is named), or the signature holds; 1 a "
                               "difference, or not verified; 2 the file could not be read, or a wrong question.")
    ev.add_argument("action", choices=["verify", "verify-signature"])
    ev.add_argument("report")
    ev.add_argument("--log", metavar="FILE", default=None)
    ev.add_argument("--repo", metavar="OWNER/NAME", default=None,
                    help="verify-signature: the repository whose CI must have signed exactly this file; asks GitHub's gh tool")
    ev.add_argument("--commit", metavar="SHA", default=None,
                    help="verify-signature: the commit of that repository it must have been signed at")
    cm = sub.add_parser("compare", help="two reports of the same kind: what was mended, what got worse, what one alone graded",
                        description="Reads two reports of this suite, one from before a change and one from after it, and "
                                    "says which checks failed before and pass now, which passed before and fail now, and "
                                    "which one of the two alone graded, and why. When the two runs asked different things, "
                                    "that is said first. It sends nothing and runs nothing.",
                        epilog="Exit codes: 0 nothing got worse; 1 a check that passed fails now; 2 the two files can't be "
                               "compared.")
    cm.add_argument("old", metavar="OLD", nargs="?")
    cm.add_argument("new", metavar="NEW", nargs="?")
    cm.add_argument("--json", action="store_true", help="print the comparison as JSON")
    cm.add_argument("--list-checks", action="store_true", help="print the checks this command runs (none) as JSON, and exit")
    sub.add_parser("devnet", help="F1-F6 over real /verify and /settle on Solana devnet (self-hosted reference)",
                   add_help=False)
    sub.add_parser("parity", help="one vector set against the TypeScript, Python and Go x402 libraries, offline "
                                  "(from a checkout)", add_help=False)
    return ap


COMMENT_MARKER = "<!-- x402-conformance:sticky -->"


def badge(rows: list[dict[str, Any]], result: str | None = None) -> dict[str, Any]:
    """A shields.io endpoint badge: https://img.shields.io/endpoint?url=<where badge.json is served>. XC-483: no badge
    is offered while a warning stands, so no PASSING badge is written then: the file says how many stand, in a colour
    that is not the pass's. A warning fails no run: the result and the exit code are what they are without it."""
    failed = sum(1 for r in rows if not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"
                 and not no_answer_of(r))
    silent = any(no_answer_of(r) for r in rows)
    graded = [r for r in rows if r.get("status") != "not_applicable"]
    res = result or ("pass" if rows and not failed and not silent else "fail")
    warned = warnings_of(rows)
    if res == "pass" and not graded_any(rows):
        # no check ended as pass or fail (XC-461): the file says what the closing line says, and is no badge of a pass
        msg, color = "nothing graded", "lightgrey"
    elif res == "pass" and warned:
        msg, color = f"{len(warned)} warning{'' if len(warned) == 1 else 's'}", "yellow"
    elif res == "pass":
        msg, color = f"pass {len(graded)}/{len(graded)}", "brightgreen"
    elif res in ("unsupported", "incomplete"):
        msg, color = res, "lightgrey"
    else:
        msg, color = (f"{failed} failing" if failed else "no answer" if silent else "fail"), "red"
    return {"schemaVersion": 1, "label": "x402 conformance", "message": msg, "color": color}


def _gh(method: str, url: str, token: str, body: Any = None) -> Any:
    """One GitHub API call. The token goes only where it was addressed: over https (http on loopback, for tests), and
    never on to a redirect target: a 3xx is raised as the answer, as everywhere else in the suite (XC-142)."""
    if urllib.parse.urlsplit(url).scheme.lower() != "https" and not PG.is_loopback(url):
        raise ValueError("the GitHub API URL is not https, so the token was not sent")
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "Content-Type": "application/json", "User-Agent": "x402-conformance"})
    with PG.urlopen_no_redirect(req, timeout=TIMEOUT or 20) as r:
        return json.loads(r.read() or b"null")


def _who(api: str, token: str) -> str:
    """The login that a person's token belongs to; "" for a job's own token, which may not ask."""
    try:
        d = _gh("GET", f"{api}/user", token)
    except urllib.error.HTTPError:
        return ""
    return str(d.get("login") or "") if isinstance(d, dict) else ""


def _wrote(me: str | None, author: Any) -> bool:
    """COMMENT_MARKER is public: a comment that carries it is ours only when we wrote it. A job's comments are a bot's."""
    who = author if isinstance(author, dict) else {}
    return who.get("login") == me if me else who.get("type") == "Bot"


def pr_comment(path: str, env: dict[str, str] | None = None) -> int:
    """Create or update the one comment carrying COMMENT_MARKER. Never fails the job over a comment."""
    e = dict(os.environ if env is None else env)
    try:
        with open(e.get("GITHUB_EVENT_PATH", "")) as f:
            number = (json.load(f).get("pull_request") or {}).get("number")
    except (OSError, ValueError):
        number = None
    token, repo = e.get("GITHUB_TOKEN", ""), e.get("GITHUB_REPOSITORY", "")
    if not number or not token or not repo:
        print("::warning title=x402 Conformance::pr-comment: not a pull request run, or no token; no comment posted")
        return 0
    try:
        with open(path) as f:
            body = f.read()
    except OSError as err:   # never fail the job over a comment (the docstring's promise)
        print(f"::warning title=x402 Conformance::pr-comment: {path} could not be read ({err.strerror}); no comment posted")
        return 0
    if COMMENT_MARKER not in body:
        body = COMMENT_MARKER + "\n" + body
    api = e.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    try:
        mine, me = None, None
        for page in range(1, 11):
            batch = _gh("GET", f"{api}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", token)
            marked = [c for c in batch if COMMENT_MARKER in (c.get("body") or "")]
            if marked and me is None:
                me = _who(api, token)
            mine = next((c for c in marked if _wrote(me, c.get("user"))), None)
            if mine or len(batch) < 100:
                break
        if mine:
            _gh("PATCH", f"{api}/repos/{repo}/issues/comments/{mine['id']}", token, {"body": body})
        else:
            _gh("POST", f"{api}/repos/{repo}/issues/{number}/comments", token, {"body": body})
    except (urllib.error.URLError, OSError, ValueError) as err:
        print(f"::warning title=x402 Conformance::pr-comment: could not post the comment ({err}); a fork's token "
              "is read-only, and the caller needs permissions: pull-requests: write")
        return 0
    print(f"pr-comment: {'updated' if mine else 'posted'} on {repo}#{number}")
    return 0


DEMO_FAULTS = ["no_fee_payer", "no_402"]
DEMO_FEE_PAYER = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"


def _demo_server(fault: str | None) -> tuple[http.server.ThreadingHTTPServer, str]:
    """A bundled mock facilitator (GET /supported) and paid route (GET /paid) on 127.0.0.1, read-only like the
    checks that read them. Nothing here signs, pays or reaches the network."""
    fee = None if fault == "no_fee_payer" else DEMO_FEE_PAYER
    supported = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": S.SOLANA_DEVNET,
                            "extra": {"feePayer": fee} if fee else {}}],
                 "extensions": [], "signers": {"solana:*": [DEMO_FEE_PAYER]}}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            host = self.headers.get("Host", "127.0.0.1")
            if self.path == "/supported":
                return self._send(200, {}, supported)
            if self.path == "/paid" and fault == "no_402":
                return self._send(200, {}, {"content": "served without payment"})
            if self.path == "/paid":
                pr = {"x402Version": 2, "error": "payment required",
                      "resource": {"url": f"http://{host}/paid", "description": "x402-conformance demo",
                                   "mimeType": "application/json"},
                      "accepts": [{"scheme": "exact", "network": S.SOLANA_DEVNET, "amount": "10000",
                                   "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "payTo": DEMO_FEE_PAYER,
                                   "maxTimeoutSeconds": 60, "extra": {"feePayer": fee} if fee else {}}]}
                hdr = base64.b64encode(json.dumps(pr).encode()).decode()
                return self._send(402, {"PAYMENT-REQUIRED": hdr}, {})
            return self._send(404, {}, {"error": "not found"})

        def _send(self, status: int, headers: dict[str, str], body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _nothing(c: dict[str, Any]) -> str:
    """XC-433: what stands beside a check that passed and had nothing to look at."""
    from .tiers import saw_nothing
    return " (nothing to grade)" if c["pass"] and saw_nothing(c["check"].split(" ")[0], c.get("detail")) else ""


FX = "FX every fault-injected double is caught by at least one check"
DEMO_NOTE = "x402conf demo ends with 1 when a check of error severity fails; read `verdict`, not the exit code alone"


def demo(a: argparse.Namespace) -> int:
    t0 = time.monotonic()
    srv, base = _demo_server(a.fault)
    try:
        live = H.run_live(base, timeout=TIMEOUT or 10)
        live.pop("raw", None)
        res402 = H.run_resource(base + "/paid", timeout=TIMEOUT or 15)
    finally:
        srv.shutdown()
        srv.server_close()
    off = {k: H.check_safety(f(), M.vectors()) for k, f in M.FAULTS.items()}
    off.update({k: H.check_safety(M.Reference(), M.vectors(), guard=g) for k, g in H.GUARD_FAULTS.items()})
    secs = time.monotonic() - t0
    rows = [(c, "mock facilitator") for c in live.get("checks", [])] + \
        [(c, "mock paid route") for c in res402.get("checks", [])] + \
        [(c, "suite self-test") for c in off["reference"]]
    caught = all(any(not r["pass"] for r in v) for k, v in off.items() if k != "reference")
    unsup = unsupported_ids([c for c, _ in rows])
    warned = warnings_of([c for c, _ in rows])
    if getattr(a, "json", False):
        failed_checks = [c for c, _ in rows if not c["pass"] and c.get("severity", "error") == "error"
                         and c["check"].split()[0] not in unsup]
        rep = make_report("self-test", "demo://bundled-mock", [c for c, _ in rows])   # XC-465: the document is a report
        print(json.dumps({**({"warnings": warned} if warned else {}), **rep, **({} if caught else {"verdict": "fail"}),
                          "exit_code_note": DEMO_NOTE,
                          "tool": f"x402-conformance {__version__}", "demo": True, "fault": a.fault,
                          "seconds": round(secs, 1), "self_test_caught_every_faulty_build": caught,
                          "results": KF.with_faults([{**r, **c, "where": w} for r, (c, w)
                                                     in zip(rep["results"], rows, strict=True)], __version__)}, indent=1))
        said_warnings("x402conf demo", warned)
        return finish_exit("x402conf demo", bool(failed_checks) or not caught, unsup, a.fail_on_unsupported)
    print(f"x402conf {__version__} demo: a bundled mock facilitator and paid route on loopback"
          + (f" (fault: {a.fault})" if a.fault else "") + ", then the offline self-test. No wallet, no chain.\n")
    bad = 0
    for c, where in rows:
        failing = not c["pass"] and c.get("severity", "error") == "error"
        bad += failing
        mark = "pass" if c["pass"] else ("FAIL" if failing else "warn")
        print(f"  {mark}  [{where}] {c['check']}{_nothing(c)}")
        if not c["pass"]:
            print(f"        fix: {anchor(c['check'].split()[0])}")
    # the converters count this line too (collect): the closing line, the JUnit file and the badge of one folder say one number
    print(f"  {'pass' if caught else 'FAIL'}  [suite self-test] {FX}")
    bad += not caught
    if warned:   # in a log that takes both streams they stand here too, before the closing line
        sys.stdout.flush()
        said_warnings("x402conf demo", warned)
    print(f"\n{len(rows) + 1 - bad}/{len(rows) + 1} checks pass, the last of them on the self-test itself: it caught "
          f"{'every' if caught else 'NOT every'} faulty build ({len(off) - 1}) in {secs:.1f} s\n")
    faults = KF.lines(KF.with_faults([c for c, _ in rows], __version__))
    print("\n".join([*faults, *KF.closing(KF.member([__version__]))]) + "\n")
    print("Next, check your own endpoints (read-only, nothing is paid):\n"
          "  x402conf resource https://your.api/paid\n  x402conf live https://your.facilitator\n"
          "and your server under fault injection: npx x402-conformance-svm demo, then probe --resource ...")
    if a.dir:
        os.makedirs(a.dir, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        head = {"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "demo": True}

        def first(run: dict[str, Any]) -> dict[str, Any]:
            found = [{**w, "target": run["target"]} for w in warnings_of(run.get("checks", []))]
            return {"warnings": found} if found else {}
        def whole(kind: str, run: dict[str, Any]) -> dict[str, Any]:
            return with_reports([run], [make_report(kind, run["target"], run.get("checks", []), error=run.get("error"))])
        for name, doc in (("live.json", {**first(live), **head, **whole("facilitator-supported", live), "mode": "live-GET-only",
                                         "results": [live]}),
                          ("resource-402.json", {**first(res402), **head, **whole("resource-402", res402),
                                                 "mode": "resource-GET-only", "results": [res402]}),
                          ("offline.json", {**head, **self_test(off), "mode": "offline", "results": off})):
            with open(os.path.join(a.dir, name), "w") as f:
                json.dump(doc, f, indent=1)
                f.write("\n")
    return finish_exit("x402conf demo", bool(bad) or not caught, unsup, getattr(a, "fail_on_unsupported", False))


def action_summary(env: dict[str, str] | None = None) -> int:
    """The GitHub Action's last step: job summary, `result` output and exit status. Fail-closed: a run the caller asked
    for that left no results file (a crash, a build failure, a taken port) is a failure, never a silent pass."""
    e = dict(os.environ if env is None else env)
    d = e.get("X402C_DIR", "x402-conformance")
    want = {name: e.get(var) == "true" for name, var in (("live.json", "X402C_WANT_LIVE"),
                                                          ("resource-402.json", "X402C_WANT_402"),
                                                          ("resource-server.json", "X402C_WANT_PROBE"),
                                                          ("offline.json", "X402C_WANT_OFFLINE"))}
    bad: list[str] = []
    silent: list[str] = []   # XC-431: addresses that gave no answer; red like a failure, and exit code 2 when nothing else is
    build_failed = os.path.exists(os.path.join(d, "probe-build-failed"))
    for name, wanted in want.items():
        # The probe step marks a failed build and exits 0, so fail-on-error decides the job; the summary names it. The
        # marker wins over a resource-server.json beside it: that file is an earlier run's, not this one's.
        if wanted and name == "resource-server.json" and build_failed:
            bad.append(f"{name}: building the probe failed, so nothing was run; see the step log")
        elif wanted and not os.path.exists(os.path.join(d, name)):
            bad.append(f"{name}: the requested run produced no results (it crashed or could not start); see the step log")
    rows, malformed = collect_checked(d) if os.path.isdir(d) else ([], [])
    if build_failed:  # an earlier run's probe file is neither shown nor judged
        rows = [r for r in rows if r["source"] != "resource-server.json"]
        malformed = [(n, w) for n, w in malformed if n != "resource-server.json"]
    # A results file the run left broken (a crash mid-write) is a failure the summary names; fail-on-error decides the
    # job as for any other failure, and the summary is still written.
    for name, why in malformed:
        bad.append(f"{name}: {why}; see the step log")
    unsupported = False
    # XC-294: a check that could not be graded is named in a warning, and the run reads incomplete, never pass; it fails
    # the job only with fail-on-unsupported (X402C_FAIL_ON_UNSUPPORTED=true).
    not_graded: list[str] = []
    for r in rows:
        if r["pass"] or r["severity"] != "error" or r.get("status") == "not_applicable":   # what doesn't apply fails nobody
            continue
        if quiet := no_answer_of(r):
            silent.append(f"{r['target']}: {r['id']} not graded: {quiet}")
        elif isinstance(r["detail"], dict) and r["detail"].get("status") == "unsupported":
            unsupported = True
            not_graded.append(f"{r['target']}: {r['id']} unsupported, not graded (the probe can grade only Solana devnet "
                              "or Base Sepolia exact routes)")
        elif r["id"] == "RX" and isinstance(r["detail"], dict):
            bad.append(f"{r['target']}: the probe did not complete: {r['detail'].get('error')}")
        else:
            bad.append(f"{r['target']}: {r['check']}")
    # A results file the caller asked for that holds no check passed nothing: it is a failure, not a vacuous pass
    # (resource-server.json with a resource is named below, with how many checks it ran).
    stopped_named: set[str] = set()
    for name, wanted in want.items():
        if not wanted or not os.path.exists(os.path.join(d, name)) or any(r["source"] == name for r in rows) \
                or any(m == name for m, _ in malformed):  # a broken file is named above, by why it is broken
            continue
        if name == "resource-server.json":
            stopped_named.add(name)
            continue
        bad.append(f"{name}: no check ran, so nothing passed; see the step log")
    rsv = os.path.join(d, "resource-server.json")
    if want["resource-server.json"] and os.path.exists(rsv) and not build_failed:
        with open(rsv) as f:
            doc = json.load(f)
        core = [c for c in doc.get("results", []) if not c["check"].startswith(("R11", "R14"))]
        n = len(core)
        if doc.get("resource") and not doc.get("error") and not unsupported and n < 11 and all(c["pass"] for c in core):
            bad.append(f"{doc.get('resource')}: the probe stopped after {n} checks")
        elif "resource-server.json" in stopped_named and not doc.get("error"):
            bad.append("resource-server.json: no check ran, so nothing passed; see the step log")
    if not any(want.values()):
        bad.append("nothing to check: set facilitators, resources, advertised, resource-url or offline")
    fail_unsupported = e.get("X402C_FAIL_ON_UNSUPPORTED", "false") == "true"
    result = "fail" if bad or silent else ("incomplete" if not_graded else "pass")
    # XC-483: a warning is seen: every one of the run stands ABOVE the table, with its check's id and its target. The rows
    # may be Node's or Python's: the warnings are read from the results themselves. No result and no exit code moves by it.
    warned = [(r["target"], w) for r in rows for w in warnings_of([r])]
    count = counted_warnings([w for _, w in warned])   # the warnings' lines are below it here
    seen = ([f"**{count}.** "
             + ("It fails this job, because fail-on-warning is set. " if e.get("X402C_FAIL_ON_WARNING", "false") == "true" else
                "A warning fails no job: the result above and the exit code are what they are without it. ")
             + "Read it before you ship."]
            + [f"- **{w['check']}** on {t}: {w['warning']}" for t, w in warned] + [""]) if warned else []
    if warned and result == "pass":
        # no badge is offered while a warning stands: the file this job writes is no passing badge, and the reader is told
        # what that means for a badge that a page of theirs already shows
        said_of_badge = badge(rows, result)["message"]
        seen[-1:] = [f"No passing badge is written while a warning stands: badge.json says \"{said_of_badge}\". A badge that a "
                     "page of yours already shows from an earlier run stays as it is until you publish this file.", ""]
    # XC-479: beside which line, above the table. A list may come from outside: each line is one piece of code and nothing else
    faults = ["- `" + line.replace("`", "'").replace("<!--", "< !--") + "`" for line in fault_lines(rows)]
    out = [f"## x402 Conformance: {result}", "", *seen, *faults, *([""] if faults else []),
           "| target | check | result |", "|---|---|---|"]
    for r in rows:
        mark = ("deprecated, not counted" if S.retired_for(r["id"]) else
                "pass" if r["pass"] else "not applicable" if r.get("status") == "not_applicable" else
                "no answer" if no_answer_of(r) else "FAIL" if r["severity"] == "error"
                else r["severity"])
        target = "suite self-test (" + r["target"] + ")" if r["source"] == "offline.json" else r["target"]
        out.append(f"| {target} | {r['check']} | {mark}{_nothing(r)} |")
    said = [b for b in bad if b.endswith("see the step log") or b.startswith("nothing")] + silent
    out += [""] + [f"- {b}" for b in said]
    out += ["", *KF.closing(KF.named_in(d) or KF.member([__version__]))]
    out += ["", "How to fix a failed check: " + fixes(), "",
            "Checks map to spec text; they are not a certification of x402 conformance. "
            "Docs: https://github.com/atsp-protocol/x402-conformance", "",
            f"Tested with x402-conformance v{__version__} by Optitransfer: {REPO}", "", CI_LINE]
    if e.get("GITHUB_STEP_SUMMARY"):
        with open(e["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("\n".join(out) + "\n")
    if os.path.isdir(d):
        failed = [r for r in rows if not r["pass"] and r["severity"] == "error" and r.get("status") != "not_applicable"
                  and not no_answer_of(r)]
        comment = [COMMENT_MARKER] + out[:1] + [""]
        counted = [r for r in rows if S.retired_for(r["id"]) is None]
        # a check that had nothing to look at did not pass: it is counted as what it is, as the job summary beside this says
        passed = [r for r in counted if r["pass"]]
        idle = len(counted) - len(passed) - len([r for r in failed if r in counted]) - len(silent)
        comment += ([f"{len(passed)}/{len(counted)} checks pass." + (f" {idle} had nothing to grade." if idle > 0 else "")]
                    if rows else [])
        comment += ["", *faults[:10]] if faults else []
        comment += ["", *seen[:11]] if seen else []   # XC-483: the warnings stand in the comment too, before any table
        if failed:
            comment += ["", "| target | failed check | how to fix |", "|---|---|---|"]
            comment += [f"| {r['target']} | {r['check']} | [FIXES.md#{r['id'].lower()}]({anchor(r['id'])}) |"
                        for r in failed[:50]]
        comment += [f"- {b}" for b in said]
        comment += ["", "<sub>x402-conformance " + __version__ + ". Checks map to spec text; they are not a "
                        "certification. Full table in the job summary.</sub>"]
        with open(os.path.join(d, "pr-comment.md"), "w") as f:
            f.write("\n".join(comment) + "\n")
        with open(os.path.join(d, "badge.json"), "w") as f:
            json.dump(badge(rows, result), f, indent=1)
            f.write("\n")
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a") as f:
            f.write(f"result={result}\n")
    for b in [*bad, *silent]:
        print(f"::error title=x402 Conformance::{b}")
    for b in not_graded:
        print(f"::{'error' if fail_unsupported else 'warning'} title=x402 Conformance::{b}")
    fail_warning = bool(warned) and e.get("X402C_FAIL_ON_WARNING", "false") == "true"
    if fail_warning:
        print(f"::error title=x402 Conformance::{count}, and fail-on-warning is set")
    code = 1 if bad else 2 if silent else 1 if (not_graded and fail_unsupported) or fail_warning else 0
    if code == 0 and rows and not graded_any(rows):
        # XC-461: the files are there and no check in them ended as pass or fail: the job must not read as if something
        # was looked at
        print(f"::error title=x402 Conformance::NOTHING WAS GRADED (exit 2): {why_nothing(rows)}")
        code = 2
    return code if e.get("X402C_FAIL", "true") == "true" else 0


def provenance() -> dict[str, str]:
    """Who made the tool that wrote a results document (XC-95): the suite, its version, the publisher and the repo."""
    return {"suite": "x402-conformance", "version": __version__, "publisher": "Optitransfer", "repo": REPO}


PROBE_NETWORKS: Final = ("auto", S.SOLANA_DEVNET, "eip155:84532")
MAINNET_IDS: Final = frozenset({S.SOLANA_MAINNET, "eip155:1", "eip155:8453", "eip155:137", "eip155:42161", "eip155:10",
                                "eip155:43114", "eip155:56", "eip155:1329", "eip155:143", "eip155:196", "eip155:480"})
ROW_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
LOOPBACK_HOSTS: Final = ("127.0.0.1", "localhost", "::1", "[::1]")


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or ""


def action_evidence_guard(env: dict[str, str] | None = None) -> int:
    """The Action's evidence mode, before any request (XC-94): a row name, and no mainnet network for the probe."""
    e = dict(os.environ if env is None else env)
    bad: list[str] = []
    row = e.get("X402C_ROW", "")
    if not ROW_NAME.match(row):
        bad.append(f"evidence: true needs row: <name>, lower case letters, digits, '.', '_' or '-' (got {row!r})")
    net = e.get("X402C_NETWORK", "auto") or "auto"
    if net in MAINNET_IDS or net not in PROBE_NETWORKS:
        bad.append(f"evidence mode runs on testnet or devnet only: network {net!r} is not one of {', '.join(PROBE_NETWORKS)}")
    for b in bad:
        print(f"::error title=x402 Conformance::{b}")
    return 1 if bad else 0


def _networks(doc: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k in ("network", "graded_on") and isinstance(v, str):
                out.add(v)
            else:
                out |= _networks(v)
    elif isinstance(doc, list):
        for v in doc:
            out |= _networks(v)
    return out


def action_evidence(env: dict[str, str] | None = None) -> int:
    """The Action's evidence mode, after the run (XC-94): one row's evidence bundle, ready to commit as
    evidence/impl-matrix/<row>/ (run.json as the tool wrote it, a README and SHA256SUMS), and the environment."""
    e = dict(os.environ if env is None else env)
    d = e.get("X402C_DIR", "x402-conformance")
    row = e.get("X402C_ROW", "")
    if action_evidence_guard(e):
        return 1
    src = next((n for n in ("resource-server.json", "resource-402.json", "live.json")
                if os.path.isfile(os.path.join(d, n))), None)
    if src is None:
        print("::error title=x402 Conformance::evidence: no results to bundle (set resource-url, resources or facilitators)")
        return 1
    with open(os.path.join(d, src), "rb") as f:
        raw = f.read()
    doc = json.loads(raw)
    targets = [str(doc.get("resource") or "")] if src == "resource-server.json" else [
        str(r.get("target", "")) for r in doc.get("results", []) if isinstance(r, dict)]
    local = all(_host(t) in LOOPBACK_HOSTS for t in targets if t)
    mainnet = sorted(_networks(doc) & MAINNET_IDS)
    if src == "resource-server.json":
        if mainnet:
            print("::error title=x402 Conformance::evidence: the probe graded a mainnet network "
                  f"({', '.join(mainnet)}); refused")
            return 1
        facilitator = str(doc.get("facilitator_double") or "")
        if facilitator and _host(facilitator) not in LOOPBACK_HOSTS:
            print("::error title=x402 Conformance::evidence: the facilitator is not on loopback; refused")
            return 1
    environment = "devnet" if local else ("live" if mainnet else "testnet")
    out = os.path.join(d, "evidence-bundle", row)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "run.json"), "wb") as fw:
        fw.write(raw)
    summary = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
    readme = [f"# {row}: a row of the x402-conformance matrix", "",
              f"- Environment: {environment}"
              + (" (GET-only checks of an unpaid 402; nothing was paid)" if environment == "live" else ""),
              f"- Results file: `{src}`, unchanged, written by {doc.get('tool') or 'x402-conformance'}",
              f"- Target: {', '.join(t for t in targets if t) or 'none'}",
              f"- Run at: {doc.get('run_at', '')}",
              f"- Checks: {summary.get('checks', '?')}, failed: {summary.get('failed', '?')}",
              f"- Made with x402-conformance v{__version__} by Optitransfer: {REPO}", "",
              "Check the files with `shasum -a 256 -c SHA256SUMS` from this directory. To list this row, open the",
              f"'Add or update my row' form ({REPO}/issues/new?template=matrix-row.yml) or a PR that adds this",
              "directory as evidence/impl-matrix/<row>/ (docs/MATRIX.md, Rerun or get listed).", ""]
    with open(os.path.join(out, "README.md"), "w") as fm:
        fm.write("\n".join(readme))
    def _sha(n: str) -> str:
        with open(os.path.join(out, n), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    sums = "".join(f"{_sha(n)}  {n}\n" for n in ("README.md", "run.json"))
    with open(os.path.join(out, "SHA256SUMS"), "w") as fs:
        fs.write(sums)
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a") as fo:
            fo.write(f"evidence-dir={out}\nenvironment={environment}\n")
    print(f"x402 Conformance: evidence for row {row} ({environment}) in {out}")
    return 0


def evidence_verify(report: str, log: str | None) -> int:
    """x402conf evidence verify (XC-387)."""
    try:
        with open(report, encoding="utf-8") as f:
            doc = json.load(f)
        raw = None
        if log is not None:
            with open(log, "rb") as fb:
                raw = fb.read()
    except (OSError, ValueError) as e:
        print(f"x402conf evidence: could not be read: {e}", file=sys.stderr)
        return 2
    bad, notes = EV.verify(doc, raw)
    for line in notes:
        print(line)
    for line in bad:
        print(f"FAIL {line}")
    print("evidence: " + (f"{len(bad)} difference(s)" if bad else "no difference"))
    return 1 if bad else 0


def _evidence() -> dict[str, Any]:
    """Evidence v2: the format, the versions a rerun needs to reproduce the result, and the provenance."""
    return {"evidence": S.EVIDENCE_FORMAT,
            "versions": {"x402-conformance": __version__, "python": platform.python_version()},
            "provenance": provenance()}


def main(argv: list[str] | None = None) -> int:
    SAID_WARNINGS.clear()
    KF.use(None)
    try:
        code = run_command(argv)
    except ST.NotStarted as e:
        code = not_started(argv, str(e))
    finally:
        ST.close()
    args = sys.argv[1:] if argv is None else argv
    # argparse takes a shortened option too (--fail-on-w): it must not be taken and then forgotten
    asked = any(a.startswith("--fail-on-w") and "--fail-on-warning".startswith(a) for a in args)
    if code == 0 and SAID_WARNINGS and asked:
        print("x402conf: a warning stands, and --fail-on-warning was given (exit 1): "
              + ", ".join(dict.fromkeys(SAID_WARNINGS)), file=sys.stderr)
        return 1
    return code


def not_started(argv: list[str] | None, why: str) -> int:
    """The report of a run that --start could not bring to its first question, or whose server ended by itself: exit 2."""
    a = parser().parse_args([x for x in (sys.argv[1:] if argv is None else argv) if x != "--"])
    kind, said = "resource-402" if a.mode == "resource" else "facilitator-supported", ST.close()
    targets = [*a.targets, *a.url]
    rows: list[dict[str, Any]] = [{"target": t, "checks": [], "error": why} for t in targets]
    whole = with_reports(rows, [make_report(kind, t, [], error=why, options={"started": True}) for t in targets])
    said_and_written(whole_text({"tool": f"x402-conformance {__version__}", **_evidence(),
                                 "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "via": H.via(), "links": LINKS,
                                 **whole, "mode": "resource-GET-only" if a.mode == "resource" else "live-GET-only",
                                 "error": why, "results": rows, **said}), a.out)
    print(f"x402conf {a.mode}: {why}", file=sys.stderr)
    return 2


def behind_the_command(args: list[str], ap: argparse.ArgumentParser) -> str | None:
    """The line that somebody meant who wrote an option before its command (`x402conf --list-checks resource`), or None."""
    if not args or not args[0].startswith("-") or args[0] in ("-h", "--help", "--version"):
        return None
    commands = next(x for x in ap._actions if isinstance(x, argparse._SubParsersAction)).choices or {}
    at = next((i for i, x in enumerate(args) if x in commands), None)
    return None if at is None else shlex.join(["x402conf", args[at], *args[at + 1:], *args[:at]])


def run_command(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--"]:  # `pipx run ... x402conf -- --version` passes the separator through
        args = args[1:]
    if args[:1] == ["devnet"]:
        from .devnet import runner

        return runner.main(args[1:])
    if args[:1] == ["parity"]:
        from .parity import runner as parity_runner

        return parity_runner.main(args[1:])
    ap = parser()
    if right := behind_the_command(args, ap):
        print(f"x402conf: an option goes behind the command it belongs to. Write: {right}", file=sys.stderr)
        return 2
    a = ap.parse_args(args)
    if a.mode == "ci-file":
        if a.list_checks:
            print(list_checks("ci-file"))
            return 0
        if a.report is None:
            ap.error("ci-file needs --from REPORT.json")
        return _ci_file(a.report, a.gitlab)
    if a.mode == "compare":   # it reads two files, and has no checks to list
        if a.list_checks:
            print(json.dumps({"command": "compare", "checks": [], "note": "compare reads two reports; it runs no check"},
                             indent=1))
            return 0
        if a.old is None or a.new is None:
            ap.error("compare takes two reports, OLD and NEW")
        code, to_out, to_err = CMP.run(CMP.load(a.old), CMP.load(a.new), a.json)
        sys.stdout.write(to_out)
        sys.stderr.write(to_err)
        return code
    if a.mode == "evidence":   # it grades nothing, so it has no checks to list
        if a.action == "verify-signature":
            if a.repo is None or a.log is not None:
                ap.error("evidence verify-signature needs --repo OWNER/NAME, and takes no --log")
            rc, lines = signed_report.verify_signature(a.report, a.repo, a.commit)
            print("\n".join(lines))
            return rc
        if a.repo is not None or a.commit is not None:
            ap.error("--repo and --commit belong to evidence verify-signature")
        return evidence_verify(a.report, a.log)
    if a.list_checks:
        print(list_checks(a.mode))
        return 0
    if a.mode in ("live", "resource"):
        a.targets = [*a.targets, *a.url]
    if a.mode in ("live", "resource") and not a.targets and getattr(a, "advertised", None) is None:
        ap.error(f"{a.mode} needs at least one URL")  # exits 2, as before
    if a.mode == "pr-comment" and not a.file:
        ap.error("pr-comment needs FILE")
    if a.timeout is not None and not a.timeout > 0:
        ap.error("--timeout must be more than 0 seconds")
    global TIMEOUT
    TIMEOUT = a.timeout
    KF.use(a.known_faults)   # XC-479: read once, before the run, and only when it is asked for
    if a.mode == "watch":
        return _watch(a)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if a.mode == "report":
        return report(a)
    if a.mode == "demo":
        return demo(a)
    if a.mode == "pr-comment":
        rc = pr_comment(a.file)
        if a.json:
            print(json.dumps({"command": "pr-comment", "file": a.file, "exit": rc}))
        return rc
    if a.mode in ("resource", "live"):
        try:
            pacer = _pacer(a)
        except ValueError as e:
            print(f"x402conf {a.mode}: {e}", file=sys.stderr)
            return 2
        if not _out(a.out):
            return 2
        if wrong := ST.problem(a.start, a.facilitator_env, a.offers, a.targets):
            print(f"x402conf {a.mode}: {wrong}", file=sys.stderr)
            return 2
    if a.mode == "resource" and a.advertised is not None:
        return _advertised(a, pacer, stamp)
    if a.mode == "resource":
        method = a.method.upper()
        body: bytes | None = None
        if not re.fullmatch(r"[A-Z]+", method):
            print(f"x402conf resource: --method takes an HTTP method, e.g. POST (got {a.method!r})", file=sys.stderr)
            return 2
        if a.body is not None and method in ("GET", "HEAD"):
            print("x402conf resource: --body needs --method POST (or another method that takes a body)", file=sys.stderr)
            return 2
        if method != "GET" and a.malformed_header:
            print("x402conf resource: --malformed-header sends GET requests; it does not go with --method", file=sys.stderr)
            return 2
        # The owner rule: live requests to third parties are GET only. A request with another method goes to a host off
        # loopback only with the operator's written permission, as R16a's HEAD does (XC-145).
        off = [t for t in a.targets if method != "GET" and not PG.is_loopback(t)]
        if off and not (a.operator_permission or "").strip():
            print(f"x402conf resource: --method {method} off loopback needs --operator-permission REF (the operator's "
                  f"written permission for requests other than GET): {', '.join(off)}", file=sys.stderr)
            return 2
        if a.body is not None:
            try:
                with open(a.body, "rb") as fb:
                    body = fb.read()
            except OSError as e:
                print(f"x402conf resource: --body {a.body} could not be read: {e.strerror}", file=sys.stderr)
                return 2
        if a.well_known_url is not None:
            other = [t for t in a.targets if not same_origin(t, a.well_known_url)]
            if other:
                print(f"x402conf resource: --well-known-url {a.well_known_url} is not on the origin of {', '.join(other)}; "
                      "nothing was sent", file=sys.stderr)
                return 2
        ST.start(a.start, a.targets, a.facilitator_env, a.offers)
        manifests: dict[str, Any] = {}
        reqlog = EV.RequestLog() if a.log else None
        send = pacer.wrap(reqlog.wrap(PG.urlopen_no_redirect) if reqlog else None)
        rruns = [H.run_resource(t, opener=send, well_known=a.well_known, manifests=manifests,
                                unpaid_head=a.unpaid_head, malformed_header=a.malformed_header,
                                operator_permission=a.operator_permission, method=method, body=body,
                                well_known_at=a.well_known_url,
                                timeout=TIMEOUT or 15)
                 for t in a.targets]
        for r in rruns:  # XC-133: an R24 cut short keeps its cases; the run still says what the budget left unsent
            for c in r.get("checks", []):
                d = c.get("detail") if isinstance(c.get("detail"), dict) else {}
                if c["check"].split()[0] == "R24" and d.get("incomplete") and d.get("budget"):
                    r["skipped"] = f"{r['skipped']}; {d['budget']}" if r.get("skipped") else d["budget"]
        mode = ("resource-unpaid" if a.unpaid_head or a.malformed_header or method != "GET"
                else "resource-GET-only")
        options = {k: v for k, v in (("method", method if method != "GET" else None), ("body", a.body is not None),
                                     ("well_known", a.well_known), ("well_known_url", a.well_known_url),
                                     ("openapi", a.openapi), ("started", a.start is not None),
                                     ("malformed_header", a.malformed_header), ("unpaid_head", a.unpaid_head),
                                     ("operator_permission", bool(a.operator_permission)), ("timeout", TIMEOUT),
                                     ("max_requests", pacer.max_requests)) if v}
        # XC-447: P10 asked for and not graded stands in the report, with the reason. Not among `checks`: what reads those (the
        # Action's results, the listing) takes a row that isn't passed for a warning, and a server without a manifest has done
        # nothing wrong.
        unread: dict[str, list[dict[str, Any]]] = {}
        if a.well_known or a.well_known_url:
            why = {m["manifest"]: m.get("reason") for m in manifests_asked(rruns, manifests, a.well_known_url)}
            for r in rruns:
                if not any(c["check"].split()[0] == "P10" for c in r.get("checks", [])):
                    reason = why.get(a.well_known_url or well_known_url(r["target"]))
                    unread[r["target"]] = [{"check": P10, "pass": False, "status": "not_run", "severity": "warning",
                                            "detail": {"reason": reason or "the manifest was read, and P10 graded nothing"}}]
        written = reqlog.write(a.log) if reqlog else None
        reports = [make_report("resource-402", r["target"], r["checks"] + unread.get(r["target"], []), options=options,
                               log=written, facts=r.get("buyer_facts")) for r in rruns]
        for r, rep in zip(rruns, reports, strict=True):  # "evidence" at the top names the results format, so it stands here
            r["evidence"], r["buyer_facts"] = rep["evidence"], rep["buyer_facts"]
        extra: dict[str, Any] = ({"method": method, "operator_permission": a.operator_permission} if method != "GET" else {})
        if a.well_known or a.well_known_url:   # XC-423: a manifest that was asked for and not found is said, not passed over
            extra["manifests"] = manifests_asked(rruns, manifests, a.well_known_url)
            graded = {a.well_known_url or well_known_url(r["target"]) for r in rruns for c in r.get("checks", [])
                      if c["check"].split()[0] == "P10" and c.get("status") != "not_run"}
            for line in manifest_lines(extra["manifests"], graded):
                print(f"x402conf resource: {line}", file=sys.stderr)
        if a.openapi:
            extra["openapi"] = openapi_note.ask([(r["target"], r.get("http")) for r in rruns], method, manifests, send,
                                                TIMEOUT or 15)
            for told in extra["openapi"]:
                print(f"x402conf resource: note, {told['openapi']}: {told.get('note') or told['reason']}.", file=sys.stderr)
        extra.update(ST.finish())
        said_and_written(whole_text({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp,
                                     "mode": mode, "via": H.via(), "links": LINKS, **with_reports(rruns, reports),
                                     "results": rruns, **extra, "pacing": pacer.summary()}), a.out)
        for r in rruns:   # XC-462: a route that may take POST alone
            for told in (c["detail"][k] for c in r.get("checks", []) if c["check"].startswith("P1 ")
                         and isinstance(c.get("detail"), dict) for k in ("hint", "other_command") if c["detail"].get(k)):
                print("x402conf resource: " + (f"{r['target']}: " if len(rruns) > 1 else "") + told, file=sys.stderr)
        if a.share:
            for path, link in write_cases(reports):
                print(f"x402conf: anonymised case written to {path}. " + (
                    f"Review it, then submit it here (nothing was sent):\n{link}" if link else
                    "Nothing failed, so there is no case to share."), file=sys.stderr)
        for rep in reports:
            print(funnel_footer(rep), file=sys.stderr)
        return finish_exit("x402conf resource", said_zero("x402conf resource", failed_errors(rruns), a.fail_on_error),
                           unsupported_ids([c for r in rruns for c in r.get("checks", [])]), a.fail_on_unsupported,
                           silent_of([(r["target"], c) for r in rruns for c in r.get("checks", [])]), a.fail_on_error,
                           [c for r in rruns for c in r.get("checks", [])])
    if a.mode == "facilitator":
        try:
            return FC.main(a, TIMEOUT)
        except FC.Refused as e:
            print(f"x402conf facilitator: {e}", file=sys.stderr)
            return 2
    if a.mode == "live":
        ST.start(a.start, a.targets, a.facilitator_env, a.offers)
        try:
            runs = [H.run_live(t, opener=pacer.wrap(), timeout=TIMEOUT or 10) for t in a.targets]
        except H.UsageError as e:
            print(f"x402conf live: {e}", file=sys.stderr)
            return 2
        stand_in = ST.finish()
        sums = []
        names = write_supported_evidence(a.evidence, runs)
        for r in runs:
            if a.evidence and r["target"] in names:
                sums.append(f"{r['body_sha256']}  {names[r['target']]}")
        if a.evidence and names:
            with open(os.path.join(a.evidence, SUPPORTED_INDEX), "rb") as fh:
                sums.append(f"{hashlib.sha256(fh.read()).hexdigest()}  {SUPPORTED_INDEX}")
        options = {k: v for k, v in (("started", a.start is not None), ("timeout", TIMEOUT),
                                     ("max_requests", pacer.max_requests)) if v}
        whole = with_reports(runs, [make_report("facilitator-supported", r["target"], r.get("checks", []), error=r.get("error"),
                                                options=options) for r in runs])
        out = {"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": "live-GET-only", **whole,
               "results": runs, **stand_in, "pacing": pacer.summary()}
        text = whole_text(out)
        if a.evidence:
            os.makedirs(a.evidence, exist_ok=True)
            with open(os.path.join(a.evidence, "run.json"), "w") as f:
                f.write(text + "\n")
            sums.append(hashlib.sha256((text + "\n").encode()).hexdigest() + "  run.json")
            with open(os.path.join(a.evidence, "SHA256SUMS"), "w") as f:
                f.write("\n".join(sorted(sums, key=lambda s: s.split("  ")[1])) + "\n")
        said_and_written(text, a.out)
        for r in runs:   # an address of the other kind: the report says it at S0, and so does this line
            for c in r["checks"]:
                if isinstance(c.get("detail"), dict) and (told := c["detail"].get("other_command")):
                    print(f"x402conf live: {r['target'] + ': ' if len(runs) > 1 else ''}{told}", file=sys.stderr)
        said_warnings("x402conf live", whole.get("warnings") or [])
        KF.tell([c for r in runs for c in r["results"]], whole["known_faults"])
        return finish_exit("x402conf live", said_zero("x402conf live", failed_errors(runs), a.fail_on_error),
                           unsupported_ids([c for r in runs for c in r.get("checks", [])]), a.fail_on_unsupported,
                           silent_of([(r["target"], c) for r in runs for c in r.get("checks", [])]), a.fail_on_error,
                           [c for r in runs for c in r.get("checks", [])])
    res = {k: H.check_safety(f(), M.vectors()) for k, f in M.FAULTS.items()}
    res.update({k: H.check_safety(M.Reference(), M.vectors(), guard=g) for k, g in H.GUARD_FAULTS.items()})
    print(json.dumps({"tool": f"x402-conformance {__version__}", **_evidence(), "run_at": stamp, "mode": "offline",
                      **self_test(res), "results": res},
                     indent=1))
    ref_ok = all(r["pass"] for r in res["reference"])
    caught = all(any(not r["pass"] for r in v) for k, v in res.items() if k != "reference")
    return finish_exit("x402conf offline", not (ref_ok and caught), unsupported_ids(res["reference"]),
                       a.fail_on_unsupported)


if __name__ == "__main__":
    sys.exit(main())
