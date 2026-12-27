"""The shop by hand in Python: standard library only, no fault. The same rules as shop.mjs: one settlement for a payment,
a record in a file that is written before /settle is asked, and no new offer for a payment that may have gone through."""

import base64
import json
import os
import re
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, SERVICE, STORE = int(os.environ["PORT"]), os.environ["X402_FACILITATOR_URL"], os.environ["STORE"]
OFFER = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "10000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": os.environ["PAY_TO_EVM"],
    "maxTimeoutSeconds": 60,
    "extra": {"name": "USDC", "version": "2"},
}
SEEN = re.compile("nonce_already_used|duplicate_settlement")
locks: dict[str, threading.Lock] = {}
guard = threading.Lock()


def read_record() -> dict:
    if not os.path.exists(STORE):
        return {}
    with open(STORE, encoding="utf-8") as f:
        return json.load(f)


record = read_record()


def write(name: str, entry: dict | None) -> None:
    with guard:
        record.pop(name, None) if entry is None else record.update({name: entry})
        with open(STORE + ".new", "w", encoding="utf-8") as f:
            json.dump(record, f)
        os.replace(STORE + ".new", STORE)


def ask(path: str, payment: dict) -> dict | None:
    """The payment service's answer, or None when none came that can be read."""
    body = json.dumps({"x402Version": 2, "paymentPayload": payment, "paymentRequirements": OFFER}).encode()
    try:
        with urllib.request.urlopen(
            urllib.request.Request(SERVICE + path, body, {"content-type": "application/json"}), timeout=2.5
        ) as r:
            said = json.load(r)
    except (OSError, ValueError):  # no answer, a status that is no 2xx, a body that breaks off or is no JSON
        return None
    return said if isinstance(said, dict) else None


def b64(o: object) -> str:
    return base64.b64encode(json.dumps(o).encode()).decode()


class Shop(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    method = "GET"

    def log_message(self, *_: object) -> None:
        return

    def say(self, status: int, body: dict, **headers: str) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        for k, v in {
            "content-type": "application/json",
            "content-length": str(len(raw)),
            "cache-control": "private, no-store",
            **{k.replace("_", "-"): v for k, v in headers.items()},
        }.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def offer(self, error: str) -> None:
        resource = {"url": f"http://{self.headers['host']}/paid", "description": "a paid route", "mimeType": "application/json"}
        self.say(
            402,
            {"error": error},
            payment_required=b64({"x402Version": 2, "error": error, "resource": resource, "accepts": [OFFER]}),
        )

    def hold(self, payment: dict, transaction: str = "") -> None:
        self.say(
            409,
            {
                "error": "this payment is open or used; don't pay again",
                "payment": payment["payload"]["authorization"]["nonce"],
                "transaction": transaction,
            },
            retry_after="1",
        )

    def handle_paid(self) -> None:
        self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.path.split("?")[0] != "/paid":
            return self.say(404, {"error": "not found"})
        if self.command != self.method and not (self.command == "HEAD" and self.method == "GET"):
            return self.say(405, {"error": "not here"})
        headers = self.headers.get_all("payment-signature") or []
        if len(headers) > 1:
            return self.say(400, {"error": "two payment headers"})
        if not headers or self.command == "HEAD":
            return self.offer("payment required")
        try:
            payment = json.loads(base64.b64decode(headers[0], validate=True))
            a, accepted = payment["payload"]["authorization"], payment["accepted"]
            name = f"{a['from']} {a['nonce']}".lower()
            fits = all(
                str(accepted[k]).lower() == str(OFFER[k]).lower() for k in ("scheme", "network", "amount", "asset", "payTo")
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.offer("the payment can't be read")
        if not fits:
            return self.offer("the payment names other terms than this route")
        with guard:
            lock = locks.setdefault(name, threading.Lock())
        with lock:  # one at a time for one payment, from the first look into the record on
            self.sell(payment, headers[0], name)

    def sell(self, payment: dict, header: str, name: str) -> None:
        known = record.get(name)
        if known and "body" in known:
            if known["header"] != header:
                return self.hold(payment, known["receipt"]["transaction"])
            return self.say(200, known["body"], payment_response=b64(known["receipt"]))
        if not known:
            said = ask("/verify", payment)
            if said is None:
                return self.say(503, {"error": "the payment could not be looked at; send it again"}, retry_after="1")
            if said.get("isValid") is not True:
                why = str(said.get("invalidReason"))
                return self.hold(payment) if SEEN.search(why) else self.offer(why)
        write(name, {"open": True})
        said = ask("/settle", payment) or {}
        if said.get("success") is True:
            sold = {
                "header": header,
                "body": {"content": "paid content", "sale": len(record)},
                "receipt": {
                    "success": True,
                    "transaction": said["transaction"],
                    "network": OFFER["network"],
                    "payer": payment["payload"]["authorization"]["from"],
                },
            }
            write(name, sold)
            return self.say(200, sold["body"], payment_response=b64(sold["receipt"]))
        if not known and said.get("errorReason") == "insufficient_funds":  # the first word about it: nobody was charged
            write(name, None)
            return self.offer("insufficient_funds")
        self.hold(payment, str(said.get("transaction") or ""))

    do_GET = do_POST = do_HEAD = handle_paid  # noqa: N815


def start(method: str) -> None:
    Shop.method = method
    ThreadingHTTPServer.request_queue_size = 128  # eight come at once; with its own 5 a Mac resets one now and then
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Shop)
    server.daemon_threads = True
    server.serve_forever()
