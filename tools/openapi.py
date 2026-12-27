#!/usr/bin/env python3
"""XC-312: the OpenAPI 3.1 document of the hosted HTTP routes.

The address comes from deploy/cloudflare/hosts.json, the version from ts/mcp/package.json and the report's schema from
corpus/report.schema.json. Two files hold the same document: docs/site/openapi.json, published on the project site, and
deploy/cloudflare/well-known/openapi.js, the module the front Worker serves at /openapi.json.

    python3 tools/openapi.py           write both
    python3 tools/openapi.py --check   exit 1 when one is missing or stale

The sign-in routes (XC-309) are listed as optional ("x-optional"): they exist only when the operator turns sign-in on
(XC-338). tests/test_openapi.py fails when a route in the code is not here.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "docs/site/openapi.json"
MODULE = "deploy/cloudflare/well-known/openapi.js"
REPO = "https://github.com/atsp-protocol/x402-conformance"


def load(root: str, rel: str) -> dict:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return json.load(f)


def answer(description: str, schema: dict | None = None, kind: str = "application/json") -> dict:
    return {"description": description, "content": {kind: {"schema": schema or {"type": "object"}}}}


def sign_in(off: dict, text: dict) -> dict:
    """The seven routes of ts/mcp/src/oauth.ts (OAUTH_PATHS), served only when the operator turns sign-in on."""
    refused = answer("An OAuth error: error and error_description")
    form = {"required": True, "content": {"application/x-www-form-urlencoded": {"schema": {"type": "object"}}}}
    body = {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}}
    on = "Served only when sign-in is on. "

    def op(method: str, name: str, summary: str, description: str, responses: dict, **more: object) -> dict:
        return {method: {"operationId": name, "summary": summary, "description": on + description, "x-optional": True,
                         **more, "responses": {**responses, "404": off}}}

    resource = "The OAuth protected resource metadata (RFC 9728)"
    return {
        "/.well-known/oauth-authorization-server": op("get", "oauthServer", "The OAuth server metadata (RFC 8414)",
                                                      "Its endpoints and what it supports.", {"200": answer("The metadata")}),
        "/.well-known/oauth-protected-resource": op("get", "oauthResource", resource, "Which server signs in for /mcp.",
                                                    {"200": answer("The metadata")}),
        "/.well-known/oauth-protected-resource/mcp": op("get", "oauthResourceMcp", resource + ", for /mcp",
                                                        "The same document.", {"200": answer("The metadata")}),
        "/register": op("post", "oauthRegister", "Register an OAuth client (RFC 7591)",
                        "Only redirect URIs on the server's allow-list are accepted.",
                        {"201": answer("The client"), "400": refused}, requestBody=body),
        "/authorize": op("get", "oauthAuthorize", "Start the sign-in", "Redirects to GitHub.",
                         {"302": {"description": "To GitHub's sign-in page"}, "400": refused}),
        "/oauth/callback": op("get", "oauthCallback", "GitHub's answer to the sign-in", "Redirects back to the client.",
                              {"302": {"description": "To the client's redirect URI"}, "400": refused}),
        "/token": op("post", "oauthToken", "Exchange a code or a refresh token", "PKCE is required.",
                     {"200": answer("The tokens"), "400": refused}, requestBody=form),
    }


def monitor(refused: dict, error: dict, off: dict) -> dict:
    """The receiver of the payment monitor's counts (XC-401), served only when the owner switches it on."""
    word, number = {"type": "string"}, {"type": "integer", "minimum": 0}
    five = ["network", "scheme", "phase", "outcome", "reason"]
    row = {"type": "object", "required": [*five, "count"], "additionalProperties": False,
           "properties": {**{f: word for f in five}, "count": {"type": "integer", "minimum": 1}}}
    report = {"type": "object", "required": ["format", "id", "not_confirmed", "counts"], "additionalProperties": False,
      "properties": {
        "format": {"const": "x402-conformance.monitor/1"},
        "id": {"type": "string", "pattern": "^[0-9a-f]{64}$",
          "description": "The SHA-256 of the key's 32 bytes, in hex. Never the key"},
        "not_confirmed": {**number, "description": "Earlier counts whose report was not confirmed: they may have arrived"},
        "counts": {"type": "array", "items": row}}}
    kept = {"type": "object", "required": ["format", "kept_days", "hours"], "properties": {
        "format": {"const": "x402-conformance.monitor/1"}, "kept_days": number, "hours": {"type": "array", "items": {
            "type": "object", "required": ["hour", "not_confirmed", "counts"], "properties": {
                "hour": word, "not_confirmed": number, "counts": {"type": "array", "items": row}}}}}}
    on = "Served only when the operator switches it on. "
    key = {"security": [{"monitorKey": []}]}
    unread = answer("The counts cannot be reached now; retry after Retry-After seconds", refused)
    no_key = answer("The key is missing or has another form", error)
    often = answer("More than 30 requests with one key in a minute, reading and deleting together. Nothing was read or "
                   "deleted", refused)
    return {
        "post": {"operationId": "monitorReport", "summary": "Send one report of the payment monitor", "description": on +
                 "Counts only, at most 8 KB. The hour is the receiver's. See docs/MONITOR.md.",
                 "requestBody": {"required": True, "content": {"application/json": {"schema": report}}},
                 "responses": {"204": {"description": "Kept"},
                   "400": answer("Not a report in this format; nothing of it was kept", error),
                               "404": off, "413": answer("Larger than 8 KB", error),
                               "429": answer("More than 60 reports of one id in a minute, or no more new ids today. "
                                             "The report was not kept", refused), "503": unread}},
        "get": {"operationId": "monitorCounts", "summary": "The counts kept for a key, by hour", "description": on +
                "To the holder of the key alone.", **key,
                "responses": {"200": answer("The hours that are not over 35 days old; none for a key that is not known", kept),
                              "401": no_key, "404": off, "429": often, "503": unread}},
        "delete": {"operationId": "monitorDelete", "summary": "Delete everything kept for a key, at once",
          "description": on.strip(), **key,
                   "responses": {"204": {"description": "Deleted, or there was nothing"}, "401": no_key, "404": off,
                     "429": often, "503": unread}}}


