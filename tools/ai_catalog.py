#!/usr/bin/env python3
"""XC-383: the hosted server's AI catalog and the card of its MCP server, from this repository's own files.

    python3 tools/ai_catalog.py                        write deploy/cloudflare/well-known/ai-catalog.js and the link in the
                                                       head of docs/site/index.html
    python3 tools/ai_catalog.py --check                exit 1 when either is stale or was edited by hand
    python3 tools/ai_catalog.py --live --go            after the owner's deploy, on the owner's go: one GET of each document
                                                       from the MCP host of deploy/cloudflare/hosts.json and from no other;
                                                       writes evidence/hosted-catalog/live-<utc>.json
    python3 tools/ai_catalog.py --verify-record FILE   hold a record against hosts.json and the release's own file

The front Worker answers both without the container:
  /.well-known/ai-catalog.json   three entries: the A2A agent card, the MCP server's card, the skill. Written against the
                                 Agentic Resource Discovery specification 1.0, ards-project/ard-spec at 26273d71ca20.
  /mcp/server-card               name, version, description and the one remote address. Written against the MCP Server Card
                                 extension, modelcontextprotocol/ext-server-card at 28db12c9b4a3: experimental, it may change.

From agent/index.json, deploy/cloudflare/hosts.json and ts/mcp/server.json. Neither document carries a signature, an
attestation or a word about anybody else; the Range and the paid tools are not listed. Nothing is submitted to a registry.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
MODULE = "deploy/cloudflare/well-known/ai-catalog.js"
PAGE = "docs/site/index.html"
HOSTS = "deploy/cloudflare/hosts.json"
CATALOG_PATH, CARD_PATH = "/.well-known/ai-catalog.json", "/mcp/server-card"
CATALOG_TYPE, CARD_TYPE = "application/ai-catalog+json", "application/mcp-server-card+json"
CARD_SCHEMA = "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json"
SCHEMA = "x402-conformance.hosted-catalog/1"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
LARGEST = 1024 * 1024
TIMEOUT_S = 60.0
Json = dict[str, Any]
# A send returns (status, media type, body). Status 0: no answer came.
Send = Callable[[str, str], "tuple[int, str, bytes]"]

# Two to five questions for each entry that a user would ask and that it answers.
QUESTIONS = {
    "agent": ["Is the 402 answer of this paid URL valid x402?",
              "What does the x402 check P5 test, and how do I fix a failure?"],
    "mcp": ["Is the 402 answer of this paid URL valid x402?", "Why did x402 check R3 fail, and how do I fix it?",
            "How do I add x402 payment safety checks to my project's CI?"],
    "skill": ["How do I prove that my x402 server never serves content before settlement?",
              "What should I check before I pay an x402 endpoint I don't know?", "What does an x402 check id mean?"],
}


class OffHost(Exception):
    """The address is not the MCP host of hosts.json."""


def _load(root: Path, rel: str) -> Json:
    doc: Json = json.loads((root / rel).read_text(encoding="utf-8"))
    return doc


def mcp_base(hosts_file: Path = ROOT / HOSTS) -> str:
    base: str = json.loads(hosts_file.read_text(encoding="utf-8"))["mcp_base"]
    return base.rstrip("/")


def documents(root: Path = ROOT) -> tuple[Json, Json]:
    """The catalog and the server card."""
    index, record, base = _load(root, "agent/index.json"), _load(root, "ts/mcp/server.json"), mcp_base(root / HOSTS)
    remotes = [r for r in record["remotes"] if r["url"] == f"{base}/mcp"]
    if len(record["remotes"]) != 1 or len(remotes) != 1:
        raise SystemExit(f"ai_catalog: ts/mcp/server.json does not name {base}/mcp as its one remote address")
    if index["version"] != record["version"]:
        raise SystemExit("ai_catalog: agent/index.json and ts/mcp/server.json give two versions")
    card = {"$schema": CARD_SCHEMA, "name": record["name"], "version": record["version"], "description": record["description"],
            "remotes": [{"type": remotes[0]["type"], "url": remotes[0]["url"]}]}
    publisher, name = urlsplit(base).netloc, index["name"]

    def entry(kind: str, title: str, media: str, url: str, description: str, version: str | None) -> Json:
        return {"identifier": f"urn:air:{publisher}:{name}:{kind}", "displayName": title, "type": media, "url": url,
                "description": description, **({"version": version} if version else {}),
                "representativeQueries": QUESTIONS[kind]}

    skill = index["machine_readable"]["skill"]
    raw = index["repository"].replace("https://github.com/", "https://raw.githubusercontent.com/")
    catalog = {
        "specVersion": "1.0",
        "host": {"displayName": record["title"], "documentationUrl": f"{index['repository']}/blob/main/docs/USING.md"},
        "entries": [
            entry("agent", f"{record['title']}, agent card", "application/a2a-agent-card+json",
                  f"{base}/.well-known/agent-card.json", "Checks the 402 answer of a paid URL with one unpaid request, and "
                  "explains any check and its fix.", index["version"]),
            entry("mcp", f"{record['title']}, MCP server", CARD_TYPE, base + CARD_PATH, record["description"],
                  record["version"]),
            entry("skill", f"{record['title']}, skill", "application/agent-skills+md", f"{raw}/main/{skill}",
                  "When and how an agent runs the x402 checks: before it pays, and on a server its user owns.", None),
        ],
    }
    return catalog, card


def module_text(root: Path = ROOT) -> str:
    catalog, card = documents(root)
    return ("// Generated by tools/ai_catalog.py from agent/index.json, hosts.json and ts/mcp/server.json; do not edit.\n"
            f"export const AI_CATALOG = {json.dumps(catalog, ensure_ascii=False)};\n"
            f"export const SERVER_CARD = {json.dumps(card, ensure_ascii=False)};\n")


def from_module(text: str) -> tuple[Json, Json]:
    """The two documents out of a module this tool wrote."""
    found = dict(re.findall(r"^export const (AI_CATALOG|SERVER_CARD) = (\{.*\});$", text, re.M))
    return json.loads(found["AI_CATALOG"]), json.loads(found["SERVER_CARD"])


LINK = re.compile(r'<link rel="ai-catalog"[^>]*>\n')


def with_link(page: str, base: str) -> str:
    """The site's front page with the one link to the catalog, after its canonical link."""
    line = f'<link rel="ai-catalog" type="{CATALOG_TYPE}" href="{base}{CATALOG_PATH}">\n'
    return re.sub(r'(<link rel="canonical"[^>]*>\n)', lambda m: m.group(1) + line, LINK.sub("", page), count=1)


