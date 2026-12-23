#!/usr/bin/env python3
"""XC-405: the front's own code before the real image of the hosted server: nobody is charged for a run they did not get.

    python3 tools/paid_front_image.py               build ts/docker/Dockerfile.http, run the cases, remove what was made
    python3 tools/paid_front_image.py --image NAME  the same with an image that is there already
    python3 tools/paid_front_image.py --plant-late  one settlement starts too late, on purpose: must exit 1

Two containers share one network that reaches nothing (--network none): the server as it is deployed, and beside it a
driver with a fake facilitator and deploy/cloudflare/mcp-container/src/front.mjs. No chain, no key, no request leaves.
The facilitator takes its time over /verify; meanwhile the front gives up, the caller hangs up, or the server is killed.

Exit 0: a paid run is served and charged once, and nobody else is charged, a buyer whose address gives no answer
included. Exit 1: somebody was charged for nothing.
Exit 2: nothing was shown either way (no docker, a failed build, a server that does not start or does not serve).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONT = "deploy/cloudflare/mcp-container/src/front.mjs"

DRIVER = r"""
import http from "node:http";
import { randomBytes } from "node:crypto";
import { containerFetch } from "/work/front.mjs";
const PLANT = process.env.PLANT === "late", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const say = (o) => console.log(JSON.stringify(o));
let slow = 0, settled = 0, verifying = 0;
http.createServer(async (q, r) => {
  for await (const _ of q) { /* read */ }
  const json = (o) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
  if (q.url === "/supported") return json({ kinds: [{ x402Version: 2, scheme: "exact", network: SVM,
    extra: { feePayer: "11111111111111111111111111111112" } }],
    extensions: [], signers: { "solana:*": ["11111111111111111111111111111112"] } });
  if (q.url === "/verify") { verifying++; await sleep(slow); return json({ isValid: true, payer: "p" }); }
  settled++;
  json({ success: true, transaction: "5".repeat(64), network: SVM, payer: "p" });
}).listen(4022, "127.0.0.1", () => say({ ready: true }));
const base = "http://127.0.0.1:8080";
const container = { running: true, getTcpPort: () => ({ fetch: (q) => { const u = new URL(q.url);
  // --plant-late: the port does not hear that the front gave up, as before XC-405, and the settlement comes too late
  return fetch(base + u.pathname + u.search, { headers: q.headers, ...(PLANT ? {} : { signal: q.signal }) }); } }) };
const front = (headers = {}, ms = 20_000, signal, aim = "http://shop.example/paid") => containerFetch(new Request(`https://front.invalid/full-run?url=${encodeURIComponent(aim)}`,
  { headers, signal }), container, { answerTimeoutMs: ms, startTimeoutMs: 1_000 });
async function payment() {
  const r = await front(), pr = JSON.parse(Buffer.from(r.headers.get("payment-required") ?? "", "base64").toString() || "{}");
  if (!pr.accepts?.length) throw new Error(`the server made no offer: ${r.status}`);
  return { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify({ x402Version: 2, resource: pr.resource, accepted: pr.accepts[0],
    payload: { transaction: randomBytes(160).toString("base64") } })).toString("base64") };
}
try {
  for (let i = 0; ; i++) {
    if (await fetch(`${base}/healthz`).then((r) => r.ok, () => false)) break;
    if (i > 120) throw new Error("the server did not start");
    await sleep(250);
  }
  let h = await payment(), n = settled, r = await front(h);
  if (r.status !== 200 || settled - n !== 1) throw new Error(`a paid run was not served: ${r.status}, charges ${settled - n}`);
  say({ case: "a paid run in time", status: r.status, charges: 1, right: true });
  h = await payment(); n = settled; r = await front(h, 20_000, undefined, "http://127.0.0.1:9/paid");   // XC-432
  const told = await r.json();
  say({ case: "the address gives no answer", status: r.status, state: told.state, charges: settled - n,
    right: r.status === 422 && told.state === "not_charged" && settled === n });
  slow = 2_500;
  h = await payment(); n = settled; r = await front(h, 800);
  if (r.status !== 503) throw new Error(`the front did not give up: ${r.status}`);
  await sleep(4_000);
  say({ case: "the front gives up", status: r.status, charges: settled - n, right: settled === n });
  if (!PLANT) {
    h = await payment(); n = settled; let before = verifying; const c = new AbortController();
    const left = front(h, 20_000, c.signal);
    while (verifying === before) await sleep(10);
    c.abort(); await left; await sleep(4_000);
    say({ case: "the caller hangs up", charges: settled - n, right: settled === n });
    h = await payment(); n = settled; before = verifying; const last = front(h);
    while (verifying === before) await sleep(10);
    say({ kill: true }); r = await last; await sleep(4_000);
    say({ case: "the container is killed before the settlement", status: r.status, charges: settled - n,
      right: settled === n });
  }
  say({ done: true });
} catch (e) { say({ error: String(e?.message ?? e) }); }
process.exit(0);
"""

# The address the buyer names has to answer: a run for one that gives no answer is not charged (XC-432). The server's own
# guard refuses every private address and nothing else can be reached here, so the one function that sends is answered in
# the server's process for this one name. Everything else in the image runs as it is deployed.
ANSWERS = r"""
import { nodeSend, setResolveForTests, setSendForTests } from "/opt/x402-conformance/ts/mcp/dist/src/http.js";
setResolveForTests(async (host) => [host === "shop.example" ? "93.184.216.34" : "127.0.0.1"]);
setSendForTests(async (url, init) => url.hostname === "shop.example"
  ? new Response("free", { status: url.pathname === "/paid" ? 200 : 404 }) : nodeSend(url, init));
