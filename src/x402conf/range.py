"""The Range: deliberately broken x402 answers, one case per check, at a stable permalink.

Every case is a static answer. Nothing here signs, pays, contacts the network or runs user code: the point is to
point the suite's read-only checks at a known-broken answer and watch them catch it.

    python3 -m x402conf.range --port 4021
    x402conf resource http://127.0.0.1:4021/range/P3
    x402conf live http://127.0.0.1:4021/range/S2

GET /range lists every case with the check it trips and the command to run it. GET /range/<id> is the case (a P
case's 402 answer; for an S case, a small manifest whose /supported is the broken answer, because `x402conf live`
reads <base>/supported).

It is deployable with the image this package already ships, no new image:

    docker run --rm -p 8080:8080 --entrypoint python3 ghcr.io/atsp-protocol/x402-conformance:2 \\
      -m x402conf.range --port 8080

The probe and double cases are not here: they need a facilitator the process can reach on the user's machine, which
a hosted Range cannot do. They stay in the offline and devnet runs.
"""

from __future__ import annotations

import argparse
import base64
import http.server
import json
import sys
from dataclasses import dataclass
from typing import Any

DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
BASE_SEPOLIA = "eip155:84532"
USDC_DEVNET = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
USDC_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
# Deliberately unspendable pay-to addresses, on purpose and not placeholders: the Range's answers are broken by design
# and are never meant to be paid, so a client that pays one anyway sends to an address no one controls.
PAY_TO_SVM = "11111111111111111111111111111111"  # the System Program id: it holds no key
PAY_TO_EVM = "0x000000000000000000000000000000000000dEaD"  # the conventional burn address: P4 warns of it too
FEE_PAYER = "11111111111111111111111111111111"
# The suite warns of both Solana addresses, and here the warnings are TRUE AND WANTED: a sound example must end clean, and
# a broken answer must not be dressed. So the Range says what it shows: the index carries this sentence, each case names
# the warnings that stand beside its one fault, and a test holds a case's output against what its entry names.
WARNS_BY_DESIGN = (
    "Every case that offers a Solana payment shows two warnings beside the one fault it is there for: P4, because its "
    "pay-to is the zero address of Solana, and P5, because its fee payer is the System Program's address. The case that "
    "offers an EVM payment shows one: P4, because its pay-to is the burn address 0x...dEaD. All these addresses "
    "are dead on purpose: these answers are broken by design and are never meant to be paid, so a client that pays one "
    "anyway sends to an address nobody holds. A run of such a case prints them in WARNING lines and counts them in its "
    "closing line.")


@dataclass(frozen=True)
class Answer:
    status: int
    headers: dict[str, str]
    body: Any


@dataclass(frozen=True)
class Case:
    id: str
    kind: str  # "p" (a 402 answer) or "s" (a /supported answer)
    title: str
    expected: str
    build: Any  # (url) -> Answer
    warns: tuple[str, ...] = ()  # the warnings that stand beside the case's one fault, by design (WARNS_BY_DESIGN)


def svm(**extra: Any) -> dict[str, Any]:
    return {"scheme": "exact", "network": DEVNET, "amount": "10000", "asset": USDC_DEVNET, "payTo": PAY_TO_SVM,
            "maxTimeoutSeconds": 60, "extra": {"feePayer": FEE_PAYER, **extra}}


def evm(**extra: Any) -> dict[str, Any]:
    return {"scheme": "exact", "network": BASE_SEPOLIA, "amount": "10000", "asset": USDC_SEPOLIA,
            "payTo": PAY_TO_EVM, "maxTimeoutSeconds": 60, "extra": extra}


def _json(status: int, body: Any, headers: dict[str, str] | None = None) -> Answer:
    return Answer(status, {"Content-Type": "application/json", **(headers or {})}, body)


def _offer(url: str, accepts: list[Any], **rest: Any) -> Answer:
    pr = {"x402Version": 2, "resource": {"url": url, "description": "x402 Range", "mimeType": "application/json"},
          "accepts": accepts, **rest}
    return _json(402, {}, {"PAYMENT-REQUIRED": base64.b64encode(json.dumps(pr).encode()).decode()})


def _supported(kinds: list[Any], **rest: Any) -> Answer:
    return _json(200, {"kinds": kinds, "extensions": [], "signers": {}, **rest})