def outputs(root: Path = ROOT) -> dict[str, str]:
    page = (root / PAGE).read_text(encoding="utf-8")
    return {MODULE: module_text(root), PAGE: with_link(page, mcp_base(root / HOSTS))}


def stale(root: Path = ROOT) -> list[str]:
    return [rel for rel, text in outputs(root).items()
            if not (root / rel).is_file() or (root / rel).read_text(encoding="utf-8") != text]


# ---------------- the one live read ----------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


def send_once(url: str, accept: str) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers={"accept": accept, "user-agent": "x402-conformance-hosted-catalog-probe"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as r:
            return r.status, r.headers.get_content_type(), r.read(LARGEST)
    except urllib.error.HTTPError as e:
        return e.code, "", b""
    except (urllib.error.URLError, OSError):
        return 0, "", b""


def sha256(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def released(version: Any) -> tuple[Json, Json] | None:
    """The two documents at the release of this version, from git; None when that release has none."""
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return None
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"refs/tags/v{version}:{MODULE}"], capture_output=True, text=True)
    return from_module(r.stdout) if r.returncode == 0 else None


def problems(record: Json, hosts_file: Path = ROOT / HOSTS,
             release: Callable[[Any], tuple[Json, Json] | None] = released) -> list[str]:
    """What keeps a record from holding, worked out from its facts and never from its own verdict."""
    base, found = mcp_base(hosts_file), []
    if record.get("schema") != SCHEMA:
        found.append(f"schema is not {SCHEMA}")
    if record.get("urls") != [base + CATALOG_PATH, base + CARD_PATH]:
        found.append(f"the two requests did not go to {base}{CATALOG_PATH} and {base}{CARD_PATH}")
    if record.get("statuses") != [200, 200]:
        found.append(f"the answers were {record.get('statuses')}, not two times 200")
    if record.get("types") != [CATALOG_TYPE, CARD_TYPE]:
        found.append(f"the media types were {record.get('types')}")
    docs = release(record.get("version"))
    if docs is None:
        found.append("the version the server gave is no release that has these documents")
    elif record.get("sha256") != [sha256(d) for d in docs]:
        found.append(f"the documents differ from those of {record['version']}")
    return found


