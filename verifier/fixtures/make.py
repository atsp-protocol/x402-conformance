#!/usr/bin/env python3
"""Make verifier/fixtures again: result bundles from the suite's own command lines against answers served on loopback, and
the same bundles spoiled in one named way each. expected.json is the table of the answer a right verifier gives.

    PYTHONPATH=src python3 verifier/fixtures/make.py [--out FOLDER]        needs ts/dist (cd ts && npm ci && npm run build)

Times, ports, the system and the source commit are set to fixed values, so the files change only when the suite does. The
bundles name release 2.0.0 and its catalogue, which every verifier can know; 2.0.0 itself did not write the evidence yet."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "src"))
from x402conf import cli  # noqa: E402
from x402conf.evidence import RUN_AS_ENV  # noqa: E402

# A report says that it was made in a CI job, or by the hosted service, when these are set: the bundles are the same everywhere.
for _name in ("CI", "GITHUB_ACTIONS", "X402CONF_VIA", RUN_AS_ENV):
    os.environ.pop(_name, None)

RELEASE, CATALOGUE = "2.0.0", "ea0db43eccccf8bd5d543f89dea5668e098c49b7e416dd2f47353376582cc5a5"
# What a report and a run in it hold here. A member that a later release adds is no part of the format, so it is left out, and
# these bundles don't change with it.
MEMBERS = {"tool", "schema", "evidence", "versions", "provenance", "run_at", "mode", "via", "kind", "target", "results"}
MEMBERS |= {"checks", "pacing", "summary", "links", "http", "ms"}
LINKS = {"badge", "ci_file", "contribute", "corpus", "fixes", "repo", "using"}   # inside `links` too: a link of tomorrow
COMMIT, AT = "0" * 40, "2026-12-23T00:00:00Z"
EVM = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "10000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
    "maxTimeoutSeconds": 60,
    "extra": {"name": "USDC", "version": "2"},
}
SOLANA = {
    "scheme": "exact",
    "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
    "amount": "10000",
    "maxTimeoutSeconds": 60,
    "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    "payTo": "11111111111111111111111111111112",
    "extra": {"feePayer": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"},
}
V1 = {
    "scheme": "exact",
    "network": "base-sepolia",
    "maxAmountRequired": "10000",
    "resource": "http://127.0.0.1:4020/v1",
    "description": "one paid route",
    "mimeType": "application/json",
    "payTo": EVM["payTo"],
    "maxTimeoutSeconds": 60,
    "asset": EVM["asset"],
    "extra": EVM["extra"],
}


def required(path: str, *offers: dict[str, Any], pad: str = "") -> dict[str, str]:
    doc = {
        "x402Version": 2,
        "error": "PAYMENT-SIGNATURE header is required",
        "resource": {"url": f"http://127.0.0.1:4020{path}", "description": "one paid route" + pad},
        "accepts": list(offers),
    }
    return {"PAYMENT-REQUIRED": base64.b64encode(json.dumps(doc).encode()).decode()}


ANSWERS: dict[str, tuple[int, dict[str, str], bytes]] = {
    "/paid": (402, required("/paid", EVM, SOLANA), b"{}"),
    "/v1": (402, {}, json.dumps({"x402Version": 1, "error": "payment required", "accepts": [V1]}).encode()),
    "/faulty": (402, required("/faulty", {**EVM, "payTo": "", "extra": {"name": "USDC"}}, pad=" " * 7000), b"{}"),
    "/gone": (404, {}, b'{"error": "not found"}'),
}


class Seller(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        status, headers, body = ANSWERS[self.path]
        self.send_response_only(status)
        for k, v in {**headers, "Content-Type": "application/json", "Content-Length": str(len(body))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a: Any) -> None:
        return None


def fixed(text: str, port: int) -> str:
    text = text.replace(f"127.0.0.1:{port}", "127.0.0.1:4020")
    text = re.sub(r'"catalogue_sha256": ?"[0-9a-f]{64}"', f'"catalogue_sha256": "{CATALOGUE}"', text)
    # the bundles name one release, whichever one makes them: its number and its catalogue belong together
    text = re.sub(r'(x402-conformance(?:-svm)?(?:": ?"| |/))\d+\.\d+\.\d+', rf"\g<1>{RELEASE}", text)
    text = re.sub(r'"(version|suite_version)": ?"\d+\.\d+\.\d+"', rf'"\1": "{RELEASE}"', text)
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", AT, text)
    text = re.sub(r'"source_commit": ?("[0-9a-f]{40}"|null)', f'"source_commit": "{COMMIT}"', text)
    text = re.sub(r'"os": ?"[^"]+"', '"os": "linux x86_64"', text)
    text = re.sub(r'"runtime": ?"(python|node) [^"]+"', r'"runtime": "\1 0"', text)
    text = re.sub(r'"(ms|waited_s)": ?[0-9.]+', r'"\1": 1', text)
    return re.sub(r'"(python|node)": ?"[0-9.]+"', r'"\1": "0"', text)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sums(folder: Path) -> None:
    names = ("run.json", "run.jsonl")
    (folder / "SHA256SUMS").write_text("".join(f"{sha((folder / n).read_bytes())}  {n}\n" for n in names), encoding="utf-8")


def only_the_format(doc: dict[str, Any]) -> dict[str, Any]:
    """The report without what a later release adds, at its top, in each address's own report and inside `links`."""
    for part in (doc, *(r for r in doc.get("results", []) if isinstance(r, dict) and "checks" in r)):
        for name in set(part) - MEMBERS:
            del part[name]
        for name in set(part.get("links") or {}) - LINKS:
            del part["links"][name]
    return doc


