#!/usr/bin/env python3
"""The Range as a Cloudflare Worker (XC-279), generated from src/x402conf/range.py so there is one source.

It runs range.py's own handler on loopback, records the exact status, headers and body bytes it answers for every
path under the fixed public base (deploy/cloudflare/hosts.json range_base), and writes them to
deploy/cloudflare/range-worker/answers.json, which the Worker serves unchanged. No outbound fetch, no secrets, no state.

    python3 tools/range_worker.py           write answers.json
    python3 tools/range_worker.py --check   exit 1 if answers.json differs from what range.py answers now
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "deploy", "cloudflare", "range-worker", "answers.json")
DROP = {"server", "date"}  # added by Python's http.server, never by the Worker


def base(root: str = ROOT) -> str:
    with open(os.path.join(root, "deploy", "cloudflare", "hosts.json"), encoding="utf-8") as f:
        return json.load(f)["range_base"].rstrip("/")


def paths(R) -> list[str]:
    out = ["/range"]
    for c in R.CASES:
        out.append(f"/range/{c.id}")
        if c.kind == "s":
            out.append(f"/range/{c.id}/supported")
    return out


def record(b: str) -> dict:
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from x402conf import range as R  # noqa: PLC0415

    srv = R.server(0, base=b)  # every answer built from the fixed public base, as when hosted
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    answers = {}
    try:
        for p in paths(R) + ["/"]:
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            conn.request("GET", p)
            r = conn.getresponse()
            body = r.read().decode("utf-8")
            answers[p] = {"status": r.status, "headers": [[k, v] for k, v in r.getheaders() if k.lower() not in DROP],
                          "body": body}
            conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
    return {"generated_from": "src/x402conf/range.py", "base": b, "case_ids": sorted(c.id for c in R.CASES),
            "answers": answers}


def render(root: str = ROOT) -> str:
    return json.dumps(record(base(root)), indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    new = render()
    cur = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else None
    if "--check" in argv:
        if cur != new:
            print("range_worker: deploy/cloudflare/range-worker/answers.json is stale: run python3 tools/range_worker.py")
            return 1
        print("range_worker: answers.json is current")
        return 0
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"range_worker: wrote {len(json.loads(new)['answers'])} answers")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