def read_live(base: str, send: Send = send_once, hosts_file: Path = ROOT / HOSTS,
              release: Callable[[Any], tuple[Json, Json] | None] = released) -> Json:
    """One GET of each document. The answers are data: compared and hashed, and no address in them is followed."""
    own, asked = urlsplit(mcp_base(hosts_file)), urlsplit(base)
    if (asked.scheme, asked.netloc) != (own.scheme, own.netloc):
        raise OffHost(f"{base} is not the MCP host of {hosts_file.name}: nothing was sent")
    host = f"{own.scheme}://{own.netloc}"
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    urls, answers, docs = [host + CATALOG_PATH, host + CARD_PATH], [], []
    for url, media in zip(urls, (CATALOG_TYPE, CARD_TYPE), strict=True):
        answers.append(send(url, media))
        try:
            docs.append(json.loads(answers[-1][2]))
        except (ValueError, RecursionError):
            docs.append(None)
    version = docs[1].get("version") if isinstance(docs[1], dict) else None
    record: Json = {"schema": SCHEMA, "run_at": at, "urls": urls, "statuses": [a[0] for a in answers],
                    "types": [a[1] for a in answers], "version": version, "sha256": [sha256(d) for d in docs]}
    record["problems"] = problems(record, hosts_file, release)
    record["verdict"] = "FAIL" if record["problems"] else "PASS"
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a file is stale or was edited by hand")
    ap.add_argument("--live", action="store_true", help="read both documents once from the MCP host of hosts.json")
    ap.add_argument("--go", action="store_true", help="the owner's go for that one read")
    ap.add_argument("--verify-record", metavar="FILE")
    a = ap.parse_args(argv)
    if a.verify_record:
        record = json.loads(Path(a.verify_record).read_text(encoding="utf-8"))
        found = problems(record)
        print("\n".join(found) if found else f"{a.verify_record}: both documents are those of {record['version']}")
        return 1 if found else 0
    if a.live:
        if not a.go:
            print("ai_catalog: nothing sent. The one live read is --live --go, after the owner's deploy.")
            return 2
        record = read_live(mcp_base())
        out = ROOT / "evidence" / "hosted-catalog" / f"live-{record['run_at'].replace('-', '').replace(':', '')}.json"
        out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        print(f"ai_catalog: {record['verdict']}: {'; '.join(record['problems']) or record['version']}; "
              f"written to {out.relative_to(ROOT)}")
        return 1 if record["problems"] else 0
    old = stale()
    if a.check:
        print(f"ai_catalog: stale: {', '.join(old)}: run python3 tools/ai_catalog.py" if old else "ai_catalog: current")
        return 1 if old else 0
    for rel, text in outputs().items():
        (ROOT / rel).write_text(text, encoding="utf-8")
    print(f"ai_catalog: wrote {', '.join(old) or 'nothing new'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
