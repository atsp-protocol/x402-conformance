"""XC-277: the hosted surface's discovery files. The agent card carries the A2A fields; llms.txt names the hosted
addresses; and the x402 manifest, served beside the real paid route GET /full-run (XC-281) over loopback TLS, gets a
P9 and a P10 result from the suite and both pass. A missing setting means a file is not served, never a made-up value.

The TLS certificate is a throwaway: a test CA and a leaf for 127.0.0.1 it signs, made in a temporary folder, the CA
trusted through SSL_CERT_FILE only for this test, all removed after it. Node, npm and openssl are needed: a missing
one fails, never skips."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MODULE = os.path.join(ROOT, "deploy", "cloudflare", "well-known", "well-known.js")
TS_DIST = os.path.join(ROOT, "ts", "dist", "src", "index.js")
MCP_DIST = os.path.join(ROOT, "ts", "mcp", "dist", "src", "http.js")
EVM_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"   # test inputs: well-formed addresses that receive nothing
SVM_TO = "11111111111111111111111111111112"
BASE_SEPOLIA, SOLANA_DEVNET = "eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise AssertionError(f"{tool} is needed for this test: a missing tool fails, never skips")
    return path


def build_ts() -> None:
    """The paid route is TypeScript: build the suite and the MCP package when their output is missing."""
    need("node")
    npm = need("npm")
    for d, out in (("ts", TS_DIST), (os.path.join("ts", "mcp"), MCP_DIST)):
        if not os.path.exists(out):
            for args in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
                subprocess.run([npm, *args], cwd=os.path.join(ROOT, d), check=True, capture_output=True, timeout=900)


def node_eval(js: str) -> dict:
    need("node")
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f'import * as W from {json.dumps("file://" + MODULE)};\n' + js)
        out = subprocess.run(["node", p], capture_output=True, text=True, timeout=60)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)


ENV = {"MCP_BASE": "https://mcp.x402-conformance.test", "RANGE_BASE": "https://range.x402-conformance.test",
       "X402_PAID_FACILITATOR": "https://x402.org/facilitator",
       "X402_PAID_PAY_TO_EVM": EVM_TO, "X402_PAID_PAY_TO_SVM": SVM_TO, "X402_PAID_AMOUNT": "10000", "SUITE_VERSION": "1.8.0"}

SERVER = """
import https from "node:https";
import { readFileSync } from "node:fs";
const [cert, key] = [readFileSync(process.argv[2]), readFileSync(process.argv[3])];
const { startDouble } = await import(process.argv[4]);
const { handler, loadPaidTier } = await import(process.argv[5]);
const { wellKnown } = await import(process.argv[6]);
const d = await startDouble(0);
let env = null;
const srv = https.createServer({ cert, key }, async (req, res) => {
  const w = wellKnown((req.url ?? "/").split("?")[0], env);
  if (!w) return handler(req, res);
  res.writeHead(w.status, Object.fromEntries(w.headers));
  res.end(await w.text());
});
await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
const base = `https://127.0.0.1:${srv.address().port}`;
const paid = { X402_PAID_FACILITATOR: d.url, X402_PAID_PAY_TO_EVM: EVM_TO, X402_PAID_PAY_TO_SVM: SVM_TO,
  X402_PAID_AMOUNT: "10000" };
env = { MCP_BASE: base, RANGE_BASE: base, SUITE_VERSION: "1.8.0", ...paid };
await loadPaidTier({ facilitator: d.url, networks: [BASE_SEPOLIA, SOLANA_DEVNET],
  payTo: { [BASE_SEPOLIA]: EVM_TO, [SOLANA_DEVNET]: SVM_TO }, amount: "10000", publicBase: base,
  freeRunRecord: "http://127.0.0.1:9/rows.json" });
