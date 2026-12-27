"""Regenerate the check table in docs/COVERAGE.md from CATALOG in src/x402conf/spec.py.

The page keeps its hand-written sections (networks, transports, stacks, facilitators, Lean models, what is not covered);
only the block between the two marker comments is generated: the check count by family and profile and one row per check
with its profile, basis, where it runs and how many controls and faulty builds it has.

Usage: python3 tools/build_coverage.py                 rewrites the generated block
       python3 tools/build_coverage.py --check         exits 1 if the block differs from what it would write
       python3 tools/build_coverage.py --root DIR ...  works on another checkout (the tests use a copy)

tests/test_coverage_doc.py runs the check in CI and shows that it fails on a stale page."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys

BEGIN = "<!-- generated from src/x402conf/spec.py by tools/build_coverage.py; edit RUNS there, not this block -->"
END = "<!-- end generated -->"

FAMILY = {
    "S": "Facilitator, `GET /supported` (S0 to S4 live; S5 offline)",
    "P": "Any paid URL's 402 answer, one unpaid GET",
    "W": "Sign-in-with-x on a paid route, behind the facilitator double",
    "F": "Facilitator safety, against doubles offline and on devnet",
    "D": "A facilitator's discovery API (Bazaar), GET only",
    "G": "An A2A agent's paid skill, against the HTTP route it mirrors",
    "R": "Resource server behind the facilitator double",
    "C": "Client, through a recording proxy; C4 ends a client that runs as a program, and starts it again",
    "U": "The upto scheme on a paid route, behind the scheme double",
    "B": "The batch-settlement scheme on a paid route and its redemption runs, behind the scheme double",
    "X": "Paid MCP tools, over the MCP transport (JSON-RPC over Streamable HTTP)",
}
# Where each check runs: the CLIs, the Action, the library exports and the harness (reviewed 2026-10-23).
RUNS: dict[str, str] = {}
for _i in ("S0", "S1", "S2", "S3", "S4"):
    RUNS[_i] = "`x402conf live`, Action `facilitators`, `x402conf demo` (the demo's own server)"
RUNS["S5"] = ("`x402conf offline` (needs `supported()` on the facilitator), `x402conf demo`; it grades the structure of each "
              "answer, not whether a kind accepts a payment")
RUNS["D1"] = ("`x402conf-svm discovery`, `checkDiscovery` from `x402-conformance-svm` (GET only), and MCP `x402_full_run`, "
              "where the site gave its permission")
RUNS["G1"] = "`x402conf-svm a2a`, and `checkA2aMirrorsHttp` from `x402-conformance-svm`"
for _i in ("P1", "P2", "P3", "P4", "P5", "P6", "P7"):
    RUNS[_i] = ("`x402conf resource`, `x402conf-svm resource`, `x402conf-svm live`, "
                + ("`x402conf-svm mcp` (the offer of a paid tool), " if _i in ("P3", "P4", "P5", "P7") else "")
                + "Action `resources`, pytest `check_payment_required`, MCP `x402_check_payment_required`, `x402conf demo` "
                "(the demo's own server)")
for _i in ("F1", "F2", "F3", "F4", "F5", "F6"):
    RUNS[_i] = "`x402conf offline`, `x402conf demo`, `x402conf devnet` (real `/verify` and `/settle` on Solana devnet)"
for _i in ("F3a", "F7", "F8", "F9", "F10", "F11", "F12", "F13", "F14", "F14a", "F15", "F20", "F21", "F22", "F23", "F24"):
    RUNS[_i] = "`x402conf offline`, `x402conf demo`"
RUNS["F16"] = "`python3 -m unittest tests.test_offline.F16`"
RUNS.update(dict.fromkeys(("F43", "F44", "F45", "F46", "F47", "F48", "F49"), ""))   # `x402conf facilitator` alone, below
# A model takes no part of the suite and nothing of the reader's. tools/check_admission.py lets an entry be one only with
# these words (XC-415).
MODEL = "a model in the suite's own tests that can't be pointed at anything of yours"
for _i in ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10"):
    RUNS[_i] = ("`x402conf-svm probe`, Action `resource-url`, `runConformance`, pytest `probe`, "
                "MCP `x402_probe_resource_server`, `x402conf-svm demo` (the demo's own server)")
for _i in ("R11", "R11a", "R11b", "R11c", "R11d", "R11e", "R11f"):
    RUNS[_i] = "`x402conf-svm probe` with the binding flags, Action `binding-*`"
RUNS["R11i"] = ("`x402conf-svm probe` with `--by-query` or `--by-method`, Action `binding-query-urls` and "
                "`binding-method-url`, where both answers declare sign-in-with-x")
RUNS["R37"] = "`x402conf-svm probe` (without a flag), and `probeOwnTerms` from `x402-conformance-svm`"
RUNS["R14"] = "`x402conf-svm probe --crash`, Action `crash`"
RUNS["R25"] = ("`x402conf-svm probe --fault-hook`, and `probeSettleFault` from `x402-conformance-svm`, "
               "with your server's fault hook, loopback")
for _i in ("W1", "W2", "W3"):
    RUNS[_i] = "`x402conf-svm siwx`, and `probeSiwx` from `x402-conformance-svm`"
for _i in ("R20", "R20a", "R20b"):
    RUNS[_i] = "`x402conf-svm probe --retry`, Action `retry`; `checkClientRetry` for clients"
RUNS["R20c"] = RUNS["R20d"] = "`x402conf-svm probe --retry`, Action `retry` (server only)"
LIB = {"R12": "probeParallel", "R13": "probeReplicas", "R15": "probeDelivery", "R36": "probeDelivery",
       "R16": "probeHead", "R16a": "probeUnpaidHead",
       "R17": "probeCacheLeak", "R18": "probePending", "R19": "probeFlows", "R21": "probePreempt",
       "R22": "probeStatus", "R23": "probeAbort", "R24": "probeMalformedHeader", "R27": "probeVerifyFaults",
       "R28": "probeIdenticalPayment", "R35": "probeIdenticalPayment", "R29": "probeUnpaidExecution",
       "R30": "probeSettlementResponse", "R31": "probeDuplicateHeaders", "R40": "probeAgainElsewhere",
       "R41": "probeAgainElsewhere", "R43": "probeRepeatedHeader", "R44": "probeAfterSale", "R45": "probeAfterSale",
       "R46": "probeToldPlainly", "R47": "probeToldPlainly", "R48": "probeToldPlainly", "R49": "probeStillSells",
       "R50": "probeLeavesEarly", "R53": "probeChainProof",
       "R51": "probeBlockDepth",
       "R33": "probeRefusedOrder", "R11g": "probeBodyBinding",
       "R11h": "probeItemBinding", "R42": "probeRefusedPaymentOrders", "R52": "probeBehind",
       "R54": "probeRefusedEffects", "X3": "probeEmptyAnswer",
       "X1": "checkMcpPaymentRequired",
       "X2": "probeMcpTransport", "X4": "probeMcpOwnTerms", "X6": "probeWalletTool"}
for _i, _fn in LIB.items():
    RUNS[_i] = f"library only: `{_fn}` from `x402-conformance-svm`"
# XC-392: from the command line against a client the user starts, or as a library call; both on loopback
CLIENT = {"C1": "checkClientHandles402", "C2": "checkClientOfferPolicy", "C3": "checkClientKeepsV2",
          "C4": "checkClientResumes",
          "C5": "checkClientRejectsPaymentRequiredContent", "C6": "checkClientReportsPrice", "C7": "checkClientRedirect",
          "C8": "checkClientHeaderEncoding", "C10": "checkClientEchoesExtensions", "C11": "checkClientStopsPaying",
          "C12": "checkClientKeepsTerms", "C13": "checkClientLostAnswer",
          "C14": "checkClientEndedOnArrival", "C15": "checkClientUnknownScheme",
          "C16": "checkClientAbsurdPrice", "C18": "checkClientTinyPrice",
          "C19": "checkClientOddChallenges", "C21": "checkClientKeepsTotal",
          "C17": "checkClientReportsReceipt",
          "C24": "checkClientCancelled",
          "C23": "checkClientKeepsOrigin",
          "C22": "checkClientSignIn", "C25": "checkClientSecondAddress",
          "C26": "checkClientTrust", "C27": "checkClientFlows"}
for _i, _fn in CLIENT.items():
    RUNS[_i] = f"`x402conf-svm client`, and `{_fn}` from `x402-conformance-svm`, loopback"
RUNS["C25"] = RUNS["C25"].replace("`x402conf-svm client`", "`x402conf-svm client --second-address-env`")
RUNS["C26"] = RUNS["C26"].replace("`x402conf-svm client`", "`x402conf-svm client --trust-env`")
# XC-393: from the command line with what each needs
for _i, _flag in {"R11g": "--body-cheap", "R13": "--replica", "R15": "--error-route", "R36": "--error-route",
                  "R19": "--extended", "R21": "--extended", "R40": "--extended", "R41": "--extended",
                  "R43": "--extended", "R44": "--extended", "R45": "--extended",
                  "R46": "--extended", "R47": "--extended", "R48": "--extended", "R49": "--extended", "R50": "--goods-from",
                  "R22": "--status-route", "R29": "--executed", "R31": "--extended",
                  "R11h": "--item-cheap", "R42": "--orders-url", "R52": "--behind",
                  "R53": "--chain-env", "R51": "--chain-env --waits-for-blocks",
                  "R54": "--effects-url"}.items():
    RUNS[_i] = f"`x402conf-svm probe {_flag}`, and `{LIB[_i]}` from `x402-conformance-svm`"
RUNS["R44"] = ("`x402conf-svm probe --extended`, for a paid tool `x402conf-svm mcp --paid --private-goods`, and "
               "`probeAfterSale` and `probeMcpAfterSale` from `x402-conformance-svm`")
RUNS["X5"] = "`x402conf-svm client --mcp`, and `checkMcpBuyer` from `x402-conformance-svm`, loopback"
RUNS["X3"] = f"`x402conf-svm mcp --paid --arguments-nothing`, and `{LIB['X3']}` from `x402-conformance-svm`"
for _i in ("X2", "X4"):
    RUNS[_i] = f"`x402conf-svm mcp --paid`, and `{LIB[_i]}` from `x402-conformance-svm`"
RUNS["X6"] = f"`x402conf-svm mcp --pays`, and `{LIB['X6']}` from `x402-conformance-svm`"
FULL = ("R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30", "R35")
for _i in FULL:
    RUNS[_i] = f"`x402conf-svm probe --full`, Action `full`, and `{LIB[_i]}` from `x402-conformance-svm`"
RUNS["R32"] = "`x402conf-svm probe --browser`, Action `browser`, and `probeBrowserClient` from `x402-conformance-svm`"
for _i in ("U1", "U2", "U3", "U4"):
    RUNS[_i] = "`x402conf-svm upto`, and `probeUpto` from `x402-conformance-svm`"
RUNS["R55"] = "`x402conf-svm upto`, and `probeEscrow` from `x402-conformance-svm`"
RUNS["B1"] = "`x402conf-svm batch`, and `probeBatch` from `x402-conformance-svm`"
RUNS["B2"] = RUNS["B3"] = RUNS["B4"] = "`x402conf-svm batch --redeem`, and `probeBatch` from `x402-conformance-svm`"
RUNS["R16a"] = ("`x402conf-svm live` and `x402conf resource --unpaid-head` (unpaid, paced; off loopback only with "
                "`--operator-permission`), and `probeUnpaidHead` from `x402-conformance-svm`")
RUNS["R24"] = ("`x402conf-svm live` and `x402conf resource --malformed-header` (unpaid, paced), and `probeMalformedHeader` "
               "from `x402-conformance-svm`")
RUNS["X1"] = "`x402conf-svm mcp` (one unpaid tools/call, paced), and `checkMcpPaymentRequired` from `x402-conformance-svm`"
RUNS["P9"] = "`x402conf resource`, when the 402 carries the bazaar extension"
# XC-347: graded wherever P1 is, the hosted tool too, when the 402 carries the bazaar extension (the demo's does not)
RUNS["P13"] = ("`x402conf resource`, `x402conf-svm resource`, `x402conf-svm live`, Action `resources`, pytest "
               "`check_payment_required`, MCP `x402_check_payment_required`, when the 402 carries the bazaar extension")
RUNS["P14"] = "`x402conf resource` and `x402conf-svm resource`, with `--method POST --body FILE`"
# XC-406: only from the seller's own list
RUNS["P17"] = "`x402conf resource` and `x402conf-svm resource`, with `--advertised FILE`, and Action `advertised`"
# XC-346: graded from the same one unpaid request as P1 to P7, wherever those run
for _i in ("P11", "P12"):
    RUNS[_i] = RUNS["P1"]
# XC-353: the same one request, read once more; not the demo, whose own route offers on Solana devnet
RUNS["P15"] = ("`x402conf resource`, `x402conf-svm resource`, `x402conf-svm live`, Action `resources`, pytest "
               "`check_payment_required`, MCP `x402_check_payment_required`, when an EVM exact offer names a token whose "
               "signing name the suite has read from its contract")
# XC-379: a project's own look at its own URL grades the same one unpaid GET
for _i in ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P11", "P12", "P13", "P15"):
    RUNS[_i] = RUNS[_i].replace("`x402conf resource`, ", "`x402conf resource`, `x402conf watch`, ", 1)
    assert "`x402conf watch`" in RUNS[_i], _i
RUNS["P10"] = "`x402conf resource --well-known`, or `x402conf resource --well-known-url` for a manifest elsewhere on the origin"

# XC-457: what `x402conf facilitator` grades: GRADED in src/x402conf/facilitator_command.py; the catalogue walk compares the two
SERVICE = ("S0", "S1", "S2", "S3", "S4", "F1", "F2", "F3", "F3a", "F4", "F5", "F7", "F8", "F10", "F11", "F12",
           "F13", "F14", "F14a", "F15", "F16", "F20", "F21", "F22", "F24", "F43", "F44", "F45", "F46", "F47", "F48", "F49")
for _i in SERVICE:
    RUNS[_i] += ((", " if RUNS[_i] else "") + "`x402conf facilitator` (a payment service started on its owner's machine, "
                 "with a stand-in for the chain)")


# How a check runs, for agent/catalog.json (XC-324). RUNS above says where, in words; ROUTES says the same as data:
#   kinds       the ways it can run (KINDS)
#   needs       what the caller gives it
#   method      the HTTP methods it sends to the target
#   network     the network it settles on, if any
#   keys        the key it signs with, if any
#   permission  when it needs the target operator's permission, and in what form
#   hosted      the hosted service's tools that run it
# tests/test_full_catalog.py holds this against RUNS and against the code; a check with no entry fails the build.
KINDS = {
    "live_read_only": "unpaid requests to a public URL; nothing is paid or signed",
    "hosted": "the hosted MCP server runs it on a public URL",
    "offline_double": "against the suite's own doubles, with no network",
    "fault_injected_local": "against your code on loopback, behind a double that injects the fault",
    "testnet_paid": "with real settlement on a public testnet",
    "own_ci": "in the target's own CI, with the GitHub Action",
}
CHECK_TOOL, FULL_TOOL = "x402_check_payment_required", "x402_full_run"
THROWAWAY = "a throwaway test key the suite makes; it holds nothing"
RECORD = ("hosted: only when the target's origin serves /.well-known/x402-conformance-permission.json allowing it; "
          "your own run off loopback: --operator-permission")
OFF_LOOPBACK = "off loopback: --operator-permission, the operator's written permission"


def _route(kinds: list[str], needs: str, method: list[str], network: str | None = None, keys: str | None = None,
           permission: str | None = None, hosted: tuple[str, ...] = ()) -> dict[str, object]:
    return {"kinds": kinds, "needs": needs, "method": method, "network": network, "keys": keys,
            "permission": permission, "hosted": list(hosted)}


ROUTES: dict[str, dict[str, object]] = {}
for _i in ("S0", "S1", "S2", "S3", "S4"):
    ROUTES[_i] = _route(["live_read_only", "own_ci"], "a facilitator's base URL", ["GET"])
ROUTES["S5"] = _route(["offline_double"], "a facilitator implementation with supported()", [])
for _i in ("P1", "P2", "P3", "P4", "P5", "P6", "P7"):
    ROUTES[_i] = _route(["live_read_only", "hosted", "own_ci"], "a paid URL", ["GET"], hosted=(CHECK_TOOL, FULL_TOOL))
for _i in ("P11", "P12"):
    ROUTES[_i] = dict(ROUTES["P1"])
ROUTES["P15"] = {**ROUTES["P1"], "needs": "a paid URL with an EVM exact offer for a token the suite has read"}
ROUTES["P9"] = _route(["live_read_only"], "a paid URL whose 402 carries the bazaar extension", ["GET"])
ROUTES["P13"] = {**ROUTES["P1"], "needs": "a paid URL whose 402 carries the bazaar extension"}
ROUTES["P10"] = _route(["live_read_only"], "a paid URL whose host serves /.well-known/x402", ["GET"])
for _i in (i for i in RUNS if i.startswith("F")):
    ROUTES[_i] = _route(["offline_double"], "a facilitator implementation, or none to run it on the suite's doubles", [])
for _i in ("F43", "F44", "F45", "F46", "F47", "F48", "F49"):
    ROUTES[_i] = _route([], "a facilitator", [])   # not against the suite's doubles; the line below names what is left
for _i in ("F1", "F2", "F3", "F4", "F5", "F6"):
    ROUTES[_i] = _route(["offline_double", "testnet_paid"], "a facilitator implementation, or a facilitator on Solana devnet",
                        ["POST"], network="Solana devnet, for the testnet run only", keys=THROWAWAY)
for _i in SERVICE:
    _r = ROUTES[_i]
    ROUTES[_i] = {**_r, "kinds": [*_r["kinds"], "fault_injected_local"],  # type: ignore[misc]
                  "needs": f"{_r['needs']}, or the command that starts your facilitator on loopback",
                  **({} if _i[0] == "S" else {"method": ["POST"], "keys": THROWAWAY})}   # S0 to S4 send a GET and sign nothing
for _i in (i for i in RUNS if i.startswith(("R", "W", "U", "B"))):
    ROUTES[_i] = _route(["fault_injected_local"], "your paid route on loopback, using the double as its facilitator",
                        ["GET", "POST"], keys=THROWAWAY)
for _i in ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R11a", "R11b", "R11c", "R11d",
           "R11e", "R11f", "R11i", "R14", "R20", "R20a", "R20b", "R20c", "R20d", *FULL, "R32"):
    ROUTES[_i]["kinds"] = ["fault_injected_local", "own_ci"]
# What a check needs BESIDE the route, with the option of `x402conf-svm probe` that takes it: a program that reads the catalogue
# can tell what to ask its user for. tests/test_what_a_check_needs.py holds each option against the command's own help.
_PAID, _TWO = "a paid route of yours on loopback", "two paid routes of yours on loopback with different prices"
BESIDE: dict[str, tuple[str, tuple[str, ...]]] = {
    **{i: (_TWO, ("--cheap", "--expensive")) for i in ("R11", "R11a", "R11b")},
    "R11c": (f"{_PAID} with one price for GET and another for POST", ("--by-method",)),
    "R11d": (f"{_PAID}, at two URLs that differ in the query and in the price", ("--by-query",)),
    "R11e": (f"{_PAID} with a parameter in its path", ("--param", "--free")),
    "R11f": (f"{_TWO} that declare sign-in-with-x, on Base Sepolia", ("--siwx-cheap", "--siwx-expensive")),
    "R11i": (f"{_PAID} that has two prices by its query or by its method, and declares sign-in-with-x, on Base Sepolia",
             ("--by-query", "--by-method")),
    "R11g": (f"{_PAID} that takes POST, and two files with bodies that have different prices",
             ("--body-cheap", "--body-dear")),
    "R13": (f"{_PAID}, and the same route on a second replica of your server", ("--resource", "--replica")),
    "R14": (f"{_PAID}, and a way to end your server and start it again",
            ("--start", "--crash", "--crash-kill", "--crash-restart")),
    "R22": (f"{_PAID} for each 2xx status that a handler of yours sets", ("--status-route",)),
    "R25": (f"{_PAID}, and an address that makes your server's next step after a settlement fail",
            ("--resource", "--fault-hook")),
    "R29": (f"{_PAID}, and an address that answers how often its handler has run", ("--resource", "--executed")),
    "R36": (f"{_PAID} whose handler answers 5xx or throws", ("--error-route", "--throws-route")),
    "R11h": (f"{_PAID}, and two items of it, each named in the address and in the body",
             ("--resource", "--item-cheap", "--item-cheap-body", "--item-dear", "--item-dear-body")),
    "R50": (f"{_PAID} whose answer is streamed, and the number of bytes that go out before the goods",
            ("--resource", "--goods-from")),
    "R42": (f"{_PAID}, an address where your orders can be read, and the words by which a paid one is known",
            ("--resource", "--orders-url", "--orders-paid-says")),
    "R52": (f"{_PAID} at your proxy, and the same route at the shop's own address behind it", ("--resource", "--behind")),
    "R51": (f"{_PAID} on Base Sepolia whose server reads the chain, the variable for its node, and its number of blocks",
            ("--resource", "--chain-env", "--waits-for-blocks")),
    "R53": (f"{_PAID} on Base Sepolia whose server looks at the chain, the variable it reads its node's address from, and "
            "the form in which a buyer names a transaction, if one does", ("--resource", "--chain-env", "--proof-header")),
    "R55": (f"{_PAID} whose offer holds the money in escrow, and one like it whose handler fails",
            ("--resource", "--error-route", "--throws-route")),
    "R54": (f"{_PAID}, and an address that answers how many effects of paid work there were, as one number",
            ("--resource", "--effects-url")),
    **{i: (_PAID, ("--resource", "--full")) for i in ("R12", "R16", "R17", "R18", "R23", "R27")},
    **{i: (_PAID, ("--resource", "--retry")) for i in ("R20", "R20a", "R20b", "R20c", "R20d")},
    **{i: (_PAID, ("--resource", "--extended")) for i in ("R19", "R21", "R31", "R40", "R41", "R43", "R44", "R45",
                                                                       "R46", "R47", "R48", "R49")},
}
for _i, (_what, _options) in BESIDE.items():
    ROUTES[_i]["needs"] = f"{_what}, using the double as its facilitator ({', '.join(_options)})"
ROUTES["R16a"] = _route(["live_read_only", "hosted"], "a paid URL that answers GET", ["HEAD"], permission=RECORD,
                        hosted=(FULL_TOOL,))
ROUTES["R24"] = _route(["live_read_only", "hosted"], "a paid URL", ["GET"], permission=RECORD, hosted=(FULL_TOOL,))
ROUTES["D1"] = _route(["live_read_only", "hosted"], "a facilitator's base URL", ["GET"], permission=RECORD,
                      hosted=(FULL_TOOL,))
ROUTES["P14"] = _route(["live_read_only"], "a paid URL, with the method and the body the route is declared to take",
                       ["POST"], permission=OFF_LOOPBACK)
ROUTES["P17"] = _route(["live_read_only", "own_ci"], "your own list of what you advertise (docs/ADVERTISED.md)",
                       ["GET", "POST"],
                       permission="off loopback, for a row with POST, PUT or PATCH: --operator-permission")
ROUTES["G1"] = _route(["live_read_only"], "an A2A agent's URL and the HTTP route it mirrors", ["POST", "GET"],
                      permission=OFF_LOOPBACK)
ROUTES["X1"] = _route(["live_read_only"], "a paid MCP server's Streamable HTTP URL and a tool name", ["POST"],
                      permission=OFF_LOOPBACK)
ROUTES["X2"] = _route(["fault_injected_local"], "your paid MCP server on loopback", ["POST"], keys=THROWAWAY)
ROUTES["X4"] = dict(ROUTES["X2"])
ROUTES["X5"] = {**_route(["fault_injected_local"], "your client of a paid MCP tool, called against a loopback server", [],
                         keys=THROWAWAY),
                "keys": "your client's own: give it one that holds nothing, never one with money"}
ROUTES["X6"] = {**ROUTES["X2"], "needs": "the MCP server of your own wallet on loopback, with a test key that holds "
                                          "nothing, and its paying tool's name and arguments"}
ROUTES["X3"] = {**ROUTES["X2"], "needs": "your paid MCP server on loopback, and arguments for which its tool has no answer"}
for _i in (i for i in RUNS if i.startswith("C")):
    ROUTES[_i] = _route(["fault_injected_local"], "your x402 client, called against a loopback server", [], keys=THROWAWAY)
for _i in CLIENT:
    ROUTES[_i]["keys"] = "your client's own: give it one that holds nothing, never one with money"

# The statuses a result can carry besides pass and fail.
#   unsupported     nothing was graded: the target offers nothing this check can grade, or it was not run
#   not_applicable  the check does not apply to this target
#   not_run         the run was cut short by its request cap before the check was done, and nothing had failed
NOT_APPLICABLE = {"P1", "C2", "C3", "C5", "C6", "C7", "C8", "C10", "C11", "C12", "C16", "C17", "C21", "C22", "R28", "R15",
                  # a scheme on Solana: no allowance is shared, and the payment service refuses during a withdrawal
                  "U4", "B4",
                  # what a maker says of its buyer's program with --holds
                  "C23", "C24", "C26",
                  # XC-497: what a shop's own answer shows that it does not offer: the payment-identifier extension, an
                  # upfront or escrow flow, Permit2, GET on a route paid by another method, discovery endpoints
                  "R12", "R13", "R20a", "R20c", "R19", "R21", "R16", "R17", "D1",
                  # the root of a site has no other spelling
                  "R40",
                  # one payment buys a time, by the seller's word (--pays-for-a-time)
                  "R2", "R35", "R41",
                  # a purchase opens the whole path, by the seller's word (--sign-in-opens-the-path), or no sign-in is declared
                  "R11i",
                  # nobody said from which byte on a streamed answer is goods (--goods-from)
                  "R50",
                  # a server that shuts a caller out after many bad requests; an effect that is taken back later, by the
                  # seller's word (--effects-taken-back); a route without money in escrow
                  "R49", "R54", "R55",
                  # one route alone, by the seller's word (--one-route); a payment on Solana, or a sale without a signed receipt
                  "R11", "R44", "R45",
                  # a wallet's server on stdio, by its maker's word (--url stdio)
                  "X6",
                  # a facilitator that exposes no simulated chain has none to move forward
                  "F7", "F8", "F9",
                  # the buyer's side of R20b, by the library: a buyer whose maker says that it never retries, and that sent
                  # one payment and no second one, has no retry to grade
                  "R20b"}
# P1 and S0 are the first request: with no HTTP status at all they are not graded (XC-431)
# P17: a list of which no row may be asked grades nothing
NEVER_UNSUPPORTED = {i for i in RUNS if i[0] in "SFP"} - {"P1", "S0", "P17"}
# P10: the manifest it reads could not be fetched, or the list was cut short by its cap
NOT_RUN = {"P10", "P17"}


def statuses(i: str) -> list[str]:
    return (["pass", "fail"] + ([] if i in NEVER_UNSUPPORTED else ["unsupported"])
            + (["not_applicable"] if i in NOT_APPLICABLE else []) + (["not_run"] if i in NOT_RUN else []))


def key(i: str) -> tuple[str, int, str]:
    m = re.match(r"([A-Z]+)(\d+)([a-z]?)", i)
    assert m, i
    return (m.group(1), int(m.group(2)), m.group(3))


def cell(s: str) -> str:
    return s.replace("|", "\\|")


def render(root: str) -> str:
    sys.path.insert(0, os.path.join(root, "src"))
    spec = importlib.import_module("x402conf.spec")
    cat = spec.CATALOG
    ids = sorted(cat, key=key)
    rows = []
    for i in ids:
        e = cat[i]
        where = RUNS.get(i, "")
        assert where, f"no run location for {i}: add it to RUNS in tools/build_coverage.py"
        rows.append(f"| {i} | {e['profile']} | {cell(e['basis'])} | {where} | {len(e.get('controls', []))} | "
                    f"{len(e.get('faulty', []))} |")
    fam: dict[str, list[str]] = {}
    for i in ids:
        fam.setdefault(key(i)[0], []).append(i)
    family_lines = "\n".join(f"- **{f}**: {FAMILY[f]}: {', '.join(fam[f])} ({len(fam[f])} checks)"
                             for f in ("S", "P", "F", "D", "R", "G", "C", "W", "U", "B", "X") if f in fam)
    by_profile = {p: [i for i in ids if cat[i]["profile"] == p] for p in ("normative", "security-profile", "resilience")}
    return f"""{BEGIN}

