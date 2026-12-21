"""XC-330: the commands tools/catalog_walk.py runs, each on a conforming and on a faulty build on loopback, and what each
said about every check in its own JSON. A command's --list-checks is not used: it says what a command may grade, not what
it graded. The builds are the suite's example servers (ts/example, built), its Range and small servers made here."""

from __future__ import annotations

import base64
import contextlib
import http.server
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "ts" / "dist" / "src" / "cli.js"
EXAMPLE = ROOT / "ts" / "dist" / "example"
SEPOLIA = "eip155:84532"
Said = tuple[set[str], set[str]]   # the checks a command passed, and those it failed


def said(doc: Any) -> Said:
    """Every graded result in a command's JSON, whatever its nesting. A result that graded nothing is neither."""
    ok: set[str] = set()
    bad: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            if isinstance(v.get("check"), str) and isinstance(v.get("pass"), bool):
                if v.get("status") not in ("unsupported", "not_applicable", "not_run"):
                    (ok if v["pass"] else bad).add(v["check"].split()[0])
            else:
                for x in v.values():
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return ok, bad


def command(args: list[str], env: dict[str, str] | None = None) -> Said:
    """Run one CLI command and read the JSON it writes. Exit 0 and 1 are results; anything else ends the walk."""
    svm = args[0] == "x402conf-svm"
    out = Path(tempfile.mkdtemp()) / "out.json"
    run = ["node", str(CLI), *args[1:], "--out", str(out)] if svm else [sys.executable, "-m", "x402conf", *args[1:]]
    r = subprocess.run(run, cwd=ROOT, capture_output=True, text=True, timeout=150, env={**os.environ, **(env or {})})
    if r.returncode not in (0, 1):
        raise SystemExit(f"catalog_walk: {' '.join(args)} exited {r.returncode}: {(r.stderr or r.stdout)[-400:]}")
    return said(json.loads(out.read_text("utf-8")) if svm else json.loads(r.stdout[r.stdout.index("{"):]))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ---------------- x402conf-svm probe: it starts the server itself ----------------
def probe(server: str, env: str, args: Callable[[str], list[str]]) -> Said:
    port = free_port()
    start = f"PORT={port} {env} node {EXAMPLE / (server + '.js')}"
    return command(["x402conf-svm", "probe", "--port", "0", *args(f"http://127.0.0.1:{port}"), "--start", start])


def paid(*more: str, path: str = "/paid") -> Callable[[str], list[str]]:
    return lambda b: ["--resource", f"{b}{path}", *more]


def binding(b: str) -> list[str]:
    return ["--cheap", f"{b}/cheap", "--expensive", f"{b}/expensive", "--by-method", f"{b}/item",
            "--by-query", f"{b}/report?tier=basic,{b}/report?tier=pro", "--param", f"{b}/items/{{id}}/premium"]


def unpriced(b: str) -> list[str]:
    """R11's own control on a wrong build: the route sold as the dearer one costs less."""
    return ["--cheap", f"{b}/expensive", "--expensive", f"{b}/cheap"]


def siwx(b: str) -> list[str]:
    return ["--siwx-cheap", f"{b}/siwx/cheap", "--siwx-expensive", f"{b}/siwx/expensive", "--network", SEPOLIA]


def crash(fault: str) -> Said:
    return probe("crash-server", f"CRASH_FAULT={fault} CRASH_STORE={Path(tempfile.mkdtemp()) / 'store.json'}", paid("--crash"))


# ---------------- servers a command only reads ----------------
STARTER = """
const [dist, module, start, fault] = process.argv.slice(1);
const { startDouble } = await import(`file://${dist}/src/index.js`);
const d = await startDouble(0);
const s = await (await import(`file://${dist}/example/${module}.js`))[start](d.url, fault);
console.log(s.url);
"""


@contextlib.contextmanager
def example(module: str, start: str, fault: str) -> Iterator[str]:
    p = subprocess.Popen(["node", "--input-type=module", "-e", STARTER, str(ROOT / "ts" / "dist"), module, start, fault],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert p.stdout and p.stderr
        url = p.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            raise SystemExit(f"catalog_walk: {module} did not start: {p.stderr.read()[-400:]}")
        yield url
    finally:
        p.kill()
        p.wait()
        for f in (p.stdout, p.stderr):
            if f:
                f.close()


OFFER = {"scheme": "exact", "network": SEPOLIA, "amount": "25000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
         "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "maxTimeoutSeconds": 60,
         "extra": {"name": "USDC", "version": "2"}}
SCHEMA = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "required": ["input"],
          "properties": {"input": {"type": "object", "required": ["type", "method"], "properties": {
              "type": {"const": "http"}, "method": {"enum": ["GET"]},
              "queryParams": {"type": "object", "properties": {"limit": {"type": "integer"}}}}}}}