console.log(base);
"""


class WellKnown(unittest.TestCase):
    def test_the_agent_card_has_the_a2a_fields(self) -> None:
        out = node_eval(f"const env = {json.dumps(ENV)};\n"
                        "console.log(JSON.stringify({ card: W.agentCard(env), "
                        "none: W.agentCard({ ...env, MCP_BASE: undefined }),"
                        " status: W.wellKnown('/.well-known/agent.json', { SUITE_VERSION: '1' }).status }));")
        card = out["card"]
        for k in ("name", "description", "url", "version", "capabilities", "skills"):
            self.assertTrue(card.get(k), k)
        self.assertEqual(card["url"], "https://mcp.x402-conformance.test/mcp")
        self.assertEqual(card["version"], "1.8.0")
        self.assertIn("x402_full_run", [s["id"] for s in card["skills"]])
        for s in card["skills"]:
            self.assertTrue(s.get("id") and s.get("name") and s.get("description"), s)
        self.assertIsNone(out["none"], "no address set: no card")
        self.assertEqual(out["status"], 404, "a missing setting is not served")

    def test_llms_txt_names_the_hosted_addresses(self) -> None:
        out = node_eval(f"const env = {json.dumps(ENV)};\n"
                        "console.log(JSON.stringify({ t: W.llmsTxt(env), "
                        "none: W.llmsTxt({ ...env, RANGE_BASE: 'http://plain.test' }) }));")
        t = out["t"]
        for want in ("https://mcp.x402-conformance.test/mcp", "https://mcp.x402-conformance.test/full-run",
                     "https://range.x402-conformance.test/range", "https://github.com/atsp-protocol/x402-conformance"):
            self.assertIn(want, t)
        self.assertNotIn("example.com", t)
        self.assertIsNone(out["none"], "an address that is not https is not served")

    def test_the_x402_manifest_passes_p9_and_p10(self) -> None:
        build_ts()
        openssl = need("openssl")
        d = tempfile.mkdtemp()
        ca, ca_key = os.path.join(d, "ca.pem"), os.path.join(d, "ca.key")
        cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        proc = None
        try:
            # a throwaway CA and a leaf for 127.0.0.1 it signs: strict X.509 checking (Python 3.13+) refuses a
            # self-signed CA certificate used as the server's own
            run = lambda *a: subprocess.run([openssl, *a], check=True, capture_output=True, timeout=60)  # noqa: E731
            run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", ca_key, "-out", ca, "-days", "1",
                "-subj", "/CN=x402-conformance test CA", "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
            csr, ext = os.path.join(d, "leaf.csr"), os.path.join(d, "ext.cnf")
            run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=127.0.0.1")
            with open(ext, "w", encoding="utf-8") as f:
                f.write("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                        "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n"
                        "subjectKeyIdentifier=hash\n")
            run("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial", "-out", cert, "-days", "1",
                "-extfile", ext)
            script = os.path.join(d, "server.mjs")
            src = SERVER.replace("EVM_TO", json.dumps(EVM_TO)).replace("SVM_TO", json.dumps(SVM_TO)) \
                .replace("BASE_SEPOLIA", json.dumps(BASE_SEPOLIA)).replace("SOLANA_DEVNET", json.dumps(SOLANA_DEVNET))
            with open(script, "w", encoding="utf-8") as f:
                f.write(src)
            proc = subprocess.Popen(["node", script, cert, key, "file://" + TS_DIST, "file://" + MCP_DIST,
                                     "file://" + MODULE], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            base = (proc.stdout.readline() if proc.stdout else "").strip()
            if not base.startswith("https://127.0.0.1:"):
                raise AssertionError(f"the server did not start: {proc.stderr.read() if proc.stderr else ''}")
            # the suite's opener is built when x402conf is imported, so the check runs in its own process, with the
            # test CA trusted from the start
            code = ("import json,sys; from x402conf import harness as H; "
                    "print(json.dumps(H.run_resource(sys.argv[1], well_known=True)))")
            out = subprocess.run([sys.executable, "-c", code, f"{base}/full-run?url=https%3A%2F%2Fprobe.invalid%2Fpaid"],
                                 capture_output=True, text=True, timeout=120,
                                 env={**os.environ, "SSL_CERT_FILE": ca, "PYTHONPATH": os.path.join(ROOT, "src")})
            if out.returncode:
                raise AssertionError(out.stderr)
            run = json.loads(out.stdout)
            got = {c["check"].split()[0]: c for c in run["checks"]}
            for cid in ("P9", "P10"):
                self.assertIn(cid, got, f"{cid} was not graded at all: {sorted(got)}")
                self.assertTrue(got[cid]["pass"], f"{cid}: {json.dumps(got[cid], indent=1)}")
            self.assertTrue(all(got[f"P{i}"]["pass"] for i in range(1, 8) if f"P{i}" in got), run["checks"])
        finally:
            if proc:
                proc.kill()
                proc.wait(timeout=30)
            shutil.rmtree(d, ignore_errors=True)


    def test_free_mode_names_no_full_run(self) -> None:
        free = {k: v for k, v in ENV.items() if not k.startswith("X402_PAID_")}
        out = node_eval(f"const env = {json.dumps(free)};\n"
                        "console.log(JSON.stringify({ card: W.agentCard(env), t: W.llmsTxt(env), "
                        "m: W.wellKnown('/.well-known/x402', env).status }));")
        self.assertNotIn("x402_full_run", [s["id"] for s in out["card"]["skills"]])
        self.assertEqual([s["id"] for s in out["card"]["skills"]], ["x402_check_payment_required", "x402_explain_check"])
        self.assertNotIn("/full-run", out["t"])
        self.assertNotIn("/.well-known/x402", out["t"])
        self.assertIn("https://mcp.x402-conformance.test/mcp", out["t"])
        self.assertEqual(out["m"], 404, "free mode: no x402 manifest")


class ManifestNotRead(unittest.TestCase):
    """XC-262: whoever asked for the manifest hears what became of it: exactly one P10 row, each time."""

    def rows(self, opener) -> list:
        from x402conf import harness as H
        return H.well_known_checks("http://127.0.0.1:9/paid", [], opener=opener)

    def test_a_refused_connection_and_a_timeout_are_not_run_and_say_why(self) -> None:
        import urllib.error
        for error, word in ((urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), "refused"),
                            (TimeoutError("timed out"), "timed out")):
            def opener(*a, error=error, **k):
                raise error
            (r,) = self.rows(opener)
            self.assertEqual((r["check"].split(" ")[0], r["status"], r["severity"]), ("P10", "not_run", "warning"))
            self.assertIn("could not be fetched", r["detail"]["reason"])
            self.assertIn(word, r["detail"]["error"])

    def test_a_body_that_is_not_json_fails_and_says_so(self) -> None:
        import io

        class Answer(io.BytesIO):
            status = 200

        (r,) = self.rows(lambda *a, **k: Answer(b"hello"))
        self.assertEqual((r["pass"], r.get("status")), (False, None))
        self.assertEqual(r["detail"]["problems"], ["the manifest is not JSON"])
        (r,) = self.rows(lambda *a, **k: Answer(b"[1]"))
        self.assertEqual(r["detail"]["problems"], ["the manifest is not a JSON object"])


if __name__ == "__main__":
    unittest.main()
