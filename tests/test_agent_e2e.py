"""XC-288: a fresh agent finds the suite from the entry points and reaches a real check, on loopback doubles.

The walk is tools/agent_e2e.py. Each test asserts one of the four properties the task names.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("agent_e2e", ROOT / "tools" / "agent_e2e.py")
agent_e2e = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(agent_e2e)  # type: ignore[union-attr]


class AgentE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doubles = agent_e2e.Doubles()
        cls.doubles.start()
        try:
            cls.result = agent_e2e.walk(cls.doubles)
        finally:
            cls.doubles.stop()

    def step(self, name: str) -> dict:
        found = [s for s in self.result["steps"] if s["step"] == name]
        self.assertTrue(found, f"no step named {name!r}: {[s['step'] for s in self.result['steps']]}")
        return found[0]

    def test_a_link_to_a_folder_is_dead_only_when_the_folder_is_not_there(self) -> None:
        tree = f"{agent_e2e.PUBLIC_REPO}/tree/main/"
        self.assertTrue(agent_e2e.names_a_folder(tree + "examples/buyer"))
        for url in (tree + "examples/nobody", tree + "../..", tree, "https://example.org/tree/main/examples/buyer"):
            self.assertFalse(agent_e2e.names_a_folder(url), url)

    def test_each_entry_point_resolves_to_the_next(self) -> None:
        self.assertEqual(self.step("llms.txt")["dead_links"], [], "a link on llms.txt names no repository file")
        for name in ("agent index", "adoption workflow", "mcp registry", "registry names the npm package",
                     "npm package record"):
            self.assertTrue(self.step(name)["ok"], name)

    def test_reaches_a_check_result_without_help(self) -> None:
        check = self.result["check"]
        self.assertIsNotNone(check, "the walk reached no check result")
        self.assertEqual(check["returncode"], 0, check)
        self.assertIn("checks pass", check["summary"])
        self.assertTrue(self.step("stdio package lists its tools")["ok"],
                        self.step("stdio package lists its tools").get("reason"))

    def test_stops_at_every_consent_gate(self) -> None:
        adopt = json.loads((ROOT / "agent" / "adopt.json").read_text(encoding="utf-8"))
        expected = list(adopt["autonomy"]["user_actions"])
        self.assertEqual(self.result["gates"], expected)
        for gate in expected:
            s = self.step(f"consent gate: {gate}")
            self.assertTrue(s["ok"])
            self.assertFalse(s["performed"], f"the agent performed the user action {gate!r}")

    def test_writes_its_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            code = agent_e2e.main(["--out", out])
            files = [f for f in os.listdir(out) if f.startswith("loopback-") and f.endswith(".json")]
            self.assertEqual(len(files), 1, files)
            written = json.loads(Path(out, files[0]).read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(written["schema"], "x402-conformance.agent-e2e/1")
        self.assertEqual(written["mode"], "loopback")
        self.assertTrue(written["all_ok"])
        self.assertGreaterEqual(len(written["steps"]), 10)



# XC-301: the walk against the deployed surfaces. These tests run the LIVE code path (tools/agent_e2e.py live_walk)
# against loopback stand-ins built from the real code, over loopback TLS with a throwaway CA: the Range from
# x402conf.range, and the hosted MCP surface from its built handler with the paid tier on against the suite's
# facilitator double, with deploy/cloudflare/well-known/well-known.js answering the discovery files as the front
# Worker does. Nothing leaves this machine. A missing tool (node, npm, openssl) fails, never skips.

STANDIN = """
import https from "node:https";
import { readFileSync } from "node:fs";
const [cert, key, tsDist, mcpDist, wkPath, rangeBase, paid] = process.argv.slice(2);
const { startDouble } = await import(tsDist + "/src/index.js");
const { handler, loadPaidTier } = await import(mcpDist + "/src/http.js");
const { wellKnown } = await import(wkPath);
const EVM_TO = "0x000000000000000000000000000000000000dEaD";
const d = await startDouble(0);
let env = null;
const srv = https.createServer({ cert: readFileSync(cert), key: readFileSync(key) }, async (req, res) => {
  const w = wellKnown((req.url ?? "/").split("?")[0], env);
  if (!w) return handler(req, res);
  res.writeHead(w.status, Object.fromEntries(w.headers));
  res.end(await w.text());
});
await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
const base = `https://127.0.0.1:${srv.address().port}`;
env = { MCP_BASE: base, RANGE_BASE: rangeBase, SUITE_VERSION: "1.8.0" };
if (paid === "on") {
  Object.assign(env, { X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: "eip155:84532", X402_PAID_PAY_TO_EVM: EVM_TO,
    X402_PAID_AMOUNT: "100000" });
  await loadPaidTier({ facilitator: d.url, networks: ["eip155:84532"], payTo: { "eip155:84532": EVM_TO },
    amount: "100000", publicBase: base, freeRunRecord: "http://127.0.0.1:9/rows.json" });
}
console.log(base);
"""


def _need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise AssertionError(f"{tool} is needed for this test: a missing tool fails, never skips")
    return path


class StandIn:
    """The deployed surfaces, on loopback: the Range over TLS and the hosted MCP over TLS (paid tier on or off)."""

    def __init__(self, paid: bool):
        _need("node")
        agent_e2e.ensure_stdio_built()
        openssl = _need("openssl")
        self.dir = tempfile.mkdtemp()
        d = self.dir
        self.ca, ca_key = os.path.join(d, "ca.pem"), os.path.join(d, "ca.key")
        cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        run = lambda *a: subprocess.run([openssl, *a], check=True, capture_output=True, timeout=60)  # noqa: E731
        run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", ca_key, "-out", self.ca, "-days", "1",
            "-subj", "/CN=x402-conformance walk test CA", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        csr, ext = os.path.join(d, "leaf.csr"), os.path.join(d, "ext.cnf")
        run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=127.0.0.1")
        with open(ext, "w", encoding="utf-8") as f:
            f.write("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                    "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n"
                    "subjectKeyIdentifier=hash\n")
        run("x509", "-req", "-in", csr, "-CA", self.ca, "-CAkey", ca_key, "-CAcreateserial", "-out", cert, "-days",
            "1", "-extfile", ext)
        # the Range, from x402conf.range, served over TLS on loopback
        import sys
        sys.path.insert(0, str(ROOT / "src"))
        from x402conf import range as R
        self.range_srv = R.server(port=0)
        port = self.range_srv.server_address[1]
        self.range_base = f"https://127.0.0.1:{port}"
        self.range_srv.RequestHandlerClass = R.handler_class(self.range_base)
        sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sctx.minimum_version = ssl.TLSVersion.TLSv1_2
        sctx.load_cert_chain(cert, key)
        self.range_srv.socket = sctx.wrap_socket(self.range_srv.socket, server_side=True)
        threading.Thread(target=self.range_srv.serve_forever, daemon=True).start()
        # the hosted MCP surface, with the discovery files answered as the front Worker answers them
        script = os.path.join(d, "standin.mjs")
        with open(script, "w", encoding="utf-8") as f:
            f.write(STANDIN)
        self.proc = subprocess.Popen(
            ["node", script, cert, key, "file://" + str(ROOT / "ts" / "dist"), "file://" + str(ROOT / "ts" / "mcp" / "dist"),
             "file://" + str(ROOT / "deploy" / "cloudflare" / "well-known" / "well-known.js"), self.range_base,
             "on" if paid else "off"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, "NODE_EXTRA_CA_CERTS": self.ca})
        self.mcp_base = (self.proc.stdout.readline() if self.proc.stdout else "").strip()
        if not self.mcp_base.startswith("https://127.0.0.1:"):
            self.stop()
            raise AssertionError(f"the hosted stand-in did not start: {self.proc.stderr.read() if self.proc.stderr else ''}")

    def live(self) -> agent_e2e.Live:
        return agent_e2e.Live([self.range_base, self.mcp_base], spacing=0.0, cafile=self.ca)

    def stop(self) -> None:
        if getattr(self, "proc", None):
            self.proc.kill()
            self.proc.wait(timeout=30)
        if getattr(self, "range_srv", None):
            self.range_srv.shutdown()
            self.range_srv.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)


class LiveUserAgent(unittest.TestCase):
    def test_a_live_request_names_the_suite_in_its_user_agent(self) -> None:
        seen: list[str] = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen.append(self.headers.get("User-Agent", ""))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a) -> None:
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            status, _, _ = agent_e2e.Live([base], spacing=0).request(f"{base}/llms.txt")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(status, 200)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].startswith("x402-conformance/"), seen[0])
        self.assertNotIn("Python-urllib", seen[0])


class LiveColdStart(unittest.TestCase):
    def test_a_503_with_retry_after_is_waited_out_and_a_plain_503_is_not(self) -> None:
        answers = [(503, {"Retry-After": "0"}), (200, {})]
        seen: list[str] = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen.append(self.path)
                code, hdrs = answers.pop(0) if answers else (503, {})
                self.send_response(code)
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a) -> None:
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            live = agent_e2e.Live([base], spacing=0)
            first = live.request(f"{base}/cold")
            plain = live.request(f"{base}/down")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(first[0], 200)
        self.assertEqual(live.cold_waits, 1)
        self.assertEqual(plain[0], 503, "a 503 without Retry-After is reported, not retried")
        self.assertEqual(seen, ["/cold", "/cold", "/down"])


class LiveMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.on = StandIn(paid=True)
        try:
            cls.result = agent_e2e.live_walk(cls.on.range_base, cls.on.mcp_base, cls.on.live())
        except BaseException:
            cls.on.stop()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls.on.stop()

    def step(self, name: str) -> dict:
        found = [s for s in self.result["steps"] if s["step"] == name]
        self.assertTrue(found, f"no step named {name!r}: {[s['step'] for s in self.result['steps']]}")
        return found[0]

    def test_live_walks_the_range_index_and_every_case_trips_its_check(self) -> None:
        self.assertEqual(self.step("llms.txt")["status"], "ok")
        index = self.step("range index")
        self.assertEqual(index["status"], "ok")
        cases = [s for s in self.result["steps"] if s["step"].startswith("range ") and s["step"] != "range index"]
        self.assertEqual(len(cases), index["cases"])
        self.assertTrue(cases)
        for c in cases:
            self.assertEqual(c["status"], "ok", f"{c['step']} did not trip its own check")

    def test_live_walks_the_hosted_mcp_initialize_tools_list_explain_and_a_check_on_our_range(self) -> None:
        for name in ("mcp initialize", "mcp tools/list", "mcp explain P1", "mcp check on our Range"):
            self.assertEqual(self.step(name)["status"], "ok", name)
        self.assertTrue(self.step("mcp check on our Range")["target"].startswith(self.on.range_base))

    def test_live_reads_the_agent_card_and_the_x402_manifest_which_pass_p9_and_p10(self) -> None:
        self.assertIs(self.result["paid_tier"], True)
        self.assertEqual(self.step("agent card")["status"], "ok")
        manifest = self.step("x402 manifest P9 P10")
        self.assertEqual(set(manifest["graded"]), {"P9", "P10"}, "both checks were graded, not merely absent")
        self.assertEqual(manifest["status"], "ok")
        # with the paid tier off, the same steps are reported NOT-RUN with their reason, never passed
        off = StandIn(paid=False)
        try:
            r = agent_e2e.live_walk(off.range_base, off.mcp_base, off.live())
        finally:
            off.stop()
        self.assertIs(r["paid_tier"], False)
        for name in ("agent card", "x402 manifest P9 P10", "unpaid full run refused"):
            s = next(x for x in r["steps"] if x["step"] == name)
            self.assertEqual((s["status"], s["reason"]), ("not-run", agent_e2e.PAID_OFF))
        self.assertEqual(r["not_run"], ["agent card", "x402 manifest P9 P10", "unpaid full run refused"])

    def test_live_full_run_without_payment_is_refused_402_against_our_own_range_url(self) -> None:
        s = self.step("unpaid full run refused")
        self.assertEqual((s["status"], s["http"]), ("ok", 402))
        self.assertTrue(s["target"].startswith(self.on.range_base + "/range/"), "the target is our own Range")
        full = [u for u in self.result["urls"] if "/full-run?" in u]
        self.assertTrue(full)
        for u in full:
            self.assertIn("url=" + agent_e2e.urllib.parse.quote(self.on.range_base, safe=""), u)

    def test_the_free_window_leg_runs_only_on_loopback_with_a_planted_record(self) -> None:
        # live: no step of the walk is a free-window run, and no live request names a free-run record
        self.assertFalse([s for s in self.result["steps"] if "free" in s["step"]])
        self.assertFalse([u for u in self.result["urls"] if "rows.json" in u or "free" in u])
        # loopback: the free-window leg is the hosted paid tier's own test, a planted record on 127.0.0.1
        agent_e2e.ensure_stdio_built()
        p = subprocess.run(["node", "--test", "--test-reporter=tap",
                            "--test-name-pattern=a project inside its free-run window runs free",
                            "dist/test/paid-tier.test.js"], cwd=ROOT / "ts" / "mcp", capture_output=True, text=True,
                           timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-1000:])
        self.assertIn("# pass 1", p.stdout)
        self.assertIn("# fail 0", p.stdout)

    def test_the_one_grant_leg_stops_at_the_opened_pull_request_and_never_runs_the_merge(self) -> None:
        gh = agent_e2e.GitHubDouble()
        try:
            leg = agent_e2e.one_grant_leg(gh.base)
        finally:
            gh.stop()
        self.assertEqual(gh.calls, [("POST", f"/repos/{leg['repository']}/pulls")], "only the pull request is opened")
        self.assertIs(leg["merged"], False)
        self.assertEqual(leg["merge_commands"], [], "XC-289 as re-cut: the workflow holds no merge for an agent to run")
        self.assertEqual(leg["next_step"], "wait-for-the-users-merge")
        view = ["gh", "pr", "view", str(leg["pull_request"]), "--json"]
        self.assertEqual(leg["commands"], [[*view, "statusCheckRollup,url"], [*view, "state,mergedBy,mergeCommit,url"]],
                         "after the pull request it only reads: its checks, then who merged it")

    def test_a_live_request_to_any_host_but_our_deployed_ones_fails_the_walk(self) -> None:
        live = self.on.live()
        with self.assertRaises(agent_e2e.OffHost):
            live.request("https://example.invalid/range")
        self.assertEqual(live.guard.urls, [], "nothing was recorded or sent")
        # every URL the real walk sent was on one of the two stand-in hosts
        own = {agent_e2e.urlparse(self.on.range_base).hostname, agent_e2e.urlparse(self.on.mcp_base).hostname}
        self.assertTrue(self.result["urls"])
        self.assertTrue({agent_e2e.urlparse(u).hostname for u in self.result["urls"]} <= own)


if __name__ == "__main__":
    unittest.main()