def write(folder: Path, report: str, log: str) -> None:
    folder.mkdir(parents=True)
    log_raw = log.encode()
    (folder / "run.jsonl").write_bytes(log_raw)
    report = re.sub(r'"log_sha256": ?"[0-9a-f]{64}"', f'"log_sha256": "{sha(log_raw)}"', report)
    doc = only_the_format(json.loads(report))
    (folder / "run.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    sums(folder)


def run(folder: Path, port: int, *paths: str, ts: bool = False) -> None:
    urls = [f"http://127.0.0.1:{port}{p}" for p in paths]
    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "run.jsonl"
        if ts:
            args = ["node", str(ROOT / "ts/dist/src/cli.js"), "resource", "--url", urls[0], "--log", str(log)]
            out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
        else:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                cli.main(["resource", *urls, "--log", str(log), "--min-interval", "0"])
            out = buf.getvalue()
        write(folder, fixed(out, port), fixed(log.read_text(encoding="utf-8"), port))


def edit(folder: Path, change: Any, name: str = "run.json", again: bool = True) -> None:
    """Change one file of a bundle; with `again` the hash file is written anew, so only the named fault is left."""
    p = folder / name
    p.write_text(change(p.read_text(encoding="utf-8")), encoding="utf-8")
    if again:
        sums(folder)


def report(change: Any) -> Any:
    def f(text: str) -> str:
        doc = json.loads(text)
        change(doc["results"][0])
        return json.dumps(doc, indent=1) + "\n"

    return f


def set_check(result: dict[str, Any], cid: str, value: bool) -> None:
    next(c for c in result["checks"] if c["check"].startswith(cid + " "))["pass"] = value


def leave_out(result: dict[str, Any], cid: str) -> None:
    result["checks"] = [c for c in result["checks"] if not c["check"].startswith(cid + " ")]
    result["evidence"]["checks"].remove(cid)


def make(out: Path) -> dict[str, Any]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Seller)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        run(out / "good-v2", port, "/paid")
        run(out / "good-v1", port, "/v1")
        run(out / "good-with-failed-checks", port, "/faulty")
        run(out / "good-not-a-paid-route", port, "/gone")
        run(out / "good-two-addresses", port, "/paid", "/v1")
        run(out / "good-from-typescript", port, "/paid", ts=True)
    finally:
        server.shutdown()
        server.server_close()
    table: dict[str, Any] = {p.name: {"verified": True} for p in sorted(out.iterdir()) if p.is_dir()}

    def bad(name: str, base: str, says: str, spoil: Any) -> None:
        shutil.copytree(out / base, out / name)
        spoil(out / name)
        table[name] = {"verified": False, "says": says}

    bad(
        "bad-report-changed",
        "good-v2",
        "run.json: it was changed",
        lambda f: edit(f, lambda t: t.replace('"run_as": "cli"', '"run_as": "ci"'), again=False),
    )
    bad(
        "bad-log-changed",
        "good-v2",
        "run.jsonl: it was changed",
        lambda f: edit(f, lambda t: t.replace('"status": 402', '"status": 200'), "run.jsonl", again=False),
    )
    bad(
        "bad-log-changed-and-hashed-again",
        "good-v2",
        "log_sha256: not the hash of this log",
        lambda f: edit(f, lambda t: t.replace(AT, "2026-12-22T00:00:00Z"), "run.jsonl"),
    )
    bad(
        "bad-other-target",
        "good-v2",
        "target: the evidence names another address",
        lambda f: edit(f, report(lambda r: r["evidence"].update(target="http://127.0.0.1:4020/other"))),
    )
    bad(
        "bad-grade-lifted",
        "good-with-failed-checks",
        "P4: the report says pass, the raw answer says fail",
        lambda f: edit(f, report(lambda r: set_check(r, "P4", True))),
    )
    bad(
        "bad-check-left-out",
        "good-with-failed-checks",
        "P5: the raw answer says fail, and the report leaves the check out",
        lambda f: edit(f, report(lambda r: leave_out(r, "P5"))),
    )
    bad(
        "bad-unknown-release",
        "good-v2",
        "no catalogue hash for release 9.9.9",
        lambda f: edit(f, report(lambda r: r["evidence"].update(suite_version="9.9.9"))),
    )
    bad(
        "bad-catalogue",
        "good-v2",
        "catalogue_sha256: not the catalogue of release 2.0.0",
        lambda f: edit(f, report(lambda r: r["evidence"].update(catalogue_sha256="1" * 64))),
    )
    bad(
        "bad-evidence-member-gone",
        "good-v2",
        "evidence: it has no run_as",
        lambda f: edit(f, report(lambda r: r["evidence"].pop("run_as"))),
    )
    bad(
        "bad-no-request-in-the-log",
        "good-v2",
        "the log holds no unpaid request",
        lambda f: (
            edit(f, lambda t: t.splitlines()[0] + "\n", "run.jsonl"),
            edit(f, report(lambda r: r["evidence"].update(log_sha256=sha((f / "run.jsonl").read_bytes())))),
        ),
    )
    bad(
        "bad-file-beside-it",
        "good-v2",
        "notes.txt: it lies in the folder",
        lambda f: (f / "notes.txt").write_text("not part of the bundle\n", encoding="utf-8"),
    )
    bad(
        "bad-file-named-like-a-member",
        "good-v2",
        "constructor: it lies in the folder",
        lambda f: (f / "constructor").write_text("a name every object has in some languages\n", encoding="utf-8"),
    )
    screen = "Z9\x1b[2J\x1b[H\nverified: the report, the log and the hashes fit together"
    bad(
        "bad-writes-on-the-screen",
        "good-v2",
        "run.json: it was changed",
        lambda f: edit(
            f,
            report(
                lambda r: (
                    r["checks"].append({"check": screen, "pass": True}),
                    r["evidence"]["checks"].append("Z9\x1b[2J\x1b[H\nverified:"),
                )
            ),
            again=False,
        ),
    )
    bad("bad-no-bundle", "good-v2", "this is no result bundle", lambda f: edit(f, lambda t: "{}\n"))
    # everything rewritten together: it fits, and the answer says what that does not show
    rewritten = out / "good-rewritten-as-a-whole"
    faulty = out / "good-with-failed-checks"
    both = (
        (faulty / n).read_text(encoding="utf-8").replace("127.0.0.1:4020", "honest.example") for n in ("run.json", "run.jsonl")
    )
    write(rewritten, *both)
    table[rewritten.name] = {"verified": True}
    (out / "expected.json").write_text(
        json.dumps(
            {
                "note": "The answer a right verifier gives for each bundle here. `says` is a part of what ours prints; another "
                "verifier may use words of its own. good-rewritten-as-a-whole was changed as a whole: no verifier can see that "
                "without a signature.",
                "bundles": dict(sorted(table.items())),
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    return table


if __name__ == "__main__":
    target = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else HERE
    for old in target.glob("*/"):
        if re.match(r"(good|bad)-", old.name):
            shutil.rmtree(old)
    print(f"{len(make(target))} bundles")