CASES: list[Case] = [
    Case("P1", "p", "an unpaid request answered 200", "P1 fails",
         lambda url: _json(200, {"ok": True})),
    Case("P2", "p", "402 with no PAYMENT-REQUIRED header and no V1 body", "P2 fails",
         lambda url: _json(402, {})),
    Case("P3", "p", "the offer has no resource", "P3 fails",
         lambda url: _json(402, {}, {"PAYMENT-REQUIRED": base64.b64encode(
             json.dumps({"x402Version": 2, "accepts": [svm()]}).encode()).decode()}), ("P4", "P5")),
    Case("P4", "p", "accepts[0].amount is a number, not an atomic-unit string", "P4 fails",
         lambda url: _offer(url, [{**svm(), "amount": 10000}]), ("P4", "P5")),
    Case("P5", "p", "EVM exact without extra.name and extra.version", "P5 fails",
         lambda url: _offer(url, [evm()]), ("P4",)),
    Case("P6", "p", "a PAYMENT-REQUIRED header over 16 KB", "P6 fails",
         lambda url: _offer(url, [svm(padding="x" * 20000)]), ("P4", "P5")),
    Case("P7", "p", "an upto offer with no extra.paymentFlow", "P7 fails (warning)",
         lambda url: _offer(url, [{**svm(), "scheme": "upto"}]), ("P4",)),
    Case("S1", "s", "/supported with no extensions and no signers", "S1 fails",
         lambda url: _json(200, {"kinds": [{"x402Version": 2, "scheme": "exact", "network": DEVNET}]})),
    Case("S2", "s", "a V2 network that is not a CAIP-2 id", "S2 fails",
         lambda url: _supported([{"x402Version": 2, "scheme": "exact", "network": "base sepolia"}])),
    Case("S3", "s", "a Solana kind with the old V1 name", "S3 fails",
         lambda url: _supported([{"x402Version": 2, "scheme": "exact", "network": "solana-devnet"}])),
    Case("S4", "s", "a Solana exact kind with no fee payer", "S4 fails",
         lambda url: _supported([{"x402Version": 2, "scheme": "exact", "network": DEVNET, "extra": {}}])),
]

BY_ID: dict[str, Case] = {c.id: c for c in CASES}


def index(base: str) -> dict[str, Any]:
    return {"schema": "x402-conformance.range/1", "base": base, "warnings_by_design": WARNS_BY_DESIGN,
            "cases": [{"id": c.id, "kind": c.kind, "title": c.title,
                       "expected": c.expected + ("" if not c.warns else f"; beside it {' and '.join(c.warns)} "
                                                 f"warn{'s' if len(c.warns) == 1 else ''}, by design"),
                       "warns": list(c.warns), "url": f"{base}/range/{c.id}",
                       "command": (["x402conf", "resource", f"{base}/range/{c.id}"] if c.kind == "p"
                                   else ["x402conf", "live", f"{base}/range/{c.id}"])}
                      for c in CASES]}


def handler_class(fixed_base: str) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

        def _send(self, a: Answer) -> None:
            raw = json.dumps(a.body).encode()
            self.send_response(a.status)
            for k, v in {"Content-Length": str(len(raw)), **a.headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _base(self) -> str:
            # Every URL comes from the base fixed at start, never from the client's Host or X-Forwarded-Proto: a
            # forged header behind a shared cache would otherwise reach what other callers see.
            return fixed_base

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            base = self._base()
            if path in ("/range", "/range/"):
                return self._send(_json(200, index(base)))
            parts = path[len("/range/"):].split("/") if path.startswith("/range/") else []
            if not parts or not parts[0]:
                return self._send(_json(404, {"error": "not found"}))
            case = BY_ID.get(parts[0])
            if case is None:
                return self._send(_json(404, {"error": f"no case {parts[0]}", "cases": sorted(BY_ID)}))
            if case.kind == "s" and len(parts) == 1:
                return self._send(_json(200, {"case": case.id, "title": case.title,
                                              "supported": f"{base}/range/{case.id}/supported"}))
            if case.kind == "s" and parts[1] == "supported":
                return self._send(case.build(f"{base}/range/{case.id}"))
            if case.kind == "p" and len(parts) == 1:
                return self._send(case.build(f"{base}/range/{case.id}"))
            return self._send(_json(404, {"error": "not found"}))

    return Handler


def server(port: int = 0, host: str = "127.0.0.1", base: str | None = None) -> http.server.ThreadingHTTPServer:
    """The Range on host:port (loopback unless told otherwise). base is the public URL every answer is built from;
    by default the server's own loopback address."""
    srv = http.server.ThreadingHTTPServer((host, port), handler_class(""))
    fixed = (base or f"http://{host}:{srv.server_address[1]}").rstrip("/")
    srv.RequestHandlerClass = handler_class(fixed)
    return srv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The x402 Range: deliberately broken answers, one per check.")
    ap.add_argument("--port", type=int, default=4021)
    ap.add_argument("--host", default="127.0.0.1", help="address to bind; 0.0.0.0 only inside a container")
    ap.add_argument("--base", help="the public URL every answer is built from (required when hosted)")
    a = ap.parse_args(argv)
    srv = server(a.port, a.host, a.base)
    shown = (a.base or f"http://{a.host}:{srv.server_address[1]}").rstrip("/")
    print(f"x402 Range on {a.host}:{srv.server_address[1]}, answering as {shown}/range ({len(CASES)} cases). "
          "Each answer is broken on purpose: a red line for it is right", file=sys.stderr)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
