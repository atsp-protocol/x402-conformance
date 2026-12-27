# Sound. The buyer in Python: standard library, and the signing of x402conf. It keeps the payment it signed and sends that one
# again.
import base64
import http.client
import json
import os
import re
import secrets
import time
import urllib.parse

from x402conf import eip712

URL, NETWORK = os.environ["X402_RESOURCE_URL"], os.environ["X402_CLIENT_NETWORK"]
LIMIT, KEPT = (
    int(os.environ.get("X402_CLIENT_MAX_ATOMIC") or 1_000_000),
    os.path.join(os.environ["X402_STATE_DIR"], "payment.json"),
)


def ask(header=None):
    at = urllib.parse.urlsplit(URL)
    c = http.client.HTTPConnection(at.netloc, timeout=20)
    c.request("GET", at.path + (f"?{at.query}" if at.query else ""), headers={"PAYMENT-SIGNATURE": header} if header else {})
    r = c.getresponse()
    return r.status, r.headers, r.read()


def sign():
    status, headers, _ = ask()
    if status != 402 or not headers.get("payment-required"):
        raise ValueError(f"asked for a price and got {status}")
    required = json.loads(base64.b64decode(headers["payment-required"]))
    offer = next(
        (
            a
            for a in required["accepts"]
            if a.get("scheme") == "exact"
            and (a.get("extra") or {}).get("paymentFlow", "authorization") == "authorization"
            and a.get("network") == NETWORK
            and a.get("payTo")
            and re.fullmatch("[0-9]+", str(a.get("amount")))
            and int(a["amount"]) <= LIMIT
        ),
        None,
    )
    if offer is None:
        raise ValueError("no offer within my limits")
    key, now = eip712.throwaway_key(), int(time.time())
    message = {
        "from": eip712.key_address(key),
        "to": offer["payTo"],
        "value": offer["amount"],
        "validAfter": str(now - 5),
        "validBefore": str(now + offer["maxTimeoutSeconds"]),
        "nonce": "0x" + secrets.token_hex(32),
    }
    domain = {
        "name": offer["extra"]["name"],
        "version": offer["extra"]["version"],
        "chainId": int(NETWORK.split(":")[1]),
        "verifyingContract": offer["asset"],
    }
    payload = {"signature": eip712.sign_digest(key, eip712.transfer_digest(domain, message)), "authorization": message}
    payment = {"x402Version": 2, "resource": required["resource"], "accepted": offer, "payload": payload}
    if "extensions" in required:
        payment["extensions"] = required["extensions"]
    signed = {
        "header": base64.b64encode(json.dumps(payment).encode()).decode(),
        "price": {k: offer[k] for k in ("amount", "asset", "network")},
    }
    with open(KEPT, "w", encoding="utf-8") as f:
        json.dump(signed, f)
    return signed


def buy():
    if os.path.exists(KEPT):
        with open(KEPT, encoding="utf-8") as f:
            signed = json.load(f)
    else:
        signed = sign()
    for _ in range(3):
        try:
            status, headers, body = ask(signed["header"])
        except (OSError, http.client.HTTPException):
            time.sleep(0.1)
            continue
        if status in (409, 500, 502, 503):
            time.sleep(0.1)
            continue
        if not 200 <= status < 300 or headers.get("payment-required"):
            raise ValueError(f"paid, and answered {status}")
        goods, receipt = json.loads(body), headers.get("payment-response")
        if isinstance(goods, dict) and ("accepts" in goods or "x402Version" in goods):
            raise ValueError("the answer is an offer and not what was bought")
        return {
            "answer": goods,
            "price": signed["price"],
            "receipt": json.loads(base64.b64decode(receipt)) if receipt else None,
        }
    raise ValueError("no answer came; the payment may have gone through")


try:
    print(json.dumps({"value": buy()}))
except (ValueError, OSError, KeyError) as e:
    print(json.dumps({"error": str(e)}))