@contextlib.contextmanager
def shop(good: bool) -> Iterator[tuple[str, dict[str, str]]]:
    """A paid URL over TLS on loopback whose 402 carries the bazaar extension and whose host serves /.well-known/x402:
    both right, or an example that breaks its own schema and a manifest that lists another host. The certificate is a
    throwaway, trusted only by the command that reads it."""
    d = Path(tempfile.mkdtemp())
    tool = shutil.which("openssl")
    if not tool:
        raise SystemExit("catalog_walk: openssl is needed")
    (d / "ext").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                           "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n"
                           "subjectKeyIdentifier=hash\n", encoding="utf-8")
    for a in (["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "1", "-subj",
               "/CN=x402-conformance walk CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext",
               "keyUsage=critical,keyCertSign,cRLSign"],
              ["req", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem", "-out", "csr", "-subj", "/CN=127.0.0.1"],
              ["x509", "-req", "-in", "csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", "cert.pem",
               "-days", "1", "-extfile", "ext"]):
        subprocess.run([tool, *a], cwd=d, check=True, capture_output=True, timeout=60)

    class Shop(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            base = f"https://127.0.0.1:{self.server.server_address[1]}"  # type: ignore[index]
            if self.path == "/.well-known/x402":
                listed = f"{base}/paid" if good else "https://other.example/paid"
                self.answer(200, {"x402Version": 2, "resources": [{"url": listed, "accepts": [OFFER]}]}, {})
                return
            info = {"input": {"type": "http", "method": "GET", "queryParams": {"limit": 3 if good else "3"}}}
            offer = {"x402Version": 2, "resource": {"url": f"{base}/paid"}, "accepts": [OFFER],
                     "extensions": {"bazaar": {"info": info, "schema": SCHEMA}}}
            self.answer(402, {}, {"PAYMENT-REQUIRED": base64.b64encode(json.dumps(offer).encode()).decode()})

        def answer(self, status: int, body: Any, headers: dict[str, str]) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(d / "cert.pem", d / "key.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{srv.server_address[1]}/paid", {"SSL_CERT_FILE": str(d / "ca.pem")}
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(d)


@contextlib.contextmanager
def fat_header() -> Iterator[str]:
    """A paid URL whose PAYMENT-REQUIRED header is about 11 KB: over P6's 8 KB, and still small enough for Node to read
    (it refuses more than 16 KB, and then nothing of the answer is graded)."""
    class Fat(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = f"http://127.0.0.1:{self.server.server_address[1]}/paid"  # type: ignore[index]
            offer = {"x402Version": 2, "resource": {"url": url, "description": "x" * 8200}, "accepts": [OFFER]}
            self.send_response(402)
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(offer).encode()).decode())
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fat)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/paid"
    finally:
        srv.shutdown()
        srv.server_close()


@contextlib.contextmanager
def python_builds() -> Iterator[tuple[str, str, list[dict[str, Any]]]]:
    """The demo's conforming facilitator and paid route, the Range's broken answers, and an address nothing answers."""
    from x402conf import cli
    from x402conf import range as R

    good, base = cli._demo_server(None)
    rng = R.server(port=0)
    rbase = f"http://127.0.0.1:{rng.server_address[1]}"
    rng.RequestHandlerClass = R.handler_class(rbase)
    threading.Thread(target=rng.serve_forever, daemon=True).start()
    try:
        yield base, f"http://127.0.0.1:{free_port()}", R.index(rbase)["cases"]
    finally:
        for s in (good, rng):
            s.shutdown()
            s.server_close()


def offline() -> tuple[Said, dict[str, set[str]]]:
    """`x402conf offline`: what it said of the reference and of its faulty doubles, and which checks each double failed."""
    r = subprocess.run([sys.executable, "-m", "x402conf", "offline"], cwd=ROOT, capture_output=True, text=True, timeout=150)
    if r.returncode:
        raise SystemExit(f"catalog_walk: x402conf offline exited {r.returncode}")
    builds = {b: said(rows) for b, rows in json.loads(r.stdout[r.stdout.index("{"):])["results"].items()}
    failed: dict[str, set[str]] = {b: bad for b, (_, bad) in builds.items() if b != "reference"}
    return (builds["reference"][0], set().union(*failed.values())), failed


def run_all() -> dict[str, Said]:
    """Every command the catalogue's labels name, by its label's own words, with what its runs said together."""
    jobs: list[tuple[str, Callable[[], Said]]] = []

    def job(label: str, fn: Callable[..., Said], *args: Any) -> None:
        jobs.append((label, lambda: fn(*args)))

    for fault in ("", "serve_unpaid", "refuse_after_first", "refuse_before_settle", "serve_after_verify", "serve_on_any_settle",
                  "no_payment_response"):
        job("x402conf-svm probe", probe, "server", f"EXAMPLE_FAULT={fault}", paid())
    for fault in ("", "trust_client", "decoded_match", "refuse_paid"):
        job("x402conf-svm probe", probe, "binding-server", f"BINDING_FAULT={fault}", binding)
    job("x402conf-svm probe", probe, "binding-server", "BINDING_FAULT=", unpriced)
    for mode in ("fixed", "stock"):
        job("x402conf-svm probe", probe, "binding-server", f"SIWX_MODE={mode} EXAMPLE_NETWORK={SEPOLIA}", siwx)
    for fault in ("", "memory_record"):
        job("x402conf-svm probe --crash", crash, fault)
    for fault in ("", "settle_both", "key_by_payment"):
        job("x402conf-svm probe --retry", probe, "retry-server", f"RETRY_FAULT={fault}", paid("--retry", path="/report"))
    job("x402conf-svm probe --retry", probe, "server", "EXAMPLE_FAULT=serve_unpaid", paid("--retry"))   # R20: not a paywall

    def read(module: str, start: str, fault: str, args: list[str]) -> Said:
        with example(module, start, fault) as url:
            return command([a.replace("URL", url) for a in args])

    # a server that settles through another facilitator than the probe's double: R1
    job("x402conf-svm probe", read, "server", "startExample", "", ["x402conf-svm", "probe", "--port", "0", "--resource", "URL"])
    for module, start, bad, flag in (("head-unpaid-server", "startUnpaidHeadServer", "head_bypass", "--unpaid-head"),
                                     ("header-server", "startHeaderServer", "decode_unchecked", "--malformed-header")):
        for fault in ("", bad):
            job("x402conf-svm live", read, module, start, fault, ["x402conf-svm", "live", "--url", "URL"])
            job(f"x402conf resource {flag}", read, module, start, fault, ["x402conf", "resource", "URL", flag])
    for fault in ("", "text_only"):
        job("x402conf-svm mcp", read, "mcp-server", "startMcpServer", fault, ["x402conf-svm", "mcp", "--url", "URL", "--tool",
                                                                             "forecast"])

    def sold(good: bool, flags: list[str]) -> Said:
        with shop(good) as (url, env):
            return command(["x402conf", "resource", url, *flags], env)

    for good in (True, False):
        job("x402conf resource", sold, good, [])
        job("x402conf resource --well-known", sold, good, ["--well-known"])

    results: dict[str, Said] = {}
    with python_builds() as (base, nothing, cases), fat_header() as fat:
        job("x402conf live", command, ["x402conf", "live", base])
        job("x402conf live", command, ["x402conf", "live", nothing])
        for name in ("x402conf resource", "x402conf-svm resource"):
            url = ["--url"] if name.startswith("x402conf-svm") else []
            job(name, command, [*name.split(), *url, f"{base}/paid"])
            job(name, command, [*name.split(), *url, fat])
            for c in cases:
                if c["kind"] == "p":
                    job(name, command, [*name.split(), *url, c["url"]])
        for c in cases:
            if c["kind"] == "s":
                job("x402conf live", command, ["x402conf", "live", c["url"]])
        with ThreadPoolExecutor(max_workers=4) as pool:
            for (label, _), (ok, bad) in zip(jobs, pool.map(lambda j: j[1](), jobs), strict=True):
                had = results.setdefault(label, (set(), set()))
                had[0].update(ok)
                had[1].update(bad)
    return results


if __name__ == "__main__":
    for label, (ok, bad) in run_all().items():
        both = sorted(ok & bad)
        print(f"{label}\n  passed one build and failed another: {both}\n  only passed: {sorted(ok - bad)}; "
              f"only failed: {sorted(bad - ok)}")