"""


class NotShown(Exception):
    """Nothing was shown either way."""


def docker(*args: str, timeout: int = 60) -> str:
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NotShown(f"docker {args[0]}: {e}") from None
    if r.returncode:
        raise NotShown(f"docker {args[0]} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout.strip()


def cases(image: str, name: str, work: str, plant: bool) -> list[dict[str, Any]]:
    shutil.copyfile(os.path.join(ROOT, FRONT), os.path.join(work, "front.mjs"))
    with open(os.path.join(work, "driver.mjs"), "w", encoding="utf-8") as g:
        g.write(DRIVER)
    with open(os.path.join(work, "answers.mjs"), "w", encoding="utf-8") as g:
        g.write(ANSWERS)
    os.chmod(work, 0o755)
    driver = subprocess.Popen(["docker", "run", "--rm", "--name", f"{name}-driver", "--network", "none",
                               "-v", f"{work}:/work:ro", "-e", f"PLANT={'late' if plant else ''}", image,
                               "node", "/work/driver.mjs"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    seen: list[dict[str, Any]] = []
    assert driver.stdout is not None
    for line in driver.stdout:
        try:
            o = json.loads(line)
        except ValueError:
            raise NotShown(f"the driver: {line.strip()[:300]}") from None
        if o.get("ready"):
            settings = {"X402_PAID_FACILITATOR": "http://127.0.0.1:4022", "X402_PAID_PUBLIC_BASE": "https://mcp.x402-conformance.invalid",
                        "X402_PAID_NETWORKS": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "X402_PAID_AMOUNT": "10000",
                        "X402_PAID_PAY_TO_SVM": "11111111111111111111111111111112", "X402_FREE_RUN_RECORD": "http://127.0.0.1:9/rows.json",
                        "NODE_OPTIONS": "--import /work/answers.mjs"}
            docker("run", "-d", "--name", f"{name}-server", "--network", f"container:{name}-driver", "-v", f"{work}:/work:ro",
                   *[x for k, v in settings.items() for x in ("-e", f"{k}={v}")], image)
        elif o.get("kill"):
            docker("kill", f"{name}-server")
        elif o.get("error"):
            raise NotShown(o["error"])
        elif o.get("done"):
            return seen
        else:
            print(json.dumps(o), flush=True)
            seen.append(o)
    raise NotShown("the driver ended before its cases did")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--image", help="an image that is there already; without it the image is built and removed again")
    ap.add_argument("--plant-late", action="store_true", help="let one settlement start too late: must exit 1")
    a = ap.parse_args(argv)
    name = f"x402-paid-front-{os.getpid()}"
    image = a.image or name
    try:
        if not a.image:
            docker("build", "-q", "-f", "ts/docker/Dockerfile.http", "-t", image, ".", timeout=1200)
        with tempfile.TemporaryDirectory() as work:
            seen = cases(image, name, work, a.plant_late)
    except NotShown as e:
        print(f"paid_front_image: NOT SHOWN: {e}", file=sys.stderr)
        return 2
    finally:
        for args in (["rm", "-f", f"{name}-server", f"{name}-driver"], *([] if a.image else [["rmi", "-f", image]])):
            try:
                subprocess.run(["docker", *args], capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass
    wrong = [o["case"] for o in seen if not o["right"]]
    print("paid_front_image: " + (f"CHARGED FOR NOTHING: {', '.join(wrong)}" if wrong
                                  else f"{len(seen)} cases, nobody was charged for nothing"))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