def document(root: str = ROOT) -> dict:
    report = {k: v for k, v in load(root, "corpus/report.schema.json").items() if k not in ("$schema", "$id")}
    ref, error = {"$ref": "#/components/schemas/Report"}, {"$ref": "#/components/schemas/Error"}
    state = {"$ref": "#/components/schemas/PaymentState"}
    text = {"type": "string"}
    refused = {"$ref": "#/components/schemas/Refusal"}
    limited = answer("More than the allowed requests a minute from one address, or to the whole service. Nothing ran; "
                     "retry after Retry-After seconds",
                     refused)
    busy = answer("No slot came free in time, or the service is starting or did not answer. ran says whether anything ran; "
                  "retry after Retry-After seconds", refused)
    unread = answer("The counters cannot be read now; retry after Retry-After seconds", refused)
    url = {"name": "url", "in": "query", "required": True, "schema": {"type": "string", "format": "uri"},
           "description": "The paid URL, http or https. Percent-encode it."}

    def get(op: str, summary: str, description: str, responses: dict, **more: object) -> dict:
        return {"get": {"operationId": op, "summary": summary, "description": description, **more, "responses": responses}}

    off = answer("Not configured on this deployment", text, "text/plain")
    paths = {
        "/check": get("check", "Check an x402 402 answer (P1-P7), free",
                      "Sends one unpaid GET to the URL and grades its 402 answer against the x402 spec, as the MCP tool "
                      "x402_check_payment_required does. It never pays or signs. Private, loopback and metadata "
                      "addresses are refused. An answer may be up to 60 seconds old.",
                      {"200": answer("The report. summary.failed and each result's pass say what was found; a URL that "
                                     "could not be reached is a failed P1 with the reason", ref),
                       "400": answer("The url parameter is missing, repeated or not an http or https URL", error),
                       "429": limited, "503": busy}, parameters=[url]),
        "/full-run": get("fullRun", "The paid x402 Full External Assessment of one URL, testnets only",
                         "Served only when the paid tier is on. P1-P7, P11-P13 and P15; R16a and R24 with a "
                         "permission record from the URL's origin; D1 with a facilitator that serves one. Local or "
                         "self-hosted runs cover the rest.",
                         {"200": answer("The report, after the payment settled", ref),
                          "400": answer("Not charged: the run could not be made", state),
                          "402": answer("Payment required: the PAYMENT-REQUIRED header holds the terms. Nothing was charged"),
                          "403": answer("The free-run code is not known, was used or is too old", state),
                          "409": answer("This payment waits or runs, was settled, or has an outcome that is not known. No new "
                                        "offer: read state, and never make a second payment on unknown", state),
                          "429": limited,
                          "503": answer("No slot came free in time (not charged), or the service is starting or did not "
                                        "answer. ran says whether anything ran; retry after Retry-After seconds", refused),
                          "504": answer("Not charged: the run did not end in time and was stopped", state)},
                         parameters=[url, {"name": "PAYMENT-SIGNATURE", "in": "header", "required": False, "schema": text,
                                           "description": "The signed payment, base64 JSON"},
                                     {"name": "X402-FREE-RUN-CODE", "in": "header", "required": False, "schema": text,
                                      "description": "Instead of a payment: the code a settled payment gets when it is sent "
                                                     "again within ten minutes. It buys one run"},
                                     {"name": "facilitator", "in": "query", "required": False,
                                           "schema": {"type": "string", "format": "uri"},
                                           "description": "A facilitator base URL, to check its discovery endpoints"}]),
        "/mcp": {"post": {"operationId": "mcp", "summary": "The MCP endpoint (Streamable HTTP, JSON-RPC 2.0)",
                          "description": "initialize, tools/list, tools/call, resources/list and resources/read, as the "
                                         "Model Context Protocol defines them. Send Accept: application/json, "
                                         "text/event-stream.",
                          "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                          "responses": {"200": answer("A JSON-RPC response"), "429": limited, "503": busy}}},
        "/healthz": get("healthz", "Liveness", "Answered at the edge, without reaching the checks.",
                        {"200": answer("ok", text, "text/plain")}),
        "/stats": get("stats", "Usage totals, numbers only",
                      "Checks run, MCP sessions, tool calls by tool name, Range hits and cache hits, for 24 hours, 7 days and "
                      "all time. No URL, address or identity is kept.", {"200": answer("The totals"), "503": unread}),
        "/stats/badge/{metric}.json": get(
            "statsBadge", "One usage total as a shields.io endpoint badge", "For a badge in a README.",
            {"200": answer("The badge"), "404": answer("No such counter", error), "503": unread},
            parameters=[{"name": "metric", "in": "path", "required": True, "description": "The counter",
                         "schema": {"type": "string", "enum": ["checks_run", "mcp_sessions", "tool_calls", "range_hits",
                                                               "cache_hits"]}}]),
        "/monitor": monitor(refused, error, off),
        "/openapi.json": get("openapi", "This document", "OpenAPI 3.1.", {"200": answer("This document")}),
        "/llms.txt": get("llms", "What is hosted here, for a language model", "Plain text with the hosted addresses.",
                         {"200": answer("The text", text, "text/plain"), "404": off}),
        "/agent/catalog.json": get("catalog", "Every check, machine readable",
                                   "Each check's id, property, spec basis, fix and where it can run. The same bytes as "
                                   "agent/catalog.json in the repository.", {"200": answer("The catalogue"), "404": off}),
        "/.well-known/agent.json": get("agentCard", "The A2A agent card", "The skills this surface offers.",
                                       {"200": answer("The card"), "404": off}),
        "/.well-known/agent-card.json": get("agentCardAlias", "The A2A agent card, at its newer path",
                                            "The same document as /.well-known/agent.json.",
                                            {"200": answer("The card"), "404": off}),
        "/.well-known/x402": get("x402Manifest", "The x402 manifest of the paid route",
                                 "Served only when the paid tier is on.", {"200": answer("The manifest"), "404": off}),
        "/.well-known/ai-catalog.json": get(
            "aiCatalog", "What this host offers, for agents and registries",
            "An AI catalog with three entries: the agent card, the MCP server's card and the skill.",
            {"200": answer("The catalog", kind="application/ai-catalog+json")}),
        "/mcp/server-card": get(
            "serverCard", "The card of the MCP server", "Name, version, description and the one remote address. The format is "
            "experimental and may change.", {"200": answer("The card", kind="application/mcp-server-card+json")}),
        **sign_in(off, text),
    }
    return {"openapi": "3.1.0",
            "info": {"title": "x402 Conformance, hosted", "version": load(root, "ts/mcp/package.json")["version"],
                     "description": "Checks of x402 payment endpoints over plain HTTP. The checks are the ones the CLIs, "
                                    "the Action and the MCP server run; every check id is explained in docs/FIXES.md.",
                     "contact": {"name": "x402 Conformance", "url": REPO}},
            "externalDocs": {"description": "The repository", "url": REPO},
            "servers": [{"url": load(root, "deploy/cloudflare/hosts.json")["mcp_base"]}],
            "paths": paths,
            "components": {"securitySchemes": {"monitorKey": {
                "type": "http", "scheme": "bearer", "description": "The 64 hex characters of the seller's own monitor key"}},
                "schemas": {"Report": report, "Error": {
                "type": "object", "required": ["error"], "properties": {"error": {"type": "string"}}},
                "Refusal": {"type": "object", "required": ["error", "ran", "not_done", "retry_after_s",
                                                            "request_id"], "properties": {
                    "error": {"description": "In words; on a JSON-RPC answer the error object, with the same facts in "
                                             "its data"},
                    "ran": {"enum": [False, None], "description": "false: nothing ran. null: the request was passed on and no "
                                                                  "answer came back, so it is not known. Also in X-Ran"},
                    "not_done": {"type": "string", "description": "What did not happen, in words"},
                    "retry_after_s": {"type": "integer", "description": "Seconds; also in Retry-After"},
                    "request_id": {"type": "string", "pattern": "^[0-9a-f]{32}$", "description": "An id to quote; also in "
                                   "X-Request-Id. Send your own in that form and it is used. It holds nothing of the caller"}}},
                "PaymentState": {"type": "object", "required": ["error", "state", "transaction", "retry_same_payment",
                                                                 "retry_after_s", "code", "valid_until"], "properties": {
                    "error": text, "state": {"enum": ["not_charged", "running", "settled", "unknown"]},
                    "transaction": {"type": ["string", "null"]}, "retry_same_payment": {"type": "boolean"},
                    "retry_after_s": {"type": ["integer", "null"]}, "code": {"type": ["string", "null"]},
                    "valid_until": {"type": ["string", "null"], "format": "date-time"},
                    "run_id": {"type": "string", "description": "The id of the run this payment belongs to, when it is known: "
                                                                 "the X-Request-Id of the request that started it"}}}}}}


def outputs(root: str = ROOT) -> dict[str, str]:
    text = json.dumps(document(root), indent=1, ensure_ascii=False)
    return {SITE: text + "\n",
            MODULE: "// Generated by tools/openapi.py: do not edit. The front Worker serves it at /openapi.json (XC-312).\n"
                    f"export default {text};\n"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a file is missing or stale")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    stale = []
    for rel, text in outputs(a.root).items():
        path = os.path.join(a.root, rel)
        if a.check:
            old = None
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    old = f.read()
            if old != text:
                stale.append(rel)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    for rel in stale:
        print(f"openapi: {rel} is stale or missing: run python3 tools/openapi.py", file=sys.stderr)
    print("openapi: " + (f"{len(stale)} stale" if stale else "current" if a.check else "wrote 2 files"))
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