## Checks: {len(ids)} in the catalogue

{family_lines}

By profile: {len(by_profile['normative'])} normative (the specification says so,
by a MUST, a required field or a plain statement of the protocol), {len(by_profile['security-profile'])} security profile
(a hardening rule the spec leaves open), {len(by_profile['resilience'])} resilience (behaviour under failure).
Every check has at least one control that passes and one faulty build it catches, and CI runs every one of them
(`tests/test_offline.py`, `ts/test/`).

| check | profile | basis | where it runs | controls | faulty builds |
|---|---|---|---|---|---|
{chr(10).join(rows)}

{END}"""


# The transport table (XC-285): each row is fixed text, except a transport a check family grades, whose row is written
# from the ids that family has RELEASED (docs/check-ids.json), so a family with released checks is never called planned.
T_BEGIN = "<!-- transport rows generated by tools/build_coverage.py from docs/check-ids.json; edit TRANSPORTS there -->"
T_END = "<!-- end transport rows -->"
TRANSPORTS = [
    ("HTTP, V2 headers (`PAYMENT-REQUIRED`, `PAYMENT-SIGNATURE`, `PAYMENT-RESPONSE`)", None, "yes, every check"),
    ("HTTP, V1 bodies and `X-PAYMENT`", None,
     "S1 grades V1-only facilitators against V1; P1 to P7 read V1 answers; C3 catches a client that falls back to V1"),
    ("MCP transport (paid MCP tools)", "X",
     "graded over Streamable HTTP, a server reached by URL; a paid MCP server reached only over stdio is not graded"),
    ("Entry points", None,
     "`x402conf` and `x402conf-svm` CLIs, the GitHub Action, the vitest and jest matchers, node:test, pytest, the MCP "
     "server, the Vercel AI SDK and LangChain tools, the Docker image and a GitLab CI template; every one reports the "
     "same check ids"),
]


def released(root: str, family: str) -> list[tuple[str, str]]:
    """(id, first release) of every active check of the family that has shipped in a release."""
    path = os.path.join(root, "docs", "check-ids.json")
    if not os.path.exists(path):  # a partial copy (the page tests' --root) reads the registry this tool ships with
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "check-ids.json")
    with open(path, encoding="utf-8") as f:
        ids = json.load(f).get("ids", [])
    return [(str(c["id"]), str(c["first_release"])) for c in ids
            if re.fullmatch(family + r"\d+[a-z]?", str(c.get("id", ""))) and c.get("first_release")
            and c.get("status", "active") == "active"]


def transport_row(root: str, label: str, family: str | None, text: str) -> str:
    if family is None:
        return f"| {label} | {text} |"
    rel = released(root, family)
    if not rel:
        return f"| {label} | no, planned |"
    since = sorted({r for _, r in rel}, key=lambda v: [int(x) for x in re.findall(r"\d+", v)])[0]
    return f"| {label} | yes, {', '.join(i for i, _ in sorted(rel, key=lambda r: key(r[0])))} (since {since}): {text} |"


def render_transports(root: str) -> str:
    rows = "\n".join(transport_row(root, *t) for t in TRANSPORTS)
    return f"{T_BEGIN}\n| | covered |\n|---|---|\n{rows}\n{T_END}"


def splice_transports(page: str, block: str) -> str:
    a, b = page.find(T_BEGIN), page.find(T_END)
    if a < 0 or b < a:
        raise SystemExit("docs/COVERAGE.md has no generated transport rows: it needs their marker comments")
    return page[:a] + block + page[b + len(T_END):]


def splice(page: str, block: str) -> str:
    a, b = page.find(BEGIN), page.find(END)
    if a < 0 or b < a:
        raise SystemExit("docs/COVERAGE.md has no generated block: it needs the begin and end marker comments")
    return page[:a] + block + page[b + len(END):]


def main(argv: list[str]) -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if "--root" in argv:
        root = os.path.abspath(argv[argv.index("--root") + 1])
    out = os.path.join(root, "docs", "COVERAGE.md")
    with open(out, encoding="utf-8") as f:
        page = f.read()
    new = splice_transports(splice(page, render(root)), render_transports(root))
    rows = new.count("\n| ") - new.count("\n|---")
    if "--check" in argv:
        if new != page:
            print("docs/COVERAGE.md is out of date: run python3 tools/build_coverage.py")
            return 1
        print(f"docs/COVERAGE.md is current: {len(importlib.import_module('x402conf.spec').CATALOG)} checks in the block")
        return 0
    with open(out, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"wrote the generated block of docs/COVERAGE.md ({rows} table rows on the page)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
